# User Guide: Current API and Target Workspaces

**Version:** 1.0  
**Last updated:** 2026-11-13  
**Status:** DRAFT  
**Document owner:** Project maintainer (name to be assigned)  
**Source of truth:** [Marketing Intelligence System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)  
**References:** [Project Overview](../00_Project_Overview/project_overview.md), [SRS](../01_SRS/software_requirements_specification.md), [API Specification](../04_API_Specification/api_specification.md), [Role-Permission Matrix](../08_CRM_RBAC/role_permission_matrix.md), [CRM Workflow](../08_CRM_RBAC/crm_workflow.md), [Workspace Requirements](../09_UI_UX_Workspaces/workspace_requirements.md).

## 1. Purpose and status labels

This document distinguishes endpoints defined in source from product workflows that are only specified. It is not evidence that a usable graphical application or deployed service exists. The inspected repository has a FastAPI backend, but no frontend source/package files. Current local use is therefore limited to API routes/OpenAPI when a safely configured backend is available.

| Label | Meaning |
|---|---|
| **Source implemented** | Relevant route/service or workflow code is present in the inspected source. Runtime availability is not implied. |
| **PLANNED** | Described by the System Brief/target requirements but not found in the inspected implementation inventory. |
| **UNVERIFIED** | Available evidence does not establish current operation, deployment, permissions, or acceptance. |
| **NEEDS_CONFIRMATION** | Product owner must settle the behavior or access policy before it becomes a user instruction. |

## 2. Current State

The repository inventory records backend Campaign and Analytics API source but no frontend/package workspace. Runtime availability, deployed URL, user login, and application authorization have not been established by this guide. This draft can describe source-defined API capabilities; it cannot certify a live service or provide graphical UI instructions.

## 3. Current API capabilities (source-defined)

The FastAPI app declares `/docs` and `/health`. The versioned API router includes Campaign and Analytics route modules under `/api/v1`. These paths are source-defined; confirm the running environment and database setup using the [Installation Guide](installation_guide.md). Do not enter private information or point the service at a database unless the access and data handling are approved.

| Capability | Source-defined path | Current practical status |
|---|---|---|
| API schema UI | `GET /docs` | Source defines OpenAPI UI; server/runtime not verified here. |
| Database health | `GET /health` | Source executes `SELECT 1` through the configured DB session, returning 200 healthy or 503 unhealthy; requires a reachable SQLite database. Runtime not verified here. |
| Campaign list | `GET /api/v1/campaigns` | Source-defined; database schema/data and runtime availability not verified here. |
| Campaign detail | `GET /api/v1/campaigns/{campaign_id}` | Source-defined; runtime not verified here. |
| Campaign weekly metrics | `GET /api/v1/campaigns/{campaign_id}/metrics` | Source-defined; runtime not verified here. |
| Marketing Summary | `GET /api/v1/analytics/summary` | Source-defined; exact runtime behavior unverified here. |
| Grouped Analytics | `GET /api/v1/analytics/funnel`, `/audience`, `/retargeting`, `/creative`, `/timeline` | Source-defined with optional inclusive `start_date` and `end_date` filters; runtime verification remains unverified in the Project Overview. |

For grouped Analytics, dates use `YYYY-MM-DD`; invalid dates and `start_date > end_date` are rejected by request validation. The response distinguishes observed weekly measures and derived KPIs as specified in the [API Specification](../04_API_Specification/api_specification.md). Do not interpret 1,872 configuration-week rows as 1,872 independent campaigns, pooled CTR, causal effects, or CRM outcomes. `Revenue` is derived only under the documented Spend × ROAS definition; CPA is undefined when conversions equal zero.

The APIs may return empty results or fail when the database is empty/unavailable. This guide does not direct users to seed the primary database. Use the approved primary data source decision and separately approved, safe runtime procedures.

## 4. Target State: Five workspaces

All five workspaces belong to one target platform, not five separate applications. The following workflows describe target behavior only. **No frontend workspace UI was found in the inspected repository inventory.** Do not expect these screens to exist or follow them as live UI instructions.

### 3.1 Public Website — PLANNED

- **Purpose/users:** Public visitors and prospective customers discover services and submit consultation requests.
- **Target workflow:** Review public information; optionally register/sign in; submit a consultation request; receive a request reference/status if implemented.
- **Access:** Public content may be unauthenticated. Request data must be protected. Exact registration and anonymous form handling remain governed by SRS/CRM workflow.
- **Implementation:** No frontend/CRM request routes are recorded in the inspected source inventory.

### 3.2 Customer Portal — PLANNED

- **Purpose/users:** Signed-in customers manage their own profile and consultation activity.
- **Target workflow:** View/update permitted profile fields; create multiple requests; follow request state; view only customer-visible interactions/appointments; provide additional information.
- **Access:** A customer must not read another customer's records or internal notes. Exact login, status names, and visible fields require implemented RBAC and approved workflow.
- **Implementation:** No customer portal UI, authentication, or CRM module is recorded.

### 3.3 Sales Workspace — PLANNED

- **Purpose/users:** Sales Staff follow assigned customers/requests, log contact, and manage approved appointment/follow-up work.
- **Target workflow:** Review assigned work, record interaction, update allowed request/appointment state, and see only permitted customer insights.
- **Access:** Assignment scope must be enforced by the backend. Sales Staff have no assumed access to all customers, raw training data, or global ML configuration.
- **Implementation:** No CRM routes, models, or workspace UI are recorded.

### 3.4 Admin / Sales Operations Workspace — PLANNED

- **Purpose/users:** CRM operations persona manages unassigned request queue, manual assignment/reassignment, workload visibility, and operational audit history.
- **Target workflow:** Review queue; manually choose an eligible staff member; record reassignment history and reason where policy requires; monitor approved operational measures.
- **Access:** Do not assume CRM Admin is technical system administrator or Marketing Manager. Exact role identifier and grants remain `NEEDS_CONFIRMATION`.
- **Implementation:** No CRM assignment/audit routes or UI are recorded.

### 3.5 Marketing Intelligence Workspace — PARTIAL BACKEND / UI PLANNED

- **Purpose/users:** Marketing Analyst and, if authorized, Marketing Manager review campaign performance and future ML-supported decision assistance.
- **Source-defined today:** Campaign API, Analytics Summary, and grouped funnel/audience/retargeting/creative/timeline routes. Their source definition is not proof of runtime availability. The Campaign/Analytics routes do not provide production ML predictions.
- **Target workflow:** Review observed and derived KPI; inspect EDA and campaign/configuration patterns; use validated ML; explore bounded What-If; request deterministic Decision Engine output; optionally ask Gemini to explain validated results.
- **Not currently recorded as implemented:** ML serving/model artifact, customer segmentation, What-If, Decision Engine, Gemini Advisor, report/export, and graphical dashboard.
- **Data limits:** Current campaign dataset does not identify customers or CRM purchase/service outcomes. No customer conversion or causal/budget optimization claim may be made from it.

## 5. Interpreting Marketing metrics

- **Spend** and **Conversions** aggregate from weekly campaign-configuration observations according to the API definitions.
- **Revenue** is derived from Spend × ROAS where that interpretation is valid; it is not an independent raw revenue field.
- **ROAS** and **CPA** must retain the documented aggregation semantics; an undefined ratio is not zero.
- **CTR** is an arithmetic mean of weekly rates unless source data adds clicks and impressions and a new contract is approved. Do not calculate pooled CTR from the current fields.
- **Audience Size** is a mean weekly audience measure, not a sum across repeated weeks.
- Dataset parameters (36 configurations, 52 weeks each, 1,872 weekly observations) are documented by the System Brief and are not freshly revalidated in this guide.
- Differences among groups are descriptive associations, not causal effects. Historical Spend range does not guarantee model accuracy or establish a safe/optimal budget.

## 6. CRM and access rules

No current CRM user workflow can be followed from the inspected application. When implemented, refer to the [CRM Workflow](../08_CRM_RBAC/crm_workflow.md) and [Role-Permission Matrix](../08_CRM_RBAC/role_permission_matrix.md). Do not assume role mappings, request statuses, assignment rights, or Marketing Manager permissions that those documents mark `NEEDS_CONFIRMATION`.

## 7. Target State: ML, What-If, Decision Engine and Gemini

These are **PLANNED** workflows in the current source inventory:

- **ML:** No production prediction endpoint/model is recorded. Historical research scores are not current service guarantees.
- **What-If:** No live scenario UI/API is recorded. A future simulation must show inputs, model/version, assumptions, uncertainty only if validated, and extrapolation warnings. It is not causal proof or campaign execution.
- **Decision Engine:** No deterministic decision service is recorded. Future thresholds/rules require owner approval; a human makes the final decision.
- **Gemini Advisor:** No advisor integration is recorded. Future Gemini use is an optional backend explanation of permitted, validated results; it must not calculate official KPI, override model/decision status, or access DB/CRM directly.

## 8. Decisions required before approval

Before this draft becomes a user-facing guide, confirm actual deployment URL, verified test/install procedure, frontend availability, authentication and user onboarding, role grants, CRM state names, data freshness, export/privacy rules, and support contact. Update each instruction only after its behavior is implemented and verified.

