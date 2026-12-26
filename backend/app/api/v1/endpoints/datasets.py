"""Dataset Management & Import HTTP Endpoints (/api/v1/datasets/*).1B."""

from __future__ import annotations

from app.core.db_ownership import assert_owned_database

from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from sqlalchemy.orm import Session

from app.core.security import require_permissions
from app.db.session import get_db
from app.models.crm import User
from app.schemas.dataset import (
    DatasetImportDetailResponse,
    DatasetImportExecutionResponse,
    DatasetImportListResponse,
)
from app.services.audit_service import extract_request_metadata
from app.services.dataset_service import (
    get_dataset_import_detail,
    import_campaign_dataset_csv,
    list_dataset_imports_paginated,
)

router = APIRouter(prefix="/datasets", tags=["datasets"])


@router.get(
    "",
    response_model=DatasetImportListResponse,
    summary="Danh sách các phiên bản dataset đã nạp (có phân trang và lọc)",
)
def get_datasets(
    is_active: Optional[bool] = Query(None, description="Lọc theo trạng thái dataset đang active"),
    search: Optional[str] = Query(None, max_length=120, description="Tìm theo tên hoặc phiên bản dataset"),
    page: int = Query(1, ge=1, description="Trang hiện tại (>= 1)"),
    page_size: int = Query(20, ge=1, le=100, description="Số bản ghi mỗi trang (1..100)"),
    sort_by: Optional[str] = Query(None, description="Cột sắp xếp: id, imported_at, dataset_version, weekly_row_count, campaign_count"),
    sort_order: Literal["asc", "desc"] = Query("desc", description="Chiều sắp xếp: asc hoặc desc"),
    _current_user: User = Depends(require_permissions("analytics:campaign:read")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return list_dataset_imports_paginated(
        db,
        is_active=is_active,
        search=search,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@router.get(
    "/{dataset_import_id}",
    response_model=DatasetImportDetailResponse,
    summary="Chi tiết metadata, lineage và KPI tổng quan của một phiên bản dataset",
)
def get_dataset_detail(
    dataset_import_id: int,
    _current_user: User = Depends(require_permissions("analytics:campaign:read")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return get_dataset_import_detail(db, dataset_import_id)


@router.post(
    "/import",
    status_code=201,
    response_model=DatasetImportExecutionResponse,
    summary="Tải lên và nạp phiên bản dataset chiến dịch CSV mới qua data pipeline chuẩn",
)
async def post_dataset_import(
    request: Request,
    file: UploadFile = File(..., description="Tệp CSV chuẩn 11 cột chiến dịch (UTF-8)"),
    dataset_name: str = Form(..., min_length=2, max_length=120),
    dataset_version: Optional[str] = Form(None, max_length=40),
    activate: bool = Form(False, description="Đặt dataset mới làm active hay giữ staged (mặc định False)"),
    current_user: User = Depends(require_permissions("analytics:dataset:import")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return await import_campaign_dataset_csv(
        db,
        upload_file=file,
        dataset_name=dataset_name,
        dataset_version=dataset_version,
        activate=activate,
        current_user=current_user,
        ip_address=ip_address,
        user_agent=user_agent,
    )
