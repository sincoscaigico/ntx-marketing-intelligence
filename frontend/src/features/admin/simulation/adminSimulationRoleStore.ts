import type { AdminRoleRecord } from "../../../types/admin";
import type { UserRole } from "../../../types/auth";
import {
  cloneAdminRoleRecord,
  createInitialCanonicalRoles,
} from "./adminRolePermissionFixtures";

/**
 * Shared Single Source of Truth for Offline Admin Role-Permission State (F-02 Remediation).
 *
 * Dependency level: Level 1 (imports ONLY fixtures & types — zero circular imports).
 * Consumed by:
 * - `adminRolePermissionSimulation.ts` (reads & mutates roles)
 * - `adminUserLifecycleSimulation.ts` (reads live role permissions & subscribes to changes)
 * - `adminSimulationCoordinator.ts` (coordinates unified full reset across all 3 simulators)
 *
 * Strictly in-memory offline simulation state; never modifies real AuthContext/JWT state.
 */

export type AdminRoleStoreChangeEvent =
  | {
      readonly kind: "role_updated";
      readonly roleId: number;
      readonly roleCode: UserRole;
      readonly permissions: readonly string[];
    }
  | {
      readonly kind: "reset_all";
      readonly roles: readonly AdminRoleRecord[];
    };

export type AdminRoleStoreListener = (event: AdminRoleStoreChangeEvent) => void;

export interface AdminSimulationRoleStore {
  getRoles: () => readonly AdminRoleRecord[];
  getInitialRoles: () => readonly AdminRoleRecord[];
  getRoleById: (roleId: number) => AdminRoleRecord | null;
  getRoleByCode: (roleCode: UserRole) => AdminRoleRecord | null;
  getPermissionsForRole: (roleCode: UserRole) => readonly string[];
  replaceRolePermissions: (roleId: number, nextPermissions: readonly string[]) => AdminRoleRecord;
  resetRole: (roleId: number) => AdminRoleRecord | null;
  resetAll: () => void;
  subscribe: (listener: AdminRoleStoreListener) => () => void;
}

export function createAdminSimulationRoleStore(
  initialRoles?: readonly AdminRoleRecord[]
): AdminSimulationRoleStore {
  const baselineRoles: readonly AdminRoleRecord[] = initialRoles
    ? initialRoles.map(cloneAdminRoleRecord)
    : createInitialCanonicalRoles();

  let roles: AdminRoleRecord[] = baselineRoles.map(cloneAdminRoleRecord);
  const listeners = new Set<AdminRoleStoreListener>();

  function emit(event: AdminRoleStoreChangeEvent): void {
    for (const listener of listeners) {
      listener(event);
    }
  }

  return {
    getRoles() {
      return roles
        .slice()
        .sort((a, b) => a.id - b.id)
        .map(cloneAdminRoleRecord);
    },

    getInitialRoles() {
      return baselineRoles
        .slice()
        .sort((a, b) => a.id - b.id)
        .map(cloneAdminRoleRecord);
    },

    getRoleById(roleId) {
      const found = roles.find((r) => r.id === roleId);
      return found ? cloneAdminRoleRecord(found) : null;
    },

    getRoleByCode(roleCode) {
      const found = roles.find((r) => r.code === roleCode);
      return found ? cloneAdminRoleRecord(found) : null;
    },

    getPermissionsForRole(roleCode) {
      const found = roles.find((r) => r.code === roleCode);
      return found ? [...found.permissions].sort() : [];
    },

    replaceRolePermissions(roleId, nextPermissions) {
      const idx = roles.findIndex((r) => r.id === roleId);
      if (idx === -1) {
        throw new Error(`Role #${roleId} not found in shared simulation role store.`);
      }
      const current = roles[idx];
      const sorted = Array.from(new Set(nextPermissions)).sort();
      const updated: AdminRoleRecord = {
        ...current,
        permissions: sorted,
      };
      roles = roles.map((r, i) => (i === idx ? updated : r));
      emit({
        kind: "role_updated",
        roleId: updated.id,
        roleCode: updated.code,
        permissions: [...updated.permissions],
      });
      return cloneAdminRoleRecord(updated);
    },

    resetRole(roleId) {
      const baseline = baselineRoles.find((r) => r.id === roleId);
      if (!baseline) return null;
      const restored = cloneAdminRoleRecord(baseline);
      roles = roles.map((r) => (r.id === roleId ? restored : r));
      emit({
        kind: "role_updated",
        roleId: restored.id,
        roleCode: restored.code,
        permissions: [...restored.permissions],
      });
      return cloneAdminRoleRecord(restored);
    },

    resetAll() {
      roles = baselineRoles.map(cloneAdminRoleRecord);
      emit({
        kind: "reset_all",
        roles: roles.map(cloneAdminRoleRecord),
      });
    },

    subscribe(listener) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
}

/** Shared singleton role-permission store powering all three offline Admin simulators. */
export const adminSimulationRoleStore = createAdminSimulationRoleStore();
