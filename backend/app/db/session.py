from __future__ import annotations

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import (
    assert_is_safe_test_database_url,
    is_postgresql_url,
    is_protected_sqlite_url,
    resolve_postgres_tls_config,
    settings,
    validate_runtime_database_url,
)
from app.core.metrics import attach_slow_query_listener
from app.core.db_ownership import _register_runtime_session, assert_owned_database
from app.core.db_preconnect import (
    OperationScope, PreconnectSafetyError, create_guarded_engine, validate_destination,
)


def build_engine(
    database_url: str,
    *,
    require_postgresql: bool = False,
    readonly_sqlite: bool = False,
    operation_scope: OperationScope = OperationScope.RUNTIME,
) -> Engine:
    """Create a SQLAlchemy 2.0 Engine for PostgreSQL (`postgresql+psycopg://`) or legacy SQLite.

    Never auto-creates directories or opens protected SQLite databases in destructive mode.
    """
    # Validate the original driver before legacy normalization can rewrite it.
    if (operation_scope != OperationScope.RUNTIME or require_postgresql
            or (database_url and not database_url.startswith("sqlite"))):
        validate_destination(database_url, scope=operation_scope)
    normalized_url = validate_runtime_database_url(database_url, require_postgresql=require_postgresql)

    if normalized_url.startswith("sqlite"):
        connect_args: dict = {"check_same_thread": False}
        if readonly_sqlite and normalized_url.startswith("sqlite:///") and ":memory:" not in normalized_url:
            raw_path = normalized_url.removeprefix("sqlite:///").split("?", 1)[0]
            normalized_url = f"sqlite:///file:{raw_path}?mode=ro&uri=true"
            connect_args["uri"] = True
        eng = create_engine(normalized_url, connect_args=connect_args)

        @event.listens_for(eng, "connect")
        def enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        attach_slow_query_listener(eng)
        return eng

    if is_postgresql_url(normalized_url):
        tls_cfg = resolve_postgres_tls_config(normalized_url)
        pg_connect_args: dict[str, object] = {
            "options": "-c timezone=UTC",
            "connect_timeout": max(1, int(settings.mip_db_connect_timeout)),
        }
        pg_connect_args.update(tls_cfg["connect_args"])
        eng = create_guarded_engine(
            normalized_url,
            scope=operation_scope,
            connect_args=pg_connect_args,
            minimum_tls=("require" if tls_cfg["require_tls"] else "prefer"),
            pool_pre_ping=True,
            pool_size=max(1, int(settings.mip_db_pool_size)),
            max_overflow=max(0, int(settings.mip_db_max_overflow)),
            pool_timeout=max(1, int(settings.mip_db_pool_timeout)),
            pool_recycle=max(60, int(settings.mip_db_pool_recycle)),
            future=True,
        )
        attach_slow_query_listener(eng)
        return eng

    raise ValueError("Unsupported database URL scheme.")


engine = build_engine(settings.normalized_database_url)


class _RuntimeSession(Session):
    """Prevent SessionLocal(bind=...) and later per-statement bind injection."""

    def __init__(self, **kwargs):
        if kwargs.get("bind") is not engine or kwargs.get("binds") is not None:
            raise PreconnectSafetyError("Runtime session bind overrides are forbidden.")
        super().__init__(**kwargs)
        _register_runtime_session(self, engine)

    def get_bind(self, *args, **kwargs):
        assert_owned_database(self)
        selected = super().get_bind(*args, **kwargs)
        if selected is not engine:
            raise PreconnectSafetyError("Runtime session selected an unverified connection bind.")
        return selected


SessionLocal = sessionmaker(bind=engine, class_=_RuntimeSession, autoflush=False, autocommit=False)


def independent_runtime_session(db: Session) -> Session:
    """Owned independent transaction; callers cannot select a PostgreSQL bind."""
    assert_owned_database(db)
    if db.bind.dialect.name == "sqlite":
        return Session(bind=db.bind, autoflush=False)
    if db.bind is not engine:
        raise PreconnectSafetyError("Independent session requires the runtime engine.")
    return SessionLocal()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


__all__ = [
    "assert_is_safe_test_database_url",
    "build_engine",
    "engine",
    "get_db",
    "is_postgresql_url",
    "is_protected_sqlite_url",
    "SessionLocal",
]
