import type { AdminEmployeeRecord } from "../../../types/admin";

/**
 * Strictly Synthetic In-Memory Employee Fixtures for Offline Simulation.
 *
 * Governance guarantees:
 * - Zero real employee, customer, or student PII.
 * - Matches initial linked synthetic Users (#1 -> #101, #3 -> #102, #4 -> #103) 1-to-1.
 * - Synthetic Users #2 (active, ADMIN) and #5 (inactive, MARKETING_ANALYST) start unlinked
 *   so Create Employee workflows can be demonstrated cleanly offline.
 */

const INITIAL_SYNTHETIC_EMPLOYEES: readonly AdminEmployeeRecord[] = [
  {
    id: 101,
    user_id: 1,
    employee_code: "SIM_EMP_001",
    full_name: "Synthetic Admin Primary",
    email: "admin.primary@mip-sim.example.invalid",
    role_code: "ADMIN",
    department: "Platform Operations",
    job_title: "Synthetic Platform Administrator",
    phone: "+84-000-000-101",
    max_active_leads: 10,
    is_available: false,
    is_active: true,
    created_at: "2026-11-01T08:05:00+00:00",
  },
  {
    id: 102,
    user_id: 3,
    employee_code: "SIM_EMP_002",
    full_name: "Synthetic Sales Manager",
    email: "sales.manager@mip-sim.example.invalid",
    role_code: "SALES_MANAGER",
    department: "B2B Sales",
    job_title: "Synthetic Sales Manager",
    phone: "+84-000-000-103",
    max_active_leads: 30,
    is_available: true,
    is_active: true,
    created_at: "2026-11-03T08:10:00+00:00",
  },
  {
    id: 103,
    user_id: 4,
    employee_code: "SIM_EMP_003",
    full_name: "Synthetic Sales Executive (Locked)",
    email: "sales.staff.locked@mip-sim.example.invalid",
    role_code: "SALES_STAFF",
    department: "B2B Sales",
    job_title: "Synthetic Account Executive",
    phone: "+84-000-000-104",
    max_active_leads: 20,
    is_available: true,
    is_active: true,
    created_at: "2026-11-04T08:15:00+00:00",
  },
];

export function cloneAdminEmployeeRecord(record: AdminEmployeeRecord): AdminEmployeeRecord {
  return { ...record };
}

export function createInitialSyntheticAdminEmployees(): AdminEmployeeRecord[] {
  return INITIAL_SYNTHETIC_EMPLOYEES.map(cloneAdminEmployeeRecord);
}
