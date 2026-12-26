"""Analytics Service implementing PostgreSQL-backed Marketing Intelligence KPIs,
KPI Metric Governance (M5 Supplement B), Active Dataset Lineage Binding,
and Anonymous Lead Funnel Summary (0% PII).
"""

from __future__ import annotations

from app.core.db_ownership import assert_owned_database

from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.campaign import Campaign, DatasetImport
from app.models.campaign_weekly_metric import CampaignWeeklyMetric
from app.models.crm import (
    ConsultationRequest,
    ConsultationRequestService,
    Lead,
    LeadSource,
    PipelineStage,
    ServiceCatalog,
)
from app.schemas.analytics import (
    AnalyticsSummaryData,
    AnalyticsSummaryMetadata,
    AnalyticsSummaryResponse,
)

KPI_GOVERNANCE_VERSION = "1.0.0"

OFFICIAL_KPI_DEFINITIONS: dict[str, dict[str, Any]] = {
    "spend": {
        "formula": "SUM(spend)",
        "aggregation_type": "additive_sum",
        "unit": "USD",
        "description": "Tổng chi tiêu quảng cáo trên các quan sát tuần duy nhất thuộc dataset_imports đang active.",
    },
    "conversions": {
        "formula": "SUM(conversions)",
        "aggregation_type": "additive_sum",
        "unit": "count",
        "description": "Tổng số lượt chuyển đổi trên các quan sát tuần duy nhất thuộc dataset_imports đang active.",
    },
    "derived_revenue": {
        "formula": "SUM(spend * roas)",
        "aggregation_type": "additive_derived_sum",
        "unit": "USD",
        "is_derived": True,
        "description": "Doanh thu dẫn xuất từ spend × roas ở cấp quan sát tuần; không phải doanh thu kế toán độc lập.",
    },
    "blended_roas": {
        "formula": "SUM(spend * roas) / SUM(spend)",
        "aggregation_type": "ratio_of_sums_spend_weighted",
        "unit": "ratio_x",
        "null_when": "SUM(spend) == 0",
        "description": "Tỷ suất hoàn vốn tổng hợp có trọng số theo Spend (tỷ số của tổng, không dùng trung bình đơn giản các ROAS tuần).",
    },
    "blended_cpa": {
        "formula": "SUM(spend) / SUM(conversions)",
        "aggregation_type": "ratio_of_sums",
        "unit": "USD_per_conversion",
        "null_when": "SUM(conversions) == 0",
        "description": "Chi phí trung bình trên mỗi chuyển đổi (tỷ số tổng Spend / tổng Conversions).",
    },
    "ctr": {
        "formula": "AVG(ctr)",
        "companion_weighted_formula": "SUM(ctr * audience_size) / SUM(audience_size)",
        "aggregation_type": "arithmetic_mean_weekly_rate",
        "unit": "percent",
        "limitation": (
            "Dataset gốc không có cột Impressions và Clicks nên không thể tính pooled CTR (SUM(clicks)/SUM(impressions)). "
            "Hệ thống công bố rõ arithmetic_mean_weekly_ctr và chỉ số đối chiếu audience_weighted_weekly_ctr."
        ),
    },
}


def get_active_dataset_import(db: Session) -> Optional[DatasetImport]:
    """Return the single active DatasetImport record in PostgreSQL, if any."""
    assert_owned_database(db)
    return db.scalar(
        select(DatasetImport)
        .where(DatasetImport.is_active.is_(True))
        .order_by(DatasetImport.id.desc())
        .limit(1)
    )


def serialize_dataset_lineage(ds_import: Optional[DatasetImport]) -> Optional[dict[str, Any]]:
    if ds_import is None:
        return None
    return {
        "dataset_import_id": ds_import.id,
        "dataset_version": ds_import.dataset_version,
        "dataset_name": ds_import.dataset_name,
        "source_file_path": ds_import.source_file_path,
        "source_sha256": ds_import.source_sha256,
        "campaign_count": ds_import.campaign_count,
        "weekly_row_count": ds_import.weekly_row_count,
        "period_start": ds_import.period_start.isoformat() if ds_import.period_start else None,
        "period_end": ds_import.period_end.isoformat() if ds_import.period_end else None,
        "is_active": ds_import.is_active,
    }


def get_kpi_governance_spec(db: Optional[Session] = None) -> dict[str, Any]:
    """Return the authoritative KPI Metric Governance catalog and active dataset lineage."""
    assert_owned_database(db)
    ds_import = get_active_dataset_import(db) if db is not None else None
    return {
        "kpi_governance_version": KPI_GOVERNANCE_VERSION,
        "dataset_lineage": serialize_dataset_lineage(ds_import),
        "definitions": OFFICIAL_KPI_DEFINITIONS,
        "anti_double_counting_policy": (
            "Tất cả truy vấn KPI chỉ lọc trên dataset_imports.is_active = TRUE và khóa duy nhất (campaign_id_ref, record_date)."
        ),
    }


def get_analytics_summary(db: Session) -> AnalyticsSummaryResponse:
    """Compute overall marketing performance KPIs strictly scoped to the active DatasetImport."""
    assert_owned_database(db)
    active_import = get_active_dataset_import(db)
    lineage = serialize_dataset_lineage(active_import)

    # 1. Total unique campaigns in active dataset
    camp_stmt = select(func.count(Campaign.id))
    if active_import is not None:
        camp_stmt = camp_stmt.where(Campaign.dataset_import_id == active_import.id)
    total_campaigns = int(db.scalar(camp_stmt) or 0)

    # 2. Aggregations from weekly metrics scoped to active dataset
    stmt = (
        select(
            func.count(CampaignWeeklyMetric.id).label("total_records"),
            func.sum(CampaignWeeklyMetric.spend).label("total_spend"),
            func.sum(CampaignWeeklyMetric.conversions).label("total_conversions"),
            func.sum(CampaignWeeklyMetric.spend * CampaignWeeklyMetric.roas).label("total_revenue"),
            func.avg(CampaignWeeklyMetric.ctr).label("average_ctr"),
            func.sum(CampaignWeeklyMetric.ctr * CampaignWeeklyMetric.audience_size).label("weighted_ctr_num"),
            func.sum(CampaignWeeklyMetric.audience_size).label("total_audience_weight"),
            func.min(CampaignWeeklyMetric.record_date).label("period_start"),
            func.max(CampaignWeeklyMetric.record_date).label("period_end"),
        )
        .select_from(CampaignWeeklyMetric)
        .join(CampaignWeeklyMetric.campaign)
    )
    if active_import is not None:
        stmt = stmt.where(Campaign.dataset_import_id == active_import.id)

    row = db.execute(stmt).one()

    total_records = int(row.total_records or 0)
    raw_spend = float(row.total_spend or 0.0)
    total_conversions = int(row.total_conversions or 0)
    raw_revenue = float(row.total_revenue or 0.0)
    raw_ctr = float(row.average_ctr or 0.0)
    aud_weight = float(row.total_audience_weight or 0.0)
    weighted_ctr = (
        round(float(row.weighted_ctr_num) / aud_weight, 2)
        if aud_weight > 0 and row.weighted_ctr_num is not None
        else None
    )

    # 3. Derived ratios with ZeroDivision protection (ratio of sums, NEVER mean of ratios)
    raw_roas = (raw_revenue / raw_spend) if raw_spend != 0 else None
    raw_cpa = (raw_spend / total_conversions) if total_conversions != 0 else None

    data = AnalyticsSummaryData(
        total_campaigns=total_campaigns,
        total_records=total_records,
        total_spend=round(raw_spend, 2),
        total_conversions=total_conversions,
        total_revenue=round(raw_revenue, 2),
        average_ctr=round(raw_ctr, 2),
        overall_roas=round(raw_roas, 2) if raw_roas is not None else None,
        overall_cpa=round(raw_cpa, 2) if raw_cpa is not None else None,
    )

    metadata = AnalyticsSummaryMetadata(
        source="campaign_weekly_metrics",
        period_start=row.period_start,
        period_end=row.period_end,
        ctr_calculation_method="arithmetic_mean_weekly_ctr",
        revenue_calculation_method="derived_spend_times_roas",
        audience_weighted_weekly_ctr=weighted_ctr,
        dataset_lineage=lineage,
        kpi_definitions=OFFICIAL_KPI_DEFINITIONS,
        notes=(
            "total_revenue là doanh thu dẫn xuất (SUM(spend * roas)), không phải doanh thu giao dịch độc lập. "
            "overall_roas được tính theo trọng số Spend (SUM(spend * roas) / SUM(spend)), không phải trung bình cộng ROAS tuần. "
            "Do dataset không cung cấp số lượt hiển thị (Impressions) hay số lượt nhấp (Clicks) "
            "để tính CTR gộp (Clicks/Impressions), average_ctr được tính bằng trung bình cộng "
            "tỷ lệ CTR của tất cả bản ghi tuần quan sát (kèm chỉ số đối chiếu audience_weighted_weekly_ctr)."
        ),
    )

    return AnalyticsSummaryResponse(
        success=True,
        data=data,
        metadata=metadata,
    )


def get_grouped_analytics(
    db: Session,
    *,
    group_by: str,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
) -> list[dict]:
    """Aggregate observed weekly metrics by an allow-listed campaign dimension on the active DatasetImport."""
    assert_owned_database(db)
    active_import = get_active_dataset_import(db)
    group_columns = {
        "funnel": Campaign.funnel,
        "audience": Campaign.audience,
        "retargeting": Campaign.retargeting,
        "creative": Campaign.creative,
    }
    group_column = group_columns[group_by]
    stmt = (
        select(
            group_column.label(group_by),
            func.count(CampaignWeeklyMetric.id).label("record_count"),
            func.count(func.distinct(Campaign.id)).label("campaign_count"),
            func.sum(CampaignWeeklyMetric.spend).label("spend"),
            func.sum(CampaignWeeklyMetric.conversions).label("conversions"),
            func.sum(CampaignWeeklyMetric.spend * CampaignWeeklyMetric.roas).label("derived_revenue"),
            func.avg(CampaignWeeklyMetric.ctr).label("arithmetic_mean_weekly_ctr"),
            func.avg(CampaignWeeklyMetric.audience_size).label("mean_weekly_audience_size"),
        )
        .join(CampaignWeeklyMetric.campaign)
        .group_by(group_column)
        .order_by(group_column)
    )
    if active_import is not None:
        stmt = stmt.where(Campaign.dataset_import_id == active_import.id)
    if start_date is not None:
        stmt = stmt.where(CampaignWeeklyMetric.record_date >= start_date)
    if end_date is not None:
        stmt = stmt.where(CampaignWeeklyMetric.record_date <= end_date)

    result = []
    for row in db.execute(stmt):
        spend = float(row.spend or 0.0)
        conversions = int(row.conversions or 0)
        revenue = float(row.derived_revenue or 0.0)
        result.append(
            {
                group_by: row[0],
                "record_count": int(row.record_count or 0),
                "campaign_count": int(row.campaign_count or 0),
                "spend": round(spend, 2),
                "conversions": conversions,
                "derived_revenue": round(revenue, 2),
                "blended_roas": round(revenue / spend, 2) if spend != 0 else None,
                "blended_cpa": round(spend / conversions, 2) if conversions != 0 else None,
                "arithmetic_mean_weekly_ctr": (
                    round(float(row.arithmetic_mean_weekly_ctr), 2)
                    if row.arithmetic_mean_weekly_ctr is not None
                    else None
                ),
                "mean_weekly_audience_size": (
                    round(float(row.mean_weekly_audience_size), 2)
                    if row.mean_weekly_audience_size is not None
                    else None
                ),
            }
        )
    return result


def get_timeline_analytics(
    db: Session,
    *,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
) -> list[dict]:
    """Aggregate only dates present in the active DatasetImport weekly observation table."""
    assert_owned_database(db)
    active_import = get_active_dataset_import(db)
    stmt = (
        select(
            CampaignWeeklyMetric.record_date.label("date"),
            func.count(CampaignWeeklyMetric.id).label("record_count"),
            func.count(func.distinct(Campaign.id)).label("campaign_count"),
            func.sum(CampaignWeeklyMetric.spend).label("spend"),
            func.sum(CampaignWeeklyMetric.conversions).label("conversions"),
            func.sum(CampaignWeeklyMetric.spend * CampaignWeeklyMetric.roas).label("derived_revenue"),
            func.avg(CampaignWeeklyMetric.ctr).label("arithmetic_mean_weekly_ctr"),
            func.avg(CampaignWeeklyMetric.audience_size).label("mean_weekly_audience_size"),
        )
        .join(CampaignWeeklyMetric.campaign)
        .group_by(CampaignWeeklyMetric.record_date)
        .order_by(CampaignWeeklyMetric.record_date)
    )
    if active_import is not None:
        stmt = stmt.where(Campaign.dataset_import_id == active_import.id)
    if start_date is not None:
        stmt = stmt.where(CampaignWeeklyMetric.record_date >= start_date)
    if end_date is not None:
        stmt = stmt.where(CampaignWeeklyMetric.record_date <= end_date)

    result = []
    for row in db.execute(stmt):
        spend = float(row.spend or 0.0)
        conversions = int(row.conversions or 0)
        revenue = float(row.derived_revenue or 0.0)
        result.append(
            {
                "date": row.date,
                "record_count": int(row.record_count or 0),
                "campaign_count": int(row.campaign_count or 0),
                "spend": round(spend, 2),
                "conversions": conversions,
                "derived_revenue": round(revenue, 2),
                "blended_roas": round(revenue / spend, 2) if spend != 0 else None,
                "blended_cpa": round(spend / conversions, 2) if conversions != 0 else None,
                "arithmetic_mean_weekly_ctr": (
                    round(float(row.arithmetic_mean_weekly_ctr), 2)
                    if row.arithmetic_mean_weekly_ctr is not None
                    else None
                ),
                "mean_weekly_audience_size": (
                    round(float(row.mean_weekly_audience_size), 2)
                    if row.mean_weekly_audience_size is not None
                    else None
                ),
            }
        )
    return result


def get_campaign_performance_analytics(
    db: Session,
    *,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    funnel: Optional[str] = None,
    retargeting: Optional[str] = None,
    audience: Optional[str] = None,
    creative: Optional[str] = None,
) -> list[dict]:
    """Aggregate observed weekly metrics at the campaign configuration level on the active DatasetImport."""
    assert_owned_database(db)
    active_import = get_active_dataset_import(db)
    stmt = (
        select(
            Campaign.campaign_id,
            Campaign.funnel,
            Campaign.retargeting,
            Campaign.audience,
            Campaign.creative,
            func.count(CampaignWeeklyMetric.id).label("record_count"),
            func.sum(CampaignWeeklyMetric.spend).label("spend"),
            func.sum(CampaignWeeklyMetric.conversions).label("conversions"),
            func.sum(CampaignWeeklyMetric.spend * CampaignWeeklyMetric.roas).label("derived_revenue"),
            func.avg(CampaignWeeklyMetric.ctr).label("arithmetic_mean_weekly_ctr"),
            func.avg(CampaignWeeklyMetric.audience_size).label("mean_weekly_audience_size"),
            func.min(CampaignWeeklyMetric.spend).label("min_weekly_spend"),
            func.max(CampaignWeeklyMetric.spend).label("max_weekly_spend"),
        )
        .join(CampaignWeeklyMetric.campaign)
        .group_by(
            Campaign.id,
            Campaign.campaign_id,
            Campaign.funnel,
            Campaign.retargeting,
            Campaign.audience,
            Campaign.creative,
        )
        .order_by(Campaign.id)
    )
    if active_import is not None:
        stmt = stmt.where(Campaign.dataset_import_id == active_import.id)
    if start_date is not None:
        stmt = stmt.where(CampaignWeeklyMetric.record_date >= start_date)
    if end_date is not None:
        stmt = stmt.where(CampaignWeeklyMetric.record_date <= end_date)
    if funnel:
        stmt = stmt.where(Campaign.funnel == funnel)
    if retargeting:
        stmt = stmt.where(Campaign.retargeting == retargeting)
    if audience:
        stmt = stmt.where(Campaign.audience == audience)
    if creative:
        stmt = stmt.where(Campaign.creative == creative)

    result = []
    for row in db.execute(stmt):
        spend = float(row.spend or 0.0)
        conversions = int(row.conversions or 0)
        revenue = float(row.derived_revenue or 0.0)
        result.append(
            {
                "campaign_id": row.campaign_id,
                "funnel": row.funnel,
                "retargeting": row.retargeting,
                "audience": row.audience,
                "creative": row.creative,
                "record_count": int(row.record_count or 0),
                "spend": round(spend, 2),
                "conversions": conversions,
                "derived_revenue": round(revenue, 2),
                "blended_roas": round(revenue / spend, 2) if spend != 0 else None,
                "blended_cpa": round(spend / conversions, 2) if conversions != 0 else None,
                "arithmetic_mean_weekly_ctr": (
                    round(float(row.arithmetic_mean_weekly_ctr), 2)
                    if row.arithmetic_mean_weekly_ctr is not None
                    else None
                ),
                "mean_weekly_audience_size": (
                    round(float(row.mean_weekly_audience_size), 2)
                    if row.mean_weekly_audience_size is not None
                    else None
                ),
                "min_weekly_spend": (
                    round(float(row.min_weekly_spend), 2)
                    if row.min_weekly_spend is not None
                    else None
                ),
                "max_weekly_spend": (
                    round(float(row.max_weekly_spend), 2)
                    if row.max_weekly_spend is not None
                    else None
                ),
            }
        )
    return result


def get_anonymous_lead_funnel_summary(db: Session) -> dict[str, Any]:
    """Return strictly anonymous aggregate CRM funnel counts (0% PII, zero record IDs).

    Designed for MARKETING_ANALYST, SALES_MANAGER, and ADMIN (`analytics:funnel:read_anonymous`).
    Exposes ONLY COUNT(*) grouped by 8 pipeline stages, 12 lead sources, and 9 services.
    """
    assert_owned_database(db)
    # 1. Counts by 8 canonical pipeline stages
    stages = db.scalars(select(PipelineStage).order_by(PipelineStage.stage_order)).all()
    stage_counts_raw = dict(
        db.execute(
            select(Lead.current_stage_code, func.count(Lead.id))
            .where(Lead.is_archived.is_(False))
            .group_by(Lead.current_stage_code)
        ).all()
    )
    by_stage = [
        {
            "stage_code": st.code,
            "display_name": st.display_name,
            "stage_order": st.stage_order,
            "is_terminal": st.is_terminal,
            "lead_count": int(stage_counts_raw.get(st.code, 0)),
        }
        for st in stages
    ]

    # 2. Counts by 12 canonical lead sources
    sources = db.scalars(select(LeadSource).order_by(LeadSource.display_order, LeadSource.id)).all()
    source_counts_raw = dict(
        db.execute(
            select(Lead.source_id, func.count(Lead.id))
            .where(Lead.is_archived.is_(False))
            .group_by(Lead.source_id)
        ).all()
    )
    by_source = [
        {
            "source_code": src.code,
            "display_name": src.display_name,
            "category": src.category,
            "lead_count": int(source_counts_raw.get(src.id, 0)),
        }
        for src in sources
    ]

    # 3. Counts by 9 canonical services across consultation_request_services
    services = db.scalars(select(ServiceCatalog).order_by(ServiceCatalog.display_order, ServiceCatalog.id)).all()
    service_counts_raw = dict(
        db.execute(
            select(ConsultationRequestService.service_code, func.count(ConsultationRequestService.id))
            .group_by(ConsultationRequestService.service_code)
        ).all()
    )
    by_service = [
        {
            "service_code": srv.code,
            "service_name": srv.name,
            "category": srv.category,
            "has_empirical_ml_dataset": srv.has_empirical_ml_dataset,
            "request_count": int(service_counts_raw.get(srv.code, 0)),
        }
        for srv in services
    ]

    total_leads = sum(item["lead_count"] for item in by_stage)
    won_leads = sum(item["lead_count"] for item in by_stage if item["stage_code"] == "WON")
    lost_leads = sum(item["lead_count"] for item in by_stage if item["stage_code"] == "LOST")
    active_leads = total_leads - won_leads - lost_leads
    total_requests = int(db.scalar(select(func.count(ConsultationRequest.id))) or 0)

    return {
        "success": True,
        "privacy_guarantee": "AGGREGATE_COUNTS_ONLY_ZERO_PII",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "totals": {
            "total_leads": total_leads,
            "active_leads": active_leads,
            "won_leads": won_leads,
            "lost_leads": lost_leads,
            "total_consultation_requests": total_requests,
        },
        "by_pipeline_stage": by_stage,
        "by_lead_source": by_source,
        "by_service": by_service,
    }
