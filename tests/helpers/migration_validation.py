"""Shared non-test migration validation helpers (M6.3A).

Extracts shared schema constants, Alembic configuration builders, M2 state
assertions, and guarded upgrade/migration validation routines out of `test_*.py`
modules so importing helpers never causes pytest to collect extra tests.

None of the functions in this module are named `test_*`.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

from alembic import command
from alembic.config import Config
from sqlalchemy import func, inspect, select, text
from sqlalchemy.orm import Session, sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.db_safety import (  # noqa: E402
    DatabaseEnvironmentClass,
    DestructiveDatabaseGuardError,
    DestructiveTestAuthorization,
)
from app.db.session import build_engine  # noqa: E402
from app.models import (  # noqa: E402
    AccountAssignment,
    AuditLog,
    Campaign,
    CampaignWeeklyMetric,
    ConsultationRequest,
    ConsultationRequestService,
    Contact,
    CrmAccount,
    CustomerNeed,
    CustomerNeedHistory,
    DatasetImport,
    Employee,
    Interaction,
    Lead,
    LeadAssignment,
    LeadSource,
    ModelEvaluation,
    ModelRun,
    Permission,
    PipelineStage,
    Role,
    RolePermission,
    ServiceCatalog,
    StatusHistory,
    User,
)
from scripts.migrate_sqlite_to_postgres import execute_m2_migration  # noqa: E402

EXPECTED_0002_TABLES: frozenset[str] = frozenset(
    {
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
)

EXPECTED_28_APPLICATION_TABLES: tuple[str, ...] = (
    # B1. IAM (6)
    "roles",
    "permissions",
    "role_permissions",
    "users",
    "revoked_tokens",
    "employees",
    # B2. CRM (8)
    "lead_sources",
    "services",
    "crm_accounts",
    "contacts",
    "leads",
    "consultation_requests",
    "consultation_request_services",
    "customer_needs",
    # B3. Sales Ops (8)
    "pipeline_stages",
    "account_assignments",
    "lead_assignments",
    "status_histories",
    "customer_need_histories",
    "interactions",
    "follow_ups",
    "appointments",
    # B4. Audit (1)
    "audit_logs",
    # B5. Marketing Intelligence & ML (5)
    "dataset_imports",
    "campaigns",
    "campaign_weekly_metrics",
    "model_runs",
    "model_evaluations",
)

EXPECTED_M6_1B_ADDITIVE_TABLES: tuple[str, ...] = (
    "refresh_sessions",
    "contact_inquiries",
)

EXPECTED_M6_1C_ADDITIVE_TABLES: tuple[str, ...] = (
    "public_rate_limit_events",
    "public_intake_idempotency",
)

EXPECTED_HEAD_APPLICATION_TABLES: tuple[str, ...] = (
    *EXPECTED_28_APPLICATION_TABLES,
    *EXPECTED_M6_1B_ADDITIVE_TABLES,
    *EXPECTED_M6_1C_ADDITIVE_TABLES,
)

PROTECTED_FILE_SHA256_BASELINE: dict[Path, str] = {
    PROJECT_ROOT / "backend" / "platform.db": "C3352328D4734DA47FD87033DEAEA6FE000AF3B3710FE079B1826BB48EE094A6",
    PROJECT_ROOT / "backend" / "demo_platform.db": "74AEF441CEF430FBC853F249063FBF96E11B48CDF6F85EE41EE577904AE81CCB",
    PROJECT_ROOT / "data" / "raw" / "Coffeeshop_Personalization_Campaign_Data.csv": "9B0BC4B5F074255C51FB71943662C0ECA9D42580D3B42C66FAAA9EFFD3B0031F",
    PROJECT_ROOT / "data" / "processed" / "campaign_features_v1.csv": "1D7AF800F0B59B5F12DF3EECDC945FC5F942405C7849D92F7793EC272F967DD3",
    PROJECT_ROOT / "data" / "processed" / "pipeline_manifest.json": "7506947BCB88F629C18A65C03146D9640107EA5771648033E8C17903512FB274",
    PROJECT_ROOT / "backend" / "artifacts" / "ml" / "campaign_ml_bundle_v1.joblib": "29A32DC26D8087BE8EED810E9D7B1A0DF8EBEDB39988E162A22C420A54970481",
    PROJECT_ROOT / "backend" / "artifacts" / "ml" / "model_metadata_v1.json": "D3576EAF67F807008ADCDF9EC17B8CF7065533340081BB40B76310E4C5452C22",
    PROJECT_ROOT / "backend" / "artifacts" / "ml" / "campaign_ml_bundle_v2.joblib": "86CA83D19D4F6BA5C6EB64065C2911A84D80000A56AA514FD27EE5CD07F349BE",
    PROJECT_ROOT / "backend" / "artifacts" / "ml" / "model_metadata_v2.json": "44ED109D4FBB42DFC7B1DC89FF5AE33A5789FA4AF7F5CEAB8FE54D1E0BF6E221",
    PROJECT_ROOT / "backend" / "alembic" / "versions" / "0001_initial_campaign_schema.py": "F542FEF5E3161EA4F3C5C877D062C4E3B880603AD78DB12B3DAE133CCC5BBB56",
    PROJECT_ROOT / "backend" / "alembic" / "versions" / "0002_auth_and_crm_schema.py": "BDCCE97DD34DE15A915C79790DCDFEB28B7D31FAF5015DD6C70F781A7EC1E1CA",
}


def compute_sha256(path: Path) -> str:
    """Return uppercase SHA-256 hex digest of a file."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def build_alembic_cfg(database_url: str) -> Config:
    """Construct an Alembic Config bound to `database_url` without altering root logging."""
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    cfg.attributes["skip_logging_config"] = True
    return cfg


def assert_migration_preconditions(authorization: DestructiveTestAuthorization) -> None:
    """Verify an explicit `DestructiveTestAuthorization` proof before destructive DDL."""
    if not isinstance(authorization, DestructiveTestAuthorization):
        raise DestructiveDatabaseGuardError(
            "Destructive migration helper requires a verified DestructiveTestAuthorization object."
        )
    if authorization.environment_class != DatabaseEnvironmentClass.DISPOSABLE_MIGRATION_TEST:
        raise DestructiveDatabaseGuardError(
            f"Refusing destructive migration helper against environment class "
            f"'{authorization.environment_class.value}'."
        )


def assert_full_m2_migration_state(session: Session, report: dict) -> None:
    """Assert every M2 acceptance criterion against a migrated database session."""
    # 1. Canonical Catalogs
    assert session.scalar(select(func.count(Role.id))) == 4
    assert session.scalar(select(func.count(Permission.id))) == 27
    assert session.scalar(select(func.count(RolePermission.id))) == 41
    assert session.scalar(select(func.count(LeadSource.id))) == 12
    assert session.scalar(select(func.count(ServiceCatalog.id))) == 9
    assert session.scalar(select(func.count(PipelineStage.id))) == 8

    # 2. Campaign Lineage & ML Registry (36 x 52 = 1,872; no duplicate imports)
    assert session.scalar(select(func.count(DatasetImport.id))) == 1
    assert session.scalar(select(func.count(Campaign.id))) == 36
    assert session.scalar(select(func.count(CampaignWeeklyMetric.id))) == 1872
    assert session.scalar(select(func.count(ModelRun.id))) == 2

    active_run = session.scalar(select(ModelRun).where(ModelRun.is_active_runtime.is_(True)))
    assert active_run is not None
    assert active_run.model_version == "2.0.0"
    assert active_run.dataset_import_id == 1
    assert (session.scalar(select(func.count(ModelEvaluation.id))) or 0) >= 20

    # 3. IAM Users & Employees
    assert session.scalar(select(func.count(User.id))) == 6
    assert session.scalar(select(func.count(User.id)).where(User.role_code == "CUSTOMER")) == 0
    assert session.scalar(select(func.count(User.id)).where(User.role_code == "MARKETING_MANAGER")) == 0
    assert session.scalar(select(func.count(Employee.id))) == 2

    # 4. CRM & Sales Ops Entities (Independent Account Owner vs. Lead Owner)
    assert session.scalar(select(func.count(CrmAccount.id))) == 1
    assert session.scalar(select(func.count(Contact.id))) == 1
    assert session.scalar(select(func.count(AccountAssignment.id))) == 1
    assert session.scalar(select(func.count(Lead.id))) == 2
    assert session.scalar(select(func.count(ConsultationRequest.id))) == 2
    assert session.scalar(select(func.count(ConsultationRequestService.id))) == 3
    assert session.scalar(select(func.count(CustomerNeed.id))) == 2
    assert session.scalar(select(func.count(CustomerNeedHistory.id))) == 2
    assert session.scalar(select(func.count(LeadAssignment.id))) == 3
    assert session.scalar(select(func.count(StatusHistory.id))) == 5
    assert session.scalar(select(func.count(Interaction.id))) == 5

    acc = session.scalar(select(CrmAccount).where(CrmAccount.id == 1))
    lead1 = session.scalar(select(Lead).where(Lead.id == 1))
    lead2 = session.scalar(select(Lead).where(Lead.id == 2))
    assert acc.account_owner_employee_id == 1
    assert lead1.lead_owner_employee_id == 2
    assert lead1.current_stage_code == "CONSULTATION"
    assert lead2.lead_owner_employee_id == 1
    assert lead2.current_stage_code == "NEW_LEAD"

    # 5. Audit Logs (19 rows preserved; 0 raw customer email PII)
    audits = session.scalars(select(AuditLog).order_by(AuditLog.id)).all()
    assert len(audits) == 19
    for a in audits:
        serialized = json.dumps(a.new_value or {}, ensure_ascii=False)
        assert "customer@acmeretail.vn" not in serialized
        if a.id in (1, 8, 10):
            assert a.actor_user_id is None
            assert a.actor_role == "CUSTOMER"
            assert "email" in (a.new_value or {}).get("changed_pii_or_freetext_fields", [])

    # 6. Reconciliation & Exception Report completeness
    assert report["zero_silent_record_loss_verified"] is True
    assert len(report["data_exceptions"]) >= 9


def perform_upgrade_validation(
    sandbox_url: str,
    *,
    authorization: DestructiveTestAuthorization,
) -> None:
    """Execute guarded 0002 -> head PostgreSQL upgrade validation on an authorized sandbox."""
    assert_migration_preconditions(authorization)
    eng = build_engine(sandbox_url, require_postgresql=True)
    cfg = build_alembic_cfg(sandbox_url)

    try:
        with eng.begin() as conn:
            conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
            conn.execute(text("CREATE SCHEMA public"))

        command.upgrade(cfg, "0002_auth_and_crm")

        insp_0002 = inspect(eng)
        tables_0002 = set(insp_0002.get_table_names(schema="public"))
        assert tables_0002 == EXPECTED_0002_TABLES, f"0002 schema mismatch: {tables_0002 ^ EXPECTED_0002_TABLES}"

        with eng.connect() as conn:
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0002_auth_and_crm"
            appt_vis_default = conn.scalar(
                text(
                    "SELECT column_default FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = 'appointments' "
                    "AND column_name = 'is_customer_visible'"
                )
            )
            assert str(appt_vis_default).strip().lower() == "true"

        with eng.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO campaigns (campaign_id, funnel, retargeting, audience, creative) "
                    "VALUES ('CAMP_01', 'TOFU', 'Standard', 'Custom', 'Low')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO roles (id, code, display_name) "
                    "VALUES (1, 'ADMIN', 'Admin'), (2, 'CUSTOMER', 'Customer')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, full_name, role_id, role_code, is_active) "
                    "VALUES (1, 'admin@mip.vn', 'hash', 'Admin', 1, 'ADMIN', TRUE), "
                    "(2, 'customer@acmeretail.vn', 'hash', 'Customer', 2, 'CUSTOMER', TRUE)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO customers (id, user_id, full_name, email, company_name) "
                    "VALUES (1, 2, 'Nguyen Minh Quan', 'customer@acmeretail.vn', 'Acme Retail')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO services (id, code, name, category, description, has_empirical_ml_dataset, is_active) "
                    "VALUES (1, 'PAID_ADS', 'Paid Ads', 'Digital', 'Desc', TRUE, TRUE)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO consultation_requests (id, request_code, customer_id, contact_name, contact_email, message, status) "
                    "VALUES (1, 'REQ-1001', 1, 'Nguyen Minh Quan', 'customer@acmeretail.vn', 'Consult Paid Ads', 'IN_PROGRESS')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO consultation_request_services (id, request_id, service_id, service_code, service_name) "
                    "VALUES (1, 1, 1, 'PAID_ADS', 'Paid Ads')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO audit_logs (id, actor_user_id, actor_role, action, entity_type, entity_id, details_json) "
                    "VALUES (1, 1, 'ADMIN', 'USER_LOGIN', 'User', '1', '{}')"
                )
            )

        command.upgrade(cfg, "head")

        insp_head = inspect(eng)
        tables_head = set(insp_head.get_table_names(schema="public"))
        assert tables_head == (set(EXPECTED_HEAD_APPLICATION_TABLES) | {"alembic_version"})

        with eng.connect() as conn:
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0005_m6_1c_database_hardening"
            assert conn.scalar(text("SELECT COUNT(*) FROM crm_accounts")) == 1
            assert conn.scalar(text("SELECT COUNT(*) FROM contacts")) == 1
            assert conn.scalar(text("SELECT COUNT(*) FROM leads")) == 1
            assert conn.scalar(text("SELECT COUNT(*) FROM consultation_requests")) == 1
            assert conn.scalar(text("SELECT COUNT(*) FROM consultation_request_services")) == 1
            assert conn.scalar(text("SELECT COUNT(*) FROM dataset_imports")) == 1
            assert conn.scalar(text("SELECT COUNT(*) FROM campaigns WHERE dataset_import_id = 1")) == 1
            assert conn.scalar(text("SELECT COUNT(*) FROM audit_logs")) == 1
            assert conn.scalar(text("SELECT COUNT(*) FROM roles WHERE code = 'CUSTOMER'")) == 0
    finally:
        eng.dispose()


def perform_migration_validation(
    sandbox_url: str,
    *,
    authorization: DestructiveTestAuthorization,
    report_output_path: Path | None = None,
) -> tuple[dict, dict]:
    """Execute guarded M2 migration + idempotency validation on an authorized sandbox."""
    assert_migration_preconditions(authorization)
    eng = build_engine(sandbox_url, require_postgresql=True)
    alembic_cfg = build_alembic_cfg(sandbox_url)

    try:
        with eng.begin() as conn:
            srv_ver = str(conn.scalar(text("SHOW server_version")) or "")
            assert srv_ver.startswith("16.16"), f"Expected PostgreSQL 16.16, got {srv_ver}"
            conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
            conn.execute(text("CREATE SCHEMA public"))

        command.upgrade(alembic_cfg, "head")

        report1 = execute_m2_migration(eng, report_output_path=report_output_path)

        session_factory = sessionmaker(bind=eng, autoflush=False, autocommit=False)
        with session_factory() as session:
            assert_full_m2_migration_state(session, report1)

        report2 = execute_m2_migration(eng, report_output_path=report_output_path)
        assert report2["target_table_counts"] == report1["target_table_counts"]
        assert report2["campaign_lineage_stats"]["campaigns_inserted"] == 0
        assert report2["campaign_lineage_stats"]["weekly_metrics_inserted"] == 0
        return report1, report2
    finally:
        eng.dispose()


__all__ = [
    "BACKEND_DIR",
    "EXPECTED_0002_TABLES",
    "EXPECTED_28_APPLICATION_TABLES",
    "EXPECTED_HEAD_APPLICATION_TABLES",
    "EXPECTED_M6_1B_ADDITIVE_TABLES",
    "EXPECTED_M6_1C_ADDITIVE_TABLES",
    "PROJECT_ROOT",
    "PROTECTED_FILE_SHA256_BASELINE",
    "assert_full_m2_migration_state",
    "assert_migration_preconditions",
    "build_alembic_cfg",
    "compute_sha256",
    "perform_migration_validation",
    "perform_upgrade_validation",
]
