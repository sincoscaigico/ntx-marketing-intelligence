import type { AdminSimulationActor, AdminUserRecord } from "../../../types/admin";
import type { UserRole } from "../../../types/auth";

/**
 * Strictly Synthetic In-Memory Fixtures for Offline Simulation.
 *
 * Governance guarantees:
 * - Zero real employee, customer, or student PII.
 * - All synthetic emails strictly use the RFC 2606 reserved `.example.invalid` domain.
 * - Role metadata and permission lists mirror `backend/scripts/seed_canonical_catalogs.py`.
 */

export interface CanonicalRoleMetadata {
  readonly id: number;
  readonly code: UserRole;
  readonly display_name: string;
  readonly permissions: readonly string[];
}

export const CANONICAL_ROLE_CATALOG_SIM: Readonly<Record<UserRole, CanonicalRoleMetadata>> = {
  ADMIN: {
    id: 1,
    code: "ADMIN",
    display_name: "System & Operations Administrator",
    permissions: [
      "analytics:campaign:read",
      "analytics:dataset:import",
      "analytics:funnel:read_anonymous",
      "audit:log:read_all",
      "audit:log:read_crm",
      "crm:account:read_all",
      "crm:admin:emergency_override",
      "crm:lead:read_all",
      "iam:employee:manage",
      "iam:employee:read",
      "iam:role:read",
      "iam:user:manage",
      "ml:model:execute",
      "privacy:contact:anonymize",
    ],
  },
  SALES_MANAGER: {
    id: 2,
    code: "SALES_MANAGER",
    display_name: "Sales Manager",
    permissions: [
      "analytics:campaign:read",
      "analytics:funnel:read_anonymous",
      "audit:log:read_crm",
      "crm:account:assign",
      "crm:account:read_all",
      "crm:account:write",
      "crm:activity:manage_all",
      "crm:lead:assign",
      "crm:lead:read_all",
      "crm:lead:write_all",
      "crm:pipeline:reopen_terminal",
      "crm:pipeline:transition_fast_track",
      "crm:pipeline:transition_standard",
      "iam:employee:read",
      "iam:role:read",
      "ml:model:execute",
    ],
  },
  SALES_STAFF: {
    id: 3,
    code: "SALES_STAFF",
    display_name: "Sales Staff (Account Executive)",
    permissions: [
      "crm:account:read_owned",
      "crm:account:read_shared_masked",
      "crm:account:write",
      "crm:activity:manage_owned",
      "crm:lead:read_owned",
      "crm:lead:write_owned",
      "crm:pipeline:transition_standard",
    ],
  },
  MARKETING_ANALYST: {
    id: 4,
    code: "MARKETING_ANALYST",
    display_name: "NTX Analytics Analyst",
    permissions: [
      "analytics:campaign:read",
      "analytics:dataset:import",
      "analytics:funnel:read_anonymous",
      "ml:model:execute",
    ],
  },
};

const INITIAL_SYNTHETIC_USERS: readonly AdminUserRecord[] = [
  {
    id: 1,
    email: "admin.primary@mip-sim.example.invalid",
    full_name: "Synthetic Admin Primary",
    phone: "+84-000-000-101",
    role_id: 1,
    role_code: "ADMIN",
    role_name: CANONICAL_ROLE_CATALOG_SIM.ADMIN.display_name,
    is_active: true,
    is_locked: false,
    failed_login_attempts: 0,
    locked_until: null,
    last_login_at: "2026-12-10T02:00:00+00:00",
    employee_id: 101,
    employee_code: "SIM_EMP_001",
    permissions: CANONICAL_ROLE_CATALOG_SIM.ADMIN.permissions,
    created_at: "2026-11-01T08:00:00+00:00",
    updated_at: "2026-12-10T02:00:00+00:00",
  },
  {
    id: 2,
    email: "admin.backup@mip-sim.example.invalid",
    full_name: "Synthetic Admin Backup",
    phone: null,
    role_id: 1,
    role_code: "ADMIN",
    role_name: CANONICAL_ROLE_CATALOG_SIM.ADMIN.display_name,
    is_active: true,
    is_locked: false,
    failed_login_attempts: 0,
    locked_until: null,
    last_login_at: "2026-12-09T14:30:00+00:00",
    employee_id: null,
    employee_code: null,
    permissions: CANONICAL_ROLE_CATALOG_SIM.ADMIN.permissions,
    created_at: "2026-11-02T08:00:00+00:00",
    updated_at: "2026-12-09T14:30:00+00:00",
  },
  {
    id: 3,
    email: "sales.manager@mip-sim.example.invalid",
    full_name: "Synthetic Sales Manager",
    phone: "+84-000-000-103",
    role_id: 2,
    role_code: "SALES_MANAGER",
    role_name: CANONICAL_ROLE_CATALOG_SIM.SALES_MANAGER.display_name,
    is_active: true,
    is_locked: false,
    failed_login_attempts: 0,
    locked_until: null,
    last_login_at: "2026-12-10T01:15:00+00:00",
    employee_id: 102,
    employee_code: "SIM_EMP_002",
    permissions: CANONICAL_ROLE_CATALOG_SIM.SALES_MANAGER.permissions,
    created_at: "2026-11-03T08:00:00+00:00",
    updated_at: "2026-12-10T01:15:00+00:00",
  },
  {
    id: 4,
    email: "sales.staff.locked@mip-sim.example.invalid",
    full_name: "Synthetic Sales Executive (Locked)",
    phone: "+84-000-000-104",
    role_id: 3,
    role_code: "SALES_STAFF",
    role_name: CANONICAL_ROLE_CATALOG_SIM.SALES_STAFF.display_name,
    is_active: true,
    is_locked: true,
    failed_login_attempts: 5,
    locked_until: "2026-12-10T04:00:00+00:00",
    last_login_at: "2026-12-08T09:00:00+00:00",
    employee_id: 103,
    employee_code: "SIM_EMP_003",
    permissions: CANONICAL_ROLE_CATALOG_SIM.SALES_STAFF.permissions,
    created_at: "2026-11-04T08:00:00+00:00",
    updated_at: "2026-12-10T03:30:00+00:00",
  },
  {
    id: 5,
    email: "analyst.inactive@mip-sim.example.invalid",
    full_name: "Synthetic Marketing Analyst (Inactive)",
    phone: null,
    role_id: 4,
    role_code: "MARKETING_ANALYST",
    role_name: CANONICAL_ROLE_CATALOG_SIM.MARKETING_ANALYST.display_name,
    is_active: false,
    is_locked: true,
    failed_login_attempts: 3,
    locked_until: "2026-12-10T03:45:00+00:00",
    last_login_at: "2026-11-28T10:00:00+00:00",
    employee_id: null,
    employee_code: null,
    permissions: CANONICAL_ROLE_CATALOG_SIM.MARKETING_ANALYST.permissions,
    created_at: "2026-11-05T08:00:00+00:00",
    updated_at: "2026-12-01T10:00:00+00:00",
  },
];

export function cloneAdminUserRecord(record: AdminUserRecord): AdminUserRecord {
  return {
    ...record,
    permissions: [...record.permissions],
  };
}

export function createInitialSyntheticAdminUsers(): AdminUserRecord[] {
  return INITIAL_SYNTHETIC_USERS.map(cloneAdminUserRecord);
}

/**
 * Fixed synthetic actor ID & email matching primary synthetic ADMIN fixture (#1).
 * Strictly decoupled from the real authenticated `AuthContext.user` ID/email so synthetic
 * self-detection never collides with real signed-in identities.
 */
export const SIMULATION_ACTOR_ID: number = INITIAL_SYNTHETIC_USERS[0].id;
export const SIMULATION_ACTOR_EMAIL: string = INITIAL_SYNTHETIC_USERS[0].email;

/**
 * Initial synthetic simulation actor snapshot matching primary synthetic ADMIN fixture (#1).
 * Runtime mutations must resolve current role, permissions, and active status dynamically
 * via `resolveSimulationActorForCapability(canSimulate, currentUsers)`.
 */
export const SIMULATION_ACTOR: AdminSimulationActor = Object.freeze({
  id: INITIAL_SYNTHETIC_USERS[0].id,
  email: INITIAL_SYNTHETIC_USERS[0].email,
  role_code: CANONICAL_ROLE_CATALOG_SIM.ADMIN.code,
  permissions: Object.freeze([...CANONICAL_ROLE_CATALOG_SIM.ADMIN.permissions]),
  is_active: INITIAL_SYNTHETIC_USERS[0].is_active,
});

/**
 * Simulator-state-aware actor resolver.
 * Derives the current synthetic actor strictly from the live synthetic fixture matching
 * `SIMULATION_ACTOR_ID` (#1) ONLY when the real authenticated permission gate
 * (`getAdminCapabilities(user).canSimulateUserLifecycle`) allows simulation.
 *
 * Returns `null` when:
 * - Real capability `canSimulateUserLifecycle` is false.
 * - Synthetic actor fixture is missing.
 * - Synthetic actor fixture is inactive (`is_active === false`).
 *
 * Never reads real authenticated user IDs or emails, and never returns hard-coded initial
 * ADMIN permissions after the synthetic actor fixture has been demoted.
 */
export function resolveSimulationActorForCapability(
  canSimulateUserLifecycle: boolean,
  currentUsers: readonly AdminUserRecord[]
): AdminSimulationActor | null {
  if (!canSimulateUserLifecycle) {
    return null;
  }
  const liveFixture = currentUsers.find((u) => u.id === SIMULATION_ACTOR_ID);
  if (!liveFixture || !liveFixture.is_active) {
    return null;
  }
  return Object.freeze({
    id: liveFixture.id,
    email: liveFixture.email,
    role_code: liveFixture.role_code,
    permissions: Object.freeze([...liveFixture.permissions]),
    is_active: liveFixture.is_active,
  });
}
