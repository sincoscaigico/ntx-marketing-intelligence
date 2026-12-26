"""Tests for Phase F: Authentication, RBAC Enforcement, Data Isolation, and 10-Step CRM Workflow."""

from datetime import datetime, timedelta, timezone

from app.services.audit_service import (
    AUDIT_ADMIN_OVERRIDE,
    AUDIT_APPOINTMENT_CREATED,
    AUDIT_CONSULTATION_REQUEST_RECEIVED,
    AUDIT_FOLLOW_UP_CREATED,
    AUDIT_INTERACTION_CREATED,
    AUDIT_LEAD_ASSIGNED,
    AUDIT_LEAD_STAGE_CHANGED,
)


def _auth_header(client, email: str, password: str = "Mip@2026") -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_auth_login_me_and_logout_revocation(client):
    # Login as Admin
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@mip.vn", "password": "Mip@2026"},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Verify /auth/me
    me_resp = client.get("/api/v1/auth/me", headers=headers)
    assert me_resp.status_code == 200
    assert me_resp.json()["data"]["role_code"] == "ADMIN"

    # Logout revokes token
    logout_resp = client.post("/api/v1/auth/logout", headers=headers)
    assert logout_resp.status_code == 200

    # Subsequent call with revoked token returns 401
    me_after = client.get("/api/v1/auth/me", headers=headers)
    assert me_after.status_code == 401


def test_services_catalog_returns_9_services(client):
    resp = client.get("/api/v1/services")
    assert resp.status_code == 200
    services = resp.json()["data"]
    assert len(services) == 9
    paid_ads = next(s for s in services if s["code"] == "PAID_ADS")
    assert paid_ads["has_empirical_ml_dataset"] is True


def test_rbac_blocks_marketing_roles_from_crm_pii(client, unauthenticated_client):
    admin_headers = _auth_header(unauthenticated_client, "admin@mip.vn")
    manager_headers = _auth_header(unauthenticated_client, "sales.manager@mip.vn")
    sales1_headers = _auth_header(unauthenticated_client, "sales1@mip.vn")
    sales2_headers = _auth_header(unauthenticated_client, "sales2@mip.vn")
    analyst_headers = _auth_header(unauthenticated_client, "analyst@mip.vn")

    # Removed legacy identities must be rejected with 401
    for legacy_email in ("marketing.manager@mip.vn", "customer@acmeretail.vn"):
        legacy_login = unauthenticated_client.post(
            "/api/v1/auth/login",
            json={"email": legacy_email, "password": "Mip@2026"},
        )
        assert legacy_login.status_code == 401, f"Legacy account {legacy_email} must be rejected"

    # Removed public self-registration route must return 404
    reg_resp = unauthenticated_client.post(
        "/api/v1/auth/register",
        json={"email": "new.user@example.vn", "password": "Password123!"},
    )
    assert reg_resp.status_code == 404

    # MARKETING_ANALYST: blocked (403) on CRM PII & admin, allowed (200) on analytics
    for forbidden_path in (
        "/api/v1/crm/leads",
        "/api/v1/crm/accounts",
        "/api/v1/crm/consultation-requests",
        "/api/v1/crm/contact-inquiries",
        "/api/v1/crm/employees",
        "/api/v1/crm/audit-logs",
        "/api/v1/admin/users",
    ):
        assert (
            client.get(forbidden_path, headers=analyst_headers).status_code == 403
        ), f"MARKETING_ANALYST must receive 403 on {forbidden_path}"
    assert client.get("/api/v1/analytics/summary", headers=analyst_headers).status_code == 200
    assert (
        client.get("/api/v1/analytics/lead-funnel-summary", headers=analyst_headers).status_code
        == 200
    )

    # SALES_STAFF: blocked (403) on analytics/ML/admin/team-audit, allowed (200) on owned CRM views
    for staff_hdrs in (sales1_headers, sales2_headers):
        for forbidden_path in (
            "/api/v1/analytics/summary",
            "/api/v1/ml/registry",
            "/api/v1/crm/employees",
            "/api/v1/crm/audit-logs",
            "/api/v1/admin/users",
        ):
            assert (
                client.get(forbidden_path, headers=staff_hdrs).status_code == 403
            ), f"SALES_STAFF must receive 403 on {forbidden_path}"
        assert client.get("/api/v1/crm/leads", headers=staff_hdrs).status_code == 200
        assert client.get("/api/v1/crm/accounts", headers=staff_hdrs).status_code == 200

    # SALES_MANAGER: allowed (200) on CRM & analytics, blocked (403) on admin IAM user management
    for allowed_path in (
        "/api/v1/crm/leads",
        "/api/v1/crm/employees",
        "/api/v1/crm/audit-logs",
        "/api/v1/analytics/summary",
    ):
        assert (
            client.get(allowed_path, headers=manager_headers).status_code == 200
        ), f"SALES_MANAGER must receive 200 on {allowed_path}"
    assert client.get("/api/v1/admin/users", headers=manager_headers).status_code == 403

    # ADMIN: allowed (200) on admin IAM/audit & CRM read endpoints
    for allowed_path in (
        "/api/v1/admin/users",
        "/api/v1/admin/audit-logs",
        "/api/v1/crm/leads",
        "/api/v1/crm/employees",
    ):
        assert (
            client.get(allowed_path, headers=admin_headers).status_code == 200
        ), f"ADMIN must receive 200 on {allowed_path}"


def test_end_to_end_10_step_crm_workflow_and_data_isolation(unauthenticated_client):
    admin_headers = _auth_header(unauthenticated_client, "admin@mip.vn")
    manager_headers = _auth_header(unauthenticated_client, "sales.manager@mip.vn")
    sales1_headers = _auth_header(unauthenticated_client, "sales1@mip.vn")
    sales2_headers = _auth_header(unauthenticated_client, "sales2@mip.vn")

    # Step 1: Public unauthenticated consultation request creates an internal unassigned lead
    intake_resp = unauthenticated_client.post(
        "/api/v1/public/consultation-requests",
        json={
            "full_name": "Trần Minh Khoa",
            "email": "khoa.tran@highlandroastery.vn",
            "phone": "0912345678",
            "company_name": "Highland Roastery",
            "account_type": "BUSINESS",
            "budget_range": "$300/week",
            "service_codes": ["PAID_ADS", "MARKETING_ANALYTICS"],
            "message": "Cần tư vấn chiến dịch Paid Ads và phân tích dữ liệu.",
            "privacy_consent_accepted": True,
        },
    )
    assert intake_resp.status_code == 201, intake_resp.text
    receipt = intake_resp.json()["data"]
    assert receipt["request_code"].startswith("REQ-")
    assert receipt["status"] == "RECEIVED"
    assert len(receipt["services"]) == 2
    for internal_key in ("id", "lead_id", "account_id", "contact_id"):
        assert internal_key not in receipt

    # Step 2: SALES_MANAGER retrieves team employees and the newly created unassigned lead
    emp_resp = unauthenticated_client.get("/api/v1/crm/employees", headers=manager_headers)
    assert emp_resp.status_code == 200, emp_resp.text
    employees = emp_resp.json()["data"]
    emp1 = next(e for e in employees if e["employee_code"] == "EMP-001")
    emp2 = next(e for e in employees if e["employee_code"] == "EMP-002")
    emp1_id, emp2_id = emp1["id"], emp2["id"]

    leads_resp = unauthenticated_client.get(
        "/api/v1/crm/leads?unassigned_only=true&creation_mode=PUBLIC_FORM",
        headers=manager_headers,
    )
    assert leads_resp.status_code == 200, leads_resp.text
    unassigned_leads = leads_resp.json()["data"]
    assert len(unassigned_leads) >= 1
    lead = unassigned_leads[-1]
    lead_id = lead["id"]
    assert lead["current_stage_code"] == "NEW_LEAD"
    assert lead["lead_owner_employee_id"] is None

    # Step 3: SALES_STAFF cannot assign leads; ADMIN cannot bypass normal rules without override
    forbidden_staff_assign = unauthenticated_client.post(
        f"/api/v1/crm/leads/{lead_id}/assign",
        headers=sales1_headers,
        json={"employee_id": emp1_id, "assignment_reason": "Unauthorized self-assignment attempt"},
    )
    assert forbidden_staff_assign.status_code == 403

    forbidden_admin_assign = unauthenticated_client.post(
        f"/api/v1/crm/leads/{lead_id}/assign",
        headers=admin_headers,
        json={"employee_id": emp1_id, "assignment_reason": "Admin assign without override flag"},
    )
    assert forbidden_admin_assign.status_code == 403

    # Step 4: SALES_MANAGER assigns to EMP-001 then reassigns to EMP-002 (append-only history)
    assign1 = unauthenticated_client.post(
        f"/api/v1/crm/leads/{lead_id}/assign",
        headers=manager_headers,
        json={"employee_id": emp1_id, "assignment_reason": "Phân công lần 1 cho EMP-001"},
    )
    assert assign1.status_code == 200, assign1.text
    assert assign1.json()["data"]["lead_owner_employee_id"] == emp1_id

    assign2 = unauthenticated_client.post(
        f"/api/v1/crm/leads/{lead_id}/assign",
        headers=manager_headers,
        json={"employee_id": emp2_id, "assignment_reason": "Điều chuyển sang EMP-002 theo chuyên môn F&B"},
    )
    assert assign2.status_code == 200, assign2.text
    assign2_data = assign2.json()["data"]
    assert assign2_data["lead_owner_employee_id"] == emp2_id
    history = assign2_data["lead_assignments"]
    assert len(history) == 2
    assert history[0]["new_owner_employee_id"] == emp1_id
    assert history[0]["is_active"] is False
    assert history[1]["previous_owner_employee_id"] == emp1_id
    assert history[1]["new_owner_employee_id"] == emp2_id
    assert history[1]["is_active"] is True

    # Step 5: SALES_STAFF ownership isolation (sales1 -> 403, sales2 -> 200)
    assert (
        unauthenticated_client.get(f"/api/v1/crm/leads/{lead_id}", headers=sales1_headers).status_code
        == 403
    )
    owner_view = unauthenticated_client.get(f"/api/v1/crm/leads/{lead_id}", headers=sales2_headers)
    assert owner_view.status_code == 200, owner_view.text

    # Step 6: Assigned staff (sales2) records valid interactions; non-owner (sales1) gets 403
    int_call = unauthenticated_client.post(
        f"/api/v1/crm/leads/{lead_id}/interactions",
        headers=sales2_headers,
        json={
            "interaction_channel": "CALL",
            "summary": "Đã gọi tư vấn kịch bản Dynamic Retargeting với ngân sách $280/tuần.",
        },
    )
    assert int_call.status_code == 201, int_call.text

    int_note = unauthenticated_client.post(
        f"/api/v1/crm/leads/{lead_id}/interactions",
        headers=sales2_headers,
        json={
            "interaction_channel": "INTERNAL_NOTE",
            "summary": "Ghi chú nội bộ: khách chờ duyệt ngân sách quý.",
            "internal_notes": "Nội bộ Sales team",
        },
    )
    assert int_note.status_code == 201, int_note.text

    assert (
        unauthenticated_client.post(
            f"/api/v1/crm/leads/{lead_id}/interactions",
            headers=sales1_headers,
            json={"interaction_channel": "CALL", "summary": "Unauthorized interaction by sales1"},
        ).status_code
        == 403
    )

    # Step 7: Assigned staff (sales2) creates valid appointment and follow-up
    now_utc = datetime.now(timezone.utc)
    appt_resp = unauthenticated_client.post(
        "/api/v1/crm/appointments",
        headers=sales2_headers,
        json={
            "lead_id": lead_id,
            "scheduled_start_at": (now_utc + timedelta(days=1)).isoformat(),
            "scheduled_end_at": (now_utc + timedelta(days=1, hours=1)).isoformat(),
            "meeting_format": "ONLINE_MEETING",
            "meeting_link_or_location": "https://meet.mip.vn/highland-review",
            "agenda_notes": "Trình bày kết quả What-If Scenario Explorer",
        },
    )
    assert appt_resp.status_code == 201, appt_resp.text

    fu_resp = unauthenticated_client.post(
        "/api/v1/crm/follow-ups",
        headers=sales2_headers,
        json={
            "lead_id": lead_id,
            "task_title": "Gửi bản dự báo ROAS chi tiết sau cuộc họp",
            "priority": "HIGH",
            "due_at": (now_utc + timedelta(days=2)).isoformat(),
        },
    )
    assert fu_resp.status_code == 201, fu_resp.text

    # Step 8: Allowed pipeline transitions & status history (illegal skip rejected with 422)
    assert (
        unauthenticated_client.patch(
            f"/api/v1/crm/leads/{lead_id}/stage",
            headers=sales2_headers,
            json={"to_stage_code": "WON", "change_note": "Illegal jump directly from NEW_LEAD to WON"},
        ).status_code
        == 422
    )

    st1 = unauthenticated_client.patch(
        f"/api/v1/crm/leads/{lead_id}/stage",
        headers=sales2_headers,
        json={"to_stage_code": "CONTACTED", "change_note": "Đã liên hệ xác nhận nhu cầu ban đầu."},
    )
    assert st1.status_code == 200, st1.text
    assert st1.json()["data"]["current_stage_code"] == "CONTACTED"

    st2 = unauthenticated_client.patch(
        f"/api/v1/crm/leads/{lead_id}/stage",
        headers=sales2_headers,
        json={"to_stage_code": "QUALIFIED", "change_note": "Đủ điều kiện ngân sách và mục tiêu Paid Ads."},
    )
    assert st2.status_code == 200, st2.text
    assert st2.json()["data"]["current_stage_code"] == "QUALIFIED"

    hist_resp = unauthenticated_client.get(
        f"/api/v1/crm/leads/{lead_id}/status-histories",
        headers=sales2_headers,
    )
    assert hist_resp.status_code == 200, hist_resp.text
    assert len(hist_resp.json()["data"]) >= 2

    # Step 9: ADMIN override requires substantive reason >= 15 chars
    short_override = unauthenticated_client.post(
        f"/api/v1/crm/leads/{lead_id}/assign",
        headers=admin_headers,
        json={
            "employee_id": emp1_id,
            "assignment_reason": "Emergency reassignment with too-short override reason",
            "is_admin_override": True,
            "override_reason": "too short",
        },
    )
    assert short_override.status_code == 422

    override_reason_text = "Emergency director override ticket #INC-2026-42 due to leave"
    valid_override = unauthenticated_client.post(
        f"/api/v1/crm/leads/{lead_id}/assign",
        headers=admin_headers,
        json={
            "employee_id": emp1_id,
            "assignment_reason": "Emergency reassignment back to EMP-001",
            "is_admin_override": True,
            "override_reason": override_reason_text,
        },
    )
    assert valid_override.status_code == 200, valid_override.text
    assert valid_override.json()["data"]["lead_owner_employee_id"] == emp1_id

    # Step 10: Verify immutable audit trail contains canonical actions & override metadata
    logs_resp = unauthenticated_client.get("/api/v1/admin/audit-logs?limit=100", headers=admin_headers)
    assert logs_resp.status_code == 200, logs_resp.text
    audit_entries = logs_resp.json()["data"]
    actions = {item["action"] for item in audit_entries}
    for required_action in (
        AUDIT_CONSULTATION_REQUEST_RECEIVED,
        AUDIT_LEAD_ASSIGNED,
        AUDIT_INTERACTION_CREATED,
        AUDIT_APPOINTMENT_CREATED,
        AUDIT_FOLLOW_UP_CREATED,
        AUDIT_LEAD_STAGE_CHANGED,
        AUDIT_ADMIN_OVERRIDE,
    ):
        assert required_action in actions, f"Missing expected audit action: {required_action}"

    override_logs = [
        item for item in audit_entries
        if item["action"] == AUDIT_ADMIN_OVERRIDE and item["entity_id"] == str(lead_id)
    ]
    assert len(override_logs) >= 1
    assert override_logs[0]["is_admin_override"] is True
    assert override_logs[0]["override_reason"] == override_reason_text
