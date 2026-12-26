import { apiRequest } from "./apiClient";
import { isCanonicalRole } from "./permissions";
import { ApiClientError, type QueryParamValue } from "../types/api";
import {
  ADMIN_AUDIT_LOG_SCOPES,
  AUDIT_LOGS_DEFAULT_LIMIT,
  AUDIT_LOGS_MAX_LIMIT,
  AUDIT_LOGS_MIN_LIMIT,
  type AdminAuditLogRecord,
  type AdminAuditLogScope,
  type AdminAuditLogsQueryParams,
  type AdminAuditLogsResponse,
  type AdminEmployeeRecord,
  type AdminEmployeesListResponse,
  type AdminPermissionRecord,
  type AdminPermissionsListResponse,
  type AdminRoleRecord,
  type AdminRolesListResponse,
  type AdminUserDetailResponse,
  type AdminUserRecord,
  type AdminUsersListResponse,
  type AdminUsersQueryParams,
} from "../types/admin";
import type { UserRole } from "../types/auth";

// Strict Runtime Validation & Defensive Normalization Helpers (Zero `any`)

type UnknownRecord = Readonly<Record<string, unknown>>;

function invalidResponseError(message: string): ApiClientError {
  return new ApiClientError({
    message,
    status: 500,
    code: "INVALID_RESPONSE",
    isTransient: false,
  });
}

function asRecord(value: unknown): UnknownRecord | null {
  if (value !== null && typeof value === "object" && !Array.isArray(value)) {
    return value as UnknownRecord;
  }
  return null;
}

function assertSuccessEnvelope(raw: unknown, endpointLabel: string): UnknownRecord {
  const rec = asRecord(raw);
  if (!rec) {
    throw invalidResponseError(`Phản hồi ${endpointLabel} không đúng định dạng đối tượng JSON.`);
  }
  if (typeof rec.success !== "boolean") {
    throw invalidResponseError(
      `Phản hồi ${endpointLabel} thiếu trường boolean bắt buộc \`success\`.`
    );
  }
  if (rec.success !== true) {
    const detail =
      typeof rec.detail === "string" && rec.detail.trim().length > 0
        ? rec.detail.trim()
        : typeof rec.message === "string" && rec.message.trim().length > 0
          ? rec.message.trim()
          : null;
    throw invalidResponseError(
      detail ?? `Máy chủ trả về \`success: false\` cho ${endpointLabel}.`
    );
  }
  return rec;
}

function requirePositiveInt(value: unknown, fieldPath: string): number {
  if (typeof value !== "number" || !Number.isInteger(value) || value <= 0) {
    throw invalidResponseError(`Trường \`${fieldPath}\` phải là số nguyên dương hợp lệ.`);
  }
  return value;
}

function requireNonNegativeInt(value: unknown, fieldPath: string): number {
  if (typeof value !== "number" || !Number.isInteger(value) || value < 0) {
    throw invalidResponseError(`Trường \`${fieldPath}\` phải là số nguyên không âm hợp lệ.`);
  }
  return value;
}

function requireNullablePositiveInt(value: unknown, fieldPath: string): number | null {
  if (value === null || value === undefined) return null;
  return requirePositiveInt(value, fieldPath);
}

function requireNonEmptyString(value: unknown, fieldPath: string): string {
  if (typeof value !== "string" || value.trim().length === 0) {
    throw invalidResponseError(`Phản hồi API thiếu hoặc rỗng trường bắt buộc \`${fieldPath}\`.`);
  }
  return value.trim();
}

function requireNullableString(value: unknown, fieldPath: string): string | null {
  if (value === null || value === undefined) return null;
  if (typeof value !== "string") {
    throw invalidResponseError(`Trường \`${fieldPath}\` phải là chuỗi hoặc null.`);
  }
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : null;
}

function requireBoolean(value: unknown, fieldPath: string): boolean {
  if (typeof value !== "boolean") {
    throw invalidResponseError(`Trường \`${fieldPath}\` phải là kiểu boolean.`);
  }
  return value;
}

function requireCanonicalRole(value: unknown, fieldPath: string): UserRole {
  if (!isCanonicalRole(value)) {
    throw invalidResponseError(
      `Trường \`${fieldPath}\` chứa mã vai trò không thuộc 4 vai trò chuẩn của hệ thống.`
    );
  }
  return value;
}

function requireNullableCanonicalRole(value: unknown, fieldPath: string): UserRole | null {
  if (value === null || value === undefined) return null;
  return requireCanonicalRole(value, fieldPath);
}

function requirePermissionStringArray(value: unknown, fieldPath: string): readonly string[] {
  if (!Array.isArray(value)) {
    throw invalidResponseError(`Trường \`${fieldPath}\` phải là mảng chuỗi quyền hợp lệ.`);
  }
  const list: string[] = [];
  for (let i = 0; i < value.length; i += 1) {
    const item = value[i];
    if (typeof item !== "string" || item.trim().length === 0) {
      throw invalidResponseError(`Phần tử \`${fieldPath}[${i}]\` phải là mã quyền khác rỗng.`);
    }
    list.push(item.trim());
  }
  return list;
}

function requireNullableJsonObject(
  value: unknown,
  fieldPath: string
): Readonly<Record<string, unknown>> | null {
  if (value === null || value === undefined) return null;
  const rec = asRecord(value);
  if (!rec) {
    throw invalidResponseError(`Trường \`${fieldPath}\` phải là đối tượng JSON hoặc null.`);
  }
  return rec;
}

// Entity Normalizers (Matched Strictly to Backend Serializers)

export function normalizeAdminUserRecord(raw: unknown, prefix = "data"): AdminUserRecord {
  const rec = asRecord(raw);
  if (!rec) {
    throw invalidResponseError(`Bản ghi tài khoản tại \`${prefix}\` không đúng định dạng JSON.`);
  }

  return {
    id: requirePositiveInt(rec.id, `${prefix}.id`),
    email: requireNonEmptyString(rec.email, `${prefix}.email`),
    full_name: requireNonEmptyString(rec.full_name, `${prefix}.full_name`),
    phone: requireNullableString(rec.phone, `${prefix}.phone`),
    role_id: requirePositiveInt(rec.role_id, `${prefix}.role_id`),
    role_code: requireCanonicalRole(rec.role_code, `${prefix}.role_code`),
    role_name: requireNonEmptyString(rec.role_name, `${prefix}.role_name`),
    is_active: requireBoolean(rec.is_active, `${prefix}.is_active`),
    is_locked: requireBoolean(rec.is_locked, `${prefix}.is_locked`),
    failed_login_attempts: requireNonNegativeInt(
      rec.failed_login_attempts,
      `${prefix}.failed_login_attempts`
    ),
    locked_until: requireNullableString(rec.locked_until, `${prefix}.locked_until`),
    last_login_at: requireNullableString(rec.last_login_at, `${prefix}.last_login_at`),
    employee_id: requireNullablePositiveInt(rec.employee_id, `${prefix}.employee_id`),
    employee_code: requireNullableString(rec.employee_code, `${prefix}.employee_code`),
    permissions: requirePermissionStringArray(rec.permissions, `${prefix}.permissions`),
    created_at: requireNullableString(rec.created_at, `${prefix}.created_at`),
    updated_at: requireNullableString(rec.updated_at, `${prefix}.updated_at`),
  };
}

export function normalizeAdminUsersResponse(raw: unknown): AdminUsersListResponse {
  const rec = assertSuccessEnvelope(raw, "Admin Users Directory");
  if (!Array.isArray(rec.data)) {
    throw invalidResponseError("Phản hồi danh sách tài khoản thiếu mảng `data` hợp lệ.");
  }
  const data = rec.data.map((item, idx) => normalizeAdminUserRecord(item, `data[${idx}]`));
  return { success: true, data };
}

export function normalizeAdminUserDetailResponse(raw: unknown): AdminUserDetailResponse {
  const rec = assertSuccessEnvelope(raw, "Admin User Detail");
  return {
    success: true,
    data: normalizeAdminUserRecord(rec.data, "data"),
  };
}

export function normalizeAdminEmployeeRecord(raw: unknown, prefix = "data"): AdminEmployeeRecord {
  const rec = asRecord(raw);
  if (!rec) {
    throw invalidResponseError(`Bản ghi nhân viên tại \`${prefix}\` không đúng định dạng JSON.`);
  }

  return {
    id: requirePositiveInt(rec.id, `${prefix}.id`),
    user_id: requirePositiveInt(rec.user_id, `${prefix}.user_id`),
    employee_code: requireNonEmptyString(rec.employee_code, `${prefix}.employee_code`),
    full_name: requireNonEmptyString(rec.full_name, `${prefix}.full_name`),
    email: requireNullableString(rec.email, `${prefix}.email`),
    role_code: requireNullableCanonicalRole(rec.role_code, `${prefix}.role_code`),
    department: requireNonEmptyString(rec.department, `${prefix}.department`),
    job_title: requireNonEmptyString(rec.job_title, `${prefix}.job_title`),
    phone: requireNullableString(rec.phone, `${prefix}.phone`),
    max_active_leads: requireNonNegativeInt(rec.max_active_leads, `${prefix}.max_active_leads`),
    is_available: requireBoolean(rec.is_available, `${prefix}.is_available`),
    is_active: requireBoolean(rec.is_active, `${prefix}.is_active`),
    created_at: requireNullableString(rec.created_at, `${prefix}.created_at`),
  };
}

export function normalizeAdminEmployeesResponse(raw: unknown): AdminEmployeesListResponse {
  const rec = assertSuccessEnvelope(raw, "Admin Employees Directory");
  if (!Array.isArray(rec.data)) {
    throw invalidResponseError("Phản hồi danh sách nhân viên thiếu mảng `data` hợp lệ.");
  }
  const data = rec.data.map((item, idx) => normalizeAdminEmployeeRecord(item, `data[${idx}]`));
  return { success: true, data };
}

export function normalizeAdminRoleRecord(raw: unknown, prefix = "data"): AdminRoleRecord {
  const rec = asRecord(raw);
  if (!rec) {
    throw invalidResponseError(`Bản ghi vai trò tại \`${prefix}\` không đúng định dạng JSON.`);
  }
  return {
    id: requirePositiveInt(rec.id, `${prefix}.id`),
    code: requireCanonicalRole(rec.code, `${prefix}.code`),
    display_name: requireNonEmptyString(rec.display_name, `${prefix}.display_name`),
    description: requireNullableString(rec.description, `${prefix}.description`),
    is_system_role: requireBoolean(rec.is_system_role, `${prefix}.is_system_role`),
    permissions: requirePermissionStringArray(rec.permissions, `${prefix}.permissions`),
  };
}

export function normalizeAdminRolesResponse(raw: unknown): AdminRolesListResponse {
  const rec = assertSuccessEnvelope(raw, "Admin Roles Catalog");
  if (!Array.isArray(rec.data)) {
    throw invalidResponseError("Phản hồi danh mục vai trò thiếu mảng `data` hợp lệ.");
  }
  const data = rec.data.map((item, idx) => normalizeAdminRoleRecord(item, `data[${idx}]`));
  return { success: true, data };
}

export function normalizeAdminPermissionRecord(
  raw: unknown,
  prefix = "data"
): AdminPermissionRecord {
  const rec = asRecord(raw);
  if (!rec) {
    throw invalidResponseError(`Bản ghi quyền tại \`${prefix}\` không đúng định dạng JSON.`);
  }
  return {
    id: requirePositiveInt(rec.id, `${prefix}.id`),
    code: requireNonEmptyString(rec.code, `${prefix}.code`),
    module: requireNonEmptyString(rec.module, `${prefix}.module`),
    description: requireNullableString(rec.description, `${prefix}.description`),
  };
}

export function normalizeAdminPermissionsResponse(raw: unknown): AdminPermissionsListResponse {
  const rec = assertSuccessEnvelope(raw, "Admin Permissions Catalog");
  if (!Array.isArray(rec.data)) {
    throw invalidResponseError("Phản hồi danh mục quyền thiếu mảng `data` hợp lệ.");
  }
  const data = rec.data.map((item, idx) => normalizeAdminPermissionRecord(item, `data[${idx}]`));
  return { success: true, data };
}

export function normalizeAdminAuditLogRecord(raw: unknown, prefix = "data"): AdminAuditLogRecord {
  const rec = asRecord(raw);
  if (!rec) {
    throw invalidResponseError(`Bản ghi kiểm toán tại \`${prefix}\` không đúng định dạng JSON.`);
  }
  return {
    id: requirePositiveInt(rec.id, `${prefix}.id`),
    actor_user_id: requireNullablePositiveInt(rec.actor_user_id, `${prefix}.actor_user_id`),
    actor_role: requireNonEmptyString(rec.actor_role, `${prefix}.actor_role`),
    action: requireNonEmptyString(rec.action, `${prefix}.action`),
    entity_type: requireNonEmptyString(rec.entity_type, `${prefix}.entity_type`),
    entity_id: requireNonEmptyString(rec.entity_id, `${prefix}.entity_id`),
    previous_value: requireNullableJsonObject(rec.previous_value, `${prefix}.previous_value`),
    new_value: requireNullableJsonObject(rec.new_value, `${prefix}.new_value`),
    is_admin_override: requireBoolean(rec.is_admin_override, `${prefix}.is_admin_override`),
    override_reason: requireNullableString(rec.override_reason, `${prefix}.override_reason`),
    ip_address: requireNullableString(rec.ip_address, `${prefix}.ip_address`),
    user_agent: requireNullableString(rec.user_agent, `${prefix}.user_agent`),
    created_at: requireNullableString(rec.created_at, `${prefix}.created_at`),
  };
}

export function normalizeAdminAuditLogsResponse(raw: unknown): AdminAuditLogsResponse {
  const rec = assertSuccessEnvelope(raw, "Admin Audit Logs");
  const rawScope = typeof rec.scope === "string" ? rec.scope.trim() : "";
  if (!(ADMIN_AUDIT_LOG_SCOPES as readonly string[]).includes(rawScope)) {
    throw invalidResponseError(
      "Phản hồi nhật ký kiểm toán có trường `scope` không hợp lệ (chỉ chấp nhận `ALL` hoặc `CRM_ONLY`)."
    );
  }
  if (!Array.isArray(rec.data)) {
    throw invalidResponseError("Phản hồi nhật ký kiểm toán thiếu mảng `data` hợp lệ.");
  }
  const data = rec.data.map((item, idx) => normalizeAdminAuditLogRecord(item, `data[${idx}]`));
  return {
    success: true,
    scope: rawScope as AdminAuditLogScope,
    data,
  };
}

// Pure Query Builders & Validators

export function buildAdminUsersQueryParams(
  params?: AdminUsersQueryParams
): Record<string, QueryParamValue> {
  const out: Record<string, QueryParamValue> = {};
  if (!params) return out;
  if (params.role_code && params.role_code.trim().length > 0) {
    out.role_code = params.role_code.trim().toUpperCase();
  }
  if (typeof params.is_active === "boolean") {
    out.is_active = params.is_active;
  }
  if (params.search && params.search.trim().length > 0) {
    out.search = params.search.trim();
  }
  return out;
}

export function validateAuditLogsQueryParams(params?: AdminAuditLogsQueryParams): string | null {
  if (!params) return null;
  if (params.limit !== undefined) {
    if (
      typeof params.limit !== "number" ||
      !Number.isInteger(params.limit) ||
      params.limit < AUDIT_LOGS_MIN_LIMIT ||
      params.limit > AUDIT_LOGS_MAX_LIMIT
    ) {
      return `Giới hạn bản ghi mỗi trang (limit) phải là số nguyên từ ${AUDIT_LOGS_MIN_LIMIT} đến ${AUDIT_LOGS_MAX_LIMIT}.`;
    }
  }
  if (params.offset !== undefined) {
    if (
      typeof params.offset !== "number" ||
      !Number.isInteger(params.offset) ||
      params.offset < 0
    ) {
      return "Vị trí phân trang (offset) phải là số nguyên không âm (>= 0).";
    }
  }
  if (params.actor_user_id !== undefined && params.actor_user_id !== null) {
    if (
      typeof params.actor_user_id !== "number" ||
      !Number.isInteger(params.actor_user_id) ||
      params.actor_user_id <= 0
    ) {
      return "Mã tài khoản thực hiện (actor_user_id) phải là số nguyên dương (> 0).";
    }
  }
  return null;
}

/**
 * Serializes audit-log query filters matching `backend/app/api/v1/endpoints/admin.py:338-344`.
 * - `action`: uppercased after trim (backend normalizes with `.strip().upper()`).
 * - `entity_type`: exact case preserved after trim (backend compares case-sensitively!).
 */
export function buildAdminAuditLogsQueryParams(
  params?: AdminAuditLogsQueryParams
): Record<string, QueryParamValue> {
  const limit =
    typeof params?.limit === "number" &&
    Number.isInteger(params.limit) &&
    params.limit >= AUDIT_LOGS_MIN_LIMIT &&
    params.limit <= AUDIT_LOGS_MAX_LIMIT
      ? params.limit
      : AUDIT_LOGS_DEFAULT_LIMIT;
  const offset =
    typeof params?.offset === "number" && Number.isInteger(params.offset) && params.offset >= 0
      ? params.offset
      : 0;

  const out: Record<string, QueryParamValue> = {
    limit,
    offset,
  };

  if (params?.action && params.action.trim().length > 0) {
    out.action = params.action.trim().toUpperCase();
  }
  if (params?.entity_type && params.entity_type.trim().length > 0) {
    out.entity_type = params.entity_type.trim();
  }
  if (
    typeof params?.actor_user_id === "number" &&
    Number.isInteger(params.actor_user_id) &&
    params.actor_user_id > 0
  ) {
    out.actor_user_id = params.actor_user_id;
  }
  if (typeof params?.is_admin_override === "boolean") {
    out.is_admin_override = params.is_admin_override;
  }

  return out;
}

// Centralized Read-Only Admin Service — EXACTLY 6 Canonical GET Endpoints ONLY
// Zero POST / PUT / PATCH / DELETE / Export Methods

export const adminService = {
  /** `GET /api/v1/admin/users` (`iam:user:manage`) */
  async listUsers(
    params?: AdminUsersQueryParams,
    signal?: AbortSignal
  ): Promise<AdminUsersListResponse> {
    const raw = await apiRequest<unknown>("/admin/users", {
      method: "GET",
      params: buildAdminUsersQueryParams(params),
      signal,
    });
    return normalizeAdminUsersResponse(raw);
  },

  /** `GET /api/v1/admin/users/{user_id}` (`iam:user:manage`) */
  async getUserDetail(userId: number, signal?: AbortSignal): Promise<AdminUserDetailResponse> {
    if (!Number.isInteger(userId) || userId <= 0) {
      throw new ApiClientError({
        message: "Mã tài khoản (user_id) phải là số nguyên dương hợp lệ.",
        status: 422,
        code: "VALIDATION_ERROR",
        isTransient: false,
      });
    }
    const raw = await apiRequest<unknown>(`/admin/users/${userId}`, {
      method: "GET",
      signal,
    });
    return normalizeAdminUserDetailResponse(raw);
  },

  /** `GET /api/v1/admin/employees` (`iam:employee:read`) */
  async listEmployees(signal?: AbortSignal): Promise<AdminEmployeesListResponse> {
    const raw = await apiRequest<unknown>("/admin/employees", {
      method: "GET",
      signal,
    });
    return normalizeAdminEmployeesResponse(raw);
  },

  /** `GET /api/v1/admin/roles` (`iam:role:read`) */
  async listRoles(signal?: AbortSignal): Promise<AdminRolesListResponse> {
    const raw = await apiRequest<unknown>("/admin/roles", {
      method: "GET",
      signal,
    });
    return normalizeAdminRolesResponse(raw);
  },

  /** `GET /api/v1/admin/permissions` (`iam:role:read`) */
  async listPermissions(signal?: AbortSignal): Promise<AdminPermissionsListResponse> {
    const raw = await apiRequest<unknown>("/admin/permissions", {
      method: "GET",
      signal,
    });
    return normalizeAdminPermissionsResponse(raw);
  },

  /** `GET /api/v1/admin/audit-logs` (`audit:log:read_all` OR `audit:log:read_crm`) */
  async listAuditLogs(
    params?: AdminAuditLogsQueryParams,
    signal?: AbortSignal
  ): Promise<AdminAuditLogsResponse> {
    const raw = await apiRequest<unknown>("/admin/audit-logs", {
      method: "GET",
      params: buildAdminAuditLogsQueryParams(params),
      signal,
    });
    return normalizeAdminAuditLogsResponse(raw);
  },
};
