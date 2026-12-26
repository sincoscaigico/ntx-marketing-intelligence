/**
 * Verified Read-Only CRM Core Domain Types
 * Grounded verbatim in:
 * - `backend/app/schemas/crm_workflow.py` (L271-465)
 * - `backend/app/services/crm_service.py` (L662-750)
 * - `backend/app/services/crm_workflow_service.py` (L810-822, L1237-1267)
 * - `backend/app/services/crm_query_service.py` (L135-420)
 */

import type { PaginationMeta } from "./dashboard";

export const CANONICAL_ACCOUNT_TYPES = ["BUSINESS", "INDIVIDUAL", "PARTNER"] as const;
export type AccountType = (typeof CANONICAL_ACCOUNT_TYPES)[number];

export const CANONICAL_CREATION_MODES = [
  "PUBLIC_FORM",
  "SALES_MANUAL",
  "SYSTEM_MIGRATION",
] as const;
export type LeadCreationMode = (typeof CANONICAL_CREATION_MODES)[number];

export type SortOrder = "asc" | "desc";

export type AccountSortField =
  | "id"
  | "account_name"
  | "account_code"
  | "created_at"
  | "updated_at";

export type ContactSortField = "id" | "full_name" | "is_primary" | "created_at";

export type LeadSortField =
  | "id"
  | "created_at"
  | "updated_at"
  | "estimated_value"
  | "current_stage_code"
  | "title";

/*
 * Reference Catalogs (`GET /crm/lead-sources`, `/crm/pipeline-stages`, `/crm/employees`)
 */

export interface LeadSourceCatalogItem {
  readonly id: number;
  readonly code: string;
  readonly display_name: string;
  readonly category: string;
  readonly display_order: number;
}

export interface PipelineStageCatalogItem {
  readonly id: number;
  readonly code: string;
  readonly display_name: string;
  readonly stage_order: number;
  readonly is_terminal: boolean;
  readonly win_probability: number;
}

export interface CrmEmployeeOption {
  readonly id: number;
  readonly employee_code: string;
  readonly full_name: string;
  readonly department?: string | null;
  readonly job_title?: string | null;
  readonly is_active?: boolean;
}

/*
 * Account & Contact Entities (Strict 2-Tier Full vs Shared Masked Discriminated Union)
 */

export interface CrmContactRecord {
  readonly id: number;
  readonly account_id?: number;
  readonly full_name: string;
  readonly email: string | null;
  readonly phone: string | null;
  readonly job_title: string | null;
  readonly is_primary: boolean;
  readonly is_anonymized: boolean;
  readonly created_at?: string | null;
}

export interface CrmAccountAssignmentSummary {
  readonly id: number;
  readonly previous_owner_employee_id: number | null;
  readonly new_owner_employee_id: number;
  readonly assigned_by_user_id: number;
  readonly assignment_reason: string;
  readonly is_active: boolean;
  readonly assigned_at: string | null;
}

export interface CrmAccountFull {
  readonly id: number;
  readonly account_code: string;
  readonly account_name: string;
  readonly account_type: string;
  readonly account_owner_employee_id: number | null;
  readonly account_owner_name: string | null;
  readonly industry: string | null;
  readonly website_url: string | null;
  readonly tax_id: string | null;
  readonly tax_id_masked: boolean;
  readonly company_size_hint: string | null;
  readonly monthly_budget_hint: string | null;
  readonly primary_email: string | null;
  readonly primary_phone: string | null;
  readonly has_duplicate_warning: boolean;
  readonly duplicate_warning_notes: string | null;
  readonly is_anonymized: boolean;
  readonly is_archived: boolean;
  readonly archived_at: string | null;
  readonly created_at: string | null;
  readonly updated_at: string | null;
  readonly access_tier: "FULL";
  readonly contacts: readonly CrmContactRecord[];
  readonly account_assignments: readonly CrmAccountAssignmentSummary[];
}

export interface CrmAccountMasked {
  readonly id: number;
  readonly account_code: string;
  readonly account_name: string;
  readonly account_type: string;
  readonly account_owner_employee_id: number | null;
  readonly account_owner_name: string | null;
  readonly industry: string | null;
  readonly masked_email: string | null;
  readonly masked_phone: string | null;
  readonly access_tier: "SHARED_MASKED";
}

export type CrmAccountListItem = CrmAccountFull | CrmAccountMasked;

export function isFullCrmAccount(account: CrmAccountListItem): account is CrmAccountFull {
  return account.access_tier === "FULL";
}

/*
 * Lead Entity & Read-Only Linked History Entities
 */

export interface CrmLeadCustomerNeedSummary {
  readonly id: number;
  readonly version_number: number;
  readonly primary_objective: string;
  readonly pain_points: string | null;
  readonly internal_qualification_notes: string | null;
}

export interface CrmLeadInteractionSummary {
  readonly id: number;
  readonly interaction_channel: string;
  readonly summary: string;
  readonly internal_notes: string | null;
  readonly interacted_at: string | null;
}

export interface CrmLeadAssignmentSummary {
  readonly id: number;
  readonly previous_owner_employee_id: number | null;
  readonly new_owner_employee_id: number;
  readonly assigned_by_user_id: number;
  readonly assignment_reason: string;
  readonly is_active: boolean;
  readonly assigned_at: string | null;
}

export interface CrmLeadIntelligence {
  readonly priority_score: number;
  readonly priority_tier: "HIGH" | "MEDIUM" | "LOW" | "CLOSED";
  readonly priority_label: string;
  readonly priority_reasons: readonly string[];
  readonly sla_overdue: boolean;
  readonly overdue_followup_count: number;
  readonly days_since_update: number;
  readonly sla_alert_message: string | null;
  readonly scoring_basis: string;
}

export interface CrmLeadDetail {
  readonly id: number;
  readonly lead_code: string;
  readonly title: string;
  readonly account_id: number;
  readonly primary_contact_id: number;
  readonly source_id: number;
  readonly source_code: string | null;
  readonly source_detail: string | null;
  readonly creation_mode: string;
  readonly utm_source: string | null;
  readonly utm_medium: string | null;
  readonly utm_campaign: string | null;
  readonly utm_content: string | null;
  readonly utm_term: string | null;
  readonly referrer_url: string | null;
  readonly current_stage_code: string;
  readonly lead_owner_employee_id: number | null;
  readonly lead_owner_name: string | null;
  readonly estimated_value: number | null;
  readonly budget_range_hint: string | null;
  readonly lost_reason: string | null;
  readonly closed_at: string | null;
  readonly reopened_count: number;
  readonly has_duplicate_warning: boolean;
  readonly duplicate_warning_notes: string | null;
  readonly is_archived: boolean;
  readonly archived_at: string | null;
  readonly created_at: string | null;
  readonly updated_at: string | null;
  readonly customer_need: CrmLeadCustomerNeedSummary | null;
  readonly interactions: readonly CrmLeadInteractionSummary[];
  readonly lead_assignments: readonly CrmLeadAssignmentSummary[];
  readonly lead_intelligence?: CrmLeadIntelligence | null;
}

export interface CrmStatusHistoryItem {
  readonly id: number;
  readonly lead_id: number;
  readonly from_stage_code: string | null;
  readonly to_stage_code: string;
  readonly changed_by_user_id: number | null;
  readonly change_note: string | null;
  readonly is_reopen: boolean;
  readonly changed_at: string | null;
}

export interface CrmConsultationRequestSummary {
  readonly id: number;
  readonly request_code: string;
  readonly account_id: number;
  readonly lead_id: number | null;
  readonly source_code: string | null;
  readonly submitted_name: string | null;
  readonly company_name: string | null;
  readonly budget_range: string | null;
  readonly requested_service_codes?: readonly string[];
  readonly services?: readonly { readonly service_code: string; readonly service_name?: string }[];
  readonly created_at: string | null;
}

/*
 * Paginated List Query & Envelope Contracts (Verified FastAPI Scalar Params)
 */

export interface CrmPaginatedEnvelope<T> {
  readonly success: boolean;
  readonly data: readonly T[];
  readonly items?: readonly T[];
  readonly pagination: PaginationMeta;
}

export interface AccountListQuery {
  readonly search?: string;
  readonly account_type?: AccountType | "";
  readonly owner_employee_id?: number;
  readonly has_duplicate_warning?: boolean;
  readonly unassigned_only?: boolean;
  readonly page?: number;
  readonly page_size?: number;
  readonly sort_by?: AccountSortField;
  readonly sort_order?: SortOrder;
}

export interface AccountContactListQuery {
  readonly search?: string;
  readonly is_primary?: boolean;
  readonly page?: number;
  readonly page_size?: number;
  readonly sort_by?: ContactSortField;
  readonly sort_order?: SortOrder;
}

export interface LeadListQuery {
  readonly search?: string;
  readonly stage_code?: string;
  readonly source_code?: string;
  readonly creation_mode?: LeadCreationMode | "";
  readonly owner_employee_id?: number;
  readonly account_id?: number;
  readonly has_duplicate_warning?: boolean;
  readonly unassigned_only?: boolean;
  readonly page?: number;
  readonly page_size?: number;
  readonly sort_by?: LeadSortField;
  readonly sort_order?: SortOrder;
}

/*
 * CRM Workflow Enums, Request Payloads & Extended Response Contracts
 * Strictly verified against `backend/app/schemas/crm_workflow.py` & `schemas/iam.py`
 * (`extra="forbid"` on all request schemas — zero unverified fields).
 */

export const CANONICAL_INTERACTION_CHANNELS = [
  "CALL",
  "EMAIL",
  "MEETING",
  "ZALO",
  "WHATSAPP",
  "INTERNAL_NOTE",
  "OTHER",
] as const;
export type InteractionChannel = (typeof CANONICAL_INTERACTION_CHANNELS)[number];

export const CANONICAL_FOLLOW_UP_PRIORITIES = ["LOW", "MEDIUM", "HIGH", "URGENT"] as const;
export type FollowUpPriority = (typeof CANONICAL_FOLLOW_UP_PRIORITIES)[number];

export const CANONICAL_FOLLOW_UP_STATUSES = ["PENDING", "COMPLETED", "CANCELLED"] as const;
export type FollowUpStatus = (typeof CANONICAL_FOLLOW_UP_STATUSES)[number];

export const CANONICAL_MEETING_FORMATS = ["ONLINE_MEETING", "IN_PERSON", "PHONE_CALL"] as const;
export type MeetingFormat = (typeof CANONICAL_MEETING_FORMATS)[number];

export const CANONICAL_APPOINTMENT_STATUSES = [
  "SCHEDULED",
  "COMPLETED",
  "CANCELLED",
  "RESCHEDULED",
  "NO_SHOW",
] as const;
export type AppointmentStatus = (typeof CANONICAL_APPOINTMENT_STATUSES)[number];

export const CANONICAL_CONTACT_INQUIRY_STATUSES = [
  "NEW",
  "IN_REVIEW",
  "RESPONDED",
  "CLOSED",
  "SPAM",
] as const;
export type ContactInquiryStatus = (typeof CANONICAL_CONTACT_INQUIRY_STATUSES)[number];

export type FollowUpSortField = "id" | "due_at" | "priority" | "status" | "created_at";
export type AppointmentSortField = "id" | "scheduled_start_at" | "status" | "created_at";
export type InteractionSortField = "id" | "interacted_at" | "created_at";
export type ConsultationSortField = "id" | "created_at" | "request_code";
export type ContactInquirySortField = "id" | "created_at" | "status" | "inquiry_code";

export interface LeadAssignRequest {
  readonly employee_id: number;
  readonly assignment_reason: string;
}

export interface LeadStageTransitionRequest {
  readonly to_stage_code: string;
  readonly change_note?: string;
  readonly lost_reason?: string;
  readonly reopen_reason?: string;
  readonly estimated_value?: number;
}

export interface CustomerNeedDetail {
  readonly id: number;
  readonly lead_id: number;
  readonly version_number: number;
  readonly primary_objective: string;
  readonly interested_service_codes: readonly string[];
  readonly target_channels: readonly string[];
  readonly estimated_weekly_budget_min: number | null;
  readonly estimated_weekly_budget_max: number | null;
  readonly timeline_expectation: string | null;
  readonly pain_points: string | null;
  readonly internal_qualification_notes: string | null;
  readonly updated_at?: string | null;
}

export interface CustomerNeedHistoryItem {
  readonly id: number;
  readonly lead_id: number;
  readonly version_number: number;
  readonly change_summary: string | null;
  readonly snapshot_payload?: Readonly<Record<string, unknown>> | null;
  readonly created_at: string | null;
}

export interface CustomerNeedUpsertRequest {
  readonly primary_objective: string;
  readonly interested_service_codes?: readonly string[];
  readonly target_channels?: readonly string[];
  readonly estimated_weekly_budget_min?: number | null;
  readonly estimated_weekly_budget_max?: number | null;
  readonly timeline_expectation?: string | null;
  readonly pain_points?: string | null;
  readonly internal_qualification_notes?: string | null;
  readonly change_summary?: string | null;
}

export interface CrmInteractionRecord {
  readonly id: number;
  readonly lead_id: number;
  readonly contact_id: number | null;
  readonly employee_id?: number | null;
  readonly interaction_channel: InteractionChannel;
  readonly summary: string;
  readonly internal_notes: string | null;
  readonly interacted_at: string | null;
  readonly created_at: string | null;
}

export interface InteractionCreateRequest {
  readonly interaction_channel: InteractionChannel;
  readonly summary: string;
  readonly internal_notes?: string;
  readonly contact_id?: number;
  readonly interacted_at?: string;
}

export interface InteractionUpdateRequest {
  readonly interaction_channel?: InteractionChannel;
  readonly summary?: string;
  readonly internal_notes?: string;
}

export interface CrmFollowUpRecord {
  readonly id: number;
  readonly lead_id: number;
  readonly assigned_employee_id: number | null;
  readonly created_by_user_id: number | null;
  readonly task_title: string;
  readonly task_notes: string | null;
  readonly priority: FollowUpPriority;
  readonly status: FollowUpStatus;
  readonly due_at: string | null;
  readonly completed_at: string | null;
  readonly is_overdue: boolean;
  readonly created_at: string | null;
}

export interface FollowUpListQuery {
  readonly lead_id?: number;
  readonly status?: FollowUpStatus | "";
  readonly priority?: FollowUpPriority | "";
  readonly overdue_only?: boolean;
  readonly page?: number;
  readonly page_size?: number;
  readonly sort_by?: FollowUpSortField;
  readonly sort_order?: SortOrder;
}

export interface FollowUpCreateRequest {
  readonly lead_id: number;
  readonly assigned_employee_id?: number;
  readonly task_title: string;
  readonly task_notes?: string;
  readonly priority: FollowUpPriority;
  readonly due_at: string;
}

export interface FollowUpUpdateRequest {
  readonly task_title?: string;
  readonly task_notes?: string;
  readonly priority?: FollowUpPriority;
  readonly due_at?: string;
}

export interface CrmAppointmentRecord {
  readonly id: number;
  readonly lead_id: number;
  readonly account_id: number | null;
  readonly contact_id: number | null;
  readonly host_employee_id: number | null;
  readonly scheduled_start_at: string | null;
  readonly scheduled_end_at: string | null;
  readonly meeting_format: MeetingFormat;
  readonly meeting_link_or_location: string | null;
  readonly status: AppointmentStatus;
  readonly agenda_notes: string | null;
  readonly internal_notes: string | null;
  readonly created_at: string | null;
}

export interface AppointmentListQuery {
  readonly lead_id?: number;
  readonly status?: AppointmentStatus | "";
  readonly meeting_format?: MeetingFormat | "";
  readonly page?: number;
  readonly page_size?: number;
  readonly sort_by?: AppointmentSortField;
  readonly sort_order?: SortOrder;
}

export interface AppointmentCreateRequest {
  readonly lead_id: number;
  readonly contact_id?: number;
  readonly host_employee_id?: number;
  readonly scheduled_start_at: string;
  readonly scheduled_end_at: string;
  readonly meeting_format: MeetingFormat;
  readonly meeting_link_or_location?: string;
  readonly agenda_notes?: string;
  readonly internal_notes?: string;
}

export interface AppointmentUpdateRequest {
  readonly scheduled_start_at?: string;
  readonly scheduled_end_at?: string;
  readonly meeting_format?: MeetingFormat;
  readonly meeting_link_or_location?: string;
  readonly status?: AppointmentStatus;
  readonly agenda_notes?: string;
  readonly internal_notes?: string;
}

export interface ConsultationRequestListQuery {
  readonly account_id?: number;
  readonly lead_id?: number;
  readonly source_code?: string;
  readonly service_code?: string;
  readonly search?: string;
  readonly page?: number;
  readonly page_size?: number;
  readonly sort_by?: ConsultationSortField;
  readonly sort_order?: SortOrder;
}

export interface CrmContactInquiryRecord {
  readonly id: number;
  readonly inquiry_code: string;
  readonly full_name: string;
  readonly email: string;
  readonly phone: string | null;
  readonly company_name: string | null;
  readonly subject: string;
  readonly message: string;
  readonly source_code: string;
  readonly status: ContactInquiryStatus;
  readonly internal_notes: string | null;
  readonly privacy_consent_accepted: boolean;
  readonly privacy_consent_at: string | null;
  readonly created_at: string | null;
  readonly updated_at: string | null;
}

export interface ContactInquiryListQuery {
  readonly status?: ContactInquiryStatus | "";
  readonly search?: string;
  readonly page?: number;
  readonly page_size?: number;
  readonly sort_by?: ContactInquirySortField;
  readonly sort_order?: SortOrder;
}

export interface ContactInquiryUpdateRequest {
  readonly status?: ContactInquiryStatus;
  readonly internal_notes?: string;
}

export const CANONICAL_LEAD_SOURCE_CODES = [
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
] as const;
export type LeadSourceCode = (typeof CANONICAL_LEAD_SOURCE_CODES)[number];

export interface CrmAccountCreateRequest {
  readonly account_name: string;
  readonly account_type: AccountType;
  readonly industry?: string;
  readonly website_url?: string;
  readonly tax_id?: string;
  readonly company_size_hint?: string;
  readonly monthly_budget_hint?: string;
  readonly account_owner_employee_id?: number;
  readonly primary_contact_name: string;
  readonly primary_contact_email?: string;
  readonly primary_contact_phone?: string;
  readonly primary_contact_job_title?: string;
}

export interface CrmAccountUpdateRequest {
  readonly account_name?: string;
  readonly industry?: string;
  readonly company_size_hint?: string;
  readonly monthly_budget_hint?: string;
}

export interface CrmAccountAssignRequest {
  readonly employee_id: number;
  readonly assignment_reason: string;
}

export interface CrmContactCreateRequest {
  readonly full_name: string;
  readonly email?: string;
  readonly phone?: string;
  readonly job_title?: string;
  readonly is_primary?: boolean;
}

export interface CrmContactUpdateRequest {
  readonly full_name?: string;
  readonly email?: string;
  readonly phone?: string;
  readonly job_title?: string;
  readonly is_primary?: boolean;
}

export interface CrmLeadCreateRequest {
  readonly title: string;
  readonly account_id: number;
  readonly primary_contact_id?: number;
  readonly source_code: LeadSourceCode;
  readonly source_detail?: string;
  readonly lead_owner_employee_id?: number;
  readonly estimated_value?: number;
  readonly budget_range_hint?: string;
}

export interface CrmLeadUpdateRequest {
  readonly title?: string;
  readonly estimated_value?: number;
  readonly budget_range_hint?: string;
}
