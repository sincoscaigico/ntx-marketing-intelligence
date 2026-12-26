import assert from "node:assert/strict";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoFrontend = path.resolve(__dirname, "..", "..", "frontend");
const esbuildEntry = path.join(repoFrontend, "node_modules", "esbuild", "lib", "main.js");
const esbuildMod = await import(pathToFileURL(esbuildEntry).href);
const build = esbuildMod.build ?? esbuildMod.default?.build;

const VIRTUAL_API_CLIENT = `
export const calls = [];
export let nextResponse = null;
export async function apiRequest(endpoint, options = {}) {
  calls.push({ endpoint, method: options.method || "GET", body: options.body });
  return nextResponse;
}
`;

async function loadModule(entryRel) {
  const result = await build({
    entryPoints: [path.join(repoFrontend, "src", entryRel)],
    bundle: true,
    write: false,
    format: "esm",
    platform: "node",
    plugins: [
      {
        name: "mock-api-client",
        setup(b) {
          b.onResolve({ filter: /apiClient/ }, () => ({ path: "mock:apiClient", namespace: "mock" }));
          b.onLoad({ filter: /.*/, namespace: "mock" }, () => ({ contents: VIRTUAL_API_CLIENT, loader: "js" }));
        },
      },
    ],
  });
  const code = result.outputFiles[0].text;
  const dataUrl = "data:text/javascript;base64," + Buffer.from(code, "utf8").toString("base64");
  return import(dataUrl);
}

// 1. Test RBAC matrix in crmAccess.ts
const { getCrmWorkflowCapabilities } = await loadModule("features/crm/crmAccess.ts");
const { normalizeAuthUser } = await loadModule("services/permissions.ts");

const adminUser = normalizeAuthUser({
  id: 1,
  email: "admin@mip.vn",
  full_name: "Admin",
  role_code: "ADMIN",
  role_name: "Admin",
  is_active: true,
  permissions: [
    "crm:account:read_all",
    "crm:lead:read_all",
    "crm:admin:emergency_override",
    "iam:user:manage",
    "iam:employee:read",
  ],
});
const managerUser = normalizeAuthUser({
  id: 2,
  email: "sales.manager@mip.vn",
  full_name: "Manager",
  role_code: "SALES_MANAGER",
  role_name: "Sales Manager",
  is_active: true,
  permissions: [
    "crm:account:read_all",
    "crm:account:write",
    "crm:account:assign",
    "crm:lead:read_all",
    "crm:lead:write_all",
    "crm:lead:assign",
    "crm:pipeline:transition_standard",
    "crm:pipeline:transition_fast_track",
    "crm:pipeline:reopen_terminal",
    "crm:activity:manage_all",
    "iam:employee:read",
  ],
});
const staffUser = normalizeAuthUser({
  id: 3,
  email: "sales1@mip.vn",
  full_name: "Staff",
  role_code: "SALES_STAFF",
  role_name: "Sales Staff",
  is_active: true,
  permissions: [
    "crm:account:read_owned",
    "crm:account:read_shared_masked",
    "crm:account:write",
    "crm:lead:read_owned",
    "crm:lead:write_owned",
    "crm:pipeline:transition_standard",
    "crm:activity:manage_owned",
  ],
});
const analystUser = normalizeAuthUser({
  id: 4,
  email: "analyst@mip.vn",
  full_name: "Analyst",
  role_code: "MARKETING_ANALYST",
  role_name: "Marketing Analyst",
  is_active: true,
  permissions: ["analytics:campaign:read", "ml:model:execute"],
});

const adminCaps = getCrmWorkflowCapabilities(adminUser);
assert.equal(adminCaps.canWriteAccount, false, "ADMIN must not have ordinary account write");
assert.equal(adminCaps.canAssignAccount, false, "ADMIN must not have ordinary account assign");
assert.equal(adminCaps.canWriteLead, false, "ADMIN must not have ordinary lead write");
assert.equal(adminCaps.canAssignLead, false, "ADMIN must not have ordinary lead assign");
assert.equal(adminCaps.isReadOnlyOversight, true);

const mgrCaps = getCrmWorkflowCapabilities(managerUser);
assert.equal(mgrCaps.canWriteAccount, true);
assert.equal(mgrCaps.canAssignAccount, true);
assert.equal(mgrCaps.canWriteLead, true);
assert.equal(mgrCaps.canAssignLead, true);

const staffCaps = getCrmWorkflowCapabilities(staffUser);
assert.equal(staffCaps.canWriteAccount, true);
assert.equal(staffCaps.canAssignAccount, false, "SALES_STAFF cannot assign account");
assert.equal(staffCaps.canWriteLead, true);
assert.equal(staffCaps.canAssignLead, false, "SALES_STAFF cannot assign lead");

const analystCaps = getCrmWorkflowCapabilities(analystUser);
assert.equal(analystCaps.canEnterCrm, false);
assert.equal(analystCaps.canWriteAccount, false);
assert.equal(analystCaps.canWriteLead, false);
console.log("[PASS] RBAC capabilities verified across 4 roles (ADMIN, SALES_MANAGER, SALES_STAFF, MARKETING_ANALYST)");

// 2. Test all 7 crmService write methods against exact backend extra="forbid" schemas
const result = await build({
  stdin: {
    contents: `
      import { crmService } from "./services/crmService.ts";
      import { calls, setResponse } from "mock:apiClient";
      export { crmService, calls, setResponse };
    `,
    resolveDir: path.join(repoFrontend, "src"),
    loader: "ts",
  },
  bundle: true,
  write: false,
  format: "esm",
  platform: "node",
  plugins: [
    {
      name: "mock-api-client-2",
      setup(b) {
        b.onResolve({ filter: /apiClient/ }, () => ({ path: "mock:apiClient", namespace: "mock" }));
        b.onLoad({ filter: /.*/, namespace: "mock" }, () => ({
          contents: `
            export const calls = [];
            let resp = null;
            export function setResponse(r) { resp = r; }
            export async function apiRequest(endpoint, options = {}) {
              calls.push({ endpoint, method: options.method || "GET", body: options.body });
              return resp;
            }
          `,
          loader: "js",
        }));
      },
    },
  ],
});
const svcMod = await import(
  "data:text/javascript;base64," + Buffer.from(result.outputFiles[0].text, "utf8").toString("base64")
);

const sampleAccount = {
  id: 10,
  account_code: "ACC-1010",
  account_name: "Cong ty ABC",
  account_type: "BUSINESS",
  account_owner_employee_id: 2,
  account_owner_name: "Sale 1",
  industry: "F&B",
  website_url: null,
  tax_id: null,
  tax_id_masked: false,
  company_size_hint: "50-100",
  monthly_budget_hint: "$500",
  primary_email: "a@abc.vn",
  primary_phone: "0901234567",
  has_duplicate_warning: false,
  duplicate_warning_notes: null,
  is_anonymized: false,
  is_archived: false,
  archived_at: null,
  created_at: "2026-12-25T00:00:00Z",
  updated_at: "2026-12-25T00:00:00Z",
  access_tier: "FULL",
  contacts: [],
  account_assignments: [],
};

const sampleContact = {
  id: 20,
  account_id: 10,
  full_name: "Nguyen Van A",
  email: "a@abc.vn",
  phone: "0901234567",
  job_title: "CMO",
  is_primary: true,
  is_anonymized: false,
};

const sampleLead = {
  id: 30,
  lead_code: "LEAD-1030",
  title: "Goi Ads Q1",
  account_id: 10,
  primary_contact_id: 20,
  source_id: 1,
  source_code: "DIRECT",
  source_detail: null,
  creation_mode: "SALES_MANUAL",
  utm_source: null,
  utm_medium: null,
  utm_campaign: null,
  utm_content: null,
  utm_term: null,
  referrer_url: null,
  current_stage_code: "NEW_LEAD",
  lead_owner_employee_id: 2,
  lead_owner_name: "Sale 1",
  estimated_value: 5000,
  budget_range_hint: "$300-$500",
  lost_reason: null,
  closed_at: null,
  reopened_count: 0,
  has_duplicate_warning: false,
  duplicate_warning_notes: null,
  is_archived: false,
  archived_at: null,
  created_at: "2026-12-25T00:00:00Z",
  updated_at: "2026-12-25T00:00:00Z",
  customer_need: null,
  interactions: [],
  lead_assignments: [],
};

function assertAllowedKeys(body, allowed, label) {
  for (const k of Object.keys(body)) {
    assert.ok(allowed.includes(k), `${label}: unexpected key '${k}' violates backend extra="forbid"`);
  }
}

svcMod.setResponse({ success: true, data: sampleAccount });
await svcMod.crmService.createAccount({
  account_name: "Cong ty ABC",
  account_type: "BUSINESS",
  industry: "F&B",
  primary_contact_name: "Nguyen Van A",
  primary_contact_email: "a@abc.vn",
});
let last = svcMod.calls.at(-1);
assert.equal(last.method, "POST");
assert.equal(last.endpoint, "/crm/accounts");
assertAllowedKeys(
  last.body,
  [
    "account_name", "account_type", "industry", "website_url", "tax_id",
    "company_size_hint", "monthly_budget_hint", "account_owner_employee_id",
    "primary_contact_name", "primary_contact_email", "primary_contact_phone",
    "primary_contact_job_title",
  ],
  "createAccount"
);

await svcMod.crmService.updateAccount(10, {
  account_name: "Cong ty ABC Moi",
  industry: "Retail",
  company_size_hint: "100+",
  monthly_budget_hint: "$1000",
});
last = svcMod.calls.at(-1);
assert.equal(last.method, "PATCH");
assert.equal(last.endpoint, "/crm/accounts/10");
assertAllowedKeys(
  last.body,
  ["account_name", "industry", "company_size_hint", "monthly_budget_hint"],
  "updateAccount"
);

await svcMod.crmService.assignAccountOwner(10, {
  employee_id: 2,
  assignment_reason: "Ban giao phu trach khach hang doanh nghiep",
});
last = svcMod.calls.at(-1);
assert.equal(last.method, "POST");
assert.equal(last.endpoint, "/crm/accounts/10/assign");
assertAllowedKeys(last.body, ["employee_id", "assignment_reason"], "assignAccountOwner");

svcMod.setResponse({ success: true, data: sampleContact });
await svcMod.crmService.createAccountContact(10, {
  full_name: "Tran Thi B",
  email: "b@abc.vn",
  phone: "0909999999",
  job_title: "Manager",
  is_primary: false,
});
last = svcMod.calls.at(-1);
assert.equal(last.method, "POST");
assert.equal(last.endpoint, "/crm/accounts/10/contacts");
assertAllowedKeys(last.body, ["full_name", "email", "phone", "job_title", "is_primary"], "createAccountContact");

await svcMod.crmService.updateContact(20, {
  full_name: "Nguyen Van A Updated",
  job_title: "VP Marketing",
  is_primary: true,
});
last = svcMod.calls.at(-1);
assert.equal(last.method, "PATCH");
assert.equal(last.endpoint, "/crm/contacts/20");
assertAllowedKeys(last.body, ["full_name", "email", "phone", "job_title", "is_primary"], "updateContact");

svcMod.setResponse({ success: true, data: sampleLead });
await svcMod.crmService.createLead({
  title: "Goi Ads Q1",
  account_id: 10,
  source_code: "DIRECT",
  estimated_value: 5000,
  budget_range_hint: "$300-$500",
});
last = svcMod.calls.at(-1);
assert.equal(last.method, "POST");
assert.equal(last.endpoint, "/crm/leads");
assertAllowedKeys(
  last.body,
  [
    "title", "account_id", "primary_contact_id", "source_code", "source_detail",
    "lead_owner_employee_id", "estimated_value", "budget_range_hint",
  ],
  "createLead"
);

await svcMod.crmService.updateLead(30, {
  title: "Goi Ads Q1 Updated",
  estimated_value: 7500,
  budget_range_hint: "$500-$800",
});
last = svcMod.calls.at(-1);
assert.equal(last.method, "PATCH");
assert.equal(last.endpoint, "/crm/leads/30");
assertAllowedKeys(last.body, ["title", "estimated_value", "budget_range_hint"], "updateLead");

console.log("[PASS] All 7 CRM CRUD write methods conform strictly to Backend Pydantic extra='forbid' schemas");
