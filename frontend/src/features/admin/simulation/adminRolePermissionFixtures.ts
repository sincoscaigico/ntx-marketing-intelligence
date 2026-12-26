import type { AdminPermissionRecord, AdminRoleRecord } from "../../../types/admin";

/**
 * Canonical Role & Permission Catalog Fixtures for Offline Simulation.
 *
 * Transcribed verbatim from authoritative backend source:
 * - `backend/scripts/seed_canonical_catalogs.py` (`CANONICAL_ROLE_CATALOG`,
 *   `CANONICAL_PERMISSION_CATALOG`, `ROLE_PERMISSION_MATRIX`)
 * - `backend/app/services/admin_service.py` (`CORE_ADMIN_PROTECTED_PERMISSIONS`,
 *   `list_roles_with_permissions`, `list_permissions`)
 *
 * Guarantees:
 * - Exact 4 canonical roles (`ADMIN`, `SALES_MANAGER`, `SALES_STAFF`, `MARKETING_ANALYST`).
 * - Exact 27 canonical permission identifiers across 6 canonical backend modules
 *   (`ANALYTICS`, `AUDIT`, `CRM`, `IAM`, `ML`, `PRIVACY`), sorted by `module ASC, code ASC`.
 * - Zero invented role codes, zero invented permission codes, zero real PII.
 */

/**
 * Verified canonical backend constraint (`backend/app/services/admin_service.py:69-75`).
 * Backend returns HTTP 409 CONFLICT if any of these codes are removed from `ADMIN`.
 */
export const CORE_ADMIN_PROTECTED_PERMISSIONS: readonly string[] = Object.freeze([
  "audit:log:read_all",
  "iam:role:read",
  "iam:user:manage",
]);

/**
 * Frontend-only simulation safeguard list (NOT an additional backend HTTP 409 constraint).
 * Used strictly to surface high-risk privilege escalation / critical-access warnings
 * in Before/After previews and confirmation dialogs.
 */
export const FRONTEND_SIMULATION_HIGH_RISK_PERMISSIONS: readonly string[] = Object.freeze([
  "audit:log:read_all",
  "crm:admin:emergency_override",
  "iam:employee:manage",
  "iam:user:manage",
  "privacy:contact:anonymize",
]);

const INITIAL_CANONICAL_ROLES: readonly AdminRoleRecord[] = [
  {
    id: 1,
    code: "ADMIN",
    display_name: "System & Operations Administrator",
    description:
      "Manages users, employees, roles, permissions, dataset imports, privacy anonymization, and global audit logs. Read-only CRM audit access with explicit emergency override.",
    is_system_role: true,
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
  {
    id: 2,
    code: "SALES_MANAGER",
    display_name: "Sales Manager",
    description:
      "Business owner of CRM workspace. Manages all accounts, contacts, and leads; assigns Account Owners and Lead Owners independently; manages 8-stage pipeline including reopening closed leads.",
    is_system_role: true,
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
  {
    id: 3,
    code: "SALES_STAFF",
    display_name: "Sales Staff (Account Executive)",
    description:
      "Manages assigned accounts and leads; views non-owned shared customers in 2-tier masked directory mode.",
    is_system_role: true,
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
  {
    id: 4,
    code: "MARKETING_ANALYST",
    display_name: "NTX Analytics Analyst",
    description:
      "Executes campaign KPI analytics, breakdowns, timeline, EDA, K-Means campaign segmentation, ML forecasting, What-If simulations, and anonymous funnel summaries. Zero CRM PII access.",
    is_system_role: true,
    permissions: [
      "analytics:campaign:read",
      "analytics:dataset:import",
      "analytics:funnel:read_anonymous",
      "ml:model:execute",
    ],
  },
];

const CANONICAL_PERMISSION_SEED_RAW: readonly Omit<AdminPermissionRecord, "id">[] = [
  { code: "iam:user:manage", module: "IAM", description: "Create, update, lock/unlock internal users and revoke tokens" },
  { code: "iam:employee:manage", module: "IAM", description: "Create and update employee profiles" },
  { code: "iam:employee:read", module: "IAM", description: "View internal employee directory for assignment" },
  { code: "iam:role:read", module: "IAM", description: "View roles and permissions catalog" },
  { code: "audit:log:read_all", module: "AUDIT", description: "View global system and security audit logs" },
  { code: "audit:log:read_crm", module: "AUDIT", description: "View CRM-scoped operational audit logs" },
  { code: "privacy:contact:anonymize", module: "PRIVACY", description: "Execute GDPR/privacy contact PII anonymization" },
  { code: "crm:account:read_all", module: "CRM", description: "View full PII and history for all CRM accounts" },
  { code: "crm:account:read_owned", module: "CRM", description: "View full PII and history for owned CRM accounts" },
  { code: "crm:account:read_shared_masked", module: "CRM", description: "View 2-tier masked summary for non-owned shared accounts" },
  { code: "crm:account:write", module: "CRM", description: "Create and update permitted CRM accounts and contacts" },
  { code: "crm:account:assign", module: "CRM", description: "Assign and reassign Account Owner independently" },
  { code: "crm:lead:read_all", module: "CRM", description: "View all leads across the sales team" },
  { code: "crm:lead:read_owned", module: "CRM", description: "View leads owned by the current employee" },
  { code: "crm:lead:write_owned", module: "CRM", description: "Create leads and update leads owned by the current employee" },
  { code: "crm:lead:write_all", module: "CRM", description: "Create and update any lead across the sales team" },
  { code: "crm:lead:assign", module: "CRM", description: "Assign and reassign Lead Owner independently" },
  { code: "crm:pipeline:transition_standard", module: "CRM", description: "Transition owned active leads through standard non-terminal stages" },
  { code: "crm:pipeline:transition_fast_track", module: "CRM", description: "Fast-track intermediate active pipeline stages with mandatory note" },
  { code: "crm:pipeline:reopen_terminal", module: "CRM", description: "Reopen WON or LOST leads with mandatory reopen_reason" },
  { code: "crm:activity:manage_owned", module: "CRM", description: "Manage customer needs, interactions, follow-ups, and appointments on owned leads" },
  { code: "crm:activity:manage_all", module: "CRM", description: "Manage customer needs, interactions, follow-ups, and appointments across team" },
  { code: "crm:admin:emergency_override", module: "CRM", description: "Execute emergency CRM override with mandatory override_reason and audit flag" },
  { code: "analytics:campaign:read", module: "ANALYTICS", description: "View campaign KPIs, breakdowns, timeline, EDA, and K-Means campaign segmentation" },
  { code: "analytics:dataset:import", module: "ANALYTICS", description: "Import and validate empirical campaign datasets" },
  { code: "analytics:funnel:read_anonymous", module: "ANALYTICS", description: "View aggregate anonymous lead funnel counts with zero PII" },
  { code: "ml:model:execute", module: "ML", description: "Run NTX Predictive Lab campaign predictions, What-If simulations, and NTX Decision Hub evaluations" },
];

const INITIAL_CANONICAL_PERMISSIONS: readonly AdminPermissionRecord[] = CANONICAL_PERMISSION_SEED_RAW.map(
  (entry, idx) => ({
    id: idx + 1,
    code: entry.code,
    module: entry.module,
    description: entry.description,
  })
).sort((a, b) => {
  const modCmp = a.module.localeCompare(b.module);
  return modCmp !== 0 ? modCmp : a.code.localeCompare(b.code);
});

export function cloneAdminRoleRecord(role: AdminRoleRecord): AdminRoleRecord {
  return {
    ...role,
    permissions: [...role.permissions].sort(),
  };
}

export function cloneAdminPermissionRecord(perm: AdminPermissionRecord): AdminPermissionRecord {
  return { ...perm };
}

export function createInitialCanonicalRoles(): AdminRoleRecord[] {
  return INITIAL_CANONICAL_ROLES.map(cloneAdminRoleRecord);
}

export function createCanonicalPermissionCatalog(): AdminPermissionRecord[] {
  return INITIAL_CANONICAL_PERMISSIONS.map(cloneAdminPermissionRecord);
}
