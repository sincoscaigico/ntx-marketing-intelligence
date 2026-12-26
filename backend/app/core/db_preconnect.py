"""Offline destination policy and last-mile Psycopg 3 connection validation.

This is a boundary for repository-owned connectors, not a sandbox for arbitrary
Python code. No Docker socket, DNS lookup, settings import or secret IO occurs
here. Operational Docker attestation is deliberately a separate, blocked gate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import os
from types import MappingProxyType, MethodType
from typing import Any, Mapping, NoReturn
from urllib.parse import parse_qsl, urlsplit

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, URL, make_url
from sqlalchemy.pool import QueuePool, NullPool
from weakref import WeakKeyDictionary, ref
from app.core.db_diagnostics import secret_free_errors


class PreconnectSafetyError(PermissionError):
    """Credential-free refusal before opening a database socket."""


class OperationScope(str, Enum):
    RUNTIME = "runtime"
    MIGRATION = "migration"
    BACKUP = "backup"
    RESTORE = "restore"
    PROVISION = "provision"


_NONROUTING = frozenset({
    "sslmode", "sslrootcert", "sslcert", "sslkey", "sslcrl", "sslcrldir",
    "connect_timeout", "application_name", "channel_binding",
})
_IDENTITY = frozenset({"host", "port", "dbname", "user", "password"})
_TLS_RANK = {"disable": 0, "allow": 0, "prefer": 0, "require": 1,
             "verify-ca": 2, "verify-full": 3}
# These are server/image metadata, not libpq client options. Every other PG*
# name (including empty values and future unknown options) is rejected.
_SERVER_ENV = frozenset({"PGDATA", "PG_MAJOR", "PG_VERSION", "PG_SHA256"})
_PLACEHOLDERS = frozenset({"password", "secret", "admin", "postgres", "test",
                           "example", "placeholder", "changeme", "mip@2026"})


def _deny(reason: str) -> NoReturn:
    # Never interpolate caller values, option names, URLs or driver exceptions.
    raise PreconnectSafetyError("Database pre-connect blocked: " + reason) from None


def _method_token(obj, name):
    """Compare binding identity without retaining request Session/Engine objects."""
    value = getattr(obj, name)
    return (value.__func__, id(value.__self__)) if isinstance(value, MethodType) else (value, None)


def _scope(scope: OperationScope | str) -> OperationScope:
    try:
        return OperationScope(scope)
    except (ValueError, TypeError):
        _deny("unsupported operation scope.")


def validate_libpq_environment(
    env: Mapping[str, str] | None = None,
    *,
    generated_passfile: str | None = None,
) -> None:
    """Reject all client PG* settings; allow only an exact tool-owned passfile.

    generated_passfile is for the internal subprocess builder only, never for
    application URL validation. Does not mutate the mapping or print values.
    """
    source = os.environ if env is None else env
    for name, value in source.items():
        upper = name.upper()
        if not upper.startswith("PG") or upper in _SERVER_ENV:
            continue
        if (name == "PGPASSFILE" and generated_passfile is not None
                and value == generated_passfile and bool(generated_passfile)):
            continue
        _deny("libpq client environment overrides are forbidden.")


def validate_subprocess_environment(
    base_env: Mapping[str, str], *, generated_passfile: str | None = None,
) -> dict[str, str]:
    """Validate the complete child environment, not just its delta."""
    from app.core.db_operation_plan import child_environment

    if generated_passfile is None:
        # Before passfile creation, accept only a complete worker environment.
        # The fixed path is validation-only and is never created or exported.
        result = child_environment(base_env, passfile="C:/mip-worker/validation-only.pgpass")
        result.pop("PGPASSFILE")
        return result
    return child_environment(base_env, passfile=generated_passfile)


def _validate_options(options: Mapping[str, Any], *, minimum_tls: str) -> None:
    if minimum_tls not in _TLS_RANK:
        _deny("unsupported TLS policy.")
    for key, value in options.items():
        if key not in _NONROUTING or not isinstance(value, (str, int)) or isinstance(value, bool):
            _deny("unsupported or routing connection option.")
        if not str(value) or len(str(value)) > 4096 or any(c in str(value) for c in "\x00\r\n"):
            _deny("invalid connection option value.")
        if key == "sslmode" and value not in _TLS_RANK:
            _deny("unsupported TLS mode.")
        if key == "channel_binding" and value not in {"disable", "prefer", "require"}:
            _deny("unsupported channel binding mode.")
        if key == "connect_timeout" and (not str(value).isdigit() or not 1 <= int(value) <= 300):
            _deny("connect timeout must be between 1 and 300 seconds.")
        if key == "application_name" and (len(str(value)) > 63 or not str(value).isascii()):
            _deny("unsupported application name.")
    mode = options.get("sslmode", "prefer")
    if _TLS_RANK.get(mode, -1) < _TLS_RANK[minimum_tls]:
        _deny("connection options would weaken the required TLS policy.")


@dataclass(frozen=True, repr=False)
class ValidatedDestination:
    """Contains credentials; intentionally has no field-bearing repr."""

    url: URL = field(repr=False)
    scope: OperationScope
    minimum_tls: str

    def __repr__(self) -> str:
        return "ValidatedDestination(<redacted>)"


@secret_free_errors(PreconnectSafetyError)
def validate_destination(
    database_url: str | URL | None,
    *,
    scope: OperationScope | str = OperationScope.RUNTIME,
    env: Mapping[str, str] | None = None,
    minimum_tls: str = "prefer",
) -> ValidatedDestination:
    """Fixed isolated policy: postgres:5432/mip_platform with a scope-bound role.

    No URI aliases or driver rewrites. Host, role, database and port must all be
    explicit. Migration uses mip_migration_owner; runtime uses mip_app_user.
    Operational backup/restore/provision require a separate future attestation
    path and cannot be enabled by merely supplying a plausible URL.
    """
    operation = _scope(scope)
    validate_libpq_environment(env)
    if not isinstance(database_url, (str, URL)) or not database_url:
        _deny("an explicit database URL is required.")
    try:
        if isinstance(database_url, str):
            if not database_url.strip() or database_url != database_url.strip():
                _deny("an explicit canonical database URL is required.")
            parts = urlsplit(database_url)
            if parts.fragment:
                _deny("URL fragments are forbidden.")
            pairs = parse_qsl(parts.query, keep_blank_values=True, strict_parsing=True,
                              encoding="utf-8", errors="strict")
            keys = [key for key, _value in pairs]
            if len(keys) != len(set(keys)):
                _deny("duplicate URL query options are forbidden.")
            # SQLAlchemy drops empty query values while normalizing URLs.
            # Validate the raw decoded pairs first so sslmode= cannot disappear.
            _validate_options(dict(pairs), minimum_tls=minimum_tls)
        parsed = make_url(database_url)
        port = parsed.port
    except PreconnectSafetyError:
        raise
    except Exception:
        _deny("invalid database URL syntax.")
    if parsed.drivername != "postgresql+psycopg":
        _deny("exact PostgreSQL Psycopg 3 driver is required.")
    expected_role = "mip_app_user" if operation == OperationScope.RUNTIME else "mip_migration_owner"
    if parsed.host != "postgres" or port != 5432:
        _deny("expected isolated service host postgres and explicit port 5432.")
    if parsed.database != "mip_platform" or parsed.username != expected_role:
        _deny("unexpected database or operation role.")
    password = parsed.password
    if (not isinstance(password, str) or not password.strip()
            or password.lower() in _PLACEHOLDERS
            or password.lower().startswith(("change_me", "changeme", "placeholder", "your_", "<"))
            or any(c in password for c in "\x00\r\n")):
        _deny("explicit non-template credentials are required.")
    _validate_options(parsed.query, minimum_tls=minimum_tls)
    if operation in {OperationScope.BACKUP, OperationScope.RESTORE, OperationScope.PROVISION}:
        require_operational_attestation(operation)
    return ValidatedDestination(parsed, operation, minimum_tls)


def require_operational_attestation(scope: OperationScope | str) -> None:
    """No dictionary, snapshot or already-open connection can authorize an operation.

    B3-A defines the evidence contract separately. An authenticated external
    collector and a destination-pinning runner must be implemented/reviewed
    before this gate can be opened. Intentionally no boolean bypass argument.
    """
    _scope(scope)
    _deny("operational Docker attestation and destination pinning are not implemented.")


def reject_supplied_connection(connection: object) -> None:
    if connection is not None:
        _deny("supplied connections are unverified; use the owned connection factory.")


def merge_connect_args(
    target: ValidatedDestination, connect_args: Mapping[str, Any] | None,
) -> dict[str, Any]:
    extra = dict(connect_args or {})
    # Only a fixed, repository-owned startup setting is supported. URL options
    # can never supply arbitrary PostgreSQL -c settings/search_path/role.
    startup = extra.pop("options", None)
    if startup is not None and startup != "-c timezone=UTC":
        _deny("unapproved session startup options.")
    if set(extra) & set(target.url.query):
        _deny("duplicate URL and driver options are forbidden.")
    combined = {**target.url.query, **extra}
    _validate_options(combined, minimum_tls="prefer")
    from app.core.db_tls_policy import resolve_trusted_tls_policy

    effective = resolve_trusted_tls_policy().merge(combined, minimum=target.minimum_tls)
    # Query options are retained in the URL. Only identical policy-owned TLS
    # values may overlap; user-supplied duplicates were rejected above.
    extra.update({k: v for k, v in effective.items() if k not in target.url.query})
    if startup is not None:
        extra["options"] = startup
    return extra


@secret_free_errors(PreconnectSafetyError)
def validate_driver_parameters(
    target: ValidatedDestination, args: tuple[Any, ...] | list[Any],
    parameters: Mapping[str, Any], *, expected: Mapping[str, Any],
) -> dict[str, Any]:
    """Last check of actual SQLAlchemy/Psycopg arguments before the connector.

    Reject positional DSNs, added keys, removed values and altered parameters.
    SQLAlchemy's own adapter context is allowed only by object identity against
    the dialect-generated baseline; callers cannot inject connection factories.
    """
    validate_libpq_environment()
    if args or set(parameters) != set(expected):
        _deny("unexpected effective driver arguments.")
    for name, value in parameters.items():
        baseline = expected[name]
        if name == "context":
            same = value is baseline
        else:
            same = type(value) is type(baseline) and value == baseline
        if not same:
            _deny("effective driver arguments differ from the validated target.")
    if (parameters.get("host") != target.url.host
            or parameters.get("user") != target.url.username
            or str(parameters.get("port")) != str(target.url.port)
            or parameters.get("dbname") != target.url.database
            or parameters.get("password") != target.url.password):
        _deny("effective destination or credentials differ from the validated URL.")
    _validate_options({key: value for key, value in parameters.items()
                       if key in _NONROUTING and value != ""},
                      minimum_tls=target.minimum_tls)
    # Validate libpq's interpretation offline too; do not use its environment
    # defaults, DSN expansion or implicit password/service files.
    import psycopg.conninfo

    libpq = {k: v for k, v in parameters.items() if k != "context"}
    allowed = _IDENTITY | _NONROUTING | {"options", "gssencmode", "sslpassword"}
    if set(libpq) - allowed:
        _deny("unknown effective libpq field.")
    for key, value in libpq.items():
        if (type(value) not in (str, int) or len(str(value)) > 4096
                or any(c in str(value) for c in "\x00\r\n")):
            _deny("invalid effective libpq value.")
    if libpq.get("options", "-c timezone=UTC") != "-c timezone=UTC":
        _deny("unapproved effective startup options.")
    if libpq.get("gssencmode") != "disable" or libpq.get("sslpassword") != "":
        _deny("unapproved authentication defaults.")
    try:
        serialized = psycopg.conninfo.make_conninfo(**libpq)
        decoded = psycopg.conninfo.conninfo_to_dict(serialized)
    except Exception:
        _deny("unsupported effective libpq options.")
    if decoded != {k: str(v) for k, v in libpq.items()}:
        _deny("libpq destination interpretation mismatch.")
    return dict(parameters)


class _GuardedPsycopgModule:
    """Engine-local last-mile validation, behind the owned pool creator."""

    def __init__(self, target: ValidatedDestination):
        import psycopg

        self._module = psycopg
        self._target = target
        self._expected: Mapping[str, Any] | None = None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._module, name)

    @secret_free_errors(PreconnectSafetyError)
    def connect(self, *args: Any, **kwargs: Any) -> Any:
        if self._expected is None:
            _deny("driver baseline is not initialized.")
        params = validate_driver_parameters(self._target, args, kwargs, expected=self._expected)
        try:
            return self._module.connect(**params)
        except Exception:
            raise PreconnectSafetyError("Database connector failed; details withheld.") from None


def assert_owned_postgres_engine(engine: object) -> None:
    """Reject raw engines/already-open connections at identity-probe boundaries."""
    if type(engine) is not _OwnedEngine or engine not in _ENGINE_SEALS:
        _deny("identity probes require a repository-owned guarded PostgreSQL engine.")
    _ENGINE_SEALS[engine].check()
    module = engine.dialect.dbapi
    validate_destination(engine.url, scope=module._target.scope)
    if module._expected is None:
        _deny("driver baseline is not initialized.")
    # Recheck current process policy without opening a connection.
    validate_driver_parameters(module._target, (), module._expected, expected=module._expected)


_ENGINE_SEALS: WeakKeyDictionary = WeakKeyDictionary()


class _AcquisitionSeal:
    """Detect supported-API mutations before any pool callback/creator runs.

    This is an ownership invariant, not a sandbox for hostile Python that can
    replace methods or mutate these private registries. Operational raw-engine
    distribution remains forbidden pending a separate worker capability.
    """

    def __init__(self, engine):
        self.engine = ref(engine)
        self.pool = engine.pool
        self.dialect = engine.dialect
        self.module = engine.dialect.dbapi
        self.creator = self.pool._creator
        self.invoke = self.pool._invoke_creator
        self.connect_method = self.dialect.connect
        self.engine_methods = tuple(_method_token(engine, n) for n in ("connect", "raw_connection", "begin"))
        self.pool_methods = tuple(_method_token(self.pool, n) for n in ("connect", "_do_get", "_create_connection"))
        for name in ("connect", "first_connect", "checkout", "reset", "checkin"):
            if getattr(getattr(self.pool.dispatch, name), "parent_listeners", ()):
                _deny("class-level pool acquisition callbacks are not owned.")
        self.events = self._events()

    def _events(self):
        return tuple((name, tuple(getattr(self.pool.dispatch, name)))
                     for name in ("connect", "first_connect", "checkout", "reset", "checkin"))

    def check(self):
        e = self.engine()
        if (e is None or e.pool is not self.pool or e.dialect is not self.dialect
                or self.dialect.dbapi is not self.module
                or self.pool._creator is not self.creator
                or self.pool._invoke_creator is not self.invoke
                or self.dialect.connect != self.connect_method
                or tuple(_method_token(e, n) for n in ("connect", "raw_connection", "begin")) != self.engine_methods
                or tuple(_method_token(self.pool, n) for n in ("connect", "_do_get", "_create_connection")) != self.pool_methods
                or tuple(self.dialect.dispatch.do_connect)
                or self._events() != self.events):
            _deny("owned engine acquisition boundary was modified.")


class _OwnedPoolMixin:
    _seal = None

    def connect(self):
        if self._seal is None:
            _deny("pool ownership is not initialized.")
        self._seal.check()
        return super().connect()


class _OwnedQueuePool(_OwnedPoolMixin, QueuePool):
    pass


class _OwnedNullPool(_OwnedPoolMixin, NullPool):
    pass


class _OwnedEngine(Engine):
    def raw_connection(self):
        assert_owned_postgres_engine(self)
        return super().raw_connection()

    def connect(self):
        assert_owned_postgres_engine(self)
        return super().connect()


@secret_free_errors(PreconnectSafetyError)
def create_guarded_engine(
    database_url: str | URL | None, *, scope: OperationScope | str = OperationScope.RUNTIME,
    connect_args: Mapping[str, Any] | None = None, minimum_tls: str = "prefer",
    **engine_options: Any,
) -> Engine:
    # No caller-owned creator, module, dialect, pool, plugins or async creator.
    supported = {"poolclass", "pool_pre_ping", "pool_size", "max_overflow", "pool_timeout",
                 "pool_recycle", "future"}
    if set(engine_options) - supported:
        _deny("custom connection factories or unsupported engine options are forbidden.")
    if "poolclass" in engine_options:
        if engine_options["poolclass"] is not NullPool:
            _deny("unapproved connection pool factory.")
        engine_options["poolclass"] = _OwnedNullPool
    else:
        engine_options["poolclass"] = _OwnedQueuePool
    parsed_target = validate_destination(database_url, scope=scope)
    target = ValidatedDestination(parsed_target.url, parsed_target.scope, minimum_tls)
    extra = merge_connect_args(target, connect_args)
    extra["gssencmode"] = "disable"  # Enforced TLS must not be superseded by GSS encryption.
    extra["sslpassword"] = ""
    module = _GuardedPsycopgModule(target)
    ownership = {}

    def owned_creator(connection_record=None):
        # SQLAlchemy's default creator dispatches do_connect and accepts a
        # listener-returned connection. Never invoke that dispatcher. The real
        # SQLAlchemy pool calls this repository-owned creator instead; even a
        # listener registered after a seal check cannot replace this result.
        seal = ownership.get("seal")
        if seal is None or module._expected is None:
            _deny("owned creator is not initialized.")
        seal.check()
        return module.connect(**module._expected)

    base = create_engine(target.url, module=module, connect_args=extra,
                         creator=owned_creator, hide_parameters=True, **engine_options)
    engine = _OwnedEngine(base.pool, base.dialect, base.url, hide_parameters=True)
    try:
        args, baseline = engine.dialect.create_connect_args(target.url)
        if args:
            _deny("positional dialect connection arguments are forbidden.")
        baseline.update(extra)
        module._expected = MappingProxyType(dict(baseline))
        validate_driver_parameters(target, (), baseline, expected=module._expected)
        seal = _AcquisitionSeal(engine)
        ownership["seal"] = seal
        _ENGINE_SEALS[engine] = seal
        engine.pool._seal = seal
        seal.check()
    except BaseException:
        engine.dispose()
        raise
    return engine


@secret_free_errors(PreconnectSafetyError)
def connect_psycopg(
    database_url: str | URL | None, *, scope: OperationScope | str = OperationScope.RUNTIME,
    minimum_tls: str = "prefer", **connect_args: Any,
) -> Any:
    import psycopg

    parsed_target = validate_destination(database_url, scope=scope)
    target = ValidatedDestination(parsed_target.url, parsed_target.scope, minimum_tls)
    extra = merge_connect_args(target, connect_args)
    params = target.url.translate_connect_args(username="user", database="dbname")
    params.update(target.url.query)
    params.update(extra)
    params["gssencmode"] = "disable"
    params["sslpassword"] = ""
    validated = validate_driver_parameters(target, (), params, expected=params)
    try:
        return psycopg.connect(**validated)
    except Exception:
        raise PreconnectSafetyError("Database connector failed; details withheld.") from None


@secret_free_errors(PreconnectSafetyError)
async def connect_psycopg_async(
    database_url: str | URL | None, *, scope: OperationScope | str = OperationScope.RUNTIME,
    minimum_tls: str = "prefer", **connect_args: Any,
) -> Any:
    import psycopg

    parsed_target = validate_destination(database_url, scope=scope)
    target = ValidatedDestination(parsed_target.url, parsed_target.scope, minimum_tls)
    extra = merge_connect_args(target, connect_args)
    params = target.url.translate_connect_args(username="user", database="dbname")
    params.update(target.url.query)
    params.update(extra)
    params["gssencmode"] = "disable"
    params["sslpassword"] = ""
    validated = validate_driver_parameters(target, (), params, expected=params)
    try:
        return await psycopg.AsyncConnection.connect(**validated)
    except Exception:
        raise PreconnectSafetyError("Database connector failed; details withheld.") from None
