"""B3-A synthetic-only security tests: never request a DB/client fixture."""

from __future__ import annotations

import ast
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import psycopg
import pytest
from sqlalchemy.engine import make_url

from app.core.db_preconnect import (
    OperationScope, PreconnectSafetyError, connect_psycopg, connect_psycopg_async,
    create_guarded_engine, merge_connect_args, reject_supplied_connection,
    require_operational_attestation, validate_destination, validate_driver_parameters,
    validate_libpq_environment, validate_subprocess_environment,
)
from app.core.db_target_evidence import (
    DockerInspectionSnapshot, DockerTargetExpectation, assess_docker_snapshot,
)

URL = "postgresql+psycopg://mip_app_user:Synthetic_B3A_Only_47@postgres:5432/mip_platform"
MIGRATION = URL.replace("mip_app_user", "mip_migration_owner")
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def connector_spies(monkeypatch):
    # Values are synthetic; never scrub the actual process environment to pass.
    # The offline runner refuses pre-existing PG* variables before pytest starts.
    sync = MagicMock(name="psycopg_sync_connector", return_value=object())
    connection = MagicMock(name="psycopg_class_connector", return_value=object())
    asynchronous = AsyncMock(name="psycopg_async_connector", return_value=object())
    monkeypatch.setattr(psycopg, "connect", sync)
    monkeypatch.setattr(psycopg.Connection, "connect", connection)
    monkeypatch.setattr(psycopg.AsyncConnection, "connect", asynchronous)
    expected = SimpleNamespace(sync=0, connection=0, asynchronous=0)
    yield SimpleNamespace(sync=sync, connection=connection, asynchronous=asynchronous, expected=expected)
    assert sync.call_count == expected.sync
    assert connection.call_count == expected.connection
    assert asynchronous.call_count == expected.asynchronous


def test_explicit_configuration_and_percent_encoded_credentials():
    assert validate_destination(URL, env={}).url.host == "postgres"
    assert validate_destination(MIGRATION, scope="migration", env={}).url.username == "mip_migration_owner"
    encoded = URL.replace("Synthetic_B3A_Only_47", "Synthetic%40B3A%3A%25")
    assert validate_destination(encoded, env={}).url.password == "Synthetic@B3A:%"
    assert "Synthetic" not in repr(validate_destination(encoded, env={}))


INVALID_URLS = [
    None, "", " ", "sqlite:///:memory:", "not a URL",
    URL.replace("postgresql+psycopg", "postgresql+psycopg2"),
    URL.replace("postgresql+psycopg", "postgresql"),
    URL.replace("postgresql+psycopg", "mysql+pymysql"),
    URL.replace("@postgres:", "@localhost:"),
    URL.replace("@postgres:", "@127.0.0.1:"),
    URL.replace("@postgres:5432", "@127.0.0.1:5433"),
    URL.replace("@postgres:", "@host.docker.internal:"),
    URL.replace("@postgres:", "@other-container:"),
    URL.replace("@postgres:", "@postgres.:"),
    URL.replace(":5432/", ":5433/"), URL.replace(":5432/", "/"),
    URL.replace("mip_platform", "mip_platform_upgrade_test"),
    URL.replace("mip_platform", "mip_platform_migration_test"),
    URL.replace("mip_platform", "mip_platform_test"),
    URL.replace("mip_platform", "unknown"),
    URL.replace("mip_app_user", "postgres"), MIGRATION,
    URL.replace("Synthetic_B3A_Only_47", "CHANGE_ME_DEV_PASSWORD"),
    URL.replace("Synthetic_B3A_Only_47", ""),
    URL + "#ignored", URL + "?sslmode=prefer&sslmode=prefer",
    URL + "?sslmode=require&sslmode=disable", URL + "?%73slmode=require&sslmode=disable",
    URL + "?sslmode", URL + "?sslmode=", URL + "?hostaddr=127.0.0.1",
    URL + "?dbname=mip_platform_upgrade_test", URL + "?database=other",
    URL + "?user=postgres", URL + "?password=Override_Synthetic_Only",
    URL + "?port=5433", URL + "?host=localhost", URL + "?%68ost=localhost",
    URL + "?service=unsafe", URL + "?servicefile=unsafe",
    URL + "?target_session_attrs=any", URL + "?load_balance_hosts=random",
    URL + "?options=-c%20role%3Dpostgres", URL + "?sslmode=unknown",
    URL + "?arbitrary_option=value", URL + "?connect_timeout=0",
    URL + "?connect_timeout=999999", URL + "?async_creator_fn=evil",
    URL.replace("postgres:5432", "postgres,other:5432"),
    URL.replace("mip_app_user", "mip_app_user%20"),
]


@pytest.mark.parametrize("url", INVALID_URLS)
def test_invalid_url_rejected_before_any_connector(url):
    for method in (validate_destination, create_guarded_engine, connect_psycopg):
        with pytest.raises(PreconnectSafetyError) as caught:
            method(url)
        message = str(caught.value)
        assert "Synthetic_B3A" not in message and "://" not in message
    coroutine = connect_psycopg_async(url)
    with pytest.raises(PreconnectSafetyError):
        coroutine.send(None)


@pytest.mark.parametrize("key", [
    "host", "hostaddr", "port", "dbname", "database", "user", "password", "service",
    "servicefile", "target_session_attrs", "load_balance_hosts", "options", "passfile",
    "replication", "gssencmode", "client_encoding", "context", "cursor_factory",
    "row_factory", "prepare_threshold", "async_creator_fn", "unknown",
])
def test_unapproved_connect_args_cannot_reach_connector(key):
    with pytest.raises(PreconnectSafetyError):
        create_guarded_engine(URL, connect_args={key: "unsafe"})
    with pytest.raises(PreconnectSafetyError):
        connect_psycopg(URL, **{key: "unsafe"})


@pytest.mark.parametrize("key", [
    "PGHOST", "PGHOSTADDR", "PGPORT", "PGDATABASE", "PGUSER", "PGPASSWORD", "PGPASSFILE",
    "PGSERVICE", "PGSERVICEFILE", "PGSYSCONFDIR", "PGOPTIONS", "PGSSLMODE", "PGSSLROOTCERT",
    "PGSSLKEY", "PGSSLCERT", "PGSSLCRL", "PGSSLCRLDIR", "PGTARGETSESSIONATTRS",
    "PGCONNECT_TIMEOUT", "PGAPPNAME", "PGCHANNELBINDING", "PGGSSENCMODE", "PGREQUIREAUTH",
    "PGSSLNEGOTIATION", "PGSSLMAXPROTOCOLVERSION", "PGSSLMINPROTOCOLVERSION",
    "PGLOADBALANCEHOSTS", "PGSSLCERTMODE", "PGOAUTHISSUER", "PGFUTUREUNREVIEWED",
])
@pytest.mark.parametrize("value", ["Synthetic_Environment_Value", ""])
def test_libpq_environment_rejected_and_restored(monkeypatch, key, value):
    with monkeypatch.context() as patch:
        patch.setenv(key, value)
        with pytest.raises(PreconnectSafetyError) as caught:
            create_guarded_engine(URL)
        assert value not in str(caught.value) if value else True
    validate_destination(URL)


def test_server_variables_and_subprocess_environment_policy():
    env = {"PGDATA": "/synthetic/pgdata", "PG_MAJOR": "16", "PATH": "synthetic"}
    validate_libpq_environment(env)
    assert validate_subprocess_environment(env) == env
    merged = {**env, "PGHOSTADDR": "127.0.0.1"}
    with pytest.raises(PreconnectSafetyError):
        validate_subprocess_environment(merged)
    owned = {**env, "PGPASSFILE": "/synthetic/tool-owned.pgpass"}
    assert validate_subprocess_environment(owned, generated_passfile=owned["PGPASSFILE"]) == owned
    with pytest.raises(PreconnectSafetyError):
        validate_subprocess_environment(owned, generated_passfile="/different")


@pytest.mark.parametrize("key", ["creator", "async_creator", "module", "pool", "plugins", "dialect", "connection"])
def test_custom_connection_factories_rejected(key):
    callback = MagicMock(name="untrusted_creator")
    with pytest.raises(PreconnectSafetyError):
        create_guarded_engine(URL, **{key: callback})
    callback.assert_not_called()


def test_last_mile_rejects_late_driver_overrides_and_environment(monkeypatch):
    engine = create_guarded_engine(URL, connect_args={"options": "-c timezone=UTC"})
    try:
        args, baseline = engine.dialect.create_connect_args(engine.url)
        baseline.update(options="-c timezone=UTC", gssencmode="disable")
        for key, value in {
            "host": "localhost", "port": 5433, "user": "postgres", "dbname": "mip_platform_upgrade_test",
            "hostaddr": "127.0.0.1", "service": "unsafe", "password": "Altered_Synthetic_Only",
            "sslmode": "disable", "options": "-c role=postgres", "context": object(),
        }.items():
            with pytest.raises(PreconnectSafetyError):
                engine.dialect.dbapi.connect(**{**baseline, key: value})
        with pytest.raises(PreconnectSafetyError):
            engine.dialect.dbapi.connect("host=localhost", **baseline)
        with monkeypatch.context() as patch:
            patch.setenv("PGHOST", "late_override")
            with pytest.raises(PreconnectSafetyError):
                engine.dialect.dbapi.connect(*args, **baseline)
    finally:
        engine.dispose()


def test_valid_final_parameters_reach_only_mock_connector(connector_spies):
    engine = create_guarded_engine(URL)
    try:
        args, params = engine.dialect.create_connect_args(engine.url)
        params["gssencmode"] = "disable"
        result = engine.dialect.dbapi.connect(*args, **params)
        assert result is connector_spies.sync.return_value
        connector_spies.expected.sync = 1
    finally:
        engine.dispose()


def test_valid_direct_sync_and_async_adapters_reach_only_mocks(connector_spies):
    assert connect_psycopg(URL) is connector_spies.sync.return_value
    connector_spies.expected.sync = 1
    coroutine = connect_psycopg_async(URL)
    with pytest.raises(StopIteration) as result:
        coroutine.send(None)
    assert result.value.value is connector_spies.asynchronous.return_value
    connector_spies.expected.asynchronous = 1


def test_tls_cannot_be_weakened_or_ambiguously_merged():
    target = validate_destination(URL + "?sslmode=verify-full", minimum_tls="verify-full", env={})
    with pytest.raises(PreconnectSafetyError):
        merge_connect_args(target, {"sslmode": "disable"})
    with pytest.raises(PreconnectSafetyError):
        validate_destination(URL + "?sslmode=prefer", minimum_tls="require", env={})
    with pytest.raises(PreconnectSafetyError):
        validate_destination(URL, minimum_tls="verify-full", env={})
    validate_destination(URL + "?sslmode=require", minimum_tls="require", env={})


def test_tls_policy_is_applied_after_approved_driver_arguments_are_merged():
    # Legitimate MIP_DB_SSLMODE settings arrive via connect_args, not always URL.
    for sslmode in ("require", "verify-ca", "verify-full"):
        engine = create_guarded_engine(URL, minimum_tls="require", connect_args={"sslmode": sslmode})
        engine.dispose()
    for sslmode in ("disable", "allow", "prefer"):
        with pytest.raises(PreconnectSafetyError):
            create_guarded_engine(URL, minimum_tls="require", connect_args={"sslmode": sslmode})
    with pytest.raises(PreconnectSafetyError):
        create_guarded_engine(URL, minimum_tls="require")


def test_direct_and_late_connections_cannot_ignore_process_tls_policy(monkeypatch):
    engine = create_guarded_engine(URL)
    args, baseline = engine.dialect.create_connect_args(engine.url)
    baseline["gssencmode"] = "disable"
    try:
        with monkeypatch.context() as patch:
            patch.setenv("MIP_DB_REQUIRE_TLS", "true")
            patch.setenv("MIP_DB_SSLMODE", "require")
            for connector in (create_guarded_engine, connect_psycopg):
                with pytest.raises(PreconnectSafetyError):
                    connector(URL)
            with pytest.raises(PreconnectSafetyError):
                engine.dialect.dbapi.connect(*args, **baseline)
            secure = create_guarded_engine(URL, connect_args={"sslmode": "require"})
            secure.dispose()
    finally:
        engine.dispose()


def test_programmatic_alembic_connection_and_bad_scope_rejected():
    supplied = MagicMock(name="already_open_connection")
    with pytest.raises(PreconnectSafetyError):
        reject_supplied_connection(supplied)
    supplied.execute.assert_not_called()
    with pytest.raises(PreconnectSafetyError):
        validate_destination(URL, scope="unapproved_operation")
    tree = ast.parse((ROOT / "backend/alembic/env.py").read_text(encoding="utf-8"))
    online = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run_migrations_online")
    assert isinstance(online.body[1], ast.Expr)
    assert online.body[1].value.func.id == "reject_supplied_connection"


def test_migration_resolver_and_runtime_settings_fail_closed(monkeypatch):
    from app.core.config import Settings
    from app.core.migration_config import resolve_migration_database_url

    with monkeypatch.context() as patch:
        patch.delenv("DATABASE_URL", raising=False)
        patch.delenv("DATABASE_URL_FILE", raising=False)
        with pytest.raises(RuntimeError):
            Settings(_env_file=None, database_url=None, database_url_file=None,
                     mip_require_postgresql=True).effective_database_url
    target = resolve_migration_database_url(app_env="production", env={"MIP_MIGRATION_DATABASE_URL": MIGRATION})
    assert target.username == "mip_migration_owner"
    for raw in (URL, MIGRATION + "?hostaddr=127.0.0.1", MIGRATION + "?sslmode=prefer&sslmode=prefer"):
        with pytest.raises(PreconnectSafetyError):
            resolve_migration_database_url(app_env="production", env={"MIP_MIGRATION_DATABASE_URL": raw})
    with pytest.raises(RuntimeError):
        resolve_migration_database_url(app_env="testing", env={}, fallback_url=MIGRATION)


def test_generic_runtime_parser_does_not_rewrite_unsupported_drivers():
    from app.core.config import validate_runtime_database_url

    for driver in ("postgresql+psycopg2", "postgresql", "postgres"):
        with pytest.raises(ValueError):
            validate_runtime_database_url(URL.replace("postgresql+psycopg", driver))


def _evidence():
    expectation = DockerTargetExpectation(engine_id="synthetic-engine", network_id="a" * 64,
                                          image_id="sha256:" + "b" * 64)
    snapshot = DockerInspectionSnapshot(
        context=expectation.context, engine_id=expectation.engine_id, engine_version="29.10.1",
        project=expectation.project, container_id=expectation.container_id, service="postgres",
        image_tag="postgres:16.16", image_id="sha256:" + "b" * 64, running=True, healthy=True,
        network_name=expectation.network_name, network_id=expectation.network_id,
        network_project=expectation.project, network_internal=True, container_ip="172.30.0.2",
        resolved_service_ips=("172.30.0.2",), service_dns="postgres", network_aliases=("postgres",),
        volume_name=expectation.volume_name, volume_project=expectation.project,
        data_mount_type="volume", data_mount_destination="/var/lib/postgresql/data",
        bootstrap_secret_readonly=True, published_ports=(), expected_host="postgres", expected_port=5432,
    )
    return snapshot, expectation


@pytest.mark.parametrize("field,value", [
    ("context", "other"), ("engine_id", "other"), ("project", "mip_sandbox_e4_20261202"),
    ("container_id", "c" * 64), ("service", "backend"), ("image_tag", "postgres:latest"),
    ("image_id", "invalid"), ("image_id", "sha256:" + "c" * 64),
    ("running", False), ("healthy", False),
    ("network_name", "other"), ("network_id", "d" * 64), ("network_internal", False),
    ("network_project", "other"), ("volume_name", "other"), ("volume_project", "other"),
    ("data_mount_type", "bind"), ("data_mount_destination", "/wrong"),
    ("published_ports", ("127.0.0.1:5433",)), ("bootstrap_secret_readonly", False),
    ("container_ip", "127.0.0.1"), ("resolved_service_ips", ("172.30.0.3",)),
    ("network_aliases", ()), ("expected_port", 5433), ("expected_host", "localhost"),
])
def test_wrong_docker_metadata_rejected(field, value):
    snapshot, expectation = _evidence()
    with pytest.raises(PreconnectSafetyError):
        assess_docker_snapshot(replace(snapshot, **{field: value}), expectation, scope="provision")


def test_snapshot_consistency_is_not_trusted_authorization():
    snapshot, expectation = _evidence()
    assessment = assess_docker_snapshot(snapshot, expectation, scope="provision")
    assert assessment.independently_verified is False
    for untrusted in (asdict(snapshot), object()):
        with pytest.raises(PreconnectSafetyError):
            assess_docker_snapshot(untrusted, expectation, scope="provision")
    with pytest.raises(PreconnectSafetyError):
        assess_docker_snapshot(snapshot, expectation, scope="invalid")
    for scope in ("backup", "restore", "provision"):
        with pytest.raises(PreconnectSafetyError):
            require_operational_attestation(scope)


def test_backup_restore_stop_before_probe_subprocess_or_file_creation(monkeypatch, tmp_path):
    from app.core.db_safety import DatabaseEnvironmentClass
    from scripts.backup import backup_safety, postgres_backup, postgres_restore

    probe = MagicMock(name="network_identity_probe")
    runner = MagicMock(name="backup_restore_subprocess")
    monkeypatch.setattr(backup_safety.subprocess, "run", runner)
    common = dict(environment_class=DatabaseEnvironmentClass.RUNTIME,
                  expected_database="mip_platform", expected_host="postgres", expected_port=5432,
                  identity_probe=probe, command_runner=runner)
    with pytest.raises(PreconnectSafetyError):
        postgres_backup.run_postgres_backup(source_url=MIGRATION, dest_dir=tmp_path, **common)
    with pytest.raises(PreconnectSafetyError):
        postgres_restore.run_postgres_restore(target_url=MIGRATION, archive_path=tmp_path / "absent.dump",
                                             manifest_path=tmp_path / "absent.json",
                                             confirm_disposable_restore=True, **common)
    with pytest.raises(PreconnectSafetyError):
        with backup_safety.ephemeral_pgpass_env(MIGRATION, base_env={"PGSERVICE": "unsafe"}):
            raise AssertionError("Must not yield a subprocess environment")
    probe.assert_not_called()
    runner.assert_not_called()
    assert list(tmp_path.iterdir()) == []


def test_engine_factory_and_session_use_guarded_boundary():
    from app.db.session import build_engine

    for url in (URL + "?hostaddr=127.0.0.1", URL.replace("@postgres:", "@localhost:"), MIGRATION):
        with pytest.raises(PreconnectSafetyError):
            build_engine(url, require_postgresql=True)
    engine = build_engine(URL, require_postgresql=True)
    engine.dispose()  # Lazy engine only; never check out a connection.


def test_runtime_session_rejects_bind_and_supplied_connection_injection():
    from app.db.session import SessionLocal

    unverified = MagicMock(name="unverified_engine_or_connection")
    with pytest.raises(PreconnectSafetyError):
        SessionLocal(bind=unverified)
    with pytest.raises(PreconnectSafetyError):
        SessionLocal(binds={})
    with SessionLocal() as session:
        session.bind = unverified
        with pytest.raises(PreconnectSafetyError):
            session.get_bind()
    unverified.connect.assert_not_called()
    unverified.raw_connection.assert_not_called()


def test_identity_probe_refuses_unverified_engine_before_sql_or_connect():
    from app.core.db_safety import probe_connection_identity

    unverified = MagicMock(name="unverified_probe_engine")
    with pytest.raises(PreconnectSafetyError):
        probe_connection_identity(unverified)
    unverified.connect.assert_not_called()
    unverified.execute.assert_not_called()


@pytest.mark.parametrize("scope", ["migration", "backup", "restore", "provision", "invalid"])
def test_non_runtime_engine_scopes_cannot_fall_back_to_sqlite(scope):
    from app.db.session import build_engine

    with pytest.raises(PreconnectSafetyError):
        build_engine("sqlite:///:memory:", operation_scope=scope)


def test_no_direct_psycopg_connectors_outside_owned_boundary():
    # Static coverage for new repository connector paths, not third-party code.
    for folder in (ROOT / "backend/app", ROOT / "backend/scripts", ROOT / "backend/alembic"):
        for path in folder.rglob("*.py"):
            if path.name == "db_preconnect.py":
                continue
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    assert not (node.module or "").startswith("psycopg"), str(path)
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    assert not (node.func.attr == "connect" and ast.unparse(node.func.value).startswith("psycopg")), str(path)
