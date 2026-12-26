"""Minimal stdlib-only observability helpers.

Provides:
1. Thread-safe, process-local HTTP metrics collector (`HttpMetricsCollector`) with
 Prometheus text exposition format using Python standard library only.
2. Fail-closed `/metrics` Bearer-token validation (`validate_metrics_configuration`,
 `verify_metrics_bearer_token`).
3. Privacy-safe SQLAlchemy slow-query warning listener (`attach_slow_query_listener`)
 emitting duration and SHA-256 SQL statement fingerprints without raw SQL or bind values.

IMPORTANT LIMITATION:
HTTP metrics are strictly **process-local** (in-memory per worker process). They do NOT
aggregate across multiple Uvicorn/Gunicorn workers or containers.
"""

from __future__ import annotations

from app.core.db_ownership import assert_owned_database

import hashlib
import logging
import math
import secrets
import threading
import time
from typing import Any, Callable, Mapping
import weakref

from sqlalchemy import Engine, event

from app.core.config import resolve_slow_query_threshold_ms
from app.core.logging_config import get_request_id

PROMETHEUS_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
METRICS_PATH = "/metrics"
UNMATCHED_ROUTE_LABEL = "unmatched"

ALLOWED_HTTP_METHODS: frozenset[str] = frozenset(
    {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
)

DEFAULT_DURATION_BUCKETS: tuple[float, ...] = (
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
)

MIN_METRICS_TOKEN_LENGTH = 16
_PLACEHOLDER_METRICS_TOKENS: frozenset[str] = frozenset(
    {
        "",
        "changeme",
        "change_me",
        "change_me_metrics_token",
        "change_me_metrics_bearer_token",
        "secret",
        "token",
        "default",
        "password",
        "placeholder",
        "metrics_token",
    }
)

_db_logger = logging.getLogger("mip.db")
_SLOW_QUERY_LISTENER_LOCK = threading.Lock()
_SLOW_QUERY_ATTACHED_ENGINES: "weakref.WeakSet[Engine]" = weakref.WeakSet()


def normalize_http_method(method: str | None) -> str:
    """Normalize HTTP method to a bounded label set; unknown methods map to OTHER."""
    if not method or not isinstance(method, str):
        return "OTHER"
    upper = method.strip().upper()
    if upper in ALLOWED_HTTP_METHODS:
        return upper
    return "OTHER"


def extract_route_template(scope: Mapping[str, Any]) -> str:
    """Extract low-cardinality registered route template from ASGI scope.

    Never falls back to raw `scope["path"]`, query strings, or user-provided IDs.
    Unmatched requests map strictly to `"unmatched"`.
    """
    route = scope.get("route")
    route_path = getattr(route, "path", None) if route is not None else None
    if isinstance(route_path, str):
        cleaned = route_path.strip()
        if cleaned.startswith("/") and "?" not in cleaned and not any(ch.isspace() for ch in cleaned):
            return cleaned
    return UNMATCHED_ROUTE_LABEL


def is_metrics_request(scope: Mapping[str, Any]) -> bool:
    """Return True when an ASGI HTTP scope targets the `/metrics` endpoint itself."""
    if extract_route_template(scope) == METRICS_PATH:
        return True
    raw_path = scope.get("path")
    if isinstance(raw_path, str):
        normalized = raw_path.rstrip("/") or "/"
        if normalized == METRICS_PATH:
            return True
    return False


def validate_metrics_configuration(
    *,
    metrics_enabled: bool,
    metrics_token: str | None,
) -> str:
    """Fail-closed startup check for `/metrics` configuration.

    When enabled, requires a non-empty, non-placeholder token of at least
    `MIN_METRICS_TOKEN_LENGTH` characters containing no whitespace.
    Never includes token values in error messages.
    """
    if not metrics_enabled:
        return ""

    token = (metrics_token or "").strip()
    lower = token.lower()
    if (
        not token
        or len(token) < MIN_METRICS_TOKEN_LENGTH
        or lower in _PLACEHOLDER_METRICS_TOKENS
        or lower.startswith("change_me")
        or any(ch.isspace() for ch in token)
    ):
        raise RuntimeError(
            "MIP_METRICS_ENABLED is enabled, but MIP_METRICS_TOKEN is missing, too short "
            f"(< {MIN_METRICS_TOKEN_LENGTH} chars), contains whitespace, or uses a placeholder value. "
            "Configure a strong MIP_METRICS_TOKEN or keep MIP_METRICS_ENABLED=false."
        )
    return token


def verify_metrics_bearer_token(
    authorization_header: str | None,
    expected_token: str,
) -> bool:
    """Verify `Authorization: Bearer <token>` using constant-time `secrets.compare_digest`."""
    if not expected_token or not authorization_header or not isinstance(authorization_header, str):
        return False
    stripped = authorization_header.strip()
    scheme, sep, candidate = stripped.partition(" ")
    if sep != " " or scheme.lower() != "bearer":
        return False
    candidate = candidate.strip()
    if not candidate or any(ch.isspace() for ch in candidate):
        return False
    return secrets.compare_digest(candidate.encode("utf-8"), expected_token.encode("utf-8"))


def _escape_prom_label(value: str) -> str:
    """Escape a Prometheus label value per text exposition format 0.0.4."""
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _format_prom_float(value: float) -> str:
    """Format floats cleanly for Prometheus text exposition 0.0.4.

    Explicitly handles NaN and +/-Inf without calling `int()`, preserves tiny
    finite values (e.g. `1e-7`) via scientific notation, and never returns an
    empty string.
    """
    if math.isnan(value):
        return "NaN"
    if math.isinf(value):
        return "+Inf" if value > 0 else "-Inf"
    if value == 0.0:
        return "0.0"
    abs_val = abs(value)
    if value.is_integer() and abs_val < 1e15:
        return f"{value:.1f}"
    if 1e-6 <= abs_val < 1e15:
        formatted = f"{value:.6f}".rstrip("0").rstrip(".")
        if formatted:
            return formatted
    return f"{value:.6g}"


class HttpMetricsCollector:
    """Thread-safe, process-local HTTP metrics collector (stdlib-only).

    Tracks strictly low-cardinality metrics keyed by `(method, route)`:
    - `mip_http_requests_total`
    - `mip_http_requests_4xx_total`
    - `mip_http_requests_5xx_total`
    - `mip_http_request_duration_seconds` (fixed-bucket histogram)

    Limitation: counts and histograms are process-local to the current Python worker
    and are NOT aggregated across multiple processes/workers.
    """

    def __init__(self, buckets: tuple[float, ...] = DEFAULT_DURATION_BUCKETS) -> None:
        sorted_buckets = tuple(sorted({float(b) for b in buckets if math.isfinite(b) and b > 0}))
        if not sorted_buckets:
            raise ValueError("Histogram buckets must contain at least one positive finite bound.")
        self._buckets: tuple[float, ...] = sorted_buckets
        self._lock = threading.Lock()
        self._requests_total: dict[tuple[str, str], int] = {}
        self._requests_4xx_total: dict[tuple[str, str], int] = {}
        self._requests_5xx_total: dict[tuple[str, str], int] = {}
        self._duration_buckets: dict[tuple[str, str], list[int]] = {}
        self._duration_sum: dict[tuple[str, str], float] = {}
        self._duration_count: dict[tuple[str, str], int] = {}

    @property
    def buckets(self) -> tuple[float, ...]:
        return self._buckets

    def observe(
        self,
        *,
        method: str | None,
        route: str,
        status_code: int,
        duration_seconds: float,
    ) -> None:
        """Record one completed HTTP request observation."""
        norm_method = normalize_http_method(method)
        norm_route = (
            route.strip()
            if isinstance(route, str)
            and route.strip()
            and "?" not in route
            and not any(ch.isspace() for ch in route.strip())
            else UNMATCHED_ROUTE_LABEL
        )
        if norm_route == METRICS_PATH:
            return

        dur = float(duration_seconds)
        if not math.isfinite(dur) or dur < 0.0:
            dur = 0.0

        key = (norm_method, norm_route)
        is_4xx = 400 <= int(status_code) <= 499
        is_5xx = 500 <= int(status_code) <= 599

        with self._lock:
            self._requests_total[key] = self._requests_total.get(key, 0) + 1
            if is_4xx:
                self._requests_4xx_total[key] = self._requests_4xx_total.get(key, 0) + 1
            if is_5xx:
                self._requests_5xx_total[key] = self._requests_5xx_total.get(key, 0) + 1

            bucket_counts = self._duration_buckets.get(key)
            if bucket_counts is None:
                bucket_counts = [0] * (len(self._buckets) + 1)
                self._duration_buckets[key] = bucket_counts
            for idx, upper in enumerate(self._buckets):
                if dur <= upper:
                    bucket_counts[idx] += 1
            bucket_counts[-1] += 1  # +Inf bucket

            self._duration_sum[key] = self._duration_sum.get(key, 0.0) + dur
            self._duration_count[key] = self._duration_count.get(key, 0) + 1

    def reset(self) -> None:
        """Clear all accumulated process-local metrics (for isolated tests)."""
        with self._lock:
            self._requests_total.clear()
            self._requests_4xx_total.clear()
            self._requests_5xx_total.clear()
            self._duration_buckets.clear()
            self._duration_sum.clear()
            self._duration_count.clear()

    def snapshot(self) -> dict[str, Any]:
        """Return a thread-safe deep snapshot of accumulated counters and histograms."""
        with self._lock:
            return {
                "buckets": self._buckets,
                "requests_total": dict(self._requests_total),
                "requests_4xx_total": dict(self._requests_4xx_total),
                "requests_5xx_total": dict(self._requests_5xx_total),
                "duration_buckets": {k: list(v) for k, v in self._duration_buckets.items()},
                "duration_sum": dict(self._duration_sum),
                "duration_count": dict(self._duration_count),
            }

    def render_prometheus(self) -> str:
        """Render current process-local metrics in Prometheus text exposition format 0.0.4."""
        snap = self.snapshot()
        buckets: tuple[float, ...] = snap["buckets"]
        req_total: dict[tuple[str, str], int] = snap["requests_total"]
        req_4xx: dict[tuple[str, str], int] = snap["requests_4xx_total"]
        req_5xx: dict[tuple[str, str], int] = snap["requests_5xx_total"]
        dur_buckets: dict[tuple[str, str], list[int]] = snap["duration_buckets"]
        dur_sum: dict[tuple[str, str], float] = snap["duration_sum"]
        dur_count: dict[tuple[str, str], int] = snap["duration_count"]

        lines: list[str] = [
            "# HELP mip_http_requests_total Total HTTP requests handled by this worker process (process-local).",
            "# TYPE mip_http_requests_total counter",
        ]
        for method, route in sorted(req_total):
            labels = f'method="{_escape_prom_label(method)}",route="{_escape_prom_label(route)}"'
            lines.append(f"mip_http_requests_total{{{labels}}} {req_total[(method, route)]}")

        lines.extend(
            [
                "# HELP mip_http_requests_4xx_total Total HTTP 4xx responses handled by this worker process (process-local).",
                "# TYPE mip_http_requests_4xx_total counter",
            ]
        )
        for method, route in sorted(req_4xx):
            labels = f'method="{_escape_prom_label(method)}",route="{_escape_prom_label(route)}"'
            lines.append(f"mip_http_requests_4xx_total{{{labels}}} {req_4xx[(method, route)]}")

        lines.extend(
            [
                "# HELP mip_http_requests_5xx_total Total HTTP 5xx responses handled by this worker process (process-local).",
                "# TYPE mip_http_requests_5xx_total counter",
            ]
        )
        for method, route in sorted(req_5xx):
            labels = f'method="{_escape_prom_label(method)}",route="{_escape_prom_label(route)}"'
            lines.append(f"mip_http_requests_5xx_total{{{labels}}} {req_5xx[(method, route)]}")

        lines.extend(
            [
                "# HELP mip_http_request_duration_seconds HTTP request latency in seconds (process-local).",
                "# TYPE mip_http_request_duration_seconds histogram",
            ]
        )
        for method, route in sorted(dur_buckets):
            m_esc = _escape_prom_label(method)
            r_esc = _escape_prom_label(route)
            counts = dur_buckets[(method, route)]
            for idx, upper in enumerate(buckets):
                le_str = _format_prom_float(upper)
                lines.append(
                    f'mip_http_request_duration_seconds_bucket{{method="{m_esc}",route="{r_esc}",le="{le_str}"}} {counts[idx]}'
                )
            lines.append(
                f'mip_http_request_duration_seconds_bucket{{method="{m_esc}",route="{r_esc}",le="+Inf"}} {counts[-1]}'
            )
            lines.append(
                f'mip_http_request_duration_seconds_sum{{method="{m_esc}",route="{r_esc}"}} {_format_prom_float(dur_sum[(method, route)])}'
            )
            lines.append(
                f'mip_http_request_duration_seconds_count{{method="{m_esc}",route="{r_esc}"}} {dur_count[(method, route)]}'
            )

        return "\n".join(lines) + "\n"


def compute_sql_fingerprint(statement: str | None) -> str:
    """Return a stable SHA-256 hex digest of a SQL statement without logging raw SQL."""
    raw = statement if isinstance(statement, str) else ""
    return hashlib.sha256(raw.encode("utf-8", errors="replace")).hexdigest()


def attach_slow_query_listener(
    target_engine: Engine,
    *,
    threshold_ms_getter: Callable[[], float] | None = None,
) -> None:
    """Idempotently attach SQLAlchemy cursor timing events to log slow queries safely.

    Never logs raw SQL text or bind parameters; logs duration, SHA-256 fingerprint,
    configured threshold, and active correlation request_id only.
    """
    assert_owned_database(target_engine)
    with _SLOW_QUERY_LISTENER_LOCK:
        if target_engine in _SLOW_QUERY_ATTACHED_ENGINES:
            return
        _SLOW_QUERY_ATTACHED_ENGINES.add(target_engine)

    get_threshold = threshold_ms_getter or resolve_slow_query_threshold_ms

    @event.listens_for(target_engine, "before_cursor_execute")
    def _before_cursor_execute(_conn, _cursor, _statement, _parameters, context, _executemany):
        if context is not None:
            context._mip_query_start_perf = time.perf_counter()

    @event.listens_for(target_engine, "after_cursor_execute")
    def _after_cursor_execute(_conn, _cursor, statement, _parameters, context, _executemany):
        if context is None:
            return
        start = getattr(context, "_mip_query_start_perf", None)
        if start is None:
            return
        try:
            duration_ms = (time.perf_counter() - float(start)) * 1000.0
            threshold_ms = float(get_threshold())
            if threshold_ms >= 0.0 and duration_ms > threshold_ms:
                _db_logger.warning(
                    "Slow database query detected",
                    extra={
                        "request_id": get_request_id() or "-",
                        "duration_ms": round(duration_ms, 2),
                        "sql_fingerprint": compute_sql_fingerprint(statement),
                        "slow_query_threshold_ms": round(threshold_ms, 2),
                    },
                )
        except Exception:
            # Observability must never interrupt database execution.
            return
