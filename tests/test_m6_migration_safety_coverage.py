"""M6 Non-Destructive Migration Safety & Coverage Verification Suite.

Improves static and non-destructive PostgreSQL migration coverage while the 2 destructive
`DROP SCHEMA public CASCADE` tests (`test_tg02` on `mip_platform_upgrade_test` and
`test_m2_live_postgresql` on `mip_platform_migration_test`) remain explicitly gated behind
`@pytest.mark.destructive_pg_migration` pending approval.

NEVER drops schemas, NEVER mutates protected databases, NEVER touches runtime `mip_platform`.
"""

from __future__ import annotations

import ast
import io
from pathlib import Path
import sys

from alembic import command
from alembic.script import ScriptDirectory
import pytest
from sqlalchemy import create_engine, inspect, text

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import (  # noqa: E402
    APPROVED_POSTGRES_TEST_DB_NAME,
    Settings,
    assert_is_safe_test_database_url,
)
from tests.helpers.migration_validation import (  # noqa: E402
    EXPECTED_HEAD_APPLICATION_TABLES,
    build_alembic_cfg as _offline_alembic_cfg,
)


def test_static_offline_pg_sql_upgrade_0002_to_0005_head():
    """Verify full offline PostgreSQL SQL compilation across 0002 -> 0003 -> 0004 -> 0005 without touching any DB."""
    cfg = _offline_alembic_cfg("postgresql+psycopg://user:pass@127.0.0.1:5433/mip_platform_test")
    script_dir = ScriptDirectory.from_config(cfg)
    assert script_dir.get_heads() == ["0005_m6_1c_database_hardening"]

    buf = io.StringIO()
    cfg.output_buffer = buf
    command.upgrade(cfg, "0002_auth_and_crm:0005_m6_1c_database_hardening", sql=True)
    pg_sql = buf.getvalue()

    # Verify M1 (0003), M6.1B (0004), and M6.1C (0005) critical PostgreSQL DDL clauses
    assert "BOOLEAN DEFAULT 1" not in pg_sql
    assert "BOOLEAN DEFAULT 0" not in pg_sql
    assert "CREATE TRIGGER trg_audit_logs_immutable" in pg_sql
    assert "CREATE TABLE refresh_sessions" in pg_sql
    assert "CREATE TABLE contact_inquiries" in pg_sql
    assert "DROP INDEX IF EXISTS ix_campaigns_campaign_id" in pg_sql
    assert "CREATE INDEX ix_campaigns_campaign_id ON campaigns (campaign_id)" in pg_sql
    assert "USING created_at AT TIME ZONE 'Asia/Bangkok'" in pg_sql
    assert "ADD CONSTRAINT employees_user_id_fkey FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE RESTRICT" in pg_sql
    assert "ADD CONSTRAINT users_role_id_fkey FOREIGN KEY (role_id) REFERENCES roles (id) ON DELETE RESTRICT" in pg_sql
    assert "CREATE TABLE public_rate_limit_events" in pg_sql
    assert "CREATE TABLE public_intake_idempotency" in pg_sql
    for seq in (
        "seq_crm_account_code",
        "seq_crm_lead_code",
        "seq_consultation_request_code",
        "seq_contact_inquiry_code",
    ):
        assert f"CREATE SEQUENCE IF NOT EXISTS {seq}" in pg_sql


def test_disposable_0002_to_0005_upgrade_and_legacy_data_preservation(tmp_path):
    """Non-PostgreSQL disposable companion verifying 0002 -> 0003 -> 0004 -> 0005 legacy row upgrade.

    Explicitly reported as a disposable SQLite companion; does NOT substitute for live PostgreSQL
    `test_tg02` approval on `mip_platform_upgrade_test`.
    """
    db_file = tmp_path / "disposable_0002_to_0005.sqlite"
    url = f"sqlite:///{db_file.as_posix()}"
    cfg = _offline_alembic_cfg(url)
    command.upgrade(cfg, "0002_auth_and_crm")

    eng = create_engine(url)
    try:
        with eng.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO campaigns (campaign_id, funnel, retargeting, audience, creative) "
                    "VALUES ('CAMP_01', 'TOFU', 'Standard', 'Custom', 'Low')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO roles (id, code, display_name) "
                    "VALUES (1, 'ADMIN', 'Admin'), (2, 'CUSTOMER', 'Customer')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, full_name, role_id, role_code, is_active) "
                    "VALUES (1, 'admin@mip.vn', 'hash', 'Admin', 1, 'ADMIN', 1), "
                    "(2, 'customer@acmeretail.vn', 'hash', 'Customer', 2, 'CUSTOMER', 1)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO customers (id, user_id, full_name, email, company_name) "
                    "VALUES (1, 2, 'Nguyen Minh Quan', 'customer@acmeretail.vn', 'Acme Retail')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO services (id, code, name, category, description, has_empirical_ml_dataset, is_active) "
                    "VALUES (1, 'PAID_ADS', 'Paid Ads', 'Digital', 'Desc', 1, 1)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO consultation_requests (id, request_code, customer_id, contact_name, contact_email, message, status) "
                    "VALUES (1, 'REQ-1001', 1, 'Nguyen Minh Quan', 'customer@acmeretail.vn', 'Consult Paid Ads', 'IN_PROGRESS')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO consultation_request_services (id, request_id, service_id, service_code, service_name) "
                    "VALUES (1, 1, 1, 'PAID_ADS', 'Paid Ads')"
                )
            )

        command.upgrade(cfg, "head")
        tables = set(inspect(eng).get_table_names())
        assert tables == (set(EXPECTED_HEAD_APPLICATION_TABLES) | {"alembic_version"})

        with eng.connect() as conn:
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0005_m6_1c_database_hardening"
            assert conn.scalar(text("SELECT COUNT(*) FROM crm_accounts")) == 1
            assert conn.scalar(text("SELECT COUNT(*) FROM contacts")) == 1
            assert conn.scalar(text("SELECT COUNT(*) FROM leads")) == 1
            assert conn.scalar(text("SELECT COUNT(*) FROM consultation_requests")) == 1
            assert conn.scalar(text("SELECT COUNT(*) FROM roles WHERE code = 'CUSTOMER'")) == 0
    finally:
        eng.dispose()


@pytest.mark.live_pg
def test_readonly_live_pg_mip_platform_test_full_schema_and_m2_parity():
    """Strictly READ-ONLY live PostgreSQL 16.16 verification on `mip_platform_test` (zero DROP/write)."""
    s = Settings()
    safe_url = assert_is_safe_test_database_url(s.mip_test_database_url, require_postgresql=True)
    eng = create_engine(
        safe_url,
        connect_args={"options": "-c default_transaction_read_only=on -c timezone=UTC"},
    )
    try:
        with eng.connect() as conn:
            assert conn.scalar(text("SELECT current_database()")) == APPROVED_POSTGRES_TEST_DB_NAME
            assert conn.scalar(text("SHOW transaction_read_only")) == "on"
            assert conn.scalar(text("SHOW TIME ZONE")) == "UTC"
            assert str(conn.scalar(text("SELECT current_setting('server_version')"))).startswith("16.")
            assert conn.scalar(text("SELECT version_num FROM alembic_version LIMIT 1")) == "0005_m6_1c_database_hardening"
            assert conn.scalar(text("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='public'")) == 33
            assert conn.scalar(text("SELECT COUNT(*) FROM information_schema.columns WHERE table_schema='public' AND data_type='timestamp without time zone'")) == 0
            assert conn.scalar(text("SELECT COUNT(*) FROM roles")) == 4
            assert conn.scalar(text("SELECT COUNT(*) FROM services")) == 9
            assert conn.scalar(text("SELECT COUNT(*) FROM lead_sources")) == 12
            assert conn.scalar(text("SELECT COUNT(*) FROM pipeline_stages")) == 8
            assert conn.scalar(text("SELECT model_version FROM model_runs WHERE is_active_runtime = TRUE")) == "2.0.0"
    finally:
        eng.dispose()


def _get_function_ast_and_source(rel_path: str, func_name: str) -> tuple[ast.FunctionDef, str]:
    file_path = PROJECT_ROOT / rel_path
    source = file_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(file_path))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == func_name:
            return node, ast.get_source_segment(source, node) or ""
    raise AssertionError(f"Function '{func_name}' not found in {rel_path}")


def test_destructive_migration_tests_enforce_protected_runtime_db_guards():
    """Statically verify all destructive PostgreSQL migration tests carry markers and fail-closed guards.

    Inspects AST directly without importing any `test_*.py` module so pytest can never
    inadvertently collect imported test functions.
    """
    targets = [
        (
            "tests/test_m1_postgresql_foundation.py",
            "test_tg01_fresh_postgresql_initialization",
            "reset_and_upgrade_authorized_sandbox",
        ),
        (
            "tests/test_m1_postgresql_foundation.py",
            "test_tg01b_audit_trigger_and_runtime_role_separation",
            "reset_and_upgrade_authorized_sandbox",
        ),
        (
            "tests/test_m1_postgresql_foundation.py",
            "test_tg02_existing_postgresql_at_revision_0002_upgrade_to_head",
            "perform_upgrade_validation",
        ),
        (
            "tests/test_m2_catalog_seed_and_migration.py",
            "test_m2_live_postgresql_migration_on_dedicated_migration_test_db",
            "perform_migration_validation",
        ),
        (
            "tests/test_m6_1c_database_production_hardening.py",
            "test_db03_pg_downgrade_0004_reupgrade_0005_instant_preservation",
            "reset_and_upgrade_authorized_sandbox",
        ),
    ]
    for rel_path, fn_name, expected_helper in targets:
        fn_node, fn_src = _get_function_ast_and_source(rel_path, fn_name)
        decorator_sources = [ast.unparse(d) for d in fn_node.decorator_list]
        assert any("destructive_pg_migration" in dec for dec in decorator_sources), (
            f"{fn_name} missing @pytest.mark.destructive_pg_migration"
        )
        assert "authorize_destructive_pg_sandbox" in fn_src
        assert expected_helper in fn_src
        assert "DROP SCHEMA" not in fn_src
