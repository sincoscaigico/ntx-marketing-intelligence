# =============================================================================
# Marketing Intelligence Platform (MIP) — Hardened Multi-Stage Backend Image
# M6.3E-3B:
#   - Build context: repository root (filtered by root .dockerignore).
#   - Dependencies: installed strictly from hash-verified backend/requirements.lock.
#   - Runtime: non-root user `mip` (UID 10001, GID 10001), zero baked secrets,
#     zero baked databases/datasets/experiment caches, read-only ML v1/v2 bundles,
#     Python stdlib HEALTHCHECK, exec-form Uvicorn entrypoint for clean SIGTERM.
#   - Optional CSV-dependent ML diagnostics/benchmarks require a read-only
#     runtime mount at MIP_DATA_DIR (/app/data); datasets are never baked in.
# =============================================================================

# -----------------------------------------------------------------------------
# Stage 1: Dependency Builder
# -----------------------------------------------------------------------------
FROM python:3.11-slim AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN python -m venv /opt/venv

COPY backend/requirements.lock /tmp/requirements.lock

RUN /opt/venv/bin/pip install \
        --no-cache-dir \
        --require-hashes \
        --no-deps \
        -r /tmp/requirements.lock \
    && rm -f /tmp/requirements.lock

# -----------------------------------------------------------------------------
# Stage 2: Minimal Hardened Runtime
# -----------------------------------------------------------------------------
FROM python:3.11-slim AS runtime

# Non-secret runtime defaults only (all secrets supplied via *_FILE at runtime)
ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONPATH="/app/backend" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    MIP_APP_ENV=production \
    MIP_TRUST_TESTCLIENT_FORWARDED_HEADERS=false \
    MIP_ENABLE_API_DOCS=false \
    MIP_REQUIRE_POSTGRESQL=1 \
    WEB_CONCURRENCY=1 \
    MIP_DATA_DIR=/app/data \
    MIP_ML_ARTIFACT_DIR=/app/backend/artifacts/ml

# Dedicated unprivileged runtime account (UID 10001, GID 10001, name mip)
RUN groupadd --gid 10001 mip \
    && useradd --uid 10001 --gid 10001 --shell /usr/sbin/nologin --no-create-home mip

# Copy prebuilt virtual environment (root-owned, read-only to runtime user)
COPY --from=builder --chown=root:root /opt/venv /opt/venv

WORKDIR /app/backend

# Selective COPY of verified runtime code, Alembic definitions, and production ML artifacts
# Note: backend/scripts/seed_canonical_catalogs.py is required at import time by
# backend/app/services/crm_service.py:64 (`from scripts.seed_canonical_catalogs import ...`).
COPY --chown=root:root backend/app /app/backend/app
COPY --chown=root:root backend/alembic /app/backend/alembic
COPY --chown=root:root backend/alembic.ini /app/backend/alembic.ini
COPY --chown=root:root backend/scripts/seed_canonical_catalogs.py /app/backend/scripts/seed_canonical_catalogs.py
COPY --chown=root:root \
    backend/artifacts/ml/campaign_ml_bundle_v1.joblib \
    backend/artifacts/ml/model_metadata_v1.json \
    backend/artifacts/ml/campaign_ml_bundle_v2.joblib \
    backend/artifacts/ml/model_metadata_v2.json \
    /app/backend/artifacts/ml/

# Enforce read-only ownership on app code and production ML bundles;
# expose only /app/backend/artifacts/ml/experiments and /tmp as writable runtime paths.
# /app/data and /app/data/raw are created empty (read-only) as optional runtime mount targets.
RUN mkdir -p /app/backend/artifacts/ml/experiments /app/data/raw \
    && chmod -R a+rX,go-w /app \
    && chmod 0555 /app /app/backend /app/backend/artifacts /app/backend/artifacts/ml /app/data /app/data/raw \
    && chmod 0444 \
        /app/backend/artifacts/ml/campaign_ml_bundle_v1.joblib \
        /app/backend/artifacts/ml/model_metadata_v1.json \
        /app/backend/artifacts/ml/campaign_ml_bundle_v2.joblib \
        /app/backend/artifacts/ml/model_metadata_v2.json \
    && chown 10001:10001 /app/backend/artifacts/ml/experiments \
    && chmod 0750 /app/backend/artifacts/ml/experiments \
    && chmod 1777 /tmp

EXPOSE 8000

# Run strictly as unprivileged user mip (UID 10001, GID 10001)
USER 10001:10001

# Python stdlib liveness probe (zero curl/wget bloat)
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import sys, urllib.request; resp = urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=3); sys.exit(0 if resp.status == 200 else 1)"]

# Exec-form entrypoint so SIGTERM reaches Uvicorn directly for graceful engine.dispose()
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
