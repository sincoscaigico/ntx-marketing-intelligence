import {
  canAccessInternalModule,
  CAPABILITY_PERMISSIONS,
  hasAnyPermission,
  hasPermission,
} from "../../services/permissions";
import type { AuthUser } from "../../types/auth";

/**
 * Pure Permission-Driven Capability Resolver for Admin & IAM Read-Only Workspace.
 *
 * Security invariants:
 * - Reuses `canAccessInternalModule(user, "admin")` (`MODULE_ACCESS_RULES.admin` unchanged).
 * - Blocks SALES_MANAGER, SALES_STAFF, and MARKETING_ANALYST from entering `/internal/admin/*`.
 * - Zero role-name bypasses (even an `ADMIN` missing a permission is denied that resource).
 * - Granular per-resource checks prevent partial-capability users (e.g., holding only
 *   `iam:employee:manage` or only `privacy:contact:anonymize`) from triggering unauthorized API calls.
 * - Explicitly locks `canMutateAdmin = false` (no real backend writes) and `canAnonymizeContacts = false`.
 * - Gates offline User Lifecycle simulation strictly on `iam:user:manage` (`canSimulateUserLifecycle`).
 * - Gates offline Employee Management simulation strictly on `iam:employee:manage` (`canSimulateEmployeeManagement`).
 * - Gates offline Role-Permission Governance simulation strictly on `iam:role:read` + `iam:user:manage`
 *   (matching `GET /api/v1/admin/roles`, `GET /api/v1/admin/permissions`, and `PUT /api/v1/admin/roles/{role_id}/permissions`).
 */
export interface AdminCapabilities {
  readonly canEnterAdmin: boolean;
  readonly canReadUsers: boolean;
  readonly canReadEmployees: boolean;
  readonly canReadRolesAndPermissions: boolean;
  readonly canReadAuditLogs: boolean;
  readonly hasGlobalAuditScope: boolean;
  readonly canSimulateUserLifecycle: boolean;
  readonly canSimulateEmployeeManagement: boolean;
  readonly canSimulateRolePermissionGovernance: boolean;
  readonly canMutateAdmin: false;
  readonly canAnonymizeContacts: false;
}

export function getAdminCapabilities(user: AuthUser | null): AdminCapabilities {
  const canEnterAdmin = canAccessInternalModule(user, "admin");
  if (!canEnterAdmin) {
    return {
      canEnterAdmin: false,
      canReadUsers: false,
      canReadEmployees: false,
      canReadRolesAndPermissions: false,
      canReadAuditLogs: false,
      hasGlobalAuditScope: false,
      canSimulateUserLifecycle: false,
      canSimulateEmployeeManagement: false,
      canSimulateRolePermissionGovernance: false,
      canMutateAdmin: false,
      canAnonymizeContacts: false,
    };
  }

  const canReadAuditLogs = hasAnyPermission(user, [
    CAPABILITY_PERMISSIONS.adminAuditReadAll,
    CAPABILITY_PERMISSIONS.crmAuditRead,
  ]);
  const hasUserManage = hasPermission(user, CAPABILITY_PERMISSIONS.adminUserManage);
  const hasEmployeeManage = hasPermission(user, CAPABILITY_PERMISSIONS.adminEmployeeManage);
  const hasRoleRead = hasPermission(user, CAPABILITY_PERMISSIONS.adminRoleRead);

  return {
    canEnterAdmin: true,
    canReadUsers: hasUserManage,
    canReadEmployees: hasPermission(user, CAPABILITY_PERMISSIONS.adminEmployeeRead),
    canReadRolesAndPermissions: hasRoleRead,
    canReadAuditLogs,
    hasGlobalAuditScope:
      canReadAuditLogs && hasPermission(user, CAPABILITY_PERMISSIONS.adminAuditReadAll),
    canSimulateUserLifecycle: hasUserManage,
    canSimulateEmployeeManagement: hasEmployeeManage,
    canSimulateRolePermissionGovernance: hasRoleRead && hasUserManage,
    canMutateAdmin: false,
    canAnonymizeContacts: false,
  };
}
