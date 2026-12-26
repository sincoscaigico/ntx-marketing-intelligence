from datetime import date

from pydantic import BaseModel, ConfigDict


class CampaignRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    campaign_id: str
    funnel: str
    retargeting: str
    audience: str
    creative: str


class CampaignWeeklyMetricRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    campaign_id_ref: int
    record_date: date
    audience_size: int
    ctr: float
    conversions: int
    roas: float
    spend: float
    derived_revenue: float


class CampaignDetailRead(CampaignRead):
    weekly_metrics: list[CampaignWeeklyMetricRead] = []

