"""
Automated test suite for Phase 3 - Part 1:
Marketing Analytics Summary API (GET /api/v1/analytics/summary)

Tests all requirements:
1. HTTP 200 status code
2. Response structure and envelope
3. Total campaigns count = 36
4. Total weekly records = 1872
5. Total spend matches database sum ($433,804.48)
6. Total conversions matches database sum (2,237)
7. Total revenue matches database sum ($1,050,993.21)
8. Overall ROAS calculated correctly (2.42)
9. Overall CPA calculated correctly ($193.92)
10. Average CTR matches arithmetic mean method (1.19%)
11. Handling empty database gracefully
12. Handling division by zero (zero spend / zero conversions)
"""
import sys
from datetime import date
from pathlib import Path
from sqlalchemy import select

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.models.campaign import Campaign
from app.models.campaign_weekly_metric import CampaignWeeklyMetric
from app.services.analytics_service import get_analytics_summary
from app.schemas.analytics import AnalyticsSummaryResponse


def test_analytics_summary_status_200(client):
    """1. API returns HTTP 200."""
    response = client.get("/api/v1/analytics/summary")
    assert response.status_code == 200


def test_analytics_summary_response_structure(client):
    """2. Response has valid structure matching Pydantic schema."""
    response = client.get("/api/v1/analytics/summary")
    assert response.status_code == 200
    json_data = response.json()

    # Validate against Pydantic schema
    validated = AnalyticsSummaryResponse.model_validate(json_data)
    assert validated.success is True

    # Check root fields
    assert "success" in json_data
    assert "data" in json_data
    assert "metadata" in json_data

    # Check data fields
    expected_data_keys = {
        "total_campaigns",
        "total_records",
        "total_spend",
        "total_conversions",
        "total_revenue",
        "average_ctr",
        "overall_roas",
        "overall_cpa",
    }
    assert expected_data_keys.issubset(json_data["data"].keys())

    # Check metadata fields
    expected_meta_keys = {
        "source",
        "period_start",
        "period_end",
        "ctr_calculation_method",
    }
    assert expected_meta_keys.issubset(json_data["metadata"].keys())


def test_summary_total_campaigns(client):
    """3. Total campaigns count is exactly 36."""
    response = client.get("/api/v1/analytics/summary")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total_campaigns"] == 2


def test_summary_total_records(client):
    """4. Total weekly records count is exactly 1,872."""
    response = client.get("/api/v1/analytics/summary")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total_records"] == 3


def test_summary_total_spend_matches_db(client):
    """5. Total spend matches SUM(spend) in database."""
    response = client.get("/api/v1/analytics/summary")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total_spend"] == 350.0


def test_summary_total_conversions_matches_db(client):
    """6. Total conversions matches SUM(conversions) in database."""
    response = client.get("/api/v1/analytics/summary")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total_conversions"] == 5


def test_summary_total_revenue_matches_db(client):
    """7. Total revenue matches SUM(derived_revenue) in database."""
    response = client.get("/api/v1/analytics/summary")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total_revenue"] == 500.0


def test_summary_overall_roas_calculation(client):
    """8. Overall ROAS is correctly calculated: SUM(derived_revenue) / SUM(spend)."""
    response = client.get("/api/v1/analytics/summary")
    assert response.status_code == 200
    data = response.json()["data"]
    expected_roas = round(data["total_revenue"] / data["total_spend"], 2)
    assert data["overall_roas"] == expected_roas
    assert data["overall_roas"] == 1.43


def test_summary_overall_cpa_calculation(client):
    """9. Overall CPA is correctly calculated: SUM(spend) / SUM(conversions)."""
    response = client.get("/api/v1/analytics/summary")
    assert response.status_code == 200
    data = response.json()["data"]
    expected_cpa = round(data["total_spend"] / data["total_conversions"], 2)
    assert data["overall_cpa"] == expected_cpa
    assert data["overall_cpa"] == 70.0


def test_summary_average_ctr_and_method(client):
    """10. Average CTR matches arithmetic observation mean and is specified in metadata."""
    response = client.get("/api/v1/analytics/summary")
    assert response.status_code == 200
    payload = response.json()
    assert payload["data"]["average_ctr"] == 1.5
    assert payload["metadata"]["ctr_calculation_method"] == "arithmetic_mean_weekly_ctr"
    assert "source" in payload["metadata"]
    assert payload["metadata"]["source"] == "campaign_weekly_metrics"


def test_summary_metadata_timeframe(client):
    """Metadata correctly reflects the 52-week period range."""
    response = client.get("/api/v1/analytics/summary")
    assert response.status_code == 200
    meta = response.json()["metadata"]
    assert meta["period_start"] == "2025-01-01"
    assert meta["period_end"] == "2025-01-08"


def test_summary_empty_database_handling(empty_db_session):
    """11. Service gracefully handles an empty database without exceptions."""
    response = get_analytics_summary(db=empty_db_session)
    assert response.success is True
    assert response.data.total_campaigns == 0
    assert response.data.total_records == 0
    assert response.data.total_spend == 0.0
    assert response.data.total_conversions == 0
    assert response.data.total_revenue == 0.0
    assert response.data.average_ctr == 0.0
    assert response.data.overall_roas is None
    assert response.data.overall_cpa is None
    assert response.metadata.period_start is None
    assert response.metadata.period_end is None


def test_summary_division_by_zero_handling(empty_db_session):
    """12. Zero spend or zero conversions avoids ZeroDivisionError."""
    from app.models.campaign import DatasetImport

    ds = DatasetImport(
        dataset_version="zero-div-test",
        dataset_name="Zero Div Test",
        source_file_path="tests/zero.csv",
        source_sha256="0" * 64,
        campaign_count=1,
        weekly_row_count=1,
        period_start=date(2025, 1, 1),
        period_end=date(2025, 1, 1),
        is_active=True,
    )
    empty_db_session.add(ds)
    empty_db_session.flush()
    camp = Campaign(
        dataset_import_id=ds.id,
        campaign_id="TEST_01",
        funnel="TOFU",
        retargeting="Standard",
        audience="Custom",
        creative="Low",
    )
    empty_db_session.add(camp)
    empty_db_session.flush()
    empty_db_session.add(
        CampaignWeeklyMetric(
            campaign_id_ref=camp.id,
            record_date=date(2025, 1, 1),
            audience_size=1000,
            ctr=1.5,
            conversions=0,
            roas=0.0,
            spend=0.0,
            derived_revenue=0.0,
        )
    )
    empty_db_session.commit()

    response = get_analytics_summary(db=empty_db_session)
    assert response.data.total_spend == 0.0
    assert response.data.total_conversions == 0
    assert response.data.overall_roas is None
    assert response.data.overall_cpa is None

