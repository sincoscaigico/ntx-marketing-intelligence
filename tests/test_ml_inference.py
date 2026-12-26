"""Tests for Phase D & Phase 2 Remediation: ML Training, Holdout Isolation, Artifact Integrity, and Inference API."""

import hashlib
import json
from pathlib import Path

import pytest

import app.services.ml_service as ml_service
from app.services.data_pipeline_service import run_data_pipeline
from app.services.ml_service import (
    BUNDLE_PATH,
    LEGACY_V1_BUNDLE_PATH,
    LEGACY_V1_METADATA_PATH,
    METADATA_PATH,
    MLArtifactIntegrityError,
    MLArtifactUnavailableError,
    clear_ml_bundle_cache,
    get_model_catalog_metadata,
    load_ml_bundle,
    train_and_save_production_models,
)


def test_ml_training_and_artifact_persistence(tmp_path: Path):
    """Train models in an isolated tmp_path without touching production artifacts or processed CSVs."""
    bundle_out = tmp_path / "campaign_ml_bundle_v2.joblib"
    meta_out = tmp_path / "model_metadata_v2.json"

    metadata = train_and_save_production_models(
        artifact_dir=tmp_path,
        persist_pipeline_outputs=False,
        allow_overwrite=False,
    )
    assert bundle_out.is_file()
    assert meta_out.is_file()
    assert metadata["model_version"] == "2.0.0"

    # Verify non-circular SHA-256 hash matches actual file on disk
    actual_sha = hashlib.sha256(bundle_out.read_bytes()).hexdigest()
    assert metadata["artifact_sha256"] == actual_sha

    # Verify holdout isolation protocol metadata
    protocol = metadata["validation_protocol"]
    assert protocol["inner_train_rows"] == 1152
    assert protocol["inner_validation_rows"] == 288
    assert protocol["train_rows"] == 1440
    assert protocol["test_rows"] == 432

    assert metadata["selected_models"]["configuration_estimate_conversions"]["beats_global_baseline_rmse"] is True
    assert metadata["selected_models"]["configuration_estimate_roas"]["beats_global_baseline_rmse"] is True

    bundle = load_ml_bundle(bundle_path=bundle_out, metadata_path=meta_out, use_cache=False)
    assert "models" in bundle
    assert len(bundle["config_lookup"]) == 36


def test_holdout_isolation_and_internal_validation_selection():
    """Verify that model selection uses Weeks 33-40 internal validation and never picks based on Weeks 41-52 holdout."""
    metadata = get_model_catalog_metadata()
    assert metadata["model_version"] == "2.0.0"
    protocol = metadata["validation_protocol"]
    assert protocol["inner_train_period"] == "2024-08-04 to 2025-03-09"
    assert protocol["inner_validation_period"] == "2025-03-16 to 2025-05-04"
    assert protocol["test_period"] == "2025-05-11 to 2025-07-27"

    inner_val_bench = metadata["evaluation_benchmarks"]["internal_validation_weeks_33_to_40"]
    for task_key in ("configuration_estimate_conversions", "configuration_estimate_roas"):
        task_info = metadata["selected_models"][task_key]
        assert task_info["selection_criterion"] == "lowest_internal_validation_rmse_weeks_33_to_40"
        selected_algo = task_info["algorithm"]
        candidates = {
            k: v
            for k, v in inner_val_bench[task_key].items()
            if not k.startswith("baseline_")
        }
        min_inner_val_rmse = min(c["rmse"] for c in candidates.values())
        assert candidates[selected_algo]["rmse"] == min_inner_val_rmse

    # Specifically for configuration_estimate_conversions, ridge wins inner validation (1.0725 vs 1.0726)
    # even though ridge_alpha_5 has slightly lower holdout RMSE (0.9639 vs 0.9645) — proving holdout was not used!
    conv_inner = inner_val_bench["configuration_estimate_conversions"]
    conv_holdout = metadata["evaluation_benchmarks"]["configuration_estimate_conversions"]
    assert metadata["selected_models"]["configuration_estimate_conversions"]["algorithm"] == "ridge"
    assert conv_inner["ridge"]["rmse"] < conv_inner["ridge_alpha_5"]["rmse"]
    assert conv_holdout["ridge_alpha_5"]["rmse"] < conv_holdout["ridge"]["rmse"]


def test_temporal_leakage_prevention_in_feature_engineering():
    """Verify lag and rolling features use strict shift(1) within each campaign and never leak current/future weeks."""
    pipe_res = run_data_pipeline(persist_outputs=False)
    feat_df = pipe_res["dataframe"]

    # Week 1 rows must have NaN for lag-1 features before dropping warm-up weeks
    week1_rows = feat_df[feat_df["Week_Index"] == 1]
    assert len(week1_rows) == 36
    assert week1_rows["Conversions_Lag1"].isna().all()
    assert week1_rows["ROAS_Lag1"].isna().all()
    assert week1_rows["Spend_Lag1"].isna().all()

    # Check exact shift(1) alignment for CAMP_01 across all weeks
    camp1 = feat_df[feat_df["Campaign_ID"] == "CAMP_01"].sort_values("Week_Index").reset_index(drop=True)
    for idx in range(1, len(camp1)):
        assert camp1.loc[idx, "Conversions_Lag1"] == pytest.approx(camp1.loc[idx - 1, "Conversions"])
        assert camp1.loc[idx, "ROAS_Lag1"] == pytest.approx(camp1.loc[idx - 1, "ROAS"])
        assert camp1.loc[idx, "Spend_Lag1"] == pytest.approx(camp1.loc[idx - 1, "Spend"])

    # Verify chronological boundary between training (Weeks 1-40) and holdout (Weeks 41-52)
    train_max_date = feat_df[feat_df["Week_Index"] <= 40]["Date_Parsed"].max()
    test_min_date = feat_df[feat_df["Week_Index"] > 40]["Date_Parsed"].min()
    assert train_max_date < test_min_date


def test_preprocessing_leakage_prevention():
    """Verify preprocessing transformers inside selected pipelines are fitted strictly on the 40-week training window."""
    pipe_res = run_data_pipeline(persist_outputs=False)
    feat_df = pipe_res["dataframe"]
    train_df = feat_df[feat_df["Week_Index"] <= 40].copy()

    bundle = load_ml_bundle()
    conv_pipe = bundle["models"]["cfg_conversions"]
    pre = conv_pipe.named_steps["prep"]
    num_scaler = pre.named_transformers_["num"]

    # StandardScaler on Spend must reflect the 1,440 training rows (Weeks 1-40), not the full 1,872 dataset
    expected_train_spend_mean = float(train_df["Spend"].mean())
    full_dataset_spend_mean = float(feat_df["Spend"].mean())
    scaler_spend_mean = float(num_scaler.mean_[0])

    assert scaler_spend_mean == pytest.approx(expected_train_spend_mean, rel=1e-6)
    assert scaler_spend_mean != pytest.approx(full_dataset_spend_mean, rel=1e-4)
    assert int(num_scaler.n_samples_seen_) == 1440


def test_artifact_protection_against_legacy_v1_overwrite():
    """Ensure train_and_save_production_models refuses to overwrite legacy v1 artifacts."""
    with pytest.raises(PermissionError, match="Overwriting legacy v1 artifact files is prohibited"):
        train_and_save_production_models(
            artifact_dir=LEGACY_V1_BUNDLE_PATH.parent,
            bundle_filename=LEGACY_V1_BUNDLE_PATH.name,
            metadata_filename=LEGACY_V1_METADATA_PATH.name,
            allow_overwrite=True,
            persist_pipeline_outputs=False,
        )


def test_artifact_hash_mismatch_rejection(tmp_path: Path, monkeypatch):
    """Verify that tampering with bundle bytes or loading mismatched v1 artifacts raises MLArtifactIntegrityError before deserialization."""
    bundle_copy = tmp_path / "bundle.joblib"
    meta_copy = tmp_path / "metadata.json"
    bundle_copy.write_bytes(BUNDLE_PATH.read_bytes())

    meta_data = json.loads(METADATA_PATH.read_text(encoding="utf-8"))
    meta_data["artifact_sha256"] = "0" * 64
    meta_copy.write_text(json.dumps(meta_data), encoding="utf-8")

    joblib_load_called = False

    def spy_joblib_load(*args, **kwargs):
        nonlocal joblib_load_called
        joblib_load_called = True
        raise AssertionError("joblib.load should NEVER be called when SHA-256 verification fails!")

    monkeypatch.setattr(ml_service.joblib, "load", spy_joblib_load)

    with pytest.raises(MLArtifactIntegrityError) as exc_info:
        load_ml_bundle(bundle_path=bundle_copy, metadata_path=meta_copy, use_cache=False)
    assert exc_info.value.error_code == "ARTIFACT_HASH_MISMATCH"
    assert joblib_load_called is False

    # Also verify non-hex 64-character string is rejected before joblib.load
    meta_data["artifact_sha256"] = "z" * 64
    meta_copy.write_text(json.dumps(meta_data), encoding="utf-8")
    with pytest.raises(MLArtifactIntegrityError) as exc_nonhex:
        load_ml_bundle(bundle_path=bundle_copy, metadata_path=meta_copy, use_cache=False)
    assert exc_nonhex.value.error_code == "INVALID_ARTIFACT_HASH_METADATA"
    assert joblib_load_called is False

    # Also verify legacy v1 artifact is rejected due to unsupported version / hash mismatch before joblib.load
    with pytest.raises(MLArtifactIntegrityError):
        load_ml_bundle(bundle_path=LEGACY_V1_BUNDLE_PATH, metadata_path=LEGACY_V1_METADATA_PATH, use_cache=False)
    assert joblib_load_called is False


def test_missing_artifact_handling(tmp_path: Path):
    """Verify missing bundle or metadata raises MLArtifactUnavailableError and does not trigger auto-training."""
    missing_bundle = tmp_path / "nonexistent_bundle.joblib"
    missing_meta = tmp_path / "nonexistent_metadata.json"

    with pytest.raises(MLArtifactUnavailableError) as exc_info:
        load_ml_bundle(bundle_path=missing_bundle, metadata_path=missing_meta, use_cache=False)
    assert exc_info.value.error_code == "MODEL_ARTIFACT_MISSING"
    assert not missing_bundle.exists()
    assert not missing_meta.exists()


def test_corrupted_artifact_handling(tmp_path: Path):
    """Verify corrupted metadata JSON or corrupted joblib binary (with matching hash) raises MLArtifactIntegrityError."""
    # Case 1: Corrupted metadata JSON
    bundle_copy = tmp_path / "bundle.joblib"
    bad_meta = tmp_path / "bad_meta.json"
    bundle_copy.write_bytes(BUNDLE_PATH.read_bytes())
    bad_meta.write_text("{not valid json", encoding="utf-8")

    with pytest.raises(MLArtifactIntegrityError) as exc_info:
        load_ml_bundle(bundle_path=bundle_copy, metadata_path=bad_meta, use_cache=False)
    assert exc_info.value.error_code == "METADATA_CORRUPTED"

    # Case 2: Corrupted joblib payload whose SHA-256 matches metadata
    corrupt_bytes = b"corrupted-joblib-payload-bytes"
    corrupt_bundle = tmp_path / "corrupt_bundle.joblib"
    corrupt_bundle.write_bytes(corrupt_bytes)

    meta_data = json.loads(METADATA_PATH.read_text(encoding="utf-8"))
    meta_data["artifact_sha256"] = hashlib.sha256(corrupt_bytes).hexdigest()
    valid_meta_for_corrupt = tmp_path / "valid_meta_for_corrupt.json"
    valid_meta_for_corrupt.write_text(json.dumps(meta_data), encoding="utf-8")

    with pytest.raises(MLArtifactIntegrityError) as exc_info2:
        load_ml_bundle(bundle_path=corrupt_bundle, metadata_path=valid_meta_for_corrupt, use_cache=False)
    assert exc_info2.value.error_code == "ARTIFACT_CORRUPTED"


def test_incompatible_metadata_handling(tmp_path: Path):
    """Verify unsupported model_version or altered feature_schema in metadata are rejected before deserializing."""
    bundle_copy = tmp_path / "bundle.joblib"
    bundle_copy.write_bytes(BUNDLE_PATH.read_bytes())

    # Unsupported model_version
    meta_v9 = json.loads(METADATA_PATH.read_text(encoding="utf-8"))
    meta_v9["model_version"] = "9.9.9"
    meta_v9_path = tmp_path / "meta_v9.json"
    meta_v9_path.write_text(json.dumps(meta_v9), encoding="utf-8")

    with pytest.raises(MLArtifactIntegrityError) as exc_ver:
        load_ml_bundle(bundle_path=bundle_copy, metadata_path=meta_v9_path, use_cache=False)
    assert exc_ver.value.error_code == "UNSUPPORTED_MODEL_VERSION"

    # Incompatible feature schema
    meta_bad_schema = json.loads(METADATA_PATH.read_text(encoding="utf-8"))
    meta_bad_schema["feature_schema"]["numeric_features_configuration_mode"] = ["Spend", "Tampered_Feature"]
    meta_schema_path = tmp_path / "meta_schema.json"
    meta_schema_path.write_text(json.dumps(meta_bad_schema), encoding="utf-8")

    with pytest.raises(MLArtifactIntegrityError) as exc_schema:
        load_ml_bundle(bundle_path=bundle_copy, metadata_path=meta_schema_path, use_cache=False)
    assert exc_schema.value.error_code == "INCOMPATIBLE_FEATURE_SCHEMA"


def test_ml_models_endpoint(client):
    resp = client.get("/api/v1/ml/models")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["success"] is True
    data = payload["data"]
    assert data["model_version"] == "2.0.0"
    assert "evaluation_benchmarks" in data
    assert "limitations" in data


def test_ml_predictions_in_range_and_out_of_range(client):
    # In-range prediction
    resp = client.post(
        "/api/v1/ml/predictions",
        json={
            "funnel": "MOFU",
            "retargeting": "Dynamic",
            "audience": "Custom",
            "creative": "High",
            "spend": 240.0,
            "prediction_mode": "configuration_estimate",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["status"] == "READY"
    assert body["predictions"]["predicted_conversions"] > 0
    assert body["predictions"]["predicted_roas"] > 0
    assert body["predictions"]["derived_revenue"] == round(
        240.0 * body["predictions"]["predicted_roas"], 2
    )
    assert body["model_info"]["model_version"] == "2.0.0"

    # Out-of-range extrapolation prediction (Spend = $550 > $446.18)
    resp_ext = client.post(
        "/api/v1/ml/predictions",
        json={
            "funnel": "TOFU",
            "retargeting": "Standard",
            "audience": "Lookalike_5%",
            "creative": "Low",
            "spend": 550.0,
            "prediction_mode": "configuration_estimate",
        },
    )
    assert resp_ext.status_code == 200
    body_ext = resp_ext.json()
    assert body_ext["status"] == "OUT_OF_HISTORICAL_RANGE"
    assert any("ngoại suy" in w.lower() or "ngoài phạm vi" in w.lower() for w in body_ext["warnings"])


def test_ml_predictions_next_week_forecast_mode(client):
    resp = client.post(
        "/api/v1/ml/predictions",
        json={
            "funnel": "BOFU",
            "retargeting": "Dynamic",
            "audience": "Lookalike_1%",
            "creative": "High",
            "spend": 220.0,
            "prediction_mode": "next_week_forecast",
            "lag_inputs": {
                "conversions_lag1": 3.0,
                "roas_lag1": 3.2,
                "ctr_lag1": 1.6,
                "spend_lag1": 215.0,
                "conversions_roll4_mean": 2.5,
                "roas_roll4_mean": 3.1,
            },
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["inputs_used"]["prediction_mode"] == "next_week_forecast"
    assert body["predictions"]["predicted_roas"] > 0


def test_ml_predictions_rejects_invalid_category(client):
    resp = client.post(
        "/api/v1/ml/predictions",
        json={
            "funnel": "INVALID_FUNNEL",
            "retargeting": "Dynamic",
            "audience": "Custom",
            "creative": "High",
            "spend": 200.0,
        },
    )
    assert resp.status_code == 422


def test_api_behavior_when_artifact_unavailable_or_tampered(client, monkeypatch, tmp_path: Path):
    """Verify ML and What-If API endpoints return HTTP 503 with structured JSON and never auto-train when artifact is missing or tampered."""
    missing_bundle = tmp_path / "missing.joblib"
    missing_meta = tmp_path / "missing.json"

    monkeypatch.setattr(ml_service, "BUNDLE_PATH", missing_bundle)
    monkeypatch.setattr(ml_service, "METADATA_PATH", missing_meta)
    clear_ml_bundle_cache()

    try:
        resp_models = client.get("/api/v1/ml/models")
        assert resp_models.status_code == 503
        body_models = resp_models.json()
        assert body_models["success"] is False
        assert body_models["status"] == "MODEL_UNAVAILABLE"
        assert body_models["error_code"] == "MODEL_ARTIFACT_MISSING"

        resp_pred = client.post(
            "/api/v1/ml/predictions",
            json={
                "funnel": "MOFU",
                "retargeting": "Dynamic",
                "audience": "Custom",
                "creative": "High",
                "spend": 240.0,
            },
        )
        assert resp_pred.status_code == 503
        assert resp_pred.json()["error_code"] == "MODEL_ARTIFACT_MISSING"

        resp_wif = client.post(
            "/api/v1/what-if/scenarios",
            json={
                "funnel": "MOFU",
                "retargeting": "Dynamic",
                "audience": "Custom",
                "creative": "High",
                "spend": 240.0,
            },
        )
        assert resp_wif.status_code == 503
        assert resp_wif.json()["status"] == "MODEL_UNAVAILABLE"
        assert resp_wif.json()["error_code"] == "MODEL_ARTIFACT_MISSING"

        # Confirm no auto-training created files on disk
        assert not missing_bundle.exists()
        assert not missing_meta.exists()

        # Case 2: Tampered artifact hash at API level returns 503 ARTIFACT_HASH_MISMATCH without leaking file hashes in public detail
        tampered_bundle = tmp_path / "tampered_bundle.joblib"
        tampered_meta = tmp_path / "tampered_meta.json"
        tampered_bundle.write_bytes(b"tampered-binary-content")
        meta_obj = json.loads(
            (Path(__file__).resolve().parents[1] / "backend" / "artifacts" / "ml" / "model_metadata_v2.json").read_text(
                encoding="utf-8"
            )
        )
        meta_obj["artifact_sha256"] = "a" * 64
        tampered_meta.write_text(json.dumps(meta_obj), encoding="utf-8")

        monkeypatch.setattr(ml_service, "BUNDLE_PATH", tampered_bundle)
        monkeypatch.setattr(ml_service, "METADATA_PATH", tampered_meta)
        clear_ml_bundle_cache()

        resp_tampered = client.get("/api/v1/ml/models")
        assert resp_tampered.status_code == 503
        body_tampered = resp_tampered.json()
        assert body_tampered["error_code"] == "ARTIFACT_HASH_MISMATCH"
        assert "a" * 64 not in body_tampered["detail"]
    finally:
        clear_ml_bundle_cache()
