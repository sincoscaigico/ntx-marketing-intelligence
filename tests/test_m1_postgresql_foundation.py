"""Milestone M1 & M1.1 Verification Suite: PostgreSQL Foundation, 28 SQLAlchemy Models & Alembic 0003.

Covers Test Gates TG-01 through TG-05 plus M1.1 Objectives 1-5 as specified in:
- `docs/TASK_FINAL_ARCHITECTURE_BASELINE.md`
- `docs/M1_POSTGRESQL_FOUNDATION_REPORT.md`
"""

from __future__ import annotations

import hashlib
import importlib.metadata as importlib_metadata
import io
import os
from pathlib import Path
import re
import sys
import tempfile

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
import pytest
import sqlalchemy as sa
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.schema import CreateTable

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import (  # noqa: E402
    APPROVED_POSTGRES_DB_NAME,
    APPROVED_POSTGRES_TEST_DB_NAME,
    DEMO_SQLITE_DB_PATH,
    PRIMARY_SQLITE_DB_PATH,
    Settings,
    assert_is_safe_test_database_url,
    check_primary_db_migration_safety as _check_primary_db_safety,
    is_sqlite_url as _is_sqlite_url,
    validate_runtime_database_url,
)
from app.core.db_safety import (  # noqa: E402
    ENV_DESTRUCTIVE_PG_SANDBOX_URL,
    authorize_destructive_pg_test,
)
from app.db.base import Base  # noqa: E402
from app.db.session import build_engine  # noqa: E402
from app.models import (  # noqa: E402
    CANONICAL_28_MODELS,
    CANONICAL_LEAD_SOURCES,
    CANONICAL_MVP_ROLES,
    CANONICAL_PIPELINE_STAGES,
    CANONICAL_SERVICES,
    TERMINAL_PIPELINE_STAGES,
    AuditLog,
    sanitize_audit_delta_payload,
)
from tests.helpers.migration_validation import (  # noqa: E402
    EXPECTED_0002_TABLES,
    EXPECTED_28_APPLICATION_TABLES,
    EXPECTED_HEAD_APPLICATION_TABLES,
    EXPECTED_M6_1B_ADDITIVE_TABLES,
    EXPECTED_M6_1C_ADDITIVE_TABLES,
    PROTECTED_FILE_SHA256_BASELINE,
    build_alembic_cfg as _build_alembic_cfg,
    compute_sha256 as _compute_sha256,
    perform_upgrade_validation,
)
from tests.helpers.pg_sandbox import (  # noqa: E402
    authorize_destructive_pg_sandbox,
    reset_and_upgrade_authorized_sandbox,
)


def _resolve_live_postgres_url(env_var_name: str, *, fallback_env_var: str | None = None) -> str:
    """Resolve and validate a locally configured PostgreSQL test database URL.

    Reads credentials strictly from environment variables or uncommitted local `.env` /
    `backend/.env` files via Pydantic Settings. Never asks for passwords or mutates
    host PostgreSQL configuration.
    """
    live_settings = Settings()
    raw_url = os.environ.get(env_var_name) or getattr(live_settings, env_var_name.lower(), None)
    if not raw_url and fallback_env_var:
        raw_url = os.environ.get(fallback_env_var) or getattr(live_settings, fallback_env_var.lower(), None)
    if not raw_url:
        pytest.skip(
            f"{env_var_name} is not set in the local environment or local .env file. "
            f"Configure {env_var_name}='postgresql+psycopg://<role>:<password>@127.0.0.1:5432/mip_platform_test' "
            "in a local environment variable or uncommitted .env file to execute live PostgreSQL verification."
        )
    safe_url = assert_is_safe_test_database_url(raw_url, require_postgresql=True)
    eng = build_engine(safe_url, require_postgresql=True)
    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError as exc:
        sanitized_err = re.sub(r"://[^@]+@", "://[REDACTED]@", str(exc))
        pytest.skip(f"Live PostgreSQL test database connection unavailable ({env_var_name}): {sanitized_err}")
    finally:
        eng.dispose()
    return safe_url


def _parse_version_tuple(version_str: str) -> tuple[int, ...]:
    nums = [int(p) for p in re.findall(r"\d+", version_str)[:3]]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


# =============================================================================
# TG-01 — Fresh PostgreSQL Initialization (base -> 0001 -> 0002 -> 0003 -> head)
# =============================================================================


@pytest.mark.destructive_pg_migration
def test_tg01_fresh_postgresql_initialization():
    """Guarded destructive fresh PostgreSQL initialization test (authorized sandbox only).

    Never targets `mip_platform_test`, `mip_platform`, `mip_platform_upgrade_test`,
    or `mip_platform_migration_test`.
    """
    sandbox_url, authorization, _ = authorize_destructive_pg_sandbox()
    cfg = _build_alembic_cfg(sandbox_url)
    # Confirm single Alembic head (M6.1C additive head 0005 descending from M6.1B 0004)
    script_dir = ScriptDirectory.from_config(cfg)
    assert script_dir.get_heads() == ["0005_m6_1c_database_hardening"]

    eng = reset_and_upgrade_authorized_sandbox(
        sandbox_url,
        authorization=authorization,
        require_exact_pg16_16=True,
    )
    try:
        insp = inspect(eng)
        actual_tables = set(insp.get_table_names(schema="public"))
        expected_all = set(EXPECTED_HEAD_APPLICATION_TABLES) | {"alembic_version"}
        assert actual_tables == expected_all, f"Table mismatch: {actual_tables ^ expected_all}"

        with eng.connect() as conn:
            ver = conn.scalar(text("SELECT version_num FROM alembic_version"))
            assert ver == "0005_m6_1c_database_hardening"

            # Verify Boolean server defaults are PostgreSQL native booleans (true/false)
            bool_defaults = conn.execute(
                text(
                    "SELECT table_name, column_name, column_default "
                    "FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND data_type = 'boolean' AND column_default IS NOT NULL"
                )
            ).fetchall()
            assert len(bool_defaults) > 0
            for tname, cname, col_def in bool_defaults:
                lower_def = str(col_def).strip().lower()
                assert lower_def in {"true", "false"}, (
                    f"Non-boolean default '{col_def}' detected on {tname}.{cname}"
                )

            # Verify trigger existence in pg_trigger
            trig_count = conn.scalar(
                text("SELECT COUNT(*) FROM pg_trigger WHERE tgname = 'trg_audit_logs_immutable'")
            )
            assert trig_count == 1

            # Verify partial unique indexes in pg_indexes
            pg_idx_names = {
                r[0]
                for r in conn.execute(
                    text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
                ).fetchall()
            }
            for expected_idx in (
                "uq_contacts_one_primary_per_account",
                "uq_account_assignments_one_active",
                "uq_lead_assignments_one_active",
                "uq_dataset_imports_one_active",
                "uq_model_runs_one_active_runtime",
            ):
                assert expected_idx in pg_idx_names, f"Missing partial unique index: {expected_idx}"

            # Verify CHECK constraints in pg_constraint
            check_constraints = {
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT conname FROM pg_constraint "
                        "WHERE contype = 'c' AND connamespace = 'public'::regnamespace"
                    )
                ).fetchall()
            }
            for expected_ck in (
                "ck_roles_canonical_mvp_code",
                "ck_users_valid_mvp_role_code",
                "ck_lead_sources_canonical_code",
                "ck_services_canonical_code",
                "ck_pipeline_stages_canonical_code",
                "ck_crm_accounts_account_type",
                "ck_leads_creation_mode",
                "ck_leads_current_stage_code",
                "ck_status_histories_to_stage_code",
                "ck_follow_ups_priority",
                "ck_follow_ups_status",
                "ck_appointments_status",
            ):
                assert expected_ck in check_constraints, f"Missing CHECK constraint: {expected_ck}"
    finally:
        eng.dispose()


# =============================================================================
# M1.1 Objective 5 — Real PostgreSQL Audit Trigger & Runtime Role Separation
# =============================================================================


@pytest.mark.destructive_pg_migration
def test_tg01b_audit_trigger_and_runtime_role_separation():
    """Guarded destructive audit trigger & least-privilege role separation test (sandbox only)."""
    sandbox_url, authorization, sandbox_app_url = authorize_destructive_pg_sandbox(
        require_app_role_url=True
    )
    assert sandbox_app_url is not None
    app_role_name = make_url(sandbox_app_url).username
    owner_eng = reset_and_upgrade_authorized_sandbox(
        sandbox_url,
        authorization=authorization,
        grant_app_role=app_role_name,
    )

    try:
        # 1. Verify INSERT succeeds and UPDATE/DELETE fail under trigger for migration owner
        with owner_eng.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO audit_logs (actor_role, action, entity_type, entity_id, is_admin_override) "
                    "VALUES ('ADMIN', 'OWNER_INSERT_CHECK', 'System', '1', FALSE)"
                )
            )
            assert conn.scalar(text("SELECT COUNT(*) FROM audit_logs")) == 1

        with pytest.raises(DBAPIError, match="strictly append-only"):
            with owner_eng.begin() as conn:
                conn.execute(text("UPDATE audit_logs SET action = 'TAMPERED_BY_OWNER'"))

        with pytest.raises(DBAPIError, match="strictly append-only"):
            with owner_eng.begin() as conn:
                conn.execute(text("DELETE FROM audit_logs"))

        # 2. Verify least-privilege runtime application role (MIP_DESTRUCTIVE_PG_SANDBOX_APP_URL)
        #    Cannot UPDATE, DELETE, or ALTER TABLE audit_logs DISABLE TRIGGER
        app_eng = build_engine(sandbox_app_url, require_postgresql=True)
        try:
            with app_eng.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO audit_logs (actor_role, action, entity_type, entity_id, is_admin_override) "
                        "VALUES ('SALES_MANAGER', 'RUNTIME_ROLE_INSERT', 'Lead', '10', FALSE)"
                    )
                )
                assert conn.scalar(text("SELECT COUNT(*) FROM audit_logs")) >= 2

            with pytest.raises(DBAPIError):
                with app_eng.begin() as conn:
                    conn.execute(text("UPDATE audit_logs SET action = 'TAMPERED_BY_APP_ROLE'"))

            with pytest.raises(DBAPIError):
                with app_eng.begin() as conn:
                    conn.execute(text("DELETE FROM audit_logs"))

            with pytest.raises(DBAPIError):
                with app_eng.begin() as conn:
                    conn.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER trg_audit_logs_immutable"))
        finally:
            app_eng.dispose()
    finally:
        owner_eng.dispose()


# =============================================================================
# TG-02 — Existing PostgreSQL at Revision 0002 Upgraded to 0003
# =============================================================================


@pytest.mark.destructive_pg_migration
def test_tg02_existing_postgresql_at_revision_0002_upgrade_to_head():
    """Guarded destructive 0002 -> head PostgreSQL upgrade validation.

    Requires explicit `MIP_ENABLE_DESTRUCTIVE_PG_TESTS=1` and a dedicated
    disposable sandbox (`MIP_DESTRUCTIVE_PG_SANDBOX_URL` + `MIP_DESTRUCTIVE_PG_SANDBOX_ID`).
    Never falls back to `MIP_TEST_UPGRADE_DATABASE_URL`, `MIP_TEST_DATABASE_URL`,
    or runtime `DATABASE_URL`.
    """
    sandbox_url, authorization, _ = authorize_destructive_pg_sandbox()
    perform_upgrade_validation(sandbox_url, authorization=authorization)


# =============================================================================
# TG-03 — Migration Compiler Compatibility, Dependency Consistency & Alembic Chain
# =============================================================================


def test_tg03_boolean_ddl_compiler_and_alembic_chain():
    # 1. Verify single Alembic head and linear revision lineage (0001 -> 0002 -> 0003 -> 0004 -> 0005)
    cfg = _build_alembic_cfg("postgresql+psycopg://user:pass@127.0.0.1:5432/mip_platform_test")
    script_dir = ScriptDirectory.from_config(cfg)
    assert script_dir.get_heads() == ["0005_m6_1c_database_hardening"]

    rev_0005 = script_dir.get_revision("0005_m6_1c_database_hardening")
    rev_0004 = script_dir.get_revision("0004_m6_1b_api_completion")
    rev_0003 = script_dir.get_revision("0003_postgresql_restructured")
    rev_0002 = script_dir.get_revision("0002_auth_and_crm")
    rev_0001 = script_dir.get_revision("0001_initial_campaign")
    assert rev_0005.down_revision == "0004_m6_1b_api_completion"
    assert rev_0004.down_revision == "0003_postgresql_restructured"
    assert rev_0003.down_revision == "0002_auth_and_crm"
    assert rev_0002.down_revision == "0001_initial_campaign"
    assert rev_0001.down_revision is None
    assert len(rev_0003.revision) <= 32
    assert len(rev_0004.revision) <= 32
    assert len(rev_0005.revision) <= 32

    # 2. Verify isolated table compilation with Boolean server_default=sa.text("1")/"0" and Integer server_default=sa.text("1")
    meta = sa.MetaData()
    sample_table = sa.Table(
        "compiler_verification_sample",
        meta,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bool_true_col", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("bool_false_col", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("int_one_col", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("int_zero_col", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )

    pg_ddl = str(CreateTable(sample_table).compile(dialect=postgresql.dialect()))
    sq_ddl = str(CreateTable(sample_table).compile(dialect=sqlite.dialect()))

    assert "bool_true_col BOOLEAN DEFAULT true NOT NULL" in pg_ddl
    assert "bool_false_col BOOLEAN DEFAULT false NOT NULL" in pg_ddl
    assert "int_one_col INTEGER DEFAULT 1 NOT NULL" in pg_ddl
    assert "int_zero_col INTEGER DEFAULT 0 NOT NULL" in pg_ddl
    assert "BOOLEAN DEFAULT 1" not in pg_ddl
    assert "BOOLEAN DEFAULT 0" not in pg_ddl

    assert "bool_true_col BOOLEAN DEFAULT 1 NOT NULL" in sq_ddl
    assert "bool_false_col BOOLEAN DEFAULT 0 NOT NULL" in sq_ddl
    assert "int_one_col INTEGER DEFAULT 1 NOT NULL" in sq_ddl

    # 3. Verify full offline PostgreSQL SQL compilation of 0001 -> 0002 -> 0003
    buf = io.StringIO()
    cfg.output_buffer = buf
    command.upgrade(cfg, "head", sql=True)
    full_pg_sql = buf.getvalue()

    assert "BOOLEAN DEFAULT 1" not in full_pg_sql
    assert "BOOLEAN DEFAULT 0" not in full_pg_sql
    assert "is_customer_visible BOOLEAN DEFAULT true NOT NULL" in full_pg_sql
    assert "CREATE OR REPLACE FUNCTION prevent_audit_log_mutation()" in full_pg_sql
    assert "CREATE TRIGGER trg_audit_logs_immutable" in full_pg_sql
    assert "WHERE is_active = TRUE" in full_pg_sql
    assert "WHERE is_primary = TRUE AND is_archived = FALSE" in full_pg_sql
    assert "WHERE is_active_runtime = TRUE" in full_pg_sql

    for expected_tbl in EXPECTED_HEAD_APPLICATION_TABLES:
        assert f"CREATE TABLE {expected_tbl}" in full_pg_sql

    # 4. Verify render_as_batch dialect flag helper
    assert _is_sqlite_url("sqlite:///dev_platform.db") is True
    assert _is_sqlite_url("postgresql+psycopg://user:pass@127.0.0.1:5432/mip_platform") is False

    # 5. Verify live execution of 0001 -> 0002 -> 0003 -> 0004 and audit_logs immutability trigger on disposable DB
    with tempfile.TemporaryDirectory() as tmpdir:
        disp_db = Path(tmpdir) / "disposable_tg03_test.sqlite"
        disp_cfg = _build_alembic_cfg(f"sqlite:///{disp_db.as_posix()}")
        command.upgrade(disp_cfg, "head")
        eng = create_engine(f"sqlite:///{disp_db.as_posix()}")
        try:
            tables = set(inspect(eng).get_table_names())
            assert tables == (set(EXPECTED_HEAD_APPLICATION_TABLES) | {"alembic_version"})

            with eng.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO audit_logs (actor_role, action, entity_type, entity_id, is_admin_override) "
                        "VALUES ('ADMIN', 'TEST_APPEND', 'System', '1', 0)"
                    )
                )
            with pytest.raises(DBAPIError, match="strictly append-only"):
                with eng.begin() as conn:
                    conn.execute(text("UPDATE audit_logs SET action = 'MUTATED'"))
            with pytest.raises(DBAPIError, match="strictly append-only"):
                with eng.begin() as conn:
                    conn.execute(text("DELETE FROM audit_logs"))
        finally:
            eng.dispose()


def test_tg03b_dependency_version_consistency():
    """M1.1 Objective 1: Verify installed SQLAlchemy, Alembic, and Psycopg match backend/requirements.txt."""
    req_text = (BACKEND_DIR / "requirements.txt").read_text(encoding="utf-8")
    assert "sqlalchemy>=2.0.28" in req_text
    assert "alembic>=1.13.1" in req_text
    assert "psycopg[binary]>=3.2.0,<4.0.0" in req_text

    sa_ver = _parse_version_tuple(importlib_metadata.version("sqlalchemy"))
    al_ver = _parse_version_tuple(importlib_metadata.version("alembic"))
    pg_ver = _parse_version_tuple(importlib_metadata.version("psycopg"))

    assert sa_ver >= (2, 0, 28)
    assert sa_ver < (3, 0, 0)
    assert al_ver >= (1, 13, 1)
    assert (3, 2, 0) <= pg_ver < (4, 0, 0)


# =============================================================================
# TG-04 — 28-Model Metadata, FKs, Cardinality & Audit Privacy Verification
# =============================================================================


def test_tg04_model_metadata_and_frozen_inventory_verification():
    registered_tables = list(Base.metadata.tables.keys())

    # 1. Exact 28 canonical M1-M5 + 2 M6.1B + 2 M6.1C additive tables = 32 application tables
    assert len(CANONICAL_28_MODELS) == 28
    assert len(registered_tables) == 32
    assert set(registered_tables) == set(EXPECTED_HEAD_APPLICATION_TABLES)

    # 2. Replaced legacy table names must NOT exist in Base.metadata
    for forbidden_legacy_table in (
        "customers",
        "consultation_histories",
        "customer_interactions",
        "user_roles",
        "assignments",
        "campaign_configurations",
    ):
        assert forbidden_legacy_table not in Base.metadata.tables

    # 3. Verify all FK targets exist in Base.metadata.tables
    for table_name, table_obj in Base.metadata.tables.items():
        for fk in table_obj.foreign_keys:
            target_table = fk.column.table.name
            assert target_table in Base.metadata.tables, (
                f"Foreign key {fk} on table '{table_name}' references missing table '{target_table}'"
            )

    # 4. Verify CRM ownership separation and absence of duplicate ownership on consultation_requests
    crm_accounts_cols = set(Base.metadata.tables["crm_accounts"].columns.keys())
    leads_cols = set(Base.metadata.tables["leads"].columns.keys())
    consultation_requests_cols = set(Base.metadata.tables["consultation_requests"].columns.keys())

    assert "account_owner_employee_id" in crm_accounts_cols
    assert "lead_owner_employee_id" in leads_cols
    assert "assigned_employee_id" not in consultation_requests_cols
    assert {"account_id", "contact_id", "lead_id", "source_id"}.issubset(consultation_requests_cols)

    # 5. Verify canonical catalogs (4 roles, 12 lead sources, 8 pipeline stages, 9 services)
    assert len(CANONICAL_MVP_ROLES) == 4
    assert set(CANONICAL_MVP_ROLES) == {"ADMIN", "SALES_MANAGER", "SALES_STAFF", "MARKETING_ANALYST"}
    assert "CUSTOMER" not in CANONICAL_MVP_ROLES
    assert "MARKETING_MANAGER" not in CANONICAL_MVP_ROLES

    assert len(CANONICAL_LEAD_SOURCES) == 12
    assert "MANUAL_ENTRY" not in CANONICAL_LEAD_SOURCES
    assert set(CANONICAL_LEAD_SOURCES) == {
        "WEBSITE",
        "FACEBOOK",
        "ZALO",
        "WHATSAPP",
        "PHONE",
        "EMAIL",
        "REFERRAL",
        "PARTNER",
        "EVENT",
        "OUTBOUND",
        "DIRECT",
        "OTHER",
    }

    assert len(CANONICAL_PIPELINE_STAGES) == 8
    assert CANONICAL_PIPELINE_STAGES == (
        "NEW_LEAD",
        "CONTACTED",
        "QUALIFIED",
        "CONSULTATION",
        "PROPOSAL",
        "NEGOTIATION",
        "WON",
        "LOST",
    )
    assert "ASSIGNED" not in CANONICAL_PIPELINE_STAGES
    assert "CONVERTED" not in CANONICAL_PIPELINE_STAGES
    assert TERMINAL_PIPELINE_STAGES == frozenset({"WON", "LOST"})
    assert len(CANONICAL_SERVICES) == 9

    # 6. Verify AuditLog schema and Dual-Gate Allowlist + Secret Denylist Sanitizer
    audit_cols = set(Base.metadata.tables["audit_logs"].columns.keys())
    assert {
        "id",
        "actor_user_id",
        "actor_role",
        "action",
        "entity_type",
        "entity_id",
        "previous_value",
        "new_value",
        "is_admin_override",
        "override_reason",
        "ip_address",
        "user_agent",
        "created_at",
    }.issubset(audit_cols)

    raw_delta = {
        "password_hash": "$2b$10$secretbcryptdigest",
        "access_token": "eyJhbGciOiJIUzI1Ni...",
        "current_stage_code": "CONSULTATION",
        "lead_owner_employee_id": 2,
        "email": "customer@acmeretail.vn",
        "phone": "0909888777",
        "message": "Private customer consultation text",
        "internal_notes": "Confidential sales note",
    }
    sanitized = sanitize_audit_delta_payload(raw_delta)
    assert sanitized["password_hash"] == "[REDACTED]"
    assert sanitized["access_token"] == "[REDACTED]"
    assert sanitized["current_stage_code"] == "CONSULTATION"
    assert sanitized["lead_owner_employee_id"] == 2
    assert "email" not in sanitized
    assert "phone" not in sanitized
    assert "message" not in sanitized
    assert "internal_notes" not in sanitized
    assert "pii_sha256_prefix" not in sanitized
    assert sanitized["changed_pii_or_freetext_fields"] == [
        "email",
        "internal_notes",
        "message",
        "phone",
    ]

    entry = AuditLog.build_sanitized(
        actor_user_id=1,
        actor_role="ADMIN",
        action="EMERGENCY_CRM_OVERRIDE",
        entity_type="Lead",
        entity_id="101",
        previous_value={"current_stage_code": "LOST"},
        new_value=raw_delta,
        is_admin_override=True,
        override_reason="Override requested by customer@acmeretail.vn via 0909888777",
        ip_address="127.0.0.1",
        user_agent="pytest-agent/1.0",
    )
    assert "customer@acmeretail.vn" not in (entry.override_reason or "")
    assert "0909888777" not in (entry.override_reason or "")
    assert "[EMAIL_REDACTED]" in (entry.override_reason or "")
    assert "[PHONE_REDACTED]" in (entry.override_reason or "")


# =============================================================================
# TG-05 — Database Isolation, Destructive Guard & Protected File Hash Check
# =============================================================================


def test_tg05_database_isolation_and_protected_files_integrity():
    # 1. Destructive test guard allows mip_platform_test and *_test
    valid_test_url = f"postgresql+psycopg://mip_user:pw@127.0.0.1:5432/{APPROVED_POSTGRES_TEST_DB_NAME}"
    assert assert_is_safe_test_database_url(valid_test_url, require_postgresql=True) == valid_test_url

    valid_upgrade_test_url = "postgresql+psycopg://mip_user:pw@127.0.0.1:5432/mip_platform_upgrade_test"
    assert assert_is_safe_test_database_url(valid_upgrade_test_url, require_postgresql=True) == valid_upgrade_test_url

    # 2. Destructive test guard refuses primary runtime database mip_platform
    primary_pg_url = f"postgresql+psycopg://mip_user:pw@127.0.0.1:5432/{APPROVED_POSTGRES_DB_NAME}"
    with pytest.raises(PermissionError, match="Refusing destructive test operation against primary runtime database"):
        assert_is_safe_test_database_url(primary_pg_url)

    # 3. Destructive test guard refuses arbitrary non-test PostgreSQL database names
    with pytest.raises(PermissionError, match="not recognized as an isolated test database"):
        assert_is_safe_test_database_url("postgresql+psycopg://mip_user:pw@127.0.0.1:5432/production_db")

    # 4. Destructive test guard and Alembic env safety guard refuse protected SQLite databases
    for protected_db in (PRIMARY_SQLITE_DB_PATH, DEMO_SQLITE_DB_PATH):
        sq_url = f"sqlite:///{protected_db.as_posix()}"
        with pytest.raises(PermissionError, match="protected SQLite"):
            assert_is_safe_test_database_url(sq_url)
        with pytest.raises(RuntimeError, match="Refusing to run Alembic migration against protected SQLite database"):
            _check_primary_db_safety(sq_url)

    # 5. Runtime URL validator refuses silent SQLite fallback when PostgreSQL is required
    with pytest.raises(RuntimeError, match="PostgreSQL runtime database is required"):
        validate_runtime_database_url("sqlite:///dev.db", require_postgresql=True)

    # 6. Verify all 11 protected files (DBs, CSVs, ML v1/v2 artifacts, Alembic 0001 & 0002) remain byte-identical
    for file_path, expected_sha256 in PROTECTED_FILE_SHA256_BASELINE.items():
        assert file_path.is_file(), f"Protected file missing: {file_path}"
        actual_sha256 = _compute_sha256(file_path)
        assert actual_sha256 == expected_sha256, (
            f"Integrity violation on {file_path.name}: expected {expected_sha256}, got {actual_sha256}"
        )
