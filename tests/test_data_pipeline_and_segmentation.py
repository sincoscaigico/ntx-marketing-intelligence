"""Tests for Phase C: Data Pipeline, EDA, Campaign Performance, and Campaign Segmentation."""

from pathlib import Path
import pytest

from app.services.data_pipeline_service import (
    RAW_CSV_PATH,
    _file_sha256,
    generate_eda_report,
    run_data_pipeline,
    segment_campaign_configurations,
)
from scripts.seed_campaigns import seed


def test_data_pipeline_runs_and_preserves_raw_csv(tmp_path):
    raw_hash_before = _file_sha256(RAW_CSV_PATH)
    res = run_data_pipeline(source_csv=RAW_CSV_PATH, output_dir=tmp_path, persist_outputs=True)
    raw_hash_after = _file_sha256(RAW_CSV_PATH)

    assert raw_hash_before == raw_hash_after
    manifest = res["manifest"]
    assert manifest["row_count"] == 1872
    assert manifest["campaign_configurations_count"] == 36
    assert manifest["weeks_per_configuration"] == 52
    assert manifest["period_start"] == "2024-08-04"
    assert manifest["period_end"] == "2025-07-27"
    assert manifest["spend_min"] == 81.64
    assert manifest["spend_max"] == 446.18
    assert (tmp_path / "campaign_features_v1.csv").is_file()
    assert (tmp_path / "pipeline_manifest.json").is_file()

    df = res["dataframe"]
    # Verify Week 1 has NaN lags (no backward fill from future!)
    week1 = df[df["Week_Index"] == 1]
    assert len(week1) == 36
    assert week1["Conversions_Lag1"].isna().all()
    assert week1["ROAS_Lag1"].isna().all()


def test_eda_report_from_csv_and_api(client):
    eda_csv = generate_eda_report(db=None)
    assert eda_csv["record_count"] == 1872
    assert eda_csv["campaign_count"] == 36
    assert abs(eda_csv["correlations"]["spend_vs_roas_overall"]["pearson_r"]) < 0.05
    assert len(eda_csv["observed_lifts"]) >= 3

    resp = client.get("/api/v1/analytics/eda")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["success"] is True
    assert payload["data"]["record_count"] == 3


def test_campaign_performance_endpoint(client):
    resp = client.get("/api/v1/analytics/campaign-performance")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["success"] is True
    assert len(payload["data"]) == 2
    camp1 = next(item for item in payload["data"] if item["campaign_id"] == "CAMP_01")
    assert camp1["record_count"] == 2
    assert camp1["spend"] == 300.0
    assert camp1["conversions"] == 5
    assert camp1["derived_revenue"] == 500.0
    assert camp1["blended_roas"] == 1.67
    assert camp1["blended_cpa"] == 60.0
    assert camp1["min_weekly_spend"] == 100.0
    assert camp1["max_weekly_spend"] == 200.0


def test_campaign_segmentation_with_seeded_benchmark(empty_db_session):
    seed(path=RAW_CSV_PATH, target_engine=empty_db_session.get_bind(), enforce_benchmark_cardinality=True)
    seg = segment_campaign_configurations(empty_db_session)
    assert seg["status"] == "READY"
    assert seg["clustering_unit"] == "campaign_configuration"
    assert seg["campaign_count"] == 36
    assert seg["selected_k"] in {2, 3, 4, 5}
    assert seg["silhouette_score"] > 0.15
    assert len(seg["clusters"]) == seg["selected_k"]
    assert len(seg["campaigns"]) == 36
    assert sum(c["campaign_count"] for c in seg["clusters"]) == 36
