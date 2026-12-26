/**
 * Verified Read-Only Dashboard Contract Types
 * Strictly aligned with actual FastAPI schemas and service serializers:
 * - `backend/app/schemas/crm_workflow.py`
 * - `backend/app/schemas/analytics.py`
 * - `backend/app/schemas/dataset.py`
 * - `backend/app/services/analytics_service.py`
 * - `backend/app/services/ml_service.py`
 * - `backend/app/services/admin_service.py`
 * - `backend/app/services/audit_service.py`
 */

import type { UserRole } from "./auth";

/** Exact 8 canonical CRM pipeline stages from `seed_canonical_catalogs.py:259-316`. */
export const CANONICAL_PIPELINE_STAGES = [
  { code: "NEW_LEAD", label: "New Lead (Mới tiếp nhận)", isTerminal: false },
  { code: "CONTACTED", label: "Contacted (Đã liên hệ)", isTerminal: false },
  { code: "QUALIFIED", label: "Qualified (Đủ điều kiện)", isTerminal: false },
  { code: "CONSULTATION", label: "Consultation (Đang tư vấn)", isTerminal: false },
  { code: "PROPOSAL", label: "Proposal (Đã gửi đề xuất)", isTerminal: false },
  { code: "NEGOTIATION", label: "Negotiation (Đang đàm phán)", isTerminal: false },
  { code: "WON", label: "Won (Chốt thành công)", isTerminal: true },
  { code: "LOST", label: "Lost (Thất bại)", isTerminal: true },
] as const;

export type CanonicalPipelineStageCode = (typeof CANONICAL_PIPELINE_STAGES)[number]["code"];

export type CrmTimeWindowKey = "default_30d" | "7d" | "90d";

export interface PaginationMeta {
  readonly page: number;
  readonly page_size: number;
  readonly total: number;
  readonly total_pages: number;
}

/*
 * 1. CRM Dashboard Summary (`GET /api/v1/crm/dashboard/summary`)
 */

export interface CrmDashboardSummaryData {
  readonly scope: "GLOBAL" | "TEAM" | "OWNED";
  readonly period: {
    readonly from: string;
    readonly to: string;
  };
  readonly accounts: {
    readonly total_accounts: number;
    readonly active_accounts: number;
    readonly created_in_period: number;
    readonly unassigned_accounts: number;
    readonly duplicate_warning_accounts: number;
  };
  readonly leads: {
    readonly total_leads: number;
    readonly open_leads: number;
    readonly created_in_period: number;
    readonly unassigned_leads: number;
    readonly won_leads: number;
    readonly lost_leads: number;
    readonly win_rate_closed: number | null;
    readonly total_open_pipeline_value: number;
    readonly total_won_value: number;
    readonly by_stage: Readonly<Record<string, number>>;
  };
  readonly follow_ups: {
    readonly pending_total: number;
    readonly due_today: number;
    readonly overdue: number;
    readonly upcoming: number;
    readonly completed_in_period: number;
  };
  readonly appointments: {
    readonly upcoming_scheduled: number;
    readonly completed_in_period: number;
    readonly cancelled_in_period: number;
  };
  readonly contact_inquiries: {
    readonly new_unassigned_inquiries: number | null;
  };
  readonly notes: readonly string[];
}

export interface CrmDashboardSummaryEnvelope {
  readonly success: boolean;
  readonly data: CrmDashboardSummaryData;
}

/*
 * 2. CRM Scoped Preview Lists (`GET /api/v1/crm/leads`, `/follow-ups`, `/appointments`)
 */

export interface CrmLeadListItem {
  readonly id: number;
  readonly lead_code: string;
  readonly title: string;
  readonly account_id: number;
  readonly source_code: string | null;
  readonly creation_mode: string;
  readonly current_stage_code: string;
  readonly lead_owner_employee_id: number | null;
  readonly lead_owner_name: string | null;
  readonly estimated_value: number | null;
  readonly has_duplicate_warning: boolean;
  readonly created_at: string | null;
  readonly updated_at: string | null;
}

export interface CrmFollowUpListItem {
  readonly id: number;
  readonly lead_id: number;
  readonly assigned_employee_id: number | null;
  readonly task_title: string;
  readonly priority: string;
  readonly status: string;
  readonly due_at: string | null;
  readonly is_overdue: boolean;
}

export interface CrmAppointmentListItem {
  readonly id: number;
  readonly lead_id: number;
  readonly host_employee_id: number | null;
  readonly scheduled_start_at: string | null;
  readonly scheduled_end_at: string | null;
  readonly meeting_format: string;
  readonly status: string;
}

export interface PaginatedListEnvelope<T> {
  readonly success: boolean;
  readonly data: readonly T[];
  readonly items?: readonly T[];
  readonly pagination: PaginationMeta;
}

/*
 * 3. Analytics Summary, Funnel & Anonymous Lead Funnel
 */

export interface DatasetLineageSummary {
  readonly id?: number;
  readonly dataset_version?: string;
  readonly dataset_name?: string;
  readonly source_filename?: string;
  readonly period_start?: string;
  readonly period_end?: string;
  readonly weekly_row_count?: number;
  readonly campaign_count?: number;
}

export interface AnalyticsSummaryData {
  readonly total_campaigns: number;
  readonly total_records: number;
  readonly total_spend: number;
  readonly total_conversions: number;
  readonly total_revenue: number;
  readonly average_ctr: number;
  readonly overall_roas: number | null;
  readonly overall_cpa: number | null;
}

export interface AnalyticsSummaryMetadata {
  readonly source: string;
  readonly period_start: string | null;
  readonly period_end: string | null;
  readonly ctr_calculation_method: string;
  readonly revenue_calculation_method: string;
  readonly audience_weighted_weekly_ctr: number | null;
  readonly dataset_lineage: DatasetLineageSummary | null;
  readonly notes: string | null;
}

export interface AnalyticsSummaryResponse {
  readonly success: boolean;
  readonly data: AnalyticsSummaryData;
  readonly metadata: AnalyticsSummaryMetadata;
}

export interface FunnelAnalyticsItem {
  readonly funnel: string;
  readonly record_count: number;
  readonly campaign_count: number;
  readonly spend: number;
  readonly conversions: number;
  readonly derived_revenue: number;
  readonly blended_roas: number | null;
  readonly blended_cpa: number | null;
  readonly arithmetic_mean_weekly_ctr: number | null;
  readonly mean_weekly_audience_size: number | null;
}

export interface FunnelAnalyticsResponse {
  readonly success: boolean;
  readonly data: readonly FunnelAnalyticsItem[];
  readonly metadata: {
    readonly source: string;
    readonly start_date: string | null;
    readonly end_date: string | null;
    readonly kpi_governance_version: string;
    readonly notes: readonly string[];
  };
}

export interface AnonymousLeadFunnelStageItem {
  readonly stage_code: string;
  readonly display_name: string;
  readonly stage_order: number;
  readonly is_terminal: boolean;
  readonly lead_count: number;
}

export interface AnonymousLeadFunnelSourceItem {
  readonly source_code: string;
  readonly display_name: string;
  readonly category: string;
  readonly lead_count: number;
}

export interface AnonymousLeadFunnelServiceItem {
  readonly service_code: string;
  readonly service_name: string;
  readonly category: string;
  readonly has_empirical_ml_dataset: boolean;
  readonly request_count: number;
}

export interface AnonymousLeadFunnelResponse {
  readonly success: boolean;
  readonly privacy_guarantee: string;
  readonly generated_at: string;
  readonly totals: {
    readonly total_leads: number;
    readonly active_leads: number;
    readonly won_leads: number;
    readonly lost_leads: number;
    readonly total_consultation_requests: number;
  };
  readonly by_pipeline_stage: readonly AnonymousLeadFunnelStageItem[];
  readonly by_lead_source: readonly AnonymousLeadFunnelSourceItem[];
  readonly by_service: readonly AnonymousLeadFunnelServiceItem[];
}

/*
 * 4. Datasets & ML Model Registry (Read-Only Passive Status)
 */

export interface DatasetImportItem {
  readonly id: number;
  readonly dataset_version: string;
  readonly dataset_name: string;
  readonly source_filename: string;
  readonly status: string;
  readonly campaign_count: number;
  readonly weekly_row_count: number;
  readonly period_start: string;
  readonly period_end: string;
  readonly is_active: boolean;
  readonly imported_at: string | null;
}

export interface MlWinnerEvaluation {
  readonly task_key: string;
  readonly algorithm_name: string;
  readonly evaluation_split: string;
  readonly mae: number | null;
  readonly rmse: number | null;
  readonly r2: number | null;
  readonly wape_pct: number | null;
  readonly beats_baseline: boolean | null;
}

export interface MlModelRunSummary {
  readonly model_run_id: number;
  readonly model_version: string;
  readonly status: string;
  readonly is_active_runtime: boolean;
  readonly live_inference_allowed: boolean;
  readonly dataset_version: string | null;
  readonly trained_at: string | null;
  readonly evaluation_count: number;
  readonly selected_winner_evaluations: readonly MlWinnerEvaluation[];
  readonly limitations: readonly string[];
}

export interface MlRegistryOverviewData {
  readonly total_model_runs: number;
  readonly total_evaluations: number;
  readonly active_model_run: MlModelRunSummary | null;
  readonly inactive_model_runs: readonly MlModelRunSummary[];
  readonly runtime_verification: {
    readonly status: string;
    readonly active_model_version?: string;
    readonly error_code?: string;
    readonly detail?: string;
  };
}

export interface MlRegistryOverviewEnvelope {
  readonly success: boolean;
  readonly data: MlRegistryOverviewData;
}

/*
 * 5. Admin Oversight (`GET /api/v1/admin/users` & `GET /api/v1/admin/audit-logs`)
 */

export interface AdminUserOversightItem {
  readonly id: number;
  readonly email: string;
  readonly full_name: string;
  readonly role_code: UserRole;
  readonly role_name: string;
  readonly is_active: boolean;
  readonly is_locked: boolean;
  readonly employee_code: string | null;
  readonly last_login_at: string | null;
}

export interface AdminUserListEnvelope {
  readonly success: boolean;
  readonly data: readonly AdminUserOversightItem[];
}

export interface AuditLogItem {
  readonly id: number;
  readonly actor_user_id: number | null;
  readonly actor_role: string;
  readonly action: string;
  readonly entity_type: string;
  readonly entity_id: string | null;
  readonly is_admin_override: boolean;
  readonly created_at: string | null;
}

export interface AuditLogListEnvelope {
  readonly success: boolean;
  readonly scope: "ALL" | "CRM_ONLY";
  readonly data: readonly AuditLogItem[];
}

