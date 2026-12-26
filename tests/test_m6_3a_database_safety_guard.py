"""M6.3A Non-Mutating Unit & Static Safety Guard Test Suite.

IMPORTANT CLASSIFICATION:
- Every test in this module is a UNIT or STATIC test using mocked connection
  identities or pytest `--collect-only` / fail-closed subprocess checks.
- ZERO tests in this module connect to or mutate `mip_platform`,
  `mip_platform_test`, `mip_platform_upgrade_test`, or `mip_platform_migration_test`.
- Covers required scenarios A through L from M6.3A Part 3.7 plus environment
  classification and credential redaction verification.
"""

from __future__ import annotations

import ast
import os
from pathlib import Path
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
    ENV_DESTRUCTIVE_PG_ALLOWED_HOSTS,
    ENV_DESTRUCTIVE_PG_ALLOWED_PORTS,
    ENV_DESTRUCTIVE_PG_ALLOWED_ROLES,
    ENV_DESTRUCTIVE_PG_SANDBOX_ID,
    ENV_DESTRUCTIVE_PG_SANDBOX_URL,
    ENV_ENABLE_DESTRUCTIVE_PG_TESTS,
    authorize_destructive_pg_test,
    classify_database_environment,
    redact_database_url,
)
from tests.helpers import migration_validation  # noqa: E402

pytestmark = pytest.mark.db_safety_guard

VALID_SANDBOX_ID = "m63a_trial01"
VALID_SANDBOX_DB = f"mip_sandbox_{VALID_SANDBOX_ID}"
VALID_SANDBOX_SECRET = "SUPER_SECRET_SANDBOX_PASS_999"
VALID_SANDBOX_URL = (
    f"postgresql+psycopg://mip_sandbox_owner:{VALID_SANDBOX_SECRET}"
    f"@127.0.0.1:5439/{VALID_SANDBOX_DB}"
)


def _base_valid_env() -> dict[str, str]:
    return {
        ENV_ENABLE_DESTRUCTIVE_PG_TESTS: "1",
        ENV_DESTRUCTIVE_PG_SANDBOX_URL: VALID_SANDBOX_URL,
        ENV_DESTRUCTIVE_PG_SANDBOX_ID: VALID_SANDBOX_ID,
        ENV_DESTRUCTIVE_PG_ALLOWED_HOSTS: "127.0.0.1,localhost",
        ENV_DESTRUCTIVE_PG_ALLOWED_PORTS: "5439",
        ENV_DESTRUCTIVE_PG_ALLOWED_ROLES: "mip_sandbox_owner",
    }


def _mock_valid_identity(_url: str) -> ConnectionIdentity:
    return ConnectionIdentity(
        database=VALID_SANDBOX_DB,
        user="mip_sandbox_owner",
        server_addr="127.0.0.1/32",
        server_port=5439,
        in_recovery=False,
        server_version="16.16",
    )


def _never_called_probe(_url: str) -> ConnectionIdentity:
    raise AssertionError("identity_probe must NEVER be called when pre-connection guard rejects.")


# =============================================================================
# Scenario A — Destructive opt-in absent -> reject
# =============================================================================


def test_guard_a_rejects_when_opt_in_absent():
    env = _base_valid_env()
    env.pop(ENV_ENABLE_DESTRUCTIVE_PG_TESTS)
    with pytest.raises(DestructiveDatabaseGuardError, match="disabled by default"):
        authorize_destructive_pg_test(env=env, identity_probe=_never_called_probe)


# =============================================================================
# Scenario B — Destructive opt-in disabled -> reject
# =============================================================================


@pytest.mark.parametrize("flag_value", ["", "0", "false", "False", "no", "off", "enabled", "yes"])
def test_guard_b_rejects_when_opt_in_disabled_or_invalid(flag_value: str):
    env = _base_valid_env()
    env[ENV_ENABLE_DESTRUCTIVE_PG_TESTS] = flag_value
    with pytest.raises(DestructiveDatabaseGuardError, match="disabled by default"):
        authorize_destructive_pg_test(env=env, identity_probe=_never_called_probe)


# =============================================================================
# Scenario C — Protected runtime database -> reject
# =============================================================================


def test_guard_c_rejects_protected_runtime_database():
    # C1: Runtime DB specified directly in sandbox URL
    env = _base_valid_env()
    env[ENV_DESTRUCTIVE_PG_SANDBOX_URL] = (
        f"postgresql+psycopg://mip_sandbox_owner:{VALID_SANDBOX_SECRET}@127.0.0.1:5439/mip_platform"
    )
    with pytest.raises(DestructiveDatabaseGuardError, match="protected database denylist") as exc_info:
        authorize_destructive_pg_test(env=env, identity_probe=_never_called_probe)
    assert VALID_SANDBOX_SECRET not in str(exc_info.value)

    # C2: URL looks valid, but live server reports connected DB is runtime `mip_platform`
    def spoofed_runtime_probe(_url: str) -> ConnectionIdentity:
        return ConnectionIdentity(
            database="mip_platform",
            user="mip_sandbox_owner",
            server_addr="127.0.0.1/32",
            server_port=5439,
            in_recovery=False,
        )

    with pytest.raises(DestructiveDatabaseGuardError, match="protected or unknown"):
        authorize_destructive_pg_test(env=_base_valid_env(), identity_probe=spoofed_runtime_probe)


# =============================================================================
# Scenario D — Shared development / shared integration database -> reject
# =============================================================================


@pytest.mark.parametrize("protected_db", ["mip_platform_test", "mip_platform_dev", "postgres", "template1"])
def test_guard_d_rejects_shared_development_and_integration_databases(protected_db: str):
    env = _base_valid_env()
    env[ENV_DESTRUCTIVE_PG_SANDBOX_URL] = (
        f"postgresql+psycopg://mip_sandbox_owner:{VALID_SANDBOX_SECRET}@127.0.0.1:5439/{protected_db}"
    )
    with pytest.raises(DestructiveDatabaseGuardError, match="protected database denylist") as exc_info:
        authorize_destructive_pg_test(env=env, identity_probe=_never_called_probe)
    assert VALID_SANDBOX_SECRET not in str(exc_info.value)


# =============================================================================
# Scenario E — Shared migration databases & fallback prohibition -> reject
# =============================================================================


@pytest.mark.parametrize("protected_mig_db", ["mip_platform_upgrade_test", "mip_platform_migration_test"])
def test_guard_e_rejects_shared_migration_databases_and_forbids_fallback(protected_mig_db: str):
    # E1: Direct targeting of protected upgrade/migration test DBs rejected
    env = _base_valid_env()
    env[ENV_DESTRUCTIVE_PG_SANDBOX_URL] = (
        f"postgresql+psycopg://mip_sandbox_owner:{VALID_SANDBOX_SECRET}@127.0.0.1:5439/{protected_mig_db}"
    )
    with pytest.raises(DestructiveDatabaseGuardError, match="protected database denylist"):
        authorize_destructive_pg_test(env=env, identity_probe=_never_called_probe)

    # E2: Unset sandbox URL NEVER falls back to MIP_TEST_UPGRADE_DATABASE_URL / MIP_TEST_MIGRATION_DATABASE_URL / DATABASE_URL
    env_fallback = _base_valid_env()
    env_fallback.pop(ENV_DESTRUCTIVE_PG_SANDBOX_URL)
    env_fallback["MIP_TEST_UPGRADE_DATABASE_URL"] = (
        "postgresql+psycopg://mip_sandbox_owner:pw@127.0.0.1:5439/mip_platform_upgrade_test"
    )
    env_fallback["MIP_TEST_MIGRATION_DATABASE_URL"] = (
        "postgresql+psycopg://mip_sandbox_owner:pw@127.0.0.1:5439/mip_platform_migration_test"
    )
    env_fallback["DATABASE_URL"] = "postgresql+psycopg://mip_app_user:pw@127.0.0.1:5433/mip_platform"
    with pytest.raises(DestructiveDatabaseGuardError, match="Fallback to runtime or shared test URLs"):
        authorize_destructive_pg_test(env=env_fallback, identity_probe=_never_called_probe)

    # E3: Endpoint collision with a known protected URL variable rejected even for a sandbox-named DB
    env_collide = _base_valid_env()
    with pytest.raises(DestructiveDatabaseGuardError, match="same endpoint as protected/shared variable"):
        authorize_destructive_pg_test(
            env=env_collide,
            known_protected_urls={"MIP_TEST_MIGRATION_DATABASE_URL": VALID_SANDBOX_URL},
            identity_probe=_never_called_probe,
        )


# =============================================================================
# Scenario F — Unexpected hostname -> reject
# =============================================================================


def test_guard_f_rejects_unexpected_hostname():
    # F1: Remote hostname in URL rejected
    env = _base_valid_env()
    env[ENV_DESTRUCTIVE_PG_SANDBOX_URL] = (
        f"postgresql+psycopg://mip_sandbox_owner:{VALID_SANDBOX_SECRET}"
        f"@prod-pg.internal:5439/{VALID_SANDBOX_DB}"
    )
    with pytest.raises(DestructiveDatabaseGuardError, match="not in allowed destructive sandbox hosts"):
        authorize_destructive_pg_test(env=env, identity_probe=_never_called_probe)

    # F2: Wildcard '*' in allowlist rejected
    env_wild = _base_valid_env()
    env_wild[ENV_DESTRUCTIVE_PG_ALLOWED_HOSTS] = "*"
    with pytest.raises(DestructiveDatabaseGuardError, match="Wildcard '\\*' is forbidden"):
        authorize_destructive_pg_test(env=env_wild, identity_probe=_never_called_probe)

    # F3: Live connected server IP differs from allowed hosts -> rejected
    def unexpected_server_ip_probe(_url: str) -> ConnectionIdentity:
        return ConnectionIdentity(
            database=VALID_SANDBOX_DB,
            user="mip_sandbox_owner",
            server_addr="10.20.30.40/32",
            server_port=5439,
            in_recovery=False,
        )

    with pytest.raises(DestructiveDatabaseGuardError, match="Connected server address"):
        authorize_destructive_pg_test(env=_base_valid_env(), identity_probe=unexpected_server_ip_probe)


# =============================================================================
# Scenario G — Unexpected port -> reject
# =============================================================================


def test_guard_g_rejects_unexpected_port():
    # G1: URL port not in allowed ports
    env = _base_valid_env()
    env[ENV_DESTRUCTIVE_PG_SANDBOX_URL] = (
        f"postgresql+psycopg://mip_sandbox_owner:{VALID_SANDBOX_SECRET}"
        f"@127.0.0.1:5432/{VALID_SANDBOX_DB}"
    )
    with pytest.raises(DestructiveDatabaseGuardError, match="not in allowed destructive sandbox ports"):
        authorize_destructive_pg_test(env=env, identity_probe=_never_called_probe)

    # G2: Live connected server port mismatch
    def unexpected_port_probe(_url: str) -> ConnectionIdentity:
        return ConnectionIdentity(
            database=VALID_SANDBOX_DB,
            user="mip_sandbox_owner",
            server_addr="127.0.0.1/32",
            server_port=5433,
            in_recovery=False,
        )

    with pytest.raises(DestructiveDatabaseGuardError, match="Connected server port"):
        authorize_destructive_pg_test(env=_base_valid_env(), identity_probe=unexpected_port_probe)


# =============================================================================
# Scenario H — Unexpected / forbidden database role -> reject
# =============================================================================


@pytest.mark.parametrize("bad_role", ["postgres", "mip_app_user", "mip_migration_owner", "other_role"])
def test_guard_h_rejects_unexpected_or_forbidden_database_role(bad_role: str):
    env = _base_valid_env()
    env[ENV_DESTRUCTIVE_PG_SANDBOX_URL] = (
        f"postgresql+psycopg://{bad_role}:{VALID_SANDBOX_SECRET}"
        f"@127.0.0.1:5439/{VALID_SANDBOX_DB}"
    )
    with pytest.raises(DestructiveDatabaseGuardError, match="Role"):
        authorize_destructive_pg_test(env=env, identity_probe=_never_called_probe)

    # Even if an operator attempts to allowlist `postgres`, forbidden denylist still blocks it
    if bad_role in {"postgres", "mip_app_user"}:
        env[ENV_DESTRUCTIVE_PG_ALLOWED_ROLES] = bad_role
        with pytest.raises(DestructiveDatabaseGuardError, match="forbidden"):
            authorize_destructive_pg_test(env=env, identity_probe=_never_called_probe)

    # Live connected user mismatch rejected
    def mismatched_role_probe(_url: str) -> ConnectionIdentity:
        return ConnectionIdentity(
            database=VALID_SANDBOX_DB,
            user="mip_migration_owner",
            server_addr="127.0.0.1/32",
            server_port=5439,
            in_recovery=False,
        )

    with pytest.raises(DestructiveDatabaseGuardError, match="Connected role"):
        authorize_destructive_pg_test(env=_base_valid_env(), identity_probe=mismatched_role_probe)


# =============================================================================
# Scenario I — Missing / invalid / unbound sandbox identity -> reject
# =============================================================================


@pytest.mark.parametrize("bad_id", [None, "", "test", "default", "sandbox", "ab", "bad/id!"])
def test_guard_i_rejects_missing_or_invalid_sandbox_identity(bad_id: str | None):
    env = _base_valid_env()
    if bad_id is None:
        env.pop(ENV_DESTRUCTIVE_PG_SANDBOX_ID)
    else:
        env[ENV_DESTRUCTIVE_PG_SANDBOX_ID] = bad_id
    with pytest.raises(DestructiveDatabaseGuardError, match=ENV_DESTRUCTIVE_PG_SANDBOX_ID):
        authorize_destructive_pg_test(env=env, identity_probe=_never_called_probe)


def test_guard_i_rejects_database_not_bound_to_sandbox_identity():
    env = _base_valid_env()
    env[ENV_DESTRUCTIVE_PG_SANDBOX_ID] = "other_sandbox_99"
    with pytest.raises(DestructiveDatabaseGuardError, match="bound to sandbox_id"):
        authorize_destructive_pg_test(env=env, identity_probe=_never_called_probe)


# =============================================================================
# Scenario J — Valid isolated sandbox identity -> passes with zero destructive SQL
# =============================================================================


def test_guard_j_accepts_valid_isolated_sandbox_identity_without_executing_sql():
    probed_urls: list[str] = []

    def tracking_probe(url: str) -> ConnectionIdentity:
        probed_urls.append(url)
        return _mock_valid_identity(url)

    auth = authorize_destructive_pg_test(
        env=_base_valid_env(),
        identity_probe=tracking_probe,
    )
    assert len(probed_urls) == 1
    assert auth.environment_class == DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST
    assert auth.sandbox_id == VALID_SANDBOX_ID
    assert auth.database == VALID_SANDBOX_DB
    assert auth.host == "127.0.0.1"
    assert auth.port == 5439
    assert auth.role == "mip_sandbox_owner"
    assert VALID_SANDBOX_SECRET not in auth.redacted_url
    assert VALID_SANDBOX_SECRET not in repr(auth)


# =============================================================================
# Scenario K — Helper module imports never cause extra pytest collection
# =============================================================================


def test_guard_k_helper_imports_never_cause_extra_pytest_collection():
    # 1. Verify tests/helpers/migration_validation.py defines zero `test_*` functions
    exported_test_names = [name for name in dir(migration_validation) if name.startswith("test_")]
    assert exported_test_names == [], f"Unexpected test_* symbols in helper module: {exported_test_names}"

    # 2. Verify NO `tests/test_*.py` module imports another `tests.test_*` module (eliminates incident root cause)
    offenders: list[str] = []
    for test_file in sorted((PROJECT_ROOT / "tests").glob("test_*.py")):
        tree = ast.parse(test_file.read_text(encoding="utf-8"), filename=str(test_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("tests.test_"):
                offenders.append(f"{test_file.name}:{node.lineno} -> from {node.module}")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("tests.test_"):
                        offenders.append(f"{test_file.name}:{node.lineno} -> import {alias.name}")
    assert offenders == [], f"Cross-test-module imports detected: {offenders}"

    # 3. Verify pytest --collect-only on tests/test_m6_migration_safety_coverage.py collects strictly 4 tests
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/test_m6_migration_safety_coverage.py",
            "--collect-only",
            "-q",
        ],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    collected = [line.strip() for line in proc.stdout.splitlines() if "::test_" in line]
    assert len(collected) == 4, f"Expected strictly 4 collected tests, got {collected}"
    assert not any("test_tg02" in item or "test_m2_live_postgresql" in item for item in collected)


# =============================================================================
# Scenario L — Direct execution of destructive test without auth fails closed
# =============================================================================


@pytest.mark.parametrize(
    "node_id",
    [
        "tests/test_m1_postgresql_foundation.py::test_tg02_existing_postgresql_at_revision_0002_upgrade_to_head",
        "tests/test_m2_catalog_seed_and_migration.py::test_m2_live_postgresql_migration_on_dedicated_migration_test_db",
    ],
)
def test_guard_l_direct_destructive_test_execution_without_opt_in_fails_closed(node_id: str):
    """Verify invoking either destructive test directly without opt-in fails before any DB connection."""
    clean_env = os.environ.copy()
    clean_env.pop(ENV_ENABLE_DESTRUCTIVE_PG_TESTS, None)
    clean_env.pop(ENV_DESTRUCTIVE_PG_SANDBOX_URL, None)
    clean_env.pop(ENV_DESTRUCTIVE_PG_SANDBOX_ID, None)

    proc = subprocess.run(
        [sys.executable, "-m", "pytest", node_id, "-q", "--tb=short"],
        cwd=str(PROJECT_ROOT),
        env=clean_env,
        capture_output=True,
        text=True,
        check=False,
    )
    combined = proc.stdout + proc.stderr
    assert proc.returncode != 0, f"Destructive test unexpectedly succeeded without opt-in:\n{combined}"
    assert "SAFETY GUARD BLOCKED" in combined, f"Expected SAFETY GUARD BLOCKED failure:\n{combined}"
    assert "DROP SCHEMA" not in combined


@pytest.mark.parametrize(
    ("node_id", "protected_db"),
    [
        (
            "tests/test_m1_postgresql_foundation.py::test_tg02_existing_postgresql_at_revision_0002_upgrade_to_head",
            "mip_platform_upgrade_test",
        ),
        (
            "tests/test_m2_catalog_seed_and_migration.py::test_m2_live_postgresql_migration_on_dedicated_migration_test_db",
            "mip_platform_migration_test",
        ),
    ],
)
def test_guard_l2_direct_destructive_test_with_opt_in_still_rejects_protected_db_url(
    node_id: str, protected_db: str
):
    """Even when opt-in is enabled with a protected DB URL, pytest_runtest_setup fails closed before fixture/body."""
    attack_env = os.environ.copy()
    attack_env[ENV_ENABLE_DESTRUCTIVE_PG_TESTS] = "1"
    attack_env[ENV_DESTRUCTIVE_PG_SANDBOX_ID] = VALID_SANDBOX_ID
    attack_env[ENV_DESTRUCTIVE_PG_SANDBOX_URL] = (
        f"postgresql+psycopg://mip_sandbox_owner:{VALID_SANDBOX_SECRET}@127.0.0.1:5433/{protected_db}"
    )

    proc = subprocess.run(
        [sys.executable, "-m", "pytest", node_id, "-q", "--tb=short"],
        cwd=str(PROJECT_ROOT),
        env=attack_env,
        capture_output=True,
        text=True,
        check=False,
    )
    combined = proc.stdout + proc.stderr
    assert proc.returncode == 1, f"Protected DB target was not rejected:\n{combined}"
    assert "SAFETY GUARD BLOCKED (pytest_runtest_setup)" in combined, combined
    assert "ERROR at setup of" in combined, combined
    assert node_id in combined, combined
    assert "destructive_pg_migration" in combined, combined
    assert "DROP SCHEMA" not in combined
    assert VALID_SANDBOX_SECRET not in combined


# =============================================================================
# Environment Classification & Credential Redaction Verification
# =============================================================================


def test_environment_classification_all_five_classes_and_credential_redaction():
    assert (
        classify_database_environment("postgresql+psycopg://mip_app_user:pw@127.0.0.1:5433/mip_platform")
        == DatabaseEnvironmentClass.RUNTIME
    )
    assert (
        classify_database_environment("postgresql+psycopg://dev:pw@127.0.0.1:5433/mip_platform_dev")
        == DatabaseEnvironmentClass.SHARED_DEVELOPMENT
    )
    assert (
        classify_database_environment("postgresql+psycopg://owner:pw@127.0.0.1:5433/mip_platform_test")
        == DatabaseEnvironmentClass.SHARED_INTEGRATION_TEST
    )
    assert (
        classify_database_environment(
            VALID_SANDBOX_URL,
            declared_class=DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST,
            sandbox_id=VALID_SANDBOX_ID,
        )
        == DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST
    )
    assert (
        classify_database_environment(
            "postgresql+psycopg://owner:pw@127.0.0.1:5433/mip_platform_test",
            read_only=True,
        )
        == DatabaseEnvironmentClass.READ_ONLY_INSPECTION
    )

    # Attempting to misclassify shared/runtime DB as disposable fails closed
    with pytest.raises(DestructiveDatabaseGuardError, match="Environment classification conflict"):
        classify_database_environment(
            "postgresql+psycopg://owner:pw@127.0.0.1:5433/mip_platform_test",
            declared_class=DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST,
            sandbox_id=VALID_SANDBOX_ID,
        )

    redacted = redact_database_url(VALID_SANDBOX_URL)
    assert VALID_SANDBOX_SECRET not in redacted
    assert "***" in redacted
