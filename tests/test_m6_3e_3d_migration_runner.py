"""M6.3E-3D Focused Unit & Static Tests — Alembic Migration URL Safety & Explicit Migration Runner.

Zero PostgreSQL connections, zero Alembic CLI execution, zero Docker execution.
Uses strictly temporary files (`tmp_path`), isolated env mappings, monkeypatch,
stubbed Alembic context, and static YAML/file verification.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
import subprocess
import sys
import types
from typing import Any

import pytest
from sqlalchemy.engine import URL
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.migration_config import (  # noqa: E402
    ENV_MIGRATION_DATABASE_URL,
    ENV_MIGRATION_DATABASE_URL_FILE,
    resolve_migration_database_url,
)

# Synthetic high-entropy non-production test passwords (never printed)
_SYNTH_PASS = "SyntheticOwnerPass_9xK2mQ7v!"
_SYNTH_SPECIAL_ENCODED = "P%40ss%25W%23rd%3A1%2F2%3F!"
_SYNTH_SPECIAL_DECODED = "P@ss%W#rd:1/2?!"

VALID_PROD_URL = (
    f"postgresql+psycopg://mip_migration_owner:{_SYNTH_PASS}@postgres:5432/mip_platform"
)
VALID_PROD_SPECIAL_URL = (
    f"postgresql+psycopg://mip_migration_owner:{_SYNTH_SPECIAL_ENCODED}@postgres:5432/mip_platform"
)


def _clear_migration_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        ENV_MIGRATION_DATABASE_URL,
        ENV_MIGRATION_DATABASE_URL_FILE,
        "MIP_APP_ENV",
        "APP_ENV",
        "MIP_DB_SSLMODE",
        "MIP_DB_SSLROOTCERT",
        "MIP_DB_REQUIRE_TLS",
    ):
        monkeypatch.delenv(var, raising=False)


# ---------------------------------------------------------------------------
# A. Migration URL Resolver — Secret Sources & Redaction
# ---------------------------------------------------------------------------


def test_valid_direct_migration_url_in_production() -> None:
    target = resolve_migration_database_url(
        app_env="production",
        env={ENV_MIGRATION_DATABASE_URL: VALID_PROD_URL},
    )
    assert isinstance(target.url, URL)
    assert target.source == "env"
    assert target.app_env == "production"
    assert target.drivername == "postgresql+psycopg"
    assert target.host == "postgres"
    assert target.port == 5432
    assert target.username == "mip_migration_owner"
    assert target.database == "mip_platform"
    assert target.url.password == _SYNTH_PASS
    assert _SYNTH_PASS not in target.redacted_url
    assert _SYNTH_PASS not in repr(target)


def test_valid_file_backed_migration_url_strips_whitespace(tmp_path: Path) -> None:
    secret_file = tmp_path / "mip_migration_database_url.txt"
    secret_file.write_text(f"  \n{VALID_PROD_URL}\r\n  ", encoding="utf-8")

    target = resolve_migration_database_url(
        app_env="production",
        env={ENV_MIGRATION_DATABASE_URL_FILE: str(secret_file)},
    )
    assert target.source == "file"
    assert target.host == "postgres"
    assert target.port == 5432
    assert target.username == "mip_migration_owner"
    assert target.database == "mip_platform"
    assert target.url.password == _SYNTH_PASS
    assert _SYNTH_PASS not in target.redacted_url
    assert str(secret_file) not in repr(target)


def test_missing_secret_file_fails_closed_without_leaking_path(tmp_path: Path) -> None:
    missing_path = tmp_path / "does_not_exist_secret.txt"
    with pytest.raises(RuntimeError) as exc_info:
        resolve_migration_database_url(
            fallback_url="sqlite:///dev_platform.db",
            app_env="development",
            env={ENV_MIGRATION_DATABASE_URL_FILE: str(missing_path)},
        )
    msg = str(exc_info.value)
    assert ENV_MIGRATION_DATABASE_URL_FILE in msg
    assert str(missing_path) not in msg
    assert "does_not_exist_secret.txt" not in msg


def test_unreadable_secret_file_fails_closed_without_leaking_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    secret_file = tmp_path / "unreadable_secret.txt"
    secret_file.write_text(VALID_PROD_URL, encoding="utf-8")

    orig_read_text = Path.read_text

    def _deny_read(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == secret_file:
            raise PermissionError("Access denied")
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _deny_read)
    with pytest.raises(RuntimeError) as exc_info:
        resolve_migration_database_url(
            fallback_url="sqlite:///dev_platform.db",
            app_env="production",
            env={ENV_MIGRATION_DATABASE_URL_FILE: str(secret_file)},
        )
    msg = str(exc_info.value)
    assert ENV_MIGRATION_DATABASE_URL_FILE in msg
    assert str(secret_file) not in msg
    assert "unreadable_secret.txt" not in msg
    assert _SYNTH_PASS not in msg


def test_empty_secret_file_fails_closed_and_never_falls_back(tmp_path: Path) -> None:
    secret_file = tmp_path / "empty_secret.txt"
    secret_file.write_text("   \n\t  ", encoding="utf-8")

    with pytest.raises(RuntimeError) as exc_info:
        resolve_migration_database_url(
            fallback_url="sqlite:///dev_platform.db",
            app_env="development",
            env={ENV_MIGRATION_DATABASE_URL_FILE: str(secret_file)},
        )
    msg = str(exc_info.value)
    assert ENV_MIGRATION_DATABASE_URL_FILE in msg
    assert str(secret_file) not in msg


def test_direct_and_file_source_conflict_fails_closed(tmp_path: Path) -> None:
    secret_file = tmp_path / "conflict_secret.txt"
    secret_file.write_text(VALID_PROD_URL, encoding="utf-8")

    with pytest.raises(RuntimeError) as exc_info:
        resolve_migration_database_url(
            app_env="production",
            env={
                ENV_MIGRATION_DATABASE_URL: VALID_PROD_URL,
                ENV_MIGRATION_DATABASE_URL_FILE: str(secret_file),
            },
        )
    msg = str(exc_info.value)
    assert ENV_MIGRATION_DATABASE_URL in msg
    assert ENV_MIGRATION_DATABASE_URL_FILE in msg
    assert _SYNTH_PASS not in msg
    assert str(secret_file) not in msg


def test_invalid_url_syntax_redacts_secret_completely() -> None:
    bad_url = f"postgresql+psycopg://mip_migration_owner:{_SYNTH_PASS}@postgres:notaport/mip_platform"
    with pytest.raises(RuntimeError) as exc_info:
        resolve_migration_database_url(
            fallback_url="sqlite:///dev_platform.db",
            app_env="production",
            env={ENV_MIGRATION_DATABASE_URL: bad_url},
        )
    msg = str(exc_info.value)
    assert _SYNTH_PASS not in msg
    assert bad_url not in msg


# ---------------------------------------------------------------------------
# B. Production Fail-Closed Validation Matrix
# ---------------------------------------------------------------------------


def test_missing_migration_url_in_production_fails_closed() -> None:
    with pytest.raises(RuntimeError) as exc_info:
        resolve_migration_database_url(
            fallback_url="sqlite:///dev_platform.db",
            app_env="production",
            env={},
        )
    assert ENV_MIGRATION_DATABASE_URL_FILE in str(exc_info.value)


def test_production_rejects_sqlite_url() -> None:
    with pytest.raises(RuntimeError, match="SQLite"):
        resolve_migration_database_url(
            app_env="production",
            env={ENV_MIGRATION_DATABASE_URL: "sqlite:///tmp_prod.db"},
        )


@pytest.mark.parametrize(
    "bad_driver_url",
    [
        f"postgresql://mip_migration_owner:{_SYNTH_PASS}@postgres:5432/mip_platform",
        f"postgres://mip_migration_owner:{_SYNTH_PASS}@postgres:5432/mip_platform",
        f"postgresql+psycopg2://mip_migration_owner:{_SYNTH_PASS}@postgres:5432/mip_platform",
        f"postgresql+asyncpg://mip_migration_owner:{_SYNTH_PASS}@postgres:5432/mip_platform",
        f"mysql+pymysql://mip_migration_owner:{_SYNTH_PASS}@postgres:5432/mip_platform",
    ],
)
def test_production_rejects_wrong_driver(bad_driver_url: str) -> None:
    with pytest.raises(RuntimeError) as exc_info:
        resolve_migration_database_url(
            app_env="production",
            env={ENV_MIGRATION_DATABASE_URL: bad_driver_url},
        )
    assert _SYNTH_PASS not in str(exc_info.value)
    assert "postgresql+psycopg" in str(exc_info.value)


@pytest.mark.parametrize(
    "bad_user",
    ["postgres", "mip_app_user", "mip_sandbox_owner", "admin", ""],
)
def test_production_rejects_wrong_migration_user(bad_user: str) -> None:
    url = f"postgresql+psycopg://{bad_user}:{_SYNTH_PASS}@postgres:5432/mip_platform"
    with pytest.raises(RuntimeError) as exc_info:
        resolve_migration_database_url(
            app_env="production",
            env={ENV_MIGRATION_DATABASE_URL: url},
        )
    assert _SYNTH_PASS not in str(exc_info.value)
    assert "mip_migration_owner" in str(exc_info.value)


@pytest.mark.parametrize(
    "incident_db",
    ["mip_platform_upgrade_test", "mip_platform_migration_test"],
)
def test_incident_databases_always_rejected(incident_db: str) -> None:
    url = f"postgresql+psycopg://mip_migration_owner:{_SYNTH_PASS}@postgres:5432/{incident_db}"
    for mode in ("production", "development"):
        with pytest.raises(RuntimeError) as exc_info:
            resolve_migration_database_url(
                app_env=mode,
                env={ENV_MIGRATION_DATABASE_URL: url},
            )
        assert _SYNTH_PASS not in str(exc_info.value)
        assert "incident" in str(exc_info.value).lower()


@pytest.mark.parametrize(
    "bad_db",
    [
        "mip_platform_test",
        "mip_sandbox_local01",
        "custom_test",
        "postgres",
        "template1",
        "mip_platform_dev",
        "other_db",
        "",
    ],
)
def test_production_rejects_test_and_wrong_databases(bad_db: str) -> None:
    url = f"postgresql+psycopg://mip_migration_owner:{_SYNTH_PASS}@postgres:5432/{bad_db}"
    with pytest.raises(RuntimeError) as exc_info:
        resolve_migration_database_url(
            app_env="production",
            env={ENV_MIGRATION_DATABASE_URL: url},
        )
    assert _SYNTH_PASS not in str(exc_info.value)


@pytest.mark.parametrize(
    "unsafe_url",
    [
        f"postgresql+psycopg://mip_migration_owner:{_SYNTH_PASS}@postgres:5433/mip_platform",
        f"postgresql+psycopg://mip_migration_owner:{_SYNTH_PASS}@127.0.0.1:5433/mip_platform",
        f"postgresql+psycopg://mip_migration_owner:{_SYNTH_PASS}@127.0.0.1:5432/mip_platform",
        f"postgresql+psycopg://mip_migration_owner:{_SYNTH_PASS}@localhost:5432/mip_platform",
        f"postgresql+psycopg://mip_migration_owner:{_SYNTH_PASS}@[::1]:5432/mip_platform",
    ],
)
def test_production_rejects_unsafe_localhost_and_port_5433(unsafe_url: str) -> None:
    with pytest.raises(RuntimeError) as exc_info:
        resolve_migration_database_url(
            app_env="production",
            env={ENV_MIGRATION_DATABASE_URL: unsafe_url},
        )
    assert _SYNTH_PASS not in str(exc_info.value)


@pytest.mark.parametrize(
    "bad_pass",
    [
        "",
        "CHANGE_ME_OWNER_PASSWORD",
        "CHANGE_ME_DEV_PASSWORD",
        "changeme",
        "password",
        "placeholder_pass",
        "Mip%402026",
        "postgres",
    ],
)
def test_production_rejects_empty_and_placeholder_passwords(bad_pass: str) -> None:
    url = f"postgresql+psycopg://mip_migration_owner:{bad_pass}@postgres:5432/mip_platform"
    with pytest.raises(RuntimeError) as exc_info:
        resolve_migration_database_url(
            app_env="production",
            env={ENV_MIGRATION_DATABASE_URL: url},
        )
    msg = str(exc_info.value)
    assert url not in msg
    if bad_pass and bad_pass.lower() not in {"password"}:
        assert bad_pass not in msg
    assert "placeholder" in msg.lower()


# ---------------------------------------------------------------------------
# C. Special-Character Passwords, Non-Prod Compatibility & Alembic env.py
# ---------------------------------------------------------------------------


def test_passwords_with_url_special_characters_and_percent_signs(tmp_path: Path) -> None:
    secret_file = tmp_path / "special_pw_url.txt"
    secret_file.write_text(VALID_PROD_SPECIAL_URL + "\n", encoding="utf-8")

    target = resolve_migration_database_url(
        app_env="production",
        env={ENV_MIGRATION_DATABASE_URL_FILE: str(secret_file)},
    )
    assert target.url.password == _SYNTH_SPECIAL_DECODED
    assert _SYNTH_SPECIAL_ENCODED not in target.redacted_url
    assert _SYNTH_SPECIAL_DECODED not in target.redacted_url
    assert _SYNTH_SPECIAL_DECODED not in repr(target)


def test_non_production_fallback_compatibility_preserves_protected_sqlite_guard() -> None:
    # Safe non-production disposable SQLite fallback succeeds when no migration env var is set
    target = resolve_migration_database_url(
        fallback_url="sqlite:///dev_platform.db",
        app_env="development",
        env={},
    )
    assert target.source == "fallback"
    assert target.drivername == "sqlite"

    # Protected backend/platform.db fallback still fails closed
    with pytest.raises(RuntimeError, match="Refusing to run Alembic migration"):
        resolve_migration_database_url(
            fallback_url=f"sqlite:///{(BACKEND_DIR / 'platform.db').as_posix()}",
            app_env="development",
            env={},
        )


def test_alembic_env_online_uses_resolved_url_object_without_config_interpolation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Stub alembic.context & sqlalchemy.create_engine to verify env.py with zero DB connections."""
    _clear_migration_env(monkeypatch)
    secret_file = tmp_path / "migration_secret_url.txt"
    secret_file.write_text(VALID_PROD_SPECIAL_URL + "\n", encoding="utf-8")
    monkeypatch.setenv("MIP_APP_ENV", "production")
    monkeypatch.setenv(ENV_MIGRATION_DATABASE_URL_FILE, str(secret_file))

    captured: dict[str, Any] = {}

    class _FakeConn:
        class dialect:
            name = "postgresql"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class _FakeEngine:
        def connect(self):
            return _FakeConn()

    def _fake_create_engine(url_arg: Any, **kwargs: Any) -> _FakeEngine:
        captured["url_arg"] = url_arg
        captured["kwargs"] = kwargs
        return _FakeEngine()

    class _DummyTx:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class _DummyConfig:
        config_file_name = None
        attributes: dict[str, Any] = {}

        def get_main_option(self, name: str) -> str | None:
            if name == "sqlalchemy.url":
                return "sqlite:///dev_platform.db"
            return None

    fake_alembic = types.ModuleType("alembic")

    class _DummyContext:
        config = _DummyConfig()

        @staticmethod
        def is_offline_mode() -> bool:
            return False

        @staticmethod
        def configure(**kwargs: Any) -> None:
            captured["configure_kwargs"] = kwargs

        @staticmethod
        def begin_transaction() -> _DummyTx:
            return _DummyTx()

        @staticmethod
        def run_migrations() -> None:
            captured["ran_migrations"] = True

    fake_alembic.context = _DummyContext  # type: ignore[attr-defined]

    import sqlalchemy

    monkeypatch.setitem(sys.modules, "alembic", fake_alembic)
    monkeypatch.setattr(sqlalchemy, "create_engine", _fake_create_engine)

    env_path = BACKEND_DIR / "alembic" / "env.py"
    spec = importlib.util.spec_from_file_location("_mip_test_alembic_env_e3d", env_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assert captured.get("ran_migrations") is True
    passed_url = captured["url_arg"]
    assert isinstance(passed_url, URL)
    assert passed_url.drivername == "postgresql+psycopg"
    assert passed_url.host == "postgres"
    assert passed_url.port == 5432
    assert passed_url.username == "mip_migration_owner"
    assert passed_url.database == "mip_platform"
    assert passed_url.password == _SYNTH_SPECIAL_DECODED
    assert captured["kwargs"]["connect_args"]["options"] == "-c timezone=UTC"
    assert captured["configure_kwargs"]["render_as_batch"] is False


# ---------------------------------------------------------------------------
# D. Docker Compose `mip-migrate` Service & Safety Boundary Tests (M6.3E-3D)
# ---------------------------------------------------------------------------


def test_compose_mip_migrate_service_design_and_profile_gating() -> None:
    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    assert "mip-migrate" in services
    mig = services["mip-migrate"]

    # Strictly profile-gated one-shot runner
    assert mig.get("profiles") == ["migrate"]
    assert str(mig.get("restart")) == "no"
    # Root Dockerfile + non-root hardened execution
    assert mig.get("build") == {"context": ".", "dockerfile": "Dockerfile"}
    assert str(mig.get("user")) == "10001:10001"
    assert mig.get("read_only") is True
    assert "no-new-privileges:true" in (mig.get("security_opt") or [])
    assert "ALL" in (mig.get("cap_drop") or [])
    # Network isolation: mip_internal ONLY, zero published ports
    assert mig.get("networks") == ["mip_internal"]
    assert not mig.get("ports")
    # Depends on postgres service_healthy
    assert mig.get("depends_on", {}).get("postgres", {}).get("condition") == "service_healthy"
    # Production mode + file-backed migration secret ONLY
    mig_env = mig.get("environment") or {}
    assert mig_env.get("MIP_APP_ENV") == "production"
    assert mig_env.get("MIP_MIGRATION_DATABASE_URL_FILE") == "/run/secrets/mip_migration_database_url"
    assert "MIP_MIGRATION_DATABASE_URL" not in mig_env
    assert "DATABASE_URL" not in mig_env
    assert mig.get("secrets") == ["mip_migration_database_url"]
    # Explicit Alembic upgrade head CLI command only (no role/DB/seed commands)
    assert mig.get("command") == ["alembic", "upgrade", "head"]
    # Disable inherited HTTP /health/live probe ONLY on one-shot mip-migrate
    assert mig.get("healthcheck") == {"disable": True}
    assert "healthcheck" not in services["mip-backend"] or services["mip-backend"]["healthcheck"].get("disable") is not True
    pg_hc = services["postgres"].get("healthcheck") or {}
    assert "pg_isready" in " ".join(pg_hc.get("test", []))

    # Top-level secret file mapping exists under ./secrets/
    top_secret = compose.get("secrets", {}).get("mip_migration_database_url")
    assert top_secret == {"file": "./secrets/mip_migration_database_url.txt"}


def test_backend_does_not_depend_on_migration_and_no_role_bootstrap_script() -> None:
    compose_text = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    compose = yaml.safe_load(compose_text)
    services = compose["services"]

    # Backend must NOT depend on mip-migrate
    be_depends = services["mip-backend"].get("depends_on") or {}
    assert "mip-migrate" not in be_depends
    assert set(be_depends.keys()) == {"postgres"}

    # No /docker-entrypoint-initdb.d mount or role creation SQL script anywhere in Compose
    assert "docker-entrypoint-initdb.d" not in compose_text.lower()
    assert "create role" not in compose_text.lower()
    assert "create database" not in compose_text.lower()


def test_alembic_revisions_0001_to_0005_unmodified_against_head() -> None:
    versions_dir = BACKEND_DIR / "alembic" / "versions"
    expected_revisions = sorted(p.name for p in versions_dir.glob("000*.py"))
    assert expected_revisions == [
        "0001_initial_campaign_schema.py",
        "0002_auth_and_crm_schema.py",
        "0003_postgresql_restructured_schema.py",
        "0004_m6_1b_api_completion.py",
        "0005_m6_1c_database_hardening.py",
    ]
    diff_out = subprocess.check_output(
        ["git", "-C", str(REPO_ROOT), "diff", "HEAD", "--", "backend/alembic/versions"],
        text=True,
    )
    assert diff_out == "", f"Alembic revisions 0001-0005 must remain untouched: {diff_out}"


# ---------------------------------------------------------------------------
# E. M-01 Production Hostname Validation Tests (Offline, Zero DB/DNS)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "unsafe_host",
    [
        "127.0.0.1",
        "127.0.0.2",
        "127.255.255.254",
        "[::1]",
        "0.0.0.0",
        "[::]",
        "169.254.169.254",
        "224.0.0.1",
        "localhost",
        "localhost.",
        "LOCALHOST.",
        "localhost.localdomain",
        "example.localhost",
        "db.example.localhost.",
        "host.docker.internal",
        "HOST.DOCKER.INTERNAL.",
        "-postgres",
        "postgres-",
        "a..b.example.com",
        ".example.com",
        "example.com..",
        ("a" * 64) + ".example.com",
        ("a." * 128) + "com",
        "bad_host.example.com",
        "127.0.0.999",
    ],
)
def test_production_rejects_unsafe_and_malformed_hostnames(unsafe_host: str) -> None:
    url = f"postgresql+psycopg://mip_migration_owner:{_SYNTH_PASS}@{unsafe_host}:5432/mip_platform"
    with pytest.raises(RuntimeError) as exc_info:
        resolve_migration_database_url(
            app_env="production",
            env={ENV_MIGRATION_DATABASE_URL: url},
        )
    assert _SYNTH_PASS not in str(exc_info.value)


@pytest.mark.parametrize(
    "valid_host",
    [
        "postgres",
        "db.prod.example.com",
        "db-01.prod.example.com.",
        "10.0.12.34",
        "172.20.5.10",
    ],
)
def test_production_accepts_valid_compose_fqdn_and_private_vpc_hosts(valid_host: str) -> None:
    url = f"postgresql+psycopg://mip_migration_owner:{_SYNTH_PASS}@{valid_host}:5432/mip_platform"
    target = resolve_migration_database_url(
        app_env="production",
        env={ENV_MIGRATION_DATABASE_URL: url},
    )
    assert target.host == valid_host
    assert target.port == 5432
    assert target.database == "mip_platform"
    assert _SYNTH_PASS not in target.redacted_url
