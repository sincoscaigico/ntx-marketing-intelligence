"""Fail-Closed Safety Guards for PostgreSQL Backup & Restore Operations (M6.3C).

Enforces:
1. Zero implicit database URL resolution (never auto-reads DATABASE_URL or MIP_TEST_*).
2. Strict environment classification and live ConnectionIdentity verification.
3. Unconditional refusal of shared/protected/incident databases for backup/restore drills.
4. Restore target MUST be explicitly classified as disposable AND explicitly confirmed.
5. Output directory guards: outside Git repo, outside PGDATA, no symlinks/reparse points,
   sufficient free disk space, and Windows ACL inspection via `icacls`.
6. Ephemeral owner-restricted `.pgpass` credential passing (NEVER passwords on CLI args).
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import ipaddress
import os
from pathlib import Path
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
from typing import Callable, Iterator, Mapping, Sequence

from sqlalchemy.engine import make_url

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import (  # noqa: E402
    APPROVED_POSTGRES_DB_NAME,
    validate_runtime_database_url,
)
from app.core.db_operation_plan import worker_child_environment  # noqa: E402
from app.core.db_safety import (  # noqa: E402
    ConnectionIdentity,
    DatabaseEnvironmentClass,
    PROTECTED_POSTGRES_DATABASES,
    probe_connection_identity,
    redact_database_url,
)
from app.core.db_preconnect import (  # noqa: E402
    OperationScope, require_operational_attestation, validate_destination,
    validate_libpq_environment, validate_subprocess_environment,
)

# Databases that MUST NEVER be used as backup sources or restore targets in test/drill tooling.
BLOCKED_SHARED_OR_INCIDENT_DATABASES: frozenset[str] = frozenset(
    {
        "mip_platform_test",
        "mip_platform_upgrade_test",
        "mip_platform_migration_test",
        "mip_platform_dev",
        "mip_platform_staging",
        "postgres",
        "template0",
        "template1",
    }
)

DISPOSABLE_RESTORE_PREFIXES: tuple[str, ...] = ("mip_sandbox_", "mip_restore_")
DEFAULT_MIN_FREE_BYTES: int = 50 * 1024 * 1024  # 50 MB minimum safety margin
_FILE_ATTRIBUTE_REPARSE_POINT: int = 0x0400
_ACL_TIMEOUT_SECONDS: float = 15.0
_ALLOWED_PG_TOOLS: frozenset[str] = frozenset({"pg_dump", "pg_restore", "psql"})


class BackupSafetyError(PermissionError):
    """Raised whenever a backup or restore safety precondition fails (fail closed)."""


@dataclass(frozen=True)
class VerifiedEndpoint:
    """Credential-free verified PostgreSQL endpoint metadata."""

    environment_class: DatabaseEnvironmentClass
    redacted_url: str
    host: str
    port: int
    database: str
    role: str
    server_version: str
    identity: ConnectionIdentity


def _norm_host(host: str | None) -> str:
    cleaned = (host or "").strip().lower()
    if "/" in cleaned:
        cleaned = cleaned.split("/", 1)[0]
    return cleaned


def _parse_attested_ips(raw_ips: str | Sequence[str]) -> frozenset[ipaddress.IPv4Address | ipaddress.IPv6Address] | None:
    if isinstance(raw_ips, str):
        candidates: Sequence[str] = (raw_ips,)
    elif isinstance(raw_ips, Sequence) and not isinstance(raw_ips, (bytes, bytearray)):
        candidates = raw_ips
    else:
        return None
    if not candidates:
        return None
    parsed: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for item in candidates:
        if not isinstance(item, str) or not item.strip():
            return None
        try:
            parsed.append(ipaddress.ip_address(_norm_host(item)))
        except ValueError:
            return None
    return frozenset(parsed)


def _hosts_match(
    a: str | None,
    b: str | None,
    *,
    attested_endpoint_map: Mapping[str, str | Sequence[str]] | None = None,
    require_attested_ip: bool = False,
) -> bool:
    """Validate endpoint/host equality strictly against explicit attested mapping.

    Never equates localhost/127.0.0.1/::1 or unattested host-to-IP pairs.
    """
    na, nb = _norm_host(a), _norm_host(b)
    if not na or not nb:
        return False

    if attested_endpoint_map is None:
        if require_attested_ip:
            return False
        return na == nb

    normalized_map: dict[str, str | Sequence[str]] = {}
    for key, val in attested_endpoint_map.items():
        nk = _norm_host(key)
        if nk:
            normalized_map[nk] = val
    if nb not in normalized_map:
        return False

    attested_ips = _parse_attested_ips(normalized_map[nb])
    if not attested_ips:
        return False

    try:
        actual_ip = ipaddress.ip_address(na)
    except ValueError:
        if require_attested_ip:
            return False
        return na == nb
    return actual_ip in attested_ips


def _parse_pg_major(version_str: str) -> int | None:
    cleaned = (version_str or "").strip()
    if not cleaned:
        return None
    head = cleaned.split()[0].split(".")[0]
    return int(head) if head.isdigit() else None


def resolve_pg_binary(
    tool_name: str,
    *,
    pg_bin_dir: Path | None = None,
    binary_path: Path | None = None,
    expected_sha256: str | None = None,
) -> Path:
    """Locate a PostgreSQL CLI binary strictly from an explicit verified absolute path.

    PATH lookup (`shutil.which`) and implicit directory/env fallbacks are forbidden.
    """
    if not isinstance(tool_name, str) or not tool_name.strip():
        raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')
    cleaned_tool = tool_name.strip()
    if "/" in cleaned_tool or "\\" in cleaned_tool or ".." in cleaned_tool:
        raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')
    base_tool = cleaned_tool[:-4] if cleaned_tool.lower().endswith(".exe") else cleaned_tool
    if base_tool.lower() not in _ALLOWED_PG_TOOLS:
        raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')

    exe_name = f"{base_tool}.exe" if os.name == "nt" else base_tool
    allowed_names = {base_tool.lower(), f"{base_tool.lower()}.exe"}

    if binary_path is not None:
        candidate = Path(binary_path)
        if not candidate.is_absolute() or candidate.name.lower() not in allowed_names:
            raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')
    elif pg_bin_dir is not None:
        bin_dir = Path(pg_bin_dir)
        if not bin_dir.is_absolute():
            raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')
        assert_path_has_no_symlinks(bin_dir)
        candidate = bin_dir / exe_name
    else:
        raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')

    assert_path_has_no_symlinks(candidate)
    if not candidate.is_file():
        raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')

    if expected_sha256 is not None:
        if not isinstance(expected_sha256, str) or len(expected_sha256.strip()) != 64:
            raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')
        digest = hashlib.sha256()
        with candidate.open("rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        if digest.hexdigest().upper() != expected_sha256.strip().upper():
            raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')

    return candidate


def _is_reparse_or_symlink(path: Path) -> bool:
    """Detect POSIX symlinks AND Windows NTFS junctions / reparse points."""
    try:
        if path.is_symlink():
            return True
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode):
            return True
        attrs = getattr(st, "st_file_attributes", 0)
        if attrs & _FILE_ATTRIBUTE_REPARSE_POINT:
            return True
    except FileNotFoundError:
        return False
    return False


def assert_path_has_no_symlinks(path: Path) -> None:
    """Refuse any path that is itself (or traverses through) a symlink or Windows reparse point."""
    raw = Path(os.path.abspath(str(path)))
    current = raw
    for candidate in (current, *current.parents):
        if candidate.exists() and _is_reparse_or_symlink(candidate):
            raise BackupSafetyError(
                'Database safety validation failed; diagnostic values withheld.'
            )


def _is_subpath(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def inspect_windows_directory_acl(path: Path) -> dict[str, object]:
    """Read-only directory ACL check (fails closed on ACL command failure)."""
    if os.name != "nt":
        st = os.stat(path)
        mode = oct(st.st_mode & 0o777)
        return {"platform": os.name, "mode": mode, "broad_access_warning": (st.st_mode & 0o077) != 0}

    try:
        proc = subprocess.run(
            ["icacls", str(path)],
            capture_output=True,
            text=True,
            check=True,
            timeout=_ACL_TIMEOUT_SECONDS,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        ) from None
    output = proc.stdout + proc.stderr
    broad_tokens = ("Everyone:(", "BUILTIN\\Users:(", "Authenticated Users:(")
    flagged = [tok.rstrip(":(") for tok in broad_tokens if tok.lower() in output.lower()]
    return {
        "platform": "windows",
        "icacls_rc": proc.returncode,
        "broad_access_principals": flagged,
        "broad_access_warning": bool(flagged),
    }


def distinct_source_vs_target(
    *,
    source_cluster_id: str | None,
    target_cluster_id: str | None,
    source_host: str | None,
    source_port: int | None,
    source_database: str | None,
    target_host: str | None,
    target_port: int | None,
    target_database: str | None,
) -> None:
    """Fail closed unless source and restore target are provably distinct."""
    src_cid = (source_cluster_id or "").strip()
    tgt_cid = (target_cluster_id or "").strip()
    src_host = _norm_host(source_host)
    tgt_host = _norm_host(target_host)
    src_db = (source_database or "").strip().lower()
    tgt_db = (target_database or "").strip().lower()

    if (
        not src_cid
        or not tgt_cid
        or not src_host
        or not tgt_host
        or not src_db
        or not tgt_db
        or not isinstance(source_port, int)
        or isinstance(source_port, bool)
        or not isinstance(target_port, int)
        or isinstance(target_port, bool)
        or not 1 <= source_port <= 65535
        or not 1 <= target_port <= 65535
    ):
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    if src_cid == tgt_cid and src_db == tgt_db:
        raise BackupSafetyError(
            "SAFETY GUARD BLOCKED: Restore target matches source cluster and database identity."
        )
    if src_host == tgt_host and source_port == target_port and src_db == tgt_db:
        raise BackupSafetyError(
            "SAFETY GUARD BLOCKED: Restore target matches source endpoint and database."
        )


def empty_target_required(
    *,
    table_count: int,
    sequence_count: int,
    view_count: int,
) -> None:
    """Fail closed unless the disposable restore target contains zero tables, sequences, and views."""
    for count in (table_count, sequence_count, view_count):
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            raise BackupSafetyError(
                'Database safety validation failed; diagnostic values withheld.'
            )
    if table_count != 0 or sequence_count != 0 or view_count != 0:
        raise BackupSafetyError(
            "SAFETY GUARD BLOCKED: Restore target must be empty (tables=0, sequences=0, views=0)."
        )


def validate_backup_destination_dir(
    dest_dir: Path,
    *,
    repo_root: Path = PROJECT_ROOT,
    pg_data_dir: Path | None = None,
    allow_inside_repo: bool = False,
    min_free_bytes: int = DEFAULT_MIN_FREE_BYTES,
    create_if_missing: bool = False,
) -> Path:
    """Validate that a backup output directory is safe, local, non-symlink, outside repo & PGDATA."""
    if not dest_dir or not str(dest_dir).strip():
        raise BackupSafetyError("SAFETY GUARD BLOCKED: Backup destination directory is required.")

    raw_abs = Path(os.path.abspath(str(dest_dir)))
    assert_path_has_no_symlinks(raw_abs)
    resolved = raw_abs.resolve()

    if not allow_inside_repo and _is_subpath(resolved, repo_root):
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    pgdata_candidates: list[Path] = []
    if pg_data_dir is not None:
        pgdata_candidates.append(pg_data_dir)
    env_pgdata = os.environ.get("PGDATA", "").strip()
    if env_pgdata:
        pgdata_candidates.append(Path(env_pgdata))
    pgdata_candidates.append(Path(r"E:\PostgreSQLData"))

    for pgd in pgdata_candidates:
        if _is_subpath(resolved, pgd):
            raise BackupSafetyError(
                'Database safety validation failed; diagnostic values withheld.'
            )

    if (resolved / "PG_VERSION").is_file() or (resolved / "postgresql.conf").is_file():
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    if not resolved.exists():
        if create_if_missing:
            resolved.mkdir(parents=True, exist_ok=True)
        else:
            raise BackupSafetyError(
                'Database safety validation failed; diagnostic values withheld.'
            )
    if not resolved.is_dir():
        raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')

    usage = shutil.disk_usage(resolved)
    if usage.free < min_free_bytes:
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    return resolved


def validate_backup_source(
    *,
    source_url: str | None,
    environment_class: DatabaseEnvironmentClass,
    expected_database: str,
    expected_host: str,
    expected_port: int,
    expected_pg_major: int = 16,
    allow_runtime_backup: bool = False,
    attested_endpoint_map: Mapping[str, str | Sequence[str]] | None = None,
    identity_probe: Callable[[str], ConnectionIdentity] | None = None,
) -> VerifiedEndpoint:
    """Fail-closed validation of an explicitly supplied PostgreSQL backup source."""
    validate_destination(source_url, scope=OperationScope.BACKUP)
    if not source_url or not source_url.strip():
        raise BackupSafetyError(
            "SAFETY GUARD BLOCKED: Explicit source database URL is required (no implicit env fallback)."
        )

    redacted = redact_database_url(source_url)
    try:
        normalized = validate_runtime_database_url(source_url, require_postgresql=True)
    except Exception as exc:
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        ) from None

    parsed = make_url(normalized)
    url_db = (parsed.database or "").strip()
    url_host = (parsed.host or "").strip()
    url_port = parsed.port
    url_role = (parsed.username or "").strip()

    if not expected_database or not expected_database.strip():
        raise BackupSafetyError("SAFETY GUARD BLOCKED: expected_database must be explicitly provided.")

    if url_db.lower() in BLOCKED_SHARED_OR_INCIDENT_DATABASES:
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    if url_db.lower() == APPROVED_POSTGRES_DB_NAME:
        if environment_class != DatabaseEnvironmentClass.RUNTIME or not allow_runtime_backup:
            raise BackupSafetyError(
                'Database safety validation failed; diagnostic values withheld.'
            )
    elif environment_class == DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST:
        if not url_db.lower().startswith(DISPOSABLE_RESTORE_PREFIXES):
            raise BackupSafetyError(
                'Database safety validation failed; diagnostic values withheld.'
            )
    elif environment_class != DatabaseEnvironmentClass.RUNTIME:
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    if url_db != expected_database.strip():
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if not _hosts_match(url_host, expected_host, attested_endpoint_map=attested_endpoint_map):
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if url_port != expected_port:
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    identity = _probe_endpoint_identity(
        normalized,
        redacted,
        identity_probe,
        operation_scope=OperationScope.BACKUP,
    )
    _assert_live_identity_matches(
        identity=identity,
        expected_db=expected_database.strip(),
        expected_host=expected_host,
        expected_port=expected_port,
        expected_pg_major=expected_pg_major,
        blocked_dbs=BLOCKED_SHARED_OR_INCIDENT_DATABASES,
        require_not_recovery=False,
        attested_endpoint_map=attested_endpoint_map,
    )

    return VerifiedEndpoint(
        environment_class=environment_class,
        redacted_url=redacted,
        host=_norm_host(url_host),  # Logical TLS/passfile host; never substitute an IP.
        port=identity.server_port or int(url_port),
        database=identity.database,
        role=identity.user or url_role,
        server_version=identity.server_version,
        identity=identity,
    )


def validate_restore_target(
    *,
    target_url: str | None,
    environment_class: DatabaseEnvironmentClass,
    expected_database: str,
    expected_host: str,
    expected_port: int,
    confirm_disposable_restore: bool,
    expected_pg_major: int = 16,
    attested_endpoint_map: Mapping[str, str | Sequence[str]] | None = None,
    identity_probe: Callable[[str], ConnectionIdentity] | None = None,
) -> VerifiedEndpoint:
    """Fail-closed validation of a PostgreSQL restore destination (strictly disposable only)."""
    # Existing disposable-target checks remain below. No caller-provided URL,
    # identity probe or supplied connection is a trusted Docker attestation.
    validate_libpq_environment()
    require_operational_attestation(OperationScope.RESTORE)
    if not confirm_disposable_restore:
        raise BackupSafetyError(
            "SAFETY GUARD BLOCKED: Explicit operator confirmation (confirm_disposable_restore=True) "
            "is required before restoring any backup."
        )
    if environment_class != DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST:
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if not target_url or not target_url.strip():
        raise BackupSafetyError(
            "SAFETY GUARD BLOCKED: Explicit disposable target database URL is required."
        )

    redacted = redact_database_url(target_url)
    try:
        normalized = validate_runtime_database_url(target_url, require_postgresql=True)
    except Exception as exc:
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        ) from None

    parsed = make_url(normalized)
    url_db = (parsed.database or "").strip()
    url_host = (parsed.host or "").strip()
    url_port = parsed.port
    url_role = (parsed.username or "").strip()

    if url_db.lower() in PROTECTED_POSTGRES_DATABASES:
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if not url_db.lower().startswith(DISPOSABLE_RESTORE_PREFIXES):
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if url_db != expected_database.strip():
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if not _hosts_match(url_host, expected_host, attested_endpoint_map=attested_endpoint_map):
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if url_port != expected_port:
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    identity = _probe_endpoint_identity(
        normalized,
        redacted,
        identity_probe,
        operation_scope=OperationScope.RESTORE,
    )
    _assert_live_identity_matches(
        identity=identity,
        expected_db=expected_database.strip(),
        expected_host=expected_host,
        expected_port=expected_port,
        expected_pg_major=expected_pg_major,
        blocked_dbs=PROTECTED_POSTGRES_DATABASES,
        require_not_recovery=True,
        attested_endpoint_map=attested_endpoint_map,
    )

    return VerifiedEndpoint(
        environment_class=environment_class,
        redacted_url=redacted,
        host=_norm_host(url_host),
        port=identity.server_port or int(url_port),
        database=identity.database,
        role=identity.user or url_role,
        server_version=identity.server_version,
        identity=identity,
    )


def _probe_endpoint_identity(
    normalized_url: str,
    redacted: str,
    identity_probe: Callable[[str], ConnectionIdentity] | None,
    *,
    operation_scope: OperationScope = OperationScope.BACKUP,
) -> ConnectionIdentity:
    if operation_scope not in (OperationScope.BACKUP, OperationScope.RESTORE):
        raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')
    require_operational_attestation(operation_scope)
    if identity_probe is not None:
        return identity_probe(normalized_url)
    from app.db.session import build_engine

    eng = build_engine(normalized_url, require_postgresql=True, operation_scope=operation_scope)
    try:
        return probe_connection_identity(eng)
    except Exception as exc:
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        ) from None
    finally:
        eng.dispose()


def _assert_live_identity_matches(
    *,
    identity: ConnectionIdentity,
    expected_db: str,
    expected_host: str,
    expected_port: int,
    expected_pg_major: int,
    blocked_dbs: frozenset[str],
    require_not_recovery: bool,
    attested_endpoint_map: Mapping[str, str | Sequence[str]] | None = None,
) -> None:
    actual_db = (identity.database or "").strip()
    if not actual_db or actual_db.lower() in blocked_dbs:
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if actual_db != expected_db:
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if not _hosts_match(
        identity.server_addr,
        expected_host,
        attested_endpoint_map=attested_endpoint_map,
        require_attested_ip=attested_endpoint_map is not None,
    ):
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if identity.server_port != expected_port:
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    major = _parse_pg_major(identity.server_version)
    if major != expected_pg_major:
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if require_not_recovery and identity.in_recovery:
        raise BackupSafetyError(
            "SAFETY GUARD BLOCKED: Target PostgreSQL server is in read-only recovery/replica mode."
        )


def _escape_pgpass_field(val: str) -> str:
    return val.replace("\\", "\\\\").replace(":", "\\:")


def validate_worker_environment(
    base_env: Mapping[str, str],
    *,
    worker_os: str | None = None,
    generated_passfile: str | None = None,
) -> dict[str, str]:
    """Explicit Windows vs POSIX worker environment validation (no silent fallback)."""
    resolved_os = worker_os or ("windows" if os.name == "nt" else "posix")
    if resolved_os == "windows":
        return validate_subprocess_environment(base_env, generated_passfile=generated_passfile)
    if resolved_os == "posix":
        return worker_child_environment(base_env, passfile=generated_passfile, worker_os="posix")
    raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')


def create_owner_restricted_passfile(
    content: str,
    *,
    temp_dir: Path | None = None,
    worker_os: str | None = None,
    acl_runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    current_user: str | None = None,
) -> Path:
    """Enforce owner-only ACL BEFORE writing any secret bytes; fail closed on ACL error."""
    resolved_os = worker_os or ("windows" if os.name == "nt" else "posix")
    if resolved_os not in ("windows", "posix"):
        raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')

    tmp_root = Path(temp_dir if temp_dir is not None else tempfile.gettempdir()).resolve()
    assert_path_has_no_symlinks(tmp_root)
    if not tmp_root.is_dir():
        raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')

    pgpass_path = tmp_root / f"mip_ephemeral_{secrets.token_hex(12)}.pgpass"
    payload = content.encode("utf-8")

    try:
        if resolved_os == "windows":
            # Create an empty 0-byte file first — ZERO secret bytes written before ACL lock.
            fd = os.open(str(pgpass_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(fd)

            owner = (current_user if current_user is not None else os.environ.get("USERNAME", "")).strip()
            if not owner or any(c in owner for c in "\x00\r\n"):
                raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')

            run_acl = acl_runner or subprocess.run
            proc = run_acl(
                ["icacls", str(pgpass_path), "/inheritance:r", "/grant:r", f"{owner}:(R,W)"],
                capture_output=True,
                text=True,
                check=True,
                timeout=_ACL_TIMEOUT_SECONDS,
            )
            if proc.returncode != 0:
                raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')

            # Re-verify no symlink/reparse substitution before writing secret bytes.
            assert_path_has_no_symlinks(pgpass_path)
            with pgpass_path.open("wb") as handle:
                handle.write(payload)
        else:
            # Create exclusively with mode 0600 (empty file first), enforce & verify mode, then write.
            fd = os.open(str(pgpass_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                if acl_runner is not None:
                    proc = acl_runner(
                        ["chmod", "600", str(pgpass_path)],
                        capture_output=True,
                        text=True,
                        check=True,
                        timeout=_ACL_TIMEOUT_SECONDS,
                    )
                    if proc.returncode != 0:
                        raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')
                elif os.name != "nt":
                    os.fchmod(fd, 0o600)
                    if (stat.S_IMODE(os.fstat(fd).st_mode) & 0o077) != 0:
                        raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')
                os.write(fd, payload)
            finally:
                os.close(fd)
    except BackupSafetyError:
        pgpass_path.unlink(missing_ok=True)
        raise
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
        pgpass_path.unlink(missing_ok=True)
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        ) from None

    return pgpass_path


@contextmanager
def ephemeral_pgpass_env(
    database_url: str,
    *,
    base_env: dict[str, str] | None = None,
    operation_scope: OperationScope = OperationScope.BACKUP,
    worker_os: str | None = None,
    acl_runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    current_user: str | None = None,
    temp_dir: Path | None = None,
) -> Iterator[dict[str, str]]:
    """Create a temporary owner-only `.pgpass` file for `pg_dump`/`pg_restore` and shred on exit.

    Ensures credentials are NEVER passed on command-line arguments or leaked in logs.
    """
    if operation_scope not in (OperationScope.BACKUP, OperationScope.RESTORE):
        raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')
    resolved_os = worker_os or ("windows" if os.name == "nt" else "posix")
    # Validate the final inherited environment before file creation or process
    # execution. Operational use stays blocked until attestation is implemented.
    inherited_env = validate_worker_environment(
        dict(os.environ if base_env is None else base_env),
        worker_os=resolved_os,
    )
    validate_destination(database_url, scope=operation_scope)
    parsed = make_url(validate_runtime_database_url(database_url, require_postgresql=True))
    host = parsed.host or "127.0.0.1"
    port = str(parsed.port or 5432)
    dbname = parsed.database or "*"
    user = parsed.username or ""
    password = parsed.password or ""

    line = ":".join(
        _escape_pgpass_field(part) for part in (host, port, dbname, user, password)
    ) + "\n"

    pgpass_path = create_owner_restricted_passfile(
        line,
        temp_dir=temp_dir,
        worker_os=resolved_os,
        acl_runner=acl_runner,
        current_user=current_user,
    )
    try:
        env = dict(inherited_env)
        env["PGPASSFILE"] = str(pgpass_path)
        yield validate_worker_environment(env, worker_os=resolved_os, generated_passfile=str(pgpass_path))
    finally:
        if pgpass_path.exists():
            try:
                pgpass_path.write_bytes(b"\x00" * len(line.encode("utf-8")))
            except OSError:
                pass
            pgpass_path.unlink(missing_ok=True)


__all__ = [
    "BLOCKED_SHARED_OR_INCIDENT_DATABASES",
    "BackupSafetyError",
    "DEFAULT_MIN_FREE_BYTES",
    "DISPOSABLE_RESTORE_PREFIXES",
    "VerifiedEndpoint",
    "assert_path_has_no_symlinks",
    "create_owner_restricted_passfile",
    "distinct_source_vs_target",
    "empty_target_required",
    "ephemeral_pgpass_env",
    "inspect_windows_directory_acl",
    "resolve_pg_binary",
    "validate_backup_destination_dir",
    "validate_backup_source",
    "validate_restore_target",
    "validate_worker_environment",
]
