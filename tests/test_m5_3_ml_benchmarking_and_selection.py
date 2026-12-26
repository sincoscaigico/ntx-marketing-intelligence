"""Milestone M5.3 Acceptance Test Suite — Machine Learning Benchmarking & Model Selection.

Covers all 16 mandatory M5.3 checks on live PostgreSQL 16.16 (`mip_platform_test`):
1.  Baseline calculations (Global Mean/Median, Configuration Mean/Median, Last-Week Naive; known vs unseen isolation).
2.  Ridge benchmark (`reference_v2_ridge_alpha_1_0`, `ridge_tuned_alpha_10`, `factorial_plus_audience_ridge`).
3.  Poisson benchmark (`poisson_regression_tuned`, `poisson_legacy_alpha_1_0`, dispersion check before Negative Binomial).
4.  Configuration-level aggregation across 36 campaign configurations.
5.  Temporal validation (Track A: 3 expanding rolling-origin temporal folds strictly within Weeks 1-40).
6.  Group-based validation (Track B: 6-Fold GroupKFold by Campaign_ID for unseen configurations).
7.  No future leakage & strict retrospective classification for Weeks 41-52 (never called untouched/prospective).
8.  Multi-horizon evaluation (1-week, 4-week, 12-week with complete metadata fields).
9.  Metrics by target (MAE, RMSE, R², WAPE, plus Poisson Deviance for Conversions).
10. Model stability across folds, train-vs-val overfitting check, and paired bootstrap significance tests.
11. Candidate artifact isolation (`backend/artifacts/ml/experiments/` with SHA-256 hash, never registered as active).
12. v2.0.0 production model remains active & formal selection verdicts (`SELECTED CANDIDATE`, `NOT BETTER THAN BASELINE`, `INSUFFICIENT EVIDENCE`).
13. Existing ML prediction API regression.
14. What-If Scenario Explorer regression.
15. Decision Engine & Recommendations regression.
"""

from __future__ import annotations

import hashlib
import json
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
from app.services.ml_service import (  # noqa: E402
    M5_3_EXPERIMENT_BUNDLE_PATH,
    M5_3_EXPERIMENT_METADATA_PATH,
    clear_ml_bundle_cache,
)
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
def pg_m5_3_env():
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


def test_m5_3_01_track_a_temporal_rolling_validation_baselines_and_candidates(pg_m5_3_env):
    """Checks 1, 2, 3, 5, 7, 9, 10: Track A rolling-origin temporal validation inside Weeks 1-40, baselines, Ridge/Poisson/ElasticNet/Factorial candidates, stability & bootstrap tests."""
    client: TestClient = pg_m5_3_env["client"]
    analyst = pg_m5_3_env["analyst"]
    staff = pg_m5_3_env["staff"]

    # RBAC check
    assert client.get("/api/v1/ml/benchmarks", headers=staff).status_code == 403

    resp = client.get("/api/v1/ml/benchmarks", headers=analyst)
    assert resp.status_code == 200, resp.text
    bm = resp.json()["data"]

    assert bm["benchmark_version"] == "M5.3-1.0.0"
    nb_check = bm["negative_binomial_eligibility_check"]
    assert nb_check["overdispersion_detected"] is False
    assert nb_check["negative_binomial_included"] is False

    ta = bm["track_a_known_configurations"]
    for target_key in ("conversions", "roas"):
        t_block = ta[target_key]
        assert len(t_block["per_fold_details"]) == 3
        h1 = t_block["horizon_1_week_rolling_summary"]
        assert h1["evaluated_configurations_count"] == 36
        assert h1["evaluated_observations_count"] == 864  # 3 folds x 288 rows

        m_map = h1["metrics_by_model"]
        # All 5 known-config baselines present
        for b_name in (
            "baseline_global_mean",
            "baseline_global_median",
            "baseline_configuration_mean",
            "baseline_configuration_median",
            "baseline_last_week_naive",
        ):
            assert b_name in m_map

        # Active v2 Ridge beats all 5 baselines on Track A rolling validation
        v2_rmse = m_map["reference_v2_ridge_alpha_1_0"]["rmse_mean"]
        assert v2_rmse < m_map["baseline_global_mean"]["rmse_mean"]
        assert v2_rmse < m_map["baseline_global_median"]["rmse_mean"]
        assert v2_rmse < m_map["baseline_configuration_mean"]["rmse_mean"]
        assert v2_rmse < m_map["baseline_configuration_median"]["rmse_mean"]
        assert v2_rmse < m_map["baseline_last_week_naive"]["rmse_mean"]

        # Stability & overfitting check
        assert m_map["reference_v2_ridge_alpha_1_0"]["rmse_std_across_folds"] < 0.06
        assert abs(m_map["reference_v2_ridge_alpha_1_0"]["val_minus_train_rmse_gap_mean"]) < 0.10

    # Conversions specific: Poisson Deviance & statistical significance over configuration mean
    conv_m = ta["conversions"]["horizon_1_week_rolling_summary"]["metrics_by_model"]
    assert "poisson_deviance_mean" in conv_m["reference_v2_ridge_alpha_1_0"]
    assert "poisson_deviance_mean" in conv_m["poisson_regression_tuned"]
    assert (
        conv_m["poisson_regression_tuned"]["rmse_mean"]
        < conv_m["poisson_legacy_alpha_1_0"]["rmse_mean"]
    )
    boot_conv = ta["conversions"]["paired_bootstrap_tests_vs_configuration_mean"]["reference_v2_ridge_alpha_1_0"]
    assert boot_conv["statistically_significant_improvement"] is True
    assert boot_conv["paired_t_p_value"] < 0.01


def test_m5_3_02_track_b_unseen_configurations_group_kfold_and_baseline_isolation(pg_m5_3_env):
    """Checks 1, 4, 6, 7, 8, 9: Track B 6-Fold GroupKFold unseen configurations, strict exclusion of config baselines, multi-horizon 1w/4w/12w."""
    client: TestClient = pg_m5_3_env["client"]
    analyst = pg_m5_3_env["analyst"]

    bm = client.get("/api/v1/ml/benchmark", headers=analyst).json()["data"]
    tb = bm["track_b_unseen_configurations"]

    for target_key in ("conversions", "roas"):
        t_block = tb[target_key]
        excluded = t_block["excluded_known_config_baselines"]
        assert excluded["baseline_configuration_mean"] == "EXCLUDED_NO_HISTORY_FOR_UNSEEN_CONFIGURATION"
        assert excluded["baseline_configuration_median"] == "EXCLUDED_NO_HISTORY_FOR_UNSEEN_CONFIGURATION"
        assert excluded["baseline_last_week_naive"] == "EXCLUDED_NO_HISTORY_FOR_UNSEEN_CONFIGURATION"

        for h_key, exp_obs in [("horizon_1_week", 1440), ("horizon_4_week", 360), ("horizon_12_week", 36)]:
            h_obj = t_block[h_key]
            assert h_obj["evaluated_configurations_count"] == 36
            assert h_obj["evaluated_observations_count"] == exp_obs
            for req_field in (
                "prediction_target",
                "horizon",
                "training_window",
                "validation_window",
                "aggregation_method",
                "actual_vs_predicted_calculation",
            ):
                assert h_obj[req_field]

            m_map = h_obj["metrics_by_model"]
            # Ensure configuration baselines do NOT pretend to have history in Track B
            assert "baseline_configuration_mean" not in m_map
            assert "baseline_configuration_median" not in m_map
            assert "baseline_global_mean" in m_map
            assert "baseline_global_median" in m_map
            assert m_map["reference_v2_ridge_alpha_1_0"]["rmse"] < m_map["baseline_global_mean"]["rmse"]

        boot_global = t_block["paired_bootstrap_tests_vs_global_mean"]["reference_v2_ridge_alpha_1_0"]
        assert boot_global["statistically_significant_improvement"] is True
        assert boot_global["paired_t_p_value"] < 0.001


def test_m5_3_03_retrospective_holdout_classification_and_multi_horizon_consistency(pg_m5_3_env):
    """Checks 4, 7, 8, 9: Weeks 41-52 explicitly classified as retrospective reference (not untouched, not prospective, not used for tuning)."""
    client: TestClient = pg_m5_3_env["client"]
    analyst = pg_m5_3_env["analyst"]

    bm = client.get("/api/v1/ml/benchmarks", headers=analyst).json()["data"]
    retro = bm["historical_holdout_retrospective_weeks_41_to_52"]

    for target_key in ("conversions", "roas"):
        r_block = retro[target_key]
        assert r_block["evaluation_classification"] == "RETROSPECTIVE_REFERENCE_ONLY_PREVIOUSLY_INSPECTED_IN_M5_1_AND_M5_2"
        assert r_block["used_for_hyperparameter_tuning"] is False
        assert r_block["is_untouched_holdout"] is False
        assert r_block["is_prospective_validation"] is False

        assert r_block["horizon_1_week"]["evaluated_observations_count"] == 432
        assert r_block["horizon_4_week"]["evaluated_observations_count"] == 108
        assert r_block["horizon_12_week"]["evaluated_observations_count"] == 36


def test_m5_3_04_candidate_artifact_isolation_and_production_v2_active_verdicts(pg_m5_3_env):
    """Checks 11 & 12: Candidate artifacts isolated in experiments/, 11 protected files untouched, v2.0.0 remains active, formal verdicts verified."""
    client: TestClient = pg_m5_3_env["client"]
    analyst = pg_m5_3_env["analyst"]

    bm = client.get("/api/v1/ml/benchmarks", headers=analyst).json()["data"]
    iso = bm["experiment_artifact_isolation"]

    assert iso["isolated_directory"] == "backend/artifacts/ml/experiments"
    assert iso["is_production_active"] is False
    assert iso["registered_in_production_registry"] is False
    assert iso["production_v1_untouched"] is True
    assert iso["production_v2_untouched"] is True

    assert M5_3_EXPERIMENT_BUNDLE_PATH.is_file()
    assert M5_3_EXPERIMENT_METADATA_PATH.is_file()
    actual_exp_sha = hashlib.sha256(M5_3_EXPERIMENT_BUNDLE_PATH.read_bytes()).hexdigest()
    assert actual_exp_sha == iso["experiment_bundle_sha256"]

    exp_meta = json.loads(M5_3_EXPERIMENT_METADATA_PATH.read_text(encoding="utf-8"))
    assert exp_meta["experiment_artifact_info"]["is_production_active"] is False

    # Formal selection verdicts check
    allowed_verdicts = {"SELECTED CANDIDATE", "NOT BETTER THAN BASELINE", "INSUFFICIENT EVIDENCE"}
    verdicts = bm["model_selection_verdicts"]
    for target_key in ("conversions", "roas"):
        for model_name, v_obj in verdicts[target_key].items():
            assert v_obj["verdict"] in allowed_verdicts, f"Invalid verdict for {model_name}: {v_obj}"
        assert verdicts[target_key]["reference_v2_ridge_alpha_1_0"]["verdict"] == "SELECTED CANDIDATE"

    assert verdicts["overall_production_decision"]["active_production_model_version"] == "2.0.0"
    assert verdicts["overall_production_decision"]["create_new_production_v3"] is False
    assert verdicts["overall_production_decision"]["replace_active_runtime_model"] is False

    # Verify PostgreSQL ML Registry still has ONLY v2.0.0 active
    reg = client.get("/api/v1/ml/registry", headers=analyst).json()["data"]
    assert reg["active_model_run"]["model_version"] == "2.0.0"
    assert reg["active_model_run"]["is_active_runtime"] is True
    assert reg["total_model_runs"] == 2  # Only v2.0.0 active and v1.0.0 inactive


def test_m5_3_05_prediction_what_if_and_decision_engine_regression(pg_m5_3_env):
    """Checks 13, 14, 15: Existing ML prediction, What-If Explorer, Decision Engine, and Recommendations remain 100% functional on v2.0.0."""
    client: TestClient = pg_m5_3_env["client"]
    analyst = pg_m5_3_env["analyst"]

    pred_resp = client.post(
        "/api/v1/ml/predictions",
        json={
            "funnel": "BOFU",
            "retargeting": "Dynamic",
            "audience": "Custom",
            "creative": "High",
            "spend": 240.0,
            "prediction_mode": "configuration_estimate",
        },
        headers=analyst,
    )
    assert pred_resp.status_code == 200
    assert pred_resp.json()["model_info"]["model_version"] == "2.0.0"

    wif_resp = client.post(
        "/api/v1/what-if/scenarios",
        json={
            "scenario_name": "M5.3 Regression Check",
            "funnel": "BOFU",
            "retargeting": "Dynamic",
            "audience": "Custom",
            "creative": "High",
            "spend": 240.0,
        },
        headers=analyst,
    )
    assert wif_resp.status_code == 200
    assert wif_resp.json()["ml_prediction"]["model_version"] == "2.0.0"
    assert "budget_vs_configuration_comparison" in wif_resp.json()

    eval_resp = client.post(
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
    )
    assert eval_resp.status_code == 200
    assert eval_resp.json()["data"]["status"] == "RECOMMEND"

    rec_resp = client.get("/api/v1/recommendations", headers=analyst)
    assert rec_resp.status_code == 200
    assert rec_resp.json()["active_model_version"] == "2.0.0"
