# Software Requirements Specification — Marketing Intelligence Platform

**Version:** 1.0  
**Last updated:** 2026-11-13  
**Status:** DRAFT  
**Document owner:** Project maintainer (name to be assigned)  
**Source of truth:** [Marketing Intelligence System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)  
**References:** [Documentation index](../README.md), [Phase 1 requirements (historical)](../phase-1/requirements.md), [Project Overview](../00_Project_Overview/project_overview.md), [Role-Permission Matrix](../08_CRM_RBAC/role_permission_matrix.md), [CRM Workflow](../08_CRM_RBAC/crm_workflow.md), [Workspace Requirements](../09_UI_UX_Workspaces/workspace_requirements.md)

> This is a draft of requirements, not an implementation record or approval to change code, schema, roles, or workflows. The System Brief governs target scope. Historical Phase 1 requirements are retained as historical material where they conflict.

## 1. Introduction

### 1.1 Purpose

This SRS gives uniquely identified, traceable functional and non-functional requirements for the Marketing Intelligence Platform. It separates documented current implementation from approved product direction and marks unresolved decisions rather than filling them by assumption.

### 1.2 Scope

The target is one web platform with one backend, one authentication system, and one logical database, organized into five workspaces. It supports public service discovery and consultation intake, customer self-service, sales and CRM operations, and campaign analysis with ML-supported marketing decision assistance. Marketing Intelligence is the academic and technical focus. The product is not an automated advertising buying/management system or an autonomous decision agent.

### 1.3 Intended users

- **Guest:** unauthenticated public visitor; an access class, not one of the authenticated business roles.
- **Customer:** signed-in customer who may manage only their own data and see content explicitly allowed for customer visibility.
- **Sales Staff:** staff member whose CRM access is limited to assigned customers/requests and whose Intelligence access is not assumed.
- **Admin / Sales Manager:** CRM operations persona with manual assignment duties. Exact role identifier and whether these labels are one role or separate roles: `NEEDS_CONFIRMATION`.
- **Marketing Analyst:** Marketing Intelligence persona.
- **Marketing Manager:** proposed role or permission profile in the System Brief; its organizational existence and final permission set require confirmation.

### 1.4 Terms

| Term | Meaning in this SRS |
|---|---|
| Workspace | Role-oriented area of the single platform; not a separate application. |
| Consultation request | A customer/prospect request for consultation; a customer may create multiple requests. |
| Current | Evidence found in inspected repository source; it does not by itself assert successful runtime verification. |
| Target | Requirement defined by the System Brief but not necessarily implemented. |
| `NEEDS_CONFIRMATION` | A product/permission/workflow decision not established sufficiently by the System Brief. |
| Observed / derived / predicted / simulated | Distinct evidence classes; they must not be presented as interchangeable. |

## 2. System overview

### 2.1 Context and objectives

The system joins consultation CRM operations with Marketing Intelligence. It analyzes advertising campaign configurations and weekly observations, supports evaluated ML predictions and bounded What-If exploration, and presents deterministic decision checks with optional Gemini explanation. CRM and website functions support the operating workflow but are not the dataset's prediction target.

### 2.2 Product architecture

**Target:** a modular monolith with a shared FastAPI backend, authentication boundary, and logical database, plus role-appropriate workspaces. The System Brief names Python/FastAPI/Uvicorn, SQLAlchemy, React + Vite, and SQLite during stabilization; PostgreSQL is considered only after an approved migration and test plan. ML inference, scenario calculations, deterministic decision rules, and optional Gemini calls remain backend-controlled.

**Current:** the repository inventory records a FastAPI campaign/analytics backend and campaign ORM models. Grouped Analytics endpoint definitions exist in source, while runtime verification is unverified. The frontend, application authentication/RBAC, CRM, production ML serving, What-If engine, Decision Engine, and Gemini advisor were recorded as absent in the [Project Overview](../00_Project_Overview/project_overview.md). This SRS does not claim otherwise.

### 2.3 Relationship of the five workspaces

The Public Website is the entry point for visitors and consultation requests. The Customer Portal exposes only the signed-in customer's permitted records. Sales and Admin/Sales Operations share CRM records under different scopes. Marketing Intelligence presents campaign evidence and approved analysis; it is not a source of CRM conversion labels. Cross-workspace data visibility must follow the [Role-Permission Matrix](../08_CRM_RBAC/role_permission_matrix.md).

## 3. Actors and roles

The authenticated personas and unauthenticated Guest class are defined in §1.3. The canonical permission matrix is maintained only in [role_permission_matrix.md](../08_CRM_RBAC/role_permission_matrix.md). The final mapping of `ADMIN` vs `SALES_MANAGER`, and whether `MARKETING_MANAGER` is a role or permission profile, remain unresolved. No equivalence between CRM administration and technical system administration is assumed.

## 4. Functional requirements

### 4.1 Status convention

`Current` means an inspected source-level capability. `Target` means a requirement from the System Brief. An implementation label is included to prevent target requirements from being mistaken for delivered behavior. Current source presence is not runtime acceptance.

### 4.2 Public Website

| ID | Requirement | Roles | Rule / condition | State | Current implementation evidence |
|---|---|---|---|---|---|
| FR-PW-001 | Present public information about the organization, services, projects/content, and contact options. | Guest, Customer | Visual direction may reference MIMA Digital but must not copy its assets or identity. | Target | No frontend source recorded. |
| FR-PW-002 | Allow an unauthenticated visitor to submit a consultation request. | Guest | A request can select multiple services; exact validation and duplicate-prospect matching are `NEEDS_CONFIRMATION`. | Target | CRM intake not implemented in inspected source. |
| FR-PW-003 | Provide registration and login entry points. | Guest, Customer | Authentication mechanism and account lifecycle details require a separate approved contract. | Target | Auth routes/RBAC not implemented in inspected source. |

### 4.3 Customer Portal

| ID | Requirement | Roles | Rule / condition | State | Current implementation evidence |
|---|---|---|---|---|---|
| FR-CP-001 | Let a signed-in customer view and update their profile. | Customer | Customer may access only their own account data. | Target | No customer/auth module recorded. |
| FR-CP-002 | Let a customer create multiple consultation requests and select one or more services per request. | Customer | A new request for an existing account must link to that customer, not create a duplicate customer. | Target | CRM not implemented in inspected source. |
| FR-CP-003 | Show request status, permitted interaction history, appointments, and customer-visible updates. | Customer | Never expose internal notes or other customers' data. Which fields/history entries are customer-visible must be defined. | Target | CRM not implemented in inspected source. |
| FR-CP-004 | Show eligible insights or a restricted What-If view when enabled. | Customer | Only permitted outputs for the customer's own request; no raw dataset, internal model details, or other-customer data. Enablement and exact output fields: `NEEDS_CONFIRMATION`. | Target | No ML/What-If/customer module recorded. |

### 4.4 Sales Workspace

| ID | Requirement | Roles | Rule / condition | State | Current implementation evidence |
|---|---|---|---|---|---|
| FR-SW-001 | View assigned customers and consultation requests. | Sales Staff | Scope limited to assigned records; no unrestricted customer listing. | Target | CRM not implemented in inspected source. |
| FR-SW-002 | Record customer contact and care interactions and maintain permitted history. | Sales Staff | Internal/customer-visible distinction must be enforced; exact interaction taxonomy is `NEEDS_CONFIRMATION`. | Target | CRM not implemented in inspected source. |
| FR-SW-003 | Update request progress and manage appointments within assigned scope. | Sales Staff | Valid states and transition rules require confirmation; see CRM workflow. | Target | CRM not implemented in inspected source. |
| FR-SW-004 | View permitted insight and, if enabled, a consultation-oriented What-If result. | Sales Staff | Do not expose raw training data, other customers, or system-wide model configuration by default. | Target | No CRM/ML/What-If module recorded. |

### 4.5 Admin / Sales Operations Workspace

| ID | Requirement | Roles | Rule / condition | State | Current implementation evidence |
|---|---|---|---|---|---|
| FR-AS-001 | Review the unassigned consultation-request queue and CRM records within management scope. | Admin / Sales Manager | CRM operational authority does not imply technical superuser or full Intelligence access. | Target | CRM not implemented in inspected source. |
| FR-AS-002 | Manually assign and reassign a request to a staff member. | Admin / Sales Manager | Human chooses the assignee; no automatic lead distribution/load balancing. Each reassignment preserves history. | Target | CRM not implemented in inspected source. |
| FR-AS-003 | Review assignment, care, appointment history and basic CRM workload indicators. | Admin / Sales Manager | Metric definitions, retention, and exact scope need confirmation where not specified. | Target | CRM not implemented in inspected source. |
| FR-AS-004 | Manage staff accounts and inspect audit history within granted operational permissions. | Admin / Sales Manager | Exact account-management and audit permissions: `NEEDS_CONFIRMATION`; technical system administration is separate. | Target | No auth/RBAC/CRM module recorded. |

### 4.6 Marketing Intelligence Workspace

| ID | Requirement | Roles | Rule / condition | State | Current implementation evidence |
|---|---|---|---|---|---|
| FR-MI-001 | Present campaign KPI overview and filters. | Marketing Analyst; Marketing Manager as authorized; other roles only if granted | Preserve observed vs derived metrics; undefined ratios are not zero; no causal claim. | Target | `/api/v1/analytics/summary` source exists; runtime status is recorded separately. |
| FR-MI-002 | Analyze campaign, funnel, audience, retargeting, creative, and weekly timeline breakdowns. | Marketing Analyst; Marketing Manager as authorized | Repeated weekly observations are not independent campaigns; CTR is not pooled without clicks/impressions. | Current (source) + Target (workspace) | Grouped API source definitions exist; runtime remains unverified. No workspace UI recorded. |
| FR-MI-003 | Compare campaign configurations and inspect campaign weekly metrics. | Marketing Analyst; Marketing Manager as authorized | Use observed campaign configurations and weekly metrics. | Current (source) + Target (workspace) | Campaign API source exists; UI/runtime acceptance not established here. |
| FR-MI-004 | Provide evaluated ML predictions for supported campaign outcomes/configurations. | Marketing Analyst; other users only for permitted outputs | No CRM close-probability prediction from the current advertising dataset; show model/data limitations. | Target | No production inference service recorded. |
| FR-MI-005 | Provide bounded What-If scenario exploration for supported Paid Ads assumptions. | Marketing Analyst; other roles only if granted | Simulation is not causal evidence or proven budget optimization; preserve assumptions and extrapolation warnings. | Target | No scenario service recorded. |
| FR-MI-006 | Evaluate deterministic decision rules on backend-validated inputs/results. | Marketing Analyst; other roles only if granted | Gemini cannot override rules, official KPI, or ML output; human owns final decision. | Target | No Decision Engine recorded. |
| FR-MI-007 | Optionally explain validated results through Gemini. | Permitted users according to role/scope | Backend supplies minimum permitted data; no direct unrestricted CRM/database access; no invented official metrics. | Target | No Gemini advisor recorded. |
| FR-MI-008 | Produce reports/exports for authorized users. | Authorized Intelligence users | Export fields, formats, and permissions require contract definition. | Target | No report/export feature recorded. |

### 4.7 Cross-workspace data integrity

| ID | Requirement | Roles | Rule / condition | State |
|---|---|---|---|---|
| FR-CW-001 | Keep campaign benchmark records logically separate from CRM customer/request identity unless a valid source/key and approved purpose exist. | All | Do not create a synthetic foreign-key link or infer individual customer outcomes from campaign observations. | Target |
| FR-CW-002 | Keep observed, derived, predicted, simulated, deterministic-decision, and generated-explanation outputs distinguishable. | All with permitted access | The presentation and API contract must preserve provenance and limitations. | Target |

## 5. Non-functional requirements

These are target requirements based on the System Brief. No unapproved numeric SLA or performance threshold is introduced.

| ID | Requirement | State / notes |
|---|---|---|
| NFR-SEC-001 | Enforce authentication and authorization at backend boundaries; protect secrets and credentials from source control and responses. | Target; current auth/RBAC was not found in inspected source. Exact authentication/session policy: `NEEDS_CONFIRMATION`. |
| NFR-SEC-002 | Enforce least-privilege, record ownership, assignment scope, and customer-visible/internal-field separation. | Target; refer to the canonical matrix. |
| NFR-DATA-001 | Preserve referential integrity and prevent unauthorized or accidental changes to the source dataset and primary database. | Target; any schema or migration change requires a separately approved safety plan. |
| NFR-DATA-002 | Do not report undocumented, fabricated, or semantically unsupported KPI/model outputs as actual results. | Target; comply with dataset and ML limitations. |
| NFR-PERF-001 | Provide responsive API and workspace behavior appropriate to the intended use. | Target; numeric budgets/SLA are `NEEDS_CONFIRMATION`; historical Phase 1 figures are not adopted by this SRS. |
| NFR-MAINT-001 | Keep business modules separable within the approved modular-monolith direction and document contracts. | Target. |
| NFR-TEST-001 | Make business logic and authorization behavior testable with isolated test data and no accidental writes to the primary database. | Target; test strategy remains to be specified. |
| NFR-OPS-001 | Define backup and recovery procedures before production operation or data-changing deployment. | Target; retention, RPO/RTO, and operational ownership are `NEEDS_CONFIRMATION`. |
| NFR-USE-001 | Present limitations, permissions, data provenance, and the distinction between observed and modeled outputs clearly. | Target. |

## 6. Business rules

1. A customer account can own multiple consultation requests; each request may select multiple services. The specific persistence schema remains a design decision subject to database inspection and approval.
2. Admin/Sales Operations manually selects the employee for initial assignment and reassignment. Automatic distribution is out of scope. Reassignment adds history and does not overwrite prior history.
3. A Sales Staff member sees only assigned customer/request records. A customer sees only their own records and specifically customer-visible content.
4. Internal notes and customer-visible interactions must remain distinct. Exact fields and visibility transitions require confirmation.
5. No request status names or transition rules are final unless approved and reconciled with existing source/schema. `UNASSIGNED`, `ASSIGNED`, `IN_PROGRESS`, `WAITING_FOR_CUSTOMER`, `COMPLETED`, and `CANCELLED` appear in the Brief as proposed target examples, not as a confirmed current enum.
6. Appointments may be created and managed as part of CRM, but booking, approval/rejection, rescheduling, cancellation, and conflict rules are not fully specified; mark them `NEEDS_CONFIRMATION` before implementation.
7. The current campaign dataset does not identify CRM customers or service purchases. Do not train or claim CRM conversion predictions from it.
8. What-If results are simulations under explicit assumptions, not causal proof or guaranteed outcomes. No optimal budget claim without supporting evidence.
9. Gemini only explains backend-validated outputs when requested/allowed. It cannot set official KPIs, change ML results, override Decision Engine status, autonomously make the final decision, or freely access CRM/database data.
10. Users remain responsible for the final business decision.

## 7. Current and target state

### Current State

See the dated [Project Overview](../00_Project_Overview/project_overview.md) for source-level inventory. Campaign and analytics backend source is present. Grouped Analytics runtime verification is unverified. Frontend workspaces, authentication/RBAC enforcement, CRM, production ML serving, What-If, Decision Engine, and Gemini features were not found in the inspected inventory. This SRS does not rerun tests or inspect database contents.

### Target State

Deliver the five connected workspaces and supporting services within the System Brief scope, with backend-enforced permissions, auditable manual CRM assignment, evidence-bounded campaign analysis/ML/What-If, deterministic decision rules, and optional bounded Gemini explanations. The [workspace requirements](../09_UI_UX_Workspaces/workspace_requirements.md) detail each workspace; the [CRM workflow](../08_CRM_RBAC/crm_workflow.md) and [role matrix](../08_CRM_RBAC/role_permission_matrix.md) define CRM process and access boundary drafts.

## 8. Assumptions and unresolved decisions

- `ADMIN` vs `SALES_MANAGER`: are these aliases for one CRM operations persona or separate roles? `NEEDS_CONFIRMATION`.
- `MARKETING_MANAGER`: actual role vs permission profile, and final permissions: `NEEDS_CONFIRMATION`.
- Exact persisted role identifiers and migration from historic `CLIENT`/`CONSULTANT`/`STAFF` naming: `NEEDS_CONFIRMATION`.
- Final CRM request and appointment states/transitions, customer-visible history fields, cancellation/reassignment rules, and appointment exception handling: `NEEDS_CONFIRMATION`.
- Staff account-management scope vs technical system administration: `NEEDS_CONFIRMATION`.
- Numeric performance targets, service objectives, backup retention/RPO/RTO, and detailed authentication/session policy: `NEEDS_CONFIRMATION`.
- Any request to link campaign evidence to a real customer requires an approved attribution source and privacy purpose; none is assumed here.

## 9. References

- [System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)
- [Documentation Index](../README.md)
- [Project Overview](../00_Project_Overview/project_overview.md)
- [Historical Phase 1 requirements](../phase-1/requirements.md)
- [Historical Phase 1 architecture](../phase-1/system_architecture.md)
- [Historical Phase 1 database design](../phase-1/database_design.md)
- [Role-Permission Matrix](../08_CRM_RBAC/role_permission_matrix.md)
- [CRM Workflow](../08_CRM_RBAC/crm_workflow.md)
- [Workspace Requirements](../09_UI_UX_Workspaces/workspace_requirements.md)
