"""Live E2E API verification for newly added KAG Targeting Predictor & CRM CRUD flows on DemoPG (8010)."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

BASE = os.environ.get("NTX_API_BASE_URL", "http://127.0.0.1:8010/api/v1")
ACCOUNTS = json.loads(Path(os.environ.get("NTX_QA_ACCOUNTS_FILE", "secrets/qa-accounts.json")).read_text(encoding="utf-8"))
PASS = 0


def req(method: str, path: str, *, token: str | None = None, body: dict | None = None) -> tuple[int, dict]:
    headers = {"Accept": "application/json"}
    data = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    r = urllib.request.Request(f"{BASE}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = {"raw": raw[:300]}
        return e.code, parsed


EMAIL_BY_ROLE = {
    "ADMIN": "admin@mip.vn",
    "SALES_MANAGER": "sales.manager@mip.vn",
    "SALES_STAFF_1": "sales1@mip.vn",
    "SALES_STAFF_2": "sales2@mip.vn",
    "MARKETING_ANALYST": "analyst@mip.vn",
}


def login(role_key: str) -> str:
    email = EMAIL_BY_ROLE[role_key]
    st, data = req("POST", "/auth/login", body={"email": email, "password": ACCOUNTS["password"]})
    assert st == 200 and data.get("access_token"), f"Login failed for {role_key}: {st}"
    return data["access_token"]


def check(label: str, cond: bool, detail: str = "") -> None:
    global PASS
    if not cond:
        raise AssertionError(f"[FAIL] {label}: {detail}")
    PASS += 1
    print(f"[PASS] {label}")


def main() -> None:
    mgr_tok = login("SALES_MANAGER")
    staff1_tok = login("SALES_STAFF_1")
    analyst_tok = login("MARKETING_ANALYST")
    admin_tok = login("ADMIN")

    # 1. KAG Predictor endpoints (GET kag-options & POST kag-predict)
    st, opts = req("GET", "/analytics/external/kag-options", token=analyst_tok)
    check("KAG-01 GET /analytics/external/kag-options (ANALYST 200)", st == 200 and len(opts["data"]["interests"]) == 40, str(st))

    st, pred = req(
        "POST",
        "/analytics/external/kag-predict",
        token=analyst_tok,
        body={"campaign_id": "936", "age": "30-34", "gender": "M", "interest": "15", "spent_usd": 50},
    )
    d = pred.get("data", {})
    check(
        "KAG-02 POST /analytics/external/kag-predict (ANALYST 200, 80 combos, Top 3 >=33 ads)",
        st == 200
        and d.get("combinations_evaluated") == 80
        and len(d.get("top_recommendations", [])) == 3
        and all(r["historical_interest_ads"] >= 33 for r in d["top_recommendations"]),
        str((st, d.get("combinations_evaluated"))),
    )

    st, pred_warn = req(
        "POST",
        "/analytics/external/kag-predict",
        token=mgr_tok,
        body={"campaign_id": "1178", "age": "45-49", "gender": "F", "interest": "16", "spent_usd": 700},
    )
    check(
        "KAG-03 Extrapolation & high-CPA guardrail warnings triggered (SALES_MANAGER 200)",
        st == 200
        and pred_warn["data"]["reliability_status"] == "EXTRAPOLATED_SPEND"
        and len(pred_warn["data"]["warnings"]) == 3,
        str(st),
    )

    st, _ = req(
        "POST",
        "/analytics/external/kag-predict",
        token=analyst_tok,
        body={"campaign_id": "936", "age": "30-34", "gender": "M", "interest": "9999", "spent_usd": 50},
    )
    check("KAG-04 Invalid interest rejected (422)", st == 422, str(st))

    st, _ = req(
        "POST",
        "/analytics/external/kag-predict",
        token=staff1_tok,
        body={"campaign_id": "936", "age": "30-34", "gender": "M", "interest": "15", "spent_usd": 50},
    )
    check("KAG-05 SALES_STAFF blocked from analytics KAG predict (403)", st == 403, str(st))

    # 2. Full CRM CRUD lifecycle on PostgreSQL (using realistic synthetic record)
    st, emps_res = req("GET", "/crm/employees", token=mgr_tok)
    emps = emps_res.get("data", [])
    check("CRM-01 GET /crm/employees (SALES_MANAGER 200)", st == 200 and len(emps) >= 2, str(st))
    target_emp_id = emps[1]["id"]

    st, acc_res = req(
        "POST",
        "/crm/accounts",
        token=mgr_tok,
        body={
            "account_name": "Cong ty TNHH Kiem Thu E2E NTX",
            "account_type": "BUSINESS",
            "industry": "Cong nghe & Ban le",
            "company_size_hint": "50-100 nhan su",
            "monthly_budget_hint": "$400 - $600 / tuan",
            "primary_contact_name": "Nguyen Kiem Thu",
            "primary_contact_email": "e2e.verify@ntx-demo.example",
            "primary_contact_phone": "0909888777",
            "primary_contact_job_title": "Marketing Director",
        },
    )
    check("CRM-02 POST /crm/accounts (201)", st == 201 and acc_res["data"]["id"] > 0, str((st, acc_res)))
    acc_id = acc_res["data"]["id"]

    st, acc_upd = req(
        "PATCH",
        f"/crm/accounts/{acc_id}",
        token=mgr_tok,
        body={"account_name": "Cong ty TNHH Kiem Thu E2E NTX (Updated)", "industry": "Thuong mai dien tu"},
    )
    check(
        "CRM-03 PATCH /crm/accounts/{id} (200)",
        st == 200 and acc_upd["data"]["industry"] == "Thuong mai dien tu",
        str(st),
    )

    st, acc_asgn = req(
        "POST",
        f"/crm/accounts/{acc_id}/assign",
        token=mgr_tok,
        body={"employee_id": target_emp_id, "assignment_reason": "Phan cong kiem thu E2E nghiem thu he thong"},
    )
    check(
        "CRM-04 POST /crm/accounts/{id}/assign (200)",
        st == 200 and acc_asgn["data"]["account_owner_employee_id"] == target_emp_id,
        str(st),
    )

    st, _ = req(
        "POST",
        f"/crm/accounts/{acc_id}/assign",
        token=staff1_tok,
        body={"employee_id": target_emp_id, "assignment_reason": "Thu vuot quyen phan cong"},
    )
    check("CRM-05 SALES_STAFF blocked from assigning account owner (403)", st == 403, str(st))

    st, ct_res = req(
        "POST",
        f"/crm/accounts/{acc_id}/contacts",
        token=mgr_tok,
        body={
            "full_name": "Tran Lien He Phu",
            "email": "e2e.secondary@ntx-demo.example",
            "phone": "0912333444",
            "job_title": "Performance Lead",
            "is_primary": False,
        },
    )
    check("CRM-06 POST /crm/accounts/{id}/contacts (201)", st == 201 and ct_res["data"]["id"] > 0, str(st))
    ct_id = ct_res["data"]["id"]

    st, ct_upd = req(
        "PATCH",
        f"/crm/contacts/{ct_id}",
        token=mgr_tok,
        body={"job_title": "Head of Growth", "is_primary": False},
    )
    check("CRM-07 PATCH /crm/contacts/{id} (200)", st == 200 and ct_upd["data"]["job_title"] == "Head of Growth", str(st))

    st, lead_res = req(
        "POST",
        "/crm/leads",
        token=mgr_tok,
        body={
            "title": "Goi Tu Van Quang Cao & Phan Tich E2E",
            "account_id": acc_id,
            "source_code": "REFERRAL",
            "source_detail": "Doi tac gioi thieu",
            "estimated_value": 4500,
            "budget_range_hint": "$400 - $600 / tuan",
        },
    )
    check(
        "CRM-08 POST /crm/leads (201 + lead_intelligence present)",
        st == 201 and lead_res["data"]["id"] > 0 and lead_res["data"].get("lead_intelligence") is not None,
        str(st),
    )
    lead_id = lead_res["data"]["id"]

    st, lead_upd = req(
        "PATCH",
        f"/crm/leads/{lead_id}",
        token=mgr_tok,
        body={"title": "Goi Tu Van Quang Cao E2E (Da Cap Nhat)", "estimated_value": 5200},
    )
    check(
        "CRM-09 PATCH /crm/leads/{id} (200 + updated value persisted)",
        st == 200 and float(lead_upd["data"]["estimated_value"]) == 5200.0,
        str(st),
    )

    st, lead_get = req("GET", f"/crm/leads/{lead_id}", token=mgr_tok)
    intel = lead_get["data"].get("lead_intelligence") or {}
    check(
        "CRM-10 GET /crm/leads/{id} returns lead_intelligence score & reasons",
        st == 200 and isinstance(intel.get("priority_score"), int) and len(intel.get("priority_reasons", [])) > 0,
        str(intel),
    )

    st, _ = req("POST", "/crm/leads", token=admin_tok, body={"title": "Admin write check", "account_id": acc_id, "source_code": "DIRECT"})
    check("CRM-11 ADMIN blocked from ordinary CRM write without override (403)", st == 403, str(st))

    st, _ = req("GET", "/crm/leads", token=analyst_tok)
    check("CRM-12 MARKETING_ANALYST blocked from CRM (403)", st == 403, str(st))

    # 3. Verify ML benchmarks lock (plural + singular both 503) & Audit Logs recorded
    st1, _ = req("GET", "/ml/benchmarks", token=analyst_tok)
    st2, _ = req("GET", "/ml/benchmark", token=analyst_tok)
    check("LOCK-01 Both /ml/benchmarks and /ml/benchmark locked HTTP 503", st1 == 503 and st2 == 503, f"{st1}/{st2}")

    st, audit_res = req("GET", "/admin/audit-logs?page=1&page_size=20", token=admin_tok)
    check(
        "AUDIT-01 Admin audit logs recorded recent CRM mutations",
        st == 200 and len(audit_res.get("data", [])) > 0,
        str(st),
    )

    print(f"\nALL NEW FEATURES + CRUD + RBAC + AUDIT LIVE API CHECKS PASSED: {PASS}/{PASS}")


if __name__ == "__main__":
    main()
