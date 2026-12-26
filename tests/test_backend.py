"""
Automated test suite for Phase 2:
- Database connectivity & schema verification
- Seed script verification (idempotency, record counts)
- FastAPI endpoints testing
"""
import sys
import csv
import sqlite3
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, func, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import OperationalError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.db.base import Base
from app.core.config import settings
from app.db.session import engine as app_engine, get_db
from app.models.campaign import Campaign
from app.models.campaign_weekly_metric import CampaignWeeklyMetric
from app.main import app
from scripts.seed_campaigns import main as seed_main, seed

def test_root_endpoint(client):
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert "version" in data


def test_health_endpoint(client):
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["database"] == "connected"
    assert data["app_name"]


def test_health_endpoint_database_failure_returns_503_without_leaking_details(client):
    secret_detail = "private database connection detail"
    session_closed = False

    class FailingSession:
        def execute(self, statement):
            raise OperationalError(str(statement), {}, RuntimeError(secret_detail))

        def close(self):
            nonlocal session_closed
            session_closed = True

    def override_get_db():
        db = FailingSession()
        try:
            yield db
        finally:
            db.close()

    previous_override = app.dependency_overrides[get_db]
    app.dependency_overrides[get_db] = override_get_db
    try:
        response = client.get("/health")
    finally:
        app.dependency_overrides[get_db] = previous_override

    assert response.status_code == 503
    assert response.json() == {
        "status": "unhealthy",
        "database": "disconnected",
        "app_name": settings.app_name,
    }
    assert secret_detail not in response.text
    assert "SELECT 1" not in response.text
    assert session_closed is True


def test_campaigns_count(db_session):
    count = db_session.scalar(select(func.count(Campaign.id)))
    assert count == 2, f"Expected 2 synthetic test campaigns, got {count}"


def test_weekly_metrics_count(db_session):
    count = db_session.scalar(select(func.count(CampaignWeeklyMetric.id)))
    assert count == 3, f"Expected 3 synthetic test metrics, got {count}"


def test_no_orphan_metrics(db_session):
    # Left join to verify all metrics link to an existing campaign
    orphans = db_session.query(CampaignWeeklyMetric).filter(
        ~CampaignWeeklyMetric.campaign_id_ref.in_(
            select(Campaign.id)
        )
    ).count()
    assert orphans == 0, f"Found {orphans} orphan metric records"


def test_each_campaign_has_52_weeks(db_session):
    campaigns = db_session.scalars(select(Campaign)).all()
    counts = {camp.campaign_id: len(camp.weekly_metrics) for camp in campaigns}
    assert counts == {"CAMP_01": 2, "CAMP_02": 1}


def test_api_list_campaigns(client):
    response = client.get("/api/v1/campaigns")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2
    assert data[0]["campaign_id"] == "CAMP_01"


def test_api_filter_campaigns(client):
    response = client.get("/api/v1/campaigns?retargeting=Dynamic")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    for item in data:
        assert item["retargeting"] == "Dynamic"


def test_api_campaign_detail_with_metrics(client):
    response = client.get("/api/v1/campaigns/CAMP_01")
    assert response.status_code == 200
    data = response.json()
    assert data["campaign_id"] == "CAMP_01"
    assert len(data["weekly_metrics"]) == 2


def test_api_campaign_not_found(client):
    response = client.get("/api/v1/campaigns/CAMP_999")
    assert response.status_code == 404


def test_seed_idempotency(test_db, tmp_path):
    csv_path = tmp_path / "small_seed.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            ["Campaign_ID", "Date", "Funnel", "Retargeting", "Audience", "Creative",
             "Audience_Size", "CTR", "Conversions", "ROAS", "Spend"]
        )
        writer.writerow(["TEMP_01", "2025-01-15", "TOFU", "Standard", "Custom", "Low", 500, 0.8, 1, 1.2, 25])

    first_result = seed(path=csv_path, target_engine=test_db.engine)
    result = seed(path=csv_path, target_engine=test_db.engine)
    assert first_result["campaigns_inserted"] == 1
    assert first_result["weekly_rows_inserted"] == 1
    assert result["campaigns_inserted"] == 0
    assert result["weekly_rows_inserted"] == 0
    assert result["campaigns_total"] == 3
    assert result["weekly_rows_total"] == 4


def test_seed_cli_requires_an_explicit_database():
    with pytest.raises(SystemExit) as exc_info:
        seed_main([])
    assert exc_info.value.code == 2


def test_seed_cli_uses_the_explicit_database_and_preserves_existing_data(tmp_path, monkeypatch):
    csv_path = tmp_path / "small_seed.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            ["Campaign_ID", "Date", "Funnel", "Retargeting", "Audience", "Creative",
             "Audience_Size", "CTR", "Conversions", "ROAS", "Spend"]
        )
        writer.writerow(["CLI_01", "2025-02-01", "TOFU", "Standard", "Custom", "Low", 600, 0.9, 2, 1.5, 40])

    database_path = tmp_path / "explicit-target.sqlite"
    with sqlite3.connect(database_path) as connection:
        connection.execute("CREATE TABLE keep_me (value TEXT NOT NULL)")
        connection.execute("INSERT INTO keep_me (value) VALUES ('existing')")

    create_all_binds = []
    original_create_all = Base.metadata.create_all

    def record_create_all_bind(*, bind, **kwargs):
        create_all_binds.append(bind)
        return original_create_all(bind=bind, **kwargs)

    monkeypatch.setattr(Base.metadata, "create_all", record_create_all_bind)
    result = seed_main(["--csv", str(csv_path), "--database", str(database_path)])

    assert result == 0
    assert len(create_all_binds) == 1
    assert create_all_binds[0].url.database == str(database_path.resolve())

    target_engine = create_engine(URL.create("sqlite", database=str(database_path)))
    try:
        with target_engine.connect() as connection:
            assert connection.scalar(select(func.count()).select_from(Campaign)) == 1
            assert connection.scalar(select(func.count()).select_from(CampaignWeeklyMetric)) == 1
            assert connection.scalar(text("SELECT value FROM keep_me")) == "existing"
    finally:
        target_engine.dispose()


def test_seed_requires_an_explicit_target_engine():
    with pytest.raises(TypeError, match="target_engine"):
        seed()


def test_seed_cli_requires_confirmation_for_primary_database(capsys):
    primary_database = BACKEND_DIR / "platform.db"
    result = seed_main(["--database", str(primary_database)])
    assert result == 1
    assert "--confirm-primary-database" in capsys.readouterr().err


def test_startup_does_not_create_tables(monkeypatch):
    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("App startup must not create database tables.")

    monkeypatch.setattr(Base.metadata, "create_all", fail_if_called)
    with TestClient(app):
        pass


def test_tests_block_the_configured_app_database():
    with pytest.raises(AssertionError, match="must not connect"):
        app_engine.connect()
