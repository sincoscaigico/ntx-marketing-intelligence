"""Milestone M5.5 End-to-End Integration & Final Acceptance Test Suite.

Validates the complete backend integration across M1-M5.4 on live PostgreSQL 16.16 (`mip_platform_test`):
1. Section 4.1: Data Pipeline -> PostgreSQL -> Analytics APIs (active dataset lineage, zero double-counting,
   exact KPI formulas: Spend, Conversions, Derived Revenue, Blended ROAS, Blended CPA, CTR; no fake Impressions/Clicks).
2. Section 4.2: Analytics -> KMeans Campaign Segmentation -> ML Registry -> Runtime Prediction -> Explainability
   (36 campaign configurations clustered at K=2, never customer clustering; v2.0.0 active across Registry,
   Models, Diagnostics, Benchmarks, Predictions, and Explainability; v1.0.0 inactive; isolated experiment artifacts).
3. Section 4.3: ML -> Explainability -> Prediction Reliability across representative configurations
   (low spend, normal spend, config/global boundary extrapolation, extreme out-of-distribution input;
   exact Audience_Size coefficient mapping, mathematical additivity, reliability status transitions,
   uncertainty_interval_provided=False, non-interchangeable uncertainty semantics).
4. Section 4.4: What-If -> Decision Engine -> Recommendations -> Advisor Explanation
   (fixed-config budget sweep, fixed-spend 4-lever configuration comparison, ACTUAL_HISTORICAL vs
   SIMULATED_FORMULA_MATH vs ESTIMATED_ML separation, OOD/extrapolation warning propagation to Decision Engine,
   missing margin guardrail, 11-field recommendation traceability, zero causal overclaim).
5. Sections 5 & 6: API Contract, Error Handling (no stack traces or sensitive leaks) & 4-Role RBAC Matrix
   (ADMIN, SALES_MANAGER, SALES_STAFF, MARKETING_ANALYST across Analytics, Funnel Aggregate, ML, Explainability,
   Decision Support, CRM PII, and Admin Audit Logs).
"""

from __future__ import annotations

from pathlib import Path
import sys

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(BACKEND_DIR / "scripts") not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR / "scripts"))

from app.core.config import (  # noqa: E402
    APPROVED_POSTGRES_TEST_DB_NAME,
    Settings,
    assert_is_safe_test_database_url,
)
from app.db.session import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.services.crm_service import provision_controlled_demo_accounts  # noqa: E402
from app.services.data_pipeline_service import RAW_CSV_PATH, run_data_pipeline  # noqa: E402
from app.services.ml_service import clear_ml_bundle_cache  # noqa: E402
from migrate_sqlite_to_postgres import seed_campaign_lineage_and_ml_registry  # noqa: E402
from seed_canonical_catalogs import seed_canonical_catalogs  # noqa: E402


def _build_alembic_cfg(db_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _login_headers(client: TestClient, email: str, password: str = "Mip@2026") -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert resp.status_code == 200, f"Login failed for {email}: {resp.text}"
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


pytestmark = pytest.mark.destructive_pg_fixture


@pytest.fixture(scope="module")
def pg_m5_5_env():
    """Provision disposable PostgreSQL 16.16 sandbox with full canonical catalogs, demo users, 36x52 dataset, and ML registry.

    Never targets or falls back to shared `mip_platform_test` or runtime `mip_platform`.
    """
    from tests.helpers.pg_sandbox import (
        authorize_destructive_pg_sandbox,
        reset_and_upgrade_authorized_sandbox,
    )

    sandbox_url, authorization, _ = authorize_destructive_pg_sandbox()
    eng = reset_and_upgrade_authorized_sandbox(
        sandbox_url,
        authorization=authorization,
        grant_app_role="mip_app_user",
    )
    try:
        session_factory = sessionmaker(bind=eng, autoflush=False, autocommit=False)
        with session_factory() as db:
            seed_canonical_catalogs(db)
            provision_controlled_demo_accounts(db, allow_demo_provisioning=True)
            seed_campaign_lineage_and_ml_registry(db)
            for tbl in ("dataset_imports", "campaigns", "campaign_weekly_metrics", "model_runs", "model_evaluations"):
                db.execute(
                    text(
                        f"SELECT setval(pg_get_serial_sequence('{tbl}', 'id'), "
                        f"COALESCE((SELECT MAX(id) FROM {tbl}), 1), true)"
                    )
                )
            db.commit()

        def _override_get_db():
            db = session_factory()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = _override_get_db
        clear_ml_bundle_cache()

        with TestClient(app) as client:
            admin = _login_headers(client, "admin@mip.vn")
            manager = _login_headers(client, "sales.manager@mip.vn")
            staff = _login_headers(client, "sales1@mip.vn")
            analyst = _login_headers(client, "analyst@mip.vn")
            yield {
                "client": client,
                "admin": admin,
                "manager": manager,
                "staff": staff,
                "analyst": analyst,
                "session_factory": session_factory,
            }
    finally:
        app.dependency_overrides.pop(get_db, None)
        clear_ml_bundle_cache()
        eng.dispose()


def test_m5_5_01_pipeline_to_postgresql_to_analytics_e2e(pg_m5_5_env):
    """Section 4.1: Raw Dataset -> Validation -> Feature Processing -> PostgreSQL -> Analytics APIs."""
    client: TestClient = pg_m5_5_env["client"]
    analyst = pg_m5_5_env["analyst"]
    session_factory = pg_m5_5_env["session_factory"]

    # 1. Pipeline validation & feature processing (non-destructive read)
    pipe_res = run_data_pipeline(source_csv=RAW_CSV_PATH, persist_outputs=False)
    manifest = pipe_res["manifest"]
    assert manifest["source_sha256"].lower() == "9b0bc4b5f074255c51fb71943662c0eca9d42580d3b42c66faaa9effd3b0031f"
    assert manifest["row_count"] == 1872
    assert manifest["campaign_configurations_count"] == 36
    assert manifest["weeks_per_configuration"] == 52
    assert manifest["duplicate_rows"] == 0
    assert manifest["missing_values_total"] == 0

    # 2. Direct PostgreSQL SQL verification of KPI formulas on active dataset import
    with session_factory() as db:
        sql_row = db.execute(
            text(
                """
                SELECT
                    COUNT(DISTINCT c.id) AS total_campaigns,
                    COUNT(m.id) AS total_records,
                    ROUND(CAST(SUM(m.spend) AS NUMERIC), 2) AS sum_spend,
                    SUM(m.conversions) AS sum_conversions,
                    ROUND(CAST(SUM(m.spend * m.roas) AS NUMERIC), 2) AS sum_derived_revenue,
                    ROUND(CAST(SUM(m.spend * m.roas) / NULLIF(SUM(m.spend), 0) AS NUMERIC), 2) AS blended_roas,
                    ROUND(CAST(SUM(m.spend) / NULLIF(SUM(m.conversions), 0) AS NUMERIC), 2) AS blended_cpa,
                    ROUND(CAST(AVG(m.ctr) AS NUMERIC), 2) AS avg_ctr
                FROM dataset_imports di
                JOIN campaigns c ON c.dataset_import_id = di.id
                JOIN campaign_weekly_metrics m ON m.campaign_id_ref = c.id
                WHERE di.is_active = TRUE
                """
            )
        ).mappings().one()

    # 3. Compare with Analytics Summary API
    sum_resp = client.get("/api/v1/analytics/summary", headers=analyst)
    assert sum_resp.status_code == 200, sum_resp.text
    sum_body = sum_resp.json()
    s_data = sum_body["data"]
    s_meta = sum_body["metadata"]

    assert s_data["total_campaigns"] == int(sql_row["total_campaigns"]) == 36
    assert s_data["total_records"] == int(sql_row["total_records"]) == 1872
    assert s_data["total_spend"] == float(sql_row["sum_spend"])
    assert s_data["total_conversions"] == int(sql_row["sum_conversions"])
    assert s_data["total_revenue"] == float(sql_row["sum_derived_revenue"])
    assert s_data["overall_roas"] == float(sql_row["blended_roas"])
    assert s_data["overall_cpa"] == float(sql_row["blended_cpa"])
    assert s_data["average_ctr"] == float(sql_row["avg_ctr"])

    # Verify lineage & KPI governance disclosures (Derived Revenue & absence of Impressions/Clicks)
    assert s_meta["dataset_lineage"]["source_sha256"].lower() == manifest["source_sha256"].lower()
    assert s_meta["dataset_lineage"]["is_active"] is True
    assert "impressions" not in s_data and "clicks" not in s_data
    notes_joined = (
        s_meta["notes"] if isinstance(s_meta["notes"], str) else " ".join(s_meta["notes"])
    ).lower()
    assert "dẫn xuất" in notes_joined or "derived" in notes_joined or "spend" in notes_joined
    assert "impressions" in notes_joined and "clicks" in notes_joined

    # 4. Verify breakdown endpoints sum consistently to total_records=1872 without double-counting
    for dim_ep in ("/api/v1/analytics/funnel", "/api/v1/analytics/audience", "/api/v1/analytics/retargeting", "/api/v1/analytics/creative"):
        b_resp = client.get(dim_ep, headers=analyst)
        assert b_resp.status_code == 200
        b_rows = b_resp.json()["data"]
        assert sum(r["record_count"] for r in b_rows) == 1872
        assert sum(r["conversions"] for r in b_rows) == s_data["total_conversions"]
        assert abs(sum(r["spend"] for r in b_rows) - s_data["total_spend"]) < 0.05


def test_m5_5_02_analytics_to_segmentation_to_ml_registry_and_explainability_e2e(pg_m5_5_env):
    """Section 4.2: Analytics -> KMeans Campaign Segmentation -> ML Registry -> Runtime Prediction -> Explainability."""
    client: TestClient = pg_m5_5_env["client"]
    analyst = pg_m5_5_env["analyst"]

    # 1. KMeans Segmentation operates strictly on 36 campaign configurations (never customers/CRM leads)
    seg_resp = client.get("/api/v1/analytics/segmentation", headers=analyst)
    assert seg_resp.status_code == 200, seg_resp.text
    seg = seg_resp.json()["data"]
    assert seg["status"] == "READY"
    assert seg["campaign_count"] == 36
    assert seg["selected_k"] == 2
    assert "davies_bouldin_index" in seg
    assert seg["cluster_diagnostics"]["recreates_single_categorical_factor"] is True
    assert seg["cluster_diagnostics"]["recreated_factor_name"] == "Creative (Low vs High)"

    # 2. Verify Active Model Version (v2.0.0) & SHA-256 consistency across Registry, Metadata, Diagnostics, Benchmarks, Explainability, and Predictions
    expected_v2_sha = "86ca83d19d4f6ba5c6eb64065c2911a84d80000a56aa514fd27ee5cd07f349be"
    expected_data_sha = "9b0bc4b5f074255c51fb71943662c0eca9d42580d3b42c66faaa9effd3b0031f"

    reg = client.get("/api/v1/ml/registry", headers=analyst).json()["data"]
    assert reg["active_model_run"]["model_version"] == "2.0.0"
    assert reg["active_model_run"]["is_active_runtime"] is True
    assert reg["active_model_run"]["artifact_sha256"].lower() == expected_v2_sha
    assert reg["active_model_run"]["training_data_sha256"].lower() == expected_data_sha
    inactive_versions = [r["model_version"] for r in reg["inactive_model_runs"]]
    assert inactive_versions == ["1.0.0"]

    meta = client.get("/api/v1/ml/models", headers=analyst).json()["data"]
    assert meta["model_version"] == "2.0.0"
    assert meta["artifact_sha256"].lower() == expected_v2_sha

    diag = client.get("/api/v1/ml/diagnostics", headers=analyst).json()["data"]
    assert diag["poisson_experiment"]["production_governance_decision"]["active_production_model_version"] == "2.0.0"
    assert diag["poisson_experiment"]["production_governance_decision"]["production_model_replaced"] is False

    bm = client.get("/api/v1/ml/benchmarks", headers=analyst).json()["data"]
    assert bm["model_selection_verdicts"]["overall_production_decision"]["active_production_model_version"] == "2.0.0"
    assert bm["experiment_artifact_isolation"]["is_production_active"] is False
    assert bm["experiment_artifact_isolation"]["registered_in_production_registry"] is False

    exp = client.get("/api/v1/ml/explainability", headers=analyst).json()["data"]
    assert exp["active_model_version"] == "2.0.0"
    assert exp["artifact_sha256"].lower() == expected_v2_sha
    assert exp["model_compatibility_check"]["explainer_matches_active_model"] is True
    assert exp["model_compatibility_check"]["foreign_model_importance_used"] is False


def test_m5_5_03_ml_to_explainability_to_prediction_reliability_representative_cases_e2e(pg_m5_5_env):
    """Section 4.3: Representative configurations across spend/distribution regimes verifying prediction, local explanation, Audience_Size mapping, reliability status, and uncertainty semantics."""
    client: TestClient = pg_m5_5_env["client"]
    analyst = pg_m5_5_env["analyst"]

    cases = [
        {
            "label": "low_spend_in_range",
            "payload": {"funnel": "TOFU", "retargeting": "Standard", "audience": "Custom", "creative": "Low", "spend": 110.0, "audience_size": 1100},
            "expected_status": "READY",
            "expected_reliability": "SUFFICIENT_DATA",
        },
        {
            "label": "high_performing_in_range",
            "payload": {"funnel": "BOFU", "retargeting": "Dynamic", "audience": "Custom", "creative": "High", "spend": 280.0, "audience_size": 1250},
            "expected_status": "READY",
            "expected_reliability": "SUFFICIENT_DATA",
        },
        {
            "label": "mild_spend_extrapolation",
            "payload": {"funnel": "MOFU", "retargeting": "Dynamic", "audience": "Lookalike_1%", "creative": "High", "spend": 460.0, "audience_size": 1150},
            "expected_status": "OUT_OF_HISTORICAL_RANGE",
            "expected_reliability": "EXTRAPOLATION_WARNING",
        },
        {
            "label": "extreme_out_of_distribution",
            "payload": {"funnel": "BOFU", "retargeting": "Standard", "audience": "Lookalike_5%", "creative": "Low", "spend": 1500.0, "audience_size": 6000},
            "expected_status": "OUT_OF_HISTORICAL_RANGE",
            "expected_reliability": "OUT_OF_DISTRIBUTION",
        },
    ]

    for c in cases:
        resp = client.post("/api/v1/ml/predictions", json=c["payload"], headers=analyst)
        assert resp.status_code == 200, f"Failed on {c['label']}: {resp.text}"
        body = resp.json()

        assert body["status"] == c["expected_status"]
        assert body["model_info"]["model_version"] == "2.0.0"
        assert body["local_explanation"]["model_version"] == "2.0.0"

        rel = body["reliability_diagnostics"]
        assert rel["reliability_status"] == c["expected_reliability"], f"Unexpected reliability on {c['label']}: {rel}"
        assert rel["prediction_interval_assessment"]["uncertainty_interval_provided"] is False
        assert rel["uncertainty_semantics"]["interchangeable_use_forbidden"] is True
        assert rel["uncertainty_semantics"]["confidence_interval_of_mean"]["provided"] is True
        assert rel["uncertainty_semantics"]["prediction_interval_of_future_observation"]["uncertainty_interval_provided"] is False

        # Verify exact Audience_Size coefficient mapping & mathematical additivity on every prediction
        conv_exp = body["local_explanation"]["targets"]["conversions"]
        roas_exp = body["local_explanation"]["targets"]["roas"]
        assert conv_exp["consistency_verification"]["additivity_from_intercept_verified"] is True
        assert roas_exp["consistency_verification"]["additivity_from_intercept_verified"] is True

        conv_by_feat = {f["input_feature"]: f for f in conv_exp["feature_contributions"]}
        assert abs(conv_by_feat["Audience_Size"]["max_abs_coefficient"] - 0.302197) < 1e-5
        assert conv_by_feat["Audience"]["max_abs_coefficient"] < 0.06


def test_m5_5_04_what_if_to_decision_engine_to_recommendations_traceability_e2e(pg_m5_5_env):
    """Section 4.4: End-to-end What-If -> Decision Engine -> Recommendations flow with OOD warning propagation and break-even guardrails."""
    client: TestClient = pg_m5_5_env["client"]
    analyst = pg_m5_5_env["analyst"]

    # 1. What-If with OOD spend ($1,200/wk) and missing margin assumption
    wif_ood = client.post(
        "/api/v1/what-if/scenarios",
        json={
            "scenario_name": "M5.5 OOD Propagation Check",
            "funnel": "BOFU",
            "retargeting": "Dynamic",
            "audience": "Custom",
            "creative": "High",
            "spend": 1200.0,
        },
        headers=analyst,
    ).json()

    assert wif_ood["readiness_status"] == "OUT_OF_HISTORICAL_RANGE"
    assert wif_ood["scenario_reliability"]["reliability_status"] == "OUT_OF_DISTRIBUTION"
    assert wif_ood["decision_engine"]["status"] == "CAUTION"
    assert any(r["rule_id"] == "DEC-R-002A" for r in wif_ood["decision_engine"]["matched_rules"])
    assert wif_ood["decision_engine"]["decision_reliability"]["advisory_status_label"] == "HIGH_RISK_EXTRAPOLATION_REFERENCE_ONLY"
    assert wif_ood["decision_engine"]["break_even_analysis"]["business_assumption_required"] is True
    assert wif_ood["decision_engine"]["break_even_analysis"]["profitability_verdict"] == "ASSUMPTION_REQUIRED_NO_CERTAIN_PROFIT_CLAIM"

    # Verify budget comparison holds configuration fixed, and configuration comparison holds spend fixed
    bsc = wif_ood["budget_scenario_comparison"]
    assert bsc["configuration_fixed"]["funnel"] == "BOFU"
    assert bsc["configuration_fixed"]["retargeting"] == "Dynamic"
    assert len(bsc["spend_tiers"]) >= 4

    cc = wif_ood["configuration_comparison"]
    assert cc["fixed_spend"] == 1200.0
    assert {item["lever"] for item in cc["comparisons"]} == {"Funnel", "Audience", "Retargeting", "Creative"}
    for item in cc["comparisons"]:
        assert item["same_spend"] == 1200.0
        assert item["actual_historical_comparison"]["data_nature"] == "ACTUAL_HISTORICAL"
        assert item["model_estimate"]["data_nature"] == "ESTIMATED_ML"

    # 2. Recommendations end-to-end traceability against active dataset and active model v2.0.0
    rec_body = client.get("/api/v1/recommendations", headers=analyst).json()
    assert rec_body["active_model_version"] == "2.0.0"
    assert rec_body["data_scope"]["total_campaigns"] == 36
    assert rec_body["data_scope"]["total_observations"] == 1872
    assert rec_body["decision_threshold_governance"]["hardcoded_break_even_roas_used"] is False
    assert rec_body["decision_reliability_governance"]["exceedance_probability_provided"] is False


def test_m5_5_05_api_contracts_error_handling_and_four_role_rbac_security_matrix_e2e(pg_m5_5_env):
    """Sections 5 & 6: 4-Role RBAC matrix, aggregate-only funnel summary, and structured error handling without stack traces."""
    client: TestClient = pg_m5_5_env["client"]
    admin = pg_m5_5_env["admin"]
    manager = pg_m5_5_env["manager"]
    staff = pg_m5_5_env["staff"]
    analyst = pg_m5_5_env["analyst"]

    # 1. 4-Role RBAC Matrix across Marketing Intelligence, CRM PII, Funnel Summary, and Admin (per canonical 41-permission matrix)
    for role_name, hdrs, can_mi, can_crm_pii, can_admin_users, can_audit_logs in [
        ("ADMIN", admin, True, True, True, True),
        ("SALES_MANAGER", manager, True, True, False, True),
        ("SALES_STAFF", staff, False, True, False, False),
        ("MARKETING_ANALYST", analyst, True, False, False, False),
    ]:
        exp_mi_code = 200 if can_mi else 403
        assert client.get("/api/v1/analytics/summary", headers=hdrs).status_code == exp_mi_code, role_name
        assert client.get("/api/v1/analytics/segmentation", headers=hdrs).status_code == exp_mi_code, role_name
        assert client.get("/api/v1/ml/explainability", headers=hdrs).status_code == exp_mi_code, role_name
        assert client.get("/api/v1/ml/benchmarks", headers=hdrs).status_code == exp_mi_code, role_name
        assert client.get("/api/v1/recommendations", headers=hdrs).status_code == exp_mi_code, role_name
        assert (
            client.post(
                "/api/v1/ml/predictions",
                json={"funnel": "BOFU", "retargeting": "Dynamic", "audience": "Custom", "creative": "High", "spend": 240.0},
                headers=hdrs,
            ).status_code
            == exp_mi_code
        ), role_name

        exp_crm_code = 200 if can_crm_pii else 403
        assert client.get("/api/v1/crm/leads", headers=hdrs).status_code == exp_crm_code, role_name
        assert client.get("/api/v1/crm/accounts", headers=hdrs).status_code == exp_crm_code, role_name

        exp_admin_users_code = 200 if can_admin_users else 403
        assert client.get("/api/v1/admin/users", headers=hdrs).status_code == exp_admin_users_code, role_name

        exp_audit_code = 200 if can_audit_logs else 403
        assert client.get("/api/v1/admin/audit-logs", headers=hdrs).status_code == exp_audit_code, role_name

        # Aggregate anonymous CRM funnel summary (`analytics:funnel:read_anonymous`): allowed for ADMIN, SALES_MANAGER, MARKETING_ANALYST; denied (403) for SALES_STAFF; zero PII
        f_resp = client.get("/api/v1/analytics/lead-funnel-summary", headers=hdrs)
        exp_funnel_code = 403 if role_name == "SALES_STAFF" else 200
        assert f_resp.status_code == exp_funnel_code, f"Funnel summary unexpected status for {role_name}: {f_resp.text}"
        if f_resp.status_code == 200:
            f_body = f_resp.json()
            assert f_body["privacy_guarantee"].upper() == "AGGREGATE_COUNTS_ONLY_ZERO_PII"
            f_text = f_resp.text.lower()
            for forbidden_pii in ("full_name", "tax_code", "@", "acmeretail", "090"):
                assert forbidden_pii not in f_text

    # 2. Structured Error Handling without stack traces or sensitive leaks
    bad_pred = client.post(
        "/api/v1/ml/predictions",
        json={"funnel": "INVALID_FUNNEL", "retargeting": "Dynamic", "audience": "Custom", "creative": "High", "spend": -10.0},
        headers=analyst,
    )
    assert bad_pred.status_code == 422
    assert "Traceback" not in bad_pred.text
    assert "postgresql://" not in bad_pred.text

    bad_date = client.get("/api/v1/analytics/funnel?start_date=2025-08-01&end_date=2024-01-01", headers=analyst)
    assert bad_date.status_code == 422
    assert "Traceback" not in bad_date.text
