
from app.core.db_ownership import assert_owned_database
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.security import require_permissions
from app.db.session import get_db
from app.schemas.analytics import (
    AnalyticsQueryMetadata,
    AnalyticsSummaryResponse,
    AnalyticsTimelineResponse,
    AudienceAnalyticsResponse,
    CampaignPerformanceResponse,
    CreativeAnalyticsResponse,
    FunnelAnalyticsResponse,
    RetargetingAnalyticsResponse,
)
from app.services.analytics_service import (
    KPI_GOVERNANCE_VERSION,
    get_active_dataset_import,
    get_analytics_summary,
    get_anonymous_lead_funnel_summary,
    get_campaign_performance_analytics,
    get_grouped_analytics,
    get_kpi_governance_spec,
    get_timeline_analytics,
    serialize_dataset_lineage,
)
from app.services.data_pipeline_service import (
    generate_eda_report,
    segment_campaign_configurations,
    verify_active_dataset_quality,
)
from app.services.external_benchmark_service import (
    get_kag_benchmark_report,
    get_kag_prediction_options,
    get_uci_lead_scoring_benchmark,
    predict_kag_targeting,
)

MARKETING_INTELLIGENCE_GUARD = Depends(
    require_permissions("analytics:campaign:read")
)
ANONYMOUS_FUNNEL_GUARD = Depends(
    require_permissions("analytics:funnel:read_anonymous")
)

router = APIRouter(
    tags=["analytics"],
)


@router.get(
    "/summary",
    response_model=AnalyticsSummaryResponse,
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
    summary="Chỉ số hiệu quả tiếp thị tổng quan (Executive KPI Summary)",
)
def get_summary(
    db: Session = Depends(get_db),
) -> AnalyticsSummaryResponse:
    """
    Trả về bộ chỉ số vĩ mô tích lũy của toàn bộ portfolio chiến dịch quảng cáo:
    
    - **total_campaigns**: Tổng số cấu hình chiến dịch độc lập (36).
    - **total_records**: Tổng số quan sát theo tuần (1,872).
    - **total_spend**: Tổng chi tiêu quảng cáo ($433,804.48).
    - **total_conversions**: Tổng số lượt chuyển đổi thành công (2,237).
    - **total_revenue**: Tổng doanh thu quy đổi từ dữ liệu ($1,050,993.21).
    - **average_ctr**: Tỷ lệ CTR trung bình (1.19%).
    - **overall_roas**: Tỷ suất hoàn vốn tổng hợp (2.42x).
    - **overall_cpa**: Chi phí trung bình trên mỗi chuyển đổi ($193.92).
    """
    assert_owned_database(db)
    return get_analytics_summary(db=db)


def _validate_date_range(start_date: date | None, end_date: date | None) -> None:
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(status_code=422, detail="start_date must be on or before end_date")


def _query_metadata(
    start_date: date | None,
    end_date: date | None,
    *,
    db: Session | None = None,
    group_by: str | None = None,
) -> AnalyticsQueryMetadata:
    assert_owned_database(db)
    filters = {"group_by": group_by} if group_by else {}
    lineage = serialize_dataset_lineage(get_active_dataset_import(db)) if db is not None else None
    return AnalyticsQueryMetadata(
        start_date=start_date,
        end_date=end_date,
        filters=filters,
        dataset_lineage=lineage,
        kpi_governance_version=KPI_GOVERNANCE_VERSION,
        notes=[
            "Revenue is derived as spend × roas; it is not directly observed revenue.",
            "Blended ROAS is spend-weighted (SUM(spend * roas) / SUM(spend)), never a simple average of weekly ROAS.",
            "CTR is the arithmetic mean of weekly CTR observations, not pooled CTR (raw Impressions/Clicks are absent).",
            "Grouped records are repeated weekly observations of campaign configurations on the active dataset_import; group differences are descriptive, not causal.",
        ],
    )


@router.get(
    "/funnel",
    response_model=FunnelAnalyticsResponse,
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
    summary="Phân tích KPI theo funnel",
)
def get_funnel_analytics(
    start_date: date | None = Query(None, description="Ngày bắt đầu inclusive, định dạng YYYY-MM-DD"),
    end_date: date | None = Query(None, description="Ngày kết thúc inclusive, định dạng YYYY-MM-DD"),
    db: Session = Depends(get_db),
) -> FunnelAnalyticsResponse:
    assert_owned_database(db)
    _validate_date_range(start_date, end_date)
    return FunnelAnalyticsResponse(
        data=get_grouped_analytics(db, group_by="funnel", start_date=start_date, end_date=end_date),
        metadata=_query_metadata(start_date, end_date, db=db, group_by="funnel"),
    )


@router.get(
    "/audience",
    response_model=AudienceAnalyticsResponse,
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
    summary="Phân tích KPI theo audience",
)
def get_audience_analytics(
    start_date: date | None = Query(None, description="Ngày bắt đầu inclusive, định dạng YYYY-MM-DD"),
    end_date: date | None = Query(None, description="Ngày kết thúc inclusive, định dạng YYYY-MM-DD"),
    db: Session = Depends(get_db),
) -> AudienceAnalyticsResponse:
    assert_owned_database(db)
    _validate_date_range(start_date, end_date)
    return AudienceAnalyticsResponse(
        data=get_grouped_analytics(db, group_by="audience", start_date=start_date, end_date=end_date),
        metadata=_query_metadata(start_date, end_date, db=db, group_by="audience"),
    )


@router.get(
    "/retargeting",
    response_model=RetargetingAnalyticsResponse,
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
    summary="Phân tích KPI theo retargeting",
)
def get_retargeting_analytics(
    start_date: date | None = Query(None, description="Ngày bắt đầu inclusive, định dạng YYYY-MM-DD"),
    end_date: date | None = Query(None, description="Ngày kết thúc inclusive, định dạng YYYY-MM-DD"),
    db: Session = Depends(get_db),
) -> RetargetingAnalyticsResponse:
    assert_owned_database(db)
    _validate_date_range(start_date, end_date)
    return RetargetingAnalyticsResponse(
        data=get_grouped_analytics(db, group_by="retargeting", start_date=start_date, end_date=end_date),
        metadata=_query_metadata(start_date, end_date, db=db, group_by="retargeting"),
    )


@router.get(
    "/creative",
    response_model=CreativeAnalyticsResponse,
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
    summary="Phân tích KPI theo creative",
)
def get_creative_analytics(
    start_date: date | None = Query(None, description="Ngày bắt đầu inclusive, định dạng YYYY-MM-DD"),
    end_date: date | None = Query(None, description="Ngày kết thúc inclusive, định dạng YYYY-MM-DD"),
    db: Session = Depends(get_db),
) -> CreativeAnalyticsResponse:
    assert_owned_database(db)
    _validate_date_range(start_date, end_date)
    return CreativeAnalyticsResponse(
        data=get_grouped_analytics(db, group_by="creative", start_date=start_date, end_date=end_date),
        metadata=_query_metadata(start_date, end_date, db=db, group_by="creative"),
    )


@router.get(
    "/timeline",
    response_model=AnalyticsTimelineResponse,
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
    summary="Timeline KPI theo tuần có dữ liệu",
)
def get_analytics_timeline(
    start_date: date | None = Query(None, description="Ngày bắt đầu inclusive, định dạng YYYY-MM-DD"),
    end_date: date | None = Query(None, description="Ngày kết thúc inclusive, định dạng YYYY-MM-DD"),
    db: Session = Depends(get_db),
) -> AnalyticsTimelineResponse:
    assert_owned_database(db)
    _validate_date_range(start_date, end_date)
    return AnalyticsTimelineResponse(
        data=get_timeline_analytics(db, start_date=start_date, end_date=end_date),
        metadata=_query_metadata(start_date, end_date, db=db),
    )


@router.get(
    "/campaign-performance",
    response_model=CampaignPerformanceResponse,
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
    summary="Hiệu quả tổng hợp theo từng cấu hình chiến dịch",
)
def get_campaign_performance(
    start_date: date | None = Query(None, description="Ngày bắt đầu inclusive, định dạng YYYY-MM-DD"),
    end_date: date | None = Query(None, description="Ngày kết thúc inclusive, định dạng YYYY-MM-DD"),
    funnel: str | None = Query(None),
    retargeting: str | None = Query(None),
    audience: str | None = Query(None),
    creative: str | None = Query(None),
    db: Session = Depends(get_db),
) -> CampaignPerformanceResponse:
    assert_owned_database(db)
    _validate_date_range(start_date, end_date)
    return CampaignPerformanceResponse(
        data=get_campaign_performance_analytics(
            db,
            start_date=start_date,
            end_date=end_date,
            funnel=funnel,
            retargeting=retargeting,
            audience=audience,
            creative=creative,
        ),
        metadata=_query_metadata(start_date, end_date, db=db, group_by="campaign_id"),
    )


@router.get(
    "/eda",
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
    summary="Báo cáo phân tích khám phá dữ liệu (EDA) tái lập",
)
def get_eda_summary(
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return {
        "success": True,
        "data": generate_eda_report(db=db),
    }


@router.get(
    "/segmentation",
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
    summary="Phân cụm cấu hình chiến dịch (Campaign Configuration Clustering)",
)
def get_campaign_segmentation(
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return {
        "success": True,
        "data": segment_campaign_configurations(db=db),
    }


@router.get(
    "/data-quality",
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
    summary="Báo cáo kiểm định chất lượng dữ liệu & lineage (Read-Only Data Quality Audit)",
)
def get_data_quality_report(
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return {
        "success": True,
        "data": verify_active_dataset_quality(db=db),
    }


@router.get(
    "/kpi-governance",
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
    summary="Quy chuẩn định nghĩa công thức KPI chính thức (KPI Metric Governance)",
)
def get_kpi_governance(
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return {
        "success": True,
        "data": get_kpi_governance_spec(db=db),
    }


@router.get(
    "/lead-funnel-summary",
    dependencies=[ANONYMOUS_FUNNEL_GUARD],
    summary="Tổng hợp phễu Lead ẩn danh (0% PII, chỉ COUNT(*))",
)
def get_lead_funnel_summary(
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return get_anonymous_lead_funnel_summary(db=db)


@router.get(
    "/external/kag-benchmark",
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
    summary="Đối chứng đa bộ dữ liệu: Facebook Ads (KAG_conversion_data.csv, 0% PII)",
)
def get_external_kag_benchmark() -> dict:
    return {
        "success": True,
        "data": get_kag_benchmark_report(),
    }


class KagPredictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    campaign_id: Literal["916", "936", "1178"]
    age: Literal["30-34", "35-39", "40-44", "45-49"]
    gender: Literal["F", "M"]
    interest: str = Field(..., min_length=1, max_length=10)
    spent_usd: float = Field(..., gt=0, le=1000)


@router.get(
    "/external/kag-options",
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
    summary="Danh sách tham số hợp lệ cho mô hình dự báo & gợi ý nhắm mục tiêu KAG",
)
def get_external_kag_options() -> dict:
    return {
        "success": True,
        "data": get_kag_prediction_options(),
    }


@router.post(
    "/external/kag-predict",
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
    summary="Dự báo chuyển đổi và gợi ý Top 3 phân khúc mục tiêu KAG Facebook Ads (chống rò rỉ dữ liệu)",
)
def post_external_kag_predict(payload: KagPredictRequest) -> dict:
    return {
        "success": True,
        "data": predict_kag_targeting(
            campaign_id=payload.campaign_id,
            age=payload.age,
            gender=payload.gender,
            interest=payload.interest,
            spent_usd=payload.spent_usd,
        ),
    }


@router.get(
    "/external/uci-lead-scoring",
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
    summary="Tham chiếu ngoại tuyến độc lập: UCI Bank Marketing (duration excluded, 0% PII; không dùng làm trọng số CRM)",
)
def get_external_uci_lead_scoring() -> dict:
    return {
        "success": True,
        "data": get_uci_lead_scoring_benchmark(),
    }


