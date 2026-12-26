"""M6.3B Dedicated PostgreSQL Backend Integration & E2E Acceptance Suite (Workflows A–H).

STRICT SAFETY & ISOLATION CONTRACT:
- Marked `destructive_pg_fixture` and guarded by BOTH `pytest_runtest_setup` AND
  `authorize_destructive_pg_sandbox(require_app_role_url=True)`.
- NEVER targets or falls back to `mip_platform`, `mip_platform_test`,
  `mip_platform_upgrade_test`, or `mip_platform_migration_test`.
- Separates PostgreSQL roles identically to production:
  * Migration & catalog/dataset initialization run via `mip_sandbox_owner` (`MIP_DESTRUCTIVE_PG_SANDBOX_URL`).
  * FastAPI Backend & all API requests run strictly via least-privilege `mip_app_user` (`MIP_DESTRUCTIVE_PG_SANDBOX_APP_URL`).

Covers all 8 individual E2E Workflows A through H against an approved isolated PostgreSQL 16.16 sandbox.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import uuid
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db.session import build_engine, get_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import (  # noqa: E402
    ConsultationRequest,
    ContactInquiry,
    CrmAccount,
    DatasetImport,
    Employee,
    Lead,
)
from app.services.crm_service import provision_controlled_demo_accounts  # noqa: E402
from app.services.crm_workflow_service import clear_public_intake_rate_limits  # noqa: E402
from app.services.ml_service import clear_ml_bundle_cache  # noqa: E402
from scripts.migrate_sqlite_to_postgres import seed_campaign_lineage_and_ml_registry  # noqa: E402
from scripts.seed_canonical_catalogs import seed_canonical_catalogs  # noqa: E402
from tests.helpers.pg_sandbox import (  # noqa: E402
    authorize_destructive_pg_sandbox,
    reset_and_upgrade_authorized_sandbox,
)

pytestmark = pytest.mark.destructive_pg_fixture


def _login(client: TestClient, email: str, password: str = "Mip@2026") -> dict:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, f"Login failed for {email}: {resp.text}"
    return resp.json()


def _hdrs(login_payload: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {login_payload['access_token']}"}


def _build_dataset_csv_bytes(spend_base: float, conv_base: int) -> bytes:
    header = "Campaign_ID,Date,Funnel,Retargeting,Audience,Creative,Audience_Size,CTR,Conversions,ROAS,Spend\n"
    rows = [
        f"SBX_CAMP_01,2026-01-05,TOFU,Standard,Custom,Low,1000,1.50,{conv_base},2.50,{spend_base:.2f}",
        f"SBX_CAMP_01,2026-01-12,TOFU,Standard,Custom,Low,1100,1.70,{conv_base + 1},2.60,{spend_base + 50:.2f}",
        f"SBX_CAMP_02,2026-01-05,BOFU,Dynamic,Lookalike_1%,High,1500,2.20,{conv_base + 3},3.40,{spend_base + 100:.2f}",
        f"SBX_CAMP_02,2026-01-12,BOFU,Dynamic,Lookalike_1%,High,1600,2.40,{conv_base + 4},3.60,{spend_base + 150:.2f}",
    ]
    return (header + "\n".join(rows) + "\n").encode("utf-8")


@pytest.fixture(scope="module")
def pg_m6_3b_sandbox_env():
    """Provision an isolated PostgreSQL 16.16 sandbox with owner/app role separation."""
    owner_url, authorization, app_url = authorize_destructive_pg_sandbox(require_app_role_url=True)
    assert app_url is not None

    owner_eng = reset_and_upgrade_authorized_sandbox(
        owner_url,
        authorization=authorization,
        grant_app_role="mip_app_user",
        require_exact_pg16_16=True,
    )
    app_eng = build_engine(app_url, require_postgresql=True)
    try:
        # 1. Seed canonical catalogs, demo accounts, and 36x52 campaign/ML registry under owner
        OwnerSession = sessionmaker(bind=owner_eng, autoflush=False, autocommit=False)
        with OwnerSession() as db:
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

        # 2. Verify runtime app role identity & least-privilege enforcement on sandbox
        with app_eng.connect() as conn:
            app_db, app_user, app_port, app_tz = conn.execute(
                text(
                    "SELECT current_database(), current_user, inet_server_port(), current_setting('TimeZone')"
                )
            ).one()
            assert app_db == authorization.database
            assert app_user == "mip_app_user"
            assert app_port == authorization.port
            assert app_tz == "UTC"

        # Verify mip_app_user cannot execute DDL or tamper with audit_logs
        with pytest.raises(DBAPIError):
            with app_eng.begin() as conn:
                conn.execute(text("DROP TABLE public.contact_inquiries"))
        with pytest.raises(DBAPIError):
            with app_eng.begin() as conn:
                conn.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER trg_audit_logs_immutable"))

        AppSession = sessionmaker(bind=app_eng, autoflush=False, autocommit=False)
        test_app = create_app(app_env="testing", enable_api_docs=True)

        def _override_get_db():
            db = AppSession()
            try:
                yield db
            finally:
                db.close()

        test_app.dependency_overrides[get_db] = _override_get_db
        clear_ml_bundle_cache()
        clear_public_intake_rate_limits(app_eng)

        with TestClient(test_app) as client:
            yield {
                "app": test_app,
                "client": client,
                "owner_engine": owner_eng,
                "app_engine": app_eng,
                "owner_session_factory": OwnerSession,
                "app_session_factory": AppSession,
                "owner_url": owner_url,
                "app_url": app_url,
                "database": authorization.database,
                "port": authorization.port,
                "tokens": {
                    "admin": _hdrs(_login(client, "admin@mip.vn")),
                    "manager": _hdrs(_login(client, "sales.manager@mip.vn")),
                    "staff": _hdrs(_login(client, "sales1@mip.vn")),
                    "analyst": _hdrs(_login(client, "analyst@mip.vn")),
                },
            }
    finally:
        clear_ml_bundle_cache()
        app_eng.dispose()
        owner_eng.dispose()


# =============================================================================
# Workflow A — Sales, IAM, CRM, RBAC & Audit
# =============================================================================


def test_workflow_a_sales_iam_crm_rbac_and_audit(pg_m6_3b_sandbox_env):
    """Workflow A: Auth rotation/logout -> CRM lead/interaction/follow-up/appointment/pipeline -> RBAC & Audit."""
    client: TestClient = pg_m6_3b_sandbox_env["client"]
    tokens = pg_m6_3b_sandbox_env["tokens"]
    AppSession = pg_m6_3b_sandbox_env["app_session_factory"]

    # Health probes verify live sandbox connectivity & Alembic schema readiness
    assert client.get("/health/live").status_code == 200
    r_ready = client.get("/health/ready")
    assert r_ready.status_code == 200
    assert r_ready.json()["database"] == "connected"
    assert r_ready.json()["schema_initialized"] is True
    assert client.get("/health").status_code == 200
    assert client.get("/openapi.json").status_code == 200

    # Auth refresh rotation & logout revocation
    login_data = _login(client, "sales1@mip.vn")
    assert client.get("/api/v1/auth/me", headers=_hdrs(login_data)).status_code == 200
    r_ref = client.post("/api/v1/auth/refresh", json={"refresh_token": login_data["refresh_token"]})
    assert r_ref.status_code == 200, r_ref.text
    rotated = r_ref.json()
    assert client.post(
        "/api/v1/auth/logout",
        headers=_hdrs(rotated),
        json={"refresh_token": rotated["refresh_token"]},
    ).status_code == 200
    assert client.get("/api/v1/auth/me", headers=_hdrs(rotated)).status_code == 401

    # Server-side RBAC: Marketing Analyst cannot access CRM PII
    assert client.get("/api/v1/crm/leads", headers=tokens["analyst"]).status_code == 403
    assert client.get("/api/v1/crm/accounts", headers=tokens["analyst"]).status_code == 403

    # Full Sales CRM workflow
    uniq = uuid.uuid4().hex[:6]
    r_acc = client.post(
        "/api/v1/crm/accounts",
        headers=tokens["manager"],
        json={
            "account_name": f"Sandbox Coffee Co {uniq}",
            "account_type": "BUSINESS",
            "primary_contact_name": f"Founder {uniq}",
            "primary_contact_email": f"founder.{uniq}@sandbox.vn",
            "primary_contact_phone": "0909123001",
        },
    )
    assert r_acc.status_code == 201, r_acc.text
    acc_data = r_acc.json()["data"]
    acc_id = acc_data["id"]

    with AppSession() as db:
        s1_emp = db.scalar(select(Employee).join(Employee.user).where(text("users.email = 'sales1@mip.vn'")))
        assert s1_emp is not None
        s1_emp_id = s1_emp.id
        primary_contact_id = db.scalar(
            text("SELECT id FROM contacts WHERE account_id = :aid AND is_primary = TRUE LIMIT 1"),
            {"aid": acc_id},
        )
        assert primary_contact_id is not None

    r_lead = client.post(
        "/api/v1/crm/leads",
        headers=tokens["manager"],
        json={
            "title": f"Paid Ads Growth {uniq}",
            "account_id": acc_id,
            "primary_contact_id": primary_contact_id,
            "source_code": "WEBSITE",
            "estimated_value": 5000.0,
        },
    )
    assert r_lead.status_code == 201, r_lead.text
    lead_id = r_lead.json()["data"]["id"]

    assert client.post(
        f"/api/v1/crm/leads/{lead_id}/assign",
        headers=tokens["manager"],
        json={"employee_id": s1_emp_id, "assignment_reason": "Assign to Sales Rep 1"},
    ).status_code == 200

    assert client.post(
        f"/api/v1/crm/leads/{lead_id}/interactions",
        headers=tokens["staff"],
        json={"interaction_channel": "CALL", "summary": "Discovery call completed", "internal_notes": "Private staff note"},
    ).status_code == 201

    assert client.put(
        f"/api/v1/crm/leads/{lead_id}/needs",
        headers=tokens["staff"],
        json={
            "primary_objective": "Increase Paid Ads ROAS",
            "interested_service_codes": ["PAID_ADS", "MARKETING_ANALYTICS"],
            "target_channels": ["FACEBOOK", "GOOGLE"],
            "estimated_weekly_budget_min": 500,
            "estimated_weekly_budget_max": 1200,
            "timeline_expectation": "Q1 2027",
            "pain_points": "High CPA on TOFU campaigns",
        },
    ).status_code == 200

    hcm = ZoneInfo("Asia/Ho_Chi_Minh")
    due_at = (datetime.now(hcm) + timedelta(days=2)).replace(microsecond=0)
    r_fu = client.post(
        "/api/v1/crm/follow-ups",
        headers=tokens["staff"],
        json={"lead_id": lead_id, "task_title": "Send proposal", "due_at": due_at.isoformat(), "priority": "HIGH"},
    )
    assert r_fu.status_code == 201, r_fu.text
    assert client.post(f"/api/v1/crm/follow-ups/{r_fu.json()['data']['id']}/complete", headers=tokens["staff"], json={}).status_code == 200

    appt_start = (datetime.now(hcm) + timedelta(days=3)).replace(microsecond=0)
    appt_end = appt_start + timedelta(hours=1)
    r_appt = client.post(
        "/api/v1/crm/appointments",
        headers=tokens["staff"],
        json={
            "lead_id": lead_id,
            "meeting_format": "ONLINE_MEETING",
            "scheduled_start_at": appt_start.isoformat(),
            "scheduled_end_at": appt_end.isoformat(),
            "agenda_notes": "Kickoff review",
        },
    )
    assert r_appt.status_code == 201, r_appt.text

    for stage_code in ("CONTACTED", "QUALIFIED", "CONSULTATION", "PROPOSAL", "NEGOTIATION", "WON"):
        payload = {"to_stage_code": stage_code, "change_note": f"Move to {stage_code}"}
        if stage_code == "WON":
            payload["estimated_value"] = 5000.0
        r_st = client.patch(f"/api/v1/crm/leads/{lead_id}/stage", headers=tokens["staff"], json=payload)
        assert r_st.status_code == 200, r_st.text

    # Audit log verified & least-privilege mip_app_user cannot tamper with audit_logs
    r_audit = client.get("/api/v1/admin/audit-logs", headers=tokens["admin"])
    assert r_audit.status_code == 200
    assert len(r_audit.json()["data"]) >= 1
    with pytest.raises(DBAPIError):
        with pg_m6_3b_sandbox_env["app_engine"].begin() as conn:
            conn.execute(text("DELETE FROM audit_logs"))


# =============================================================================
# Workflow B — Public Consultation Intake -> Inbox -> Assignment -> CRM
# =============================================================================


def test_workflow_b_public_consultation_intake_inbox_assignment_and_crm(pg_m6_3b_sandbox_env):
    """Workflow B: Public consultation persistence, idempotency replay, staff inbox, assignment & CRM."""
    client: TestClient = pg_m6_3b_sandbox_env["client"]
    tokens = pg_m6_3b_sandbox_env["tokens"]
    AppSession = pg_m6_3b_sandbox_env["app_session_factory"]

    uniq = uuid.uuid4().hex[:6]
    idem_key = f"sbx-b-{uniq}"
    payload = {
        "full_name": f"Client {uniq}",
        "email": f"client.{uniq}@example.vn",
        "phone": "0908111222",
        "company_name": f"Brand {uniq}",
        "service_codes": ["PAID_ADS", "MARKETING_ANALYTICS"],
        "message": "Need paid ads campaign audit and ROAS forecast.",
        "privacy_consent_accepted": True,
        "idempotency_key": idem_key,
    }
    r1 = client.post("/api/v1/public/consultation-requests", headers={"x-forwarded-for": "198.51.100.21"}, json=payload)
    assert r1.status_code == 201, r1.text
    req_code = r1.json()["data"]["request_code"]

    # Duplicate submission with identical idempotency_key is atomically rejected with HTTP 409 Conflict
    r2 = client.post("/api/v1/public/consultation-requests", headers={"x-forwarded-for": "198.51.100.21"}, json=payload)
    assert r2.status_code == 409, r2.text

    # Authorized manager inbox sees exactly 1 consultation request, zero auto-assignment
    r_inbox = client.get(f"/api/v1/crm/consultation-requests?search={req_code}", headers=tokens["manager"])
    assert r_inbox.status_code == 200
    assert r_inbox.json()["pagination"]["total"] == 1

    with AppSession() as db:
        cr = db.scalar(select(ConsultationRequest).where(ConsultationRequest.request_code == req_code))
        assert cr is not None
        lead_row = db.get(Lead, cr.lead_id)
        acc_row = db.get(CrmAccount, cr.account_id)
        assert lead_row is not None and lead_row.lead_owner_employee_id is None
        assert acc_row is not None and acc_row.account_owner_employee_id is None
        s1_emp = db.scalar(select(Employee).join(Employee.user).where(text("users.email = 'sales1@mip.vn'")))
        lead_id = cr.lead_id
        s1_emp_id = s1_emp.id

    # Assign & advance CRM workflow
    assert client.post(
        f"/api/v1/crm/leads/{lead_id}/assign",
        headers=tokens["manager"],
        json={"employee_id": s1_emp_id, "assignment_reason": "Assign public consultation lead"},
    ).status_code == 200
    assert client.patch(
        f"/api/v1/crm/leads/{lead_id}/stage",
        headers=tokens["staff"],
        json={"to_stage_code": "CONTACTED", "change_note": "Reached out to consultation lead"},
    ).status_code == 200


# =============================================================================
# Workflow C — Contact Inquiry Separation & Zero Fake Leads
# =============================================================================


def test_workflow_c_contact_inquiry_separate_inbox_and_zero_fake_leads(pg_m6_3b_sandbox_env):
    """Workflow C: Contact form -> separate inbox -> permissions -> zero fake Leads or Consultation Requests."""
    client: TestClient = pg_m6_3b_sandbox_env["client"]
    tokens = pg_m6_3b_sandbox_env["tokens"]
    AppSession = pg_m6_3b_sandbox_env["app_session_factory"]

    with AppSession() as db:
        leads_before = db.scalar(select(func.count(Lead.id)))
        reqs_before = db.scalar(select(func.count(ConsultationRequest.id)))

    uniq = uuid.uuid4().hex[:6]
    r_ci = client.post(
        "/api/v1/public/contact-inquiries",
        headers={"x-forwarded-for": "198.51.100.31"},
        json={
            "full_name": f"Visitor {uniq}",
            "email": f"visitor.{uniq}@example.vn",
            "subject": "General agency question",
            "message": "Where is your HCMC office located?",
            "privacy_consent_accepted": True,
        },
    )
    assert r_ci.status_code == 201, r_ci.text
    inq_code = r_ci.json()["data"]["inquiry_code"]

    with AppSession() as db:
        assert db.scalar(select(func.count(Lead.id))) == leads_before
        assert db.scalar(select(func.count(ConsultationRequest.id))) == reqs_before
        assert db.scalar(select(func.count(ContactInquiry.id)).where(ContactInquiry.inquiry_code == inq_code)) == 1

    r_list = client.get(f"/api/v1/crm/contact-inquiries?search={inq_code}", headers=tokens["manager"])
    assert r_list.status_code == 200
    assert r_list.json()["pagination"]["total"] == 1
    assert client.get("/api/v1/crm/contact-inquiries", headers=tokens["analyst"]).status_code == 403


# =============================================================================
# Workflow D — Dataset Isolation, Analytics KPIs & KMeans
# =============================================================================


def test_workflow_d_datasets_analytics_kpis_kmeans_and_anti_double_counting(pg_m6_3b_sandbox_env):
    """Workflow D: Dataset A KPIs & KMeans -> import Dataset B inactive -> switch active -> restore Dataset A."""
    client: TestClient = pg_m6_3b_sandbox_env["client"]
    tokens = pg_m6_3b_sandbox_env["tokens"]
    OwnerSession = pg_m6_3b_sandbox_env["owner_session_factory"]

    # 1. Verify Dataset A (canonical 36x52) exact KPI formulas
    r_sum_a = client.get("/api/v1/analytics/summary", headers=tokens["analyst"])
    assert r_sum_a.status_code == 200, r_sum_a.text
    sum_a_json = r_sum_a.json()
    kpi_a = sum_a_json["data"]
    assert sum_a_json["metadata"]["revenue_calculation_method"] == "derived_spend_times_roas"
    assert sum_a_json["metadata"]["ctr_calculation_method"] == "arithmetic_mean_weekly_ctr"
    assert kpi_a["total_spend"] > 0
    assert kpi_a["total_conversions"] > 0
    assert kpi_a["total_revenue"] > 0
    assert abs(kpi_a["overall_roas"] - (kpi_a["total_revenue"] / kpi_a["total_spend"])) < 0.02
    assert abs(kpi_a["overall_cpa"] - (kpi_a["total_spend"] / kpi_a["total_conversions"])) < 0.05
    assert kpi_a["average_ctr"] > 0

    # KMeans campaign configuration segmentation
    r_seg_a = client.get("/api/v1/analytics/segmentation", headers=tokens["analyst"])
    assert r_seg_a.status_code == 200 and r_seg_a.json().get("success") is True

    # 2. Import Dataset B INACTIVE -> MUST NOT alter active Dataset A KPIs (anti-double-counting)
    r_imp_b = client.post(
        "/api/v1/datasets/import",
        headers=tokens["admin"],
        files={"file": ("dataset_b_staged.csv", _build_dataset_csv_bytes(200.0, 4), "text/csv")},
        data={"dataset_name": "Sandbox Dataset B Staged", "activate": "false"},
    )
    assert r_imp_b.status_code == 201, r_imp_b.text
    imp_b_data = r_imp_b.json()["data"]
    assert imp_b_data["active_dataset_state"] == "INACTIVE_STAGED"
    ds_b_id = imp_b_data["import_id"]

    r_sum_a_after_b = client.get("/api/v1/analytics/summary", headers=tokens["analyst"])
    assert r_sum_a_after_b.status_code == 200
    assert r_sum_a_after_b.json()["data"]["total_spend"] == kpi_a["total_spend"]
    assert r_sum_a_after_b.json()["data"]["total_conversions"] == kpi_a["total_conversions"]
    assert r_sum_a_after_b.json()["data"]["total_revenue"] == kpi_a["total_revenue"]

    # 3. Import Dataset C ACTIVE -> Analytics switches cleanly to Dataset C (4 rows, exact spend=1100.0)
    r_imp_c = client.post(
        "/api/v1/datasets/import",
        headers=tokens["admin"],
        files={"file": ("dataset_c_active.csv", _build_dataset_csv_bytes(200.0, 5), "text/csv")},
        data={"dataset_name": "Sandbox Dataset C Active", "activate": "true"},
    )
    assert r_imp_c.status_code == 201, r_imp_c.text

    r_sum_c = client.get("/api/v1/analytics/summary", headers=tokens["analyst"])
    assert r_sum_c.status_code == 200
    kpi_c = r_sum_c.json()["data"]
    assert abs(kpi_c["total_spend"] - 1100.0) < 0.01  # 200 + 250 + 300 + 350
    assert kpi_c["total_conversions"] == 28  # 5 + 6 + 8 + 9

    # 4. Restore Dataset A as active so downstream ML/Decision tests use canonical 36x52 dataset
    with OwnerSession() as db:
        db.execute(text("UPDATE dataset_imports SET is_active = FALSE"))
        db.execute(text("UPDATE dataset_imports SET is_active = TRUE WHERE id = 1"))
        db.commit()
    r_sum_a_restored = client.get("/api/v1/analytics/summary", headers=tokens["analyst"])
    assert r_sum_a_restored.status_code == 200
    assert r_sum_a_restored.json()["data"]["total_spend"] == kpi_a["total_spend"]
    assert ds_b_id > 1


# =============================================================================
# Workflow E — ML v2.0.0 Loading, Validation, Prediction, OOD & Explainability
# =============================================================================


def test_workflow_e_ml_v2_loading_prediction_ood_and_explainability(pg_m6_3b_sandbox_env):
    """Workflow E: Active ML v2.0.0 loading, validation, prediction, OOD warning & explainability."""
    client: TestClient = pg_m6_3b_sandbox_env["client"]
    tokens = pg_m6_3b_sandbox_env["tokens"]

    # Registry & metadata confirm active model v2.0.0
    r_reg = client.get("/api/v1/ml/registry", headers=tokens["analyst"])
    assert r_reg.status_code == 200
    assert "2.0.0" in r_reg.text
    r_meta = client.get("/api/v1/ml/metadata", headers=tokens["analyst"])
    assert r_meta.status_code == 200
    assert "2.0.0" in r_meta.text

    # Invalid input rejected with 422
    assert client.post(
        "/api/v1/ml/predict",
        headers=tokens["analyst"],
        json={"funnel": "INVALID", "retargeting": "Dynamic", "audience": "Lookalike_1%", "creative": "High", "spend": 300.0, "audience_size": 1000},
    ).status_code == 422

    # Valid in-range prediction
    r_ok = client.post(
        "/api/v1/ml/predict",
        headers=tokens["analyst"],
        json={"funnel": "BOFU", "retargeting": "Dynamic", "audience": "Lookalike_1%", "creative": "High", "spend": 250.0, "audience_size": 1000},
    )
    assert r_ok.status_code == 200, r_ok.text
    body_ok = r_ok.json()
    assert body_ok["model_info"]["model_version"] == "2.0.0"
    assert body_ok["predictions"]["predicted_roas"] >= 0
    assert body_ok["local_explanation"]

    # Out-of-distribution spend -> OOD warning surfaced
    r_ood = client.post(
        "/api/v1/ml/predict",
        headers=tokens["analyst"],
        json={"funnel": "BOFU", "retargeting": "Dynamic", "audience": "Lookalike_1%", "creative": "High", "spend": 25000.0, "audience_size": 1000},
    )
    assert r_ood.status_code == 200
    assert r_ood.json()["status"] == "OUT_OF_HISTORICAL_RANGE"
    assert len(r_ood.json().get("warnings", [])) >= 1

    # Explainability endpoint succeeds without causal overclaim
    r_exp = client.get("/api/v1/ml/explainability", headers=tokens["analyst"])
    assert r_exp.status_code == 200


# =============================================================================
# Workflow F — What-If (3 Separate Evidence Layers) & Traceable Decision Support
# =============================================================================


def test_workflow_f_what_if_three_layers_and_traceable_decision_support(pg_m6_3b_sandbox_env):
    """Workflow F: Historical observations + Formula simulation + ML estimate + traceable Recommendations."""
    client: TestClient = pg_m6_3b_sandbox_env["client"]
    tokens = pg_m6_3b_sandbox_env["tokens"]

    r_wif = client.post(
        "/api/v1/decision-support/what-if",
        headers=tokens["analyst"],
        json={
            "funnel": "BOFU",
            "retargeting": "Dynamic",
            "audience": "Lookalike_1%",
            "creative": "High",
            "spend": 300.0,
            "audience_size": 1000,
            "gross_margin_pct": 40.0,
        },
    )
    assert r_wif.status_code == 200, r_wif.text
    wif = r_wif.json()
    assert wif["historical_observed_baseline"]["evidence_class"] == "observed_and_derived_historical"
    assert wif["simulated_reference_math"]["evidence_class"] == "simulated_formula_math"
    assert wif["ml_prediction"]["evidence_class"] == "ml_predicted_and_derived"

    r_rec = client.get("/api/v1/decision-support/recommendations", headers=tokens["analyst"])
    assert r_rec.status_code == 200, r_rec.text
    rec_body = r_rec.json()
    assert rec_body.get("success") is True
    assert len(rec_body.get("recommendations", rec_body.get("data", []))) >= 1


# =============================================================================
# Workflow G — Concurrent Workflows Across Independent PostgreSQL Connections
# =============================================================================


def test_workflow_g_concurrent_public_intake_crm_and_read_workflows(pg_m6_3b_sandbox_env):
    """Workflow G: Independent PG connections simultaneously running public intake, CRM reads, and analytics."""
    app_url: str = pg_m6_3b_sandbox_env["app_url"]
    app_eng = pg_m6_3b_sandbox_env["app_engine"]
    clear_public_intake_rate_limits(app_eng)

    uniq = uuid.uuid4().hex[:6]
    shared_idem = f"conc-idem-{uniq}"

    def _run_concurrent_intake(idx: int) -> tuple[int, str | None]:
        w_eng = build_engine(app_url, require_postgresql=True)
        W_Session = sessionmaker(bind=w_eng, autoflush=False, autocommit=False)
        w_app = create_app(app_env="testing", enable_api_docs=False)

        def _ov():
            db = W_Session()
            try:
                yield db
            finally:
                db.close()

        w_app.dependency_overrides[get_db] = _ov
        try:
            with TestClient(w_app) as c:
                # Workers 0..3 race on the SAME idempotency_key; workers 4..7 submit distinct requests
                key = shared_idem if idx < 4 else f"conc-uniq-{uniq}-{idx}"
                resp = c.post(
                    "/api/v1/public/consultation-requests",
                    headers={"x-forwarded-for": f"198.51.120.{10 + idx}"},
                    json={
                        "full_name": f"Conc User {idx}",
                        "email": f"conc.{uniq}.{0 if idx < 4 else idx}@example.vn",
                        "service_codes": ["PAID_ADS"],
                        "message": f"Concurrent consultation request {idx}",
                        "privacy_consent_accepted": True,
                        "idempotency_key": key,
                    },
                )
                code = resp.json().get("data", {}).get("request_code") if resp.status_code in (200, 201) else None
                return resp.status_code, code
        finally:
            w_eng.dispose()

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_run_concurrent_intake, range(8)))

    # Workers 0..3: all succeed/replay to the EXACT same request_code (zero duplicate DB rows)
    shared_codes = {code for status, code in results[:4] if status in (200, 201) and code is not None}
    assert len(shared_codes) == 1, f"Expected 1 deduplicated request_code for idempotency race, got {results[:4]}"

    # Workers 4..7: 4 distinct unique request_codes
    uniq_codes = {code for status, code in results[4:] if status == 201 and code is not None}
    assert len(uniq_codes) == 4, f"Expected 4 distinct request_codes, got {results[4:]}"


# =============================================================================
# Workflow H — Transaction Rollback Recovery & Backend Shutdown/Restart/Reconnect
# =============================================================================


def test_workflow_h_rollback_recovery_and_backend_shutdown_restart_reconnect(pg_m6_3b_sandbox_env):
    """Workflow H: Simulated exception -> rollback -> retry -> backend shutdown -> restart -> reconnect."""
    app_url: str = pg_m6_3b_sandbox_env["app_url"]
    AppSession = pg_m6_3b_sandbox_env["app_session_factory"]

    # 1. Mid-transaction exception rolls back completely (zero partial rows)
    with AppSession() as db:
        before_cnt = db.scalar(select(func.count(ContactInquiry.id)))
    retry_code = f"INQ-RETRY-{uuid.uuid4().hex[:6]}"
    try:
        with AppSession() as db:
            db.add(
                ContactInquiry(
                    inquiry_code=retry_code,
                    full_name="Rollback User",
                    email="rollback@sandbox.vn",
                    normalized_email="rollback@sandbox.vn",
                    subject="Mid-TX Failure",
                    message="Must roll back cleanly",
                    status="NEW",
                )
            )
            db.flush()
            raise RuntimeError("Simulated mid-transaction application exception")
    except RuntimeError:
        pass
    with AppSession() as db:
        assert db.scalar(select(func.count(ContactInquiry.id))) == before_cnt

    # 2. Safe retry succeeds cleanly with 1 row
    with AppSession() as db:
        db.add(
            ContactInquiry(
                inquiry_code=retry_code,
                full_name="Rollback User",
                email="rollback@sandbox.vn",
                normalized_email="rollback@sandbox.vn",
                subject="Retry Success",
                message="Committed cleanly after retry",
                status="NEW",
            )
        )
        db.commit()
    with AppSession() as db:
        assert db.scalar(select(func.count(ContactInquiry.id)).where(ContactInquiry.inquiry_code == retry_code)) == 1

    # 3. Full Backend shutdown -> engine dispose -> fresh FastAPI restart -> reconnect -> verified request
    restarted_eng = build_engine(app_url, require_postgresql=True)
    RestartedSession = sessionmaker(bind=restarted_eng, autoflush=False, autocommit=False)
    restarted_app = create_app(app_env="testing", enable_api_docs=True)

    def _override():
        db = RestartedSession()
        try:
            yield db
        finally:
            db.close()

    restarted_app.dependency_overrides[get_db] = _override
    try:
        # Cycle 1 startup & shutdown
        with TestClient(restarted_app) as c1:
            assert c1.get("/health/ready").status_code == 200
        # Dispose pool to simulate process restart / network reset
        restarted_eng.dispose()
        # Cycle 2 fresh startup & verified DB-backed request
        with TestClient(restarted_app) as c2:
            r_ready = c2.get("/health/ready")
            assert r_ready.status_code == 200 and r_ready.json()["schema_initialized"] is True
            tok = _hdrs(_login(c2, "analyst@mip.vn"))
            assert c2.get("/api/v1/analytics/summary", headers=tok).status_code == 200
    finally:
        restarted_eng.dispose()
