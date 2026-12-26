"""SQLAlchemy 2.0 ORM Model for CampaignWeeklyMetric (Domain B5)."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, Float, ForeignKey, Integer, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class CampaignWeeklyMetric(Base):
    __tablename__ = "campaign_weekly_metrics"
    __table_args__ = (
        UniqueConstraint("campaign_id_ref", "record_date", name="uq_campaign_week_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id_ref: Mapped[int] = mapped_column(
        ForeignKey("campaigns.id", ondelete="CASCADE"), index=True, nullable=False
    )
    record_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    audience_size: Mapped[int] = mapped_column(Integer, nullable=False)
    ctr: Mapped[float] = mapped_column(Float, nullable=False)
    conversions: Mapped[int] = mapped_column(Integer, nullable=False)
    roas: Mapped[float] = mapped_column(Float, nullable=False)
    spend: Mapped[float] = mapped_column(Float, nullable=False)
    derived_revenue: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    campaign: Mapped["Campaign"] = relationship(back_populates="weekly_metrics")
