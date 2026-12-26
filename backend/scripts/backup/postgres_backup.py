"""Fail-Closed PostgreSQL Logical Backup Script (`pg_dump -Fc`) (M6.3C).

Design guarantees:
1. ZERO implicit database URL fallback (caller must pass explicit source URL + expected identity).
2. Refuses shared/incident/system databases; refuses runtime DB unless explicitly authorized.
3. Validates output directory (outside Git repo, outside PGDATA, no symlinks/reparse points,
   sufficient free disk space) and inspects Windows ACLs (read-only).
4. Passes PostgreSQL credentials exclusively via an ephemeral owner-restricted `.pgpass` file
   shredded on exit — NEVER on CLI arguments, logs, or manifests.
5. Writes backup to a unique temporary file (`<id>.dump.tmp.<nonce>`), computes SHA-256,
   verifies the archive via `pg_restore --list`, then atomically promotes `<id>.dump` and
   writes `<id>.manifest.json`.
6. On ANY failure, deletes ONLY the exact temporary file created by the failed attempt and
   NEVER touches pre-existing valid backups.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import ipaddress
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from typing import Any, Callable, Mapping, Sequence

from sqlalchemy import text

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.db_safety import (  # noqa: E402
    ConnectionIdentity,
    DatabaseEnvironmentClass,
    redact_database_url,
)
from app.core.db_preconnect import (  # noqa: E402
    OperationScope, PreconnectSafetyError, create_guarded_engine, require_operational_attestation,
)
from scripts.backup.backup_manifest import (  # noqa: E402
    BackupManifest,
    VALID_RETENTION_CLASSES,
    compute_file_sha256,
    generate_backup_id,
    write_manifest_atomic,
)
from scripts.backup.backup_safety import (  # noqa: E402
    BackupSafetyError,
    DEFAULT_MIN_FREE_BYTES,
    _hosts_match,
    ephemeral_pgpass_env,
    inspect_windows_directory_acl,
    resolve_pg_binary,
    validate_backup_destination_dir,
    validate_backup_source,
)
from scripts.backup.verify_postgres_backup import (  # noqa: E402
    CommandRunner,
    DEFAULT_SUBPROCESS_TIMEOUT_SECONDS,
    build_verifier_environment,
    parse_pg_restore_list,
)


class BackupExecutionError(RuntimeError):
    """Raised when `pg_dump` or post-dump archive validation fails."""


@dataclass(frozen=True)
class BackupExecutionResult:
    """Credential-free summary returned after a verified backup succeeds."""

    backup_id: str
    archive_path: str
    manifest_path: str
    size_bytes: int
    sha256_checksum: str
    duration_seconds: float
    acl_inspection: dict[str, object]
    manifest: BackupManifest

    def to_public_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["manifest"] = self.manifest.to_dict()
        return payload


def _default_runner(cmd: list[str], *, env: dict[str, str] | None = None, timeout: float | None = None) -> subprocess.CompletedProcess[str]:
    require_operational_attestation(OperationScope.BACKUP)
    raise BackupSafetyError("Legacy raw-command runner disabled; reviewed operation plan required.")


def build_pg_dump_command(
    *,
    pg_dump_bin: Path,
    logical_host: str,
    attested_hostaddr: str,
    port: int,
    role: str,
    database: str,
    output_path: Path,
    attested_endpoint_map: Mapping[str, str | Sequence[str]],
) -> list[str]:
    """Bind `pg_dump` to an explicit attested IP (`hostaddr`) while keeping logical TLS host."""
    try:
        ipaddress.ip_address(attested_hostaddr)
    except ValueError:
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        ) from None
    if not _hosts_match(
        attested_hostaddr,
        logical_host,
        attested_endpoint_map=attested_endpoint_map,
        require_attested_ip=True,
    ):
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    from app.core.db_operation_plan import build_verified_conninfo

    options = {
        "host": logical_host.strip().lower(),
        "hostaddr": attested_hostaddr.strip(),
        "port": str(port),
        "dbname": database,
        "user": role,
        "gssencmode": "disable",
    }
    try:
        conninfo = build_verified_conninfo(options)
    except PreconnectSafetyError:
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        ) from None

    return [
        str(pg_dump_bin),
        "--format=custom",
        "--no-owner",
        "--no-privileges",
        "--no-password",
        "--file",
        str(output_path),
        "--dbname",
        conninfo,
    ]


def publish_backup_atomically(
    *,
    staging_dir: Path,
    staged_archive: Path,
    manifest: BackupManifest,
    final_archive: Path,
    final_manifest: Path,
    manifest_writer: Callable[[BackupManifest, Path], Path] = write_manifest_atomic,
) -> tuple[Path, Path]:
    """Stage manifest beside archive first, then promote cleanly with zero-orphan rollback."""
    if final_archive.exists() or final_manifest.exists():
        raise BackupExecutionError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    if not staged_archive.is_file() or staged_archive.stat().st_size <= 0:
        raise BackupExecutionError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    staged_manifest = staging_dir / final_manifest.name
    promoted_archive = False
    promoted_manifest = False
    try:
        manifest_writer(manifest, staged_manifest)
        if not staged_manifest.is_file() or staged_manifest.stat().st_size <= 0:
            raise BackupExecutionError(
                'Database safety validation failed; diagnostic values withheld.'
            )

        staged_archive.replace(final_archive)
        promoted_archive = True
        staged_manifest.replace(final_manifest)
        promoted_manifest = True
    except Exception:
        if promoted_manifest and final_manifest.exists():
            final_manifest.unlink(missing_ok=True)
        if promoted_archive and final_archive.exists():
            final_archive.unlink(missing_ok=True)
        if staged_archive.exists():
            staged_archive.unlink(missing_ok=True)
        if staged_manifest.exists():
            staged_manifest.unlink(missing_ok=True)
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise

    shutil.rmtree(staging_dir, ignore_errors=True)
    return final_archive, final_manifest


def _probe_alembic_revision(database_url: str) -> str:
    eng = create_guarded_engine(database_url, scope=OperationScope.BACKUP)
    try:
        with eng.connect() as conn:
            row = conn.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).fetchone()
            return str(row[0]) if row and row[0] else "UNKNOWN"
    finally:
        eng.dispose()


def run_postgres_backup(
    *,
    source_url: str | None,
    environment_class: DatabaseEnvironmentClass,
    expected_database: str,
    expected_host: str,
    expected_port: int,
    dest_dir: Path,
    retention_classification: str = "drill",
    expected_pg_major: int = 16,
    allow_runtime_backup: bool = False,
    allow_inside_repo: bool = False,
    create_dest_if_missing: bool = False,
    min_free_bytes: int = DEFAULT_MIN_FREE_BYTES,
    pg_bin_dir: Path | None = None,
    pg_data_dir: Path | None = None,
    require_all_core_objects: bool = True,
    now_utc: datetime | None = None,
    attested_endpoint_map: Mapping[str, str | Sequence[str]] | None = None,
    attested_hostaddr: str | None = None,
    identity_probe: Callable[[str], ConnectionIdentity] | None = None,
    alembic_revision_probe: Callable[[str], str] | None = None,
    command_runner: CommandRunner | None = None,
    manifest_writer: Callable[[BackupManifest, Path], Path] = write_manifest_atomic,
) -> BackupExecutionResult:
    """Execute a fail-closed custom-format PostgreSQL backup with atomic manifest creation."""
    if retention_classification not in VALID_RETENTION_CLASSES:
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    endpoint = validate_backup_source(
        source_url=source_url,
        environment_class=environment_class,
        expected_database=expected_database,
        expected_host=expected_host,
        expected_port=expected_port,
        expected_pg_major=expected_pg_major,
        allow_runtime_backup=allow_runtime_backup,
        attested_endpoint_map=attested_endpoint_map,
        identity_probe=identity_probe,
    )

    if attested_endpoint_map is None or not attested_hostaddr:
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    resolved_dest = validate_backup_destination_dir(
        dest_dir,
        pg_data_dir=pg_data_dir,
        allow_inside_repo=allow_inside_repo,
        min_free_bytes=min_free_bytes,
        create_if_missing=create_dest_if_missing,
    )
    acl_info = inspect_windows_directory_acl(resolved_dest)

    pg_dump_bin = resolve_pg_binary("pg_dump", pg_bin_dir=pg_bin_dir)
    pg_restore_bin = resolve_pg_binary("pg_restore", pg_bin_dir=pg_bin_dir)
    runner = command_runner or _default_runner
    verifier_env = build_verifier_environment()

    ver_proc = runner([str(pg_dump_bin), "--version"], env=verifier_env, timeout=DEFAULT_SUBPROCESS_TIMEOUT_SECONDS)
    if ver_proc.returncode != 0:
        raise BackupExecutionError(
            'Database safety validation failed; diagnostic values withheld.'
        )
    pg_dump_version = (ver_proc.stdout or "").strip() or "pg_dump (unknown)"

    rev_probe = alembic_revision_probe or _probe_alembic_revision
    try:
        alembic_revision = rev_probe(source_url or "")
    except Exception as exc:
        raise BackupExecutionError(
            'Database safety validation failed; diagnostic values withheld.'
        ) from None

    started = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    nonce = secrets.token_hex(4)
    backup_id = generate_backup_id(endpoint.database, now_utc=started, nonce=nonce)

    staging_dir = resolved_dest / f".staging.{backup_id}.{nonce}"
    staged_archive = staging_dir / f"{backup_id}.dump.tmp"
    final_archive = resolved_dest / f"{backup_id}.dump"
    final_manifest = resolved_dest / f"{backup_id}.manifest.json"

    if final_archive.exists() or final_manifest.exists() or staging_dir.exists():
        raise BackupExecutionError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    dump_cmd = build_pg_dump_command(
        pg_dump_bin=pg_dump_bin,
        logical_host=endpoint.host,
        attested_hostaddr=attested_hostaddr,
        port=endpoint.port,
        role=endpoint.role,
        database=endpoint.database,
        output_path=staged_archive,
        attested_endpoint_map=attested_endpoint_map,
    )

    staging_dir.mkdir(mode=0o700, exist_ok=False)
    try:
        with ephemeral_pgpass_env(source_url or "", operation_scope=OperationScope.BACKUP) as pg_env:
            dump_proc = runner(dump_cmd, env=pg_env)
        if dump_proc.returncode != 0:
            err_detail = redact_database_url((dump_proc.stderr or dump_proc.stdout or "").strip())
            raise BackupExecutionError(
                'Database safety validation failed; diagnostic values withheld.'
            )

        if not staged_archive.is_file():
            raise BackupExecutionError(
                'Database safety validation failed; diagnostic values withheld.'
            )
        size_bytes = staged_archive.stat().st_size
        if size_bytes <= 0:
            raise BackupExecutionError(
                'Database safety validation failed; diagnostic values withheld.'
            )

        sha256_hex = compute_file_sha256(staged_archive)

        list_proc = runner(
            [str(pg_restore_bin), "--list", str(staged_archive)],
            env=verifier_env,
            timeout=DEFAULT_SUBPROCESS_TIMEOUT_SECONDS,
        )
        if list_proc.returncode != 0:
            err_detail = redact_database_url((list_proc.stderr or list_proc.stdout or "").strip())
            raise BackupExecutionError(
                'Database safety validation failed; diagnostic values withheld.'
            )

        obj_count, matched_objs, missing_objs = parse_pg_restore_list(list_proc.stdout or "")
        if obj_count <= 0:
            raise BackupExecutionError("Post-dump `pg_restore --list` returned 0 objects.")
        if require_all_core_objects and missing_objs:
            raise BackupExecutionError(
                'Database safety validation failed; diagnostic values withheld.'
            )

        manifest = BackupManifest(
            backup_id=backup_id,
            timestamp_utc=started.strftime("%Y-%m-%dT%H:%M:%SZ"),
            source_environment_class=endpoint.environment_class.value,
            database_name=endpoint.database,
            postgresql_version=endpoint.server_version,
            alembic_revision=alembic_revision,
            backup_format="custom",
            backup_filename=final_archive.name,
            backup_size_bytes=size_bytes,
            sha256_checksum=sha256_hex,
            backup_command_version=pg_dump_version,
            validation_status="VERIFIED",
            restore_compatibility={
                "pg_major": expected_pg_major,
                "format": "custom",
                "no_owner": True,
                "no_privileges": True,
                "requires_role_grants": True,
                "alembic_revision": alembic_revision,
            },
            retention_classification=retention_classification,
            archive_object_count=obj_count,
            verified_required_objects=matched_objs,
        )

        # Stage manifest inside staging_dir first, then atomically publish both or roll back.
        publish_backup_atomically(
            staging_dir=staging_dir,
            staged_archive=staged_archive,
            manifest=manifest,
            final_archive=final_archive,
            final_manifest=final_manifest,
            manifest_writer=manifest_writer,
        )
    except Exception:
        # Clean up ONLY the run-scoped staging directory created by this failed attempt.
        # NEVER delete pre-existing valid backups in dest_dir.
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise

    finished = datetime.now(timezone.utc)
    duration = max(0.0, round((finished - started).total_seconds(), 3))
    return BackupExecutionResult(
        backup_id=backup_id,
        archive_path=str(final_archive),
        manifest_path=str(final_manifest),
        size_bytes=size_bytes,
        sha256_checksum=sha256_hex,
        duration_seconds=duration,
        acl_inspection=acl_info,
        manifest=manifest,
    )


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fail-closed PostgreSQL custom-format backup tool for MIP (M6.3C)."
    )
    parser.add_argument(
        "--source-url-env",
        required=True,
        help="Name of an explicit environment variable containing the source PostgreSQL URL.",
    )
    parser.add_argument(
        "--env-class",
        required=True,
        choices=[e.value for e in DatabaseEnvironmentClass],
        help="Explicit environment classification of the source database.",
    )
    parser.add_argument("--expected-db", required=True, help="Expected PostgreSQL database name.")
    parser.add_argument("--expected-host", required=True, help="Expected PostgreSQL host.")
    parser.add_argument("--expected-port", required=True, type=int, help="Expected PostgreSQL port.")
    parser.add_argument("--dest-dir", required=True, type=Path, help="Backup output directory (outside repo).")
    parser.add_argument(
        "--retention-class",
        default="drill",
        choices=sorted(VALID_RETENTION_CLASSES),
        help="Retention tier metadata tag.",
    )
    parser.add_argument("--expected-pg-major", type=int, default=16, help="Required PostgreSQL major version.")
    parser.add_argument(
        "--allow-runtime-backup",
        action="store_true",
        help="Explicit opt-in required when backing up the runtime database 'mip_platform'.",
    )
    parser.add_argument(
        "--create-dest-if-missing",
        action="store_true",
        help="Create destination directory if it does not yet exist.",
    )
    parser.add_argument("--pg-bin-dir", type=Path, default=None, help="Explicit PostgreSQL bin directory.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    # Explicit env-var name only — NEVER silently falls back to DATABASE_URL or MIP_TEST_*.
    if args.source_url_env in {"DATABASE_URL", "MIP_TEST_DATABASE_URL"}:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": (
                        f"SAFETY GUARD BLOCKED: Refusing generic env var '{args.source_url_env}'. "
                        "Use a dedicated backup source variable (e.g. MIP_BACKUP_SOURCE_URL)."
                    ),
                },
                indent=2,
            ),
            file=sys.stderr,
        )
        return 2

    source_url = os.environ.get(args.source_url_env)
    try:
        result = run_postgres_backup(
            source_url=source_url,
            environment_class=DatabaseEnvironmentClass(args.env_class),
            expected_database=args.expected_db,
            expected_host=args.expected_host,
            expected_port=args.expected_port,
            dest_dir=args.dest_dir,
            retention_classification=args.retention_class,
            expected_pg_major=args.expected_pg_major,
            allow_runtime_backup=args.allow_runtime_backup,
            create_dest_if_missing=args.create_dest_if_missing,
            pg_bin_dir=args.pg_bin_dir,
        )
    except (BackupSafetyError, BackupExecutionError, PreconnectSafetyError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2), file=sys.stderr)
        return 1

    print(json.dumps({"ok": True, "result": result.to_public_dict()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
