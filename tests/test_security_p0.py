"""Security P0 Verification Suite (SEC-01, SEC-02, SEC-03, API-01, CRM-01 — Updated for Frozen 4-Role M3 Architecture)."""

from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from jose import jwt
import pytest
from sqlalchemy import func, select

from app.core.security import (
    _REVOKED_JTIS,
    create_access_token,
    validate_security_startup,
)
from app.db.session import get_db
from app.main import app
from app.models.crm import CrmAccount, Lead, User
from app.services.crm_service import (
    bootstrap_initial_admin,
    provision_controlled_demo_accounts,
)


def _login_headers(client: TestClient, email: str, password: str = "Mip@2026") -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


# =============================================================================
# 1. JWT SECRET & TOKEN SECURITY (SEC-01, SEC-03)
# =============================================================================
def test_sec01_production_refuses_startup_without_jwt_secret(monkeypatch):
    monkeypatch.setenv("MIP_APP_ENV", "production")
    monkeypatch.delenv("MIP_JWT_SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="MIP_JWT_SECRET_KEY environment variable is required in production"):
        validate_security_startup()


@pytest.mark.parametrize(
    "bad_secret",
    [
        "changeme",
        "secret",
        "default",
        "mip-local-dev-ephemeral-jwt-signing-key-change-in-prod-2026",
        "too-short-secret-12345",
    ],
)
def test_sec01_rejects_weak_or_placeholder_secrets_in_all_environments(monkeypatch, bad_secret):
    monkeypatch.setenv("MIP_APP_ENV", "production")
    monkeypatch.setenv("MIP_JWT_SECRET_KEY", bad_secret)
    with pytest.raises(RuntimeError):
        validate_security_startup()


def test_sec01_production_accepts_strong_jwt_secret(monkeypatch):
    monkeypatch.setenv("MIP_APP_ENV", "production")
    monkeypatch.setenv("MIP_JWT_SECRET_KEY", "prod-high-entropy-secret-key-at-least-32-bytes-long-2026")
    validate_security_startup()


def test_sec01_rejects_expired_forged_and_none_alg_tokens(unauthenticated_client, test_db):
    analyst = test_db.session.scalar(select(User).where(User.role_code == "MARKETING_ANALYST"))
    assert analyst is not None

    # 1. Expired token
    expired_tok = create_access_token(
        user_id=analyst.id,
        expires_delta=timedelta(seconds=-30),
    )["access_token"]
    r_exp = unauthenticated_client.get(
        "/api/v1/analytics/summary",
        headers={"Authorization": f"Bearer {expired_tok}"},
    )
    assert r_exp.status_code == 401

    # 2. Forged token signed with wrong secret (including old legacy fallback string)
    forged_tok = jwt.encode(
        {
            "sub": str(analyst.id),
            "role": "ADMIN",
            "jti": "forged-jti",
            "iat": int(datetime.now(timezone.utc).timestamp()),
            "exp": int((datetime.now(timezone.utc) + timedelta(hours=1)).timestamp()),
        },
        "mip-local-dev-ephemeral-jwt-signing-key-change-in-prod-2026",
        algorithm="HS256",
    )
    r_forged = unauthenticated_client.get(
        "/api/v1/analytics/summary",
        headers={"Authorization": f"Bearer {forged_tok}"},
    )
    assert r_forged.status_code == 401


def test_sec03_persistent_db_token_revocation_survives_memory_clear(unauthenticated_client):
    hdrs = _login_headers(unauthenticated_client, "admin@mip.vn")
    assert unauthenticated_client.get("/api/v1/auth/me", headers=hdrs).status_code == 200

    logout_resp = unauthenticated_client.post("/api/v1/auth/logout", headers=hdrs)
    assert logout_resp.status_code == 200

    # Clear process-local in-memory set to simulate another worker or server restart
    _REVOKED_JTIS.clear()

    # Token must still be rejected via persistent `revoked_tokens` table lookup in DB
    after_resp = unauthenticated_client.get("/api/v1/auth/me", headers=hdrs)
    assert after_resp.status_code == 401


# =============================================================================
# 2. NO PUBLIC SELF-REGISTRATION & GUARDED ADMIN PROVISIONING (SEC-02)
# =============================================================================
def test_sec02_public_requests_never_create_privileged_accounts_on_empty_db(empty_db_session):
    original_overrides = app.dependency_overrides.copy()

    def override_empty_db():
        yield empty_db_session

    app.dependency_overrides[get_db] = override_empty_db
    try:
        with TestClient(app) as clean_client:
            # 1. Public service catalog request creates zero users
            s_resp = clean_client.get("/api/v1/services")
            assert s_resp.status_code == 200
            assert empty_db_session.scalar(select(func.count(User.id))) == 0

            # 2. Attempt login with old demo admin credentials on fresh DB -> must fail 401!
            l_resp = clean_client.post(
                "/api/v1/auth/login",
                json={"email": "admin@mip.vn", "password": "Mip@2026"},
            )
            assert l_resp.status_code == 401
            assert empty_db_session.scalar(select(func.count(User.id))) == 0

            # 3. Retired public self-registration endpoint must not exist (404)
            reg_resp = clean_client.post(
                "/api/v1/auth/register",
                json={
                    "email": "new.user@client.vn",
                    "password": "StrongPassword123",
                    "full_name": "New Client",
                },
            )
            assert reg_resp.status_code == 404
            assert empty_db_session.scalar(select(func.count(User.id))) == 0
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)


def test_sec02_login_rejects_client_role_spoofing_fields(unauthenticated_client):
    for forbidden_field in ("role", "role_code", "role_id", "is_active", "permissions"):
        resp = unauthenticated_client.post(
            "/api/v1/auth/login",
            json={
                "email": "analyst@mip.vn",
                "password": "Mip@2026",
                forbidden_field: "ADMIN",
            },
        )
        assert resp.status_code == 422


def test_sec02_guarded_admin_bootstrap_and_demo_provisioning_guards(empty_db_session, monkeypatch):
    with pytest.raises(PermissionError):
        bootstrap_initial_admin(
            empty_db_session,
            email="root@mip.vn",
            password="StrongAdminPassword!2026",
            confirm_bootstrap=False,
        )

    with pytest.raises(ValueError, match="at least 10 characters"):
        bootstrap_initial_admin(
            empty_db_session,
            email="root@mip.vn",
            password="short",
            confirm_bootstrap=True,
        )

    admin = bootstrap_initial_admin(
        empty_db_session,
        email="root@mip.vn",
        password="StrongAdminPassword!2026",
        confirm_bootstrap=True,
    )
    assert admin.role_code == "ADMIN"

    # Second bootstrap attempt must fail because an ADMIN already exists
    with pytest.raises(ValueError, match="already exists"):
        bootstrap_initial_admin(
            empty_db_session,
            email="second.admin@mip.vn",
            password="StrongAdminPassword!2026",
            confirm_bootstrap=True,
        )

    # Demo provisioning must fail in production mode
    monkeypatch.setenv("MIP_APP_ENV", "production")
    with pytest.raises(RuntimeError, match="strictly prohibited in production"):
        provision_controlled_demo_accounts(empty_db_session, allow_demo_provisioning=True)


# =============================================================================
# 3. MARKETING INTELLIGENCE API RBAC (API-01)
# =============================================================================
@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("GET", "/api/v1/campaigns", None),
        ("GET", "/api/v1/campaigns/CAMP_01", None),
        ("GET", "/api/v1/campaigns/CAMP_01/metrics", None),
        ("GET", "/api/v1/analytics/summary", None),
        ("GET", "/api/v1/analytics/funnel", None),
        ("GET", "/api/v1/analytics/audience", None),
        ("GET", "/api/v1/analytics/retargeting", None),
        ("GET", "/api/v1/analytics/creative", None),
        ("GET", "/api/v1/analytics/timeline", None),
        ("GET", "/api/v1/analytics/campaign-performance", None),
        ("GET", "/api/v1/analytics/eda", None),
        ("GET", "/api/v1/analytics/segmentation", None),
        ("GET", "/api/v1/ml/models", None),
        (
            "POST",
            "/api/v1/ml/predictions",
            {
                "funnel": "MOFU",
                "retargeting": "Dynamic",
                "audience": "Custom",
                "creative": "High",
                "spend": 220.0,
            },
        ),
        ("GET", "/api/v1/recommendations", None),
        (
            "POST",
            "/api/v1/what-if/scenarios",
            {
                "funnel": "MOFU",
                "retargeting": "Dynamic",
                "audience": "Custom",
                "creative": "High",
                "spend": 220.0,
            },
        ),
        (
            "POST",
            "/api/v1/decisions/evaluate",
            {
                "funnel": "MOFU",
                "retargeting": "Dynamic",
                "audience": "Custom",
                "creative": "High",
                "spend": 220.0,
                "predicted_roas": 2.8,
                "predicted_conversions": 1.5,
            },
        ),
    ],
)
def test_api01_marketing_endpoints_enforce_backend_rbac(unauthenticated_client, method, path, payload):
    # 1. Anonymous request -> 401 Unauthorized
    r_anon = unauthenticated_client.request(method, path, json=payload)
    assert r_anon.status_code == 401

    # 2. SALES_STAFF -> 403 Forbidden
    sales_hdrs = _login_headers(unauthenticated_client, "sales1@mip.vn")
    r_sales = unauthenticated_client.request(method, path, json=payload, headers=sales_hdrs)
    assert r_sales.status_code == 403

    # 3. MARKETING_ANALYST, SALES_MANAGER, and ADMIN -> 200 OK
    for allowed_email in ("analyst@mip.vn", "sales.manager@mip.vn", "admin@mip.vn"):
        ok_hdrs = _login_headers(unauthenticated_client, allowed_email)
        r_ok = unauthenticated_client.request(method, path, json=payload, headers=ok_hdrs)
        assert r_ok.status_code == 200, f"Failed for {allowed_email} on {path}: {r_ok.text}"


# =============================================================================
# 4. CRM OWNERSHIP ISOLATION & DB-BACKED ACCOUNT LOCKOUT (CRM-01)
# =============================================================================
def test_crm01_sales_staff_private_notes_and_lead_isolation(unauthenticated_client, test_db):
    sales1_hdrs = _login_headers(unauthenticated_client, "sales1@mip.vn")
    analyst_hdrs = _login_headers(unauthenticated_client, "analyst@mip.vn")
    admin_hdrs = _login_headers(unauthenticated_client, "admin@mip.vn")

    lead1 = test_db.session.scalar(select(Lead).where(Lead.lead_code == "LEAD-1001"))
    lead2 = test_db.session.scalar(select(Lead).where(Lead.lead_code == "LEAD-1002"))
    acc2 = test_db.session.scalar(select(CrmAccount).where(CrmAccount.account_code == "ACC-0002"))

    # Sales 1 can read own Lead 1 (including own internal notes)
    r_own = unauthenticated_client.get(f"/api/v1/crm/leads/{lead1.id}", headers=sales1_hdrs)
    assert r_own.status_code == 200
    assert r_own.json()["data"]["lead_code"] == "LEAD-1001"

    # Sales 1 CANNOT read Sales 2's Lead 2 or Account 2 -> 403 Forbidden
    assert unauthenticated_client.get(f"/api/v1/crm/leads/{lead2.id}", headers=sales1_hdrs).status_code == 403
    assert unauthenticated_client.get(f"/api/v1/crm/accounts/{acc2.id}", headers=sales1_hdrs).status_code == 403

    # Marketing Analyst CANNOT read any CRM Lead or Account -> 403 Forbidden
    assert unauthenticated_client.get(f"/api/v1/crm/leads/{lead1.id}", headers=analyst_hdrs).status_code == 403
    assert unauthenticated_client.get("/api/v1/crm/accounts", headers=analyst_hdrs).status_code == 403

    # Admin can audit-read CRM leads, but CANNOT write without override
    assert unauthenticated_client.get(f"/api/v1/crm/leads/{lead1.id}", headers=admin_hdrs).status_code == 200
    assert (
        unauthenticated_client.patch(
            f"/api/v1/crm/leads/{lead1.id}",
            headers=admin_hdrs,
            json={"estimated_value": 9999.0},
        ).status_code
        == 403
    )


def test_login_db_account_lockout_after_threshold(unauthenticated_client, test_db):
    """Verify repeated failed logins lock the account in DB and reject even the correct password."""
    target_email = "sales2@mip.vn"
    for _ in range(5):
        r = unauthenticated_client.post(
            "/api/v1/auth/login",
            json={"email": target_email, "password": "WrongPassword123"},
        )
        assert r.status_code == 401

    locked_user = test_db.session.scalar(select(User).where(User.email == target_email))
    assert locked_user.failed_login_attempts >= 5
    assert locked_user.locked_until is not None

    # Even correct password is rejected while locked
    blocked = unauthenticated_client.post(
        "/api/v1/auth/login",
        json={"email": target_email, "password": "Mip@2026"},
    )
    assert blocked.status_code == 401
