"""M6.3A Shared PostgreSQL Fixture Isolation Safety Verification Suite.

IMPORTANT TEST CLASSIFICATION:
- Every test in this module is a STATIC, UNIT, MOCKED, or FAIL-CLOSED SUBPROCESS test.
- ZERO tests in this module connect to or mutate `mip_platform`, `mip_platform_test`,
  `mip_platform_upgrade_test`, or `mip_platform_migration_test`.
- Covers required Scenarios A through L from M6.3A Completion Part 5:
  A. `test_tg01` cannot DROP schema on `mip_platform_test`.
  B. `test_tg01b` cannot DROP schema on `mip_platform_test`.
  C. M3 fixtures (`pg_m3_env`) cannot DROP schema on `mip_platform_test`.
  D. M4 fixtures (`pg_m4_env`) cannot DROP schema on `mip_platform_test`.
  E. M5 fixtures (`pg_m5_env` .. `pg_m5_5_env`) cannot DROP schema on `mip_platform_test`.
  F. Missing sandbox URL fails closed.
  G. Missing sandbox authorization fails closed.
  H. Protected database URL is rejected.
  I. Unexpected server identity is rejected.
  J. No fallback to shared database occurs across M1–M6.2.
  K. Fixture teardown does not reset shared database state.
  L. Direct test-file execution cannot bypass the safety layer.
"""

from __future__ import annotations

import ast
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.db_safety import (  # noqa: E402
    ConnectionIdentity,
    DatabaseEnvironmentClass,
    DestructiveDatabaseGuardError,
    DestructiveTestAuthorization,
    ENV_DESTRUCTIVE_PG_ALLOWED_HOSTS,
    ENV_DESTRUCTIVE_PG_ALLOWED_PORTS,
    ENV_DESTRUCTIVE_PG_ALLOWED_ROLES,
    ENV_DESTRUCTIVE_PG_SANDBOX_APP_URL,
    ENV_DESTRUCTIVE_PG_SANDBOX_ID,
    ENV_DESTRUCTIVE_PG_SANDBOX_URL,
    ENV_ENABLE_DESTRUCTIVE_PG_TESTS,
    authorize_destructive_pg_sandbox_app_url,
    authorize_destructive_pg_test,
)
from tests.helpers import pg_sandbox  # noqa: E402

pytestmark = pytest.mark.db_safety_guard

SANDBOX_ID = "m63a_fix01"
SANDBOX_DB = f"mip_sandbox_{SANDBOX_ID}"
SECRET = "NEVER_LEAK_FIXTURE_SECRET_888"
SANDBOX_URL = f"postgresql+psycopg://mip_sandbox_owner:{SECRET}@127.0.0.1:5439/{SANDBOX_DB}"
SANDBOX_APP_URL = f"postgresql+psycopg://mip_app_user:{SECRET}@127.0.0.1:5439/{SANDBOX_DB}"

M3_TO_M5_FIXTURES: list[tuple[str, str, str]] = [
    (
        "tests/test_m3_auth_rbac_audit.py",
        "pg_m3_env",
        "tests/test_m3_auth_rbac_audit.py::test_m3_auth_login_jwt_privacy_me_logout_and_revocation",
    ),
    (
        "tests/test_m4_crm_business_workflow.py",
        "pg_m4_env",
        "tests/test_m4_crm_business_workflow.py::test_m4_public_intake_validation_security_dedup_and_privacy",
    ),
    (
        "tests/test_m5_marketing_intelligence_and_ml.py",
        "pg_m5_env",
        "tests/test_m5_marketing_intelligence_and_ml.py::test_m5_a_data_quality_and_anti_double_counting",
    ),
    (
        "tests/test_m5_2_data_science_and_statistical_modeling.py",
        "pg_m5_2_env",
        "tests/test_m5_2_data_science_and_statistical_modeling.py::test_m5_2_01_variance_decomposition_and_icc",
    ),
    (
        "tests/test_m5_3_ml_benchmarking_and_selection.py",
        "pg_m5_3_env",
        "tests/test_m5_3_ml_benchmarking_and_selection.py::test_m5_3_01_track_a_temporal_rolling_validation_baselines_and_candidates",
    ),
    (
        "tests/test_m5_4_explainability_and_decision_intelligence.py",
        "pg_m5_4_env",
        "tests/test_m5_4_explainability_and_decision_intelligence.py::test_m5_4_01_global_feature_importance_model_compatibility_and_no_causal_overclaim",
    ),
    (
        "tests/test_m5_5_end_to_end_integration.py",
        "pg_m5_5_env",
        "tests/test_m5_5_end_to_end_integration.py::test_m5_5_01_pipeline_to_postgresql_to_analytics_e2e",
    ),
]


def _parse_func(rel_path: str, func_name: str) -> tuple[ast.FunctionDef, str]:
    path = PROJECT_ROOT / rel_path
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(path))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == func_name:
            return node, ast.get_source_segment(src, node) or ""
    raise AssertionError(f"Function '{func_name}' not found in {rel_path}")


def _run_pytest_with_shared_db_attack(node_id: str, target_db: str = "mip_platform_test") -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env[ENV_ENABLE_DESTRUCTIVE_PG_TESTS] = "1"
    env[ENV_DESTRUCTIVE_PG_SANDBOX_ID] = SANDBOX_ID
    env[ENV_DESTRUCTIVE_PG_SANDBOX_URL] = (
        f"postgresql+psycopg://mip_sandbox_owner:{SECRET}@127.0.0.1:5433/{target_db}"
    )
    env[ENV_DESTRUCTIVE_PG_SANDBOX_APP_URL] = (
        f"postgresql+psycopg://mip_app_user:{SECRET}@127.0.0.1:5433/{target_db}"
    )
    return subprocess.run(
        [sys.executable, "-m", "pytest", node_id, "-q", "--tb=short"],
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _assert_rejected_against_shared_db(
    proc: subprocess.CompletedProcess,
    *,
    node_id: str,
    expected_marker: str,
    expected_fixture: str | None = None,
) -> None:
    combined = proc.stdout + proc.stderr
    assert proc.returncode == 1, f"Destructive target unexpectedly succeeded:\n{combined}"
    assert "SAFETY GUARD BLOCKED (pytest_runtest_setup)" in combined, (
        f"Expected pytest_runtest_setup fail-closed block:\n{combined}"
    )
    assert "ERROR at setup of" in combined, f"Expected setup-stage error:\n{combined}"
    assert node_id in combined, f"Expected node_id '{node_id}' in output:\n{combined}"
    assert expected_marker in combined, (
        f"Expected protected marker '{expected_marker}' in output:\n{combined}"
    )
    if expected_fixture is not None:
        assert expected_fixture in combined, (
            f"Expected protected fixture '{expected_fixture}' in output:\n{combined}"
        )
    assert "DROP SCHEMA" not in combined
    assert SECRET not in combined


# =============================================================================
# Scenario A — test_tg01 cannot DROP schema on mip_platform_test
# =============================================================================


def test_isolation_a_tg01_cannot_drop_schema_on_mip_platform_test():
    fn_node, fn_src = _parse_func(
        "tests/test_m1_postgresql_foundation.py",
        "test_tg01_fresh_postgresql_initialization",
    )
    decorators = [ast.unparse(d) for d in fn_node.decorator_list]
    assert any("destructive_pg_migration" in d for d in decorators)
    assert "authorize_destructive_pg_sandbox" in fn_src
    assert "DROP SCHEMA" not in fn_src
    assert "MIP_TEST_DATABASE_URL" not in fn_src

    node_id = "tests/test_m1_postgresql_foundation.py::test_tg01_fresh_postgresql_initialization"
    proc = _run_pytest_with_shared_db_attack(node_id)
    _assert_rejected_against_shared_db(
        proc,
        node_id=node_id,
        expected_marker="destructive_pg_migration",
    )


# =============================================================================
# Scenario B — test_tg01b cannot DROP schema on mip_platform_test
# =============================================================================


def test_isolation_b_tg01b_cannot_drop_schema_on_mip_platform_test():
    fn_node, fn_src = _parse_func(
        "tests/test_m1_postgresql_foundation.py",
        "test_tg01b_audit_trigger_and_runtime_role_separation",
    )
    decorators = [ast.unparse(d) for d in fn_node.decorator_list]
    assert any("destructive_pg_migration" in d for d in decorators)
    assert "authorize_destructive_pg_sandbox" in fn_src
    assert "require_app_role_url=True" in fn_src
    assert "DROP SCHEMA" not in fn_src
    assert "MIP_TEST_DATABASE_URL" not in fn_src
    assert "MIP_TEST_APP_DATABASE_URL" not in fn_src

    node_id = "tests/test_m1_postgresql_foundation.py::test_tg01b_audit_trigger_and_runtime_role_separation"
    proc = _run_pytest_with_shared_db_attack(node_id)
    _assert_rejected_against_shared_db(
        proc,
        node_id=node_id,
        expected_marker="destructive_pg_migration",
    )


# =============================================================================
# Scenario C — M3 fixtures cannot DROP schema on mip_platform_test
# =============================================================================


def test_isolation_c_m3_fixtures_cannot_drop_schema_on_mip_platform_test():
    rel_path, fix_name, node_id = M3_TO_M5_FIXTURES[0]
    _, fix_src = _parse_func(rel_path, fix_name)
    assert "authorize_destructive_pg_sandbox" in fix_src
    assert "reset_and_upgrade_authorized_sandbox" in fix_src
    assert "DROP SCHEMA" not in fix_src
    assert "mip_test_database_url" not in fix_src

    proc = _run_pytest_with_shared_db_attack(node_id)
    _assert_rejected_against_shared_db(
        proc,
        node_id=node_id,
        expected_marker="destructive_pg_fixture",
        expected_fixture=fix_name,
    )


# =============================================================================
# Scenario D — M4 fixtures cannot DROP schema on mip_platform_test
# =============================================================================


def test_isolation_d_m4_fixtures_cannot_drop_schema_on_mip_platform_test():
    rel_path, fix_name, node_id = M3_TO_M5_FIXTURES[1]
    _, fix_src = _parse_func(rel_path, fix_name)
    assert "authorize_destructive_pg_sandbox" in fix_src
    assert "reset_and_upgrade_authorized_sandbox" in fix_src
    assert "DROP SCHEMA" not in fix_src
    assert "mip_test_database_url" not in fix_src

    proc = _run_pytest_with_shared_db_attack(node_id)
    _assert_rejected_against_shared_db(
        proc,
        node_id=node_id,
        expected_marker="destructive_pg_fixture",
        expected_fixture=fix_name,
    )


# =============================================================================
# Scenario E — M5 fixtures cannot DROP schema on mip_platform_test
# =============================================================================


@pytest.mark.parametrize("rel_path,fix_name,node_id", M3_TO_M5_FIXTURES[2:])
def test_isolation_e_m5_fixtures_cannot_drop_schema_on_mip_platform_test(
    rel_path: str, fix_name: str, node_id: str
):
    _, fix_src = _parse_func(rel_path, fix_name)
    assert "authorize_destructive_pg_sandbox" in fix_src
    assert "reset_and_upgrade_authorized_sandbox" in fix_src
    assert "DROP SCHEMA" not in fix_src
    assert "mip_test_database_url" not in fix_src

    proc = _run_pytest_with_shared_db_attack(node_id)
    _assert_rejected_against_shared_db(
        proc,
        node_id=node_id,
        expected_marker="destructive_pg_fixture",
        expected_fixture=fix_name,
    )


# =============================================================================
# Scenario F — Missing sandbox URL fails closed (zero fallback)
# =============================================================================


def test_isolation_f_missing_sandbox_url_fails_closed():
    env = {
        ENV_ENABLE_DESTRUCTIVE_PG_TESTS: "1",
        ENV_DESTRUCTIVE_PG_SANDBOX_ID: SANDBOX_ID,
        "MIP_TEST_DATABASE_URL": "postgresql+psycopg://mip_migration_owner:pw@127.0.0.1:5433/mip_platform_test",
        "MIP_TEST_APP_DATABASE_URL": "postgresql+psycopg://mip_app_user:pw@127.0.0.1:5433/mip_platform_test",
    }
    with pytest.raises(DestructiveDatabaseGuardError, match=ENV_DESTRUCTIVE_PG_SANDBOX_URL):
        pg_sandbox.authorize_destructive_pg_sandbox(env=env)

    # Also verify missing sandbox app URL fails closed without falling back to MIP_TEST_APP_DATABASE_URL
    fake_auth = DestructiveTestAuthorization(
        environment_class=DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST,
        sandbox_id=SANDBOX_ID,
        redacted_url="postgresql+psycopg://mip_sandbox_owner:***@127.0.0.1:5439/mip_sandbox_m63a_fix01",
        database=SANDBOX_DB,
        host="127.0.0.1",
        port=5439,
        role="mip_sandbox_owner",
        connected_identity=ConnectionIdentity(
            database=SANDBOX_DB,
            user="mip_sandbox_owner",
            server_addr="127.0.0.1/32",
            server_port=5439,
            in_recovery=False,
            server_version="16.16",
        ),
    )
    with pytest.raises(DestructiveDatabaseGuardError, match=ENV_DESTRUCTIVE_PG_SANDBOX_APP_URL):
        authorize_destructive_pg_sandbox_app_url(fake_auth, env=env)


# =============================================================================
# Scenario G — Missing sandbox authorization fails closed
# =============================================================================


def test_isolation_g_missing_sandbox_authorization_fails_closed():
    # Direct helper call without valid DestructiveTestAuthorization fails before opening any engine
    with pytest.raises(DestructiveDatabaseGuardError, match="DestructiveTestAuthorization"):
        pg_sandbox.reset_and_upgrade_authorized_sandbox(SANDBOX_URL, authorization=None)  # type: ignore[arg-type]

    # Wrong environment class inside authorization fails closed
    wrong_auth = DestructiveTestAuthorization(
        environment_class=DatabaseEnvironmentClass.SHARED_INTEGRATION_TEST,
        sandbox_id=SANDBOX_ID,
        redacted_url="postgresql+psycopg://mip_sandbox_owner:***@127.0.0.1:5439/mip_platform_test",
        database="mip_platform_test",
        host="127.0.0.1",
        port=5439,
        role="mip_sandbox_owner",
        connected_identity=ConnectionIdentity(
            database="mip_platform_test",
            user="mip_sandbox_owner",
            server_addr="127.0.0.1/32",
            server_port=5439,
        ),
    )
    with pytest.raises(DestructiveDatabaseGuardError, match="shared_integration_test"):
        pg_sandbox.reset_and_upgrade_authorized_sandbox(SANDBOX_URL, authorization=wrong_auth)


# =============================================================================
# Scenario H — Protected database URL is rejected (both owner & app URLs)
# =============================================================================


@pytest.mark.parametrize(
    "protected_db",
    [
        "mip_platform",
        "mip_platform_test",
        "mip_platform_upgrade_test",
        "mip_platform_migration_test",
    ],
)
def test_isolation_h_protected_database_url_rejected(protected_db: str):
    env = {
        ENV_ENABLE_DESTRUCTIVE_PG_TESTS: "1",
        ENV_DESTRUCTIVE_PG_SANDBOX_ID: SANDBOX_ID,
        ENV_DESTRUCTIVE_PG_SANDBOX_URL: (
            f"postgresql+psycopg://mip_sandbox_owner:{SECRET}@127.0.0.1:5439/{protected_db}"
        ),
        ENV_DESTRUCTIVE_PG_ALLOWED_HOSTS: "127.0.0.1,localhost",
        ENV_DESTRUCTIVE_PG_ALLOWED_PORTS: "5439",
        ENV_DESTRUCTIVE_PG_ALLOWED_ROLES: "mip_sandbox_owner",
    }
    with pytest.raises(DestructiveDatabaseGuardError, match="protected database denylist"):
        authorize_destructive_pg_test(env=env, identity_probe=lambda _u: (_ for _ in ()).throw(AssertionError("probe called")))

    fake_auth = DestructiveTestAuthorization(
        environment_class=DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST,
        sandbox_id=SANDBOX_ID,
        redacted_url="postgresql+psycopg://mip_sandbox_owner:***@127.0.0.1:5439/mip_sandbox_m63a_fix01",
        database=SANDBOX_DB,
        host="127.0.0.1",
        port=5439,
        role="mip_sandbox_owner",
        connected_identity=ConnectionIdentity(
            database=SANDBOX_DB,
            user="mip_sandbox_owner",
            server_addr="127.0.0.1/32",
            server_port=5439,
        ),
    )
    with pytest.raises(DestructiveDatabaseGuardError, match="must target authorized sandbox database"):
        authorize_destructive_pg_sandbox_app_url(
            fake_auth,
            sandbox_app_url=f"postgresql+psycopg://mip_app_user:{SECRET}@127.0.0.1:5439/{protected_db}",
        )


# =============================================================================
# Scenario I — Unexpected server identity is rejected
# =============================================================================


@pytest.mark.parametrize(
    ("bad_identity", "expected_msg"),
    [
        (
            ConnectionIdentity(database="mip_platform_test", user="mip_sandbox_owner", server_addr="127.0.0.1/32", server_port=5439),
            "protected or unknown",
        ),
        (
            ConnectionIdentity(database=SANDBOX_DB, user="mip_migration_owner", server_addr="127.0.0.1/32", server_port=5439),
            "Connected role",
        ),
        (
            ConnectionIdentity(database=SANDBOX_DB, user="mip_sandbox_owner", server_addr="192.168.1.99/32", server_port=5439),
            "Connected server address",
        ),
        (
            ConnectionIdentity(database=SANDBOX_DB, user="mip_sandbox_owner", server_addr="127.0.0.1/32", server_port=5433),
            "Connected server port",
        ),
        (
            ConnectionIdentity(database=SANDBOX_DB, user="mip_sandbox_owner", server_addr="127.0.0.1/32", server_port=5439, in_recovery=True),
            "recovery/replica mode",
        ),
    ],
)
def test_isolation_i_unexpected_server_identity_rejected(bad_identity: ConnectionIdentity, expected_msg: str):
    env = {
        ENV_ENABLE_DESTRUCTIVE_PG_TESTS: "1",
        ENV_DESTRUCTIVE_PG_SANDBOX_ID: SANDBOX_ID,
        ENV_DESTRUCTIVE_PG_SANDBOX_URL: SANDBOX_URL,
        ENV_DESTRUCTIVE_PG_ALLOWED_HOSTS: "127.0.0.1,localhost",
        ENV_DESTRUCTIVE_PG_ALLOWED_PORTS: "5439",
        ENV_DESTRUCTIVE_PG_ALLOWED_ROLES: "mip_sandbox_owner",
    }
    with pytest.raises(DestructiveDatabaseGuardError, match=expected_msg):
        authorize_destructive_pg_test(env=env, identity_probe=lambda _u: bad_identity)


# =============================================================================
# Scenario J — Zero unguarded DROP SCHEMA / downgrade / fallback paths in tests/
# =============================================================================


def test_isolation_j_no_unguarded_schema_mutation_or_shared_db_fallback_in_test_files():
    """Static repository-wide invariant across every tests/test_*.py file."""
    drop_schema_rx = re.compile(r"DROP\s+SCHEMA", re.IGNORECASE)
    for test_file in sorted((PROJECT_ROOT / "tests").glob("test_*.py")):
        src = test_file.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(test_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                call_src = ast.get_source_segment(src, node) or ""
                if drop_schema_rx.search(call_src) and "assert" not in call_src:
                    # Only string assertions/comments are allowed; zero executable DROP SCHEMA in test_*.py
                    if isinstance(node.func, ast.Name) and node.func.id == "text":
                        raise AssertionError(
                            f"Executable DROP SCHEMA SQL found directly in {test_file.name}:{node.lineno}"
                        )
                    if isinstance(node.func, ast.Attribute) and node.func.attr == "execute":
                        raise AssertionError(
                            f"Executable DROP SCHEMA SQL found directly in {test_file.name}:{node.lineno}"
                        )

    # Verify M6.1C and M6.2 shared fixtures do NOT call command.upgrade implicitly
    _, m61c_fix = _parse_func("tests/test_m6_1c_database_production_hardening.py", "pg_m6_1c_env")
    _, m62_fix = _parse_func("tests/test_m6_2_full_backend_integration_acceptance.py", "pg_m6_2_env")
    assert "command.upgrade" not in m61c_fix
    assert "command.upgrade" not in m62_fix

    # Verify M6.1C non-destructive DB-03 test has no command.downgrade; downgrade is gated separately
    _, db03_safe = _parse_func(
        "tests/test_m6_1c_database_production_hardening.py",
        "test_db03_timezone_utc_session_roundtrip_and_migration_equivalence",
    )
    assert "command.downgrade" not in db03_safe

    # Verify M5 read-only M2 verification test explicitly enforces default_transaction_read_only=on
    _, m5_ro = _parse_func(
        "tests/test_m5_marketing_intelligence_and_ml.py",
        "test_m5_readonly_verification_on_m2_migrated_postgresql_db",
    )
    assert "default_transaction_read_only=on" in m5_ro


# =============================================================================
# Scenario K — Fixture teardown does not reset shared database state
# =============================================================================


@pytest.mark.parametrize("rel_path,fix_name,_node_id", M3_TO_M5_FIXTURES)
def test_isolation_k_fixture_teardown_does_not_reset_shared_database(
    rel_path: str, fix_name: str, _node_id: str
):
    fn_node, _ = _parse_func(rel_path, fix_name)
    src = (PROJECT_ROOT / rel_path).read_text(encoding="utf-8")
    final_blocks: list[str] = []
    for node in ast.walk(fn_node):
        if isinstance(node, ast.Try) and node.finalbody:
            for stmt in node.finalbody:
                final_blocks.append(ast.get_source_segment(src, stmt) or "")

    assert final_blocks, f"Expected explicit finally teardown block in {rel_path}:{fix_name}"
    teardown_src = "\n".join(final_blocks)
    assert "DROP SCHEMA" not in teardown_src.upper()
    assert "TRUNCATE" not in teardown_src.upper()
    assert "DROP TABLE" not in teardown_src.upper()
    assert "clear_public_intake_rate_limits()" not in teardown_src, (
        f"Zero-arg clear_public_intake_rate_limits() fallback found in {rel_path}:{fix_name} teardown"
    )
    assert "mip_test_database_url" not in teardown_src


# =============================================================================
# Scenario L — Direct test-file / test-node execution cannot bypass safety layer
# =============================================================================


@pytest.mark.parametrize(
    "target",
    [
        "tests/test_m1_postgresql_foundation.py::test_tg01_fresh_postgresql_initialization",
        "tests/test_m1_postgresql_foundation.py::test_tg01b_audit_trigger_and_runtime_role_separation",
        "tests/test_m3_auth_rbac_audit.py",
        "tests/test_m4_crm_business_workflow.py",
        "tests/test_m5_2_data_science_and_statistical_modeling.py::test_m5_2_01_variance_decomposition_and_icc",
        "tests/test_m6_1c_database_production_hardening.py::test_db03_pg_downgrade_0004_reupgrade_0005_instant_preservation",
    ],
)
def test_isolation_l_direct_file_or_node_execution_without_opt_in_cannot_bypass_safety(target: str):
    """Direct pytest invocation without opt-in fails closed in pytest_runtest_setup with zero DB mutations."""
    clean_env = os.environ.copy()
    clean_env.pop(ENV_ENABLE_DESTRUCTIVE_PG_TESTS, None)
    clean_env.pop(ENV_DESTRUCTIVE_PG_SANDBOX_URL, None)
    clean_env.pop(ENV_DESTRUCTIVE_PG_SANDBOX_APP_URL, None)
    clean_env.pop(ENV_DESTRUCTIVE_PG_SANDBOX_ID, None)

    proc = subprocess.run(
        [sys.executable, "-m", "pytest", target, "-q", "--tb=short", "-x"],
        cwd=str(PROJECT_ROOT),
        env=clean_env,
        capture_output=True,
        text=True,
        check=False,
    )
    combined = proc.stdout + proc.stderr
    assert proc.returncode != 0, f"Direct invocation unexpectedly succeeded:\n{combined}"
    assert "SAFETY GUARD BLOCKED (pytest_runtest_setup)" in combined, (
        f"Expected pytest_runtest_setup fail-closed block:\n{combined}"
    )
    assert "DROP SCHEMA" not in combined
