"""Database Environment Classification & Fail-Closed Destructive Test Safety Guard (M6.3A).

Provides defense-in-depth protection so that destructive PostgreSQL operations
(such as `DROP SCHEMA public CASCADE`) cannot execute against runtime, shared
development, shared integration, or protected acceptance databases.

Design principles:
1. Fail closed on every missing, ambiguous, or unexpected signal.
2. Never rely solely on database naming or pytest CLI marker filters.
3. Never fall back to `DATABASE_URL`, `MIP_TEST_DATABASE_URL`,
   `MIP_TEST_UPGRADE_DATABASE_URL`, or `MIP_TEST_MIGRATION_DATABASE_URL`.
4. Never emit database credentials or passwords in errors, logs, or reprs.
"""

from __future__ import annotations

from app.core.db_ownership import assert_owned_database
from app.core.db_diagnostics import secret_free_errors

from dataclasses import dataclass
from enum import Enum
import os
import re
from typing import Callable, Mapping

from sqlalchemy import Engine, text
from sqlalchemy.engine import make_url
from app.core.db_preconnect import assert_owned_postgres_engine

from app.core.config import (
    APPROVED_POSTGRES_DB_NAME,
    APPROVED_POSTGRES_TEST_DB_NAME,
    normalize_postgres_url,
    validate_runtime_database_url,
)

# =============================================================================
# 1. Database Environment Classification
# =============================================================================


class DatabaseEnvironmentClass(str, Enum):
    """Canonical database environment classes for MIP PostgreSQL operations."""

    RUNTIME = "runtime"
    SHARED_DEVELOPMENT = "shared_development"
    SHARED_INTEGRATION_TEST = "shared_integration_test"
    DISPOSABLE_MIGRATION_TEST = "disposable_migration_test"
    READ_ONLY_INSPECTION = "read_only_inspection"


# Explicit denylist of PostgreSQL databases that MUST NEVER be targets of
# destructive schema drops or automated resets.
PROTECTED_POSTGRES_DATABASES: frozenset[str] = frozenset(
    {
        APPROVED_POSTGRES_DB_NAME,  # mip_platform (runtime)
        APPROVED_POSTGRES_TEST_DB_NAME,  # mip_platform_test (shared integration)
        "mip_platform_upgrade_test",  # protected historical upgrade test DB
        "mip_platform_migration_test",  # protected historical migration test DB
        "mip_platform_dev",  # shared development DB
        "mip_platform_staging",  # future staging DB
        "mip_platform_prod",  # defensive alias
        "postgres",  # PostgreSQL default maintenance DB
        "template0",  # PostgreSQL system template
        "template1",  # PostgreSQL system template
    }
)

# Roles that must NEVER be permitted to run destructive sandbox test resets,
# regardless of operator environment configuration.
FORBIDDEN_DESTRUCTIVE_ROLES: frozenset[str] = frozenset(
    {
        "postgres",
        "mip_app_user",
        "rdsadmin",
        "cloudsqlsuperuser",
        "azure_pg_admin",
    }
)

# Explicit environment variable contract for destructive migration sandboxes.
ENV_ENABLE_DESTRUCTIVE_PG_TESTS = "MIP_ENABLE_DESTRUCTIVE_PG_TESTS"
ENV_DESTRUCTIVE_PG_SANDBOX_URL = "MIP_DESTRUCTIVE_PG_SANDBOX_URL"
ENV_DESTRUCTIVE_PG_SANDBOX_APP_URL = "MIP_DESTRUCTIVE_PG_SANDBOX_APP_URL"
ENV_DESTRUCTIVE_PG_SANDBOX_ID = "MIP_DESTRUCTIVE_PG_SANDBOX_ID"
ENV_DESTRUCTIVE_PG_ALLOWED_HOSTS = "MIP_DESTRUCTIVE_PG_ALLOWED_HOSTS"
ENV_DESTRUCTIVE_PG_ALLOWED_PORTS = "MIP_DESTRUCTIVE_PG_ALLOWED_PORTS"
ENV_DESTRUCTIVE_PG_ALLOWED_ROLES = "MIP_DESTRUCTIVE_PG_ALLOWED_ROLES"

# Non-sandbox URL env vars that MUST NEVER be used as fallbacks or aliases
# for destructive migration tests.
FORBIDDEN_FALLBACK_URL_ENV_VARS: tuple[str, ...] = (
    "DATABASE_URL",
    "MIP_DATABASE_URL",
    "MIP_MIGRATION_DATABASE_URL",
    "MIP_TEST_DATABASE_URL",
    "MIP_TEST_UPGRADE_DATABASE_URL",
    "MIP_TEST_MIGRATION_DATABASE_URL",
    "MIP_TEST_APP_DATABASE_URL",
)

SANDBOX_DB_PREFIX = "mip_sandbox_"
DEFAULT_ALLOWED_SANDBOX_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost"})
DEFAULT_ALLOWED_SANDBOX_PORTS: frozenset[int] = frozenset({5433})
DEFAULT_ALLOWED_SANDBOX_ROLES: frozenset[str] = frozenset({"mip_sandbox_owner"})

_TRUTHY_OPT_IN_VALUES: frozenset[str] = frozenset({"1", "true"})
_SANDBOX_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{3,47}$")
_PLACEHOLDER_SANDBOX_IDS: frozenset[str] = frozenset(
    {
        "test",
        "default",
        "sandbox",
        "none",
        "null",
        "changeme",
        "change_me",
        "placeholder",
        "local",
    }
)
_LOCALHOST_EQUIVALENTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})


class DestructiveDatabaseGuardError(PermissionError):
    """Raised whenever a destructive PostgreSQL test fails fail-closed authorization."""


@dataclass(frozen=True)
class ConnectionIdentity:
    """Verified server-side identity of an active PostgreSQL connection."""

    database: str
    user: str
    server_addr: str | None
    server_port: int | None
    in_recovery: bool = False
    server_version: str = ""


@dataclass(frozen=True)
class DestructiveTestAuthorization:
    """Immutable, credential-free proof that destructive sandbox checks passed."""

    environment_class: DatabaseEnvironmentClass
    sandbox_id: str
    redacted_url: str
    database: str
    host: str
    port: int
    role: str
    connected_identity: ConnectionIdentity


# =============================================================================
# 2. URL Redaction & Environment Classification Helpers
# =============================================================================


def redact_database_url(raw_url: str | None) -> str:
    """Untrusted URLs, conninfo and driver diagnostics are never safe labels.

    Even host/database/query fields can carry credentials. Do not echo them.
    """
    return "<database target redacted>" if raw_url else "<UNSET>"


def _canonical_endpoint_signature(raw_url: str | None) -> tuple[str, str, int | None, str] | None:
    """Return (driver, host, port, database) ignoring credentials for collision checks."""
    if not raw_url or not raw_url.strip():
        return None
    try:
        parsed = make_url(normalize_postgres_url(raw_url))
        host = (parsed.host or "").strip().lower()
        if host in _LOCALHOST_EQUIVALENTS:
            host = "127.0.0.1"
        return (
            parsed.drivername.lower(),
            host,
            parsed.port,
            (parsed.database or "").strip().lower(),
        )
    except Exception:
        return None


def classify_database_environment(
    database_url: str | None,
    *,
    declared_class: DatabaseEnvironmentClass | None = None,
    read_only: bool = False,
    sandbox_id: str | None = None,
) -> DatabaseEnvironmentClass:
    """Classify the target database environment without relying solely on DB naming.

    When `declared_class` is provided, verifies consistency with known protected
    database boundaries and fails closed on contradiction.
    """
    if read_only:
        return DatabaseEnvironmentClass.READ_ONLY_INSPECTION

    if not database_url or not database_url.strip():
        raise DestructiveDatabaseGuardError("Cannot classify environment: database URL is empty.")

    parsed = make_url(normalize_postgres_url(database_url))
    db_name = (parsed.database or "").strip().lower()

    if db_name in {APPROVED_POSTGRES_DB_NAME, "mip_platform_prod"}:
        inferred = DatabaseEnvironmentClass.RUNTIME
    elif db_name in {
        APPROVED_POSTGRES_TEST_DB_NAME,
        "mip_platform_upgrade_test",
        "mip_platform_migration_test",
    }:
        inferred = DatabaseEnvironmentClass.SHARED_INTEGRATION_TEST
    elif db_name in {"mip_platform_dev", "mip_platform_staging"}:
        inferred = DatabaseEnvironmentClass.SHARED_DEVELOPMENT
    elif (
        db_name.startswith(SANDBOX_DB_PREFIX)
        and db_name not in PROTECTED_POSTGRES_DATABASES
        and sandbox_id
        and _is_valid_sandbox_id(sandbox_id)
    ):
        inferred = DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST
    else:
        # Unknown databases are never treated as disposable by default.
        inferred = DatabaseEnvironmentClass.SHARED_DEVELOPMENT

    if declared_class is not None and declared_class != inferred:
        if inferred in {
            DatabaseEnvironmentClass.RUNTIME,
            DatabaseEnvironmentClass.SHARED_INTEGRATION_TEST,
            DatabaseEnvironmentClass.SHARED_DEVELOPMENT,
        } and declared_class == DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST:
            raise DestructiveDatabaseGuardError(
                'Database safety validation failed; diagnostic values withheld.'
            )
    return inferred


# =============================================================================
# 3. Strict Fail-Closed Destructive PostgreSQL Authorization Guard
# =============================================================================


def is_destructive_pg_tests_enabled(env: Mapping[str, str] | None = None) -> bool:
    """Return True strictly when MIP_ENABLE_DESTRUCTIVE_PG_TESTS is explicitly enabled."""
    source = os.environ if env is None else env
    raw = (source.get(ENV_ENABLE_DESTRUCTIVE_PG_TESTS) or "").strip().lower()
    return raw in _TRUTHY_OPT_IN_VALUES


def _is_valid_sandbox_id(sandbox_id: str | None) -> bool:
    if not sandbox_id:
        return False
    cleaned = sandbox_id.strip().lower()
    if cleaned in _PLACEHOLDER_SANDBOX_IDS:
        return False
    return bool(_SANDBOX_ID_PATTERN.match(cleaned))


def _normalize_server_addr(addr: str | None) -> str:
    if not addr:
        return ""
    cleaned = addr.strip().lower()
    # PostgreSQL inet_server_addr()::text may include CIDR suffix such as '127.0.0.1/32'
    if "/" in cleaned:
        cleaned = cleaned.split("/", 1)[0]
    return cleaned


def _host_matches_allowlist(host: str, allowed_hosts: frozenset[str]) -> bool:
    norm = _normalize_server_addr(host)
    if not norm:
        return False
    norm_allowed = {_normalize_server_addr(h) for h in allowed_hosts if h.strip()}
    if norm in norm_allowed:
        return True
    # Allow localhost <-> 127.0.0.1/::1 equivalence only when loopback is explicitly allowlisted
    if norm in _LOCALHOST_EQUIVALENTS and bool(norm_allowed & _LOCALHOST_EQUIVALENTS):
        return True
    return False


def _parse_csv_set(raw: str | None, default: frozenset[str]) -> frozenset[str]:
    if raw is None or not raw.strip():
        return default
    values = frozenset(item.strip().lower() for item in raw.split(",") if item.strip())
    if "*" in values:
        raise DestructiveDatabaseGuardError(
            "Wildcard '*' is forbidden in destructive sandbox allowlists."
        )
    return values


def _parse_port_set(raw: str | None, default: frozenset[int]) -> frozenset[int]:
    if raw is None or not raw.strip():
        return default
    ports: set[int] = set()
    for token in raw.split(","):
        tok = token.strip()
        if not tok:
            continue
        if not tok.isdigit():
            raise DestructiveDatabaseGuardError(
                'Database safety validation failed; diagnostic values withheld.'
            )
        port_val = int(tok)
        if not (1 <= port_val <= 65535):
            raise DestructiveDatabaseGuardError(
                'Database safety validation failed; diagnostic values withheld.'
            )
        ports.add(port_val)
    if not ports:
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    return frozenset(ports)


@secret_free_errors(DestructiveDatabaseGuardError)
def probe_connection_identity(engine: Engine) -> ConnectionIdentity:
    """Query actual PostgreSQL server/session identity using a read-only SELECT."""
    assert_owned_database(engine)
    assert_owned_postgres_engine(engine)
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT current_database(), current_user, "
                "inet_server_addr()::text, inet_server_port(), "
                "pg_is_in_recovery(), current_setting('server_version')"
            )
        ).one()
    return ConnectionIdentity(
        database=str(row[0] or ""),
        user=str(row[1] or ""),
        server_addr=str(row[2]) if row[2] is not None else None,
        server_port=int(row[3]) if row[3] is not None else None,
        in_recovery=bool(row[4]),
        server_version=str(row[5] or ""),
    )


@secret_free_errors(DestructiveDatabaseGuardError)
def authorize_destructive_pg_test(
    *,
    env: Mapping[str, str] | None = None,
    sandbox_url: str | None = None,
    sandbox_id: str | None = None,
    allowed_hosts: frozenset[str] | None = None,
    allowed_ports: frozenset[int] | None = None,
    allowed_roles: frozenset[str] | None = None,
    identity_probe: Callable[[str], ConnectionIdentity] | None = None,
    known_protected_urls: Mapping[str, str | None] | None = None,
) -> DestructiveTestAuthorization:
    """Fail-closed authorization gate required before ANY destructive PostgreSQL test.

    Enforces all defense-in-depth checks BEFORE any `DROP SCHEMA` or schema reset:
    1. Explicit opt-in (`MIP_ENABLE_DESTRUCTIVE_PG_TESTS=1` or `true`).
    2. Dedicated `MIP_DESTRUCTIVE_PG_SANDBOX_URL` (zero fallback to runtime/shared URLs).
    3. Explicit `MIP_DESTRUCTIVE_PG_SANDBOX_ID` bound to a `mip_sandbox_*` database name.
    4. Target database NOT in `PROTECTED_POSTGRES_DATABASES` (runtime/shared/system DBs).
    5. Target endpoint does NOT collide with any configured runtime/shared URL env var.
    6. URL host, port, and role strictly within allowlists and not in forbidden role denylist.
    7. Actual connected PostgreSQL `ConnectionIdentity` (database, user, host, port,
       non-replica) matches URL expectations and allowlists.
    """
    source = os.environ if env is None else env

    # Gate 1: Explicit opt-in required (default disabled)
    if not is_destructive_pg_tests_enabled(source):
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    # Gate 2: Explicit sandbox URL required (never fall back to runtime/shared/M1/M2 URLs)
    raw_url = sandbox_url if sandbox_url is not None else source.get(ENV_DESTRUCTIVE_PG_SANDBOX_URL)
    if not raw_url or not raw_url.strip():
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    redacted = redact_database_url(raw_url)

    try:
        normalized_url = validate_runtime_database_url(raw_url, require_postgresql=True)
    except Exception as exc:
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        ) from None

    parsed = make_url(normalized_url)
    url_db = (parsed.database or "").strip()
    url_host = (parsed.host or "").strip().lower()
    url_port = parsed.port
    url_role = (parsed.username or "").strip().lower()

    # Gate 3: Explicit sandbox identity required and bound to DB name
    resolved_sandbox_id = (
        sandbox_id if sandbox_id is not None else (source.get(ENV_DESTRUCTIVE_PG_SANDBOX_ID) or "")
    ).strip().lower()
    if not _is_valid_sandbox_id(resolved_sandbox_id):
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    # Gate 4: Protected database denylist & mandatory sandbox prefix + ID binding
    if not url_db:
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if url_db.lower() in PROTECTED_POSTGRES_DATABASES:
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    expected_id_token = resolved_sandbox_id.replace("-", "_")
    if not url_db.lower().startswith(SANDBOX_DB_PREFIX) or expected_id_token not in url_db.lower():
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    # Gate 5: Prevent aliasing / copying a protected or shared URL into SANDBOX_URL
    sandbox_sig = _canonical_endpoint_signature(normalized_url)
    protected_url_map: dict[str, str | None] = {
        k: source.get(k) for k in FORBIDDEN_FALLBACK_URL_ENV_VARS
    }
    if known_protected_urls:
        protected_url_map.update(known_protected_urls)
    for var_name, other_url in protected_url_map.items():
        if not other_url:
            continue
        other_sig = _canonical_endpoint_signature(other_url)
        if other_sig is not None and other_sig == sandbox_sig:
            raise DestructiveDatabaseGuardError(
                'Database safety validation failed; diagnostic values withheld.'
            )

    # Gate 6: Hostname, Port, and Role allowlist validation (fail closed)
    eff_hosts = (
        allowed_hosts
        if allowed_hosts is not None
        else _parse_csv_set(source.get(ENV_DESTRUCTIVE_PG_ALLOWED_HOSTS), DEFAULT_ALLOWED_SANDBOX_HOSTS)
    )
    eff_ports = (
        allowed_ports
        if allowed_ports is not None
        else _parse_port_set(source.get(ENV_DESTRUCTIVE_PG_ALLOWED_PORTS), DEFAULT_ALLOWED_SANDBOX_PORTS)
    )
    eff_roles = (
        allowed_roles
        if allowed_roles is not None
        else _parse_csv_set(source.get(ENV_DESTRUCTIVE_PG_ALLOWED_ROLES), DEFAULT_ALLOWED_SANDBOX_ROLES)
    )

    if not url_host or not _host_matches_allowlist(url_host, eff_hosts):
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if url_port is None or url_port not in eff_ports:
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if not url_role or url_role in FORBIDDEN_DESTRUCTIVE_ROLES:
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if url_role not in eff_roles:
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    # Gate 7: Environment classification verification
    env_class = classify_database_environment(
        normalized_url,
        declared_class=DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST,
        sandbox_id=resolved_sandbox_id,
    )
    if env_class != DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST:
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    # Gate 8: Live/Connected Server Identity Verification (fail closed if uncertain)
    if identity_probe is None:
        from app.db.session import build_engine

        probe_engine = build_engine(normalized_url, require_postgresql=True)
        try:
            connected = probe_connection_identity(probe_engine)
        except Exception as exc:
            raise DestructiveDatabaseGuardError(
                'Database safety validation failed; diagnostic values withheld.'
            ) from None
        finally:
            probe_engine.dispose()
    else:
        connected = identity_probe(normalized_url)

    actual_db = (connected.database or "").strip()
    actual_user = (connected.user or "").strip().lower()
    actual_addr = _normalize_server_addr(connected.server_addr)
    actual_port = connected.server_port

    if not actual_db or actual_db.lower() in PROTECTED_POSTGRES_DATABASES:
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if actual_db.lower() != url_db.lower():
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if not actual_db.lower().startswith(SANDBOX_DB_PREFIX) or expected_id_token not in actual_db.lower():
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if not actual_user or actual_user in FORBIDDEN_DESTRUCTIVE_ROLES or actual_user not in eff_roles:
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if actual_user != url_role:
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if not actual_addr or not _host_matches_allowlist(actual_addr, eff_hosts):
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if actual_port is None or actual_port not in eff_ports or actual_port != url_port:
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if connected.in_recovery:
        raise DestructiveDatabaseGuardError(
            "SAFETY GUARD BLOCKED: Connected PostgreSQL server is in recovery/replica mode."
        )

    return DestructiveTestAuthorization(
        environment_class=env_class,
        sandbox_id=resolved_sandbox_id,
        redacted_url=redacted,
        database=actual_db,
        host=actual_addr,
        port=actual_port,
        role=actual_user,
        connected_identity=connected,
    )


@secret_free_errors(DestructiveDatabaseGuardError)
def authorize_destructive_pg_sandbox_app_url(
    authorization: DestructiveTestAuthorization,
    *,
    env: Mapping[str, str] | None = None,
    sandbox_app_url: str | None = None,
    known_protected_urls: Mapping[str, str | None] | None = None,
) -> str:
    """Validate an explicit least-privilege runtime role URL bound to an authorized sandbox.

    Never falls back to `MIP_TEST_APP_DATABASE_URL`, `DATABASE_URL`, or any protected DB.
    """
    if not isinstance(authorization, DestructiveTestAuthorization):
        raise DestructiveDatabaseGuardError(
            "SAFETY GUARD BLOCKED: Valid DestructiveTestAuthorization required before resolving sandbox app URL."
        )
    source = os.environ if env is None else env
    raw_url = (
        sandbox_app_url
        if sandbox_app_url is not None
        else source.get(ENV_DESTRUCTIVE_PG_SANDBOX_APP_URL)
    )
    if not raw_url or not raw_url.strip():
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    redacted = redact_database_url(raw_url)
    try:
        normalized = validate_runtime_database_url(raw_url, require_postgresql=True)
    except Exception as exc:
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        ) from None

    parsed = make_url(normalized)
    app_db = (parsed.database or "").strip()
    app_host = (parsed.host or "").strip().lower()
    app_port = parsed.port

    if app_db.lower() in PROTECTED_POSTGRES_DATABASES or app_db.lower() != authorization.database.lower():
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if not _host_matches_allowlist(app_host, frozenset({authorization.host})) or app_port != authorization.port:
        raise DestructiveDatabaseGuardError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    app_sig = _canonical_endpoint_signature(normalized)
    protected_url_map: dict[str, str | None] = {
        k: source.get(k) for k in FORBIDDEN_FALLBACK_URL_ENV_VARS
    }
    if known_protected_urls:
        protected_url_map.update(known_protected_urls)
    for var_name, other_url in protected_url_map.items():
        if not other_url:
            continue
        other_sig = _canonical_endpoint_signature(other_url)
        if other_sig is not None and other_sig == app_sig:
            raise DestructiveDatabaseGuardError(
                'Database safety validation failed; diagnostic values withheld.'
            )

    return normalized


__all__ = [
    "ConnectionIdentity",
    "DEFAULT_ALLOWED_SANDBOX_HOSTS",
    "DEFAULT_ALLOWED_SANDBOX_PORTS",
    "DEFAULT_ALLOWED_SANDBOX_ROLES",
    "DatabaseEnvironmentClass",
    "DestructiveDatabaseGuardError",
    "DestructiveTestAuthorization",
    "ENV_DESTRUCTIVE_PG_ALLOWED_HOSTS",
    "ENV_DESTRUCTIVE_PG_ALLOWED_PORTS",
    "ENV_DESTRUCTIVE_PG_ALLOWED_ROLES",
    "ENV_DESTRUCTIVE_PG_SANDBOX_APP_URL",
    "ENV_DESTRUCTIVE_PG_SANDBOX_ID",
    "ENV_DESTRUCTIVE_PG_SANDBOX_URL",
    "ENV_ENABLE_DESTRUCTIVE_PG_TESTS",
    "FORBIDDEN_DESTRUCTIVE_ROLES",
    "FORBIDDEN_FALLBACK_URL_ENV_VARS",
    "PROTECTED_POSTGRES_DATABASES",
    "SANDBOX_DB_PREFIX",
    "authorize_destructive_pg_sandbox_app_url",
    "authorize_destructive_pg_test",
    "classify_database_environment",
    "is_destructive_pg_tests_enabled",
    "probe_connection_identity",
    "redact_database_url",
]
