"""Pydantic schemas for CRM workflows and public intake.

Covers:
- Public Consultation Intake (unauthenticated, honeypot, privacy consent, 9 services, UTM)
- CRM Accounts, Contacts, Leads & Consultation Requests
- 8-Stage Pipeline Transitions (strict canonical codes; rejects ASSIGNED / CONVERTED)
- Versioned Customer Needs
- Interactions, Follow-ups & Appointments
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import PaginationMeta
from app.schemas.iam import AdminOverrideFields

CanonicalAccountType = Literal["INDIVIDUAL", "BUSINESS", "PARTNER"]
CanonicalLeadSourceCode = Literal[
    "WEBSITE",
    "FACEBOOK",
    "ZALO",
    "WHATSAPP",
    "PHONE",
    "EMAIL",
    "REFERRAL",
    "PARTNER",
    "EVENT",
    "OUTBOUND",
    "DIRECT",
    "OTHER",
]
CanonicalPipelineStageCode = Literal[
    "NEW_LEAD",
    "CONTACTED",
    "QUALIFIED",
    "CONSULTATION",
    "PROPOSAL",
    "NEGOTIATION",
    "WON",
    "LOST",
]
CanonicalInteractionChannel = Literal[
    "CALL",
    "EMAIL",
    "MEETING",
    "ZALO",
    "WHATSAPP",
    "INTERNAL_NOTE",
    "OTHER",
]
CanonicalFollowUpPriority = Literal["LOW", "MEDIUM", "HIGH", "URGENT"]
CanonicalFollowUpStatus = Literal["PENDING", "COMPLETED", "CANCELLED"]
CanonicalMeetingFormat = Literal["ONLINE_MEETING", "IN_PERSON", "PHONE_CALL"]
CanonicalAppointmentStatus = Literal["SCHEDULED", "COMPLETED", "CANCELLED", "RESCHEDULED", "NO_SHOW"]


# 1. Public Consultation Intake (Unauthenticated)


class PublicConsultationRequestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=5, max_length=120)
    phone: Optional[str] = Field(None, max_length=30)
    company_name: Optional[str] = Field(None, max_length=150)
    account_type: Optional[CanonicalAccountType] = None
    budget_range: Optional[str] = Field(None, max_length=60)
    service_codes: list[str] = Field(..., min_length=1, max_length=9)
    message: str = Field(..., min_length=5, max_length=2000)
    privacy_consent_accepted: bool = Field(...)
    # Anti-bot honeypot field (must remain empty/None for legitimate human submissions)
    website_url_honeypot: Optional[str] = Field(None, max_length=255)
    # Optional marketing attribution parameters
    utm_source: Optional[str] = Field(None, max_length=100)
    utm_medium: Optional[str] = Field(None, max_length=100)
    utm_campaign: Optional[str] = Field(None, max_length=150)
    utm_content: Optional[str] = Field(None, max_length=150)
    utm_term: Optional[str] = Field(None, max_length=150)
    referrer_url: Optional[str] = Field(None, max_length=500)
    # Optional client-supplied idempotency key (hashed before persistence; never stores PII)
    idempotency_key: Optional[str] = Field(None, max_length=64)


# 2. CRM Accounts, Contacts & Leads


class CrmAccountCreateRequest(AdminOverrideFields):
    model_config = ConfigDict(extra="forbid")

    account_name: str = Field(..., min_length=2, max_length=150)
    account_type: CanonicalAccountType = "BUSINESS"
    industry: Optional[str] = Field(None, max_length=80)
    website_url: Optional[str] = Field(None, max_length=255)
    tax_id: Optional[str] = Field(None, max_length=50)
    company_size_hint: Optional[str] = Field(None, max_length=50)
    monthly_budget_hint: Optional[str] = Field(None, max_length=60)
    account_owner_employee_id: Optional[int] = Field(None, gt=0)
    # Every account requires at least one primary contact
    primary_contact_name: str = Field(..., min_length=2, max_length=120)
    primary_contact_email: Optional[str] = Field(None, min_length=5, max_length=120)
    primary_contact_phone: Optional[str] = Field(None, max_length=30)
    primary_contact_job_title: Optional[str] = Field(None, max_length=80)


class CrmContactCreateRequest(AdminOverrideFields):
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(..., min_length=2, max_length=120)
    email: Optional[str] = Field(None, min_length=5, max_length=120)
    phone: Optional[str] = Field(None, max_length=30)
    job_title: Optional[str] = Field(None, max_length=80)
    is_primary: bool = False


class CrmContactUpdateRequest(AdminOverrideFields):
    model_config = ConfigDict(extra="forbid")

    full_name: Optional[str] = Field(None, min_length=2, max_length=120)
    email: Optional[str] = Field(None, min_length=5, max_length=120)
    phone: Optional[str] = Field(None, max_length=30)
    job_title: Optional[str] = Field(None, max_length=80)
    is_primary: Optional[bool] = None


class CrmLeadCreateRequest(AdminOverrideFields):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=3, max_length=180)
    account_id: int = Field(..., gt=0)
    primary_contact_id: Optional[int] = Field(None, gt=0)
    source_code: CanonicalLeadSourceCode
    source_detail: Optional[str] = Field(None, max_length=255)
    lead_owner_employee_id: Optional[int] = Field(None, gt=0)
    estimated_value: Optional[float] = Field(None, ge=0)
    budget_range_hint: Optional[str] = Field(None, max_length=60)
    utm_source: Optional[str] = Field(None, max_length=100)
    utm_medium: Optional[str] = Field(None, max_length=100)
    utm_campaign: Optional[str] = Field(None, max_length=150)
    utm_content: Optional[str] = Field(None, max_length=150)
    utm_term: Optional[str] = Field(None, max_length=150)
    referrer_url: Optional[str] = Field(None, max_length=500)


# 3. 8-Stage Pipeline Transitions


class LeadStageTransitionRequest(AdminOverrideFields):
    model_config = ConfigDict(extra="forbid")

    to_stage_code: CanonicalPipelineStageCode
    change_note: Optional[str] = Field(None, max_length=1000)
    lost_reason: Optional[str] = Field(None, max_length=1000)
    reopen_reason: Optional[str] = Field(None, max_length=1000)
    estimated_value: Optional[float] = Field(None, gt=0)


# 4. Versioned Customer Needs


class CustomerNeedUpsertRequest(AdminOverrideFields):
    model_config = ConfigDict(extra="forbid")

    primary_objective: str = Field(..., min_length=3, max_length=180)
    interested_service_codes: list[str] = Field(default_factory=list, max_length=9)
    target_channels: list[str] = Field(default_factory=list, max_length=12)
    estimated_weekly_budget_min: Optional[float] = Field(None, ge=0)
    estimated_weekly_budget_max: Optional[float] = Field(None, ge=0)
    timeline_expectation: Optional[str] = Field(None, max_length=100)
    pain_points: Optional[str] = Field(None, max_length=2000)
    internal_qualification_notes: Optional[str] = Field(None, max_length=2000)
    change_summary: Optional[str] = Field(None, max_length=255)


# 5. Interactions


class InteractionCreateRequest(AdminOverrideFields):
    model_config = ConfigDict(extra="forbid")

    interaction_channel: CanonicalInteractionChannel
    summary: str = Field(..., min_length=3, max_length=2000)
    internal_notes: Optional[str] = Field(None, max_length=2000)
    contact_id: Optional[int] = Field(None, gt=0)
    interacted_at: Optional[datetime] = None


class InteractionUpdateRequest(AdminOverrideFields):
    model_config = ConfigDict(extra="forbid")

    interaction_channel: Optional[CanonicalInteractionChannel] = None
    summary: Optional[str] = Field(None, min_length=3, max_length=2000)
    internal_notes: Optional[str] = Field(None, max_length=2000)


# 6. Follow-Ups


class FollowUpCreateRequest(AdminOverrideFields):
    model_config = ConfigDict(extra="forbid")

    lead_id: int = Field(..., gt=0)
    assigned_employee_id: Optional[int] = Field(None, gt=0)
    task_title: str = Field(..., min_length=3, max_length=180)
    task_notes: Optional[str] = Field(None, max_length=2000)
    priority: CanonicalFollowUpPriority = "MEDIUM"
    due_at: datetime


class FollowUpUpdateRequest(AdminOverrideFields):
    model_config = ConfigDict(extra="forbid")

    task_title: Optional[str] = Field(None, min_length=3, max_length=180)
    task_notes: Optional[str] = Field(None, max_length=2000)
    priority: Optional[CanonicalFollowUpPriority] = None
    due_at: Optional[datetime] = None


# 7. Appointments


class AppointmentCreateRequest(AdminOverrideFields):
    model_config = ConfigDict(extra="forbid")

    lead_id: int = Field(..., gt=0)
    contact_id: Optional[int] = Field(None, gt=0)
    host_employee_id: Optional[int] = Field(None, gt=0)
    scheduled_start_at: datetime
    scheduled_end_at: datetime
    meeting_format: CanonicalMeetingFormat = "ONLINE_MEETING"
    meeting_link_or_location: Optional[str] = Field(None, max_length=255)
    agenda_notes: Optional[str] = Field(None, max_length=2000)
    internal_notes: Optional[str] = Field(None, max_length=2000)


class AppointmentUpdateRequest(AdminOverrideFields):
    model_config = ConfigDict(extra="forbid")

    scheduled_start_at: Optional[datetime] = None
    scheduled_end_at: Optional[datetime] = None
    meeting_format: Optional[CanonicalMeetingFormat] = None
    meeting_link_or_location: Optional[str] = Field(None, max_length=255)
    status: Optional[CanonicalAppointmentStatus] = None
    agenda_notes: Optional[str] = Field(None, max_length=2000)
    internal_notes: Optional[str] = Field(None, max_length=2000)


# 8. CRM Response Schemas (Contract & Sensitive Field Control)


class CrmContactSummaryResponse(BaseModel):
    id: int
    full_name: str
    email: Optional[str] = None
    phone: Optional[str] = None
    job_title: Optional[str] = None
    is_primary: bool
    is_anonymized: bool


class CrmAccountAssignmentSummaryResponse(BaseModel):
    id: int
    previous_owner_employee_id: Optional[int] = None
    new_owner_employee_id: int
    assigned_by_user_id: int
    assignment_reason: str
    is_active: bool
    assigned_at: Optional[str] = None


class CrmAccountFullResponse(BaseModel):
    id: int
    account_code: str
    account_name: str
    account_type: str
    account_owner_employee_id: Optional[int] = None
    account_owner_name: Optional[str] = None
    industry: Optional[str] = None
    website_url: Optional[str] = None
    tax_id: Optional[str] = None
    tax_id_masked: bool = False
    company_size_hint: Optional[str] = None
    monthly_budget_hint: Optional[str] = None
    primary_email: Optional[str] = None
    primary_phone: Optional[str] = None
    has_duplicate_warning: bool = False
    duplicate_warning_notes: Optional[str] = None
    is_anonymized: bool = False
    is_archived: bool = False
    archived_at: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    access_tier: Literal["FULL"] = "FULL"
    contacts: list[CrmContactSummaryResponse] = Field(default_factory=list)
    account_assignments: list[CrmAccountAssignmentSummaryResponse] = Field(default_factory=list)


class CrmAccountMaskedResponse(BaseModel):
    """2-Tier Masked Shared Directory summary for non-owned accounts (`crm:account:read_shared_masked`)."""

    id: int
    account_code: str
    account_name: str
    account_type: str
    account_owner_employee_id: Optional[int] = None
    account_owner_name: Optional[str] = None
    industry: Optional[str] = None
    masked_email: Optional[str] = None
    masked_phone: Optional[str] = None
    access_tier: Literal["SHARED_MASKED"] = "SHARED_MASKED"


class CrmAccountDetailEnvelope(BaseModel):
    success: bool = True
    data: CrmAccountFullResponse


class CrmAccountListEnvelope(BaseModel):
    success: bool = True
    data: list[Union[CrmAccountFullResponse, CrmAccountMaskedResponse]]
    items: list[Union[CrmAccountFullResponse, CrmAccountMaskedResponse]]
    pagination: PaginationMeta


class CrmLeadCustomerNeedSummaryResponse(BaseModel):
    id: int
    version_number: int
    primary_objective: str
    pain_points: Optional[str] = None
    internal_qualification_notes: Optional[str] = None


class CrmLeadInteractionSummaryResponse(BaseModel):
    id: int
    interaction_channel: str
    summary: str
    internal_notes: Optional[str] = None
    interacted_at: Optional[str] = None


class CrmLeadAssignmentSummaryResponse(BaseModel):
    id: int
    previous_owner_employee_id: Optional[int] = None
    new_owner_employee_id: int
    assigned_by_user_id: int
    assignment_reason: str
    is_active: bool
    assigned_at: Optional[str] = None


class CrmLeadIntelligenceResponse(BaseModel):
    priority_score: int
    priority_tier: Literal["HIGH", "MEDIUM", "LOW", "CLOSED"]
    priority_label: str
    priority_reasons: list[str] = Field(default_factory=list)
    sla_overdue: bool = False
    overdue_followup_count: int = 0
    days_since_update: int = 0
    sla_alert_message: Optional[str] = None
    scoring_basis: str


class CrmLeadFullResponse(BaseModel):
    id: int
    lead_code: str
    title: str
    account_id: int
    primary_contact_id: int
    source_id: int
    source_code: Optional[str] = None
    source_detail: Optional[str] = None
    creation_mode: str
    utm_source: Optional[str] = None
    utm_medium: Optional[str] = None
    utm_campaign: Optional[str] = None
    utm_content: Optional[str] = None
    utm_term: Optional[str] = None
    referrer_url: Optional[str] = None
    current_stage_code: str
    lead_owner_employee_id: Optional[int] = None
    lead_owner_name: Optional[str] = None
    estimated_value: Optional[float] = None
    budget_range_hint: Optional[str] = None
    lost_reason: Optional[str] = None
    closed_at: Optional[str] = None
    reopened_count: int = 0
    has_duplicate_warning: bool = False
    duplicate_warning_notes: Optional[str] = None
    is_archived: bool = False
    archived_at: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    customer_need: Optional[CrmLeadCustomerNeedSummaryResponse] = None
    interactions: list[CrmLeadInteractionSummaryResponse] = Field(default_factory=list)
    lead_assignments: list[CrmLeadAssignmentSummaryResponse] = Field(default_factory=list)
    lead_intelligence: Optional[CrmLeadIntelligenceResponse] = None


class CrmLeadDetailEnvelope(BaseModel):
    success: bool = True
    data: CrmLeadFullResponse


class CrmLeadListEnvelope(BaseModel):
    success: bool = True
    data: list[CrmLeadFullResponse]
    items: list[CrmLeadFullResponse]
    pagination: PaginationMeta


# Paginated CRM lists, dashboard, public service detail, and contact inquiries

CanonicalContactInquiryStatus = Literal["NEW", "IN_REVIEW", "RESPONDED", "CLOSED", "SPAM"]


class CrmContactListEnvelope(BaseModel):
    success: bool = True
    data: list[dict]
    items: list[dict]
    pagination: PaginationMeta


class CrmConsultationRequestListEnvelope(BaseModel):
    success: bool = True
    data: list[dict]
    items: list[dict]
    pagination: PaginationMeta


class CrmInteractionListEnvelope(BaseModel):
    success: bool = True
    data: list[dict]
    items: list[dict]
    pagination: PaginationMeta


class CrmStatusHistoryListEnvelope(BaseModel):
    success: bool = True
    data: list[dict]
    items: list[dict]
    pagination: PaginationMeta


class CrmFollowUpListEnvelope(BaseModel):
    success: bool = True
    data: list[dict]
    items: list[dict]
    pagination: PaginationMeta


class CrmAppointmentListEnvelope(BaseModel):
    success: bool = True
    data: list[dict]
    items: list[dict]
    pagination: PaginationMeta


class CrmDashboardPeriod(BaseModel):
    from_date: str = Field(..., alias="from")
    to_date: str = Field(..., alias="to")

    model_config = ConfigDict(populate_by_name=True)


class CrmDashboardAccountsSummary(BaseModel):
    total_accounts: int
    active_accounts: int
    created_in_period: int
    unassigned_accounts: int
    duplicate_warning_accounts: int


class CrmDashboardLeadsSummary(BaseModel):
    total_leads: int
    open_leads: int
    created_in_period: int
    unassigned_leads: int
    won_leads: int
    lost_leads: int
    win_rate_closed: Optional[float] = None
    total_open_pipeline_value: float
    total_won_value: float
    by_stage: dict[str, int]


class CrmDashboardFollowUpsSummary(BaseModel):
    pending_total: int
    due_today: int
    overdue: int
    upcoming: int
    completed_in_period: int


class CrmDashboardAppointmentsSummary(BaseModel):
    upcoming_scheduled: int
    completed_in_period: int
    cancelled_in_period: int


class CrmDashboardContactInquiriesSummary(BaseModel):
    new_unassigned_inquiries: Optional[int] = None


class CrmDashboardSummaryData(BaseModel):
    scope: Literal["GLOBAL", "TEAM", "OWNED"]
    period: CrmDashboardPeriod
    accounts: CrmDashboardAccountsSummary
    leads: CrmDashboardLeadsSummary
    follow_ups: CrmDashboardFollowUpsSummary
    appointments: CrmDashboardAppointmentsSummary
    contact_inquiries: CrmDashboardContactInquiriesSummary
    notes: list[str] = Field(default_factory=list)


class CrmDashboardSummaryEnvelope(BaseModel):
    success: bool = True
    data: CrmDashboardSummaryData


class PublicServiceDetailData(BaseModel):
    """Strictly public service description (zero internal DB IDs or internal config)."""

    code: str
    name: str
    category: str
    description: str
    has_empirical_ml_dataset: bool
    display_order: int


class PublicServiceDetailEnvelope(BaseModel):
    success: bool = True
    data: PublicServiceDetailData


class PublicContactInquiryCreate(BaseModel):
    """Unauthenticated general Contact Us inquiry (does NOT require selecting a service)."""

    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=5, max_length=120)
    phone: Optional[str] = Field(None, max_length=30)
    company_name: Optional[str] = Field(None, max_length=150)
    subject: str = Field(..., min_length=3, max_length=180)
    message: str = Field(..., min_length=5, max_length=2000)
    privacy_consent_accepted: bool = Field(...)
    website_url_honeypot: Optional[str] = Field(None, max_length=255)
    idempotency_key: Optional[str] = Field(None, max_length=64)


class PublicContactInquiryReceiptData(BaseModel):
    """Public confirmation receipt (zero internal DB IDs)."""

    inquiry_code: str
    status: Literal["NEW"] = "NEW"
    source_code: str = "WEBSITE"
    received_at: str
    message: str


class PublicContactInquiryReceiptEnvelope(BaseModel):
    success: bool = True
    data: PublicContactInquiryReceiptData


class ContactInquiryItemResponse(BaseModel):
    id: int
    inquiry_code: str
    full_name: str
    email: str
    phone: Optional[str] = None
    company_name: Optional[str] = None
    subject: str
    message: str
    source_code: str
    status: CanonicalContactInquiryStatus
    internal_notes: Optional[str] = None
    privacy_consent_accepted: bool
    privacy_consent_at: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class ContactInquiryDetailEnvelope(BaseModel):
    success: bool = True
    data: ContactInquiryItemResponse


class ContactInquiryListEnvelope(BaseModel):
    success: bool = True
    data: list[ContactInquiryItemResponse]
    items: list[ContactInquiryItemResponse]
    pagination: PaginationMeta


class ContactInquiryUpdateRequest(AdminOverrideFields):
    model_config = ConfigDict(extra="forbid")

    status: Optional[CanonicalContactInquiryStatus] = None
    internal_notes: Optional[str] = Field(None, max_length=2000)
