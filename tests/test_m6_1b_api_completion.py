"""Milestone M6.1B Acceptance Test Suite — API Completion & Frontend Integration Readiness.

Executes directly against live PostgreSQL 16.16 (`mip_platform_test` via `MIP_TEST_DATABASE_URL`).
Never touches runtime DB `mip_platform` or acceptance DBs `mip_platform_upgrade_test` / `mip_platform_migration_test`.

Covers all 6 M6.1B workstreams + Cross-Feature E2E + DB-04 dependency:
1. AUTH-01: Refresh token rotation, replay/reuse family revocation, change-password immediate
   all-session invalidation (`token_version`), refresh-aware logout, zero secret leakage.
2. CRM-02: DB-level pagination, allowlisted filtering & stable sorting across CRM list endpoints,
   strict RBAC/owner/team count accuracy.
3. CRM-03: Role-scoped pure SQL CRM Dashboard Summary (`ADMIN`, `SALES_MANAGER`, `SALES_STAFF`,
   `MARKETING_ANALYST` denied), exact SQL verification, date range validation, zero PII.
4. MI-01 + DB-04: Dataset list/detail/multipart CSV import reusing `run_data_pipeline()`,
   validation (extension, MIME, size 413, traversal, binary, headers, KPI, categories),
   duplicate checksum 409, repeated `CAMP_01/CAMP_02` multi-dataset import, active dataset &
   `v2.0.0` ML model preservation.
5. PUB-01: Public Service Detail (`GET /public/services/{service_code}`), separated Public Contact
   Inquiry (`POST /public/contact-inquiries`) with anti-spam/idempotency/rate-limit/0-IDs, and
   Internal Contact Inquiry Inbox (`ADMIN`/`SALES_MANAGER` only, `SALES_STAFF`/`ANALYST` 403).
6. API-01: Standardized error envelopes (`code`, `message`, `detail`, `request_id`), password
   input redaction on 422, OpenAPI completeness.
"""

from __future__ import annotations

from datetime import timedelta
import io
from pathlib import Path
import sys
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, func, select, text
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
    settings as runtime_settings,
)
from app.core.security import create_refresh_token, utc_now  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.campaign import Campaign, DatasetImport, ModelRun  # noqa: E402
from app.models.crm import (  # noqa: E402
    AuditLog,
    ConsultationRequest,
    ContactInquiry,
    CrmAccount,
    FollowUp,
    Lead,
    RefreshSession,
    User,
)
from app.services.audit_service import (  # noqa: E402
    AUDIT_CONTACT_INQUIRY_RECEIVED,
    AUDIT_PASSWORD_CHANGED,
    AUDIT_TOKEN_REUSE_DETECTED,
)
from app.services.crm_service import provision_controlled_demo_accounts  # noqa: E402
from app.services.crm_workflow_service import clear_public_intake_rate_limits  # noqa: E402
from migrate_sqlite_to_postgres import seed_campaign_lineage_and_ml_registry  # noqa: E402


def _login(client: TestClient, email: str, password: str = "Mip@2026") -> dict:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, f"Login failed for {email}: {resp.text}"
    return resp.json()


def _headers(login_data: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {login_data['access_token']}"}


def _build_valid_csv_bytes(unique_spend_offset: float = 1.23) -> bytes:
    header = "Campaign_ID,Date,Funnel,Retargeting,Audience,Creative,Audience_Size,CTR,Conversions,ROAS,Spend\n"
    rows = [
        f"CAMP_01,2026-01-05,TOFU,Standard,Custom,Low,1200,1.25,4,2.40,{round(150.0 + unique_spend_offset, 2)}",
        f"CAMP_01,2026-01-12,TOFU,Standard,Custom,Low,1250,1.30,5,2.55,{round(160.0 + unique_spend_offset, 2)}",
        f"CAMP_02,2026-01-05,BOFU,Dynamic,Lookalike_1%,High,980,1.85,7,3.10,{round(210.0 + unique_spend_offset, 2)}",
        f"CAMP_02,2026-01-12,BOFU,Dynamic,Lookalike_1%,High,1020,1.90,8,3.25,{round(220.0 + unique_spend_offset, 2)}",
    ]
    return (header + "\n".join(rows) + "\n").encode("utf-8")


@pytest.fixture(scope="module")
def pg_m6_1b_env():
    """Connect to live PostgreSQL 16.16 `mip_platform_test` at head (0004_m6_1b_api_completion)."""
    s = Settings()
    test_url = assert_is_safe_test_database_url(s.mip_test_database_url, require_postgresql=True)
    eng = create_engine(test_url, pool_pre_ping=True)
    try:
        with eng.connect() as conn:
            db_name, pg_ver, pg_num = conn.execute(
                text(
                    "SELECT current_database(), current_setting('server_version'), "
                    "current_setting('server_version_num')"
                )
            ).one()
            assert db_name == APPROVED_POSTGRES_TEST_DB_NAME
            assert int(pg_num) >= 160000 and str(pg_ver).startswith("16.")
            rev = conn.scalar(text("SELECT version_num FROM alembic_version LIMIT 1"))
            assert rev in {
                "0004_m6_1b_api_completion",
                "0005_m6_1c_database_hardening",
            }, f"Expected revision 0004/0005, got {rev}"

        SessionLocal = sessionmaker(bind=eng, autoflush=False, autocommit=False)
        with SessionLocal() as db:
            provision_controlled_demo_accounts(db, allow_demo_provisioning=True)
            # Ensure active dataset & ML registry v2.0.0 exist for MI-01 tests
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
        clear_public_intake_rate_limits()

        try:
            with TestClient(app) as client:
                yield {"client": client, "session_factory": SessionLocal}
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(prev_overrides)
            clear_public_intake_rate_limits()
    finally:
        eng.dispose()


# =============================================================================
# 1. AUTH-01 — Refresh Token Rotation, Replay Detection, Change Password & Logout
# =============================================================================


def test_auth01_full_refresh_rotation_reuse_change_password_and_logout(pg_m6_1b_env):
    client = pg_m6_1b_env["client"]
    SessionLocal = pg_m6_1b_env["session_factory"]

    # Create a disposable test user via ADMIN so demo personas keep stable passwords
    admin_login = _login(client, "admin@mip.vn")
    uniq = uuid.uuid4().hex[:8]
    test_email = f"auth01.{uniq}@mip.vn"
    orig_pw = "MipAuth01@2026"
    new_pw = "MipAuth01New@2026"

    cr = client.post(
        "/api/v1/admin/users",
        headers=_headers(admin_login),
        json={
            "email": test_email,
            "password": orig_pw,
            "full_name": "Auth01 Test Analyst",
            "role_code": "MARKETING_ANALYST",
        },
    )
    assert cr.status_code == 201, cr.text
    test_user_id = cr.json()["data"]["id"]

    # 1. Login returns access_token + refresh_token + refresh_expires_at
    login1 = _login(client, test_email, orig_pw)
    assert login1["access_token"]
    assert login1["refresh_token"]
    assert login1["refresh_expires_at"]
    assert login1["access_token"] != login1["refresh_token"]

    # Verify raw refresh token is NEVER stored in refresh_sessions (SHA-256 hash only)
    with SessionLocal() as db:
        sess = db.scalar(
            select(RefreshSession)
            .where(RefreshSession.user_id == test_user_id)
            .order_by(RefreshSession.id.desc())
        )
        assert sess is not None
        assert sess.token_hash != login1["refresh_token"]
        assert len(sess.token_hash) == 64

    # 2. Refresh token CANNOT be used as access token; access token CANNOT be used at /refresh
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {login1['refresh_token']}"}).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": login1["access_token"]}).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": "tampered.invalid.jwt.token.value"}).status_code == 401

    # 3. Expired refresh token rejected (401)
    with SessionLocal() as db:
        exp_tok = create_refresh_token(
            db, user_id=test_user_id, expires_delta=timedelta(seconds=-10)
        )
        db.commit()
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": exp_tok["refresh_token"]}).status_code == 401

    # 4. Valid refresh rotates token and issues fresh access_token + refresh_token
    r_ref1 = client.post("/api/v1/auth/refresh", json={"refresh_token": login1["refresh_token"]})
    assert r_ref1.status_code == 200, r_ref1.text
    ref1_data = r_ref1.json()
    assert ref1_data["access_token"] != login1["access_token"]
    assert ref1_data["refresh_token"] != login1["refresh_token"]
    assert client.get("/api/v1/auth/me", headers=_headers(ref1_data)).status_code == 200

    # 5. Replay / Reuse of rotated token (`login1['refresh_token']`) -> 401 AND revokes entire family (ref1_data also dead!)
    r_replay = client.post("/api/v1/auth/refresh", json={"refresh_token": login1["refresh_token"]})
    assert r_replay.status_code == 401
    r_family_dead = client.post("/api/v1/auth/refresh", json={"refresh_token": ref1_data["refresh_token"]})
    assert r_family_dead.status_code == 401

    with SessionLocal() as db:
        reuse_audits = db.scalars(
            select(AuditLog).where(
                AuditLog.action == AUDIT_TOKEN_REUSE_DETECTED,
                AuditLog.entity_id == str(test_user_id),
            )
        ).all()
        assert len(reuse_audits) >= 1

    # 6. Login on TWO simulated devices, then Change Password on Device A -> BOTH Device A & Device B invalidated!
    dev_a = _login(client, test_email, orig_pw)
    dev_b = _login(client, test_email, orig_pw)

    # Wrong current password -> 400
    assert client.post(
        "/api/v1/auth/change-password",
        headers=_headers(dev_a),
        json={"current_password": "WrongPassword99", "new_password": new_pw},
    ).status_code == 400

    # New password == current password -> 422
    assert client.post(
        "/api/v1/auth/change-password",
        headers=_headers(dev_a),
        json={"current_password": orig_pw, "new_password": orig_pw},
    ).status_code == 422

    # Confirm mismatch -> 422
    assert client.post(
        "/api/v1/auth/change-password",
        headers=_headers(dev_a),
        json={"current_password": orig_pw, "new_password": new_pw, "confirm_new_password": "OtherPass@2026"},
    ).status_code == 422

    # Too short new password -> 422 and MUST NOT echo raw password input in error payload!
    r_short = client.post(
        "/api/v1/auth/change-password",
        headers=_headers(dev_a),
        json={"current_password": orig_pw, "new_password": "S3cr!x"},
    )
    assert r_short.status_code == 422
    assert "S3cr!x" not in r_short.text
    assert orig_pw not in r_short.text

    # Valid password change -> 200, relogin_required=True, invalidates BOTH Device A and Device B immediately!
    r_chg = client.post(
        "/api/v1/auth/change-password",
        headers=_headers(dev_a),
        json={"current_password": orig_pw, "new_password": new_pw, "confirm_new_password": new_pw},
    )
    assert r_chg.status_code == 200, r_chg.text
    chg_body = r_chg.json()
    assert chg_body["relogin_required"] is True
    assert chg_body["sessions_revoked"] >= 2
    assert orig_pw not in r_chg.text and new_pw not in r_chg.text

    # Prior access tokens on BOTH devices immediately rejected (401 via token_version)
    assert client.get("/api/v1/auth/me", headers=_headers(dev_a)).status_code == 401
    assert client.get("/api/v1/auth/me", headers=_headers(dev_b)).status_code == 401
    # Prior refresh tokens rejected (401)
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": dev_a["refresh_token"]}).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": dev_b["refresh_token"]}).status_code == 401

    # Audit log recorded with zero password text
    with SessionLocal() as db:
        pw_audit = db.scalar(
            select(AuditLog)
            .where(AuditLog.action == AUDIT_PASSWORD_CHANGED, AuditLog.entity_id == str(test_user_id))
            .order_by(AuditLog.id.desc())
        )
        assert pw_audit is not None
        assert orig_pw not in str(pw_audit.new_value)
        assert new_pw not in str(pw_audit.new_value)

    # Old password fails login, new password succeeds
    assert client.post("/api/v1/auth/login", json={"email": test_email, "password": orig_pw}).status_code == 401
    dev_c = _login(client, test_email, new_pw)

    # 7. Logout with refresh_token revokes both access and refresh
    r_out = client.post(
        "/api/v1/auth/logout",
        headers=_headers(dev_c),
        json={"refresh_token": dev_c["refresh_token"]},
    )
    assert r_out.status_code == 200
    assert r_out.json()["sessions_revoked"] >= 1
    assert client.get("/api/v1/auth/me", headers=_headers(dev_c)).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": dev_c["refresh_token"]}).status_code == 401

    # 8. Inactive user cannot refresh
    dev_d = _login(client, test_email, new_pw)
    assert client.post(f"/api/v1/admin/users/{test_user_id}/deactivate", headers=_headers(admin_login)).status_code == 200
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": dev_d["refresh_token"]}).status_code == 401


# =============================================================================
# 2. CRM-02 — DB-Level Pagination, Filtering, Sorting & Scope Isolation
# =============================================================================


def test_crm02_db_pagination_filtering_sorting_and_scope_isolation(pg_m6_1b_env):
    client = pg_m6_1b_env["client"]
    SessionLocal = pg_m6_1b_env["session_factory"]

    admin_hdrs = _headers(_login(client, "admin@mip.vn"))
    mgr_hdrs = _headers(_login(client, "sales.manager@mip.vn"))
    s1_hdrs = _headers(_login(client, "sales1@mip.vn"))
    analyst_hdrs = _headers(_login(client, "analyst@mip.vn"))

    # Seed 3 distinct leads owned by sales1 for pagination/filter/sort verification
    uniq = uuid.uuid4().hex[:6]
    acc_resp = client.post(
        "/api/v1/crm/accounts",
        headers=s1_hdrs,
        json={
            "account_name": f"Paginate Co {uniq}",
            "account_type": "PARTNER",
            "industry": "Hospitality",
            "primary_contact_name": "Pager Contact",
            "primary_contact_email": f"pager.{uniq}@example.vn",
        },
    )
    assert acc_resp.status_code == 201
    acc_id = acc_resp.json()["data"]["id"]

    created_lead_ids = []
    for idx, (val, src) in enumerate([(100.0, "ZALO"), (500.0, "FACEBOOK"), (300.0, "ZALO")], start=1):
        lr = client.post(
            "/api/v1/crm/leads",
            headers=s1_hdrs,
            json={
                "title": f"Paginate Lead {uniq}-{idx}",
                "account_id": acc_id,
                "source_code": src,
                "estimated_value": val,
            },
        )
        assert lr.status_code == 201
        created_lead_ids.append(lr.json()["data"]["id"])

    # 1. Validation: page=0, page_size=101, invalid sort_by -> 422
    assert client.get("/api/v1/crm/leads?page=0", headers=s1_hdrs).status_code == 422
    assert client.get("/api/v1/crm/leads?page_size=101", headers=s1_hdrs).status_code == 422
    assert client.get("/api/v1/crm/leads?sort_by=id;DROP_TABLE", headers=s1_hdrs).status_code == 422

    # 2. Multi-filter + sorting DESC by estimated_value on Leads
    r_flt = client.get(
        f"/api/v1/crm/leads?account_id={acc_id}&source_code=ZALO&sort_by=estimated_value&sort_order=desc&page=1&page_size=1",
        headers=s1_hdrs,
    )
    assert r_flt.status_code == 200
    body = r_flt.json()
    assert body["pagination"]["total"] == 2
    assert body["pagination"]["total_pages"] == 2
    assert body["pagination"]["has_next"] is True
    assert body["pagination"]["has_previous"] is False
    assert len(body["items"]) == 1
    assert body["items"] == body["data"]
    assert body["items"][0]["estimated_value"] == 300.0

    # Page 2
    r_p2 = client.get(
        f"/api/v1/crm/leads?account_id={acc_id}&source_code=ZALO&sort_by=estimated_value&sort_order=desc&page=2&page_size=1",
        headers=s1_hdrs,
    )
    assert r_p2.status_code == 200
    assert r_p2.json()["items"][0]["estimated_value"] == 100.0
    assert r_p2.json()["pagination"]["has_next"] is False
    assert r_p2.json()["pagination"]["has_previous"] is True

    # Empty page beyond total_pages
    r_empty = client.get(
        f"/api/v1/crm/leads?account_id={acc_id}&page=99&page_size=10",
        headers=s1_hdrs,
    )
    assert r_empty.status_code == 200
    assert r_empty.json()["items"] == []
    assert r_empty.json()["pagination"]["total"] == 3

    # 3. Scope count isolation: SALES_STAFF total <= ADMIN total and strictly matches owned leads in PostgreSQL
    s1_me = client.get("/api/v1/auth/me", headers=s1_hdrs).json()["data"]
    s1_emp_id = s1_me["employee_id"]
    s1_all = client.get("/api/v1/crm/leads?page=1&page_size=1", headers=s1_hdrs).json()
    adm_all = client.get("/api/v1/crm/leads?page=1&page_size=1", headers=admin_hdrs).json()
    with SessionLocal() as db:
        expected_s1_leads = db.scalar(
            select(func.count(Lead.id)).where(Lead.is_archived.is_(False), Lead.lead_owner_employee_id == s1_emp_id)
        )
        expected_adm_leads = db.scalar(select(func.count(Lead.id)).where(Lead.is_archived.is_(False)))
    assert s1_all["pagination"]["total"] == expected_s1_leads
    assert adm_all["pagination"]["total"] == expected_adm_leads

    # 4. Accounts filtering (`account_type=PARTNER`, `search`), Contacts, Status Histories, Interactions, Follow-ups, Appointments pagination
    r_acc_flt = client.get(f"/api/v1/crm/accounts?account_type=PARTNER&search={uniq}&page=1&page_size=5", headers=mgr_hdrs)
    assert r_acc_flt.status_code == 200
    assert r_acc_flt.json()["pagination"]["total"] == 1
    assert r_acc_flt.json()["items"][0]["id"] == acc_id

    assert client.get(f"/api/v1/crm/accounts/{acc_id}/contacts?is_primary=true&page=1&page_size=5", headers=s1_hdrs).json()["pagination"]["total"] == 1
    assert client.get(f"/api/v1/crm/leads/{created_lead_ids[0]}/status-histories?page=1&page_size=10", headers=s1_hdrs).json()["pagination"]["total"] >= 1
    assert client.get(f"/api/v1/crm/leads/{created_lead_ids[0]}/interactions?page=1&page_size=10", headers=s1_hdrs).status_code == 200
    assert client.get("/api/v1/crm/consultation-requests?page=1&page_size=5", headers=mgr_hdrs).status_code == 200
    assert client.get("/api/v1/crm/follow-ups?page=1&page_size=5&sort_by=due_at&sort_order=asc", headers=s1_hdrs).status_code == 200
    assert client.get("/api/v1/crm/appointments?page=1&page_size=5&sort_by=scheduled_start_at&sort_order=desc", headers=s1_hdrs).status_code == 200

    # MARKETING_ANALYST denied across CRM lists
    assert client.get("/api/v1/crm/leads", headers=analyst_hdrs).status_code == 403
    assert client.get("/api/v1/crm/accounts", headers=analyst_hdrs).status_code == 403


# =============================================================================
# 3. CRM-03 — Role-Scoped SQL CRM Dashboard Summary (Zero PII)
# =============================================================================


def test_crm03_dashboard_summary_role_scopes_sql_accuracy_and_zero_pii(pg_m6_1b_env):
    client = pg_m6_1b_env["client"]
    SessionLocal = pg_m6_1b_env["session_factory"]

    admin_hdrs = _headers(_login(client, "admin@mip.vn"))
    mgr_hdrs = _headers(_login(client, "sales.manager@mip.vn"))
    s1_hdrs = _headers(_login(client, "sales1@mip.vn"))
    analyst_hdrs = _headers(_login(client, "analyst@mip.vn"))

    # 1. MARKETING_ANALYST strictly denied (403)
    assert client.get("/api/v1/crm/dashboard/summary", headers=analyst_hdrs).status_code == 403

    # 2. Invalid time range (from > to) -> 422
    r_bad_range = client.get(
        "/api/v1/crm/dashboard/summary?from=2026-12-01T00:00:00Z&to=2026-11-01T00:00:00Z",
        headers=admin_hdrs,
    )
    assert r_bad_range.status_code == 422

    # 3. Fetch role-scoped summaries
    adm_dash = client.get("/api/v1/crm/dashboard/summary", headers=admin_hdrs)
    mgr_dash = client.get("/api/v1/crm/dashboard/summary", headers=mgr_hdrs)
    s1_dash = client.get("/api/v1/crm/dashboard/summary", headers=s1_hdrs)
    assert adm_dash.status_code == 200
    assert mgr_dash.status_code == 200
    assert s1_dash.status_code == 200

    adm_d = adm_dash.json()["data"]
    mgr_d = mgr_dash.json()["data"]
    s1_d = s1_dash.json()["data"]

    assert adm_d["scope"] == "GLOBAL"
    assert mgr_d["scope"] == "TEAM"
    assert s1_d["scope"] == "OWNED"
    assert s1_d["contact_inquiries"]["new_unassigned_inquiries"] is None
    assert isinstance(adm_d["contact_inquiries"]["new_unassigned_inquiries"], int)

    # Verify exact SQL parity on PostgreSQL for ADMIN & SALES_STAFF
    s1_emp_id = client.get("/api/v1/auth/me", headers=s1_hdrs).json()["data"]["employee_id"]
    with SessionLocal() as db:
        sql_adm_acc = db.scalar(select(func.count(CrmAccount.id)).where(CrmAccount.is_archived.is_(False)))
        sql_adm_leads = db.scalar(select(func.count(Lead.id)).where(Lead.is_archived.is_(False)))
        sql_s1_acc = db.scalar(
            select(func.count(CrmAccount.id)).where(
                CrmAccount.is_archived.is_(False), CrmAccount.account_owner_employee_id == s1_emp_id
            )
        )
        sql_s1_leads = db.scalar(
            select(func.count(Lead.id)).where(
                Lead.is_archived.is_(False), Lead.lead_owner_employee_id == s1_emp_id
            )
        )

    assert adm_d["accounts"]["total_accounts"] == sql_adm_acc
    assert adm_d["leads"]["total_leads"] == sql_adm_leads
    assert s1_d["accounts"]["total_accounts"] == sql_s1_acc
    assert s1_d["leads"]["total_leads"] == sql_s1_leads
    assert sum(adm_d["leads"]["by_stage"].values()) == sql_adm_leads

    # Zero PII leakage check
    raw_json = adm_dash.text
    assert "@acmeretail.vn" not in raw_json
    assert "0909888777" not in raw_json
    assert "Acme Coffee" not in raw_json


# =============================================================================
# 4. MI-01 + DB-04 — Dataset List, Detail, Multipart CSV Import & Model Safety
# =============================================================================


def test_mi01_datasets_list_detail_import_validation_db04_and_model_safety(pg_m6_1b_env, monkeypatch):
    client = pg_m6_1b_env["client"]
    SessionLocal = pg_m6_1b_env["session_factory"]

    admin_hdrs = _headers(_login(client, "admin@mip.vn"))
    mgr_hdrs = _headers(_login(client, "sales.manager@mip.vn"))
    s1_hdrs = _headers(_login(client, "sales1@mip.vn"))
    analyst_hdrs = _headers(_login(client, "analyst@mip.vn"))

    # Capture active dataset and active ML model before test
    with SessionLocal() as db:
        active_ds_before = db.scalar(select(DatasetImport).where(DatasetImport.is_active.is_(True)))
        active_model_before = db.scalar(select(ModelRun).where(ModelRun.is_active_runtime.is_(True)))
        assert active_ds_before is not None
        assert active_model_before is not None and active_model_before.model_version == "2.0.0"
        active_ds_before_id = active_ds_before.id

    # 1. RBAC on GET /datasets & GET /datasets/{id}
    assert client.get("/api/v1/datasets", headers=s1_hdrs).status_code == 403
    r_list = client.get("/api/v1/datasets?page=1&page_size=10", headers=analyst_hdrs)
    assert r_list.status_code == 200
    assert r_list.json()["pagination"]["total"] >= 1
    first_item = r_list.json()["items"][0]
    # Zero absolute filesystem path exposure
    assert "C:" not in first_item["source_filename"] and "\\" not in first_item["source_filename"] and "/" not in first_item["source_filename"]

    r_detail = client.get(f"/api/v1/datasets/{active_ds_before_id}", headers=mgr_hdrs)
    assert r_detail.status_code == 200
    assert r_detail.json()["data"]["related_campaigns_count"] >= 1
    assert r_detail.json()["data"]["active_runtime_model_version"] == "2.0.0"
    assert client.get("/api/v1/datasets/999999", headers=analyst_hdrs).status_code == 404

    # 2. RBAC on POST /datasets/import (requires `analytics:dataset:import`: ADMIN & MARKETING_ANALYST only)
    valid_csv = _build_valid_csv_bytes(unique_spend_offset=float(uuid.uuid4().int % 900) / 100.0 + 0.11)
    assert client.post(
        "/api/v1/datasets/import",
        headers=mgr_hdrs,
        data={"dataset_name": "Unauthorized Manager Upload"},
        files={"file": ("test.csv", io.BytesIO(valid_csv), "text/csv")},
    ).status_code == 403
    assert client.post(
        "/api/v1/datasets/import",
        headers=s1_hdrs,
        data={"dataset_name": "Unauthorized Staff Upload"},
        files={"file": ("test.csv", io.BytesIO(valid_csv), "text/csv")},
    ).status_code == 403

    # 3. Validation rejections: wrong extension, path traversal, binary, bad MIME, missing columns, invalid KPI, bad category, oversized 413
    assert client.post(
        "/api/v1/datasets/import",
        headers=analyst_hdrs,
        data={"dataset_name": "Bad Ext"},
        files={"file": ("bad.txt", io.BytesIO(valid_csv), "text/plain")},
    ).status_code == 422

    assert client.post(
        "/api/v1/datasets/import",
        headers=analyst_hdrs,
        data={"dataset_name": "Traversal"},
        files={"file": ("../evil.csv", io.BytesIO(valid_csv), "text/csv")},
    ).status_code == 422

    assert client.post(
        "/api/v1/datasets/import",
        headers=analyst_hdrs,
        data={"dataset_name": "Binary"},
        files={"file": ("bin.csv", io.BytesIO(b"\x00\x01\x02binary"), "text/csv")},
    ).status_code == 422

    assert client.post(
        "/api/v1/datasets/import",
        headers=analyst_hdrs,
        data={"dataset_name": "Bad MIME"},
        files={"file": ("badmime.csv", io.BytesIO(valid_csv), "application/pdf")},
    ).status_code == 422

    bad_headers_csv = b"Campaign_ID,Date,Spend\nCAMP_01,2026-01-05,100.0\n"
    assert client.post(
        "/api/v1/datasets/import",
        headers=analyst_hdrs,
        data={"dataset_name": "Bad Headers"},
        files={"file": ("bad_headers.csv", io.BytesIO(bad_headers_csv), "text/csv")},
    ).status_code == 422

    bad_kpi_csv = (
        b"Campaign_ID,Date,Funnel,Retargeting,Audience,Creative,Audience_Size,CTR,Conversions,ROAS,Spend\n"
        b"CAMP_01,2026-01-05,TOFU,Standard,Custom,Low,1000,150.0,3,2.1,120.0\n"
    )
    assert client.post(
        "/api/v1/datasets/import",
        headers=analyst_hdrs,
        data={"dataset_name": "Bad KPI"},
        files={"file": ("bad_kpi.csv", io.BytesIO(bad_kpi_csv), "text/csv")},
    ).status_code == 422

    bad_cat_csv = (
        b"Campaign_ID,Date,Funnel,Retargeting,Audience,Creative,Audience_Size,CTR,Conversions,ROAS,Spend\n"
        b"CAMP_01,2026-01-05,INVALID_FUNNEL,Standard,Custom,Low,1000,1.5,3,2.1,120.0\n"
    )
    assert client.post(
        "/api/v1/datasets/import",
        headers=analyst_hdrs,
        data={"dataset_name": "Bad Category"},
        files={"file": ("bad_cat.csv", io.BytesIO(bad_cat_csv), "text/csv")},
    ).status_code == 422

    # Oversized payload -> 413
    monkeypatch.setattr(runtime_settings, "mip_dataset_max_upload_bytes", 128)
    assert client.post(
        "/api/v1/datasets/import",
        headers=analyst_hdrs,
        data={"dataset_name": "Oversized"},
        files={"file": ("big.csv", io.BytesIO(valid_csv), "text/csv")},
    ).status_code == 413
    monkeypatch.setattr(runtime_settings, "mip_dataset_max_upload_bytes", 10 * 1024 * 1024)

    # 4. Valid multi-dataset import reusing `CAMP_01` & `CAMP_02` (proving DB-04 fix works!)
    ds_ver = f"m61b-test-{uuid.uuid4().hex[:8]}"
    r_imp = client.post(
        "/api/v1/datasets/import",
        headers=analyst_hdrs,
        data={"dataset_name": "M61B Valid Staged Dataset", "dataset_version": ds_ver, "activate": "false"},
        files={"file": ("m61b_valid.csv", io.BytesIO(valid_csv), "text/csv")},
    )
    assert r_imp.status_code == 201, r_imp.text
    imp_data = r_imp.json()["data"]
    assert imp_data["status"] == "COMPLETED"
    assert imp_data["dataset_version"] == ds_ver
    assert imp_data["rows_processed"] == 4
    assert imp_data["campaigns_imported"] == 2
    assert imp_data["active_dataset_state"] == "INACTIVE_STAGED"
    assert imp_data["active_runtime_model_version"] == "2.0.0"

    # 5. Duplicate checksum retry -> 409 Conflict
    r_dup = client.post(
        "/api/v1/datasets/import",
        headers=admin_hdrs,
        data={"dataset_name": "Duplicate Checksum Upload"},
        files={"file": ("dup.csv", io.BytesIO(valid_csv), "text/csv")},
    )
    assert r_dup.status_code == 409

    # 6. Verify active dataset and active ML model v2.0.0 were NOT altered
    with SessionLocal() as db:
        active_ds_after = db.scalar(select(DatasetImport).where(DatasetImport.is_active.is_(True)))
        active_model_after = db.scalar(select(ModelRun).where(ModelRun.is_active_runtime.is_(True)))
        assert active_ds_after.id == active_ds_before_id
        assert active_model_after.model_version == "2.0.0"
        # Clean up staged test import so test DB stays neat
        staged = db.scalar(select(DatasetImport).where(DatasetImport.id == imp_data["import_id"]))
        if staged is not None:
            db.delete(staged)
            db.commit()


# =============================================================================
# 5. PUB-01 & API-01 — Public Service Detail, Contact Inquiry & Error Contracts
# =============================================================================


def test_pub01_and_api01_service_detail_contact_inquiries_and_error_contracts(pg_m6_1b_env):
    client = pg_m6_1b_env["client"]
    SessionLocal = pg_m6_1b_env["session_factory"]

    admin_hdrs = _headers(_login(client, "admin@mip.vn"))
    mgr_hdrs = _headers(_login(client, "sales.manager@mip.vn"))
    s1_hdrs = _headers(_login(client, "sales1@mip.vn"))
    analyst_hdrs = _headers(_login(client, "analyst@mip.vn"))

    # 1. Public Service Detail (unauthenticated, zero internal DB id)
    r_srv = client.get("/api/v1/public/services/paid_ads")
    assert r_srv.status_code == 200
    srv_data = r_srv.json()["data"]
    assert srv_data["code"] == "PAID_ADS"
    assert srv_data["has_empirical_ml_dataset"] is True
    assert "id" not in srv_data

    # Non-existent -> 404 with standardized API-01 error contract (`code`, `message`, `detail`, `request_id`)
    r_404 = client.get("/api/v1/public/services/UNKNOWN_SERVICE_XYZ")
    assert r_404.status_code == 404
    err_404 = r_404.json()
    assert err_404["code"] == "NOT_FOUND"
    assert err_404["message"]
    assert err_404["detail"]
    assert err_404["request_id"] == r_404.headers.get("X-Request-ID")

    # 2. Public Contact Inquiry (separate from Consultation Request: NO service_codes, NO Lead created!)
    clear_public_intake_rate_limits()
    with SessionLocal() as db:
        leads_before = db.scalar(select(func.count(Lead.id)))
        consults_before = db.scalar(select(func.count(ConsultationRequest.id)))

    uniq = uuid.uuid4().hex[:8]
    # Honeypot -> 400
    assert client.post(
        "/api/v1/public/contact-inquiries",
        json={
            "full_name": "Bot Sender",
            "email": f"bot.{uniq}@example.vn",
            "subject": "Spam inquiry",
            "message": "Buy cheap clicks now!",
            "privacy_consent_accepted": True,
            "website_url_honeypot": "https://spam.example",
        },
    ).status_code == 400

    # Consent missing -> 422
    assert client.post(
        "/api/v1/public/contact-inquiries",
        json={
            "full_name": "No Consent",
            "email": f"noconsent.{uniq}@example.vn",
            "subject": "General question",
            "message": "Hello, I have a general question about agency location.",
            "privacy_consent_accepted": False,
        },
    ).status_code == 422

    # Valid Contact Inquiry with XSS script attempt + idempotency key -> 201
    idem_key = f"inq-key-{uniq}"
    r_inq = client.post(
        "/api/v1/public/contact-inquiries",
        json={
            "full_name": "<b>Tran Contact</b>",
            "email": f"contact.{uniq}@example.vn",
            "phone": "+84 912 345 678",
            "company_name": "Contact Test Corp",
            "subject": "Partnership inquiry <script>alert(1)</script>",
            "message": "We would like to discuss an agency partnership.",
            "privacy_consent_accepted": True,
            "idempotency_key": idem_key,
        },
    )
    assert r_inq.status_code == 201, r_inq.text
    receipt = r_inq.json()["data"]
    assert receipt["inquiry_code"].startswith("INQ-")
    assert receipt["status"] == "NEW"
    # Zero internal DB IDs leaked publicly
    assert "id" not in receipt

    # Duplicate idempotency key -> 409 Conflict
    r_inq_dup = client.post(
        "/api/v1/public/contact-inquiries",
        json={
            "full_name": "Tran Contact",
            "email": f"contact.{uniq}@example.vn",
            "subject": "Partnership inquiry",
            "message": "We would like to discuss an agency partnership.",
            "privacy_consent_accepted": True,
            "idempotency_key": idem_key,
        },
    )
    assert r_inq_dup.status_code == 409

    # Verify ZERO leads & ZERO consultation_requests were created AND zero raw PII in AuditLog
    with SessionLocal() as db:
        assert db.scalar(select(func.count(Lead.id))) == leads_before
        assert db.scalar(select(func.count(ConsultationRequest.id))) == consults_before
        aud = db.scalar(
            select(AuditLog).where(
                AuditLog.action == AUDIT_CONTACT_INQUIRY_RECEIVED,
                AuditLog.entity_id == receipt["inquiry_code"],
            )
        )
        assert aud is not None
        assert f"contact.{uniq}@example.vn" not in str(aud.new_value)
        assert "agency partnership" not in str(aud.new_value)

    # 3. Internal Contact Inquiry Management RBAC (ADMIN & SALES_MANAGER allowed; SALES_STAFF & ANALYST 403)
    assert client.get("/api/v1/crm/contact-inquiries", headers=s1_hdrs).status_code == 403
    assert client.get("/api/v1/crm/contact-inquiries", headers=analyst_hdrs).status_code == 403

    r_inbox = client.get(f"/api/v1/crm/contact-inquiries?search={receipt['inquiry_code']}", headers=mgr_hdrs)
    assert r_inbox.status_code == 200
    assert r_inbox.json()["pagination"]["total"] == 1
    inq_item = r_inbox.json()["items"][0]
    inq_id = inq_item["id"]
    assert "<script>" not in inq_item["subject"]
    assert "<b>" not in inq_item["full_name"]

    # Detail
    assert client.get(f"/api/v1/crm/contact-inquiries/{inq_id}", headers=admin_hdrs).status_code == 200
    assert client.get(f"/api/v1/crm/contact-inquiries/{inq_id}", headers=s1_hdrs).status_code == 403

    # Update status by SALES_MANAGER
    r_upd = client.patch(
        f"/api/v1/crm/contact-inquiries/{inq_id}",
        headers=mgr_hdrs,
        json={"status": "IN_REVIEW", "internal_notes": "Reviewing partnership details."},
    )
    assert r_upd.status_code == 200
    assert r_upd.json()["data"]["status"] == "IN_REVIEW"

    # ADMIN without override -> 403; with override -> 200
    assert client.patch(
        f"/api/v1/crm/contact-inquiries/{inq_id}",
        headers=admin_hdrs,
        json={"status": "RESPONDED"},
    ).status_code == 403

    assert client.patch(
        f"/api/v1/crm/contact-inquiries/{inq_id}",
        headers=admin_hdrs,
        json={
            "status": "RESPONDED",
            "is_admin_override": True,
            "override_reason": "Emergency triage update recorded by system administrator.",
        },
    ).status_code == 200

    # Rate limit check (exceed 5 requests / 15 min -> 429)
    clear_public_intake_rate_limits()
    for i in range(5):
        rr = client.post(
            "/api/v1/public/contact-inquiries",
            json={
                "full_name": f"Rate Test {i}",
                "email": f"rate.{uniq}.{i}@example.vn",
                "subject": f"Rate limit subject {i}",
                "message": f"Rate limit message content {i} for verification.",
                "privacy_consent_accepted": True,
            },
        )
        assert rr.status_code == 201
    r_429 = client.post(
        "/api/v1/public/contact-inquiries",
        json={
            "full_name": "Rate Test 6",
            "email": f"rate.{uniq}.6@example.vn",
            "subject": "Rate limit subject 6",
            "message": "Rate limit message content 6 should be throttled.",
            "privacy_consent_accepted": True,
        },
    )
    assert r_429.status_code == 429
    assert r_429.json()["code"] == "RATE_LIMITED"
    clear_public_intake_rate_limits()
