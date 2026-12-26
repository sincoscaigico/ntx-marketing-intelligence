import { apiRequest } from "./apiClient";
import { ApiClientError } from "../types/api";
import type {
  AccountContactListQuery,
  AccountListQuery,
  AppointmentCreateRequest,
  AppointmentListQuery,
  AppointmentUpdateRequest,
  ConsultationRequestListQuery,
  ContactInquiryListQuery,
  ContactInquiryUpdateRequest,
  CrmAccountAssignRequest,
  CrmAccountCreateRequest,
  CrmAccountFull,
  CrmAccountListItem,
  CrmAccountUpdateRequest,
  CrmAppointmentRecord,
  CrmConsultationRequestSummary,
  CrmContactCreateRequest,
  CrmContactInquiryRecord,
  CrmContactRecord,
  CrmContactUpdateRequest,
  CrmEmployeeOption,
  CrmFollowUpRecord,
  CrmInteractionRecord,
  CrmLeadCreateRequest,
  CrmLeadDetail,
  CrmLeadUpdateRequest,
  CrmPaginatedEnvelope,
  CrmStatusHistoryItem,
  CustomerNeedDetail,
  CustomerNeedHistoryItem,
  CustomerNeedUpsertRequest,
  FollowUpCreateRequest,
  FollowUpListQuery,
  FollowUpUpdateRequest,
  InteractionChannel,
  InteractionCreateRequest,
  InteractionSortField,
  InteractionUpdateRequest,
  LeadAssignRequest,
  LeadListQuery,
  LeadSourceCatalogItem,
  LeadStageTransitionRequest,
  PipelineStageCatalogItem,
  SortOrder,
} from "../types/crm";

interface SingleEnvelope<T> {
  readonly success: boolean;
  readonly data: T;
}

function invalidCrmResponse(endpoint: string, detail: string): ApiClientError {
  return new ApiClientError({
    message: `Phản hồi CRM từ ${endpoint} không hợp lệ (${detail}).`,
    status: 502,
    code: "INVALID_RESPONSE",
    isTransient: false,
  });
}

function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isNonNegInt(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 0;
}

function isPosInt(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 1;
}

function isNullableFiniteNum(value: unknown): value is number | null {
  return value === null || (typeof value === "number" && Number.isFinite(value));
}

function isFiniteNum(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function isNullableString(value: unknown): value is string | null {
  return value === null || typeof value === "string";
}

function assertCrmSuccessEnvelope(raw: unknown, endpoint: string): Record<string, unknown> {
  if (!isPlainRecord(raw)) {
    throw invalidCrmResponse(endpoint, "thiếu nội dung JSON hoặc sai kiểu đối tượng");
  }
  if (raw.success !== true) {
    throw invalidCrmResponse(endpoint, "cờ success không hợp lệ");
  }
  return raw;
}

function assertCrmPaginated<T>(
  raw: unknown,
  endpoint: string,
  validateRow: (row: unknown) => boolean
): CrmPaginatedEnvelope<T> {
  const env = assertCrmSuccessEnvelope(raw, endpoint);
  if (!Array.isArray(env.data)) {
    throw invalidCrmResponse(endpoint, "trường data phải là mảng");
  }
  for (let i = 0; i < env.data.length; i += 1) {
    if (!validateRow(env.data[i])) {
      throw invalidCrmResponse(endpoint, `bản ghi data[${i}] không hợp lệ`);
    }
  }
  if ("items" in env && env.items !== undefined) {
    if (!Array.isArray(env.items)) {
      throw invalidCrmResponse(endpoint, "trường items phải là mảng");
    }
    for (let i = 0; i < env.items.length; i += 1) {
      if (!validateRow(env.items[i])) {
        throw invalidCrmResponse(endpoint, `bản ghi items[${i}] không hợp lệ`);
      }
    }
  }
  if (!isPlainRecord(env.pagination)) {
    throw invalidCrmResponse(endpoint, "thiếu đối tượng pagination");
  }
  const p = env.pagination;
  if (!isPosInt(p.page) || !isPosInt(p.page_size) || !isNonNegInt(p.total) || !isNonNegInt(p.total_pages)) {
    throw invalidCrmResponse(endpoint, "thông số pagination không hợp lệ");
  }
  return env as unknown as CrmPaginatedEnvelope<T>;
}

function assertCrmArrayData<T>(
  raw: unknown,
  endpoint: string,
  validateRow: (row: unknown) => boolean
): readonly T[] {
  const env = assertCrmSuccessEnvelope(raw, endpoint);
  if (!Array.isArray(env.data)) {
    throw invalidCrmResponse(endpoint, "trường data phải là mảng");
  }
  for (let i = 0; i < env.data.length; i += 1) {
    if (!validateRow(env.data[i])) {
      throw invalidCrmResponse(endpoint, `bản ghi data[${i}] không hợp lệ`);
    }
  }
  return env.data as readonly T[];
}

function assertCrmObjectData<T>(
  raw: unknown,
  endpoint: string,
  validateObj: (obj: unknown) => boolean
): T {
  const env = assertCrmSuccessEnvelope(raw, endpoint);
  if (!validateObj(env.data)) {
    throw invalidCrmResponse(endpoint, "đối tượng data không đạt cấu trúc bắt buộc");
  }
  return env.data as unknown as T;
}

function isCrmContactRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  return (
    isPosInt(row.id) &&
    typeof row.full_name === "string" &&
    isNullableString(row.email) &&
    isNullableString(row.phone) &&
    isNullableString(row.job_title) &&
    typeof row.is_primary === "boolean" &&
    typeof row.is_anonymized === "boolean"
  );
}

function isCrmAccountListItemRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  if (
    !isPosInt(row.id) ||
    typeof row.account_code !== "string" ||
    typeof row.account_name !== "string" ||
    typeof row.account_type !== "string"
  ) {
    return false;
  }
  if (row.access_tier === "SHARED_MASKED") {
    return isNullableString(row.masked_email) && isNullableString(row.masked_phone);
  }
  if (row.access_tier === "FULL") {
    return (
      typeof row.has_duplicate_warning === "boolean" &&
      typeof row.is_archived === "boolean" &&
      Array.isArray(row.contacts) &&
      row.contacts.every(isCrmContactRow) &&
      Array.isArray(row.account_assignments)
    );
  }
  return false;
}

function isCrmAccountFullObj(obj: unknown): boolean {
  return isCrmAccountListItemRow(obj) && (obj as Record<string, unknown>).access_tier === "FULL";
}

function isCrmLeadRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  return (
    isPosInt(row.id) &&
    typeof row.lead_code === "string" &&
    typeof row.title === "string" &&
    isPosInt(row.account_id) &&
    typeof row.current_stage_code === "string" &&
    typeof row.creation_mode === "string" &&
    isNullableFiniteNum(row.estimated_value) &&
    typeof row.has_duplicate_warning === "boolean"
  );
}

function isCrmStatusHistoryRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  return (
    isPosInt(row.id) &&
    isPosInt(row.lead_id) &&
    isNullableString(row.from_stage_code) &&
    typeof row.to_stage_code === "string" &&
    typeof row.is_reopen === "boolean" &&
    isNullableString(row.changed_at)
  );
}

function isCrmConsultationRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  return (
    isPosInt(row.id) &&
    typeof row.request_code === "string" &&
    isPosInt(row.account_id) &&
    (row.lead_id === null || isPosInt(row.lead_id)) &&
    isNullableString(row.submitted_name) &&
    isNullableString(row.company_name) &&
    isNullableString(row.created_at)
  );
}

function isLeadSourceCatalogRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  return (
    isPosInt(row.id) &&
    typeof row.code === "string" &&
    typeof row.display_name === "string" &&
    typeof row.category === "string" &&
    isFiniteNum(row.display_order)
  );
}

function isPipelineStageCatalogRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  return (
    isPosInt(row.id) &&
    typeof row.code === "string" &&
    typeof row.display_name === "string" &&
    isFiniteNum(row.stage_order) &&
    typeof row.is_terminal === "boolean" &&
    isFiniteNum(row.win_probability)
  );
}

function isCrmEmployeeOptionRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  return (
    isPosInt(row.id) &&
    typeof row.employee_code === "string" &&
    typeof row.full_name === "string"
  );
}

function isCustomerNeedHistoryRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  return (
    isPosInt(row.id) &&
    isPosInt(row.lead_id) &&
    isPosInt(row.version_number) &&
    isNullableString(row.change_summary) &&
    isNullableString(row.created_at)
  );
}

function isCrmInteractionRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  return (
    isPosInt(row.id) &&
    isPosInt(row.lead_id) &&
    typeof row.interaction_channel === "string" &&
    typeof row.summary === "string" &&
    isNullableString(row.internal_notes) &&
    isNullableString(row.interacted_at)
  );
}

function isCrmFollowUpRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  return (
    isPosInt(row.id) &&
    isPosInt(row.lead_id) &&
    typeof row.task_title === "string" &&
    typeof row.priority === "string" &&
    typeof row.status === "string" &&
    typeof row.is_overdue === "boolean" &&
    isNullableString(row.due_at)
  );
}

function isCrmAppointmentRow(row: unknown): boolean {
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

function isCrmContactInquiryRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  return (
    isPosInt(row.id) &&
    typeof row.inquiry_code === "string" &&
    typeof row.full_name === "string" &&
    typeof row.email === "string" &&
    typeof row.subject === "string" &&
    typeof row.message === "string" &&
    typeof row.status === "string" &&
    typeof row.privacy_consent_accepted === "boolean" &&
    isNullableString(row.created_at)
  );
}

function assertLeadNeedEnvelope(raw: unknown, endpoint: string): CustomerNeedDetail | null {
  const env = assertCrmSuccessEnvelope(raw, endpoint);
  if (!("data" in env) || env.data === undefined) {
    throw invalidCrmResponse(endpoint, "thiếu trường data trong phản hồi nhu cầu Lead");
  }
  if (env.data === null) {
    return null;
  }
  if (!isPlainRecord(env.data)) {
    throw invalidCrmResponse(endpoint, "trường data của nhu cầu Lead phải là đối tượng hoặc null");
  }
  const d = env.data;
  if (
    !isPosInt(d.id) ||
    !isPosInt(d.lead_id) ||
    typeof d.primary_objective !== "string" ||
    !Array.isArray(d.interested_service_codes) ||
    !Array.isArray(d.target_channels) ||
    !isNullableFiniteNum(d.estimated_weekly_budget_min) ||
    !isNullableFiniteNum(d.estimated_weekly_budget_max)
  ) {
    throw invalidCrmResponse(endpoint, "thiếu trường bắt buộc trong hồ sơ CustomerNeed");
  }
  return d as unknown as CustomerNeedDetail;
}

/**
 * Centralized CRM Core & CRM Workflows API Service.
 * - Uses centralized `apiRequest` with verified relative `/api/v1/crm/*` paths.
 * - Every mutation strictly conforms to backend Pydantic `extra="forbid"` request schemas.
 * - Never sends `is_admin_override` from ordinary workflows.
 * - Never invents nonexistent routes (e.g., global `/crm/contacts` or consultation mutation).
 */
export const crmService = {
  /*
   * Read-Only Core Endpoints (Preserved)
   */

  async listAccounts(
    query: AccountListQuery = {},
    signal?: AbortSignal
  ): Promise<CrmPaginatedEnvelope<CrmAccountListItem>> {
    const res = await apiRequest<CrmPaginatedEnvelope<CrmAccountListItem>>("/crm/accounts", {
      method: "GET",
      params: {
        search: query.search,
        account_type: query.account_type || undefined,
        owner_employee_id: query.owner_employee_id,
        has_duplicate_warning: query.has_duplicate_warning,
        unassigned_only: query.unassigned_only ? true : undefined,
        page: query.page ?? 1,
        page_size: query.page_size ?? 20,
        sort_by: query.sort_by,
        sort_order: query.sort_order ?? "asc",
      },
      signal,
    });
    return assertCrmPaginated<CrmAccountListItem>(res, "/crm/accounts", isCrmAccountListItemRow);
  },

  async getAccountDetail(accountId: number, signal?: AbortSignal): Promise<CrmAccountFull> {
    const endpoint = `/crm/accounts/${encodeURIComponent(String(accountId))}`;
    const res = await apiRequest<SingleEnvelope<CrmAccountFull>>(endpoint, {
      method: "GET",
      signal,
    });
    return assertCrmObjectData<CrmAccountFull>(res, endpoint, isCrmAccountFullObj);
  },

  async listAccountContacts(
    accountId: number,
    query: AccountContactListQuery = {},
    signal?: AbortSignal
  ): Promise<CrmPaginatedEnvelope<CrmContactRecord>> {
    const endpoint = `/crm/accounts/${encodeURIComponent(String(accountId))}/contacts`;
    const res = await apiRequest<CrmPaginatedEnvelope<CrmContactRecord>>(endpoint, {
      method: "GET",
      params: {
        search: query.search,
        is_primary: query.is_primary,
        page: query.page ?? 1,
        page_size: query.page_size ?? 20,
        sort_by: query.sort_by,
        sort_order: query.sort_order ?? "desc",
      },
      signal,
    });
    return assertCrmPaginated<CrmContactRecord>(res, endpoint, isCrmContactRow);
  },

  async listLeads(
    query: LeadListQuery = {},
    signal?: AbortSignal
  ): Promise<CrmPaginatedEnvelope<CrmLeadDetail>> {
    const res = await apiRequest<CrmPaginatedEnvelope<CrmLeadDetail>>("/crm/leads", {
      method: "GET",
      params: {
        search: query.search,
        stage_code: query.stage_code || undefined,
        source_code: query.source_code || undefined,
        creation_mode: query.creation_mode || undefined,
        owner_employee_id: query.owner_employee_id,
        account_id: query.account_id,
        has_duplicate_warning: query.has_duplicate_warning,
        unassigned_only: query.unassigned_only ? true : undefined,
        page: query.page ?? 1,
        page_size: query.page_size ?? 20,
        sort_by: query.sort_by,
        sort_order: query.sort_order ?? "desc",
      },
      signal,
    });
    return assertCrmPaginated<CrmLeadDetail>(res, "/crm/leads", isCrmLeadRow);
  },

  async getLeadDetail(leadId: number, signal?: AbortSignal): Promise<CrmLeadDetail> {
    const endpoint = `/crm/leads/${encodeURIComponent(String(leadId))}`;
    const res = await apiRequest<SingleEnvelope<CrmLeadDetail>>(endpoint, {
      method: "GET",
      signal,
    });
    return assertCrmObjectData<CrmLeadDetail>(res, endpoint, isCrmLeadRow);
  },

  async listLeadStatusHistories(
    leadId: number,
    signal?: AbortSignal
  ): Promise<CrmPaginatedEnvelope<CrmStatusHistoryItem>> {
    const endpoint = `/crm/leads/${encodeURIComponent(String(leadId))}/status-histories`;
    const res = await apiRequest<CrmPaginatedEnvelope<CrmStatusHistoryItem>>(endpoint, {
      method: "GET",
      params: {
        page: 1,
        page_size: 50,
        sort_order: "desc",
      },
      signal,
    });
    return assertCrmPaginated<CrmStatusHistoryItem>(res, endpoint, isCrmStatusHistoryRow);
  },

  async listConsultationRequestsByEntity(
    filter: { readonly accountId?: number; readonly leadId?: number },
    signal?: AbortSignal
  ): Promise<CrmPaginatedEnvelope<CrmConsultationRequestSummary>> {
    const res = await apiRequest<CrmPaginatedEnvelope<CrmConsultationRequestSummary>>(
      "/crm/consultation-requests",
      {
        method: "GET",
        params: {
          account_id: filter.accountId,
          lead_id: filter.leadId,
          page: 1,
          page_size: 10,
          sort_by: "created_at",
          sort_order: "desc",
        },
        signal,
      }
    );
    return assertCrmPaginated<CrmConsultationRequestSummary>(
      res,
      "/crm/consultation-requests",
      isCrmConsultationRow
    );
  },

  async listConsultationRequests(
    query: ConsultationRequestListQuery = {},
    signal?: AbortSignal
  ): Promise<CrmPaginatedEnvelope<CrmConsultationRequestSummary>> {
    const res = await apiRequest<CrmPaginatedEnvelope<CrmConsultationRequestSummary>>(
      "/crm/consultation-requests",
      {
        method: "GET",
        params: {
          account_id: query.account_id,
          lead_id: query.lead_id,
          source_code: query.source_code || undefined,
          service_code: query.service_code || undefined,
          search: query.search,
          page: query.page ?? 1,
          page_size: query.page_size ?? 20,
          sort_by: query.sort_by,
          sort_order: query.sort_order ?? "desc",
        },
        signal,
      }
    );
    return assertCrmPaginated<CrmConsultationRequestSummary>(
      res,
      "/crm/consultation-requests",
      isCrmConsultationRow
    );
  },

  async getLeadSourcesCatalog(signal?: AbortSignal): Promise<readonly LeadSourceCatalogItem[]> {
    const res = await apiRequest<SingleEnvelope<readonly LeadSourceCatalogItem[]>>(
      "/crm/lead-sources",
      {
        method: "GET",
        signal,
      }
    );
    return assertCrmArrayData<LeadSourceCatalogItem>(res, "/crm/lead-sources", isLeadSourceCatalogRow);
  },

  async getPipelineStagesCatalog(
    signal?: AbortSignal
  ): Promise<readonly PipelineStageCatalogItem[]> {
    const res = await apiRequest<SingleEnvelope<readonly PipelineStageCatalogItem[]>>(
      "/crm/pipeline-stages",
      {
        method: "GET",
        signal,
      }
    );
    return assertCrmArrayData<PipelineStageCatalogItem>(
      res,
      "/crm/pipeline-stages",
      isPipelineStageCatalogRow
    );
  },

  async listSalesEmployees(signal?: AbortSignal): Promise<readonly CrmEmployeeOption[]> {
    const res = await apiRequest<SingleEnvelope<readonly CrmEmployeeOption[]>>("/crm/employees", {
      method: "GET",
      signal,
    });
    return assertCrmArrayData<CrmEmployeeOption>(res, "/crm/employees", isCrmEmployeeOptionRow);
  },

  /*
   * Workflow Mutations & Scoped Workflow Reads
   */

  /** `POST /api/v1/crm/leads/{lead_id}/assign` (`crm:lead:assign`) */
  async assignLeadOwner(
    leadId: number,
    payload: LeadAssignRequest,
    signal?: AbortSignal
  ): Promise<CrmLeadDetail> {
    const endpoint = `/crm/leads/${encodeURIComponent(String(leadId))}/assign`;
    const res = await apiRequest<SingleEnvelope<CrmLeadDetail>>(endpoint, {
      method: "POST",
      body: {
        employee_id: payload.employee_id,
        assignment_reason: payload.assignment_reason.trim(),
      },
      signal,
    });
    return assertCrmObjectData<CrmLeadDetail>(res, endpoint, isCrmLeadRow);
  },

  /** `PATCH /api/v1/crm/leads/{lead_id}/stage` (`crm:pipeline:transition_*` / `reopen_terminal`) */
  async transitionLeadStage(
    leadId: number,
    payload: LeadStageTransitionRequest,
    signal?: AbortSignal
  ): Promise<CrmLeadDetail> {
    const body: Record<string, unknown> = {
      to_stage_code: payload.to_stage_code,
    };
    if (payload.change_note?.trim()) body.change_note = payload.change_note.trim();
    if (payload.lost_reason?.trim()) body.lost_reason = payload.lost_reason.trim();
    if (payload.reopen_reason?.trim()) body.reopen_reason = payload.reopen_reason.trim();
    if (typeof payload.estimated_value === "number" && Number.isFinite(payload.estimated_value)) {
      body.estimated_value = payload.estimated_value;
    }

    const endpoint = `/crm/leads/${encodeURIComponent(String(leadId))}/stage`;
    const res = await apiRequest<SingleEnvelope<CrmLeadDetail>>(endpoint, {
      method: "PATCH",
      body,
      signal,
    });
    return assertCrmObjectData<CrmLeadDetail>(res, endpoint, isCrmLeadRow);
  },

  /** `GET /api/v1/crm/leads/{lead_id}/needs` */
  async getLeadCustomerNeed(
    leadId: number,
    signal?: AbortSignal
  ): Promise<CustomerNeedDetail | null> {
    const endpoint = `/crm/leads/${encodeURIComponent(String(leadId))}/needs`;
    const res = await apiRequest<SingleEnvelope<CustomerNeedDetail | null>>(endpoint, {
      method: "GET",
      signal,
    });
    return assertLeadNeedEnvelope(res, endpoint);
  },

  /** `PUT /api/v1/crm/leads/{lead_id}/needs` (`crm:activity:manage_all` | `manage_owned`) */
  async upsertLeadCustomerNeed(
    leadId: number,
    payload: CustomerNeedUpsertRequest,
    signal?: AbortSignal
  ): Promise<CustomerNeedDetail> {
    const body: Record<string, unknown> = {
      primary_objective: payload.primary_objective.trim(),
      interested_service_codes: payload.interested_service_codes ?? [],
      target_channels: payload.target_channels ?? [],
    };
    if (payload.estimated_weekly_budget_min !== undefined) {
      body.estimated_weekly_budget_min = payload.estimated_weekly_budget_min;
    }
    if (payload.estimated_weekly_budget_max !== undefined) {
      body.estimated_weekly_budget_max = payload.estimated_weekly_budget_max;
    }
    if (payload.timeline_expectation !== undefined) {
      body.timeline_expectation = payload.timeline_expectation?.trim() || null;
    }
    if (payload.pain_points !== undefined) {
      body.pain_points = payload.pain_points?.trim() || null;
    }
    if (payload.internal_qualification_notes !== undefined) {
      body.internal_qualification_notes = payload.internal_qualification_notes?.trim() || null;
    }
    if (payload.change_summary?.trim()) {
      body.change_summary = payload.change_summary.trim();
    }

    const endpoint = `/crm/leads/${encodeURIComponent(String(leadId))}/needs`;
    const res = await apiRequest<SingleEnvelope<CustomerNeedDetail>>(endpoint, {
      method: "PUT",
      body,
      signal,
    });
    const parsed = assertLeadNeedEnvelope(res, endpoint);
    if (!parsed) {
      throw invalidCrmResponse(endpoint, "phản hồi PUT needs không được là null");
    }
    return parsed;
  },

  /** `GET /api/v1/crm/leads/{lead_id}/need-histories` */
  async listLeadCustomerNeedHistories(
    leadId: number,
    signal?: AbortSignal
  ): Promise<readonly CustomerNeedHistoryItem[]> {
    const endpoint = `/crm/leads/${encodeURIComponent(String(leadId))}/need-histories`;
    const res = await apiRequest<SingleEnvelope<readonly CustomerNeedHistoryItem[]>>(endpoint, {
      method: "GET",
      signal,
    });
    return assertCrmArrayData<CustomerNeedHistoryItem>(res, endpoint, isCustomerNeedHistoryRow);
  },

  /** `GET /api/v1/crm/leads/{lead_id}/interactions` */
  async listLeadInteractions(
    leadId: number,
    query: {
      readonly interaction_channel?: InteractionChannel | "";
      readonly search?: string;
      readonly page?: number;
      readonly page_size?: number;
      readonly sort_by?: InteractionSortField;
      readonly sort_order?: SortOrder;
    } = {},
    signal?: AbortSignal
  ): Promise<CrmPaginatedEnvelope<CrmInteractionRecord>> {
    const endpoint = `/crm/leads/${encodeURIComponent(String(leadId))}/interactions`;
    const res = await apiRequest<CrmPaginatedEnvelope<CrmInteractionRecord>>(endpoint, {
      method: "GET",
      params: {
        interaction_channel: query.interaction_channel || undefined,
        search: query.search,
        page: query.page ?? 1,
        page_size: query.page_size ?? 20,
        sort_by: query.sort_by,
        sort_order: query.sort_order ?? "desc",
      },
      signal,
    });
    return assertCrmPaginated<CrmInteractionRecord>(res, endpoint, isCrmInteractionRow);
  },

  /** `POST /api/v1/crm/leads/{lead_id}/interactions` (`crm:activity:manage_*`) */
  async createLeadInteraction(
    leadId: number,
    payload: InteractionCreateRequest,
    signal?: AbortSignal
  ): Promise<CrmInteractionRecord> {
    const body: Record<string, unknown> = {
      interaction_channel: payload.interaction_channel,
      summary: payload.summary.trim(),
    };
    if (payload.internal_notes?.trim()) body.internal_notes = payload.internal_notes.trim();
    if (payload.contact_id) body.contact_id = payload.contact_id;
    if (payload.interacted_at) body.interacted_at = payload.interacted_at;

    const endpoint = `/crm/leads/${encodeURIComponent(String(leadId))}/interactions`;
    const res = await apiRequest<SingleEnvelope<CrmInteractionRecord>>(endpoint, {
      method: "POST",
      body,
      signal,
    });
    return assertCrmObjectData<CrmInteractionRecord>(res, endpoint, isCrmInteractionRow);
  },

  /** `PATCH /api/v1/crm/interactions/{interaction_id}` (`crm:activity:manage_*`) */
  async updateInteraction(
    interactionId: number,
    payload: InteractionUpdateRequest,
    signal?: AbortSignal
  ): Promise<CrmInteractionRecord> {
    const body: Record<string, unknown> = {};
    if (payload.interaction_channel) body.interaction_channel = payload.interaction_channel;
    if (payload.summary !== undefined) body.summary = payload.summary.trim();
    if (payload.internal_notes !== undefined) body.internal_notes = payload.internal_notes.trim() || null;

    const endpoint = `/crm/interactions/${encodeURIComponent(String(interactionId))}`;
    const res = await apiRequest<SingleEnvelope<CrmInteractionRecord>>(endpoint, {
      method: "PATCH",
      body,
      signal,
    });
    return assertCrmObjectData<CrmInteractionRecord>(res, endpoint, isCrmInteractionRow);
  },

  /** `GET /api/v1/crm/follow-ups` */
  async listFollowUps(
    query: FollowUpListQuery = {},
    signal?: AbortSignal
  ): Promise<CrmPaginatedEnvelope<CrmFollowUpRecord>> {
    const res = await apiRequest<CrmPaginatedEnvelope<CrmFollowUpRecord>>("/crm/follow-ups", {
      method: "GET",
      params: {
        lead_id: query.lead_id,
        status: query.status || undefined,
        priority: query.priority || undefined,
        overdue_only: query.overdue_only ? true : undefined,
        page: query.page ?? 1,
        page_size: query.page_size ?? 20,
        sort_by: query.sort_by,
        sort_order: query.sort_order ?? "asc",
      },
      signal,
    });
    return assertCrmPaginated<CrmFollowUpRecord>(res, "/crm/follow-ups", isCrmFollowUpRow);
  },

  /** `POST /api/v1/crm/follow-ups` (`crm:activity:manage_*`) */
  async createFollowUp(
    payload: FollowUpCreateRequest,
    signal?: AbortSignal
  ): Promise<CrmFollowUpRecord> {
    const body: Record<string, unknown> = {
      lead_id: payload.lead_id,
      task_title: payload.task_title.trim(),
      priority: payload.priority,
      due_at: payload.due_at,
    };
    if (payload.assigned_employee_id) body.assigned_employee_id = payload.assigned_employee_id;
    if (payload.task_notes?.trim()) body.task_notes = payload.task_notes.trim();

    const res = await apiRequest<SingleEnvelope<CrmFollowUpRecord>>("/crm/follow-ups", {
      method: "POST",
      body,
      signal,
    });
    return assertCrmObjectData<CrmFollowUpRecord>(res, "/crm/follow-ups", isCrmFollowUpRow);
  },

  /** `PATCH /api/v1/crm/follow-ups/{follow_up_id}` (`crm:activity:manage_*`) */
  async updateFollowUp(
    followUpId: number,
    payload: FollowUpUpdateRequest,
    signal?: AbortSignal
  ): Promise<CrmFollowUpRecord> {
    const body: Record<string, unknown> = {};
    if (payload.task_title !== undefined) body.task_title = payload.task_title.trim();
    if (payload.task_notes !== undefined) body.task_notes = payload.task_notes.trim() || null;
    if (payload.priority !== undefined) body.priority = payload.priority;
    if (payload.due_at !== undefined) body.due_at = payload.due_at;

    const endpoint = `/crm/follow-ups/${encodeURIComponent(String(followUpId))}`;
    const res = await apiRequest<SingleEnvelope<CrmFollowUpRecord>>(endpoint, {
      method: "PATCH",
      body,
      signal,
    });
    return assertCrmObjectData<CrmFollowUpRecord>(res, endpoint, isCrmFollowUpRow);
  },

  /** `POST /api/v1/crm/follow-ups/{follow_up_id}/complete` (`crm:activity:manage_*`) */
  async completeFollowUp(followUpId: number, signal?: AbortSignal): Promise<CrmFollowUpRecord> {
    const endpoint = `/crm/follow-ups/${encodeURIComponent(String(followUpId))}/complete`;
    const res = await apiRequest<SingleEnvelope<CrmFollowUpRecord>>(endpoint, {
      method: "POST",
      signal,
    });
    return assertCrmObjectData<CrmFollowUpRecord>(res, endpoint, isCrmFollowUpRow);
  },

  /** `POST /api/v1/crm/follow-ups/{follow_up_id}/cancel` (`crm:activity:manage_*`) */
  async cancelFollowUp(followUpId: number, signal?: AbortSignal): Promise<CrmFollowUpRecord> {
    const endpoint = `/crm/follow-ups/${encodeURIComponent(String(followUpId))}/cancel`;
    const res = await apiRequest<SingleEnvelope<CrmFollowUpRecord>>(endpoint, {
      method: "POST",
      signal,
    });
    return assertCrmObjectData<CrmFollowUpRecord>(res, endpoint, isCrmFollowUpRow);
  },

  /** `GET /api/v1/crm/appointments` */
  async listAppointments(
    query: AppointmentListQuery = {},
    signal?: AbortSignal
  ): Promise<CrmPaginatedEnvelope<CrmAppointmentRecord>> {
    const res = await apiRequest<CrmPaginatedEnvelope<CrmAppointmentRecord>>("/crm/appointments", {
      method: "GET",
      params: {
        lead_id: query.lead_id,
        status: query.status || undefined,
        meeting_format: query.meeting_format || undefined,
        page: query.page ?? 1,
        page_size: query.page_size ?? 20,
        sort_by: query.sort_by,
        sort_order: query.sort_order ?? "asc",
      },
      signal,
    });
    return assertCrmPaginated<CrmAppointmentRecord>(res, "/crm/appointments", isCrmAppointmentRow);
  },

  /** `POST /api/v1/crm/appointments` (`crm:activity:manage_*`) */
  async createAppointment(
    payload: AppointmentCreateRequest,
    signal?: AbortSignal
  ): Promise<CrmAppointmentRecord> {
    const body: Record<string, unknown> = {
      lead_id: payload.lead_id,
      scheduled_start_at: payload.scheduled_start_at,
      scheduled_end_at: payload.scheduled_end_at,
      meeting_format: payload.meeting_format,
    };
    if (payload.contact_id) body.contact_id = payload.contact_id;
    if (payload.host_employee_id) body.host_employee_id = payload.host_employee_id;
    if (payload.meeting_link_or_location?.trim()) {
      body.meeting_link_or_location = payload.meeting_link_or_location.trim();
    }
    if (payload.agenda_notes?.trim()) body.agenda_notes = payload.agenda_notes.trim();
    if (payload.internal_notes?.trim()) body.internal_notes = payload.internal_notes.trim();

    const res = await apiRequest<SingleEnvelope<CrmAppointmentRecord>>("/crm/appointments", {
      method: "POST",
      body,
      signal,
    });
    return assertCrmObjectData<CrmAppointmentRecord>(res, "/crm/appointments", isCrmAppointmentRow);
  },

  /** `PATCH /api/v1/crm/appointments/{appointment_id}` (`crm:activity:manage_*`) */
  async updateAppointment(
    appointmentId: number,
    payload: AppointmentUpdateRequest,
    signal?: AbortSignal
  ): Promise<CrmAppointmentRecord> {
    const body: Record<string, unknown> = {};
    if (payload.scheduled_start_at) body.scheduled_start_at = payload.scheduled_start_at;
    if (payload.scheduled_end_at) body.scheduled_end_at = payload.scheduled_end_at;
    if (payload.meeting_format) body.meeting_format = payload.meeting_format;
    if (payload.meeting_link_or_location !== undefined) {
      body.meeting_link_or_location = payload.meeting_link_or_location.trim() || null;
    }
    if (payload.status) body.status = payload.status;
    if (payload.agenda_notes !== undefined) body.agenda_notes = payload.agenda_notes.trim() || null;
    if (payload.internal_notes !== undefined) {
      body.internal_notes = payload.internal_notes.trim() || null;
    }

    const endpoint = `/crm/appointments/${encodeURIComponent(String(appointmentId))}`;
    const res = await apiRequest<SingleEnvelope<CrmAppointmentRecord>>(endpoint, {
      method: "PATCH",
      body,
      signal,
    });
    return assertCrmObjectData<CrmAppointmentRecord>(res, endpoint, isCrmAppointmentRow);
  },

  /** `POST /api/v1/crm/appointments/{appointment_id}/cancel` (`crm:activity:manage_*`) */
  async cancelAppointment(
    appointmentId: number,
    signal?: AbortSignal
  ): Promise<CrmAppointmentRecord> {
    const endpoint = `/crm/appointments/${encodeURIComponent(String(appointmentId))}/cancel`;
    const res = await apiRequest<SingleEnvelope<CrmAppointmentRecord>>(endpoint, {
      method: "POST",
      signal,
    });
    return assertCrmObjectData<CrmAppointmentRecord>(res, endpoint, isCrmAppointmentRow);
  },

  /** `GET /api/v1/crm/contact-inquiries` (`crm:lead:read_all` — ADMIN & SALES_MANAGER only) */
  async listContactInquiries(
    query: ContactInquiryListQuery = {},
    signal?: AbortSignal
  ): Promise<CrmPaginatedEnvelope<CrmContactInquiryRecord>> {
    const res = await apiRequest<CrmPaginatedEnvelope<CrmContactInquiryRecord>>(
      "/crm/contact-inquiries",
      {
        method: "GET",
        params: {
          status: query.status || undefined,
          search: query.search,
          page: query.page ?? 1,
          page_size: query.page_size ?? 20,
          sort_by: query.sort_by,
          sort_order: query.sort_order ?? "desc",
        },
        signal,
      }
    );
    return assertCrmPaginated<CrmContactInquiryRecord>(
      res,
      "/crm/contact-inquiries",
      isCrmContactInquiryRow
    );
  },

  /** `PATCH /api/v1/crm/contact-inquiries/{inquiry_id}` (`crm:lead:write_all` — SALES_MANAGER) */
  async updateContactInquiry(
    inquiryId: number,
    payload: ContactInquiryUpdateRequest,
    signal?: AbortSignal
  ): Promise<CrmContactInquiryRecord> {
    const body: Record<string, unknown> = {};
    if (payload.status) body.status = payload.status;
    if (payload.internal_notes !== undefined) {
      body.internal_notes = payload.internal_notes.trim() || null;
    }

    const endpoint = `/crm/contact-inquiries/${encodeURIComponent(String(inquiryId))}`;
    const res = await apiRequest<SingleEnvelope<CrmContactInquiryRecord>>(endpoint, {
      method: "PATCH",
      body,
      signal,
    });
    return assertCrmObjectData<CrmContactInquiryRecord>(res, endpoint, isCrmContactInquiryRow);
  },

  async createAccount(
    payload: CrmAccountCreateRequest,
    signal?: AbortSignal
  ): Promise<CrmAccountFull> {
    const body: Record<string, unknown> = {
      account_name: payload.account_name.trim(),
      account_type: payload.account_type,
      primary_contact_name: payload.primary_contact_name.trim(),
    };
    if (payload.industry?.trim()) body.industry = payload.industry.trim();
    if (payload.website_url?.trim()) body.website_url = payload.website_url.trim();
    if (payload.tax_id?.trim()) body.tax_id = payload.tax_id.trim();
    if (payload.company_size_hint?.trim()) body.company_size_hint = payload.company_size_hint.trim();
    if (payload.monthly_budget_hint?.trim()) {
      body.monthly_budget_hint = payload.monthly_budget_hint.trim();
    }
    if (typeof payload.account_owner_employee_id === "number" && payload.account_owner_employee_id > 0) {
      body.account_owner_employee_id = payload.account_owner_employee_id;
    }
    if (payload.primary_contact_email?.trim()) {
      body.primary_contact_email = payload.primary_contact_email.trim();
    }
    if (payload.primary_contact_phone?.trim()) {
      body.primary_contact_phone = payload.primary_contact_phone.trim();
    }
    if (payload.primary_contact_job_title?.trim()) {
      body.primary_contact_job_title = payload.primary_contact_job_title.trim();
    }

    const res = await apiRequest<SingleEnvelope<CrmAccountFull>>("/crm/accounts", {
      method: "POST",
      body,
      signal,
    });
    return assertCrmObjectData<CrmAccountFull>(res, "/crm/accounts", isCrmAccountFullObj);
  },

  async updateAccount(
    accountId: number,
    payload: CrmAccountUpdateRequest,
    signal?: AbortSignal
  ): Promise<CrmAccountFull> {
    const body: Record<string, unknown> = {};
    if (payload.account_name !== undefined && payload.account_name.trim()) {
      body.account_name = payload.account_name.trim();
    }
    if (payload.industry !== undefined) {
      body.industry = payload.industry.trim() || null;
    }
    if (payload.company_size_hint !== undefined) {
      body.company_size_hint = payload.company_size_hint.trim() || null;
    }
    if (payload.monthly_budget_hint !== undefined) {
      body.monthly_budget_hint = payload.monthly_budget_hint.trim() || null;
    }

    const endpoint = `/crm/accounts/${encodeURIComponent(String(accountId))}`;
    const res = await apiRequest<SingleEnvelope<CrmAccountFull>>(endpoint, {
      method: "PATCH",
      body,
      signal,
    });
    return assertCrmObjectData<CrmAccountFull>(res, endpoint, isCrmAccountFullObj);
  },

  async assignAccountOwner(
    accountId: number,
    payload: CrmAccountAssignRequest,
    signal?: AbortSignal
  ): Promise<CrmAccountFull> {
    const endpoint = `/crm/accounts/${encodeURIComponent(String(accountId))}/assign`;
    const res = await apiRequest<SingleEnvelope<CrmAccountFull>>(endpoint, {
      method: "POST",
      body: {
        employee_id: payload.employee_id,
        assignment_reason: payload.assignment_reason.trim(),
      },
      signal,
    });
    return assertCrmObjectData<CrmAccountFull>(res, endpoint, isCrmAccountFullObj);
  },

  async createAccountContact(
    accountId: number,
    payload: CrmContactCreateRequest,
    signal?: AbortSignal
  ): Promise<CrmContactRecord> {
    const body: Record<string, unknown> = {
      full_name: payload.full_name.trim(),
      is_primary: Boolean(payload.is_primary),
    };
    if (payload.email?.trim()) body.email = payload.email.trim();
    if (payload.phone?.trim()) body.phone = payload.phone.trim();
    if (payload.job_title?.trim()) body.job_title = payload.job_title.trim();

    const endpoint = `/crm/accounts/${encodeURIComponent(String(accountId))}/contacts`;
    const res = await apiRequest<SingleEnvelope<CrmContactRecord>>(endpoint, {
      method: "POST",
      body,
      signal,
    });
    return assertCrmObjectData<CrmContactRecord>(res, endpoint, isCrmContactRow);
  },

  async updateContact(
    contactId: number,
    payload: CrmContactUpdateRequest,
    signal?: AbortSignal
  ): Promise<CrmContactRecord> {
    const body: Record<string, unknown> = {};
    if (payload.full_name !== undefined && payload.full_name.trim()) {
      body.full_name = payload.full_name.trim();
    }
    if (payload.email !== undefined && payload.email.trim()) {
      body.email = payload.email.trim();
    }
    if (payload.phone !== undefined) {
      body.phone = payload.phone.trim();
    }
    if (payload.job_title !== undefined) {
      body.job_title = payload.job_title.trim();
    }
    if (payload.is_primary !== undefined) {
      body.is_primary = payload.is_primary;
    }

    const endpoint = `/crm/contacts/${encodeURIComponent(String(contactId))}`;
    const res = await apiRequest<SingleEnvelope<CrmContactRecord>>(endpoint, {
      method: "PATCH",
      body,
      signal,
    });
    return assertCrmObjectData<CrmContactRecord>(res, endpoint, isCrmContactRow);
  },

  async createLead(
    payload: CrmLeadCreateRequest,
    signal?: AbortSignal
  ): Promise<CrmLeadDetail> {
    const body: Record<string, unknown> = {
      title: payload.title.trim(),
      account_id: payload.account_id,
      source_code: payload.source_code,
    };
    if (typeof payload.primary_contact_id === "number" && payload.primary_contact_id > 0) {
      body.primary_contact_id = payload.primary_contact_id;
    }
    if (payload.source_detail?.trim()) body.source_detail = payload.source_detail.trim();
    if (typeof payload.lead_owner_employee_id === "number" && payload.lead_owner_employee_id > 0) {
      body.lead_owner_employee_id = payload.lead_owner_employee_id;
    }
    if (typeof payload.estimated_value === "number" && Number.isFinite(payload.estimated_value)) {
      body.estimated_value = payload.estimated_value;
    }
    if (payload.budget_range_hint?.trim()) {
      body.budget_range_hint = payload.budget_range_hint.trim();
    }

    const res = await apiRequest<SingleEnvelope<CrmLeadDetail>>("/crm/leads", {
      method: "POST",
      body,
      signal,
    });
    return assertCrmObjectData<CrmLeadDetail>(res, "/crm/leads", isCrmLeadRow);
  },

  async updateLead(
    leadId: number,
    payload: CrmLeadUpdateRequest,
    signal?: AbortSignal
  ): Promise<CrmLeadDetail> {
    const body: Record<string, unknown> = {};
    if (payload.title !== undefined && payload.title.trim()) {
      body.title = payload.title.trim();
    }
    if (typeof payload.estimated_value === "number" && Number.isFinite(payload.estimated_value)) {
      body.estimated_value = payload.estimated_value;
    }
    if (payload.budget_range_hint !== undefined) {
      body.budget_range_hint = payload.budget_range_hint.trim() || null;
    }

    const endpoint = `/crm/leads/${encodeURIComponent(String(leadId))}`;
    const res = await apiRequest<SingleEnvelope<CrmLeadDetail>>(endpoint, {
      method: "PATCH",
      body,
      signal,
    });
    return assertCrmObjectData<CrmLeadDetail>(res, endpoint, isCrmLeadRow);
  },
};
