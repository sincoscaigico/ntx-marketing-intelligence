"""Run ONLY the reviewed B3-A offline suite with a no-socket/no-database tripwire.

Run from the repo root: .venv-codex311/Scripts/python.exe -B tests/run_b3a_offline.py
The existing tests/conftest.py remains loaded and completely unmodified.
"""

from __future__ import annotations

from collections import Counter
import asyncio
import ast
import os
from pathlib import Path
import socket
import sqlite3
import sys
from unittest.mock import patch


def main() -> int:
    sys.dont_write_bytecode = True
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "backend"))
    sys.path.insert(0, str(root))
    if sys.argv[1:] == ["--static"]:
        paths = [
            "backend/app/core/db_preconnect.py", "backend/app/core/db_target_evidence.py",
            "backend/app/core/config.py", "backend/app/core/migration_config.py",
            "backend/app/core/db_safety.py",
            "backend/app/db/session.py", "backend/alembic/env.py",
            "backend/app/services/public_intake_guard_service.py",
            "backend/scripts/backup/backup_safety.py", "backend/scripts/backup/postgres_backup.py",
            "backend/scripts/backup/postgres_restore.py", "tests/test_b3a_db_preconnect_offline.py",
            "tests/run_b3a_offline.py",
        ]
        for relative in paths:
            source = (root / relative).read_text(encoding="utf-8-sig")
            compile(ast.parse(source, filename=relative), relative, "exec")
        print("STATIC_AST_COMPILE_PASS=" + str(len(paths)))
        return 0
    # Inspect before importing application settings or loading pytest fixtures.
    from app.core.db_preconnect import validate_libpq_environment

    validate_libpq_environment()
    attempts: Counter[str] = Counter()

    def forbid(kind):
        def blocked(*_args, **_kwargs):
            attempts[kind] += 1
            raise AssertionError("B3-A offline tripwire blocked " + kind)
        return blocked

    def run_immediate(coroutine, *, debug=None):
        # Existing async denial tests fail synchronously before their first
        # await. Drive that path without Windows asyncio's TCP socketpair.
        # A coroutine that actually suspends is forbidden by this offline runner.
        try:
            coroutine.send(None)
        except StopIteration as completed:
            return completed.value
        finally:
            coroutine.close()
        raise AssertionError("Offline async probe unexpectedly suspended")

    import psycopg
    from pydantic_settings.sources import DotEnvSettingsSource

    synthetic = {
        "DATABASE_URL": "postgresql+psycopg://mip_app_user:Synthetic_Offline_Run_47@postgres:5432/mip_platform",
        "DATABASE_URL_FILE": "", "MIP_REQUIRE_POSTGRESQL": "1", "MIP_APP_ENV": "testing",
        "MIP_JWT_SECRET_KEY_FILE": "", "MIP_INTAKE_HMAC_SECRET_FILE": "",
        "MIP_METRICS_TOKEN_FILE": "", "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
    }
    # Child process only. patch.dict restores environment even after failure.
    with (
        patch.dict(os.environ, synthetic),
        patch.object(DotEnvSettingsSource, "_read_env_files", return_value={}),
        patch.object(asyncio, "run", run_immediate),
        patch.object(socket.socket, "connect", forbid("socket.connect")),
        patch.object(socket.socket, "connect_ex", forbid("socket.connect_ex")),
        patch.object(socket, "create_connection", forbid("socket.create_connection")),
        patch.object(socket, "getaddrinfo", forbid("DNS lookup")),
        patch.object(sqlite3, "connect", forbid("sqlite3.connect")),
        patch.object(psycopg.Connection, "_connect_gen", forbid("Psycopg sync low-level connector")),
        patch.object(psycopg.AsyncConnection, "_connect_gen", forbid("Psycopg async low-level connector")),
    ):
        import pytest

        # Explicit nodes avoid launching the existing nested-pytest subprocess
        # regression: that separate process would not inherit these tripwires.
        previous = "tests/test_pytest_safety_guard_hardening.py::"
        old_nodes = [
            "test_01_four_newly_protected_pg_fixtures_registered_and_blocked",
            "test_02_direct_unmarked_sqlalchemy_pg_connection_blocked",
            "test_03_readonly_pg_connection_and_live_pg_marker_blocked",
            "test_04_db_safety_guard_cannot_bypass_live_pg_or_pg_fixture",
            "test_06_empty_and_unset_env_vars_cannot_fallback_to_dotenv_urls",
            "test_07_pghostaddr_and_libpq_env_fallbacks_blocked",
            "test_08_pgservice_and_pgservicefile_rejected_fail_closed",
            "test_09_connect_args_and_query_params_overriding_sqlalchemy_url_blocked",
            "test_10_permanent_deny_holds_even_with_destructive_opt_in_flags",
        ]
        result = pytest.main([
            "-q", "-p", "no:cacheprovider", "--tb=short",
            "tests/test_b3a_db_preconnect_offline.py",
            *[previous + node for node in old_nodes],
        ])
    print("OFFLINE_DATABASE_NETWORK_ATTEMPTS=" + str(sum(attempts.values())))
    if attempts:
        print("OFFLINE_TRIPWIRE_COUNTS=" + repr(dict(attempts)))
        return 1
    return int(result)


if __name__ == "__main__":
    raise SystemExit(main())
