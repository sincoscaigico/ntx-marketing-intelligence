"""Pydantic schemas for Marketing Recommendation, What-If Explorer, Decision Engine, and Gemini Advisor."""

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field

from app.schemas.ml import (
    ALLOWED_AUDIENCES,
    ALLOWED_CREATIVES,
    ALLOWED_FUNNELS,
    ALLOWED_RETARGETING,
    LagFeatureInputs,
)


class WhatIfScenarioRequest(BaseModel):
    """Input payload for What-If Scenario Explorer."""

    campaign_id: Optional[str] = Field(
        None,
        description="Mã chiến dịch tham chiếu (VD: CAMP_01); nếu truyền sẽ tự động điền cấu hình tương ứng",
    )
    funnel: str = Field(default="MOFU", description="TOFU, MOFU, BOFU")
    retargeting: str = Field(default="Dynamic", description="Standard, Dynamic")
    audience: str = Field(default="Custom", description="Custom, Lookalike_1%, Lookalike_5%")
    creative: str = Field(default="High", description="Low, High")
    spend: float = Field(..., gt=0, description="Ngân sách tuần dự kiến ($ USD/week)")
    audience_size: Optional[int] = Field(None, gt=0, description="Quy mô tệp đối tượng tuần dự kiến")
    roas_assumption_mode: Literal["historical_config_blended", "historical_portfolio_blended", "custom_roas"] = Field(
        default="historical_config_blended",
        description="Chế độ chọn ROAS tham chiếu cho phép tính toán học (Reference Math)",
    )
    custom_roas_assumption: Optional[float] = Field(
        default=None,
        ge=0,
        description="Hệ số ROAS giả định tùy chỉnh khi roas_assumption_mode == 'custom_roas'",
    )
    prediction_mode: Literal["configuration_estimate", "next_week_forecast"] = Field(
        default="configuration_estimate"
    )
    lag_inputs: Optional[LagFeatureInputs] = None
    scenario_name: Optional[str] = Field(default="Scenario A", description="Tên định danh kịch bản")
    gross_margin_pct: Optional[float] = Field(
        default=None,
        gt=0,
        le=100,
        description="Biên lợi nhuận gộp giả định của người dùng (%, từ >0 đến 100) để tính Break-Even ROAS = 100 / gross_margin_pct",
    )
    custom_break_even_roas: Optional[float] = Field(
        default=None,
        gt=0,
        description="Ngưỡng Break-Even ROAS giả định trực tiếp từ người dùng (x)",
    )
    comparison_spend_tiers: Optional[list[float]] = Field(
        default=None,
        description="Danh sách các mức ngân sách ($ USD/tuần) để so sánh trên cùng cấu hình (mặc định [200.0, 300.0, 400.0])",
    )


class WhatIfCompareRequest(BaseModel):
    """Compare multiple What-If scenarios side by side under identical model & rule provenance."""

    scenarios: list[WhatIfScenarioRequest] = Field(..., min_length=2, max_length=6)


class DecisionEvaluationRequest(BaseModel):
    """Input payload for standalone deterministic Decision Engine evaluation."""

    funnel: str = "MOFU"
    retargeting: str = "Dynamic"
    audience: str = "Custom"
    creative: str = "High"
    spend: float = Field(..., gt=0)
    predicted_roas: float = Field(..., ge=0)
    predicted_conversions: float = Field(..., ge=0)
    historical_blended_roas: Optional[float] = Field(default=None, ge=0)
    spend_min_observed: Optional[float] = Field(default=None, gt=0)
    spend_max_observed: Optional[float] = Field(default=None, gt=0)
    gross_margin_pct: Optional[float] = Field(default=None, gt=0, le=100)
    custom_break_even_roas: Optional[float] = Field(default=None, gt=0)


class DecisionExplanationRequest(BaseModel):
    """Input payload for Gemini / Structured Decision Advisor explanation."""

    scenario_request: WhatIfScenarioRequest
    user_question: Optional[str] = Field(
        default=None,
        max_length=500,
        description="Câu hỏi phân tích cụ thể của người dùng về kịch bản hiện tại",
    )
