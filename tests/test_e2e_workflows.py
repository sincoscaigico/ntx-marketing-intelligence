"""End-to-End Integration Tests for all 5 Core Product Workflows (Phase H3)."""

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.session import get_db
from app.main import app
from scripts.prepare_demo_database import prepare_demo_db


def test_all_five_end_to_end_workflows_on_migrated_benchmark_db(tmp_path):
    """Verify Workflows 1 through 5 against a real Alembic-migrated 1,872-row disposable SQLite DB."""
    db_file = tmp_path / "e2e_benchmark.sqlite"
    info = prepare_demo_db(db_file)
    assert info["campaigns_total"] == 36
    assert info["weekly_rows_total"] == 1872

    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    original_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as client:
            # =================================================================
            # WORKFLOW 1: Marketing Analytics (Full 1,872-row Benchmark)
            # =================================================================
            analyst_login = client.post(
                "/api/v1/auth/login",
                json={"email": "analyst@mip.vn", "password": "Mip@2026"},
            )
            assert analyst_login.status_code == 200
            analyst_headers = {"Authorization": f"Bearer {analyst_login.json()['access_token']}"}

            summary_resp = client.get("/api/v1/analytics/summary", headers=analyst_headers)
            assert summary_resp.status_code == 200
            s_data = summary_resp.json()["data"]
            assert s_data["total_campaigns"] == 36
            assert s_data["total_records"] == 1872
            assert s_data["total_spend"] == 433804.48
            assert s_data["total_conversions"] == 2237
            assert s_data["total_revenue"] == 1050993.21
            assert s_data["overall_roas"] == 2.42
            assert s_data["overall_cpa"] == 193.92
            assert s_data["average_ctr"] == 1.19

            # Filter campaigns & view detail
            dyn_camps = client.get("/api/v1/campaigns?retargeting=Dynamic", headers=analyst_headers)
            assert dyn_camps.status_code == 200
            assert len(dyn_camps.json()) == 18

            camp_detail = client.get("/api/v1/campaigns/CAMP_01", headers=analyst_headers)
            assert camp_detail.status_code == 200
            assert len(camp_detail.json()["weekly_metrics"]) == 52

            # Breakdowns & Segmentation
            for dim in ("funnel", "audience", "retargeting", "creative", "timeline", "segmentation", "eda"):
                r = client.get(f"/api/v1/analytics/{dim}", headers=analyst_headers)
                assert r.status_code == 200

            # =================================================================
            # WORKFLOW 2: Machine Learning Prediction & Metadata
            # =================================================================
            ml_pred = client.post(
                "/api/v1/ml/predictions",
                headers=analyst_headers,
                json={
                    "funnel": "MOFU",
                    "retargeting": "Dynamic",
                    "audience": "Custom",
                    "creative": "High",
                    "spend": 250.0,
                    "prediction_mode": "configuration_estimate",
                },
            )
            assert ml_pred.status_code == 200
            ml_body = ml_pred.json()
            assert ml_body["model_info"]["model_version"] == "2.0.0"
            assert ml_body["predictions"]["predicted_roas"] > 0
            assert len(ml_body["limitations"]) >= 3

            # =================================================================
            # WORKFLOW 3: What-If Scenario Explorer, Decision Engine & Advisor
            # =================================================================
            wif_resp = client.post(
                "/api/v1/what-if/scenarios",
                headers=analyst_headers,
                json={
                    "funnel": "BOFU",
                    "retargeting": "Dynamic",
                    "audience": "Lookalike_1%",
                    "creative": "High",
                    "spend": 260.0,
                    "scenario_name": "E2E Scenario In-Range",
                },
            )
            assert wif_resp.status_code == 200
            wif_body = wif_resp.json()
            assert wif_body["readiness_status"] == "READY"
            assert wif_body["decision_engine"]["status"] in {"RECOMMEND", "MAINTAIN", "ADJUST", "CAUTION"}

            adv_resp = client.post(
                "/api/v1/decision-explanations",
                headers=analyst_headers,
                json={
                    "scenario_request": {
                        "funnel": "BOFU",
                        "retargeting": "Dynamic",
                        "audience": "Lookalike_1%",
                        "creative": "High",
                        "spend": 520.0,
                        "scenario_name": "E2E Out-Of-Range Scenario",
                    },
                    "user_question": "Có rủi ro gì khi chi tiêu $520/tuần?",
                },
            )
            assert adv_resp.status_code == 200
            assert adv_resp.json()["authoritative_decision_status"] == "CAUTION"

            # =================================================================
            # WORKFLOW 4: Public Intake, Manager Assignment & Staff Isolation
            # =================================================================
            intake_email = "lead.intake@acmeretail.vn"
            intake_phone = "0909888777"
            new_req = client.post(
                "/api/v1/public/consultation-requests",
                json={
                    "full_name": "Nguyễn Minh Quân",
                    "email": intake_email,
                    "phone": intake_phone,
                    "company_name": "Acme Coffee & Retail Corp",
                    "budget_range": "$240/week",
                    "service_codes": ["PAID_ADS"],
                    "message": "E2E test consultation request for Paid Ads campaign.",
                    "privacy_consent_accepted": True,
                },
            )
            assert new_req.status_code == 201, new_req.text
            req_receipt = new_req.json()["data"]
            assert req_receipt["request_code"].startswith("REQ-")
            assert req_receipt["status"] == "RECEIVED"

            mgr_login = client.post(
                "/api/v1/auth/login",
                json={"email": "sales.manager@mip.vn", "password": "Mip@2026"},
            )
            assert mgr_login.status_code == 200, mgr_login.text
            mgr_headers = {"Authorization": f"Bearer {mgr_login.json()['access_token']}"}

            emp_resp = client.get("/api/v1/crm/employees", headers=mgr_headers)
            assert emp_resp.status_code == 200, emp_resp.text
            employees = emp_resp.json()["data"]
            emp1 = next(e for e in employees if e["employee_code"] == "EMP-001")

            leads_resp = client.get(
                "/api/v1/crm/leads?unassigned_only=true&creation_mode=PUBLIC_FORM",
                headers=mgr_headers,
            )
            assert leads_resp.status_code == 200, leads_resp.text
            unassigned_leads = leads_resp.json()["data"]
            assert len(unassigned_leads) >= 1
            created_lead_id = unassigned_leads[-1]["id"]

            assign_resp = client.post(
                f"/api/v1/crm/leads/{created_lead_id}/assign",
                headers=mgr_headers,
                json={
                    "employee_id": emp1["id"],
                    "assignment_reason": "E2E sales manager assignment to EMP-001",
                },
            )
            assert assign_resp.status_code == 200, assign_resp.text
            assert assign_resp.json()["data"]["lead_owner_employee_id"] == emp1["id"]

            sales1_login = client.post(
                "/api/v1/auth/login",
                json={"email": "sales1@mip.vn", "password": "Mip@2026"},
            )
            assert sales1_login.status_code == 200, sales1_login.text
            sales1_headers = {"Authorization": f"Bearer {sales1_login.json()['access_token']}"}

            int_resp = client.post(
                f"/api/v1/crm/leads/{created_lead_id}/interactions",
                headers=sales1_headers,
                json={
                    "interaction_channel": "CALL",
                    "summary": "Initial Paid Ads consultation call completed.",
                    "internal_notes": "Confidential sales follow-up note.",
                },
            )
            assert int_resp.status_code == 201, int_resp.text

            stage_resp = client.patch(
                f"/api/v1/crm/leads/{created_lead_id}/stage",
                headers=sales1_headers,
                json={
                    "to_stage_code": "CONTACTED",
                    "change_note": "Confirmed campaign objectives on discovery call.",
                },
            )
            assert stage_resp.status_code == 200, stage_resp.text
            assert stage_resp.json()["data"]["current_stage_code"] == "CONTACTED"

            sales2_login = client.post(
                "/api/v1/auth/login",
                json={"email": "sales2@mip.vn", "password": "Mip@2026"},
            )
            assert sales2_login.status_code == 200, sales2_login.text
            sales2_headers = {"Authorization": f"Bearer {sales2_login.json()['access_token']}"}
            assert (
                client.get(f"/api/v1/crm/leads/{created_lead_id}", headers=sales2_headers).status_code
                == 403
            )
            assert client.get("/api/v1/crm/leads", headers=analyst_headers).status_code == 403

            # =================================================================
            # WORKFLOW 5: Anonymous Funnel Summary & Governance Audit Trail
            # =================================================================
            funnel_summary = client.get(
                "/api/v1/analytics/lead-funnel-summary",
                headers=analyst_headers,
            )
            assert funnel_summary.status_code == 200, funnel_summary.text
            assert intake_email not in funnel_summary.text
            assert intake_phone not in funnel_summary.text

            admin_login = client.post(
                "/api/v1/auth/login",
                json={"email": "admin@mip.vn", "password": "Mip@2026"},
            )
            assert admin_login.status_code == 200, admin_login.text
            admin_headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}

            audit_resp = client.get("/api/v1/admin/audit-logs?limit=100", headers=admin_headers)
            assert audit_resp.status_code == 200, audit_resp.text
            audit_actions = {item["action"] for item in audit_resp.json()["data"]}
            for expected_action in (
                "CONSULTATION_REQUEST_RECEIVED",
                "LEAD_ASSIGNED",
                "INTERACTION_CREATED",
                "LEAD_STAGE_CHANGED",
            ):
                assert expected_action in audit_actions, f"Missing audit action: {expected_action}"
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)
        engine.dispose()
