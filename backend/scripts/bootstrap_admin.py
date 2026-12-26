"""Explicit, guarded CLI script to bootstrap the initial CRM Admin account.

Supports both PostgreSQL (`--database-url` or `DATABASE_URL` env var, preferred for runtime
`mip_platform`) and legacy SQLite (`--database <path>`).

Security rules (SEC-02 & M6.3B):
- Admin accounts are never auto-created by public API requests.
- Refuses to touch protected SQLite files (`backend/platform.db`, `backend/demo_platform.db`)
  without explicit confirmation.
- Supports reading the password from `MIP_BOOTSTRAP_ADMIN_PASSWORD` so secrets do not appear
  in shell history.
- Requires an explicit email and a strong password (>= 10 characters).
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.db_ownership import assert_owned_database
from app.core.config import validate_runtime_database_url  # noqa: E402
from app.core.db_safety import redact_database_url  # noqa: E402
from app.db.session import build_engine  # noqa: E402
from app.services.crm_service import bootstrap_initial_admin  # noqa: E402
from scripts.db_migration_manager import ensure_not_primary  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    target_group = parser.add_mutually_exclusive_group(required=False)
    target_group.add_argument(
        "--database-url",
        default=None,
        help="Target PostgreSQL Psycopg 3 URL (defaults to DATABASE_URL env var if --database is omitted)",
    )
    target_group.add_argument(
        "--database",
        type=Path,
        default=None,
        help="Legacy SQLite database file path",
    )
    parser.add_argument("--email", required=True, help="Admin email address")
    parser.add_argument(
        "--password",
        default=None,
        help="Strong Admin password (>= 10 chars); omit to read from MIP_BOOTSTRAP_ADMIN_PASSWORD env var",
    )
    parser.add_argument("--full-name", default="System CRM Administrator", help="Admin display name")
    parser.add_argument(
        "--confirm-primary-database",
        action="store_true",
        help="Required if targeting protected SQLite backend/platform.db",
    )
    args = parser.parse_args(argv)

    password = args.password or os.environ.get("MIP_BOOTSTRAP_ADMIN_PASSWORD")
    if not password:
        print(
            "Admin bootstrap failed: supply --password or set MIP_BOOTSTRAP_ADMIN_PASSWORD.",
            file=sys.stderr,
        )
        return 1

    try:
        if args.database is not None:
            resolved_db = ensure_not_primary(args.database, confirm_primary=args.confirm_primary_database)
            target_url = f"sqlite:///{resolved_db.as_posix()}"
            engine = build_engine(target_url, require_postgresql=False)
        else:
            raw_url = args.database_url or os.environ.get("DATABASE_URL")
            if not raw_url:
                raise RuntimeError(
                    "Provide --database-url or set DATABASE_URL ('postgresql+psycopg://...')."
                )
            target_url = validate_runtime_database_url(raw_url, require_postgresql=True)
            engine = build_engine(target_url, require_postgresql=True)

        assert_owned_database(engine, operational=True)
        session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        try:
            with session_factory() as session:
                admin = bootstrap_initial_admin(
                    session,
                    email=args.email,
                    password=password,
                    full_name=args.full_name,
                    confirm_bootstrap=True,
                )
                print(
                    f"Bootstrapped initial ADMIN account: {admin.email} (id={admin.id}) "
                    f"on {redact_database_url(target_url)}"
                )
        finally:
            engine.dispose()
    except Exception as exc:
        print(f"Admin bootstrap failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
