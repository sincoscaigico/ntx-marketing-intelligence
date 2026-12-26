"""Preflight ownership for repository services; never checks out a connection."""
from __future__ import annotations

from weakref import WeakKeyDictionary
from sqlalchemy.engine import Engine, Connection
from sqlalchemy.orm import Session
from sqlalchemy.dialects.sqlite.base import SQLiteDialect
from app.core.db_preconnect import (
    PreconnectSafetyError, assert_owned_postgres_engine, require_operational_attestation,
    OperationScope,
    _method_token,
)

_SESSIONS: WeakKeyDictionary = WeakKeyDictionary()
_SESSION_METHODS = ("get_bind", "execute", "scalar", "scalars", "query", "get",
                    "connection", "flush", "commit", "refresh")


def _legacy_sqlite(engine: object) -> bool:
    return (isinstance(engine, Engine) and isinstance(engine.dialect, SQLiteDialect)
            and engine.url.drivername.startswith("sqlite"))


def _register_runtime_session(session: Session, engine: Engine) -> None:
    assert_owned_database(engine)
    _SESSIONS[session] = (type(session), engine,
                          tuple(_method_token(session, name) for name in _SESSION_METHODS))


def assert_owned_database(value: object, *, operational: bool = False) -> None:
    """None is allowed for optional services; already-open Connections are not.

    SQLite is a legacy path, not evidence of PostgreSQL ownership. The guard
    intentionally never invokes a foreign Session's get_bind override.
    """
    if value is None:
        return
    if isinstance(value, Connection):
        raise PreconnectSafetyError("Supplied database connections are unverified.") from None
    if isinstance(value, Session):
        bind = value.bind
        record = _SESSIONS.get(value)
        if record is not None:
            if (type(value) is not record[0] or bind is not record[1] or value.binds
                    or tuple(_method_token(value, name) for name in _SESSION_METHODS) != record[2]):
                raise PreconnectSafetyError("Owned session bind was modified.") from None
        elif _legacy_sqlite(bind):
            if value.binds:
                raise PreconnectSafetyError("Per-mapper database binds are forbidden.") from None
            return
        else:
            raise PreconnectSafetyError("Service requires a repository-owned runtime session.") from None
        value = bind
    if not isinstance(value, Engine):
        raise PreconnectSafetyError("Unrecognized database capability.") from None
    if _legacy_sqlite(value):
        return
    assert_owned_postgres_engine(value)
    if operational:
        require_operational_attestation(OperationScope.PROVISION)
