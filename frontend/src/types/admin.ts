import type { UserRole } from "./auth";

/**
 * Strict Read-Only TypeScript Contracts for Admin & IAM Workspace.
 *
 * Verified directly against:
 * - `backend/app/api/v1/endpoints/admin.py` (6 canonical GET routes)
 * - `backend/app/services/admin_service.py` (`_serialize_user_admin`, `_serialize_employee`,
 *   `list_roles_with_permissions`, `list_permissions`)
 * - `backend/app/services/audit_service.py` (`AuditService.serialize`, `AuditService.list_logs`)
 * - `backend/scripts/seed_canonical_catalogs.py` (4 canonical roles, 27 canonical permissions)
 *
 * Strictly Read-Only (`GET` ONLY):
 * - GET /api/v1/admin/users
 * - GET /api/v1/admin/users/{user_id}
 * - GET /api/v1/admin/employees
 * - GET /api/v1/admin/roles
 * - GET /api/v1/admin/permissions
 * - GET /api/v1/admin/audit-logs
 */

// 1. Users Directory & Detail (`GET /api/v1/admin/users`, `/users/{user_id}`)

export interface AdminUserRecord {
  readonly id: number;
  readonly email: string;
  readonly full_name: string;
  readonly phone: string | null;
  readonly role_id: number;
  readonly role_code: UserRole;
  readonly role_name: string;
  readonly is_active: boolean;
  readonly is_locked: boolean;
  readonly failed_login_attempts: number;
  readonly locked_until: string | null;
  readonly last_login_at: string | null;
  readonly employee_id: number | null;
  readonly employee_code: string | null;
  readonly permissions: readonly string[];
  readonly created_at: string | null;
  readonly updated_at: string | null;
}

export interface AdminUsersQueryParams {
  readonly role_code?: UserRole | "";
  readonly is_active?: boolean | null;
  readonly search?: string;
}

export interface AdminUsersListResponse {
  readonly success: true;
  readonly data: readonly AdminUserRecord[];
}

export interface AdminUserDetailResponse {
  readonly success: true;
  readonly data: AdminUserRecord;
}

// 2. Employees Directory (`GET /api/v1/admin/employees`)

export interface AdminEmployeeRecord {
  readonly id: number;
  readonly user_id: number;
  readonly employee_code: string;
  readonly full_name: string;
  readonly email: string | null;
  readonly role_code: UserRole | null;
  readonly department: string;
  readonly job_title: string;
  readonly phone: string | null;
  readonly max_active_leads: number;
  readonly is_available: boolean;
  readonly is_active: boolean;
  readonly created_at: string | null;
}

export interface AdminEmployeesListResponse {
  readonly success: true;
  readonly data: readonly AdminEmployeeRecord[];
}

// 3. Roles & Permissions Catalog (`GET /api/v1/admin/roles`, `/permissions`)

export interface AdminRoleRecord {
  readonly id: number;
  readonly code: UserRole;
  readonly display_name: string;
  readonly description: string | null;
  readonly is_system_role: boolean;
  readonly permissions: readonly string[];
}

export interface AdminPermissionRecord {
  readonly id: number;
  readonly code: string;
  readonly module: string;
  readonly description: string | null;
}

export interface AdminRolesListResponse {
  readonly success: true;
  readonly data: readonly AdminRoleRecord[];
}

export interface AdminPermissionsListResponse {
  readonly success: true;
  readonly data: readonly AdminPermissionRecord[];
}

// 4. Audit Logs Ledger (`GET /api/v1/admin/audit-logs`)

export const ADMIN_AUDIT_LOG_SCOPES = ["ALL", "CRM_ONLY"] as const;
export type AdminAuditLogScope = (typeof ADMIN_AUDIT_LOG_SCOPES)[number];

/**
 * Exact-case entity_type names verified against `backend/app/services/audit_service.py`
 * and `backend/app/services/admin_service.py`.
 * Backend filters `AuditLog.entity_type == entity_type.strip()` case-sensitively.
 */
export const KNOWN_AUDIT_ENTITY_TYPES = [
  "User",
  "Employee",
  "Role",
  "Lead",
  "CrmAccount",
  "Contact",
  "ContactInquiry",
  "ConsultationRequest",
  "CustomerNeed",
  "AccountAssignment",
  "LeadAssignment",
  "StatusHistory",
  "Interaction",
  "FollowUp",
  "Appointment",
  "Endpoint",
  "DatasetImport",
] as const;

export const AUDIT_LOGS_DEFAULT_LIMIT = 50;
export const AUDIT_LOGS_MIN_LIMIT = 1;
export const AUDIT_LOGS_MAX_LIMIT = 200;

export interface AdminAuditLogRecord {
  readonly id: number;
  readonly actor_user_id: number | null;
  readonly actor_role: string;
  readonly action: string;
  readonly entity_type: string;
  readonly entity_id: string;
  readonly previous_value: Readonly<Record<string, unknown>> | null;
  readonly new_value: Readonly<Record<string, unknown>> | null;
  readonly is_admin_override: boolean;
  readonly override_reason: string | null;
  readonly ip_address: string | null;
  readonly user_agent: string | null;
  readonly created_at: string | null;
}

export interface AdminAuditLogsQueryParams {
  readonly action?: string;
  readonly entity_type?: string;
  readonly actor_user_id?: number | null;
  readonly is_admin_override?: boolean | null;
  readonly limit?: number;
  readonly offset?: number;
}

export interface AdminAuditLogsResponse {
  readonly success: true;
  readonly scope: AdminAuditLogScope;
  readonly data: readonly AdminAuditLogRecord[];
}

// 5. Offline Admin User Lifecycle Simulation Contracts
//    (In-Memory Simulation Only — Zero Live Backend Writes)

export type AdminUserLifecycleAction =
  | "USER_CREATED"
  | "USER_UPDATED"
  | "USER_ROLE_CHANGED"
  | "USER_ACTIVATED"
  | "USER_DEACTIVATED"
  | "ACCOUNT_UNLOCKED"
  | "PASSWORD_RESET";

export interface AdminSimulationActor {
  readonly id: number;
  readonly email: string;
  readonly role_code: UserRole;
  readonly permissions: readonly string[];
  readonly is_active: boolean;
}

export interface AdminUserCreatePayload {
  readonly email: string;
  readonly password: string;
  readonly full_name: string;
  readonly phone: string | null;
  readonly role_code: UserRole;
  readonly is_active: boolean;
}

export interface AdminUserUpdatePayload {
  readonly full_name?: string;
  readonly phone?: string | null;
}

export interface AdminUserRoleChangePayload {
  readonly role_code: UserRole;
}

export interface AdminPasswordResetPayload {
  readonly new_password: string;
}

export interface AdminUserSimulationMutationResponse {
  readonly success: true;
  readonly simulated: true;
  readonly audit_action: AdminUserLifecycleAction;
  readonly message: string;
  readonly data: AdminUserRecord;
  readonly warnings: readonly string[];
}

export interface AdminPasswordResetSimulationResponse {
  readonly success: true;
  readonly simulated: true;
  readonly audit_action: "PASSWORD_RESET";
  readonly user_id: number;
  readonly message: string;
  /**
   * Informational flag only: indicates that a real backend reset-password operation
   * would revoke active sessions. No session registry exists in this offline simulator
   * and no sessions are actually revoked.
   */
  readonly would_revoke_sessions: true;
  readonly warnings: readonly string[];
}

// 6. Offline Admin Employee Management Simulation Contracts
//    Matched strictly to `AdminEmployeeCreateRequest` & `AdminEmployeeUpdateRequest`
//    (`backend/app/schemas/iam.py:148-171`, `extra="forbid"`)

export type AdminEmployeeLifecycleAction = "EMPLOYEE_CREATED" | "EMPLOYEE_UPDATED";

export interface AdminEmployeeCreatePayload {
  readonly user_id: number;
  readonly employee_code: string;
  readonly full_name?: string | null;
  readonly department: string;
  readonly job_title: string;
  readonly phone?: string | null;
  readonly max_active_leads: number;
  readonly is_available: boolean;
}

/**
 * Matches `AdminEmployeeUpdateRequest` (`backend/app/schemas/iam.py:161-170`, `extra="forbid"`).
 * Note: `employee_code` and `user_id` are immutable on backend `PATCH /api/v1/admin/employees/{employee_id}`.
 */
export interface AdminEmployeeUpdatePayload {
  readonly full_name?: string;
  readonly department?: string;
  readonly job_title?: string;
  readonly phone?: string | null;
  readonly max_active_leads?: number;
  readonly is_available?: boolean;
  readonly is_active?: boolean;
}

export interface AdminEmployeeDetailResponse {
  readonly success: true;
  readonly data: AdminEmployeeRecord;
}

export interface AdminEmployeeSimulationMutationResponse {
  readonly success: true;
  readonly simulated: true;
  readonly audit_action: AdminEmployeeLifecycleAction;
  readonly message: string;
  readonly data: AdminEmployeeRecord;
  readonly warnings: readonly string[];
}

// 7. Offline Role-Permission Governance Simulation Contracts
//    Matched strictly to `PUT /api/v1/admin/roles/{role_id}/permissions`
//    (`RolePermissionsUpdateRequest`, `backend/app/schemas/iam.py:173-177`, `extra="forbid"`)

export type AdminRolePermissionGovernanceAction = "ROLE_PERMISSION_CHANGED";

export interface AdminRolePermissionsUpdatePayload {
  readonly permission_codes: readonly string[];
}

export interface AdminRolePermissionsDiff {
  readonly role_id: number;
  readonly role_code: UserRole;
  readonly original_permissions: readonly string[];
  readonly next_permissions: readonly string[];
  readonly added_permissions: readonly string[];
  readonly removed_permissions: readonly string[];
  readonly has_changes: boolean;
}

export interface AdminRolePermissionsUpdateResultData {
  readonly id: number;
  readonly code: UserRole;
  readonly display_name: string;
  readonly permissions: readonly string[];
}

export interface AdminRolePermissionsSimulationResponse {
  readonly success: true;
  readonly simulated: true;
  readonly audit_action: AdminRolePermissionGovernanceAction;
  readonly message: string;
  readonly data: AdminRolePermissionsUpdateResultData;
  readonly diff: AdminRolePermissionsDiff;
  readonly warnings: readonly string[];
}
