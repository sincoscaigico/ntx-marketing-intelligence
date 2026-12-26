from __future__ import annotations

import ipaddress
import json
import math
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from app.core.db_preconnect import validate_destination
from app.core.db_diagnostics import secret_free_errors


BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_DIR.parent

PRIMARY_SQLITE_DB_PATH = (BACKEND_DIR / "platform.db").resolve()
DEMO_SQLITE_DB_PATH = (BACKEND_DIR / "demo_platform.db").resolve()
PROTECTED_SQLITE_PATHS = frozenset({PRIMARY_SQLITE_DB_PATH, DEMO_SQLITE_DB_PATH})

APPROVED_POSTGRES_DB_NAME = "mip_platform"
APPROVED_POSTGRES_TEST_DB_NAME = "mip_platform_test"

DEFAULT_POSTGRES_URL_TEMPLATE = (
    f"postgresql+psycopg://mip_app_user:CHANGE_ME_DEV_PASSWORD@127.0.0.1:5432/{APPROVED_POSTGRES_DB_NAME}"
)
DEFAULT_POSTGRES_TEST_URL_TEMPLATE = (
    f"postgresql+psycopg://mip_migration_owner:CHANGE_ME_TEST_PASSWORD@127.0.0.1:5432/{APPROVED_POSTGRES_TEST_DB_NAME}"
)

ALLOWED_PG_SSLMODES: frozenset[str] = frozenset(
    {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}
)
ENFORCED_PG_TLS_MODES: frozenset[str] = frozenset({"require", "verify-ca", "verify-full"})

DEFAULT_DEV_CORS_ORIGINS: tuple[str, ...] = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
)
ALLOWED_CORS_METHODS: list[str] = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
ALLOWED_CORS_HEADERS: list[str] = ["Authorization", "Content-Type", "X-Request-ID", "Accept"]
EXPOSED_CORS_HEADERS: list[str] = ["X-Request-ID"]


def _parse_bool_env(raw: str | None) -> bool | None:
    if raw is None or not raw.strip():
        return None
    norm = raw.strip().lower()
    if norm in {"1", "true", "yes", "on"}:
        return True
    if norm in {"0", "false", "no", "off"}:
        return False
    return None


def resolve_secret_value(
    env_name: str,
    file_env_name: str,
    *,
    settings_value: str | None = None,
    settings_file_value: str | None = None,
) -> str | None:
    """Resolve a secret from either a direct env/settings variable or a `*_FILE` path.

 Deterministic fail-closed rules:
 - Checks process environment (`os.environ`) with fallback to Pydantic `Settings` values.
 - A single value reflected from `os.environ` into `Settings` is treated as one definition.
 - If both direct (`env_name`) and file (`file_env_name`) sources resolve to non-empty
 values (including cross-source conflicts between `os.environ` and `Settings`/`.env`),
 raises `RuntimeError` naming only the conflicting environment variable names.
 - Reads regular UTF-8 files, strips outer whitespace/newlines, and rejects missing,
 non-regular, unreadable, invalid-UTF-8, or empty/whitespace-only files without
 exposing secret values or host filesystem paths.
    """
    raw_direct = os.environ[env_name] if env_name in os.environ else settings_value
    raw_file = os.environ[file_env_name] if file_env_name in os.environ else settings_file_value

    direct_val = raw_direct.strip() if isinstance(raw_direct, str) else ""
    file_path_str = raw_file.strip() if isinstance(raw_file, str) else ""

    if direct_val and file_path_str:
        raise RuntimeError(
            f"Configuration conflict: both {env_name} and {file_env_name} are set. "
            "Configure only one source."
        )

    if direct_val:
        return direct_val

    if file_path_str:
        secret_path = Path(file_path_str)
        try:
            if not secret_path.exists():
                raise RuntimeError(f"Secret file configured by {file_env_name} does not exist.")
            if not secret_path.is_file():
                raise RuntimeError(f"Secret path configured by {file_env_name} is not a regular file.")
            content = secret_path.read_text(encoding="utf-8")
        except RuntimeError:
            raise
        except (OSError, UnicodeDecodeError):
            raise RuntimeError(
                f"Secret file configured by {file_env_name} could not be read as valid UTF-8."
            ) from None

        cleaned = content.strip()
        if not cleaned:
            raise RuntimeError(
                f"Secret file configured by {file_env_name} is empty or whitespace-only."
            )
        return cleaned

    return None


def normalize_postgres_url(raw_url: str) -> str:
    """Ensure PostgreSQL URLs use the SQLAlchemy 2.0 Psycopg 3 driver scheme (`postgresql+psycopg://`)."""
    cleaned = raw_url.strip()
    if cleaned.startswith("postgres://"):
        return "postgresql+psycopg://" + cleaned.removeprefix("postgres://")
    if cleaned.startswith("postgresql://"):
        return "postgresql+psycopg://" + cleaned.removeprefix("postgresql://")
    if cleaned.startswith("postgresql+psycopg2://"):
        return "postgresql+psycopg://" + cleaned.removeprefix("postgresql+psycopg2://")
    return cleaned


def is_postgresql_url(url: str) -> bool:
    cleaned = normalize_postgres_url(url)
    return cleaned.startswith("postgresql+psycopg://") or cleaned.startswith("postgresql://")


def is_sqlite_url(url: str | None) -> bool:
    return bool(url and url.strip().lower().startswith("sqlite"))


def is_protected_sqlite_url(url: str) -> bool:
    """Return True if the URL points to one of the protected legacy SQLite files."""
    if not url or not url.startswith("sqlite:///") or ":memory:" in url:
        return False
    raw_path = url.removeprefix("sqlite:///").split("?", 1)[0]
    candidate = Path(raw_path).expanduser()
    if not candidate.is_absolute():
        candidate = (BACKEND_DIR / candidate).resolve()
    else:
        candidate = candidate.resolve()
    return candidate in PROTECTED_SQLITE_PATHS


def check_primary_db_migration_safety(url: str | None) -> None:
    """Refuse Alembic migrations against protected SQLite databases unless ALLOW_PRIMARY_DB_MIGRATION=1."""
    if url and is_protected_sqlite_url(url) and os.environ.get("ALLOW_PRIMARY_DB_MIGRATION") != "1":
        raise RuntimeError(
            f"Refusing to run Alembic migration against protected SQLite database ({url}) "
            "without ALLOW_PRIMARY_DB_MIGRATION=1."
        )


@secret_free_errors(ValueError)
def validate_runtime_database_url(url: str, *, require_postgresql: bool = False) -> str:
    """Validate and normalize the configured database URL.

    Never silently falls back to SQLite when PostgreSQL is required.
    """
    if not url or not url.strip():
        raise ValueError("DATABASE_URL must not be empty.")
    # Do not let a legacy helper rewrite an unsupported PostgreSQL driver before
    # the connection factory has an opportunity to validate the original input.
    if url.strip().startswith(("postgres://", "postgresql")):
        try:
            original_driver = make_url(url.strip()).drivername
        except Exception:
            raise ValueError("Invalid database URL syntax.") from None
        if original_driver != "postgresql+psycopg":
            raise ValueError("Exact PostgreSQL Psycopg 3 driver is required; driver rewriting is forbidden.")
    normalized = normalize_postgres_url(url)
    try:
        parsed = make_url(normalized)
    except Exception:
        raise ValueError("Invalid database URL syntax.") from None

    if require_postgresql and not parsed.drivername.startswith("postgresql"):
        raise RuntimeError(
            f"PostgreSQL runtime database is required, but received driver '{parsed.drivername}'. "
            "Configure DATABASE_URL with 'postgresql+psycopg://...'."
        )
    if parsed.drivername.startswith("postgresql") and parsed.drivername != "postgresql+psycopg":
        raise ValueError(
            f"PostgreSQL connections must use the Psycopg 3 driver ('postgresql+psycopg://'), "
            f"got '{parsed.drivername}'."
        )
    return normalized


@secret_free_errors(ValueError)
def assert_is_safe_test_database_url(url: str, *, require_postgresql: bool = False) -> str:
    """Destructive-operation safety guard for test database cleanup and schema resets.

    Strictly refuses:
    1. Any protected legacy SQLite file (`backend/platform.db`, `backend/demo_platform.db`).
    2. The primary PostgreSQL runtime database (`mip_platform`) or any database not explicitly
       named `mip_platform_test` (or ending with `_test`) or SQLite `:memory:` / temporary test file.
    """
    normalized = validate_runtime_database_url(url, require_postgresql=require_postgresql)
    if is_protected_sqlite_url(normalized):
        raise PermissionError(
            f"CRITICAL SAFETY GUARD: Refusing destructive test operation against protected SQLite database: {normalized}"
        )

    parsed = make_url(normalized)
    if parsed.drivername.startswith("postgresql"):
        db_name = (parsed.database or "").strip()
        if not db_name:
            raise ValueError("PostgreSQL test URL must specify an explicit database name.")
        if db_name == APPROVED_POSTGRES_DB_NAME:
            raise PermissionError(
                f"CRITICAL SAFETY GUARD: Refusing destructive test operation against primary runtime database '{APPROVED_POSTGRES_DB_NAME}'."
            )
        if db_name != APPROVED_POSTGRES_TEST_DB_NAME and not db_name.endswith("_test"):
            raise PermissionError(
                f"CRITICAL SAFETY GUARD: PostgreSQL destructive test target '{db_name}' is not recognized as an isolated test database "
                f"(expected '{APPROVED_POSTGRES_TEST_DB_NAME}' or '*_test')."
            )
        return normalized

    if parsed.drivername.startswith("sqlite"):
        if require_postgresql:
            raise RuntimeError("PostgreSQL test database is required for this test gate, but a SQLite URL was provided.")
        db_target = parsed.database or ""
        if db_target in ("", ":memory:"):
            return normalized
        resolved = Path(db_target).expanduser()
        if not resolved.is_absolute():
            resolved = (BACKEND_DIR / resolved).resolve()
        else:
            resolved = resolved.resolve()
        if resolved in PROTECTED_SQLITE_PATHS:
            raise PermissionError(
                f"CRITICAL SAFETY GUARD: Refusing destructive test operation on protected SQLite file '{resolved}'."
            )
        if "test" not in resolved.name.lower() and "tmp" not in str(resolved).lower() and "temp" not in str(resolved).lower():
            raise PermissionError(
                f"CRITICAL SAFETY GUARD: SQLite file '{resolved.name}' is not marked as a temporary or test database."
            )
        return normalized

    raise ValueError(f"Unsupported database dialect in test safety guard: {parsed.drivername}")


class Settings(BaseSettings):
    app_name: str = "Marketing Intelligence Platform API"
    app_env: str = "development"
    api_v1_str: str = "/api/v1"
    database_url: str | None = None
    database_url_file: str | None = None
    mip_migration_database_url: str | None = None
    mip_test_database_url: str | None = None
    mip_test_upgrade_database_url: str | None = None
    mip_test_migration_database_url: str | None = None
    mip_test_app_database_url: str | None = None
    # Destructive PostgreSQL migration sandbox controls (disabled by default)
    mip_enable_destructive_pg_tests: bool = False
    mip_destructive_pg_sandbox_url: str | None = None
    mip_destructive_pg_sandbox_app_url: str | None = None
    mip_destructive_pg_sandbox_id: str | None = None
    mip_destructive_pg_allowed_hosts: str = "127.0.0.1,localhost"
    mip_destructive_pg_allowed_ports: str = "5433"
    mip_destructive_pg_allowed_roles: str = "mip_sandbox_owner"
    mip_require_postgresql: bool = False
    mip_jwt_secret_key: str | None = None
    mip_jwt_secret_key_file: str | None = None
    mip_jwt_algorithm: str = "HS256"
    mip_access_token_expire_minutes: int = 60 * 12  # 12 hours
    mip_refresh_token_expire_days: int = 7
    mip_dataset_max_upload_bytes: int = 10 * 1024 * 1024  # 10 MB
    mip_dataset_max_rows: int = 100_000
    mip_login_max_failed_attempts: int = 5
    mip_account_lockout_minutes: int = 15
    mip_admin_override_min_reason_length: int = 15
    mip_enable_api_docs: bool | None = None
    mip_log_level: str | None = None
    mip_log_format: str = "json"
    # Minimal observability controls (disabled by default)
    mip_metrics_enabled: bool = False
    mip_metrics_token: str = ""
    mip_metrics_token_file: str | None = None
    mip_db_slow_query_ms: float = 500.0
    # Database connection pool & concurrency settings
    mip_db_pool_size: int = 10
    mip_db_max_overflow: int = 10
    mip_db_pool_timeout: int = 30
    mip_db_pool_recycle: int = 1800
    mip_db_connect_timeout: int = 10
    # Protected PostgreSQL requires an explicit operator TLS policy.
    mip_db_sslmode: str | None = None
    mip_db_sslrootcert: str | None = None
    mip_db_sslcert: str | None = None
    mip_db_sslkey: str | None = None
    mip_db_sslcrl: str | None = None
    mip_db_sslcrldir: str | None = None
    mip_db_require_tls: bool = False
    # Optional artifact & dataset directory overrides
    mip_ml_artifact_dir: str | None = None
    mip_data_dir: str | None = None
    mip_trusted_proxies: str = ""
    mip_trust_testclient_forwarded_headers: bool = True
    mip_intake_hmac_secret: str | None = None
    mip_intake_hmac_secret_file: str | None = None
    cors_origins: list[str] = list(DEFAULT_DEV_CORS_ORIGINS)

    model_config = SettingsConfigDict(
        env_file=(PROJECT_ROOT / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def effective_database_url(self) -> str:
        resolved = resolve_secret_value(
            "DATABASE_URL",
            "DATABASE_URL_FILE",
            settings_value=self.database_url,
            settings_file_value=self.database_url_file,
        )
        if resolved:
            return resolved
        resolved_env = (
            os.environ.get("MIP_APP_ENV")
            or os.environ.get("APP_ENV")
            or self.app_env
            or "development"
        ).strip().lower()
        require_pg = (
            self.mip_require_postgresql
            or os.environ.get("MIP_REQUIRE_POSTGRESQL") == "1"
            or resolved_env in {"prod", "production"}
        )
        if require_pg:
            raise RuntimeError(
                "Explicit DATABASE_URL or DATABASE_URL_FILE is required; PostgreSQL fallback is forbidden."
            )
        return f"sqlite:///{PRIMARY_SQLITE_DB_PATH.as_posix()}"

    @property
    def normalized_database_url(self) -> str:
        resolved_env = (
            os.environ.get("MIP_APP_ENV")
            or os.environ.get("APP_ENV")
            or self.app_env
            or "development"
        ).strip().lower()
        require_pg = (
            self.mip_require_postgresql
            or os.environ.get("MIP_REQUIRE_POSTGRESQL") == "1"
            or resolved_env in {"prod", "production"}
        )
        explicit_url = self.effective_database_url
        if require_pg or is_postgresql_url(explicit_url):
            validate_destination(explicit_url)
        return validate_runtime_database_url(explicit_url, require_postgresql=require_pg)


def resolve_app_environment(app_env_override: str | None = None) -> str:
    """Resolve normalized runtime environment ('production', 'testing', or 'development')."""
    if app_env_override is not None and app_env_override.strip():
        env_val = app_env_override.strip().lower()
    else:
        env_val = (
            os.environ.get("MIP_APP_ENV")
            or os.environ.get("APP_ENV")
            or settings.app_env
            or "development"
        ).strip().lower()

    if env_val in {"prod", "production"}:
        return "production"
    if env_val in {"test", "testing"} or (app_env_override is None and os.environ.get("PYTEST_CURRENT_TEST")):
        return "testing"
    return "development"


def resolve_docs_configuration(
    *,
    app_env: str | None = None,
    enable_api_docs: bool | None = None,
) -> dict[str, str | bool | None]:
    """Determine Swagger UI, ReDoc, and OpenAPI schema URL exposure by environment policy.

 Policy:
 - Production disables `/docs`, `/redoc`, and `/openapi.json` by default unless
 explicitly opted in via `MIP_ENABLE_API_DOCS=true` (or `enable_api_docs=True`).
 - Development and Testing enable docs/OpenAPI by default unless explicitly disabled.
    """
    env_mode = resolve_app_environment(app_env)
    effective_flag: bool | None = enable_api_docs

    if effective_flag is None:
        raw_env_flag = os.environ.get("MIP_ENABLE_API_DOCS")
        if raw_env_flag is not None and raw_env_flag.strip():
            norm = raw_env_flag.strip().lower()
            if norm in {"1", "true", "yes", "on"}:
                effective_flag = True
            elif norm in {"0", "false", "no", "off"}:
                effective_flag = False
        elif settings.mip_enable_api_docs is not None:
            effective_flag = bool(settings.mip_enable_api_docs)

    if effective_flag is None:
        docs_enabled = env_mode != "production"
    else:
        docs_enabled = effective_flag

    return {
        "app_env": env_mode,
        "docs_enabled": docs_enabled,
        "docs_url": "/docs" if docs_enabled else None,
        "redoc_url": "/redoc" if docs_enabled else None,
        "openapi_url": "/openapi.json" if docs_enabled else None,
    }


def resolve_metrics_configuration(
    *,
    metrics_enabled: bool | None = None,
    metrics_token: str | None = None,
) -> dict[str, bool | str]:
    """Resolve `/metrics` configuration (disabled by default, fail-closed)."""
    if metrics_enabled is not None:
        effective_enabled = bool(metrics_enabled)
    else:
        raw_env = os.environ.get("MIP_METRICS_ENABLED")
        if raw_env is not None and raw_env.strip():
            norm = raw_env.strip().lower()
            effective_enabled = norm in {"1", "true", "yes", "on"}
        else:
            effective_enabled = bool(settings.mip_metrics_enabled)

    if metrics_token is not None:
        effective_token = metrics_token.strip()
    else:
        resolved_tok = resolve_secret_value(
            "MIP_METRICS_TOKEN",
            "MIP_METRICS_TOKEN_FILE",
            settings_value=settings.mip_metrics_token,
            settings_file_value=settings.mip_metrics_token_file,
        )
        effective_token = resolved_tok or ""

    return {
        "metrics_enabled": effective_enabled,
        "metrics_token": effective_token,
    }


def resolve_slow_query_threshold_ms() -> float:
    """Resolve slow-query warning threshold in milliseconds (default 500.0 ms).

    Non-finite (`nan`, `inf`, `-inf`) or negative values fall back to 500.0 ms
    so invalid configuration cannot unexpectedly log every query.
    """
    raw = os.environ.get("MIP_DB_SLOW_QUERY_MS")
    if raw is not None and raw.strip():
        try:
            val = float(raw.strip())
            if math.isfinite(val) and val >= 0.0:
                return val
            return 500.0
        except ValueError:
            return 500.0
    try:
        val = float(settings.mip_db_slow_query_ms)
        if math.isfinite(val) and val >= 0.0:
            return val
        return 500.0
    except (TypeError, ValueError):
        return 500.0


def _extract_single_query_param(query: dict[str, Any], param_name: str, *, lowercase: bool = False) -> str | None:
    """Extract a single query param from SQLAlchemy URL.query, rejecting conflicting duplicates."""
    if param_name not in query:
        return None
    raw = query[param_name]
    if isinstance(raw, (list, tuple)):
        values = [str(v).strip() for v in raw if str(v).strip()]
        if lowercase:
            values = [v.lower() for v in values]
        unique = list(dict.fromkeys(values))
        if not unique:
            return None
        if len(unique) > 1:
            raise ValueError(
                f"Conflicting duplicate '{param_name}' query parameters in PostgreSQL DATABASE_URL."
            )
        return unique[0]
    cleaned = str(raw).strip()
    if not cleaned:
        return None
    return cleaned.lower() if lowercase else cleaned


def resolve_postgres_tls_config(database_url: str, *, sslmode: str | None = None,
                                sslrootcert: str | None = None,
                                require_tls: bool | None = None) -> dict[str, Any]:
    """Compatibility facade; explicit arguments can assert, never replace trust."""
    if not is_postgresql_url(database_url):
        return {"sslmode": None, "sslrootcert": None, "require_tls": False,
                "tls_enforced": False, "connect_args": {}}
    from app.core.db_tls_policy import resolve_trusted_tls_policy
    from app.core.db_preconnect import PreconnectSafetyError
    policy = resolve_trusted_tls_policy()
    parsed = make_url(database_url)
    options = {k: v for k, v in parsed.query.items() if k.startswith("ssl")}
    if sslmode is not None:
        if "sslmode" in options and options["sslmode"] != sslmode:
            raise PreconnectSafetyError("Database TLS configuration conflicts with the URL.") from None
        options["sslmode"] = sslmode
    if sslrootcert is not None:
        if "sslrootcert" in options and options["sslrootcert"] != sslrootcert:
            raise PreconnectSafetyError("Database TLS configuration conflicts with the URL.") from None
        options["sslrootcert"] = sslrootcert
    effective = policy.merge(options)
    enforced = policy.mode in ENFORCED_PG_TLS_MODES
    if require_tls and not enforced:
        raise PreconnectSafetyError("Database TLS requirement conflicts with trusted policy.") from None
    return {"sslmode": policy.mode, "sslrootcert": dict(policy.certificates).get("sslrootcert"),
            "require_tls": bool(settings.mip_db_require_tls or require_tls),
            "tls_enforced": enforced,
            "connect_args": {k: v for k, v in effective.items() if v and k not in parsed.query}}


def _parse_cors_origins_raw(raw_value: list[str] | str) -> list[str]:
    """Parse CORS origins from a Python list, JSON list string, or comma-separated string."""
    if isinstance(raw_value, list):
        items = raw_value
    elif isinstance(raw_value, str):
        cleaned = raw_value.strip()
        if not cleaned:
            return []
        if cleaned.startswith("["):
            try:
                parsed = json.loads(cleaned)
            except json.JSONDecodeError:
                raise RuntimeError("Invalid JSON syntax in CORS_ORIGINS.") from None
            if not isinstance(parsed, list) or not all(isinstance(x, str) for x in parsed):
                raise RuntimeError("CORS_ORIGINS JSON value must be a list of origin strings.")
            items = parsed
        else:
            items = cleaned.split(",")
    else:
        raise RuntimeError("CORS_ORIGINS must be a list of strings, JSON list, or comma-separated string.")

    normalized: list[str] = []
    for item in items:
        origin = item.strip()
        if not origin:
            raise RuntimeError("CORS_ORIGINS contains an empty origin entry.")
        normalized.append(origin)
    return normalized


def _validate_production_cors_origin(origin: str) -> None:
    if origin == "*" or "*" in origin:
        raise RuntimeError("CRITICAL: Wildcard CORS origin '*' is prohibited in production.")
    if any(ch.isspace() for ch in origin):
        raise RuntimeError("CRITICAL: Production CORS_ORIGINS contains whitespace.")
    parts = urlsplit(origin)
    if parts.netloc.endswith(":"):
        raise RuntimeError("CRITICAL: Production CORS_ORIGINS contains an invalid port.")
    try:
        _ = parts.port
    except ValueError:
        raise RuntimeError("CRITICAL: Production CORS_ORIGINS contains an invalid port.") from None
    if parts.scheme.lower() != "https":
        raise RuntimeError("CRITICAL: Production CORS_ORIGINS requires absolute HTTPS origins.")
    if not parts.hostname or parts.username is not None or parts.password is not None:
        raise RuntimeError("CRITICAL: Production CORS_ORIGINS contains a malformed origin.")
    if parts.path or parts.query or parts.fragment:
        raise RuntimeError(
            "CRITICAL: Production CORS_ORIGINS entries must not include paths, queries, or fragments."
        )


def resolve_cors_configuration(
    *,
    app_env: str | None = None,
    cors_origins: list[str] | str | None = None,
) -> dict[str, Any]:
    """Resolve and validate CORS configuration.

 - Preserves exact development/testing defaults when `CORS_ORIGINS` is unset.
 - In `production`, requires explicit non-empty HTTPS origins without wildcards,
 paths, queries, or fragments; never silently falls back to localhost defaults.
 - Always uses explicit method/header allowlists and exposes `X-Request-ID`.
    """
    env_mode = resolve_app_environment(app_env)
    explicit_source = cors_origins is not None or ("CORS_ORIGINS" in os.environ)

    if cors_origins is not None:
        origins = _parse_cors_origins_raw(cors_origins)
    elif "CORS_ORIGINS" in os.environ:
        origins = _parse_cors_origins_raw(os.environ["CORS_ORIGINS"])
    else:
        settings_origins = list(settings.cors_origins)
        if env_mode == "production" and settings_origins == list(DEFAULT_DEV_CORS_ORIGINS):
            origins = []
        else:
            origins = settings_origins
            explicit_source = bool(origins)

    if env_mode == "production":
        if not explicit_source or not origins:
            raise RuntimeError(
                "CRITICAL: CORS_ORIGINS must be explicitly configured with HTTPS origins in production."
            )
        for origin in origins:
            _validate_production_cors_origin(origin)
    else:
        if "*" in origins:
            raise RuntimeError("Wildcard CORS origin '*' cannot be combined with allow_credentials=True.")

    return {
        "app_env": env_mode,
        "allow_origins": origins,
        "allow_credentials": True,
        "allow_methods": list(ALLOWED_CORS_METHODS),
        "allow_headers": list(ALLOWED_CORS_HEADERS),
        "expose_headers": list(EXPOSED_CORS_HEADERS),
    }


def validate_proxy_configuration(*, app_env: str | None = None) -> dict[str, Any]:
    """Validate reverse-proxy & forwarded-header settings at startup.

 - Never invents default proxy IP ranges.
 - Empty `MIP_TRUSTED_PROXIES` is valid and trusts zero forwarded headers.
 - In `production`:
 * Rejects explicitly configured truthy `MIP_TRUST_TESTCLIENT_FORWARDED_HEADERS`.
 * Rejects malformed `MIP_TRUSTED_PROXIES` IP/CIDR entries.
 * Rejects catch-all networks (`0.0.0.0/0` and `::/0`).
    """
    env_mode = resolve_app_environment(app_env)

    raw_tc_flag = os.environ.get("MIP_TRUST_TESTCLIENT_FORWARDED_HEADERS")
    if env_mode == "production" and raw_tc_flag is not None and raw_tc_flag.strip():
        parsed_tc = _parse_bool_env(raw_tc_flag)
        if parsed_tc is not False:
            raise RuntimeError(
                "CRITICAL: MIP_TRUST_TESTCLIENT_FORWARDED_HEADERS must not be enabled in production."
            )

    raw_proxies = (
        os.environ["MIP_TRUSTED_PROXIES"]
        if "MIP_TRUSTED_PROXIES" in os.environ
        else settings.mip_trusted_proxies
    )
    validated_networks: list[str] = []
    if raw_proxies and raw_proxies.strip():
        for raw_token in raw_proxies.split(","):
            item = raw_token.strip()
            if not item:
                if env_mode == "production":
                    raise RuntimeError("CRITICAL: MIP_TRUSTED_PROXIES contains an empty entry.")
                continue
            try:
                net = ipaddress.ip_network(item, strict=False)
            except ValueError:
                if env_mode == "production":
                    raise RuntimeError(
                        "CRITICAL: MIP_TRUSTED_PROXIES contains a malformed IP or CIDR entry."
                    ) from None
                continue
            if env_mode == "production" and net.prefixlen == 0:
                raise RuntimeError(
                    "CRITICAL: Catch-all network ('0.0.0.0/0' or '::/0') is prohibited in MIP_TRUSTED_PROXIES."
                )
            validated_networks.append(str(net))

    return {
        "app_env": env_mode,
        "trusted_proxies_count": len(validated_networks),
    }


_PLACEHOLDER_DB_PASSWORDS: frozenset[str] = frozenset(
    {
        "change_me_dev_password",
        "change_me_test_password",
        "change_me_owner_password",
        "change_me_app_test_password",
        "change_me_sandbox_password",
        "changeme",
        "password",
    }
)
_SHARED_TEST_DB_NAMES: frozenset[str] = frozenset(
    {
        APPROVED_POSTGRES_TEST_DB_NAME,
        "mip_platform_upgrade_test",
        "mip_platform_migration_test",
    }
)


def validate_runtime_database_startup(
    *,
    app_env: str | None = None,
    database_url: str | None = None,
    require_postgresql: bool | None = None,
    strict_require_explicit_url: bool = False,
) -> dict[str, str | int | bool | None]:
    """Validate runtime database configuration at startup and return redacted identity metadata.

 Fail-closed rules:
 - In `production` (or when `strict_require_explicit_url=True` with PostgreSQL required),
 `DATABASE_URL` MUST be explicitly configured — never falls back to SQLite or placeholder templates.
 - In `production`, refuses SQLite URLs, placeholder passwords (`CHANGE_ME_*`), and shared test
 database names (`mip_platform_test`, `mip_platform_upgrade_test`, `mip_platform_migration_test`).
 - Supports Docker service DNS hostnames (e.g. `postgres:5432`) with zero `localhost` assumptions.
 - Never returns or logs raw passwords.
    """
    env_mode = resolve_app_environment(app_env)
    explicit_url = (
        database_url
        if database_url is not None
        else resolve_secret_value(
            "DATABASE_URL",
            "DATABASE_URL_FILE",
            settings_value=settings.database_url,
            settings_file_value=settings.database_url_file,
        )
    )
    must_use_pg = (
        require_postgresql
        if require_postgresql is not None
        else (
            env_mode == "production"
            or settings.mip_require_postgresql
            or os.environ.get("MIP_REQUIRE_POSTGRESQL") == "1"
        )
    )

    if not explicit_url or not explicit_url.strip():
        if env_mode == "production" or (strict_require_explicit_url and must_use_pg):
            raise RuntimeError(
                "CRITICAL: DATABASE_URL must be explicitly configured with a PostgreSQL Psycopg 3 "
                "connection string ('postgresql+psycopg://...'). Silent fallback to SQLite or "
                "hardcoded localhost templates is prohibited."
            )
        # Non-production test/dev startup where tests override `get_db`
        fallback_url = settings.normalized_database_url
        parsed_fb = make_url(fallback_url)
        tls_fb = resolve_postgres_tls_config(fallback_url)
        return {
            "app_env": env_mode,
            "configured_explicitly": "false",
            "dialect": parsed_fb.drivername,
            "host": parsed_fb.host,
            "port": parsed_fb.port,
            "database": parsed_fb.database,
            "db_sslmode": tls_fb["sslmode"] or "unset",
            "db_tls_enforced": tls_fb["tls_enforced"],
            "redacted_url": "<database target redacted>",
        }

    normalized = validate_runtime_database_url(explicit_url, require_postgresql=must_use_pg)
    if must_use_pg or is_postgresql_url(explicit_url):
        validate_destination(explicit_url)
    parsed = make_url(normalized)
    db_name = (parsed.database or "").strip()
    password_val = (parsed.password or "").strip().lower()

    if env_mode == "production":
        if not parsed.drivername.startswith("postgresql"):
            raise RuntimeError(
                f"CRITICAL: Production runtime requires PostgreSQL ('postgresql+psycopg://'), "
                f"got '{parsed.drivername}'."
            )
        if not db_name:
            raise RuntimeError("CRITICAL: Production DATABASE_URL must specify an explicit database name.")
        if db_name.lower() in _SHARED_TEST_DB_NAMES:
            raise RuntimeError(
                f"CRITICAL: Production runtime refuses shared test database target '{db_name}'."
            )
        if not password_val or password_val in _PLACEHOLDER_DB_PASSWORDS or password_val.startswith("change_me"):
            raise RuntimeError(
                "CRITICAL: Production DATABASE_URL uses an empty or placeholder password. "
                "Supply runtime credentials via environment or secret management."
            )

    tls_cfg = resolve_postgres_tls_config(normalized)

    return {
        "app_env": env_mode,
        "configured_explicitly": "true",
        "dialect": parsed.drivername,
        "host": parsed.host,
        "port": parsed.port,
        "database": db_name,
        "db_sslmode": tls_cfg["sslmode"] or "unset",
        "db_tls_enforced": tls_cfg["tls_enforced"],
        "redacted_url": "<database target redacted>",
    }


settings = Settings()
