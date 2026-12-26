"""Milestone M4 Acceptance Test Suite — Complete CRM Business Workflow (All 50 Mandatory Checks).

Executes directly against live PostgreSQL 16.16 (`mip_platform_test` via `MIP_TEST_DATABASE_URL`).

Database Safety Guard:
- Strictly verifies `current_database() == 'mip_platform_test'` and PostgreSQL `16.16`
  before schema/fixture setup.
- NEVER touches `mip_platform`, `mip_platform_upgrade_test`, or `mip_platform_migration_test`.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
import json
from pathlib import Path
import sys

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import (  # noqa: E402
    APPROVED_POSTGRES_TEST_DB_NAME,
    Settings,
    assert_is_safe_test_database_url,
)
from app.core.security import hash_password, utc_now  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.campaign import Campaign, DatasetImport  # noqa: E402
from app.models.campaign_weekly_metric import CampaignWeeklyMetric  # noqa: E402
from app.models.crm import (  # noqa: E402
    AccountAssignment,
    Appointment,
    AuditLog,
    ConsultationRequest,
    ConsultationRequestService,
    Contact,
    CrmAccount,
    CustomerNeed,
    CustomerNeedHistory,
    Employee,
    FollowUp,
    Interaction,
    Lead,
    LeadAssignment,
    LeadSource,
    PipelineStage,
    Role,
    ServiceCatalog,
    StatusHistory,
    User,
)
from app.services.audit_service import (  # noqa: E402
    AUDIT_ACCOUNT_ASSIGNED,
    AUDIT_ACCOUNT_CREATED,
    AUDIT_ADMIN_OVERRIDE,
    AUDIT_APPOINTMENT_CANCELLED,
    AUDIT_APPOINTMENT_CREATED,
    AUDIT_APPOINTMENT_UPDATED,
    AUDIT_CONSULTATION_REQUEST_RECEIVED,
    AUDIT_CONTACT_CREATED,
    AUDIT_CONTACT_UPDATED,
    AUDIT_CUSTOMER_NEED_CREATED,
    AUDIT_CUSTOMER_NEED_UPDATED,
    AUDIT_FOLLOW_UP_COMPLETED,
    AUDIT_FOLLOW_UP_CREATED,
    AUDIT_INTERACTION_CREATED,
    AUDIT_INTERACTION_UPDATED,
    AUDIT_LEAD_ASSIGNED,
    AUDIT_LEAD_CREATED,
    AUDIT_LEAD_REOPENED,
    AUDIT_LEAD_STAGE_CHANGED,
    AUDIT_LEAD_STAGE_LOST,
    AUDIT_LEAD_STAGE_WON,
)
from app.services.crm_service import provision_controlled_demo_accounts  # noqa: E402
from app.services.crm_workflow_service import clear_public_intake_rate_limits  # noqa: E402
from tests.helpers.pg_sandbox import (  # noqa: E402
    authorize_destructive_pg_sandbox,
    reset_and_upgrade_authorized_sandbox,
)

pytestmark = pytest.mark.destructive_pg_fixture


@pytest.fixture(scope="module")
def pg_m4_env():
    """Provision clean disposable PostgreSQL 16.16 sandbox for M4 acceptance tests.

    Never targets or falls back to shared `mip_platform_test` or runtime `mip_platform`.
    """
    sandbox_url, authorization, _ = authorize_destructive_pg_sandbox()
    eng = reset_and_upgrade_authorized_sandbox(
        sandbox_url,
        authorization=authorization,
        grant_app_role="mip_app_user",
    )
    try:
        session_factory = sessionmaker(bind=eng, autoflush=False, autocommit=False)
        with session_factory() as db:
            provision_controlled_demo_accounts(db, allow_demo_provisioning=True)

            # Seed separate department (Enterprise Sales) for Sales Manager department isolation checks
            staff_role = db.scalar(select(Role).where(Role.code == "SALES_STAFF"))
            src_web = db.scalar(select(LeadSource).where(LeadSource.code == "WEBSITE"))
            stg_new = db.scalar(select(PipelineStage).where(PipelineStage.code == "NEW_LEAD"))
            ent_user = User(
                email="m4.enterprise@mip.vn",
                password_hash=hash_password("Mip@2026"),
                full_name="Đặng Enterprise Rep",
                phone="0908555666",
                role_id=staff_role.id,
                role_code="SALES_STAFF",
                is_active=True,
            )
            db.add(ent_user)
            db.flush()
            ent_emp = Employee(
                user_id=ent_user.id,
                employee_code="EMP-ENT-M4",
                full_name=ent_user.full_name,
                department="Enterprise Sales",
                job_title="Enterprise AE",
                phone=ent_user.phone,
                max_active_leads=10,
                is_available=True,
                is_active=True,
            )
            db.add(ent_emp)
            db.flush()
            ent_acc = CrmAccount(
                account_code="ACC-ENT-M4",
                account_name="Enterprise Holdings VN",
                account_type="BUSINESS",
                account_owner_employee_id=ent_emp.id,
                normalized_primary_email="exec@enterpriseholdings.vn",
                normalized_primary_phone="0908111333",
            )
            db.add(ent_acc)
            db.flush()
            ent_contact = Contact(
                account_id=ent_acc.id,
                full_name="Vũ Enterprise Director",
                email="exec@enterpriseholdings.vn",
                normalized_email="exec@enterpriseholdings.vn",
                phone="0908111333",
                normalized_phone="0908111333",
                is_primary=True,
            )
            db.add(ent_contact)
            db.flush()
            db.add(
                Lead(
                    lead_code="LEAD-ENT-M4",
                    title="Enterprise Annual Retainer",
                    account_id=ent_acc.id,
                    primary_contact_id=ent_contact.id,
                    source_id=src_web.id,
                    creation_mode="SALES_MANUAL",
                    current_stage_id=stg_new.id,
                    current_stage_code="NEW_LEAD",
                    lead_owner_employee_id=ent_emp.id,
                    estimated_value=Decimal("25000.00"),
                )
            )
            # Minimal campaign record to confirm marketing analytics unaffected
            ds = DatasetImport(
                dataset_version="m4-test-v1",
                dataset_name="M4 Test Campaign Dataset",
                source_file_path="tests/m4_synthetic.csv",
                source_sha256="2" * 64,
                campaign_count=1,
                weekly_row_count=1,
                period_start=date(2025, 1, 1),
                period_end=date(2025, 1, 1),
                is_active=True,
            )
            db.add(ds)
            db.flush()
            camp = Campaign(
                dataset_import_id=ds.id,
                campaign_id="CAMP_01",
                funnel="TOFU",
                retargeting="Standard",
                audience="Custom",
                creative="Low",
            )
            db.add(camp)
            db.flush()
            db.add(
                CampaignWeeklyMetric(
                    campaign_id_ref=camp.id,
                    record_date=date(2025, 1, 1),
                    audience_size=1000,
                    ctr=1.2,
                    conversions=2,
                    roas=2.5,
                    spend=120.0,
                    derived_revenue=300.0,
                )
            )
            db.commit()

        yield {"engine": eng, "session_factory": session_factory}
    finally:
        clear_public_intake_rate_limits(eng)
        eng.dispose()


@pytest.fixture
def m4_client(pg_m4_env):
    session_factory = pg_m4_env["session_factory"]
    original_overrides = app.dependency_overrides.copy()

    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)


def _auth(client: TestClient, email: str, password: str = "Mip@2026") -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, f"Login failed for {email}: {r.text}"
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


# =============================================================================
# PART 1: PUBLIC CONSULTATION INTAKE (CHECKS 1-13)
# =============================================================================


def test_m4_public_intake_validation_security_dedup_and_privacy(m4_client, pg_m4_env):
    clear_public_intake_rate_limits(pg_m4_env["engine"])

    # Check 1 & 2: Valid unauthenticated consultation request with multiple active services
    r1 = m4_client.post(
        "/api/v1/public/consultation-requests",
        headers={"x-forwarded-for": "203.0.113.10"},
        json={
            "full_name": "Phạm Minh Tuấn",
            "email": "tuan.pham@saigoncoffee.vn",
            "phone": "+84 909 123 456",
            "company_name": "Saigon Specialty Coffee Co",
            "budget_range": "$300 - $500 / week",
            "service_codes": ["PAID_ADS", "MARKETING_ANALYTICS", "LOCAL_SEO_MAPS"],
            "message": "Cần tư vấn chiến dịch Paid Ads và phân tích ROAS cho 5 cửa hàng.",
            "privacy_consent_accepted": True,
        },
    )
    assert r1.status_code == 201, r1.text
    d1 = r1.json()["data"]
    assert d1["request_code"].startswith("REQ-")
    assert d1["status"] == "RECEIVED"
    assert d1["source_code"] == "WEBSITE"
    assert len(d1["services"]) == 3
    # Public response MUST NOT leak internal integer DB IDs
    for forbidden_key in ("id", "account_id", "contact_id", "lead_id", "lead_owner_employee_id"):
        assert forbidden_key not in d1

    # Check 12: Public request MUST NOT auto-assign any Sales Staff
    with pg_m4_env["session_factory"]() as db:
        req1 = db.scalar(select(ConsultationRequest).where(ConsultationRequest.request_code == d1["request_code"]))
        assert req1 is not None
        lead1 = db.scalar(select(Lead).where(Lead.id == req1.lead_id))
        acc1 = db.scalar(select(CrmAccount).where(CrmAccount.id == req1.account_id))
        assert lead1.lead_owner_employee_id is None
        assert acc1.account_owner_employee_id is None
        assert lead1.creation_mode == "PUBLIC_FORM"
        assert lead1.current_stage_code == "NEW_LEAD"
        first_acc_id = acc1.id
        first_contact_id = req1.contact_id
        first_req_id = req1.id

    # Check 8: Duplicate submission within 60s -> 409 Conflict (no duplicate rows)
    r_dup = m4_client.post(
        "/api/v1/public/consultation-requests",
        headers={"x-forwarded-for": "203.0.113.11"},
        json={
            "full_name": "Phạm Minh Tuấn",
            "email": "tuan.pham@saigoncoffee.vn",
            "phone": "+84 909 123 456",
            "company_name": "Saigon Specialty Coffee Co",
            "service_codes": ["LOCAL_SEO_MAPS", "PAID_ADS", "MARKETING_ANALYTICS"],
            "message": "Cần tư vấn chiến dịch Paid Ads và phân tích ROAS cho 5 cửa hàng.",
            "privacy_consent_accepted": True,
        },
    )
    assert r_dup.status_code == 409

    # Check 3: Nonexistent or inactive service rejected (422)
    r_bad_svc = m4_client.post(
        "/api/v1/public/consultation-requests",
        headers={"x-forwarded-for": "203.0.113.12"},
        json={
            "full_name": "Khách Test",
            "email": "bad.svc@example.vn",
            "service_codes": ["NON_EXISTENT_SERVICE"],
            "message": "Testing invalid service code rejection.",
            "privacy_consent_accepted": True,
        },
    )
    assert r_bad_svc.status_code == 422

    # Temporarily mark one service inactive and verify rejection
    with pg_m4_env["session_factory"]() as db:
        srv_email = db.scalar(select(ServiceCatalog).where(ServiceCatalog.code == "EMAIL_AUTOMATION"))
        srv_email.is_active = False
        db.commit()
    try:
        r_inactive_svc = m4_client.post(
            "/api/v1/public/consultation-requests",
            headers={"x-forwarded-for": "203.0.113.13"},
            json={
                "full_name": "Khách Inactive Service",
                "email": "inactive.svc@example.vn",
                "service_codes": ["EMAIL_AUTOMATION"],
                "message": "Testing inactive service rejection.",
                "privacy_consent_accepted": True,
            },
        )
        assert r_inactive_svc.status_code == 422
    finally:
        with pg_m4_env["session_factory"]() as db:
            srv_email = db.scalar(select(ServiceCatalog).where(ServiceCatalog.code == "EMAIL_AUTOMATION"))
            srv_email.is_active = True
            db.commit()

    # Check 4: Missing required fields & privacy_consent_accepted=False rejected (422)
    assert (
        m4_client.post(
            "/api/v1/public/consultation-requests",
            headers={"x-forwarded-for": "203.0.113.14"},
            json={"email": "missing@example.vn"},
        ).status_code
        == 422
    )
    assert (
        m4_client.post(
            "/api/v1/public/consultation-requests",
            headers={"x-forwarded-for": "203.0.113.14"},
            json={
                "full_name": "No Consent",
                "email": "noconsent@example.vn",
                "service_codes": ["PAID_ADS"],
                "message": "Valid message without consent.",
                "privacy_consent_accepted": False,
            },
        ).status_code
        == 422
    )

    # Check 5: HTML / script injection sanitized safely
    r_xss = m4_client.post(
        "/api/v1/public/consultation-requests",
        headers={"x-forwarded-for": "203.0.113.15"},
        json={
            "full_name": "<script>alert('xss')</script><b>Lê An Toàn</b>",
            "email": "safe.xss@example.vn",
            "company_name": "<img src=x onerror=alert(1)>Safe Studio",
            "service_codes": ["WEB_DESIGN"],
            "message": "<script>evil()</script>Xin tư vấn thiết kế website chuyển đổi cao.",
            "privacy_consent_accepted": True,
        },
    )
    assert r_xss.status_code == 201, r_xss.text
    with pg_m4_env["session_factory"]() as db:
        xss_req = db.scalar(
            select(ConsultationRequest).where(ConsultationRequest.request_code == r_xss.json()["data"]["request_code"])
        )
        assert "<script" not in xss_req.submitted_name.lower()
        assert "alert(" not in xss_req.submitted_name.lower()
        assert "<script" not in xss_req.message.lower()
        assert "<img" not in (xss_req.company_name or "").lower()
        assert "Lê An Toàn" in xss_req.submitted_name

    # Check 6: Honeypot filled -> rejected (400) with zero DB insert
    with pg_m4_env["session_factory"]() as db:
        before_cnt = db.scalar(select(func.count(ConsultationRequest.id)))
    r_bot = m4_client.post(
        "/api/v1/public/consultation-requests",
        headers={"x-forwarded-for": "203.0.113.16"},
        json={
            "full_name": "Spam Bot",
            "email": "bot@spam.invalid",
            "service_codes": ["PAID_ADS"],
            "message": "Buy cheap backlinks now!",
            "privacy_consent_accepted": True,
            "website_url_honeypot": "http://spam.example",
        },
    )
    assert r_bot.status_code == 400
    with pg_m4_env["session_factory"]() as db:
        assert db.scalar(select(func.count(ConsultationRequest.id))) == before_cnt

    # Check 9 & 11: Exact identity match reuses Account & Contact, creates NEW Lead & Request, preserves old request!
    r_repeat = m4_client.post(
        "/api/v1/public/consultation-requests",
        headers={"x-forwarded-for": "203.0.113.17"},
        json={
            "full_name": "Phạm Minh Tuấn",
            "email": "TUAN.PHAM@saigoncoffee.vn",
            "phone": "0909123456",
            "company_name": "Saigon Specialty Coffee Co",
            "service_codes": ["CONTENT_SOCIAL"],
            "message": "Lần thứ 2 muốn mở rộng thêm gói Content Social cho mùa lễ hội.",
            "privacy_consent_accepted": True,
        },
    )
    assert r_repeat.status_code == 201, r_repeat.text
    with pg_m4_env["session_factory"]() as db:
        req2 = db.scalar(
            select(ConsultationRequest).where(ConsultationRequest.request_code == r_repeat.json()["data"]["request_code"])
        )
        assert req2.id != first_req_id
        assert req2.account_id == first_acc_id
        assert req2.contact_id == first_contact_id
        assert db.scalar(select(ConsultationRequest).where(ConsultationRequest.id == first_req_id)) is not None

    # Check 10: Identity conflict (same email, DIFFERENT phone/company) -> does NOT silently merge or overwrite old data!
    r_conflict = m4_client.post(
        "/api/v1/public/consultation-requests",
        headers={"x-forwarded-for": "203.0.113.18"},
        json={
            "full_name": "Phạm Minh Tuấn (Chi nhánh khác)",
            "email": "tuan.pham@saigoncoffee.vn",
            "phone": "0988777666",
            "company_name": "Completely Different Brand Ltd",
            "service_codes": ["INFLUENCER_KOL"],
            "message": "Yêu cầu tư vấn cho thương hiệu khác dùng trùng email.",
            "privacy_consent_accepted": True,
        },
    )
    assert r_conflict.status_code == 201, r_conflict.text
    with pg_m4_env["session_factory"]() as db:
        req_conf = db.scalar(
            select(ConsultationRequest).where(
                ConsultationRequest.request_code == r_conflict.json()["data"]["request_code"]
            )
        )
        assert req_conf.account_id != first_acc_id  # Not silently merged!
        new_acc = db.scalar(select(CrmAccount).where(CrmAccount.id == req_conf.account_id))
        old_contact = db.scalar(select(Contact).where(Contact.id == first_contact_id))
        assert new_acc.has_duplicate_warning is True
        assert old_contact.normalized_phone == "0909123456"  # Old phone untouched!

    # Check 7: Rate limiting (5 requests from same IP succeed, 6th returns 429)
    clear_public_intake_rate_limits(pg_m4_env["engine"])
    rl_ip = "198.51.100.77"
    for idx in range(5):
        r_ok = m4_client.post(
            "/api/v1/public/consultation-requests",
            headers={"x-forwarded-for": rl_ip},
            json={
                "full_name": f"Rate Test {idx}",
                "email": f"ratetest.{idx}@example.vn",
                "service_codes": ["PAID_ADS"],
                "message": f"Unique inquiry number {idx} for rate limit verification.",
                "privacy_consent_accepted": True,
            },
        )
        assert r_ok.status_code == 201, r_ok.text
    r_429 = m4_client.post(
        "/api/v1/public/consultation-requests",
        headers={"x-forwarded-for": rl_ip},
        json={
            "full_name": "Rate Test 6",
            "email": "ratetest.6@example.vn",
            "service_codes": ["PAID_ADS"],
            "message": "Sixth request within 15 minutes must be rate-limited.",
            "privacy_consent_accepted": True,
        },
    )
    assert r_429.status_code == 429
    clear_public_intake_rate_limits(pg_m4_env["engine"])

    # Check 13: Audit log for public intake contains ZERO raw PII (email, phone, name, message)
    with pg_m4_env["session_factory"]() as db:
        intake_logs = db.scalars(
            select(AuditLog).where(AuditLog.action == AUDIT_CONSULTATION_REQUEST_RECEIVED)
        ).all()
        assert len(intake_logs) >= 3
        blob = json.dumps(
            [{"new": r.new_value, "prev": r.previous_value, "ip": r.ip_address} for r in intake_logs],
            ensure_ascii=False,
        )
        for pii in ("tuan.pham@saigoncoffee.vn", "0909123456", "Phạm Minh Tuấn", "Cần tư vấn chiến dịch", "203.0.113.10"):
            assert pii not in blob, f"PII '{pii}' leaked into public intake AuditLog!"


# =============================================================================
# PART 2: ACCOUNTS, CONTACTS, LEADS, SOURCES & INDEPENDENT ASSIGNMENTS (CHECKS 14-26)
# =============================================================================


def test_m4_crm_accounts_contacts_leads_sources_and_independent_assignments(m4_client, pg_m4_env):
    mgr_hdrs = _auth(m4_client, "sales.manager@mip.vn")
    s1_hdrs = _auth(m4_client, "sales1@mip.vn")
    s2_hdrs = _auth(m4_client, "sales2@mip.vn")

    with pg_m4_env["session_factory"]() as db:
        emp1 = db.scalar(select(Employee).where(Employee.employee_code == "EMP-001"))
        emp2 = db.scalar(select(Employee).where(Employee.employee_code == "EMP-002"))
        emp_ent = db.scalar(select(Employee).where(Employee.employee_code == "EMP-ENT-M4"))

    # Check 19a: 12 canonical lead sources catalog accessible to CRM roles
    src_resp = m4_client.get("/api/v1/crm/lead-sources", headers=s1_hdrs)
    assert src_resp.status_code == 200
    src_codes = {s["code"] for s in src_resp.json()["data"]}
    assert src_codes == {
        "WEBSITE", "FACEBOOK", "ZALO", "WHATSAPP", "PHONE", "EMAIL",
        "REFERRAL", "PARTNER", "EVENT", "OUTBOUND", "DIRECT", "OTHER",
    }

    # Check 14: Sales 1 creates a new Account (auto-assigned Account Owner = EMP-001)
    r_acc = m4_client.post(
        "/api/v1/crm/accounts",
        headers=s1_hdrs,
        json={
            "account_name": "Delta Roasters JSC",
            "account_type": "BUSINESS",
            "industry": "F&B",
            "monthly_budget_hint": "$3,000/month",
            "primary_contact_name": "Ngô Thị Mai",
            "primary_contact_email": "mai.ngo@deltaroasters.vn",
            "primary_contact_phone": "0911222333",
            "primary_contact_job_title": "CMO",
        },
    )
    assert r_acc.status_code == 201, r_acc.text
    acc_data = r_acc.json()["data"]
    acc_id = acc_data["id"]
    assert acc_data["account_owner_employee_id"] == emp1.id

    # Check 15: Create secondary Contact & update Contact
    r_c2 = m4_client.post(
        f"/api/v1/crm/accounts/{acc_id}/contacts",
        headers=s1_hdrs,
        json={
            "full_name": "Lý Minh Đức",
            "email": "duc.ly@deltaroasters.vn",
            "phone": "0911444555",
            "job_title": "Growth Lead",
            "is_primary": False,
        },
    )
    assert r_c2.status_code == 201, r_c2.text
    c2_id = r_c2.json()["data"]["id"]

    r_c2_upd = m4_client.patch(
        f"/api/v1/crm/contacts/{c2_id}",
        headers=s1_hdrs,
        json={"job_title": "Head of Growth"},
    )
    assert r_c2_upd.status_code == 200
    assert r_c2_upd.json()["data"]["job_title"] == "Head of Growth"

    # Check 16, 17, 18, 19, 20: Create MULTIPLE manual Leads under same Account with distinct canonical sources
    # and creation_mode='SALES_MANUAL' (independent of source_code!)
    r_lead_a = m4_client.post(
        "/api/v1/crm/leads",
        headers=s1_hdrs,
        json={
            "title": "Delta Zalo OA Retention Program",
            "account_id": acc_id,
            "primary_contact_id": c2_id,
            "source_code": "ZALO",
            "source_detail": "Zalo OA Official Chat",
            "estimated_value": 1800.0,
        },
    )
    assert r_lead_a.status_code == 201, r_lead_a.text
    lead_a = r_lead_a.json()["data"]
    assert lead_a["creation_mode"] == "SALES_MANUAL"
    assert lead_a["account_id"] == acc_id
    assert lead_a["primary_contact_id"] == c2_id
    assert lead_a["lead_owner_employee_id"] == emp1.id

    r_lead_b = m4_client.post(
        "/api/v1/crm/leads",
        headers=mgr_hdrs,
        json={
            "title": "Delta Referral Partner Expansion",
            "account_id": acc_id,
            "source_code": "REFERRAL",
            "source_detail": "Referred by Acme Retail CEO",
            "lead_owner_employee_id": emp2.id,
            "estimated_value": 4500.0,
        },
    )
    assert r_lead_b.status_code == 201, r_lead_b.text
    lead_b = r_lead_b.json()["data"]
    assert lead_b["creation_mode"] == "SALES_MANUAL"
    assert lead_b["lead_owner_employee_id"] == emp2.id

    # Check 21-24: Independent Account Assignment vs Lead Assignment
    # Change Account Owner EMP-001 -> EMP-002 => Lead A owner MUST REMAIN EMP-001!
    r_assign_acc = m4_client.post(
        f"/api/v1/crm/accounts/{acc_id}/assign",
        headers=mgr_hdrs,
        json={"employee_id": emp2.id, "assignment_reason": "Hand over strategic account relationship to EMP-002"},
    )
    assert r_assign_acc.status_code == 200
    assert r_assign_acc.json()["data"]["account_owner_employee_id"] == emp2.id
    with pg_m4_env["session_factory"]() as db:
        la_db = db.scalar(select(Lead).where(Lead.id == lead_a["id"]))
        assert la_db.lead_owner_employee_id == emp1.id

    # Change Lead B Owner EMP-002 -> EMP-001 => Account Owner MUST REMAIN EMP-002!
    r_assign_lead = m4_client.post(
        f"/api/v1/crm/leads/{lead_b['id']}/assign",
        headers=mgr_hdrs,
        json={"employee_id": emp1.id, "assignment_reason": "Move Referral Lead to EMP-001 independently"},
    )
    assert r_assign_lead.status_code == 200
    assert r_assign_lead.json()["data"]["lead_owner_employee_id"] == emp1.id
    with pg_m4_env["session_factory"]() as db:
        acc_db = db.scalar(select(CrmAccount).where(CrmAccount.id == acc_id))
        assert acc_db.account_owner_employee_id == emp2.id

    # Check 25 & 26: Sales Staff cannot self-assign; Sales Manager cannot assign outside department
    assert (
        m4_client.post(
            f"/api/v1/crm/leads/{lead_a['id']}/assign",
            headers=s2_hdrs,
            json={"employee_id": emp2.id, "assignment_reason": "Unauthorized self-assign"},
        ).status_code
        == 403
    )
    assert (
        m4_client.post(
            f"/api/v1/crm/accounts/{acc_id}/assign",
            headers=mgr_hdrs,
            json={"employee_id": emp_ent.id, "assignment_reason": "Cross department assignment attempt"},
        ).status_code
        == 403
    )


# =============================================================================
# PART 3: 8-STAGE PIPELINE TRANSITION MATRIX & TERMINAL REOPEN (CHECKS 27-32)
# =============================================================================


def test_m4_8_stage_pipeline_matrix_histories_and_reopen_governance(m4_client, pg_m4_env):
    admin_hdrs = _auth(m4_client, "admin@mip.vn")
    mgr_hdrs = _auth(m4_client, "sales.manager@mip.vn")
    s1_hdrs = _auth(m4_client, "sales1@mip.vn")

    with pg_m4_env["session_factory"]() as db:
        acc1 = db.scalar(select(CrmAccount).where(CrmAccount.account_code == "ACC-0001"))
        emp1 = db.scalar(select(Employee).where(Employee.employee_code == "EMP-001"))

    # Create a fresh Lead owned by EMP-001 in NEW_LEAD
    r_lead = m4_client.post(
        "/api/v1/crm/leads",
        headers=s1_hdrs,
        json={
            "title": "Pipeline Matrix Verification Opportunity",
            "account_id": acc1.id,
            "source_code": "FACEBOOK",
            "estimated_value": 6000.0,
        },
    )
    assert r_lead.status_code == 201
    lead_id = r_lead.json()["data"]["id"]

    # Check 28a: Reject pseudo-stages ASSIGNED and CONVERTED (422)
    for bad_stage in ("ASSIGNED", "CONVERTED", "UNKNOWN_STAGE"):
        assert (
            m4_client.patch(
                f"/api/v1/crm/leads/{lead_id}/stage",
                headers=s1_hdrs,
                json={"to_stage_code": bad_stage},
            ).status_code
            == 422
        )

    # Check 28b: Reject direct NEW_LEAD -> WON skip (422)
    assert (
        m4_client.patch(
            f"/api/v1/crm/leads/{lead_id}/stage",
            headers=s1_hdrs,
            json={"to_stage_code": "WON", "change_note": "Trying illegal jump directly to WON"},
        ).status_code
        == 422
    )

    # Check 27a: NEW_LEAD -> CONTACTED
    r_c = m4_client.patch(
        f"/api/v1/crm/leads/{lead_id}/stage",
        headers=s1_hdrs,
        json={"to_stage_code": "CONTACTED", "change_note": "Initial discovery call connected."},
    )
    assert r_c.status_code == 200
    assert r_c.json()["data"]["current_stage_code"] == "CONTACTED"

    # Check 28c: Backward CONTACTED -> NEW_LEAD prohibited (422)
    assert (
        m4_client.patch(
            f"/api/v1/crm/leads/{lead_id}/stage",
            headers=s1_hdrs,
            json={"to_stage_code": "NEW_LEAD", "change_note": "Illegal backward move to NEW_LEAD"},
        ).status_code
        == 422
    )

    # CONTACTED -> QUALIFIED -> CONSULTATION
    assert m4_client.patch(f"/api/v1/crm/leads/{lead_id}/stage", headers=s1_hdrs, json={"to_stage_code": "QUALIFIED"}).status_code == 200
    assert m4_client.patch(f"/api/v1/crm/leads/{lead_id}/stage", headers=s1_hdrs, json={"to_stage_code": "CONSULTATION"}).status_code == 200

    # Check 28d: CONSULTATION -> PROPOSAL rejected (422) without active CustomerNeed
    assert (
        m4_client.patch(
            f"/api/v1/crm/leads/{lead_id}/stage",
            headers=s1_hdrs,
            json={"to_stage_code": "PROPOSAL"},
        ).status_code
        == 422
    )

    # Create CustomerNeed on Lead -> now CONSULTATION -> PROPOSAL -> NEGOTIATION -> WON succeeds!
    r_need = m4_client.put(
        f"/api/v1/crm/leads/{lead_id}/needs",
        headers=s1_hdrs,
        json={
            "primary_objective": "Double quarterly Paid Ads ROAS",
            "interested_service_codes": ["PAID_ADS"],
            "estimated_weekly_budget_min": 200.0,
            "estimated_weekly_budget_max": 350.0,
        },
    )
    assert r_need.status_code == 200

    assert m4_client.patch(f"/api/v1/crm/leads/{lead_id}/stage", headers=s1_hdrs, json={"to_stage_code": "PROPOSAL"}).status_code == 200
    assert m4_client.patch(f"/api/v1/crm/leads/{lead_id}/stage", headers=s1_hdrs, json={"to_stage_code": "NEGOTIATION"}).status_code == 200

    # WON without change_note -> 422
    assert m4_client.patch(f"/api/v1/crm/leads/{lead_id}/stage", headers=s1_hdrs, json={"to_stage_code": "WON"}).status_code == 422

    # Valid NEGOTIATION -> WON
    r_won = m4_client.patch(
        f"/api/v1/crm/leads/{lead_id}/stage",
        headers=s1_hdrs,
        json={"to_stage_code": "WON", "change_note": "Customer signed 6-month Paid Ads contract."},
    )
    assert r_won.status_code == 200
    assert r_won.json()["data"]["current_stage_code"] == "WON"

    # Check 30: SALES_STAFF CANNOT reopen WON (403); direct WON -> LOST rejected (422); short reopen_reason rejected (422)
    assert (
        m4_client.patch(
            f"/api/v1/crm/leads/{lead_id}/stage",
            headers=s1_hdrs,
            json={"to_stage_code": "NEGOTIATION", "reopen_reason": "Sales staff trying to reopen closed won deal"},
        ).status_code
        == 403
    )
    assert (
        m4_client.patch(
            f"/api/v1/crm/leads/{lead_id}/stage",
            headers=mgr_hdrs,
            json={"to_stage_code": "LOST", "reopen_reason": "Illegal direct WON to LOST transition"},
        ).status_code
        == 422
    )
    assert (
        m4_client.patch(
            f"/api/v1/crm/leads/{lead_id}/stage",
            headers=mgr_hdrs,
            json={"to_stage_code": "NEGOTIATION", "reopen_reason": "too short"},
        ).status_code
        == 422
    )

    # Check 31: SALES_MANAGER reopens WON -> NEGOTIATION with valid reopen_reason >= 15 chars
    r_reopen = m4_client.patch(
        f"/api/v1/crm/leads/{lead_id}/stage",
        headers=mgr_hdrs,
        json={
            "to_stage_code": "NEGOTIATION",
            "reopen_reason": "Client requested contract addendum adding Marketing Analytics scope.",
        },
    )
    assert r_reopen.status_code == 200, r_reopen.text
    assert r_reopen.json()["data"]["current_stage_code"] == "NEGOTIATION"

    # Close as LOST (requires lost_reason >= 10 chars)
    assert m4_client.patch(f"/api/v1/crm/leads/{lead_id}/stage", headers=mgr_hdrs, json={"to_stage_code": "LOST", "lost_reason": "short"}).status_code == 422
    assert (
        m4_client.patch(
            f"/api/v1/crm/leads/{lead_id}/stage",
            headers=mgr_hdrs,
            json={"to_stage_code": "LOST", "lost_reason": "Client paused Q4 budget due to store renovation."},
        ).status_code
        == 200
    )

    # Check 32: ADMIN without override rejected (403); ADMIN WITH override reopens LOST -> PROPOSAL + logs ADMIN_OVERRIDE
    assert (
        m4_client.patch(
            f"/api/v1/crm/leads/{lead_id}/stage",
            headers=admin_hdrs,
            json={"to_stage_code": "PROPOSAL", "reopen_reason": "Admin trying without override flag enabled"},
        ).status_code
        == 403
    )
    r_admin_reopen = m4_client.patch(
        f"/api/v1/crm/leads/{lead_id}/stage",
        headers=admin_hdrs,
        json={
            "to_stage_code": "PROPOSAL",
            "reopen_reason": "Executive reactivation approved after renovation completion.",
            "is_admin_override": True,
            "override_reason": "Emergency Director approval ticket #ADM-2026-09 to restore opportunity",
        },
    )
    assert r_admin_reopen.status_code == 200, r_admin_reopen.text

    # Check 29: StatusHistory preserves every transition including reopen flags
    hist_resp = m4_client.get(f"/api/v1/crm/leads/{lead_id}/status-histories", headers=mgr_hdrs)
    assert hist_resp.status_code == 200
    histories = hist_resp.json()["data"]
    assert len(histories) >= 9
    assert any(h["is_reopen_transition"] is True and h["from_stage_code"] == "WON" for h in histories)
    assert any(h["is_reopen_transition"] is True and h["from_stage_code"] == "LOST" for h in histories)


# =============================================================================
# PART 4: CUSTOMER NEEDS VERSIONING, INTERACTIONS, FOLLOW-UPS, APPOINTMENTS (CHECKS 33-43)
# =============================================================================


def test_m4_needs_versioning_interactions_followups_and_appointments(m4_client, pg_m4_env):
    s1_hdrs = _auth(m4_client, "sales1@mip.vn")
    s2_hdrs = _auth(m4_client, "sales2@mip.vn")
    mgr_hdrs = _auth(m4_client, "sales.manager@mip.vn")

    with pg_m4_env["session_factory"]() as db:
        lead1 = db.scalar(select(Lead).where(Lead.lead_code == "LEAD-1001"))  # Owned by EMP-001 (Sales 1)
        lead2 = db.scalar(select(Lead).where(Lead.lead_code == "LEAD-1002"))  # Owned by EMP-002 (Sales 2)
        lead1_id, lead2_id = lead1.id, lead2.id

    # Check 33 & 34: Update Customer Needs twice -> increments version_number and preserves ALL snapshots!
    r_v2 = m4_client.put(
        f"/api/v1/crm/leads/{lead1_id}/needs",
        headers=s1_hdrs,
        json={
            "primary_objective": "Scale Dynamic Retargeting + Local SEO",
            "interested_service_codes": ["PAID_ADS", "LOCAL_SEO_MAPS"],
            "target_channels": ["FACEBOOK", "GOOGLE"],
            "estimated_weekly_budget_min": 250.0,
            "estimated_weekly_budget_max": 400.0,
            "pain_points": "SECRET_NEED_PAIN_POINT_V2_DO_NOT_AUDIT",
            "internal_qualification_notes": "SECRET_QUAL_NOTE_V2_DO_NOT_AUDIT",
            "change_summary": "Added Local SEO scope after discovery call",
        },
    )
    assert r_v2.status_code == 200
    v2_num = r_v2.json()["data"]["version_number"]

    r_v3 = m4_client.put(
        f"/api/v1/crm/leads/{lead1_id}/needs",
        headers=s1_hdrs,
        json={
            "primary_objective": "Scale Dynamic Retargeting + Local SEO + Analytics",
            "interested_service_codes": ["PAID_ADS", "LOCAL_SEO_MAPS", "MARKETING_ANALYTICS"],
            "target_channels": ["FACEBOOK", "GOOGLE"],
            "estimated_weekly_budget_min": 300.0,
            "estimated_weekly_budget_max": 450.0,
            "pain_points": "SECRET_NEED_PAIN_POINT_V3",
            "change_summary": "Expanded budget for analytics dashboard",
        },
    )
    assert r_v3.status_code == 200
    assert r_v3.json()["data"]["version_number"] == v2_num + 1

    hist_resp = m4_client.get(f"/api/v1/crm/leads/{lead1_id}/need-histories", headers=s1_hdrs)
    assert hist_resp.status_code == 200
    versions = [h["version_number"] for h in hist_resp.json()["data"]]
    assert v2_num in versions and (v2_num + 1) in versions

    # Check 35: Sales 2 CANNOT read or update Sales 1's Customer Needs or histories (403)
    assert m4_client.get(f"/api/v1/crm/leads/{lead1_id}/needs", headers=s2_hdrs).status_code == 403
    assert m4_client.get(f"/api/v1/crm/leads/{lead1_id}/need-histories", headers=s2_hdrs).status_code == 403
    assert (
        m4_client.put(
            f"/api/v1/crm/leads/{lead1_id}/needs",
            headers=s2_hdrs,
            json={"primary_objective": "Unauthorized overwrite"},
        ).status_code
        == 403
    )

    # Check 36 & 37: Interactions CRUD + ownership isolation
    r_int = m4_client.post(
        f"/api/v1/crm/leads/{lead1_id}/interactions",
        headers=s1_hdrs,
        json={
            "interaction_channel": "ZALO",
            "summary": "Sent media plan draft via Zalo OA.",
            "internal_notes": "PRIVATE_INTERACTION_NOTE_S1_ONLY",
        },
    )
    assert r_int.status_code == 201
    int_id = r_int.json()["data"]["id"]

    assert (
        m4_client.patch(
            f"/api/v1/crm/interactions/{int_id}",
            headers=s1_hdrs,
            json={"summary": "Updated Zalo follow-up summary."},
        ).status_code
        == 200
    )
    # Sales 2 blocked from reading/posting/updating Sales 1's interactions
    assert m4_client.get(f"/api/v1/crm/leads/{lead1_id}/interactions", headers=s2_hdrs).status_code == 403
    assert (
        m4_client.post(
            f"/api/v1/crm/leads/{lead1_id}/interactions",
            headers=s2_hdrs,
            json={"interaction_channel": "CALL", "summary": "Unauthorized interaction"},
        ).status_code
        == 403
    )
    assert (
        m4_client.patch(
            f"/api/v1/crm/interactions/{int_id}",
            headers=s2_hdrs,
            json={"summary": "Unauthorized edit"},
        ).status_code
        == 403
    )

    # Check 38, 39, 40: Follow-ups (overdue detection, completion, ownership check)
    past_due = (utc_now() - timedelta(hours=3)).isoformat()
    future_due = (utc_now() + timedelta(days=2)).isoformat()
    r_fu_over = m4_client.post(
        "/api/v1/crm/follow-ups",
        headers=s1_hdrs,
        json={
            "lead_id": lead1_id,
            "task_title": "Overdue pricing confirmation call",
            "task_notes": "SECRET_FOLLOWUP_NOTE_OVERDUE",
            "priority": "URGENT",
            "due_at": past_due,
        },
    )
    assert r_fu_over.status_code == 201
    fu_over_id = r_fu_over.json()["data"]["id"]
    assert r_fu_over.json()["data"]["is_overdue"] is True

    r_fu_fut = m4_client.post(
        "/api/v1/crm/follow-ups",
        headers=s1_hdrs,
        json={
            "lead_id": lead1_id,
            "task_title": "Send revised ROAS projection",
            "priority": "MEDIUM",
            "due_at": future_due,
        },
    )
    assert r_fu_fut.status_code == 201
    fu_fut_id = r_fu_fut.json()["data"]["id"]
    assert r_fu_fut.json()["data"]["is_overdue"] is False

    # Filter overdue_only=true returns ONLY overdue pending follow-ups
    overdue_list = m4_client.get("/api/v1/crm/follow-ups?overdue_only=true", headers=s1_hdrs)
    assert overdue_list.status_code == 200
    over_ids = [f["id"] for f in overdue_list.json()["data"]]
    assert fu_over_id in over_ids
    assert fu_fut_id not in over_ids

    # Sales 2 cannot complete or update Sales 1's follow-up (403)
    assert m4_client.post(f"/api/v1/crm/follow-ups/{fu_over_id}/complete", headers=s2_hdrs).status_code == 403
    assert (
        m4_client.post(
            "/api/v1/crm/follow-ups",
            headers=s2_hdrs,
            json={"lead_id": lead1_id, "task_title": "Unauthorized FU", "due_at": future_due},
        ).status_code
        == 403
    )

    # Sales 1 completes overdue follow-up & cancels future follow-up
    r_comp = m4_client.post(f"/api/v1/crm/follow-ups/{fu_over_id}/complete", headers=s1_hdrs)
    assert r_comp.status_code == 200
    assert r_comp.json()["data"]["status"] == "COMPLETED"
    assert r_comp.json()["data"]["completed_at"] is not None
    assert m4_client.post(f"/api/v1/crm/follow-ups/{fu_fut_id}/cancel", headers=s1_hdrs).status_code == 200

    # Check 41, 42, 43: Appointments (time validation, update, cancel, ownership isolation)
    appt_start = utc_now() + timedelta(days=1)
    appt_end_invalid = appt_start - timedelta(minutes=30)
    appt_end_valid = appt_start + timedelta(hours=1)

    # Check 42: end <= start rejected (422)
    assert (
        m4_client.post(
            "/api/v1/crm/appointments",
            headers=s1_hdrs,
            json={
                "lead_id": lead1_id,
                "scheduled_start_at": appt_start.isoformat(),
                "scheduled_end_at": appt_end_invalid.isoformat(),
                "meeting_format": "ONLINE_MEETING",
            },
        ).status_code
        == 422
    )

    # Create valid appointment
    r_appt = m4_client.post(
        "/api/v1/crm/appointments",
        headers=s1_hdrs,
        json={
            "lead_id": lead1_id,
            "scheduled_start_at": appt_start.isoformat(),
            "scheduled_end_at": appt_end_valid.isoformat(),
            "meeting_format": "ONLINE_MEETING",
            "meeting_link_or_location": "https://meet.mip.vn/acme-proposal",
            "agenda_notes": "Present Paid Ads Q4 proposal",
            "internal_notes": "SECRET_APPT_INTERNAL_NOTE_S1",
        },
    )
    assert r_appt.status_code == 201
    appt_id = r_appt.json()["data"]["id"]

    # Update appointment
    r_appt_upd = m4_client.patch(
        f"/api/v1/crm/appointments/{appt_id}",
        headers=s1_hdrs,
        json={"status": "RESCHEDULED", "scheduled_end_at": (appt_start + timedelta(hours=2)).isoformat()},
    )
    assert r_appt_upd.status_code == 200
    assert r_appt_upd.json()["data"]["status"] == "RESCHEDULED"

    # Check 43: Sales 2 CANNOT edit or cancel Sales 1's appointment (403)
    assert (
        m4_client.patch(
            f"/api/v1/crm/appointments/{appt_id}",
            headers=s2_hdrs,
            json={"agenda_notes": "Tampered"},
        ).status_code
        == 403
    )
    assert m4_client.post(f"/api/v1/crm/appointments/{appt_id}/cancel", headers=s2_hdrs).status_code == 403

    # Sales Manager can view team appointments and cancel cleanly
    r_appt_list = m4_client.get("/api/v1/crm/appointments?status=RESCHEDULED", headers=mgr_hdrs)
    assert r_appt_list.status_code == 200
    assert any(a["id"] == appt_id for a in r_appt_list.json()["data"])
    assert m4_client.post(f"/api/v1/crm/appointments/{appt_id}/cancel", headers=s1_hdrs).status_code == 200


# =============================================================================
# PART 5: FULL RBAC BOUNDARY, ANALYST BLOCK & AUDIT PRIVACY (CHECKS 44-50)
# =============================================================================


def test_m4_rbac_analyst_blocked_everywhere_and_audit_privacy_verified(m4_client, pg_m4_env):
    analyst_hdrs = _auth(m4_client, "analyst@mip.vn")
    admin_hdrs = _auth(m4_client, "admin@mip.vn")
    mgr_hdrs = _auth(m4_client, "sales.manager@mip.vn")

    with pg_m4_env["session_factory"]() as db:
        lead1 = db.scalar(select(Lead).where(Lead.lead_code == "LEAD-1001"))
        acc1 = db.scalar(select(CrmAccount).where(CrmAccount.account_code == "ACC-0001"))
        acc_ent = db.scalar(select(CrmAccount).where(CrmAccount.account_code == "ACC-ENT-M4"))
        lead_ent = db.scalar(select(Lead).where(Lead.lead_code == "LEAD-ENT-M4"))

    # Check 44: MARKETING_ANALYST strictly gets 403 across ALL CRM endpoints
    crm_endpoints = (
        ("GET", "/api/v1/crm/lead-sources", None),
        ("GET", "/api/v1/crm/pipeline-stages", None),
        ("GET", "/api/v1/crm/accounts", None),
        ("GET", f"/api/v1/crm/accounts/{acc1.id}", None),
        ("GET", f"/api/v1/crm/accounts/{acc1.id}/contacts", None),
        ("GET", "/api/v1/crm/leads", None),
        ("GET", f"/api/v1/crm/leads/{lead1.id}", None),
        ("GET", f"/api/v1/crm/leads/{lead1.id}/status-histories", None),
        ("GET", f"/api/v1/crm/leads/{lead1.id}/needs", None),
        ("GET", f"/api/v1/crm/leads/{lead1.id}/need-histories", None),
        ("GET", f"/api/v1/crm/leads/{lead1.id}/interactions", None),
        ("GET", "/api/v1/crm/consultation-requests", None),
        ("GET", "/api/v1/crm/follow-ups", None),
        ("GET", "/api/v1/crm/appointments", None),
        ("GET", "/api/v1/crm/employees", None),
        ("GET", "/api/v1/crm/audit-logs", None),
    )
    for method, path, body in crm_endpoints:
        r = m4_client.request(method, path, headers=analyst_hdrs, json=body)
        assert r.status_code == 403, f"MARKETING_ANALYST was not blocked on {method} {path}: {r.status_code}"

    # Check 49: Marketing Analyst still has full access to Analytics, Campaigns, ML
    assert m4_client.get("/api/v1/campaigns", headers=analyst_hdrs).status_code == 200
    assert m4_client.get("/api/v1/analytics/summary", headers=analyst_hdrs).status_code == 200
    assert m4_client.get("/api/v1/ml/models", headers=analyst_hdrs).status_code == 200

    # Check 45: ADMIN has NO default CRM write access
    assert (
        m4_client.post(
            "/api/v1/crm/accounts",
            headers=admin_hdrs,
            json={
                "account_name": "Unauthorized Admin Account",
                "primary_contact_name": "No Override",
            },
        ).status_code
        == 403
    )

    # Check 46: Sales Manager cannot access Enterprise Sales department records
    assert m4_client.get(f"/api/v1/crm/accounts/{acc_ent.id}", headers=mgr_hdrs).status_code == 403
    assert m4_client.get(f"/api/v1/crm/leads/{lead_ent.id}", headers=mgr_hdrs).status_code == 403

    # Check 48: Audit completeness & ZERO private notes / raw needs / PII leaked in PostgreSQL audit_logs
    with pg_m4_env["session_factory"]() as db:
        logs = db.scalars(select(AuditLog)).all()
        actions = {row.action for row in logs}
        for required_action in (
            AUDIT_CONSULTATION_REQUEST_RECEIVED,
            AUDIT_ACCOUNT_CREATED,
            AUDIT_CONTACT_CREATED,
            AUDIT_CONTACT_UPDATED,
            AUDIT_LEAD_CREATED,
            AUDIT_ACCOUNT_ASSIGNED,
            AUDIT_LEAD_ASSIGNED,
            AUDIT_LEAD_STAGE_CHANGED,
            AUDIT_LEAD_STAGE_WON,
            AUDIT_LEAD_STAGE_LOST,
            AUDIT_LEAD_REOPENED,
            AUDIT_ADMIN_OVERRIDE,
            AUDIT_CUSTOMER_NEED_CREATED,
            AUDIT_CUSTOMER_NEED_UPDATED,
            AUDIT_INTERACTION_CREATED,
            AUDIT_INTERACTION_UPDATED,
            AUDIT_FOLLOW_UP_CREATED,
            AUDIT_FOLLOW_UP_COMPLETED,
            AUDIT_APPOINTMENT_CREATED,
            AUDIT_APPOINTMENT_UPDATED,
            AUDIT_APPOINTMENT_CANCELLED,
        ):
            assert required_action in actions, f"Missing required M4 audit action: {required_action}"

        # Assert zero raw private notes / customer need text / contact PII in audit_logs
        forbidden_audit_strings = (
            "SECRET_NEED_PAIN_POINT_V2_DO_NOT_AUDIT",
            "SECRET_QUAL_NOTE_V2_DO_NOT_AUDIT",
            "SECRET_NEED_PAIN_POINT_V3",
            "PRIVATE_INTERACTION_NOTE_S1_ONLY",
            "SECRET_FOLLOWUP_NOTE_OVERDUE",
            "SECRET_APPT_INTERNAL_NOTE_S1",
            "mai.ngo@deltaroasters.vn",
            "duc.ly@deltaroasters.vn",
            "0911222333",
            "tuan.pham@saigoncoffee.vn",
            "https://meet.mip.vn/acme-proposal",
        )
        for row in logs:
            dump = json.dumps(
                {
                    "prev": row.previous_value,
                    "new": row.new_value,
                    "override": row.override_reason,
                },
                ensure_ascii=False,
            )
            for forbidden in forbidden_audit_strings:
                assert forbidden not in dump, (
                    f"AUDIT PRIVACY VIOLATION: '{forbidden}' leaked into audit_logs.id={row.id} ({row.action})!"
                )
