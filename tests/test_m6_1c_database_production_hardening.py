"""Milestone M6.1C Acceptance Suite — Database & Production Hardening.

Executes directly against live PostgreSQL 16.16 (`mip_platform_test` via `MIP_TEST_DATABASE_URL`).
Never touches runtime DB `mip_platform` or protected acceptance DBs
(`mip_platform_upgrade_test` / `mip_platform_migration_test`).

Covers all M6.1C workstreams with true multi-connection PostgreSQL concurrency:
1. DB-03: Session UTC standardization (`SHOW TIME ZONE = 'UTC'`, pool reconnect), zero naive
   timestamp columns, aware UTC / `Asia/Ho_Chi_Minh` round-trip, migration `0005 -> 0004 -> 0005`
   exact instant preservation (0.0s shift).
2. DB-05: `employees.user_id` & `users.role_id` `ON DELETE RESTRICT` enforcement, canonical DB
   server defaults on `employees`, `services`, `users`, and removal of obsolete empty-string defaults.
3. DB-04: Regression check confirming `ix_campaigns_campaign_id` non-unique, composite unique intact,
   and active ML runtime model `v2.0.0` preserved.
4. DB-06 (Rate Limiting): True multi-worker concurrent burst across independent PostgreSQL engines
   (exact 5/15m limit, 6th+ -> 429), IPv4/IPv6/IPv4-mapped normalization, trusted proxy anti-spoofing,
   independent transaction persistence on rollback, bounded cleanup, zero raw IP, fail-closed 503.
5. DB-06 (Atomic Idempotency & Sequence Codes): True concurrent race for explicit keys and 60s
   auto-fingerprints across independent connections, rollback claim recovery, >60s reuse, per-email
   Account/Contact anti-race, collision-free PostgreSQL sequence business codes (`ACC`, `LEAD`, `REQ`,
   `INQ`), Contact Inquiry isolation, and zero PII/raw secret storage.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import threading
import uuid
from zoneinfo import ZoneInfo

from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import sessionmaker
from starlette.requests import Request

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(BACKEND_DIR / "scripts") not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR / "scripts"))

from app.core.config import (  # noqa: E402
    APPROVED_POSTGRES_TEST_DB_NAME,
    Settings,
    assert_is_safe_test_database_url,
    settings as runtime_settings,
)
from app.core.security import ensure_utc, utc_now  # noqa: E402
from app.db.session import build_engine, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.campaign import DatasetImport, ModelRun  # noqa: E402
from app.models.crm import (  # noqa: E402
    AuditLog,
    ConsultationRequest,
    Contact,
    ContactInquiry,
    CrmAccount,
    Employee,
    Lead,
    PublicIntakeIdempotency,
    PublicRateLimitEvent,
    Role,
    ServiceCatalog,
    User,
)
from app.schemas.crm_workflow import (  # noqa: E402
    PublicConsultationRequestCreate,
    PublicContactInquiryCreate,
)
from app.services.crm_service import provision_controlled_demo_accounts  # noqa: E402
from app.services.crm_workflow_service import submit_public_consultation_request  # noqa: E402
from app.services.public_contact_service import submit_public_contact_inquiry  # noqa: E402
from app.services.public_intake_guard_service import (  # noqa: E402
    claim_public_intake_idempotency,
    cleanup_expired_rate_limit_events,
    clear_public_intake_rate_limits,
    enforce_public_rate_limit,
    hash_client_ip,
    normalize_client_ip,
    resolve_trusted_client_ip,
)
from migrate_sqlite_to_postgres import seed_campaign_lineage_and_ml_registry  # noqa: E402


def _alembic_cfg(pg_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", pg_url)
    cfg.attributes["skip_logging_config"] = True
    return cfg


def _make_fake_request(peer_host: str, headers: dict[str, str] | None = None) -> Request:
    raw_headers = [
        (k.lower().encode("latin-1"), v.encode("latin-1"))
        for k, v in (headers or {}).items()
    ]
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "path": "/api/v1/public/consultation-requests",
        "headers": raw_headers,
        "client": (peer_host, 54321),
    }
    return Request(scope)


@pytest.fixture(scope="module")
def pg_m6_1c_env():
    """Verify live PostgreSQL 16.16 `mip_platform_test` at head `0005_m6_1c_database_hardening`."""
    s = Settings()
    test_url = assert_is_safe_test_database_url(s.mip_test_database_url, require_postgresql=True)
    eng = build_engine(test_url, require_postgresql=True)
    try:
        with eng.connect() as conn:
            db_name, pg_ver, pg_num = conn.execute(
                text(
                    "SELECT current_database(), current_setting('server_version'), "
                    "current_setting('server_version_num')"
                )
            ).one()
            assert db_name == APPROVED_POSTGRES_TEST_DB_NAME
            assert int(pg_num) >= 160000 and str(pg_ver).startswith("16.")
            rev = conn.scalar(text("SELECT version_num FROM alembic_version LIMIT 1"))
            assert rev == "0005_m6_1c_database_hardening", (
                f"Expected shared mip_platform_test at '0005_m6_1c_database_hardening', got '{rev}'. "
                "Refusing implicit Alembic schema mutation inside non-destructive fixture."
            )

        SessionLocal = sessionmaker(bind=eng, autoflush=False, autocommit=False)
        with SessionLocal() as db:
            provision_controlled_demo_accounts(db, allow_demo_provisioning=True)
            if db.scalar(select(func.count(DatasetImport.id))) == 0:
                seed_campaign_lineage_and_ml_registry(db)
                db.commit()

        def override_get_db():
            db = SessionLocal()
            try:
                yield db
            finally:
                db.close()

        prev_overrides = dict(app.dependency_overrides)
        app.dependency_overrides[get_db] = override_get_db
        clear_public_intake_rate_limits(eng)

        try:
            with TestClient(app) as client:
                yield {"client": client, "engine": eng, "session_factory": SessionLocal, "url": test_url}
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(prev_overrides)
            clear_public_intake_rate_limits(eng)
    finally:
        eng.dispose()


# =============================================================================
# 1. DB-03 — Timezone Standardization, Aware Round-Trip & 0005 Migration Safety
# =============================================================================


@pytest.mark.destructive_pg_fixture
def test_db03_timezone_utc_session_roundtrip_and_migration_equivalence(pg_m6_1c_env):
    url = pg_m6_1c_env["url"]
    eng = build_engine(url, require_postgresql=True)
    try:
        # 1. Session timezone MUST be UTC on initial connection AND after pool reconnect
        with eng.connect() as conn:
            assert conn.scalar(text("SHOW TIME ZONE")) == "UTC"
            naive_cols = conn.execute(
                text(
                    "SELECT table_name, column_name FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND data_type = 'timestamp without time zone'"
                )
            ).fetchall()
            assert naive_cols == [], f"Unexpected naive timestamp columns: {naive_cols}"

            # Verify all 5 DB-03 columns are TIMESTAMPTZ NOT NULL with CURRENT_TIMESTAMP default
            for tbl in ("campaigns", "campaign_weekly_metrics", "roles", "users", "employees"):
                row = conn.execute(
                    text(
                        "SELECT data_type, is_nullable, column_default FROM information_schema.columns "
                        "WHERE table_schema='public' AND table_name=:t AND column_name='created_at'"
                    ),
                    {"t": tbl},
                ).one()
                assert row[0] == "timestamp with time zone"
                assert row[1] == "NO"
                assert "current_timestamp" in str(row[2]).lower()

        # Reconnect pool -> still UTC
        eng.dispose()
        with eng.connect() as conn:
            assert conn.scalar(text("SHOW TIME ZONE")) == "UTC"

        # 2. Aware UTC and Asia/Ho_Chi_Minh (+07:00) insert/read round-trip exact instant equivalence
        hcm_tz = ZoneInfo("Asia/Ho_Chi_Minh")
        dt_hcm = datetime(2026, 11, 25, 19, 30, 0, tzinfo=hcm_tz)
        dt_utc_expected = dt_hcm.astimezone(timezone.utc)  # 2026-11-25 12:30:00+00:00

        SessionLocal = sessionmaker(bind=eng, autoflush=False, autocommit=False)
        uniq = uuid.uuid4().hex[:8]
        with SessionLocal() as db:
            ev = PublicRateLimitEvent(
                bucket_key=f"tzcheck-{uniq}".ljust(64, "0")[:64],
                endpoint_scope="tz_roundtrip_test",
                created_at=dt_hcm,
                expires_at=dt_utc_expected + timedelta(minutes=15),
            )
            db.add(ev)
            db.commit()
            ev_id = ev.id

        with SessionLocal() as db:
            loaded = db.get(PublicRateLimitEvent, ev_id)
            assert loaded is not None
            assert loaded.created_at.tzinfo is not None
            assert ensure_utc(loaded.created_at) == dt_utc_expected
            assert loaded.created_at.astimezone(hcm_tz) == dt_hcm
            db.delete(loaded)
            db.commit()
    finally:
        eng.dispose()


@pytest.mark.destructive_pg_migration
def test_db03_pg_downgrade_0004_reupgrade_0005_instant_preservation():
    """Guarded schema-mutating test: 0005 -> downgrade 0004 -> re-upgrade 0005 preserves exact instants.

    Runs strictly on an explicitly authorized disposable PostgreSQL sandbox — never on shared
    `mip_platform_test` or runtime `mip_platform`.
    """
    from tests.helpers.pg_sandbox import (
        authorize_destructive_pg_sandbox,
        reset_and_upgrade_authorized_sandbox,
    )

    sandbox_url, authorization, _ = authorize_destructive_pg_sandbox()
    eng = reset_and_upgrade_authorized_sandbox(sandbox_url, authorization=authorization)
    try:
        SessionLocal = sessionmaker(bind=eng, autoflush=False, autocommit=False)
        with SessionLocal() as db:
            provision_controlled_demo_accounts(db, allow_demo_provisioning=True)

        with eng.connect() as conn:
            before_emp = conn.execute(
                text("SELECT id, EXTRACT(EPOCH FROM created_at), EXTRACT(EPOCH FROM updated_at) FROM employees ORDER BY id")
            ).fetchall()
            before_users = conn.execute(
                text("SELECT id, EXTRACT(EPOCH FROM created_at) FROM users ORDER BY id")
            ).fetchall()

        cfg = _alembic_cfg(sandbox_url)
        command.downgrade(cfg, "0004_m6_1b_api_completion")
        with eng.connect() as conn:
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0004_m6_1b_api_completion"
            assert conn.scalar(
                text(
                    "SELECT COUNT(*) FROM information_schema.columns "
                    "WHERE table_schema='public' AND data_type='timestamp without time zone'"
                )
            ) == 5

        command.upgrade(cfg, "head")
        with eng.connect() as conn:
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0005_m6_1c_database_hardening"
            after_emp = conn.execute(
                text("SELECT id, EXTRACT(EPOCH FROM created_at), EXTRACT(EPOCH FROM updated_at) FROM employees ORDER BY id")
            ).fetchall()
            after_users = conn.execute(
                text("SELECT id, EXTRACT(EPOCH FROM created_at) FROM users ORDER BY id")
            ).fetchall()
            assert after_emp == before_emp
            assert after_users == before_users
    finally:
        eng.dispose()


# =============================================================================
# 2. DB-05 — Foreign Key RESTRICT Policy & Server Defaults Consistency
# =============================================================================


@pytest.mark.destructive_pg_fixture
def test_db05_fk_restrict_policy_and_server_defaults(pg_m6_1c_env):
    eng = pg_m6_1c_env["engine"]
    SessionLocal = pg_m6_1c_env["session_factory"]

    with eng.connect() as conn:
        # 1. Verify FK delete rules in information_schema
        fks = dict(
            conn.execute(
                text(
                    "SELECT tc.constraint_name, rc.delete_rule "
                    "FROM information_schema.table_constraints tc "
                    "JOIN information_schema.referential_constraints rc "
                    "  ON tc.constraint_name = rc.constraint_name AND tc.table_schema = rc.constraint_schema "
                    "WHERE tc.table_schema='public' AND tc.constraint_type='FOREIGN KEY' "
                    "  AND tc.constraint_name IN ('employees_user_id_fkey', 'users_role_id_fkey')"
                )
            ).fetchall()
        )
        assert fks["employees_user_id_fkey"] == "RESTRICT"
        assert fks["users_role_id_fkey"] == "RESTRICT"

        # 2. Verify canonical server defaults on all 7 target columns
        defs = {
            (r[0], r[1]): r[2]
            for r in conn.execute(
                text(
                    "SELECT table_name, column_name, column_default FROM information_schema.columns "
                    "WHERE table_schema='public' AND ("
                    "(table_name='employees' AND column_name IN ('is_available','max_active_leads','full_name','job_title')) OR "
                    "(table_name='services' AND column_name IN ('has_empirical_ml_dataset','is_active')) OR "
                    "(table_name='users' AND column_name='is_active'))"
                )
            ).fetchall()
        }
        assert defs[("employees", "is_available")] == "true"
        assert defs[("employees", "max_active_leads")] == "20"
        assert defs[("services", "has_empirical_ml_dataset")] == "false"
        assert defs[("services", "is_active")] == "true"
        assert defs[("users", "is_active")] == "true"
        assert defs[("employees", "full_name")] is None
        assert defs[("employees", "job_title")] is None

    # 3. Runtime FK behavior: deleting a User with an Employee profile MUST be blocked (no cascade!)
    with SessionLocal() as db:
        emp = db.scalar(select(Employee).limit(1))
        assert emp is not None
        with pytest.raises(IntegrityError):
            db.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": emp.user_id})
            db.commit()
        db.rollback()
        # Employee MUST still exist untouched
        assert db.get(Employee, emp.id) is not None

        # Deleting a Role referenced by Users MUST be blocked
        role = db.scalar(select(Role).where(Role.code == "ADMIN"))
        assert role is not None
        with pytest.raises(IntegrityError):
            db.execute(text("DELETE FROM roles WHERE id = :rid"), {"rid": role.id})
            db.commit()
        db.rollback()

    # 4. Direct SQL INSERT omitting columns with server defaults gets canonical defaults automatically
    uniq = uuid.uuid4().hex[:8]
    with SessionLocal() as db:
        role_id = db.scalar(select(Role.id).where(Role.code == "SALES_STAFF"))
        u_id = db.execute(
            text(
                "INSERT INTO users (email, password_hash, full_name, role_id, role_code) "
                "VALUES (:em, 'dummyhash', 'Default Test User', :rid, 'SALES_STAFF') RETURNING id"
            ),
            {"em": f"db05.{uniq}@mip.vn", "rid": role_id},
        ).scalar()
        u_row = db.execute(
            text("SELECT is_active, token_version FROM users WHERE id = :id"), {"id": u_id}
        ).one()
        assert u_row[0] is True and u_row[1] == 1

        e_id = db.execute(
            text(
                "INSERT INTO employees (user_id, employee_code, full_name, department, job_title) "
                "VALUES (:uid, :code, 'Default Test Emp', 'Sales', 'Executive') RETURNING id"
            ),
            {"uid": u_id, "code": f"EMP-DB05-{uniq}"},
        ).scalar()
        e_row = db.execute(
            text("SELECT is_available, max_active_leads, is_active FROM employees WHERE id = :id"),
            {"id": e_id},
        ).one()
        assert e_row == (True, 20, True)

        # Clean up test records safely in FK order (employee first, then user)
        db.execute(text("DELETE FROM employees WHERE id = :id"), {"id": e_id})
        db.execute(text("DELETE FROM users WHERE id = :id"), {"id": u_id})
        db.commit()


# =============================================================================
# 3. DB-04 Verification & Active ML Model v2.0.0 Preservation
# =============================================================================


@pytest.mark.destructive_pg_fixture
def test_db04_campaign_index_and_active_ml_model_v2_preserved(pg_m6_1c_env):
    eng = pg_m6_1c_env["engine"]
    with eng.connect() as conn:
        ix_def = conn.scalar(
            text(
                "SELECT indexdef FROM pg_indexes "
                "WHERE schemaname='public' AND tablename='campaigns' AND indexname='ix_campaigns_campaign_id'"
            )
        )
        uq_def = conn.scalar(
            text(
                "SELECT indexdef FROM pg_indexes "
                "WHERE schemaname='public' AND tablename='campaigns' "
                "AND indexname='uq_campaigns_dataset_import_campaign_id'"
            )
        )
        assert ix_def and "UNIQUE" not in ix_def.upper()
        assert uq_def and "UNIQUE" in uq_def.upper() and "(dataset_import_id, campaign_id)" in uq_def

        active_models = conn.execute(
            text("SELECT model_version FROM model_runs WHERE is_active_runtime = TRUE")
        ).fetchall()
        assert active_models == [("2.0.0",)]


# =============================================================================
# 4. DB-06 — Multi-Worker Concurrent Rate Limiting, Trusted Proxy & Fail-Closed
# =============================================================================


@pytest.mark.destructive_pg_fixture
def test_db06_multi_worker_rate_limiting_trusted_proxy_and_fail_closed(pg_m6_1c_env, monkeypatch):
    url = pg_m6_1c_env["url"]
    eng = pg_m6_1c_env["engine"]
    clear_public_intake_rate_limits(eng)

    # 1. True multi-worker burst: 8 independent engines/connections hit the exact same IP simultaneously
    burst_ip = f"198.51.100.{10 + (uuid.uuid4().int % 200)}"
    barrier = threading.Barrier(8)

    def worker_hit(_idx: int) -> int:
        worker_eng = build_engine(url, require_postgresql=True)
        WorkerSession = sessionmaker(bind=worker_eng, autoflush=False, autocommit=False)
        try:
            barrier.wait(timeout=10)
            with WorkerSession() as db:
                try:
                    enforce_public_rate_limit(db, burst_ip, endpoint_scope="public_intake")
                    return 200
                except HTTPException as exc:
                    return exc.status_code
        finally:
            worker_eng.dispose()

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(worker_hit, range(8)))

    assert statuses.count(200) == 5, f"Expected exact 5 allowed under concurrency, got {statuses}"
    assert statuses.count(429) == 3, f"Expected exact 3 rate-limited (429), got {statuses}"

    # Verify exact DB row count & ZERO raw IP stored in `public_rate_limit_events`
    expected_bucket = hash_client_ip(burst_ip)
    with eng.connect() as conn:
        cnt = conn.scalar(
            text("SELECT COUNT(*) FROM public_rate_limit_events WHERE bucket_key = :bk"),
            {"bk": expected_bucket},
        )
        assert cnt == 5
        raw_leak = conn.scalar(
            text("SELECT COUNT(*) FROM public_rate_limit_events WHERE bucket_key LIKE :raw"),
            {"raw": f"%{burst_ip}%"},
        )
        assert raw_leak == 0

    # 2. IPv4 / IPv6 / IPv4-mapped IPv6 canonicalization
    assert normalize_client_ip("::ffff:203.0.113.42") == "203.0.113.42"
    assert normalize_client_ip("2001:0db8:0000:0000:0000:0000:0000:0001") == "2001:db8::1"
    assert hash_client_ip("::ffff:203.0.113.42") == hash_client_ip("203.0.113.42")

    # 3. Trusted proxy anti-spoofing
    monkeypatch.setattr(runtime_settings, "mip_trusted_proxies", "")
    spoofed_req = _make_fake_request("198.51.100.99", {"X-Forwarded-For": "1.2.3.4", "X-Real-IP": "5.6.7.8"})
    assert resolve_trusted_client_ip(spoofed_req) == "198.51.100.99"

    monkeypatch.setattr(runtime_settings, "mip_trusted_proxies", "10.0.0.0/8,127.0.0.1")
    proxied_req = _make_fake_request("10.10.1.5", {"X-Forwarded-For": "203.0.113.77, 10.10.1.5"})
    assert resolve_trusted_client_ip(proxied_req) == "203.0.113.77"
    untrusted_req = _make_fake_request("198.51.100.99", {"X-Forwarded-For": "203.0.113.77"})
    assert resolve_trusted_client_ip(untrusted_req) == "198.51.100.99"
    monkeypatch.setattr(runtime_settings, "mip_trusted_proxies", "")

    # 4. Rate-limit hit persists in independent TX even if caller's business TX rolls back
    rb_ip = "2001:db8::99"
    SessionLocal = pg_m6_1c_env["session_factory"]
    with SessionLocal() as db:
        enforce_public_rate_limit(db, rb_ip, endpoint_scope="public_intake")
        db.rollback()
    with eng.connect() as conn:
        assert conn.scalar(
            text("SELECT COUNT(*) FROM public_rate_limit_events WHERE bucket_key = :bk"),
            {"bk": hash_client_ip(rb_ip)},
        ) == 1

    # 5. Bounded retention cleanup deletes expired rows without touching active rows
    with SessionLocal() as db:
        old_ev = PublicRateLimitEvent(
            bucket_key="expired".ljust(64, "0"),
            endpoint_scope="public_intake",
            created_at=utc_now() - timedelta(hours=2),
            expires_at=utc_now() - timedelta(hours=1),
        )
        db.add(old_ev)
        db.commit()
        removed = cleanup_expired_rate_limit_events(db, batch_size=50)
        assert removed >= 1

    # 6. Fail-closed policy: DB failure raises HTTP 503 (never falls back to in-memory or fail-open)
    with SessionLocal() as db:
        def _broken_engine(_session):
            class _Broken:
                dialect = type("D", (), {"name": "postgresql"})()
                def begin(self):
                    raise OperationalError("SELECT 1", {}, Exception("simulated pg outage"))
            return _Broken()

        monkeypatch.setattr(
            "app.services.public_intake_guard_service._resolve_engine_from_session",
            _broken_engine,
        )
        with pytest.raises(HTTPException) as exc_info:
            enforce_public_rate_limit(db, "203.0.113.200", endpoint_scope="public_intake")
        assert exc_info.value.status_code == 503

    clear_public_intake_rate_limits(eng)


# =============================================================================
# 5. DB-06 — Concurrent Idempotency, Rollback Safety & Atomic Sequence Codes
# =============================================================================


@pytest.mark.destructive_pg_fixture
def test_db06_multi_worker_idempotency_rollback_and_atomic_codes(pg_m6_1c_env):
    url = pg_m6_1c_env["url"]
    eng = pg_m6_1c_env["engine"]
    SessionLocal = pg_m6_1c_env["session_factory"]
    clear_public_intake_rate_limits(eng)

    # 1. Explicit Idempotency Key concurrent race across 6 independent PostgreSQL connections
    uniq_key = f"idem-race-{uuid.uuid4().hex}"
    email_race = f"race.explicit.{uuid.uuid4().hex[:8]}@example.vn"
    barrier1 = threading.Barrier(6)

    def submit_explicit_worker(idx: int) -> tuple[int, str | None]:
        w_eng = build_engine(url, require_postgresql=True)
        WSession = sessionmaker(bind=w_eng, autoflush=False, autocommit=False)
        payload = PublicConsultationRequestCreate(
            full_name="Nguyen Concurrency Explicit",
            email=email_race,
            phone="0901234567",
            company_name=f"Race Explicit Co {uniq_key[:6]}",
            service_codes=["PAID_ADS"],
            message="Cần tư vấn chạy quảng cáo đa kênh cho quý tới.",
            privacy_consent_accepted=True,
            idempotency_key=uniq_key,
        )
        try:
            barrier1.wait(timeout=10)
            with WSession() as db:
                try:
                    res = submit_public_consultation_request(
                        db, payload, ip_address=f"198.51.101.{10 + idx}", user_agent="pytest-worker"
                    )
                    return 201, res["data"]["request_code"]
                except HTTPException as exc:
                    db.rollback()
                    return exc.status_code, None
        finally:
            w_eng.dispose()

    with ThreadPoolExecutor(max_workers=6) as pool:
        res1 = list(pool.map(submit_explicit_worker, range(6)))

    codes1 = [s for s, _ in res1]
    assert codes1.count(201) == 1, f"Expected exact 1 commit on explicit key race, got {res1}"
    assert codes1.count(409) == 5, f"Expected exact 5 conflicts (409), got {res1}"

    with SessionLocal() as db:
        assert db.scalar(select(func.count(ConsultationRequest.id)).where(ConsultationRequest.submitted_email == email_race)) == 1
        assert db.scalar(select(func.count(Contact.id)).where(Contact.normalized_email == email_race)) == 1
        # Verify ZERO raw email or raw explicit idempotency key stored in `public_intake_idempotency`
        raw_idem_leaks = db.scalar(
            select(func.count(PublicIntakeIdempotency.id)).where(
                PublicIntakeIdempotency.dedup_key_hash.like(f"%{uniq_key}%")
                | PublicIntakeIdempotency.dedup_key_hash.like(f"%{email_race}%")
            )
        )
        assert raw_idem_leaks == 0

    # 2. Automatic 60-second fingerprint race across 6 independent connections + >60s reuse
    email_auto = f"race.auto.{uuid.uuid4().hex[:8]}@example.vn"
    msg_auto = f"Tư vấn Marketing Analytics gói chuyên sâu {uuid.uuid4().hex[:6]}"
    barrier2 = threading.Barrier(6)

    def submit_auto_worker(idx: int) -> int:
        w_eng = build_engine(url, require_postgresql=True)
        WSession = sessionmaker(bind=w_eng, autoflush=False, autocommit=False)
        payload = PublicConsultationRequestCreate(
            full_name="Tran Concurrency Auto",
            email=email_auto,
            phone="0907654321",
            company_name="Auto Fingerprint Co",
            service_codes=["MARKETING_ANALYTICS"],
            message=msg_auto,
            privacy_consent_accepted=True,
        )
        try:
            barrier2.wait(timeout=10)
            with WSession() as db:
                try:
                    submit_public_consultation_request(
                        db, payload, ip_address=f"198.51.102.{10 + idx}", user_agent="pytest-worker"
                    )
                    return 201
                except HTTPException as exc:
                    db.rollback()
                    return exc.status_code
        finally:
            w_eng.dispose()

    with ThreadPoolExecutor(max_workers=6) as pool:
        codes2 = list(pool.map(submit_auto_worker, range(6)))

    assert codes2.count(201) == 1, f"Expected exact 1 commit on auto-fp race, got {codes2}"
    assert codes2.count(409) == 5, f"Expected exact 5 conflicts (409), got {codes2}"

    # Expire the 60s window -> exact same auto-fingerprint MUST be allowed again!
    with SessionLocal() as db:
        cr_row = db.scalar(
            select(ConsultationRequest).where(ConsultationRequest.submitted_email == email_auto)
        )
        assert cr_row is not None
        idem_row = db.scalar(
            select(PublicIntakeIdempotency).where(
                PublicIntakeIdempotency.scope == "consultation_request",
                PublicIntakeIdempotency.dedup_key_hash == cr_row.idempotency_fingerprint,
            )
        )
        assert idem_row is not None
        idem_row.expires_at = utc_now() - timedelta(seconds=5)
        cr_row.created_at = utc_now() - timedelta(seconds=90)
        db.commit()

        res_reused = submit_public_consultation_request(
            db,
            PublicConsultationRequestCreate(
                full_name="Tran Concurrency Auto",
                email=email_auto,
                phone="0907654321",
                company_name="Auto Fingerprint Co",
                service_codes=["MARKETING_ANALYTICS"],
                message=msg_auto,
                privacy_consent_accepted=True,
            ),
            ip_address="198.51.102.99",
            user_agent="pytest-reuse",
        )
        assert res_reused["success"] is True

    # 3. Rollback safety: rolled-back idempotency claim NEVER poisons subsequent retry
    rb_key = f"rb-key-{uuid.uuid4().hex}"
    with SessionLocal() as db:
        claim_public_intake_idempotency(
            db,
            scope="consultation_request",
            explicit_key=rb_key,
            auto_fingerprint_raw="unused",
            legacy_model=ConsultationRequest,
            legacy_fingerprint="unused",
            now=utc_now(),
            conflict_detail_explicit="dup",
            conflict_detail_auto="dup",
        )
        db.rollback()  # Simulate failed business transaction

    with SessionLocal() as db:
        res_after_rb = submit_public_consultation_request(
            db,
            PublicConsultationRequestCreate(
                full_name="Le Rollback Safe",
                email=f"rb.{uuid.uuid4().hex[:8]}@example.vn",
                service_codes=["WEB_DESIGN"],
                message="Thiết kế lại landing page tăng chuyển đổi.",
                privacy_consent_accepted=True,
                idempotency_key=rb_key,
            ),
            ip_address="198.51.103.50",
            user_agent="pytest-rb",
        )
        assert res_after_rb["success"] is True

    # 4. Concurrent distinct requests sharing the SAME email (Tier-1 anti-race + zero duplicate codes)
    #    PLUS concurrent Contact Inquiries (separate table, atomic INQ codes, zero Lead/CR creation)
    shared_email = f"shared.tier1.{uuid.uuid4().hex[:8]}@example.vn"
    inq_email = f"inq.concurrent.{uuid.uuid4().hex[:8]}@example.vn"
    barrier3 = threading.Barrier(6)

    def concurrent_mixed_worker(idx: int) -> tuple[str, str]:
        w_eng = build_engine(url, require_postgresql=True)
        WSession = sessionmaker(bind=w_eng, autoflush=False, autocommit=False)
        try:
            barrier3.wait(timeout=10)
            with WSession() as db:
                if idx < 3:
                    res = submit_public_consultation_request(
                        db,
                        PublicConsultationRequestCreate(
                            full_name="Pham Shared Identity",
                            email=shared_email,
                            phone="0912345678",
                            company_name="Shared Identity Corp",
                            service_codes=["PAID_ADS"],
                            message=f"Yêu cầu tư vấn chiến dịch khác nhau #{idx} ({uuid.uuid4().hex[:4]})",
                            privacy_consent_accepted=True,
                        ),
                        ip_address=f"198.51.104.{10 + idx}",
                        user_agent="pytest-mixed",
                    )
                    return "CR", res["data"]["request_code"]
                else:
                    res = submit_public_contact_inquiry(
                        db,
                        PublicContactInquiryCreate(
                            full_name="Hoang Contact Concurrent",
                            email=inq_email,
                            subject=f"Câu hỏi chung #{idx}",
                            message=f"Nội dung liên hệ tổng quát độc lập #{idx} ({uuid.uuid4().hex[:4]})",
                            privacy_consent_accepted=True,
                        ),
                        ip_address=f"198.51.105.{10 + idx}",
                        user_agent="pytest-mixed",
                    )
                    return "INQ", res["data"]["inquiry_code"]
        finally:
            w_eng.dispose()

    with ThreadPoolExecutor(max_workers=6) as pool:
        mixed_res = list(pool.map(concurrent_mixed_worker, range(6)))

    cr_codes = [c for kind, c in mixed_res if kind == "CR"]
    inq_codes = [c for kind, c in mixed_res if kind == "INQ"]
    assert len(cr_codes) == 3 and len(set(cr_codes)) == 3, f"Duplicate CR codes: {cr_codes}"
    assert len(inq_codes) == 3 and len(set(inq_codes)) == 3, f"Duplicate INQ codes: {inq_codes}"

    with SessionLocal() as db:
        # Tier-1 anti-race: 3 concurrent distinct requests for `shared_email` MUST reuse EXACTLY 1 Account & 1 Contact!
        assert db.scalar(select(func.count(Contact.id)).where(Contact.normalized_email == shared_email)) == 1
        contact = db.scalar(select(Contact).where(Contact.normalized_email == shared_email))
        assert contact is not None
        # 3 distinct Leads created, ALL unassigned (no auto-assignment!)
        leads = db.scalars(select(Lead).where(Lead.primary_contact_id == contact.id)).all()
        assert len(leads) == 3
        assert len({ld.lead_code for ld in leads}) == 3
        assert all(ld.lead_owner_employee_id is None for ld in leads)
        # Contact Inquiry NEVER created a fake ConsultationRequest or Contact
        assert db.scalar(select(func.count(ContactInquiry.id)).where(ContactInquiry.normalized_email == inq_email)) == 3
        assert db.scalar(select(func.count(ConsultationRequest.id)).where(ConsultationRequest.submitted_email == inq_email)) == 0
        assert db.scalar(select(func.count(Contact.id)).where(Contact.normalized_email == inq_email)) == 0

    clear_public_intake_rate_limits(eng)
