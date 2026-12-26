
from app.core.db_ownership import assert_owned_database
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.security import require_permissions
from app.db.session import get_db
from app.models.campaign import Campaign
from app.models.campaign_weekly_metric import CampaignWeeklyMetric
from app.schemas.campaign import CampaignDetailRead, CampaignRead, CampaignWeeklyMetricRead
from app.services.analytics_service import get_active_dataset_import

MARKETING_INTELLIGENCE_GUARD = Depends(
    require_permissions("analytics:campaign:read")
)

router = APIRouter(
    prefix="/campaigns",
    tags=["campaigns"],
    dependencies=[MARKETING_INTELLIGENCE_GUARD],
)


@router.get("", response_model=List[CampaignRead], summary="Danh sách cấu hình chiến dịch")
def get_campaigns(
    funnel: Optional[str] = Query(None, description="Lọc theo phễu (TOFU, MOFU, BOFU)"),
    retargeting: Optional[str] = Query(None, description="Lọc theo tiếp thị lại (Standard, Dynamic)"),
    audience: Optional[str] = Query(None, description="Lọc theo đối tượng (Custom, Lookalike_1%, Lookalike_5%)"),
    creative: Optional[str] = Query(None, description="Lọc theo cá nhân hóa nội dung (Low, High)"),
    db: Session = Depends(get_db),
):
    """
    Trả về danh sách 36 cấu hình chiến dịch thử nghiệm thuộc dataset đang active.
    Hỗ trợ lọc theo các thuộc tính cấu hình chiến dịch.
    """
    assert_owned_database(db)
    active_import = get_active_dataset_import(db)
    stmt = select(Campaign)
    if active_import is not None:
        stmt = stmt.where(Campaign.dataset_import_id == active_import.id)
    if funnel:
        stmt = stmt.where(Campaign.funnel == funnel)
    if retargeting:
        stmt = stmt.where(Campaign.retargeting == retargeting)
    if audience:
        stmt = stmt.where(Campaign.audience == audience)
    if creative:
        stmt = stmt.where(Campaign.creative == creative)

    stmt = stmt.order_by(Campaign.id)
    return db.scalars(stmt).all()


@router.get("/{campaign_id}", response_model=CampaignDetailRead, summary="Chi tiết chiến dịch kèm chuỗi thời gian")
def get_campaign_detail(
    campaign_id: str,
    db: Session = Depends(get_db),
):
    """
    Lấy thông tin chi tiết của một chiến dịch kèm toàn bộ các bản ghi theo tuần (thuộc dataset active).
    Tham số campaign_id có thể là mã chiến dịch ('CAMP_01') hoặc ID số nguyên.
    """
    assert_owned_database(db)
    active_import = get_active_dataset_import(db)
    stmt = select(Campaign).options(selectinload(Campaign.weekly_metrics))
    if active_import is not None:
        stmt = stmt.where(Campaign.dataset_import_id == active_import.id)
    if campaign_id.isdigit():
        stmt = stmt.where(Campaign.id == int(campaign_id))
    else:
        stmt = stmt.where(Campaign.campaign_id == campaign_id.upper())

    campaign = db.scalar(stmt)
    if not campaign:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Chiến dịch '{campaign_id}' không tồn tại trong hệ thống",
        )
    return campaign


@router.get("/{campaign_id}/metrics", response_model=List[CampaignWeeklyMetricRead], summary="Chỉ số hiệu quả theo tuần")
def get_campaign_metrics(
    campaign_id: str,
    db: Session = Depends(get_db),
):
    """
    Lấy danh sách bản ghi hiệu quả theo tuần của một chiến dịch thuộc dataset active.
    """
    assert_owned_database(db)
    active_import = get_active_dataset_import(db)
    if campaign_id.isdigit():
        campaign_stmt = select(Campaign).where(Campaign.id == int(campaign_id))
    else:
        campaign_stmt = select(Campaign).where(Campaign.campaign_id == campaign_id.upper())
    if active_import is not None:
        campaign_stmt = campaign_stmt.where(Campaign.dataset_import_id == active_import.id)

    campaign = db.scalar(campaign_stmt)
    if not campaign:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Chiến dịch '{campaign_id}' không tồn tại trong hệ thống",
        )

    metrics_stmt = (
        select(CampaignWeeklyMetric)
        .where(CampaignWeeklyMetric.campaign_id_ref == campaign.id)
        .order_by(CampaignWeeklyMetric.record_date)
    )
    return db.scalars(metrics_stmt).all()
