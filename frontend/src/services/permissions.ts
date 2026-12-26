import {
  CANONICAL_PERMISSIONS,
  CANONICAL_ROLES,
  type AuthUser,
  type InternalModuleKey,
  type ModuleAccessRule,
  type PermissionCode,
  type UserRole,
} from "../types/auth";

const CANONICAL_ROLE_SET: ReadonlySet<string> = new Set(CANONICAL_ROLES);
const CANONICAL_PERMISSION_SET: ReadonlySet<string> = new Set(CANONICAL_PERMISSIONS);

export function isCanonicalRole(value: unknown): value is UserRole {
  return typeof value === "string" && CANONICAL_ROLE_SET.has(value);
}

export function isKnownPermissionCode(value: unknown): value is PermissionCode {
  return typeof value === "string" && CANONICAL_PERMISSION_SET.has(value);
}

/**
 * Explicit normalization boundary for backend `CurrentUserResponse` payloads.
 * - Fails closed (`null`) if identity, canonical role, or active flag is missing/invalid.
 * - Keeps strictly recognized backend permission codes (deduplicated, sorted).
 * - Missing or malformed `permissions` normalizes to `[]` (zero elevated access).
 */
export function normalizeAuthUser(raw: unknown): AuthUser | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    return null;
  }

  const record = raw as Record<string, unknown>;
  const id = record.id;
  const email = record.email;
  const fullName = record.full_name;
  const roleCode = record.role_code;
  const isActive = record.is_active;

  if (
    typeof id !== "number" ||
    !Number.isInteger(id) ||
    id <= 0 ||
    typeof email !== "string" ||
    email.trim().length === 0 ||
    typeof fullName !== "string" ||
    fullName.trim().length === 0 ||
    !isCanonicalRole(roleCode) ||
    isActive !== true
  ) {
    return null;
  }

  const rawPermissions = Array.isArray(record.permissions) ? record.permissions : [];
  const validPermissions = Array.from(
    new Set(rawPermissions.filter((perm): perm is PermissionCode => isKnownPermissionCode(perm)))
  ).sort();

  const roleName =
    typeof record.role_name === "string" && record.role_name.trim().length > 0
      ? record.role_name.trim()
      : roleCode;

  const phone =
    typeof record.phone === "string" && record.phone.trim().length > 0
      ? record.phone.trim()
      : null;

  const employeeId =
    typeof record.employee_id === "number" &&
    Number.isInteger(record.employee_id) &&
    record.employee_id > 0
      ? record.employee_id
      : null;

  const employeeCode =
    typeof record.employee_code === "string" && record.employee_code.trim().length > 0
      ? record.employee_code.trim()
      : null;

  const lastLoginAt =
    typeof record.last_login_at === "string" && record.last_login_at.trim().length > 0
      ? record.last_login_at.trim()
      : null;

  return Object.freeze({
    id,
    email: email.trim(),
    full_name: fullName.trim(),
    phone,
    role_code: roleCode,
    role_name: roleName,
    is_active: true,
    employee_id: employeeId,
    employee_code: employeeCode,
    permissions: Object.freeze(validPermissions),
    last_login_at: lastLoginAt,
  });
}

/**
 * Authoritative frontend permission predicate.
 * - Fails closed when user or permission data is missing, inactive, or unknown.
 * - NEVER grants automatic bypass for `ADMIN` or any role label.
 * - Backend `require_permissions()` remains the sole security authority.
 */
export function hasPermission(user: AuthUser | null, permissionCode: string): boolean {
  if (!user || !user.is_active || !Array.isArray(user.permissions)) {
    return false;
  }
  if (!isKnownPermissionCode(permissionCode)) {
    return false;
  }
  return user.permissions.includes(permissionCode);
}

/**
 * Returns true only if the authenticated user explicitly holds at least one listed permission.
 * Empty permission lists fail closed (`false`).
 */
export function hasAnyPermission(
  user: AuthUser | null,
  permissionCodes: readonly PermissionCode[]
): boolean {
  if (!user || !user.is_active || permissionCodes.length === 0) {
    return false;
  }
  return permissionCodes.some((code) => hasPermission(user, code));
}

/**
 * Returns true only if the authenticated user explicitly holds every listed permission.
 * Empty permission lists fail closed (`false`).
 */
export function hasAllPermissions(
  user: AuthUser | null,
  permissionCodes: readonly PermissionCode[]
): boolean {
  if (!user || !user.is_active || permissionCodes.length === 0) {
    return false;
  }
  return permissionCodes.every((code) => hasPermission(user, code));
}

/**
 * Permission-driven entry rules for the 6 Internal Business Platform modules.
 * Grounded directly in `backend/scripts/seed_canonical_catalogs.py` and
 * `backend/app/api/v1/endpoints/*.py`:
 * - `crm`: read permissions for CRM accounts/leads (excludes MARKETING_ANALYST).
 * - `analytics`: campaign analytics, anonymous funnel, or dataset import (includes SALES_MANAGER when granted).
 * - `ml` & `decision-support`: `ml:model:execute` (includes ADMIN, SALES_MANAGER, MARKETING_ANALYST when granted).
 * - `admin`: explicit IAM/Global-Audit/Privacy management permissions (excludes SALES_MANAGER who only has `iam:employee:read`/`iam:role:read` for CRM dropdowns).
 * - `dashboard`: requires at least one valid operational permission across MIP domains (fails closed if `permissions` is empty).
 */
export const MODULE_ACCESS_RULES: Readonly<Record<InternalModuleKey, ModuleAccessRule>> = {
  dashboard: {
    anyOf: [
      "crm:account:read_all",
      "crm:account:read_owned",
      "crm:lead:read_all",
      "crm:lead:read_owned",
      "analytics:campaign:read",
      "analytics:funnel:read_anonymous",
      "ml:model:execute",
      "iam:user:manage",
      "audit:log:read_all",
    ],
    summary: "Yêu cầu ít nhất một quyền nghiệp vụ hợp lệ từ Backend (CRM, Analytics, ML hoặc IAM/Audit).",
  },
  crm: {
    anyOf: [
      "crm:account:read_all",
      "crm:account:read_owned",
      "crm:account:read_shared_masked",
      "crm:lead:read_all",
      "crm:lead:read_owned",
    ],
    summary: "Yêu cầu ít nhất một quyền đọc CRM (`crm:account:read_*` hoặc `crm:lead:read_*`). Không cấp cho MARKETING_ANALYST.",
  },
  analytics: {
    anyOf: [
      "analytics:campaign:read",
      "analytics:funnel:read_anonymous",
      "analytics:dataset:import",
    ],
    summary: "Yêu cầu quyền Marketing Analytics (`analytics:campaign:read`, `analytics:funnel:read_anonymous` hoặc `analytics:dataset:import`).",
  },
  ml: {
    allOf: ["ml:model:execute"],
    summary: "Yêu cầu quyền thực thi mô hình ML (`ml:model:execute`).",
  },
  "decision-support": {
    allOf: ["ml:model:execute"],
    summary: "Yêu cầu quyền mô phỏng & hỗ trợ quyết định (`ml:model:execute`).",
  },
  admin: {
    anyOf: [
      "iam:user:manage",
      "iam:employee:manage",
      "audit:log:read_all",
      "privacy:contact:anonymize",
    ],
    summary: "Yêu cầu quyền quản trị hệ thống (`iam:user:manage`, `iam:employee:manage`, `audit:log:read_all` hoặc `privacy:contact:anonymize`).",
  },
};

export function evaluateModuleAccessRule(
  user: AuthUser | null,
  rule: ModuleAccessRule
): boolean {
  if (!user || !user.is_active) {
    return false;
  }
  const hasAnySpec = Boolean(rule.anyOf && rule.anyOf.length > 0);
  const hasAllSpec = Boolean(rule.allOf && rule.allOf.length > 0);

  if (!hasAnySpec && !hasAllSpec) {
    return false;
  }
  if (hasAllSpec && rule.allOf && !hasAllPermissions(user, rule.allOf)) {
    return false;
  }
  if (hasAnySpec && rule.anyOf && !hasAnyPermission(user, rule.anyOf)) {
    return false;
  }
  return true;
}

export function canAccessInternalModule(
  user: AuthUser | null,
  moduleKey: InternalModuleKey
): boolean {
  const rule = MODULE_ACCESS_RULES[moduleKey];
  if (!rule) return false;
  return evaluateModuleAccessRule(user, rule);
}

export function getModuleRequiredPermissions(moduleKey: InternalModuleKey): readonly PermissionCode[] {
  const rule = MODULE_ACCESS_RULES[moduleKey];
  if (!rule) return [];
  return [...(rule.allOf ?? []), ...(rule.anyOf ?? [])];
}

/**
 * Granular capability permission references for future phases (3C–3H).
 * Preserves separation between read, write, assign, pipeline transitions, dataset import,
 * and ADMIN emergency override (never collapsed into a single module flag).
 */
export const CAPABILITY_PERMISSIONS = {
  crmAccountReadAll: "crm:account:read_all",
  crmAccountReadOwned: "crm:account:read_owned",
  crmAccountReadSharedMasked: "crm:account:read_shared_masked",
  crmAccountWrite: "crm:account:write",
  crmAccountAssign: "crm:account:assign",
  crmLeadReadAll: "crm:lead:read_all",
  crmLeadReadOwned: "crm:lead:read_owned",
  crmLeadWriteOwned: "crm:lead:write_owned",
  crmLeadWriteAll: "crm:lead:write_all",
  crmLeadAssign: "crm:lead:assign",
  crmPipelineTransitionStandard: "crm:pipeline:transition_standard",
  crmPipelineTransitionFastTrack: "crm:pipeline:transition_fast_track",
  crmPipelineReopenTerminal: "crm:pipeline:reopen_terminal",
  crmActivityManageOwned: "crm:activity:manage_owned",
  crmActivityManageAll: "crm:activity:manage_all",
  crmAdminEmergencyOverride: "crm:admin:emergency_override",
  crmAuditRead: "audit:log:read_crm",
  analyticsCampaignRead: "analytics:campaign:read",
  analyticsDatasetImport: "analytics:dataset:import",
  analyticsFunnelAnonymousRead: "analytics:funnel:read_anonymous",
  mlModelExecute: "ml:model:execute",
  adminUserManage: "iam:user:manage",
  adminEmployeeManage: "iam:employee:manage",
  adminEmployeeRead: "iam:employee:read",
  adminRoleRead: "iam:role:read",
  adminAuditReadAll: "audit:log:read_all",
  adminPrivacyAnonymize: "privacy:contact:anonymize",
} as const satisfies Record<string, PermissionCode>;

