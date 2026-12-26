"""Independent unittest runner. Never loads pytest/conftest or app.main.

Python tripwires are defense in depth, not OS network isolation. Every allowed
connector is a fake installed BEFORE importing application modules. SQLAlchemy
initialization is disabled only in this harness, so acquisition exercises the
real creator/event/pool machinery without dialect discovery SQL.
"""
from __future__ import annotations

from collections import Counter
from contextlib import ExitStack
import ast
import importlib.util
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
COUNTS = Counter()
METRICS = Counter()
FAKE_CALLS = []


def forbidden(kind):
    def fail(*args, **kwargs):
        COUNTS[kind] += 1
        raise AssertionError("Offline boundary reached: " + kind)
    return fail


class FakeConnection:
    def rollback(self):
        pass

    def close(self):
        pass

    def cursor(self, *args, **kwargs):
        return forbidden("SQL cursor")()


def fake_connect(*args, **kwargs):
    if args:
        raise AssertionError("No DSN positional arguments")
    COUNTS["fake sync"] += 1
    FAKE_CALLS.append(kwargs.copy())
    return FakeConnection()


async def fake_async_connect(*args, **kwargs):
    COUNTS["fake async"] += 1
    FAKE_CALLS.append(kwargs.copy())
    return FakeConnection()


def immediate(coro):
    try:
        coro.send(None)
    except StopIteration as result:
        return result.value
    finally:
        coro.close()
    raise AssertionError("Offline coroutine suspended")


def main():
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT / "backend"))
    if sys.argv[1:] == ["--static"]:
        count = 0
        for p in list((ROOT / "backend").rglob("*.py")) + list((ROOT / "tests").glob("*b3a3*.py")):
            compile(ast.parse(p.read_text(encoding="utf-8-sig"), filename=str(p)), str(p), "exec")
            count += 1
        print("STATIC_AST_COMPILE_PASS=" + str(count))
        return 0
    import psycopg
    import sqlalchemy
    from pydantic_settings.sources import DotEnvSettingsSource

    synthetic = {
        "SystemRoot": os.environ.get("SystemRoot", "C:/Windows"),
        "DATABASE_URL": "postgresql+psycopg://mip_app_user:Synthetic_A3_Only_47@postgres:5432/mip_platform",
        "MIP_REQUIRE_POSTGRESQL": "true", "MIP_APP_ENV": "testing",
        "MIP_DB_SSLMODE": "disable",
        "MIP_JWT_SECRET_KEY": "synthetic-offline-jwt-canary-47-with-enough-length",
        "MIP_INTAKE_HMAC_SECRET": "synthetic-offline-hmac-canary-47-with-enough-length",
    }
    real_factory = sqlalchemy.create_engine

    def no_sql_factory(*args, **kwargs):
        kwargs["_initialize"] = False  # Private test-only control, never production API.
        return real_factory(*args, **kwargs)

    with ExitStack() as stack:
        for item in (
            patch.dict(os.environ, synthetic, clear=True),
            patch.object(DotEnvSettingsSource, "_read_env_files", return_value={}),
            patch.object(socket.socket, "connect", forbidden("socket connect")),
            patch.object(socket.socket, "connect_ex", forbidden("socket connect_ex")),
            patch.object(socket, "getaddrinfo", forbidden("DNS")),
            patch.object(socket, "create_connection", forbidden("socket create_connection")),
            patch.object(sqlite3, "connect", forbidden("SQLite")),
            patch.object(subprocess, "run", forbidden("subprocess run")),
            patch.object(subprocess, "Popen", forbidden("subprocess Popen")),
            patch.object(os, "system", forbidden("os.system")),
            patch.object(psycopg, "connect", fake_connect),
            patch.object(psycopg.AsyncConnection, "connect", fake_async_connect),
            patch.object(psycopg.Connection, "connect", forbidden("raw Psycopg class")),
            patch.object(psycopg.Connection, "_connect_gen", forbidden("native sync")),
            patch.object(psycopg.AsyncConnection, "_connect_gen", forbidden("native async")),
        ):
            stack.enter_context(item)
        from app.core import db_preconnect
        stack.enter_context(patch.object(db_preconnect, "create_engine", no_sql_factory))
        spec = importlib.util.spec_from_file_location("b3a3_cases", ROOT / "tests/test_b3a3_security_offline.py")
        module = importlib.util.module_from_spec(spec)
        module.HARNESS = sys.modules[__name__]
        spec.loader.exec_module(module)
        result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(module))
        if "app.main" in sys.modules or "conftest" in sys.modules:
            raise AssertionError("Forbidden application/pytest import")
    print("B3A3_BOUNDARY_COUNTS=" + repr(dict(COUNTS)))
    print("B3A3_TEST_METRICS=" + repr(dict(METRICS)))
    unsafe = sum(n for k, n in COUNTS.items() if not k.startswith("fake "))
    print("REAL_CONNECTOR_NETWORK_SQL_PROCESS_ATTEMPTS=" + str(unsafe))
    return 0 if result.wasSuccessful() and unsafe == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
