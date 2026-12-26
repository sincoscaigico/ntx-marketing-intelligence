"""M6.3B Non-Mutating PostgreSQL Backend Compatibility & Contract Verification Suite.

TEST CLASSIFICATION (explicitly separated from live sandbox E2E tests):
- Unit & static tests: runtime database configuration fail-closed rules, Docker DNS
  support, pool budget math, OpenAPI contract stability, ML v2.0.0 artifact integrity
  & inference, and CLI bootstrap validation.
- Strictly read-only PostgreSQL 16.16 inspection tests (`default_transaction_read_only=on`):
  ORM-to-PG schema parity (32 tables, 0 column diffs, 0 naive TIMESTAMP columns, JSONB,
  NUMERIC, 4 custom sequences) and read-only `EXPLAIN (FORMAT TEXT)` query plan checks.
- ZERO database writes, ZERO schema resets, ZERO `mip_platform` initialization.
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import (  # noqa: E402
    Settings,
    assert_is_safe_test_database_url,
    validate_runtime_database_startup,
)
from app.core.db_safety import (  # noqa: E402
    ENV_ENABLE_DESTRUCTIVE_PG_TESTS,
)
from app.db.base import Base  # noqa: E402
from app.db.session import build_engine, get_db  # noqa: E402
from app.main import create_app  # noqa: E402
import app.models  # noqa: F401, E402
from app.schemas.ml import CampaignPredictionRequest  # noqa: E402
from app.services.ml_service import (  # noqa: E402
    ARTIFACT_DIR,
    BUNDLE_PATH,
    METADATA_PATH,
    MODEL_VERSION,
    load_ml_bundle,
    predict_campaign_outcomes,
)
from tests.helpers.migration_validation import (  # noqa: E402
    EXPECTED_HEAD_APPLICATION_TABLES,
    PROTECTED_FILE_SHA256_BASELINE,
    compute_sha256,
)

pytestmark = pytest.mark.db_safety_guard


# =============================================================================
# B1. Runtime PostgreSQL Configuration, Zero Fallback & Docker DNS Support
# =============================================================================


def test_b1_production_startup_refuses_missing_database_url_without_fallback(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL must be explicitly configured"):
        validate_runtime_database_startup(app_env="production", database_url="")


def test_b1_production_startup_refuses_sqlite_and_placeholder_passwords_and_shared_test_dbs():
    # 1. SQLite refused in production
    with pytest.raises(RuntimeError, match="PostgreSQL runtime database is required"):
        validate_runtime_database_startup(
            app_env="production",
            database_url="sqlite:///backend/platform.db",
        )

    # 2. Placeholder password refused in production
    with pytest.raises(RuntimeError, match="empty or placeholder password"):
        validate_runtime_database_startup(
            app_env="production",
            database_url="postgresql+psycopg://mip_app_user:CHANGE_ME_DEV_PASSWORD@postgres:5432/mip_platform",
        )

    # 3. Shared test databases refused in production
    for shared_db in ("mip_platform_test", "mip_platform_upgrade_test", "mip_platform_migration_test"):
        with pytest.raises(RuntimeError, match="refuses shared test database target"):
            validate_runtime_database_startup(
                app_env="production",
                database_url=f"postgresql+psycopg://mip_app_user:StrongProdPass99!@postgres:5432/{shared_db}",
            )


def test_b1_docker_dns_runtime_url_supported_and_credentials_redacted():
    secret = "UltraSecretDockerProdPass!2026"
    meta = validate_runtime_database_startup(
        app_env="production",
        database_url=f"postgresql+psycopg://mip_app_user:{secret}@postgres:5432/mip_platform",
    )
    assert meta["app_env"] == "production"
    assert meta["configured_explicitly"] == "true"
    assert meta["dialect"] == "postgresql+psycopg"
    assert meta["host"] == "postgres"
    assert meta["port"] == 5432
    assert meta["database"] == "mip_platform"
    assert secret not in str(meta["redacted_url"])
    assert secret not in repr(meta)


def test_e1_sqlalchemy_pool_budget_and_connect_timeout_within_pg_limits():
    s = Settings()
    per_worker_max = s.mip_db_pool_size + s.mip_db_max_overflow
    four_workers_total = 4 * per_worker_max
    # PostgreSQL 16.16 max_connections=100, superuser_reserved_connections=3 -> 97 available
    assert per_worker_max == 20
    assert four_workers_total <= 97
    assert s.mip_db_connect_timeout >= 1
    assert s.mip_db_pool_timeout >= 1
    assert s.mip_db_pool_recycle >= 60

    eng = build_engine(
        "postgresql+psycopg://mip_app_user:StrongPass!@postgres:5432/mip_platform",
        require_postgresql=True,
    )
    try:
        assert eng.dialect.name == "postgresql"
        assert eng.pool.size() == s.mip_db_pool_size
    finally:
        eng.dispose()


# =============================================================================
# B2 / B3. Read-Only PostgreSQL 16.16 ORM Parity & EXPLAIN Plan Verification
# =============================================================================


@pytest.mark.live_pg
def test_b2_readonly_live_pg_orm_schema_parity_and_explain_plans():
    """Strictly READ-ONLY live PG 16.16 verification (`default_transaction_read_only=on`)."""
    s = Settings()
    safe_url = assert_is_safe_test_database_url(s.mip_test_database_url, require_postgresql=True)
    eng = create_engine(
        safe_url,
        connect_args={"options": "-c default_transaction_read_only=on -c timezone=UTC"},
    )
    try:
        with eng.connect() as conn:
            assert conn.scalar(text("SHOW transaction_read_only")) == "on"
            assert conn.scalar(text("SHOW TIME ZONE")) == "UTC"
            assert conn.scalar(text("SELECT version_num FROM alembic_version LIMIT 1")) == "0005_m6_1c_database_hardening"

            # Exact 32 application tables match Base.metadata
            pg_tables = {
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema='public' AND table_type='BASE TABLE' AND table_name <> 'alembic_version'"
                    )
                ).fetchall()
            }
            assert pg_tables == set(Base.metadata.tables.keys())
            assert pg_tables == set(EXPECTED_HEAD_APPLICATION_TABLES)

            # Exact column parity across all 32 tables & zero naive TIMESTAMP columns
            rows = conn.execute(
                text(
                    "SELECT table_name, column_name, data_type "
                    "FROM information_schema.columns "
                    "WHERE table_schema='public' AND table_name <> 'alembic_version'"
                )
            ).fetchall()
            pg_cols: dict[str, set[str]] = {}
            naive_ts: list[tuple[str, str]] = []
            for tname, cname, dtype in rows:
                pg_cols.setdefault(tname, set()).add(cname)
                if dtype == "timestamp without time zone":
                    naive_ts.append((tname, cname))
            assert naive_ts == []
            for tname, tbl in Base.metadata.tables.items():
                assert pg_cols[tname] == set(tbl.columns.keys()), f"Column mismatch on {tname}"

            # 4 custom PostgreSQL sequences for concurrency-safe code generation
            seqs = {
                r[0]
                for r in conn.execute(
                    text("SELECT sequence_name FROM information_schema.sequences WHERE sequence_schema='public'")
                ).fetchall()
            }
            for req_seq in (
                "seq_crm_account_code",
                "seq_crm_lead_code",
                "seq_consultation_request_code",
                "seq_contact_inquiry_code",
            ):
                assert req_seq in seqs

            # Non-executing EXPLAIN (FORMAT TEXT) plans for critical queries (zero writes)
            explain_queries = (
                "SELECT id, email, role_code FROM users WHERE email = 'admin@mip.vn'",
                "SELECT id, lead_code FROM leads WHERE lead_owner_employee_id = 1 AND is_archived = FALSE ORDER BY created_at DESC LIMIT 20",
                "SELECT c.campaign_id, SUM(m.spend), SUM(m.conversions), AVG(m.ctr) FROM campaigns c JOIN campaign_weekly_metrics m ON m.campaign_id_ref = c.id WHERE c.dataset_import_id = 1 GROUP BY c.campaign_id",
                "SELECT id, model_version FROM model_runs WHERE is_active_runtime = TRUE LIMIT 1",
                "SELECT id, action, created_at FROM audit_logs ORDER BY created_at DESC LIMIT 50",
            )
            for q in explain_queries:
                plan_lines = [r[0] for r in conn.execute(text(f"EXPLAIN (FORMAT TEXT) {q}")).fetchall()]
                assert len(plan_lines) >= 1
    finally:
        eng.dispose()


# =============================================================================
# B4. FastAPI Startup, Health Probes & OpenAPI Contract Stability
# =============================================================================


def test_b4_health_probes_liveness_vs_readiness_and_openapi_contracts():
    test_app = create_app(app_env="testing", enable_api_docs=True)

    # 1. Verify OpenAPI preserves core endpoint inventory (>= 95 paths)
    schema = test_app.openapi()
    paths = set(schema["paths"].keys())
    assert len(paths) >= 95
    required_paths = {
        "/",
        "/health",
        "/health/live",
        "/health/ready",
        "/api/v1/auth/login",
        "/api/v1/auth/refresh",
        "/api/v1/auth/logout",
        "/api/v1/auth/change-password",
        "/api/v1/crm/leads",
        "/api/v1/crm/accounts",
        "/api/v1/crm/consultation-requests",
        "/api/v1/crm/contact-inquiries",
        "/api/v1/public/consultation-requests",
        "/api/v1/public/contact-inquiries",
        "/api/v1/datasets",
        "/api/v1/datasets/import",
        "/api/v1/analytics/summary",
        "/api/v1/analytics/segmentation",
        "/api/v1/ml/predict",
        "/api/v1/ml/explainability",
        "/api/v1/ml/registry",
        "/api/v1/decision-support/what-if",
        "/api/v1/decision-support/recommendations",
        "/api/v1/admin/audit-logs",
    }
    assert required_paths.issubset(paths)

    # 2. Broken DB dependency -> /health/live stays 200, /health/ready & /health return 503
    class _BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise OperationalError("SELECT 1", {}, Exception("simulated db down"))

    def _override_broken_db():
        yield _BrokenSession()

    test_app.dependency_overrides[get_db] = _override_broken_db
    with TestClient(test_app) as client:
        r_live = client.get("/health/live")
        assert r_live.status_code == 200
        assert r_live.json()["status"] == "alive"

        r_ready = client.get("/health/ready")
        assert r_ready.status_code == 503
        assert r_ready.json()["status"] == "not_ready"
        assert r_ready.json()["database"] == "disconnected"

        r_health = client.get("/health")
        assert r_health.status_code == 503
        assert r_health.json()["status"] == "unhealthy"

    # 3. Connected DB without alembic_version -> /health returns 200, /health/ready returns 503
    class _UnmigratedSession:
        def execute(self, stmt, *_args, **_kwargs):
            sql = str(stmt)
            if "alembic_version" in sql:
                raise OperationalError(sql, {}, Exception("relation alembic_version does not exist"))

            class _Res:
                def scalar(self):
                    return 1

            return _Res()

    def _override_unmigrated_db():
        yield _UnmigratedSession()

    test_app.dependency_overrides[get_db] = _override_unmigrated_db
    with TestClient(test_app) as client:
        r_ready = client.get("/health/ready")
        assert r_ready.status_code == 503
        assert r_ready.json()["database"] == "connected"
        assert r_ready.json()["schema_initialized"] is False


# =============================================================================
# C7. Active ML Model v2.0.0 Loading, Inference & Protected Artifact Integrity
# =============================================================================


def test_c7_active_ml_v2_artifact_resolution_inference_and_ood_warning():
    assert MODEL_VERSION == "2.0.0"
    assert ARTIFACT_DIR.is_dir()
    assert BUNDLE_PATH.is_file()
    assert METADATA_PATH.is_file()

    bundle = load_ml_bundle()
    assert bundle["metadata"]["model_version"] == "2.0.0"

    # In-distribution prediction
    req_in = CampaignPredictionRequest(
        funnel="BOFU",
        retargeting="Dynamic",
        audience="Lookalike_1%",
        creative="High",
        spend=300.0,
        audience_size=1200,
    )
    res_in = predict_campaign_outcomes(req_in)
    assert res_in["model_info"]["model_version"] == "2.0.0"
    assert res_in["predictions"]["predicted_conversions"] >= 0
    assert res_in["predictions"]["predicted_roas"] >= 0

    # Extreme spend -> OOD / extrapolation warning surfaced honestly
    req_ood = CampaignPredictionRequest(
        funnel="BOFU",
        retargeting="Dynamic",
        audience="Lookalike_1%",
        creative="High",
        spend=50000.0,
        audience_size=1200,
    )
    res_ood = predict_campaign_outcomes(req_ood)
    assert res_ood["model_info"]["model_version"] == "2.0.0"
    assert len(res_ood.get("warnings", [])) >= 1 or res_ood.get("reliability_diagnostics", {}).get("is_out_of_distribution") is True

    # All 11 protected files remain SHA-256 identical
    for path, expected_hash in PROTECTED_FILE_SHA256_BASELINE.items():
        assert compute_sha256(path) == expected_hash


# =============================================================================
# D / H. M6.3B Sandbox Acceptance Suite Fails Closed Without Authorization
# =============================================================================


def test_h_m6_3b_sandbox_acceptance_suite_fails_closed_without_opt_in():
    """Verify invoking the new M6.3B live PostgreSQL E2E suite directly without opt-in fails closed."""
    clean_env = os.environ.copy()
    clean_env.pop(ENV_ENABLE_DESTRUCTIVE_PG_TESTS, None)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/test_m6_3b_postgresql_backend_acceptance.py",
            "-q",
            "--tb=short",
            "-x",
        ],
        cwd=str(PROJECT_ROOT),
        env=clean_env,
        capture_output=True,
        text=True,
        check=False,
    )
    combined = proc.stdout + proc.stderr
    assert proc.returncode != 0
    assert "SAFETY GUARD BLOCKED (pytest_runtest_setup)" in combined
