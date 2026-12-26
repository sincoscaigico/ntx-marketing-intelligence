"""Milestone M2 Acceptance Test Suite: Canonical Catalogs, SQLite Migration & Campaign Lineage.

Verifies:
1. All canonical catalog seeds (4 roles, 27 permissions, 41 role_permissions, 12 lead_sources,
   9 services, 8 pipeline_stages) are exact and idempotent.
2. Every legacy record in `backend/platform.db` and `backend/demo_platform.db` is accounted for
   with zero silent record loss and explicit exception classification.
3. Foreign keys, independent Account Owner vs. Lead Owner relationships, and versioned
   CustomerNeedHistory records are valid.
4. Campaign dataset imports once from the immutable Raw CSV (36 × 52 = 1,872) without duplicate
   imports from both SQLite files, and links ML v2.0.0 (active) & v1.0.0 (historical) in `model_runs`.
5. Legacy audit PII (`customer@acmeretail.vn`) is sanitized via the Dual-Gate policy.
6. Migration is safely retryable (idempotent second run inserts 0 duplicate rows).
7. M1 test databases (`mip_platform_test`, `mip_platform_upgrade_test`) and all 11 protected
   files remain untouched.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import (  # noqa: E402
    DEMO_SQLITE_DB_PATH,
    PRIMARY_SQLITE_DB_PATH,
    Settings,
    assert_is_safe_test_database_url,
)
from app.core.db_safety import (  # noqa: E402
    ENV_DESTRUCTIVE_PG_SANDBOX_URL,
    authorize_destructive_pg_test,
)
from app.db.session import build_engine  # noqa: E402
from scripts.migrate_sqlite_to_postgres import (  # noqa: E402
    M1_RESERVED_TEST_DATABASES,
    compute_sha256,
    execute_m2_migration,
    inspect_readonly_sqlite_sources,
)
from scripts.seed_canonical_catalogs import seed_canonical_catalogs  # noqa: E402
from tests.helpers.migration_validation import (  # noqa: E402
    PROTECTED_FILE_SHA256_BASELINE,
    assert_full_m2_migration_state as _assert_full_m2_migration_state,
    build_alembic_cfg as _build_alembic_cfg,
    perform_migration_validation,
)
from tests.helpers.pg_sandbox import authorize_destructive_pg_sandbox  # noqa: E402


def test_m2_readonly_sqlite_source_inspection_and_m1_db_protection():
    """Verify read-only inspection of both SQLite files and refusal to overwrite M1 test databases."""
    info = inspect_readonly_sqlite_sources()
    assert info["platform_db"]["tables"] == {"campaign_weekly_metrics": 1872, "campaigns": 36}
    assert info["demo_platform_db"]["tables"]["campaigns"] == 36
    assert info["demo_platform_db"]["tables"]["campaign_weekly_metrics"] == 1872
    assert info["demo_platform_db"]["tables"]["users"] == 7
    assert info["demo_platform_db"]["tables"]["audit_logs"] == 19
    assert info["campaign_datasets_identical_across_sqlite_sources"] is True

    # Ensure M1 test databases (mip_platform_test, mip_platform_upgrade_test) are protected from M2 reuse
    for m1_db in M1_RESERVED_TEST_DATABASES:
        dummy_eng = build_engine(f"postgresql+psycopg://user:pass@127.0.0.1:5433/{m1_db}")
        try:
            with pytest.raises(PermissionError, match="Refusing to overwrite M1 test database"):
                execute_m2_migration(dummy_eng)
        finally:
            dummy_eng.dispose()


def test_m2_canonical_catalogs_seed_and_idempotency(tmp_path):
    """Verify canonical catalog seeding and idempotency on an Alembic 0003 database."""
    db_file = tmp_path / "m2_catalog_test.sqlite"
    db_url = f"sqlite:///{db_file.as_posix()}"
    command.upgrade(_build_alembic_cfg(db_url), "head")

    eng = create_engine(db_url)
    session_factory = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    try:
        with session_factory() as session:
            first_run = seed_canonical_catalogs(session)
            assert first_run["roles_inserted"] == 4
            assert first_run["permissions_inserted"] == 27
            assert first_run["role_permissions_inserted"] == 41
            assert first_run["lead_sources_inserted"] == 12
            assert first_run["services_inserted"] == 9
            assert first_run["pipeline_stages_inserted"] == 8

            # Second run must insert 0 duplicates
            second_run = seed_canonical_catalogs(session)
            assert second_run["roles_inserted"] == 0
            assert second_run["permissions_inserted"] == 0
            assert second_run["role_permissions_inserted"] == 0
            assert second_run["lead_sources_inserted"] == 0
            assert second_run["services_inserted"] == 0
            assert second_run["pipeline_stages_inserted"] == 0
            assert second_run["roles_total"] == 4
            assert second_run["lead_sources_total"] == 12
            assert second_run["services_total"] == 9
            assert second_run["pipeline_stages_total"] == 8
    finally:
        eng.dispose()


def test_m2_sqlite_migration_reconciliation_and_retry_on_disposable_db(tmp_path):
    """Verify full SQLite migration, campaign lineage, audit PII sanitization, and retry idempotency."""
    db_file = tmp_path / "m2_full_migration_test.sqlite"
    db_url = f"sqlite:///{db_file.as_posix()}"
    command.upgrade(_build_alembic_cfg(db_url), "head")

    report_path = tmp_path / "m2_migration_reconciliation_report.json"
    eng = create_engine(db_url)
    session_factory = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    try:
        # First full migration run
        report1 = execute_m2_migration(eng, report_output_path=report_path)
        assert report_path.is_file()
        written_report = json.loads(report_path.read_text(encoding="utf-8"))
        assert written_report["target_dialect"] == report1["target_dialect"]
        assert written_report["target_table_counts"] == report1["target_table_counts"]
        assert written_report["campaign_lineage_stats"] == report1["campaign_lineage_stats"]

        with session_factory() as session:
            _assert_full_m2_migration_state(session, report1)

        # Second full migration run (idempotent retry check)
        report2 = execute_m2_migration(eng)
        assert report2["target_table_counts"] == report1["target_table_counts"]
        assert report2["campaign_lineage_stats"]["dataset_imports_inserted"] == 0
        assert report2["campaign_lineage_stats"]["campaigns_inserted"] == 0
        assert report2["campaign_lineage_stats"]["weekly_metrics_inserted"] == 0
        assert report2["campaign_lineage_stats"]["model_runs_inserted"] == 0
    finally:
        eng.dispose()

    # Verify all 11 protected files remain byte-identical
    for file_path, expected_sha256 in PROTECTED_FILE_SHA256_BASELINE.items():
        assert compute_sha256(file_path) == expected_sha256


@pytest.mark.destructive_pg_migration
def test_m2_live_postgresql_migration_on_dedicated_migration_test_db(tmp_path):
    """Execute guarded M2 migration + retry verification on an isolated PostgreSQL sandbox.

    Requires explicit `MIP_ENABLE_DESTRUCTIVE_PG_TESTS=1` and a dedicated
    disposable sandbox (`MIP_DESTRUCTIVE_PG_SANDBOX_URL` + `MIP_DESTRUCTIVE_PG_SANDBOX_ID`).
    Never falls back to `MIP_TEST_MIGRATION_DATABASE_URL`, `MIP_TEST_UPGRADE_DATABASE_URL`,
    `MIP_TEST_DATABASE_URL`, or runtime `DATABASE_URL`.
    """
    sandbox_url, authorization, _ = authorize_destructive_pg_sandbox()
    sandbox_report_path = tmp_path / "m2_sandbox_migration_reconciliation_report.json"
    perform_migration_validation(
        sandbox_url,
        authorization=authorization,
        report_output_path=sandbox_report_path,
    )
