"""CRM Lead priority scoring and SLA overdue checks grounded in UCI Bank Marketing signals."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import inspect as sa_inspect

from app.core.security import ensure_utc, utc_now

STAGE_BASE_SCORE: dict[str, int] = {
    "NEW_LEAD": 30,
    "CONTACTED": 40,
    "QUALIFIED": 55,
    "CONSULTATION": 65,
    "PROPOSAL": 76,
    "NEGOTIATION": 86,
    "WON": 100,
    "LOST": 0,
}

# Max idle days before a stage triggers an SLA warning
STAGE_SLA_IDLE_DAYS: dict[str, int] = {
    "NEW_LEAD": 2,
    "CONTACTED": 3,
    "QUALIFIED": 4,
    "CONSULTATION": 5,
    "PROPOSAL": 5,
    "NEGOTIATION": 3,
}

HIGH_INTENT_SOURCES = frozenset({"WEBSITE", "REFERRAL", "PARTNER"})
DIRECT_RESPONSIVE_SOURCES = frozenset({"ZALO", "FACEBOOK", "GOOGLE_ADS"})


def compute_lead_intelligence(lead: Any, *, now_utc: datetime | None = None) -> dict[str, Any]:
    """Compute explainable Lead Priority Score (0-100) and SLA Overdue status for a CRM Lead."""
    now = ensure_utc(now_utc) if now_utc is not None else utc_now()
    stage = str(getattr(lead, "current_stage_code", "NEW_LEAD") or "NEW_LEAD").upper()

    # Check unloaded attributes safely so we never trigger unexpected lazy DB queries
    try:
        unloaded = sa_inspect(lead).unloaded
    except Exception:
        unloaded = set()

    interactions = [] if "interactions" in unloaded else list(getattr(lead, "interactions", None) or [])
    follow_ups = [] if "follow_ups" in unloaded else list(getattr(lead, "follow_ups", None) or [])
    customer_need = None if "customer_need" in unloaded else getattr(lead, "customer_need", None)
    source_obj = None if "source" in unloaded else getattr(lead, "source", None)
    source_code = str(getattr(source_obj, "code", "") or "").upper()

    updated_raw = getattr(lead, "updated_at", None) or getattr(lead, "created_at", None)
    days_since_update = 0
    if updated_raw is not None:
        upd_utc = ensure_utc(updated_raw)
        if upd_utc.tzinfo is None:
            upd_utc = upd_utc.replace(tzinfo=timezone.utc)
        delta = now - upd_utc
        days_since_update = max(0, int(delta.total_seconds() // 86400))

    # Count overdue pending follow-ups
    overdue_followups = 0
    pending_followups = 0
    for fu in follow_ups:
        st = str(getattr(fu, "status", "") or "").upper()
        if st == "PENDING":
            pending_followups += 1
            due_raw = getattr(fu, "due_at", None)
            if due_raw is not None:
                due_utc = ensure_utc(due_raw)
                if due_utc.tzinfo is None:
                    due_utc = due_utc.replace(tzinfo=timezone.utc)
                if due_utc < now:
                    overdue_followups += 1

    # Terminal stages (WON / LOST)
    if stage in {"WON", "LOST"}:
        return {
            "priority_score": 100 if stage == "WON" else 0,
            "priority_tier": "CLOSED",
            "priority_label": "Đã chốt thành công" if stage == "WON" else "Đã đóng (Thất bại)",
            "priority_reasons": [
                "Hồ sơ đã hoàn tất chu trình bán hàng."
                if stage == "WON"
                else "Hồ sơ đã đóng ở trạng thái Thất bại."
            ],
            "sla_overdue": False,
            "overdue_followup_count": 0,
            "days_since_update": days_since_update,
            "sla_alert_message": None,
            "scoring_basis": "NTX CRM Hybrid + UCI Bank Marketing (N=41,188, duration excluded)",
        }

    score = STAGE_BASE_SCORE.get(stage, 35)
    reasons: list[str] = []

    if stage in {"NEGOTIATION", "PROPOSAL"}:
        reasons.append(f"Giai đoạn cận chốt ({stage})")
    elif stage in {"CONSULTATION", "QUALIFIED"}:
        reasons.append(f"Đã thẩm định nhu cầu ({stage})")

    # 1. Commercial value signal
    est_val = getattr(lead, "estimated_value", None)
    est_num = float(est_val) if est_val is not None else 0.0
    if est_num >= 4000:
        score += 14
        reasons.append("Giá trị ước tính cao")
    elif est_num >= 2000:
        score += 8
        reasons.append("Giá trị cơ hội trung bình–cao")
    elif est_num > 0:
        score += 3
    elif getattr(lead, "budget_range_hint", None):
        score += 4

    # 2. Inbound / direct channel responsiveness (UCI cellular vs telephone transfer)
    creation_mode = str(getattr(lead, "creation_mode", "") or "").upper()
    if creation_mode == "PUBLIC_FORM" or source_code in HIGH_INTENT_SOURCES:
        score += 9
        reasons.append(f"Nguồn chủ động có ý định cao ({source_code or 'Biểu mẫu'})")
    elif source_code in DIRECT_RESPONSIVE_SOURCES:
        score += 5

    # 3. Profile completeness & active engagement cadence (UCI 1-3 touches optimal vs >=7 fatigue)
    if customer_need is not None and (
        getattr(customer_need, "primary_objective", None) or getattr(customer_need, "pain_points", None)
    ):
        score += 6
        reasons.append("Đã có hồ sơ nhu cầu rõ ràng")

    touch_count = len(interactions)
    if 1 <= touch_count <= 4:
        score += 6
        reasons.append(f"Nhịp tương tác tích cực ({touch_count} lần)")
    elif touch_count >= 7:
        score -= 8
        reasons.append(f"Tần suất tiếp cận cao ({touch_count} lần — rủi ro mỏi tương tác)")

    # 4. Unassigned risk & SLA overdue penalty/alert
    owner_id = getattr(lead, "lead_owner_employee_id", None)
    idle_limit = STAGE_SLA_IDLE_DAYS.get(stage, 4)
    sla_overdue = False
    sla_parts: list[str] = []

    if overdue_followups > 0:
        sla_overdue = True
        sla_parts.append(f"{overdue_followups} lịch chăm sóc quá hạn")
    if owner_id is None and days_since_update >= 1:
        sla_overdue = True
        sla_parts.append("chưa phân công phụ trách")
    if days_since_update > idle_limit:
        sla_overdue = True
        sla_parts.append(f"chưa cập nhật {days_since_update} ngày (ngưỡng {idle_limit} ngày)")
        score -= min(15, (days_since_update - idle_limit) * 3)

    if sla_overdue and overdue_followups > 0:
        # Boost urgency slightly so overdue high-value leads surface to the top
        score += 4

    final_score = max(5, min(98, int(round(score))))
    if final_score >= 70:
        tier = "HIGH"
        label = "Ưu tiên cao"
    elif final_score >= 45:
        tier = "MEDIUM"
        label = "Ưu tiên TB"
    else:
        tier = "LOW"
        label = "Ưu tiên thấp"

    if not reasons:
        reasons.append("Cơ hội mới tiếp nhận — cần liên hệ thẩm định ban đầu")

    sla_message = ("Quá hạn SLA: " + "; ".join(sla_parts)) if sla_parts else None

    return {
        "priority_score": final_score,
        "priority_tier": tier,
        "priority_label": label,
        "priority_reasons": reasons[:3],
        "sla_overdue": sla_overdue,
        "overdue_followup_count": overdue_followups,
        "days_since_update": days_since_update,
        "sla_alert_message": sla_message,
        "scoring_basis": "NTX CRM Hybrid + UCI Bank Marketing (N=41,188, duration excluded)",
    }
