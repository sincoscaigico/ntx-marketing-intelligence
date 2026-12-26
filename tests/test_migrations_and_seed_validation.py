"""Tests for Phase B: Alembic migrations, backup/restore, and seed domain validation."""

import csv
from pathlib import Path
import pytest
from sqlalchemy import create_engine, inspect, text

from scripts.db_migration_manager import (
    PRIMARY_DATABASE,
    create_backup,
    downgrade_database,
    restore_backup,
    upgrade_database,
)
from scripts.seed_campaigns import SOURCE, read_and_validate, seed


def test_alembic_upgrade_and_downgrade_on_disposable_db(tmp_path):
    db_file = tmp_path / "migration_test.sqlite"

    # 1. Verify upgrade to 0002_auth_and_crm produces the 14 legacy tables
    upgrade_database(db_file, "0002_auth_and_crm")
    engine_0002 = create_engine(f"sqlite:///{db_file.as_posix()}")
    try:
        tables_0002 = set(inspect(engine_0002).get_table_names())
        expected_0002_tables = {
            "alembic_version",
            "campaigns",
            "campaign_weekly_metrics",
            "roles",
            "users",
            "customers",
            "employees",
            "services",
            "consultation_requests",
            "consultation_request_services",
            "lead_assignments",
            "consultation_histories",
            "customer_interactions",
            "appointments",
            "audit_logs",
        }
        assert expected_0002_tables == tables_0002
    finally:
        engine_0002.dispose()

    # 2. Verify upgrade to head (0005_m6_1c_database_hardening) produces 32 application tables + alembic_version
    upgrade_database(db_file, "head")

    engine = create_engine(f"sqlite:///{db_file.as_posix()}")
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        expected_head_tables = {
            "alembic_version",
            "roles",
            "permissions",
            "role_permissions",
            "users",
            "revoked_tokens",
            "refresh_sessions",
            "employees",
            "lead_sources",
            "services",
            "crm_accounts",
            "contacts",
            "contact_inquiries",
            "public_rate_limit_events",
            "public_intake_idempotency",
            "leads",
            "consultation_requests",
            "consultation_request_services",
            "customer_needs",
            "pipeline_stages",
            "account_assignments",
            "lead_assignments",
            "status_histories",
            "customer_need_histories",
            "interactions",
            "follow_ups",
            "appointments",
            "audit_logs",
            "dataset_imports",
            "campaigns",
            "campaign_weekly_metrics",
            "model_runs",
            "model_evaluations",
        }
        assert expected_head_tables == tables

        camp_cols = {c["name"] for c in inspector.get_columns("campaigns")}
        assert {
            "id",
            "dataset_import_id",
            "campaign_id",
            "funnel",
            "retargeting",
            "audience",
            "creative",
            "created_at",
        }.issubset(camp_cols)

        metric_cols = {c["name"] for c in inspector.get_columns("campaign_weekly_metrics")}
        assert {
            "id",
            "campaign_id_ref",
            "record_date",
            "audience_size",
            "ctr",
            "conversions",
            "roas",
            "spend",
            "derived_revenue",
            "created_at",
        }.issubset(metric_cols)
    finally:
        engine.dispose()

    downgrade_database(db_file, "base")
    engine_after = create_engine(f"sqlite:///{db_file.as_posix()}")
    try:
        tables_after = set(inspect(engine_after).get_table_names())
        assert "campaigns" not in tables_after
        assert "campaign_weekly_metrics" not in tables_after
    finally:
        engine_after.dispose()


def test_migration_manager_refuses_primary_database():
    with pytest.raises(ValueError, match="Refusing to operate on primary database"):
        upgrade_database(PRIMARY_DATABASE, "head")


def test_backup_and_restore_roundtrip(tmp_path):
    db_file = tmp_path / "sample_backup_test.sqlite"
    upgrade_database(db_file, "head")

    engine = create_engine(f"sqlite:///{db_file.as_posix()}")
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO dataset_imports ("
                    "id, dataset_version, dataset_name, source_file_path, source_sha256, "
                    "campaign_count, weekly_row_count, period_start, period_end, is_active"
                    ") VALUES ("
                    "1, 'v1.0.0-bak', 'Backup Dataset', 'data/raw/Coffeeshop_Personalization_Campaign_Data.csv', "
                    "'9b0bc4b5f074255c51fb71943662c0eca9d42580d3b42c66faaa9effd3b0031f', 1, 1, '2024-08-04', '2025-07-27', 1"
                    ")"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO campaigns (dataset_import_id, campaign_id, funnel, retargeting, audience, creative) "
                    "VALUES (1, 'CAMP_BAK', 'TOFU', 'Standard', 'Custom', 'High')"
                )
            )
    finally:
        engine.dispose()

    backup_info = create_backup(db_file, tmp_path / "backups")
    assert Path(backup_info["backup_path"]).is_file()

    # Mutate original file
    engine2 = create_engine(f"sqlite:///{db_file.as_posix()}")
    try:
        with engine2.begin() as conn:
            conn.execute(text("DELETE FROM campaigns"))
    finally:
        engine2.dispose()

    # Restore from backup
    restore_info = restore_backup(Path(backup_info["backup_path"]), db_file)
    assert restore_info["sha256"] == backup_info["sha256"]

    engine3 = create_engine(f"sqlite:///{db_file.as_posix()}")
    try:
        with engine3.connect() as conn:
            count = conn.scalar(text("SELECT COUNT(*) FROM campaigns WHERE campaign_id = 'CAMP_BAK'"))
            assert count == 1
    finally:
        engine3.dispose()


@pytest.mark.parametrize(
    ("ctr", "roas", "spend"),
    [
        (-0.5, 1.5, 100.0),
        (105.0, 1.5, 100.0),
        (1.2, -0.1, 100.0),
        (1.2, 1.5, -10.0),
    ],
)
def test_seed_rejects_negative_or_out_of_domain_numeric_values(tmp_path, ctr, roas, spend):
    csv_path = tmp_path / "invalid_numeric.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "Campaign_ID",
                "Date",
                "Funnel",
                "Retargeting",
                "Audience",
                "Creative",
                "Audience_Size",
                "CTR",
                "Conversions",
                "ROAS",
                "Spend",
            ]
        )
        writer.writerow(["CAMP_01", "2025-01-05", "TOFU", "Standard", "Custom", "Low", 1000, ctr, 2, roas, spend])

    with pytest.raises(ValueError, match="chỉ số âm, vượt miền hợp lệ"):
        read_and_validate(csv_path)


def test_canonical_csv_passes_strict_benchmark_validation():
    campaigns, metrics = read_and_validate(SOURCE, enforce_benchmark_cardinality=True)
    assert len(campaigns) == 36
    assert len(metrics) == 1872


def test_small_csv_fails_strict_benchmark_validation(tmp_path):
    csv_path = tmp_path / "small.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "Campaign_ID",
                "Date",
                "Funnel",
                "Retargeting",
                "Audience",
                "Creative",
                "Audience_Size",
                "CTR",
                "Conversions",
                "ROAS",
                "Spend",
            ]
        )
        writer.writerow(["CAMP_01", "2025-01-05", "TOFU", "Standard", "Custom", "Low", 1000, 1.2, 2, 1.5, 100.0])

    with pytest.raises(ValueError, match="Benchmark yêu cầu đúng 36"):
        read_and_validate(csv_path, enforce_benchmark_cardinality=True)
