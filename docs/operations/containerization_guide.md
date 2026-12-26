# M6.3E-3 — Containerization & Docker Compose Guide

> - **Project:** Marketing Intelligence Platform (MIP) — Academic Capstone
> - **Stage:** `M6.3E-3C / M6.3E-3D` (Docker Compose, Container Environment & Explicit Migration Runner)
> - **Validation Status:** **STATIC & UNIT VERIFICATION ONLY — DOCKER RUNTIME VALIDATION PENDING** *(Docker CLI, Docker Engine, and Docker Compose v2 are not installed on the current workstation; do not treat this guide as proof of production readiness or live container/migration execution.)*
> - **Open Safety Incident:** **`INCIDENT OPEN — DATABASE MODIFICATION CONFIRMED`** ([`M6_TEST_DATABASE_SAFETY_INCIDENT_REVIEW.md`](./M6_TEST_DATABASE_SAFETY_INCIDENT_REVIEW.md)) — **NOT RESOLVED**

---

## 1. Architecture & Service Responsibilities

The container topology defined in [`../docker-compose.yml`](../docker-compose.yml) implements the minimal service boundary from [`M6_3A_DOCKER_COMPATIBLE_DATABASE_ARCHITECTURE.md`](./M6_3A_DOCKER_COMPATIBLE_DATABASE_ARCHITECTURE.md) with explicit profile gating and zero automatic database mutation:

| Service | Image / Build | Profile | Networks | Published Ports | Responsibility |
|---|---|---|---|---|---|
| **`postgres`** | `postgres:16.16` (official) | Default | `mip_internal` only | **None** (never published to host) | Runs PostgreSQL `16.16` with persistent Compose-managed volume `mip_pgdata` and `pg_isready` liveness check. Uses official bootstrap initialization only (`POSTGRES_USER=postgres`, `POSTGRES_DB=postgres`). |
| **`mip-migrate`** | Built from [`../Dockerfile`](../Dockerfile) (`python:3.11-slim`, non-root `10001:10001`) | **`migrate` (opt-in one-shot)** | `mip_internal` only | **None** | Explicit one-shot Alembic runner (`alembic upgrade head`, `restart: "no"`) using `MIP_MIGRATION_DATABASE_URL_FILE` (`mip_migration_owner` only) with fail-closed production guardrails. Does **not** create roles, create `mip_platform`, or seed catalogs. |
| **`mip-backend`** | Built from [`../Dockerfile`](../Dockerfile) (`python:3.11-slim`, non-root `10001:10001`) | **`application` (opt-in)** | `mip_edge` + `mip_internal` | `127.0.0.1:8000:8000` (loopback only) | Runs FastAPI via exec-form Uvicorn (`WEB_CONCURRENCY=1`), read-only root filesystem, dropped Linux capabilities, `no-new-privileges:true`, and file-backed `M6.3E-2` secrets. Never triggers or depends on `mip-migrate`. |

### Explicitly Prohibited Automatic Operations
- **No role/database bootstrap SQL or init scripts:** No `/docker-entrypoint-initdb.d/` scripts exist. Roles (`mip_migration_owner`, `mip_app_user`) and `mip_platform` must be provisioned beforehand by a DBA via an independently approved procedure.
- **No automatic migration or seeding on startup:** Ordinary `docker compose up` starts only `postgres`; neither `postgres` nor `mip-backend` executes Alembic or catalog seeding automatically.

---

## 2. Network Topology & Persistent Volume Behavior

- **`mip_edge`** (`driver: bridge`): Application-facing bridge network attached **only** to `mip-backend` (and future reverse proxy / frontend containers). `postgres` is **never** connected to `mip_edge`.
- **`mip_internal`** (`driver: bridge`, `internal: true`): Isolated backend network with no external ingress/egress. Both `postgres` and `mip-backend` attach here so FastAPI reaches PostgreSQL strictly over internal Docker DNS (`postgres:5432`).
- **Persistent Volume (`mip_pgdata`):**
  - Declared as a Compose-managed, project-scoped named volume (`mip_pgdata:`) mounted at `/var/lib/postgresql/data` with `PGDATA=/var/lib/postgresql/data/pgdata`.
  - **Never** declared `external: true` and **never** bind-mounted to any host PostgreSQL data directory.
  - Volume isolation depends on passing a unique Compose project name (`-p <unique_project_name>`) on every command.

---

## 3. Environment & Secret Preparation (Placeholders Only)

### Step 3.1 — Non-Secret Environment File (`.env.docker`)

Copy [`../.env.docker.example`](../.env.docker.example) to `.env.docker` (gitignored; never commit `.env.docker`) and adjust non-secret settings such as `CORS_ORIGINS` (`https://...`) and `MIP_TRUSTED_PROXIES`:

```powershell
Copy-Item .env.docker.example .env.docker
```

**Important:** Always pass `--env-file .env.docker` on every `docker compose` command so Compose does **not** fall back to any host root `.env` file. Never mount host `.env` or `backend/.env` into the container (combining `.env` variables with `*_FILE` causes `M6.3E-2` dual-source conflict errors by design).

### Step 3.2 — File-Backed Secrets (`./secrets/`, Gitignored)

Create a local `./secrets/` directory (ignored by [`../.gitignore`](../.gitignore) and [`../.dockerignore`](../.dockerignore)) and populate one UTF-8 single-value file per secret (never commit real values):

| Compose Secret | Host File Path | Container Mount Path | Expected Value Format (Placeholders Only) |
|---|---|---|---|
| `postgres_bootstrap_password` | `./secrets/postgres_bootstrap_password.txt` | `/run/secrets/postgres_bootstrap_password` | `<STRONG_POSTGRES_BOOTSTRAP_PASSWORD>` (bootstrap `postgres` superuser only) |
| `mip_migration_database_url` | `./secrets/mip_migration_database_url.txt` | `/run/secrets/mip_migration_database_url` | `postgresql+psycopg://mip_migration_owner:<MIGRATION_OWNER_PASSWORD>@postgres:5432/mip_platform` (`mip-migrate` only; percent-encode URL-special password chars) |
| `mip_database_url` | `./secrets/mip_database_url.txt` | `/run/secrets/mip_database_url` | `postgresql+psycopg://mip_app_user:<APP_USER_PASSWORD>@postgres:5432/mip_platform` (`mip-backend` only) |
| `mip_jwt_secret_key` | `./secrets/mip_jwt_secret_key.txt` | `/run/secrets/mip_jwt_secret_key` | `<32_PLUS_CHAR_HIGH_ENTROPY_JWT_SECRET>` |
| `mip_intake_hmac_secret` | `./secrets/mip_intake_hmac_secret.txt` | `/run/secrets/mip_intake_hmac_secret` | `<32_PLUS_CHAR_HIGH_ENTROPY_HMAC_SECRET>` |
| `mip_metrics_token` *(optional)* | `./secrets/mip_metrics_token.txt` | `/run/secrets/mip_metrics_token` | `<HIGH_ENTROPY_METRICS_TOKEN>` *(only if `MIP_METRICS_ENABLED=true` and uncommented in `docker-compose.yml`)* |

**Role Separation Contract (from [`M6_3B_DATABASE_TRANSITION_RUNBOOK.md`](./M6_3B_DATABASE_TRANSITION_RUNBOOK.md)):**
- **`postgres`**: Bootstrap superuser used exclusively for initial cluster/role/database provisioning — never used by `mip-backend`.
- **`mip_migration_owner`**: Non-superuser DDL owner of `mip_platform` used exclusively for controlled Alembic migrations (M6.3E-3D+).
- **`mip_app_user`**: Least-privilege DML runtime role used by `mip-backend` via `DATABASE_URL_FILE` (strictly append-only on `audit_logs`).

---

## 4. Local Bridge TLS vs. Production TLS Requirement

- **Local isolated Compose bridge (`M6.3E-3C` default):** `.env.docker.example` sets `MIP_DB_SSLMODE=prefer` and `MIP_DB_REQUIRE_TLS=false` because the default `postgres:16.16` service does not ship with TLS server certificates in this stage. When `MIP_APP_ENV=production` and TLS is not enforced, `mip-backend` emits an explicit startup warning by design.
- **Production / untrusted network requirement:** Local bridge defaults are **not** production TLS validation. Production deployments must configure PostgreSQL server TLS, mount the trusted CA bundle read-only, and set `MIP_DB_SSLMODE=verify-full`, `MIP_DB_SSLROOTCERT=/run/secrets/pg_ca.crt`, and `MIP_DB_REQUIRE_TLS=true` (validated separately in **`M6.3E-4`**).

---

## 5. Safe Operational Order & Profile Gating (Future Authorized Docker Execution)

> **Reminder:** Do **not** execute these commands until Docker Engine + Compose v2 are installed and explicitly authorized. Every command uses a dedicated `-p` project name and `--env-file .env.docker` for strict isolation.

Follow this exact 6-step sequence (never skip or automate steps 2–4):

### Step 5.1 — Start PostgreSQL Only (Default Profile)

```bash
docker compose -p mip_sandbox_<id> --env-file .env.docker up -d
```

Default `up -d` starts **only** `postgres` on `mip_internal`. `pg_isready` (`healthy`) verifies PostgreSQL server availability **only** — NOT role provisioning or schema readiness.

### Step 5.2 — Independently Approved DBA Role & Database Provisioning (Deferred Prerequisite)

Before running `mip-migrate`, a DBA must provision the required roles and target database through a separately reviewed and approved procedure (no role creation SQL is invented or embedded in Compose):
- Create non-superuser `mip_migration_owner` and least-privilege `mip_app_user` (never grant superuser to `mip_migration_owner`).
- Create database `mip_platform` owned by `mip_migration_owner` (`REVOKE ALL FROM PUBLIC`, `GRANT CONNECT TO mip_app_user`) as documented in [`M6_3B_DATABASE_TRANSITION_RUNBOOK.md`](./M6_3B_DATABASE_TRANSITION_RUNBOOK.md).

### Step 5.3 — Explicitly Run One-Shot Schema Migration (`migrate` Profile)

```bash
docker compose -p mip_sandbox_<id> --env-file .env.docker --profile migrate run --rm mip-migrate
```

`mip-migrate` resolves `MIP_MIGRATION_DATABASE_URL_FILE` fail-closed (requiring exact `postgresql+psycopg`, `mip_migration_owner`, `mip_platform`, non-placeholder credentials, non-localhost host, and rejecting unsafe host PostgreSQL ports) and executes `alembic upgrade head`. If roles, database, or secret prerequisites are missing, it exits non-zero without mutating state.

### Step 5.4 — Verify Migration Exit Code, Schema Revision & Least-Privilege Grants

Confirm `mip-migrate` exited with code `0`, `alembic_version` equals `0005_m6_1c_database_hardening`, least-privilege `mip_app_user` DML grants (and append-only `audit_logs`) are applied, and canonical catalogs + initial admin bootstrap are completed per [`M6_3B_DATABASE_TRANSITION_RUNBOOK.md`](./M6_3B_DATABASE_TRANSITION_RUNBOOK.md).

### Step 5.5 — Enable Backend Service (`application` Profile)

Only after Step 5.4 succeeds:

```bash
docker compose -p mip_sandbox_<id> --env-file .env.docker --profile application up -d
```

### Step 5.6 — Verify Backend Readiness Separately

Confirm `GET http://127.0.0.1:8000/health/live` returns `200` and `GET http://127.0.0.1:8000/health/ready` returns `200` (`schema_initialized: true`).

---

## 6. Optional Read-Only Dataset Mount

The canonical CSV dataset is **never** copied into the Docker image (excluded by [`../.dockerignore`](../.dockerignore) and omitted from [`../Dockerfile`](../Dockerfile)).

- **Core inference endpoints (`GET /api/v1/ml/models`, `POST /api/v1/ml/predict`) and PostgreSQL analytics:** Do **not** require the CSV mount.
- **CSV-dependent diagnostic endpoints (`GET /api/v1/ml/explainability`, `GET /api/v1/ml/diagnostics`, `GET /api/v1/ml/benchmarks`):** Require the canonical CSV at `MIP_DATA_DIR/raw/Coffeeshop_Personalization_Campaign_Data.csv`.

To supply the dataset safely at runtime (never mount all of `data/` read-write), ensure the host directory `./data/raw` exists and contains `Coffeeshop_Personalization_Campaign_Data.csv`, then uncomment the read-only directory bind mount in `docker-compose.yml`:
- **Host source directory:** `./data/raw` (must contain `Coffeeshop_Personalization_Campaign_Data.csv`)
- **Container target directory:** `/app/data/raw` (pre-created empty and read-only `0555` inside [`../Dockerfile`](../Dockerfile) so `read_only: true` on `mip-backend` remains strictly intact)
- **Mode:** `read_only: true`

---

## 7. Healthchecks, Filesystem Hardening & Graceful Shutdown

- **PostgreSQL `pg_isready` healthcheck:** Verifies database server liveness only — **never** schema readiness.
- **Backend `/health/live` (container `HEALTHCHECK`):** Python stdlib probe checking process liveness only (zero DB dependency).
- **Backend `/health/ready`:** Verifies both PostgreSQL connectivity (`SELECT 1`) **and** `alembic_version` presence (`200` ready vs `503` unmigrated/disconnected). Use `/health/ready` (not `pg_isready`) to verify application readiness.
- **Filesystem & Process Hardening:** `mip-backend` runs as `10001:10001` (`mip`) with `read_only: true`, `cap_drop: [ALL]`, `no-new-privileges:true`, root-owned `0444` production ML bundles, and writable `tmpfs` strictly limited to `/tmp` (`64m`) and `/app/backend/artifacts/ml/experiments` (`32m`, `uid=10001,gid=10001,mode=0750`).
- **Graceful Shutdown:** `Dockerfile` uses exec-form `CMD ["uvicorn", ...]` and `docker-compose.yml` configures `stop_grace_period: 30s`, ensuring `SIGTERM` reaches Uvicorn directly and invokes FastAPI lifespan shutdown (`engine.dispose()`).

---

## 8. Safe Cleanup (Dedicated Project Name Only)

When tearing down a future isolated validation sandbox, always specify the exact sandbox `-p` project name and `--env-file .env.docker`:

```bash
# Stop containers while preserving the sandbox volume
docker compose -p mip_sandbox_<id> --env-file .env.docker --profile application down

# Stop containers AND delete ONLY this sandbox's Compose-managed volume
docker compose -p mip_sandbox_<id> --env-file .env.docker --profile application down -v
```

> **CRITICAL WARNING:** **NEVER** run `docker compose down -v` without verifying the exact `-p` project name, and **NEVER** run destructive teardown against unrelated Compose projects or any host database. Host PostgreSQL instances and the open incident databases (`mip_platform_upgrade_test`, `mip_platform_migration_test`) are strictly isolated from this Compose configuration and must never be touched.

---

## 9. Known Limitations & Pending Validation

1. **Docker not installed on current workstation:** Neither `docker build`, `docker compose config`/`up`, nor live `mip-migrate` execution has been performed yet. All verification in `M6.3E-3C/3D` is static and unit validation only.
2. **Not production-ready:** Live image build, DBA role/database provisioning, `M6.3E-4` live TLS handshake & multi-worker load validation, and `M6.3E-5` backup automation remain pending.
3. **Process-local metrics:** `M6.3E-1 Lite` `/metrics` is disabled by default (`MIP_METRICS_ENABLED=false`) and remains process-local (`WEB_CONCURRENCY=1`).
4. **Open M6 safety incident:** `INCIDENT OPEN — DATABASE MODIFICATION CONFIRMED` remains open and requires formal project-owner disposition.
