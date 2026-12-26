import {
  adminEmployeeSimulation,
  type AdminEmployeeSimulator,
} from "./adminEmployeeSimulation";
import {
  adminRolePermissionSimulation,
  type AdminRolePermissionSimulator,
} from "./adminRolePermissionSimulation";
import {
  adminSimulationRoleStore,
  type AdminSimulationRoleStore,
} from "./adminSimulationRoleStore";
import {
  adminUserLifecycleSimulation,
  type AdminUserLifecycleSimulator,
} from "./adminUserLifecycleSimulation";

/**
 * Unified Reset Coordinator for All Offline Admin Simulators (F-03 + Reset/Pending Race Remediation).
 *
 * Dependency level: Level 3 (imports Level 1 store + Level 2 simulators — strictly acyclic DAG).
 * Reset order (synchronous, deterministic & idempotent):
 *   0. Invalidate ALL pending async mutations & clear lock ownership upfront across all 3 simulators
 *      (`userSim`, `empSim`, `roleSim`) before mutating any state.
 *   1. Shared Role-Permission Store (`roleStore.resetAll()`) -> restores canonical 4 roles / 27 permissions.
 *   2. User Lifecycle Simulator (`userSim.resetSimulationState()`) -> restores 5 synthetic users & canonical links.
 *   3. Employee Simulator (`empSim.resetSimulationState(false)`) -> restores 3 synthetic employees matching 1:1 links.
 *   4. Role-Permission Simulator (`roleSim.resetSimulationState(false)`) -> aligns state & ensures clean locks.
 *
 * Guarantees zero stale post-reset mutations and zero dangling `employee.user_id` or `user.employee_id` orphans
 * regardless of which Admin simulation page triggers a full reset.
 */

export interface AdminSimulationCoordinatorDeps {
  readonly roleStore: AdminSimulationRoleStore;
  readonly userSim: AdminUserLifecycleSimulator;
  readonly empSim: AdminEmployeeSimulator;
  readonly roleSim: AdminRolePermissionSimulator;
}

export interface AdminSimulationCoordinator {
  resetAllAdminSimulations: () => void;
}

export function createAdminSimulationCoordinator(
  deps: AdminSimulationCoordinatorDeps
): AdminSimulationCoordinator {
  return {
    resetAllAdminSimulations() {
      // Step 0: Upfront synchronous invalidation of all pending operations across all 3 simulators
      deps.userSim.invalidatePendingMutations();
      deps.empSim.invalidatePendingMutations();
      deps.roleSim.invalidatePendingMutations();

      // Steps 1-4: Deterministic canonical restoration
      deps.roleStore.resetAll();
      deps.userSim.resetSimulationState();
      deps.empSim.resetSimulationState(false);
      deps.roleSim.resetSimulationState(false);
    },
  };
}

const defaultAdminSimulationCoordinator = createAdminSimulationCoordinator({
  roleStore: adminSimulationRoleStore,
  userSim: adminUserLifecycleSimulation,
  empSim: adminEmployeeSimulation,
  roleSim: adminRolePermissionSimulation,
});

/** Single unified entry point for full Admin offline simulation reset across Users, Employees & Roles. */
export function resetAllAdminSimulations(): void {
  defaultAdminSimulationCoordinator.resetAllAdminSimulations();
}
