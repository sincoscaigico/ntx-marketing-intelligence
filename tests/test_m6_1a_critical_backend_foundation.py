"""Milestone M6.1A Acceptance Test Suite — Critical Backend Foundation.

Validates on live PostgreSQL 16.16 (`mip_platform_test`, NO Alembic upgrade / NO DROP SCHEMA):
1. SYS-01: Structured JSON logging, X-Request-ID correlation & validation, server-side
   exception traceback logging, client 500 hiding, secret redaction, no context leak,
   and 4xx non-server-error classification.
2. CRM-01: Complete Account & Lead serializers (list/detail/create/update/assign/stage),
   tax_id permission-based masking, duplicate_warning_notes privacy, UTM & lost fields,
   ISO-8601 UTC datetime serialization, owner scope, and MARKETING_ANALYST denial.
3. SEC-01: Canonical DB-backed permission enforcement (`crm:account:read_shared_masked`,
   `crm:pipeline:transition_fast_track`, `crm:pipeline:reopen_terminal`, `crm:admin:emergency_override`)
   verified dynamically via live `role_permissions` updates (restored cleanly in `finally`).
4. SYS-02: Production API documentation security policy (disabled by default in production,
   enabled in development/testing, explicit opt-in supported, API routes unaffected).
"""

from __future__ import annotations

from datetime import datetime
import json
import logging
from pathlib import Path
import sys
import uuid

from fastapi import APIRouter
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

pytestmark = pytest.mark.destructive_pg_fixture

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import (  # noqa: E402
    APPROVED_POSTGRES_TEST_DB_NAME,
    Settings,
    assert_is_safe_test_database_url,
)
from app.core.logging_config import (  # noqa: E402
    StructuredJsonFormatter,
    get_request_id,
    is_valid_request_id,
    redact_sensitive_text,
    resolve_log_level,
    resolve_request_id,
)
from app.db.session import get_db  # noqa: E402
from app.main import app, create_app  # noqa: E402
from app.models.crm import (  # noqa: E402
    AuditLog,
    ConsultationRequest,
    Contact,
    CrmAccount,
    Lead,
    Permission,
    Role,
    RolePermission,
    User,
)
from app.services.audit_service import AUDIT_ADMIN_OVERRIDE, AUDIT_LEAD_REOPENED  # noqa: E402
from app.services.crm_service import (  # noqa: E402
    list_crm_accounts_scoped,
    list_crm_leads_scoped,
    mask_tax_id,
    provision_controlled_demo_accounts,
)
from app.services.crm_workflow_service import clear_public_intake_rate_limits  # noqa: E402


def _login_headers(client: TestClient, email: str, password: str = "Mip@2026") -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, f"Login failed for {email}: {resp.text}"
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _set_role_permission(db, role_code: str, perm_code: str, *, enabled: bool) -> bool:
    """Toggle a single canonical permission on a role in `mip_platform_test`; returns prior state."""
    role = db.scalar(select(Role).where(Role.code == role_code))
    perm = db.scalar(select(Permission).where(Permission.code == perm_code))
    assert role is not None and perm is not None
    existing = db.scalar(
        select(RolePermission).where(
            RolePermission.role_id == role.id,
            RolePermission.permission_id == perm.id,
        )
    )
    was_enabled = existing is not None
    if enabled and existing is None:
        db.add(RolePermission(role_id=role.id, permission_id=perm.id))
        db.commit()
    elif not enabled and existing is not None:
        db.delete(existing)
        db.commit()
    return was_enabled


@pytest.fixture(scope="module")
def pg_m6_1a_env():
    """Connect to existing migrated PostgreSQL 16.16 `mip_platform_test` WITHOUT DROP SCHEMA or Alembic upgrade."""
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
            assert db_name == APPROVED_POSTGRES_TEST_DB_NAME, f"Unexpected DB: {db_name}"
            assert int(pg_num) >= 160000 and str(pg_ver).startswith("16.")

        SessionLocal = sessionmaker(bind=eng, autoflush=False, autocommit=False)
        with SessionLocal() as db:
            provision_controlled_demo_accounts(db, allow_demo_provisioning=True)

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
                yield {
                    "client": client,
                    "session_factory": SessionLocal,
                    "override_get_db": override_get_db,
                }
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(prev_overrides)
            clear_public_intake_rate_limits()
    finally:
        eng.dispose()


# =============================================================================
# 1. SYS-01 — Structured Logging, X-Request-ID & Exception Observability
# =============================================================================


def test_sys01_request_id_generation_validation_and_isolation(pg_m6_1a_env):
    client = pg_m6_1a_env["client"]

    # 1. Missing X-Request-ID -> backend generates a valid UUID4
    r1 = client.get("/health")
    assert r1.status_code == 200
    rid1 = r1.headers.get("X-Request-ID")
    assert rid1 is not None and is_valid_request_id(rid1)
    assert uuid.UUID(rid1).version == 4

    # 2. Valid client X-Request-ID -> preserved accurately
    valid_custom_id = "req-m61a_client.001"
    r2 = client.get("/health", headers={"X-Request-ID": valid_custom_id})
    assert r2.status_code == 200
    assert r2.headers.get("X-Request-ID") == valid_custom_id

    # 3. Invalid X-Request-IDs (control chars, CRLF injection, spaces, too long) -> replaced with UUID4
    invalid_ids = [
        "bad id with spaces",
        "inject\r\nFAKE_LOG_LINE",
        "ctrl\x00char",
        "x" * 100,
        "<script>alert(1)</script>",
    ]
    for bad_id in invalid_ids:
        assert not is_valid_request_id(bad_id)
        replaced = resolve_request_id(bad_id)
        assert replaced != bad_id
        assert uuid.UUID(replaced).version == 4

    # HTTP-level invalid header test (spaces / too long / disallowed chars)
    r3 = client.get("/health", headers={"X-Request-ID": "invalid<script>bad id"})
    assert r3.status_code == 200
    rid3 = r3.headers.get("X-Request-ID")
    assert rid3 is not None and rid3 != "invalid<script>bad id"
    assert uuid.UUID(rid3).version == 4

    # 4. Context isolation: ContextVar is reset after requests and sequential requests get distinct IDs
    assert get_request_id() is None
    r4 = client.get("/health")
    r5 = client.get("/health")
    assert r4.headers["X-Request-ID"] != r5.headers["X-Request-ID"]
    assert get_request_id() is None


def test_sys01_unexpected_exception_logging_secret_redaction_and_4xx_separation(pg_m6_1a_env, caplog):
    # Create an isolated test app with a deliberate crash route so global `app` stays clean
    isolated_app = create_app(app_env="testing")
    isolated_app.dependency_overrides[get_db] = pg_m6_1a_env["override_get_db"]

    crash_router = APIRouter()

    @crash_router.get("/__test_m6_1a_crash")
    def trigger_crash():
        raise RuntimeError(
            "Simulated failure with sensitive Bearer eyJhbGciOiJIUzI1NiJ9.secret.sig "
            "password=SuperSecret123! dsn=postgresql+psycopg://mip_app_user:TopSecretDB@127.0.0.1:5433/mip_platform"
        )

    isolated_app.include_router(crash_router)

    # Verify production defaults to INFO (never DEBUG)
    assert resolve_log_level("production", None) == logging.INFO
    assert resolve_log_level("production", "DEBUG") == logging.INFO

    formatter = StructuredJsonFormatter()

    with caplog.at_level(logging.INFO, logger="mip"):
        with TestClient(isolated_app, raise_server_exceptions=False) as isolated_client:
            # 1. Trigger unexpected 500 with custom valid X-Request-ID and Authorization header
            req_id = "req-crash-trace-001"
            resp_500 = isolated_client.get(
                "/__test_m6_1a_crash",
                headers={
                    "X-Request-ID": req_id,
                    "Authorization": "Bearer super.secret.jwt.token.value",
                },
            )
            assert resp_500.status_code == 500
            assert resp_500.headers.get("X-Request-ID") == req_id
            body_500 = resp_500.json()
            assert body_500["success"] is False
            assert body_500["request_id"] == req_id
            # Client MUST NOT see traceback, file paths, or secrets
            raw_body = resp_500.text
            assert "Traceback" not in raw_body
            assert "RuntimeError" not in raw_body
            assert "SuperSecret123" not in raw_body
            assert "TopSecretDB" not in raw_body
            assert "test_m6_1a_critical_backend_foundation" not in raw_body

            # 2. Trigger normal HTTP 401 (unauthenticated) -> must NOT log as unexpected ERROR
            caplog_count_before_401 = len(caplog.records)
            resp_401 = isolated_client.get(
                "/api/v1/auth/me",
                headers={"X-Request-ID": "req-normal-401-check"},
            )
            assert resp_401.status_code == 401
            assert resp_401.headers.get("X-Request-ID") == "req-normal-401-check"

    error_records = [r for r in caplog.records if r.levelno >= logging.ERROR and r.name == "mip.app"]
    assert len(error_records) == 1
    err_rec = error_records[0]
    formatted_json = formatter.format(err_rec)
    parsed = json.loads(formatted_json)

    assert parsed["level"] == "ERROR"
    assert parsed["request_id"] == req_id
    assert parsed["http_method"] == "GET"
    assert parsed["http_path"] == "/__test_m6_1a_crash"
    assert parsed["exception_type"] == "RuntimeError"
    assert "timestamp" in parsed
    assert "traceback" in parsed and "RuntimeError" in parsed["traceback"]
    # Secrets MUST be redacted from server logs as well
    assert "SuperSecret123" not in formatted_json
    assert "TopSecretDB" not in formatted_json
    assert "super.secret.jwt.token.value" not in formatted_json
    assert "eyJhbGciOiJIUzI1NiJ9.secret.sig" not in formatted_json
    assert "[REDACTED]" in formatted_json

    # Verify HTTP 401 did NOT emit any ERROR record
    records_after_401 = caplog.records[caplog_count_before_401:]
    assert not any(r.levelno >= logging.ERROR for r in records_after_401)
    assert any(
        r.levelno == logging.INFO and getattr(r, "request_id", None) == "req-normal-401-check"
        for r in records_after_401
    )

    # Verify redact helper directly
    assert "MyPass123" not in redact_sensitive_text("password=MyPass123 access_token=tok_abc123")


# =============================================================================
# 2. CRM-01 — CRM Serializer Completeness & Sensitive Data Exposure Control
# =============================================================================


def test_crm01_account_and_lead_serializers_masking_and_privacy(pg_m6_1a_env):
    client = pg_m6_1a_env["client"]
    SessionLocal = pg_m6_1a_env["session_factory"]

    admin_hdrs = _login_headers(client, "admin@mip.vn")
    mgr_hdrs = _login_headers(client, "sales.manager@mip.vn")
    staff1_hdrs = _login_headers(client, "sales1@mip.vn")
    staff2_hdrs = _login_headers(client, "sales2@mip.vn")
    analyst_hdrs = _login_headers(client, "analyst@mip.vn")

    uniq = uuid.uuid4().hex[:8]
    raw_tax_id = "0312345678"
    expected_masked_tax = mask_tax_id(raw_tax_id)
    assert expected_masked_tax == "03***678"

    # 1. Create Account owned by sales1 with website_url & tax_id (via sales1)
    create_acc_resp = client.post(
        "/api/v1/crm/accounts",
        headers=staff1_hdrs,
        json={
            "account_name": f"M61A Test Retail {uniq}",
            "account_type": "BUSINESS",
            "industry": "Retail",
            "website_url": "https://m61a-retail.example.vn",
            "tax_id": raw_tax_id,
            "primary_contact_name": "Nguyen Van Test",
            "primary_contact_email": f"m61a.{uniq}@example.vn",
            "primary_contact_phone": "0901234567",
        },
    )
    assert create_acc_resp.status_code == 201, create_acc_resp.text
    created_acc = create_acc_resp.json()["data"]
    acc_id = created_acc["id"]

    # On Create response for SALES_STAFF (crm:account:read_owned only):
    # website_url present, tax_id MUST be masked, ISO-8601 UTC timestamps present
    assert created_acc["website_url"] == "https://m61a-retail.example.vn"
    assert created_acc["tax_id"] == expected_masked_tax
    assert created_acc["tax_id_masked"] is True
    assert created_acc["tax_id"] != raw_tax_id
    assert created_acc["has_duplicate_warning"] is False
    assert created_acc["duplicate_warning_notes"] is None
    assert created_acc["is_archived"] is False
    assert created_acc["is_anonymized"] is False
    assert created_acc["created_at"] is not None and "+00:00" in created_acc["created_at"]
    assert created_acc["updated_at"] is not None and "+00:00" in created_acc["updated_at"]
    datetime.fromisoformat(created_acc["created_at"])

    # 2. Trigger Tier-2 duplicate conflict via Public Consultation Intake (same email, different phone)
    clear_public_intake_rate_limits()
    pub_resp = client.post(
        "/api/v1/public/consultation-requests",
        json={
            "full_name": "Nguyen Van Conflict",
            "email": f"m61a.{uniq}@example.vn",
            "phone": "0988777666",
            "company_name": f"M61A Conflict Co {uniq}",
            "service_codes": ["PAID_ADS"],
            "message": "Need paid ads consultation for Q4 campaign expansion.",
            "privacy_consent_accepted": True,
            "utm_source": "facebook",
            "utm_medium": "cpc",
            "utm_campaign": "m61a_spring",
            "utm_content": "banner_a",
            "utm_term": "coffee_ads",
            "referrer_url": "https://facebook.com/ads",
        },
    )
    assert pub_resp.status_code == 201, pub_resp.text
    pub_data = pub_resp.json()["data"]
    # Public response MUST NOT leak internal DB IDs
    assert "id" not in pub_data
    assert "account_id" not in pub_data
    assert "lead_id" not in pub_data

    # 3. Account detail & list visibility across roles:
    # SALES_MANAGER (`crm:account:read_all`) sees unmasked tax_id AND duplicate_warning_notes
    mgr_acc = client.get(f"/api/v1/crm/accounts/{acc_id}", headers=mgr_hdrs)
    assert mgr_acc.status_code == 200
    mgr_acc_data = mgr_acc.json()["data"]
    assert mgr_acc_data["tax_id"] == raw_tax_id
    assert mgr_acc_data["tax_id_masked"] is False
    assert mgr_acc_data["has_duplicate_warning"] is True
    assert mgr_acc_data["duplicate_warning_notes"] is not None
    assert "Identity conflict" in mgr_acc_data["duplicate_warning_notes"]

    # ADMIN (`crm:account:read_all`) sees unmasked tax_id AND duplicate_warning_notes
    adm_acc = client.get(f"/api/v1/crm/accounts/{acc_id}", headers=admin_hdrs)
    assert adm_acc.status_code == 200
    assert adm_acc.json()["data"]["tax_id"] == raw_tax_id
    assert adm_acc.json()["data"]["has_duplicate_warning"] is True
    assert adm_acc.json()["data"]["duplicate_warning_notes"] is not None

    # SALES_STAFF owner (sales1, `crm:account:read_owned` only):
    # sees masked tax_id, sees has_duplicate_warning=True, but duplicate_warning_notes=None (no cross-account leak!)
    s1_acc = client.get(f"/api/v1/crm/accounts/{acc_id}", headers=staff1_hdrs)
    assert s1_acc.status_code == 200
    s1_acc_data = s1_acc.json()["data"]
    assert s1_acc_data["tax_id"] == expected_masked_tax
    assert s1_acc_data["tax_id_masked"] is True
    assert s1_acc_data["has_duplicate_warning"] is True
    assert s1_acc_data["duplicate_warning_notes"] is None

    # Account list consistency for sales1 (owned=FULL masked tax) vs sales2 (non-owned=SHARED_MASKED, zero tax_id/dup notes)
    s2_list = client.get("/api/v1/crm/accounts", headers=staff2_hdrs)
    assert s2_list.status_code == 200
    s2_match = next(a for a in s2_list.json()["data"] if a["id"] == acc_id)
    assert s2_match["access_tier"] == "SHARED_MASKED"
    assert "tax_id" not in s2_match
    assert "duplicate_warning_notes" not in s2_match
    assert "contacts" not in s2_match
    # sales2 cannot view detail of sales1's account
    assert client.get(f"/api/v1/crm/accounts/{acc_id}", headers=staff2_hdrs).status_code == 403

    # PATCH response matches detail schema
    patch_acc = client.patch(
        f"/api/v1/crm/accounts/{acc_id}",
        headers=staff1_hdrs,
        json={"industry": "Specialty Retail"},
    )
    assert patch_acc.status_code == 200
    assert patch_acc.json()["data"]["industry"] == "Specialty Retail"
    assert patch_acc.json()["data"]["tax_id"] == expected_masked_tax
    assert patch_acc.json()["data"]["website_url"] == "https://m61a-retail.example.vn"

    # 4. Create Lead with full UTM fields, verify Lead create/list/detail/update & LOST/Reopen fields
    create_lead = client.post(
        "/api/v1/crm/leads",
        headers=staff1_hdrs,
        json={
            "title": f"M61A UTM Lead {uniq}",
            "account_id": acc_id,
            "source_code": "FACEBOOK",
            "source_detail": "Lead Form Q4",
            "estimated_value": 1500.0,
            "utm_source": "facebook",
            "utm_medium": "paid_social",
            "utm_campaign": "q4_growth",
            "utm_content": "video_1",
            "utm_term": "agency_ads",
            "referrer_url": "https://fb.me/q4",
        },
    )
    assert create_lead.status_code == 201, create_lead.text
    lead_data = create_lead.json()["data"]
    lead_id = lead_data["id"]

    assert lead_data["source_code"] == "FACEBOOK"
    assert lead_data["source_detail"] == "Lead Form Q4"
    assert lead_data["utm_source"] == "facebook"
    assert lead_data["utm_medium"] == "paid_social"
    assert lead_data["utm_campaign"] == "q4_growth"
    assert lead_data["utm_content"] == "video_1"
    assert lead_data["utm_term"] == "agency_ads"
    assert lead_data["referrer_url"] == "https://fb.me/q4"
    assert lead_data["lost_reason"] is None
    assert lead_data["closed_at"] is None
    assert lead_data["reopened_count"] == 0
    assert lead_data["has_duplicate_warning"] is False
    assert lead_data["created_at"] is not None and "+00:00" in lead_data["created_at"]
    assert lead_data["updated_at"] is not None and "+00:00" in lead_data["updated_at"]

    # Lead list matches Lead detail contract
    s1_leads = client.get("/api/v1/crm/leads", headers=staff1_hdrs)
    assert s1_leads.status_code == 200
    listed_lead = next(l for l in s1_leads.json()["data"] if l["id"] == lead_id)
    assert listed_lead["source_code"] == "FACEBOOK"
    assert listed_lead["utm_campaign"] == "q4_growth"

    # sales2 cannot see sales1's lead
    assert client.get(f"/api/v1/crm/leads/{lead_id}", headers=staff2_hdrs).status_code == 403

    # Transition Lead to LOST -> verify lost_reason & closed_at serialized properly
    lost_resp = client.patch(
        f"/api/v1/crm/leads/{lead_id}/stage",
        headers=staff1_hdrs,
        json={
            "to_stage_code": "LOST",
            "lost_reason": "Budget postponed until next fiscal quarter.",
        },
    )
    assert lost_resp.status_code == 200, lost_resp.text
    lost_data = lost_resp.json()["data"]
    assert lost_data["current_stage_code"] == "LOST"
    assert lost_data["lost_reason"] == "Budget postponed until next fiscal quarter."
    assert lost_data["closed_at"] is not None and "+00:00" in lost_data["closed_at"]

    # Check Lead created from Tier-2 conflict public intake:
    # SALES_MANAGER sees has_duplicate_warning=True AND duplicate_warning_notes;
    # After assigning to sales1, sales1 sees has_duplicate_warning=True and duplicate_warning_notes=None!
    mgr_leads = client.get("/api/v1/crm/leads", headers=mgr_hdrs).json()["data"]
    conflict_lead = next(l for l in mgr_leads if f"M61A Conflict Co {uniq}" in l["title"])
    assert conflict_lead["has_duplicate_warning"] is True
    assert conflict_lead["duplicate_warning_notes"] is not None
    assert conflict_lead["source_code"] == "FACEBOOK"
    assert conflict_lead["utm_campaign"] == "m61a_spring"

    # Assign conflict lead to sales1 (employee_id from /auth/me)
    s1_emp_id = client.get("/api/v1/auth/me", headers=staff1_hdrs).json()["data"]["employee_id"]
    assign_resp = client.post(
        f"/api/v1/crm/leads/{conflict_lead['id']}/assign",
        headers=mgr_hdrs,
        json={"employee_id": s1_emp_id, "assignment_reason": "Assign M61A conflict lead for verification"},
    )
    assert assign_resp.status_code == 200
    s1_conflict_lead = client.get(f"/api/v1/crm/leads/{conflict_lead['id']}", headers=staff1_hdrs).json()["data"]
    assert s1_conflict_lead["has_duplicate_warning"] is True
    assert s1_conflict_lead["duplicate_warning_notes"] is None

    # 5. MARKETING_ANALYST strictly denied on endpoints AND direct service calls
    assert client.get("/api/v1/crm/accounts", headers=analyst_hdrs).status_code == 403
    assert client.get(f"/api/v1/crm/accounts/{acc_id}", headers=analyst_hdrs).status_code == 403
    assert client.get("/api/v1/crm/leads", headers=analyst_hdrs).status_code == 403
    assert client.get(f"/api/v1/crm/leads/{lead_id}", headers=analyst_hdrs).status_code == 403

    with SessionLocal() as db:
        analyst_user = db.scalar(select(User).where(User.email == "analyst@mip.vn"))
        with pytest.raises(Exception) as exc_acc:
            list_crm_accounts_scoped(db, analyst_user)
        assert getattr(exc_acc.value, "status_code", None) == 403
        with pytest.raises(Exception) as exc_lead:
            list_crm_leads_scoped(db, analyst_user)
        assert getattr(exc_lead.value, "status_code", None) == 403


# =============================================================================
# 3. SEC-01 — Dynamic Canonical Permission-Based Authorization
# =============================================================================


def test_sec01_dynamic_db_permissions_for_shared_masked_fast_track_and_reopen(pg_m6_1a_env):
    client = pg_m6_1a_env["client"]
    SessionLocal = pg_m6_1a_env["session_factory"]

    admin_hdrs = _login_headers(client, "admin@mip.vn")
    mgr_hdrs = _login_headers(client, "sales.manager@mip.vn")
    staff1_hdrs = _login_headers(client, "sales1@mip.vn")
    staff2_hdrs = _login_headers(client, "sales2@mip.vn")
    analyst_hdrs = _login_headers(client, "analyst@mip.vn")

    # --- A. Dynamic `crm:account:read_shared_masked` ---
    baseline_s1_accounts = client.get("/api/v1/crm/accounts", headers=staff1_hdrs)
    assert baseline_s1_accounts.status_code == 200
    assert any(a["access_tier"] == "SHARED_MASKED" for a in baseline_s1_accounts.json()["data"])

    with SessionLocal() as db:
        was_shared = _set_role_permission(db, "SALES_STAFF", "crm:account:read_shared_masked", enabled=False)
    try:
        revoked_s1_accounts = client.get("/api/v1/crm/accounts", headers=staff1_hdrs)
        assert revoked_s1_accounts.status_code == 200
        tiers = {a["access_tier"] for a in revoked_s1_accounts.json()["data"]}
        assert "SHARED_MASKED" not in tiers
        assert all(a["access_tier"] == "FULL" for a in revoked_s1_accounts.json()["data"])
    finally:
        with SessionLocal() as db:
            _set_role_permission(db, "SALES_STAFF", "crm:account:read_shared_masked", enabled=was_shared)

    # Confirm restored
    restored_s1 = client.get("/api/v1/crm/accounts", headers=staff1_hdrs)
    assert any(a["access_tier"] == "SHARED_MASKED" for a in restored_s1.json()["data"])

    # --- B. Create a dedicated owned Lead for sales1 to test fast-track & reopen ---
    uniq = uuid.uuid4().hex[:8]
    acc_resp = client.post(
        "/api/v1/crm/accounts",
        headers=staff1_hdrs,
        json={
            "account_name": f"SEC01 Test Co {uniq}",
            "account_type": "BUSINESS",
            "primary_contact_name": "Sec Tester",
            "primary_contact_email": f"sec01.{uniq}@example.vn",
        },
    )
    assert acc_resp.status_code == 201
    acc_id = acc_resp.json()["data"]["id"]

    lead_resp = client.post(
        "/api/v1/crm/leads",
        headers=staff1_hdrs,
        json={
            "title": f"SEC01 Pipeline Lead {uniq}",
            "account_id": acc_id,
            "source_code": "WEBSITE",
            "estimated_value": 3000.0,
        },
    )
    assert lead_resp.status_code == 201
    lead_id = lead_resp.json()["data"]["id"]

    # Advance NEW_LEAD -> CONTACTED -> QUALIFIED and add Customer Need (required for QUALIFIED->PROPOSAL)
    assert client.patch(
        f"/api/v1/crm/leads/{lead_id}/stage",
        headers=staff1_hdrs,
        json={"to_stage_code": "CONTACTED"},
    ).status_code == 200
    assert client.patch(
        f"/api/v1/crm/leads/{lead_id}/stage",
        headers=staff1_hdrs,
        json={"to_stage_code": "QUALIFIED"},
    ).status_code == 200
    assert client.put(
        f"/api/v1/crm/leads/{lead_id}/needs",
        headers=staff1_hdrs,
        json={"primary_objective": "Increase ROAS on Paid Ads", "interested_service_codes": ["PAID_ADS"]},
    ).status_code == 200

    # --- C. Dynamic `crm:pipeline:transition_fast_track` (QUALIFIED -> PROPOSAL) ---
    # 1. SALES_STAFF lacks fast-track by default -> 403
    r_staff_ft_denied = client.patch(
        f"/api/v1/crm/leads/{lead_id}/stage",
        headers=staff1_hdrs,
        json={"to_stage_code": "PROPOSAL", "change_note": "Attempting fast track without permission."},
    )
    assert r_staff_ft_denied.status_code == 403

    # 2. Revoke fast-track from SALES_MANAGER -> SALES_MANAGER ALSO gets 403 (proving zero hardcoded role bypass!)
    with SessionLocal() as db:
        was_mgr_ft = _set_role_permission(db, "SALES_MANAGER", "crm:pipeline:transition_fast_track", enabled=False)
    try:
        r_mgr_ft_denied = client.patch(
            f"/api/v1/crm/leads/{lead_id}/stage",
            headers=mgr_hdrs,
            json={"to_stage_code": "PROPOSAL", "change_note": "Manager fast track without DB permission."},
        )
        assert r_mgr_ft_denied.status_code == 403
    finally:
        with SessionLocal() as db:
            _set_role_permission(db, "SALES_MANAGER", "crm:pipeline:transition_fast_track", enabled=was_mgr_ft)

    # 3. Grant fast-track temporarily to SALES_STAFF -> sales1 succeeds on OWNED lead (with note >= 10),
    #    while sales2 is STILL denied by owner scope (403), and short change_note still fails (422)!
    with SessionLocal() as db:
        was_staff_ft = _set_role_permission(db, "SALES_STAFF", "crm:pipeline:transition_fast_track", enabled=True)
    try:
        # Non-owner sales2 still blocked by owner scope
        r_s2_scope = client.patch(
            f"/api/v1/crm/leads/{lead_id}/stage",
            headers=staff2_hdrs,
            json={"to_stage_code": "PROPOSAL", "change_note": "Non-owner attempting fast track."},
        )
        assert r_s2_scope.status_code == 403
        # Short change_note still fails business rule (422)
        r_short_note = client.patch(
            f"/api/v1/crm/leads/{lead_id}/stage",
            headers=staff1_hdrs,
            json={"to_stage_code": "PROPOSAL", "change_note": "short"},
        )
        assert r_short_note.status_code == 422
        # Valid fast-track succeeds
        r_staff_ft_ok = client.patch(
            f"/api/v1/crm/leads/{lead_id}/stage",
            headers=staff1_hdrs,
            json={"to_stage_code": "PROPOSAL", "change_note": "Qualified customer requested immediate proposal."},
        )
        assert r_staff_ft_ok.status_code == 200
        assert r_staff_ft_ok.json()["data"]["current_stage_code"] == "PROPOSAL"
    finally:
        with SessionLocal() as db:
            _set_role_permission(db, "SALES_STAFF", "crm:pipeline:transition_fast_track", enabled=was_staff_ft)

    # --- D. Dynamic `crm:pipeline:reopen_terminal` + Admin Override Audit ---
    # Close lead as LOST first
    assert client.patch(
        f"/api/v1/crm/leads/{lead_id}/stage",
        headers=staff1_hdrs,
        json={"to_stage_code": "LOST", "lost_reason": "Customer paused campaign for Q3 audit."},
    ).status_code == 200

    # 1. SALES_STAFF lacks reopen permission -> 403
    assert client.patch(
        f"/api/v1/crm/leads/{lead_id}/stage",
        headers=staff1_hdrs,
        json={"to_stage_code": "CONSULTATION", "reopen_reason": "Customer returned to discuss new Q4 scope."},
    ).status_code == 403

    # 2. MARKETING_ANALYST -> 403
    assert client.patch(
        f"/api/v1/crm/leads/{lead_id}/stage",
        headers=analyst_hdrs,
        json={"to_stage_code": "CONSULTATION", "reopen_reason": "Analyst should never access CRM stage."},
    ).status_code == 403

    # 3. Revoke `crm:pipeline:reopen_terminal` from SALES_MANAGER -> 403 (zero role hardcoding!)
    with SessionLocal() as db:
        was_mgr_reopen = _set_role_permission(db, "SALES_MANAGER", "crm:pipeline:reopen_terminal", enabled=False)
    try:
        assert client.patch(
            f"/api/v1/crm/leads/{lead_id}/stage",
            headers=mgr_hdrs,
            json={"to_stage_code": "CONSULTATION", "reopen_reason": "Manager reopen after permission revoked."},
        ).status_code == 403
    finally:
        with SessionLocal() as db:
            _set_role_permission(db, "SALES_MANAGER", "crm:pipeline:reopen_terminal", enabled=was_mgr_reopen)

    # 4. ADMIN without override flag -> 403; ADMIN with valid override -> 200 + AUDIT_ADMIN_OVERRIDE & AUDIT_LEAD_REOPENED
    assert client.patch(
        f"/api/v1/crm/leads/{lead_id}/stage",
        headers=admin_hdrs,
        json={"to_stage_code": "CONSULTATION", "reopen_reason": "Admin reopen without override flag."},
    ).status_code == 403

    r_admin_reopen = client.patch(
        f"/api/v1/crm/leads/{lead_id}/stage",
        headers=admin_hdrs,
        json={
            "to_stage_code": "CONSULTATION",
            "reopen_reason": "Emergency reopen approved after customer escalated contract review.",
            "is_admin_override": True,
            "override_reason": "Incident ticket INC-61A emergency CRM reopen by system administrator.",
        },
    )
    assert r_admin_reopen.status_code == 200, r_admin_reopen.text
    reopened = r_admin_reopen.json()["data"]
    assert reopened["current_stage_code"] == "CONSULTATION"
    assert reopened["reopened_count"] == 1
    assert reopened["closed_at"] is None
    assert reopened["lost_reason"] is None

    with SessionLocal() as db:
        audit_actions = set(
            db.scalars(
                select(AuditLog.action).where(
                    AuditLog.entity_type == "Lead",
                    AuditLog.entity_id == str(lead_id),
                )
            ).all()
        )
        assert AUDIT_LEAD_REOPENED in audit_actions
        assert AUDIT_ADMIN_OVERRIDE in audit_actions


# =============================================================================
# 4. SYS-02 — Production API Documentation Security Policy
# =============================================================================


def test_sys02_production_docs_disabled_and_routes_preserved(pg_m6_1a_env, monkeypatch):
    # Ensure env override does not mask explicit factory flags
    monkeypatch.delenv("MIP_ENABLE_API_DOCS", raising=False)

    # 1. Development mode: docs & OpenAPI enabled
    dev_app = create_app(app_env="development")
    dev_app.dependency_overrides[get_db] = pg_m6_1a_env["override_get_db"]
    with TestClient(dev_app) as dev_client:
        assert dev_client.get("/docs").status_code == 200
        assert dev_client.get("/redoc").status_code == 200
        openapi_resp = dev_client.get("/openapi.json")
        assert openapi_resp.status_code == 200
        assert dev_client.get("/").json().get("docs") == "/docs"
        # Ensure zero secrets appear in OpenAPI schema
        schema_text = openapi_resp.text
        assert "MIP_JWT_SECRET_KEY" not in schema_text
        assert "password_hash" not in schema_text
        assert "postgresql://" not in schema_text

    # 2. Testing mode: docs & OpenAPI enabled for automated tests
    test_app = create_app(app_env="testing")
    test_app.dependency_overrides[get_db] = pg_m6_1a_env["override_get_db"]
    with TestClient(test_app) as test_client:
        assert test_client.get("/docs").status_code == 200
        assert test_client.get("/openapi.json").status_code == 200

    # 3. Production mode (default): docs, redoc, openapi.json disabled (404),
    #    while API routes & authentication remain fully operational!
    monkeypatch.setenv("MIP_JWT_SECRET_KEY", "prod-verification-secret-key-minimum-32-chars-2026")
    prod_app = create_app(app_env="production")
    prod_app.dependency_overrides[get_db] = pg_m6_1a_env["override_get_db"]
    with TestClient(prod_app) as prod_client:
        assert prod_client.get("/docs").status_code == 404
        assert prod_client.get("/redoc").status_code == 404
        assert prod_client.get("/openapi.json").status_code == 404
        assert "docs" not in prod_client.get("/").json()
        # API routes still work identically
        assert prod_client.get("/health").status_code == 200
        assert prod_client.get("/api/v1/public/services").status_code == 200
        # Auth protection still enforced (hiding docs != security)
        assert prod_client.get("/api/v1/crm/leads").status_code == 401

    # 4. Production mode with explicit opt-in (`enable_api_docs=True` / `MIP_ENABLE_API_DOCS=true`)
    prod_optin_app = create_app(app_env="production", enable_api_docs=True)
    prod_optin_app.dependency_overrides[get_db] = pg_m6_1a_env["override_get_db"]
    with TestClient(prod_optin_app) as optin_client:
        assert optin_client.get("/docs").status_code == 200
        assert optin_client.get("/openapi.json").status_code == 200
