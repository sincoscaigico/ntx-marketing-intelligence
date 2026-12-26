"""Pydantic schemas for Machine Learning Model Metadata and Inference APIs."""

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, field_validator

ALLOWED_FUNNELS = {"TOFU", "MOFU", "BOFU"}
ALLOWED_RETARGETING = {"Standard", "Dynamic"}
ALLOWED_AUDIENCES = {"Custom", "Lookalike_1%", "Lookalike_5%"}
ALLOWED_CREATIVES = {"Low", "High"}


class LagFeatureInputs(BaseModel):
    """Historical lag features required only when prediction_mode == 'next_week_forecast'."""

    conversions_lag1: float = Field(..., ge=0, description="Conversions ở tuần t")
    roas_lag1: float = Field(..., ge=0, description="ROAS ở tuần t")
    ctr_lag1: float = Field(..., ge=0, le=100, description="CTR (%) ở tuần t")
    spend_lag1: float = Field(..., ge=0, description="Spend ($ USD) ở tuần t")
    conversions_roll4_mean: float = Field(..., ge=0, description="Trung bình Conversions 4 tuần gần nhất (<= t)")
    roas_roll4_mean: float = Field(..., ge=0, description="Trung bình ROAS 4 tuần gần nhất (<= t)")


class CampaignPredictionRequest(BaseModel):
    """Input payload for campaign-week outcome prediction."""

    funnel: str = Field(..., description="Giai đoạn phễu: TOFU, MOFU, BOFU")
    retargeting: str = Field(..., description="Loại tiếp thị lại: Standard, Dynamic")
    audience: str = Field(..., description="Tệp đối tượng: Custom, Lookalike_1%, Lookalike_5%")
    creative: str = Field(..., description="Mức độ cá nhân hóa nội dung: Low, High")
    spend: float = Field(..., gt=0, description="Ngân sách tuần dự kiến ($ USD/week)")
    audience_size: Optional[int] = Field(
        None,
        gt=0,
        description="Quy mô tệp đối tượng tuần; nếu bỏ trống sẽ dùng trung bình lịch sử của cấu hình",
    )
    prediction_mode: Literal["configuration_estimate", "next_week_forecast"] = Field(
        default="configuration_estimate",
        description="Chế độ dự đoán: ước lượng cấu hình (pre-campaign) hoặc dự báo tuần kế tiếp (t+1)",
    )
    lag_inputs: Optional[LagFeatureInputs] = Field(
        default=None,
        description="Bắt buộc khi prediction_mode == 'next_week_forecast'",
    )

    @field_validator("funnel")
    @classmethod
    def validate_funnel(cls, v: str) -> str:
        val = v.strip().upper()
        if val not in ALLOWED_FUNNELS:
            raise ValueError(f"funnel phải thuộc {sorted(ALLOWED_FUNNELS)}")
        return val

    @field_validator("retargeting")
    @classmethod
    def validate_retargeting(cls, v: str) -> str:
        val = v.strip()
        if val not in ALLOWED_RETARGETING:
            raise ValueError(f"retargeting phải thuộc {sorted(ALLOWED_RETARGETING)}")
        return val

    @field_validator("audience")
    @classmethod
    def validate_audience(cls, v: str) -> str:
        val = v.strip()
        if val not in ALLOWED_AUDIENCES:
            raise ValueError(f"audience phải thuộc {sorted(ALLOWED_AUDIENCES)}")
        return val

    @field_validator("creative")
    @classmethod
    def validate_creative(cls, v: str) -> str:
        val = v.strip()
        if val not in ALLOWED_CREATIVES:
            raise ValueError(f"creative phải thuộc {sorted(ALLOWED_CREATIVES)}")
        return val


class PredictionOutputs(BaseModel):
    predicted_conversions: float = Field(..., description="[Predicted] Số lượt chuyển đổi tuần dự đoán")
    predicted_roas: float = Field(..., description="[Predicted] Hệ số ROAS tuần dự đoán (x)")
    derived_revenue: float = Field(
        ..., description="[Derived from Prediction] Doanh thu ước tính = spend × predicted_roas ($ USD)"
    )
    derived_cpa: Optional[float] = Field(
        None, description="[Derived from Prediction] CPA ước tính = spend / predicted_conversions; null nếu <= 0"
    )
    conversions_error_band_rmse: float = Field(
        ..., description="Sai số chuẩn thực nghiệm (Holdout RMSE) của mô hình Conversions"
    )
    roas_error_band_rmse: float = Field(
        ..., description="Sai số chuẩn thực nghiệm (Holdout RMSE) của mô hình ROAS"
    )


class CampaignPredictionResponse(BaseModel):
    success: bool = True
    status: str = Field(..., description="READY hoặc OUT_OF_HISTORICAL_RANGE")
    evidence_class: str = "predicted_and_derived"
    inputs_used: dict[str, Any]
    predictions: PredictionOutputs
    historical_reference: dict[str, Any]
    model_info: dict[str, Any]
    local_explanation: dict[str, Any] = Field(
        default_factory=dict,
        description="M5.4 Local Prediction Explanation (hệ số Ridge, đóng góp từng biến sau biến đổi, hướng tác động, và ranh giới phi nhân quả)",
    )
    reliability_diagnostics: dict[str, Any] = Field(
        default_factory=dict,
        description="M5.4 Prediction Reliability, Out-of-Distribution/Extrapolation Diagnostics & Uncertainty Semantics",
    )
    warnings: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
