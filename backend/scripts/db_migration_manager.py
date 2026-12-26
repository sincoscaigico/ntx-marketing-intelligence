"""Safe SQLite database backup, restore, and Alembic migration runner.

Strictly refuses to modify or open backend/platform.db unless explicitly confirmed.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import shutil
import sys

from alembic import command
from alembic.config import Config

BACKEND_DIR = Path(__file__).resolve().parents[1]
PRIMARY_DATABASE = (BACKEND_DIR / "platform.db").resolve()
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"


def compute_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def ensure_not_primary(target_path: Path, confirm_primary: bool = False) -> Path:
    resolved = target_path.expanduser().resolve()
    if resolved == PRIMARY_DATABASE and not confirm_primary:
        raise ValueError(
            f"Refusing to operate on primary database ({PRIMARY_DATABASE}) without explicit confirmation."
        )
    return resolved


def create_backup(db_path: Path, backup_dir: Path | None = None, *, confirm_primary: bool = False) -> dict:
    resolved = ensure_not_primary(db_path, confirm_primary=confirm_primary)
    if not resolved.is_file():
        raise FileNotFoundError(f"Database file not found for backup: {resolved}")

    target_dir = (backup_dir or resolved.parent / "backups").resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup_file = target_dir / f"{resolved.stem}_{ts}.bak.sqlite"
    shutil.copy2(resolved, backup_file)

    src_hash = compute_sha256(resolved)
    bak_hash = compute_sha256(backup_file)
    if src_hash != bak_hash:
        raise RuntimeError("Backup verification failed: SHA256 mismatch.")

    return {
        "source_path": str(resolved),
        "backup_path": str(backup_file),
        "sha256": bak_hash,
        "size_bytes": backup_file.stat().st_size,
    }


def restore_backup(backup_path: Path, target_db_path: Path, *, confirm_primary: bool = False) -> dict:
    resolved_target = ensure_not_primary(target_db_path, confirm_primary=confirm_primary)
    resolved_backup = backup_path.expanduser().resolve()
    if not resolved_backup.is_file():
        raise FileNotFoundError(f"Backup file not found: {resolved_backup}")

    shutil.copy2(resolved_backup, resolved_target)
    restored_hash = compute_sha256(resolved_target)
    return {
        "restored_to": str(resolved_target),
        "from_backup": str(resolved_backup),
        "sha256": restored_hash,
    }


def build_alembic_config(db_path: Path, *, confirm_primary: bool = False) -> Config:
    resolved = ensure_not_primary(db_path, confirm_primary=confirm_primary)
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{resolved.as_posix()}")
    cfg.attributes["skip_logging_config"] = True
    return cfg


def upgrade_database(db_path: Path, revision: str = "head", *, confirm_primary: bool = False) -> None:
    cfg = build_alembic_config(db_path, confirm_primary=confirm_primary)
    command.upgrade(cfg, revision)


def downgrade_database(db_path: Path, revision: str = "base", *, confirm_primary: bool = False) -> None:
    cfg = build_alembic_config(db_path, confirm_primary=confirm_primary)
    command.downgrade(cfg, revision)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)

    p_up = sub.add_parser("upgrade", help="Run Alembic upgrade on target SQLite DB")
    p_up.add_argument("--database", type=Path, required=True)
    p_up.add_argument("--revision", default="head")

    p_down = sub.add_parser("downgrade", help="Run Alembic downgrade on target SQLite DB")
    p_down.add_argument("--database", type=Path, required=True)
    p_down.add_argument("--revision", default="base")

    p_bak = sub.add_parser("backup", help="Create a verified SHA256 backup of a target SQLite DB")
    p_bak.add_argument("--database", type=Path, required=True)
    p_bak.add_argument("--backup-dir", type=Path, default=None)

    args = parser.parse_args(argv)
    try:
        if args.action == "upgrade":
            upgrade_database(args.database, args.revision)
            print(f"Upgrade to {args.revision} completed on {args.database}")
        elif args.action == "downgrade":
            downgrade_database(args.database, args.revision)
            print(f"Downgrade to {args.revision} completed on {args.database}")
        elif args.action == "backup":
            info = create_backup(args.database, args.backup_dir)
            print(f"Backup created: {info['backup_path']} (SHA256: {info['sha256']})")
    except Exception as exc:
        print(f"Migration manager error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
