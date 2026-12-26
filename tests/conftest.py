"""Database fixtures and multi-layer fail-closed PostgreSQL safety guards for pytest."""

from dataclasses import dataclass
from datetime import date
from inspect import unwrap
import ipaddress
import os
from pathlib import Path
import sys
from typing import Any

import psycopg
import psycopg.conninfo
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

# =============================================================================
# Enforcement Layer 1 & Layer 2 — Execute BEFORE ANY `app.*` Import
# =============================================================================

PYTEST_TEST_DB_SENTINEL = "BLOCKED_BY_PYTEST_CONFTEST_GUARD"

DOTENV_TEST_PG_ENV_VARS: tuple[str, ...] = (
    "MIP_TEST_DATABASE_URL",
    "MIP_TEST_APP_DATABASE_URL",
    "MIP_TEST_UPGRADE_DATABASE_URL",
    "MIP_TEST_MIGRATION_DATABASE_URL",
)

PERMANENTLY_DENIED_PG_DATABASES: frozenset[str] = frozenset(
    {
        "mip_platform_upgrade_test",
        "mip_platform_migration_test",
        "mip_platform",
        "mip_platform_test",
    }
)

PERMANENTLY_DENIED_HOST_PG_PORTS: frozenset[int] = frozenset({5432, 5433})

SERVICE_BASED_LIBPQ_KEYS: frozenset[str] = frozenset({"service", "servicefile"})
SERVICE_BASED_LIBPQ_ENV_VARS: tuple[str, ...] = ("PGSERVICE", "PGSERVICEFILE")

_LOOPBACK_HOST_ALIASES: frozenset[str] = frozenset(
    {
        "",
        "127.0.0.1",
        "localhost",
        "localhost.",
        "localhost.localdomain",
        "::1",
        "[::1]",
        "0.0.0.0",
        "host.docker.internal",
        "host.docker.internal.",
    }
)

_PSYCOPG_PYTHON_ONLY_KWARGS: frozenset[str] = frozenset(
    {
        "autocommit",
        "prepare_threshold",
        "context",
        "row_factory",
        "cursor_factory",
    }
)

# Retained references to underlying connectors (never invoked for blocked PG targets;
# exposed as a dict so offline regression tests can verify call_count == 0 via mocks).
_UNDERLYING_PG_CONNECTORS: dict[str, Any] = {
    "engine_connect": Engine.connect,
    "engine_raw_connection": Engine.raw_connection,
    "psycopg_connect": psycopg.connect,
    "psycopg_connection_connect": psycopg.Connection.connect,
    "psycopg_async_connection_connect": psycopg.AsyncConnection.connect,
}


def _neutralize_dotenv_test_pg_env() -> None:
    """Neutralize .env PostgreSQL test URL fallback before Settings() is ever imported.

    Sets a non-empty sentinel on all four MIP_TEST_*_DATABASE_URL variables whenever
    unset or blank (immune to PowerShell 5.1 empty env var deletion) and defaults
    MIP_REQUIRE_POSTGRESQL=0. Never sets DATABASE_URL.
    """
    for var_name in DOTENV_TEST_PG_ENV_VARS:
        if not (os.environ.get(var_name) or "").strip():
            os.environ[var_name] = PYTEST_TEST_DB_SENTINEL
    if not (os.environ.get("MIP_REQUIRE_POSTGRESQL") or "").strip():
        os.environ["MIP_REQUIRE_POSTGRESQL"] = "0"


def _is_loopback_or_local_host(raw_host: str) -> bool:
    host = raw_host.strip().lower().strip("[]")
    if host in _LOOPBACK_HOST_ALIASES or host.startswith("/"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return bool(ip.is_loopback or ip.is_unspecified)
    except ValueError:
        return False


def _split_csv_values(raw_val: Any) -> list[str]:
    if raw_val is None:
        return []
    if isinstance(raw_val, (list, tuple)):
        items: list[str] = []
        for entry in raw_val:
            items.extend(_split_csv_values(entry))
        return items
    text_val = str(raw_val).strip()
    if not text_val:
        return []
    return [part.strip() for part in text_val.split(",")]


def _parse_port_values(raw_port: Any) -> list[int]:
    if raw_port is None:
        return [5432]
    if isinstance(raw_port, int):
        return [raw_port]
    tokens = _split_csv_values(raw_port)
    if not tokens:
        return [5432]
    ports: list[int] = []
    for tok in tokens:
        if tok == "":
            ports.append(5432)
        elif tok.isdigit():
            ports.append(int(tok))
        else:
            raise PermissionError(
                "PERMANENT SAFETY GUARD BLOCKED: Ambiguous or non-numeric PostgreSQL port rejected inside pytest."
            )
    return ports


def _build_pg_denial_error(
    *,
    hosts: list[str],
    hostaddrs: list[str],
    ports: list[int],
    dbname: str,
    has_service_config: bool,
    source_label: str,
) -> PermissionError:
    """Return a credential-free PermissionError for any PostgreSQL connection attempt."""
    safe_db = (dbname or "").strip() or "<unset>"
    safe_hosts = ",".join(h or "<local>" for h in (hosts or hostaddrs or [""]))
    safe_ports = ",".join(str(p) for p in (ports or [5432]))

    if has_service_config:
        return PermissionError(
            "PERMANENT SAFETY GUARD BLOCKED: Service-based PostgreSQL connection configuration "
            f"(service/servicefile/PGSERVICE/PGSERVICEFILE) is prohibited inside pytest (source={source_label})."
        )

    if safe_db.lower() in PERMANENTLY_DENIED_PG_DATABASES:
        return PermissionError(
            "PERMANENT SAFETY GUARD BLOCKED: Connection to protected/incident PostgreSQL database "
            f"'{safe_db}' is permanently prohibited inside pytest (source={source_label})."
        )

    effective_hosts = list(hosts) + list(hostaddrs)
    if not effective_hosts:
        effective_hosts = [""]
    effective_ports = ports or [5432]
    if any(_is_loopback_or_local_host(h) for h in effective_hosts) and any(
        p in PERMANENTLY_DENIED_HOST_PG_PORTS for p in effective_ports
    ):
        return PermissionError(
            "PERMANENT SAFETY GUARD BLOCKED: Connection to host PostgreSQL port 5432/5433 is "
            f"permanently prohibited inside pytest (source={source_label}, host={safe_hosts}, "
            f"port={safe_ports}, dbname={safe_db})."
        )

    return PermissionError(
        "SAFETY GUARD BLOCKED: All live PostgreSQL connections are disabled inside pytest "
        f"(source={source_label}, host={safe_hosts}, port={safe_ports}, dbname={safe_db})."
    )


def _guard_sqlalchemy_engine_connection(engine_obj: Engine, *, method_name: str) -> None:
    """Fail-closed check for SQLAlchemy Engine.connect / Engine.raw_connection."""
    url = getattr(engine_obj, "url", None)
    if url is None:
        return
    backend = (url.get_backend_name() or "").strip().lower()
    drivername = (url.drivername or "").strip().lower()
    if backend == "sqlite":
        return
    if backend not in {"postgresql", "postgres"} and "postgres" not in drivername:
        return

    query_map = {str(k).lower(): v for k, v in dict(url.query).items()}
    has_service = any(
        bool(query_map.get(k)) for k in SERVICE_BASED_LIBPQ_KEYS
    ) or any(bool((os.environ.get(v) or "").strip()) for v in SERVICE_BASED_LIBPQ_ENV_VARS)

    raw_host = query_map.get("host") if "host" in query_map else (url.host or os.environ.get("PGHOST"))
    raw_hostaddr = query_map.get("hostaddr") if "hostaddr" in query_map else os.environ.get("PGHOSTADDR")
    raw_port = query_map.get("port") if "port" in query_map else (url.port if url.port is not None else os.environ.get("PGPORT"))
    raw_db = query_map.get("dbname") if "dbname" in query_map else (url.database or os.environ.get("PGDATABASE") or "")

    hosts = _split_csv_values(raw_host)
    hostaddrs = _split_csv_values(raw_hostaddr)
    ports = _parse_port_values(raw_port)
    dbname = str(raw_db[0] if isinstance(raw_db, (list, tuple)) and raw_db else (raw_db or "")).strip()

    raise _build_pg_denial_error(
        hosts=hosts,
        hostaddrs=hostaddrs,
        ports=ports,
        dbname=dbname,
        has_service_config=has_service,
        source_label=f"sqlalchemy.Engine.{method_name}",
    )


def _guard_psycopg_connection(
    conninfo: Any = "",
    kwargs: dict[str, Any] | None = None,
    *,
    source_label: str,
) -> None:
    """Fail-closed check for psycopg.connect / Connection.connect / AsyncConnection.connect."""
    raw_kwargs = dict(kwargs or {})
    lower_kw_keys = {str(k).lower() for k in raw_kwargs}
    env_service = any(bool((os.environ.get(v) or "").strip()) for v in SERVICE_BASED_LIBPQ_ENV_VARS)
    kw_service = bool(lower_kw_keys & SERVICE_BASED_LIBPQ_KEYS)

    libpq_kwargs = {
        k: v for k, v in raw_kwargs.items() if str(k).lower() not in _PSYCOPG_PYTHON_ONLY_KWARGS
    }
    try:
        parsed = psycopg.conninfo.conninfo_to_dict(conninfo or "", **libpq_kwargs)
    except Exception:
        raise PermissionError(
            "PERMANENT SAFETY GUARD BLOCKED: Ambiguous or unparseable PostgreSQL connection "
            f"parameters rejected inside pytest (source={source_label})."
        ) from None

    # Scrub sensitive parameters immediately so credentials can never appear in errors/tracebacks.
    parsed.pop("password", None)
    parsed.pop("passfile", None)

    has_service = bool(
        env_service
        or kw_service
        or parsed.get("service")
        or parsed.get("servicefile")
    )
    hosts = _split_csv_values(parsed.get("host") or os.environ.get("PGHOST"))
    hostaddrs = _split_csv_values(parsed.get("hostaddr") or os.environ.get("PGHOSTADDR"))
    ports = _parse_port_values(
        parsed.get("port") if parsed.get("port") not in (None, "") else os.environ.get("PGPORT")
    )
    dbname = str(parsed.get("dbname") or os.environ.get("PGDATABASE") or "").strip()

    raise _build_pg_denial_error(
        hosts=hosts,
        hostaddrs=hostaddrs,
        ports=ports,
        dbname=dbname,
        has_service_config=has_service,
        source_label=source_label,
    )


_DO_CONNECT_GUARD_INSTALLED = False


def _sqlalchemy_do_connect_pg_guard(dialect: Any, conn_rec: Any, cargs: list[Any], cparams: dict[str, Any]) -> None:
    """Defense-in-depth SQLAlchemy do_connect guard inspecting merged URL + connect_args."""
    dialect_name = str(getattr(dialect, "name", "") or "").strip().lower()
    if dialect_name == "sqlite":
        return
    if "postgres" not in dialect_name:
        return
    conninfo = cargs[0] if cargs else ""
    _guard_psycopg_connection(
        conninfo,
        dict(cparams or {}),
        source_label="sqlalchemy.Engine.do_connect",
    )


def _install_global_pg_connection_guards() -> None:
    """Idempotently wrap SQLAlchemy Engine and psycopg connection entrypoints."""
    global _DO_CONNECT_GUARD_INSTALLED

    if not _DO_CONNECT_GUARD_INSTALLED:
        event.listen(Engine, "do_connect", _sqlalchemy_do_connect_pg_guard)
        _DO_CONNECT_GUARD_INSTALLED = True

    if not getattr(Engine.connect, "_mip_pg_guard_wrapped", False):
        def _guarded_engine_connect(self: Engine, *args: Any, **kwargs: Any):
            _guard_sqlalchemy_engine_connection(self, method_name="connect")
            return _UNDERLYING_PG_CONNECTORS["engine_connect"](self, *args, **kwargs)

        _guarded_engine_connect._mip_pg_guard_wrapped = True  # type: ignore[attr-defined]
        Engine.connect = _guarded_engine_connect  # type: ignore[method-assign]

    if not getattr(Engine.raw_connection, "_mip_pg_guard_wrapped", False):
        def _guarded_engine_raw_connection(self: Engine, *args: Any, **kwargs: Any):
            _guard_sqlalchemy_engine_connection(self, method_name="raw_connection")
            return _UNDERLYING_PG_CONNECTORS["engine_raw_connection"](self, *args, **kwargs)

        _guarded_engine_raw_connection._mip_pg_guard_wrapped = True  # type: ignore[attr-defined]
        Engine.raw_connection = _guarded_engine_raw_connection  # type: ignore[method-assign]

    if not getattr(psycopg.connect, "_mip_pg_guard_wrapped", False):
        def _guarded_psycopg_connect(conninfo: str = "", *args: Any, **kwargs: Any):
            _guard_psycopg_connection(conninfo, kwargs, source_label="psycopg.connect")
            return _UNDERLYING_PG_CONNECTORS["psycopg_connect"](conninfo, *args, **kwargs)

        _guarded_psycopg_connect._mip_pg_guard_wrapped = True  # type: ignore[attr-defined]
        psycopg.connect = _guarded_psycopg_connect  # type: ignore[assignment]

    if not getattr(psycopg.Connection.connect, "_mip_pg_guard_wrapped", False):
        def _guarded_connection_connect(cls: Any, conninfo: str = "", *args: Any, **kwargs: Any):
            _guard_psycopg_connection(conninfo, kwargs, source_label="psycopg.Connection.connect")
            return _UNDERLYING_PG_CONNECTORS["psycopg_connection_connect"](conninfo, *args, **kwargs)

        _guarded_connection_connect._mip_pg_guard_wrapped = True  # type: ignore[attr-defined]
        psycopg.Connection.connect = classmethod(_guarded_connection_connect)  # type: ignore[assignment]

    if not getattr(psycopg.AsyncConnection.connect, "_mip_pg_guard_wrapped", False):
        async def _guarded_async_connection_connect(cls: Any, conninfo: str = "", *args: Any, **kwargs: Any):
            _guard_psycopg_connection(conninfo, kwargs, source_label="psycopg.AsyncConnection.connect")
            return await _UNDERLYING_PG_CONNECTORS["psycopg_async_connection_connect"](
                conninfo, *args, **kwargs
            )

        _guarded_async_connection_connect._mip_pg_guard_wrapped = True  # type: ignore[attr-defined]
        psycopg.AsyncConnection.connect = classmethod(_guarded_async_connection_connect)  # type: ignore[assignment]


# Execute Layer 1 & Layer 2 IMMEDIATELY before any `app.*` import loads Settings() or app_engine.
_neutralize_dotenv_test_pg_env()
_install_global_pg_connection_guards()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from app.core.db_safety import (  # noqa: E402
    ENV_DESTRUCTIVE_PG_SANDBOX_ID,
    ENV_DESTRUCTIVE_PG_SANDBOX_URL,
    ENV_ENABLE_DESTRUCTIVE_PG_TESTS,
)
from app.core.security import create_access_token  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import engine as app_engine, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Campaign, CampaignWeeklyMetric, DatasetImport, User  # noqa: E402
from app.services.crm_service import provision_controlled_demo_accounts  # noqa: E402


PROTECTED_PG_MARKERS: tuple[str, ...] = (
    "destructive_pg_migration",
    "destructive_pg_fixture",
    "live_pg",
)
DESTRUCTIVE_PG_MARKERS: tuple[str, ...] = (
    "destructive_pg_migration",
    "destructive_pg_fixture",
)

DESTRUCTIVE_PG_FIXTURE_NAMES: frozenset[str] = frozenset(
    {
        "pg_m3_env",
        "pg_m4_env",
        "pg_m5_env",
        "pg_m5_2_env",
        "pg_m5_3_env",
        "pg_m5_4_env",
        "pg_m5_5_env",
        "pg_m6_1a_env",
        "pg_m6_1b_env",
        "pg_m6_1c_env",
        "pg_m6_2_env",
        "pg_m6_3b_sandbox_env",
    }
)


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    """Idempotently confirm Layer 1 & Layer 2 guards at pytest configure time."""
    _neutralize_dotenv_test_pg_env()
    _install_global_pg_connection_guards()


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Reject imported tests and mark tests using protected PostgreSQL fixtures."""
    for item in items:
        if isinstance(item, pytest.Function):
            try:
                defining_module = getattr(unwrap(item.obj), "__module__", None)
            except ValueError:
                defining_module = None  # A malformed decorator chain has no trusted origin.

            # Inherited methods are allowed when defined in the collecting module.
            if defining_module is None or defining_module != getattr(item.module, "__name__", None):
                raise pytest.UsageError(
                    "Test collection safety guard requires Python tests to be defined in "
                    "the collecting module. Import helpers and define tests locally."
                )

        fixture_names = set(getattr(item, "fixturenames", ()))
        if fixture_names & DESTRUCTIVE_PG_FIXTURE_NAMES:
            if item.get_closest_marker("destructive_pg_fixture") is None:
                item.add_marker(pytest.mark.destructive_pg_fixture)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    """Fail-closed pre-setup hook blocking all live/destructive PostgreSQL tests & fixtures.

    Runs with `tryfirst=True` strictly BEFORE pytest sets up any `scope="module"` or
    `scope="function"` fixture. No environment flag and no descriptive marker such as
    `db_safety_guard` may bypass this restriction.
    """
    matched_markers = [
        marker_name
        for marker_name in PROTECTED_PG_MARKERS
        if item.get_closest_marker(marker_name) is not None
    ]
    matched_fixtures = sorted(
        set(getattr(item, "fixturenames", ())) & DESTRUCTIVE_PG_FIXTURE_NAMES
    )
    if matched_markers or matched_fixtures:
        reason_parts: list[str] = []
        if matched_markers:
            reason_parts.append(f"markers={matched_markers}")
        if matched_fixtures:
            reason_parts.append(f"fixtures={matched_fixtures}")
        pytest.fail(
            "SAFETY GUARD BLOCKED (pytest_runtest_setup): "
            f"Live/destructive PostgreSQL test '{item.nodeid}' ({', '.join(reason_parts)}) "
            "is unconditionally disabled inside pytest (no env opt-in allowed; "
            f"references {ENV_ENABLE_DESTRUCTIVE_PG_TESTS}/{ENV_DESTRUCTIVE_PG_SANDBOX_URL}/"
            f"{ENV_DESTRUCTIVE_PG_SANDBOX_ID} cannot override this policy). "
            'Use `-m "not live_pg and not destructive_pg_migration and not destructive_pg_fixture"` '
            "for isolated non-PostgreSQL test runs.",
            pytrace=False,
        )


@dataclass
class TestDatabase:
    engine: Engine
    session: Session


@pytest.fixture(autouse=True)
def reject_test_connection_to_configured_database(monkeypatch):
    def reject_connection(*_args, **_kwargs):
        raise AssertionError(
            "Tests must not connect to the application's configured database. "
            "Use the isolated in-memory test database fixture."
        )

    monkeypatch.setattr(app_engine, "connect", reject_connection)
    monkeypatch.setattr(app_engine, "raw_connection", reject_connection)


def _new_test_engine() -> Engine:
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    if test_engine.url.database not in (None, "", ":memory:"):
        raise AssertionError("The pytest database must be SQLite in-memory.")
    if test_engine.url == app_engine.url:
        raise AssertionError("The pytest database must differ from the app database.")

    @event.listens_for(test_engine, "connect")
    def enable_test_foreign_keys(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return test_engine


def _add_sample_data(session: Session) -> None:
    ds_import = DatasetImport(
        dataset_version="test-v1",
        dataset_name="Synthetic Pytest Campaign Dataset",
        source_file_path="tests/synthetic.csv",
        source_sha256="0" * 64,
        campaign_count=2,
        weekly_row_count=3,
        period_start=date(2025, 1, 1),
        period_end=date(2025, 1, 8),
        is_active=True,
    )
    session.add(ds_import)
    session.flush()
    standard = Campaign(
        dataset_import_id=ds_import.id,
        campaign_id="CAMP_01",
        funnel="TOFU",
        retargeting="Standard",
        audience="Custom",
        creative="Low",
    )
    dynamic = Campaign(
        dataset_import_id=ds_import.id,
        campaign_id="CAMP_02",
        funnel="MOFU",
        retargeting="Dynamic",
        audience="Lookalike_1%",
        creative="High",
    )
    session.add_all([standard, dynamic])
    session.flush()
    session.add_all(
        [
            CampaignWeeklyMetric(
                campaign_id_ref=standard.id,
                record_date=date(2025, 1, 1),
                audience_size=1000,
                ctr=1.0,
                conversions=2,
                roas=2.0,
                spend=100.0,
                derived_revenue=200.0,
            ),
            CampaignWeeklyMetric(
                campaign_id_ref=standard.id,
                record_date=date(2025, 1, 8),
                audience_size=1200,
                ctr=2.0,
                conversions=3,
                roas=1.5,
                spend=200.0,
                derived_revenue=300.0,
            ),
            CampaignWeeklyMetric(
                campaign_id_ref=dynamic.id,
                record_date=date(2025, 1, 1),
                audience_size=900,
                ctr=1.5,
                conversions=0,
                roas=0.0,
                spend=50.0,
                derived_revenue=0.0,
            ),
        ]
    )
    session.commit()


@pytest.fixture
def test_db():
    test_engine = _new_test_engine()
    Base.metadata.create_all(bind=test_engine)
    session = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)()
    _add_sample_data(session)
    provision_controlled_demo_accounts(session, allow_demo_provisioning=True)
    database = TestDatabase(engine=test_engine, session=session)
    try:
        yield database
    finally:
        session.rollback()
        session.close()
        Base.metadata.drop_all(bind=test_engine)
        test_engine.dispose()


@pytest.fixture
def db_session(test_db: TestDatabase) -> Session:
    return test_db.session


@pytest.fixture
def empty_db_session():
    test_engine = _new_test_engine()
    Base.metadata.create_all(bind=test_engine)
    session = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        Base.metadata.drop_all(bind=test_engine)
        test_engine.dispose()


@pytest.fixture
def client(test_db: TestDatabase):
    original_overrides = app.dependency_overrides.copy()

    def override_get_db():
        yield test_db.session

    app.dependency_overrides[get_db] = override_get_db
    analyst = test_db.session.query(User).filter(User.role_code == "MARKETING_ANALYST").first()
    default_headers = {}
    if analyst is not None:
        tok = create_access_token(
            user_id=analyst.id,
            email=analyst.email,
            role_code=analyst.role_code,
        )["access_token"]
        default_headers["Authorization"] = f"Bearer {tok}"

    try:
        with TestClient(app, headers=default_headers) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)


@pytest.fixture
def unauthenticated_client(test_db: TestDatabase):
    original_overrides = app.dependency_overrides.copy()

    def override_get_db():
        yield test_db.session

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)
