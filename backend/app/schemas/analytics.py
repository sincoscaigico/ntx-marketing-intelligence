import datetime
from datetime import date
from typing import Any, Optional
from pydantic import BaseModel, ConfigDict, Field


class AnalyticsSummaryData(BaseModel):
    """Core marketing performance metrics aggregated across portfolio."""
    model_config = ConfigDict(from_attributes=True)

    total_campaigns: int = Field(..., description="Tổng số cấu hình chiến dịch độc lập")
    total_records: int = Field(..., description="Tổng số bản ghi quan sát theo tuần")
    total_spend: float = Field(..., description="Tổng chi tiêu quảng cáo ($ USD)")
    total_conversions: int = Field(..., description="Tổng số lượt chuyển đổi thành công")
    total_revenue: float = Field(..., description="Tổng doanh thu quy đổi từ dữ liệu ($ USD)")
    average_ctr: float = Field(..., description="CTR trung bình (%)")
    overall_roas: Optional[float] = Field(None, description="ROAS tổng hợp; null nếu tổng chi tiêu bằng 0")
    overall_cpa: Optional[float] = Field(None, description="CPA tổng hợp; null nếu conversions bằng 0")


class AnalyticsSummaryMetadata(BaseModel):
    """Metadata describing the data source, timeframe, and calculation methods."""
    source: str = Field(default="campaign_weekly_metrics", description="Bảng nguồn dữ liệu")
    period_start: Optional[date] = Field(None, description="Ngày bắt đầu chu kỳ quan sát")
    period_end: Optional[date] = Field(None, description="Ngày kết thúc chu kỳ quan sát")
    ctr_calculation_method: str = Field(
        default="arithmetic_mean_weekly_ctr",
        description="Phương pháp tính CTR trung bình"
    )
    revenue_calculation_method: str = Field(
        default="derived_spend_times_roas",
        description="Phương pháp tính doanh thu dẫn xuất: SUM(spend * roas)"
    )
    audience_weighted_weekly_ctr: Optional[float] = Field(
        default=None,
        description="CTR tuần có trọng số theo audience_size: SUM(ctr * audience_size) / SUM(audience_size) (chỉ số đối chiếu bổ sung)",
    )
    dataset_lineage: Optional[dict[str, Any]] = Field(
        default=None,
        description="Thông tin truy xuất nguồn gốc dataset_imports đang active trong PostgreSQL",
    )
    kpi_definitions: Optional[dict[str, Any]] = Field(
        default=None,
        description="Công thức chuẩn KPI Metric Governance thống nhất toàn hệ thống",
    )
    notes: Optional[str] = Field(
        default=(
            "total_revenue là doanh thu dẫn xuất (SUM(spend * roas)), không phải doanh thu giao dịch độc lập. "
            "Do dataset không cung cấp số lượt hiển thị (Impressions) hay số lượt nhấp (Clicks) "
            "để tính CTR gộp (Clicks/Impressions), average_ctr được tính bằng trung bình cộng "
            "tỷ lệ CTR của tất cả bản ghi tuần quan sát (trả về 0.0 khi chưa có bản ghi)."
        ),
        description="Ghi chú kỹ thuật về phương pháp tính toán và provenance dữ liệu"
    )


class AnalyticsSummaryResponse(BaseModel):
    """Standard API response envelope for /api/v1/analytics/summary."""
    success: bool = Field(default=True, description="Trạng thái phản hồi thành công")
    data: AnalyticsSummaryData
    metadata: AnalyticsSummaryMetadata


class AnalyticsBreakdownData(BaseModel):
    """KPI aggregates for a group of weekly campaign observations."""

    record_count: int = Field(..., description="Số quan sát tuần trong nhóm")
    campaign_count: int = Field(..., description="Số cấu hình chiến dịch duy nhất trong nhóm")
    spend: float = Field(..., description="Tổng chi tiêu quảng cáo ($ USD)")
    conversions: int = Field(..., description="Tổng số lượt chuyển đổi")
    derived_revenue: float = Field(..., description="Doanh thu dẫn xuất: tổng spend × roas ($ USD)")
    blended_roas: Optional[float] = Field(None, description="Doanh thu dẫn xuất / tổng spend; null nếu spend bằng 0")
    blended_cpa: Optional[float] = Field(None, description="Tổng spend / tổng conversions; null nếu conversions bằng 0")
    arithmetic_mean_weekly_ctr: Optional[float] = Field(
        None, description="Trung bình cộng CTR tuần; không phải pooled CTR"
    )
    mean_weekly_audience_size: Optional[float] = Field(
        None, description="Audience size trung bình theo tuần, không cộng dồn"
    )


class FunnelAnalyticsItem(AnalyticsBreakdownData):
    funnel: str


class AudienceAnalyticsItem(AnalyticsBreakdownData):
    audience: str


class RetargetingAnalyticsItem(AnalyticsBreakdownData):
    retargeting: str


class CreativeAnalyticsItem(AnalyticsBreakdownData):
    creative: str


class AnalyticsTimelineItem(AnalyticsBreakdownData):
    date: datetime.date = Field(..., description="Ngày quan sát tuần; chỉ ngày có dữ liệu mới được trả về")


class AnalyticsQueryMetadata(BaseModel):
    source: str = "campaign_weekly_metrics"
    start_date: Optional[date] = Field(None, description="Ngày bắt đầu được yêu cầu (inclusive)")
    end_date: Optional[date] = Field(None, description="Ngày kết thúc được yêu cầu (inclusive)")
    filters: dict[str, str] = Field(default_factory=dict, description="Các bộ lọc được áp dụng")
    dataset_lineage: Optional[dict[str, Any]] = Field(
        default=None,
        description="Thông tin dataset_imports đang active trong PostgreSQL",
    )
    kpi_governance_version: str = Field(
        default="1.0.0",
        description="Phiên bản chuẩn định nghĩa KPI Metric Governance",
    )
    notes: list[str] = Field(default_factory=list)


class FunnelAnalyticsResponse(BaseModel):
    success: bool = True
    data: list[FunnelAnalyticsItem]
    metadata: AnalyticsQueryMetadata


class AudienceAnalyticsResponse(BaseModel):
    success: bool = True
    data: list[AudienceAnalyticsItem]
    metadata: AnalyticsQueryMetadata


class RetargetingAnalyticsResponse(BaseModel):
    success: bool = True
    data: list[RetargetingAnalyticsItem]
    metadata: AnalyticsQueryMetadata


class CreativeAnalyticsResponse(BaseModel):
    success: bool = True
    data: list[CreativeAnalyticsItem]
    metadata: AnalyticsQueryMetadata


class AnalyticsTimelineResponse(BaseModel):
    success: bool = True
    data: list[AnalyticsTimelineItem]
    metadata: AnalyticsQueryMetadata


class CampaignPerformanceItem(BaseModel):
    campaign_id: str
    funnel: str
    retargeting: str
    audience: str
    creative: str
    record_count: int
    spend: float
    conversions: int
    derived_revenue: float
    blended_roas: Optional[float] = None
    blended_cpa: Optional[float] = None
    arithmetic_mean_weekly_ctr: Optional[float] = None
    mean_weekly_audience_size: Optional[float] = None
    min_weekly_spend: Optional[float] = None
    max_weekly_spend: Optional[float] = None


class CampaignPerformanceResponse(BaseModel):
    success: bool = True
    data: list[CampaignPerformanceItem]
    metadata: AnalyticsQueryMetadata


