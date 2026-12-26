"""Deterministic Backup Manifest Schema, SHA-256 Checksum & Secret-Free Validator (M6.3C).

Every custom-format PostgreSQL backup (`pg_dump -Fc`) is paired with a JSON manifest
containing provenance, Alembic revision, SHA-256 checksum, tool/server versions, and
restore compatibility metadata — strictly with ZERO credentials, URLs, tokens, or PII.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any

VALID_BACKUP_FORMATS: frozenset[str] = frozenset({"custom"})
VALID_VALIDATION_STATUSES: frozenset[str] = frozenset({"VERIFIED", "FAILED"})
VALID_RETENTION_CLASSES: frozenset[str] = frozenset(
    {"daily", "weekly", "monthly", "pre_migration", "drill"}
)

_SHA256_HEX_RE = re.compile(r"^[0-9A-F]{64}$")
_FORBIDDEN_KEY_TOKENS: tuple[str, ...] = (
    "password",
    "passwd",
    "secret",
    "token",
    "pgpass",
    "dsn",
    "connection_url",
    "database_url",
    "private_key",
)
_FORBIDDEN_VALUE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"postgres(?:ql)?(?:\+psycopg\d?)?://[^/\s]+@", re.IGNORECASE),
    re.compile(r"\$2[aby]\$\d{2}\$[./A-Za-z0-9]{20,}"),  # bcrypt hash
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\."),  # JWT
    re.compile(r"PGPASSWORD\s*=", re.IGNORECASE),
)

REQUIRED_MANIFEST_FIELDS: frozenset[str] = frozenset(
    {
        "backup_id",
        "timestamp_utc",
        "source_environment_class",
        "database_name",
        "postgresql_version",
        "alembic_revision",
        "backup_format",
        "backup_filename",
        "backup_size_bytes",
        "sha256_checksum",
        "backup_command_version",
        "validation_status",
        "restore_compatibility",
        "retention_classification",
        "archive_object_count",
        "verified_required_objects",
    }
)


class BackupManifestError(ValueError):
    """Raised when a backup manifest is invalid, tampered, or contains forbidden secrets."""


@dataclass(frozen=True)
class BackupManifest:
    """Immutable, credential-free metadata describing a PostgreSQL custom-format backup."""

    backup_id: str
    timestamp_utc: str
    source_environment_class: str
    database_name: str
    postgresql_version: str
    alembic_revision: str
    backup_format: str
    backup_filename: str
    backup_size_bytes: int
    sha256_checksum: str
    backup_command_version: str
    validation_status: str
    restore_compatibility: dict[str, Any]
    retention_classification: str
    archive_object_count: int = 0
    verified_required_objects: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        validate_manifest_dict(payload)
        return payload

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, sort_keys=True) + "\n"


def compute_file_sha256(path: Path) -> str:
    """Stream file contents in 64 KiB chunks and return uppercase 64-char SHA-256 hex."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def generate_backup_id(database_name: str, *, now_utc: datetime | None = None, nonce: str = "") -> str:
    """Create a deterministic, filesystem-safe backup identifier."""
    ts = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    safe_db = re.sub(r"[^a-z0-9_]+", "_", database_name.strip().lower()).strip("_") or "db"
    suffix = f"-{nonce.lower()}" if nonce else ""
    return f"mip-bk-{ts.strftime('%Y%m%dT%H%M%SZ')}-{safe_db}{suffix}"


def assert_manifest_contains_no_secrets(obj: Any, *, _path: str = "root") -> None:
    """Fail closed if a manifest contains credentials, full DB URLs, hashes, or tokens."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            key_lower = str(k).lower()
            for token in _FORBIDDEN_KEY_TOKENS:
                if token in key_lower:
                    raise BackupManifestError(
                        f"Manifest rejected: forbidden sensitive key '{k}' at '{_path}'."
                    )
            assert_manifest_contains_no_secrets(v, _path=f"{_path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            assert_manifest_contains_no_secrets(item, _path=f"{_path}[{idx}]")
    elif isinstance(obj, str):
        for rx in _FORBIDDEN_VALUE_PATTERNS:
            if rx.search(obj):
                raise BackupManifestError(
                    f"Manifest rejected: forbidden secret or credential pattern detected at '{_path}'."
                )


def validate_manifest_dict(data: dict[str, Any]) -> BackupManifest:
    """Strictly validate a manifest dictionary and return an immutable BackupManifest."""
    if not isinstance(data, dict):
        raise BackupManifestError("Manifest payload must be a JSON object.")

    assert_manifest_contains_no_secrets(data)

    missing = REQUIRED_MANIFEST_FIELDS - set(data.keys())
    if missing:
        raise BackupManifestError(f"Manifest missing required fields: {sorted(missing)}")

    # Validate timestamp_utc
    ts_raw = str(data["timestamp_utc"]).strip()
    try:
        parsed_ts = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise BackupManifestError(f"Invalid timestamp_utc '{ts_raw}': {exc}") from exc
    if parsed_ts.tzinfo is None:
        raise BackupManifestError("Manifest timestamp_utc must be timezone-aware UTC.")

    if data["backup_format"] not in VALID_BACKUP_FORMATS:
        raise BackupManifestError(f"Unsupported backup_format '{data['backup_format']}'.")
    if data["validation_status"] not in VALID_VALIDATION_STATUSES:
        raise BackupManifestError(f"Invalid validation_status '{data['validation_status']}'.")
    if data["retention_classification"] not in VALID_RETENTION_CLASSES:
        raise BackupManifestError(
            f"Invalid retention_classification '{data['retention_classification']}'."
        )

    size_val = data["backup_size_bytes"]
    if not isinstance(size_val, int) or isinstance(size_val, bool) or size_val <= 0:
        raise BackupManifestError("Manifest backup_size_bytes must be a positive integer.")

    checksum = str(data["sha256_checksum"]).strip().upper()
    if not _SHA256_HEX_RE.match(checksum):
        raise BackupManifestError("Manifest sha256_checksum must be a 64-character hex digest.")

    filename = str(data["backup_filename"]).strip()
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        raise BackupManifestError(
            f"Manifest backup_filename must be a plain basename without directory traversal: '{filename}'."
        )

    obj_cnt = data["archive_object_count"]
    if not isinstance(obj_cnt, int) or isinstance(obj_cnt, bool) or obj_cnt < 0:
        raise BackupManifestError("Manifest archive_object_count must be a non-negative integer.")

    if not isinstance(data["restore_compatibility"], dict):
        raise BackupManifestError("Manifest restore_compatibility must be a JSON object.")
    if not isinstance(data["verified_required_objects"], list):
        raise BackupManifestError("Manifest verified_required_objects must be a JSON list.")

    for req_str in (
        "backup_id",
        "source_environment_class",
        "database_name",
        "postgresql_version",
        "alembic_revision",
        "backup_command_version",
    ):
        if not str(data[req_str]).strip():
            raise BackupManifestError(f"Manifest field '{req_str}' must not be empty.")

    return BackupManifest(
        backup_id=str(data["backup_id"]).strip(),
        timestamp_utc=ts_raw,
        source_environment_class=str(data["source_environment_class"]).strip(),
        database_name=str(data["database_name"]).strip(),
        postgresql_version=str(data["postgresql_version"]).strip(),
        alembic_revision=str(data["alembic_revision"]).strip(),
        backup_format=str(data["backup_format"]).strip(),
        backup_filename=filename,
        backup_size_bytes=size_val,
        sha256_checksum=checksum,
        backup_command_version=str(data["backup_command_version"]).strip(),
        validation_status=str(data["validation_status"]).strip(),
        restore_compatibility=dict(data["restore_compatibility"]),
        retention_classification=str(data["retention_classification"]).strip(),
        archive_object_count=obj_cnt,
        verified_required_objects=[str(x) for x in data["verified_required_objects"]],
    )


def write_manifest_atomic(manifest: BackupManifest, dest_path: Path) -> Path:
    """Write manifest JSON atomically via temp file + rename."""
    content = manifest.to_json()
    tmp_path = dest_path.with_suffix(dest_path.suffix + ".tmp")
    try:
        tmp_path.write_text(content, encoding="utf-8")
        tmp_path.replace(dest_path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
    return dest_path


def load_and_validate_manifest(manifest_path: Path) -> BackupManifest:
    """Read and strictly validate a backup manifest JSON file."""
    if not manifest_path.is_file():
        raise BackupManifestError(f"Backup manifest file not found: {manifest_path}")
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise BackupManifestError(f"Corrupted JSON in manifest '{manifest_path.name}': {exc}") from exc
    return validate_manifest_dict(raw)


__all__ = [
    "BackupManifest",
    "BackupManifestError",
    "REQUIRED_MANIFEST_FIELDS",
    "VALID_BACKUP_FORMATS",
    "VALID_RETENTION_CLASSES",
    "VALID_VALIDATION_STATUSES",
    "assert_manifest_contains_no_secrets",
    "compute_file_sha256",
    "generate_backup_id",
    "load_and_validate_manifest",
    "validate_manifest_dict",
    "write_manifest_atomic",
]
