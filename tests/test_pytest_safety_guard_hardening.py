"""Offline regression tests for the multi-layer fail-closed pytest PostgreSQL safety guard.

All tests in this module are 100% offline:
- Synthetic connection strings/parameters only (never reads `.env`, `.env.docker`, or secrets).
- Patches `conftest._UNDERLYING_PG_CONNECTORS` with mocks and verifies `call_count == 0`
  so zero PostgreSQL sockets or network connections are ever attempted.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import psycopg
import pytest
from sqlalchemy import create_engine, text

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFTEST_PATH = Path(__file__).resolve().parent / "conftest.py"


def _get_loaded_conftest():
    """Return the exact live `tests/conftest.py` module loaded by pytest."""
    for mod in list(sys.modules.values()):
        mod_file = getattr(mod, "__file__", None)
        if not mod_file:
            continue
        try:
            if Path(mod_file).resolve() == CONFTEST_PATH:
                return mod
        except OSError:
            continue
    raise AssertionError("Expected tests/conftest.py to be loaded in sys.modules")


class _SyntheticPytestItem:
    """Minimal stand-in for `pytest.Item` used to exercise hook logic offline."""

    def __init__(
        self,
        nodeid: str,
        *,
        markers: tuple[str, ...] = (),
        fixturenames: tuple[str, ...] = (),
    ) -> None:
        self.nodeid = nodeid
        self.fixturenames = list(fixturenames)
        self._markers: dict[str, object] = {name: SimpleNamespace(name=name) for name in markers}

    def get_closest_marker(self, name: str):
        return self._markers.get(name)

    def add_marker(self, marker) -> None:
        marker_name = getattr(marker, "name", str(marker))
        self._markers[marker_name] = marker


def _mock_underlying_pg_connectors(monkeypatch, conftest_mod) -> dict[str, MagicMock]:
    """Replace all underlying PG connectors with mocks to prove `call_count == 0`."""
    mocks: dict[str, MagicMock] = {
        "engine_connect": MagicMock(name="underlying_engine_connect"),
        "engine_raw_connection": MagicMock(name="underlying_engine_raw_connection"),
        "psycopg_connect": MagicMock(name="underlying_psycopg_connect"),
        "psycopg_connection_connect": MagicMock(name="underlying_psycopg_connection_connect"),
        "psycopg_async_connection_connect": AsyncMock(
            name="underlying_psycopg_async_connection_connect"
        ),
    }
    for key, mock_obj in mocks.items():
        monkeypatch.setitem(conftest_mod._UNDERLYING_PG_CONNECTORS, key, mock_obj)
    return mocks


def test_01_four_newly_protected_pg_fixtures_registered_and_blocked():
    """Verify all 12 PG fixtures (including the 4 newly added ones) are registered & blocked."""
    conftest_mod = _get_loaded_conftest()

    newly_protected = (
        "pg_m6_1a_env",
        "pg_m6_1b_env",
        "pg_m6_1c_env",
        "pg_m6_2_env",
    )
    expected_all_12 = {
        "pg_m3_env",
        "pg_m4_env",
        "pg_m5_env",
        "pg_m5_2_env",
        "pg_m5_3_env",
        "pg_m5_4_env",
        "pg_m5_5_env",
        "pg_m6_1a_env",
        "pg_m6_1b_env",
        "pg_m6_1c_env",
        "pg_m6_2_env",
        "pg_m6_3b_sandbox_env",
    }
    assert expected_all_12.issubset(conftest_mod.DESTRUCTIVE_PG_FIXTURE_NAMES)

    for fixture_name in newly_protected:
        item = _SyntheticPytestItem(
            f"tests/synthetic_{fixture_name}.py::test_direct_node",
            fixturenames=(fixture_name,),
        )
        assert item.get_closest_marker("destructive_pg_fixture") is None

        # Collection hook auto-marks any test requesting the fixture.
        conftest_mod.pytest_collection_modifyitems([item])
        assert item.get_closest_marker("destructive_pg_fixture") is not None

        # Pre-setup hook fails closed even BEFORE fixtures are instantiated.
        fresh_unmarked_item = _SyntheticPytestItem(
            f"tests/synthetic_{fixture_name}.py::test_direct_node_unmarked",
            fixturenames=(fixture_name,),
        )
        with pytest.raises(pytest.fail.Exception) as exc_info:
            conftest_mod.pytest_runtest_setup(fresh_unmarked_item)

        msg = str(exc_info.value)
        assert "SAFETY GUARD BLOCKED (pytest_runtest_setup)" in msg
        assert fixture_name in msg


def test_02_direct_unmarked_sqlalchemy_pg_connection_blocked(monkeypatch):
    """Verify unmarked SQLAlchemy Engine.connect & raw_connection fail closed with 0 driver calls."""
    conftest_mod = _get_loaded_conftest()
    mocks = _mock_underlying_pg_connectors(monkeypatch, conftest_mod)

    secret_token = "SYNTH_SECRET_TEST02"
    engine = create_engine(
        f"postgresql+psycopg://synth_user:{secret_token}@10.255.0.9:5439/synth_unmarked_db"
    )
    try:
        with pytest.raises(PermissionError) as exc_connect:
            engine.connect()
        assert "SAFETY GUARD BLOCKED" in str(exc_connect.value)
        assert secret_token not in str(exc_connect.value)

        with pytest.raises(PermissionError) as exc_raw:
            engine.raw_connection()
        assert "SAFETY GUARD BLOCKED" in str(exc_raw.value)
        assert secret_token not in str(exc_raw.value)
    finally:
        engine.dispose()

    assert mocks["engine_connect"].call_count == 0
    assert mocks["engine_raw_connection"].call_count == 0
    assert mocks["psycopg_connect"].call_count == 0


def test_03_readonly_pg_connection_and_live_pg_marker_blocked(monkeypatch):
    """Verify read-only PG attempts and @pytest.mark.live_pg tests both fail closed."""
    conftest_mod = _get_loaded_conftest()
    mocks = _mock_underlying_pg_connectors(monkeypatch, conftest_mod)

    secret_token = "RO_SECRET_TEST03"
    ro_engine = create_engine(
        f"postgresql+psycopg://ro_user:{secret_token}@10.255.0.10:5439/ro_synth_db",
        connect_args={"options": "-c default_transaction_read_only=on"},
    )
    try:
        with pytest.raises(PermissionError) as exc_eng:
            ro_engine.connect()
        assert "SAFETY GUARD BLOCKED" in str(exc_eng.value)
        assert secret_token not in str(exc_eng.value)
    finally:
        ro_engine.dispose()

    with pytest.raises(PermissionError) as exc_psy:
        psycopg.connect(
            f"postgresql://ro_user:{secret_token}@10.255.0.10:5439/ro_synth_db"
            "?options=-c%20default_transaction_read_only%3Don"
        )
    assert "SAFETY GUARD BLOCKED" in str(exc_psy.value)
    assert secret_token not in str(exc_psy.value)

    live_pg_item = _SyntheticPytestItem(
        "tests/synthetic_readonly.py::test_live_pg_item",
        markers=("live_pg",),
    )
    with pytest.raises(pytest.fail.Exception) as exc_hook:
        conftest_mod.pytest_runtest_setup(live_pg_item)
    assert "SAFETY GUARD BLOCKED (pytest_runtest_setup)" in str(exc_hook.value)
    assert "live_pg" in str(exc_hook.value)

    for mock_obj in mocks.values():
        assert mock_obj.call_count == 0


def test_04_db_safety_guard_cannot_bypass_live_pg_or_pg_fixture(monkeypatch):
    """Verify db_safety_guard and destructive opt-in env vars never bypass fail-closed setup."""
    conftest_mod = _get_loaded_conftest()

    monkeypatch.setenv("MIP_ENABLE_DESTRUCTIVE_PG_TESTS", "1")
    monkeypatch.setenv("MIP_DESTRUCTIVE_PG_SANDBOX_ID", "synthetic_sbx_04")
    monkeypatch.setenv(
        "MIP_DESTRUCTIVE_PG_SANDBOX_URL",
        "postgresql+psycopg://u:p@10.255.0.11:5439/synthetic_sbx_04",
    )

    candidate_items = [
        _SyntheticPytestItem(
            "tests/synthetic.py::test_guard_plus_live_pg",
            markers=("db_safety_guard", "live_pg"),
        ),
        _SyntheticPytestItem(
            "tests/synthetic.py::test_guard_plus_migration",
            markers=("db_safety_guard", "destructive_pg_migration"),
        ),
        _SyntheticPytestItem(
            "tests/synthetic.py::test_guard_plus_fixture",
            markers=("db_safety_guard",),
            fixturenames=("pg_m6_1a_env",),
        ),
    ]

    for item in candidate_items:
        with pytest.raises(pytest.fail.Exception) as exc_info:
            conftest_mod.pytest_runtest_setup(item)
        assert "SAFETY GUARD BLOCKED (pytest_runtest_setup)" in str(exc_info.value)


def test_05_nested_subprocess_pytest_reconstructs_deny_policy(tmp_path):
    """Verify a nested pytest subprocess with scrubbed env vars reconstructs all guard layers."""
    probe_file = tmp_path / "test_nested_guard_probe.py"
    probe_file.write_text(
        "\n".join(
            [
                "import os",
                "import pytest",
                "from sqlalchemy import create_engine",
                "",
                "def test_nested_env_and_engine_guard():",
                "    for key in (",
                "        'MIP_TEST_DATABASE_URL',",
                "        'MIP_TEST_APP_DATABASE_URL',",
                "        'MIP_TEST_UPGRADE_DATABASE_URL',",
                "        'MIP_TEST_MIGRATION_DATABASE_URL',",
                "    ):",
                "        assert os.environ.get(key) == 'BLOCKED_BY_PYTEST_CONFTEST_GUARD'",
                "    assert os.environ.get('MIP_REQUIRE_POSTGRESQL') == '0'",
                "    eng = create_engine(",
                "        'postgresql+psycopg://u:NESTED_S3CR3T@127.0.0.1:5433/mip_platform_upgrade_test'",
                "    )",
                "    try:",
                "        with pytest.raises(PermissionError) as exc_info:",
                "            eng.connect()",
                "        assert 'PERMANENT SAFETY GUARD BLOCKED' in str(exc_info.value)",
                "        assert 'NESTED_S3CR3T' not in str(exc_info.value)",
                "    finally:",
                "        eng.dispose()",
                "",
                "@pytest.mark.live_pg",
                "def test_nested_live_pg_marker_must_fail_closed():",
                "    raise AssertionError('Should have been blocked before test body ran')",
                "",
            ]
        ),
        encoding="utf-8",
    )

    child_env = dict(os.environ)
    for var_name in (
        "MIP_TEST_DATABASE_URL",
        "MIP_TEST_APP_DATABASE_URL",
        "MIP_TEST_UPGRADE_DATABASE_URL",
        "MIP_TEST_MIGRATION_DATABASE_URL",
        "MIP_REQUIRE_POSTGRESQL",
    ):
        child_env.pop(var_name, None)

    tests_dir = str(PROJECT_ROOT / "tests")
    existing_pythonpath = child_env.get("PYTHONPATH", "")
    child_env["PYTHONPATH"] = (
        f"{tests_dir}{os.pathsep}{PROJECT_ROOT}{os.pathsep}{existing_pythonpath}"
        if existing_pythonpath
        else f"{tests_dir}{os.pathsep}{PROJECT_ROOT}"
    )

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "no:cacheprovider",
            "-c",
            str(PROJECT_ROOT / "pytest.ini"),
            "-p",
            "conftest",
            str(probe_file),
            "-q",
        ],
        cwd=str(PROJECT_ROOT),
        env=child_env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    combined_output = f"{proc.stdout}\n{proc.stderr}"
    assert proc.returncode == 1, combined_output
    assert "1 passed" in combined_output and "1 error" in combined_output, combined_output
    assert "ERROR at setup of test_nested_live_pg_marker_must_fail_closed" in combined_output
    assert "SAFETY GUARD BLOCKED (pytest_runtest_setup)" in combined_output
    assert "Should have been blocked before test body ran" not in combined_output


def test_06_empty_and_unset_env_vars_cannot_fallback_to_dotenv_urls(monkeypatch):
    """Verify unset/blank MIP_TEST_* vars become sentinel values and never read .env PG URLs."""
    conftest_mod = _get_loaded_conftest()
    from app.core.config import Settings, settings as module_settings

    # Confirm module-level Settings imported after conftest top-level Layer 1 was already neutralized.
    for attr_name in (
        "mip_test_database_url",
        "mip_test_app_database_url",
        "mip_test_upgrade_database_url",
        "mip_test_migration_database_url",
    ):
        val = getattr(module_settings, attr_name) or ""
        assert "mip_platform" not in val.lower()
        assert "5433" not in val
        assert "5432" not in val

    had_database_url = "DATABASE_URL" in os.environ
    monkeypatch.delenv("MIP_TEST_DATABASE_URL", raising=False)
    monkeypatch.setenv("MIP_TEST_APP_DATABASE_URL", "   ")
    monkeypatch.delenv("MIP_TEST_UPGRADE_DATABASE_URL", raising=False)
    monkeypatch.setenv("MIP_TEST_MIGRATION_DATABASE_URL", "")
    monkeypatch.delenv("MIP_REQUIRE_POSTGRESQL", raising=False)
    if not had_database_url:
        monkeypatch.delenv("DATABASE_URL", raising=False)

    conftest_mod._neutralize_dotenv_test_pg_env()

    for var_name in conftest_mod.DOTENV_TEST_PG_ENV_VARS:
        assert os.environ.get(var_name) == conftest_mod.PYTEST_TEST_DB_SENTINEL
    assert os.environ.get("MIP_REQUIRE_POSTGRESQL") == "0"
    if not had_database_url:
        assert "DATABASE_URL" not in os.environ

    fresh_settings = Settings()
    assert fresh_settings.mip_test_database_url == conftest_mod.PYTEST_TEST_DB_SENTINEL
    assert fresh_settings.mip_test_app_database_url == conftest_mod.PYTEST_TEST_DB_SENTINEL
    assert fresh_settings.mip_test_upgrade_database_url == conftest_mod.PYTEST_TEST_DB_SENTINEL
    assert fresh_settings.mip_test_migration_database_url == conftest_mod.PYTEST_TEST_DB_SENTINEL
    assert fresh_settings.mip_require_postgresql is False


def test_07_pghostaddr_and_libpq_env_fallbacks_blocked(monkeypatch):
    """Verify PGHOSTADDR/PGPORT/PGDATABASE env fallbacks and hostaddr query params fail closed."""
    conftest_mod = _get_loaded_conftest()
    mocks = _mock_underlying_pg_connectors(monkeypatch, conftest_mod)

    monkeypatch.setenv("PGHOSTADDR", "127.0.0.1")
    monkeypatch.setenv("PGPORT", "5433")
    monkeypatch.setenv("PGDATABASE", "mip_platform_test")

    with pytest.raises(PermissionError) as exc_sync:
        psycopg.connect("")
    assert "PERMANENT SAFETY GUARD BLOCKED" in str(exc_sync.value)

    with pytest.raises(PermissionError) as exc_cls:
        psycopg.Connection.connect("")
    assert "PERMANENT SAFETY GUARD BLOCKED" in str(exc_cls.value)

    with pytest.raises(PermissionError) as exc_async:
        asyncio.run(psycopg.AsyncConnection.connect(""))
    assert "PERMANENT SAFETY GUARD BLOCKED" in str(exc_async.value)

    secret_token = "SECRET_PGHOSTADDR_07"
    eng_query = create_engine(
        f"postgresql+psycopg://u:{secret_token}@safe-host.example:5433/safe_db?hostaddr=127.0.0.1"
    )
    eng_env = create_engine(f"postgresql+psycopg://u:{secret_token}@/safe_db")
    try:
        with pytest.raises(PermissionError) as exc_q:
            eng_query.connect()
        assert "PERMANENT SAFETY GUARD BLOCKED" in str(exc_q.value)
        assert secret_token not in str(exc_q.value)

        with pytest.raises(PermissionError) as exc_e:
            eng_env.connect()
        assert "PERMANENT SAFETY GUARD BLOCKED" in str(exc_e.value)
        assert secret_token not in str(exc_e.value)
    finally:
        eng_query.dispose()
        eng_env.dispose()

    for mock_obj in mocks.values():
        assert mock_obj.call_count == 0


def test_08_pgservice_and_pgservicefile_rejected_fail_closed(monkeypatch):
    """Verify service/servicefile/PGSERVICE/PGSERVICEFILE configs are rejected fail-closed."""
    conftest_mod = _get_loaded_conftest()
    mocks = _mock_underlying_pg_connectors(monkeypatch, conftest_mod)

    monkeypatch.delenv("PGSERVICE", raising=False)
    monkeypatch.delenv("PGSERVICEFILE", raising=False)

    with pytest.raises(PermissionError) as exc_conninfo:
        psycopg.connect("service=mip_prod")
    assert "PERMANENT SAFETY GUARD BLOCKED" in str(exc_conninfo.value)

    with pytest.raises(PermissionError) as exc_kw_service:
        psycopg.connect("", service="mip_prod")
    assert "PERMANENT SAFETY GUARD BLOCKED" in str(exc_kw_service.value)

    with pytest.raises(PermissionError) as exc_kw_servicefile:
        psycopg.connect("", servicefile="/tmp/synthetic_pg_service.conf")
    assert "PERMANENT SAFETY GUARD BLOCKED" in str(exc_kw_servicefile.value)

    eng_service = create_engine("postgresql+psycopg:///?service=mip_prod")
    try:
        with pytest.raises(PermissionError) as exc_eng_svc:
            eng_service.connect()
        assert "PERMANENT SAFETY GUARD BLOCKED" in str(exc_eng_svc.value)
    finally:
        eng_service.dispose()

    secret_token = "SECRET_SERVICE_08"
    monkeypatch.setenv("PGSERVICE", "mip_prod")
    with pytest.raises(PermissionError) as exc_env_svc:
        psycopg.connect(f"postgresql://u:{secret_token}@10.255.0.9:5439/sbx")
    assert "PERMANENT SAFETY GUARD BLOCKED" in str(exc_env_svc.value)
    assert secret_token not in str(exc_env_svc.value)

    monkeypatch.delenv("PGSERVICE", raising=False)
    monkeypatch.setenv("PGSERVICEFILE", "/tmp/synthetic_pg_service.conf")
    eng_env_sf = create_engine(f"postgresql+psycopg://u:{secret_token}@10.255.0.9:5439/sbx")
    try:
        with pytest.raises(PermissionError) as exc_env_sf:
            eng_env_sf.connect()
        assert "PERMANENT SAFETY GUARD BLOCKED" in str(exc_env_sf.value)
        assert secret_token not in str(exc_env_sf.value)
    finally:
        eng_env_sf.dispose()

    for mock_obj in mocks.values():
        assert mock_obj.call_count == 0


def test_09_connect_args_and_query_params_overriding_sqlalchemy_url_blocked(monkeypatch):
    """Verify connect_args, do_connect merged params, URL query overrides, and psycopg kwargs fail closed."""
    conftest_mod = _get_loaded_conftest()
    mocks = _mock_underlying_pg_connectors(monkeypatch, conftest_mod)

    eng_connect_args = create_engine(
        "postgresql+psycopg://u:PW09_CONNECT_ARGS@safe-host.example:5439/mip_sandbox_x",
        connect_args={"host": "127.0.0.1", "port": 5433},
    )
    eng_query_override = create_engine(
        "postgresql+psycopg://u:PW09_QUERY_OVERRIDE@safe-host.example:5439/mip_sandbox_x?host=127.0.0.1&port=5433"
    )
    try:
        with pytest.raises(PermissionError) as exc_ca:
            eng_connect_args.connect()
        assert "SAFETY GUARD BLOCKED" in str(exc_ca.value)
        assert "PW09_CONNECT_ARGS" not in str(exc_ca.value)

        # Verify defense-in-depth SQLAlchemy do_connect guard inspects merged connect_args overrides.
        with pytest.raises(PermissionError) as exc_do_connect:
            conftest_mod._sqlalchemy_do_connect_pg_guard(
                eng_connect_args.dialect,
                None,
                [],
                {
                    "host": "127.0.0.1",
                    "port": 5433,
                    "dbname": "mip_sandbox_x",
                    "user": "u",
                    "password": "PW09_DO_CONNECT",
                },
            )
        assert "PERMANENT SAFETY GUARD BLOCKED" in str(exc_do_connect.value)
        assert "PW09_DO_CONNECT" not in str(exc_do_connect.value)

        with pytest.raises(PermissionError) as exc_qo:
            eng_query_override.connect()
        assert "PERMANENT SAFETY GUARD BLOCKED" in str(exc_qo.value)
        assert "PW09_QUERY_OVERRIDE" not in str(exc_qo.value)
    finally:
        eng_connect_args.dispose()
        eng_query_override.dispose()

    with pytest.raises(PermissionError) as exc_psy_kw:
        psycopg.connect(
            "postgresql://u:PW09_PSY_KW@safe-host.example:5439/mip_sandbox_x",
            host="127.0.0.1",
            port=5433,
        )
    assert "PERMANENT SAFETY GUARD BLOCKED" in str(exc_psy_kw.value)
    assert "PW09_PSY_KW" not in str(exc_psy_kw.value)

    with pytest.raises(PermissionError) as exc_pg_scheme:
        psycopg.connect(
            "postgres://u:PW09_PG_SCHEME@safe-host.example:5439/mip_sandbox_x?host=127.0.0.1&port=5433"
        )
    assert "PERMANENT SAFETY GUARD BLOCKED" in str(exc_pg_scheme.value)
    assert "PW09_PG_SCHEME" not in str(exc_pg_scheme.value)

    for mock_obj in mocks.values():
        assert mock_obj.call_count == 0


def test_10_permanent_deny_holds_even_with_destructive_opt_in_flags(monkeypatch):
    """Verify permanent deny list holds even with opt-in env vars, while SQLite remains allowed."""
    conftest_mod = _get_loaded_conftest()

    # Confirm SQLite :memory: continues to operate normally through the guard.
    sqlite_eng = create_engine("sqlite://")
    try:
        with sqlite_eng.connect() as conn:
            assert conn.execute(text("SELECT 1")).scalar_one() == 1
    finally:
        sqlite_eng.dispose()

    # Confirm guard installation is idempotent.
    conftest_mod._install_global_pg_connection_guards()

    mocks = _mock_underlying_pg_connectors(monkeypatch, conftest_mod)

    monkeypatch.setenv("MIP_ENABLE_DESTRUCTIVE_PG_TESTS", "1")
    monkeypatch.setenv("MIP_DESTRUCTIVE_PG_SANDBOX_ID", "synthetic_optin_10")
    monkeypatch.setenv(
        "MIP_DESTRUCTIVE_PG_SANDBOX_URL",
        "postgresql+psycopg://u:p@127.0.0.1:5433/mip_platform_upgrade_test",
    )

    secret_token = "SECRET_PERM_DENY_10"
    permanently_denied_urls = [
        f"postgresql+psycopg://u:{secret_token}@10.255.0.9:5439/mip_platform_upgrade_test",
        f"postgresql+psycopg://u:{secret_token}@10.255.0.9:5439/mip_platform_migration_test",
        f"postgresql+psycopg://u:{secret_token}@10.255.0.9:5439/mip_platform",
        f"postgresql+psycopg://u:{secret_token}@10.255.0.9:5439/mip_platform_test",
        f"postgresql+psycopg://u:{secret_token}@127.0.0.1:5432/any_db",
        f"postgresql+psycopg://u:{secret_token}@127.0.0.1:5433/any_db",
        f"postgresql+psycopg://u:{secret_token}@localhost/any_db",
        f"postgresql+psycopg://u:{secret_token}@[::1]:5432/any_db",
        f"postgresql+psycopg://u:{secret_token}@host.docker.internal:5433/any_db",
        f"postgresql+psycopg://u:{secret_token}@10.255.0.9:5439/any_db?host=10.255.0.9,127.0.0.1&port=5439,5433",
    ]

    for url in permanently_denied_urls:
        eng = create_engine(url)
        try:
            with pytest.raises(PermissionError) as exc_eng:
                eng.connect()
            assert "PERMANENT SAFETY GUARD BLOCKED" in str(exc_eng.value), url
            assert secret_token not in str(exc_eng.value), url
        finally:
            eng.dispose()

        libpq_url = url.replace("postgresql+psycopg://", "postgresql://")
        with pytest.raises(PermissionError) as exc_psy:
            psycopg.connect(libpq_url)
        assert "PERMANENT SAFETY GUARD BLOCKED" in str(exc_psy.value), libpq_url
        assert secret_token not in str(exc_psy.value), libpq_url

    # Unparseable/malformed conninfo must also fail closed permanently.
    with pytest.raises(PermissionError) as exc_bad:
        psycopg.connect("postgresql://[::1:broken")
    assert "PERMANENT SAFETY GUARD BLOCKED" in str(exc_bad.value)

    for mock_obj in mocks.values():
        assert mock_obj.call_count == 0
