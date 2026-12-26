"""Milestone M3 Acceptance Test Suite — Authentication, RBAC, User Management & Audit Service.

Executes directly against live PostgreSQL 16.16 (`mip_platform_test` via `MIP_TEST_DATABASE_URL`,
and runtime role immutability checks via `MIP_TEST_APP_DATABASE_URL`).

Database Safety Guard:
- Strictly verifies `current_database() == 'mip_platform_test'` and PostgreSQL `16.16`
  before any schema/data setup or cleanup.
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
from jose import jwt
import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.orm import Session, sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import (  # noqa: E402
    APPROVED_POSTGRES_TEST_DB_NAME,
    Settings,
    assert_is_safe_test_database_url,
)
from app.core.security import (  # noqa: E402
    _REVOKED_JTIS,
    create_access_token,
    hash_password,
    utc_now,
    validate_security_startup,
)
from app.db.session import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.campaign import Campaign, DatasetImport  # noqa: E402
from app.models.campaign_weekly_metric import CampaignWeeklyMetric  # noqa: E402
from app.models.crm import (  # noqa: E402
    AccountAssignment,
    AuditLog,
    Contact,
    CrmAccount,
    Employee,
    Lead,
    LeadAssignment,
    LeadSource,
    PipelineStage,
    RevokedToken,
    Role,
    User,
)
from app.services.audit_service import (  # noqa: E402
    AUDIT_ACCOUNT_LOCKED,
    AUDIT_ADMIN_OVERRIDE,
    AUDIT_LOGIN_FAILED,
    AUDIT_LOGIN_SUCCESS,
    AUDIT_LOGOUT,
    AUDIT_PASSWORD_RESET,
    AUDIT_PRIVACY_CONTACT_ANONYMIZED,
    AUDIT_TOKEN_REVOKED,
    AUDIT_USER_ACTIVATED,
    AUDIT_USER_CREATED,
    AUDIT_USER_DEACTIVATED,
    AUDIT_USER_ROLE_CHANGED,
    AUDIT_USER_UPDATED,
    AuditService,
)
from app.services.crm_service import provision_controlled_demo_accounts  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from tests.helpers.pg_sandbox import (  # noqa: E402
    authorize_destructive_pg_sandbox,
    reset_and_upgrade_authorized_sandbox,
)

pytestmark = pytest.mark.destructive_pg_fixture


@pytest.fixture(scope="module")
def pg_m3_env():
    """Provision a clean Alembic-head disposable PostgreSQL 16.16 sandbox for M3 acceptance tests.

    Requires explicit `MIP_ENABLE_DESTRUCTIVE_PG_TESTS=1`, `MIP_DESTRUCTIVE_PG_SANDBOX_URL`,
    `MIP_DESTRUCTIVE_PG_SANDBOX_APP_URL`, and `MIP_DESTRUCTIVE_PG_SANDBOX_ID`.
    Never targets or falls back to shared `mip_platform_test` or runtime `mip_platform`.
    """
    owner_url, authorization, app_url = authorize_destructive_pg_sandbox(require_app_role_url=True)
    assert app_url is not None
    app_role_name = make_url(app_url).username
    eng = reset_and_upgrade_authorized_sandbox(
        owner_url,
        authorization=authorization,
        grant_app_role=app_role_name,
    )
    try:
        session_factory = sessionmaker(bind=eng, autoflush=False, autocommit=False)
        with session_factory() as db:
            # Seed canonical catalogs + 4-role controlled demo dataset
            provision_controlled_demo_accounts(db, allow_demo_provisioning=True)

            # Seed minimal campaign rows for Marketing Analyst API verification
            ds = DatasetImport(
                dataset_version="m3-test-v1",
                dataset_name="M3 Test Campaign Dataset",
                source_file_path="tests/m3_synthetic.csv",
                source_sha256="1" * 64,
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

            # Seed an Enterprise Sales team (separate department) to verify Sales Manager team scoping
            staff_role = db.scalar(select(Role).where(Role.code == "SALES_STAFF"))
            source_web = db.scalar(select(LeadSource).where(LeadSource.code == "WEBSITE"))
            stage_new = db.scalar(select(PipelineStage).where(PipelineStage.code == "NEW_LEAD"))
            ent_user = User(
                email="sales.enterprise@mip.vn",
                password_hash=hash_password("Mip@2026"),
                full_name="Đặng Enterprise (Team B)",
                phone="0908999000",
                role_id=staff_role.id,
                role_code="SALES_STAFF",
                is_active=True,
            )
            db.add(ent_user)
            db.flush()
            ent_emp = Employee(
                user_id=ent_user.id,
                employee_code="EMP-ENT-01",
                full_name=ent_user.full_name,
                department="Enterprise Sales",
                job_title="Enterprise Account Executive",
                phone=ent_user.phone,
                max_active_leads=10,
                is_available=True,
                is_active=True,
            )
            db.add(ent_emp)
            db.flush()
            ent_acc = CrmAccount(
                account_code="ACC-ENT-01",
                account_name="Global Enterprise Corp",
                account_type="BUSINESS",
                account_owner_employee_id=ent_emp.id,
                industry="Enterprise Retail",
                normalized_primary_email="ceo@globalenterprise.vn",
                normalized_primary_phone="0908111222",
            )
            db.add(ent_acc)
            db.flush()
            ent_contact = Contact(
                account_id=ent_acc.id,
                full_name="Lê Enterprise CEO",
                email="ceo@globalenterprise.vn",
                normalized_email="ceo@globalenterprise.vn",
                phone="0908111222",
                normalized_phone="0908111222",
                is_primary=True,
            )
            db.add(ent_contact)
            db.flush()
            ent_lead = Lead(
                lead_code="LEAD-ENT-01",
                title="Enterprise Multi-Market Campaign",
                account_id=ent_acc.id,
                primary_contact_id=ent_contact.id,
                source_id=source_web.id,
                creation_mode="SALES_MANUAL",
                current_stage_id=stage_new.id,
                current_stage_code="NEW_LEAD",
                lead_owner_employee_id=ent_emp.id,
                estimated_value=Decimal("15000.00"),
            )
            db.add(ent_lead)
            db.commit()

        yield {
            "owner_url": owner_url,
            "app_url": app_url,
            "engine": eng,
            "session_factory": session_factory,
        }
    finally:
        eng.dispose()


@pytest.fixture
def pg_client(pg_m3_env):
    """FastAPI TestClient backed by live PostgreSQL 16.16 `mip_platform_test`."""
    session_factory = pg_m3_env["session_factory"]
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


def _login(client: TestClient, email: str, password: str = "Mip@2026") -> dict:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, f"Login failed for {email}: {resp.status_code} {resp.text}"
    return resp.json()


def _headers(client: TestClient, email: str, password: str = "Mip@2026") -> dict[str, str]:
    data = _login(client, email, password)
    return {"Authorization": f"Bearer {data['access_token']}"}


# =============================================================================
# 8.1 AUTHENTICATION & ACCOUNT PROTECTION TESTS (ALL 14 MANDATORY CASES)
# =============================================================================


def test_m3_auth_login_jwt_privacy_me_logout_and_revocation(pg_client, pg_m3_env):
    # 1. Valid login
    login_data = _login(pg_client, "admin@mip.vn")
    token = login_data["access_token"]
    assert login_data["token_type"] == "bearer"
    assert "password_hash" not in login_data["user"]
    assert login_data["user"]["role_code"] == "ADMIN"
    assert "iam:user:manage" in login_data["user"]["permissions"]

    # 1b. Verify JWT payload contains ONLY minimal claims (NO email, phone, password, or client role)
    unverified_claims = jwt.get_unverified_claims(token)
    assert "sub" in unverified_claims
    assert "jti" in unverified_claims
    assert "exp" in unverified_claims
    assert "iat" in unverified_claims
    for forbidden_claim in ("email", "phone", "password", "password_hash", "role", "role_code"):
        assert forbidden_claim not in unverified_claims, f"Sensitive or untrusted claim '{forbidden_claim}' leaked into JWT!"

    hdrs = {"Authorization": f"Bearer {token}"}

    # 13. GET /api/v1/auth/me
    me = pg_client.get("/api/v1/auth/me", headers=hdrs)
    assert me.status_code == 200
    me_data = me.json()["data"]
    assert me_data["role_code"] == "ADMIN"
    assert me_data["is_active"] is True
    assert "password_hash" not in me_data
    assert "jwt_secret" not in me_data
    assert isinstance(me_data["permissions"], list) and len(me_data["permissions"]) > 0

    # 7. Access protected API without token -> 401
    assert pg_client.get("/api/v1/auth/me").status_code == 401

    # 8. Invalid signature & alg=none token -> 401
    forged = jwt.encode(
        {
            "sub": str(me_data["id"]),
            "jti": "forged-jti-001",
            "role": "ADMIN",
            "iat": int(utc_now().timestamp()),
            "exp": int((utc_now() + timedelta(hours=1)).timestamp()),
        },
        "wrong-signing-key-that-must-fail-verification-32-chars",
        algorithm="HS256",
    )
    assert pg_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401

    # 9. Expired token -> 401
    expired = create_access_token(user_id=me_data["id"], expires_delta=timedelta(seconds=-10))["access_token"]
    assert pg_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401

    # 11. Logout -> 200 and persists JTI into `revoked_tokens` table
    logout_resp = pg_client.post("/api/v1/auth/logout", headers=hdrs)
    assert logout_resp.status_code == 200
    with pg_m3_env["session_factory"]() as db:
        rt = db.scalar(select(RevokedToken).where(RevokedToken.jti == unverified_claims["jti"]))
        assert rt is not None
        assert rt.user_id == me_data["id"]

    # 10 & 12. Revoked token cannot be reused even after clearing in-memory cache
    _REVOKED_JTIS.clear()
    assert pg_client.get("/api/v1/auth/me", headers=hdrs).status_code == 401

    # 14. Client cannot send role in login payload (extra="forbid" -> 422), and /auth/register is retired (404)
    role_spoof = pg_client.post(
        "/api/v1/auth/login",
        json={"email": "analyst@mip.vn", "password": "Mip@2026", "role_code": "ADMIN"},
    )
    assert role_spoof.status_code == 422
    assert pg_client.post("/api/v1/auth/register", json={"email": "x@y.com", "password": "Password123"}).status_code == 404


def test_m3_auth_failures_anti_enumeration_lockout_and_disabled(pg_client, pg_m3_env):
    admin_hdrs = _headers(pg_client, "admin@mip.vn")

    # Create a dedicated test user for lockout & disabled checks
    create_resp = pg_client.post(
        "/api/v1/admin/users",
        headers=admin_hdrs,
        json={
            "email": "lockout.victim@mip.vn",
            "password": "StrongPassword#2026",
            "full_name": "Lockout Test Staff",
            "role_code": "SALES_STAFF",
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    victim_id = create_resp.json()["data"]["id"]

    # 2 & 3. Wrong password vs nonexistent account return IDENTICAL status (401) and message (anti-enumeration)
    r_wrong_pw = pg_client.post(
        "/api/v1/auth/login",
        json={"email": "lockout.victim@mip.vn", "password": "WrongPassword1!"},
    )
    r_no_user = pg_client.post(
        "/api/v1/auth/login",
        json={"email": "definitely.not.exists@mip.vn", "password": "WrongPassword1!"},
    )
    assert r_wrong_pw.status_code == 401
    assert r_no_user.status_code == 401
    assert r_wrong_pw.json()["detail"] == r_no_user.json()["detail"]

    # 6. Exceed failed login threshold (remaining 4 attempts to reach 5) -> account locks
    for _ in range(4):
        r = pg_client.post(
            "/api/v1/auth/login",
            json={"email": "lockout.victim@mip.vn", "password": "WrongPassword1!"},
        )
        assert r.status_code == 401

    with pg_m3_env["session_factory"]() as db:
        u = db.scalar(select(User).where(User.id == victim_id))
        assert u.failed_login_attempts >= 5
        assert u.locked_until is not None

    # 5. Locked account rejects even the CORRECT password
    r_locked = pg_client.post(
        "/api/v1/auth/login",
        json={"email": "lockout.victim@mip.vn", "password": "StrongPassword#2026"},
    )
    assert r_locked.status_code == 401

    # Admin unlocks account -> login succeeds again
    unlock_resp = pg_client.post(f"/api/v1/admin/users/{victim_id}/unlock", headers=admin_hdrs)
    assert unlock_resp.status_code == 200
    assert _login(pg_client, "lockout.victim@mip.vn", "StrongPassword#2026")["user"]["id"] == victim_id

    # 4. Deactivated account cannot log in AND existing token stops working immediately
    victim_hdrs = _headers(pg_client, "lockout.victim@mip.vn", "StrongPassword#2026")
    deact_resp = pg_client.post(f"/api/v1/admin/users/{victim_id}/deactivate", headers=admin_hdrs)
    assert deact_resp.status_code == 200
    assert pg_client.get("/api/v1/auth/me", headers=victim_hdrs).status_code == 401
    assert (
        pg_client.post(
            "/api/v1/auth/login",
            json={"email": "lockout.victim@mip.vn", "password": "StrongPassword#2026"},
        ).status_code
        == 401
    )

    # Invalid state transition: deactivating already-inactive user -> 409
    assert pg_client.post(f"/api/v1/admin/users/{victim_id}/deactivate", headers=admin_hdrs).status_code == 409

    # Reactivate -> 200; activating again -> 409
    assert pg_client.post(f"/api/v1/admin/users/{victim_id}/activate", headers=admin_hdrs).status_code == 200
    assert pg_client.post(f"/api/v1/admin/users/{victim_id}/activate", headers=admin_hdrs).status_code == 409


# =============================================================================
# 8.2 RBAC, DATA SCOPE, INDEPENDENT OWNERSHIP & USER MANAGEMENT TESTS
# =============================================================================


def test_m3_rbac_4_roles_matrix_and_crm_isolation(pg_client, pg_m3_env):
    admin_hdrs = _headers(pg_client, "admin@mip.vn")
    mgr_hdrs = _headers(pg_client, "sales.manager@mip.vn")
    sales1_hdrs = _headers(pg_client, "sales1@mip.vn")
    sales2_hdrs = _headers(pg_client, "sales2@mip.vn")
    analyst_hdrs = _headers(pg_client, "analyst@mip.vn")

    with pg_m3_env["session_factory"]() as db:
        acc1 = db.scalar(select(CrmAccount).where(CrmAccount.account_code == "ACC-0001"))
        acc2 = db.scalar(select(CrmAccount).where(CrmAccount.account_code == "ACC-0002"))
        acc_ent = db.scalar(select(CrmAccount).where(CrmAccount.account_code == "ACC-ENT-01"))
        lead1 = db.scalar(select(Lead).where(Lead.lead_code == "LEAD-1001"))
        lead2 = db.scalar(select(Lead).where(Lead.lead_code == "LEAD-1002"))
        lead_ent = db.scalar(select(Lead).where(Lead.lead_code == "LEAD-ENT-01"))
        emp1 = db.scalar(select(Employee).where(Employee.employee_code == "EMP-001"))
        emp2 = db.scalar(select(Employee).where(Employee.employee_code == "EMP-002"))
        emp_ent = db.scalar(select(Employee).where(Employee.employee_code == "EMP-ENT-01"))

    # 1. MARKETING_ANALYST strictly denied (403) on ALL /api/v1/crm/* and /api/v1/admin/* endpoints
    for method, path, body in (
        ("GET", "/api/v1/crm/accounts", None),
        ("GET", f"/api/v1/crm/accounts/{acc1.id}", None),
        ("PATCH", f"/api/v1/crm/accounts/{acc1.id}", {"industry": "Hacked"}),
        ("POST", f"/api/v1/crm/accounts/{acc1.id}/assign", {"employee_id": emp1.id, "assignment_reason": "Unauthorized"}),
        ("GET", "/api/v1/crm/leads", None),
        ("GET", f"/api/v1/crm/leads/{lead1.id}", None),
        ("PATCH", f"/api/v1/crm/leads/{lead1.id}", {"title": "Hacked Lead"}),
        ("POST", f"/api/v1/crm/leads/{lead1.id}/assign", {"employee_id": emp1.id, "assignment_reason": "Unauthorized"}),
        ("GET", "/api/v1/crm/employees", None),
        ("GET", "/api/v1/crm/audit-logs", None),
        ("GET", "/api/v1/admin/users", None),
        ("GET", "/api/v1/admin/audit-logs", None),
    ):
        r = pg_client.request(method, path, headers=analyst_hdrs, json=body)
        assert r.status_code == 403, f"MARKETING_ANALYST was not denied on {method} {path}: {r.status_code}"

    # 2. MARKETING_ANALYST allowed on marketing intelligence endpoints; SALES_STAFF denied (403)
    for path in ("/api/v1/campaigns", "/api/v1/analytics/summary", "/api/v1/ml/models"):
        assert pg_client.get(path, headers=analyst_hdrs).status_code == 200
        assert pg_client.get(path, headers=sales1_hdrs).status_code == 403

    # 3. User Management denied (403) for SALES_MANAGER, SALES_STAFF, MARKETING_ANALYST
    for non_admin_hdrs in (mgr_hdrs, sales1_hdrs, analyst_hdrs):
        assert pg_client.get("/api/v1/admin/users", headers=non_admin_hdrs).status_code == 403
        assert (
            pg_client.post(
                "/api/v1/admin/users",
                headers=non_admin_hdrs,
                json={
                    "email": "unauthorized@mip.vn",
                    "password": "Password#123",
                    "full_name": "Unauthorized",
                    "role_code": "SALES_STAFF",
                },
            ).status_code
            == 403
        )

    # 4. SALES_STAFF data isolation:
    #    - Shared accounts list returns FULL for owned ACC-0001 and SHARED_MASKED for ACC-0002 (zero raw PII/notes)
    s1_accounts = pg_client.get("/api/v1/crm/accounts", headers=sales1_hdrs)
    assert s1_accounts.status_code == 200
    acc_by_code = {a["account_code"]: a for a in s1_accounts.json()["data"]}
    assert acc_by_code["ACC-0001"]["access_tier"] == "FULL"
    assert acc_by_code["ACC-0001"]["primary_email"] == "contact@acmeretail.vn"
    assert acc_by_code["ACC-0002"]["access_tier"] == "SHARED_MASKED"
    assert acc_by_code["ACC-0002"]["masked_email"] == "d***@highlandroastery.vn"
    assert "primary_email" not in acc_by_code["ACC-0002"]
    assert "contacts" not in acc_by_code["ACC-0002"]
    assert "director@highlandroastery.vn" not in json.dumps(acc_by_code["ACC-0002"])

    #    - Sales 1 CANNOT read/edit Sales 2's Account detail directly by ID -> 403
    assert pg_client.get(f"/api/v1/crm/accounts/{acc2.id}", headers=sales1_hdrs).status_code == 403
    assert pg_client.patch(f"/api/v1/crm/accounts/{acc2.id}", headers=sales1_hdrs, json={"industry": "Tamper"}).status_code == 403

    #    - Sales 1 owns ACC-0001 and LEAD-1001, while Sales 2 owns LEAD-1002 (ALSO under ACC-0001!).
    #      Sales 1 MUST NOT see LEAD-1002 or its private notes/needs (strict independence of Account vs Lead ownership!)
    s1_leads = pg_client.get("/api/v1/crm/leads", headers=sales1_hdrs)
    assert s1_leads.status_code == 200
    s1_lead_codes = [l["lead_code"] for l in s1_leads.json()["data"]]
    assert "LEAD-1001" in s1_lead_codes
    assert "LEAD-1002" not in s1_lead_codes
    assert pg_client.get(f"/api/v1/crm/leads/{lead2.id}", headers=sales1_hdrs).status_code == 403
    assert pg_client.patch(f"/api/v1/crm/leads/{lead2.id}", headers=sales1_hdrs, json={"title": "Tamper"}).status_code == 403

    #    - Sales Staff CANNOT self-assign accounts or leads -> 403
    assert (
        pg_client.post(
            f"/api/v1/crm/accounts/{acc2.id}/assign",
            headers=sales1_hdrs,
            json={"employee_id": emp1.id, "assignment_reason": "Self assign account"},
        ).status_code
        == 403
    )
    assert (
        pg_client.post(
            f"/api/v1/crm/leads/{lead2.id}/assign",
            headers=sales1_hdrs,
            json={"employee_id": emp1.id, "assignment_reason": "Self assign lead"},
        ).status_code
        == 403
    )

    # 5. SALES_MANAGER team scoping:
    #    - Manager is in "Sales Operations" -> can read ACC-0001/LEAD-1001, CANNOT read/assign "Enterprise Sales" ACC-ENT-01/LEAD-ENT-01!
    assert pg_client.get(f"/api/v1/crm/accounts/{acc1.id}", headers=mgr_hdrs).status_code == 200
    assert pg_client.get(f"/api/v1/crm/accounts/{acc_ent.id}", headers=mgr_hdrs).status_code == 403
    assert pg_client.get(f"/api/v1/crm/leads/{lead_ent.id}", headers=mgr_hdrs).status_code == 403
    assert (
        pg_client.post(
            f"/api/v1/crm/accounts/{acc1.id}/assign",
            headers=mgr_hdrs,
            json={"employee_id": emp_ent.id, "assignment_reason": "Cross department assign"},
        ).status_code
        == 403
    )

    # 6. Independent Account vs Lead Owner Reassignment by SALES_MANAGER:
    #    - Changing ACC-0001 owner from EMP-001 -> EMP-002 MUST NOT change LEAD-1001 owner (remains EMP-001)
    r_assign_acc = pg_client.post(
        f"/api/v1/crm/accounts/{acc1.id}/assign",
        headers=mgr_hdrs,
        json={"employee_id": emp2.id, "assignment_reason": "Reassign Account Owner to EMP-002 only"},
    )
    assert r_assign_acc.status_code == 200, r_assign_acc.text
    assert r_assign_acc.json()["data"]["account_owner_employee_id"] == emp2.id
    with pg_m3_env["session_factory"]() as db:
        lead1_after = db.scalar(select(Lead).where(Lead.id == lead1.id))
        assert lead1_after.lead_owner_employee_id == emp1.id, "Account assignment erroneously mutated Lead Owner!"

    #    - Changing LEAD-1001 owner from EMP-001 -> EMP-002 MUST NOT change ACC-0001 owner (still EMP-002),
    #      and reassigning LEAD-1001 back to EMP-001 MUST leave ACC-0001 owned by EMP-002!
    r_assign_lead = pg_client.post(
        f"/api/v1/crm/leads/{lead1.id}/assign",
        headers=mgr_hdrs,
        json={"employee_id": emp2.id, "assignment_reason": "Temporary Lead Owner handoff to EMP-002"},
    )
    assert r_assign_lead.status_code == 200
    r_assign_lead_back = pg_client.post(
        f"/api/v1/crm/leads/{lead1.id}/assign",
        headers=mgr_hdrs,
        json={"employee_id": emp1.id, "assignment_reason": "Return Lead Owner to EMP-001 independently"},
    )
    assert r_assign_lead_back.status_code == 200
    with pg_m3_env["session_factory"]() as db:
        acc1_after = db.scalar(select(CrmAccount).where(CrmAccount.id == acc1.id))
        lead1_after2 = db.scalar(select(Lead).where(Lead.id == lead1.id))
        assert acc1_after.account_owner_employee_id == emp2.id, "Lead assignment erroneously mutated Account Owner!"
        assert lead1_after2.lead_owner_employee_id == emp1.id

    # 7. ADMIN CRM Read-Only Default & Controlled Emergency Override:
    assert pg_client.get(f"/api/v1/crm/leads/{lead1.id}", headers=admin_hdrs).status_code == 200
    #    - Without override flag -> 403
    r_admin_no_override = pg_client.patch(
        f"/api/v1/crm/leads/{lead1.id}",
        headers=admin_hdrs,
        json={"estimated_value": 5000.0},
    )
    assert r_admin_no_override.status_code == 403
    #    - With override flag but short/missing reason -> 422
    r_admin_bad_reason = pg_client.patch(
        f"/api/v1/crm/leads/{lead1.id}",
        headers=admin_hdrs,
        json={"estimated_value": 5000.0, "is_admin_override": True, "override_reason": "too short"},
    )
    assert r_admin_bad_reason.status_code == 422
    #    - With valid override flag + reason (even with accidental email to verify scrubbing!) -> 200 + ADMIN_OVERRIDE audit
    r_admin_ok = pg_client.patch(
        f"/api/v1/crm/leads/{lead1.id}",
        headers=admin_hdrs,
        json={
            "estimated_value": 5500.0,
            "is_admin_override": True,
            "override_reason": "Emergency CFO correction requested by boss@example.com for Q4 audit",
        },
    )
    assert r_admin_ok.status_code == 200, r_admin_ok.text
    assert r_admin_ok.json()["data"]["estimated_value"] == 5500.0

    # 8. SALES_MANAGER audit log view is CRM-scoped; ADMIN sees global audit logs
    mgr_logs = pg_client.get("/api/v1/admin/audit-logs", headers=mgr_hdrs)
    assert mgr_logs.status_code == 200
    assert mgr_logs.json()["scope"] == "CRM_ONLY"
    for item in mgr_logs.json()["data"]:
        assert item["entity_type"] != "User"
        assert item["entity_type"] != "RevokedToken"
    admin_logs = pg_client.get("/api/v1/admin/audit-logs", headers=admin_hdrs)
    assert admin_logs.status_code == 200
    assert admin_logs.json()["scope"] == "ALL"
    assert pg_client.get("/api/v1/admin/audit-logs", headers=sales1_hdrs).status_code == 403


def test_m3_admin_user_management_lifecycle_and_role_guards(pg_client, pg_m3_env):
    admin_hdrs = _headers(pg_client, "admin@mip.vn")

    # 1. Create internal user
    r_create = pg_client.post(
        "/api/v1/admin/users",
        headers=admin_hdrs,
        json={
            "email": "new.staff@mip.vn",
            "password": "InitPassword#2026",
            "full_name": "Nguyễn Nhân Viên Mới",
            "phone": "0909111222",
            "role_code": "SALES_STAFF",
        },
    )
    assert r_create.status_code == 201, r_create.text
    new_uid = r_create.json()["data"]["id"]
    assert "password_hash" not in r_create.json()["data"]

    # 2. Update user PII fields
    r_update = pg_client.patch(
        f"/api/v1/admin/users/{new_uid}",
        headers=admin_hdrs,
        json={"full_name": "Nguyễn Nhân Viên Đã Sửa", "phone": "0909333444"},
    )
    assert r_update.status_code == 200
    assert r_update.json()["data"]["full_name"] == "Nguyễn Nhân Viên Đã Sửa"

    # 3. Change user role (SALES_STAFF -> MARKETING_ANALYST) and verify immediate DB-backed RBAC effect on existing JWT
    staff_hdrs = _headers(pg_client, "new.staff@mip.vn", "InitPassword#2026")
    assert pg_client.get("/api/v1/campaigns", headers=staff_hdrs).status_code == 403

    r_role = pg_client.patch(
        f"/api/v1/admin/users/{new_uid}/role",
        headers=admin_hdrs,
        json={"role_code": "MARKETING_ANALYST"},
    )
    assert r_role.status_code == 200
    assert r_role.json()["data"]["role_code"] == "MARKETING_ANALYST"
    # Existing token immediately reflects new DB role/permissions without trusting stale token role!
    assert pg_client.get("/api/v1/campaigns", headers=staff_hdrs).status_code == 200
    assert pg_client.get("/api/v1/crm/leads", headers=staff_hdrs).status_code == 403

    # 4. Reset password and verify new password works while old fails
    r_reset = pg_client.post(
        f"/api/v1/admin/users/{new_uid}/reset-password",
        headers=admin_hdrs,
        json={"new_password": "ResetPassword#9999"},
    )
    assert r_reset.status_code == 200
    assert pg_client.post("/api/v1/auth/login", json={"email": "new.staff@mip.vn", "password": "InitPassword#2026"}).status_code == 401
    assert pg_client.post("/api/v1/auth/login", json={"email": "new.staff@mip.vn", "password": "ResetPassword#9999"}).status_code == 200

    # 5. Guardrails: ADMIN cannot self-deactivate or grant CRM permissions to MARKETING_ANALYST
    me_admin = pg_client.get("/api/v1/auth/me", headers=admin_hdrs).json()["data"]
    assert pg_client.post(f"/api/v1/admin/users/{me_admin['id']}/deactivate", headers=admin_hdrs).status_code == 409

    roles_resp = pg_client.get("/api/v1/admin/roles", headers=admin_hdrs)
    assert roles_resp.status_code == 200
    analyst_role = next(r for r in roles_resp.json()["data"] if r["code"] == "MARKETING_ANALYST")
    r_bad_perm = pg_client.put(
        f"/api/v1/admin/roles/{analyst_role['id']}/permissions",
        headers=admin_hdrs,
        json={"permission_codes": ["analytics:campaign:read", "crm:lead:read_all"]},
    )
    assert r_bad_perm.status_code == 409


# =============================================================================
# 8.3 AUDIT SERVICE COMPLETENESS, PRIVACY, TRANSACTION INTEGRITY & IMMUTABILITY
# =============================================================================


def test_m3_audit_events_privacy_transaction_rollback_and_pg_immutability(pg_client, pg_m3_env):
    # 1. Verify all mandatory Auth, IAM, and Admin Override events exist in live PostgreSQL `audit_logs`
    with pg_m3_env["session_factory"]() as db:
        all_logs = db.scalars(select(AuditLog).order_by(AuditLog.id.asc())).all()
        actions = {row.action for row in all_logs}
        for required_action in (
            AUDIT_LOGIN_SUCCESS,
            AUDIT_LOGIN_FAILED,
            AUDIT_LOGOUT,
            AUDIT_TOKEN_REVOKED,
            AUDIT_ACCOUNT_LOCKED,
            AUDIT_USER_CREATED,
            AUDIT_USER_UPDATED,
            AUDIT_USER_ACTIVATED,
            AUDIT_USER_DEACTIVATED,
            AUDIT_USER_ROLE_CHANGED,
            AUDIT_PASSWORD_RESET,
            AUDIT_ADMIN_OVERRIDE,
        ):
            assert required_action in actions, f"Missing required audit action: {required_action}"

        # 2. Verify ZERO secrets, passwords, JWTs, or raw PII leaked into ANY audit_log row!
        sensitive_substrings = (
            "Mip@2026",
            "StrongPassword#2026",
            "InitPassword#2026",
            "ResetPassword#9999",
            "$2b$",
            "eyJhbGciOi",
            "lockout.victim@mip.vn",
            "definitely.not.exists@mip.vn",
            "new.staff@mip.vn",
            "0909333444",
            "boss@example.com",
            "Nguyễn Nhân Viên Đã Sửa",
        )
        for row in all_logs:
            serialized = json.dumps(
                {
                    "entity_id": row.entity_id,
                    "previous_value": row.previous_value,
                    "new_value": row.new_value,
                    "override_reason": row.override_reason,
                },
                ensure_ascii=False,
            )
            for secret in sensitive_substrings:
                assert secret not in serialized, (
                    f"PRIVACY VIOLATION: Sensitive value '{secret}' leaked into audit_logs.id={row.id} ({row.action})!"
                )

        # Verify override_reason scrubbed the accidental email address
        override_rows = [r for r in all_logs if r.action == AUDIT_ADMIN_OVERRIDE]
        assert len(override_rows) >= 1
        assert "[EMAIL_REDACTED]" in (override_rows[-1].override_reason or "")

        # 3. Verify transaction integrity: rolled-back business transaction leaves ZERO fake audit log
        marker_entity_id = "ROLLBACK_TEST_ENTITY_999999"
        try:
            AuditService.record_event(
                db,
                actor_user_id=None,
                actor_role="ADMIN",
                action="USER_UPDATED",
                entity_type="User",
                entity_id=marker_entity_id,
                new_value={"outcome": "SHOULD_ROLLBACK"},
            )
            raise RuntimeError("Simulated mid-transaction failure")
        except RuntimeError:
            db.rollback()

        leaked = db.scalar(select(AuditLog).where(AuditLog.entity_id == marker_entity_id))
        assert leaked is None, "Failed transaction left behind a phantom AuditLog row!"

    # 4. Verify runtime PostgreSQL role (`mip_app_user`) CANNOT UPDATE, DELETE, or TRUNCATE `audit_logs`
    app_eng = create_engine(pg_m3_env["app_url"])
    try:
        with app_eng.connect() as conn:
            first_id = conn.execute(text("SELECT id FROM audit_logs ORDER BY id ASC LIMIT 1")).scalar_one()
            assert first_id is not None

        # 4a. UPDATE must fail
        with pytest.raises((ProgrammingError, DBAPIError)):
            with app_eng.begin() as conn:
                conn.execute(text("UPDATE audit_logs SET action = 'TAMPERED' WHERE id = :id"), {"id": first_id})

        # 4b. DELETE must fail
        with pytest.raises((ProgrammingError, DBAPIError)):
            with app_eng.begin() as conn:
                conn.execute(text("DELETE FROM audit_logs WHERE id = :id"), {"id": first_id})

        # 4c. TRUNCATE must fail
        with pytest.raises((ProgrammingError, DBAPIError)):
            with app_eng.begin() as conn:
                conn.execute(text("TRUNCATE TABLE audit_logs"))
    finally:
        app_eng.dispose()

    # 5. Verify Contact Privacy Anonymization endpoint works atomically and preserves append-only audit_logs
    admin_hdrs = _headers(pg_client, "admin@mip.vn")
    with pg_m3_env["session_factory"]() as db:
        contact2 = db.scalar(select(Contact).where(Contact.normalized_email == "director@highlandroastery.vn"))
        assert contact2 is not None
        contact2_id = contact2.id
        count_before = db.scalar(select(func.count(AuditLog.id)))

    anon_resp = pg_client.post(
        f"/api/v1/admin/privacy/contacts/{contact2_id}/anonymize",
        headers=admin_hdrs,
        json={"erasure_reason": "Verified GDPR erasure request ticket #ER-2026-001"},
    )
    assert anon_resp.status_code == 200, anon_resp.text
    assert anon_resp.json()["is_anonymized"] is True

    with pg_m3_env["session_factory"]() as db:
        c_after = db.scalar(select(Contact).where(Contact.id == contact2_id))
        assert c_after.is_anonymized is True
        assert c_after.email is None
        assert c_after.phone is None
        count_after = db.scalar(select(func.count(AuditLog.id)))
        assert count_after == count_before + 1
        latest = db.scalar(select(AuditLog).order_by(AuditLog.id.desc()).limit(1))
        assert latest.action == AUDIT_PRIVACY_CONTACT_ANONYMIZED
