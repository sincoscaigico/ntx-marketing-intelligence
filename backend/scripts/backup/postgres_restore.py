"""Fail-Closed PostgreSQL Backup Restore Script (`pg_restore`) (M6.3C).

Design guarantees:
1. Refuses ANY restore into protected, runtime, shared, or incident databases.
2. Requires BOTH `environment_class=DISPOSABLE_MIGRATION_TEST` AND explicit
   `confirm_disposable_restore=True` AND a disposable database prefix (`mip_sandbox_` or `mip_restore_`).
3. Verifies manifest schema, zero-secret invariant, file size, SHA-256 checksum, and
   `pg_restore --list` BEFORE invoking `pg_restore`.
4. Verifies live PostgreSQL `ConnectionIdentity` (database, host, port, PG major, not in recovery).
5. Uses `--no-owner --no-privileges --exit-on-error` (NEVER `--clean`, NEVER `--create`,
   NEVER drops databases, NEVER auto-retries on failure).
6. Passes credentials exclusively via ephemeral owner-restricted `.pgpass` shredded on exit.
7. Re-applies least-privilege `mip_app_user` grants (including immutable `audit_logs` revoke)
   and runs post-restore schema/sequence/trigger validation hooks.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import ipaddress
import json
import os
from pathlib import Path
import re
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
from scripts.backup.backup_safety import (  # noqa: E402
    BackupSafetyError,
    _hosts_match,
    distinct_source_vs_target,
    empty_target_required,
    ephemeral_pgpass_env,
    resolve_pg_binary,
    validate_restore_target,
)
from scripts.backup.verify_postgres_backup import (  # noqa: E402
    BackupVerificationError,
    CommandRunner,
    verify_backup_artifact,
)

_SAFE_ROLE_RE = re.compile(r"^[a-z][a-z0-9_]{1,62}$")
RESTORE_INCOMPLETE_STATUS = "RESTORE_INCOMPLETE"
REQUIRED_SNAPSHOT_PARITY_SECTIONS: tuple[str, ...] = (
    "alembic_revision",
    "core_tables",
    "row_counts",
    "constraints",
    "indexes",
    "triggers",
    "sequences",
    "grants",
)

CORE_VALIDATION_TABLES: tuple[str, ...] = (
    "alembic_version",
    "roles",
    "users",
    "crm_accounts",
    "leads",
    "consultation_requests",
    "contact_inquiries",
    "dataset_imports",
    "campaigns",
    "campaign_weekly_metrics",
    "model_runs",
    "audit_logs",
)


class BackupRestoreError(RuntimeError):
    """Raised when restore execution, grant re-application, or post-restore validation fails."""

    def __init__(self, message: str, *, status: str = "RESTORE_FAILED") -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class RestoreExecutionResult:
    """Credential-free recovery evidence returned after a verified disposable restore."""

    restored: bool
    backup_id: str
    archive_filename: str
    target_database: str
    target_host: str
    target_port: int
    postgresql_version: str
    expected_alembic_revision: str
    restore_started_utc: str
    restore_completed_utc: str
    duration_seconds: float
    grants_reapplied: bool
    post_restore_validation: dict[str, Any]

    def to_public_dict(self) -> dict[str, Any]:
        return asdict(self)


def _default_runner(cmd: list[str], *, env: dict[str, str] | None = None, timeout: float | None = None) -> subprocess.CompletedProcess[str]:
    require_operational_attestation(OperationScope.RESTORE)
    raise BackupSafetyError("Legacy raw-command runner disabled; reviewed operation plan required.")


def _normalize_string_collection(value: Any, *, section: str) -> frozenset[str]:
    if not isinstance(value, (list, tuple, set, frozenset)):
        raise BackupRestoreError(
            f"{RESTORE_INCOMPLETE_STATUS}: snapshot parity section '{section}' must be a collection.",
            status=RESTORE_INCOMPLETE_STATUS,
        )
    normalized: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise BackupRestoreError(
                f"{RESTORE_INCOMPLETE_STATUS}: snapshot parity section '{section}' contains invalid entries.",
                status=RESTORE_INCOMPLETE_STATUS,
            )
        normalized.append(item.strip())
    return frozenset(normalized)


def _normalize_int_mapping(value: Any, *, section: str) -> dict[str, int]:
    if not isinstance(value, Mapping) or not value:
        raise BackupRestoreError(
            f"{RESTORE_INCOMPLETE_STATUS}: snapshot parity section '{section}' must be a non-empty mapping.",
            status=RESTORE_INCOMPLETE_STATUS,
        )
    result: dict[str, int] = {}
    for key, count in value.items():
        if not isinstance(key, str) or not key.strip() or isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise BackupRestoreError(
                f"{RESTORE_INCOMPLETE_STATUS}: snapshot parity section '{section}' contains invalid counts.",
                status=RESTORE_INCOMPLETE_STATUS,
            )
        result[key.strip()] = count
    return result


def validate_snapshot_parity(
    source_snapshot: Mapping[str, Any],
    target_snapshot: Mapping[str, Any],
) -> dict[str, Any]:
    """Fail-closed same-snapshot parity check across schema, rows, triggers, sequences, and grants."""
    if not isinstance(source_snapshot, Mapping) or not isinstance(target_snapshot, Mapping):
        raise BackupRestoreError(
            f"{RESTORE_INCOMPLETE_STATUS}: source and target snapshot manifests are required.",
            status=RESTORE_INCOMPLETE_STATUS,
        )

    for section in REQUIRED_SNAPSHOT_PARITY_SECTIONS:
        if section not in source_snapshot or section not in target_snapshot:
            raise BackupRestoreError(
                f"{RESTORE_INCOMPLETE_STATUS}: missing required parity section '{section}'.",
                status=RESTORE_INCOMPLETE_STATUS,
            )

    src_rev = str(source_snapshot["alembic_revision"]).strip()
    tgt_rev = str(target_snapshot["alembic_revision"]).strip()
    if not src_rev or src_rev != tgt_rev:
        raise BackupRestoreError(
            f"{RESTORE_INCOMPLETE_STATUS}: alembic_revision parity mismatch.",
            status=RESTORE_INCOMPLETE_STATUS,
        )

    src_tables = _normalize_string_collection(source_snapshot["core_tables"], section="core_tables")
    tgt_tables = _normalize_string_collection(target_snapshot["core_tables"], section="core_tables")
    required_core = frozenset(CORE_VALIDATION_TABLES)
    if not required_core.issubset(src_tables) or src_tables != tgt_tables:
        raise BackupRestoreError(
            f"{RESTORE_INCOMPLETE_STATUS}: core_tables parity mismatch.",
            status=RESTORE_INCOMPLETE_STATUS,
        )

    src_rows = _normalize_int_mapping(source_snapshot["row_counts"], section="row_counts")
    tgt_rows = _normalize_int_mapping(target_snapshot["row_counts"], section="row_counts")
    if set(src_rows) != set(tgt_rows) or not required_core.issubset(set(tgt_rows)):
        raise BackupRestoreError(
            f"{RESTORE_INCOMPLETE_STATUS}: row_counts table coverage mismatch.",
            status=RESTORE_INCOMPLETE_STATUS,
        )
    drifted_tables = sorted(tbl for tbl in src_rows if src_rows[tbl] != tgt_rows[tbl])
    if drifted_tables:
        raise BackupRestoreError(
            f"{RESTORE_INCOMPLETE_STATUS}: per-table row count drift detected.",
            status=RESTORE_INCOMPLETE_STATUS,
        )

    src_constraints = _normalize_string_collection(source_snapshot["constraints"], section="constraints")
    tgt_constraints = _normalize_string_collection(target_snapshot["constraints"], section="constraints")
    if src_constraints != tgt_constraints:
        raise BackupRestoreError(
            f"{RESTORE_INCOMPLETE_STATUS}: constraints parity mismatch.",
            status=RESTORE_INCOMPLETE_STATUS,
        )

    src_indexes = _normalize_string_collection(source_snapshot["indexes"], section="indexes")
    tgt_indexes = _normalize_string_collection(target_snapshot["indexes"], section="indexes")
    if src_indexes != tgt_indexes:
        raise BackupRestoreError(
            f"{RESTORE_INCOMPLETE_STATUS}: indexes parity mismatch.",
            status=RESTORE_INCOMPLETE_STATUS,
        )

    src_triggers = _normalize_string_collection(source_snapshot["triggers"], section="triggers")
    tgt_triggers = _normalize_string_collection(target_snapshot["triggers"], section="triggers")
    if "trg_audit_logs_immutable" not in tgt_triggers or src_triggers != tgt_triggers:
        raise BackupRestoreError(
            f"{RESTORE_INCOMPLETE_STATUS}: triggers parity mismatch.",
            status=RESTORE_INCOMPLETE_STATUS,
        )

    src_sequences = _normalize_int_mapping(source_snapshot["sequences"], section="sequences")
    tgt_sequences = _normalize_int_mapping(target_snapshot["sequences"], section="sequences")
    if src_sequences != tgt_sequences:
        raise BackupRestoreError(
            f"{RESTORE_INCOMPLETE_STATUS}: sequences parity mismatch.",
            status=RESTORE_INCOMPLETE_STATUS,
        )

    src_grants = _normalize_string_collection(source_snapshot["grants"], section="grants")
    tgt_grants = _normalize_string_collection(target_snapshot["grants"], section="grants")
    if src_grants != tgt_grants:
        raise BackupRestoreError(
            f"{RESTORE_INCOMPLETE_STATUS}: grants parity mismatch.",
            status=RESTORE_INCOMPLETE_STATUS,
        )

    return {
        "parity_verified": True,
        "alembic_revision": tgt_rev,
        "tables_verified": len(tgt_rows),
        "constraints_verified": len(tgt_constraints),
        "indexes_verified": len(tgt_indexes),
        "triggers_verified": len(tgt_triggers),
        "sequences_verified": len(tgt_sequences),
        "grants_verified": len(tgt_grants),
    }


def build_pg_restore_command(
    *,
    pg_restore_bin: Path,
    logical_host: str,
    attested_hostaddr: str,
    port: int,
    role: str,
    database: str,
    archive_path: Path,
    attested_endpoint_map: Mapping[str, str | Sequence[str]],
) -> list[str]:
    """Bind `pg_restore` to explicit attested IP without `--clean` or `--create`."""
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
        str(pg_restore_bin),
        "--no-owner",
        "--no-privileges",
        "--exit-on-error",
        "--no-password",
        "--dbname",
        conninfo,
        str(archive_path),
    ]


def _default_target_emptiness_probe(target_url: str) -> tuple[int, int, int]:
    """Read-only check of public tables, sequences, and views under RESTORE scope."""
    eng = create_guarded_engine(target_url, scope=OperationScope.RESTORE)
    try:
        with eng.connect() as conn:
            tables = int(conn.execute(text("SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")).scalar() or 0)
            sequences = int(conn.execute(text("SELECT count(*) FROM pg_sequences WHERE schemaname = 'public'")).scalar() or 0)
            views = int(conn.execute(text("SELECT count(*) FROM pg_views WHERE schemaname = 'public'")).scalar() or 0)
            return tables, sequences, views
    finally:
        eng.dispose()


def finalize_restore_steps(
    *,
    restore_runner: Callable[[], subprocess.CompletedProcess[str]],
    grant_step: Callable[[], dict[str, Any]] | None = None,
    post_validate_step: Callable[[], dict[str, Any]] | None = None,
    source_snapshot: Mapping[str, Any] | None = None,
    target_snapshot_probe: Callable[[], Mapping[str, Any]] | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Run post-start restore steps and mark ANY partial failure as RESTORE_INCOMPLETE."""
    try:
        restore_proc = restore_runner()
        if restore_proc.returncode != 0:
            raise BackupRestoreError(
                f"{RESTORE_INCOMPLETE_STATUS}: pg_restore exited with non-zero status.",
                status=RESTORE_INCOMPLETE_STATUS,
            )

        grants_applied = False
        grant_details: dict[str, Any] = {}
        if grant_step is not None:
            grant_details = grant_step()
            grants_applied = True

        validation_summary: dict[str, Any] = {}
        if post_validate_step is not None:
            validation_summary = dict(post_validate_step())
        if grant_details:
            validation_summary["grants"] = grant_details

        if source_snapshot is not None:
            if target_snapshot_probe is None:
                raise BackupRestoreError(
                    f"{RESTORE_INCOMPLETE_STATUS}: target snapshot probe required for parity verification.",
                    status=RESTORE_INCOMPLETE_STATUS,
                )
            target_snapshot = target_snapshot_probe()
            validation_summary["snapshot_parity"] = validate_snapshot_parity(source_snapshot, target_snapshot)

        return grants_applied, validation_summary
    except BackupRestoreError as exc:
        if exc.status != RESTORE_INCOMPLETE_STATUS:
            raise BackupRestoreError(
                f"{RESTORE_INCOMPLETE_STATUS}: {exc}",
                status=RESTORE_INCOMPLETE_STATUS,
            ) from None
        raise
    except Exception:
        raise BackupRestoreError(
            f"{RESTORE_INCOMPLETE_STATUS}: restore terminated before full verification.",
            status=RESTORE_INCOMPLETE_STATUS,
        ) from None


def build_least_privilege_grant_sql(app_role_name: str, target_database: str) -> list[str]:
    """Generate deterministic least-privilege SQL statements for the application role."""
    if not _SAFE_ROLE_RE.match(app_role_name):
        raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')
    if not _SAFE_ROLE_RE.match(target_database):
        raise BackupSafetyError('Database safety validation failed; diagnostic values withheld.')
    return [
        f'REVOKE CREATE ON SCHEMA public FROM PUBLIC',
        f'GRANT CONNECT ON DATABASE "{target_database}" TO "{app_role_name}"',
        f'GRANT USAGE ON SCHEMA public TO "{app_role_name}"',
        f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO "{app_role_name}"',
        f'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO "{app_role_name}"',
        f'REVOKE UPDATE, DELETE, TRUNCATE ON TABLE public.audit_logs FROM "{app_role_name}"',
        f'REVOKE UPDATE, DELETE, TRUNCATE ON TABLE public.alembic_version FROM "{app_role_name}"',
    ]


def _default_grant_applier(target_url: str, app_role_name: str, target_database: str) -> dict[str, Any]:
    statements = build_least_privilege_grant_sql(app_role_name, target_database)
    eng = create_guarded_engine(target_url, scope=OperationScope.RESTORE)
    try:
        with eng.begin() as conn:
            role_exists = conn.execute(
                text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": app_role_name}
            ).scalar()
            if not role_exists:
                raise BackupRestoreError(
                    'Database safety validation failed; diagnostic values withheld.'
                )
            for stmt in statements:
                conn.execute(text(stmt))
    finally:
        eng.dispose()
    return {"app_role": app_role_name, "statements_applied": len(statements)}


def _default_post_restore_validator(target_url: str, expected_alembic_revision: str) -> dict[str, Any]:
    """Verify G1/G2 post-restore invariants: alembic_version, core tables, row counts, trigger."""
    eng = create_guarded_engine(target_url, scope=OperationScope.RESTORE)
    try:
        with eng.connect() as conn:
            rev_row = conn.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).fetchone()
            actual_rev = str(rev_row[0]) if rev_row and rev_row[0] else ""
            if actual_rev != expected_alembic_revision:
                raise BackupRestoreError(
                    'Database safety validation failed; diagnostic values withheld.'
                )

            existing_tables = {
                row[0]
                for row in conn.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                ).fetchall()
            }
            missing_tables = [t for t in CORE_VALIDATION_TABLES if t not in existing_tables]
            if missing_tables:
                raise BackupRestoreError(
                    'Database safety validation failed; diagnostic values withheld.'
                )

            row_counts: dict[str, int] = {}
            for tbl in CORE_VALIDATION_TABLES:
                cnt = conn.execute(text(f'SELECT count(*) FROM public."{tbl}"')).scalar()
                row_counts[tbl] = int(cnt or 0)

            trigger_exists = conn.execute(
                text(
                    "SELECT 1 FROM pg_trigger "
                    "WHERE tgname = 'trg_audit_logs_immutable' AND NOT tgisinternal"
                )
            ).scalar()
            if not trigger_exists:
                raise BackupRestoreError(
                    "Post-restore validation failed: trigger 'trg_audit_logs_immutable' not found."
                )

            seq_count = conn.execute(
                text("SELECT count(*) FROM pg_sequences WHERE schemaname = 'public'")
            ).scalar()

        return {
            "alembic_revision": actual_rev,
            "core_tables_verified": len(CORE_VALIDATION_TABLES),
            "row_counts": row_counts,
            "audit_immutability_trigger_present": True,
            "sequence_count": int(seq_count or 0),
        }
    finally:
        eng.dispose()


def run_postgres_restore(
    *,
    archive_path: Path,
    manifest_path: Path,
    target_url: str | None,
    environment_class: DatabaseEnvironmentClass,
    expected_database: str,
    expected_host: str,
    expected_port: int,
    confirm_disposable_restore: bool,
    expected_pg_major: int = 16,
    recreate_app_role_grants: bool = True,
    app_role_name: str = "mip_app_user",
    require_all_core_objects: bool = True,
    pg_bin_dir: Path | None = None,
    source_cluster_id: str | None = None,
    target_cluster_id: str | None = None,
    source_host: str | None = None,
    source_port: int | None = None,
    attested_endpoint_map: Mapping[str, str | Sequence[str]] | None = None,
    attested_hostaddr: str | None = None,
    source_snapshot: Mapping[str, Any] | None = None,
    identity_probe: Callable[[str], ConnectionIdentity] | None = None,
    target_emptiness_probe: Callable[[str], tuple[int, int, int]] | None = None,
    target_snapshot_probe: Callable[[str], Mapping[str, Any]] | None = None,
    command_runner: CommandRunner | None = None,
    grant_applier: Callable[[str, str, str], dict[str, Any]] | None = None,
    post_restore_validator: Callable[[str, str], dict[str, Any]] | None = None,
) -> RestoreExecutionResult:
    """Restore a verified custom-format backup into an explicitly confirmed disposable database."""
    # Step 1: Fail-closed target validation FIRST so protected DBs are rejected immediately.
    endpoint = validate_restore_target(
        target_url=target_url,
        environment_class=environment_class,
        expected_database=expected_database,
        expected_host=expected_host,
        expected_port=expected_port,
        confirm_disposable_restore=confirm_disposable_restore,
        expected_pg_major=expected_pg_major,
        attested_endpoint_map=attested_endpoint_map,
        identity_probe=identity_probe,
    )

    if attested_endpoint_map is None or not attested_hostaddr:
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    # Step 2: Read-only verification of archive + manifest + SHA-256 + pg_restore --list.
    verification = verify_backup_artifact(
        archive_path,
        manifest_path,
        pg_bin_dir=pg_bin_dir,
        command_runner=command_runner,
        require_all_core_objects=require_all_core_objects,
    )

    # Step 3: Enforce provably distinct source vs target AND empty disposable target BEFORE pg_restore.
    distinct_source_vs_target(
        source_cluster_id=source_cluster_id,
        target_cluster_id=target_cluster_id,
        source_host=source_host,
        source_port=source_port,
        source_database=verification.database_name,
        target_host=endpoint.host,
        target_port=endpoint.port,
        target_database=endpoint.database,
    )
    emptiness_probe = target_emptiness_probe or _default_target_emptiness_probe
    table_count, sequence_count, view_count = emptiness_probe(target_url or "")
    empty_target_required(
        table_count=table_count,
        sequence_count=sequence_count,
        view_count=view_count,
    )

    manifest_pg_major = verification.manifest.restore_compatibility.get("pg_major")
    if manifest_pg_major is not None and int(manifest_pg_major) != expected_pg_major:
        raise BackupSafetyError(
            'Database safety validation failed; diagnostic values withheld.'
        )

    pg_restore_bin = resolve_pg_binary("pg_restore", pg_bin_dir=pg_bin_dir)
    runner = command_runner or _default_runner

    # STRICT: Never use --clean, never use --create, never drop DB, stop on first error.
    restore_cmd = build_pg_restore_command(
        pg_restore_bin=pg_restore_bin,
        logical_host=endpoint.host,
        attested_hostaddr=attested_hostaddr,
        port=endpoint.port,
        role=endpoint.role,
        database=endpoint.database,
        archive_path=archive_path,
        attested_endpoint_map=attested_endpoint_map,
    )

    started = datetime.now(timezone.utc)

    def _run_restore_proc() -> subprocess.CompletedProcess[str]:
        with ephemeral_pgpass_env(target_url or "", operation_scope=OperationScope.RESTORE) as pg_env:
            return runner(restore_cmd, env=pg_env)

    applier = grant_applier or _default_grant_applier
    validator = post_restore_validator or _default_post_restore_validator
    grants_applied, validation_summary = finalize_restore_steps(
        restore_runner=_run_restore_proc,
        grant_step=(
            (lambda: applier(target_url or "", app_role_name, endpoint.database))
            if recreate_app_role_grants
            else None
        ),
        post_validate_step=lambda: validator(target_url or "", verification.alembic_revision),
        source_snapshot=source_snapshot,
        target_snapshot_probe=(
            (lambda: target_snapshot_probe(target_url or ""))
            if target_snapshot_probe is not None
            else None
        ),
    )

    finished = datetime.now(timezone.utc)
    duration = max(0.0, round((finished - started).total_seconds(), 3))
    return RestoreExecutionResult(
        restored=True,
        backup_id=verification.backup_id,
        archive_filename=verification.manifest.backup_filename,
        target_database=endpoint.database,
        target_host=endpoint.host,
        target_port=endpoint.port,
        postgresql_version=endpoint.server_version,
        expected_alembic_revision=verification.alembic_revision,
        restore_started_utc=started.strftime("%Y-%m-%dT%H:%M:%SZ"),
        restore_completed_utc=finished.strftime("%Y-%m-%dT%H:%M:%SZ"),
        duration_seconds=duration,
        grants_reapplied=grants_applied,
        post_restore_validation=validation_summary,
    )


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fail-closed PostgreSQL disposable restore tool for MIP (M6.3C)."
    )
    parser.add_argument("--archive", required=True, type=Path, help="Path to verified .dump archive.")
    parser.add_argument("--manifest", required=True, type=Path, help="Path to verified .manifest.json.")
    parser.add_argument(
        "--target-url-env",
        required=True,
        help="Name of an explicit environment variable containing the disposable target PostgreSQL URL.",
    )
    parser.add_argument(
        "--env-class",
        required=True,
        choices=[e.value for e in DatabaseEnvironmentClass],
        help="Must be 'disposable_migration_test'.",
    )
    parser.add_argument("--expected-db", required=True, help="Expected disposable target database name.")
    parser.add_argument("--expected-host", required=True, help="Expected disposable target host.")
    parser.add_argument("--expected-port", required=True, type=int, help="Expected disposable target port.")
    parser.add_argument(
        "--confirm-disposable-restore",
        action="store_true",
        help="Mandatory explicit confirmation flag to authorize restore into disposable target.",
    )
    parser.add_argument("--expected-pg-major", type=int, default=16, help="Required PostgreSQL major version.")
    parser.add_argument("--app-role", default="mip_app_user", help="Application role for grant re-application.")
    parser.add_argument(
        "--skip-role-grants",
        action="store_true",
        help="Skip least-privilege grant re-application (for schema-only inspections).",
    )
    parser.add_argument("--pg-bin-dir", type=Path, default=None, help="Explicit PostgreSQL bin directory.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    if args.target_url_env in {"DATABASE_URL", "MIP_TEST_DATABASE_URL"}:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": (
                        f"SAFETY GUARD BLOCKED: Refusing generic env var '{args.target_url_env}'. "
                        "Use a dedicated disposable target variable (e.g. MIP_RESTORE_TARGET_URL)."
                    ),
                },
                indent=2,
            ),
            file=sys.stderr,
        )
        return 2

    target_url = os.environ.get(args.target_url_env)
    try:
        result = run_postgres_restore(
            archive_path=args.archive,
            manifest_path=args.manifest,
            target_url=target_url,
            environment_class=DatabaseEnvironmentClass(args.env_class),
            expected_database=args.expected_db,
            expected_host=args.expected_host,
            expected_port=args.expected_port,
            confirm_disposable_restore=args.confirm_disposable_restore,
            expected_pg_major=args.expected_pg_major,
            recreate_app_role_grants=not args.skip_role_grants,
            app_role_name=args.app_role,
            pg_bin_dir=args.pg_bin_dir,
        )
    except (BackupSafetyError, BackupVerificationError, BackupRestoreError, PreconnectSafetyError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2), file=sys.stderr)
        return 1

    print(json.dumps({"ok": True, "result": result.to_public_dict()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
