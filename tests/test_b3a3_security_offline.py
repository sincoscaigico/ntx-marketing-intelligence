"""Synthetic policy, acquisition, service-preflight and test-safety regressions.

Run ONLY through run_b3a3_offline.py. This module does not import pytest.
"""
from __future__ import annotations

import ast
import importlib
import inspect
import io
import logging
import os
from pathlib import Path
import traceback
import unittest
from unittest.mock import Mock, patch

if "HARNESS" not in globals():
    raise RuntimeError("Use the independent offline runner")

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session
from sqlalchemy.pool import QueuePool
import psycopg

from app.core import config, db_preconnect as guard
from app.core.db_ownership import assert_owned_database
from app.core.db_tls_policy import resolve_trusted_tls_policy
from app.core.db_operation_plan import prepare_operation_plan, execute_operation_plan, child_environment
from app.db.session import SessionLocal, engine as runtime_engine, get_db, independent_runtime_session
from app.core.db_safety import redact_database_url

URL = "postgresql+psycopg://mip_app_user:Synthetic_A3_Only_47@postgres:5432/mip_platform"
DENY = guard.PreconnectSafetyError


class Base(unittest.TestCase):
    def setUp(self):
        HARNESS.FAKE_CALLS.clear()

    def refused(self, call):
        before = len(HARNESS.FAKE_CALLS)
        with self.assertRaises(DENY):
            call()
        self.assertEqual(before, len(HARNESS.FAKE_CALLS))
        HARNESS.METRICS["negative refusals before fake connector"] += 1


class PolicyTests(Base):
    def test_f03_unknown_duplicate_encoded_and_conflicting_fields(self):
        for suffix in ("?hostaddr=127.0.0.1", "?%68ost=localhost", "?sslmode=disable&sslmode=disable",
                       "?sslmode=disable&%73slmode=disable", "?sslmode=", "?service=bad",
                       "?connect_timeout=301", "?application_name=" + "a" * 64,
                       "?sslmode=bogus", "?options=-c%20role=postgres"):
            with self.subTest(suffix=suffix):
                self.refused(lambda: guard.connect_psycopg(URL + suffix))

    def test_f03_serializer_parser_mismatch(self):
        with patch("psycopg.conninfo.conninfo_to_dict", return_value={"host": "wrong"}):
            self.refused(lambda: guard.connect_psycopg(URL))

    def test_f03_schema_does_not_trust_expected_mapping(self):
        eng = guard.create_guarded_engine(URL)
        module = eng.dialect.dbapi
        baseline = dict(module._expected)
        for key, value in (("hostaddr", "127.0.0.1"), ("password", object()),
                           ("password", "x" * 4097), ("options", "-c role=postgres"),
                           ("connect_timeout", True)):
            params = dict(baseline, **{key: value})
            self.refused(lambda: guard.validate_driver_parameters(module._target, (), params, expected=params))
        eng.dispose()

    def test_f03_real_serializer_roundtrip_positive(self):
        guard.connect_psycopg(URL)
        self.assertEqual(HARNESS.FAKE_CALLS[-1]["host"], "postgres")
        self.assertEqual(HARNESS.FAKE_CALLS[-1]["sslmode"], "disable")

    def test_f03_serializer_escapes_password_without_identity_expansion(self):
        from sqlalchemy.engine import URL as SAURL
        password = "synthetic 'quoted' \\ host=localhost port=5433"
        url = SAURL.create("postgresql+psycopg", username="mip_app_user", password=password,
                           host="postgres", port=5432, database="mip_platform")
        guard.connect_psycopg(url)
        self.assertEqual(HARNESS.FAKE_CALLS[-1]["password"], password)
        self.assertEqual(HARNESS.FAKE_CALLS[-1]["host"], "postgres")

    def test_f06_environment_mutation_before_acquisition(self):
        eng = guard.create_guarded_engine(URL)
        for key in ("PGHOST", "PGHOSTADDR", "PGPORT", "PGSERVICE", "PGSERVICEFILE", "PGPASSFILE", "PGSSLMODE"):
            with self.subTest(key=key), patch.dict(os.environ, {key: "synthetic-untrusted"}):
                self.refused(eng.raw_connection)
        eng.dispose()

    def test_f06_late_host_environment_cannot_replace_explicit_host(self):
        observed = []
        def fake(**kwargs):
            with patch.dict(os.environ, {"PGHOST": "localhost", "PGPORT": "5433"}):
                observed.append((kwargs.get("host", os.getenv("PGHOST")),
                                 str(kwargs.get("port", os.getenv("PGPORT")))))
            return HARNESS.FakeConnection()
        with patch.object(psycopg, "connect", fake):
            guard.connect_psycopg(URL)
        self.assertEqual(observed, [("postgres", "5432")])
        # Does NOT prove PGHOSTADDR/service/native races are contained.


class AcquisitionTests(Base):
    def test_f01_existing_class_pool_hooks_refused_at_construction(self):
        callback = Mock()
        event.listen(QueuePool, "connect", callback)
        try:
            self.refused(lambda: guard.create_guarded_engine(URL))
            callback.assert_not_called()
        finally:
            event.remove(QueuePool, "connect", callback)

    def test_f01_replaced_acquisition_methods_not_treated_as_owned(self):
        for location, name in (("pool", "connect"), ("pool", "_do_get"),
                               ("pool", "_create_connection"), ("engine", "connect"),
                               ("engine", "raw_connection"), ("engine", "begin")):
            eng = guard.create_guarded_engine(URL)
            callback = Mock(return_value=HARNESS.FakeConnection())
            obj = eng.pool if location == "pool" else eng
            original = getattr(obj, name)
            setattr(obj, name, callback)
            self.refused(lambda: assert_owned_database(eng))
            callback.assert_not_called()
            setattr(obj, name, original)
            eng.dispose()

    def test_f01_positive_real_pool_and_engine_acquisition(self):
        eng = guard.create_guarded_engine(URL)
        for acquire in (eng.pool.connect, eng.raw_connection, eng.connect):
            connection = acquire()
            connection.close()
        self.assertEqual(len(HARNESS.FAKE_CALLS), 1)  # QueuePool reuses fake connection.
        eng.dispose()

    def test_f01_return_connection_hook_is_never_called(self):
        eng = guard.create_guarded_engine(URL)
        callback = Mock(return_value=HARNESS.FakeConnection())
        event.listen(eng, "do_connect", callback)
        for acquire in (eng.pool.connect, eng.raw_connection, eng.connect):
            self.refused(acquire)
        callback.assert_not_called()
        eng.dispose()

    def test_f01_postissue_pool_callback_is_never_called(self):
        eng = guard.create_guarded_engine(URL)
        callback = Mock()
        event.listen(eng.pool, "checkout", callback)
        self.refused(eng.pool.connect)
        callback.assert_not_called()
        eng.dispose()

    def test_f01_foreign_pool_creator_and_dialect(self):
        for mutation in ("pool", "creator", "dialect"):
            eng = guard.create_guarded_engine(URL)
            callback = Mock(return_value=HARNESS.FakeConnection())
            if mutation == "pool":
                eng.pool = QueuePool(callback)
            elif mutation == "creator":
                eng.pool._creator = callback
            else:
                eng.dialect.connect = callback
            self.refused(eng.raw_connection)
            callback.assert_not_called()
            eng.dispose()

    def test_f01_constructor_injection(self):
        for options in ({"creator": Mock()}, {"pool": Mock()}, {"module": Mock()},
                        {"plugins": []}, {"_initialize": False}, {"poolclass": QueuePool}):
            self.refused(lambda: guard.create_guarded_engine(URL, **options))


class TLSTests(Base):
    def policy(self, **kwargs):
        return config.Settings(_env_file=None, **kwargs)

    def test_f04_settings_only_and_process_precedence(self):
        with patch.dict(os.environ, {}, clear=True):
            settings = self.policy(mip_db_sslmode="require", mip_db_require_tls=True)
        with patch.object(config, "settings", settings):
            guard.connect_psycopg(URL)
            self.assertEqual(HARNESS.FAKE_CALLS[-1]["sslmode"], "require")
        with patch.dict(os.environ, {"MIP_DB_SSLMODE": "verify-full", "MIP_DB_SSLROOTCERT": "C:/synthetic/ca.pem"}), \
             patch.object(Path, "is_file", return_value=True), patch.object(Path, "is_symlink", return_value=False):
            settings = self.policy()
            with patch.object(config, "settings", settings):
                self.assertEqual(resolve_trusted_tls_policy().mode, "verify-full")

    def test_f04_mock_dotenv_source_and_process_override_precedence(self):
        from pydantic_settings.sources import DotEnvSettingsSource
        synthetic_dotenv = {"mip_db_sslmode": "verify-full", "mip_db_sslrootcert": "C:/synthetic/ca.pem"}
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(DotEnvSettingsSource, "_read_env_files", return_value=synthetic_dotenv):
            settings = config.Settings()
            self.assertEqual(settings.mip_db_sslmode, "verify-full")
            with patch.dict(os.environ, {"MIP_DB_SSLMODE": "require"}):
                overridden = config.Settings()
                self.assertEqual(overridden.mip_db_sslmode, "require")
        with patch.object(config, "settings", settings), patch.object(Path, "is_file", return_value=True), \
             patch.object(Path, "is_symlink", return_value=False):
            self.assertEqual(resolve_trusted_tls_policy().mode, "verify-full")

    def test_f04_sync_async_runtime_and_migration_share_policy(self):
        with patch.dict(os.environ, {}, clear=True):
            settings = self.policy(mip_db_sslmode="verify-full", mip_db_sslrootcert="C:/synthetic/ca.pem",
                                   mip_db_sslcert="C:/synthetic/client.pem", mip_db_sslkey="C:/synthetic/key.pem")
        with patch.object(config, "settings", settings), patch.object(Path, "is_file", return_value=True), \
             patch.object(Path, "is_symlink", return_value=False):
            guard.connect_psycopg(URL)
            HARNESS.immediate(guard.connect_psycopg_async(URL))
            eng = guard.create_guarded_engine(URL)
            eng.raw_connection().close()
            migration = guard.create_guarded_engine(URL.replace("mip_app_user", "mip_migration_owner"),
                                                    scope=guard.OperationScope.MIGRATION)
            migration.raw_connection().close()
            for params in HARNESS.FAKE_CALLS:
                self.assertEqual(params["host"], "postgres")
                self.assertEqual(params["sslmode"], "verify-full")
                self.assertEqual(params["sslrootcert"], "C:/synthetic/ca.pem")
                self.assertEqual(params["sslcert"], "C:/synthetic/client.pem")
                self.assertEqual(params["gssencmode"], "disable")
            eng.dispose(); migration.dispose()

    def test_f04_missing_policy_ca_substitution_downgrade_and_client_pair(self):
        cases = [({}, URL), ({"mip_db_sslmode": "require"}, URL + "?sslmode=disable"),
                 ({"mip_db_sslmode": "verify-full"}, URL),
                 ({"mip_db_sslmode": "verify-full", "mip_db_sslrootcert": "C:/synthetic/ca.pem"},
                  URL + "?sslrootcert=C:/untrusted/ca.pem"),
                 ({"mip_db_sslmode": "require", "mip_db_sslcert": "C:/synthetic/client.pem"}, URL)]
        for values, url in cases:
            with self.subTest(values=values), patch.dict(os.environ, {}, clear=True):
                settings = self.policy(**values)
            with patch.object(config, "settings", settings), patch.object(Path, "is_file", return_value=True), \
                 patch.object(Path, "is_symlink", return_value=False):
                self.refused(lambda: guard.connect_psycopg(url))
                self.refused(lambda: HARNESS.immediate(guard.connect_psycopg_async(url)))

    def test_f04_relative_missing_symlink_certificate_refusal(self):
        for path, exists, symlink in (("relative-ca.pem", True, False),
                                      ("C:/synthetic/ca.pem", False, False),
                                      ("C:/synthetic/ca.pem", True, True)):
            with patch.dict(os.environ, {}, clear=True):
                settings = self.policy(mip_db_sslmode="verify-full", mip_db_sslrootcert=path)
            with patch.object(config, "settings", settings), patch.object(Path, "is_file", return_value=exists), \
                 patch.object(Path, "is_symlink", return_value=symlink):
                self.refused(lambda: guard.connect_psycopg(URL))

    def test_f04_requested_minimum_uses_settings_and_final_merge(self):
        with patch.dict(os.environ, {}, clear=True):
            settings = self.policy(mip_db_sslmode="require")
        with patch.object(config, "settings", settings):
            guard.connect_psycopg(URL, minimum_tls="require")
            self.assertEqual(HARNESS.FAKE_CALLS[-1]["sslmode"], "require")
            self.refused(lambda: guard.connect_psycopg(URL, minimum_tls="verify-full"))


class ServiceTests(Base):
    def test_f02_ownership_registry_does_not_retain_closed_request_sessions(self):
        import gc
        from weakref import ref
        db = SessionLocal()
        reference = ref(db)
        db.close()
        del db
        gc.collect()
        self.assertIsNone(reference())

    def test_f02_open_sqlalchemy_connection_with_owned_engine_is_not_session_capability(self):
        eng = guard.create_guarded_engine(URL)
        with eng.connect() as connection:
            self.refused(lambda: assert_owned_database(connection))
            with Session(bind=connection) as db:
                self.refused(lambda: assert_owned_database(db))
        eng.dispose()

    def test_f02_runtime_session_method_replacement_refused(self):
        for name in ("execute", "get_bind", "connection"):
            with SessionLocal() as db:
                callback = Mock()
                setattr(db, name, callback)
                self.refused(lambda: assert_owned_database(db))
                callback.assert_not_called()

    def test_f02_foreign_bind_matrix_actual_entrypoints(self):
        from app.services.public_intake_guard_service import enforce_public_rate_limit, cleanup_expired_rate_limit_events, clear_public_intake_rate_limits
        from scripts.seed_campaigns import seed
        from scripts.seed_canonical_catalogs import seed_canonical_catalogs
        from scripts.migrate_sqlite_to_postgres import execute_m2_migration
        variants = [URL, URL.replace("postgres:5432", "localhost:5432"), URL.replace("postgres:5432", "localhost:5433"),
                    URL.replace("mip_platform", "mip_platform_upgrade_test"),
                    URL.replace("mip_platform", "mip_platform_migration_test"),
                    URL.replace("mip_app_user", "postgres"), URL.replace("mip_platform", "wrong_db")]
        for url in variants:
            foreign_engine = create_engine(url)
            foreign_session = Session(bind=foreign_engine)
            # Structural already-open Connection, never acquires even a fake DBAPI.
            foreign_connection = Connection.__new__(Connection)
            foreign_connection.engine = foreign_engine
            for value in (foreign_engine, foreign_session, foreign_connection):
                for helper in (assert_owned_database, clear_public_intake_rate_limits,
                               lambda db: enforce_public_rate_limit(db, "192.0.2.1"),
                               cleanup_expired_rate_limit_events, seed_canonical_catalogs,
                               lambda db: seed(Path("C:/never-read.csv"), target_engine=db), execute_m2_migration):
                    with self.subTest(url=redact_database_url(url), type=type(value).__name__, helper=helper):
                        self.refused(lambda: helper(value))
            foreign_session.close(); foreign_engine.dispose()

    def test_f02_trusted_runtime_get_db_and_independent_sessions(self):
        dependency = get_db()
        db = next(dependency)
        assert_owned_database(db)
        self.assertIs(db.get_bind(), runtime_engine)
        with independent_runtime_session(db) as child:
            assert_owned_database(child)
            self.assertIs(child.get_bind(), runtime_engine)
        dependency.close()
        self.assertEqual(HARNESS.FAKE_CALLS, [])

    def test_f02_later_bind_injection_and_ordinary_session_rejected(self):
        foreign = create_engine(URL)
        with SessionLocal() as db:
            db.bind = foreign
            self.refused(lambda: assert_owned_database(db))
        self.refused(lambda: SessionLocal(bind=foreign))
        with Session(bind=runtime_engine) as db:
            self.refused(lambda: assert_owned_database(db))
        foreign.dispose()

    def test_f02_operational_helpers_refuse_even_owned_engine(self):
        from scripts.seed_campaigns import seed
        from scripts.seed_canonical_catalogs import seed_canonical_catalogs
        from scripts.migrate_sqlite_to_postgres import execute_m2_migration
        self.refused(lambda: seed(Path("C:/never-read.csv"), target_engine=runtime_engine))
        self.refused(lambda: execute_m2_migration(runtime_engine))
        with SessionLocal() as db:
            self.refused(lambda: seed_canonical_catalogs(db))

    def test_f02_crm_bootstrap_and_workflow_foreign_session_preflight(self):
        from app.services.crm_service import bootstrap_initial_admin
        from app.services import crm_workflow_service
        foreign = create_engine(URL)
        with Session(bind=foreign) as db:
            self.refused(lambda: bootstrap_initial_admin(db, email="synthetic@example.invalid",
                         password="Synthetic_Not_Used_47", full_name="Synthetic", confirm_bootstrap=True))
            # Signature binding only; no business operation reaches its body.
            checked = 0
            for name, function in inspect.getmembers(crm_workflow_service, inspect.isfunction):
                if function.__module__ != crm_workflow_service.__name__:
                    continue
                signature = inspect.signature(function)
                if "db" not in signature.parameters:
                    continue
                kwargs = {n: db if n == "db" else None for n, p in signature.parameters.items()
                          if p.default is inspect.Parameter.empty and p.kind not in
                          (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)}
                kwargs["db"] = db
                self.refused(lambda: function(**kwargs))
                checked += 1
            self.assertGreater(checked, 10)
        foreign.dispose()

    def test_f02_legacy_sqlite_preflight_without_connection(self):
        sqlite_engine = create_engine("sqlite:///:memory:")
        with Session(bind=sqlite_engine) as db:
            assert_owned_database(db)
        sqlite_engine.dispose()
        self.assertEqual(HARNESS.FAKE_CALLS, [])


class SubprocessAndProvenanceTests(Base):
    def kwargs(self):
        return dict(scope=guard.OperationScope.BACKUP, executable="C:/approved/bin/pg_dump.exe",
                    approved_executable="C:/approved/bin/pg_dump.exe", hostaddr="172.30.0.2",
                    resolved_ips=("172.30.0.2",), collected_at=100.0, now=101.0,
                    archive="C:/synthetic/output.dump", passfile="C:/synthetic/private.pgpass",
                    base_environment={"SystemRoot": "C:/Windows", "TEMP": "C:/synthetic/tmp"})

    def test_f05_pure_plan_preserves_logical_host_ip_tls_passfile(self):
        plan = prepare_operation_plan(**self.kwargs())
        params = psycopg.conninfo.conninfo_to_dict(plan.argv[-1])
        self.assertEqual((params["host"], params["hostaddr"]), ("postgres", "172.30.0.2"))
        self.assertEqual(params["sslmode"], "disable")
        self.assertNotIn("password", params)
        self.assertEqual(plan.passfile_identity, ("postgres", "5432", "mip_platform", "mip_migration_owner"))
        self.assertEqual(dict(plan.environment), {"SystemRoot": "C:/Windows", "TEMP": "C:/synthetic/tmp", "PGPASSFILE": "C:/synthetic/private.pgpass"})
        runner = Mock()
        self.refused(lambda: execute_operation_plan(plan, runner=runner))
        runner.assert_not_called()

    def test_f05_invalid_plan_never_invokes_runner(self):
        for changes in ({"now": 110.0}, {"now": 99.0}, {"hostaddr": "127.0.0.1"},
                        {"resolved_ips": ("172.30.0.3",)}, {"executable": "pg_dump"},
                        {"scope": guard.OperationScope.RESTORE},
                        {"base_environment": {"SystemRoot": "C:/Windows", "OPENSSL_CONF": "canary"}},
                        {"base_environment": {"SystemRoot": "C:/Windows", "LD_PRELOAD": "canary"}}):
            with self.subTest(changes=changes):
                self.refused(lambda: prepare_operation_plan(**dict(self.kwargs(), **changes)))

    def test_f05_verify_full_policy_is_identical_in_pure_plan(self):
        with patch.dict(os.environ, {}, clear=True):
            settings = config.Settings(_env_file=None, mip_db_sslmode="verify-full",
                                       mip_db_sslrootcert="C:/synthetic/ca.pem")
        with patch.object(config, "settings", settings), patch.object(Path, "is_file", return_value=True), \
             patch.object(Path, "is_symlink", return_value=False):
            params = psycopg.conninfo.conninfo_to_dict(prepare_operation_plan(**self.kwargs()).argv[-1])
        self.assertEqual(params["sslmode"], "verify-full")
        self.assertEqual(params["sslrootcert"], "C:/synthetic/ca.pem")
        self.assertEqual(params["host"], "postgres")
        self.assertEqual(params["hostaddr"], "172.30.0.2")

    def test_f05_child_env_rejects_merged_untrusted_fields(self):
        for name in ("PGHOST", "PGHOSTADDR", "PATH", "HOME", "OPENSSL_CONF", "OPENSSL_MODULES",
                     "LD_LIBRARY_PATH", "DYLD_INSERT_LIBRARIES", "PYTHONPATH"):
            with self.subTest(name=name):
                self.refused(lambda: child_environment({"SystemRoot": "C:/Windows", name: "canary"}, passfile="C:/synthetic/p"))

    def test_f09_caller_flags_and_objects_never_authorize(self):
        from app.core.db_target_evidence import DockerTargetAssessment
        with self.assertRaises(TypeError):
            DockerTargetAssessment("172.30.0.2", independently_verified=True)
        value = DockerTargetAssessment("172.30.0.2")
        self.assertFalse(value.independently_verified)
        for value in (value, {"independently_verified": True}, True):
            runner = Mock()
            self.refused(lambda: execute_operation_plan(value, runner=runner))
            runner.assert_not_called()


class DiagnosticsTests(Base):
    def assert_secret_free(self, function, canary):
        try:
            function()
        except Exception as exc:
            self.assertNotIn(canary, str(exc))
            self.assertNotIn(canary, "".join(traceback.format_exception(exc)))
            self.assertIsNone(exc.__cause__)
            self.assertIsNone(exc.__context__)
            stream = io.StringIO()
            handler = logging.StreamHandler(stream)
            logger = logging.getLogger("b3a3.synthetic-diagnostic")
            logger.addHandler(handler)
            try:
                logger.exception("Database operation refused")
            finally:
                logger.removeHandler(handler)
            self.assertNotIn(canary, stream.getvalue())
        else:
            self.fail("Expected diagnostic refusal")

    def test_f07_parser_driver_async_and_legacy_diagnostic_chains(self):
        from app.core.db_safety import authorize_destructive_pg_test
        from app.core.migration_config import resolve_migration_database_url
        canary = "A3_CHAIN_SECRET_47291"
        malformed = "postgresql://[" + canary
        for function in (lambda: guard.connect_psycopg(malformed),
                         lambda: config.validate_runtime_database_url(malformed),
                         lambda: config.assert_is_safe_test_database_url(malformed),
                         lambda: resolve_migration_database_url(env={"MIP_MIGRATION_DATABASE_URL": malformed}),
                         lambda: authorize_destructive_pg_test(env={}, sandbox_url=malformed)):
            self.assert_secret_free(function, canary)
        with patch.object(psycopg, "connect", side_effect=RuntimeError(canary)):
            self.assert_secret_free(lambda: guard.connect_psycopg(URL), canary)
        async def fail(**kwargs):
            raise RuntimeError(canary)
        with patch.object(psycopg.AsyncConnection, "connect", fail):
            self.assert_secret_free(lambda: HARNESS.immediate(guard.connect_psycopg_async(URL)), canary)
        result = resolve_migration_database_url(env={"MIP_MIGRATION_DATABASE_URL":
                      URL.replace("mip_app_user", "mip_migration_owner") + "?application_name=" + canary})
        self.assertNotIn(canary, result.redacted_url)
        self.assertNotIn(canary, repr(result))

    def test_f07_synthetic_url_conninfo_and_driver_canaries(self):
        canary = "UNIQUE_A3_CREDENTIAL_98421"
        inputs = [URL.replace("Synthetic_A3_Only_47", canary), URL + "?password=" + canary,
                  URL + "?token=" + canary, URL + "?passfile=" + canary,
                  URL + "?password=%55" + canary[1:], URL + "?x=1&x=" + canary,
                  "postgresql://[" + canary, "host=postgres password='" + canary + "'"]
        capture = io.StringIO()
        handler = logging.StreamHandler(capture)
        logging.getLogger().addHandler(handler)
        try:
            for raw in inputs:
                self.assertNotIn(canary, redact_database_url(raw))
                try:
                    guard.connect_psycopg(raw)
                except DENY as exc:
                    self.assertNotIn(canary, str(exc))
                    self.assertNotIn(canary, "".join(traceback.format_exception(exc)))
            with patch.object(psycopg, "connect", side_effect=RuntimeError(canary)):
                try:
                    guard.connect_psycopg(URL)
                except DENY as exc:
                    self.assertNotIn(canary, "".join(traceback.format_exception(exc)))
        finally:
            logging.getLogger().removeHandler(handler)
        self.assertNotIn(canary, capture.getvalue())


class IndependentHarnessTests(Base):
    def test_f08_mutation_sentinel_sees_fake_unsafe_acquisition(self):
        from sqlalchemy.engine import make_url
        unsafe = URL.replace("postgres:5432", "localhost:5433")
        target = guard.ValidatedDestination(make_url(unsafe), guard.OperationScope.RUNTIME, "prefer")
        # Deliberate TEST-ONLY production-parser mutation. No conftest guard can
        # mask it: the oracle observes the unsafe synthetic destination at fake DBAPI.
        with patch.object(guard, "validate_destination", return_value=target):
            eng = guard.create_guarded_engine(unsafe)
            eng.raw_connection().close()
            self.assertEqual(HARNESS.FAKE_CALLS[-1]["host"], "localhost")
            self.assertEqual(str(HARNESS.FAKE_CALLS[-1]["port"]), "5433")
            eng.dispose()
        HARNESS.METRICS["deliberate parser mutation detected at fake DBAPI"] += 1

    def test_f08_no_pytest_or_application_startup(self):
        import sys
        self.assertNotIn("app.main", sys.modules)
        self.assertNotIn("conftest", sys.modules)
        self.assertNotIn("pytest", sys.modules)

    def test_f08_annotated_service_helper_guard_inventory(self):
        roots = [HARNESS.ROOT / "backend/app", HARNESS.ROOT / "backend/scripts"]
        paths = [p for root in roots for p in root.rglob("*.py")]
        checked = 0
        for p in paths:
            if p.name in {"db_preconnect.py", "db_ownership.py", "session.py"}:
                continue  # Ownership/factory implementations have separate tests.
            tree = ast.parse(p.read_text(encoding="utf-8-sig"))
            for f in ast.walk(tree):
                if not isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                names = []
                for a in f.args.posonlyargs + f.args.args + f.args.kwonlyargs:
                    if a.annotation and any((isinstance(n, ast.Name) and n.id in {"Session", "Engine", "Connection"})
                                            or (isinstance(n, ast.Attribute) and n.attr in {"Session", "Engine", "Connection"})
                                            for n in ast.walk(a.annotation)):
                        names.append(a.arg)
                if not names:
                    continue
                body = f.body[:]
                if isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
                    body = body[1:]
                for i, name in enumerate(names):
                    self.assertEqual(ast.unparse(body[i].value.func), "assert_owned_database", (str(p), f.name))
                    self.assertEqual(ast.unparse(body[i].value.args[0]), name)
                    checked += 1
        self.assertGreaterEqual(checked, 242)
        print("OWNERSHIP_PREFLIGHT_PARAMETERS=" + str(checked))

    def test_f08_permanent_guards_preserved_as_separate_static_policy(self):
        source = (HARNESS.ROOT / "tests/conftest.py").read_text(encoding="utf-8-sig")
        self.assertIn("_install_global_pg_connection_guards", source)
        self.assertIn("PGHOSTADDR", source)
        self.assertIn("mip_platform_upgrade_test", source)
        # Static preservation only; permanent pytest tests are not run here.
