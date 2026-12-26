# System Architecture — Marketing Intelligence Platform

**Version:** 1.0  
**Last updated:** 2026-11-13  
**Status:** DRAFT  
**Document owner:** Project maintainer (name to be assigned)  
**Source of truth:** [Marketing Intelligence System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)  
**References:** [Documentation Index](../README.md), [Project Overview](../00_Project_Overview/project_overview.md), [SRS](../01_SRS/software_requirements_specification.md), [Database Design](../03_Database_Design/database_design.md), [API Specification](../04_API_Specification/api_specification.md), [Role-Permission Matrix](../08_CRM_RBAC/role_permission_matrix.md), [Workspace Requirements](../09_UI_UX_Workspaces/workspace_requirements.md)

> This document records source-level facts and a separate target design. It does not assert runtime verification, inspect the physical database, or authorize software/schema changes. The System Brief is authoritative for target product scope.

## 1. Architecture overview

### Target architecture

The approved direction is a **Modular Monolith**: one platform, one backend, one authentication/authorization system, and one logical database serving five workspaces:

1. Public Website.
2. Customer Portal.
3. Sales Workspace.
4. Admin / Sales Operations Workspace.
5. Marketing Intelligence Workspace.

Workspaces are role-oriented areas of one product, not separate applications or independently deployed services. Marketing Intelligence is the academic/technical focus; CRM and the website support consultation operations.

### Current architecture

The inspected source shows a FastAPI application with Campaign and Analytics routers, SQLAlchemy models for campaigns and weekly campaign metrics, Pydantic response schemas, and an SQLAlchemy session/engine module. No frontend implementation, authentication/RBAC module, CRM module, production ML inference service, What-If engine, Decision Engine, Gemini integration, or report/export service was found in the inspected source inventory. Those components appear only in target documents and are not included as current components below.

## 2. Current Architecture — source evidence

```mermaid
flowchart LR
    Client[HTTP client / API consumer]
    App[FastAPI app<br/>root and health]
    V1[API v1 router]
    CampaignAPI[Campaign router]
    AnalyticsAPI[Analytics router]
    CampaignService[Campaign query logic<br/>inside router]
    AnalyticsService[Analytics service]
    Schemas[Pydantic response schemas]
    Session[get_db / SessionLocal]
    Engine[SQLAlchemy engine<br/>created at module import]
    SQLite[(SQLite default path<br/>backend/platform.db)]
    Models[Campaign and CampaignWeeklyMetric ORM]

    Client --> App
    App --> V1
    V1 --> CampaignAPI
    V1 --> AnalyticsAPI
    CampaignAPI --> CampaignService
    AnalyticsAPI --> AnalyticsService
    CampaignAPI --> Schemas
    AnalyticsAPI --> Schemas
    CampaignService --> Session
    AnalyticsService --> Session
    Session --> Engine
    Engine --> SQLite
    Models -. maps .-> SQLite
```

The source layout places campaign query operations in the router rather than in a separate Campaign service. Analytics aggregation is in `backend/app/services/analytics_service.py`. The schema/ORM mapping is evidence of intended database structure; without opening the DB file it does not prove that the physical database currently has exactly that schema.

### Current component inventory

| Component | Source evidence | Current status / verification limit |
|---|---|---|
| FastAPI application | `backend/app/main.py` | Source-defined; not launched in this task. Defines `GET /`, `GET /health`, and includes API v1 router. |
| API v1 registration | `backend/app/api/v1/api.py` | Includes Campaign and Analytics routers. |
| Campaign endpoints | `backend/app/api/v1/endpoints/campaigns.py` | Three GET routes source-defined; business query logic is in router functions. |
| Analytics endpoints | `backend/app/api/v1/endpoints/analytics.py` | Six GET routes source-defined; date validation/response assembly are in router. |
| Analytics service | `backend/app/services/analytics_service.py` | Summary, grouped and timeline SQL queries source-defined. Runtime is unverified. |
| Pydantic schemas | `backend/app/schemas/campaign.py`, `analytics.py` | Response schemas source-defined. No request body schemas are used by current routes. |
| ORM models | `backend/app/models/campaign.py`, `campaign_weekly_metric.py` | Two model classes and a one-to-many relationship source-defined. |
| Engine/session | `backend/app/db/session.py` | Engine/session factory created when module imports; `get_db` yields and closes a Session. |
| Settings | `backend/app/core/config.py` | `DATABASE_URL` can override `database_url` through Pydantic Settings environment handling or backend `.env`; `.env` contents were not read. Default URL resolves to `backend/platform.db`. |
| Authentication/RBAC and CRM | No corresponding modules/routes/models found in inspected `backend/app` inventory | Target only / not implemented in inspected source. |
| Frontend | Project Overview inventory records no frontend source/package files | Target React/Vite only; no current UI is represented in diagram. |
| Runtime/deployment | No runtime checks performed | Startup success, endpoint behavior against an actual configured DB, and physical schema are unverified. |

## 3. Target Architecture

```mermaid
flowchart TB
    subgraph Workspaces[One product: five workspaces]
      Public[Public Website]
      Portal[Customer Portal]
      Sales[Sales Workspace]
      Ops[Admin / Sales Operations]
      MI[Marketing Intelligence Workspace]
    end
    Web[React + Vite frontend direction]
    API[FastAPI modular-monolith backend]
    Auth[Authentication and backend-enforced RBAC]
    CRM[CRM services<br/>requests, assignment, care, appointments]
    Analytics[Campaign analytics services]
    ML[Validated ML inference service]
    WhatIf[What-If simulation engine]
    Decision[Deterministic Decision Engine]
    Gemini[Optional Gemini explanation adapter]
    DB[(One logical database<br/>SQLite during stabilization)]
    CSV[(Read-only campaign source data)]
    Human[Human decision maker]

    Workspaces --> Web --> API
    API --> Auth
    API --> CRM
    API --> Analytics
    API --> ML
    API --> WhatIf
    API --> Decision
    API --> Gemini
    CRM --> DB
    Analytics --> DB
    Auth --> DB
    ML --> CSV
    Analytics --> CSV
    WhatIf --> ML
    WhatIf --> Decision
    Decision --> Gemini
    Gemini --> API
    API --> Human
    Human --> Web
```

This is a target boundary diagram, not a deployment or current-source diagram. The logical database remains one system database; any separate read-only raw-data storage shown is a data-source boundary, not another CRM database. The owner has designated `backend/platform.db` as the primary current database; it must be preserved. PostgreSQL may be considered only after an approved migration and test plan.

### Responsibility boundaries

- **Backend:** validates input, applies business rules and authorization, executes approved persistence/query operations, and validates outputs before returning them.
- **ML service:** produces predictions only from a trained/evaluated model for a supported target; reports model/version/limitations. It must not claim CRM conversion prediction using the current campaign dataset.
- **What-If engine:** evaluates explicit scenario assumptions using supported model/data; simulation is not causal evidence or proof of optimal budget.
- **Decision Engine:** applies deterministic, owner-approved rules and owns the official decision status/reasons.
- **Gemini integration:** optional backend-mediated explanation of minimum necessary, already validated outputs. It does not query the database or CRM directly, compute official KPIs, alter ML output, or override the Decision Engine.
- **Human:** retains responsibility for the final business decision.
- **Frontend/workspaces:** present role-appropriate views; they do not replace backend authorization.

## 4. Data flows

### Current source-defined flows

1. An HTTP caller reaches the FastAPI root/system route or API v1 router.
2. Campaign endpoints issue SQLAlchemy selects for campaign configurations, one campaign with weekly metrics, or one campaign's weekly metrics.
3. Analytics endpoints receive optional date query values (except summary), invoke the analytics service, and return Pydantic response models.
4. `get_db` creates a Session from the module-level `SessionLocal`, yields it to the endpoint, and closes it in `finally`.
5. `/health` executes read-only `SELECT 1`; source returns 200 healthy on success and 503 disconnected on SQLAlchemy error.

These are source code paths, not evidence from a live request. Current source does not define the CRM/ML/What-If/Decision/Gemini flows below.

### Target business and Intelligence flows

1. **Consultation intake:** Guest or Customer submits a request to the shared backend; a signed-in request is linked to the existing Customer. The request is stored with selected services. Exact initial state and validation rules remain unresolved.
2. **Manual assignment and care:** Admin/Sales Operations reviews the queue and chooses a Sales Staff member. Assignment history is appended. Sales Staff follows up within assigned scope and records interactions/appointments. Customer sees only their own permitted fields and customer-visible history.
3. **Campaign analysis:** Marketing Analyst requests campaign KPIs/breakdowns from approved campaign weekly data; backend computes and labels observed/derived metrics, preserving dataset limitations.
4. **ML prediction:** An authorized user submits supported configuration/features; backend validates them; ML service returns evaluated model outputs and limitations. No CRM customer outcome is inferred from the campaign data.
5. **What-If:** User supplies scenario parameters; backend checks bounds/assumptions; What-If calculates a conditional simulated result, distinct from observation and ML prediction.
6. **Decision:** Decision Engine evaluates backend-validated KPI/model/scenario values and emits deterministic status/reasons.
7. **Gemini explanation:** If requested and permitted, backend sends only necessary validated values and limitations to Gemini, validates the response, and returns it as explanatory text. Gemini has no direct DB/CRM access and does not change official outputs.
8. **Final action:** A human reviews the evidence and makes the final business decision; no real ad operations are automated.

## 5. Technology and deployment

| Area | Current source evidence | Target direction |
|---|---|---|
| Backend | Python source imports FastAPI; requirements declare FastAPI/Uvicorn. | Python + FastAPI/Uvicorn, modular monolith. |
| ORM/database | SQLAlchemy models/session; settings default to SQLite URL at `backend/platform.db`. | SQLAlchemy and one logical database; preserve SQLite during stabilization. |
| Configuration | Pydantic Settings reads environment and configured backend `.env`; the `database_url` field is environment-overridable. | Keep secrets/configuration external; exact deployment configuration is a separate decision. |
| Frontend | No frontend source/package files recorded in the Project Overview inventory. | React + Vite. |
| Database migrations | Requirements declare Alembic, but inspected source listing did not establish migration configuration/revisions. | Migration strategy only after schema inventory, backup, review, and isolated tests. |
| PostgreSQL | No readiness claim established. | Consider only after approved migration and test plan. |

`engine` is instantiated at import time in `backend/app/db/session.py`. The configured database parent directory may be created by that module for non-memory SQLite URLs. The database file itself was not accessed in this task. No `create_all` call appears in the current `backend/app/main.py` inspected here; this differs from a historical audit note and must not be resolved by assuming the older note is current.

## 6. Architecture risks and open decisions

- Runtime state of the backend and current routes is unverified in this documentation task.
- Physical SQLite schema was not inspected; ORM/source definitions are not proof of the on-disk schema.
- The engine is created during module import, so `DATABASE_URL` must be configured before importing the session module; runtime settings lifecycle is not tested here.
- CRM role identifiers, `ADMIN` vs `SALES_MANAGER`, and `MARKETING_MANAGER` role/profile remain `NEEDS_CONFIRMATION` (see [Role-Permission Matrix](../08_CRM_RBAC/role_permission_matrix.md)).
- CRM states, field visibility, assignment, appointment, retention and audit details remain unresolved (see [CRM Workflow](../08_CRM_RBAC/crm_workflow.md)).
- Model target/data and evaluated inference pipeline, scenario inputs/ranges, deterministic decision thresholds, and Gemini request/response validation require approved specifications.
- Current API errors do not share one uniform envelope; preserve them until a compatibility-safe versioning decision is approved.
- Historical architecture documents describe planned modules as if present and contain deployment assumptions; they remain historical, not source evidence.

## 7. References

- [System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)
- [Project Overview](../00_Project_Overview/project_overview.md)
- [SRS](../01_SRS/software_requirements_specification.md)
- [Database Design](../03_Database_Design/database_design.md)
- [API Specification](../04_API_Specification/api_specification.md)
- [Role-Permission Matrix](../08_CRM_RBAC/role_permission_matrix.md)
- [CRM Workflow](../08_CRM_RBAC/crm_workflow.md)
- [Workspace Requirements](../09_UI_UX_Workspaces/workspace_requirements.md)
- [Historical Phase 1 architecture](../phase-1/system_architecture.md)
