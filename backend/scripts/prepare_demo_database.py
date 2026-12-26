"""Prepare an isolated, ready-to-demo SQLite database (backend/demo_platform.db).

Runs Alembic migrations (0001 + 0002), seeds the canonical 36×52 campaign benchmark,
and initializes CRM roles, 9 services, and demo accounts WITHOUT touching backend/platform.db.
"""

from __future__ import annotations

from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.services.crm_service import provision_controlled_demo_accounts  # noqa: E402
from scripts.db_migration_manager import PRIMARY_DATABASE, upgrade_database  # noqa: E402
from scripts.seed_campaigns import SOURCE, seed  # noqa: E402

DEFAULT_DEMO_DB = (BACKEND_DIR / "demo_platform.db").resolve()


def prepare_demo_db(target_db_path: Path = DEFAULT_DEMO_DB) -> dict:
    resolved = target_db_path.expanduser().resolve()
    if resolved == PRIMARY_DATABASE:
        raise ValueError(f"Refusing to overwrite primary database: {PRIMARY_DATABASE}")

    # 1. Run Alembic migrations to head (0001 + 0002)
    upgrade_database(resolved, "head")

    # 2. Seed canonical 36x52 campaign dataset & controlled demo accounts
    engine = create_engine(f"sqlite:///{resolved.as_posix()}")
    try:
        seed_info = seed(path=SOURCE, target_engine=engine, enforce_benchmark_cardinality=True)
        session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        with session_factory() as session:
            provision_controlled_demo_accounts(session, allow_demo_provisioning=True)
        return {
            "demo_database_path": str(resolved),
            "alembic_revision": "0002_auth_and_crm (head)",
            **seed_info,
        }
    finally:
        engine.dispose()


def main() -> int:
    info = prepare_demo_db()
    print("=" * 72)
    print("ISOLATED DEMO DATABASE READY")
    print("=" * 72)
    for k, v in info.items():
        print(f"  {k}: {v}")
    print("\nTo start Backend with this isolated demo database:")
    print(f'  $env:DATABASE_URL="sqlite:///{Path(info["demo_database_path"]).as_posix()}"')
    print("  & .\\.venv-codex311\\Scripts\\python.exe -m uvicorn app.main:app --app-dir backend --port 8000")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
