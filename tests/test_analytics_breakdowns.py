from datetime import date

import pytest

from app.models.campaign import Campaign
from app.models.campaign_weekly_metric import CampaignWeeklyMetric


@pytest.mark.parametrize(
    ("path", "dimension", "expected_values"),
    [
        ("funnel", "funnel", {"TOFU", "MOFU"}),
        ("audience", "audience", {"Custom", "Lookalike_1%"}),
        ("retargeting", "retargeting", {"Standard", "Dynamic"}),
        ("creative", "creative", {"Low", "High"}),
    ],
)
def test_breakdown_endpoints_group_by_requested_dimension(client, path, dimension, expected_values):
    response = client.get(f"/api/v1/analytics/{path}")
    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert {row[dimension] for row in payload["data"]} == expected_values
    assert payload["metadata"]["filters"] == {"group_by": dimension}


def test_grouped_kpis_use_weighted_ratios_and_weekly_means(client):
    response = client.get("/api/v1/analytics/funnel")
    tofu = next(row for row in response.json()["data"] if row["funnel"] == "TOFU")
    assert tofu == {
        "funnel": "TOFU",
        "record_count": 2,
        "campaign_count": 1,
        "spend": 300.0,
        "conversions": 5,
        "derived_revenue": 500.0,
        "blended_roas": 1.67,
        "blended_cpa": 60.0,
        "arithmetic_mean_weekly_ctr": 1.5,
        "mean_weekly_audience_size": 1100.0,
    }


def test_date_range_is_inclusive_and_returned_in_metadata(client):
    response = client.get(
        "/api/v1/analytics/timeline?start_date=2025-01-01&end_date=2025-01-01"
    )
    assert response.status_code == 200
    payload = response.json()
    assert [row["date"] for row in payload["data"]] == ["2025-01-01"]
    assert payload["data"][0]["record_count"] == 2
    assert payload["metadata"]["start_date"] == "2025-01-01"
    assert payload["metadata"]["end_date"] == "2025-01-01"


def test_date_range_filters_grouped_endpoint_on_both_inclusive_boundaries(client):
    response = client.get(
        "/api/v1/analytics/funnel?start_date=2025-01-01&end_date=2025-01-08"
    )
    tofu = next(row for row in response.json()["data"] if row["funnel"] == "TOFU")
    assert tofu["record_count"] == 2
    assert tofu["spend"] == 300.0


def test_invalid_date_range_returns_422(client):
    response = client.get(
        "/api/v1/analytics/audience?start_date=2025-01-09&end_date=2025-01-01"
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "start_date must be on or before end_date"


def test_invalid_iso_date_returns_422(client):
    response = client.get("/api/v1/analytics/creative?start_date=01-01-2025")
    assert response.status_code == 422


def test_empty_date_filtered_result_returns_empty_data(client):
    response = client.get("/api/v1/analytics/timeline?start_date=2026-01-01")
    assert response.status_code == 200
    assert response.json()["data"] == []


def test_zero_denominator_ratios_return_null(db_session, client):
    from sqlalchemy import select
    from app.models.campaign import DatasetImport

    ds = db_session.scalar(select(DatasetImport).limit(1))
    campaign = Campaign(
        dataset_import_id=ds.id,
        campaign_id="ZERO_BASE",
        funnel="BOFU",
        retargeting="Standard",
        audience="Custom",
        creative="Low",
    )
    db_session.add(campaign)
    db_session.flush()
    db_session.add(
        CampaignWeeklyMetric(
            campaign_id_ref=campaign.id,
            record_date=date(2025, 1, 15),
            audience_size=700,
            ctr=0.0,
            conversions=0,
            roas=0.0,
            spend=0.0,
            derived_revenue=0.0,
        )
    )
    db_session.commit()

    response = client.get("/api/v1/analytics/funnel?start_date=2025-01-15&end_date=2025-01-15")
    row = response.json()["data"][0]
    assert row["funnel"] == "BOFU"
    assert row["spend"] == 0.0
    assert row["conversions"] == 0
    assert row["blended_roas"] is None
    assert row["blended_cpa"] is None


def test_zero_conversions_returns_null_cpa_but_roas_is_defined(db_session, client):
    response = client.get("/api/v1/analytics/retargeting")
    dynamic = next(row for row in response.json()["data"] if row["retargeting"] == "Dynamic")
    assert dynamic["spend"] == 50.0
    assert dynamic["conversions"] == 0
    assert dynamic["blended_roas"] == 0.0
    assert dynamic["blended_cpa"] is None


def test_audience_size_is_average_not_sum(client):
    response = client.get("/api/v1/analytics/funnel")
    tofu = next(row for row in response.json()["data"] if row["funnel"] == "TOFU")
    assert tofu["mean_weekly_audience_size"] == 1100.0


def test_ctr_is_arithmetic_mean_of_weekly_rates(client):
    response = client.get("/api/v1/analytics/funnel")
    tofu = next(row for row in response.json()["data"] if row["funnel"] == "TOFU")
    assert tofu["arithmetic_mean_weekly_ctr"] == 1.5
    assert "pooled" in " ".join(response.json()["metadata"]["notes"]).lower()


def test_timeline_is_ordered_and_aggregates_only_observed_weeks(client):
    response = client.get("/api/v1/analytics/timeline")
    payload = response.json()
    rows = payload["data"]
    assert [row["date"] for row in rows] == ["2025-01-01", "2025-01-08"]
    assert rows[0]["record_count"] == 2
    assert rows[0]["campaign_count"] == 2
    assert rows[0]["spend"] == 150.0
    assert rows[0]["conversions"] == 2
    assert rows[0]["derived_revenue"] == 200.0
    assert rows[0]["blended_roas"] == 1.33
    assert rows[0]["blended_cpa"] == 75.0


def test_summary_and_campaign_endpoints_remain_compatible(client):
    summary = client.get("/api/v1/analytics/summary")
    campaigns = client.get("/api/v1/campaigns")
    assert summary.status_code == 200
    assert set(summary.json()) == {"success", "data", "metadata"}
    assert summary.json()["data"]["total_campaigns"] == 2
    assert summary.json()["data"]["total_records"] == 3
    assert campaigns.status_code == 200
    assert [item["campaign_id"] for item in campaigns.json()] == ["CAMP_01", "CAMP_02"]
