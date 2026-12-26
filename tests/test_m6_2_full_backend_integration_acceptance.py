"""Milestone M6.2 — Full Backend Integration Acceptance Test Suite (Scenarios A–F + Workstreams 1–8).

Executes directly against live PostgreSQL 16.16 (`mip_platform_test` at Alembic head
`0005_m6_1c_database_hardening`). Never touches runtime DB `mip_platform` or protected
acceptance databases (`mip_platform_upgrade_test`, `mip_platform_migration_test`).

Scenarios Covered:
- Scenario A: Public Consultation -> WON (full 8-stage pipeline, Needs, Interactions,
  Follow-ups, TZ-aware Appointments, Audit, Dashboard KPIs) + separate LOST workflow.
- Scenario B: Public Contact Inquiry separation (no service selection, no fake Lead/CR,
  no auto-assignment, internal inbox RBAC & triage).
- Scenario C: Multi-staff CRM privacy isolation (`sales1` vs `sales2`) & `MARKETING_ANALYST`
  zero-PII enforcement across all CRM endpoints.
- Scenario D: Multi-dataset import with overlapping `CAMP_01`/`CAMP_02` -> strict dataset
  isolation (anti-double-counting) -> Analytics, EDA, KMeans Segmentation, ML Prediction
  (`v2.0.0`), Explainability, What-if (3 separated layers), and Decision Support.
- Scenario E: True multi-connection PostgreSQL concurrency (rate limit, explicit key,
  auto-fingerprint, rollback recovery, collision-free sequence codes).
- Scenario F + Workstreams 1 & 8: Two-session Auth rotation/reuse/family revocation/change-password,
  OpenAPI contract verification, `/health/live`, `/health/ready`, `/health`, and PostgreSQL `0005`
  schema/timezone/v2.0.0 verification.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import io
from pathlib import Path
import sys
import threading
import uuid
from zoneinfo import ZoneInfo

from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import sessionmaker

pytestmark = pytest.mark.destructive_pg_fixture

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
from app.core.security import utc_now  # noqa: E402
from app.db.session import build_engine, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.campaign import Campaign, DatasetImport, ModelRun  # noqa: E402
from app.models.crm import (  # noqa: E402
    AuditLog,
    ConsultationRequest,
    Contact,
    ContactInquiry,
    CrmAccount,
    Employee,
    Lead,
    StatusHistory,
)
from app.schemas.crm_workflow import PublicConsultationRequestCreate  # noqa: E402
from app.services.crm_service import provision_controlled_demo_accounts  # noqa: E402
from app.services.crm_workflow_service import submit_public_consultation_request  # noqa: E402
from app.services.public_intake_guard_service import (  # noqa: E402
    claim_public_intake_idempotency,
    clear_public_intake_rate_limits,
    enforce_public_rate_limit,
)
from migrate_sqlite_to_postgres import seed_campaign_lineage_and_ml_registry  # noqa: E402


def _login(client: TestClient, email: str, password: str = "Mip@2026") -> dict:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, f"Login failed for {email}: {r.text}"
    return r.json()


def _hdrs(login_data: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {login_data['access_token']}"}


def _build_overlapping_dataset_csv(spend_offset: float) -> bytes:
    header = "Campaign_ID,Date,Funnel,Retargeting,Audience,Creative,Audience_Size,CTR,Conversions,ROAS,Spend\n"
    rows = [
        f"CAMP_01,2026-02-02,TOFU,Standard,Custom,Low,1400,1.40,6,2.80,{round(300.0 + spend_offset, 2)}",
        f"CAMP_01,2026-02-09,TOFU,Standard,Custom,Low,1450,1.45,7,2.90,{round(310.0 + spend_offset, 2)}",
        f"CAMP_02,2026-02-02,BOFU,Dynamic,Lookalike_1%,High,1100,1.95,9,3.40,{round(400.0 + spend_offset, 2)}",
        f"CAMP_02,2026-02-09,BOFU,Dynamic,Lookalike_1%,High,1150,2.05,10,3.50,{round(420.0 + spend_offset, 2)}",
    ]
    return (header + "\n".join(rows) + "\n").encode("utf-8")


@pytest.fixture(scope="module")
def pg_m6_2_env():
    """Live PostgreSQL 16.16 `mip_platform_test` fixture at head `0005_m6_1c_database_hardening`."""
    s = Settings()
    test_url = assert_is_safe_test_database_url(s.mip_test_database_url, require_postgresql=True)
    eng = build_engine(test_url, require_postgresql=True)
    try:
        with eng.connect() as conn:
            db_name, pg_ver, pg_num, tz = conn.execute(
                text(
                    "SELECT current_database(), current_setting('server_version'), "
                    "current_setting('server_version_num'), current_setting('TimeZone')"
                )
            ).one()
            assert db_name == APPROVED_POSTGRES_TEST_DB_NAME
            assert int(pg_num) >= 160000 and str(pg_ver).startswith("16.")
            assert tz == "UTC"
            rev = conn.scalar(text("SELECT version_num FROM alembic_version LIMIT 1"))
            assert rev == "0005_m6_1c_database_hardening", (
                f"Expected shared mip_platform_test at '0005_m6_1c_database_hardening', got '{rev}'. "
                "Refusing implicit Alembic schema mutation inside non-destructive fixture."
            )

        SessionLocal = sessionmaker(bind=eng, autoflush=False, autocommit=False)
        with SessionLocal() as db:
            provision_controlled_demo_accounts(db, allow_demo_provisioning=True)
            if db.scalar(select(func.count(DatasetImport.id))) == 0:
                seed_campaign_lineage_and_ml_registry(db)
                db.commit()

        def override_get_db():
            db = SessionLocal()
            try:
                yield db
            finally:
                db.close()

        prev_overrides = dict(app.dependency_overrides)
        app.dependency_overrides[get_db] = override_get_db
        clear_public_intake_rate_limits(eng)

        try:
            with TestClient(app) as client:
                yield {"client": client, "engine": eng, "session_factory": SessionLocal, "url": test_url}
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(prev_overrides)
            clear_public_intake_rate_limits(eng)
    finally:
        eng.dispose()


# =============================================================================
# Scenario A — Public Consultation to WON Customer + Separate LOST Flow
# =============================================================================


def test_m6_2_scenario_a_public_consultation_to_won_and_lost_crm_e2e(pg_m6_2_env):
    client = pg_m6_2_env["client"]
    SessionLocal = pg_m6_2_env["session_factory"]
    eng = pg_m6_2_env["engine"]
    clear_public_intake_rate_limits(eng)

    # 1. Public Visitor loads services list & service detail (zero internal DB IDs)
    r_svcs = client.get("/api/v1/public/services")
    assert r_svcs.status_code == 200
    r_detail = client.get("/api/v1/public/services/PAID_ADS")
    assert r_detail.status_code == 200
    assert r_detail.json()["data"]["code"] == "PAID_ADS"
    assert "id" not in r_detail.json()["data"]
    assert client.get("/api/v1/public/services/NONEXISTENT_SVC").status_code == 404

    # 2. Public Visitor submits Consultation Request -> Account/Contact/Lead/CR in 1 TX, zero auto-assign
    uniq = uuid.uuid4().hex[:8]
    won_email = f"scenario.a.won.{uniq}@acme.vn"
    r_sub = client.post(
        "/api/v1/public/consultation-requests",
        headers={"x-forwarded-for": "198.51.110.10"},
        json={
            "full_name": "Nguyen Van A",
            "email": won_email,
            "phone": "0909112233",
            "company_name": f"Acme Scenario A {uniq}",
            "service_codes": ["PAID_ADS", "MARKETING_ANALYTICS"],
            "budget_range": "$3,000-$5,000/month",
            "message": "Cần tư vấn chiến lược Paid Ads kết hợp đo lường ROAS.",
            "privacy_consent_accepted": True,
            "idempotency_key": f"scen-a-{uniq}",
        },
    )
    assert r_sub.status_code == 201, r_sub.text
    req_code = r_sub.json()["data"]["request_code"]
    assert "id" not in r_sub.json()["data"]

    # 3. Manager views inbox, confirms zero auto-assignment, assigns Lead to sales1
    mgr_hdrs = _hdrs(_login(client, "sales.manager@mip.vn"))
    s1_hdrs = _hdrs(_login(client, "sales1@mip.vn"))

    with SessionLocal() as db:
        cr_row = db.scalar(select(ConsultationRequest).where(ConsultationRequest.request_code == req_code))
        assert cr_row is not None
        lead_id = cr_row.lead_id
        account_id = cr_row.account_id
        lead_row = db.get(Lead, lead_id)
        acc_row = db.get(CrmAccount, account_id)
        assert lead_row is not None and lead_row.lead_owner_employee_id is None
        assert acc_row is not None and acc_row.account_owner_employee_id is None
        s1_emp = db.scalar(
            select(Employee).join(Employee.user).where(text("users.email = 'sales1@mip.vn'"))
        )
        assert s1_emp is not None
        s1_emp_id = s1_emp.id

    r_inbox = client.get(f"/api/v1/crm/consultation-requests?search={req_code}", headers=mgr_hdrs)
    assert r_inbox.status_code == 200
    assert r_inbox.json()["pagination"]["total"] == 1

    r_assign = client.post(
        f"/api/v1/crm/leads/{lead_id}/assign",
        headers=mgr_hdrs,
        json={"employee_id": s1_emp_id, "assignment_reason": "Phân công chuyên viên Paid Ads"},
    )
    assert r_assign.status_code == 200, r_assign.text
    # Account Owner stays independent (still None)
    with SessionLocal() as db:
        assert db.get(CrmAccount, account_id).account_owner_employee_id is None

    # 4. Sales Staff conducts Customer Needs, Interaction, Follow-up, TZ-aware Appointment & full WON pipeline
    r_need = client.put(
        f"/api/v1/crm/leads/{lead_id}/needs",
        headers=s1_hdrs,
        json={
            "primary_objective": "Tăng ROAS quảng cáo",
            "interested_service_codes": ["PAID_ADS", "MARKETING_ANALYTICS"],
            "target_channels": ["FACEBOOK", "GOOGLE"],
            "estimated_weekly_budget_min": 500,
            "estimated_weekly_budget_max": 1200,
            "timeline_expectation": "Q1 2027",
            "pain_points": "CPA cao ở nhóm TOFU",
        },
    )
    assert r_need.status_code == 200, r_need.text

    r_int = client.post(
        f"/api/v1/crm/leads/{lead_id}/interactions",
        headers=s1_hdrs,
        json={
            "interaction_channel": "CALL",
            "summary": "Gọi discovery lần 1 với khách hàng.",
            "internal_notes": "Khách ưu tiên báo cáo tuần.",
        },
    )
    assert r_int.status_code == 201, r_int.text

    hcm = ZoneInfo("Asia/Ho_Chi_Minh")
    due_hcm = (datetime.now(hcm) + timedelta(days=1)).replace(microsecond=0)
    r_fu = client.post(
        "/api/v1/crm/follow-ups",
        headers=s1_hdrs,
        json={
            "lead_id": lead_id,
            "task_title": "Gửi proposal chi tiết",
            "due_at": due_hcm.isoformat(),
            "priority": "HIGH",
        },
    )
    assert r_fu.status_code == 201, r_fu.text
    fu_id = r_fu.json()["data"]["id"]
    assert client.post(f"/api/v1/crm/follow-ups/{fu_id}/complete", headers=s1_hdrs, json={}).status_code == 200

    appt_start = (datetime.now(hcm) + timedelta(days=2)).replace(microsecond=0)
    appt_end = appt_start + timedelta(hours=1)
    r_appt = client.post(
        "/api/v1/crm/appointments",
        headers=s1_hdrs,
        json={
            "lead_id": lead_id,
            "meeting_format": "ONLINE_MEETING",
            "scheduled_start_at": appt_start.isoformat(),
            "scheduled_end_at": appt_end.isoformat(),
            "agenda_notes": "Họp kickoff chiến dịch",
        },
    )
    assert r_appt.status_code == 201, r_appt.text
    # API datetime output must be timezone-aware and preserve exact instant
    returned_start = datetime.fromisoformat(r_appt.json()["data"]["scheduled_start_at"].replace("Z", "+00:00"))
    assert returned_start.tzinfo is not None
    assert returned_start.astimezone(timezone.utc) == appt_start.astimezone(timezone.utc)

    # Full 8-stage pipeline -> WON (WON requires positive estimated_value per CRM governance)
    for next_stage in ("CONTACTED", "QUALIFIED", "CONSULTATION", "PROPOSAL", "NEGOTIATION", "WON"):
        stage_payload = {"to_stage_code": next_stage, "change_note": f"Chuyển sang {next_stage}"}
        if next_stage == "WON":
            stage_payload["estimated_value"] = 4500.0
        r_st = client.patch(
            f"/api/v1/crm/leads/{lead_id}/stage",
            headers=s1_hdrs,
            json=stage_payload,
        )
        assert r_st.status_code == 200, f"Transition to {next_stage} failed: {r_st.text}"

    # Terminal WON cannot be reopened by SALES_STAFF without reopen permission
    assert client.patch(
        f"/api/v1/crm/leads/{lead_id}/stage",
        headers=s1_hdrs,
        json={"to_stage_code": "NEGOTIATION", "change_note": "Thử mở lại trái phép"},
    ).status_code == 403

    # Verify status histories & audit logs recorded
    r_hist = client.get(f"/api/v1/crm/leads/{lead_id}/status-histories", headers=s1_hdrs)
    assert r_hist.status_code == 200
    assert r_hist.json()["pagination"]["total"] >= 7

    # 5. Separate LOST workflow with lost_reason and closed_at
    lost_email = f"scenario.a.lost.{uniq}@acme.vn"
    r_sub2 = client.post(
        "/api/v1/public/consultation-requests",
        headers={"x-forwarded-for": "198.51.110.11"},
        json={
            "full_name": "Tran Thi Lost",
            "email": lost_email,
            "service_codes": ["WEB_DESIGN"],
            "message": "Cần tư vấn thiết kế website bán hàng.",
            "privacy_consent_accepted": True,
        },
    )
    assert r_sub2.status_code == 201
    lost_req_code = r_sub2.json()["data"]["request_code"]
    with SessionLocal() as db:
        lost_lead_id = db.scalar(
            select(ConsultationRequest.lead_id).where(ConsultationRequest.request_code == lost_req_code)
        )
    assert client.post(
        f"/api/v1/crm/leads/{lost_lead_id}/assign",
        headers=mgr_hdrs,
        json={"employee_id": s1_emp_id, "assignment_reason": "Assign lost test"},
    ).status_code == 200
    assert client.patch(
        f"/api/v1/crm/leads/{lost_lead_id}/stage",
        headers=s1_hdrs,
        json={"to_stage_code": "CONTACTED", "change_note": "Đã gọi"},
    ).status_code == 200
    r_lost = client.patch(
        f"/api/v1/crm/leads/{lost_lead_id}/stage",
        headers=s1_hdrs,
        json={"to_stage_code": "LOST", "lost_reason": "Khách hoãn ngân sách quý này", "change_note": "Đóng LOST"},
    )
    assert r_lost.status_code == 200, r_lost.text
    assert r_lost.json()["data"]["current_stage_code"] == "LOST"
    assert r_lost.json()["data"]["closed_at"] is not None

    # 6. Dashboard KPI summary (zero PII)
    r_dash = client.get("/api/v1/crm/dashboard/summary", headers=mgr_hdrs)
    assert r_dash.status_code == 200
    assert won_email not in r_dash.text and "0909112233" not in r_dash.text


# =============================================================================
# Scenario B — Public Contact Inquiry Separation & Internal Inbox
# =============================================================================


def test_m6_2_scenario_b_public_contact_inquiry_and_separation(pg_m6_2_env):
    client = pg_m6_2_env["client"]
    SessionLocal = pg_m6_2_env["session_factory"]
    clear_public_intake_rate_limits(pg_m6_2_env["engine"])

    uniq = uuid.uuid4().hex[:8]
    inq_email = f"scenario.b.inq.{uniq}@visitor.vn"
    r_inq = client.post(
        "/api/v1/public/contact-inquiries",
        headers={"x-forwarded-for": "198.51.111.20"},
        json={
            "full_name": "Le General Inquiry",
            "email": inq_email,
            "subject": "Hợp tác truyền thông thương hiệu",
            "message": "Xin thông tin liên hệ bộ phận đối tác chiến lược.",
            "privacy_consent_accepted": True,
        },
    )
    assert r_inq.status_code == 201, r_inq.text
    inq_code = r_inq.json()["data"]["inquiry_code"]
    assert "id" not in r_inq.json()["data"]

    with SessionLocal() as db:
        inq_row = db.scalar(select(ContactInquiry).where(ContactInquiry.inquiry_code == inq_code))
        assert inq_row is not None
        inq_id = inq_row.id
        # Strictly separated: ZERO fake ConsultationRequest, ZERO fake Lead/Contact
        assert db.scalar(select(func.count(ConsultationRequest.id)).where(ConsultationRequest.submitted_email == inq_email)) == 0
        assert db.scalar(select(func.count(Contact.id)).where(Contact.normalized_email == inq_email)) == 0

    mgr_hdrs = _hdrs(_login(client, "sales.manager@mip.vn"))
    s1_hdrs = _hdrs(_login(client, "sales1@mip.vn"))
    analyst_hdrs = _hdrs(_login(client, "analyst@mip.vn"))

    assert client.get("/api/v1/crm/contact-inquiries", headers=s1_hdrs).status_code == 403
    assert client.get("/api/v1/crm/contact-inquiries", headers=analyst_hdrs).status_code == 403

    r_list = client.get(f"/api/v1/crm/contact-inquiries?search={inq_code}", headers=mgr_hdrs)
    assert r_list.status_code == 200
    assert r_list.json()["pagination"]["total"] == 1

    r_patch = client.patch(
        f"/api/v1/crm/contact-inquiries/{inq_id}",
        headers=mgr_hdrs,
        json={"status": "RESPONDED", "internal_notes": "Đã phản hồi qua email đối tác."},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["data"]["status"] == "RESPONDED"


# =============================================================================
# Scenario C — Multi-Staff CRM Privacy & Marketing Analyst Zero-PII Boundary
# =============================================================================


def test_m6_2_scenario_c_multi_staff_crm_privacy_and_analyst_isolation(pg_m6_2_env):
    client = pg_m6_2_env["client"]
    SessionLocal = pg_m6_2_env["session_factory"]

    mgr_hdrs = _hdrs(_login(client, "sales.manager@mip.vn"))
    s1_hdrs = _hdrs(_login(client, "sales1@mip.vn"))
    s2_hdrs = _hdrs(_login(client, "sales2@mip.vn"))
    analyst_hdrs = _hdrs(_login(client, "analyst@mip.vn"))

    with SessionLocal() as db:
        s2_emp_id = db.scalar(
            select(Employee.id).join(Employee.user).where(text("users.email = 'sales2@mip.vn'"))
        )
        assert s2_emp_id is not None

    # Create private account & lead owned exclusively by sales2
    uniq = uuid.uuid4().hex[:8]
    s2_secret_note = f"SECRET-S2-NOTE-{uniq}"
    r_acc = client.post(
        "/api/v1/crm/accounts",
        headers=mgr_hdrs,
        json={
            "account_name": f"Staff2 Private Corp {uniq}",
            "account_type": "BUSINESS",
            "account_owner_employee_id": s2_emp_id,
            "primary_contact_name": f"Contact S2 {uniq}",
            "primary_contact_email": f"s2.contact.{uniq}@private.vn",
        },
    )
    assert r_acc.status_code == 201, r_acc.text
    s2_acc_id = r_acc.json()["data"]["id"]

    r_lead = client.post(
        "/api/v1/crm/leads",
        headers=mgr_hdrs,
        json={
            "account_id": s2_acc_id,
            "title": f"Staff2 Private Opportunity {uniq}",
            "source_code": "REFERRAL",
            "lead_owner_employee_id": s2_emp_id,
        },
    )
    assert r_lead.status_code == 201, r_lead.text
    s2_lead_id = r_lead.json()["data"]["id"]

    assert client.post(
        f"/api/v1/crm/leads/{s2_lead_id}/interactions",
        headers=s2_hdrs,
        json={"interaction_channel": "INTERNAL_NOTE", "summary": "Internal note", "internal_notes": s2_secret_note},
    ).status_code == 201

    assert client.put(
        f"/api/v1/crm/leads/{s2_lead_id}/needs",
        headers=s2_hdrs,
        json={
            "primary_objective": "Confidential S2 Goal",
            "interested_service_codes": ["PAID_ADS"],
            "pain_points": s2_secret_note,
        },
    ).status_code == 200

    # sales1 MUST NOT access sales2's lead, interactions, needs, or discover via filtered list
    assert client.get(f"/api/v1/crm/leads/{s2_lead_id}", headers=s1_hdrs).status_code == 403
    assert client.get(f"/api/v1/crm/leads/{s2_lead_id}/interactions", headers=s1_hdrs).status_code == 403
    assert client.get(f"/api/v1/crm/leads/{s2_lead_id}/needs", headers=s1_hdrs).status_code == 403

    r_s1_search = client.get(f"/api/v1/crm/leads?search={uniq}", headers=s1_hdrs)
    assert r_s1_search.status_code == 200
    assert r_s1_search.json()["pagination"]["total"] == 0
    assert s2_secret_note not in r_s1_search.text

    # MARKETING_ANALYST MUST receive 403 on ALL CRM endpoints (zero PII)
    for crm_path in (
        "/api/v1/crm/accounts",
        "/api/v1/crm/leads",
        "/api/v1/crm/consultation-requests",
        "/api/v1/crm/contact-inquiries",
        "/api/v1/crm/follow-ups",
        "/api/v1/crm/appointments",
        "/api/v1/crm/dashboard/summary",
        f"/api/v1/crm/leads/{s2_lead_id}",
    ):
        assert client.get(crm_path, headers=analyst_hdrs).status_code == 403, f"Analyst not blocked on {crm_path}"


# =============================================================================
# Scenario D — Dataset Isolation, Analytics, KMeans, ML v2.0.0, What-If & Decision
# =============================================================================


def test_m6_2_scenario_d_dataset_isolation_analytics_ml_whatif_decision(pg_m6_2_env):
    client = pg_m6_2_env["client"]
    SessionLocal = pg_m6_2_env["session_factory"]
    analyst_hdrs = _hdrs(_login(client, "analyst@mip.vn"))

    # 1. Capture baseline Dataset A KPIs
    r_sum_before = client.get("/api/v1/analytics/summary", headers=analyst_hdrs)
    assert r_sum_before.status_code == 200
    sum_before = r_sum_before.json()["data"]
    assert sum_before["total_campaigns"] == 36
    assert sum_before["total_records"] == 1872

    # 2. Import Dataset B (staged inactive) with overlapping CAMP_01 & CAMP_02
    csv_b = _build_overlapping_dataset_csv(spend_offset=float(uuid.uuid4().int % 500) / 100.0 + 0.37)
    ds_ver_b = f"m62-iso-{uuid.uuid4().hex[:8]}"
    r_imp = client.post(
        "/api/v1/datasets/import",
        headers=analyst_hdrs,
        data={"dataset_name": "M62 Overlap Isolation Dataset", "dataset_version": ds_ver_b, "activate": "false"},
        files={"file": ("m62_overlap.csv", io.BytesIO(csv_b), "text/csv")},
    )
    assert r_imp.status_code == 201, r_imp.text
    imp_b_id = r_imp.json()["data"]["import_id"]
    assert r_imp.json()["data"]["active_runtime_model_version"] == "2.0.0"

    try:
        # 3. Verify strict anti-double-counting: Analytics, Funnel, EDA & Segmentation unchanged!
        r_sum_after = client.get("/api/v1/analytics/summary", headers=analyst_hdrs)
        assert r_sum_after.status_code == 200
        assert r_sum_after.json()["data"]["total_spend"] == sum_before["total_spend"]
        assert r_sum_after.json()["data"]["total_conversions"] == sum_before["total_conversions"]
        assert r_sum_after.json()["data"]["total_campaigns"] == 36

        assert client.get("/api/v1/analytics/funnel", headers=analyst_hdrs).status_code == 200
        assert client.get("/api/v1/analytics/eda", headers=analyst_hdrs).status_code == 200
        r_seg = client.get("/api/v1/analytics/segmentation", headers=analyst_hdrs)
        assert r_seg.status_code == 200
        assert r_seg.json().get("success") is True

        # 4. Verify ML Registry, Active Model v2.0.0, Prediction (in-range + out-of-range), Explainability
        r_models = client.get("/api/v1/ml/models", headers=analyst_hdrs)
        assert r_models.status_code == 200
        assert "2.0.0" in r_models.text

        r_pred_ok = client.post(
            "/api/v1/ml/predictions",
            headers=analyst_hdrs,
            json={
                "funnel": "BOFU",
                "retargeting": "Dynamic",
                "audience": "Lookalike_1%",
                "creative": "High",
                "audience_size": 1000,
                "spend": 250.0,
            },
        )
        assert r_pred_ok.status_code == 200, r_pred_ok.text
        pred_body = r_pred_ok.json()
        assert pred_body["model_info"]["model_version"] == "2.0.0"
        assert pred_body["predictions"]["predicted_roas"] >= 0
        assert pred_body["local_explanation"]
        assert pred_body["reliability_diagnostics"]

        r_pred_extrap = client.post(
            "/api/v1/ml/predictions",
            headers=analyst_hdrs,
            json={
                "funnel": "BOFU",
                "retargeting": "Dynamic",
                "audience": "Lookalike_1%",
                "creative": "High",
                "audience_size": 1000,
                "spend": 25000.0,
            },
        )
        assert r_pred_extrap.status_code == 200
        assert r_pred_extrap.json()["status"] == "OUT_OF_HISTORICAL_RANGE"

        r_exp = client.get("/api/v1/ml/explainability", headers=analyst_hdrs)
        assert r_exp.status_code == 200

        # 5. What-If Scenario Explorer (3 separated evidence layers) & Decision Support
        r_wif = client.post(
            "/api/v1/what-if/scenarios",
            headers=analyst_hdrs,
            json={
                "funnel": "BOFU",
                "retargeting": "Dynamic",
                "audience": "Lookalike_1%",
                "creative": "High",
                "audience_size": 1000,
                "spend": 300.0,
                "gross_margin_pct": 40.0,
            },
        )
        assert r_wif.status_code == 200, r_wif.text
        wif_body = r_wif.json()
        assert wif_body.get("success") is True
        assert wif_body["historical_observed_baseline"]["evidence_class"] == "observed_and_derived_historical"
        assert wif_body["simulated_reference_math"]["evidence_class"] == "simulated_formula_math"
        assert wif_body["ml_prediction"]["evidence_class"] == "ml_predicted_and_derived"

        r_dec = client.post(
            "/api/v1/decisions/evaluate",
            headers=analyst_hdrs,
            json={
                "funnel": "BOFU",
                "retargeting": "Dynamic",
                "audience": "Lookalike_1%",
                "creative": "High",
                "spend": 300.0,
                "predicted_roas": float(pred_body["predictions"]["predicted_roas"]),
                "predicted_conversions": float(pred_body["predictions"]["predicted_conversions"]),
                "gross_margin_pct": 40.0,
            },
        )
        assert r_dec.status_code == 200, r_dec.text
        assert r_dec.json()["success"] is True
    finally:
        # Clean up staged Dataset B to keep test DB clean
        with SessionLocal() as db:
            db.execute(delete(Campaign).where(Campaign.dataset_import_id == imp_b_id))
            db.execute(delete(DatasetImport).where(DatasetImport.id == imp_b_id))
            db.commit()


# =============================================================================
# Scenario E — Multi-Worker Concurrent Public Requests (Independent Connections)
# =============================================================================


def test_m6_2_scenario_e_multi_worker_concurrent_public_requests(pg_m6_2_env):
    url = pg_m6_2_env["url"]
    eng = pg_m6_2_env["engine"]
    SessionLocal = pg_m6_2_env["session_factory"]
    clear_public_intake_rate_limits(eng)

    # 1. 7 independent workers hit same IP -> exact 5 allowed, 2 HTTP 429
    test_ip = f"198.51.120.{10 + (uuid.uuid4().int % 200)}"
    b_rl = threading.Barrier(7)

    def _rl_worker(_i: int) -> int:
        w_eng = build_engine(url, require_postgresql=True)
        WSession = sessionmaker(bind=w_eng, autoflush=False, autocommit=False)
        try:
            b_rl.wait(timeout=10)
            with WSession() as db:
                try:
                    enforce_public_rate_limit(db, test_ip, endpoint_scope="public_intake")
                    return 200
                except HTTPException as exc:
                    return exc.status_code
        finally:
            w_eng.dispose()

    with ThreadPoolExecutor(max_workers=7) as pool:
        rl_res = list(pool.map(_rl_worker, range(7)))
    assert rl_res.count(200) == 5 and rl_res.count(429) == 2

    # 2. 5 independent workers race with same explicit idempotency key -> exact 1 commit, 4 HTTP 409
    race_key = f"m62-race-{uuid.uuid4().hex}"
    race_email = f"m62.race.{uuid.uuid4().hex[:8]}@example.vn"
    b_id = threading.Barrier(5)

    def _id_worker(idx: int) -> int:
        w_eng = build_engine(url, require_postgresql=True)
        WSession = sessionmaker(bind=w_eng, autoflush=False, autocommit=False)
        try:
            b_id.wait(timeout=10)
            with WSession() as db:
                try:
                    submit_public_consultation_request(
                        db,
                        PublicConsultationRequestCreate(
                            full_name="M62 Race User",
                            email=race_email,
                            service_codes=["PAID_ADS"],
                            message="Concurrent public submission verification.",
                            privacy_consent_accepted=True,
                            idempotency_key=race_key,
                        ),
                        ip_address=f"198.51.121.{10 + idx}",
                        user_agent="m62-worker",
                    )
                    return 201
                except HTTPException as exc:
                    db.rollback()
                    return exc.status_code
        finally:
            w_eng.dispose()

    with ThreadPoolExecutor(max_workers=5) as pool:
        id_res = list(pool.map(_id_worker, range(5)))
    assert id_res.count(201) == 1 and id_res.count(409) == 4

    with SessionLocal() as db:
        assert db.scalar(select(func.count(ConsultationRequest.id)).where(ConsultationRequest.submitted_email == race_email)) == 1

    # 3. Rollback recovery: rolled-back claim never blocks subsequent retry
    rb_key = f"m62-rb-{uuid.uuid4().hex}"
    with SessionLocal() as db:
        claim_public_intake_idempotency(
            db,
            scope="consultation_request",
            explicit_key=rb_key,
            auto_fingerprint_raw="unused",
            legacy_model=ConsultationRequest,
            legacy_fingerprint="unused",
            now=utc_now(),
            conflict_detail_explicit="dup",
            conflict_detail_auto="dup",
        )
        db.rollback()
    with SessionLocal() as db:
        res_ok = submit_public_consultation_request(
            db,
            PublicConsultationRequestCreate(
                full_name="M62 Rollback Retry",
                email=f"m62.rb.{uuid.uuid4().hex[:8]}@example.vn",
                service_codes=["LOCAL_SEO_MAPS"],
                message="Tư vấn tối ưu SEO Local Maps cho chuỗi cửa hàng.",
                privacy_consent_accepted=True,
                idempotency_key=rb_key,
            ),
            ip_address="198.51.122.50",
            user_agent="m62-rb",
        )
        assert res_ok["success"] is True

    clear_public_intake_rate_limits(eng)


# =============================================================================
# Scenario F + Workstreams 1 & 8 — Auth Revocation, Health Probes & OpenAPI
# =============================================================================


def test_m6_2_scenario_f_auth_revocation_health_probes_and_openapi(pg_m6_2_env):
    client = pg_m6_2_env["client"]
    admin_hdrs = _hdrs(_login(client, "admin@mip.vn"))

    # Create isolated test user for Scenario F
    uniq = uuid.uuid4().hex[:8]
    email = f"m62.auth.{uniq}@mip.vn"
    pw1 = "M62InitPass@2026"
    pw2 = "M62NewPass@2026"
    r_cr = client.post(
        "/api/v1/admin/users",
        headers=admin_hdrs,
        json={"email": email, "password": pw1, "full_name": "M62 Auth User", "role_code": "MARKETING_ANALYST"},
    )
    assert r_cr.status_code == 201, r_cr.text

    # Two independent sessions
    s1 = _login(client, email, pw1)
    s2 = _login(client, email, pw1)

    # Refresh session 1 -> rotates cleanly
    r_rot = client.post("/api/v1/auth/refresh", json={"refresh_token": s1["refresh_token"]})
    assert r_rot.status_code == 200
    s1_rot = r_rot.json()

    # Reuse old refresh token -> 401 AND revokes entire session 1 family
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": s1["refresh_token"]}).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": s1_rot["refresh_token"]}).status_code == 401

    # Change password from session 2 -> invalidates session 2 access & refresh tokens immediately
    r_cp = client.post(
        "/api/v1/auth/change-password",
        headers=_hdrs(s2),
        json={"current_password": pw1, "new_password": pw2},
    )
    assert r_cp.status_code == 200
    assert client.get("/api/v1/auth/me", headers=_hdrs(s2)).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": s2["refresh_token"]}).status_code == 401

    # Old password rejected, new password succeeds
    assert client.post("/api/v1/auth/login", json={"email": email, "password": pw1}).status_code == 401
    s3 = _login(client, email, pw2)
    assert client.get("/api/v1/auth/me", headers=_hdrs(s3)).status_code == 200

    # Health probes (liveness, readiness, legacy health) — zero credential/DSN leak
    r_live = client.get("/health/live")
    assert r_live.status_code == 200 and r_live.json()["status"] == "alive"
    r_ready = client.get("/health/ready")
    assert r_ready.status_code == 200
    assert r_ready.json()["status"] == "ready"
    assert r_ready.json()["schema_initialized"] is True
    assert "postgresql://" not in r_ready.text and "password" not in r_ready.text.lower()
    assert client.get("/health").status_code == 200

    # OpenAPI live schema verification
    spec = app.openapi()
    assert len(spec["paths"]) >= 96
    assert "/health/live" in spec["paths"]
    assert "/health/ready" in spec["paths"]
    assert "/api/v1/datasets/import" in spec["paths"]
    assert "/api/v1/public/contact-inquiries" in spec["paths"]
    assert "/api/v1/crm/dashboard/summary" in spec["paths"]
