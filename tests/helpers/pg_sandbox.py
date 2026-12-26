"""Centralized non-test helper for authorized disposable PostgreSQL sandboxes (M6.3A).

Every test or module fixture that needs `DROP SCHEMA public CASCADE`, schema
recreation, or live Alembic downgrade/upgrade MUST obtain authorization via
`authorize_destructive_pg_sandbox()` and NEVER fall back to `mip_platform`,
`mip_platform_test`, `mip_platform_upgrade_test`, or `mip_platform_migration_test`.

None of the functions in this module are named `test_*`.
"""

from __future__ import annotations

import os
from pathlib import Path
import sys
from typing import Mapping

from alembic import command
from sqlalchemy import Engine, text

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.core.db_safety import (  # noqa: E402
    ENV_DESTRUCTIVE_PG_SANDBOX_URL,
    PROTECTED_POSTGRES_DATABASES,
    DestructiveDatabaseGuardError,
    DestructiveTestAuthorization,
    authorize_destructive_pg_sandbox_app_url,
    authorize_destructive_pg_test,
)
from app.db.session import build_engine  # noqa: E402
from tests.helpers.migration_validation import (  # noqa: E402
    assert_migration_preconditions,
    build_alembic_cfg,
)


def collect_known_protected_urls() -> dict[str, str | None]:
    """Gather all configured runtime and shared test URLs for endpoint collision checks."""
    s = Settings()
    return {
        "DATABASE_URL": s.database_url,
        "MIP_MIGRATION_DATABASE_URL": s.mip_migration_database_url,
        "MIP_TEST_DATABASE_URL": s.mip_test_database_url,
        "MIP_TEST_UPGRADE_DATABASE_URL": s.mip_test_upgrade_database_url,
        "MIP_TEST_MIGRATION_DATABASE_URL": s.mip_test_migration_database_url,
        "MIP_TEST_APP_DATABASE_URL": s.mip_test_app_database_url,
    }


def authorize_destructive_pg_sandbox(
    *,
    require_app_role_url: bool = False,
    env: Mapping[str, str] | None = None,
) -> tuple[str, DestructiveTestAuthorization, str | None]:
    """Fail-closed entry point for all destructive PostgreSQL tests and fixtures.

    Strictly requires `MIP_ENABLE_DESTRUCTIVE_PG_TESTS=1` (or `true`),
    `MIP_DESTRUCTIVE_PG_SANDBOX_URL`, and `MIP_DESTRUCTIVE_PG_SANDBOX_ID`, plus
    live `ConnectionIdentity` verification. Never falls back to `mip_platform_test`
    or any other protected/shared database URL.
    """
    source = os.environ if env is None else env
    known_protected = collect_known_protected_urls()
    authorization = authorize_destructive_pg_test(
        env=source,
        known_protected_urls=known_protected,
    )
    sandbox_url = source[ENV_DESTRUCTIVE_PG_SANDBOX_URL]
    sandbox_app_url: str | None = None
    if require_app_role_url:
        sandbox_app_url = authorize_destructive_pg_sandbox_app_url(
            authorization,
            env=source,
            known_protected_urls=known_protected,
        )
    return sandbox_url, authorization, sandbox_app_url


def reset_and_upgrade_authorized_sandbox(
    sandbox_url: str,
    *,
    authorization: DestructiveTestAuthorization,
    grant_app_role: str | None = None,
    require_exact_pg16_16: bool = False,
) -> Engine:
    """Reset `public` schema and upgrade to Alembic `head` strictly on an authorized sandbox.

    Caller is responsible for calling `engine.dispose()` in a `finally:` block.
    Teardown must NEVER mutate or reset any shared database.
    """
    assert_migration_preconditions(authorization)
    eng = build_engine(sandbox_url, require_postgresql=True)
    try:
        with eng.connect() as conn:
            db_name, pg_ver, pg_num = conn.execute(
                text(
                    "SELECT current_database(), current_setting('server_version'), "
                    "current_setting('server_version_num')"
                )
            ).one()
            if str(db_name).lower() in PROTECTED_POSTGRES_DATABASES or str(db_name) != authorization.database:
                raise DestructiveDatabaseGuardError(
                    f"SAFETY GUARD BLOCKED: Refusing schema reset on unexpected database '{db_name}' "
                    f"(expected authorized sandbox '{authorization.database}')."
                )
            if require_exact_pg16_16:
                assert str(pg_ver).startswith("16.16"), f"Expected PostgreSQL 16.16, got {pg_ver}"
            assert 160000 <= int(pg_num) < 170000 and str(pg_ver).startswith("16."), (
                f"Expected PostgreSQL 16.x, got {pg_ver}"
            )

        with eng.begin() as conn:
            conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
            conn.execute(text("CREATE SCHEMA public"))
            if grant_app_role:
                role_exists = conn.scalar(
                    text("SELECT 1 FROM pg_roles WHERE rolname = :r"),
                    {"r": grant_app_role},
                )
                if role_exists:
                    conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {grant_app_role}"))

        command.upgrade(build_alembic_cfg(sandbox_url), "head")

        if grant_app_role:
            with eng.begin() as conn:
                role_exists = conn.scalar(
                    text("SELECT 1 FROM pg_roles WHERE rolname = :r"),
                    {"r": grant_app_role},
                )
                if role_exists:
                    conn.execute(
                        text(
                            f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {grant_app_role}; "
                            f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {grant_app_role}; "
                            f"REVOKE UPDATE, DELETE, TRUNCATE ON TABLE audit_logs FROM {grant_app_role}; "
                            f"GRANT SELECT, INSERT ON TABLE audit_logs TO {grant_app_role};"
                        )
                    )
        return eng
    except Exception:
        eng.dispose()
        raise


__all__ = [
    "authorize_destructive_pg_sandbox",
    "collect_known_protected_urls",
    "reset_and_upgrade_authorized_sandbox",
]
