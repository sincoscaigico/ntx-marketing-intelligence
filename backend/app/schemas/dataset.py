"""Typed Pydantic Schemas for Dataset Management & Import APIs."""

from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.common import PaginationMeta


class DatasetImportItemResponse(BaseModel):
    """Sanitized dataset import metadata (never exposes absolute filesystem paths)."""

    id: int
    dataset_version: str
    dataset_name: str
    source_filename: str = Field(..., description="Tên file nguồn đã chuẩn hóa (không chứa đường dẫn hệ thống)")
    source_sha256: str
    status: Literal["COMPLETED"] = "COMPLETED"
    campaign_count: int
    weekly_row_count: int
    period_start: date
    period_end: date
    is_active: bool
    imported_by_user_id: Optional[int] = None
    imported_at: Optional[str] = None


class DatasetKpiSummaryResponse(BaseModel):
    total_spend: float
    total_conversions: int
    derived_revenue: float
    blended_roas: Optional[float] = None
    blended_cpa: Optional[float] = None
    average_weekly_ctr: Optional[float] = None


class DatasetImportDetailData(DatasetImportItemResponse):
    related_campaigns_count: int
    validation_status: Literal["VALIDATED"] = "VALIDATED"
    kpi_summary: DatasetKpiSummaryResponse
    active_runtime_model_version: Optional[str] = None


class DatasetImportListResponse(BaseModel):
    success: bool = True
    data: list[DatasetImportItemResponse]
    items: list[DatasetImportItemResponse]
    pagination: PaginationMeta


class DatasetImportDetailResponse(BaseModel):
    success: bool = True
    data: DatasetImportDetailData


class DatasetValidationSummary(BaseModel):
    pipeline_version: str
    required_columns_verified: int
    campaign_configurations_count: int
    weeks_per_configuration_min: int
    duplicate_rows: int
    missing_values_total: int
    period_start: str
    period_end: str


class DatasetImportExecutionData(BaseModel):
    import_id: int
    dataset_version: str
    dataset_name: str
    status: Literal["COMPLETED"] = "COMPLETED"
    checksum: str
    rows_processed: int
    campaigns_imported: int
    validation_summary: DatasetValidationSummary
    active_dataset_state: Literal["ACTIVE", "INACTIVE_STAGED"]
    active_runtime_model_version: Optional[str] = None
    created_at: Optional[str] = None


class DatasetImportExecutionResponse(BaseModel):
    success: bool = True
    data: DatasetImportExecutionData
