"""Comprehensive live 4-role / 5-account E2E API verification against isolated PG stack (127.0.0.1:8010 ONLY).

Never prints tokens, passwords, or PII.
"""

from __future__ import annotations

import json
import os
import pathlib
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("NTX_API_BASE_URL", "http://127.0.0.1:8010/api/v1")
QA_FILE = pathlib.Path(os.environ.get("NTX_QA_ACCOUNTS_FILE", "secrets/qa-accounts.json"))


def req(path: str, *, method: str = "GET", body: dict | None = None, token: str | None = None) -> tuple[int, dict]:
    url = f"{BASE}{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    r = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=15) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(raw) if raw.strip() else {}
        except Exception:
            return e.code, {"raw": raw[:200]}


def main() -> None:
    qa = json.loads(QA_FILE.read_text(encoding="utf-8"))
    pw = qa["password"]
    results = []

    def check(name: str, cond: bool, detail: str = "") -> None:
        status = "PASS" if cond else "FAIL"
        results.append((name, status, detail))
        print(f"[{status}] {name}" + (f" — {detail}" if detail else ""))

    # 1. Login all 5 accounts
    tokens = {}
    for email in ["admin@mip.vn", "sales.manager@mip.vn", "sales1@mip.vn", "sales2@mip.vn", "analyst@mip.vn"]:
        st, body = req("/auth/login", method="POST", body={"email": email, "password": pw})
        check(f"Login {email}", st == 200 and bool(body.get("access_token")), f"HTTP {st}")
        if st == 200:
            tokens[email] = body["access_token"]
            st_me, body_me = req("/auth/me", token=tokens[email])
            me_obj = body_me.get("user") or body_me.get("data") or body_me
            check(f"/auth/me {email}", st_me == 200 and me_obj.get("email") == email, f"role={me_obj.get('role_code')}")

    adm = tokens["admin@mip.vn"]
    mgr = tokens["sales.manager@mip.vn"]
    s1 = tokens["sales1@mip.vn"]
    s2 = tokens["sales2@mip.vn"]
    anl = tokens["analyst@mip.vn"]

    # 2. Strict RBAC Matrix (403 checks + Staff1 vs Staff2 isolation)
    st, _ = req("/crm/leads", token=anl)
    check("RBAC Analyst blocked from /crm/leads", st == 403, f"HTTP {st}")
    st, _ = req("/crm/accounts", token=anl)
    check("RBAC Analyst blocked from /crm/accounts", st == 403, f"HTTP {st}")
    st, _ = req("/analytics/summary", token=s1)
    check("RBAC SalesStaff blocked from /analytics/summary", st == 403, f"HTTP {st}")
    st, _ = req("/ml/explainability", token=s1)
    check("RBAC SalesStaff blocked from /ml/explainability", st == 403, f"HTTP {st}")
    st, _ = req("/crm/contact-inquiries", token=s1)
    check("RBAC SalesStaff blocked from /crm/contact-inquiries", st == 403, f"HTTP {st}")

    st_s1, b_s1 = req("/crm/leads?page=1&page_size=50", token=s1)
    st_s2, b_s2 = req("/crm/leads?page=1&page_size=50", token=s2)
    s1_ids = {x["id"] for x in b_s1.get("data", [])}
    s2_ids = {x["id"] for x in b_s2.get("data", [])}
    check("RBAC Sales1 vs Sales2 leads disjoint", st_s1 == 200 and st_s2 == 200 and len(s1_ids & s2_ids) == 0 and len(s1_ids) > 0 and len(s2_ids) > 0, f"s1={len(s1_ids)}, s2={len(s2_ids)}")
    if s2_ids:
        other_id = next(iter(s2_ids))
        st_x, _ = req(f"/crm/leads/{other_id}", token=s1)
        check("RBAC Sales1 blocked from Sales2 lead detail", st_x in (403, 404), f"HTTP {st_x}")

    st_acc, b_acc = req("/crm/accounts?page=1&page_size=50", token=s1)
    tiers = {a.get("access_tier") for a in b_acc.get("data", [])}
    check("CRM 2-tier masked shared directory for Sales1", st_acc == 200 and "FULL" in tiers and "SHARED_MASKED" in tiers, f"tiers={sorted(tiers)}")

    # 3. CRM Lead Scoring & SLA + Dashboards
    st_mgr_l, b_mgr_l = req("/crm/leads?page=1&page_size=50", token=mgr)
    leads_mgr = b_mgr_l.get("data", [])
    has_intel = all(isinstance(l.get("lead_intelligence"), dict) for l in leads_mgr)
    sla_cnt = sum(1 for l in leads_mgr if l.get("lead_intelligence", {}).get("sla_overdue"))
    hi_cnt = sum(1 for l in leads_mgr if l.get("lead_intelligence", {}).get("priority_tier") == "HIGH")
    check("CRM Lead Intelligence on list", st_mgr_l == 200 and has_intel and sla_cnt >= 2 and hi_cnt >= 2, f"total={len(leads_mgr)}, high={hi_cnt}, sla_overdue={sla_cnt}")

    if leads_mgr:
        st_ld, b_ld = req(f"/crm/leads/{leads_mgr[0]['id']}", token=mgr)
        check("CRM Lead Intelligence on detail", st_ld == 200 and isinstance(b_ld.get("data", {}).get("lead_intelligence"), dict), f"HTTP {st_ld}")

    st_dash, _ = req("/crm/dashboard/summary", token=mgr)
    check("CRM Dashboard Summary (Manager)", st_dash == 200, f"HTTP {st_dash}")
    st_aud_adm, _ = req("/admin/audit-logs?page=1&page_size=10", token=adm)
    check("Admin Audit Logs", st_aud_adm == 200, f"HTTP {st_aud_adm}")
    st_aud_mgr, _ = req("/crm/audit-logs?page=1&page_size=10", token=mgr)
    check("Manager CRM Audit Logs", st_aud_mgr == 200, f"HTTP {st_aud_mgr}")

    # 4. Analytics + External KAG & UCI Benchmarks
    for ep in [
        "/analytics/summary",
        "/analytics/funnel",
        "/analytics/audience",
        "/analytics/retargeting",
        "/analytics/creative",
        "/analytics/timeline",
        "/analytics/campaign-performance",
        "/analytics/segmentation",
        "/analytics/data-quality",
        "/analytics/kpi-governance",
        "/analytics/lead-funnel-summary",
        "/analytics/external/kag-benchmark",
        "/analytics/external/uci-lead-scoring",
    ]:
        st, body = req(ep, token=anl)
        check(f"GET {ep}", st == 200, f"HTTP {st}")

    # 5. ML & Decision Support (including B-Lite fixes & BG-02 lock)
    st_p, b_p = req(
        "/ml/predictions",
        method="POST",
        token=anl,
        body={
            "funnel": "BOFU",
            "retargeting": "Dynamic",
            "audience": "Custom",
            "creative": "High",
            "spend": 300.0,
            "prediction_mode": "configuration_estimate",
        },
    )
    check("POST /ml/predictions (Config)", st_p == 200 and b_p.get("predictions", {}).get("predicted_roas", 0) > 2.5, f"HTTP {st_p}")

    st_xai, _ = req("/ml/explainability", token=anl)
    check("GET /ml/explainability", st_xai == 200, f"HTTP {st_xai}")
    st_diag, _ = req("/ml/diagnostics", token=anl)
    check("GET /ml/diagnostics", st_diag == 200, f"HTTP {st_diag}")
    st_bmk1, _ = req("/ml/benchmarks", token=anl)
    st_bmk2, _ = req("/ml/benchmark", token=anl)
    check("BG-02 Benchmarks locked (plural & singular 503)", st_bmk1 == 503 and st_bmk2 == 503, f"plural={st_bmk1}, singular={st_bmk2}")

    st_wf, b_wf = req(
        "/decision-support/what-if",
        method="POST",
        token=anl,
        body={
            "funnel": "TOFU",
            "retargeting": "Standard",
            "audience": "Lookalike_1%",
            "creative": "Low",
            "spend": 250.0,
            "roas_assumption_mode": "historical_config_blended",
            "prediction_mode": "configuration_estimate",
            "scenario_name": "E2E TOFU Test",
        },
    )
    alts = b_wf.get("recommended_alternatives") or []
    be_lbl = (b_wf.get("decision_engine") or {}).get("break_even_analysis", {}).get("break_even_status_label")
    check("POST /decision-support/what-if (alternatives + break_even label)", st_wf == 200 and len(alts) >= 1 and be_lbl == "CHUA_CAU_HINH_BIEN_LOI_NHUAN", f"HTTP {st_wf}, alts={len(alts)}, be={be_lbl}")

    st_adv, b_adv = req(
        "/decision-explanations",
        method="POST",
        token=anl,
        body={
            "scenario_request": {
                "funnel": "MOFU",
                "retargeting": "Dynamic",
                "audience": "Custom",
                "creative": "High",
                "spend": 300.0,
                "roas_assumption_mode": "historical_config_blended",
                "prediction_mode": "configuration_estimate",
                "scenario_name": "E2E MOFU Advisor",
            },
            "user_question": "Với biên lợi nhuận gộp 45%, chiến dịch này có đạt ngưỡng ROAS hòa vốn không?",
        },
    )
    qa_res = b_adv.get("question_analysis") or {}
    check("POST /decision-support/advisor (user_question 45% -> 2.22x)", st_adv == 200 and qa_res.get("extracted_gross_margin_pct") == 45.0 and qa_res.get("computed_break_even_roas") == 2.22, f"HTTP {st_adv}, qa={qa_res.get('computed_break_even_roas')}")

    # Summary
    failed = [r for r in results if r[1] != "PASS"]
    print(f"\nE2E API SUMMARY: {len(results) - len(failed)}/{len(results)} PASS | FAIL={len(failed)}")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
