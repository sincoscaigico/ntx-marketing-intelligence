"""Dry-Run-Only PostgreSQL Backup Retention Analyzer (M6.3C Stage A).

STRICT STAGE A SAFETY RULE:
This module NEVER deletes files. Calling `analyze_backup_retention(..., dry_run=False)`
fails closed with `BackupSafetyError`. It only inspects a backup directory, validates
manifests and SHA-256 checksums, identifies expired candidates, incomplete/orphan artifacts,
and checksum mismatches, and emits a deterministic dry-run deletion plan for operator review.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from scripts.backup.backup_manifest import (  # noqa: E402
    BackupManifestError,
    compute_file_sha256,
    load_and_validate_manifest,
)
from scripts.backup.backup_safety import (  # noqa: E402
    BackupSafetyError,
    assert_path_has_no_symlinks,
)

# Proposed default retention periods in days (policy proposal — requires approval before automated pruning).
DEFAULT_RETENTION_POLICY_DAYS: dict[str, int] = {
    "daily": 14,
    "weekly": 60,
    "monthly": 180,
    "pre_migration": 90,
    "drill": 7,
}


@dataclass(frozen=True)
class RetentionItem:
    """Single backup pair or orphan artifact classified during dry-run retention analysis."""

    backup_id: str
    classification: str
    retention_class: str | None
    age_days: float | None
    policy_days: int | None
    files: list[str]
    reason: str


@dataclass(frozen=True)
class RetentionDryRunReport:
    """Dry-run retention evaluation report (guaranteed deleted_count == 0 in Stage A)."""

    backup_dir: str
    evaluated_at_utc: str
    dry_run: bool
    deleted_count: int
    policy_days_by_class: dict[str, int]
    valid_retained: list[RetentionItem] = field(default_factory=list)
    expired_candidates: list[RetentionItem] = field(default_factory=list)
    incomplete_artifacts: list[RetentionItem] = field(default_factory=list)
    checksum_mismatches: list[RetentionItem] = field(default_factory=list)
    proposed_deletion_plan: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def analyze_backup_retention(
    backup_dir: Path,
    *,
    policy_days_by_class: dict[str, int] | None = None,
    now_utc: datetime | None = None,
    dry_run: bool = True,
) -> RetentionDryRunReport:
    """Inspect a backup directory and produce a dry-run retention plan without deleting any files."""
    if not dry_run:
        raise BackupSafetyError(
            "SAFETY GUARD BLOCKED (M6.3C Stage A): Live deletion is disabled. "
            "Retention analysis supports dry-run mode only until retention policy and "
            "live pruning approval are explicitly granted."
        )

    assert_path_has_no_symlinks(backup_dir)
    if not backup_dir.is_dir():
        raise BackupSafetyError(f"Backup directory does not exist or is not a directory: '{backup_dir}'.")

    policy = dict(DEFAULT_RETENTION_POLICY_DAYS)
    if policy_days_by_class:
        policy.update(policy_days_by_class)

    eval_now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)

    valid_retained: list[RetentionItem] = []
    expired_candidates: list[RetentionItem] = []
    incomplete_artifacts: list[RetentionItem] = []
    checksum_mismatches: list[RetentionItem] = []
    proposed_deletion_plan: list[str] = []

    manifests_by_stem: dict[str, Path] = {}
    dumps_by_stem: dict[str, Path] = {}

    for entry in sorted(backup_dir.iterdir(), key=lambda p: p.name):
        if not entry.is_file():
            continue
        name = entry.name
        if ".tmp" in name:
            incomplete_artifacts.append(
                RetentionItem(
                    backup_id=name,
                    classification="incomplete_temp",
                    retention_class=None,
                    age_days=None,
                    policy_days=None,
                    files=[name],
                    reason="Temporary partial artifact (.tmp) detected; requires operator review.",
                )
            )
            continue
        if name.endswith(".manifest.json"):
            stem = name[: -len(".manifest.json")]
            manifests_by_stem[stem] = entry
        elif name.endswith(".dump"):
            stem = name[: -len(".dump")]
            dumps_by_stem[stem] = entry

    all_stems = sorted(set(manifests_by_stem.keys()) | set(dumps_by_stem.keys()))
    for stem in all_stems:
        manifest_path = manifests_by_stem.get(stem)
        dump_path = dumps_by_stem.get(stem)

        if manifest_path is None and dump_path is not None:
            incomplete_artifacts.append(
                RetentionItem(
                    backup_id=stem,
                    classification="orphan_dump",
                    retention_class=None,
                    age_days=None,
                    policy_days=None,
                    files=[dump_path.name],
                    reason="Dump file has no paired .manifest.json file.",
                )
            )
            continue

        if dump_path is None and manifest_path is not None:
            incomplete_artifacts.append(
                RetentionItem(
                    backup_id=stem,
                    classification="orphan_manifest",
                    retention_class=None,
                    age_days=None,
                    policy_days=None,
                    files=[manifest_path.name],
                    reason="Manifest file has no paired .dump archive.",
                )
            )
            continue

        assert manifest_path is not None and dump_path is not None
        try:
            manifest = load_and_validate_manifest(manifest_path)
        except BackupManifestError as exc:
            incomplete_artifacts.append(
                RetentionItem(
                    backup_id=stem,
                    classification="invalid_manifest",
                    retention_class=None,
                    age_days=None,
                    policy_days=None,
                    files=[dump_path.name, manifest_path.name],
                    reason=f"Manifest validation failed: {exc}",
                )
            )
            continue

        actual_size = dump_path.stat().st_size
        actual_sha = compute_file_sha256(dump_path)
        if actual_size != manifest.backup_size_bytes or actual_sha != manifest.sha256_checksum:
            checksum_mismatches.append(
                RetentionItem(
                    backup_id=manifest.backup_id,
                    classification="checksum_mismatch",
                    retention_class=manifest.retention_classification,
                    age_days=None,
                    policy_days=policy.get(manifest.retention_classification),
                    files=[dump_path.name, manifest_path.name],
                    reason=(
                        f"Integrity mismatch: size={actual_size} (manifest {manifest.backup_size_bytes}), "
                        f"sha256={actual_sha[:12]}... (manifest {manifest.sha256_checksum[:12]}...)."
                    ),
                )
            )
            continue

        created_ts = datetime.fromisoformat(manifest.timestamp_utc.replace("Z", "+00:00")).astimezone(timezone.utc)
        age = eval_now - created_ts
        age_days = round(age.total_seconds() / 86400.0, 2)
        max_days = policy.get(manifest.retention_classification, 14)

        if age > timedelta(days=max_days):
            item = RetentionItem(
                backup_id=manifest.backup_id,
                classification="expired_candidate",
                retention_class=manifest.retention_classification,
                age_days=age_days,
                policy_days=max_days,
                files=[dump_path.name, manifest_path.name],
                reason=(
                    f"DRY-RUN CANDIDATE: Age {age_days}d exceeds {max_days}d policy for "
                    f"'{manifest.retention_classification}'."
                ),
            )
            expired_candidates.append(item)
            proposed_deletion_plan.extend(item.files)
        else:
            valid_retained.append(
                RetentionItem(
                    backup_id=manifest.backup_id,
                    classification="valid_retained",
                    retention_class=manifest.retention_classification,
                    age_days=age_days,
                    policy_days=max_days,
                    files=[dump_path.name, manifest_path.name],
                    reason=(
                        f"Retained: Age {age_days}d within {max_days}d policy for "
                        f"'{manifest.retention_classification}'."
                    ),
                )
            )

    return RetentionDryRunReport(
        backup_dir=str(backup_dir),
        evaluated_at_utc=eval_now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        dry_run=True,
        deleted_count=0,
        policy_days_by_class=policy,
        valid_retained=valid_retained,
        expired_candidates=expired_candidates,
        incomplete_artifacts=incomplete_artifacts,
        checksum_mismatches=checksum_mismatches,
        proposed_deletion_plan=proposed_deletion_plan,
    )


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Dry-run-only PostgreSQL backup retention analyzer for MIP (M6.3C)."
    )
    parser.add_argument("--backup-dir", required=True, type=Path, help="Backup directory to inspect.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    try:
        report = analyze_backup_retention(args.backup_dir, dry_run=True)
    except BackupSafetyError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2), file=sys.stderr)
        return 1
    print(json.dumps({"ok": True, "report": report.to_dict()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
