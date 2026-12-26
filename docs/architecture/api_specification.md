# API Specification — Marketing Intelligence Platform

**Version:** 1.0  
**Last updated:** 2026-11-13  
**Status:** DRAFT  
**Document owner:** Project maintainer (name to be assigned)  
**Source of truth:** [Marketing Intelligence System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md) for target; inspected router/schema/service source for current definitions  
**References:** [Documentation Index](../README.md), [Project Overview](../00_Project_Overview/project_overview.md), [System Architecture](../02_System_Architecture/system_architecture.md), [Database Design](../03_Database_Design/database_design.md), [SRS](../01_SRS/software_requirements_specification.md), [Role-Permission Matrix](../08_CRM_RBAC/role_permission_matrix.md), [CRM Workflow](../08_CRM_RBAC/crm_workflow.md)

> The CURRENT API section is a static source inventory. No application, API request, test, or database was run/accessed for this document. `Source: IMPLEMENTED` does not imply runtime verification; all listed runtime results are `UNVERIFIED` here. TARGET API entries are proposals only.

## 1. Conventions and status

- Current API prefix is `/api/v1`, set by `settings.api_v1_str` in `backend/app/core/config.py` and applied in `backend/app/main.py`.
- Current method/path/parameters/response models below come only from registered FastAPI routes and their source schemas.
- `IMPLEMENTED (source)` = route/function and schema are found in source. `UNVERIFIED (runtime)` = no runtime check in this task.
- Current Campaign responses are direct Pydantic list/object responses; do not wrap them in a new envelope or rename fields.
- Current Analytics responses use `{success, data, metadata}` models. Do not impose that shape on Campaign/System routes without a versioned compatibility decision.
- Proposed API IDs are documentation identifiers, not route names or existing code symbols.

## 2. CURRENT API — source-defined routes

### 2.1 System routes

| API ID | Method / path | Purpose and request | Response / status source | Router/function and service | Status |
|---|---|---|---|---|---|
| CUR-SYS-001 | `GET /` | API root information; no query/body | JSON object `{success, message, version, docs}`; normal 200. No explicit response model. | `backend/app/main.py::root`; no service | Source: `IMPLEMENTED`; runtime: `UNVERIFIED` |
| CUR-SYS-002 | `GET /health` | Executes `SELECT 1` using `get_db`; no query/body | 200 `{status: healthy, database: connected, app_name}` on success; 503 `{status: unhealthy, database: disconnected, app_name}` on SQLAlchemy error. No exception details returned. | `backend/app/main.py::health`; `backend/app/db/session.py::get_db` | Source: `IMPLEMENTED`; runtime: `UNVERIFIED` |

### 2.2 Campaign routes

Response fields are defined by `CampaignRead`, `CampaignWeeklyMetricRead`, and `CampaignDetailRead` in `backend/app/schemas/campaign.py`. Responses are direct JSON arrays/objects, without `{success,data,metadata}` envelope.

| API ID | Method / path | Request parameters | Response schema | Status codes evident in source | Router/function and service | Status |
|---|---|---|---|---|---|---|
| CUR-CAM-001 | `GET /api/v1/campaigns` | Optional query: `funnel`, `retargeting`, `audience`, `creative` (strings); no body | `list[CampaignRead]`: `id`, `campaign_id`, `funnel`, `retargeting`, `audience`, `creative` | 200 on normal response; no explicit route error | `backend/app/api/v1/endpoints/campaigns.py::get_campaigns`; SQL query is in router | Source: `IMPLEMENTED`; runtime: `UNVERIFIED` |
| CUR-CAM-002 | `GET /api/v1/campaigns/{campaign_id}` | Path string; numeric string resolves by DB integer `id`, otherwise uppercased campaign code; no body | `CampaignDetailRead`: CampaignRead fields plus `weekly_metrics: list[CampaignWeeklyMetricRead]` | 200; explicit 404 when no matching campaign | `.../campaigns.py::get_campaign_detail`; SQL query in router | Source: `IMPLEMENTED`; runtime: `UNVERIFIED` |
| CUR-CAM-003 | `GET /api/v1/campaigns/{campaign_id}/metrics` | Path string; numeric string resolves by DB integer `id`, otherwise uppercased campaign code; no body | `list[CampaignWeeklyMetricRead]`: `id`, `campaign_id_ref`, `record_date`, `audience_size`, `ctr`, `conversions`, `roas`, `spend`, `derived_revenue` | 200; explicit 404 for unknown campaign | `.../campaigns.py::get_campaign_metrics`; SQL query in router | Source: `IMPLEMENTED`; runtime: `UNVERIFIED` |

There are no source-defined Campaign create/update/delete routes in the inspected router. The SRS Campaign API capability should therefore be read as reporting/list/detail functionality only unless a later source review proves more.

### 2.3 Analytics routes

All current Analytics routes use response models declared in `backend/app/schemas/analytics.py`. The summary has no query filters. Five other routes accept `start_date` and `end_date` as optional ISO dates; bounds are inclusive and a reversed range is rejected with 422. Source validates request dates and routes call analytics service methods. All runtime outcomes remain unverified here.

| API ID | Method / path | Request parameters | Response schema and notable fields | Status codes evident in source | Router/function and service | Status |
|---|---|---|---|---|---|---|
| CUR-ANA-001 | `GET /api/v1/analytics/summary` | None | `AnalyticsSummaryResponse`: `success`, `data` (`total_campaigns`, `total_records`, `total_spend`, `total_conversions`, `total_revenue`, `average_ctr`, nullable `overall_roas`, nullable `overall_cpa`), `metadata` (`source`, `period_start`, `period_end`, CTR method, notes) | 200 on normal response | `.../analytics.py::get_summary` → `get_analytics_summary` | Source: `IMPLEMENTED`; runtime: `UNVERIFIED` |
| CUR-ANA-002 | `GET /api/v1/analytics/funnel` | Optional `start_date`, `end_date` (`YYYY-MM-DD`, inclusive) | `FunnelAnalyticsResponse`; each item has `funnel` plus shared breakdown KPI fields | 200; 422 invalid date/range | `.../analytics.py::get_funnel_analytics` → `get_grouped_analytics(group_by="funnel")` | Source: `IMPLEMENTED`; runtime: `UNVERIFIED` |
| CUR-ANA-003 | `GET /api/v1/analytics/audience` | Optional `start_date`, `end_date` (`YYYY-MM-DD`, inclusive) | `AudienceAnalyticsResponse`; item has `audience` plus shared fields | 200; 422 invalid date/range | `.../analytics.py::get_audience_analytics` → `get_grouped_analytics(group_by="audience")` | Source: `IMPLEMENTED`; runtime: `UNVERIFIED` |
| CUR-ANA-004 | `GET /api/v1/analytics/retargeting` | Optional `start_date`, `end_date` (`YYYY-MM-DD`, inclusive) | `RetargetingAnalyticsResponse`; item has `retargeting` plus shared fields | 200; 422 invalid date/range | `.../analytics.py::get_retargeting_analytics` → `get_grouped_analytics(group_by="retargeting")` | Source: `IMPLEMENTED`; runtime: `UNVERIFIED` |
| CUR-ANA-005 | `GET /api/v1/analytics/creative` | Optional `start_date`, `end_date` (`YYYY-MM-DD`, inclusive) | `CreativeAnalyticsResponse`; item has `creative` plus shared fields | 200; 422 invalid date/range | `.../analytics.py::get_creative_analytics` → `get_grouped_analytics(group_by="creative")` | Source: `IMPLEMENTED`; runtime: `UNVERIFIED` |
| CUR-ANA-006 | `GET /api/v1/analytics/timeline` | Optional `start_date`, `end_date` (`YYYY-MM-DD`, inclusive) | `AnalyticsTimelineResponse`; item has observed `date` plus shared fields, ascending by date | 200; 422 invalid date/range | `.../analytics.py::get_analytics_timeline` → `get_timeline_analytics` | Source: `IMPLEMENTED`; runtime: `UNVERIFIED` |

Shared breakdown fields: `record_count`, distinct `campaign_count`, `spend`, `conversions`, `derived_revenue`, nullable `blended_roas`, nullable `blended_cpa`, nullable `arithmetic_mean_weekly_ctr`, and nullable `mean_weekly_audience_size`. Revenue is calculated as `SUM(spend * roas)` and is derived. CTR is arithmetic mean across weekly observations, not pooled CTR. Timeline returns observed dates only. Empty breakdowns return an empty `data` list. Undefined ratios return null for zero denominator. Analytics error format for framework validation is FastAPI's default validation response; there is no universal current error envelope.

### 2.4 Current route totals and absent routes

The inspected current source declares **11 application routes**: 2 system + 3 Campaign + 6 Analytics. (`/docs` and `/redoc` are FastAPI-generated documentation pages, not application router functions.) No source route was found for authentication/users, Customer Portal, CRM/requests, assignment, interactions/appointments, ML, What-If, Decision Engine, Gemini, or reports/export. Their Phase 1 route examples are not current APIs.

## 3. TARGET API — proposed contracts

All endpoints in this section are proposals, not current routes, and remain `PLANNED` unless marked as reuse of an existing source endpoint. They require API/security review before implementation. `NEEDS_CONFIRMATION` permissions must not be granted by inference; refer to the [Role-Permission Matrix](../08_CRM_RBAC/role_permission_matrix.md). Schema names in this section are conceptual and do not claim Pydantic models exist.

### 3.1 Authentication and users

| API ID | Method / path | Purpose; roles | Request / response concept | Rule / FR | Implementation |
|---|---|---|---|---|---|
| TGT-AUTH-001 | `POST /api/v1/auth/register` | Create a customer account; Guest | Request `CustomerRegistration` (email, credential, profile); response safe `UserProfile` | Never return password/hash; duplicate and verification policy needs decision; FR-PW-003 | PLANNED |
| TGT-AUTH-002 | `POST /api/v1/auth/login` | Authenticate; Guest | Request `LoginCredentials`; response `SessionToken + UserProfile` | Token/session expiry, refresh, lockout and MFA policy `NEEDS_CONFIRMATION`; FR-PW-003 | PLANNED |
| TGT-AUTH-003 | `GET /api/v1/auth/me` | Read own authenticated profile; authenticated roles | Response `UserProfile` | Caller identity comes from verified backend credentials; FR-CP-001 | PLANNED |

### 3.2 Customer Portal

| API ID | Method / path | Purpose; roles | Request / response concept | Rule / FR | Implementation |
|---|---|---|---|---|---|
| TGT-CUS-001 | `GET /api/v1/customers/me` | Read own profile; Customer | Response `CustomerProfile` | Own-account scope only; FR-CP-001 | PLANNED |
| TGT-CUS-002 | `PATCH /api/v1/customers/me` | Update permitted own profile fields; Customer | Request `CustomerProfileUpdate`; response `CustomerProfile` | Writable fields and verification policy `NEEDS_CONFIRMATION`; FR-CP-001 | PLANNED |
| TGT-CUS-003 | `GET /api/v1/customers/me/consultation-requests` | List own requests; Customer | Optional approved status/date filters; response paginated `CustomerRequestList` | Own records only; pagination/filter contract to approve; FR-CP-002/003 | PLANNED |
| TGT-CUS-004 | `GET /api/v1/customers/me/consultation-requests/{request_id}` | Read one own request; Customer | Response `CustomerRequestDetail` with customer-visible fields only | Return not-found/forbidden behavior must not leak other account existence; FR-CP-003 | PLANNED |

### 3.3 CRM and consultation requests

| API ID | Method / path | Purpose; roles | Request / response concept | Rule / FR | Implementation |
|---|---|---|---|---|---|
| TGT-CRM-001 | `POST /api/v1/consultation-requests` | Submit a request; Guest, Customer | Request `ConsultationRequestCreate` with contact/context and one-or-more service identifiers; response `ConsultationRequestReceipt` | Authenticated request links to existing customer; exact fields/validation/duplicate handling and initial state `NEEDS_CONFIRMATION`; FR-PW-002/CP-002 | PLANNED |
| TGT-CRM-002 | `GET /api/v1/consultation-requests` | List requests in authorized scope; Admin/Sales Manager; Sales Staff (assigned scope) | Optional approved filters and pagination; response `ConsultationRequestPage` | Scope enforced server-side; role mapping and filters refer to matrix; FR-AS-001/SW-001 | PLANNED |
| TGT-CRM-003 | `GET /api/v1/consultation-requests/{request_id}` | Read request; authorized CRM roles | Response `ConsultationRequestDetail` | Sales assignment scope; customer-visible projection for Customer route; FR-SW-001/AS-001/CP-003 | PLANNED |
| TGT-CRM-004 | `PATCH /api/v1/consultation-requests/{request_id}/status` | Update approved request state; assigned Sales Staff or Admin/Sales Manager | Request `RequestStatusChange`; response `RequestStatusView` | State enum, actor transitions, reasons are `NEEDS_CONFIRMATION`; preserve history; FR-SW-003/AS-003 | PLANNED |

### 3.4 Lead assignment

| API ID | Method / path | Purpose; roles | Request / response concept | Rule / FR | Implementation |
|---|---|---|---|---|---|
| TGT-ASG-001 | `POST /api/v1/consultation-requests/{request_id}/assignments` | Manually assign/reassign; Admin/Sales Manager | Request `AssignmentCreate` (selected staff id, optional approved reason); response `AssignmentRecord` | Human selects assignee; append history; no automatic distribution; exact Admin role mapping `NEEDS_CONFIRMATION`; FR-AS-002 | PLANNED |
| TGT-ASG-002 | `GET /api/v1/consultation-requests/{request_id}/assignments` | Read assignment history; Admin/Sales Manager; assigned Sales Staff as allowed | Response `AssignmentHistory` | Field visibility and Sales access to prior assignees `NEEDS_CONFIRMATION`; FR-AS-003 | PLANNED |

### 3.5 Customer interactions and appointments

| API ID | Method / path | Purpose; roles | Request / response concept | Rule / FR | Implementation |
|---|---|---|---|---|---|
| TGT-INT-001 | `POST /api/v1/consultation-requests/{request_id}/interactions` | Record care/contact; assigned Sales Staff; Admin/Sales Manager if permitted | Request `InteractionCreate`; response `InteractionRecord` | Assigned scope; customer-visible flag/content policy, taxonomy and fields `NEEDS_CONFIRMATION`; FR-SW-002 | PLANNED |
| TGT-INT-002 | `GET /api/v1/consultation-requests/{request_id}/interactions` | Read interactions; authorized CRM users or owning Customer projection | Response `InteractionList` | Filter internal content for customer; roles/fields per matrix; FR-CP-003/SW-002/AS-003 | PLANNED |
| TGT-APT-001 | `POST /api/v1/consultation-requests/{request_id}/appointments` | Create appointment; Customer or assigned Sales Staff as confirmed | Request `AppointmentCreate`; response `AppointmentView` | Booking actor, initial state, available slots and confirmation policy `NEEDS_CONFIRMATION`; FR-CP-003/SW-003 | PLANNED |
| TGT-APT-002 | `GET /api/v1/appointments` | List appointments in own/assigned/management scope | Approved date/status filters and pagination; response `AppointmentPage` | Scope and filters per matrix; FR-CP-003/SW-003/AS-003 | PLANNED |
| TGT-APT-003 | `PATCH /api/v1/appointments/{appointment_id}` | Update/cancel/reschedule appointment; permitted Customer/Sales/Admin roles to confirm | Request `AppointmentUpdate`; response `AppointmentView` | Allowed fields and state transitions `NEEDS_CONFIRMATION`; FR-SW-003/AS-003 | PLANNED |

### 3.6 Campaign management and Marketing Analytics

| API ID | Method / path | Purpose; roles | Request / response concept | Rule / FR | Implementation |
|---|---|---|---|---|---|
| TGT-CAM-001 | `GET /api/v1/campaigns` | Reuse current configuration list; authorized Intelligence users | Existing filters `funnel`, `retargeting`, `audience`, `creative`; current `list[CampaignRead]` unchanged | No contract change proposed; permissions need auth decision; FR-MI-003 | Source route implemented; runtime unverified |
| TGT-CAM-002 | `GET /api/v1/campaigns/{campaign_id}` | Reuse current detail | Existing path; current `CampaignDetailRead` unchanged | Preserve field names/shape; FR-MI-003 | Source route implemented; runtime unverified |
| TGT-CAM-003 | `GET /api/v1/campaigns/{campaign_id}/metrics` | Reuse current weekly metrics | Existing path; current `list[CampaignWeeklyMetricRead]` unchanged | Weekly observation semantics; FR-MI-003 | Source route implemented; runtime unverified |
| TGT-ANA-001 | `GET /api/v1/analytics/summary` | Reuse current KPI summary; permitted Intelligence roles | Current `AnalyticsSummaryResponse`; no added parameters | Preserve current contract and formula/provenance; FR-MI-001 | Source route implemented; runtime unverified |
| TGT-ANA-002 | `GET /api/v1/analytics/funnel` | Reuse current funnel breakdown | Current date filters/response schema | Inclusive date bounds; descriptive only; FR-MI-002 | Source route implemented; runtime unverified |
| TGT-ANA-003 | `GET /api/v1/analytics/audience` | Reuse current audience breakdown | Current date filters/response schema | Audience size is mean weekly value; FR-MI-002 | Source route implemented; runtime unverified |
| TGT-ANA-004 | `GET /api/v1/analytics/retargeting` | Reuse current retargeting breakdown | Current date filters/response schema | Group KPIs are not an automatic lift/causal claim; FR-MI-002 | Source route implemented; runtime unverified |
| TGT-ANA-005 | `GET /api/v1/analytics/creative` | Reuse current creative breakdown | Current date filters/response schema | Group KPIs are descriptive; FR-MI-002 | Source route implemented; runtime unverified |
| TGT-ANA-006 | `GET /api/v1/analytics/timeline` | Reuse current observed weekly timeline | Current date filters/response schema | Do not invent gaps/dates; FR-MI-002 | Source route implemented; runtime unverified |

No campaign create/update/delete API is proposed; target campaign mutation requirements and roles are not established by the current SRS. Current Campaign contract remains unchanged.

### 3.7 Machine Learning

| API ID | Method / path | Purpose; roles | Request / response concept | Rule / FR | Implementation |
|---|---|---|---|---|---|
| TGT-ML-001 | `POST /api/v1/ml/predictions` | Run supported prediction; Marketing Analyst, other roles only if matrix grants | Request `CampaignPredictionInput`; response `PredictionResult` with target, values, model/version and limitations | Supported target/feature schema and evaluation gate must be approved; no CRM conversion from campaign dataset; FR-MI-004 | PLANNED |
| TGT-ML-002 | `GET /api/v1/ml/models` | Read permitted model metadata; Marketing Analyst; Marketing Manager summary only if approved | Response `ModelCatalog`/`ModelMetadataSummary` | Do not expose artifacts/secrets; role scope `NEEDS_CONFIRMATION`; FR-MI-004 | PLANNED |

### 3.8 What-If Scenario

| API ID | Method / path | Purpose; roles | Request / response concept | Rule / FR | Implementation |
|---|---|---|---|---|---|
| TGT-WIF-001 | `POST /api/v1/what-if/scenarios` | Evaluate a conditional scenario; Marketing Analyst; other roles only if granted | Request `ScenarioInput`; response `ScenarioResult` with assumptions, estimate, observed range context and extrapolation warnings | Not causal proof or proven optimal budget; persistence and input range `NEEDS_CONFIRMATION`; FR-MI-005 | PLANNED |

### 3.9 Decision Engine

| API ID | Method / path | Purpose; roles | Request / response concept | Rule / FR | Implementation |
|---|---|---|---|---|---|
| TGT-DEC-001 | `POST /api/v1/decisions/evaluate` | Evaluate approved deterministic rules; Marketing Analyst; other roles by permission | Request `DecisionEvaluationInput` containing validated references/values; response `DecisionResult` with rule version, status, reasons | Thresholds/rules must be approved and server-owned; Gemini cannot override; human final decision; FR-MI-006 | PLANNED |

### 3.10 Gemini integration

| API ID | Method / path | Purpose; roles | Request / response concept | Rule / FR | Implementation |
|---|---|---|---|---|---|
| TGT-GEM-001 | `POST /api/v1/decision-explanations` | Request explanation of a validated result; permitted roles only | Request `ExplanationRequest` referencing backend-validated result; response `Explanation` plus availability/limitations | Backend mediates minimum data; no direct DB/CRM access; no KPI/prediction/decision mutation; FR-MI-007 | PLANNED |

### 3.11 Reports and export

| API ID | Method / path | Purpose; roles | Request / response concept | Rule / FR | Implementation |
|---|---|---|---|---|---|
| TGT-RPT-001 | `GET /api/v1/reports/analytics` | Export authorized analytics report; Intelligence roles after permission confirmation | Approved date/group filters; CSV or other approved file response | Exact format, fields, pagination/streaming, permission and sensitive-data policy `NEEDS_CONFIRMATION`; FR-MI-008 | PLANNED |

## 4. API design rules for target development

1. Keep `/api/v1` versioning. A breaking response change requires an explicit compatibility plan, a new version or another approved migration strategy; do not silently alter current Campaign fields/shape.
2. Use HTTP methods by operation semantics and validate path/query/body with typed schemas. Current Analytics date parsing/range validation is already source-defined; do not claim other filters exist unless source adds them.
3. Enforce authentication, ownership, assignment and role permissions in the backend. The proposed permission for each route must match the canonical matrix; `NEEDS_CONFIRMATION` blocks granting access.
4. Current error responses are not uniform: route-specific 404 `detail`, FastAPI validation errors, and Health's custom 503 body. Do not wrap/rename current responses as part of documentation. A future common error envelope is a proposal requiring compatibility approval.
5. For new endpoints, a consistent envelope may be considered, but must be approved and specified per route before implementation. It must not be retrofitted onto current Campaign endpoints without an explicit versioning decision.
6. Collections may need pagination at scale, but current Campaign endpoints do not implement it. Pagination mechanism, defaults and limits are `NEEDS_CONFIRMATION`; do not imply current pagination.
7. Filtering must state semantics (date inclusivity, allowed fields, ordering). Empty analytics results return an empty list in the current source model; do not invent rows.
8. Never expose SQL, credentials, DB URLs, internal stack traces, raw secrets, or unauthorized CRM fields in responses.
9. Keep observed, derived, predicted, simulated, deterministic decision and generated explanation data distinct in response schemas and provenance.

## 5. Source/document discrepancies and unresolved items

- Historical Phase 1 API design lists many Auth, CRM, appointments, ML, What-If and reports routes that are not registered in current backend routers. They are target/history, not Current API.
- Historical Campaign examples include sorting/ranking not present in the current Campaign router; current list supports only the four categorical filters and orders by `Campaign.id`.
- `docs/00_Project_Overview/project_overview.md` and audit history are dated snapshots. Recheck any claims such as startup `create_all` against the current `main.py`; current inspected `main.py` contains no such call.
- Runtime verification of all source-defined endpoints remains `UNVERIFIED` for this task. No application/test was run.
- Target routes for auth, CRM, ML, What-If, Decision, Gemini and Reports have conceptual path/schema proposals only. The owner must approve them before treating them as API contracts.
- Role mapping, CRM state/error semantics, authentication policy, pagination, campaign mutation needs, report format and optional persistence are unresolved.

## 6. References

- [System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)
- [Project Overview](../00_Project_Overview/project_overview.md)
- [SRS](../01_SRS/software_requirements_specification.md)
- [System Architecture](../02_System_Architecture/system_architecture.md)
- [Database Design](../03_Database_Design/database_design.md)
- [Role-Permission Matrix](../08_CRM_RBAC/role_permission_matrix.md)
- [CRM Workflow](../08_CRM_RBAC/crm_workflow.md)
- [Workspace Requirements](../09_UI_UX_Workspaces/workspace_requirements.md)
- [Historical Phase 1 API design](../phase-1/api_design.md)
- Current source: `backend/app/main.py`, `backend/app/api/v1/`, `backend/app/services/`, `backend/app/schemas/`, `backend/app/models/`, `backend/app/core/config.py`, `backend/app/db/session.py`.
