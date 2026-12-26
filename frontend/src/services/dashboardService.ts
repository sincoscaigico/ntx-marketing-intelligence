import { apiRequest } from "./apiClient";
import { ApiClientError } from "../types/api";
import type {
  AdminUserListEnvelope,
  AdminUserOversightItem,
  AnalyticsSummaryResponse,
  AnonymousLeadFunnelResponse,
  AuditLogListEnvelope,
  CrmAppointmentListItem,
  CrmDashboardSummaryData,
  CrmDashboardSummaryEnvelope,
  CrmFollowUpListItem,
  CrmLeadListItem,
  CrmTimeWindowKey,
  DatasetImportItem,
  FunnelAnalyticsResponse,
  MlRegistryOverviewData,
  MlRegistryOverviewEnvelope,
  PaginatedListEnvelope,
} from "../types/dashboard";

function invalidContractError(endpoint: string, detail: string): ApiClientError {
  return new ApiClientError({
    message: `Phản hồi từ ${endpoint} không hợp lệ (${detail}).`,
    status: 502,
    code: "INVALID_RESPONSE",
    isTransient: false,
  });
}

function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isFiniteNum(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function isNullableFiniteNum(value: unknown): value is number | null {
  return value === null || isFiniteNum(value);
}

function isNonNegInt(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 0;
}

function isPosInt(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 1;
}

function isNullableString(value: unknown): value is string | null {
  return value === null || typeof value === "string";
}

function assertSuccessEnvelope(raw: unknown, endpoint: string): Record<string, unknown> {
  if (!isPlainRecord(raw)) {
    throw invalidContractError(endpoint, "thiếu nội dung JSON hoặc sai kiểu đối tượng");
  }
  if (raw.success !== true) {
    throw invalidContractError(endpoint, "cờ success không hợp lệ");
  }
  return raw;
}

function assertPaginatedEnvelope<T>(
  raw: unknown,
  endpoint: string,
  validateRow: (row: unknown) => boolean
): PaginatedListEnvelope<T> {
  const env = assertSuccessEnvelope(raw, endpoint);
  if (!Array.isArray(env.data)) {
    throw invalidContractError(endpoint, "trường data phải là mảng");
  }
  for (let i = 0; i < env.data.length; i += 1) {
    if (!validateRow(env.data[i])) {
      throw invalidContractError(endpoint, `bản ghi data[${i}] không hợp lệ`);
    }
  }
  if ("items" in env && env.items !== undefined) {
    if (!Array.isArray(env.items)) {
      throw invalidContractError(endpoint, "trường items phải là mảng");
    }
    for (let i = 0; i < env.items.length; i += 1) {
      if (!validateRow(env.items[i])) {
        throw invalidContractError(endpoint, `bản ghi items[${i}] không hợp lệ`);
      }
    }
  }
  if (!isPlainRecord(env.pagination)) {
    throw invalidContractError(endpoint, "thiếu đối tượng pagination");
  }
  const p = env.pagination;
  if (!isPosInt(p.page) || !isPosInt(p.page_size) || !isNonNegInt(p.total) || !isNonNegInt(p.total_pages)) {
    throw invalidContractError(endpoint, "thông số pagination không hợp lệ");
  }
  return env as unknown as PaginatedListEnvelope<T>;
}

function isCrmLeadPreviewRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  return (
    isPosInt(row.id) &&
    typeof row.lead_code === "string" &&
    typeof row.title === "string" &&
    isPosInt(row.account_id) &&
    typeof row.current_stage_code === "string" &&
    isNullableFiniteNum(row.estimated_value) &&
    typeof row.has_duplicate_warning === "boolean" &&
    isNullableString(row.source_code) &&
    isNullableString(row.lead_owner_name)
  );
}

function isCrmFollowUpPreviewRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  return (
    isPosInt(row.id) &&
    isPosInt(row.lead_id) &&
    typeof row.task_title === "string" &&
    typeof row.priority === "string" &&
    typeof row.status === "string" &&
    isNullableString(row.due_at) &&
    typeof row.is_overdue === "boolean"
  );
}

function isCrmAppointmentPreviewRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  return (
    isPosInt(row.id) &&
    isPosInt(row.lead_id) &&
    typeof row.meeting_format === "string" &&
    typeof row.status === "string" &&
    isNullableString(row.scheduled_start_at) &&
    isNullableString(row.scheduled_end_at)
  );
}

function isDatasetImportRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  return (
    isPosInt(row.id) &&
    typeof row.dataset_version === "string" &&
    typeof row.dataset_name === "string" &&
    typeof row.source_filename === "string" &&
    typeof row.status === "string" &&
    isNonNegInt(row.campaign_count) &&
    isNonNegInt(row.weekly_row_count) &&
    typeof row.is_active === "boolean" &&
    isNullableString(row.imported_at)
  );
}

function isMlWinnerEvaluationRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  return (
    typeof row.task_key === "string" &&
    typeof row.algorithm_name === "string" &&
    typeof row.evaluation_split === "string" &&
    isNullableFiniteNum(row.mae) &&
    isNullableFiniteNum(row.rmse) &&
    isNullableFiniteNum(row.r2) &&
    isNullableFiniteNum(row.wape_pct) &&
    (row.beats_baseline === null || typeof row.beats_baseline === "boolean")
  );
}

function isMlModelRunSummaryRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  if (
    !isPosInt(row.model_run_id) ||
    typeof row.model_version !== "string" ||
    typeof row.status !== "string" ||
    typeof row.is_active_runtime !== "boolean" ||
    typeof row.live_inference_allowed !== "boolean" ||
    !isNullableString(row.dataset_version) ||
    !isNullableString(row.trained_at) ||
    !isNonNegInt(row.evaluation_count) ||
    !Array.isArray(row.selected_winner_evaluations) ||
    !Array.isArray(row.limitations)
  ) {
    return false;
  }
  return (
    row.selected_winner_evaluations.every(isMlWinnerEvaluationRow) &&
    row.limitations.every((item) => typeof item === "string")
  );
}

function isAdminUserOversightRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  return (
    isPosInt(row.id) &&
    typeof row.email === "string" &&
    typeof row.full_name === "string" &&
    typeof row.role_code === "string" &&
    typeof row.role_name === "string" &&
    typeof row.is_active === "boolean" &&
    typeof row.is_locked === "boolean" &&
    isNullableString(row.employee_code) &&
    isNullableString(row.last_login_at)
  );
}

function isAuditLogRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  return (
    isPosInt(row.id) &&
    (row.actor_user_id === null || isPosInt(row.actor_user_id)) &&
    typeof row.actor_role === "string" &&
    typeof row.action === "string" &&
    typeof row.entity_type === "string" &&
    isNullableString(row.entity_id) &&
    typeof row.is_admin_override === "boolean" &&
    isNullableString(row.created_at)
  );
}

function assertCrmDashboardSummary(raw: unknown): CrmDashboardSummaryData {
  const endpoint = "/crm/dashboard/summary";
  const env = assertSuccessEnvelope(raw, endpoint);
  if (!isPlainRecord(env.data)) {
    throw invalidContractError(endpoint, "thiếu đối tượng data");
  }
  const d = env.data;
  if (d.scope !== "GLOBAL" && d.scope !== "TEAM" && d.scope !== "OWNED") {
    throw invalidContractError(endpoint, "scope không hợp lệ");
  }
  if (!isPlainRecord(d.period) || typeof d.period.from !== "string" || typeof d.period.to !== "string") {
    throw invalidContractError(endpoint, "thiếu period.from/to");
  }
  if (
    !isPlainRecord(d.accounts) ||
    !isFiniteNum(d.accounts.total_accounts) ||
    !isFiniteNum(d.accounts.active_accounts) ||
    !isFiniteNum(d.accounts.created_in_period) ||
    !isFiniteNum(d.accounts.unassigned_accounts) ||
    !isFiniteNum(d.accounts.duplicate_warning_accounts)
  ) {
    throw invalidContractError(endpoint, "thiếu trường bắt buộc trong accounts");
  }
  if (
    !isPlainRecord(d.leads) ||
    !isFiniteNum(d.leads.total_leads) ||
    !isFiniteNum(d.leads.open_leads) ||
    !isFiniteNum(d.leads.created_in_period) ||
    !isFiniteNum(d.leads.unassigned_leads) ||
    !isFiniteNum(d.leads.won_leads) ||
    !isFiniteNum(d.leads.lost_leads) ||
    !isNullableFiniteNum(d.leads.win_rate_closed) ||
    !isFiniteNum(d.leads.total_open_pipeline_value) ||
    !isFiniteNum(d.leads.total_won_value) ||
    !isPlainRecord(d.leads.by_stage)
  ) {
    throw invalidContractError(endpoint, "thiếu trường bắt buộc trong leads");
  }
  if (
    !isPlainRecord(d.follow_ups) ||
    !isFiniteNum(d.follow_ups.pending_total) ||
    !isFiniteNum(d.follow_ups.due_today) ||
    !isFiniteNum(d.follow_ups.overdue) ||
    !isFiniteNum(d.follow_ups.upcoming) ||
    !isFiniteNum(d.follow_ups.completed_in_period)
  ) {
    throw invalidContractError(endpoint, "thiếu trường bắt buộc trong follow_ups");
  }
  if (
    !isPlainRecord(d.appointments) ||
    !isFiniteNum(d.appointments.upcoming_scheduled) ||
    !isFiniteNum(d.appointments.completed_in_period) ||
    !isFiniteNum(d.appointments.cancelled_in_period)
  ) {
    throw invalidContractError(endpoint, "thiếu trường bắt buộc trong appointments");
  }
  if (!isPlainRecord(d.contact_inquiries) || !isNullableFiniteNum(d.contact_inquiries.new_unassigned_inquiries)) {
    throw invalidContractError(endpoint, "trường contact_inquiries.new_unassigned_inquiries không hợp lệ");
  }
  if (!Array.isArray(d.notes) || !d.notes.every((item) => typeof item === "string")) {
    throw invalidContractError(endpoint, "trường notes phải là mảng chuỗi");
  }
  for (const val of Object.values(d.leads.by_stage)) {
    if (!isFiniteNum(val) || val < 0) {
      throw invalidContractError(endpoint, "giá trị leads.by_stage phải là số không âm");
    }
  }
  return d as unknown as CrmDashboardSummaryData;
}

function assertAnalyticsSummary(raw: unknown): AnalyticsSummaryResponse {
  const endpoint = "/analytics/summary";
  const env = assertSuccessEnvelope(raw, endpoint);
  if (!isPlainRecord(env.data) || !isPlainRecord(env.metadata)) {
    throw invalidContractError(endpoint, "thiếu data hoặc metadata");
  }
  const d = env.data;
  const m = env.metadata;
  if (
    !isFiniteNum(d.total_campaigns) ||
    !isFiniteNum(d.total_records) ||
    !isFiniteNum(d.total_spend) ||
    !isFiniteNum(d.total_conversions) ||
    !isFiniteNum(d.total_revenue) ||
    !isFiniteNum(d.average_ctr) ||
    !isNullableFiniteNum(d.overall_roas) ||
    !isNullableFiniteNum(d.overall_cpa)
  ) {
    throw invalidContractError(endpoint, "thiếu chỉ số KPI bắt buộc trong data");
  }
  if (
    typeof m.source !== "string" ||
    !isNullableString(m.period_start) ||
    !isNullableString(m.period_end) ||
    (m.dataset_lineage !== null && !isPlainRecord(m.dataset_lineage))
  ) {
    throw invalidContractError(endpoint, "trường metadata không hợp lệ");
  }
  return env as unknown as AnalyticsSummaryResponse;
}

function assertFunnelAnalytics(raw: unknown): FunnelAnalyticsResponse {
  const endpoint = "/analytics/funnel";
  const env = assertSuccessEnvelope(raw, endpoint);
  if (!Array.isArray(env.data) || !isPlainRecord(env.metadata)) {
    throw invalidContractError(endpoint, "thiếu mảng data hoặc đối tượng metadata");
  }
  for (const row of env.data) {
    if (
      !isPlainRecord(row) ||
      typeof row.funnel !== "string" ||
      !isFiniteNum(row.record_count) ||
      !isFiniteNum(row.campaign_count) ||
      !isFiniteNum(row.spend) ||
      !isFiniteNum(row.conversions) ||
      !isFiniteNum(row.derived_revenue) ||
      !isNullableFiniteNum(row.blended_roas) ||
      !isNullableFiniteNum(row.blended_cpa) ||
      !isNullableFiniteNum(row.arithmetic_mean_weekly_ctr) ||
      !isNullableFiniteNum(row.mean_weekly_audience_size)
    ) {
      throw invalidContractError(endpoint, "bản ghi funnel breakdown không hợp lệ");
    }
  }
  return env as unknown as FunnelAnalyticsResponse;
}

function assertAnonymousLeadFunnel(raw: unknown): AnonymousLeadFunnelResponse {
  const endpoint = "/analytics/lead-funnel-summary";
  const env = assertSuccessEnvelope(raw, endpoint);
  if (
    typeof env.privacy_guarantee !== "string" ||
    typeof env.generated_at !== "string" ||
    !isPlainRecord(env.totals) ||
    !isFiniteNum(env.totals.total_leads) ||
    !isFiniteNum(env.totals.active_leads) ||
    !isFiniteNum(env.totals.won_leads) ||
    !isFiniteNum(env.totals.lost_leads) ||
    !isFiniteNum(env.totals.total_consultation_requests) ||
    !Array.isArray(env.by_pipeline_stage) ||
    !Array.isArray(env.by_lead_source) ||
    !Array.isArray(env.by_service)
  ) {
    throw invalidContractError(endpoint, "thiếu totals hoặc danh sách phễu ẩn danh");
  }
  for (const row of env.by_pipeline_stage) {
    if (
      !isPlainRecord(row) ||
      typeof row.stage_code !== "string" ||
      typeof row.display_name !== "string" ||
      !isFiniteNum(row.stage_order) ||
      typeof row.is_terminal !== "boolean" ||
      !isNonNegInt(row.lead_count)
    ) {
      throw invalidContractError(endpoint, "bản ghi by_pipeline_stage không hợp lệ");
    }
  }
  for (const row of env.by_lead_source) {
    if (
      !isPlainRecord(row) ||
      typeof row.source_code !== "string" ||
      typeof row.display_name !== "string" ||
      typeof row.category !== "string" ||
      !isNonNegInt(row.lead_count)
    ) {
      throw invalidContractError(endpoint, "bản ghi by_lead_source không hợp lệ");
    }
  }
  for (const row of env.by_service) {
    if (
      !isPlainRecord(row) ||
      typeof row.service_code !== "string" ||
      typeof row.service_name !== "string" ||
      typeof row.category !== "string" ||
      typeof row.has_empirical_ml_dataset !== "boolean" ||
      !isNonNegInt(row.request_count)
    ) {
      throw invalidContractError(endpoint, "bản ghi by_service không hợp lệ");
    }
  }
  return env as unknown as AnonymousLeadFunnelResponse;
}

function assertMlRegistryOverview(raw: unknown): MlRegistryOverviewData {
  const endpoint = "/ml/registry";
  const env = assertSuccessEnvelope(raw, endpoint);
  if (!isPlainRecord(env.data)) {
    throw invalidContractError(endpoint, "thiếu đối tượng data");
  }
  const d = env.data;
  if (
    !isNonNegInt(d.total_model_runs) ||
    !isNonNegInt(d.total_evaluations) ||
    (d.active_model_run !== null && !isMlModelRunSummaryRow(d.active_model_run)) ||
    !Array.isArray(d.inactive_model_runs) ||
    !d.inactive_model_runs.every(isMlModelRunSummaryRow) ||
    !isPlainRecord(d.runtime_verification) ||
    typeof d.runtime_verification.status !== "string"
  ) {
    throw invalidContractError(endpoint, "thiếu hoặc sai cấu trúc Model Registry");
  }
  return d as unknown as MlRegistryOverviewData;
}

/**
 * Compute verified ISO-8601 UTC `from` / `to` query parameters for
 * `GET /api/v1/crm/dashboard/summary` (`crm.py:220-221`).
 * For `"default_30d"`, omits params so backend applies its canonical 30-day default.
 */
export function buildCrmDateWindowParams(
  windowKey: CrmTimeWindowKey,
  now: Date = new Date()
): { from?: string; to?: string } {
  if (windowKey === "default_30d") {
    return {};
  }
  const days = windowKey === "7d" ? 7 : 90;
  const fromDate = new Date(now.getTime() - days * 24 * 60 * 60 * 1000);
  return {
    from: fromDate.toISOString(),
    to: now.toISOString(),
  };
}

/**
 * Strictly Read-Only (`GET`) Dashboard API Service
 * - Reuses centralized `apiRequest` (`apiClient.ts`) with in-memory Bearer auth and single-flight refresh.
 * - Contains ZERO write operations (`POST`, `PUT`, `PATCH`, `DELETE`).
 * - Never fabricates fallback metrics or caches protected data in browser storage.
 */
export const dashboardService = {
  async getCrmDashboardSummary(
    windowKey: CrmTimeWindowKey,
    signal?: AbortSignal
  ): Promise<CrmDashboardSummaryData> {
    const res = await apiRequest<CrmDashboardSummaryEnvelope>("/crm/dashboard/summary", {
      method: "GET",
      params: buildCrmDateWindowParams(windowKey),
      signal,
    });
    return assertCrmDashboardSummary(res);
  },

  async getCrmLeadsPreview(
    options: {
      readonly unassignedOnly?: boolean;
      readonly pageSize?: number;
      readonly signal?: AbortSignal;
    } = {}
  ): Promise<PaginatedListEnvelope<CrmLeadListItem>> {
    const res = await apiRequest<PaginatedListEnvelope<CrmLeadListItem>>("/crm/leads", {
      method: "GET",
      params: {
        unassigned_only: options.unassignedOnly ? true : undefined,
        page: 1,
        page_size: options.pageSize ?? 6,
        sort_by: "updated_at",
        sort_order: "desc",
      },
      signal: options.signal,
    });
    return assertPaginatedEnvelope<CrmLeadListItem>(res, "/crm/leads", isCrmLeadPreviewRow);
  },

  async getCrmPendingFollowUps(
    options: {
      readonly overdueOnly?: boolean;
      readonly pageSize?: number;
      readonly signal?: AbortSignal;
    } = {}
  ): Promise<PaginatedListEnvelope<CrmFollowUpListItem>> {
    const res = await apiRequest<PaginatedListEnvelope<CrmFollowUpListItem>>("/crm/follow-ups", {
      method: "GET",
      params: {
        status: "PENDING",
        overdue_only: options.overdueOnly ? true : undefined,
        page: 1,
        page_size: options.pageSize ?? 6,
        sort_by: "due_at",
        sort_order: "asc",
      },
      signal: options.signal,
    });
    return assertPaginatedEnvelope<CrmFollowUpListItem>(
      res,
      "/crm/follow-ups",
      isCrmFollowUpPreviewRow
    );
  },

  async getCrmUpcomingAppointments(
    options: {
      readonly pageSize?: number;
      readonly signal?: AbortSignal;
    } = {}
  ): Promise<PaginatedListEnvelope<CrmAppointmentListItem>> {
    const res = await apiRequest<PaginatedListEnvelope<CrmAppointmentListItem>>("/crm/appointments", {
      method: "GET",
      params: {
        status: "SCHEDULED",
        page: 1,
        page_size: options.pageSize ?? 5,
        sort_by: "scheduled_start_at",
        sort_order: "asc",
      },
      signal: options.signal,
    });
    return assertPaginatedEnvelope<CrmAppointmentListItem>(
      res,
      "/crm/appointments",
      isCrmAppointmentPreviewRow
    );
  },

  async getAnalyticsSummary(signal?: AbortSignal): Promise<AnalyticsSummaryResponse> {
    const res = await apiRequest<AnalyticsSummaryResponse>("/analytics/summary", {
      method: "GET",
      signal,
    });
    return assertAnalyticsSummary(res);
  },

  async getAnalyticsFunnelBreakdown(signal?: AbortSignal): Promise<FunnelAnalyticsResponse> {
    const res = await apiRequest<FunnelAnalyticsResponse>("/analytics/funnel", {
      method: "GET",
      signal,
    });
    return assertFunnelAnalytics(res);
  },

  async getAnonymousLeadFunnelSummary(
    signal?: AbortSignal
  ): Promise<AnonymousLeadFunnelResponse> {
    const res = await apiRequest<AnonymousLeadFunnelResponse>("/analytics/lead-funnel-summary", {
      method: "GET",
      signal,
    });
    return assertAnonymousLeadFunnel(res);
  },

  async getDatasetsOverview(
    signal?: AbortSignal
  ): Promise<PaginatedListEnvelope<DatasetImportItem>> {
    const res = await apiRequest<PaginatedListEnvelope<DatasetImportItem>>("/datasets", {
      method: "GET",
      params: {
        page: 1,
        page_size: 5,
        sort_by: "imported_at",
        sort_order: "desc",
      },
      signal,
    });
    return assertPaginatedEnvelope<DatasetImportItem>(res, "/datasets", isDatasetImportRow);
  },

  /**
   * Read-only PostgreSQL ML Model Registry overview (`GET /api/v1/ml/registry`).
   * Does NOT invoke prediction inference or training.
   * Requires backend permission `ml:model:execute` per verified router guard (`ml.py:20-28`).
   */
  async getMlRegistryOverview(signal?: AbortSignal): Promise<MlRegistryOverviewData> {
    const res = await apiRequest<MlRegistryOverviewEnvelope>("/ml/registry", {
      method: "GET",
      signal,
    });
    return assertMlRegistryOverview(res);
  },

  async getAdminUsersOverview(signal?: AbortSignal): Promise<readonly AdminUserOversightItem[]> {
    const res = await apiRequest<AdminUserListEnvelope>("/admin/users", {
      method: "GET",
      signal,
    });
    const env = assertSuccessEnvelope(res, "/admin/users");
    if (!Array.isArray(env.data) || !env.data.every(isAdminUserOversightRow)) {
      throw invalidContractError("/admin/users", "trường data phải là mảng tài khoản hợp lệ");
    }
    return env.data as readonly AdminUserOversightItem[];
  },

  async getRecentAuditLogs(
    limit = 8,
    signal?: AbortSignal
  ): Promise<AuditLogListEnvelope> {
    const res = await apiRequest<AuditLogListEnvelope>("/admin/audit-logs", {
      method: "GET",
      params: { limit, offset: 0 },
      signal,
    });
    const env = assertSuccessEnvelope(res, "/admin/audit-logs");
    if (
      !Array.isArray(env.data) ||
      !env.data.every(isAuditLogRow) ||
      typeof env.scope !== "string"
    ) {
      throw invalidContractError("/admin/audit-logs", "thiếu mảng bản ghi audit hợp lệ hoặc scope");
    }
    return env as unknown as AuditLogListEnvelope;
  },
};

/*
 * Locale-Safe Formatting Helpers (Zero Business Metric Recalculation)
 */

const INT_FORMATTER = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 0 });
const DECIMAL_2_FORMATTER = new Intl.NumberFormat("en-US", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const USD_FORMATTER = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

export function formatInteger(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "N/A";
  return INT_FORMATTER.format(value);
}

export function formatUsd(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "N/A";
  return USD_FORMATTER.format(value);
}

export function formatRoas(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "N/A";
  return `${DECIMAL_2_FORMATTER.format(value)}x`;
}

export function formatPercent(value: number | null | undefined, alreadyScaled = true): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "N/A";
  const scaled = alreadyScaled ? value : value * 100;
  return `${DECIMAL_2_FORMATTER.format(scaled)}%`;
}

export function formatPipelineValue(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "N/A";
  return INT_FORMATTER.format(Math.round(value));
}

export function formatDateShort(iso: string | null | undefined): string {
  if (!iso) return "—";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleDateString("vi-VN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  });
}

export function formatDateTimeShort(iso: string | null | undefined): string {
  if (!iso) return "—";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleString("vi-VN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

