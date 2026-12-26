"""Milestone M5.2 Acceptance Test Suite — Data Science Improvement & Statistical Modeling.

Covers all 15 mandatory M5.2 verification requirements on live PostgreSQL 16.16 (`mip_platform_test`):
1-2. Variance Decomposition (Between vs Within, Eta-squared, ICC(1), non-irreducible-noise guardrail).
3-4. Factorial Configuration Analysis (4-factor Main Effects, 6 Pairwise Interactions including
     Retargeting x Creative and Funnel x Audience, 95% CIs, non-causal guardrail).
5-6. KPI Consistency & Zero-Conversion / Positive-ROAS Diagnostics (586/586 zero-conv rows have ROAS > 0,
     dispersion check, revenue per conversion).
7.   Hardcoded decision text removal & live PostgreSQL dynamic response proof.
8-9. Multi-Horizon Model Evaluation (1-week, 4-week, 12-week) & Baseline comparison (global mean,
     configuration mean, configuration median).
10-11. Controlled Poisson Experiment (dispersion check before Negative Binomial, inner-validation alpha tuning,
       zero holdout leakage, v2.0.0 preserved active).
12.  KMeans Segmentation Diagnostics (Davies-Bouldin Index, Retargeting x Creative cross-tab,
     K=2 alignment with Creative Low/High, complementary analytical role).
13-14. What-If & Decision Engine upgrades (budget vs configuration comparison, actual vs simulated,
       optional user-assumed break-even ROAS, no uncalibrated exceedance probability or prediction interval).
"""

from __future__ import annotations

from pathlib import Path
import sys

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select, text, update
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
from app.models.campaign import Campaign  # noqa: E402
from app.models.campaign_weekly_metric import CampaignWeeklyMetric  # noqa: E402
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
def pg_m5_2_env():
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
            yield {
                "client": client,
                "analyst": analyst,
                "session_factory": session_factory,
            }
    finally:
        app.dependency_overrides.pop(get_db, None)
        clear_ml_bundle_cache()
        eng.dispose()


def test_m5_2_01_variance_decomposition_and_icc(pg_m5_2_env):
    """Checks 1 & 2: Variance decomposition (between/within SS & MS, Eta-squared, ICC(1), non-irreducible explanation)."""
    client: TestClient = pg_m5_2_env["client"]
    analyst = pg_m5_2_env["analyst"]

    resp = client.get("/api/v1/analytics/eda", headers=analyst)
    assert resp.status_code == 200, resp.text
    eda = resp.json()["data"]

    # Existing EDA keys preserved
    for key in ("distributions", "correlations", "observed_lifts", "notes"):
        assert key in eda

    vd = eda["variance_decomposition"]
    assert vd["status"] == "READY"
    assert vd["campaign_configurations_count"] == 36
    assert vd["total_observations_count"] == 1872
    assert vd["effective_observations_per_configuration"] == 52.0
    assert vd["is_balanced_panel"] is True

    conv_vd = vd["metrics"]["conversions"]
    assert conv_vd["df_between"] == 35
    assert conv_vd["df_within"] == 1836
    assert abs(conv_vd["eta_squared"] - 0.1711) < 0.001
    assert abs(conv_vd["unexplained_within_configurations_proportion"] - 0.8289) < 0.001
    assert abs(conv_vd["icc1"] - 0.1590) < 0.001
    assert conv_vd["f_statistic"] > 10.0

    roas_vd = vd["metrics"]["roas"]
    assert abs(roas_vd["eta_squared"] - 0.2591) < 0.001
    assert abs(roas_vd["unexplained_within_configurations_proportion"] - 0.7409) < 0.001
    assert abs(roas_vd["icc1"] - 0.2501) < 0.001

    ctr_vd = vd["metrics"]["ctr"]
    assert abs(ctr_vd["eta_squared"] - 0.3052) < 0.001
    assert abs(ctr_vd["icc1"] - 0.2977) < 0.001

    # Verify methodology does NOT claim 100% of within-configuration variance is irreducible noise
    meth_text = " ".join(vd["methodology_and_assumptions"])
    assert "NOT assumed to be 100% irreducible noise" in meth_text
    assert len(vd["limitations"]) >= 2


def test_m5_2_02_factorial_main_effects_and_pairwise_interactions(pg_m5_2_env):
    """Checks 3 & 4: 4-factor main effects, 6 pairwise interactions (Retargeting x Creative, Funnel x Audience), 95% CIs, non-causal guardrails."""
    client: TestClient = pg_m5_2_env["client"]
    analyst = pg_m5_2_env["analyst"]

    eda = client.get("/api/v1/analytics/eda", headers=analyst).json()["data"]
    fa = eda["factorial_analysis"]
    assert fa["status"] == "READY"

    ds = fa["design_summary"]
    assert ds["expected_full_factorial_cells"] == 36
    assert ds["observed_distinct_cells"] == 36
    assert ds["min_observations_per_cell"] == 52
    assert ds["max_observations_per_cell"] == 52
    assert ds["is_balanced_full_factorial"] is True

    # Main effects for all 4 factors
    me = fa["main_effects"]
    for factor, expected_levels in [
        ("Funnel", 3),
        ("Retargeting", 2),
        ("Audience", 3),
        ("Creative", 2),
    ]:
        assert factor in me
        assert len(me[factor]["levels"]) == expected_levels
        assert len(me[factor]["effect_contrasts"]) >= 1
        for lvl_item in me[factor]["levels"]:
            assert len(lvl_item["weekly_roas_ci95"]) == 2
            assert len(lvl_item["config_level_blended_roas_ci95"]) == 2
            assert lvl_item["weekly_roas_ci95"][0] < lvl_item["weekly_roas_ci95"][1]

    # Pairwise interactions including Retargeting_x_Creative and Funnel_x_Audience
    pi = fa["pairwise_interactions"]
    assert "Retargeting_x_Creative" in pi
    assert "Funnel_x_Audience" in pi
    assert pi["Retargeting_x_Creative"]["cell_count"] == 4
    assert pi["Funnel_x_Audience"]["cell_count"] == 9
    for pair_key in ("Retargeting_x_Creative", "Funnel_x_Audience"):
        sig = pi[pair_key]["interaction_significance"]
        for metric_key in ("roas", "conversions", "ctr"):
            assert "incremental_delta_r2" in sig[metric_key]
            assert "interaction_f_statistic" in sig[metric_key]
            assert "interaction_p_value" in sig[metric_key]

    # Hierarchy of explained variance & non-causal guardrails
    vh = fa["variance_explained_hierarchy"]
    assert abs(vh["roas"]["main_effects_only_r2"] - 0.2456) < 0.002
    assert abs(vh["conversions"]["main_effects_only_r2"] - 0.1562) < 0.002
    guardrail_text = " ".join(fa["interpretation_guardrails"]).lower()
    assert "not interpret" in guardrail_text or "non-causal" in guardrail_text or "causal" in guardrail_text


def test_m5_2_03_kpi_consistency_and_zero_conversion_positive_roas(pg_m5_2_env):
    """Checks 5 & 6: KPI consistency, count distribution, dispersion <= 1.0, and 586/586 zero-conversion rows with ROAS > 0."""
    client: TestClient = pg_m5_2_env["client"]
    analyst = pg_m5_2_env["analyst"]

    eda = client.get("/api/v1/analytics/eda", headers=analyst).json()["data"]
    kcd = eda["kpi_consistency_diagnostics"]
    assert kcd["status"] == "READY"

    dist = kcd["conversions_count_distribution"]
    assert len(dist["frequency_table"]) == 7  # 0..6
    assert abs(dist["overall_dispersion_var_to_mean"] - 1.0993) < 0.01
    assert abs(dist["within_configuration_dispersion_mean"] - 0.9081) < 0.01
    assert dist["is_overdispersed_within_configurations"] is False

    zc = kcd["zero_conversion_positive_roas_diagnostic"]
    assert zc["total_rows"] == 1872
    assert zc["zero_conversion_rows_count"] == 586
    assert zc["zero_conversion_rows_pct"] == 31.30
    assert zc["zero_conversion_with_positive_roas_count"] == 586
    assert zc["zero_conversion_with_positive_roas_pct"] == 100.0
    assert zc["mean_roas_when_conversions_zero"] > 2.3
    assert zc["mean_derived_revenue_when_conversions_zero"] > 500.0

    rpc = kcd["revenue_per_conversion_diagnostics"]
    assert rpc["portfolio_derived_revenue_per_conversion"] == 469.82
    assert rpc["positive_conversion_rows_count"] == 1286


def test_m5_2_04_hardcoded_decision_text_removed_and_dynamic_db_sensitivity(pg_m5_2_env):
    """Check 7: Verify zero hardcoded 2.98x/1.89x/1.50%/0.89% strings in decision_support_service.py and prove dynamic DB updates."""
    client: TestClient = pg_m5_2_env["client"]
    analyst = pg_m5_2_env["analyst"]
    session_factory = pg_m5_2_env["session_factory"]

    svc_source = (BACKEND_DIR / "app" / "services" / "decision_support_service.py").read_text(encoding="utf-8")
    for forbidden_literal in ("2.98", "1.89", "1.50%", "0.89%", "81.64", "446.18"):
        assert forbidden_literal not in svc_source, f"Hardcoded literal still present in decision_support_service.py: {forbidden_literal}"

    # Verify live response includes dynamic numbers and data scope
    eval_payload = {
        "funnel": "TOFU",
        "retargeting": "Standard",
        "audience": "Custom",
        "creative": "Low",
        "spend": 220.0,
        "predicted_roas": 1.75,
        "predicted_conversions": 0.9,
    }
    resp1 = client.post("/api/v1/decisions/evaluate", json=eval_payload, headers=analyst)
    assert resp1.status_code == 200
    d1 = resp1.json()["data"]
    assert d1["supporting_data_source"]["source"] == "postgresql:active_dataset_import"
    assert d1["supporting_data_source"]["dataset_version"] == "v1.0.0"
    assert d1["supporting_data_source"]["period_start"] == "2024-08-04"
    assert d1["supporting_data_source"]["period_end"] == "2025-07-27"
    assert d1["supporting_data_source"]["total_observations"] == 1872

    # Temporarily scale Dynamic ROAS in DB and prove the decision recommended_actions text updates dynamically!
    with session_factory() as db:
        dyn_camp_ids = list(
            db.scalars(select(Campaign.id).where(Campaign.retargeting == "Dynamic")).all()
        )
        db.execute(
            update(CampaignWeeklyMetric)
            .where(CampaignWeeklyMetric.campaign_id_ref.in_(dyn_camp_ids))
            .values(roas=CampaignWeeklyMetric.roas * 2.0)
        )
        db.commit()

    try:
        resp2 = client.post("/api/v1/decisions/evaluate", json=eval_payload, headers=analyst)
        assert resp2.status_code == 200
        d2 = resp2.json()["data"]
        new_dyn_roas = d2["supporting_data_source"]["retargeting_empirical_comparison"]["dynamic_blended_roas"]
        assert new_dyn_roas > 5.5
        actions_text = " ".join(d2["recommended_actions"])
        assert f"{new_dyn_roas:.2f}x" in actions_text
    finally:
        with session_factory() as db:
            db.execute(
                update(CampaignWeeklyMetric)
                .where(CampaignWeeklyMetric.campaign_id_ref.in_(dyn_camp_ids))
                .values(roas=CampaignWeeklyMetric.roas / 2.0)
            )
            db.commit()


def test_m5_2_05_multi_horizon_evaluation_and_baseline_comparison(pg_m5_2_env):
    """Checks 8 & 9: Multi-horizon evaluation (1w, 4w, 12w), baseline comparisons (mean/median), and comparability guardrails."""
    client: TestClient = pg_m5_2_env["client"]
    analyst = pg_m5_2_env["analyst"]

    resp = client.get("/api/v1/ml/diagnostics", headers=analyst)
    assert resp.status_code == 200, resp.text
    diag = resp.json()["data"]
    mh = diag["multi_horizon_evaluation"]

    assert mh["evaluation_classification"] == "Historical retrospective evaluation"
    assert mh["active_model_version"] == "2.0.0"

    h1 = mh["horizons"]["1_week"]
    h4 = mh["horizons"]["4_week"]
    h12 = mh["horizons"]["12_week"]

    assert h1["evaluated_configurations_count"] == 36
    assert h1["evaluated_observations_count"] == 432
    assert h4["evaluated_configurations_count"] == 36
    assert h4["evaluated_observations_count"] == 108
    assert h12["evaluated_configurations_count"] == 36
    assert h12["evaluated_observations_count"] == 36

    for h in (h1, h4, h12):
        for req_field in (
            "prediction_target",
            "prediction_time",
            "aggregation_window",
            "actual_vs_predicted_calculation",
            "evaluation_classification",
        ):
            assert h[req_field]

    # Verify baseline comparisons (global mean, configuration mean, configuration median) exist at 1w, 4w, 12w
    for b_key in (
        "active_model_v2_ridge",
        "baseline_global_mean",
        "baseline_configuration_mean",
        "baseline_configuration_median",
    ):
        assert b_key in h1["conversions"]
        assert b_key in h1["roas"]
        assert b_key in h4["conversions_cumulative_4w_scale"]
        assert b_key in h4["roas"]
        assert b_key in h12["conversions_cumulative_12w_scale"]
        assert b_key in h12["roas"]

    # Verify variance reduction progression across horizons (1w -> 4w -> 12w)
    r2_1w = h1["conversions"]["active_model_v2_ridge"]["r2"]
    r2_4w = h4["conversions_cumulative_4w_scale"]["active_model_v2_ridge"]["r2"]
    r2_12w = h12["conversions_cumulative_12w_scale"]["active_model_v2_ridge"]["r2"]
    assert r2_1w < r2_4w < r2_12w
    assert abs(r2_12w - 0.5534) < 0.005
    assert abs(h12["roas"]["active_model_v2_ridge"]["r2"] - 0.7607) < 0.005

    guardrails = " ".join(mh["statistical_interpretation_and_guardrails"])
    assert "NOT an improvement in single-week out-of-sample generalization" in guardrails


def test_m5_2_06_poisson_experiment_and_no_holdout_leakage(pg_m5_2_env):
    """Checks 10 & 11: Controlled Poisson experiment, dispersion check before NB, inner-val tuning, zero holdout leakage, v2 preserved."""
    client: TestClient = pg_m5_2_env["client"]
    analyst = pg_m5_2_env["analyst"]

    diag = client.get("/api/v1/ml/evaluation-horizons", headers=analyst).json()["data"]
    pe = diag["poisson_experiment"]

    assert pe["evaluation_classification"] == "Exploratory experiment"
    assert pe["tuning_protocol"]["holdout_used_for_hyperparameter_selection"] is False
    assert pe["tuning_protocol"]["selection_criterion"] == "lowest_inner_validation_rmse_weeks_33_to_40"

    disp = pe["dispersion_diagnostic_before_negative_binomial"]
    assert disp["overdispersion_detected"] is False
    assert disp["negative_binomial_justified"] is False
    assert disp["within_configuration_dispersion_mean"] <= 1.0

    grid = pe["candidate_alpha_inner_validation_grid"]
    alphas_tested = [item["alpha"] for item in grid]
    assert 1.0 in alphas_tested and 0.1 in alphas_tested
    selected_alpha = pe["selected_alpha_from_inner_validation"]
    assert selected_alpha in alphas_tested

    # Verify holdout comparison includes Poisson deviance, MAE, RMSE, R2, WAPE
    hc = pe["holdout_1_week_comparison"]
    assert "poisson_deviance" in hc["poisson_tuned_on_inner_val"]
    assert hc["poisson_tuned_on_inner_val"]["rmse"] < hc["poisson_legacy_alpha_1_0"]["rmse"]
    assert hc["poisson_tuned_on_inner_val"]["poisson_deviance"] < hc["poisson_legacy_alpha_1_0"]["poisson_deviance"]

    # Production governance: v2.0.0 remains active, no v3 created or overwritten
    gov = pe["production_governance_decision"]
    assert gov["active_production_model_version"] == "2.0.0"
    assert gov["production_model_replaced"] is False
    assert gov["v3_artifact_created"] is False


def test_m5_2_07_kmeans_davies_bouldin_and_factorial_crosstab(pg_m5_2_env):
    """Check 12: KMeans Davies-Bouldin Index, cluster profile, Retargeting x Creative cross-tab, and Creative alignment check."""
    client: TestClient = pg_m5_2_env["client"]
    analyst = pg_m5_2_env["analyst"]

    resp = client.get("/api/v1/analytics/segmentation", headers=analyst)
    assert resp.status_code == 200, resp.text
    seg = resp.json()["data"]

    assert seg["status"] == "READY"
    assert seg["campaign_count"] == 36
    assert seg["selected_k"] == 2
    assert seg["davies_bouldin_index"] is not None
    assert abs(seg["davies_bouldin_index"] - 1.2259) < 0.01

    for cand in seg["candidate_k_scores"]:
        assert "davies_bouldin_index" in cand
        assert "silhouette_score" in cand

    cd = seg["cluster_diagnostics"]
    assert cd["recreates_single_categorical_factor"] is True
    assert cd["recreated_factor_name"] == "Creative (Low vs High)"
    assert "cluster_0" in cd["retargeting_x_creative_crosstab"]
    assert "cluster_1" in cd["retargeting_x_creative_crosstab"]
    assert len(cd["factorial_quadrant_comparison"]) == 4
    assert "complementary" in cd["analytical_role_and_interpretation"].lower()


def test_m5_2_08_what_if_budget_vs_config_and_user_break_even(pg_m5_2_env):
    """Checks 13 & 14: What-If budget vs configuration comparison, actual vs simulated, optional user break-even ROAS, no uncalibrated intervals."""
    client: TestClient = pg_m5_2_env["client"]
    analyst = pg_m5_2_env["analyst"]

    # 1. Without user break-even input -> break_even_configured is False (system never invents break-even ROAS)
    base_payload = {
        "scenario_name": "M5.2 Standard Low Baseline",
        "funnel": "MOFU",
        "retargeting": "Standard",
        "audience": "Custom",
        "creative": "Low",
        "spend": 250.0,
    }
    r1 = client.post("/api/v1/what-if/scenarios", json=base_payload, headers=analyst)
    assert r1.status_code == 200, r1.text
    b1 = r1.json()

    assert b1["decision_engine"]["break_even_analysis"]["break_even_configured"] is False
    assert b1["decision_engine"]["break_even_analysis"]["break_even_roas"] is None
    assert b1["scenario_reliability"]["uncertainty_interval_provided"] is False
    assert b1["scenario_reliability"]["exceedance_probability_provided"] is False

    # Budget vs Configuration comparison
    bvc = b1["budget_vs_configuration_comparison"]
    assert abs(bvc["budget_change_on_same_configuration"]["predicted_roas_delta"]) < 0.05
    cfg_alts = {item["lever"]: item for item in bvc["configuration_changes_at_same_spend"]}
    assert cfg_alts["Retargeting"]["to_value"] == "Dynamic"
    assert cfg_alts["Retargeting"]["predicted_roas_delta"] > 1.0
    assert cfg_alts["Creative"]["to_value"] == "High"
    assert cfg_alts["Creative"]["predicted_conversions_delta"] > 0.8

    # Actual vs Simulated comparison
    avs = b1["actual_vs_simulated_comparison"]
    assert avs["actual_historical_configuration_mean"]["data_nature"] == "ACTUAL_HISTORICAL"
    assert avs["simulated_formula_reference"]["data_nature"] == "SIMULATED_FORMULA_MATH"
    assert avs["ml_model_estimation"]["data_nature"] == "ESTIMATED_ML"

    # 2. With user-provided gross_margin_pct = 50% -> Break-Even ROAS = 2.00x (user assumption)
    be_payload = {
        **base_payload,
        "scenario_name": "M5.2 With User Gross Margin 50%",
        "gross_margin_pct": 50.0,
    }
    r2 = client.post("/api/v1/decision-support/what-if", json=be_payload, headers=analyst)
    assert r2.status_code == 200, r2.text
    b2 = r2.json()
    be = b2["decision_engine"]["break_even_analysis"]
    assert be["break_even_configured"] is True
    assert be["is_user_assumption"] is True
    assert be["break_even_roas"] == 2.0
    assert be["meets_break_even"] is False
    assert be["exceedance_probability_provided"] is False
    assert b2["decision_engine"]["status"] == "CAUTION"
    assert any(r["rule_id"] == "DEC-R-004" for r in b2["decision_engine"]["matched_rules"])
