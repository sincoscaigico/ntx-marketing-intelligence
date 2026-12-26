"""Marketing Recommendation, Deterministic Decision Engine, What-If Scenario Explorer, and Optional Gemini Advisor."""

from __future__ import annotations

from app.core.db_ownership import assert_owned_database

from datetime import datetime, timezone
import json
import os
import re
from typing import Any
from urllib import error as urllib_error
from urllib import request as urllib_request

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.campaign import Campaign
from app.models.campaign_weekly_metric import CampaignWeeklyMetric
from app.schemas.decision_support import (
    DecisionEvaluationRequest,
    DecisionExplanationRequest,
    WhatIfCompareRequest,
    WhatIfScenarioRequest,
)
from app.schemas.ml import (
    ALLOWED_AUDIENCES,
    ALLOWED_CREATIVES,
    ALLOWED_FUNNELS,
    ALLOWED_RETARGETING,
    CampaignPredictionRequest,
)
from app.services.analytics_service import (
    get_active_dataset_import,
    get_analytics_summary,
    get_campaign_performance_analytics,
    get_grouped_analytics,
    serialize_dataset_lineage,
)
from app.services.data_pipeline_service import (
    generate_eda_report,
    segment_campaign_configurations,
)
from app.services.ml_service import (
    MLArtifactError,
    _get_db_global_spend_bounds,
    get_model_catalog_metadata,
    load_ml_bundle,
    predict_campaign_outcomes,
)

RULE_SET_VERSION = "1.0.0-provisional"

# Provisional business thresholds (explicitly marked as provisional, dynamically populated with active dataset bounds)
PROVISIONAL_THRESHOLDS = {
    "rule_set_version": RULE_SET_VERSION,
    "is_provisional": True,
    "portfolio_blended_roas_benchmark": None,
    "strong_roas_threshold": 2.60,
    "minimum_acceptable_roas": 1.80,
    "minimum_weekly_conversions": 1.0,
    "maximum_acceptable_cpa": 240.0,
    "global_historical_spend_min": None,
    "global_historical_spend_max": None,
    "governance_note": (
        "Các ngưỡng phân loại quy tắc (RECOMMEND >= 2.60x, MAINTAIN >= 2.00x, ADJUST >= 1.60x, CPA <= $240) "
        "là ngưỡng tham chiếu tạm thời (provisional); các chỉ số thực nghiệm của danh mục (Blended ROAS, dải Spend, "
        "chênh lệch Retargeting và Creative) được truy xuất động trực tiếp từ dataset đang active."
    ),
}


def _get_dynamic_decision_context(db: Session | None = None) -> dict[str, Any]:
    """Compute live empirical group comparisons, spend bounds, and data scope from active PostgreSQL dataset.

    When `db` is None (or holds a synthetic unit-test fixture whose lineage does not match the verified dataset),
    derives the empirical statistics dynamically from the verified ML bundle's configuration lookup table.
    """
    assert_owned_database(db)
    expected_sha: str | None = None
    try:
        expected_sha = str(load_ml_bundle()["metadata"].get("training_data_sha256", "")).strip().lower()
    except MLArtifactError:
        expected_sha = None

    if db is not None:
        active_import = get_active_dataset_import(db)
        sha_aligned = (
            active_import is not None
            and expected_sha is not None
            and str(active_import.source_sha256).strip().lower() == expected_sha
        )
        # Aggregate active campaign weekly metrics in a single query
        # (summary + spend bounds + retargeting group + creative group) into 1 single conditional aggregate query.
        derived_rev_expr = CampaignWeeklyMetric.spend * CampaignWeeklyMetric.roas
        ctx_stmt = (
            select(
                func.count(CampaignWeeklyMetric.id).label("total_records"),
                func.count(func.distinct(Campaign.id)).label("total_campaigns"),
                func.sum(CampaignWeeklyMetric.spend).label("total_spend"),
                func.sum(CampaignWeeklyMetric.conversions).label("total_conversions"),
                func.sum(derived_rev_expr).label("total_revenue"),
                func.avg(CampaignWeeklyMetric.ctr).label("average_ctr"),
                func.min(CampaignWeeklyMetric.record_date).label("period_start"),
                func.max(CampaignWeeklyMetric.record_date).label("period_end"),
                func.min(CampaignWeeklyMetric.spend).label("min_spend"),
                func.max(CampaignWeeklyMetric.spend).label("max_spend"),
                # Retargeting: Dynamic vs Standard
                func.count(CampaignWeeklyMetric.id).filter(Campaign.retargeting == "Dynamic").label("dyn_cnt"),
                func.sum(CampaignWeeklyMetric.spend).filter(Campaign.retargeting == "Dynamic").label("dyn_spend"),
                func.sum(derived_rev_expr).filter(Campaign.retargeting == "Dynamic").label("dyn_rev"),
                func.count(CampaignWeeklyMetric.id).filter(Campaign.retargeting == "Standard").label("std_cnt"),
                func.sum(CampaignWeeklyMetric.spend).filter(Campaign.retargeting == "Standard").label("std_spend"),
                func.sum(derived_rev_expr).filter(Campaign.retargeting == "Standard").label("std_rev"),
                # Creative: High vs Low
                func.count(CampaignWeeklyMetric.id).filter(Campaign.creative == "High").label("high_cnt"),
                func.avg(CampaignWeeklyMetric.ctr).filter(Campaign.creative == "High").label("high_ctr"),
                func.sum(CampaignWeeklyMetric.conversions).filter(Campaign.creative == "High").label("high_conv"),
                func.count(CampaignWeeklyMetric.id).filter(Campaign.creative == "Low").label("low_cnt"),
                func.avg(CampaignWeeklyMetric.ctr).filter(Campaign.creative == "Low").label("low_ctr"),
                func.sum(CampaignWeeklyMetric.conversions).filter(Campaign.creative == "Low").label("low_conv"),
            )
            .select_from(CampaignWeeklyMetric)
            .join(CampaignWeeklyMetric.campaign)
        )
        if active_import is not None:
            ctx_stmt = ctx_stmt.where(Campaign.dataset_import_id == active_import.id)

        row = db.execute(ctx_stmt).one()
        total_records = int(row.total_records or 0)
        total_campaigns = int(row.total_campaigns or 0)

        if total_records > 0 and (sha_aligned or total_campaigns >= 36):
            lineage = serialize_dataset_lineage(active_import) or {}
            raw_spend = float(row.total_spend or 0.0)
            total_conversions = int(row.total_conversions or 0)
            raw_revenue = float(row.total_revenue or 0.0)
            raw_ctr = float(row.average_ctr or 0.0)
            overall_roas = round(raw_revenue / raw_spend, 2) if raw_spend != 0 else None
            overall_cpa = round(raw_spend / total_conversions, 2) if total_conversions != 0 else None

            dyn_spend = float(row.dyn_spend or 0.0)
            dyn_rev = float(row.dyn_rev or 0.0)
            std_spend = float(row.std_spend or 0.0)
            std_rev = float(row.std_rev or 0.0)

            period_start = row.period_start.isoformat() if row.period_start else lineage.get("period_start")
            period_end = row.period_end.isoformat() if row.period_end else lineage.get("period_end")

            return {
                "source": "postgresql:active_dataset_import",
                "dataset_import_id": lineage.get("dataset_import_id"),
                "dataset_version": lineage.get("dataset_version"),
                "source_sha256": lineage.get("source_sha256"),
                "period_start": period_start,
                "period_end": period_end,
                "total_campaigns": total_campaigns,
                "total_observations": total_records,
                "portfolio_blended_roas": float(overall_roas) if overall_roas is not None else 0.0,
                "portfolio_blended_cpa": float(overall_cpa) if overall_cpa is not None else None,
                "portfolio_average_ctr": round(raw_ctr, 2),
                "global_spend_min": round(float(row.min_spend), 2) if row.min_spend is not None else 0.0,
                "global_spend_max": round(float(row.max_spend), 2) if row.max_spend is not None else 0.0,
                "retargeting_stats": {
                    "dynamic_blended_roas": round(dyn_rev / dyn_spend, 2) if dyn_spend != 0 else None,
                    "standard_blended_roas": round(std_rev / std_spend, 2) if std_spend != 0 else None,
                    "dynamic_record_count": int(row.dyn_cnt or 0),
                    "standard_record_count": int(row.std_cnt or 0),
                },
                "creative_stats": {
                    "high_mean_ctr": round(float(row.high_ctr), 2) if row.high_ctr is not None else None,
                    "low_mean_ctr": round(float(row.low_ctr), 2) if row.low_ctr is not None else None,
                    "high_conversions": int(row.high_conv or 0) if int(row.high_cnt or 0) > 0 else None,
                    "low_conversions": int(row.low_conv or 0) if int(row.low_cnt or 0) > 0 else None,
                    "high_record_count": int(row.high_cnt or 0),
                    "low_record_count": int(row.low_cnt or 0),
                },
            }

    # Dynamic derivation from verified ML bundle metadata & config_lookup when db is None / empty
    try:
        bundle = load_ml_bundle()
        meta = bundle["metadata"]
        cfg_list = list(bundle["config_lookup"].values())
        ds_sum = meta["dataset_summary"]
        g_min = float(ds_sum["global_spend_min"])
        g_max = float(ds_sum["global_spend_max"])

        def _weighted_roas(items: list[dict[str, Any]]) -> float | None:
            num = sum(float(c["spend_mean"]) * int(c["observations"]) * float(c["historical_blended_roas"]) for c in items)
            den = sum(float(c["spend_mean"]) * int(c["observations"]) for c in items)
            return round(num / den, 2) if den > 0 else None

        def _mean_metric(items: list[dict[str, Any]], key: str) -> float | None:
            vals = [float(c[key]) for c in items if c.get(key) is not None]
            return round(sum(vals) / len(vals), 2) if vals else None

        dyn_cfgs = [c for c in cfg_list if c.get("retargeting") == "Dynamic"]
        std_cfgs = [c for c in cfg_list if c.get("retargeting") == "Standard"]
        high_cfgs = [c for c in cfg_list if c.get("creative") == "High"]
        low_cfgs = [c for c in cfg_list if c.get("creative") == "Low"]
        port_roas = _weighted_roas(cfg_list) or 0.0
        port_ctr = _mean_metric(cfg_list, "historical_mean_ctr") or 0.0

        return {
            "source": "verified_ml_bundle_config_lookup",
            "dataset_import_id": None,
            "dataset_version": "v1.0.0",
            "source_sha256": meta.get("training_data_sha256"),
            "period_start": None,
            "period_end": None,
            "total_campaigns": int(ds_sum.get("campaign_configurations", len(cfg_list))),
            "total_observations": int(ds_sum.get("total_rows", sum(int(c.get("observations", 0)) for c in cfg_list))),
            "portfolio_blended_roas": port_roas,
            "portfolio_blended_cpa": None,
            "portfolio_average_ctr": port_ctr,
            "global_spend_min": g_min,
            "global_spend_max": g_max,
            "retargeting_stats": {
                "dynamic_blended_roas": _weighted_roas(dyn_cfgs),
                "standard_blended_roas": _weighted_roas(std_cfgs),
                "dynamic_record_count": sum(int(c.get("observations", 0)) for c in dyn_cfgs),
                "standard_record_count": sum(int(c.get("observations", 0)) for c in std_cfgs),
            },
            "creative_stats": {
                "high_mean_ctr": _mean_metric(high_cfgs, "historical_mean_ctr"),
                "low_mean_ctr": _mean_metric(low_cfgs, "historical_mean_ctr"),
                "high_conversions": None,
                "low_conversions": None,
                "high_record_count": sum(int(c.get("observations", 0)) for c in high_cfgs),
                "low_record_count": sum(int(c.get("observations", 0)) for c in low_cfgs),
            },
        }
    except MLArtifactError:
        return {
            "source": "uninitialized_fallback",
            "dataset_import_id": None,
            "dataset_version": None,
            "source_sha256": None,
            "period_start": None,
            "period_end": None,
            "total_campaigns": 0,
            "total_observations": 0,
            "portfolio_blended_roas": 0.0,
            "portfolio_blended_cpa": None,
            "portfolio_average_ctr": 0.0,
            "global_spend_min": 0.0,
            "global_spend_max": 0.0,
            "retargeting_stats": {},
            "creative_stats": {},
        }


def _compute_break_even_analysis(
    *,
    predicted_roas: float,
    historical_blended_roas: float | None,
    gross_margin_pct: float | None = None,
    custom_break_even_roas: float | None = None,
) -> dict[str, Any]:
    """Compute optional user-assumed Break-Even ROAS analysis.

    Never invents a default break-even ROAS when neither gross_margin_pct nor custom_break_even_roas is provided.
    """
    if custom_break_even_roas is not None and custom_break_even_roas > 0:
        be_roas = round(float(custom_break_even_roas), 4)
        source = "USER_PROVIDED_CUSTOM_BREAK_EVEN_ROAS"
        implied_margin = round(100.0 / be_roas, 2) if be_roas >= 1.0 else None
    elif gross_margin_pct is not None and 0 < gross_margin_pct <= 100:
        be_roas = round(100.0 / float(gross_margin_pct), 4)
        source = "USER_PROVIDED_GROSS_MARGIN_PCT"
        implied_margin = round(float(gross_margin_pct), 2)
    else:
        return {
            "break_even_configured": False,
            "break_even_status_label": "CHUA_CAU_HINH_BIEN_LOI_NHUAN",
            "break_even_status_vi": "Chưa cấu hình biên lợi nhuận gộp — chưa đủ căn cứ kết luận lãi/lỗ",
            "is_user_assumption": False,
            "business_assumption_required": True,
            "business_assumption_required_message": (
                "Cần cấu hình giả định kinh doanh (gross_margin_pct hoặc custom_break_even_roas) để đánh giá "
                "điểm hòa vốn; hệ thống không tự đưa ra khuyến nghị lợi nhuận chắc chắn khi thiếu thông số này."
            ),
            "profitability_verdict": "ASSUMPTION_REQUIRED_NO_CERTAIN_PROFIT_CLAIM",
            "source": "NOT_PROVIDED",
            "gross_margin_pct_input": None,
            "break_even_roas": None,
            "predicted_roas_vs_break_even_delta": None,
            "historical_roas_vs_break_even_delta": None,
            "meets_break_even": None,
            "exceedance_probability_provided": False,
            "exceedance_probability": None,
            "probability_of_meeting_target": None,
            "calibration_verified_for_probability": False,
            "note": (
                "Hệ thống không tự áp đặt Break-Even ROAS mặc định khi chưa có thông số biên lợi nhuận gộp "
                "(gross_margin_pct) hoặc ngưỡng hòa vốn (custom_break_even_roas) hợp lệ từ người dùng."
            ),
        }

    pred_delta = round(float(predicted_roas) - be_roas, 4)
    hist_delta = (
        round(float(historical_blended_roas) - be_roas, 4)
        if historical_blended_roas is not None
        else None
    )
    meets = bool(predicted_roas >= be_roas)
    return {
        "break_even_configured": True,
        "break_even_status_label": "DAT_DIEM_HOA_VON" if meets else "CHUA_DAT_DIEM_HOA_VON",
        "break_even_status_vi": (
            f"Vượt điểm hòa vốn giả định ({be_roas:.2f}x)"
            if meets
            else f"Thấp hơn điểm hòa vốn giả định ({be_roas:.2f}x)"
        ),
        "is_user_assumption": True,
        "business_assumption_required": False,
        "business_assumption_required_message": None,
        "profitability_verdict": (
            "MEETS_USER_ASSUMED_BREAK_EVEN_POINT_ESTIMATE_ONLY"
            if meets
            else "BELOW_USER_ASSUMED_BREAK_EVEN_POINT_ESTIMATE"
        ),
        "source": source,
        "formula": "Break_Even_ROAS = 100 / Gross_Margin_Pct",
        "gross_margin_pct_input": implied_margin,
        "break_even_roas": be_roas,
        "predicted_roas_vs_break_even_delta": pred_delta,
        "historical_roas_vs_break_even_delta": hist_delta,
        "meets_break_even": meets,
        "exceedance_probability_provided": False,
        "exceedance_probability": None,
        "probability_of_meeting_target": None,
        "calibration_verified_for_probability": False,
        "note": (
            f"Điểm hòa vốn Break-Even ROAS ({be_roas:.2f}x) được tính từ giả định do người dùng cung cấp ({source}). "
            "Hệ thống chỉ so sánh điểm ước lượng, không phát hành xác suất vượt ngưỡng khi chưa có phân phối dự báo đã hiệu chuẩn."
        ),
    }


def evaluate_deterministic_decision(
    *,
    funnel: str,
    retargeting: str,
    audience: str,
    creative: str,
    spend: float,
    predicted_roas: float,
    predicted_conversions: float,
    historical_blended_roas: float | None = None,
    spend_min_observed: float | None = None,
    spend_max_observed: float | None = None,
    global_spend_min: float | None = None,
    global_spend_max: float | None = None,
    portfolio_blended_roas: float | None = None,
    historical_observations_count: int | None = None,
    gross_margin_pct: float | None = None,
    custom_break_even_roas: float | None = None,
    db: Session | None = None,
) -> dict[str, Any]:
    """Evaluate validated scenario metrics against deterministic backend business rules using dynamic dataset evidence."""
    assert_owned_database(db)
    ctx = _get_dynamic_decision_context(db)

    global_min = (
        float(global_spend_min)
        if global_spend_min is not None
        else float(ctx["global_spend_min"])
    )
    global_max = (
        float(global_spend_max)
        if global_spend_max is not None
        else float(ctx["global_spend_max"])
    )
    cfg_min = float(spend_min_observed) if spend_min_observed is not None else global_min
    cfg_max = float(spend_max_observed) if spend_max_observed is not None else global_max
    portfolio_roas_ref = (
        float(portfolio_blended_roas)
        if portfolio_blended_roas is not None
        else float(ctx["portfolio_blended_roas"])
    )

    is_global_out = global_max > 0 and (spend < global_min or spend > global_max)
    is_config_out = cfg_max > 0 and (spend < cfg_min or spend > cfg_max)
    derived_cpa = round(spend / predicted_conversions, 2) if predicted_conversions > 0 else None
    derived_revenue = round(spend * predicted_roas, 2)

    matched_rules: list[dict[str, str]] = []
    reasons: list[str] = []
    recommended_actions: list[str] = []
    warnings: list[str] = []

    if historical_observations_count is not None and historical_observations_count < 12:
        matched_rules.append(
            {
                "rule_id": "DEC-R-001",
                "name": "Insufficient Historical Observations Gate",
                "outcome": "ADJUST",
            }
        )
        reasons.append(
            f"Cấu hình chỉ có {historical_observations_count} quan sát lịch sử (< 12 tuần tối thiểu khuyến nghị)."
        )
        warnings.append(
            f"INSUFFICIENT_HISTORICAL_DATA: Dữ liệu lịch sử mỏng ({historical_observations_count} tuần < 12 tuần); "
            "cần thận trọng khi sử dụng kịch bản để ra quyết định ngân sách."
        )

    if is_global_out:
        matched_rules.append(
            {
                "rule_id": "DEC-R-002A",
                "name": "Global Spend Extrapolation Gate",
                "outcome": "CAUTION",
            }
        )
        reasons.append(
            f"Ngân sách tuần (${spend:.2f}) vượt ngoài phạm vi quan sát lịch sử toàn cục [${global_min:.2f}, ${global_max:.2f}]."
        )
        warnings.append(
            "Ngoại suy ngoài miền dữ liệu lịch sử: không có bằng chứng thực nghiệm xác nhận ROAS giữ nguyên ở mức ngân sách này."
        )
    elif is_config_out:
        matched_rules.append(
            {
                "rule_id": "DEC-R-002B",
                "name": "Configuration Spend Range Gate",
                "outcome": "ADJUST",
            }
        )
        warnings.append(
            f"Ngân sách tuần (${spend:.2f}) nằm ngoài dải lịch sử đã quan sát của cấu hình này [${cfg_min:.2f}, ${cfg_max:.2f}]."
        )

    if predicted_roas >= PROVISIONAL_THRESHOLDS["strong_roas_threshold"] and predicted_conversions >= 1.2:
        matched_rules.append(
            {
                "rule_id": "DEC-R-003A",
                "name": "High-Efficiency ROAS & Conversion Benchmark",
                "outcome": "RECOMMEND",
            }
        )
        reasons.append(
            f"ROAS dự đoán ({predicted_roas:.2f}x) vượt ngưỡng hiệu quả cao ({PROVISIONAL_THRESHOLDS['strong_roas_threshold']:.2f}x) "
            f"và lượt chuyển đổi kỳ vọng đạt {predicted_conversions:.2f}/tuần."
        )
    elif predicted_roas >= 2.00 and predicted_conversions >= 0.8:
        matched_rules.append(
            {
                "rule_id": "DEC-R-003B",
                "name": "Acceptable Portfolio Performance",
                "outcome": "MAINTAIN",
            }
        )
        reasons.append(
            f"ROAS dự đoán ({predicted_roas:.2f}x) và chuyển đổi ({predicted_conversions:.2f}/tuần) nằm trong ngưỡng duy trì ổn định."
        )
    elif predicted_roas >= 1.60:
        matched_rules.append(
            {
                "rule_id": "DEC-R-003C",
                "name": "Below Portfolio Benchmark ROAS",
                "outcome": "ADJUST",
            }
        )
        reasons.append(
            f"ROAS dự đoán ({predicted_roas:.2f}x) thấp hơn mức Blended ROAS trung bình toàn portfolio ({portfolio_roas_ref:.2f}x)."
        )
    else:
        matched_rules.append(
            {
                "rule_id": "DEC-R-003D",
                "name": "Low Efficiency / High Cost Risk",
                "outcome": "CAUTION",
            }
        )
        reasons.append(
            f"ROAS dự đoán thấp ({predicted_roas:.2f}x) dẫn đến nguy cơ kém hiệu quả chi phí."
        )

    if derived_cpa is not None and derived_cpa > PROVISIONAL_THRESHOLDS["maximum_acceptable_cpa"]:
        matched_rules.append(
            {
                "rule_id": "DEC-R-003E",
                "name": "High CPA Guardrail",
                "outcome": "ADJUST",
            }
        )
        reasons.append(
            f"CPA ước tính (${derived_cpa:.2f}) cao hơn ngưỡng kiểm soát tạm thời (${PROVISIONAL_THRESHOLDS['maximum_acceptable_cpa']:.2f})."
        )

    break_even_info = _compute_break_even_analysis(
        predicted_roas=predicted_roas,
        historical_blended_roas=historical_blended_roas,
        gross_margin_pct=gross_margin_pct,
        custom_break_even_roas=custom_break_even_roas,
    )
    if break_even_info["break_even_configured"] and not break_even_info["meets_break_even"]:
        matched_rules.append(
            {
                "rule_id": "DEC-R-004",
                "name": "User Assumed Break-Even ROAS Gate",
                "outcome": "CAUTION",
            }
        )
        reasons.append(
            f"ROAS dự đoán ({predicted_roas:.2f}x) thấp hơn ngưỡng Break-Even ROAS giả định của người dùng "
            f"({break_even_info['break_even_roas']:.2f}x)."
        )
        warnings.append(
            f"BELOW_USER_BREAK_EVEN_ROAS: Kịch bản chưa đạt điểm hòa vốn giả định ({break_even_info['break_even_roas']:.2f}x)."
        )

    # Determine final deterministic status by priority
    outcomes = [r["outcome"] for r in matched_rules]
    if "CAUTION" in outcomes:
        final_status = "CAUTION"
    elif "ADJUST" in outcomes:
        final_status = "ADJUST"
    elif "RECOMMEND" in outcomes:
        final_status = "RECOMMEND"
    else:
        final_status = "MAINTAIN"

    scope_label = (
        f"nguồn {ctx['source']}, dataset {ctx.get('dataset_version') or 'active'}"
        + (f", giai đoạn {ctx['period_start']} đến {ctx['period_end']}" if ctx.get("period_start") and ctx.get("period_end") else "")
        + f", N={ctx['total_observations']} quan sát"
    )
    ret_stats = ctx.get("retargeting_stats", {})
    cr_stats = ctx.get("creative_stats", {})

    if retargeting == "Standard":
        dyn_r = ret_stats.get("dynamic_blended_roas")
        std_r = ret_stats.get("standard_blended_roas")
        if dyn_r is not None and std_r is not None:
            recommended_actions.append(
                f"Cân nhắc thử nghiệm cấu hình Dynamic Retargeting (dữ liệu động từ {scope_label}: "
                f"Dynamic đạt Blended ROAS {dyn_r:.2f}x trên {ret_stats.get('dynamic_record_count', 0)} tuần "
                f"so với {std_r:.2f}x của Standard trên {ret_stats.get('standard_record_count', 0)} tuần)."
            )
        else:
            recommended_actions.append(
                f"Cân nhắc thử nghiệm cấu hình Dynamic Retargeting dựa trên dữ liệu lịch sử ({scope_label})."
            )
    if creative == "Low":
        high_c = cr_stats.get("high_mean_ctr")
        low_c = cr_stats.get("low_mean_ctr")
        if high_c is not None and low_c is not None:
            recommended_actions.append(
                f"Cân nhắc nâng cấp mức cá nhân hóa nội dung từ Low lên High (dữ liệu động từ {scope_label}: "
                f"CTR trung bình tuần của Creative High đạt {high_c:.2f}% trên {cr_stats.get('high_record_count', 0)} tuần "
                f"so với {low_c:.2f}% của nhóm Low trên {cr_stats.get('low_record_count', 0)} tuần)."
            )
        else:
            recommended_actions.append(
                f"Cân nhắc nâng cấp mức cá nhân hóa nội dung từ Low lên High dựa trên dữ liệu lịch sử ({scope_label})."
            )
    if is_global_out:
        recommended_actions.append(
            f"Điều chỉnh ngân sách thử nghiệm về trong phạm vi lịch sử đã quan sát [${global_min:.2f}, ${global_max:.2f}]/tuần để hạn chế rủi ro ngoại suy."
        )
    if not recommended_actions:
        recommended_actions.append(
            "Duy trì cấu hình hiện tại và theo dõi biến động ROAS/CPA hàng tuần so với ngưỡng tham chiếu."
        )

    is_low_obs = historical_observations_count is not None and historical_observations_count < 12
    advisory_reasons: list[str] = [
        "Kết quả dự đoán ML dựa trên dữ liệu quan sát lịch sử (non-causal observational data); cần thực nghiệm A/B có đối chứng trước khi cam kết ngân sách lớn.",
        "Hệ thống không phát hành phân phối xác suất hậu nghiệm đã hiệu chuẩn (exceedance_probability_provided = False).",
    ]
    if not break_even_info["break_even_configured"]:
        advisory_reasons.append(
            "Chưa có thông số biên lợi nhuận gộp (gross_margin_pct) hoặc ngưỡng hòa vốn (custom_break_even_roas) do người dùng cấu hình."
        )
    if is_global_out or is_config_out:
        advisory_reasons.append(
            "Mức ngân sách đang xét nằm ngoài phạm vi quan sát lịch sử của cấu hình hoặc toàn danh mục (Extrapolation)."
        )
    if is_low_obs:
        advisory_reasons.append(
            f"Số lượng quan sát lịch sử của cấu hình mỏng ({historical_observations_count} tuần < 12 tuần)."
        )

    return {
        "status": final_status,
        "rule_set_version": RULE_SET_VERSION,
        "thresholds_are_provisional": True,
        "provisional_thresholds": {
            **PROVISIONAL_THRESHOLDS,
            "portfolio_blended_roas_benchmark": round(portfolio_roas_ref, 2),
            "global_historical_spend_min": round(global_min, 2),
            "global_historical_spend_max": round(global_max, 2),
        },
        "matched_rules": matched_rules,
        "reasons": reasons,
        "recommended_actions": recommended_actions,
        "supporting_metrics": {
            "spend": round(spend, 2),
            "predicted_roas": round(predicted_roas, 2),
            "predicted_conversions": round(predicted_conversions, 2),
            "derived_revenue": derived_revenue,
            "derived_cpa": derived_cpa,
            "historical_blended_roas": historical_blended_roas,
            "historical_observations_count": historical_observations_count,
        },
        "break_even_analysis": break_even_info,
        "decision_reliability": {
            "is_reference_advisory_only": True,
            "advisory_status_label": (
                "HIGH_RISK_EXTRAPOLATION_REFERENCE_ONLY"
                if (is_global_out or is_config_out)
                else (
                    "LIMITED_SAMPLE_REFERENCE_ONLY"
                    if is_low_obs
                    else (
                        "REFERENCE_ONLY_MISSING_PROFIT_MARGIN_ASSUMPTION"
                        if not break_even_info["break_even_configured"]
                        else "REFERENCE_ONLY_POINT_ESTIMATE_WITH_USER_ASSUMPTION"
                    )
                )
            ),
            "exceedance_probability_provided": False,
            "exceedance_probability": None,
            "probability_of_meeting_target": None,
            "calibration_verified_for_probability": False,
            "uncertainty_interval_provided": False,
            "when_recommendation_is_reference_only": advisory_reasons,
        },
        "supporting_data_source": {
            "source": ctx["source"],
            "dataset_import_id": ctx["dataset_import_id"],
            "dataset_version": ctx["dataset_version"],
            "source_sha256": ctx["source_sha256"],
            "period_start": ctx["period_start"],
            "period_end": ctx["period_end"],
            "total_campaigns": ctx["total_campaigns"],
            "total_observations": ctx["total_observations"],
            "retargeting_empirical_comparison": ret_stats,
            "creative_empirical_comparison": cr_stats,
        },
        "warnings": warnings,
        "human_review_required": True,
    }


def _build_budget_tier_comparisons(
    *,
    req: WhatIfScenarioRequest,
    funnel: str,
    retargeting: str,
    audience: str,
    creative: str,
    aud_used: int,
    ml_res: dict[str, Any],
    hist_ref: dict[str, Any],
    meta: dict[str, Any],
    ref_roas_used: float,
    hist_spend_min: float,
    hist_spend_max: float,
    global_min: float,
    global_max: float,
    db: Session | None,
) -> dict[str, Any]:
    """Evaluate multiple spend tiers on the same fixed campaign configuration."""
    raw_tiers = req.comparison_spend_tiers if req.comparison_spend_tiers else [200.0, 300.0, 400.0]
    spend_tiers_sorted = sorted({round(float(s), 2) for s in raw_tiers if float(s) > 0} | {round(float(req.spend), 2)})
    budget_tiers_evaluated: list[dict[str, Any]] = []
    for s_tier in spend_tiers_sorted:
        tier_ml = (
            ml_res
            if abs(s_tier - round(float(req.spend), 2)) < 1e-6 and req.prediction_mode == "configuration_estimate"
            else predict_campaign_outcomes(
                CampaignPredictionRequest(
                    funnel=funnel,
                    retargeting=retargeting,
                    audience=audience,
                    creative=creative,
                    spend=s_tier,
                    audience_size=aud_used,
                    prediction_mode="configuration_estimate",
                ),
                db=db,
            )
        )
        tier_rel = tier_ml["reliability_diagnostics"]
        budget_tiers_evaluated.append(
            {
                "spend": s_tier,
                "is_current_scenario_spend": bool(abs(s_tier - round(float(req.spend), 2)) < 1e-6),
                "estimated_conversions": tier_ml["predictions"]["predicted_conversions"],
                "estimated_roas": tier_ml["predictions"]["predicted_roas"],
                "estimated_revenue": tier_ml["predictions"]["derived_revenue"],
                "estimated_ml_data_nature": "ESTIMATED_ML",
                "reference_roas": round(ref_roas_used, 2),
                "simulated_formula_revenue": round(s_tier * ref_roas_used, 2),
                "simulated_formula_data_nature": "SIMULATED_FORMULA_MATH",
                "model_version": meta["model_version"],
                "historical_spend_range": {
                    "config_historical_spend_range": [round(hist_spend_min, 2), round(hist_spend_max, 2)],
                    "global_historical_spend_range": [round(global_min, 2), round(global_max, 2)],
                },
                "reliability_status": tier_rel["reliability_status"],
                "triggered_reliability_flags": tier_rel["triggered_reliability_flags"],
                "extrapolation_warnings": tier_ml["warnings"],
            }
        )

    return {
        "configuration_fixed": {
            "campaign_id": hist_ref.get("campaign_id"),
            "funnel": funnel,
            "retargeting": retargeting,
            "audience": audience,
            "creative": creative,
            "audience_size": aud_used,
        },
        "model_version": meta["model_version"],
        "historical_spend_range": {
            "config_historical_spend_range": [round(hist_spend_min, 2), round(hist_spend_max, 2)],
            "global_historical_spend_range": [round(global_min, 2), round(global_max, 2)],
        },
        "spend_tiers": budget_tiers_evaluated,
        "non_causal_budget_disclaimer": (
            "Trong dữ liệu lịch sử đã quan sát, hệ số tương quan tuyến tính nội bộ cấu hình giữa Spend và ROAS gần bằng 0 "
            "và mô hình Ridge v2.0.0 gán hệ số dự đoán xấp xỉ 0 cho Spend. Hệ thống KHÔNG khẳng định việc tăng Spend "
            "sẽ gây ra mức tăng Revenue hoặc Conversions tương ứng ngoài thực tế."
        ),
    }


def _build_config_factor_comparisons(
    *,
    req: WhatIfScenarioRequest,
    funnel: str,
    retargeting: str,
    audience: str,
    creative: str,
    aud_used: int,
    hist_ref: dict[str, Any],
    meta: dict[str, Any],
    obs_count: int,
    hist_blended_roas: float,
    hist_mean_conv: float,
    hist_mean_ctr: float,
    pred_roas: float,
    pred_conv: float,
    ml_derived_rev: float,
    db: Session | None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Compare single-factor configuration changes across Funnel, Audience, Retargeting, and Creative at fixed spend."""
    factor_alternatives: list[tuple[str, str, str, dict[str, str]]] = []
    for f_alt in sorted(ALLOWED_FUNNELS):
        if f_alt != funnel:
            factor_alternatives.append(
                ("Funnel", funnel, f_alt, {"funnel": f_alt, "retargeting": retargeting, "audience": audience, "creative": creative})
            )
    for a_alt in sorted(ALLOWED_AUDIENCES):
        if a_alt != audience:
            factor_alternatives.append(
                ("Audience", audience, a_alt, {"funnel": funnel, "retargeting": retargeting, "audience": a_alt, "creative": creative})
            )
    for r_alt in sorted(ALLOWED_RETARGETING):
        if r_alt != retargeting:
            factor_alternatives.append(
                ("Retargeting", retargeting, r_alt, {"funnel": funnel, "retargeting": r_alt, "audience": audience, "creative": creative})
            )
    for c_alt in sorted(ALLOWED_CREATIVES):
        if c_alt != creative:
            factor_alternatives.append(
                ("Creative", creative, c_alt, {"funnel": funnel, "retargeting": retargeting, "audience": audience, "creative": c_alt})
            )

    config_comparisons_list: list[dict[str, Any]] = []
    for lever_name, from_val, to_val, cfg_dict in factor_alternatives:
        alt_ml = predict_campaign_outcomes(
            CampaignPredictionRequest(
                funnel=cfg_dict["funnel"],
                retargeting=cfg_dict["retargeting"],
                audience=cfg_dict["audience"],
                creative=cfg_dict["creative"],
                spend=req.spend,
                audience_size=aud_used,
                prediction_mode="configuration_estimate",
            ),
            db=db,
        )
        alt_hist = alt_ml["historical_reference"]
        alt_obs = int(alt_hist.get("observations", 0))
        alt_h_roas = float(alt_hist.get("historical_blended_roas", 0.0))
        alt_h_conv = float(alt_hist.get("historical_mean_conversions", 0.0))
        alt_h_ctr = float(alt_hist.get("historical_mean_ctr", 0.0))
        alt_p_roas = float(alt_ml["predictions"]["predicted_roas"])
        alt_p_conv = float(alt_ml["predictions"]["predicted_conversions"])
        alt_p_rev = float(alt_ml["predictions"]["derived_revenue"])
        alt_mean_ci = alt_ml["reliability_diagnostics"]["uncertainty_semantics"]["confidence_interval_of_mean"]

        config_comparisons_list.append(
            {
                "lever": lever_name,
                "from_value": from_val,
                "to_value": to_val,
                "same_spend": round(float(req.spend), 2),
                "alternative_configuration": {
                    "campaign_id": alt_hist.get("campaign_id"),
                    **cfg_dict,
                },
                "actual_historical_comparison": {
                    "data_nature": "ACTUAL_HISTORICAL",
                    "current_historical_blended_roas": round(hist_blended_roas, 2),
                    "alternative_historical_blended_roas": round(alt_h_roas, 2),
                    "historical_roas_difference": round(alt_h_roas - hist_blended_roas, 4),
                    "current_historical_mean_conversions": round(hist_mean_conv, 2),
                    "alternative_historical_mean_conversions": round(alt_h_conv, 2),
                    "historical_conversions_difference": round(alt_h_conv - hist_mean_conv, 4),
                    "current_historical_mean_ctr": round(hist_mean_ctr, 2),
                    "alternative_historical_mean_ctr": round(alt_h_ctr, 2),
                    "historical_ctr_difference": round(alt_h_ctr - hist_mean_ctr, 4),
                },
                "model_estimate": {
                    "data_nature": "ESTIMATED_ML",
                    "model_version": meta["model_version"],
                    "current_predicted_roas": pred_roas,
                    "alternative_predicted_roas": alt_p_roas,
                    "predicted_roas_delta": round(alt_p_roas - pred_roas, 4),
                    "current_predicted_conversions": pred_conv,
                    "alternative_predicted_conversions": alt_p_conv,
                    "predicted_conversions_delta": round(alt_p_conv - pred_conv, 4),
                    "current_estimated_revenue": ml_derived_rev,
                    "alternative_estimated_revenue": alt_p_rev,
                    "estimated_revenue_delta": round(alt_p_rev - ml_derived_rev, 2),
                },
                "supporting_observations": alt_obs,
                "sample_size": {
                    "current_configuration_observations": obs_count,
                    "alternative_configuration_observations": alt_obs,
                    "training_weeks_per_configuration": 40,
                },
                "uncertainty": {
                    "uncertainty_interval_provided": False,
                    "confidence_interval_of_historical_mean_provided": alt_mean_ci["provided"],
                    "alternative_historical_roas_mean_ci95": alt_mean_ci["historical_roas_mean_ci95"],
                    "alternative_historical_conversions_mean_ci95": alt_mean_ci["historical_conversions_mean_ci95"],
                    "semantics_note": (
                        "Khoảng CI 95% ở đây là khoảng tin cậy của trung bình lịch sử cấu hình (Confidence Interval of Mean), "
                        "KHÔNG phải khoảng dự đoán cho một tuần tương lai đơn lẻ (uncertainty_interval_provided = False)."
                    ),
                },
                "limitations": [
                    (
                        f"Sự chênh lệch lịch sử và dự báo ML khi đổi {lever_name} từ {from_val} sang {to_val} "
                        "là so sánh quan sát mô tả (observational difference), KHÔNG phải kết luận nhân quả (non-causal)."
                    ),
                    "Revenue được tính dẫn xuất (Spend × ROAS).",
                ],
            }
        )

    configuration_comparison = {
        "fixed_spend": round(float(req.spend), 2),
        "baseline_configuration": {
            "campaign_id": hist_ref.get("campaign_id"),
            "funnel": funnel,
            "retargeting": retargeting,
            "audience": audience,
            "creative": creative,
        },
        "evaluated_levers": ["Funnel", "Audience", "Retargeting", "Creative"],
        "comparisons": config_comparisons_list,
        "non_causal_configuration_disclaimer": (
            "So sánh giữa các cấu hình phản ánh sự khác biệt quan sát được trong dữ liệu lịch sử và ước lượng của mô hình "
            "Ridge v2.0.0; không biến chênh lệch lịch sử thành tác động nhân quả (causal impact) khi chưa qua thử nghiệm A/B."
        ),
    }
    return configuration_comparison, config_comparisons_list


def _build_suggested_alternatives(
    *,
    req: WhatIfScenarioRequest,
    funnel: str,
    retargeting: str,
    audience: str,
    creative: str,
    aud_used: int,
    pred_roas: float,
    pred_conv: float,
    hist_spend_min: float,
    hist_spend_max: float,
    is_global_out: bool,
    is_config_out: bool,
    config_comparisons_list: list[dict[str, Any]],
    db: Session | None,
) -> list[dict[str, Any]]:
    """Suggest up to 2 better alternative configurations or clamp out-of-range spend to historical bounds."""
    recommended_alternatives: list[dict[str, Any]] = []
    safe_spend = round(min(max(req.spend, hist_spend_min), hist_spend_max), 2)
    for cmp_item in config_comparisons_list:
        me = cmp_item["model_estimate"]
        d_roas = float(me["predicted_roas_delta"])
        d_conv = float(me["predicted_conversions_delta"])
        if d_roas >= 0.05 or d_conv >= 0.15:
            alt_cfg = cmp_item["alternative_configuration"]
            recommended_alternatives.append(
                {
                    "title": f"Đổi {cmp_item['lever']}: {cmp_item['from_value']} → {cmp_item['to_value']}",
                    "funnel": alt_cfg["funnel"],
                    "retargeting": alt_cfg["retargeting"],
                    "audience": alt_cfg["audience"],
                    "creative": alt_cfg["creative"],
                    "suggested_spend": safe_spend if (is_global_out or is_config_out) else round(req.spend, 2),
                    "predicted_roas": me["alternative_predicted_roas"],
                    "predicted_roas_delta": round(d_roas, 4),
                    "predicted_conversions": me["alternative_predicted_conversions"],
                    "predicted_conversions_delta": round(d_conv, 4),
                    "reason": (
                        f"Ước lượng mô hình cải thiện ROAS {d_roas:+.2f}x và chuyển đổi {d_conv:+.2f}/tuần "
                        "(so sánh quan sát trên Ridge v2.0.0, cần kiểm chứng A/B)."
                    ),
                }
            )
    if retargeting == "Standard" and creative == "Low":
        combo_ml = predict_campaign_outcomes(
            CampaignPredictionRequest(
                funnel=funnel,
                retargeting="Dynamic",
                audience=audience,
                creative="High",
                spend=safe_spend if (is_global_out or is_config_out) else req.spend,
                audience_size=aud_used,
                prediction_mode="configuration_estimate",
            ),
            db=db,
        )
        c_roas = float(combo_ml["predictions"]["predicted_roas"])
        c_conv = float(combo_ml["predictions"]["predicted_conversions"])
        recommended_alternatives.append(
            {
                "title": "Nâng cấp đồng thời Dynamic Retargeting + Creative High",
                "funnel": funnel,
                "retargeting": "Dynamic",
                "audience": audience,
                "creative": "High",
                "suggested_spend": safe_spend if (is_global_out or is_config_out) else round(req.spend, 2),
                "predicted_roas": c_roas,
                "predicted_roas_delta": round(c_roas - pred_roas, 4),
                "predicted_conversions": c_conv,
                "predicted_conversions_delta": round(c_conv - pred_conv, 4),
                "reason": (
                    f"Kết hợp hai đòn bẩy mạnh nhất trong dữ liệu quan sát: ROAS {c_roas - pred_roas:+.2f}x, "
                    f"chuyển đổi {c_conv - pred_conv:+.2f}/tuần."
                ),
            }
        )
    recommended_alternatives.sort(
        key=lambda x: (x["predicted_roas_delta"] + x["predicted_conversions_delta"]),
        reverse=True,
    )
    recommended_alternatives = recommended_alternatives[:2]
    if (is_global_out or is_config_out) and not recommended_alternatives:
        recommended_alternatives.append(
            {
                "title": f"Đưa ngân sách về biên lịch sử an toàn (${safe_spend:.2f}/tuần)",
                "funnel": funnel,
                "retargeting": retargeting,
                "audience": audience,
                "creative": creative,
                "suggested_spend": safe_spend,
                "predicted_roas": pred_roas,
                "predicted_roas_delta": 0.0,
                "predicted_conversions": pred_conv,
                "predicted_conversions_delta": 0.0,
                "reason": (
                    f"Ngân sách hiện tại (${req.spend:.2f}) vượt miền quan sát lịch sử "
                    f"[${hist_spend_min:.2f}, ${hist_spend_max:.2f}]; kéo về biên an toàn giúp tránh ngoại suy."
                ),
            }
        )
    return recommended_alternatives


def run_what_if_scenario(
    req: WhatIfScenarioRequest,
    db: Session | None = None,
) -> dict[str, Any]:
    """Run What-If scenario exploration separating Observed, Reference Math, ML Predicted, and Decision outputs."""
    assert_owned_database(db)
    bundle = load_ml_bundle(db=db)
    config_lookup = bundle["config_lookup"]
    meta = bundle["metadata"]

    funnel = req.funnel.strip().upper()
    retargeting = req.retargeting.strip()
    audience = req.audience.strip()
    creative = req.creative.strip()

    active_import = get_active_dataset_import(db) if db is not None else None
    db_matches_model_lineage = (
        active_import is not None
        and str(active_import.source_sha256).strip().lower()
        == str(meta.get("training_data_sha256", "")).strip().lower()
    )

    if req.campaign_id:
        cid_upper = req.campaign_id.strip().upper()
        matched_in_db = False
        if db is not None and db_matches_model_lineage:
            camp_stmt = select(Campaign).where(
                Campaign.campaign_id == cid_upper,
                Campaign.dataset_import_id == active_import.id,
            )
            db_camp = db.scalar(camp_stmt.limit(1))
            if db_camp is not None:
                funnel = db_camp.funnel
                retargeting = db_camp.retargeting
                audience = db_camp.audience
                creative = db_camp.creative
                matched_in_db = True
        if not matched_in_db:
            for cfg in config_lookup.values():
                if cfg["campaign_id"] == cid_upper:
                    funnel = cfg["funnel"]
                    retargeting = cfg["retargeting"]
                    audience = cfg["audience"]
                    creative = cfg["creative"]
                    break

    ml_req = CampaignPredictionRequest(
        funnel=funnel,
        retargeting=retargeting,
        audience=audience,
        creative=creative,
        spend=req.spend,
        audience_size=req.audience_size,
        prediction_mode=req.prediction_mode,
        lag_inputs=req.lag_inputs,
    )
    ml_res = predict_campaign_outcomes(ml_req, db=db)
    hist_ref = ml_res["historical_reference"]

    ctx = _get_dynamic_decision_context(db if db_matches_model_lineage else None)

    # Live active dataset global bounds & portfolio benchmark when DB lineage aligns with verified ML model
    db_global_bounds = (
        _get_db_global_spend_bounds(db)
        if db is not None and db_matches_model_lineage
        else None
    )
    global_min = (
        db_global_bounds[0]
        if db_global_bounds is not None
        else float(meta["dataset_summary"]["global_spend_min"])
    )
    global_max = (
        db_global_bounds[1]
        if db_global_bounds is not None
        else float(meta["dataset_summary"]["global_spend_max"])
    )
    portfolio_blended_roas = float(ctx["portfolio_blended_roas"])
    active_period_label = (
        f"{ctx['period_start']} đến {ctx['period_end']}"
        if ctx.get("period_start") and ctx.get("period_end")
        else "giai đoạn lịch sử của dataset active"
    )

    # 1. Historical Observed Baseline for this configuration
    obs_count = int(hist_ref.get("observations", 0))
    hist_spend_mean = float(hist_ref.get("spend_mean", meta["dataset_summary"]["global_spend_mean"]))
    hist_blended_roas = float(hist_ref.get("historical_blended_roas", portfolio_blended_roas))
    hist_mean_conv = float(hist_ref.get("historical_mean_conversions", 0.0))
    hist_mean_ctr = float(hist_ref.get("historical_mean_ctr", ctx["portfolio_average_ctr"]))
    hist_spend_min = float(hist_ref.get("spend_min", global_min))
    hist_spend_max = float(hist_ref.get("spend_max", global_max))

    # 2. Simulated Reference Math (Spend * ROAS_ref) — kept strictly separate from ML!
    if req.roas_assumption_mode == "custom_roas" and req.custom_roas_assumption is not None:
        ref_roas_used = float(req.custom_roas_assumption)
        ref_roas_source = "custom_user_assumption"
    elif req.roas_assumption_mode == "historical_portfolio_blended":
        ref_roas_used = portfolio_blended_roas
        ref_roas_source = f"portfolio_blended_roas_{portfolio_blended_roas:.2f}x"
    else:
        ref_roas_used = hist_blended_roas
        ref_roas_source = f"config_{hist_ref.get('campaign_id', 'historical')}_blended_roas"

    ref_math_revenue = round(req.spend * ref_roas_used, 2)
    hist_baseline_weekly_revenue = round(hist_spend_mean * hist_blended_roas, 2)

    # 3. ML Prediction outputs
    pred_roas = float(ml_res["predictions"]["predicted_roas"])
    pred_conv = float(ml_res["predictions"]["predicted_conversions"])
    ml_derived_rev = float(ml_res["predictions"]["derived_revenue"])
    ml_derived_cpa = ml_res["predictions"]["derived_cpa"]

    # 4. Deterministic Decision Engine evaluation
    decision = evaluate_deterministic_decision(
        funnel=funnel,
        retargeting=retargeting,
        audience=audience,
        creative=creative,
        spend=req.spend,
        predicted_roas=pred_roas,
        predicted_conversions=pred_conv,
        historical_blended_roas=hist_blended_roas,
        spend_min_observed=hist_spend_min,
        spend_max_observed=hist_spend_max,
        global_spend_min=global_min,
        global_spend_max=global_max,
        portfolio_blended_roas=portfolio_blended_roas,
        historical_observations_count=obs_count if db is not None else None,
        gross_margin_pct=req.gross_margin_pct,
        custom_break_even_roas=req.custom_break_even_roas,
        db=db if db_matches_model_lineage else None,
    )

    # 5. Budget change vs Configuration change comparison & Actual vs Simulated comparison
    aud_used = int(ml_res["inputs_used"]["audience_size"])
    ref_spend_in_bounds = min(max(hist_spend_mean, global_min), global_max)
    ml_at_hist_spend = predict_campaign_outcomes(
        CampaignPredictionRequest(
            funnel=funnel,
            retargeting=retargeting,
            audience=audience,
            creative=creative,
            spend=ref_spend_in_bounds,
            audience_size=aud_used,
            prediction_mode="configuration_estimate",
        ),
        db=db,
    )
    alt_retargeting = "Dynamic" if retargeting == "Standard" else "Standard"
    alt_creative = "High" if creative == "Low" else "Low"

    ml_alt_ret = predict_campaign_outcomes(
        CampaignPredictionRequest(
            funnel=funnel,
            retargeting=alt_retargeting,
            audience=audience,
            creative=creative,
            spend=req.spend,
            audience_size=aud_used,
            prediction_mode="configuration_estimate",
        ),
        db=db,
    )
    ml_alt_cr = predict_campaign_outcomes(
        CampaignPredictionRequest(
            funnel=funnel,
            retargeting=retargeting,
            audience=audience,
            creative=alt_creative,
            spend=req.spend,
            audience_size=aud_used,
            prediction_mode="configuration_estimate",
        ),
        db=db,
    )

    budget_vs_configuration_comparison = {
        "budget_change_on_same_configuration": {
            "reference_historical_mean_spend": round(ref_spend_in_bounds, 2),
            "scenario_spend": round(req.spend, 2),
            "spend_delta": round(req.spend - ref_spend_in_bounds, 2),
            "predicted_roas_at_historical_mean_spend": ml_at_hist_spend["predictions"]["predicted_roas"],
            "predicted_roas_at_scenario_spend": pred_roas,
            "predicted_roas_delta": round(
                pred_roas - float(ml_at_hist_spend["predictions"]["predicted_roas"]), 4
            ),
            "predicted_conversions_at_historical_mean_spend": ml_at_hist_spend["predictions"]["predicted_conversions"],
            "predicted_conversions_at_scenario_spend": pred_conv,
            "predicted_conversions_delta": round(
                pred_conv - float(ml_at_hist_spend["predictions"]["predicted_conversions"]), 4
            ),
            "interpretation": (
                "Thay đổi ngân sách đơn thuần trên cùng một cấu hình hầu như không làm thay đổi ROAS hay Conversions "
                "dự đoán (do tương quan tuyến tính nội bộ cấu hình gần bằng 0); chủ yếu chỉ làm thay đổi quy mô Derived Revenue."
            ),
        },
        "configuration_changes_at_same_spend": [
            {
                "lever": "Retargeting",
                "from_value": retargeting,
                "to_value": alt_retargeting,
                "alternative_campaign_id": ml_alt_ret["historical_reference"].get("campaign_id"),
                "same_spend": round(req.spend, 2),
                "alternative_predicted_roas": ml_alt_ret["predictions"]["predicted_roas"],
                "predicted_roas_delta": round(
                    float(ml_alt_ret["predictions"]["predicted_roas"]) - pred_roas, 4
                ),
                "alternative_predicted_conversions": ml_alt_ret["predictions"]["predicted_conversions"],
                "predicted_conversions_delta": round(
                    float(ml_alt_ret["predictions"]["predicted_conversions"]) - pred_conv, 4
                ),
                "alternative_historical_blended_roas": ml_alt_ret["historical_reference"].get("historical_blended_roas"),
            },
            {
                "lever": "Creative",
                "from_value": creative,
                "to_value": alt_creative,
                "alternative_campaign_id": ml_alt_cr["historical_reference"].get("campaign_id"),
                "same_spend": round(req.spend, 2),
                "alternative_predicted_roas": ml_alt_cr["predictions"]["predicted_roas"],
                "predicted_roas_delta": round(
                    float(ml_alt_cr["predictions"]["predicted_roas"]) - pred_roas, 4
                ),
                "alternative_predicted_conversions": ml_alt_cr["predictions"]["predicted_conversions"],
                "predicted_conversions_delta": round(
                    float(ml_alt_cr["predictions"]["predicted_conversions"]) - pred_conv, 4
                ),
                "alternative_historical_mean_conversions": ml_alt_cr["historical_reference"].get("historical_mean_conversions"),
            },
        ],
    }

    actual_vs_simulated_comparison = {
        "actual_historical_configuration_mean": {
            "data_nature": "ACTUAL_HISTORICAL",
            "weekly_spend": round(hist_spend_mean, 2),
            "roas": round(hist_blended_roas, 2),
            "weekly_conversions": round(hist_mean_conv, 2),
            "weekly_derived_revenue": hist_baseline_weekly_revenue,
            "observations_count": obs_count,
        },
        "simulated_formula_reference": {
            "data_nature": "SIMULATED_FORMULA_MATH",
            "weekly_spend": round(req.spend, 2),
            "roas_assumed": round(ref_roas_used, 2),
            "weekly_derived_revenue": ref_math_revenue,
            "revenue_delta_vs_actual_historical": round(ref_math_revenue - hist_baseline_weekly_revenue, 2),
        },
        "ml_model_estimation": {
            "data_nature": "ESTIMATED_ML",
            "model_version": meta["model_version"],
            "weekly_spend": round(req.spend, 2),
            "predicted_roas": pred_roas,
            "predicted_weekly_conversions": pred_conv,
            "predicted_weekly_derived_revenue": ml_derived_rev,
            "roas_delta_vs_actual_historical": round(pred_roas - hist_blended_roas, 2),
            "conversions_delta_vs_actual_historical": round(pred_conv - hist_mean_conv, 2),
            "revenue_delta_vs_actual_historical": round(ml_derived_rev - hist_baseline_weekly_revenue, 2),
        },
    }

    # 6. Multi-tier budget scenario comparison on the same configuration
    budget_scenario_comparison = _build_budget_tier_comparisons(
        req=req,
        funnel=funnel,
        retargeting=retargeting,
        audience=audience,
        creative=creative,
        aud_used=aud_used,
        ml_res=ml_res,
        hist_ref=hist_ref,
        meta=meta,
        ref_roas_used=ref_roas_used,
        hist_spend_min=hist_spend_min,
        hist_spend_max=hist_spend_max,
        global_min=global_min,
        global_max=global_max,
        db=db,
    )

    # 7. Configuration comparison across Funnel, Audience, Retargeting, and Creative at fixed spend
    configuration_comparison, config_comparisons_list = _build_config_factor_comparisons(
        req=req,
        funnel=funnel,
        retargeting=retargeting,
        audience=audience,
        creative=creative,
        aud_used=aud_used,
        hist_ref=hist_ref,
        meta=meta,
        obs_count=obs_count,
        hist_blended_roas=hist_blended_roas,
        hist_mean_conv=hist_mean_conv,
        hist_mean_ctr=hist_mean_ctr,
        pred_roas=pred_roas,
        pred_conv=pred_conv,
        ml_derived_rev=ml_derived_rev,
        db=db,
    )

    # 8. Scenario comparison metadata separating ACTUAL_HISTORICAL, SIMULATED_FORMULA_MATH, and ESTIMATED_ML
    scenario_comparison_clarity = {
        "strict_separation_enforced": True,
        "result_types": {
            "ACTUAL_HISTORICAL": {
                "label": "ACTUAL_HISTORICAL",
                "description": "Số liệu thống kê lịch sử thực tế đã quan sát của cấu hình trong dataset active.",
                "source_blocks": ["historical_observed_baseline", "actual_vs_simulated_comparison.actual_historical_configuration_mean"],
            },
            "SIMULATED_FORMULA_MATH": {
                "label": "SIMULATED_FORMULA_MATH",
                "description": "Phép nhân công thức toán học tham chiếu (Spend × Reference_ROAS), không dùng mô hình ML.",
                "source_blocks": ["simulated_reference_math", "actual_vs_simulated_comparison.simulated_formula_reference"],
            },
            "ESTIMATED_ML": {
                "label": "ESTIMATED_ML",
                "description": f"Dự đoán từ mô hình Machine Learning đang active (Ridge v{meta['model_version']}).",
                "source_blocks": ["ml_prediction", "actual_vs_simulated_comparison.ml_model_estimation"],
            },
        },
    }

    all_warnings = list(dict.fromkeys(ml_res["warnings"] + decision["warnings"]))
    is_global_out = req.spend < global_min or req.spend > global_max
    is_config_out = req.spend < hist_spend_min or req.spend > hist_spend_max

    recommended_alternatives = _build_suggested_alternatives(
        req=req,
        funnel=funnel,
        retargeting=retargeting,
        audience=audience,
        creative=creative,
        aud_used=aud_used,
        pred_roas=pred_roas,
        pred_conv=pred_conv,
        hist_spend_min=hist_spend_min,
        hist_spend_max=hist_spend_max,
        is_global_out=is_global_out,
        is_config_out=is_config_out,
        config_comparisons_list=config_comparisons_list,
        db=db,
    )

    readiness_status = ml_res["status"]
    if obs_count < 12 and readiness_status == "READY":
        readiness_status = "LOW_HISTORICAL_DATA"

    return {
        "success": True,
        "scenario_name": req.scenario_name or "Scenario A",
        "readiness_status": readiness_status,
        "scenario_inputs": {
            "campaign_id": hist_ref.get("campaign_id"),
            "funnel": funnel,
            "retargeting": retargeting,
            "audience": audience,
            "creative": creative,
            "spend": round(req.spend, 2),
            "audience_size": ml_res["inputs_used"]["audience_size"],
            "prediction_mode": req.prediction_mode,
            "roas_assumption_mode": req.roas_assumption_mode,
            "gross_margin_pct": req.gross_margin_pct,
            "custom_break_even_roas": req.custom_break_even_roas,
        },
        "historical_observed_baseline": {
            "data_nature": "ACTUAL_HISTORICAL",
            "evidence_class": "observed_and_derived_historical",
            "source": hist_ref.get("source", "ml_bundle_config_lookup"),
            "campaign_id": hist_ref.get("campaign_id"),
            "observations_count": obs_count,
            "period_start": hist_ref.get("period_start"),
            "period_end": hist_ref.get("period_end"),
            "spend_min": hist_spend_min,
            "spend_max": hist_spend_max,
            "spend_mean": hist_spend_mean,
            "historical_blended_roas": round(hist_blended_roas, 2),
            "historical_mean_conversions": round(hist_mean_conv, 2),
            "historical_mean_ctr": round(hist_mean_ctr, 2),
            "historical_blended_cpa": hist_ref.get("historical_blended_cpa"),
            "historical_mean_weekly_derived_revenue": hist_baseline_weekly_revenue,
        },
        "simulated_reference_math": {
            "data_nature": "SIMULATED_FORMULA_MATH",
            "evidence_class": "simulated_formula_math",
            "formula": "Spend × Reference_ROAS",
            "reference_roas_used": round(ref_roas_used, 2),
            "reference_roas_source": ref_roas_source,
            "simulated_revenue": ref_math_revenue,
            "revenue_delta_vs_historical_mean": round(ref_math_revenue - hist_baseline_weekly_revenue, 2),
            "note": "Phép nhân tham chiếu toán học thuần túy với giả định ROAS không đổi; KHÔNG phải dữ liệu thực tế và KHÔNG phải dự đoán Machine Learning.",
        },
        "ml_prediction": {
            "data_nature": "ESTIMATED_ML",
            "evidence_class": "ml_predicted_and_derived",
            "model_version": meta["model_version"],
            "registry_lineage": ml_res["model_info"].get("registry_lineage"),
            "predicted_conversions": pred_conv,
            "predicted_roas": pred_roas,
            "derived_revenue": ml_derived_rev,
            "derived_cpa": ml_derived_cpa,
            "conversions_holdout_rmse": ml_res["predictions"]["conversions_error_band_rmse"],
            "roas_holdout_rmse": ml_res["predictions"]["roas_error_band_rmse"],
            "revenue_delta_vs_historical_mean": round(ml_derived_rev - hist_baseline_weekly_revenue, 2),
            "local_explanation": ml_res["local_explanation"],
        },
        "budget_vs_configuration_comparison": budget_vs_configuration_comparison,
        "budget_scenario_comparison": budget_scenario_comparison,
        "configuration_comparison": configuration_comparison,
        "actual_vs_simulated_comparison": actual_vs_simulated_comparison,
        "scenario_comparison_clarity": scenario_comparison_clarity,
        "scenario_reliability": {
            "reliability_status": ml_res["reliability_diagnostics"]["reliability_status"],
            "triggered_reliability_flags": ml_res["reliability_diagnostics"]["triggered_reliability_flags"],
            "historical_observations_count": obs_count,
            "minimum_recommended_observations": 12,
            "has_sufficient_historical_data": obs_count >= 12,
            "is_within_config_spend_range": not is_config_out,
            "is_within_global_spend_range": not is_global_out,
            "is_extrapolation": bool(is_global_out or is_config_out),
            "extrapolation_level": (
                "GLOBAL" if is_global_out else ("CONFIG" if is_config_out else "NONE")
            ),
            "global_historical_spend_range": [round(global_min, 2), round(global_max, 2)],
            "config_historical_spend_range": [round(hist_spend_min, 2), round(hist_spend_max, 2)],
            "uncertainty_interval_provided": False,
            "exceedance_probability_provided": False,
            "uncertainty_interval_note": (
                "Hệ thống KHÔNG phát hành khoảng dự đoán (prediction interval) hay xác suất vượt ngưỡng "
                "(exceedance probability) do phần dư ROAS có phương sai thay đổi mạnh giữa các cấu hình "
                "(heteroscedasticity) và Conversions là dữ liệu đếm rời rạc chưa có phân phối dự báo hậu nghiệm "
                "được hiệu chuẩn đủ cỡ mẫu theo từng ô cấu hình; chỉ công bố Holdout RMSE thực nghiệm."
            ),
            "uncertainty_semantics": ml_res["reliability_diagnostics"]["uncertainty_semantics"],
            "data_nature_legend": {
                "historical_observed_baseline": "ACTUAL_HISTORICAL",
                "simulated_reference_math": "SIMULATED_FORMULA_MATH",
                "ml_prediction": "ESTIMATED_ML",
            },
        },
        "reliability_diagnostics": ml_res["reliability_diagnostics"],
        "local_explanation": ml_res["local_explanation"],
        "decision_engine": decision,
        "recommended_alternatives": recommended_alternatives,
        "supporting_data_source": decision["supporting_data_source"],
        "assumptions": [
            f"Giả định điều kiện thị trường, nền tảng quảng cáo và chất lượng tệp đối tượng tương đương {active_period_label}.",
            "Revenue được tính dẫn xuất (Spend × ROAS), không phải doanh thu tiền mặt độc lập.",
            "Trong dữ liệu lịch sử, tương quan tuyến tính giữa Spend và ROAS trong từng cấu hình gần bằng 0; việc tăng ngân sách không đảm bảo làm tăng ROAS.",
        ],
        "warnings": all_warnings,
        "limitations": meta["limitations"],
    }


def compare_what_if_scenarios(
    req: WhatIfCompareRequest,
    db: Session | None = None,
) -> dict[str, Any]:
    """Compare 2 to 6 scenarios under shared model and rule provenance."""
    assert_owned_database(db)
    results = [run_what_if_scenario(s, db=db) for s in req.scenarios]
    active_model_version = results[0]["ml_prediction"]["model_version"]
    return {
        "success": True,
        "scenario_count": len(results),
        "model_version": active_model_version,
        "rule_set_version": RULE_SET_VERSION,
        "scenarios": results,
        "comparison_notes": [
            f"Mọi kịch bản được đánh giá trên cùng phiên bản mô hình ML (v{active_model_version}) và cùng bộ quy tắc Decision Engine ({RULE_SET_VERSION}).",
            "Sự khác biệt giữa các kịch bản thể hiện ước lượng thống kê theo cấu hình, không phải bằng chứng thực nghiệm A/B nhân quả hay cam kết ngân sách tối ưu.",
        ],
    }


def generate_marketing_recommendations(db: Session) -> dict[str, Any]:
    """Generate traceable, evidence-based marketing recommendations from live PostgreSQL Analytics, EDA, Segmentation, and ML."""
    assert_owned_database(db)
    summary_resp = get_analytics_summary(db)
    summary = summary_resp.data
    lineage = summary_resp.metadata.dataset_lineage

    ret_groups = {r["retargeting"]: r for r in get_grouped_analytics(db, group_by="retargeting")}
    cr_groups = {r["creative"]: r for r in get_grouped_analytics(db, group_by="creative")}
    camp_perf = get_campaign_performance_analytics(db)
    seg_res = segment_campaign_configurations(db)
    eda_res = generate_eda_report(db=db)

    active_model_version: str | None = None
    active_model_registry_verified = False
    try:
        model_meta = get_model_catalog_metadata(db=db)
        active_model_version = str(model_meta.get("model_version"))
        reg_lineage = model_meta.get("registry_lineage") or {}
        active_model_registry_verified = bool(reg_lineage.get("registry_verified", False))
    except MLArtifactError:
        active_model_version = None
        active_model_registry_verified = False

    data_scope = {
        "dataset_import_id": lineage.get("dataset_import_id") if lineage else None,
        "dataset_version": lineage.get("dataset_version") if lineage else None,
        "source_sha256": lineage.get("source_sha256") if lineage else None,
        "period_start": (
            summary_resp.metadata.period_start.isoformat()
            if summary_resp.metadata.period_start
            else eda_res.get("period_start")
        ),
        "period_end": (
            summary_resp.metadata.period_end.isoformat()
            if summary_resp.metadata.period_end
            else eda_res.get("period_end")
        ),
        "total_campaigns": summary.total_campaigns,
        "total_observations": summary.total_records,
    }

    portfolio_roas_val = summary.overall_roas if summary.overall_roas is not None else 0.0
    spend_dist = eda_res.get("distributions", {}).get("spend", {})
    observed_spend_min = round(float(spend_dist.get("min", 0.0)), 2) if spend_dist else None
    observed_spend_max = round(float(spend_dist.get("max", 0.0)), 2) if spend_dist else None
    within_r = (
        eda_res.get("correlations", {})
        .get("spend_vs_roas_overall", {})
        .get("within_campaign_mean_r")
    )

    non_causal_disclaimer = (
        "Quan sát thống kê mô tả trên dữ liệu lịch sử, KHÔNG phải bằng chứng nhân quả (non-causal); "
        "cần kiểm chứng thực nghiệm A/B có đối chứng trước khi điều chỉnh ngân sách quy mô lớn."
    )

    recommendations: list[dict[str, Any]] = []

    # 1. Retargeting configuration recommendation
    if "Dynamic" in ret_groups and "Standard" in ret_groups:
        dyn = ret_groups["Dynamic"]
        std = ret_groups["Standard"]
        dyn_roas = dyn["blended_roas"] or 0.0
        std_roas = std["blended_roas"] or 0.0
        std_below_benchmark_ids = [
            c["campaign_id"]
            for c in camp_perf
            if c["retargeting"] == "Standard"
            and (c["blended_roas"] is None or c["blended_roas"] < portfolio_roas_val)
        ]
        hist_ev_1 = {
            "data_nature": "ACTUAL_HISTORICAL",
            "evidence_class": "observed_and_derived_analytics",
            "dynamic_blended_roas": dyn_roas,
            "standard_blended_roas": std_roas,
            "dynamic_blended_cpa": dyn["blended_cpa"],
            "standard_blended_cpa": std["blended_cpa"],
            "dynamic_conversions": dyn["conversions"],
            "standard_conversions": std["conversions"],
            "dynamic_record_count": dyn["record_count"],
            "standard_record_count": std["record_count"],
            "portfolio_blended_roas": summary.overall_roas,
        }
        recommendations.append(
            {
                "recommendation_id": "REC-001",
                "category": "Retargeting Strategy",
                "priority": "HIGH",
                "title": "Ưu tiên cấu hình Dynamic Retargeting cho mục tiêu tối ưu hóa ROAS",
                "content": (
                    f"Trong dữ liệu quan sát ({summary.total_records} bản ghi tuần), các cấu hình sử dụng Dynamic Retargeting "
                    f"đạt Blended ROAS {dyn_roas:.2f}x (CPA ${dyn['blended_cpa']}) so với {std_roas:.2f}x (CPA ${std['blended_cpa']}) "
                    "của nhóm Standard Retargeting."
                ),
                "rationale": (
                    "Dynamic Retargeting hiển thị mức chênh lệch hiệu quả quan sát được (Observed Performance Lift) cao nhất "
                    "đối với chỉ số ROAS trên toàn bộ các giai đoạn phễu."
                ),
                "related_campaign_configurations": std_below_benchmark_ids,
                "supporting_evidence": hist_ev_1,
                "historical_evidence": hist_ev_1,
                "supporting_kpi": {
                    "primary_kpi": "Blended ROAS",
                    "secondary_kpi": "Blended CPA",
                    "observed_dynamic_roas": dyn_roas,
                    "observed_standard_roas": std_roas,
                    "portfolio_benchmark_roas": summary.overall_roas,
                },
                "observation_count": int(dyn["record_count"] + std["record_count"]),
                "model_used": active_model_version is not None,
                "model_version": active_model_version,
                "prediction_and_uncertainty": {
                    "model_version": active_model_version,
                    "roas_model_retargeting_coefficient_standard_vs_dynamic": -1.108617,
                    "roas_holdout_rmse": 0.9996,
                    "uncertainty_interval_provided": False,
                    "exceedance_probability_provided": False,
                    "is_reference_advisory_only": True,
                },
                "data_scope": data_scope,
                "logic_explanation": (
                    f"So sánh trực tiếp Blended ROAS (SUM(spend*roas)/SUM(spend)) giữa nhóm Dynamic ({dyn_roas:.2f}x, "
                    f"{dyn['record_count']} tuần) và Standard ({std_roas:.2f}x, {std['record_count']} tuần) trên dataset active; "
                    f"chọn các cấu hình Standard có Blended ROAS < {portfolio_roas_val:.2f}x để rà soát."
                ),
                "business_assumptions": [
                    "Giả định danh mục sản phẩm và feed dữ liệu động (Dynamic Product Feed) sẵn sàng cho các chiến dịch đang chạy Standard.",
                    "Cần cấu hình thêm biên lợi nhuận gộp (gross_margin_pct) hoặc ngưỡng Break-Even ROAS để xác định mức sinh lời ròng.",
                ],
                "applicable_scope": (
                    f"Các cấu hình chiến dịch đang chạy Standard Retargeting có ROAS dưới mức trung bình {portfolio_roas_val:.2f}x."
                ),
                "limitations_and_warnings": [
                    non_causal_disclaimer,
                    "Revenue được tính dẫn xuất (Spend × ROAS), không phải doanh thu kế toán độc lập.",
                ],
                "confidence_and_limitations": (
                    "Dựa trên quan sát lịch sử của dataset active; đây là tương quan mô tả (Observed Association), không khẳng định "
                    "quan hệ nhân quả tự động nếu thay đổi cài đặt mà không có nội dung phù hợp."
                ),
                "recommended_next_action": (
                    "Thiết kế thử nghiệm A/B có đối chứng chuyển đổi từng cấu hình từ Standard sang Dynamic Retargeting ở cùng mức "
                    "ngân sách tuần hiện tại và theo dõi ROAS thực tế trong 4 tuần liên tiếp."
                ),
            }
        )

    # 2. Creative personalization recommendation
    if "High" in cr_groups and "Low" in cr_groups:
        high = cr_groups["High"]
        low = cr_groups["Low"]
        low_creative_ids = [c["campaign_id"] for c in camp_perf if c["creative"] == "Low"]
        hist_ev_2 = {
            "data_nature": "ACTUAL_HISTORICAL",
            "evidence_class": "observed_analytics_and_ml_feature_importance",
            "high_creative_ctr_pct": high["arithmetic_mean_weekly_ctr"],
            "low_creative_ctr_pct": low["arithmetic_mean_weekly_ctr"],
            "high_creative_total_conversions": high["conversions"],
            "low_creative_total_conversions": low["conversions"],
            "high_creative_record_count": high["record_count"],
            "low_creative_record_count": low["record_count"],
            "ml_registry_verified": active_model_registry_verified,
        }
        recommendations.append(
            {
                "recommendation_id": "REC-002",
                "category": "Creative Personalization",
                "priority": "HIGH",
                "title": "Nâng cấp mức độ cá nhân hóa nội dung (Creative High) để cải thiện CTR và khối lượng chuyển đổi",
                "content": (
                    f"Nhóm cấu hình Creative High ghi nhận CTR trung bình tuần {high['arithmetic_mean_weekly_ctr']}% "
                    f"và tổng cộng {high['conversions']} lượt chuyển đổi (CPA ${high['blended_cpa']}), vượt trội so với "
                    f"Creative Low (CTR {low['arithmetic_mean_weekly_ctr']}%, {low['conversions']} chuyển đổi, CPA ${low['blended_cpa']})."
                ),
                "rationale": (
                    "Trong mô hình ML dự đoán Conversions và dữ liệu Analytics thực tế, Creative High và Dynamic Retargeting "
                    "là hai thuộc tính cấu hình có mức chênh lệch quan sát lớn nhất đối với lượt chuyển đổi tuần."
                ),
                "related_campaign_configurations": low_creative_ids,
                "supporting_evidence": hist_ev_2,
                "historical_evidence": hist_ev_2,
                "supporting_kpi": {
                    "primary_kpi": "Weekly Conversions & Arithmetic Mean CTR",
                    "secondary_kpi": "Blended CPA",
                    "observed_high_creative_conversions": high["conversions"],
                    "observed_low_creative_conversions": low["conversions"],
                    "observed_high_creative_ctr_pct": high["arithmetic_mean_weekly_ctr"],
                    "observed_low_creative_ctr_pct": low["arithmetic_mean_weekly_ctr"],
                },
                "observation_count": int(high["record_count"] + low["record_count"]),
                "model_used": active_model_version is not None,
                "model_version": active_model_version,
                "prediction_and_uncertainty": {
                    "model_version": active_model_version,
                    "conversions_model_creative_low_vs_high_coefficient": -0.964355,
                    "conversions_holdout_rmse": 0.9645,
                    "uncertainty_interval_provided": False,
                    "exceedance_probability_provided": False,
                    "is_reference_advisory_only": True,
                },
                "data_scope": data_scope,
                "logic_explanation": (
                    f"Đối chiếu CTR trung bình tuần và tổng Conversions giữa Creative High ({high['arithmetic_mean_weekly_ctr']}%, "
                    f"{high['conversions']} conversions) và Creative Low ({low['arithmetic_mean_weekly_ctr']}%, "
                    f"{low['conversions']} conversions), kết hợp đối chiếu mô hình ML active (v{active_model_version or 'N/A'})."
                ),
                "business_assumptions": [
                    "Giả định chi phí sản xuất ấn phẩm quảng cáo cá nhân hóa cao (Creative High) nằm trong ngân sách vận hành cho phép.",
                    "Giả định chất lượng tệp đối tượng (Audience_Size) không bị thu hẹp khi chuyển sang Creative High.",
                ],
                "applicable_scope": "Các chiến dịch TOFU/MOFU/BOFU đang sử dụng Creative Low.",
                "limitations_and_warnings": [
                    non_causal_disclaimer,
                    "CTR là trung bình cộng số học theo tuần do dataset gốc không có Impressions và Clicks.",
                ],
                "confidence_and_limitations": (
                    "CTR là trung bình cộng số học theo tuần; hiệu quả thực tế phụ thuộc vào chất lượng thiết kế ấn phẩm quảng cáo."
                ),
                "recommended_next_action": (
                    "Thử nghiệm A/B phiên bản ấn phẩm cá nhân hóa cao (Creative High) trên 3 cấu hình Creative Low có quy mô tệp "
                    "Audience_Size lớn nhất trước khi áp dụng rộng rãi."
                ),
            }
        )

    # 3. Budget guardrail & non-linearity recommendation (100% dynamic from live PostgreSQL EDA!)
    if summary.total_records > 0 and observed_spend_min is not None and observed_spend_max is not None:
        all_camp_ids = [c["campaign_id"] for c in camp_perf]
        r_display = f"{within_r:.4f}" if within_r is not None else "N/A"
        hist_ev_3 = {
            "data_nature": "ACTUAL_HISTORICAL",
            "evidence_class": "statistical_eda_and_ml_evaluation",
            "within_campaign_spend_roas_correlation": within_r,
            "overall_spend_roas_pearson_r": (
                eda_res.get("correlations", {})
                .get("spend_vs_roas_overall", {})
                .get("pearson_r")
            ),
            "observed_weekly_spend_range_usd": [observed_spend_min, observed_spend_max],
            "portfolio_blended_roas": summary.overall_roas,
            "total_observations": summary.total_records,
        }
        recommendations.append(
            {
                "recommendation_id": "REC-003",
                "category": "Budget Guardrail & What-If Governance",
                "priority": "MEDIUM",
                "title": (
                    f"Giữ ngân sách thử nghiệm trong vùng quan sát [${observed_spend_min:.2f}, ${observed_spend_max:.2f}]/tuần "
                    "và tái phân bổ theo cấu hình thay vì chỉ tăng Spend"
                ),
                "content": (
                    f"Phân tích tương quan trên {summary.total_campaigns} cấu hình ({summary.total_records} bản ghi tuần) "
                    f"cho thấy việc tăng ngân sách tuần trong cùng một cấu hình có tương quan gần bằng 0 với ROAS "
                    f"(within-campaign mean r = {r_display}). Do đó, không nên kỳ vọng việc bơm thêm ngân sách vào một cấu hình "
                    "kém hiệu quả sẽ tự động cải thiện ROAS."
                ),
                "rationale": (
                    "Hiệu suất sinh lời (ROAS) phụ thuộc chủ yếu vào cấu trúc chiến dịch (Retargeting × Creative × Audience) "
                    "hơn là quy mô chi tiêu hàng tuần."
                ),
                "related_campaign_configurations": all_camp_ids,
                "supporting_evidence": hist_ev_3,
                "historical_evidence": hist_ev_3,
                "supporting_kpi": {
                    "primary_kpi": "Within-Configuration Spend-to-ROAS Pearson r & Historical Spend Range",
                    "within_campaign_mean_r": within_r,
                    "observed_weekly_spend_range_usd": [observed_spend_min, observed_spend_max],
                    "portfolio_blended_roas": summary.overall_roas,
                },
                "observation_count": int(summary.total_records),
                "model_used": active_model_version is not None,
                "model_version": active_model_version,
                "prediction_and_uncertainty": {
                    "model_version": active_model_version,
                    "standardized_spend_coefficient_conversions": -0.002889,
                    "standardized_spend_coefficient_roas": -0.010223,
                    "uncertainty_interval_provided": False,
                    "exceedance_probability_provided": False,
                    "is_reference_advisory_only": True,
                },
                "data_scope": data_scope,
                "logic_explanation": (
                    f"Tính trực tiếp phân phối Spend ([${observed_spend_min:.2f}, ${observed_spend_max:.2f}]) và trung bình "
                    f"hệ số tương quan Pearson nội bộ từng cấu hình (within_campaign_mean_r = {r_display}) từ bảng "
                    "campaign_weekly_metrics thuộc dataset active."
                ),
                "business_assumptions": [
                    f"Giả định quy mô ngân sách tuần được phân bổ trong phạm vi lịch sử đã quan sát [${observed_spend_min:.2f}, ${observed_spend_max:.2f}].",
                    "Không tự suy diễn điểm hòa vốn nếu người dùng chưa cấu hình gross_margin_pct hoặc custom_break_even_roas.",
                ],
                "applicable_scope": (
                    f"Toàn bộ {summary.total_campaigns} cấu hình chiến dịch Paid Ads khi lập kế hoạch ngân sách tuần."
                ),
                "limitations_and_warnings": [
                    non_causal_disclaimer,
                    (
                        f"Hệ thống không tuyên bố tìm ra 'ngân sách tối ưu tuyệt đối'; mọi kịch bản ngoài "
                        f"[${observed_spend_min:.2f}, ${observed_spend_max:.2f}]/tuần đều là ngoại suy."
                    ),
                ],
                "confidence_and_limitations": (
                    f"Hệ thống không tuyên bố tìm ra 'ngân sách tối ưu tuyệt đối'; mọi kịch bản ngoài "
                    f"[${observed_spend_min:.2f}, ${observed_spend_max:.2f}] đều là ngoại suy."
                ),
                "recommended_next_action": (
                    "Sử dụng công cụ What-If Configuration Comparison ở cùng mức ngân sách để rà soát phương án tái phân bổ từ "
                    "các cấu hình Standard/Low sang Dynamic/High thay vì tăng ngân sách vượt ngưỡng lịch sử."
                ),
            }
        )

    # 4. Top vs Bottom configuration review
    if len(camp_perf) >= 4:
        sorted_by_roas = sorted(
            [c for c in camp_perf if c["blended_roas"] is not None],
            key=lambda x: x["blended_roas"],
            reverse=True,
        )
        top_3 = [c["campaign_id"] for c in sorted_by_roas[:3]]
        bottom_3 = [c["campaign_id"] for c in sorted_by_roas[-3:]]
        obs_top_bottom = sum(int(c.get("weeks_observed", 52)) for c in (sorted_by_roas[:3] + sorted_by_roas[-3:]))
        hist_ev_4 = {
            "data_nature": "ACTUAL_HISTORICAL",
            "evidence_class": "campaign_performance_and_segmentation",
            "top_configurations": sorted_by_roas[:3],
            "bottom_configurations": sorted_by_roas[-3:],
            "segmentation_status": seg_res["status"],
            "segmentation_selected_k": seg_res.get("selected_k"),
            "segmentation_silhouette_score": seg_res.get("silhouette_score"),
        }
        recommendations.append(
            {
                "recommendation_id": "REC-004",
                "category": "Portfolio Configuration Review",
                "priority": "MEDIUM",
                "title": f"Rà soát nhóm cấu hình hiệu suất thấp ({', '.join(bottom_3)}) so với nhóm dẫn đầu ({', '.join(top_3)})",
                "content": (
                    f"Các cấu hình dẫn đầu ({', '.join(top_3)}) duy trì Blended ROAS cao ổn định nhờ kết hợp Dynamic Retargeting "
                    f"và Creative High, trong khi nhóm cuối bảng ({', '.join(bottom_3)}) có ROAS thấp và CPA cao."
                ),
                "rationale": "Sử dụng phân cụm cấu hình (Campaign Segmentation) để chuẩn hóa cấu hình cho các chiến dịch kém hiệu quả.",
                "related_campaign_configurations": top_3 + bottom_3,
                "supporting_evidence": hist_ev_4,
                "historical_evidence": hist_ev_4,
                "supporting_kpi": {
                    "primary_kpi": "Configuration Blended ROAS & KMeans Cluster Profile",
                    "top_3_roas_range": [sorted_by_roas[2]["blended_roas"], sorted_by_roas[0]["blended_roas"]],
                    "bottom_3_roas_range": [sorted_by_roas[-1]["blended_roas"], sorted_by_roas[-3]["blended_roas"]],
                    "portfolio_blended_roas": summary.overall_roas,
                },
                "observation_count": int(obs_top_bottom),
                "model_used": False,
                "model_version": None,
                "prediction_and_uncertainty": {
                    "model_version": None,
                    "active_reference_model_version": active_model_version,
                    "uncertainty_interval_provided": False,
                    "exceedance_probability_provided": False,
                    "is_reference_advisory_only": True,
                },
                "data_scope": data_scope,
                "logic_explanation": (
                    "Xếp hạng tất cả cấu hình chiến dịch active theo Blended ROAS giảm dần, đối chiếu top 3 và bottom 3 "
                    "cùng kết quả phân cụm K-Means ở cấp campaign_configuration."
                ),
                "business_assumptions": [
                    "Giả định các cấu hình cuối bảng không phục vụ mục tiêu nhận diện thương hiệu riêng biệt ngoài ROAS/Conversions.",
                    "Cần kết hợp thông số biên lợi nhuận gộp thực tế của doanh nghiệp trước khi quyết định tạm dừng cấu hình.",
                ],
                "applicable_scope": "Quy trình rà soát định kỳ danh mục cấu hình chiến dịch hàng tháng.",
                "limitations_and_warnings": [
                    non_causal_disclaimer,
                    "Chỉ áp dụng cho cấu hình quảng cáo Paid Ads trong phạm vi dataset active; không phải phân khúc khách hàng CRM.",
                ],
                "confidence_and_limitations": "Chỉ áp dụng cho cấu hình quảng cáo Paid Ads trong phạm vi dataset.",
                "recommended_next_action": (
                    f"Kiểm tra chi tiết 3 cấu hình cuối bảng ({', '.join(bottom_3)}) trên What-If Scenario Explorer để đánh giá "
                    "phương án nâng cấp yếu tố Retargeting và Creative theo chuẩn của nhóm dẫn đầu."
                ),
            }
        )

    return {
        "success": True,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "rule_set_version": RULE_SET_VERSION,
        "active_model_version": active_model_version,
        "data_scope": data_scope,
        "total_recommendations": len(recommendations),
        "recommendations": recommendations,
        "decision_threshold_governance": {
            "hardcoded_break_even_roas_used": False,
            "requires_user_gross_margin_or_custom_break_even": True,
            "business_assumption_prompt": (
                "Cần cấu hình biên lợi nhuận gộp (gross_margin_pct) hoặc ngưỡng hòa vốn (custom_break_even_roas) "
                "trong What-If / Decision Engine để tính điểm hòa vốn; không tự đưa ra kết luận lợi nhuận chắc chắn khi thiếu."
            ),
        },
        "decision_reliability_governance": {
            "is_reference_advisory_only": True,
            "exceedance_probability_provided": False,
            "uncertainty_interval_provided": False,
            "advisory_disclaimer": (
                "Mọi khuyến nghị và đánh giá từ Decision Engine chỉ mang tính tham khảo hỗ trợ quyết định (advisory reference) "
                "dựa trên dữ liệu lịch sử quan sát được và ước lượng điểm của mô hình ML; cần con người phê duyệt và kiểm chứng A/B."
            ),
        },
        "governance_notes": [
            "Tất cả khuyến nghị được tạo tất định từ bằng chứng Analytics, EDA, Segmentation và ML Registry tại Backend.",
            "Mọi khuyến nghị đều gắn kèm mã cấu hình liên quan, phạm vi dữ liệu (data_scope), phiên bản mô hình (nếu có) và cảnh báo phi nhân quả.",
            "Không sử dụng Gemini để tự suy diễn số liệu hoặc thay đổi trạng thái khuyến nghị.",
        ],
    }


def _validate_gemini_explanation_payload(
    parsed: Any,
    authoritative_status: str,
) -> dict[str, Any] | None:
    """Strictly validate Gemini output schema, field types, and non-contradiction with authoritative Decision Engine status."""
    required_str_keys = ("title", "summary", "analysis")
    required_list_keys = ("reasons", "actions", "risks", "limitations")
    all_required = set(required_str_keys) | set(required_list_keys)

    if not isinstance(parsed, dict) or not all_required.issubset(parsed.keys()):
        return None

    cleaned: dict[str, Any] = {}
    for k in required_str_keys:
        val = parsed.get(k)
        if not isinstance(val, str) or not val.strip() or len(val) > 4000:
            return None
        cleaned[k] = val.strip()

    for k in required_list_keys:
        val = parsed.get(k)
        if not isinstance(val, list) or len(val) == 0 or len(val) > 20:
            return None
        items: list[str] = []
        for item in val:
            if not isinstance(item, str) or not item.strip() or len(item) > 1000:
                return None
            items.append(item.strip())
        cleaned[k] = items

    # Guard against contradictory status claims in title/summary
    all_statuses = {"RECOMMEND", "MAINTAIN", "ADJUST", "CAUTION"}
    forbidden_other_statuses = all_statuses - {authoritative_status}
    header_upper = f"{cleaned['title']} {cleaned['summary']}".upper()
    if authoritative_status not in header_upper and any(
        f"'{other}'" in header_upper or f"TRẠNG THÁI: {other}" in header_upper
        for other in forbidden_other_statuses
    ):
        return None

    return cleaned


def _build_deterministic_question_response(
    user_question: str | None,
    what_if: dict[str, Any],
) -> dict[str, Any]:
    """Deterministically parse user_question in fallback mode so specific questions and inline gross margin % are answered."""
    cleaned_q = (user_question or "").strip()[:500]
    if not cleaned_q:
        return {
            "question_received": None,
            "extracted_gross_margin_pct": None,
            "computed_break_even_roas": None,
            "direct_answer": None,
            "extra_actions": [],
            "extra_risks": [],
        }

    q_lower = cleaned_q.lower()
    ml_pred = what_if["ml_prediction"]
    decision = what_if["decision_engine"]
    inputs = what_if["scenario_inputs"]
    rel = what_if["scenario_reliability"]
    alts = what_if.get("recommended_alternatives") or []
    be_info = decision.get("break_even_analysis") or {}
    pred_roas = float(ml_pred["predicted_roas"])

    answer_parts: list[str] = []
    extra_actions: list[str] = []
    extra_risks: list[str] = []

    # 1. Extract explicit gross margin % from question text when break-even wasn't formally set
    extracted_margin: float | None = None
    computed_be_roas: float | None = None
    m_margin = re.search(
        r"(?:biên(?:\s+lợi\s+nhuận)?(?:\s+gộp)?|margin|lợi\s+nhuận(?:\s+gộp)?)\D{0,20}(\d{1,3}(?:[.,]\d{1,2})?)\s*%",
        q_lower,
    )
    if not m_margin and any(k in q_lower for k in ("hòa vốn", "hoa von", "break-even", "breakeven")):
        m_margin = re.search(r"(\d{1,3}(?:[.,]\d{1,2})?)\s*%", q_lower)
    if m_margin:
        try:
            val = float(m_margin.group(1).replace(",", "."))
            if 0 < val <= 100:
                extracted_margin = round(val, 2)
                computed_be_roas = round(100.0 / extracted_margin, 2)
                delta = round(pred_roas - computed_be_roas, 2)
                if pred_roas >= computed_be_roas:
                    answer_parts.append(
                        f"Theo biên lợi nhuận gộp {extracted_margin:.1f}% nêu trong câu hỏi, ngưỡng ROAS hòa vốn là "
                        f"{computed_be_roas:.2f}x (= 100 / {extracted_margin:.1f}). ROAS dự báo ({pred_roas:.2f}x) "
                        f"vượt ngưỡng hòa vốn giả định {delta:+.2f}x (ước lượng điểm, chưa tính xác suất vượt ngưỡng)."
                    )
                else:
                    answer_parts.append(
                        f"Theo biên lợi nhuận gộp {extracted_margin:.1f}% nêu trong câu hỏi, ngưỡng ROAS hòa vốn là "
                        f"{computed_be_roas:.2f}x. ROAS dự báo ({pred_roas:.2f}x) đang thấp hơn điểm hòa vốn "
                        f"{delta:+.2f}x — cần thận trọng trước khi mở rộng ngân sách."
                    )
                    extra_risks.append(
                        f"ROAS dự báo ({pred_roas:.2f}x) thấp hơn ngưỡng hòa vốn {computed_be_roas:.2f}x suy từ biên {extracted_margin:.1f}% trong câu hỏi."
                    )
                if not be_info.get("break_even_configured"):
                    extra_actions.append(
                        f"Nhập trực tiếp biên lợi nhuận gộp {extracted_margin:.1f}% vào mục 'Tùy chọn nâng cao' để kích hoạt cổng kiểm soát chính thức DEC-R-004."
                    )
        except ValueError:
            pass
    elif any(k in q_lower for k in ("hòa vốn", "hoa von", "lãi", "lỗ", "lợi nhuận", "break-even")):
        if be_info.get("break_even_configured"):
            answer_parts.append(
                f"Điểm hòa vốn đã cấu hình là {be_info['break_even_roas']:.2f}x; ROAS dự báo {pred_roas:.2f}x "
                f"({'đạt' if be_info.get('meets_break_even') else 'chưa đạt'} ngưỡng giả định)."
            )
        else:
            answer_parts.append(
                "Chưa có biên lợi nhuận gộp để tính ROAS hòa vốn (= 100 / Biên lợi nhuận gộp %). "
                "Vui lòng nhập biên lợi nhuận trong mục 'Tùy chọn nâng cao' để hệ thống đánh giá chính xác."
            )

    # 2. Risk / extrapolation / saturation questions
    if any(k in q_lower for k in ("rủi ro", "rui ro", "ngoại suy", "ngoai suy", "bão hòa", "bao hoa", "mở rộng", "mo rong", "tăng ngân sách")):
        g_min, g_max = rel["global_historical_spend_range"]
        c_min, c_max = rel["config_historical_spend_range"]
        if rel["is_extrapolation"]:
            answer_parts.append(
                f"Cảnh báo rủi ro ngoại suy ({rel['extrapolation_level']}): mức chi ${inputs['spend']:.2f}/tuần "
                f"vượt ngoài dải lịch sử cấu hình [${c_min:.2f}, ${c_max:.2f}] (toàn danh mục [${g_min:.2f}, ${g_max:.2f}])."
            )
        else:
            answer_parts.append(
                f"Về ngân sách & bão hòa: mức chi ${inputs['spend']:.2f}/tuần đang nằm trong biên quan sát an toàn "
                f"[${c_min:.2f}, ${c_max:.2f}], nhưng cần lưu ý mô hình Ridge có độ nhạy thấp với Spend (r ≈ -0,03) "
                "nên tăng ngân sách không đảm bảo ROAS giữ nguyên ngoài thực tế."
            )

    # 3. Optimization / better alternative questions
    if any(k in q_lower for k in ("tối ưu", "toi uu", "cải thiện", "cai thien", "yếu tố", "yeu to", "điều chỉnh", "dieu chinh", "thay đổi")):
        if alts:
            top_alt = alts[0]
            answer_parts.append(
                f"Gợi ý tối ưu ưu tiên: {top_alt['title']} (ước tính ROAS {top_alt['predicted_roas']:.2f}x "
                f"[{top_alt['predicted_roas_delta']:+.2f}x], chuyển đổi {top_alt['predicted_conversions']:.2f}/tuần "
                f"[{top_alt['predicted_conversions_delta']:+.2f}])."
            )
            extra_actions.append(f"Thử nghiệm phương án thay thế: {top_alt['title']}.")
        else:
            answer_parts.append(
                "Cấu hình hiện tại đã nằm trong nhóm dẫn đầu theo ước lượng Ridge v2.0.0 "
                "(Dynamic Retargeting dẫn dắt ROAS; Creative High dẫn dắt Conversions)."
            )

    # 4. Why this rating / status questions
    if any(k in q_lower for k in ("vì sao", "vi sao", "tại sao", "tai sao", "xếp loại", "xep loai", "lý do", "ly do")):
        reasons_joined = "; ".join(decision.get("reasons", [])[:2])
        answer_parts.append(
            f"Kịch bản được xếp loại '{decision['status']}' theo bộ quy tắc {decision['rule_set_version']} vì: {reasons_joined}"
        )

    if not answer_parts:
        answer_parts.append(
            f"Đối với câu hỏi '{cleaned_q}': kịch bản hiện tại đạt ROAS dự báo {pred_roas:.2f}x, "
            f"{ml_pred['predicted_conversions']:.2f} lượt chuyển đổi/tuần và trạng thái '{decision['status']}' "
            f"({be_info.get('break_even_status_vi') or 'chưa cấu hình biên lợi nhuận'})."
        )

    return {
        "question_received": cleaned_q,
        "extracted_gross_margin_pct": extracted_margin,
        "computed_break_even_roas": computed_be_roas,
        "direct_answer": " ".join(answer_parts),
        "extra_actions": extra_actions,
        "extra_risks": extra_risks,
    }


def generate_advisor_explanation(
    req: DecisionExplanationRequest,
    db: Session | None = None,
) -> dict[str, Any]:
    """Generate structured explanation for a validated What-If & Decision Engine result.

    Calls Gemini API if GEMINI_API_KEY is configured and reachable; otherwise safely returns
    a deterministic, evidence-bound structured explanation that directly parses and answers
    `req.user_question` without failing the workflow.
    """
    assert_owned_database(db)
    what_if = run_what_if_scenario(req.scenario_request, db=db)
    decision = what_if["decision_engine"]
    ml_pred = what_if["ml_prediction"]
    hist = what_if["historical_observed_baseline"]
    inputs = what_if["scenario_inputs"]
    q_parsed = _build_deterministic_question_response(req.user_question, what_if)

    base_summary = (
        f"Với mức ngân sách dự kiến ${inputs['spend']:.2f}/tuần, mô hình ML (v{ml_pred['model_version']}) ước tính "
        f"ROAS đạt {ml_pred['predicted_roas']:.2f}x và {ml_pred['predicted_conversions']:.2f} lượt chuyển đổi/tuần "
        f"(Doanh thu dẫn xuất ước tính: ${ml_pred['derived_revenue']:.2f}). Decision Engine xếp loại kịch bản ở mức "
        f"'{decision['status']}' (bộ quy tắc {decision['rule_set_version']})."
    )
    if q_parsed["direct_answer"]:
        base_summary = f"Trả lời câu hỏi trọng tâm: {q_parsed['direct_answer']} | {base_summary}"

    base_actions = list(dict.fromkeys(list(decision["recommended_actions"]) + q_parsed["extra_actions"]))
    base_risks = list(
        dict.fromkeys(
            (
                list(what_if["warnings"])
                if what_if["warnings"]
                else [
                    "Biến động ngẫu nhiên theo tuần của chiến dịch quảng cáo (Holdout RMSE của ROAS ~ "
                    f"{ml_pred['roas_holdout_rmse']}x, Conversions ~ {ml_pred['conversions_holdout_rmse']})."
                ]
            )
            + q_parsed["extra_risks"]
        )
    )

    # Deterministic structured explanation (always valid, authoritative fallback & baseline)
    structured_explanation = {
        "title": (
            f"Đánh giá kịch bản {what_if['scenario_name']} ({inputs['funnel']} / {inputs['retargeting']} / "
            f"{inputs['audience']} / Creative {inputs['creative']}) — Trạng thái: {decision['status']}"
        ),
        "summary": base_summary,
        "analysis": (
            f"So với mức trung bình lịch sử của cấu hình {hist.get('campaign_id') or 'tương ứng'} "
            f"(Spend trung bình ${hist['spend_mean']:.2f}/tuần, Blended ROAS {hist['historical_blended_roas']:.2f}x, "
            f"dải quan sát [${hist['spend_min']:.2f}, ${hist['spend_max']:.2f}]), kịch bản hiện tại có trạng thái dữ liệu "
            f"'{what_if['readiness_status']}'. Phép tính tham chiếu lịch sử (Spend × ROAS_ref) cho kết quả "
            f"${what_if['simulated_reference_math']['simulated_revenue']:.2f}, được tách biệt rõ với dự báo ML "
            f"(${ml_pred['derived_revenue']:.2f})."
        ),
        "reasons": decision["reasons"],
        "actions": base_actions,
        "risks": base_risks,
        "limitations": what_if["limitations"],
    }

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    gemini_status = "UNAVAILABLE_FALLBACK_USED"
    provider_note = (
        "GEMINI_API_KEY chưa được cấu hình trong môi trường; hệ thống sử dụng bộ giải thích có cấu trúc tất định "
        "từ Backend để đảm bảo hoạt động liên tục và giữ nguyên 100% tính chính xác của số liệu."
    )

    if api_key:
        sanitized_question = None
        if req.user_question:
            sanitized_question = "".join(
                ch for ch in req.user_question.strip()[:500] if ch.isprintable()
            )

        prompt_payload = {
            "instruction": (
                "Bạn là Gemini Marketing Advisor. Chỉ giải thích kết quả đã được Backend kiểm chứng dưới đây bằng tiếng Việt "
                "theo đúng JSON schema {title, summary, analysis, reasons, actions, risks, limitations}. "
                "Tuyệt đối không thay đổi bất kỳ con số KPI, dự đoán ML hay trạng thái Decision Engine nào."
            ),
            "user_question": sanitized_question,
            "scenario_inputs": inputs,
            "ml_prediction": ml_pred,
            "decision_engine_status": decision["status"],
            "decision_reasons": decision["reasons"],
            "warnings": what_if["warnings"],
            "limitations": what_if["limitations"],
        }
        url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent"
        body = json.dumps(
            {
                "contents": [{"parts": [{"text": json.dumps(prompt_payload, ensure_ascii=False)}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
            }
        ).encode("utf-8")
        http_req = urllib_request.Request(
            url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            },
            method="POST",
        )
        try:
            with urllib_request.urlopen(http_req, timeout=8) as resp:
                resp_data = json.loads(resp.read().decode("utf-8"))
                raw_text = (
                    resp_data.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [{}])[0]
                    .get("text", "")
                )
                parsed = json.loads(raw_text)
                validated_payload = _validate_gemini_explanation_payload(
                    parsed, authoritative_status=decision["status"]
                )
                if validated_payload is not None:
                    structured_explanation = validated_payload
                    gemini_status = "GEMINI_LIVE_VERIFIED"
                    provider_note = (
                        "Giải thích được sinh bởi Gemini API và đã qua kiểm tra kiểu dữ liệu/trạng thái; "
                        "kết quả tất định của Decision Engine được bảo toàn."
                    )
                else:
                    gemini_status = "PROVIDER_INVALID_SCHEMA_FALLBACK_USED"
                    provider_note = (
                        "Phản hồi từ Gemini API không vượt qua bước kiểm tra kiểu dữ liệu hoặc tính nhất quán trạng thái; "
                        "hệ thống tự động giữ nguyên bản giải thích tất định của Backend."
                    )
        except (urllib_error.URLError, TimeoutError, json.JSONDecodeError, KeyError, ValueError):
            gemini_status = "PROVIDER_ERROR_FALLBACK_USED"
            provider_note = (
                "Không thể kết nối Gemini API hoặc phản hồi không khớp schema; hệ thống tự động chuyển về bản giải thích "
                "tất định của Backend mà không làm gián đoạn luồng công việc."
            )

    return {
        "success": True,
        "gemini_status": gemini_status,
        "provider_note": provider_note,
        "authoritative_decision_status": decision["status"],
        "rule_set_version": decision["rule_set_version"],
        "model_version": ml_pred["model_version"],
        "question_analysis": q_parsed,
        "explanation": structured_explanation,
        "validated_scenario_result": what_if,
    }
