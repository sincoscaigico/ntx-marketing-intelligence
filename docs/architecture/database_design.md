# Database Design — Marketing Intelligence Platform

**Version:** 1.0  
**Last updated:** 2026-11-13  
**Status:** DRAFT  
**Document owner:** Project maintainer (name to be assigned)  
**Source of truth:** [Marketing Intelligence System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md) for target; inspected ORM source for current definitions  
**References:** [Documentation Index](../README.md), [Project Overview](../00_Project_Overview/project_overview.md), [System Architecture](../02_System_Architecture/system_architecture.md), [SRS](../01_SRS/software_requirements_specification.md), [CRM Workflow](../08_CRM_RBAC/crm_workflow.md)

> Read-only source review only. The physical `backend/platform.db` file was not opened, queried, hashed, or modified. “Current ORM” below means the SQLAlchemy declarations in source; physical database conformance is `UNVERIFIED`.

## 1. Current Database Design — ORM source

### 1.1 Configuration and connection lifecycle

- `backend/app/core/config.py` defines `Settings.database_url`; default is a SQLite URL pointing to the project-authorized primary path `backend/platform.db`.
- Pydantic Settings permits configuration via environment (normally `DATABASE_URL`) and a `.env` at `backend/.env`. The file/value was not read; the effective runtime URL is therefore `UNVERIFIED`.
- `backend/app/db/session.py` creates a SQLAlchemy engine and `SessionLocal` at module import. SQLite gets `check_same_thread=False`, and a connect event enables `PRAGMA foreign_keys=ON`.
- `get_db()` creates a session, yields it, then closes it in `finally`.
- For a non-memory SQLite URL, the session module attempts to create the parent directory. No database operation or application startup occurred in this audit.
- Current inspected `backend/app/main.py` has no `create_all` or migration invocation. Physical schema and deployed schema version are `UNVERIFIED`.

### 1.2 ORM tables

#### `campaigns` — model `Campaign`

Source: `backend/app/models/campaign.py`.

| Column | SQLAlchemy type | Key / constraint | Nullable | Default |
|---|---|---|---|---|
| `id` | Integer (inferred by SQLAlchemy from integer PK annotation) | Primary key | No (primary key) | Database-generated integer PK behavior; exact physical behavior unverified |
| `campaign_id` | `String(50)` | Unique; indexed | No | None |
| `funnel` | `String(20)` | — | No | None |
| `retargeting` | `String(30)` | — | No | None |
| `audience` | `String(50)` | — | No | None |
| `creative` | `String(20)` | — | No | None |
| `created_at` | `DateTime` | — | No | Server default `CURRENT_TIMESTAMP` |

Relationship: `Campaign.weekly_metrics` is one-to-many to `CampaignWeeklyMetric`, `back_populates="campaign"`, with ORM cascade `all, delete-orphan`. The ORM relationship behavior is source-defined; physical FK behavior is defined on the child model below.

#### `campaign_weekly_metrics` — model `CampaignWeeklyMetric`

Source: `backend/app/models/campaign_weekly_metric.py`.

| Column | SQLAlchemy type | Key / constraint | Nullable | Default |
|---|---|---|---|---|
| `id` | Integer (inferred from integer PK annotation) | Primary key | No (primary key) | Database-generated integer PK behavior; exact physical behavior unverified |
| `campaign_id_ref` | Integer | FK → `campaigns.id`, `ON DELETE CASCADE`; indexed | No | None |
| `record_date` | `Date` | Part of unique constraint; indexed | No | None |
| `audience_size` | `Integer` | — | No | None |
| `ctr` | `Float` | — | No | None |
| `conversions` | `Integer` | — | No | None |
| `roas` | `Float` | — | No | None |
| `spend` | `Float` | — | No | None |
| `derived_revenue` | `Float` | — | No | None |
| `created_at` | `DateTime` | — | No | Server default `CURRENT_TIMESTAMP` |

Table constraint: unique (`campaign_id_ref`, `record_date`), named `uq_campaign_week_date`. Relationship: many-to-one `campaign` back to `Campaign.weekly_metrics`.

### 1.3 Current database status and naming discrepancy

The source model table names are exactly `campaigns` and `campaign_weekly_metrics`. The historical Phase 1 database design uses `campaign_metrics`; that is a historical design name and must not be mistaken for the current ORM table name. No rename or migration is proposed here.

The owner-designated primary DB is `backend/platform.db`. No direct inspection of its catalog, tables, rows, constraints, or migration state was made. Therefore, the on-disk schema matching the ORM is **UNVERIFIED**. Any source audit's earlier physical DB findings are dated evidence and not a new confirmation in this task.

## 2. Target Database Design — logical proposal

This section describes candidate logical entities to support the System Brief. It is not the current schema, DDL, migration request, or approval to add tables. Field names/types, retention, uniqueness, soft-delete, audit and exact role representation require review. Keep the current campaigns data model distinct from CRM identity unless an approved source/attribution key exists.

| Target entity | Purpose and candidate fields (illustrative) | Candidate keys/relations | Integrity and open decisions |
|---|---|---|---|
| `users` | Authentication identity: id, email, password hash, name, phone, active flag, timestamps | PK `id`; unique normalized email | Hashing/auth lifecycle, normalization and account recovery require security design. |
| `roles` | Named role/profile: id, code, display name | PK `id`; unique code | Exact codes and whether Admin/Sales Manager or Marketing Manager are roles/profiles: `NEEDS_CONFIRMATION`. |
| `permissions` | Stable permission identifiers and descriptions | PK `id`; unique permission code | Permission vocabulary is not finalized. |
| `user_roles` | User-to-role/profile assignment | Composite/individual PK; FKs to users and roles | Whether users may have multiple roles and effective-date/audit policy: `NEEDS_CONFIRMATION`. |
| `role_permissions` | Role/profile-to-permission mapping | Composite/individual PK; FKs to roles and permissions | Must implement only owner-approved matrix decisions. |
| `customers` | Customer identity/profile if separated from authentication: id, contact/profile fields, timestamps | PK `id`; possible FK to users | Whether customer is a user subtype or separate entity, duplicate matching, consent/privacy: `NEEDS_CONFIRMATION`. |
| `employees` | Staff profile and active organizational status | PK `id`; possible FK to users | Employee vs user ownership and role source: `NEEDS_CONFIRMATION`. |
| `services` | Catalog of the eight selected services: id, name/code, description, active flag | PK `id`; unique code | Catalog lifecycle and history of service changes require decision. |
| `consultation_requests` | Request details, customer link if authenticated, submitter/contact snapshot, status, timestamps | PK `id`; optional FK to customers/users | State names/transitions and contact snapshot policy require approval; no CRM conversion label implied. |
| `consultation_request_services` | Many-to-many selected services per request | PK may be composite; FKs to consultation_requests and services | Unique request/service pair; deletion and service snapshot behavior need confirmation. |
| `lead_assignments` | Append-only assignment/reassignment events: request, prior/new assignee, actor, time, optional reason | PK `id`; FKs to request and employee/user | Preserve history; exact actor/assignee nullability and reason policy require decision. |
| `consultation_histories` | Request state/action history: actor, prior/new state, time, note/reference | PK `id`; FKs to request and user | Do not invent state values; audit coverage/retention require approval. |
| `customer_interactions` | Contact/care events with type, time, actor, content, customer-visible flag | PK `id`; FKs to customer/request/user | Interaction taxonomy, internal vs visible fields, attachments and retention: `NEEDS_CONFIRMATION`. |
| `appointments` | Scheduled consultation and permitted meeting details/status | PK `id`; FKs to request/customer/assigned employee as approved | Booking, status, reschedule/cancel/conflict rules require confirmation. |
| `audit_logs` | Important security/operational actions with actor, action, entity reference, time and safe metadata | PK `id`; actor FK policy to decide | Immutability, redaction, retention, access and transaction strategy require security review. |
| `campaigns` | Current campaign configuration entity | Existing current ORM definition; PK `id` | Preserve current source table/contract; any changes require separate review. |
| `campaign_weekly_metrics` | Current weekly campaign observations and derived revenue field | Existing current ORM definition; FK campaign | Preserve weekly granularity/unique campaign-date; do not equate rows with independent campaigns. |
| `ml_model_metadata` (optional) | Model identifier/version, target, features, validation protocol/metrics, artifact reference, trained-at | PK `id`; unique version/key as approved | Whether metadata belongs in DB or versioned files and what metrics are approved: `NEEDS_CONFIRMATION`. |
| `prediction_records` (optional) | Prediction request/result provenance for reproducibility: model ref, inputs reference, outputs, requester/time | PK `id`; FK model/user subject to policy | PII, retention, whether to persist predictions, and target semantics require approval. Never infer CRM purchase outcomes from current ads dataset. |
| `what_if_scenarios` (optional) | User scenario assumptions and simulated output/provenance | PK `id`; FKs user/model where permitted | Persistence vs stateless calculation, retention, access scope, and output fields require confirmation. Simulation is not causal evidence. |

No table is proposed for storing Gemini as an authority. If explanation audit is required, its retention/content and privacy treatment must be separately approved; never store secrets or unnecessary CRM/PII in prompts/logs.

## 3. ERD

### 3.1 Current ORM relationship

```mermaid
erDiagram
    CAMPAIGNS ||--o{ CAMPAIGN_WEEKLY_METRICS : has_weekly_observations
    CAMPAIGNS {
        int id PK
        string campaign_id UK
        string funnel
        string retargeting
        string audience
        string creative
        datetime created_at
    }
    CAMPAIGN_WEEKLY_METRICS {
        int id PK
        int campaign_id_ref FK
        date record_date
        int audience_size
        float ctr
        int conversions
        float roas
        float spend
        float derived_revenue
        datetime created_at
    }
```

This diagram represents ORM declarations only. Physical database correspondence is `UNVERIFIED`.

### 3.2 Target logical relationship proposal

```mermaid
erDiagram
    USERS ||--o{ USER_ROLES : assigned
    ROLES ||--o{ USER_ROLES : contains
    ROLES ||--o{ ROLE_PERMISSIONS : grants
    PERMISSIONS ||--o{ ROLE_PERMISSIONS : included
    USERS o|--o| CUSTOMERS : may_represent
    USERS o|--o| EMPLOYEES : may_represent
    CUSTOMERS ||--o{ CONSULTATION_REQUESTS : owns
    CONSULTATION_REQUESTS ||--o{ CONSULTATION_REQUEST_SERVICES : selects
    SERVICES ||--o{ CONSULTATION_REQUEST_SERVICES : selected_for
    CONSULTATION_REQUESTS ||--o{ LEAD_ASSIGNMENTS : assignment_history
    EMPLOYEES o|--o{ LEAD_ASSIGNMENTS : assigned_employee
    USERS ||--o{ LEAD_ASSIGNMENTS : assignment_actor
    CONSULTATION_REQUESTS ||--o{ CONSULTATION_HISTORIES : history
    USERS o|--o{ CONSULTATION_HISTORIES : actor
    CONSULTATION_REQUESTS ||--o{ CUSTOMER_INTERACTIONS : has
    USERS o|--o{ CUSTOMER_INTERACTIONS : records
    CONSULTATION_REQUESTS ||--o{ APPOINTMENTS : schedules
    EMPLOYEES o|--o{ APPOINTMENTS : assigned_to
    CAMPAIGNS ||--o{ CAMPAIGN_WEEKLY_METRICS : has_weekly_observations
    ML_MODEL_METADATA o|--o{ PREDICTION_RECORDS : describes
    USERS o|--o{ PREDICTION_RECORDS : requests
    USERS o|--o{ WHAT_IF_SCENARIOS : creates
    ML_MODEL_METADATA o|--o{ WHAT_IF_SCENARIOS : may_reference
```

**Target ERD caveat:** every entity and relation in this diagram is a proposal, not current schema. In particular, `customers` as a user subtype, assignment actor/assignee details, optional model/scenario persistence, and role-permission cardinality need approval. No CRM-to-campaign FK is proposed.

## 4. Database safety rules

- Do not use `drop_all` in ordinary development, startup, or deployment workflows.
- Do not execute a seed script without explicit approval, a verified target database, and an isolated safety plan; never seed the primary DB by default.
- No migration is performed or authorized by this documentation phase.
- Tests must use isolated in-memory or dedicated test databases and must fail safely if they resolve to the primary database.
- Before any future schema change, verify and record the target DB, create and verify a backup, review the migration, and test against an isolated copy first. Do not restore by blind overwrite.
- Preserve `backend/platform.db` as the project-designated primary current database. Do not create, rename, move, or replace it to match historical documentation.
- PostgreSQL is not the current database choice for stabilization. Use it only after an approved migration design, backup/recovery plan, and migration/test plan.
- Do not treat ORM metadata or `create_all` as a substitute for reviewed versioned migrations in a production change.

## 5. Unverified items and decisions

- Physical schema of `backend/platform.db`, row contents, SQLite version, PRAGMA state, and DB file health were not inspected.
- Effective `DATABASE_URL` at runtime is unknown because environment and `.env` values were not read.
- No Alembic configuration/revision inventory was established as part of this source read; package declaration alone is not migration support.
- Target role schema, CRM state enum, visibility fields, audit/retention, soft deletion, request-service snapshot policy, and optional prediction/scenario persistence need owner/security review.
- Historical Phase 1 uses `campaign_metrics`; current ORM uses `campaign_weekly_metrics`. Do not rename either based solely on this discrepancy.

## 6. References

- [System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)
- [Project Overview](../00_Project_Overview/project_overview.md)
- [System Architecture](../02_System_Architecture/system_architecture.md)
- [SRS](../01_SRS/software_requirements_specification.md)
- [CRM Workflow](../08_CRM_RBAC/crm_workflow.md)
- [Role-Permission Matrix](../08_CRM_RBAC/role_permission_matrix.md)
- [Historical Phase 1 database design](../phase-1/database_design.md)
- [Current ORM source: Campaign](../../backend/app/models/campaign.py)
- [Current ORM source: CampaignWeeklyMetric](../../backend/app/models/campaign_weekly_metric.py)
