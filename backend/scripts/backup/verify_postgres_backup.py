"""PostgreSQL Custom-Format Backup Integrity Verifier (M6.3C).

Performs strictly read-only verification of a backup pair (`<id>.dump` + `<id>.manifest.json`):
1. Rejects symlink/reparse-point paths.
2. Loads & validates the manifest schema (including zero-secret check).
3. Verifies archive filename match, existence, non-zero size, and exact byte-size match.
4. Recomputes SHA-256 checksum and enforces exact match with the manifest.
5. Executes `pg_restore --list <archive>` to verify archive readability, non-empty TOC,
   and presence of all required MIP schema tables and audit immutability trigger.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from typing import Any, Callable, Mapping

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.db_operation_plan import (  # noqa: E402
    CHILD_OS_KEYS,
    POSIX_CHILD_OS_KEYS,
    worker_child_environment,
)
from app.core.db_preconnect import PreconnectSafetyError  # noqa: E402
from app.core.db_safety import redact_database_url  # noqa: E402
from scripts.backup.backup_manifest import (  # noqa: E402
    BackupManifest,
    BackupManifestError,
    compute_file_sha256,
    load_and_validate_manifest,
)
from scripts.backup.backup_safety import (  # noqa: E402
    BackupSafetyError,
    assert_path_has_no_symlinks,
    resolve_pg_binary,
)

DEFAULT_SUBPROCESS_TIMEOUT_SECONDS: float = 30.0

# Core MIP schema objects expected in every verified full database backup.
REQUIRED_ARCHIVE_TOKENS: tuple[str, ...] = (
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
    "trg_audit_logs_immutable",
)

CommandRunner = Callable[..., subprocess.CompletedProcess[str]]


class BackupVerificationError(RuntimeError):
    """Raised when a backup archive or its manifest fails integrity verification."""


@dataclass(frozen=True)
class BackupVerificationResult:
    """Structured result of read-only backup archive & manifest verification."""

    verified: bool
    backup_id: str
    archive_path: str
    manifest_path: str
    size_bytes: int
    sha256_checksum: str
    archive_object_count: int
    verified_required_objects: list[str]
    missing_required_objects: list[str]
    pg_restore_version: str
    alembic_revision: str
    database_name: str
    manifest: BackupManifest

    def to_public_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["manifest"] = self.manifest.to_dict()
        return payload


def parse_pg_restore_list(toc_stdout: str) -> tuple[int, list[str], list[str]]:
    """Parse `pg_restore --list` output and return (object_count, matched_tokens, missing_tokens)."""
    entries: list[str] = []
    for raw_line in toc_stdout.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(";"):
            continue
        entries.append(line)

    lower_toc = "\n".join(entries).lower()
    matched: list[str] = []
    missing: list[str] = []
    for token in REQUIRED_ARCHIVE_TOKENS:
        if token.lower() in lower_toc:
            matched.append(token)
        else:
            missing.append(token)
    return len(entries), matched, missing


def _validate_timeout(timeout: float) -> float:
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise BackupVerificationError("Subprocess timeout must be a positive finite number.")
    return float(timeout)


def build_verifier_environment(
    base_env: Mapping[str, str] | None = None,
    *,
    worker_os: str | None = None,
) -> dict[str, str]:
    """Construct a narrow allowlisted subprocess env (strips all secrets, PG*, PATH, HOME)."""
    resolved_os = worker_os or ("windows" if os.name == "nt" else "posix")
    source = os.environ if base_env is None else base_env
    if resolved_os == "windows":
        canonical = {k.upper(): k for k in CHILD_OS_KEYS}
        filtered: dict[str, str] = {}
        for k, v in source.items():
            target_key = canonical.get(k.upper())
            if target_key is not None and isinstance(v, str) and bool(v):
                filtered[target_key] = v
    elif resolved_os == "posix":
        filtered = {
            k: v
            for k, v in source.items()
            if k in POSIX_CHILD_OS_KEYS and isinstance(v, str) and bool(v)
        }
    else:
        raise BackupVerificationError("Unsupported worker_os for verifier subprocess environment.")

    try:
        return worker_child_environment(filtered, passfile=None, worker_os=resolved_os)
    except PreconnectSafetyError as exc:
        raise BackupVerificationError(f"Verifier environment validation failed: {exc}") from None


def _default_runner(
    cmd: list[str],
    *,
    env: dict[str, str] | None = None,
    timeout: float = DEFAULT_SUBPROCESS_TIMEOUT_SECONDS,
) -> subprocess.CompletedProcess[str]:
    safe_timeout = _validate_timeout(timeout)
    safe_env = build_verifier_environment(env)
    try:
        return subprocess.run(
            cmd,
            env=safe_env,
            timeout=safe_timeout,
            capture_output=True,
            text=True,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise BackupVerificationError(
            "Backup verification subprocess timed out before completing."
        ) from None


def verify_backup_artifact(
    archive_path: Path,
    manifest_path: Path,
    *,
    pg_bin_dir: Path | None = None,
    binary_path: Path | None = None,
    expected_pg_restore_sha256: str | None = None,
    command_runner: CommandRunner | None = None,
    require_all_core_objects: bool = True,
    timeout_seconds: float = DEFAULT_SUBPROCESS_TIMEOUT_SECONDS,
    base_env: Mapping[str, str] | None = None,
    worker_os: str | None = None,
) -> BackupVerificationResult:
    """Strictly verify a custom-format PostgreSQL backup and its paired JSON manifest."""
    runner = command_runner or _default_runner
    safe_timeout = _validate_timeout(timeout_seconds)
    sanitized_env = build_verifier_environment(base_env, worker_os=worker_os)

    try:
        assert_path_has_no_symlinks(archive_path)
        assert_path_has_no_symlinks(manifest_path)
    except BackupSafetyError as exc:
        raise BackupVerificationError(str(exc)) from exc

    try:
        manifest = load_and_validate_manifest(manifest_path)
    except BackupManifestError as exc:
        raise BackupVerificationError(f"Manifest validation failed: {exc}") from exc

    if manifest.validation_status != "VERIFIED":
        raise BackupVerificationError(
            f"Manifest '{manifest_path.name}' has non-verified status '{manifest.validation_status}'."
        )

    if not archive_path.is_file():
        raise BackupVerificationError(f"Backup archive not found: {archive_path}")

    if manifest.backup_filename != archive_path.name:
        raise BackupVerificationError(
            f"Archive filename mismatch: manifest expects '{manifest.backup_filename}', "
            f"got '{archive_path.name}'."
        )

    actual_size = archive_path.stat().st_size
    if actual_size <= 0:
        raise BackupVerificationError(f"Backup archive '{archive_path.name}' is empty (0 bytes).")
    if actual_size != manifest.backup_size_bytes:
        raise BackupVerificationError(
            f"Backup archive size mismatch for '{archive_path.name}': "
            f"expected {manifest.backup_size_bytes} bytes, found {actual_size} bytes."
        )

    actual_sha256 = compute_file_sha256(archive_path)
    if actual_sha256 != manifest.sha256_checksum:
        raise BackupVerificationError(
            f"SHA-256 checksum mismatch for '{archive_path.name}': "
            f"expected {manifest.sha256_checksum}, computed {actual_sha256}."
        )

    pg_restore_bin = resolve_pg_binary(
        "pg_restore",
        pg_bin_dir=pg_bin_dir,
        binary_path=binary_path,
        expected_sha256=expected_pg_restore_sha256,
    )

    try:
        ver_proc = runner([str(pg_restore_bin), "--version"], env=sanitized_env, timeout=safe_timeout)
        pg_restore_ver = (ver_proc.stdout or "").strip() if ver_proc.returncode == 0 else "unknown"

        list_proc = runner(
            [str(pg_restore_bin), "--list", str(archive_path)],
            env=sanitized_env,
            timeout=safe_timeout,
        )
    except subprocess.TimeoutExpired:
        raise BackupVerificationError(
            "Backup verification subprocess timed out before completing."
        ) from None
    if list_proc.returncode != 0:
        err_msg = redact_database_url((list_proc.stderr or list_proc.stdout or "").strip())
        raise BackupVerificationError(
            f"`pg_restore --list` failed with exit code {list_proc.returncode}: {err_msg}"
        )

    object_count, matched, missing = parse_pg_restore_list(list_proc.stdout or "")
    if object_count <= 0:
        raise BackupVerificationError(
            f"`pg_restore --list` returned 0 restorable objects for '{archive_path.name}'."
        )
    if require_all_core_objects and missing:
        raise BackupVerificationError(
            f"Backup archive '{archive_path.name}' is missing required MIP schema objects: {missing}"
        )

    return BackupVerificationResult(
        verified=True,
        backup_id=manifest.backup_id,
        archive_path=str(archive_path),
        manifest_path=str(manifest_path),
        size_bytes=actual_size,
        sha256_checksum=actual_sha256,
        archive_object_count=object_count,
        verified_required_objects=matched,
        missing_required_objects=missing,
        pg_restore_version=pg_restore_ver,
        alembic_revision=manifest.alembic_revision,
        database_name=manifest.database_name,
        manifest=manifest,
    )


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only verifier for MIP PostgreSQL custom-format backup artifacts."
    )
    parser.add_argument("--archive", required=True, type=Path, help="Path to the .dump backup file.")
    parser.add_argument("--manifest", required=True, type=Path, help="Path to the .manifest.json file.")
    parser.add_argument("--pg-bin-dir", type=Path, default=None, help="Explicit PostgreSQL bin directory.")
    parser.add_argument(
        "--allow-partial-schema",
        action="store_true",
        help="Skip requiring all core MIP tables/triggers in pg_restore --list output.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    try:
        result = verify_backup_artifact(
            args.archive,
            args.manifest,
            pg_bin_dir=args.pg_bin_dir,
            require_all_core_objects=not args.allow_partial_schema,
        )
    except (BackupVerificationError, BackupSafetyError, BackupManifestError) as exc:
        print(json.dumps({"verified": False, "error": str(exc)}, indent=2), file=sys.stderr)
        return 1

    print(json.dumps(result.to_public_dict(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
