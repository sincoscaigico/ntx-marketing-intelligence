"""Focused Unit & In-Memory Tests for M6.3E-2 Security Hardening.

Zero PostgreSQL connections; uses exclusively `tmp_path` files, monkeypatch,
mocked SQLAlchemy/Alembic engine factories, in-memory SQLite, and isolated
FastAPI app instances built via `create_app()`.
"""

from __future__ import annotations

import importlib.util
import logging
from pathlib import Path
import sys
import types

from fastapi import APIRouter, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from pydantic import BaseModel
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import (  # noqa: E402
    ALLOWED_CORS_HEADERS,
    ALLOWED_CORS_METHODS,
    DEFAULT_DEV_CORS_ORIGINS,
    EXPOSED_CORS_HEADERS,
    Settings,
    resolve_cors_configuration,
    resolve_metrics_configuration,
    resolve_postgres_tls_config,
    resolve_secret_value,
    settings,
    validate_proxy_configuration,
    validate_runtime_database_startup,
)
from app.core.logging_config import (  # noqa: E402
    RequestCorrelationMiddleware,
    StructuredJsonFormatter,
    redact_sensitive_text,
)
from app.core.security import (  # noqa: E402
    _resolve_and_validate_jwt_secret,
    resolve_optional_intake_hmac_secret,
    validate_security_startup,
)
from app.core.security_headers import (  # noqa: E402
    SecurityHeadersMiddleware,
    should_apply_no_store,
)
import app.db.session as session_module  # noqa: E402
import app.main as main_module  # noqa: E402
from app.services.public_intake_guard_service import (  # noqa: E402
    _get_hmac_key_bytes,
    resolve_trusted_client_ip,
)


STRONG_JWT_SECRET = "mip-prod-jwt-secret-key-minimum-32-chars-2026-alpha"
STRONG_HMAC_SECRET = "mip-prod-intake-hmac-secret-minimum-32-chars-2026-beta"
STRONG_METRICS_TOKEN = "mip-prod-metrics-bearer-token-2026-gamma"
STRONG_PG_URL = "postgresql+psycopg://mip_app_user:UltraStrongProdPass99!@postgres:5432/mip_platform"


def _clear_secret_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate tests from any host environment or local .env Settings values."""
    for env_key in (
        "DATABASE_URL",
        "DATABASE_URL_FILE",
        "MIP_JWT_SECRET_KEY",
        "MIP_JWT_SECRET_KEY_FILE",
        "MIP_INTAKE_HMAC_SECRET",
        "MIP_INTAKE_HMAC_SECRET_FILE",
        "MIP_METRICS_TOKEN",
        "MIP_METRICS_TOKEN_FILE",
        "MIP_DB_SSLMODE",
        "MIP_DB_SSLROOTCERT",
        "MIP_DB_REQUIRE_TLS",
        "CORS_ORIGINS",
        "MIP_TRUSTED_PROXIES",
        "MIP_TRUST_TESTCLIENT_FORWARDED_HEADERS",
    ):
        monkeypatch.delenv(env_key, raising=False)
    monkeypatch.setattr(settings, "database_url", None)
    monkeypatch.setattr(settings, "database_url_file", None)
    monkeypatch.setattr(settings, "mip_jwt_secret_key", None)
    monkeypatch.setattr(settings, "mip_jwt_secret_key_file", None)
    monkeypatch.setattr(settings, "mip_intake_hmac_secret", None)
    monkeypatch.setattr(settings, "mip_intake_hmac_secret_file", None)
    monkeypatch.setattr(settings, "mip_metrics_token", "")
    monkeypatch.setattr(settings, "mip_metrics_token_file", None)
    monkeypatch.setattr(settings, "mip_db_sslmode", None)
    monkeypatch.setattr(settings, "mip_db_sslrootcert", None)
    monkeypatch.setattr(settings, "mip_db_require_tls", False)
    monkeypatch.setattr(settings, "cors_origins", list(DEFAULT_DEV_CORS_ORIGINS))
    monkeypatch.setattr(settings, "mip_trusted_proxies", "")
    monkeypatch.setattr(settings, "mip_trust_testclient_forwarded_headers", True)


# =============================================================================
# A. Secret-File Support (`*_FILE`) Tests
# =============================================================================


@pytest.mark.parametrize(
    "direct_env,file_env,sample_val",
    [
        ("DATABASE_URL", "DATABASE_URL_FILE", STRONG_PG_URL),
        ("MIP_JWT_SECRET_KEY", "MIP_JWT_SECRET_KEY_FILE", STRONG_JWT_SECRET),
        ("MIP_INTAKE_HMAC_SECRET", "MIP_INTAKE_HMAC_SECRET_FILE", STRONG_HMAC_SECRET),
        ("MIP_METRICS_TOKEN", "MIP_METRICS_TOKEN_FILE", STRONG_METRICS_TOKEN),
    ],
)
def test_secret_file_pairs_file_only_direct_only_utf8_and_newline_trimming(
    monkeypatch, tmp_path, direct_env, file_env, sample_val
):
    _clear_secret_env(monkeypatch)

    # 1. File-only resolution with UTF-8 + leading/trailing whitespace & CRLF newlines
    secret_file = tmp_path / f"{file_env.lower()}.txt"
    secret_file.write_text(f"  {sample_val}\r\n", encoding="utf-8")
    monkeypatch.setenv(file_env, str(secret_file))
    assert resolve_secret_value(direct_env, file_env) == sample_val

    # 2. Direct-only resolution (with reflected Settings value -> NO false conflict)
    monkeypatch.delenv(file_env, raising=False)
    monkeypatch.setenv(direct_env, f" {sample_val} \n")
    assert (
        resolve_secret_value(
            direct_env,
            file_env,
            settings_value=sample_val,
            settings_file_value=None,
        )
        == sample_val
    )

    # 3. File-only reflected in both os.environ and Settings -> NO false conflict
    monkeypatch.delenv(direct_env, raising=False)
    monkeypatch.setenv(file_env, str(secret_file))
    assert (
        resolve_secret_value(
            direct_env,
            file_env,
            settings_value=None,
            settings_file_value=str(secret_file),
        )
        == sample_val
    )


def test_secret_file_error_handling_never_leaks_paths_or_secret_values(monkeypatch, tmp_path):
    _clear_secret_env(monkeypatch)
    host_marker = "TOP_SECRET_HOST_DIR_98765"
    secret_dir = tmp_path / host_marker
    secret_dir.mkdir()

    # 1. Missing file
    missing = secret_dir / "missing_secret.txt"
    monkeypatch.setenv("MIP_JWT_SECRET_KEY_FILE", str(missing))
    with pytest.raises(RuntimeError) as exc_missing:
        resolve_secret_value("MIP_JWT_SECRET_KEY", "MIP_JWT_SECRET_KEY_FILE")
    assert "MIP_JWT_SECRET_KEY_FILE" in str(exc_missing.value)
    assert host_marker not in str(exc_missing.value)
    assert "missing_secret.txt" not in str(exc_missing.value)

    # 2. Directory path
    monkeypatch.setenv("MIP_JWT_SECRET_KEY_FILE", str(secret_dir))
    with pytest.raises(RuntimeError) as exc_dir:
        resolve_secret_value("MIP_JWT_SECRET_KEY", "MIP_JWT_SECRET_KEY_FILE")
    assert "MIP_JWT_SECRET_KEY_FILE" in str(exc_dir.value)
    assert host_marker not in str(exc_dir.value)

    # 3. Empty file
    empty_file = secret_dir / "empty.txt"
    empty_file.write_text("", encoding="utf-8")
    monkeypatch.setenv("MIP_JWT_SECRET_KEY_FILE", str(empty_file))
    with pytest.raises(RuntimeError) as exc_empty:
        resolve_secret_value("MIP_JWT_SECRET_KEY", "MIP_JWT_SECRET_KEY_FILE")
    assert "empty" in str(exc_empty.value).lower()
    assert host_marker not in str(exc_empty.value)

    # 4. Whitespace-only file
    ws_file = secret_dir / "whitespace.txt"
    ws_file.write_text("   \r\n\t  \n", encoding="utf-8")
    monkeypatch.setenv("MIP_JWT_SECRET_KEY_FILE", str(ws_file))
    with pytest.raises(RuntimeError) as exc_ws:
        resolve_secret_value("MIP_JWT_SECRET_KEY", "MIP_JWT_SECRET_KEY_FILE")
    assert "empty" in str(exc_ws.value).lower()
    assert host_marker not in str(exc_ws.value)

    # 5. Invalid UTF-8 bytes
    bad_utf8 = secret_dir / "bad_utf8.bin"
    bad_utf8.write_bytes(b"\xff\xfe\xfdSUPER_SECRET_BYTES")
    monkeypatch.setenv("MIP_JWT_SECRET_KEY_FILE", str(bad_utf8))
    with pytest.raises(RuntimeError) as exc_utf8:
        resolve_secret_value("MIP_JWT_SECRET_KEY", "MIP_JWT_SECRET_KEY_FILE")
    assert "MIP_JWT_SECRET_KEY_FILE" in str(exc_utf8.value)
    assert host_marker not in str(exc_utf8.value)
    assert "SUPER_SECRET_BYTES" not in str(exc_utf8.value)
    assert exc_utf8.value.__cause__ is None

    # 6. Unreadable file (OSError / PermissionError)
    unreadable = secret_dir / "unreadable.txt"
    unreadable.write_text(STRONG_JWT_SECRET, encoding="utf-8")
    monkeypatch.setenv("MIP_JWT_SECRET_KEY_FILE", str(unreadable))

    def _raise_perm(self, *args, **kwargs):
        raise PermissionError(13, "Permission denied", str(unreadable))

    monkeypatch.setattr(Path, "read_text", _raise_perm)
    with pytest.raises(RuntimeError) as exc_perm:
        resolve_secret_value("MIP_JWT_SECRET_KEY", "MIP_JWT_SECRET_KEY_FILE")
    assert "MIP_JWT_SECRET_KEY_FILE" in str(exc_perm.value)
    assert host_marker not in str(exc_perm.value)
    assert STRONG_JWT_SECRET not in str(exc_perm.value)
    assert exc_perm.value.__cause__ is None


def test_secret_file_conflicts_in_env_and_cross_source_settings(monkeypatch, tmp_path):
    _clear_secret_env(monkeypatch)
    secret_file = tmp_path / "secret_file.txt"
    secret_file.write_text(STRONG_JWT_SECRET, encoding="utf-8")

    # 1. Both in os.environ -> fail closed without leaking value or path
    monkeypatch.setenv("MIP_JWT_SECRET_KEY", STRONG_JWT_SECRET)
    monkeypatch.setenv("MIP_JWT_SECRET_KEY_FILE", str(secret_file))
    with pytest.raises(RuntimeError) as exc_both:
        resolve_secret_value("MIP_JWT_SECRET_KEY", "MIP_JWT_SECRET_KEY_FILE")
    msg = str(exc_both.value)
    assert "MIP_JWT_SECRET_KEY" in msg and "MIP_JWT_SECRET_KEY_FILE" in msg
    assert STRONG_JWT_SECRET not in msg
    assert str(secret_file) not in msg

    # 2. Cross-source conflict: Settings/.env has direct value, os.environ has *_FILE
    monkeypatch.delenv("MIP_JWT_SECRET_KEY", raising=False)
    monkeypatch.setenv("MIP_JWT_SECRET_KEY_FILE", str(secret_file))
    with pytest.raises(RuntimeError, match="MIP_JWT_SECRET_KEY.*MIP_JWT_SECRET_KEY_FILE"):
        resolve_secret_value(
            "MIP_JWT_SECRET_KEY",
            "MIP_JWT_SECRET_KEY_FILE",
            settings_value=STRONG_JWT_SECRET,
            settings_file_value=None,
        )

    # 3. Cross-source conflict: os.environ has direct value, Settings/.env has *_FILE
    monkeypatch.delenv("MIP_JWT_SECRET_KEY_FILE", raising=False)
    monkeypatch.setenv("MIP_JWT_SECRET_KEY", STRONG_JWT_SECRET)
    with pytest.raises(RuntimeError, match="MIP_JWT_SECRET_KEY.*MIP_JWT_SECRET_KEY_FILE"):
        resolve_secret_value(
            "MIP_JWT_SECRET_KEY",
            "MIP_JWT_SECRET_KEY_FILE",
            settings_value=None,
            settings_file_value=str(secret_file),
        )


def test_secret_file_integration_for_db_jwt_hmac_metrics_and_redaction(monkeypatch, tmp_path):
    _clear_secret_env(monkeypatch)

    db_file = tmp_path / "db_url.txt"
    jwt_file = tmp_path / "jwt_secret.txt"
    hmac_file = tmp_path / "hmac_secret.txt"
    metrics_file = tmp_path / "metrics_token.txt"

    db_file.write_text(STRONG_PG_URL + "\n", encoding="utf-8")
    jwt_file.write_text(STRONG_JWT_SECRET + "\n", encoding="utf-8")
    hmac_file.write_text(STRONG_HMAC_SECRET + "\n", encoding="utf-8")
    metrics_file.write_text(STRONG_METRICS_TOKEN + "\n", encoding="utf-8")

    # 1. DATABASE_URL_FILE integrated into Settings.effective_database_url & validate_runtime_database_startup
    monkeypatch.setenv("DATABASE_URL_FILE", str(db_file))
    s = Settings(_env_file=None)
    assert s.effective_database_url == STRONG_PG_URL
    meta = validate_runtime_database_startup(app_env="production")
    assert meta["database"] == "mip_platform"
    assert meta["host"] == "postgres"
    assert "UltraStrongProdPass99!" not in str(meta["redacted_url"])

    # 2. MIP_JWT_SECRET_KEY_FILE integrated into _resolve_and_validate_jwt_secret & validate_security_startup
    monkeypatch.setenv("MIP_JWT_SECRET_KEY_FILE", str(jwt_file))
    assert _resolve_and_validate_jwt_secret(app_env="production") == STRONG_JWT_SECRET
    # HMAC genuinely unset -> falls back cleanly to JWT secret
    assert resolve_optional_intake_hmac_secret(app_env="production") is None
    assert _get_hmac_key_bytes() == STRONG_JWT_SECRET.encode("utf-8")

    # 3. Explicit missing MIP_INTAKE_HMAC_SECRET_FILE must NEVER silently fall back to JWT
    monkeypatch.setenv("MIP_INTAKE_HMAC_SECRET_FILE", str(tmp_path / "nonexistent_hmac.txt"))
    with pytest.raises(RuntimeError, match="MIP_INTAKE_HMAC_SECRET_FILE"):
        _get_hmac_key_bytes()
    with pytest.raises(RuntimeError, match="MIP_INTAKE_HMAC_SECRET_FILE"):
        validate_security_startup(app_env="development")

    # 4. Production rejects weak/placeholder explicit HMAC secret, dev preserves placeholder compatibility
    monkeypatch.delenv("MIP_INTAKE_HMAC_SECRET_FILE", raising=False)
    monkeypatch.setenv("MIP_INTAKE_HMAC_SECRET", "CHANGE_ME_TO_A_32_PLUS_CHARACTER_HIGH_ENTROPY_HMAC_SECRET")
    assert resolve_optional_intake_hmac_secret(app_env="development") is not None
    with pytest.raises(RuntimeError, match="MIP_INTAKE_HMAC_SECRET"):
        validate_security_startup(app_env="production")

    monkeypatch.setenv("MIP_INTAKE_HMAC_SECRET", "too-short-hmac")
    with pytest.raises(RuntimeError, match="MIP_INTAKE_HMAC_SECRET"):
        validate_security_startup(app_env="production")

    # Valid HMAC file succeeds in production
    monkeypatch.delenv("MIP_INTAKE_HMAC_SECRET", raising=False)
    monkeypatch.setenv("MIP_INTAKE_HMAC_SECRET_FILE", str(hmac_file))
    validate_security_startup(app_env="production")
    assert _get_hmac_key_bytes() == STRONG_HMAC_SECRET.encode("utf-8")

    # 5. MIP_METRICS_TOKEN_FILE works with M6.3E-1 protected /metrics endpoint
    monkeypatch.setenv("MIP_METRICS_ENABLED", "true")
    monkeypatch.setenv("MIP_METRICS_TOKEN_FILE", str(metrics_file))
    m_cfg = resolve_metrics_configuration()
    assert m_cfg["metrics_enabled"] is True
    assert m_cfg["metrics_token"] == STRONG_METRICS_TOKEN

    test_app = main_module.create_app(app_env="testing")
    with TestClient(test_app) as client:
        assert client.get("/metrics").status_code == 401
        ok_resp = client.get("/metrics", headers={"Authorization": f"Bearer {STRONG_METRICS_TOKEN}"})
        assert ok_resp.status_code == 200
        assert STRONG_METRICS_TOKEN not in ok_resp.text

    # 6. Log redaction scrubs mip_intake_hmac_secret as well as JWT/metrics tokens
    raw_log = (
        f"mip_intake_hmac_secret={STRONG_HMAC_SECRET} "
        f"mip_jwt_secret_key={STRONG_JWT_SECRET} "
        f"Authorization: Bearer {STRONG_METRICS_TOKEN}"
    )
    scrubbed = redact_sensitive_text(raw_log)
    assert STRONG_HMAC_SECRET not in scrubbed
    assert STRONG_JWT_SECRET not in scrubbed
    assert STRONG_METRICS_TOKEN not in scrubbed


# =============================================================================
# B. PostgreSQL TLS Configuration Tests (Zero PostgreSQL Connections)
# =============================================================================


@pytest.mark.parametrize("mode", ["disable", "allow", "prefer", "require", "verify-ca", "verify-full"])
def test_postgres_tls_accepts_all_six_valid_sslmodes(monkeypatch, mode):
    _clear_secret_env(monkeypatch)
    monkeypatch.setenv("MIP_DB_SSLMODE", mode)
    cfg = resolve_postgres_tls_config(STRONG_PG_URL)
    assert cfg["sslmode"] == mode
    assert cfg["connect_args"] == {"sslmode": mode}
    assert cfg["tls_enforced"] is (mode in {"require", "verify-ca", "verify-full"})


def test_postgres_tls_rejects_invalid_sslmode_and_url_env_conflicts(monkeypatch, tmp_path):
    _clear_secret_env(monkeypatch)

    # 1. Invalid sslmode
    monkeypatch.setenv("MIP_DB_SSLMODE", "strict-tls")
    with pytest.raises(ValueError, match="Invalid PostgreSQL sslmode"):
        resolve_postgres_tls_config(STRONG_PG_URL)

    # 2. URL-only sslmode (no duplicate connect_args override)
    monkeypatch.delenv("MIP_DB_SSLMODE", raising=False)
    url_with_ssl = f"{STRONG_PG_URL}?sslmode=require"
    cfg_url_only = resolve_postgres_tls_config(url_with_ssl)
    assert cfg_url_only["sslmode"] == "require"
    assert cfg_url_only["tls_enforced"] is True
    assert "sslmode" not in cfg_url_only["connect_args"]

    # 3. Matching URL and env sslmode -> accepted cleanly without duplicate override
    monkeypatch.setenv("MIP_DB_SSLMODE", "require")
    cfg_match = resolve_postgres_tls_config(url_with_ssl)
    assert cfg_match["sslmode"] == "require"
    assert cfg_match["connect_args"] == {}

    # 4. Conflicting URL vs env sslmode -> rejected without leaking password
    monkeypatch.setenv("MIP_DB_SSLMODE", "verify-full")
    with pytest.raises(ValueError) as exc_conflict:
        resolve_postgres_tls_config(url_with_ssl)
    assert "conflict" in str(exc_conflict.value).lower()
    assert "UltraStrongProdPass99!" not in str(exc_conflict.value)

    # 5. Conflicting URL vs env sslrootcert -> rejected without leaking cert paths
    monkeypatch.delenv("MIP_DB_SSLMODE", raising=False)
    ca1 = tmp_path / "CA_DIR_ONE" / "ca1.crt"
    ca2 = tmp_path / "CA_DIR_TWO" / "ca2.crt"
    ca1.parent.mkdir()
    ca2.parent.mkdir()
    ca1.write_text("-----BEGIN CERTIFICATE-----\nFAKE\n-----END CERTIFICATE-----\n", encoding="utf-8")
    ca2.write_text("-----BEGIN CERTIFICATE-----\nFAKE\n-----END CERTIFICATE-----\n", encoding="utf-8")

    monkeypatch.setenv("MIP_DB_SSLROOTCERT", str(ca2))
    with pytest.raises(ValueError) as exc_cert_conflict:
        resolve_postgres_tls_config(f"{STRONG_PG_URL}?sslrootcert={ca1}")
    assert "sslrootcert" in str(exc_cert_conflict.value)
    assert "CA_DIR_ONE" not in str(exc_cert_conflict.value)
    assert "CA_DIR_TWO" not in str(exc_cert_conflict.value)


def test_postgres_tls_sslrootcert_validation_and_system_ca_store(monkeypatch, tmp_path):
    _clear_secret_env(monkeypatch)

    # System CA store allowed when verify-ca / verify-full has no explicit sslrootcert
    for mode in ("verify-ca", "verify-full"):
        monkeypatch.setenv("MIP_DB_SSLMODE", mode)
        cfg = resolve_postgres_tls_config(STRONG_PG_URL)
        assert cfg["sslmode"] == mode
        assert cfg["sslrootcert"] is None
        assert cfg["connect_args"] == {"sslmode": mode}

    # Explicit readable sslrootcert succeeds
    ca_dir = tmp_path / "PRIVATE_CA_HOST_PATH"
    ca_dir.mkdir()
    ca_file = ca_dir / "root.crt"
    ca_file.write_text("-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----\n", encoding="utf-8")
    monkeypatch.setenv("MIP_DB_SSLMODE", "verify-full")
    monkeypatch.setenv("MIP_DB_SSLROOTCERT", str(ca_file))
    cfg_ca = resolve_postgres_tls_config(STRONG_PG_URL)
    assert cfg_ca["connect_args"] == {"sslmode": "verify-full", "sslrootcert": str(ca_file)}

    # Missing sslrootcert fails closed without leaking host path
    missing_ca = ca_dir / "missing_ca.crt"
    monkeypatch.setenv("MIP_DB_SSLROOTCERT", str(missing_ca))
    with pytest.raises(RuntimeError) as exc_missing:
        resolve_postgres_tls_config(STRONG_PG_URL)
    assert "MIP_DB_SSLROOTCERT" in str(exc_missing.value)
    assert "PRIVATE_CA_HOST_PATH" not in str(exc_missing.value)
    assert "missing_ca.crt" not in str(exc_missing.value)

    # Directory path fails closed without leaking path
    monkeypatch.setenv("MIP_DB_SSLROOTCERT", str(ca_dir))
    with pytest.raises(RuntimeError) as exc_dir:
        resolve_postgres_tls_config(STRONG_PG_URL)
    assert "MIP_DB_SSLROOTCERT" in str(exc_dir.value)
    assert "PRIVATE_CA_HOST_PATH" not in str(exc_dir.value)


def test_postgres_require_tls_policy_and_production_warning(monkeypatch, caplog):
    _clear_secret_env(monkeypatch)

    # Default MIP_DB_REQUIRE_TLS=false allows unset/prefer
    cfg_default = resolve_postgres_tls_config(STRONG_PG_URL)
    assert cfg_default["require_tls"] is False
    assert cfg_default["tls_enforced"] is False

    # MIP_DB_REQUIRE_TLS=true rejects unset, disable, allow, prefer
    monkeypatch.setenv("MIP_DB_REQUIRE_TLS", "true")
    for non_enforcing in (None, "disable", "allow", "prefer"):
        if non_enforcing is None:
            monkeypatch.delenv("MIP_DB_SSLMODE", raising=False)
        else:
            monkeypatch.setenv("MIP_DB_SSLMODE", non_enforcing)
        with pytest.raises(RuntimeError, match="MIP_DB_REQUIRE_TLS"):
            resolve_postgres_tls_config(STRONG_PG_URL)

    # MIP_DB_REQUIRE_TLS=true accepts require, verify-ca, verify-full
    for enforcing in ("require", "verify-ca", "verify-full"):
        monkeypatch.setenv("MIP_DB_SSLMODE", enforcing)
        cfg_ok = resolve_postgres_tls_config(STRONG_PG_URL)
        assert cfg_ok["tls_enforced"] is True

    # Production startup emits warning when MIP_DB_REQUIRE_TLS=false and TLS is not enforced
    _clear_secret_env(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", STRONG_PG_URL)
    monkeypatch.setenv("MIP_JWT_SECRET_KEY", STRONG_JWT_SECRET)
    monkeypatch.setenv("CORS_ORIGINS", "https://app.example.com")
    monkeypatch.setenv("MIP_DB_SSLMODE", "prefer")

    prod_app = main_module.create_app(app_env="production")
    with caplog.at_level(logging.INFO, logger="mip.app"):
        with TestClient(prod_app):
            pass

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING and "TLS" in r.getMessage()]
    assert len(warnings) == 1
    assert getattr(warnings[0], "db_sslmode", None) == "prefer"
    # Verify structured startup info log includes db_sslmode and zero password leakage
    formatter = StructuredJsonFormatter()
    rendered_logs = "\n".join(formatter.format(r) for r in caplog.records)
    assert '"db_sslmode": "prefer"' in rendered_logs
    assert "UltraStrongProdPass99!" not in rendered_logs


def test_build_engine_passes_tls_only_to_postgresql_never_sqlite(monkeypatch, tmp_path):
    _clear_secret_env(monkeypatch)
    ca_file = tmp_path / "pg_ca.crt"
    ca_file.write_text("-----BEGIN CERTIFICATE-----\nCA\n-----END CERTIFICATE-----\n", encoding="utf-8")
    monkeypatch.setenv("MIP_DB_SSLMODE", "verify-full")
    monkeypatch.setenv("MIP_DB_SSLROOTCERT", str(ca_file))

    # 1. PostgreSQL branch passes sslmode & sslrootcert into mocked create_engine
    captured: dict[str, object] = {}

    class _DummyEngine:
        pass

    def fake_create_engine(url, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return _DummyEngine()

    monkeypatch.setattr(session_module, "create_engine", fake_create_engine)
    monkeypatch.setattr(session_module, "attach_slow_query_listener", lambda _eng: None)
    session_module.build_engine(STRONG_PG_URL, require_postgresql=True)

    connect_args = captured["kwargs"]["connect_args"]
    assert connect_args["options"] == "-c timezone=UTC"
    assert connect_args["connect_timeout"] >= 1
    assert connect_args["sslmode"] == "verify-full"
    assert connect_args["sslrootcert"] == str(ca_file)
    assert captured["kwargs"]["pool_pre_ping"] is True

    # 2. SQLite branch NEVER receives sslmode or sslrootcert
    captured.clear()
    monkeypatch.undo()
    _clear_secret_env(monkeypatch)
    monkeypatch.setenv("MIP_DB_SSLMODE", "verify-full")
    monkeypatch.setenv("MIP_DB_SSLROOTCERT", str(ca_file))
    sqlite_eng = session_module.build_engine("sqlite:///:memory:")
    try:
        assert sqlite_eng.dialect.name == "sqlite"
    finally:
        sqlite_eng.dispose()


def test_alembic_env_uses_consistent_resolved_tls_connect_args(monkeypatch, tmp_path):
    """Static/mocked verification of backend/alembic/env.py without executing Alembic or PG."""
    _clear_secret_env(monkeypatch)
    ca_file = tmp_path / "alembic_ca.crt"
    ca_file.write_text("-----BEGIN CERTIFICATE-----\nCA\n-----END CERTIFICATE-----\n", encoding="utf-8")
    monkeypatch.setenv("MIP_DB_SSLMODE", "verify-full")
    monkeypatch.setenv("MIP_DB_SSLROOTCERT", str(ca_file))

    env_path = BACKEND_DIR / "alembic" / "env.py"
    source = env_path.read_text(encoding="utf-8")
    assert "resolve_postgres_tls_config" in source
    assert "_build_online_connect_args" in source

    # Load env.py with a stubbed alembic.context so zero migrations execute
    fake_alembic = types.ModuleType("alembic")

    class _DummyConfig:
        config_file_name = None
        attributes: dict = {}

        def get_main_option(self, _key):
            return STRONG_PG_URL

        def get_section(self, _sec, default=None):
            return {}

    class _DummyContext:
        config = _DummyConfig()

        @staticmethod
        def is_offline_mode():
            return True

        @staticmethod
        def configure(**_kwargs):
            return None

        @staticmethod
        def begin_transaction():
            class _CM:
                def __enter__(self):
                    return None

                def __exit__(self, *args):
                    return False

            return _CM()

        @staticmethod
        def run_migrations():
            return None

    fake_alembic.context = _DummyContext  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "alembic", fake_alembic)
    spec = importlib.util.spec_from_file_location("_mip_test_alembic_env", env_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    pg_args = mod._build_online_connect_args(STRONG_PG_URL)
    assert pg_args == {
        "options": "-c timezone=UTC",
        "sslmode": "verify-full",
        "sslrootcert": str(ca_file),
    }
    sqlite_args = mod._build_online_connect_args("sqlite:///:memory:")
    assert sqlite_args == {"options": "-c timezone=UTC"}


# =============================================================================
# C. Production CORS and Trusted-Proxy Guardrails Tests
# =============================================================================


def test_cors_dev_and_testing_defaults_and_parsing(monkeypatch):
    _clear_secret_env(monkeypatch)

    # Existing development & testing defaults preserved
    dev_cfg = resolve_cors_configuration(app_env="development")
    assert dev_cfg["allow_origins"] == list(DEFAULT_DEV_CORS_ORIGINS)
    assert dev_cfg["allow_methods"] == ALLOWED_CORS_METHODS
    assert dev_cfg["allow_headers"] == ALLOWED_CORS_HEADERS
    assert dev_cfg["expose_headers"] == EXPOSED_CORS_HEADERS

    test_cfg = resolve_cors_configuration(app_env="testing")
    assert test_cfg["allow_origins"] == list(DEFAULT_DEV_CORS_ORIGINS)

    # JSON list parsing
    monkeypatch.setenv("CORS_ORIGINS", '["https://app.example.com", "https://admin.example.com:8443"]')
    json_cfg = resolve_cors_configuration(app_env="production")
    assert json_cfg["allow_origins"] == ["https://app.example.com", "https://admin.example.com:8443"]

    # Comma-separated parsing
    monkeypatch.setenv("CORS_ORIGINS", "https://a.example.com, https://b.example.com")
    csv_cfg = resolve_cors_configuration(app_env="production")
    assert csv_cfg["allow_origins"] == ["https://a.example.com", "https://b.example.com"]


@pytest.mark.parametrize(
    "bad_origins",
    [
        None,  # missing explicit origins in production
        "",
        "*",
        '["*"]',
        "https://app.example.com,*",
        "http://app.example.com",
        "http://localhost:5173",
        "https://app.example.com/",
        "https://app.example.com/api",
        "https://app.example.com?foo=bar",
        "https://app.example.com#section",
        "https://app.example.com:",
        "not-a-valid-origin",
        '["https://app.example.com", ""]',
        "[invalid-json",
    ],
)
def test_cors_production_rejects_missing_wildcard_non_https_and_malformed_origins(monkeypatch, bad_origins):
    _clear_secret_env(monkeypatch)
    if bad_origins is not None:
        monkeypatch.setenv("CORS_ORIGINS", bad_origins)

    with pytest.raises(RuntimeError):
        resolve_cors_configuration(app_env="production")

    # Verify lifespan fails closed too
    monkeypatch.setenv("DATABASE_URL", STRONG_PG_URL)
    monkeypatch.setenv("MIP_JWT_SECRET_KEY", STRONG_JWT_SECRET)
    prod_app = main_module.create_app(app_env="production")
    with pytest.raises(RuntimeError):
        with TestClient(prod_app):
            pass


def test_cors_preflight_uses_narrowed_allowlists_and_exposes_request_id(monkeypatch):
    _clear_secret_env(monkeypatch)
    test_app = main_module.create_app(
        app_env="testing",
        cors_origins=["https://app.example.com"],
    )
    with TestClient(test_app) as client:
        pre = client.options(
            "/health/live",
            headers={
                "Origin": "https://app.example.com",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Authorization, Content-Type, X-Request-ID",
            },
        )
        assert pre.status_code == 200
        assert pre.headers["access-control-allow-origin"] == "https://app.example.com"
        assert pre.headers["access-control-allow-credentials"] == "true"
        allowed_methods = {m.strip() for m in pre.headers["access-control-allow-methods"].split(",")}
        assert allowed_methods == set(ALLOWED_CORS_METHODS)
        assert "*" not in allowed_methods

        # Actual request exposes X-Request-ID
        resp = client.get("/health/live", headers={"Origin": "https://app.example.com"})
        assert resp.status_code == 200
        assert "X-Request-ID" in resp.headers.get("access-control-expose-headers", "")


def test_trusted_proxy_guardrails_in_production_and_testing_preservation(monkeypatch):
    _clear_secret_env(monkeypatch)

    # 1. Production rejects explicit MIP_TRUST_TESTCLIENT_FORWARDED_HEADERS=true
    monkeypatch.setenv("MIP_TRUST_TESTCLIENT_FORWARDED_HEADERS", "true")
    with pytest.raises(RuntimeError, match="MIP_TRUST_TESTCLIENT_FORWARDED_HEADERS"):
        validate_proxy_configuration(app_env="production")

    # Explicit false is accepted in production
    monkeypatch.setenv("MIP_TRUST_TESTCLIENT_FORWARDED_HEADERS", "false")
    assert validate_proxy_configuration(app_env="production")["trusted_proxies_count"] == 0

    # 2. Production rejects malformed CIDR/IP and catch-all networks (0.0.0.0/0, ::/0)
    for bad_proxy in ("not-an-ip", "10.0.0.1,bad-cidr", "0.0.0.0/0", "::/0", "10.0.0.1,"):
        monkeypatch.setenv("MIP_TRUSTED_PROXIES", bad_proxy)
        with pytest.raises(RuntimeError, match="MIP_TRUSTED_PROXIES"):
            validate_proxy_configuration(app_env="production")

    # Valid explicit proxy CIDRs accepted
    monkeypatch.setenv("MIP_TRUSTED_PROXIES", "10.20.0.0/16,172.18.0.2")
    assert validate_proxy_configuration(app_env="production")["trusted_proxies_count"] == 2

    # 3. Empty MIP_TRUSTED_PROXIES does NOT trust forwarded headers from real peers
    monkeypatch.setenv("MIP_TRUSTED_PROXIES", "")

    class _FakeClient:
        def __init__(self, host: str):
            self.host = host

    class _FakeReq:
        def __init__(self, host: str, headers: dict[str, str]):
            self.client = _FakeClient(host)
            self.headers = {k.lower(): v for k, v in headers.items()}

    spoofed = _FakeReq("198.51.100.44", {"X-Forwarded-For": "203.0.113.5"})
    assert resolve_trusted_client_ip(spoofed) == "198.51.100.44"

    # 4. Testing mode preserves existing synthetic `testclient` forwarded header trust
    monkeypatch.delenv("MIP_TRUST_TESTCLIENT_FORWARDED_HEADERS", raising=False)
    monkeypatch.setenv("MIP_APP_ENV", "testing")
    tc_req = _FakeReq("testclient", {"X-Forwarded-For": "203.0.113.99"})
    assert resolve_trusted_client_ip(tc_req) == "203.0.113.99"


# =============================================================================
# D. HTTP Security Response Headers & Unhandled 500 Tests
# =============================================================================


class _SamplePayload(BaseModel):
    count: int


def _build_security_header_test_app():
    test_app = main_module.create_app(
        app_env="testing",
        enable_api_docs=True,
        metrics_enabled=True,
        metrics_token=STRONG_METRICS_TOKEN,
        cors_origins=["https://app.example.com"],
    )
    router = APIRouter()

    @router.get("/api/v1/test-sec/ok/{item_id}")
    def sec_ok(item_id: str):
        return {"ok": True, "item_id": item_id}

    @router.get("/api/v1/test-sec/401")
    def sec_401():
        raise HTTPException(status_code=401, detail="Unauthorized test")

    @router.get("/api/v1/test-sec/403")
    def sec_403():
        raise HTTPException(status_code=403, detail="Forbidden test")

    @router.post("/api/v1/test-sec/422")
    def sec_422(body: _SamplePayload):
        return {"count": body.count}

    @router.get("/api/v1/test-sec/unhandled-500")
    def sec_unhandled_500():
        raise RuntimeError("deliberate-unhandled-500-exception")

    @router.get("/api/v1/crm/unhandled-500")
    def crm_unhandled_500():
        raise RuntimeError("deliberate-crm-unhandled-500-exception")

    @router.get("/api/v1/auth")
    def auth_root():
        return {"auth": True}

    @router.get("/api/v1/auth/probe-test")
    def auth_child():
        return {"auth_child": True}

    @router.get("/api/v1/crm")
    def crm_root():
        return {"crm": True}

    @router.get("/api/v1/crm/probe-test")
    def crm_child():
        return {"crm_child": True}

    @router.get("/api/v1/admin")
    def admin_root():
        return {"admin": True}

    @router.get("/api/v1/admin/probe-test")
    def admin_child():
        return {"admin_child": True}

    @router.get("/api/v1/crm-public")
    def crm_sibling_prefix():
        return {"sibling": True}

    @router.get("/api/v1/crm/custom-cache")
    def crm_explicit_cache(response: Response):
        response.headers["Cache-Control"] = "private, max-age=30"
        return {"custom": True}

    @router.get("/api/v1/public/services-probe")
    def public_catalog_probe():
        return {"public": True}

    test_app.include_router(router)
    return test_app


def _assert_baseline_headers(resp) -> None:
    assert resp.headers.get("x-content-type-options") == "nosniff"
    assert resp.headers.get("x-frame-options") == "DENY"
    assert resp.headers.get("referrer-policy") == "no-referrer"
    assert resp.headers.get("x-request-id")
    assert "content-security-policy" not in {k.lower() for k in resp.headers.keys()}


def test_middleware_ordering_matches_specification(monkeypatch):
    _clear_secret_env(monkeypatch)
    test_app = main_module.create_app(app_env="testing")
    # Starlette stores user_middleware in outermost -> innermost order
    cls_order = [mw.cls for mw in test_app.user_middleware]
    assert cls_order == [
        RequestCorrelationMiddleware,
        SecurityHeadersMiddleware,
        CORSMiddleware,
    ]


def test_security_headers_on_normal_errors_unhandled_500_cors_and_cache_control(monkeypatch):
    _clear_secret_env(monkeypatch)
    test_app = _build_security_header_test_app()
    metrics_headers = {"Authorization": f"Bearer {STRONG_METRICS_TOKEN}"}

    with TestClient(test_app, raise_server_exceptions=False) as client:
        # 1. Baseline headers across 200, 401, 403, 404, 422, genuine unhandled 500, health, metrics, CORS OPTIONS
        r_200 = client.get("/api/v1/test-sec/ok/ITEM_42")
        assert r_200.status_code == 200
        _assert_baseline_headers(r_200)

        r_401 = client.get("/api/v1/test-sec/401")
        assert r_401.status_code == 401
        _assert_baseline_headers(r_401)

        r_403 = client.get("/api/v1/test-sec/403")
        assert r_403.status_code == 403
        _assert_baseline_headers(r_403)

        r_404 = client.get("/does-not-exist/RAW_ID_123")
        assert r_404.status_code == 404
        _assert_baseline_headers(r_404)

        r_422 = client.post("/api/v1/test-sec/422", json={"count": "not-an-int"})
        assert r_422.status_code == 422
        _assert_baseline_headers(r_422)

        # Genuine unhandled HTTP 500 (handled by ServerErrorMiddleware -> global_unexpected_exception_handler)
        r_500 = client.get("/api/v1/test-sec/unhandled-500")
        assert r_500.status_code == 500
        assert r_500.json()["code"] == "INTERNAL_SERVER_ERROR"
        _assert_baseline_headers(r_500)
        assert r_500.headers.get("cache-control") is None

        r_crm_500 = client.get("/api/v1/crm/unhandled-500")
        assert r_crm_500.status_code == 500
        _assert_baseline_headers(r_crm_500)
        assert r_crm_500.headers.get("cache-control") == "no-store"

        # CORS preflight OPTIONS
        r_opt = client.options(
            "/health/live",
            headers={
                "Origin": "https://app.example.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert r_opt.status_code == 200
        _assert_baseline_headers(r_opt)

        # 2. Cache-Control: no-store on exact sensitive & operational paths and descendants
        for sensitive_path in (
            "/api/v1/auth",
            "/api/v1/auth/probe-test",
            "/api/v1/crm",
            "/api/v1/crm/probe-test",
            "/api/v1/admin",
            "/api/v1/admin/probe-test",
            "/health/live",
        ):
            resp = client.get(sensitive_path)
            assert resp.status_code == 200, sensitive_path
            _assert_baseline_headers(resp)
            assert resp.headers.get("cache-control") == "no-store", sensitive_path

        # /metrics also receives baseline headers + Cache-Control: no-store
        r_metrics = client.get("/metrics", headers=metrics_headers)
        assert r_metrics.status_code == 200
        _assert_baseline_headers(r_metrics)
        assert r_metrics.headers.get("cache-control") == "no-store"
        # Verify M6.3E-1 route-template metrics remain intact (no raw IDs leaked)
        assert 'route="/api/v1/test-sec/ok/{item_id}"' in r_metrics.text
        assert "ITEM_42" not in r_metrics.text
        assert "RAW_ID_123" not in r_metrics.text

        # Path-boundary helper covers /health and /health/ready without touching DB
        assert should_apply_no_store("/health") is True
        assert should_apply_no_store("/health/live") is True
        assert should_apply_no_store("/health/ready") is True
        assert should_apply_no_store("/metrics") is True
        assert should_apply_no_store("/api/v1/crm-public") is False
        assert should_apply_no_store("/api/v1/public/services") is False
        assert should_apply_no_store("/api/v1/services") is False

        # 3. Sibling prefix (/api/v1/crm-public), public, docs, and root must NOT force no-store
        for non_no_store_path in (
            "/api/v1/crm-public",
            "/api/v1/public/services-probe",
            "/docs",
            "/redoc",
            "/openapi.json",
            "/",
        ):
            resp = client.get(non_no_store_path)
            assert resp.status_code == 200, non_no_store_path
            _assert_baseline_headers(resp)
            assert resp.headers.get("cache-control") != "no-store", non_no_store_path

        # 4. Existing explicit endpoint Cache-Control header is preserved (never overwritten)
        r_custom = client.get("/api/v1/crm/custom-cache")
        assert r_custom.status_code == 200
        _assert_baseline_headers(r_custom)
        assert r_custom.headers.get("cache-control") == "private, max-age=30"


def test_security_headers_on_health_and_health_ready_endpoints_end_to_end(monkeypatch, tmp_path):
    """Verify baseline headers + Cache-Control: no-store on /health and /health/ready via TestClient (disposable SQLite)."""
    from sqlalchemy import text
    from sqlalchemy.orm import sessionmaker

    _clear_secret_env(monkeypatch)
    db_file = tmp_path / "health_headers_test.db"
    mem_engine = session_module.build_engine(f"sqlite:///{db_file.as_posix()}")
    MemSession = sessionmaker(bind=mem_engine, autoflush=False, autocommit=False)

    def _override_get_db():
        db = MemSession()
        try:
            yield db
        finally:
            db.close()

    test_app = main_module.create_app(app_env="testing")
    test_app.dependency_overrides[session_module.get_db] = _override_get_db
    try:
        with TestClient(test_app) as client:
            # 1. /health (200) -> baseline headers + Cache-Control: no-store
            r_health = client.get("/health")
            assert r_health.status_code == 200
            _assert_baseline_headers(r_health)
            assert r_health.headers.get("cache-control") == "no-store"

            # 2. /health/ready before alembic_version exists (503) -> baseline headers + Cache-Control: no-store
            r_not_ready = client.get("/health/ready")
            assert r_not_ready.status_code == 503
            _assert_baseline_headers(r_not_ready)
            assert r_not_ready.headers.get("cache-control") == "no-store"

            # 3. /health/ready with alembic_version populated (200) -> baseline headers + Cache-Control: no-store
            with mem_engine.begin() as conn:
                conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
                conn.execute(text("INSERT INTO alembic_version (version_num) VALUES ('0005')"))
            r_ready = client.get("/health/ready")
            assert r_ready.status_code == 200
            _assert_baseline_headers(r_ready)
            assert r_ready.headers.get("cache-control") == "no-store"
    finally:
        test_app.dependency_overrides.clear()
        mem_engine.dispose()
