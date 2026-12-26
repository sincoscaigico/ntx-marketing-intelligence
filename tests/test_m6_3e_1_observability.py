"""Focused Unit & In-Memory Tests for M6.3E-1 Lite Observability.

Zero PostgreSQL connections; uses exclusively in-memory SQLite, mocked clocks/spies,
and isolated FastAPI app instances created via `create_app()`.
"""

from __future__ import annotations

import asyncio
import logging
import math
from pathlib import Path
import sys
import threading

from fastapi import APIRouter
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import text

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import resolve_slow_query_threshold_ms  # noqa: E402
from app.core.logging_config import (  # noqa: E402
    RequestCorrelationMiddleware,
    StructuredJsonFormatter,
    get_request_id,
    reset_request_id,
    set_request_id,
)
from app.core.metrics import (  # noqa: E402
    PROMETHEUS_CONTENT_TYPE,
    HttpMetricsCollector,
    _format_prom_float,
    attach_slow_query_listener,
    compute_sql_fingerprint,
    normalize_http_method,
    validate_metrics_configuration,
    verify_metrics_bearer_token,
)
import app.main as main_module  # noqa: E402
from app.db.session import build_engine  # noqa: E402


VALID_TEST_METRICS_TOKEN = "mip-e1-lite-valid-metrics-token-2026-xyz"


def _build_test_app(*, metrics_enabled: bool | None = None, metrics_token: str | None = None):
    test_app = main_module.create_app(
        app_env="testing",
        metrics_enabled=metrics_enabled,
        metrics_token=metrics_token,
    )
    router = APIRouter()

    @router.get("/api/v1/test-items/{item_id}")
    def get_test_item(item_id: str):
        return {"ok": True, "item_id": item_id}

    @router.get("/api/v1/test-boom")
    def boom():
        raise RuntimeError("synthetic-boom-error")

    test_app.include_router(router)
    return test_app


# ---------------------------------------------------------------------------
# A. HTTP Metrics Collector & Middleware Tests
# ---------------------------------------------------------------------------


def test_http_metrics_counts_histograms_and_status_classes():
    collector = HttpMetricsCollector(buckets=(0.05, 0.1, 0.5))
    collector.observe(method="GET", route="/api/v1/leads/{lead_id}", status_code=200, duration_seconds=0.02)
    collector.observe(method="GET", route="/api/v1/leads/{lead_id}", status_code=404, duration_seconds=0.08)
    collector.observe(method="GET", route="/api/v1/leads/{lead_id}", status_code=503, duration_seconds=0.75)
    collector.observe(method="PROPFIND", route="/api/v1/leads/{lead_id}", status_code=405, duration_seconds=0.01)
    # /metrics must never record itself even if passed directly
    collector.observe(method="GET", route="/metrics", status_code=200, duration_seconds=0.01)

    snap = collector.snapshot()
    key = ("GET", "/api/v1/leads/{lead_id}")
    assert snap["requests_total"][key] == 3
    assert snap["requests_4xx_total"][key] == 1
    assert snap["requests_5xx_total"][key] == 1
    assert snap["duration_buckets"][key] == [1, 2, 2, 3]
    assert snap["duration_count"][key] == 3
    assert pytest.approx(snap["duration_sum"][key], rel=1e-6) == 0.85

    # Unknown method mapped to OTHER
    other_key = ("OTHER", "/api/v1/leads/{lead_id}")
    assert normalize_http_method("PROPFIND") == "OTHER"
    assert snap["requests_total"][other_key] == 1
    assert snap["requests_4xx_total"][other_key] == 1
    assert ("GET", "/metrics") not in snap["requests_total"]

    rendered = collector.render_prometheus()
    assert "# TYPE mip_http_requests_total counter" in rendered
    assert "# TYPE mip_http_requests_4xx_total counter" in rendered
    assert "# TYPE mip_http_requests_5xx_total counter" in rendered
    assert "# TYPE mip_http_request_duration_seconds histogram" in rendered
    assert 'mip_http_requests_total{method="GET",route="/api/v1/leads/{lead_id}"} 3' in rendered
    assert 'mip_http_requests_4xx_total{method="GET",route="/api/v1/leads/{lead_id}"} 1' in rendered
    assert 'mip_http_requests_5xx_total{method="GET",route="/api/v1/leads/{lead_id}"} 1' in rendered
    assert 'mip_http_request_duration_seconds_bucket{method="GET",route="/api/v1/leads/{lead_id}",le="+Inf"} 3' in rendered
    assert 'route="/metrics"' not in rendered


def test_http_metrics_thread_safe_concurrent_updates():
    collector = HttpMetricsCollector(buckets=(0.1, 1.0))
    workers = 12
    iterations = 50
    barrier = threading.Barrier(workers)

    def worker(idx: int) -> None:
        barrier.wait()
        for i in range(iterations):
            status = 500 if (i % 10 == 0) else (404 if (i % 5 == 0) else 200)
            collector.observe(
                method="POST",
                route="/api/v1/campaigns/{campaign_id}",
                status_code=status,
                duration_seconds=0.05 if (idx % 2 == 0) else 0.5,
            )

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    snap = collector.snapshot()
    key = ("POST", "/api/v1/campaigns/{campaign_id}")
    expected_total = workers * iterations
    assert snap["requests_total"][key] == expected_total
    assert snap["requests_5xx_total"][key] == workers * (iterations // 10)
    assert snap["requests_4xx_total"][key] == workers * (iterations // 10)
    assert snap["duration_count"][key] == expected_total
    assert snap["duration_buckets"][key][-1] == expected_total


def test_http_metrics_middleware_uses_route_templates_never_raw_ids_or_query_strings():
    test_app = _build_test_app(metrics_enabled=True, metrics_token=VALID_TEST_METRICS_TOKEN)
    headers = {"Authorization": f"Bearer {VALID_TEST_METRICS_TOKEN}"}

    with TestClient(test_app, raise_server_exceptions=False) as client:
        r_ok = client.get("/api/v1/test-items/SECRET_ID_98765?email=user@example.com&q=sensitive")
        assert r_ok.status_code == 200

        r_404 = client.get("/no-such-route/LEAK_404_ID?token=bad_query")
        assert r_404.status_code == 404

        r_500 = client.get("/api/v1/test-boom")
        assert r_500.status_code == 500

        # Call /metrics multiple times and verify it does NOT count itself
        m1 = client.get("/metrics", headers=headers)
        m2 = client.get("/metrics", headers=headers)
        assert m1.status_code == 200
        assert m2.status_code == 200
        assert m1.headers["content-type"].startswith("text/plain")
        assert m1.headers["content-type"] == PROMETHEUS_CONTENT_TYPE

        body = m2.text
        assert 'mip_http_requests_total{method="GET",route="/api/v1/test-items/{item_id}"} 1' in body
        assert 'mip_http_requests_total{method="GET",route="unmatched"} 1' in body
        assert 'mip_http_requests_4xx_total{method="GET",route="unmatched"} 1' in body
        assert 'mip_http_requests_total{method="GET",route="/api/v1/test-boom"} 1' in body
        assert 'mip_http_requests_5xx_total{method="GET",route="/api/v1/test-boom"} 1' in body

        # Raw IDs, query strings, /metrics self-count, and metrics token must NEVER appear
        assert "SECRET_ID_98765" not in body
        assert "LEAK_404_ID" not in body
        assert "user@example.com" not in body
        assert "bad_query" not in body
        assert 'route="/metrics"' not in body
        assert VALID_TEST_METRICS_TOKEN not in body
        # Second scrape must produce identical counter values (proving /metrics excluded itself)
        assert m1.text == m2.text


# ---------------------------------------------------------------------------
# B. Protected /metrics Endpoint Tests
# ---------------------------------------------------------------------------


def test_metrics_endpoint_disabled_by_default_returns_404():
    test_app = _build_test_app()
    with TestClient(test_app) as client:
        resp = client.get("/metrics")
        assert resp.status_code == 404
        assert "mip_http_requests_total" not in resp.text


@pytest.mark.parametrize(
    "bad_token",
    ["", "   ", "short", "changeme", "CHANGE_ME_METRICS_BEARER_TOKEN", "token with spaces 123456"],
)
def test_metrics_enabled_without_valid_token_fails_closed_at_startup(bad_token):
    with pytest.raises(RuntimeError, match="MIP_METRICS_TOKEN"):
        validate_metrics_configuration(metrics_enabled=True, metrics_token=bad_token)

    test_app = _build_test_app(metrics_enabled=True, metrics_token=bad_token)
    with pytest.raises(RuntimeError, match="MIP_METRICS_TOKEN"):
        with TestClient(test_app):
            pass


def test_metrics_endpoint_auth_enforcement_and_no_token_leakage(caplog):
    test_app = _build_test_app(metrics_enabled=True, metrics_token=VALID_TEST_METRICS_TOKEN)

    with caplog.at_level(logging.DEBUG, logger="mip"):
        with TestClient(test_app) as client:
            # Missing header
            r_missing = client.get("/metrics")
            assert r_missing.status_code == 401
            assert "mip_http_requests_total" not in r_missing.text

            # Wrong scheme
            r_scheme = client.get("/metrics", headers={"Authorization": f"Basic {VALID_TEST_METRICS_TOKEN}"})
            assert r_scheme.status_code == 401
            assert "mip_http_requests_total" not in r_scheme.text

            # Invalid token
            wrong_token = "mip-e1-lite-wrong-metrics-token-9999-abc"
            r_invalid = client.get("/metrics", headers={"Authorization": f"Bearer {wrong_token}"})
            assert r_invalid.status_code == 401
            assert "mip_http_requests_total" not in r_invalid.text
            assert wrong_token not in r_invalid.text

            # Valid token
            r_valid = client.get("/metrics", headers={"Authorization": f"Bearer {VALID_TEST_METRICS_TOKEN}"})
            assert r_valid.status_code == 200
            assert r_valid.headers["content-type"] == PROMETHEUS_CONTENT_TYPE
            assert "# TYPE mip_http_requests_total counter" in r_valid.text
            assert VALID_TEST_METRICS_TOKEN not in r_valid.text

    assert verify_metrics_bearer_token(f"Bearer {VALID_TEST_METRICS_TOKEN}", VALID_TEST_METRICS_TOKEN) is True
    assert verify_metrics_bearer_token(f"Bearer {VALID_TEST_METRICS_TOKEN}x", VALID_TEST_METRICS_TOKEN) is False
    assert verify_metrics_bearer_token(None, VALID_TEST_METRICS_TOKEN) is False

    # Confirm neither valid nor invalid token appears in any captured log record
    formatter = StructuredJsonFormatter()
    for rec in caplog.records:
        formatted = formatter.format(rec)
        assert VALID_TEST_METRICS_TOKEN not in formatted
        assert wrong_token not in formatted


# ---------------------------------------------------------------------------
# C. Slow Database Query Logging Tests (In-Memory SQLite Only)
# ---------------------------------------------------------------------------


def test_slow_query_logging_below_and_above_threshold_with_zero_sql_or_bind_leakage(monkeypatch, caplog):
    eng = build_engine("sqlite:///:memory:")
    # Verify idempotent re-attachment does not duplicate warnings
    attach_slow_query_listener(eng)

    secret_bind = "SUPER_SECRET_CUSTOMER_EMAIL_999@private.example"
    raw_sql = "SELECT :secret_val AS sensitive_alias_column_xyz"
    # SQLAlchemy compiles `:secret_val` to SQLite DBAPI `?` before cursor execution
    expected_fp = compute_sql_fingerprint("SELECT ? AS sensitive_alias_column_xyz")

    try:
        # 1. Below threshold (500ms default, simulated 10ms query) -> NO warning
        ticks_fast = iter([100.000, 100.010])
        monkeypatch.setattr("app.core.metrics.time.perf_counter", lambda: next(ticks_fast))
        monkeypatch.setenv("MIP_DB_SLOW_QUERY_MS", "500")

        with caplog.at_level(logging.WARNING, logger="mip.db"):
            with eng.connect() as conn:
                conn.execute(text(raw_sql), {"secret_val": secret_bind}).scalar()

        slow_fast = [r for r in caplog.records if r.name == "mip.db" and "Slow database query" in r.getMessage()]
        assert len(slow_fast) == 0

        # 2. Above threshold (simulated 625ms query with active correlation request_id) -> 1 warning
        caplog.clear()
        ticks_slow = iter([200.000, 200.625])
        monkeypatch.setattr("app.core.metrics.time.perf_counter", lambda: next(ticks_slow))
        monkeypatch.setenv("MIP_DB_SLOW_QUERY_MS", "500")

        req_token = set_request_id("req-slow-query-test-001")
        try:
            with caplog.at_level(logging.WARNING, logger="mip.db"):
                with eng.connect() as conn:
                    conn.execute(text(raw_sql), {"secret_val": secret_bind}).scalar()
        finally:
            reset_request_id(req_token)

        slow_records = [r for r in caplog.records if r.name == "mip.db" and "Slow database query" in r.getMessage()]
        assert len(slow_records) == 1
        rec = slow_records[0]
        assert rec.levelno == logging.WARNING
        assert getattr(rec, "sql_fingerprint", None) == expected_fp
        assert getattr(rec, "duration_ms", 0) >= 624.0
        assert getattr(rec, "request_id", None) == "req-slow-query-test-001"

        rendered_json = StructuredJsonFormatter().format(rec)
        assert expected_fp in rendered_json
        assert "req-slow-query-test-001" in rendered_json
        # Strictly verify raw SQL and bind parameters are NEVER logged
        assert secret_bind not in rendered_json
        assert "sensitive_alias_column_xyz" not in rendered_json
        assert "SELECT" not in rendered_json
    finally:
        eng.dispose()


# ---------------------------------------------------------------------------
# D. Graceful Engine Shutdown Tests
# ---------------------------------------------------------------------------


def test_lifespan_disposes_engine_on_shutdown_and_not_during_requests(monkeypatch):
    dispose_calls: list[str] = []
    real_dispose = main_module.engine.dispose

    def spy_dispose(*args, **kwargs):
        dispose_calls.append("disposed")
        return real_dispose(*args, **kwargs)

    monkeypatch.setattr(main_module.engine, "dispose", spy_dispose)

    test_app = _build_test_app(metrics_enabled=False)
    with TestClient(test_app) as client:
        # Must NOT dispose during startup or normal requests
        assert dispose_calls == []
        r = client.get("/health/live")
        assert r.status_code == 200
        assert dispose_calls == []

    # Must dispose exactly once on lifespan exit
    assert dispose_calls == ["disposed"]


def test_lifespan_disposes_engine_even_when_startup_validation_fails(monkeypatch):
    dispose_calls: list[str] = []
    real_dispose = main_module.engine.dispose

    def spy_dispose(*args, **kwargs):
        dispose_calls.append("disposed")
        return real_dispose(*args, **kwargs)

    monkeypatch.setattr(main_module.engine, "dispose", spy_dispose)

    # Trigger fail-closed metrics startup error
    bad_app = _build_test_app(metrics_enabled=True, metrics_token="")
    with pytest.raises(RuntimeError, match="MIP_METRICS_TOKEN"):
        with TestClient(bad_app):
            pass

    assert dispose_calls == ["disposed"]


# ---------------------------------------------------------------------------
# E. Pre-Checkpoint Review Fix Verification Tests (Major A, Major B, Minor A/B)
# ---------------------------------------------------------------------------


def test_format_prom_float_edge_cases_and_small_duration_rendering():
    # Small positive value (1e-7) must be preserved and never rendered empty
    tiny = _format_prom_float(1e-7)
    assert tiny != ""
    assert float(tiny) == pytest.approx(1e-7, rel=1e-6)

    # Zero, normal decimals, integral values, infinities, and NaN
    assert _format_prom_float(0.0) == "0.0"
    assert _format_prom_float(-0.0) == "0.0"
    assert _format_prom_float(0.005) == "0.005"
    assert _format_prom_float(0.85) == "0.85"
    assert _format_prom_float(12.345678) == "12.345678"
    assert _format_prom_float(1.0) == "1.0"
    assert _format_prom_float(10.0) == "10.0"
    assert _format_prom_float(float("inf")) == "+Inf"
    assert _format_prom_float(float("-inf")) == "-Inf"
    assert _format_prom_float(float("nan")) == "NaN"

    # End-to-end histogram rendering with a sub-microsecond request duration
    collector = HttpMetricsCollector(buckets=(0.005, 0.1))
    collector.observe(method="GET", route="/health/live", status_code=200, duration_seconds=1e-7)
    rendered = collector.render_prometheus()
    sum_lines = [
        line
        for line in rendered.splitlines()
        if line.startswith('mip_http_request_duration_seconds_sum{method="GET",route="/health/live"} ')
    ]
    assert len(sum_lines) == 1
    sample_val = sum_lines[0].split(" ", 1)[1]
    assert sample_val != ""
    assert math.isfinite(float(sample_val))
    assert float(sample_val) == pytest.approx(1e-7, rel=1e-6)


def test_custom_histogram_buckets_are_deduplicated():
    collector = HttpMetricsCollector(buckets=(0.1, 0.5, 0.1, 1.0, 0.5))
    assert collector.buckets == (0.1, 0.5, 1.0)
    collector.observe(method="GET", route="/health/live", status_code=200, duration_seconds=0.2)
    rendered = collector.render_prometheus()
    assert rendered.count('le="0.1"') == 1
    assert rendered.count('le="0.5"') == 1
    assert rendered.count('le="1.0"') == 1


def test_middleware_isolates_metrics_observe_failures_and_resets_request_id(monkeypatch, caplog):
    # 1. Normal FastAPI response & access logging survive failing metrics_collector.observe()
    test_app = _build_test_app(metrics_enabled=False)

    def broken_observe(*args, **kwargs):
        raise RuntimeError("synthetic-metrics-observe-failure")

    monkeypatch.setattr(test_app.state.metrics_collector, "observe", broken_observe)

    assert get_request_id() is None
    with caplog.at_level(logging.INFO, logger="mip.http"):
        with TestClient(test_app) as client:
            resp = client.get(
                "/api/v1/test-items/ITEM_999?secret=do_not_leak",
                headers={"X-Request-ID": "req-metrics-fail-200"},
            )
            assert resp.status_code == 200
            assert resp.json() == {"ok": True, "item_id": "ITEM_999"}
            assert resp.headers["X-Request-ID"] == "req-metrics-fail-200"

    assert get_request_id() is None
    http_logs = [
        r
        for r in caplog.records
        if r.name == "mip.http" and r.getMessage() == "HTTP request completed"
    ]
    assert len(http_logs) == 1
    assert getattr(http_logs[0], "request_id", None) == "req-metrics-fail-200"
    assert getattr(http_logs[0], "status_code", None) == 200

    # 2. Original application exception is NOT replaced by metrics exception & context resets
    class _FailingMetricsCollector:
        def observe(self, **kwargs):
            raise RuntimeError("synthetic-metrics-override-attempt")

    async def failing_asgi_app(scope, receive, send):
        assert get_request_id() == "req-app-exc-001"
        raise ValueError("original-application-error")

    middleware = RequestCorrelationMiddleware(
        failing_asgi_app,
        metrics_collector=_FailingMetricsCollector(),
    )
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/test-boom",
        "headers": [(b"x-request-id", b"req-app-exc-001")],
    }

    async def dummy_receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def dummy_send(_message):
        return None

    with pytest.raises(ValueError, match="original-application-error"):
        asyncio.run(middleware(scope, dummy_receive, dummy_send))
    assert get_request_id() is None

    # 3. Context resets unconditionally even if access logging itself raises
    async def ok_asgi_app(scope, receive, send):
        assert get_request_id() == "req-log-fail-001"
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    log_fail_mw = RequestCorrelationMiddleware(
        ok_asgi_app,
        metrics_collector=_FailingMetricsCollector(),
    )

    def broken_logger_info(*args, **kwargs):
        raise OSError("synthetic-log-handler-failure")

    monkeypatch.setattr(log_fail_mw.logger, "info", broken_logger_info)
    scope_log_fail = {
        "type": "http",
        "method": "GET",
        "path": "/health/live",
        "headers": [(b"x-request-id", b"req-log-fail-001")],
    }
    with pytest.raises(OSError, match="synthetic-log-handler-failure"):
        asyncio.run(log_fail_mw(scope_log_fail, dummy_receive, dummy_send))
    assert get_request_id() is None


@pytest.mark.parametrize(
    "raw_value,expected",
    [
        ("nan", 500.0),
        ("inf", 500.0),
        ("-inf", 500.0),
        ("-1", 500.0),
        ("-0.01", 500.0),
        ("not-a-number", 500.0),
        ("0", 0.0),
        ("250.5", 250.5),
    ],
)
def test_resolve_slow_query_threshold_ms_validates_finite_non_negative(monkeypatch, raw_value, expected):
    monkeypatch.setenv("MIP_DB_SLOW_QUERY_MS", raw_value)
    assert resolve_slow_query_threshold_ms() == expected
