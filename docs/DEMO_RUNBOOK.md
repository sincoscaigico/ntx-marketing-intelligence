# Marketing Intelligence Platform (MIP) — Academic Demo Runbook

> - **Document Role:** Reproducible, Safe Local Demonstration Guide for Academic Defense & Presentation
> - **Frozen Technical Baseline:** Branch `master`, commit `bd9c4b1ea48d8578e9d567d902281093e32ef838`, tag `m6.3e-2-checkpoint` (`2026-12-01`)
> - **Companion Report:** [`FINAL_ACCEPTANCE_REPORT.md`](./FINAL_ACCEPTANCE_REPORT.md)

---

## 1. Mandatory Safety Rules (Read First)

1. **Always use a disposable SQLite file outside the repository** (for example `%TEMP%\mip_demo.db`).
2. **NEVER** point `DATABASE_URL` or demo scripts at:
   - `backend/platform.db` or `backend/demo_platform.db` (protected historical SQLite baselines), or
   - PostgreSQL port `5433` (`mip_platform`, `mip_platform_test`, `mip_platform_upgrade_test`, `mip_platform_migration_test`).
3. **NEVER** run Alembic migrations during an academic demo.
4. **NEVER** commit real credentials, secrets, API keys, or personal data; generate ephemeral session-only passwords/tokens at runtime as shown below.
5. **Frontend note:** The repository's [`frontend/`](../frontend/package.json) directory is a frozen pre-M1 prototype (`2026-11-21`). Demonstrate the live system via FastAPI interactive Swagger UI (`http://127.0.0.1:8000/docs`) or PowerShell/HTTP requests against the running API.

---

## 2. Environment Prerequisites

- **OS:** Windows (PowerShell 5.1+ or PowerShell 7+)
- **Python Virtual Environment:** `.venv-codex311` (Python `3.11.9`, dependencies from [`backend/requirements.txt`](../backend/requirements.txt))
- **Required Read-Only Artifacts (already present in repo):**
  - Canonical dataset: [`data/raw/Coffeeshop_Personalization_Campaign_Data.csv`](../data/raw/Coffeeshop_Personalization_Campaign_Data.csv) (`36` campaign configs × `52` weeks = `1,872` rows)
  - Active ML bundle `v2.0.0`: [`backend/artifacts/ml/campaign_ml_bundle_v2.joblib`](../backend/artifacts/ml/campaign_ml_bundle_v2.joblib) and [`backend/artifacts/ml/model_metadata_v2.json`](../backend/artifacts/ml/model_metadata_v2.json)
- **Windows Virtual-Memory Tip:** Always set `OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`, and `MKL_NUM_THREADS=1` before running Python/Uvicorn on Windows hosts without a pagefile.

---

## 3. Initialize a Disposable Demo Database (Outside Repo)

Run the following commands in PowerShell from the repository root (`C:\Users\Asus\Desktop\marketing-intelligence-platform`). Replace every `<...>` placeholder with an ephemeral demo value (passwords must be at least 10 characters; JWT/HMAC secrets at least 32 characters).

```powershell
Set-Location "C:\Users\Asus\Desktop\marketing-intelligence-platform"

# 1. Thread caps (Windows stability) and disposable %TEMP% SQLite path
$env:OPENBLAS_NUM_THREADS = "1"
$env:OMP_NUM_THREADS = "1"
$env:MKL_NUM_THREADS = "1"

$py = ".\.venv-codex311\Scripts\python.exe"
$demoDb = Join-Path $env:TEMP "mip_demo.db"
$demoDbUrl = "sqlite:///$($demoDb -replace '\\', '/')"

# Clean any prior demo file first
Remove-Item -Force -ErrorAction SilentlyContinue $demoDb, "$demoDb-wal", "$demoDb-shm"

# 2. Create tables & load canonical 36 x 52 = 1,872 campaign rows (reads CSV read-only)
& $py ".\backend\scripts\seed_campaigns.py" --database $demoDb --strict-benchmark

# 3. Seed canonical RBAC & CRM catalogs (4 roles, 27 permissions, 41 mappings, 12 sources, 9 services, 8 stages)
& $py ".\backend\scripts\seed_canonical_catalogs.py" --database-url $demoDbUrl

# 4. Bootstrap an ephemeral demo ADMIN account (reads password from env, never hardcoded)
$env:MIP_BOOTSTRAP_ADMIN_PASSWORD = "<YOUR_STRONG_DEMO_ADMIN_PASSWORD>"
& $py ".\backend\scripts\bootstrap_admin.py" `
    --database $demoDb `
    --email "demo.admin@example.test" `
    --full-name "Demo Administrator"
```

Expected output highlights:
- `seed_campaigns.py`: `campaigns_total: 36`, `weekly_rows_total: 1872`, `period_start: 2024-08-04`, `period_end: 2025-07-27`, `missing_campaign_week_slots: 0`.
- `seed_canonical_catalogs.py`: `roles_total: 4`, `permissions_total: 27`, `role_permissions_total: 41`, `lead_sources_total: 12`, `services_total: 9`, `pipeline_stages_total: 8`.
- `bootstrap_admin.py`: `Bootstrapped initial ADMIN account: demo.admin@example.test (id=1)`.

---

## 4. Start the Backend Server Safely

In the **same** PowerShell terminal (so `$demoDbUrl` and thread caps remain set):

```powershell
$env:DATABASE_URL = $demoDbUrl
$env:MIP_APP_ENV = "development"
$env:MIP_REQUIRE_POSTGRESQL = "0"
$env:MIP_JWT_SECRET_KEY = "<YOUR_32_PLUS_CHAR_EPHEMERAL_JWT_SECRET>"
$env:MIP_INTAKE_HMAC_SECRET = "<YOUR_32_PLUS_CHAR_EPHEMERAL_HMAC_SECRET>"
$env:MIP_METRICS_ENABLED = "1"
$env:MIP_METRICS_TOKEN = "<YOUR_EPHEMERAL_METRICS_TOKEN>"

# Optional: set $env:GEMINI_API_KEY only if you want live Gemini narrative prose;
# leaving it unset safely demonstrates the deterministic structured advisor fallback.

& $py -m uvicorn app.main:app --app-dir .\backend --host 127.0.0.1 --port 8000
```

Once running:
- Interactive API docs (Swagger UI): `http://127.0.0.1:8000/docs`
- Liveness probe: `GET http://127.0.0.1:8000/health/live` → `200 OK` (`{"status": "alive", ...}`)
- Note on `/health/ready`: returns `503` with `{"database": "connected", "schema_initialized": false}` on a non-Alembic SQLite demo DB because `alembic_version` is intentionally absent (confirming the fail-closed readiness probe).

---

## 5. Step-by-Step Capability Demonstration

Open a **second** PowerShell terminal to run the demonstration flow (or execute the same payloads directly inside `http://127.0.0.1:8000/docs`).

### Step 5.0 — Authenticate, Provision an Analyst Account & Verify RBAC Isolation

```powershell
$base = "http://127.0.0.1:8000"

# 1. Login as bootstrapped ADMIN
$adminLogin = Invoke-RestMethod -Method Post -Uri "$base/api/v1/auth/login" `
    -ContentType "application/json" `
    -Body (@{ email = "demo.admin@example.test"; password = "<YOUR_STRONG_DEMO_ADMIN_PASSWORD>" } | ConvertTo-Json)
$adminHeaders = @{ Authorization = "Bearer $($adminLogin.access_token)" }

# 2. Create a MARKETING_ANALYST user for the 4 core academic capabilities
Invoke-RestMethod -Method Post -Uri "$base/api/v1/admin/users" `
    -Headers $adminHeaders -ContentType "application/json" `
    -Body (@{
        email     = "demo.analyst@example.test"
        full_name = "Demo Marketing Analyst"
        password  = "<YOUR_STRONG_DEMO_ANALYST_PASSWORD>"
        role_code = "MARKETING_ANALYST"
    } | ConvertTo-Json)

# 3. Login as MARKETING_ANALYST
$analystLogin = Invoke-RestMethod -Method Post -Uri "$base/api/v1/auth/login" `
    -ContentType "application/json" `
    -Body (@{ email = "demo.analyst@example.test"; password = "<YOUR_STRONG_DEMO_ANALYST_PASSWORD>" } | ConvertTo-Json)
$analystHeaders = @{ Authorization = "Bearer $($analystLogin.access_token)" }
```

**RBAC Isolation Demo (expected `403 Forbidden`):**
Calling `GET $base/api/v1/crm/leads` or `GET $base/api/v1/admin/users` with `$analystHeaders` is strictly blocked with HTTP `403` (zero CRM PII access for `MARKETING_ANALYST`).

---

### Step 5.1 — Core Capability 1: Purchase Behavior Analysis (EDA)

Demonstrates descriptive KPI summaries, multi-dimensional breakdowns, weekly timeline, statistical EDA, and data-quality diagnostics over the canonical `36` campaigns × `52` weeks (`1,872` rows) dataset:

```powershell
# Portfolio KPI summary
Invoke-RestMethod -Uri "$base/api/v1/analytics/summary" -Headers $analystHeaders

# Comprehensive EDA (distributions, correlations, factorial analysis, variance decomposition, observed lifts)
Invoke-RestMethod -Uri "$base/api/v1/analytics/eda" -Headers $analystHeaders

# Breakdowns & weekly trend
Invoke-RestMethod -Uri "$base/api/v1/analytics/funnel" -Headers $analystHeaders
Invoke-RestMethod -Uri "$base/api/v1/analytics/audience" -Headers $analystHeaders
Invoke-RestMethod -Uri "$base/api/v1/analytics/timeline" -Headers $analystHeaders
Invoke-RestMethod -Uri "$base/api/v1/analytics/data-quality" -Headers $analystHeaders
```

Expected highlights:
- `summary`: `total_campaigns: 36`, `total_records: 1872`, `total_spend: 433804.48`, `total_conversions: 2237`, `average_ctr: 1.19`.
- `funnel`: `3` groups (`TOFU`, `MOFU`, `BOFU`).
- `timeline`: `52` weekly observation points (`2024-08-04` to `2025-07-27`).

---

### Step 5.2 — Core Capability 2: Behavioral Segmentation (Campaign Configuration Clustering)

Demonstrates standardized K-Means clustering across the `36` campaign configurations with Silhouette and Davies-Bouldin cluster selection diagnostics (explicitly noting campaign-configuration granularity rather than individual user clickstream logs):

```powershell
Invoke-RestMethod -Uri "$base/api/v1/analytics/segmentation" -Headers $analystHeaders
```

Expected highlights:
- `selected_k: 2`, `clusters` (`2` cluster profiles), `silhouette_score: 0.3413`, `davies_bouldin_index`, `candidate_k_scores`, `features_used`, `scaling_method`, and `dataset_lineage`.

---

### Step 5.3 — Core Capability 3: Machine Learning Prediction & Explainability (`v2.0.0`)

Demonstrates active ML `v2.0.0` metadata, dual prediction modes (`configuration_estimate` and `next_week_forecast`), additive local explanations, global feature/permutation importance, Split Conformal reliability intervals, and temporal benchmarks.

Valid categorical values in the canonical domain:
- `funnel`: `BOFU` | `MOFU` | `TOFU`
- `retargeting`: `Dynamic` | `Standard`
- `audience`: `Custom` | `Lookalike_1%` | `Lookalike_5%`
- `creative`: `High` | `Low`

```powershell
# 1. Inspect active production model metadata (v2.0.0)
Invoke-RestMethod -Uri "$base/api/v1/ml/models" -Headers $analystHeaders

# 2. Predict Conversions & ROAS — Configuration Estimate mode
$pred = Invoke-RestMethod -Method Post -Uri "$base/api/v1/ml/predict" `
    -Headers $analystHeaders -ContentType "application/json" `
    -Body (@{
        funnel          = "BOFU"
        retargeting     = "Dynamic"
        audience        = "Custom"
        creative        = "High"
        audience_size   = 1200
        spend           = 250.0
        prediction_mode = "configuration_estimate"
    } | ConvertTo-Json)
$pred | ConvertTo-Json -Depth 6

# 3. Predict Conversions & ROAS — Next-Week Forecast mode (with lag features)
Invoke-RestMethod -Method Post -Uri "$base/api/v1/ml/predict" `
    -Headers $analystHeaders -ContentType "application/json" `
    -Body (@{
        funnel          = "BOFU"
        retargeting     = "Dynamic"
        audience        = "Custom"
        creative        = "High"
        audience_size   = 1200
        spend           = 250.0
        prediction_mode = "next_week_forecast"
        lag_inputs      = @{
            conversions_lag1       = 2.0
            roas_lag1              = 3.0
            ctr_lag1               = 2.1
            spend_lag1             = 240.0
            conversions_roll4_mean = 2.25
            roas_roll4_mean        = 2.9
        }
    } | ConvertTo-Json -Depth 4)

# 4. Global Explainability, Split Conformal Assessment & Benchmarks
Invoke-RestMethod -Uri "$base/api/v1/ml/explainability" -Headers $analystHeaders
Invoke-RestMethod -Uri "$base/api/v1/ml/benchmarks" -Headers $analystHeaders
```

> **Side-effect note:** Calling `GET /api/v1/ml/benchmarks` re-runs the `M5.3` benchmark suite and regenerates the non-production experiment cache files `backend/artifacts/ml/experiments/m5_3_candidate_benchmark_bundle.joblib` and `m5_3_experiment_metadata.json` (active production `v2.0.0` is never modified). Skip that optional endpoint if you want zero working-tree diffs during a live presentation.

Expected highlights (`configuration_estimate` sample):
- `status: "READY"`, `predicted_conversions: 1.73`, `predicted_roas: 2.96`, `derived_revenue: 740.0`, `derived_cpa: 144.51`, non-empty `local_explanation` and `reliability_diagnostics`.
- `next_week_forecast` sample: `predicted_conversions: 1.79`, `predicted_roas: 3.02`, `derived_revenue: 755.0`.

---

### Step 5.4 — Core Capability 4: Marketing Recommendations, What-If Explorer & Decision Engine

Demonstrates analytical/ML-derived recommendations, three-layer What-If simulation (observed baseline vs. reference math vs. ML prediction), break-even ROAS margin guardrails, and safe structured advisor explanations:

```powershell
# 1. Portfolio marketing recommendations (11-field traceability)
Invoke-RestMethod -Uri "$base/api/v1/recommendations" -Headers $analystHeaders

# 2. Three-layer What-If Scenario Explorer
$scenario = @{
    funnel           = "BOFU"
    retargeting      = "Dynamic"
    audience         = "Custom"
    creative         = "High"
    audience_size    = 1200
    spend            = 250.0
    gross_margin_pct = 45.0
    scenario_name    = "Demo BOFU Dynamic High"
}
Invoke-RestMethod -Method Post -Uri "$base/api/v1/what-if/scenarios" `
    -Headers $analystHeaders -ContentType "application/json" `
    -Body ($scenario | ConvertTo-Json)

# 3. Standalone Decision Engine evaluation (using predicted_roas & predicted_conversions from Step 5.3)
Invoke-RestMethod -Method Post -Uri "$base/api/v1/decisions/evaluate" `
    -Headers $analystHeaders -ContentType "application/json" `
    -Body (@{
        funnel                = "BOFU"
        retargeting           = "Dynamic"
        audience              = "Custom"
        creative              = "High"
        spend                 = 250.0
        predicted_roas        = $pred.predictions.predicted_roas
        predicted_conversions = $pred.predictions.predicted_conversions
        gross_margin_pct      = 45.0
    } | ConvertTo-Json)

# 4. Structured Decision Advisor (uses deterministic fallback if GEMINI_API_KEY is unset)
Invoke-RestMethod -Method Post -Uri "$base/api/v1/decision-explanations" `
    -Headers $analystHeaders -ContentType "application/json" `
    -Body (@{
        scenario_request = $scenario
        user_question    = "Should we scale weekly spend?"
    } | ConvertTo-Json -Depth 4)
```

Expected highlights:
- `GET /api/v1/recommendations`: returns `4` structured, traceable recommendations.
- `POST /api/v1/what-if/scenarios`: returns `historical_observed_baseline`, `simulated_reference_math`, `ml_prediction`, `decision_engine`, `local_explanation`, and `reliability_diagnostics`.
- `POST /api/v1/decisions/evaluate`: returns `break_even_analysis`, `matched_rules`, `recommended_actions`, `decision_reliability`, and `thresholds_are_provisional`.
- `POST /api/v1/decision-explanations`: returns `authoritative_decision_status`, `explanation`, `gemini_status`, and `validated_scenario_result`.

---

### Step 5.5 — Supporting Demo: Public Consultation Intake, CRM & Security/Observability

```powershell
# 1. Public service catalog (no auth required)
Invoke-RestMethod -Uri "$base/api/v1/public/services"

# 2. Submit a synthetic consultation inquiry (unauthenticated public intake)
Invoke-RestMethod -Method Post -Uri "$base/api/v1/public/consultation-requests" `
    -ContentType "application/json" `
    -Body (@{
        full_name                = "Synthetic Demo Prospect"
        email                    = "demo.prospect@example.test"
        phone                    = "+84901234567"
        company_name             = "Synthetic Coffee Co"
        account_type             = "BUSINESS"
        service_codes            = @("PAID_ADS")
        message                  = "Synthetic academic demo consultation request."
        privacy_consent_accepted = $true
        idempotency_key          = "demo-idem-key-001"
    } | ConvertTo-Json)

# 3. Verify lead persisted in CRM (as ADMIN)
Invoke-RestMethod -Uri "$base/api/v1/crm/leads" -Headers $adminHeaders

# 4. Verify HTTP security headers & protected Prometheus /metrics
$resp = Invoke-WebRequest -Uri "$base/health/live"
$resp.Headers["X-Content-Type-Options"]  # nosniff
$resp.Headers["X-Frame-Options"]         # DENY
$resp.Headers["Referrer-Policy"]         # no-referrer
$resp.Headers["X-Request-ID"]            # UUID4 correlation ID

# Protected /metrics (returns 401 without Bearer token, 200 with MIP_METRICS_TOKEN)
(Invoke-WebRequest -Uri "$base/metrics" `
    -Headers @{ Authorization = "Bearer <YOUR_EPHEMERAL_METRICS_TOKEN>" }).Content
```

---

## 6. Safe Teardown & Verification

After completing the demonstration:

1. Stop Uvicorn with `Ctrl+C` in the server terminal (triggers graceful `engine.dispose()` shutdown log).
2. Remove the temporary SQLite file outside the repository:
   ```powershell
   $demoDb = Join-Path $env:TEMP "mip_demo.db"
   Remove-Item -Force -ErrorAction SilentlyContinue $demoDb, "$demoDb-wal", "$demoDb-shm"
   Test-Path $demoDb   # Expected: False
   ```
3. Confirm the repository working tree was not modified by the demo:
   ```powershell
   git status --short
   ```
   No protected tracked files (`backend/platform.db`, `backend/demo_platform.db`, `data/raw/*`, `backend/artifacts/ml/campaign_ml_bundle_v*.joblib`, `backend/artifacts/ml/model_metadata_v*.json`, `backend/alembic/versions/*`) should appear as modified. *(If you called `GET /api/v1/ml/benchmarks`, only the non-production experiment cache files under `backend/artifacts/ml/experiments/m5_3_*` will show a timestamp/hash update.)*
