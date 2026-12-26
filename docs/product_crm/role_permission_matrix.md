# Role-Permission Matrix — Marketing Intelligence Platform

**Version:** 1.0  
**Last updated:** 2026-11-13  
**Status:** DRAFT  
**Document owner:** Project maintainer (name to be assigned)  
**Source of truth:** [Marketing Intelligence System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)  
**References:** [SRS](../01_SRS/software_requirements_specification.md), [CRM Workflow](crm_workflow.md), [Workspace Requirements](../09_UI_UX_Workspaces/workspace_requirements.md), [Project Overview](../00_Project_Overview/project_overview.md)

> This is the single canonical draft matrix for target role permissions. It does not describe existing enforcement: the inspected source inventory found no application authentication/RBAC module. `NEEDS_CONFIRMATION` means no access must be implemented until the owner confirms the decision.

## 1. Role and decision key

The System Brief names `GUEST`, `CUSTOMER`, `SALES_STAFF`, `ADMIN` or `SALES_MANAGER`, `MARKETING_ANALYST`, and `MARKETING_MANAGER`. Guest is unauthenticated; the five business personas are represented by the other columns below, but the exact persisted role identifiers are not settled.

| Matrix label | Brief meaning | Status |
|---|---|---|
| Guest | Public visitor without a signed-in account | Target access class; not an authenticated role. |
| Customer | Signed-in customer | Target persona. Existing historical `CLIENT` naming does not establish final mapping. |
| Sales Staff | Sales employee | Target persona. Existing historical `CONSULTANT`/`STAFF` naming does not establish final mapping. |
| Admin / Sales Manager | CRM operations manager who manually assigns requests | Whether `ADMIN` and `SALES_MANAGER` are synonyms or separate roles is `NEEDS_CONFIRMATION`. This is not technical superuser authority. |
| Marketing Analyst | Marketing analysis persona | Target persona. |
| Marketing Manager | Marketing management persona/profile | Proposed in the Brief; existence and permissions are `NEEDS_CONFIRMATION`. |

Permission marks:

- `ALLOW (scope)`: explicitly supported within the stated ownership/assignment boundary.
- `DENY`: the System Brief explicitly excludes the access by default.
- `NEEDS_CONFIRMATION`: insufficiently specified; do not grant by inference.
- `—`: no signed-in permission applies (public route/visitor context).

This matrix distinguishes view, create, edit, delete, assign, and manage where the Brief supports a decision. A “manage” entry never implies technical administration.

## 2. Target permission matrix

| Workspace / resource and action | Guest | Customer | Sales Staff | Admin / Sales Manager | Marketing Analyst | Marketing Manager |
|---|---|---|---|---|---|---|
| Public pages: view service/content pages | ALLOW | ALLOW | ALLOW | ALLOW | ALLOW | ALLOW |
| Public consultation request: create | ALLOW | ALLOW (new request linked to own account) | — | — | — | — |
| Customer account: view/edit own profile | — | ALLOW (own only) | — | NEEDS_CONFIRMATION | NEEDS_CONFIRMATION | NEEDS_CONFIRMATION |
| Customer request: view own status and customer-visible records | — | ALLOW (own only) | — | ALLOW (CRM scope; exact field filtering applies) | DENY by default for PII/CRM | DENY by default for PII/CRM |
| CRM request: view queue/all managed requests | — | DENY | DENY (assigned requests only) | ALLOW (management scope) | DENY by default | DENY by default |
| CRM request: view assigned records | — | DENY | ALLOW (assigned only) | ALLOW (management scope) | DENY by default | DENY by default |
| CRM request: create through public/customer intake | ALLOW | ALLOW | NEEDS_CONFIRMATION | NEEDS_CONFIRMATION | DENY by default | DENY by default |
| CRM request: edit status/care data | — | NEEDS_CONFIRMATION (only permitted customer-supplied fields) | ALLOW (assigned scope; states/fields to confirm) | ALLOW (management scope; states/fields to confirm) | DENY by default | DENY by default |
| CRM request: delete | — | NEEDS_CONFIRMATION | NEEDS_CONFIRMATION | NEEDS_CONFIRMATION | DENY by default | DENY by default |
| CRM request: assign/reassign staff | — | DENY | DENY | ALLOW (manual choice; append history) | DENY | DENY |
| CRM interactions: create/view | — | ALLOW (submit/view only allowed customer-visible content; exact behavior to confirm) | ALLOW (assigned scope; visibility rules apply) | ALLOW (management scope) | DENY by default | DENY by default |
| Internal CRM notes: view/create/edit | — | DENY | NEEDS_CONFIRMATION (assigned scope; internal access not fully specified) | ALLOW (management scope; field policy to confirm) | DENY by default | DENY by default |
| Appointments: view/manage | — | ALLOW (own, permitted fields) | ALLOW (assigned scope; actions to confirm) | ALLOW (CRM management scope; actions to confirm) | DENY by default | DENY by default |
| Staff account: view/manage | — | DENY | NEEDS_CONFIRMATION | NEEDS_CONFIRMATION (operational scope only; not technical superuser) | DENY | DENY |
| Audit history: view | — | NEEDS_CONFIRMATION (own visible history only) | NEEDS_CONFIRMATION (assigned scope) | ALLOW (important CRM operations; exact audit coverage to confirm) | NEEDS_CONFIRMATION | NEEDS_CONFIRMATION |
| Campaign analytics: view summary/grouped reports | — | DENY by default; limited output only if explicitly enabled | DENY by default; limited output only if explicitly enabled | NEEDS_CONFIRMATION (permission-specific report access) | ALLOW | ALLOW only after profile/access is confirmed |
| Model details/evaluation: view | — | DENY | DENY | DENY by default | ALLOW | NEEDS_CONFIRMATION (Brief suggests summary) |
| ML prediction: run/view | — | NEEDS_CONFIRMATION (limited result only if enabled) | NEEDS_CONFIRMATION (assigned-customer consultation output only) | NEEDS_CONFIRMATION | ALLOW | NEEDS_CONFIRMATION (Brief says if granted) |
| What-If: run/view | — | NEEDS_CONFIRMATION (restricted, if enabled) | NEEDS_CONFIRMATION (consultation version, if granted) | NEEDS_CONFIRMATION | ALLOW | NEEDS_CONFIRMATION |
| Gemini explanation: request/view | — | NEEDS_CONFIRMATION (own permitted result only) | NEEDS_CONFIRMATION (assigned customer scope) | NEEDS_CONFIRMATION | ALLOW | NEEDS_CONFIRMATION |
| Raw campaign dataset: view/export | — | DENY | DENY | DENY by default | NEEDS_CONFIRMATION (Brief says according to permission) | DENY by default |
| Technical configuration, secrets, model mutation, database administration | — | DENY | DENY | DENY (CRM authority is not technical superuser) | DENY | DENY unless a separate technical role is approved |
| Reports/export: create/download | — | NEEDS_CONFIRMATION | NEEDS_CONFIRMATION | NEEDS_CONFIRMATION | NEEDS_CONFIRMATION (target feature; exact access to confirm) | NEEDS_CONFIRMATION |

## 3. Scope and enforcement rules

1. Customer access is constrained to records belonging to that account. Do not infer ownership from client-supplied IDs without backend authorization.
2. Sales Staff access is constrained to assigned customers/requests. No access to all customers, raw training data, or global model configuration by default.
3. CRM Admin/Sales Manager performs manual CRM assignment and management only within confirmed operational scope. This does not confer full Marketing Intelligence or technical-system privileges.
4. Marketing roles do not receive CRM PII or management permissions by default. Any allowed data must have a purpose and explicit permission.
5. Customer-visible and internal interaction/note fields must be separately controlled. Exact field-level policy is `NEEDS_CONFIRMATION`.
6. Marketing Analyst may access analytics/model details within the product target. The System Brief does not establish Marketing Manager's full role permissions; entries remain limited or unresolved.
7. The backend must enforce permissions regardless of workspace navigation or UI visibility.
8. Do not translate historical `PUBLIC`, `CLIENT`, `CONSULTANT`, `STAFF`, or `ADMIN` identifiers to target roles until the owner approves a mapping.

## 4. Current implementation status

**UNIMPLEMENTED in inspected source:** no user/authentication model, login/register flow, role enforcement, CRM routes, or CRM models were found in the Project Overview inventory. Analytics and Campaign source endpoints are present but do not establish access control. This is a source inventory statement, not a fresh runtime test.

## 5. Decisions requiring owner confirmation

- Whether `ADMIN` and `SALES_MANAGER` are one role, aliases, or separate roles; exact identifier and migration mapping.
- Whether `MARKETING_MANAGER` is an actual role or a permission profile, and its exact read/run/export permissions.
- Final role mapping from historical role identifiers.
- Which CRM fields are internal vs customer-visible, including interaction notes and appointment details.
- CRM delete/retention policy and who can delete/restore records.
- Exact staff account-management, audit-log, appointment, report/export, and operational metrics permissions.
- Whether Customer/Sales may use What-If or request Gemini explanations, and exact result restrictions.
- Whether CRM Admin may view specific campaign reports, and which reports.

## 6. References

- [System Brief, §2, §8–9](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)
- [SRS](../01_SRS/software_requirements_specification.md)
- [CRM Workflow](crm_workflow.md)
- [Workspace Requirements](../09_UI_UX_Workspaces/workspace_requirements.md)
- [Phase 1 API design (historical/supplementary)](../phase-1/api_design.md)
