from __future__ import annotations

from logging.config import fileConfig
from pathlib import Path
import sys

from alembic import context
from sqlalchemy import create_engine, pool
from sqlalchemy.engine import URL

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import (  # noqa: E402
    DEMO_SQLITE_DB_PATH,
    PRIMARY_SQLITE_DB_PATH,
    check_primary_db_migration_safety,
    is_sqlite_url,
    resolve_postgres_tls_config,
)
from app.core.migration_config import (  # noqa: E402
    ResolvedMigrationTarget,
    resolve_migration_database_url,
)
from app.core.db_preconnect import (  # noqa: E402
    OperationScope, create_guarded_engine, reject_supplied_connection,
)
from app.db.base import Base, _compile_pg_create_column  # noqa: F401, E402
import app.models  # noqa: F401, E402

config = context.config

if config.config_file_name is not None and not config.attributes.get("skip_logging_config"):
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

PRIMARY_DB_PATH = PRIMARY_SQLITE_DB_PATH
DEMO_DB_PATH = DEMO_SQLITE_DB_PATH


def _check_primary_db_safety(url: str | URL | None) -> None:
    if isinstance(url, URL):
        if (url.drivername or "").lower().startswith("sqlite"):
            url_str: str | None = f"sqlite:///{url.database or ''}"
        else:
            url_str = url.render_as_string(hide_password=True)
    else:
        url_str = url
    check_primary_db_migration_safety(url_str)


def _is_sqlite_url(url: str | URL | None) -> bool:
    if isinstance(url, URL):
        return (url.drivername or "").lower().startswith("sqlite")
    return is_sqlite_url(url)


def _resolve_alembic_target() -> ResolvedMigrationTarget:
    """Resolve and validate migration target without storing secrets in Alembic Config."""
    fallback_url = config.get_main_option("sqlalchemy.url")
    return resolve_migration_database_url(fallback_url=fallback_url)


def run_migrations_offline() -> None:
    target = _resolve_alembic_target()
    _check_primary_db_safety(target.url)
    is_sqlite = _is_sqlite_url(target.url)
    context.configure(
        url=target.url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=is_sqlite,
    )

    with context.begin_transaction():
        context.run_migrations()


def _build_online_connect_args(url: str | URL | None) -> dict[str, str]:
    """Build PostgreSQL connect_args (UTC timezone + resolved TLS options) for online migrations."""
    connect_args: dict[str, str] = {"options": "-c timezone=UTC"}
    if url is not None and not _is_sqlite_url(url):
        url_str = url.render_as_string(hide_password=True) if isinstance(url, URL) else url
        tls_cfg = resolve_postgres_tls_config(url_str)
        connect_args.update(tls_cfg["connect_args"])
    return connect_args


def run_migrations_online() -> None:
    connectable = config.attributes.get("connection", None)
    reject_supplied_connection(connectable)
    if connectable is None:
        target = _resolve_alembic_target()
        _check_primary_db_safety(target.url)
        engine_kwargs: dict[str, object] = {"poolclass": pool.NullPool}
        if not _is_sqlite_url(target.url):
            engine_kwargs["connect_args"] = _build_online_connect_args(target.url)
        if _is_sqlite_url(target.url):
            connectable = create_engine(target.url, **engine_kwargs)
        else:
            tls_cfg = resolve_postgres_tls_config(target.url.render_as_string(hide_password=True))
            connectable = create_guarded_engine(
                target.url, scope=OperationScope.MIGRATION,
                minimum_tls=("require" if tls_cfg["require_tls"] else "prefer"),
                **engine_kwargs,
            )
        with connectable.connect() as connection:
            is_sqlite = connection.dialect.name == "sqlite"
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                render_as_batch=is_sqlite,
            )
            with context.begin_transaction():
                context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
