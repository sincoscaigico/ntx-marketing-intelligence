"""Pure subprocess preparation, NOT operational authorization.

A future isolated worker must obtain fresh collector evidence and issue a
capability. Nothing in this module collects Docker/DNS, creates a passfile,
starts a process or makes a caller-created object trusted.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import ipaddress
from pathlib import PurePath, PurePosixPath, PureWindowsPath
import re
from types import MappingProxyType
from typing import Mapping

from app.core.db_preconnect import OperationScope, PreconnectSafetyError, require_operational_attestation
from app.core.db_tls_policy import resolve_trusted_tls_policy
from app.core.db_diagnostics import secret_free_errors

CHILD_OS_KEYS = frozenset({"SystemRoot", "WINDIR", "TEMP", "TMP", "LANG", "LC_ALL", "TZ"})
POSIX_CHILD_OS_KEYS = frozenset({"LANG", "LC_ALL", "TZ", "TMPDIR"})

_SAFE_PG_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]{1,62}$")
_SAFE_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?$")
_SHA256_HEX_RE = re.compile(r"^[0-9A-Fa-f]{64}$")
_CLUSTER_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{3,127}$")
_DISPOSABLE_RESTORE_PREFIXES = ("mip_sandbox_", "mip_restore_")
_PROTECTED_RESTORE_DATABASES = frozenset({
    "mip_platform",
    "mip_platform_test",
    "mip_platform_upgrade_test",
    "mip_platform_migration_test",
    "mip_platform_dev",
    "mip_platform_staging",
    "mip_clean_demo",
    "postgres",
    "template0",
    "template1",
})
_SCOPE_EXECUTABLES: dict[OperationScope, frozenset[str]] = {
    OperationScope.BACKUP: frozenset({"pg_dump", "pg_dump.exe"}),
    OperationScope.RESTORE: frozenset({"pg_restore", "pg_restore.exe"}),
}


def _deny():
    raise PreconnectSafetyError("Database subprocess plan rejected.") from None


def _absolute(path: str) -> bool:
    return bool(path) and (PurePath(path).is_absolute() or PureWindowsPath(path).is_absolute())


@secret_free_errors(PreconnectSafetyError)
def child_environment(base: Mapping[str, str], *, passfile: str) -> dict[str, str]:
    """Exact environment; deliberately no PATH, HOME, loader or OpenSSL input.

    Worker startup must supply required SystemRoot on Windows and controlled
    TEMP/TMP. Caller environment is rejected, never silently filtered.
    """
    if not _absolute(passfile) or any(c in passfile for c in "\x00\r\n"):
        _deny()
    if set(base) - (CHILD_OS_KEYS | {"PGPASSFILE"}):
        _deny()
    if "PGPASSFILE" in base and base["PGPASSFILE"] != passfile:
        _deny()
    if any(type(v) is not str or not v or len(v) > 4096 or any(c in v for c in "\x00\r\n") for v in base.values()):
        _deny()
    if not base.get("SystemRoot") or not _absolute(base["SystemRoot"]):
        _deny()  # Windows worker contract for this project.
    result = dict(base)
    result["PGPASSFILE"] = passfile
    return result


def _absolute_for_os(path: str, worker_os: str) -> bool:
    if not path:
        return False
    if worker_os == "posix":
        return PurePosixPath(path).is_absolute()
    if worker_os == "windows":
        return PureWindowsPath(path).is_absolute()
    return False


@secret_free_errors(PreconnectSafetyError)
def worker_child_environment(
    base: Mapping[str, str],
    *,
    passfile: str | None = None,
    worker_os: str = "windows",
) -> dict[str, str]:
    """Explicit Windows vs POSIX worker environment validator (no silent fallback)."""
    if worker_os == "windows":
        if passfile is None:
            result = child_environment(base, passfile="C:/mip-worker/validation-only.pgpass")
            result.pop("PGPASSFILE")
            return result
        return child_environment(base, passfile=passfile)
    if worker_os != "posix":
        _deny()
    if passfile is not None and (not PurePosixPath(passfile).is_absolute() or any(c in passfile for c in "\x00\r\n")):
        _deny()
    allowed_keys = POSIX_CHILD_OS_KEYS | ({"PGPASSFILE"} if passfile is not None else set())
    if set(base) - allowed_keys:
        _deny()
    if passfile is not None and "PGPASSFILE" in base and base["PGPASSFILE"] != passfile:
        _deny()
    if any(type(v) is not str or not v or len(v) > 4096 or any(c in v for c in "\x00\r\n") for v in base.values()):
        _deny()
    result = dict(base)
    if passfile is not None:
        result["PGPASSFILE"] = passfile
    return result


@dataclass(frozen=True, repr=False)
class OperationPlan:
    """Untrusted immutable proposal. Constructing it never grants execution."""
    scope: OperationScope
    argv: tuple[str, ...] = field(repr=False)
    environment: Mapping[str, str] = field(repr=False)
    passfile_identity: tuple[str, str, str, str] = field(repr=False)
    cluster_system_id: str = field(default="", repr=False)
    executable_sha256: str = field(default="", repr=False)
    hostaddr: str = field(default="", repr=False)

    def __repr__(self):
        return "OperationPlan(<proposal; unauthorized>)"


_SAFE_CONNINFO_KEY_RE = re.compile(r"^[a-z_]+$")
_SAFE_CONNINFO_VAL_RE = re.compile(r"^[A-Za-z0-9._:/-]+$")
_OPTIONAL_EMPTY_CONNINFO_KEYS = frozenset({"sslrootcert", "sslcert", "sslkey", "sslcrl", "sslcrldir"})


def _validate_digest(digest: str) -> str:
    if type(digest) is not str or not _SHA256_HEX_RE.match(digest):
        _deny()
    return digest.upper()


def build_verified_conninfo(options: Mapping[str, str]) -> str:
    """Serialize and round-trip verify libpq conninfo (uses psycopg.conninfo when installed)."""
    normalized: dict[str, str] = {}
    for key, val in options.items():
        if (
            type(key) is not str
            or type(val) is not str
            or not _SAFE_CONNINFO_KEY_RE.match(key)
            or (not val and key not in _OPTIONAL_EMPTY_CONNINFO_KEYS)
            or len(val) > 4096
            or any(c in val for c in "\x00\r\n")
        ):
            _deny()
        normalized[key] = val

    try:
        import psycopg.conninfo  # type: ignore[import-not-found]
    except ModuleNotFoundError:
        parts: list[str] = []
        for key, val in normalized.items():
            if val == "":
                parts.append(f"{key}=''")
            elif _SAFE_CONNINFO_VAL_RE.match(val):
                parts.append(f"{key}={val}")
            else:
                _deny()
        conninfo = " ".join(parts)
        parsed: dict[str, str] = {}
        for token in conninfo.split(" "):
            k, v = token.split("=", 1)
            parsed[k] = "" if v == "''" else v
        if parsed != normalized:
            _deny()
        return conninfo

    try:
        conninfo = psycopg.conninfo.make_conninfo(**normalized)
        if psycopg.conninfo.conninfo_to_dict(conninfo) != normalized:
            _deny()
        return conninfo
    except Exception:
        _deny()


@secret_free_errors(PreconnectSafetyError)
def prepare_operation_plan(
    *,
    scope: OperationScope,
    executable: str,
    approved_executable: str,
    executable_sha256: str,
    approved_executable_sha256: str,
    cluster_system_id: str,
    expected_host: str,
    expected_port: int,
    expected_database: str,
    expected_role: str,
    hostaddr: str,
    resolved_ips: tuple[str, ...],
    collected_at: float,
    now: float,
    archive: str,
    passfile: str,
    base_environment: Mapping[str, str],
    worker_os: str = "windows",
) -> OperationPlan:
    """Offline plan shape only for distinct BACKUP and RESTORE scopes.

    Evidence arguments carry no trusted provenance by themselves. Default
    execution remains strictly blocked by `require_operational_attestation`.
    """
    if type(scope) is not OperationScope or scope not in _SCOPE_EXECUTABLES:
        _deny()
    if (type(now) not in (int, float) or type(collected_at) not in (int, float)
            or not 0 <= now - collected_at <= 5):
        _deny()
    if type(cluster_system_id) is not str or not _CLUSTER_ID_RE.match(cluster_system_id):
        _deny()
    if type(expected_host) is not str or not _SAFE_HOST_RE.match(expected_host.lower()):
        _deny()
    if type(expected_port) is not int or isinstance(expected_port, bool) or not 1 <= expected_port <= 65535:
        _deny()
    if type(expected_database) is not str or not _SAFE_PG_IDENT_RE.match(expected_database):
        _deny()
    if type(expected_role) is not str or not _SAFE_PG_IDENT_RE.match(expected_role):
        _deny()
    if scope is OperationScope.RESTORE:
        if (expected_database.lower() in _PROTECTED_RESTORE_DATABASES
                or not expected_database.lower().startswith(_DISPOSABLE_RESTORE_PREFIXES)):
            _deny()
    try:
        ip = ipaddress.ip_address(hostaddr)
    except ValueError:
        _deny()
    if not ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast:
        _deny()
    if resolved_ips != (hostaddr,):
        _deny()
    if (type(executable) is not str or type(approved_executable) is not str or type(archive) is not str
            or not _absolute_for_os(executable, worker_os) or executable != approved_executable
            or PureWindowsPath(executable).name.lower() not in _SCOPE_EXECUTABLES[scope]
            or not _absolute_for_os(archive, worker_os) or any(c in executable + archive for c in "\x00\r\n")):
        _deny()
    verified_digest = _validate_digest(executable_sha256)
    if verified_digest != _validate_digest(approved_executable_sha256):
        _deny()
    tls = resolve_trusted_tls_policy().merge({})
    logical_host = expected_host.lower()
    port_str = str(expected_port)
    options = dict(
        tls,
        host=logical_host,
        hostaddr=hostaddr,
        port=port_str,
        dbname=expected_database,
        user=expected_role,
        gssencmode="disable",
    )
    conninfo = build_verified_conninfo(options)
    env = worker_child_environment(base_environment, passfile=passfile, worker_os=worker_os)
    if scope is OperationScope.BACKUP:
        argv = (
            executable, "--format=custom", "--no-owner", "--no-privileges",
            "--no-password", "--file", archive, "--dbname", conninfo,
        )
    else:
        argv = (
            executable, "--no-owner", "--no-privileges", "--exit-on-error",
            "--no-password", "--dbname", conninfo, archive,
        )
    return OperationPlan(
        scope=scope,
        argv=argv,
        environment=MappingProxyType(env),
        passfile_identity=(logical_host, port_str, expected_database, expected_role),
        cluster_system_id=cluster_system_id,
        executable_sha256=verified_digest,
        hostaddr=hostaddr,
    )


def execute_operation_plan(plan: object, *, runner=None):
    # A dataclass, dictionary, boolean or supplied callback cannot issue authority.
    # No collector/capability issuer exists yet. Never call runner here.
    scope = plan.scope if isinstance(plan, OperationPlan) else OperationScope.BACKUP
    require_operational_attestation(scope)
