"""Fail-Closed Alembic Migration Database URL Resolver & Safety Guard (M6.3E-3D).

Provides an isolated, database-connectivity-free helper for resolving and
validating migration database targets from:
  - `MIP_MIGRATION_DATABASE_URL`
  - `MIP_MIGRATION_DATABASE_URL_FILE`

Security & Safety Guarantees:
1. Reuses M6.3E-2 `resolve_secret_value()` conflict and file-validation semantics
   (fail closed if both direct and file sources are set, or if a secret file is
   missing, non-regular, unreadable, invalid UTF-8, or empty/whitespace-only).
2. Never falls back to `alembic.ini`'s `sqlalchemy.url` when an explicit
   migration source is configured or invalid, or when operating in `production`.
3. Never leaks raw URLs, passwords, secret contents, or host secret paths in
   exception messages, return objects, or logs.
4. Returns a validated `sqlalchemy.engine.URL` object (avoiding `ConfigParser`
   `%` interpolation errors and keeping raw credentials out of Alembic Config).
5. In `production` mode, strictly enforces:
   - explicit migration URL source;
   - exact `postgresql+psycopg` driver (rejects SQLite and wrong PG drivers);
   - exact migration role `mip_migration_owner`;
   - exact target database `mip_platform` (rejects incident DBs, test DBs,
     sandbox DBs, system/maintenance DBs, and unknown DBs);
   - non-empty, non-placeholder password;
   - rejection of unsafe localhost targets and host port `5433`.
"""

from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import os
from pathlib import Path
import re
from typing import Mapping

from sqlalchemy.engine import URL, make_url
from app.core.db_preconnect import OperationScope, validate_destination
from app.core.db_diagnostics import secret_free_errors

from app.core.config import (
    APPROVED_POSTGRES_DB_NAME,
    APPROVED_POSTGRES_TEST_DB_NAME,
    _PLACEHOLDER_DB_PASSWORDS,
    check_primary_db_migration_safety,
    resolve_app_environment,
    resolve_secret_value,
)

ENV_MIGRATION_DATABASE_URL = "MIP_MIGRATION_DATABASE_URL"
ENV_MIGRATION_DATABASE_URL_FILE = "MIP_MIGRATION_DATABASE_URL_FILE"

APPROVED_MIGRATION_ROLE = "mip_migration_owner"
APPROVED_MIGRATION_DRIVER = "postgresql+psycopg"
UNSAFE_PRODUCTION_PORTS: frozenset[int] = frozenset({5433})
UNSAFE_PRODUCTION_HOSTS: frozenset[str] = frozenset(
    {"localhost", "127.0.0.1", "::1", "0.0.0.0"}
)
INCIDENT_POSTGRES_DATABASES: frozenset[str] = frozenset(
    {"mip_platform_upgrade_test", "mip_platform_migration_test"}
)
FORBIDDEN_PRODUCTION_DATABASES: frozenset[str] = frozenset(
    {
        APPROVED_POSTGRES_TEST_DB_NAME,
        "mip_platform_upgrade_test",
        "mip_platform_migration_test",
        "mip_platform_dev",
        "mip_platform_staging",
        "mip_platform_prod",
        "postgres",
        "template0",
        "template1",
    }
)
_EXTRA_PLACEHOLDER_PASSWORDS: frozenset[str] = frozenset(
    {
        "placeholder",
        "secret",
        "admin",
        "postgres",
        "test",
        "example",
        "mip@2026",
    }
)
_DNS_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_MAX_DNS_HOSTNAME_LENGTH = 253
_UNSAFE_PRODUCTION_HOST_SUFFIXES: tuple[str, ...] = (
    ".localhost",
    ".localhost.localdomain",
    ".host.docker.internal",
)
_UNSAFE_PRODUCTION_HOST_EXACT: frozenset[str] = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "host.docker.internal",
    }
)


def _validate_production_hostname(raw_host: str | None) -> None:
    """Validate production migration database host offline (zero DNS lookups).

    - Classifies IP literals using stdlib `ipaddress`, rejecting loopback
      (all 127.0.0.0/8, ::1, and IPv4-mapped loopback), unspecified (0.0.0.0, ::),
      link-local, and multicast addresses while allowing valid private VPC and
      public routable database IPs.
    - Normalizes DNS names (lowercase + single trailing FQDN dot), rejecting
      `localhost`, `*.localhost`, `localhost.localdomain`, `host.docker.internal`,
      and invalid RFC 1035/1123 labels while allowing valid Compose service names
      (e.g. `postgres`) and standard FQDNs.
    """
    if not raw_host or not raw_host.strip():
        raise RuntimeError("CRITICAL: Production migration URL must specify a database host.")

    host = raw_host.strip().lower()
    if any(ch.isspace() for ch in host):
        raise RuntimeError("CRITICAL: Production migration URL contains an invalid database hostname.")

    ip_candidate = host[1:-1] if (host.startswith("[") and host.endswith("]")) else host
    try:
        ip_obj = ipaddress.ip_address(ip_candidate)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        mapped_v4 = ip_obj.ipv4_mapped if isinstance(ip_obj, ipaddress.IPv6Address) else None
        if ip_obj.is_loopback or (mapped_v4 is not None and mapped_v4.is_loopback):
            raise RuntimeError(
                "CRITICAL: Production migrations refuse loopback IP database host targets."
            )
        if ip_obj.is_unspecified or (mapped_v4 is not None and mapped_v4.is_unspecified):
            raise RuntimeError(
                "CRITICAL: Production migrations refuse unspecified IP database host targets."
            )
        if ip_obj.is_link_local or (mapped_v4 is not None and mapped_v4.is_link_local):
            raise RuntimeError(
                "CRITICAL: Production migrations refuse link-local IP database host targets."
            )
        if ip_obj.is_multicast or (mapped_v4 is not None and mapped_v4.is_multicast):
            raise RuntimeError(
                "CRITICAL: Production migrations refuse multicast IP database host targets."
            )
        return

    # DNS hostname validation (strip at most one trailing FQDN dot)
    if host.startswith(".") or host.endswith(".."):
        raise RuntimeError("CRITICAL: Production migration URL contains an invalid database hostname.")
    norm = host[:-1] if host.endswith(".") else host
    if not norm or len(norm) > _MAX_DNS_HOSTNAME_LENGTH:
        raise RuntimeError("CRITICAL: Production migration URL contains an invalid database hostname.")

    if norm in _UNSAFE_PRODUCTION_HOST_EXACT or norm.endswith(_UNSAFE_PRODUCTION_HOST_SUFFIXES):
        raise RuntimeError(
            "CRITICAL: Production migrations refuse localhost or Docker-host-alias targets."
        )

    labels = norm.split(".")
    for label in labels:
        if not label or len(label) > 63 or not _DNS_LABEL_RE.match(label):
            raise RuntimeError(
                "CRITICAL: Production migration URL contains an invalid DNS hostname label."
            )
    if len(labels) > 1 and labels[-1].isdigit():
        raise RuntimeError(
            "CRITICAL: Production migration URL contains an invalid numeric TLD/IPv4 host."
        )


def _sqlite_safety_url_from_parsed(parsed: URL) -> str:
    """Reconstruct unencoded sqlite:/// URL so Windows drive letters (C:) match protected paths."""
    db_path = parsed.database or ""
    return f"sqlite:///{db_path}"


@dataclass(frozen=True)
class ResolvedMigrationTarget:
    """Validated migration target keeping raw credentials out of repr/logs."""

    url: URL
    app_env: str
    source: str  # "env" | "file" | "fallback"
    redacted_url: str
    drivername: str
    host: str | None
    port: int | None
    username: str | None
    database: str | None

    def __repr__(self) -> str:
        return "ResolvedMigrationTarget(<redacted>)"


def _is_placeholder_password(password: str | None) -> bool:
    if not password or not password.strip():
        return True
    norm = password.strip().lower()
    if norm in _PLACEHOLDER_DB_PASSWORDS or norm in _EXTRA_PLACEHOLDER_PASSWORDS:
        return True
    if norm.startswith(("change_me", "changeme", "placeholder", "your_", "<")) or norm.endswith(">"):
        return True
    return False


def _read_secret_from_mapping(
    env_map: Mapping[str, str],
) -> tuple[str | None, str | None]:
    """Read migration URL from explicit mapping or os.environ via M6.3E-2 rules.

    Returns `(raw_url, source)` where `source` is `"env"`, `"file"`, or `None`.
    Never includes secret values or host file paths in error messages.
    """
    if env_map is os.environ:
        raw_direct = os.environ.get(ENV_MIGRATION_DATABASE_URL)
        raw_file = os.environ.get(ENV_MIGRATION_DATABASE_URL_FILE)
        has_direct = bool(isinstance(raw_direct, str) and raw_direct.strip())
        has_file = bool(isinstance(raw_file, str) and raw_file.strip())
        # Delegate to shared M6.3E-2 helper so conflict & file validation semantics are identical.
        resolved = resolve_secret_value(
            ENV_MIGRATION_DATABASE_URL,
            ENV_MIGRATION_DATABASE_URL_FILE,
            settings_value=None,
            settings_file_value=None,
        )
        if resolved is None:
            # Guard against explicitly configured whitespace-only file env var
            if ENV_MIGRATION_DATABASE_URL_FILE in os.environ and not has_file:
                raise RuntimeError(
                    'Database safety validation failed; diagnostic values withheld.'
                )
            if ENV_MIGRATION_DATABASE_URL in os.environ and not has_direct:
                raise RuntimeError(
                    'Database safety validation failed; diagnostic values withheld.'
                )
            return None, None
        return resolved, ("file" if has_file else "env")

    # Isolated mapping path (used by unit tests without mutating process env)
    has_direct_key = ENV_MIGRATION_DATABASE_URL in env_map
    has_file_key = ENV_MIGRATION_DATABASE_URL_FILE in env_map
    direct_val = env_map.get(ENV_MIGRATION_DATABASE_URL, "").strip()
    file_path_str = env_map.get(ENV_MIGRATION_DATABASE_URL_FILE, "").strip()

    if direct_val and file_path_str:
        raise RuntimeError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if direct_val:
        return direct_val, "env"
    if file_path_str:
        secret_path = Path(file_path_str)
        try:
            if not secret_path.exists():
                raise RuntimeError(
                    'Database safety validation failed; diagnostic values withheld.'
                )
            if not secret_path.is_file():
                raise RuntimeError(
                    'Database safety validation failed; diagnostic values withheld.'
                )
            content = secret_path.read_text(encoding="utf-8")
        except RuntimeError:
            raise
        except (OSError, UnicodeDecodeError):
            raise RuntimeError(
                'Database safety validation failed; diagnostic values withheld.'
            ) from None
        cleaned = content.strip()
        if not cleaned:
            raise RuntimeError(
                'Database safety validation failed; diagnostic values withheld.'
            )
        return cleaned, "file"

    if has_file_key:
        raise RuntimeError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if has_direct_key:
        raise RuntimeError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    return None, None


def _parse_url_sanitized(raw_url: str) -> URL:
    """Parse a SQLAlchemy URL without ever leaking raw credentials on failure."""
    try:
        return make_url(raw_url.strip())
    except Exception:
        raise RuntimeError(
            "Invalid migration database URL syntax. Verify the configured migration URL secret."
        ) from None


def _validate_production_migration_url(parsed: URL) -> None:
    """Apply strict fail-closed production migration guardrails."""
    driver = (parsed.drivername or "").strip().lower()
    if driver.startswith("sqlite"):
        raise RuntimeError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if driver != APPROVED_MIGRATION_DRIVER:
        raise RuntimeError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    _validate_production_hostname(parsed.host)

    effective_port = parsed.port if parsed.port is not None else 5432
    if effective_port in UNSAFE_PRODUCTION_PORTS:
        raise RuntimeError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    username = (parsed.username or "").strip()
    if not username:
        raise RuntimeError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if username != APPROVED_MIGRATION_ROLE:
        raise RuntimeError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    if _is_placeholder_password(parsed.password):
        raise RuntimeError(
            "CRITICAL: Production migration URL uses an empty or placeholder password. "
            "Supply valid migration credentials via secret file."
        )

    db_name = (parsed.database or "").strip()
    db_norm = db_name.lower()
    if not db_name:
        raise RuntimeError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if db_norm in INCIDENT_POSTGRES_DATABASES:
        raise RuntimeError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if (
        db_norm in FORBIDDEN_PRODUCTION_DATABASES
        or db_norm.endswith("_test")
        or db_norm.startswith("mip_sandbox_")
    ):
        raise RuntimeError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if db_name != APPROVED_POSTGRES_DB_NAME:
        raise RuntimeError(
            'Database safety validation failed; diagnostic values withheld.'
        )


@secret_free_errors(RuntimeError)
def resolve_migration_database_url(
    *,
    fallback_url: str | None = None,
    app_env: str | None = None,
    env: Mapping[str, str] | None = None,
) -> ResolvedMigrationTarget:
    """Resolve and validate the Alembic migration target URL without opening a DB connection.

    - In `production`, an explicit `MIP_MIGRATION_DATABASE_URL` or
      `MIP_MIGRATION_DATABASE_URL_FILE` source is mandatory and strictly validated.
    - In non-production (`development` / `testing`), falls back to `fallback_url`
      (e.g. `alembic.ini` `sqlalchemy.url`) ONLY when neither migration env var
      is configured, while still enforcing protected SQLite safeguards.
    """
    active_env = os.environ if env is None else env
    if app_env is not None and app_env.strip():
        env_mode = resolve_app_environment(app_env)
    else:
        raw_env_mode = active_env.get("MIP_APP_ENV") or active_env.get("APP_ENV")
        env_mode = resolve_app_environment(raw_env_mode)

    raw_explicit, source = _read_secret_from_mapping(active_env)

    if raw_explicit is not None and source is not None:
        parsed = _parse_url_sanitized(raw_explicit)
        if parsed.drivername.startswith("postgresql"):
            validate_destination(raw_explicit, scope=OperationScope.MIGRATION, env=active_env)
        if env_mode == "production":
            _validate_production_migration_url(parsed)
        else:
            # Even outside production, refuse protected SQLite baselines and open incident DBs
            if (parsed.drivername or "").lower().startswith("sqlite"):
                check_primary_db_migration_safety(_sqlite_safety_url_from_parsed(parsed))
            else:
                driver = (parsed.drivername or "").strip().lower()
                if driver.startswith("postgresql") and driver != APPROVED_MIGRATION_DRIVER:
                    raise RuntimeError(
                        'Database safety validation failed; diagnostic values withheld.'
                    )
                db_name = (parsed.database or "").strip()
                if db_name.lower() in INCIDENT_POSTGRES_DATABASES:
                    raise RuntimeError(
                        'Database safety validation failed; diagnostic values withheld.'
                    )

        return ResolvedMigrationTarget(
            url=parsed,
            app_env=env_mode,
            source=source,
            redacted_url="<database target redacted>",
            drivername=parsed.drivername,
            host=parsed.host,
            port=parsed.port,
            username=parsed.username,
            database=parsed.database,
        )

    # Neither explicit migration env var is set
    if env_mode == "production":
        raise RuntimeError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    if not fallback_url or not fallback_url.strip():
        raise RuntimeError(
            "No migration database URL configured and no fallback sqlalchemy.url provided."
        )

    parsed_fb = _parse_url_sanitized(fallback_url)
    if not (parsed_fb.drivername or "").lower().startswith("sqlite"):
        # Protected PostgreSQL migrations may never inherit alembic.ini targets.
        raise RuntimeError("Explicit migration PostgreSQL configuration is required; fallback is forbidden.")
    if (parsed_fb.drivername or "").lower().startswith("sqlite"):
        check_primary_db_migration_safety(_sqlite_safety_url_from_parsed(parsed_fb))

    return ResolvedMigrationTarget(
        url=parsed_fb,
        app_env=env_mode,
        source="fallback",
        redacted_url="<database target redacted>",
        drivername=parsed_fb.drivername,
        host=parsed_fb.host,
        port=parsed_fb.port,
        username=parsed_fb.username,
        database=parsed_fb.database,
    )


__all__ = [
    "APPROVED_MIGRATION_DRIVER",
    "APPROVED_MIGRATION_ROLE",
    "ENV_MIGRATION_DATABASE_URL",
    "ENV_MIGRATION_DATABASE_URL_FILE",
    "FORBIDDEN_PRODUCTION_DATABASES",
    "INCIDENT_POSTGRES_DATABASES",
    "ResolvedMigrationTarget",
    "UNSAFE_PRODUCTION_HOSTS",
    "UNSAFE_PRODUCTION_PORTS",
    "resolve_migration_database_url",
]
