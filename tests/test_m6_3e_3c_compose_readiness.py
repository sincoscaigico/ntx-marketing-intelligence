"""M6.3E-3C Static Verification Tests — Docker Compose & Container Environment Readiness.

Strictly static YAML/text verification with ZERO Docker CLI/daemon dependency
and ZERO PostgreSQL connections. Validates `docker-compose.yml`,
`.env.docker.example`, `.gitignore`, and `docs/M6_3E_3_CONTAINERIZATION_GUIDE.md`.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
COMPOSE_PATH = REPO_ROOT / "docker-compose.yml"
ENV_EXAMPLE_PATH = REPO_ROOT / ".env.docker.example"
GUIDE_PATH = REPO_ROOT / "docs" / "operations" / "containerization_guide.md"
GITIGNORE_PATH = REPO_ROOT / ".gitignore"


@pytest.fixture(scope="module")
def compose_raw() -> str:
    assert COMPOSE_PATH.is_file(), "Root docker-compose.yml must exist"
    return COMPOSE_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def compose_data(compose_raw: str) -> dict[str, Any]:
    parsed = yaml.safe_load(compose_raw)
    assert isinstance(parsed, dict), "docker-compose.yml must parse to a YAML mapping"
    return parsed


@pytest.fixture(scope="module")
def env_example_raw() -> str:
    assert ENV_EXAMPLE_PATH.is_file(), ".env.docker.example must exist"
    return ENV_EXAMPLE_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def env_example_kv(env_example_raw: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in env_example_raw.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        assert "=" in s, f"Invalid env line in .env.docker.example: {line!r}"
        k, v = s.split("=", 1)
        result[k.strip()] = v.strip()
    return result


@pytest.fixture(scope="module")
def guide_raw() -> str:
    assert GUIDE_PATH.is_file(), "docs/operations/containerization_guide.md must exist"
    return GUIDE_PATH.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 1. Service Inventory & Migration Safety
# ---------------------------------------------------------------------------


def test_compose_services_and_profile_gated_migration_service(compose_data: dict[str, Any]) -> None:
    services = compose_data.get("services")
    assert isinstance(services, dict)
    assert set(services.keys()) == {"postgres", "mip-migrate", "mip-backend"}
    # `mip-migrate` (added in M6.3E-3D) must remain strictly profile-gated (never default)
    assert services["mip-migrate"].get("profiles") == ["migrate"]
    assert "profiles" not in services["postgres"]
    for svc_name in services:
        assert "seed" not in svc_name.lower()


def test_no_automatic_migration_or_seed_commands(compose_data: dict[str, Any]) -> None:
    services = compose_data["services"]
    for svc_name, svc in services.items():
        for field in ("command", "entrypoint"):
            val = svc.get(field)
            if val is None:
                continue
            rendered = " ".join(val) if isinstance(val, list) else str(val)
            lowered = rendered.lower()
            for forbidden in ("seed_", "bootstrap_admin", "initdb"):
                assert forbidden not in lowered, f"{svc_name}.{field} must not run {forbidden}"
            if svc_name != "mip-migrate":
                for forbidden in ("alembic", "upgrade head"):
                    assert forbidden not in lowered, f"{svc_name}.{field} must not run {forbidden}"
        # No /docker-entrypoint-initdb.d bind mounts
        for vol in svc.get("volumes") or []:
            vol_str = str(vol).lower()
            assert "docker-entrypoint-initdb.d" not in vol_str


# ---------------------------------------------------------------------------
# 2. PostgreSQL 16.16 Service Design & Isolation
# ---------------------------------------------------------------------------


def test_postgres_image_volume_healthcheck_and_network_isolation(compose_data: dict[str, Any]) -> None:
    pg = compose_data["services"]["postgres"]
    assert pg.get("image") == "postgres:16.16"
    # No published ports on PostgreSQL
    assert not pg.get("ports"), "PostgreSQL must not publish any host ports"
    # Attached ONLY to mip_internal
    pg_nets = pg.get("networks")
    assert pg_nets == ["mip_internal"] or (isinstance(pg_nets, dict) and set(pg_nets.keys()) == {"mip_internal"})
    # Persistent Compose-managed named volume (no host bind mount)
    pg_vols = pg.get("volumes") or []
    assert any(
        isinstance(v, str) and v.startswith("mip_pgdata:/var/lib/postgresql/data")
        for v in pg_vols
    )
    for v in pg_vols:
        v_str = str(v)
        assert not v_str.startswith(("/", "./", "../", "C:", "c:")), (
            f"PostgreSQL volume must not bind-mount host path: {v_str}"
        )
    # pg_isready healthcheck
    hc = pg.get("healthcheck") or {}
    hc_test = " ".join(hc.get("test", [])) if isinstance(hc.get("test"), list) else str(hc.get("test", ""))
    assert "pg_isready" in hc_test
    # Bootstrap password via file-backed secret, distinct from app/migration roles
    pg_env = pg.get("environment") or {}
    assert pg_env.get("POSTGRES_USER") == "postgres"
    assert pg_env.get("POSTGRES_DB") == "postgres"
    assert pg_env.get("POSTGRES_PASSWORD_FILE") == "/run/secrets/postgres_bootstrap_password"
    assert "POSTGRES_PASSWORD" not in pg_env
    assert "postgres_bootstrap_password" in (pg.get("secrets") or [])


# ---------------------------------------------------------------------------
# 3. Networks & Persistent Volume Policy
# ---------------------------------------------------------------------------


def test_networks_and_managed_volume_policy(compose_data: dict[str, Any]) -> None:
    networks = compose_data.get("networks") or {}
    assert "mip_edge" in networks
    assert "mip_internal" in networks
    assert networks["mip_internal"].get("internal") is True
    assert networks["mip_edge"].get("internal") is not True

    volumes = compose_data.get("volumes") or {}
    assert "mip_pgdata" in volumes
    pg_vol_cfg = volumes["mip_pgdata"] or {}
    assert pg_vol_cfg.get("external") is not True


# ---------------------------------------------------------------------------
# 4. Backend Service Hardening, Profile Gating & Loopback Exposure
# ---------------------------------------------------------------------------


def test_backend_profile_networks_loopback_and_depends_on(compose_data: dict[str, Any]) -> None:
    be = compose_data["services"]["mip-backend"]
    # Opt-in profile gating
    profiles = be.get("profiles") or []
    assert "application" in profiles and len(profiles) >= 1
    # Networks: edge + internal
    be_nets = be.get("networks")
    assert set(be_nets) == {"mip_edge", "mip_internal"}
    # Loopback-only API port
    ports = be.get("ports") or []
    assert len(ports) == 1
    assert str(ports[0]) == "127.0.0.1:8000:8000"
    # depends_on postgres service_healthy
    depends = be.get("depends_on") or {}
    assert depends.get("postgres", {}).get("condition") == "service_healthy"
    # Uses Dockerfile CMD (no command override running migrations/seeds)
    assert "command" not in be
    assert "entrypoint" not in be


def test_backend_non_root_readonly_capabilities_tmpfs_and_shutdown(compose_data: dict[str, Any]) -> None:
    be = compose_data["services"]["mip-backend"]
    assert str(be.get("user")) == "10001:10001"
    assert be.get("read_only") is True
    assert "no-new-privileges:true" in (be.get("security_opt") or [])
    assert "ALL" in (be.get("cap_drop") or [])
    assert be.get("stop_grace_period") is not None

    tmpfs_entries = be.get("tmpfs") or []
    assert len(tmpfs_entries) == 2
    targets = {str(item).split(":", 1)[0] for item in tmpfs_entries}
    assert targets == {"/tmp", "/app/backend/artifacts/ml/experiments"}
    exp_entry = next(str(item) for item in tmpfs_entries if str(item).startswith("/app/backend/artifacts/ml/experiments"))
    assert "uid=10001" in exp_entry and "gid=10001" in exp_entry


def test_backend_optional_dataset_mount_is_readonly_if_declared(
    compose_data: dict[str, Any], compose_raw: str
) -> None:
    be = compose_data["services"]["mip-backend"]
    # If any active volume mounts are declared on backend, they must be read-only and never mount all of data/ rw
    for vol in be.get("volumes") or []:
        if isinstance(vol, dict):
            assert vol.get("read_only") is True
            assert not str(vol.get("source", "")).rstrip("/").endswith("data")
        else:
            s = str(vol)
            assert s.endswith(":ro"), f"Declared backend bind mount must be read-only: {s}"
    # Documented optional CSV mount must reference canonical CSV read-only
    assert "Coffeeshop_Personalization_Campaign_Data.csv" in compose_raw
    assert "read_only: true" in compose_raw


# ---------------------------------------------------------------------------
# 5. Secrets & Environment Hygiene (Zero Hardcoded Secrets / Zero Host .env)
# ---------------------------------------------------------------------------


def test_compose_file_backed_secrets_and_no_env_file_mount(
    compose_data: dict[str, Any], compose_raw: str
) -> None:
    be = compose_data["services"]["mip-backend"]
    be_env = be.get("environment") or {}
    assert "env_file" not in be, "Must not mount host .env via env_file into mip-backend"

    # Required M6.3E-2 *_FILE secret paths
    assert be_env.get("DATABASE_URL_FILE") == "/run/secrets/mip_database_url"
    assert be_env.get("MIP_JWT_SECRET_KEY_FILE") == "/run/secrets/mip_jwt_secret_key"
    assert be_env.get("MIP_INTAKE_HMAC_SECRET_FILE") == "/run/secrets/mip_intake_hmac_secret"
    # Direct secret vars must NOT be set alongside *_FILE
    for direct_secret in ("DATABASE_URL", "MIP_JWT_SECRET_KEY", "MIP_INTAKE_HMAC_SECRET", "MIP_METRICS_TOKEN", "GEMINI_API_KEY"):
        assert direct_secret not in be_env

    # Metrics disabled by default
    assert "false" in str(be_env.get("MIP_METRICS_ENABLED", "")).lower()

    # Required backend secrets mounted
    be_secrets = set(be.get("secrets") or [])
    assert {"mip_database_url", "mip_jwt_secret_key", "mip_intake_hmac_secret"}.issubset(be_secrets)

    # Top-level secrets are all file-backed under ./secrets/
    top_secrets = compose_data.get("secrets") or {}
    for name in ("postgres_bootstrap_password", "mip_database_url", "mip_jwt_secret_key", "mip_intake_hmac_secret"):
        assert name in top_secrets
        file_ref = str(top_secrets[name].get("file", ""))
        assert file_ref.startswith("./secrets/"), f"Secret {name} must point to ./secrets/: {file_ref}"

    # No actual secret files tracked or committed in Git under ./secrets/
    tracked_secrets = subprocess.check_output(
        ["git", "-C", str(REPO_ROOT), "ls-files", "--", "secrets"],
        text=True,
    ).strip()
    assert tracked_secrets == "", f"Secret files must never be tracked in Git: {tracked_secrets}"

    gitignore_lines = [
        ln.strip()
        for ln in GITIGNORE_PATH.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    assert "secrets/" in gitignore_lines, ".gitignore must exclude secrets/"

    secrets_dir = REPO_ROOT / "secrets"
    if secrets_dir.exists():
        # Enumerate path metadata only — NEVER open, read, hash, or modify secret files.
        secret_rel_paths = [
            f"secrets/{entry.name}" for entry in sorted(secrets_dir.iterdir(), key=lambda p: p.name)
        ]
        if secret_rel_paths:
            check_ignore = subprocess.run(
                ["git", "-C", str(REPO_ROOT), "check-ignore", "--", *secret_rel_paths],
                capture_output=True,
                text=True,
                check=False,
            )
            ignored_paths = {ln.strip() for ln in check_ignore.stdout.splitlines() if ln.strip()}
            assert check_ignore.returncode == 0, (
                f"Every runtime secret path under ./secrets/ must be Git-ignored: {check_ignore.stderr}"
            )
            assert set(secret_rel_paths).issubset(ignored_paths), (
                f"Unignored runtime secret paths detected: {sorted(set(secret_rel_paths) - ignored_paths)}"
            )

    # No secret literals or host/incident DB references in docker-compose.yml
    non_comment = "\n".join(
        ln for ln in compose_raw.splitlines() if ln.strip() and not ln.strip().startswith("#")
    )
    for forbidden in (
        "5433",
        "mip_platform_upgrade_test",
        "mip_platform_migration_test",
        "platform.db",
        "demo_platform.db",
        "Mip@2026",
        "CHANGE_ME_DEV_PASSWORD",
    ):
        assert forbidden not in non_comment, f"Forbidden reference in docker-compose.yml: {forbidden}"


def test_env_docker_example_non_secret_contract(
    env_example_kv: dict[str, str], env_example_raw: str
) -> None:
    expected_exact = {
        "MIP_APP_ENV": "production",
        "MIP_REQUIRE_POSTGRESQL": "1",
        "MIP_ENABLE_API_DOCS": "false",
        "MIP_ENABLE_DESTRUCTIVE_PG_TESTS": "0",
        "MIP_TRUST_TESTCLIENT_FORWARDED_HEADERS": "false",
        "MIP_TRUSTED_PROXIES": "",
        "MIP_DATA_DIR": "/app/data",
        "MIP_ML_ARTIFACT_DIR": "/app/backend/artifacts/ml",
        "WEB_CONCURRENCY": "1",
        "MIP_METRICS_ENABLED": "false",
        "MIP_DB_SSLMODE": "prefer",
        "MIP_DB_REQUIRE_TLS": "false",
    }
    for key, expected_val in expected_exact.items():
        assert env_example_kv.get(key) == expected_val, f".env.docker.example {key}={env_example_kv.get(key)!r}"

    # Explicit HTTPS CORS origin placeholder (no wildcard)
    cors = env_example_kv.get("CORS_ORIGINS", "")
    assert cors.startswith("https://") and "*" not in cors

    # No secret keys defined as active env entries in .env.docker.example
    for forbidden_key in (
        "DATABASE_URL",
        "POSTGRES_PASSWORD",
        "MIP_JWT_SECRET_KEY",
        "MIP_INTAKE_HMAC_SECRET",
        "MIP_METRICS_TOKEN",
        "GEMINI_API_KEY",
    ):
        assert forbidden_key not in env_example_kv

    # No port 5433 or incident DB references
    for forbidden in ("5433", "mip_platform_upgrade_test", "mip_platform_migration_test"):
        assert forbidden not in env_example_raw


# ---------------------------------------------------------------------------
# 6. .gitignore & Documentation Honesty Checks
# ---------------------------------------------------------------------------


def test_gitignore_excludes_secrets_and_env_docker_but_preserves_example() -> None:
    lines = [ln.strip() for ln in GITIGNORE_PATH.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.strip().startswith("#")]
    assert "secrets/" in lines
    assert ".env" in lines
    assert ".env.*" in lines
    assert "!.env.docker.example" in lines
    # Negation must appear after `.env.*`
    assert lines.index("!.env.docker.example") > lines.index(".env.*")


def test_containerization_guide_honesty_and_safety_boundaries(guide_raw: str) -> None:
    required_phrases = [
        "INCIDENT OPEN — DATABASE MODIFICATION CONFIRMED",
        "not installed",
        "--env-file .env.docker",
        "-p mip_sandbox_",
        "application",
        "M6.3E-3D",
        "M6.3E-4",
        "pg_isready",
        "/health/ready",
        "Coffeeshop_Personalization_Campaign_Data.csv",
        "read_only: true",
        "down -v",
    ]
    for phrase in required_phrases:
        assert phrase in guide_raw, f"Guide missing required documentation phrase: {phrase!r}"

    # Must not contain commands targeting port 5433
    assert "5433" not in guide_raw
    # Must not contain embedded real credentials
    assert not re.search(r"postgres(?:ql)?(?:\+\w+)?://[^:\s]+:(?!<)[^@\s]+@", guide_raw)


def test_dockerfile_and_compose_readonly_csv_mount_target_readiness(compose_raw: str) -> None:
    df_text = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    # /app/data/raw must be pre-created read-only (0555) in Dockerfile without copying datasets
    assert "/app/data/raw" in df_text
    assert "chmod 0555" in df_text and "/app/data /app/data/raw" in df_text
    assert "COPY" in df_text and "Coffeeshop_Personalization_Campaign_Data.csv" not in df_text
    # Compose documents reliable read-only directory bind mount ./data/raw -> /app/data/raw
    assert "source: ./data/raw" in compose_raw
    assert "target: /app/data/raw" in compose_raw
    assert "read_only: true" in compose_raw
