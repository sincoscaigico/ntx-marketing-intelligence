"""Milestone M5.4 Acceptance Test Suite — Explainable AI, Prediction Reliability & Decision Intelligence.

Covers all 22 mandatory M5.4 verification items on live PostgreSQL 16.16 (`mip_platform_test`):
1.  Feature importance consistency (Permutation Importance vs Model-Specific Coefficients; CTR model_supported=False).
2.  Model-specific explanation compatibility with active v2.0.0 Ridge Pipeline & preprocessor.
3.  Local prediction explanation fields (`model_version`, `prediction_target`, `input_configuration`, `feature_contributions`, `impact_direction`, `limitations_and_warnings`).
4.  Explanation and prediction mathematical additivity consistency (`intercept + sum(contribs) == unclipped_prediction`).
5.  No causal overclaim (`causal_inference_supported = False`, `concepts_distinction`, non-causal Vietnamese framing).
6.  Reliability status multi-criteria classification (`SUFFICIENT_DATA`, `LIMITED_DATA`, `OUT_OF_DISTRIBUTION`, `EXTRAPOLATION_WARNING`, `MODEL_UNVERIFIED`).
7.  Out-of-distribution warnings when input has high standardized distance outside global training bounds.
8.  Extrapolation warnings when input exceeds configuration or global observed range.
9.  Split Conformal Prediction calibration assessment (empirical coverage, subgroup under-coverage on Dynamic Retargeting ROAS, interval width, `uncertainty_interval_provided = False`).
10. No holdout leakage in calibration (`calibration_overlaps_proper_training = False`, `holdout_used_for_calibration_or_tuning = False`).
11. Uncertainty semantics (`interchangeable_use_forbidden = True`, separating CI of Mean, PI of Future Observation, and Model Epistemic Uncertainty).
12. Budget scenario comparison across multiple Spend levels (`200`, `300`, `400` USD/week) on the same configuration.
13. Configuration comparison holding Spend constant across all 4 factors (`Funnel`, `Audience`, `Retargeting`, `Creative`).
14. Actual vs simulated distinction (`ACTUAL_HISTORICAL`, `SIMULATED_FORMULA_MATH`, `ESTIMATED_ML`).
15. Recommendation traceability (all 11 required M5.4 fields on every recommendation).
16. Break-even business assumptions (`gross_margin_pct` and `custom_break_even_roas`).
17. Missing margin handling (`business_assumption_required = True`, `profitability_verdict = ASSUMPTION_REQUIRED_NO_CERTAIN_PROFIT_CLAIM`).
18. Exceedance probability guardrails (`exceedance_probability_provided = False`, `is_reference_advisory_only = True`).
19. Existing What-If Explorer regression.
20. Existing Decision Engine & Advisor Explanation regression.
21. RBAC & CRM PII isolation regression (`SALES_STAFF` denied ML/Analytics; `MARKETING_ANALYST` denied CRM PII).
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
def pg_m5_4_env():
    """Provision disposable PostgreSQL 16.16 sandbox with canonical 36x52 dataset & ML registry.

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
            analyst = _login_headers(client, "analyst@mip.vn")
            staff = _login_headers(client, "sales1@mip.vn")
            yield {
                "client": client,
                "analyst": analyst,
                "staff": staff,
                "session_factory": session_factory,
            }
    finally:
        app.dependency_overrides.pop(get_db, None)
        clear_ml_bundle_cache()
        eng.dispose()


def test_m5_4_01_global_feature_importance_model_compatibility_and_no_causal_overclaim(pg_m5_4_env):
    """Checks 1, 2, 5: Global feature importance, permutation importance vs Ridge coefficients, CTR unsupported handling, and interpretation safety."""
    client: TestClient = pg_m5_4_env["client"]
    analyst = pg_m5_4_env["analyst"]

    resp = client.get("/api/v1/ml/explainability", headers=analyst)
    assert resp.status_code == 200, resp.text
    exp = resp.json()["data"]

    assert exp["m5_4_version"] == "M5.4-1.0.0"
    assert exp["active_model_version"] == "2.0.0"

    compat = exp["model_compatibility_check"]
    assert compat["explainer_matches_active_model"] is True
    assert compat["foreign_model_importance_used"] is False
    assert compat["pipeline_preprocessor_verified"] is True
    assert compat["supported_targets"] == ["Conversions", "ROAS"]
    assert compat["unsupported_targets"] == ["CTR"]

    # Conversions: Creative #1, Audience_Size #2 in both permutation importance and Ridge coefficient swing
    conv_exp = exp["targets"]["conversions"]
    assert conv_exp["model_supported"] is True
    assert conv_exp["consistency_check"]["top_feature_agreement"] is True
    assert conv_exp["consistency_check"]["top_feature_by_permutation_importance"] == "Creative"
    assert conv_exp["consistency_check"]["top_feature_by_coefficient_swing"] == "Creative"
    conv_ranks = conv_exp["feature_importance_ranking"]
    assert conv_ranks[0]["input_feature"] == "Creative"
    assert conv_ranks[1]["input_feature"] == "Audience_Size"
    assert abs(sum(r["permutation_relative_importance_pct"] for r in conv_ranks) - 100.0) < 0.2
    assert abs(sum(r["coefficient_relative_influence_pct"] for r in conv_ranks) - 100.0) < 0.2

    # ROAS: Retargeting #1 (>90% relative share) in both permutation importance and Ridge coefficient swing
    roas_exp = exp["targets"]["roas"]
    assert roas_exp["model_supported"] is True
    assert roas_exp["consistency_check"]["top_feature_agreement"] is True
    assert roas_exp["consistency_check"]["top_feature_by_permutation_importance"] == "Retargeting"
    assert roas_exp["consistency_check"]["top_feature_by_coefficient_swing"] == "Retargeting"
    roas_ranks = roas_exp["feature_importance_ranking"]
    assert roas_ranks[0]["input_feature"] == "Retargeting"
    assert roas_ranks[0]["permutation_relative_importance_pct"] > 95.0

    # CTR: explicitly marked model_supported=False without using a foreign model's feature importance
    ctr_exp = exp["targets"]["ctr"]
    assert ctr_exp["model_supported"] is False
    assert len(ctr_exp["observed_factorial_associations"]) == 4

    # Check 5: Interpretation Safety Taxonomy
    safety = exp["interpretation_safety_taxonomy"]
    assert safety["causal_inference_supported"] is False
    assert safety["randomized_assignment_evidence"] is False
    for req_concept in (
        "feature_association",
        "model_contribution",
        "statistical_effect_estimate",
        "causal_effect",
    ):
        assert req_concept in safety["concepts_distinction"]
    assert safety["concepts_distinction"]["causal_effect"]["status"] == "NOT_IDENTIFIED_FROM_OBSERVATIONAL_DATASET"


def test_m5_4_02_local_prediction_explanation_and_exact_additivity_consistency(pg_m5_4_env):
    """Checks 2, 3, 4, 5: Local prediction explanation fields, exact mathematical additivity, and non-causal phrasing."""
    client: TestClient = pg_m5_4_env["client"]
    analyst = pg_m5_4_env["analyst"]

    pred_resp = client.post(
        "/api/v1/ml/predictions",
        json={
            "funnel": "MOFU",
            "retargeting": "Standard",
            "audience": "Lookalike_5%",
            "creative": "Low",
            "spend": 250.0,
            "audience_size": 1350,
            "prediction_mode": "configuration_estimate",
        },
        headers=analyst,
    )
    assert pred_resp.status_code == 200, pred_resp.text
    body = pred_resp.json()
    loc = body["local_explanation"]

    assert loc["model_version"] == "2.0.0"
    assert loc["model_compatibility_verified"] is True
    assert loc["foreign_model_importance_used"] is False
    assert loc["input_configuration"]["funnel"] == "MOFU"
    assert loc["input_configuration"]["retargeting"] == "Standard"
    assert loc["input_configuration"]["creative"] == "Low"

    for tgt_key, pred_field in [("conversions", "predicted_conversions"), ("roas", "predicted_roas")]:
        t_exp = loc["targets"][tgt_key]
        assert t_exp["model_version"] == "2.0.0"
        assert t_exp["estimator_type"] == "Ridge"
        assert t_exp["consistency_verification"]["additivity_from_intercept_verified"] is True
        assert t_exp["consistency_verification"]["additivity_from_training_mean_verified"] is True
        assert t_exp["consistency_verification"]["matches_reported_prediction"] is True
        assert t_exp["rounded_prediction"] == body["predictions"][pred_field]

        # Re-verify additivity directly from returned feature_contributions
        intercept_val = t_exp["reference_intercept_baseline"]["intercept_value"]
        train_mean_val = t_exp["training_mean_prediction_baseline"]
        sum_from_intercept = sum(fc["contribution_from_intercept"] for fc in t_exp["feature_contributions"])
        sum_centered = sum(fc["centered_contribution_vs_training_mean"] for fc in t_exp["feature_contributions"])
        assert abs((intercept_val + sum_from_intercept) - t_exp["unclipped_raw_prediction"]) < 1e-4
        assert abs((train_mean_val + sum_centered) - t_exp["unclipped_raw_prediction"]) < 1e-4

        # Check non-causal phrasing on every feature contribution
        for fc in t_exp["feature_contributions"]:
            assert "Trong dữ liệu được quan sát" in fc["non_causal_explanation"]
            assert "không phải kết luận nhân quả" in fc["non_causal_explanation"]

    # For Creative=Low on Conversions, Creative must have a negative contribution
    conv_contribs = {fc["input_feature"]: fc for fc in loc["targets"]["conversions"]["feature_contributions"]}
    assert conv_contribs["Creative"]["impact_direction"] == "NEGATIVE"
    assert conv_contribs["Creative"]["contribution_from_intercept"] < -0.90

    # For Retargeting=Standard on ROAS, Retargeting must have a negative contribution
    roas_contribs = {fc["input_feature"]: fc for fc in loc["targets"]["roas"]["feature_contributions"]}
    assert roas_contribs["Retargeting"]["impact_direction"] == "NEGATIVE"
    assert roas_contribs["Retargeting"]["contribution_from_intercept"] < -1.00


def test_m5_4_03_reliability_status_ood_extrapolation_and_uncertainty_semantics(pg_m5_4_env):
    """Checks 6, 7, 8, 9, 10, 11: Multi-criteria reliability status, OOD vs Extrapolation warnings, Split Conformal calibration assessment, no holdout leakage, and uncertainty semantics."""
    client: TestClient = pg_m5_4_env["client"]
    analyst = pg_m5_4_env["analyst"]

    # Case A: In-distribution known configuration -> SUFFICIENT_DATA
    in_dist = client.post(
        "/api/v1/ml/predictions",
        json={
            "funnel": "BOFU",
            "retargeting": "Dynamic",
            "audience": "Custom",
            "creative": "High",
            "spend": 240.0,
            "audience_size": 1150,
        },
        headers=analyst,
    ).json()
    rel_a = in_dist["reliability_diagnostics"]
    assert rel_a["reliability_status"] == "SUFFICIENT_DATA"
    assert "SUFFICIENT_DATA" in rel_a["triggered_reliability_flags"]
    assert rel_a["distance_from_training_distribution"]["is_out_of_distribution"] is False

    # Case B: Mild configuration/global spend extrapolation (spend=460, global max=446.18, z_spend ~ 2.1 < 3.0) -> EXTRAPOLATION_WARNING
    extrap = client.post(
        "/api/v1/ml/predictions",
        json={
            "funnel": "BOFU",
            "retargeting": "Dynamic",
            "audience": "Custom",
            "creative": "High",
            "spend": 460.0,
            "audience_size": 1150,
        },
        headers=analyst,
    ).json()
    rel_b = extrap["reliability_diagnostics"]
    assert rel_b["reliability_status"] == "EXTRAPOLATION_WARNING"
    assert "EXTRAPOLATION_WARNING" in rel_b["triggered_reliability_flags"]

    # Case C: Extreme Spend / Audience_Size far outside training distribution (d > 3.0) -> OUT_OF_DISTRIBUTION
    ood = client.post(
        "/api/v1/ml/predictions",
        json={
            "funnel": "BOFU",
            "retargeting": "Dynamic",
            "audience": "Custom",
            "creative": "High",
            "spend": 1200.0,
            "audience_size": 5000,
        },
        headers=analyst,
    ).json()
    rel_c = ood["reliability_diagnostics"]
    assert rel_c["reliability_status"] == "OUT_OF_DISTRIBUTION"
    assert "OUT_OF_DISTRIBUTION" in rel_c["triggered_reliability_flags"]
    assert "EXTRAPOLATION_WARNING" in rel_c["triggered_reliability_flags"]
    assert rel_c["distance_from_training_distribution"]["standardized_euclidean_distance"] > 3.0
    assert any("OUT_OF_DISTRIBUTION" in w for w in ood["warnings"])

    # Checks 9 & 10: Split Conformal Prediction calibration assessment & zero holdout leakage
    pi_assess = rel_a["prediction_interval_assessment"]
    assert pi_assess["uncertainty_interval_provided"] is False
    assert pi_assess["holdout_used_for_calibration_or_tuning"] is False
    assert pi_assess["decision_status"] == "NOT_IMPLEMENTED_FOR_RUNTIME_INTERVAL_WITH_EMPIRICAL_JUSTIFICATION"

    global_exp = client.get("/api/v1/ml/explainability", headers=analyst).json()["data"]
    sc = global_exp["split_conformal_prediction_assessment"]
    assert sc["calibration_leakage_check"]["calibration_overlaps_proper_training"] is False
    assert sc["calibration_leakage_check"]["holdout_used_for_calibration_or_tuning"] is False
    assert sc["runtime_interval_decision"]["uncertainty_interval_provided"] is False
    assert sc["targets"]["roas"]["per_configuration_95_conformal_feasible"] is False
    # Verify empirical subgroup under-coverage on Dynamic Retargeting ROAS at nominal 90%
    roas_90 = sc["targets"]["roas"]["conformal_levels"]["nominal_90_pct"]
    assert roas_90["empirical_coverage_by_retargeting"]["Dynamic"] < 0.80
    assert roas_90["min_configuration_coverage"] < 0.65

    # Check 11: Uncertainty semantics strict separation
    sem = rel_a["uncertainty_semantics"]
    assert sem["interchangeable_use_forbidden"] is True
    assert sem["confidence_interval_of_mean"]["provided"] is True
    assert sem["confidence_interval_of_mean"]["sample_size_n"] == 52
    assert len(sem["confidence_interval_of_mean"]["historical_roas_mean_ci95"]) == 2
    assert sem["prediction_interval_of_future_observation"]["uncertainty_interval_provided"] is False
    assert "track_a_rolling_3_fold_rmse_std" in sem["model_epistemic_uncertainty"]


def test_m5_4_04_what_if_budget_comparison_config_comparison_and_clarity(pg_m5_4_env):
    """Checks 12, 13, 14, 19: Multi-spend budget comparison (200/300/400), 4-lever configuration comparison, and ACTUAL_HISTORICAL vs SIMULATED_FORMULA_MATH vs ESTIMATED_ML separation."""
    client: TestClient = pg_m5_4_env["client"]
    analyst = pg_m5_4_env["analyst"]

    wif_resp = client.post(
        "/api/v1/what-if/scenarios",
        json={
            "scenario_name": "M5.4 Full What-If Check",
            "funnel": "MOFU",
            "retargeting": "Standard",
            "audience": "Custom",
            "creative": "Low",
            "spend": 250.0,
            "comparison_spend_tiers": [200.0, 300.0, 400.0, 900.0],
        },
        headers=analyst,
    )
    assert wif_resp.status_code == 200, wif_resp.text
    wif = wif_resp.json()

    # Check 12: Budget Scenario Comparison
    bsc = wif["budget_scenario_comparison"]
    assert bsc["model_version"] == "2.0.0"
    assert "KHÔNG khẳng định việc tăng Spend" in bsc["non_causal_budget_disclaimer"]
    tiers_map = {t["spend"]: t for t in bsc["spend_tiers"]}
    for expected_tier in (200.0, 250.0, 300.0, 400.0, 900.0):
        assert expected_tier in tiers_map
        t_obj = tiers_map[expected_tier]
        assert "estimated_conversions" in t_obj
        assert "estimated_revenue" in t_obj
        assert "reference_roas" in t_obj
        assert t_obj["model_version"] == "2.0.0"
        assert "historical_spend_range" in t_obj
        assert "reliability_status" in t_obj
        assert "extrapolation_warnings" in t_obj

    assert tiers_map[250.0]["reliability_status"] == "SUFFICIENT_DATA"
    assert tiers_map[900.0]["reliability_status"] == "OUT_OF_DISTRIBUTION"
    assert len(tiers_map[900.0]["extrapolation_warnings"]) >= 1

    # Check 13: Configuration Comparison across all 4 factors (Funnel, Audience, Retargeting, Creative)
    cc = wif["configuration_comparison"]
    assert cc["fixed_spend"] == 250.0
    assert cc["evaluated_levers"] == ["Funnel", "Audience", "Retargeting", "Creative"]
    levers_seen = {item["lever"] for item in cc["comparisons"]}
    assert levers_seen == {"Funnel", "Audience", "Retargeting", "Creative"}
    for comp in cc["comparisons"]:
        assert comp["same_spend"] == 250.0
        assert comp["actual_historical_comparison"]["data_nature"] == "ACTUAL_HISTORICAL"
        assert comp["model_estimate"]["data_nature"] == "ESTIMATED_ML"
        assert comp["supporting_observations"] == 52
        assert comp["sample_size"]["alternative_configuration_observations"] == 52
        assert comp["uncertainty"]["uncertainty_interval_provided"] is False
        assert len(comp["limitations"]) >= 1

    # Check 14: Scenario Comparison Clarity
    clarity = wif["scenario_comparison_clarity"]
    assert clarity["strict_separation_enforced"] is True
    assert set(clarity["result_types"].keys()) == {
        "ACTUAL_HISTORICAL",
        "SIMULATED_FORMULA_MATH",
        "ESTIMATED_ML",
    }
    assert wif["historical_observed_baseline"]["data_nature"] == "ACTUAL_HISTORICAL"
    assert wif["simulated_reference_math"]["data_nature"] == "SIMULATED_FORMULA_MATH"
    assert wif["ml_prediction"]["data_nature"] == "ESTIMATED_ML"


def test_m5_4_05_decision_engine_recommendations_traceability_and_rbac_regression(pg_m5_4_env):
    """Checks 15, 16, 17, 18, 20, 21: Recommendation 11-field traceability, break-even assumptions, missing margin handling, exceedance probability guardrails, and RBAC/CRM PII isolation."""
    client: TestClient = pg_m5_4_env["client"]
    analyst = pg_m5_4_env["analyst"]
    staff = pg_m5_4_env["staff"]

    # Check 15: Recommendation Traceability (all 11 required M5.4 fields)
    rec_resp = client.get("/api/v1/recommendations", headers=analyst)
    assert rec_resp.status_code == 200, rec_resp.text
    rec_body = rec_resp.json()
    assert rec_body["total_recommendations"] >= 4

    required_11_fields = (
        "recommendation_id",
        "related_campaign_configurations",
        "historical_evidence",
        "supporting_kpi",
        "observation_count",
        "model_version",
        "prediction_and_uncertainty",
        "logic_explanation",
        "business_assumptions",
        "limitations_and_warnings",
        "recommended_next_action",
    )
    for rec in rec_body["recommendations"]:
        for f_name in required_11_fields:
            assert f_name in rec, f"Missing {f_name} in {rec.get('recommendation_id')}"
        assert rec["observation_count"] > 0
        assert rec["historical_evidence"]["data_nature"] == "ACTUAL_HISTORICAL"
        assert rec["prediction_and_uncertainty"]["uncertainty_interval_provided"] is False
        assert rec["prediction_and_uncertainty"]["exceedance_probability_provided"] is False
        assert rec["prediction_and_uncertainty"]["is_reference_advisory_only"] is True
        assert len(rec["business_assumptions"]) >= 1
        assert isinstance(rec["recommended_next_action"], str) and len(rec["recommended_next_action"]) > 10

    # Check 17 & 18: Missing margin handling & Exceedance probability guardrails
    eval_no_margin = client.post(
        "/api/v1/decisions/evaluate",
        json={
            "funnel": "BOFU",
            "retargeting": "Dynamic",
            "audience": "Custom",
            "creative": "High",
            "spend": 240.0,
            "predicted_roas": 3.0,
            "predicted_conversions": 1.7,
        },
        headers=analyst,
    ).json()["data"]
    be_no_margin = eval_no_margin["break_even_analysis"]
    assert be_no_margin["break_even_configured"] is False
    assert be_no_margin["business_assumption_required"] is True
    assert be_no_margin["business_assumption_required_message"]
    assert be_no_margin["profitability_verdict"] == "ASSUMPTION_REQUIRED_NO_CERTAIN_PROFIT_CLAIM"
    assert be_no_margin["exceedance_probability_provided"] is False
    assert be_no_margin["exceedance_probability"] is None

    dec_rel = eval_no_margin["decision_reliability"]
    assert dec_rel["is_reference_advisory_only"] is True
    assert dec_rel["exceedance_probability_provided"] is False
    assert dec_rel["uncertainty_interval_provided"] is False
    assert dec_rel["advisory_status_label"] == "REFERENCE_ONLY_MISSING_PROFIT_MARGIN_ASSUMPTION"

    # Check 16: Valid user gross_margin_pct and custom_break_even_roas
    eval_with_margin = client.post(
        "/api/v1/decisions/evaluate",
        json={
            "funnel": "BOFU",
            "retargeting": "Dynamic",
            "audience": "Custom",
            "creative": "High",
            "spend": 240.0,
            "predicted_roas": 2.4,
            "predicted_conversions": 1.7,
            "gross_margin_pct": 33.3333,  # Break-even ROAS = 3.0x > 2.4x -> triggers DEC-R-004 CAUTION
        },
        headers=analyst,
    ).json()["data"]
    assert eval_with_margin["break_even_analysis"]["break_even_configured"] is True
    assert eval_with_margin["break_even_analysis"]["meets_break_even"] is False
    assert eval_with_margin["status"] == "CAUTION"
    assert any(r["rule_id"] == "DEC-R-004" for r in eval_with_margin["matched_rules"])

    # Check 20: Advisor Explanation regression
    adv_resp = client.post(
        "/api/v1/decision-explanations",
        json={
            "scenario_request": {
                "funnel": "BOFU",
                "retargeting": "Dynamic",
                "audience": "Custom",
                "creative": "High",
                "spend": 240.0,
            },
            "user_question": "Giải thích đóng góp các yếu tố và độ tin cậy của kịch bản này?",
        },
        headers=analyst,
    )
    assert adv_resp.status_code == 200
    assert adv_resp.json()["authoritative_decision_status"] == "RECOMMEND"

    # Check 21: RBAC & CRM PII isolation regression
    assert client.get("/api/v1/ml/explainability", headers=staff).status_code == 403
    assert client.post(
        "/api/v1/ml/predictions",
        json={"funnel": "BOFU", "retargeting": "Dynamic", "audience": "Custom", "creative": "High", "spend": 240.0},
        headers=staff,
    ).status_code == 403
    assert client.get("/api/v1/recommendations", headers=staff).status_code == 403
    assert client.get("/api/v1/crm/leads", headers=analyst).status_code == 403
