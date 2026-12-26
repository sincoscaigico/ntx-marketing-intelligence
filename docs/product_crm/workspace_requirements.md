# Workspace Requirements — Marketing Intelligence Platform

**Version:** 1.0  
**Last updated:** 2026-11-13  
**Status:** DRAFT  
**Document owner:** Project maintainer (name to be assigned)  
**Source of truth:** [Marketing Intelligence System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)  
**References:** [SRS](../01_SRS/software_requirements_specification.md), [Role-Permission Matrix](../08_CRM_RBAC/role_permission_matrix.md), [CRM Workflow](../08_CRM_RBAC/crm_workflow.md), [Project Overview](../00_Project_Overview/project_overview.md)

> These are target workspace requirements. “Current” refers only to evidence in inspected source, not a claim that a usable UI or runtime-verified workflow exists. The repository inventory records no frontend source/package files.

## 1. Shared workspace principles

- The five workspaces are areas of one product, using one backend, authentication system, and logical database; they are not separate applications.
- After sign-in, navigation and actions follow backend-enforced role permissions. Hiding a UI control is not authorization.
- A workspace may show only data authorized for that user and task. Guest is public/unauthenticated; Customer sees own permitted records; Sales Staff sees assigned CRM records.
- Keep Current and Target separate. A listed target function is not evidence of implementation.
- The permission source is the [Role-Permission Matrix](../08_CRM_RBAC/role_permission_matrix.md); do not duplicate or override it here.

## 2. Workspace requirements

### 2.1 Public Website

| Attribute | Requirement |
|---|---|
| Purpose | Introduce the organization, services and project/content portfolio; provide public contact and consultation entry points. |
| Primary users | Guest; Customer may also browse public content. |
| Main functions | Home, About, Services, Projects/content, Contact, consultation form, registration and login entry points. |
| Inputs | Public page navigation; consultation contact/context; one or more selected services. Signed-in profile fields may be prefilled. |
| Outputs | Public information; submission acknowledgement; registration/login flow. No unsupported performance or campaign claim. |
| Access | Public content is viewable without login. Consultation form is usable by Guest and Customer. Submission validation and duplicate handling are `NEEDS_CONFIRMATION`. |
| Relationships | Submits/links consultation requests to Customer Portal and CRM operations. |
| State | **Current:** no frontend source recorded; consultation intake not implemented in inspected backend. **Target:** public website described above. |

### 2.2 Customer Portal

| Attribute | Requirement |
|---|---|
| Purpose | Let a signed-in customer manage their profile and follow their own consultation relationship. |
| Primary users | Customer. |
| Main functions | View/update profile; create multiple requests; choose multiple services per request; follow permitted status/history; provide additional information/response; view permitted appointments; view eligible insights and optionally restricted What-If outputs. |
| Inputs | Authenticated profile changes, consultation request/service choices, customer response, eligible scenario inputs if enabled. |
| Outputs | Own request status; customer-visible interaction/appointment information; only permitted, correctly labeled insights. |
| Access | Customer can access only own records and explicitly customer-visible fields. Internal notes, other customers, raw dataset, and internal model details are not exposed. What-If enablement/output rules: `NEEDS_CONFIRMATION`. |
| Relationships | Public Website creates entry requests; Sales Workspace and Admin/Sales Operations handle fulfillment; authorized Marketing Intelligence results may inform eligible requests. |
| State | **Current:** no customer/auth frontend or CRM service recorded. **Target:** self-service portal under ownership and visibility controls. |

### 2.3 Sales Workspace

| Attribute | Requirement |
|---|---|
| Purpose | Support assigned customer consultation and follow-up. |
| Primary users | Sales Staff. |
| Main functions | View assigned customers/requests; see relevant services and permitted history; record contact/care; update approved progress; manage permitted appointments; view task-relevant insight; optionally use consultation-oriented What-If if authorized. |
| Inputs | Assigned CRM records; staff-entered interaction/progress; appointment details; eligible analysis request. |
| Outputs | Updated care history and request progress; permitted appointment records; scoped insight. |
| Access | Assigned records only. No all-customer view, raw training data, other customers, or global model configuration by default. Exact appointment/edit actions: `NEEDS_CONFIRMATION`. |
| Relationships | Receives manual assignments from Admin/Sales Operations; updates records visible to the Customer Portal according to field-level rules; can consume limited Marketing Intelligence output. |
| State | **Current:** no CRM or frontend implementation recorded. **Target:** assignment-scoped sales workspace. |

### 2.4 Admin / Sales Operations Workspace

| Attribute | Requirement |
|---|---|
| Purpose | Manage consultation operations, assignment, and CRM oversight. |
| Primary users | Admin / Sales Manager; exact role mapping is `NEEDS_CONFIRMATION`. |
| Main functions | Review unassigned queue; inspect CRM within management scope; manually assign/reassign; review assignment/care/appointment history; see workload and basic CRM indicators; manage staff accounts and important operational audit records within confirmed permission. |
| Inputs | Consultation requests; staff/assignment choices; operational review and approved notes/actions. |
| Outputs | Assignment/history records; operational CRM status; permitted workload/report summaries. |
| Access | CRM operations only within granted scope. Admin/Sales Manager is not thereby a technical superuser or automatically entitled to full Marketing Intelligence access. |
| Relationships | Receives requests from Public Website/Customer Portal; dispatches work by human-selected assignment to Sales Workspace; shares only permitted customer-visible updates. |
| State | **Current:** no CRM/auth/RBAC/frontend implementation recorded. **Target:** manual operational management. |

### 2.5 Marketing Intelligence Workspace

| Attribute | Requirement |
|---|---|
| Purpose | Provide evidence-bounded campaign analysis and decision support; this is the academic/technical focus of the project. |
| Primary users | Marketing Analyst; Marketing Manager only under confirmed role/profile permissions. Other roles receive only explicitly granted outputs. |
| Main functions | EDA and behavior analysis; customer/session behavioral segmentation where supported by data; purchase-intent ML prediction within validated target/data limits; evidence-based marketing recommendations; What-If Scenario Explorer; deterministic Decision Engine; optional Gemini explanation of backend-validated outputs; reports/export if authorized. Campaign analytics include overview, campaign, funnel, audience, retargeting, creative, and timeline analysis. |
| Inputs | Approved campaign dataset/weekly observations; date and grouping filters; supported scenario inputs; validated model output; approved decision thresholds and business context. CRM PII is not a default input. |
| Outputs | Observed/derived KPIs; predictions with validation and limitations; simulations with assumptions and extrapolation warnings; deterministic decision state/reasons; optional Gemini explanation; authorized reports. Keep each output class distinct. |
| Access | Marketing Analyst is the primary analysis persona. Marketing Manager permissions and other roles' result views require confirmation/explicit permission. Raw data access is not presumed for every role. |
| Relationships | Uses campaign analytics/model/scenario/decision backend services; may provide appropriately scoped insight to Sales or Customer workspaces. It must not infer CRM purchase outcomes from the campaign dataset. |
| State | **Current:** campaign and analytics backend source exists; grouped Analytics runtime is unverified. No frontend workspace, production ML serving, segmentation service, recommendation engine, What-If engine, Decision Engine, Gemini advisor, or report UI was recorded in the Project Overview inventory. **Target:** workspace and modules above, bounded by the System Brief. |

## 3. Marketing Intelligence data and responsibility boundaries

1. EDA describes dataset behavior; it does not create individual customer profiles unless supported by valid individual/session records.
2. Behavioral customer/session segmentation is a target capability only where the available data supports it. The current campaign-level dataset does not itself identify CRM customers or sessions; no customer segmentation result is claimed from it.
3. ML purchase-intent prediction must identify its target population and validated labels. The existing campaign dataset cannot support prediction of which CRM lead buys a service.
4. Recommendations must be grounded in observed analysis or validated model output and state their limitations; they do not execute ad operations.
5. What-If is conditional simulation, not causal evidence or guaranteed budget optimization.
6. Decision Engine applies deterministic backend rules. Gemini may explain validated results but cannot calculate official KPI, change model output, override a decision, or autonomously act.
7. No direct ad campaign creation, stopping, or budget modification is in scope.

## 4. Cross-workspace flows

```mermaid
flowchart LR
    Guest[Guest] --> Public[Public Website]
    Customer[Customer] --> Portal[Customer Portal]
    Public --> CRM[Shared CRM / Backend]
    Portal --> CRM
    Ops[Admin / Sales Operations] -->|manual assignment| CRM
    CRM --> Sales[Sales Workspace]
    Sales --> CRM
    MI[Marketing Intelligence Workspace] -->|permitted insight only| Sales
    MI -->|eligible, customer-safe result only| Portal
```

This is a target interaction view, not a current implementation diagram. Every cross-workspace read/write must follow the canonical permission matrix and approved field visibility rules.

## 5. Unresolved workspace decisions

- Final role identifiers and whether `ADMIN`/`SALES_MANAGER` are one or separate roles.
- Whether `MARKETING_MANAGER` is a role or permission profile and exact workspace access.
- Which customer-visible CRM fields, interaction histories, and appointment fields may be shown.
- Whether Customer/Sales What-If and Gemini are enabled and the exact safe output contract.
- What data source could support behavioral customer/session segmentation and purchase-intent prediction; the current campaign dataset is insufficient for CRM purchase prediction.
- Report formats, export permissions, and retention.
- Workspace navigation, responsive design, and accessibility acceptance criteria.

## 6. References

- [System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)
- [SRS](../01_SRS/software_requirements_specification.md)
- [Role-Permission Matrix](../08_CRM_RBAC/role_permission_matrix.md)
- [CRM Workflow](../08_CRM_RBAC/crm_workflow.md)
- [Project Overview](../00_Project_Overview/project_overview.md)
- [Historical Phase 1 requirements](../phase-1/requirements.md)
