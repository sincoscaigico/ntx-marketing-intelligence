import hashlib
import os
import pathlib
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

REPO = pathlib.Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend"
FRONTEND = REPO / "frontend"

sys.path.insert(0, str(BACKEND))
os.environ["MIP_APP_ENV"] = "testing"
os.environ["MIP_REQUIRE_POSTGRESQL"] = "0"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["JWT_SECRET_KEY"] = "blite-offline-verification-secret-key-32-bytes!!"
os.environ.pop("GEMINI_API_KEY", None)

from app.schemas.decision_support import DecisionExplanationRequest, WhatIfScenarioRequest
from app.services.decision_support_service import generate_advisor_explanation, run_what_if_scenario
from app.services.external_benchmark_service import get_kag_benchmark_report, get_uci_lead_scoring_benchmark
from app.services.lead_scoring_service import compute_lead_intelligence


def test_external_benchmarks() -> None:
    kag = get_kag_benchmark_report()
    assert kag["kpis"]["row_count"] == 1143
    assert kag["kpis"]["total_impressions"] == 213434828
    assert kag["kpis"]["total_clicks"] == 38165
    assert kag["kpis"]["weighted_ctr_pct"] > 0
    assert kag["ml_benchmark"]["approved_conversion"]["holdout_test20"]["ridge_alpha_10"]["r2"] > 0.30
    print("[PASS] T01 KAG Facebook Ads benchmark (1,143 rows, weighted CTR/CVR/CPC/CPA & Ridge holdout)")

    uci = get_uci_lead_scoring_benchmark()
    assert uci["row_count"] == 41188
    assert uci["dropped_leakage_columns"] == ["duration"]
    assert uci["stratified_80_20_evaluation"]["logistic_regression_balanced"]["roc_auc"] > 0.79
    assert uci["chronological_temporal_80_20_evaluation"]["logistic_regression_balanced"]["roc_auc"] > 0.73
    print("[PASS] T02 UCI Bank Marketing lead scoring benchmark (41,188 rows, duration dropped, temporal & stratified AUC)")


def test_lead_scoring_and_sla() -> None:
    now = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)

    hot_lead = SimpleNamespace(
        current_stage_code="NEGOTIATION",
        estimated_value=5000.0,
        budget_range_hint="$400-$600",
        creation_mode="PUBLIC_FORM",
        source=SimpleNamespace(code="WEBSITE"),
        customer_need=SimpleNamespace(primary_objective="Tối ưu ROAS", pain_points="CPA cao"),
        interactions=[SimpleNamespace(id=1), SimpleNamespace(id=2)],
        follow_ups=[],
        lead_owner_employee_id=2,
        updated_at=now - timedelta(hours=12),
        created_at=now - timedelta(days=2),
    )
    r_hot = compute_lead_intelligence(hot_lead, now_utc=now)
    assert r_hot["priority_tier"] == "HIGH" and r_hot["priority_score"] >= 85 and not r_hot["sla_overdue"], r_hot

    overdue_lead = SimpleNamespace(
        current_stage_code="CONTACTED",
        estimated_value=2500.0,
        budget_range_hint=None,
        creation_mode="MANUAL_INTERNAL",
        source=SimpleNamespace(code="FACEBOOK"),
        customer_need=None,
        interactions=[SimpleNamespace(id=1)],
        follow_ups=[SimpleNamespace(status="PENDING", due_at=now - timedelta(days=2))],
        lead_owner_employee_id=3,
        updated_at=now - timedelta(days=5),
        created_at=now - timedelta(days=7),
    )
    r_ov = compute_lead_intelligence(overdue_lead, now_utc=now)
    assert r_ov["sla_overdue"] is True and r_ov["overdue_followup_count"] == 1 and r_ov["sla_alert_message"], r_ov

    closed_lead = SimpleNamespace(
        current_stage_code="WON",
        estimated_value=6000.0,
        budget_range_hint=None,
        creation_mode="MANUAL_INTERNAL",
        source=SimpleNamespace(code="REFERRAL"),
        customer_need=None,
        interactions=[],
        follow_ups=[],
        lead_owner_employee_id=2,
        updated_at=now - timedelta(days=10),
        created_at=now - timedelta(days=20),
    )
    r_cl = compute_lead_intelligence(closed_lead, now_utc=now)
    assert r_cl["priority_tier"] == "CLOSED" and r_cl["sla_overdue"] is False, r_cl
    print("[PASS] T03 CRM Lead Scoring & SLA Overdue logic (HIGH / SLA_OVERDUE / CLOSED)")


def test_dss_upgrades() -> None:
    req = WhatIfScenarioRequest(
        funnel="TOFU",
        retargeting="Standard",
        audience="Lookalike_1%",
        creative="Low",
        spend=250.0,
        roas_assumption_mode="historical_config_blended",
        prediction_mode="configuration_estimate",
        scenario_name="Test TOFU Standard Low",
    )
    wf = run_what_if_scenario(req, db=None)
    be = wf["decision_engine"]["break_even_analysis"]
    assert be["break_even_configured"] is False
    assert be["break_even_status_label"] == "CHUA_CAU_HINH_BIEN_LOI_NHUAN"
    assert "Chưa cấu hình biên lợi nhuận gộp" in be["break_even_status_vi"]
    alts = wf.get("recommended_alternatives") or []
    assert len(alts) >= 1, f"Expected better alternatives for Standard/Low, got {alts}"
    assert any(a["predicted_roas_delta"] > 0.5 or a["predicted_conversions_delta"] > 0.5 for a in alts), alts
    print(f"[PASS] T04 What-If auto-alternatives ({len(alts)} suggestions) & explicit missing break-even label")

    adv = generate_advisor_explanation(
        DecisionExplanationRequest(
            scenario_request=WhatIfScenarioRequest(
                funnel="MOFU",
                retargeting="Dynamic",
                audience="Custom",
                creative="High",
                spend=300.0,
                roas_assumption_mode="historical_config_blended",
                prediction_mode="configuration_estimate",
                scenario_name="MOFU Dynamic High",
            ),
            user_question="Với biên lợi nhuận gộp 45%, chiến dịch này có đạt ngưỡng ROAS hòa vốn không? Những rủi ro nào cần lưu ý khi mở rộng ngân sách?",
        ),
        db=None,
    )
    qa = adv["question_analysis"]
    assert qa["extracted_gross_margin_pct"] == 45.0, qa
    assert qa["computed_break_even_roas"] == 2.22, qa
    assert "2.22x" in adv["explanation"]["summary"], adv["explanation"]["summary"]
    assert "Trả lời câu hỏi trọng tâm" in adv["explanation"]["summary"]
    print("[PASS] T05 Decision Advisor deterministic user_question parsing (45% margin -> 2.22x break-even + risk answer)")


def test_frontend_suite() -> None:
    npx_cmd = ["cmd", "/c", "npx"] if os.name == "nt" else ["npx"]
    npm_cmd = ["cmd", "/c", "npm"] if os.name == "nt" else ["npm"]
    cmds = [
        ("tsc --noEmit", [*npx_cmd, "tsc", "--noEmit"]),
        ("npm run build", [*npm_cmd, "run", "build"]),
        ("verify_phase3g3d", ["node", "tests/verify_phase3g3d.mjs"]),
        ("ac02-ml-offline", ["node", "tests/ac02-ml-offline.test.mjs"]),
        ("ac02-u1-auth-offline", ["node", "tests/ac02-u1-auth-offline.test.mjs"]),
        ("ac02-u4-contracts-offline", ["node", "tests/ac02-u4-contracts-offline.test.mjs"]),
    ]
    for label, cmd in cmds:
        p = subprocess.run(cmd, cwd=str(FRONTEND), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        if p.returncode != 0:
            print(f"[FAIL] {label} EXIT={p.returncode}")
            print(p.stdout[-1500:])
            print(p.stderr[-1500:])
            sys.exit(1)
        print(f"[PASS] FE {label} (EXIT=0)")


def check_protected_csv_and_artifacts() -> None:
    csv_sha = hashlib.sha256((REPO / "data/raw/Coffeeshop_Personalization_Campaign_Data.csv").read_bytes()).hexdigest().upper()
    assert csv_sha == "9B0BC4B5F074255C51FB71943662C0ECA9D42580D3B42C66FAAA9EFFD3B0031F", csv_sha
    print("[PASS] T06 Canonical Coffeeshop CSV SHA-256 unchanged (9B0BC4B5...31F)")


if __name__ == "__main__":
    test_external_benchmarks()
    test_lead_scoring_and_sla()
    test_dss_upgrades()
    check_protected_csv_and_artifacts()
    test_frontend_suite()
    print("\nALL B-LITE BACKEND + FRONTEND OFFLINE CHECKS PASSED 100%!")
