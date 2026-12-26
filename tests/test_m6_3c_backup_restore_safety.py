"""M6.3C Stage A — Non-Mutating Backup, Verify, Restore & Dry-Run Retention Safety Tests.

STRICT STAGE A GUARANTEE:
- ZERO live PostgreSQL connections (all identity probes & `pg_dump`/`pg_restore` calls are mocked).
- ZERO mutations to `mip_platform`, `mip_platform_test`, `mip_platform_upgrade_test`,
  or `mip_platform_migration_test`.
- All filesystem tests operate exclusively inside pytest's isolated `tmp_path`.

Covers all 16 required Part J verification scenarios:
 1. Backup config validation
 2. Database identity validation
 3. Protected database rejection
 4. Shared database rejection
 5. Missing source URL rejection (no implicit env fallback)
 6. Invalid output path rejection (repo, PGDATA, low disk space)
 7. Symlink / Windows reparse-point rejection
 8. Credential redaction & ephemeral `.pgpass` lifecycle
 9. Manifest generation
10. Manifest schema & zero-secret validation
11. SHA-256 checksum calculation
12. Checksum mismatch detection
13. Invalid archive / missing schema objects handling
14. Restore target rejection + safe mocked disposable restore
15. Dry-run retention analyzer (zero deletions + fail-closed on `dry_run=False`)
16. Exact temporary-file cleanup on failure while preserving valid backups
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.db_safety import ConnectionIdentity, DatabaseEnvironmentClass  # noqa: E402
from scripts.backup import backup_safety  # noqa: E402
from scripts.backup.backup_manifest import (  # noqa: E402
    BackupManifest,
    BackupManifestError,
    REQUIRED_MANIFEST_FIELDS,
    compute_file_sha256,
    validate_manifest_dict,
    write_manifest_atomic,
)
from scripts.backup.backup_retention import (  # noqa: E402
    analyze_backup_retention,
)
from scripts.backup.backup_safety import (  # noqa: E402
    BackupSafetyError,
    assert_path_has_no_symlinks,
    ephemeral_pgpass_env,
    validate_backup_destination_dir,
    validate_backup_source,
    validate_restore_target,
)
from scripts.backup.postgres_backup import (  # noqa: E402
    BackupExecutionError,
    main as backup_cli_main,
    run_postgres_backup,
)
from scripts.backup.postgres_restore import (  # noqa: E402
    BackupRestoreError,
    build_least_privilege_grant_sql,
    main as restore_cli_main,
    run_postgres_restore,
)
from scripts.backup.verify_postgres_backup import (  # noqa: E402
    BackupVerificationError,
    REQUIRED_ARCHIVE_TOKENS,
    verify_backup_artifact,
)

pytestmark = pytest.mark.db_safety_guard

SAMPLE_PG_RESTORE_TOC = "\n".join(
    [
        "; Archive created at 2026-11-26 04:00:00 UTC",
        ";     dbname: mip_sandbox_src_m63c01",
        "215; 1259 16385 TABLE public alembic_version mip_sandbox_owner",
        "216; 1259 16390 TABLE public roles mip_sandbox_owner",
        "217; 1259 16401 TABLE public users mip_sandbox_owner",
        "218; 1259 16415 TABLE public crm_accounts mip_sandbox_owner",
        "219; 1259 16430 TABLE public leads mip_sandbox_owner",
        "220; 1259 16445 TABLE public consultation_requests mip_sandbox_owner",
        "221; 1259 16460 TABLE public contact_inquiries mip_sandbox_owner",
        "222; 1259 16475 TABLE public dataset_imports mip_sandbox_owner",
        "223; 1259 16490 TABLE public campaigns mip_sandbox_owner",
        "224; 1259 16505 TABLE public campaign_weekly_metrics mip_sandbox_owner",
        "225; 1259 16520 TABLE public model_runs mip_sandbox_owner",
        "226; 1259 16535 TABLE public audit_logs mip_sandbox_owner",
        "3290; 2620 16600 TRIGGER public audit_logs trg_audit_logs_immutable mip_sandbox_owner",
    ]
)

SAMPLE_PASSWORD = "SuperSecret_M63C_Password!99"


def _fake_identity(
    database: str = "mip_sandbox_src_m63c01",
    *,
    user: str = "mip_sandbox_owner",
    host: str = "127.0.0.1/32",
    port: int = 5441,
    version: str = "16.16",
    in_recovery: bool = False,
) -> ConnectionIdentity:
    return ConnectionIdentity(
        database=database,
        user=user,
        server_addr=host,
        server_port=port,
        server_version=version,
        in_recovery=in_recovery,
    )


def _make_fake_pg_bin(tmp_path: Path) -> Path:
    pg_bin = tmp_path / "fake_pg_bin"
    pg_bin.mkdir(parents=True, exist_ok=True)
    suffix = ".exe" if os.name == "nt" else ""
    for tool in ("pg_dump", "pg_restore"):
        (pg_bin / f"{tool}{suffix}").write_text("stub", encoding="utf-8")
    return pg_bin


def _create_verified_pair(
    directory: Path,
    *,
    backup_id: str = "mip-bk-20261126T040000Z-mip_sandbox_src_m63c01-abcd1234",
    timestamp_utc: str = "2026-11-26T04:00:00Z",
    retention_class: str = "drill",
    payload: bytes = b"PGDMP\x01\x0e\x00synthetic-custom-archive-bytes",
) -> tuple[Path, Path, BackupManifest]:
    dump_path = directory / f"{backup_id}.dump"
    manifest_path = directory / f"{backup_id}.manifest.json"
    dump_path.write_bytes(payload)
    manifest = BackupManifest(
        backup_id=backup_id,
        timestamp_utc=timestamp_utc,
        source_environment_class=DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST.value,
        database_name="mip_sandbox_src_m63c01",
        postgresql_version="16.16",
        alembic_revision="0005_m6_1c_db_hardening",
        backup_format="custom",
        backup_filename=dump_path.name,
        backup_size_bytes=len(payload),
        sha256_checksum=compute_file_sha256(dump_path),
        backup_command_version="pg_dump (PostgreSQL) 16.16",
        validation_status="VERIFIED",
        restore_compatibility={
            "pg_major": 16,
            "format": "custom",
            "no_owner": True,
            "no_privileges": True,
            "requires_role_grants": True,
            "alembic_revision": "0005_m6_1c_db_hardening",
        },
        retention_classification=retention_class,
        archive_object_count=13,
        verified_required_objects=list(REQUIRED_ARCHIVE_TOKENS),
    )
    write_manifest_atomic(manifest, manifest_path)
    return dump_path, manifest_path, manifest


# ---------------------------------------------------------------------------
# 1. Backup config validation
# ---------------------------------------------------------------------------
def test_01_backup_config_validation_rejects_mismatches_and_invalid_retention(tmp_path: Path) -> None:
    src_url = f"postgresql+psycopg://mip_sandbox_owner:{SAMPLE_PASSWORD}@127.0.0.1:5441/mip_sandbox_src_m63c01"

    # Empty expected_database
    with pytest.raises(BackupSafetyError, match="expected_database"):
        validate_backup_source(
            source_url=src_url,
            environment_class=DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST,
            expected_database="",
            expected_host="127.0.0.1",
            expected_port=5441,
            identity_probe=lambda _: _fake_identity(),
        )

    # Port mismatch
    with pytest.raises(BackupSafetyError, match="URL port"):
        validate_backup_source(
            source_url=src_url,
            environment_class=DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST,
            expected_database="mip_sandbox_src_m63c01",
            expected_host="127.0.0.1",
            expected_port=5433,
            identity_probe=lambda _: _fake_identity(),
        )

    # Host mismatch
    with pytest.raises(BackupSafetyError, match="URL host"):
        validate_backup_source(
            source_url=src_url,
            environment_class=DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST,
            expected_database="mip_sandbox_src_m63c01",
            expected_host="10.0.0.50",
            expected_port=5441,
            identity_probe=lambda _: _fake_identity(),
        )

    # Invalid retention classification
    with pytest.raises(BackupSafetyError, match="retention_classification"):
        run_postgres_backup(
            source_url=src_url,
            environment_class=DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST,
            expected_database="mip_sandbox_src_m63c01",
            expected_host="127.0.0.1",
            expected_port=5441,
            dest_dir=tmp_path,
            retention_classification="forever_unapproved",
            identity_probe=lambda _: _fake_identity(),
        )


# ---------------------------------------------------------------------------
# 2. Database identity validation
# ---------------------------------------------------------------------------
def test_02_database_identity_validation_detects_live_server_mismatch() -> None:
    src_url = f"postgresql+psycopg://mip_sandbox_owner:{SAMPLE_PASSWORD}@127.0.0.1:5441/mip_sandbox_src_m63c01"

    # Server claims different DB name than URL/expected
    with pytest.raises(BackupSafetyError, match="Connected database"):
        validate_backup_source(
            source_url=src_url,
            environment_class=DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST,
            expected_database="mip_sandbox_src_m63c01",
            expected_host="127.0.0.1",
            expected_port=5441,
            identity_probe=lambda _: _fake_identity(database="mip_sandbox_other"),
        )

    # Server claims different port
    with pytest.raises(BackupSafetyError, match="Connected port"):
        validate_backup_source(
            source_url=src_url,
            environment_class=DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST,
            expected_database="mip_sandbox_src_m63c01",
            expected_host="127.0.0.1",
            expected_port=5441,
            identity_probe=lambda _: _fake_identity(port=5433),
        )

    # Server major version mismatch (PG 15 vs required 16)
    with pytest.raises(BackupSafetyError, match="major version"):
        validate_backup_source(
            source_url=src_url,
            environment_class=DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST,
            expected_database="mip_sandbox_src_m63c01",
            expected_host="127.0.0.1",
            expected_port=5441,
            expected_pg_major=16,
            identity_probe=lambda _: _fake_identity(version="15.8"),
        )


# ---------------------------------------------------------------------------
# 3. Protected database rejection
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "db_name,env_class,allow_rt",
    [
        ("mip_platform", DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST, False),
        ("mip_platform", DatabaseEnvironmentClass.RUNTIME, False),
        ("mip_platform_upgrade_test", DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST, True),
        ("mip_platform_migration_test", DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST, True),
    ],
)
def test_03_protected_database_rejection(
    db_name: str,
    env_class: DatabaseEnvironmentClass,
    allow_rt: bool,
) -> None:
    url = f"postgresql+psycopg://mip_app_user:{SAMPLE_PASSWORD}@127.0.0.1:5433/{db_name}"
    with pytest.raises(BackupSafetyError, match="SAFETY GUARD BLOCKED"):
        validate_backup_source(
            source_url=url,
            environment_class=env_class,
            expected_database=db_name,
            expected_host="127.0.0.1",
            expected_port=5433,
            allow_runtime_backup=allow_rt,
            identity_probe=lambda _: _fake_identity(database=db_name, port=5433),
        )


# ---------------------------------------------------------------------------
# 4. Shared database rejection
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "shared_db",
    ["mip_platform_test", "mip_platform_dev", "mip_platform_staging", "postgres", "template1"],
)
def test_04_shared_and_system_database_rejection(shared_db: str) -> None:
    url = f"postgresql+psycopg://postgres:{SAMPLE_PASSWORD}@127.0.0.1:5433/{shared_db}"
    with pytest.raises(BackupSafetyError, match="shared/protected/system"):
        validate_backup_source(
            source_url=url,
            environment_class=DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST,
            expected_database=shared_db,
            expected_host="127.0.0.1",
            expected_port=5433,
            identity_probe=lambda _: _fake_identity(database=shared_db, port=5433),
        )


# ---------------------------------------------------------------------------
# 5. Missing source URL rejection (no implicit env fallback)
# ---------------------------------------------------------------------------
def test_05_missing_source_url_rejected_with_no_implicit_env_fallback(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # Populate generic env vars to prove they are NEVER implicitly read.
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@127.0.0.1:5433/mip_platform")
    monkeypatch.setenv("MIP_TEST_DATABASE_URL", "postgresql+psycopg://u:p@127.0.0.1:5433/mip_platform_test")

    with pytest.raises(BackupSafetyError, match="no implicit env fallback"):
        validate_backup_source(
            source_url=None,
            environment_class=DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST,
            expected_database="mip_sandbox_src_m63c01",
            expected_host="127.0.0.1",
            expected_port=5441,
            identity_probe=lambda _: _fake_identity(),
        )

    # CLI must also refuse generic env var names explicitly.
    rc = backup_cli_main(
        [
            "--source-url-env",
            "DATABASE_URL",
            "--env-class",
            "disposable_migration_test",
            "--expected-db",
            "mip_sandbox_src_m63c01",
            "--expected-host",
            "127.0.0.1",
            "--expected-port",
            "5441",
            "--dest-dir",
            str(tmp_path),
        ]
    )
    assert rc == 2


# ---------------------------------------------------------------------------
# 6. Invalid output path rejection (inside repo, inside PGDATA, low disk space)
# ---------------------------------------------------------------------------
def test_06_invalid_output_path_rejection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Inside Git repository
    inside_repo = PROJECT_ROOT / "backend" / "scripts" / "backup"
    with pytest.raises(BackupSafetyError, match="inside the Git repository"):
        validate_backup_destination_dir(inside_repo)

    # Inside explicit PGDATA directory
    fake_pgdata = tmp_path / "pgdata_cluster"
    fake_pgdata_sub = fake_pgdata / "backups"
    fake_pgdata_sub.mkdir(parents=True)
    with pytest.raises(BackupSafetyError, match="inside PostgreSQL data directory"):
        validate_backup_destination_dir(fake_pgdata_sub, pg_data_dir=fake_pgdata)

    # Directory containing PG_VERSION
    live_cluster_dir = tmp_path / "looks_like_pgdata"
    live_cluster_dir.mkdir()
    (live_cluster_dir / "PG_VERSION").write_text("16\n", encoding="utf-8")
    with pytest.raises(BackupSafetyError, match="live PostgreSQL data directory"):
        validate_backup_destination_dir(live_cluster_dir)

    # Non-existent directory when create_if_missing=False
    missing_dir = tmp_path / "does_not_exist"
    with pytest.raises(BackupSafetyError, match="does not exist"):
        validate_backup_destination_dir(missing_dir, create_if_missing=False)

    # Insufficient free disk space
    valid_dir = tmp_path / "low_space_dir"
    valid_dir.mkdir()
    monkeypatch.setattr(
        shutil,
        "disk_usage",
        lambda _: SimpleNamespace(total=100_000, used=99_000, free=1_000),
    )
    with pytest.raises(BackupSafetyError, match="Insufficient free disk space"):
        validate_backup_destination_dir(valid_dir, min_free_bytes=10 * 1024 * 1024)


# ---------------------------------------------------------------------------
# 7. Symlink / Windows reparse-point rejection
# ---------------------------------------------------------------------------
def test_07_symlink_and_reparse_point_rejection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_target = tmp_path / "real_target"
    real_target.mkdir()
    nested_child = real_target / "nested"
    nested_child.mkdir()

    # Simulate a Windows NTFS junction / reparse point (FILE_ATTRIBUTE_REPARSE_POINT = 0x0400)
    # on the parent directory to verify traversal detection without requiring admin privileges.
    real_lstat = os.lstat

    def fake_lstat(p: os.PathLike[str] | str):
        st = real_lstat(p)
        if Path(p).resolve() == real_target.resolve():
            return SimpleNamespace(st_mode=st.st_mode, st_file_attributes=0x0400)
        return st

    monkeypatch.setattr(os, "lstat", fake_lstat)

    with pytest.raises(BackupSafetyError, match="symlink or reparse point"):
        assert_path_has_no_symlinks(nested_child)

    with pytest.raises(BackupSafetyError, match="symlink or reparse point"):
        validate_backup_destination_dir(nested_child)


# ---------------------------------------------------------------------------
# 8. Credential redaction & ephemeral `.pgpass` lifecycle
# ---------------------------------------------------------------------------
def test_08_credential_redaction_and_ephemeral_pgpass_shredding(tmp_path: Path) -> None:
    src_url = f"postgresql+psycopg://mip_sandbox_owner:{SAMPLE_PASSWORD}@127.0.0.1:5441/mip_sandbox_src_m63c01"
    dest_dir = tmp_path / "backups"
    dest_dir.mkdir()
    fake_bin = _make_fake_pg_bin(tmp_path)

    captured_cmds: list[list[str]] = []
    captured_pgpass_paths: list[Path] = []

    def fake_runner(cmd: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        captured_cmds.append(list(cmd))
        if "--version" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="pg_dump (PostgreSQL) 16.16\n", stderr="")
        if "--format=custom" in cmd:
            assert env is not None
            assert "PGPASSWORD" not in env
            pgpass_file = Path(env["PGPASSFILE"])
            captured_pgpass_paths.append(pgpass_file)
            assert pgpass_file.is_file()
            assert SAMPLE_PASSWORD in pgpass_file.read_text(encoding="utf-8")
            # Write simulated custom-format archive to the temp file passed to --file
            out_idx = cmd.index("--file") + 1
            Path(cmd[out_idx]).write_bytes(b"PGDMP\x01\x0e\x00mocked-backup-content")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if "--list" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=SAMPLE_PG_RESTORE_TOC, stderr="")
        raise AssertionError(f"Unexpected command: {cmd}")

    result = run_postgres_backup(
        source_url=src_url,
        environment_class=DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST,
        expected_database="mip_sandbox_src_m63c01",
        expected_host="127.0.0.1",
        expected_port=5441,
        dest_dir=dest_dir,
        pg_bin_dir=fake_bin,
        identity_probe=lambda _: _fake_identity(),
        alembic_revision_probe=lambda _: "0005_m6_1c_db_hardening",
        command_runner=fake_runner,
    )

    # Password NEVER appears in any command argv, public result JSON, or manifest file.
    for cmd in captured_cmds:
        assert SAMPLE_PASSWORD not in " ".join(cmd)
    assert SAMPLE_PASSWORD not in json.dumps(result.to_public_dict())
    assert SAMPLE_PASSWORD not in Path(result.manifest_path).read_text(encoding="utf-8")

    # Ephemeral .pgpass file MUST have been deleted immediately upon context exit.
    assert len(captured_pgpass_paths) == 1
    assert not captured_pgpass_paths[0].exists()

    # Verify shredding/cleanup also happens on exception inside ephemeral_pgpass_env.
    leaked_path: list[Path] = []
    with pytest.raises(RuntimeError, match="simulated crash"):
        with ephemeral_pgpass_env(src_url) as env:
            p = Path(env["PGPASSFILE"])
            leaked_path.append(p)
            assert p.is_file()
            raise RuntimeError("simulated crash")
    assert not leaked_path[0].exists()


# ---------------------------------------------------------------------------
# 9. Manifest generation
# ---------------------------------------------------------------------------
def test_09_manifest_generation_has_all_required_fields_and_utc_timestamp(tmp_path: Path) -> None:
    dump_path, manifest_path, manifest = _create_verified_pair(tmp_path)
    loaded = json.loads(manifest_path.read_text(encoding="utf-8"))

    assert REQUIRED_MANIFEST_FIELDS.issubset(loaded.keys())
    assert loaded["backup_filename"] == dump_path.name
    assert loaded["backup_format"] == "custom"
    assert loaded["validation_status"] == "VERIFIED"
    assert loaded["timestamp_utc"].endswith("Z")
    assert loaded["alembic_revision"] == "0005_m6_1c_db_hardening"
    assert loaded["restore_compatibility"]["pg_major"] == 16
    assert manifest.sha256_checksum == loaded["sha256_checksum"]


# ---------------------------------------------------------------------------
# 10. Manifest schema & zero-secret validation
# ---------------------------------------------------------------------------
def test_10_manifest_schema_and_zero_secret_validation(tmp_path: Path) -> None:
    _, _, valid = _create_verified_pair(tmp_path)
    base = valid.to_dict()

    # Missing required field
    missing_field = dict(base)
    missing_field.pop("sha256_checksum")
    with pytest.raises(BackupManifestError, match="missing required fields"):
        validate_manifest_dict(missing_field)

    # Naive timestamp (no UTC timezone)
    bad_ts = dict(base, timestamp_utc="2026-11-26T04:00:00")
    with pytest.raises(BackupManifestError, match="timezone-aware"):
        validate_manifest_dict(bad_ts)

    # Path traversal in backup_filename
    bad_fname = dict(base, backup_filename="../evil.dump")
    with pytest.raises(BackupManifestError, match="directory traversal"):
        validate_manifest_dict(bad_fname)

    # Forbidden secret key
    secret_key = dict(base, database_url="postgresql://x@127.0.0.1/db")
    with pytest.raises(BackupManifestError, match="forbidden sensitive key"):
        validate_manifest_dict(secret_key)

    # Embedded credential URL inside an innocent-looking field
    leaked_dsn = dict(
        base,
        backup_command_version="pg_dump postgresql+psycopg://user:Pass123@127.0.0.1:5433/mip_platform",
    )
    with pytest.raises(BackupManifestError, match="forbidden secret or credential pattern"):
        validate_manifest_dict(leaked_dsn)

    # Embedded JWT token
    leaked_jwt = dict(
        base,
        alembic_revision="eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.sig",
    )
    with pytest.raises(BackupManifestError, match="forbidden secret or credential pattern"):
        validate_manifest_dict(leaked_jwt)


# ---------------------------------------------------------------------------
# 11. Checksum calculation
# ---------------------------------------------------------------------------
def test_11_sha256_checksum_calculation_matches_multi_chunk_digest(tmp_path: Path) -> None:
    payload = (b"MIP-PG-BACKUP-BLOCK-" * 5000) + b"\x00\xff\x10\x20"
    artifact = tmp_path / "multi_chunk.dump"
    artifact.write_bytes(payload)

    expected = hashlib.sha256(payload).hexdigest().upper()
    assert compute_file_sha256(artifact) == expected


# ---------------------------------------------------------------------------
# 12. Checksum mismatch detection
# ---------------------------------------------------------------------------
def test_12_checksum_mismatch_detected_on_tampered_archive(tmp_path: Path) -> None:
    dump_path, manifest_path, _ = _create_verified_pair(tmp_path)
    fake_bin = _make_fake_pg_bin(tmp_path)

    # Flip 1 byte while keeping exact file size identical so SHA-256 check catches it.
    original = bytearray(dump_path.read_bytes())
    original[-1] ^= 0xFF
    dump_path.write_bytes(bytes(original))

    with pytest.raises(BackupVerificationError, match="SHA-256 checksum mismatch"):
        verify_backup_artifact(
            dump_path,
            manifest_path,
            pg_bin_dir=fake_bin,
            command_runner=lambda cmd, **_: subprocess.CompletedProcess(cmd, 0, stdout=SAMPLE_PG_RESTORE_TOC, stderr=""),
        )


# ---------------------------------------------------------------------------
# 13. Invalid archive handling
# ---------------------------------------------------------------------------
def test_13_invalid_archive_and_missing_core_objects_rejected(tmp_path: Path) -> None:
    dump_path, manifest_path, _ = _create_verified_pair(tmp_path)
    fake_bin = _make_fake_pg_bin(tmp_path)

    # Non-zero exit code from `pg_restore --list`
    def failing_list_runner(cmd: list[str], **_) -> subprocess.CompletedProcess[str]:
        if "--version" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="pg_restore (PostgreSQL) 16.16", stderr="")
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="pg_restore: error: input file does not appear to be a valid archive")

    with pytest.raises(BackupVerificationError, match="pg_restore --list` failed"):
        verify_backup_artifact(dump_path, manifest_path, pg_bin_dir=fake_bin, command_runner=failing_list_runner)

    # Valid exit code 0, but missing required core objects (e.g. audit_logs & trigger)
    incomplete_toc = "215; 1259 16385 TABLE public alembic_version mip_sandbox_owner\n"

    def partial_toc_runner(cmd: list[str], **_) -> subprocess.CompletedProcess[str]:
        if "--version" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="pg_restore (PostgreSQL) 16.16", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout=incomplete_toc, stderr="")

    with pytest.raises(BackupVerificationError, match="missing required MIP schema objects"):
        verify_backup_artifact(dump_path, manifest_path, pg_bin_dir=fake_bin, command_runner=partial_toc_runner)


# ---------------------------------------------------------------------------
# 14. Restore target rejection + safe mocked disposable restore
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "target_db,env_class,confirm,in_recovery",
    [
        ("mip_platform", DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST, True, False),
        ("mip_platform_test", DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST, True, False),
        ("mip_platform_upgrade_test", DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST, True, False),
        ("mip_platform_migration_test", DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST, True, False),
        ("mip_restore_dst_m63c01", DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST, False, False),
        ("mip_restore_dst_m63c01", DatabaseEnvironmentClass.RUNTIME, True, False),
        ("custom_unknown_db", DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST, True, False),
        ("mip_restore_dst_m63c01", DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST, True, True),
    ],
)
def test_14a_restore_target_fail_closed_rejections(
    target_db: str,
    env_class: DatabaseEnvironmentClass,
    confirm: bool,
    in_recovery: bool,
) -> None:
    target_url = f"postgresql+psycopg://mip_sandbox_owner:{SAMPLE_PASSWORD}@127.0.0.1:5442/{target_db}"
    with pytest.raises(BackupSafetyError, match="SAFETY GUARD BLOCKED"):
        validate_restore_target(
            target_url=target_url,
            environment_class=env_class,
            expected_database=target_db,
            expected_host="127.0.0.1",
            expected_port=5442,
            confirm_disposable_restore=confirm,
            identity_probe=lambda _: _fake_identity(database=target_db, port=5442, in_recovery=in_recovery),
        )


def test_14b_safe_mocked_disposable_restore_and_cli_env_guard(tmp_path: Path) -> None:
    dump_path, manifest_path, _ = _create_verified_pair(tmp_path)
    fake_bin = _make_fake_pg_bin(tmp_path)
    target_url = f"postgresql+psycopg://mip_sandbox_owner:{SAMPLE_PASSWORD}@127.0.0.1:5442/mip_restore_dst_m63c01"

    invoked_cmds: list[list[str]] = []

    def mock_restore_runner(cmd: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        invoked_cmds.append(list(cmd))
        if "--version" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="pg_restore (PostgreSQL) 16.16", stderr="")
        if "--list" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=SAMPLE_PG_RESTORE_TOC, stderr="")
        # Actual pg_restore invocation checks
        assert "--no-owner" in cmd
        assert "--no-privileges" in cmd
        assert "--exit-on-error" in cmd
        assert "--clean" not in cmd
        assert "--create" not in cmd
        assert SAMPLE_PASSWORD not in " ".join(cmd)
        assert env is not None and "PGPASSFILE" in env and "PGPASSWORD" not in env
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    grant_sql = build_least_privilege_grant_sql("mip_app_user", "mip_restore_dst_m63c01")
    assert any("REVOKE UPDATE, DELETE, TRUNCATE ON TABLE public.audit_logs" in s for s in grant_sql)

    res = run_postgres_restore(
        archive_path=dump_path,
        manifest_path=manifest_path,
        target_url=target_url,
        environment_class=DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST,
        expected_database="mip_restore_dst_m63c01",
        expected_host="127.0.0.1",
        expected_port=5442,
        confirm_disposable_restore=True,
        pg_bin_dir=fake_bin,
        identity_probe=lambda _: _fake_identity(database="mip_restore_dst_m63c01", port=5442),
        command_runner=mock_restore_runner,
        grant_applier=lambda _url, role, db: {"app_role": role, "db": db, "statements_applied": len(grant_sql)},
        post_restore_validator=lambda _url, rev: {"alembic_revision": rev, "audit_immutability_trigger_present": True},
    )

    assert res.restored is True
    assert res.grants_reapplied is True
    assert res.target_database == "mip_restore_dst_m63c01"
    assert SAMPLE_PASSWORD not in json.dumps(res.to_public_dict())

    # Restore failure stops immediately with BackupRestoreError (no automatic retry)
    restore_attempts = 0

    def failing_restore_runner(cmd: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        nonlocal restore_attempts
        if "--version" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="pg_restore (PostgreSQL) 16.16", stderr="")
        if "--list" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=SAMPLE_PG_RESTORE_TOC, stderr="")
        restore_attempts += 1
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="pg_restore: error: relation already exists")

    with pytest.raises(BackupRestoreError, match="no automatic retry"):
        run_postgres_restore(
            archive_path=dump_path,
            manifest_path=manifest_path,
            target_url=target_url,
            environment_class=DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST,
            expected_database="mip_restore_dst_m63c01",
            expected_host="127.0.0.1",
            expected_port=5442,
            confirm_disposable_restore=True,
            pg_bin_dir=fake_bin,
            identity_probe=lambda _: _fake_identity(database="mip_restore_dst_m63c01", port=5442),
            command_runner=failing_restore_runner,
        )
    assert restore_attempts == 1

    # CLI refuses generic DATABASE_URL env var
    rc = restore_cli_main(
        [
            "--archive",
            str(dump_path),
            "--manifest",
            str(manifest_path),
            "--target-url-env",
            "DATABASE_URL",
            "--env-class",
            "disposable_migration_test",
            "--expected-db",
            "mip_restore_dst_m63c01",
            "--expected-host",
            "127.0.0.1",
            "--expected-port",
            "5442",
            "--confirm-disposable-restore",
        ]
    )
    assert rc == 2


# ---------------------------------------------------------------------------
# 15. Dry-run retention analyzer (zero deletions + fail-closed on dry_run=False)
# ---------------------------------------------------------------------------
def test_15_dry_run_retention_classifies_all_artifacts_without_deleting_anything(tmp_path: Path) -> None:
    now = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)

    # 1) Valid retained daily backup (3 days old, policy 14 days)
    valid_dump, valid_man, _ = _create_verified_pair(
        tmp_path,
        backup_id="mip-bk-20261123T120000Z-mip_sandbox_src_m63c01-1111aaaa",
        timestamp_utc=(now - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        retention_class="daily",
    )

    # 2) Expired daily backup (25 days old, policy 14 days)
    exp_dump, exp_man, _ = _create_verified_pair(
        tmp_path,
        backup_id="mip-bk-20261101T120000Z-mip_sandbox_src_m63c01-2222bbbb",
        timestamp_utc=(now - timedelta(days=25)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        retention_class="daily",
    )

    # 3) Checksum-mismatched pair
    bad_dump, bad_man, _ = _create_verified_pair(
        tmp_path,
        backup_id="mip-bk-20261125T120000Z-mip_sandbox_src_m63c01-3333cccc",
        timestamp_utc=(now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        retention_class="drill",
    )
    bad_dump.write_bytes(b"TAMPERED-CONTENT-DIFFERENT-SIZE")

    # 4) Incomplete temp artifact + orphan dump + orphan manifest
    tmp_file = tmp_path / "mip-bk-partial.dump.tmp.9999"
    tmp_file.write_bytes(b"partial")
    orphan_dump = tmp_path / "mip-bk-orphan-a.dump"
    orphan_dump.write_bytes(b"orphan-dump")
    orphan_man = tmp_path / "mip-bk-orphan-b.manifest.json"
    orphan_man.write_text("{}", encoding="utf-8")

    # Live deletion MUST fail closed in Stage A.
    with pytest.raises(BackupSafetyError, match="Live deletion is disabled"):
        analyze_backup_retention(tmp_path, now_utc=now, dry_run=False)

    report = analyze_backup_retention(tmp_path, now_utc=now, dry_run=True)
    assert report.dry_run is True
    assert report.deleted_count == 0
    assert len(report.valid_retained) == 1
    assert len(report.expired_candidates) == 1
    assert len(report.checksum_mismatches) == 1
    assert len(report.incomplete_artifacts) == 3
    assert set(report.proposed_deletion_plan) == {exp_dump.name, exp_man.name}

    # Verify ZERO files were deleted from disk!
    for f in (valid_dump, valid_man, exp_dump, exp_man, bad_dump, bad_man, tmp_file, orphan_dump, orphan_man):
        assert f.exists(), f"Dry-run retention must NEVER delete {f.name}"


# ---------------------------------------------------------------------------
# 16. Exact temporary-file cleanup on failure while preserving pre-existing backups
# ---------------------------------------------------------------------------
def test_16_failed_backup_cleans_only_own_temp_file_and_preserves_existing_backups(tmp_path: Path) -> None:
    dest_dir = tmp_path / "backup_vault"
    dest_dir.mkdir()
    fake_bin = _make_fake_pg_bin(tmp_path)
    src_url = f"postgresql+psycopg://mip_sandbox_owner:{SAMPLE_PASSWORD}@127.0.0.1:5441/mip_sandbox_src_m63c01"

    # Pre-existing valid backup MUST remain 100% untouched.
    existing_dump, existing_man, _ = _create_verified_pair(dest_dir)
    existing_dump_bytes = existing_dump.read_bytes()
    existing_man_text = existing_man.read_text(encoding="utf-8")

    # Case A: `pg_dump` writes partial bytes to temp archive then fails with rc=1.
    def dump_fails_midway(cmd: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        if "--version" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="pg_dump (PostgreSQL) 16.16", stderr="")
        out_idx = cmd.index("--file") + 1
        Path(cmd[out_idx]).write_bytes(b"PARTIAL-ABORTED-DUMP")
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="pg_dump: error: connection lost")

    with pytest.raises(BackupExecutionError, match="pg_dump` failed"):
        run_postgres_backup(
            source_url=src_url,
            environment_class=DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST,
            expected_database="mip_sandbox_src_m63c01",
            expected_host="127.0.0.1",
            expected_port=5441,
            dest_dir=dest_dir,
            pg_bin_dir=fake_bin,
            identity_probe=lambda _: _fake_identity(),
            alembic_revision_probe=lambda _: "0005_m6_1c_db_hardening",
            command_runner=dump_fails_midway,
        )

    assert sorted(p.name for p in dest_dir.iterdir()) == sorted([existing_dump.name, existing_man.name])
    assert existing_dump.read_bytes() == existing_dump_bytes
    assert existing_man.read_text(encoding="utf-8") == existing_man_text

    # Case B: `pg_dump` succeeds, but post-dump `pg_restore --list` detects corrupt/incomplete TOC.
    def list_fails_after_dump(cmd: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        if "--version" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="pg_dump (PostgreSQL) 16.16", stderr="")
        if "--format=custom" in cmd:
            out_idx = cmd.index("--file") + 1
            Path(cmd[out_idx]).write_bytes(b"CORRUPT-ARCHIVE-BYTES")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if "--list" in cmd:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="pg_restore: error: corrupted archive")
        raise AssertionError(f"Unexpected cmd: {cmd}")

    with pytest.raises(BackupExecutionError, match="Post-dump `pg_restore --list` failed"):
        run_postgres_backup(
            source_url=src_url,
            environment_class=DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST,
            expected_database="mip_sandbox_src_m63c01",
            expected_host="127.0.0.1",
            expected_port=5441,
            dest_dir=dest_dir,
            pg_bin_dir=fake_bin,
            identity_probe=lambda _: _fake_identity(),
            alembic_revision_probe=lambda _: "0005_m6_1c_db_hardening",
            command_runner=list_fails_after_dump,
        )

    # Zero leftover `.tmp` files and pre-existing backup still untouched!
    assert sorted(p.name for p in dest_dir.iterdir()) == sorted([existing_dump.name, existing_man.name])
    assert existing_dump.read_bytes() == existing_dump_bytes
    assert existing_man.read_text(encoding="utf-8") == existing_man_text
