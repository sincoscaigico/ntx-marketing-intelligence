# Marketing Intelligence Platform — Project Overview

**Version:** 1.0  
**Last updated:** 2026-11-13  
**Status:** DRAFT  
**Document owner:** Project maintainer (name to be assigned)  
**Source of truth:** [Marketing Intelligence System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)  
**Scope:** Foundation overview for the approved documentation restructuring Phase 1. This document does not replace the System Brief or the historical research/audit records.

## 1. Project purpose and context

The Marketing Intelligence Platform (MIP) is a proposed web platform for marketing analysis and customer consultation operations. The graduation-project brief focuses on analyzing advertising campaign performance and supporting marketing decisions with Machine Learning. The target product combines Marketing Intelligence with CRM and consultation workflows in one platform and backend. The project deadline in the System Brief is 2026-12-27.

The System Brief defines the product target. It does not establish that target features are implemented. Statuses below are based on the source and repository inventory inspected for this overview; a documented design, historical report, dependency declaration, or test definition alone is not proof of a running feature.

## 2. Target product workspaces

The target is one system with five workspaces:

1. **Public Website** — service information and public consultation, registration, and login entry points.
2. **Customer Portal** — a signed-in customer’s profile, consultation requests, permitted interactions, appointments, and eligible insights.
3. **Sales Workspace** — assigned customers and requests, follow-up records, appointments, consultation progress, and permitted insights.
4. **Admin / Sales Operations Workspace** — unassigned request queue, manual assignment and reassignment, workload and CRM oversight, and operational audit history.
5. **Marketing Intelligence Workspace** — campaign overview and analysis, ML prediction, What-If exploration, Decision Recommendation/Gemini Advisor, and reports, subject to data and permission boundaries.

These are target workspaces, not five independent applications. The System Brief is the authority for their target workflows and access boundaries. No workspace frontend is present in the current repository inventory.

## 3. Architecture

### Current State

- A FastAPI application is defined in `backend/app/main.py` and includes versioned campaign and analytics routers.
- SQLAlchemy models define `Campaign` and `CampaignWeeklyMetric`; the database URL defaults to SQLite at `backend/platform.db` in `backend/app/core/config.py`.
- Analytics services query weekly campaign metrics. The current source includes a Summary API and grouped Funnel, Audience, Retargeting, Creative, and Timeline APIs.
- The raw campaign CSV and research scripts are present. The `frontend/` directory has no source or package files in the inspected inventory.
- This overview did not open or query the primary database. Its identity as `backend/platform.db` follows the project owner’s recorded decision and the current settings default; no database contents are asserted here.

### Target State

The System Brief calls for a **modular monolith**: one backend, one authentication system, and one logical database shared by role-specific workspaces. It names FastAPI/Uvicorn and SQLAlchemy, permits SQLite during stabilization, and says PostgreSQL should be considered only after an approved migration and test plan. React + Vite is the frontend direction. ML inference, What-If calculations, deterministic Decision Engine rules, and optional Gemini explanation belong behind backend boundaries. The target is not evidence these components exist today.

## 4. Marketing Intelligence capabilities and boundaries

Target capabilities include KPI overview; campaign, funnel, audience, retargeting, creative, and timeline analysis; evaluated ML predictions; conditional What-If scenarios; deterministic decision checks; optional Gemini explanations; and reports.

The dataset describes advertising campaign configurations and weekly observations. It does not identify CRM customers or attribute their service purchases. Accordingly, the current dataset cannot support claims that it predicts which CRM lead will buy a service. Scenario output must remain distinct from observed data and model predictions, show assumptions and extrapolation limits, and must not be presented as proven budget optimization. Gemini may explain validated backend results; it must not create official KPIs, override deterministic decisions, or access CRM/database data directly.

## 5. Current implementation inventory

| Capability | Status | Source/repository evidence and limit |
|---|---|---|
| FastAPI application and system routes | IMPLEMENTED | `backend/app/main.py` defines the app, root route, and DB-probing `/health`. Runtime was not started for this document task. |
| Campaign API | IMPLEMENTED | `backend/app/api/v1/endpoints/campaigns.py` defines list/filter, detail, and weekly-metric routes. |
| Analytics Summary | IMPLEMENTED | `backend/app/api/v1/endpoints/analytics.py`, `backend/app/services/analytics_service.py`, and `backend/app/schemas/analytics.py` define the endpoint and calculations. |
| Grouped Analytics APIs | IMPLEMENTED (source) / UNVERIFIED (runtime) | Current source defines `/funnel`, `/audience`, `/retargeting`, `/creative`, and `/timeline`, with date bounds and response schemas. Endpoint definitions are implementation evidence only. The pytest attempt did not complete collection, and successful runtime checks are not established. |
| Database configuration and campaign ORM | IMPLEMENTED | `backend/app/core/config.py`, `backend/app/db/session.py`, and the two campaign model files define SQLite configuration, sessions, and ORM entities. This is not a fresh inspection of the database file contents. |
| Dataset inspection and ML feasibility research | PARTIAL | `ml/` contains inspection, metric validation, feasibility, and verification scripts; historical Phase 1 reports contain study results. They do not constitute a production training/inference service, and reported experiment metrics have not been rerun for this overview. |
| Test suite and isolated DB fixtures | UNVERIFIED | `tests/conftest.py` defines an in-memory SQLite fixture and blocks use of the configured app engine. Test files exist, but tests were not run for this documentation task. During the environment audit on 2026-11-13, `.venv-codex311` could not start because its Python 3.11 base executable was unavailable in that execution environment; this is an environment-specific observation, not a permanent project limitation. |
| Frontend and five workspace UIs | NOT IMPLEMENTED | No frontend source or package files were found in the repository inventory. |
| Authentication and application RBAC | NOT IMPLEMENTED | No user/authentication/authorization routes, user model, or role enforcement module were found under the inspected backend source. Security dependencies in requirements are not implementation evidence. |
| CRM requests, assignment, interactions, and appointments | NOT IMPLEMENTED | No CRM models or routes were found under the inspected backend source. These remain target workflows in the System Brief. |
| Production ML prediction and model serving | NOT IMPLEMENTED | No model-serving route, inference service, or model artifact was found. Research scripts are classified separately above. |
| What-If Scenario Explorer | NOT IMPLEMENTED | No scenario service or route was found. Feasibility/design documents do not count as implementation. |
| Decision Engine | NOT IMPLEMENTED | No deterministic decision-rule service or route was found. |
| Gemini Marketing Advisor | NOT IMPLEMENTED | No Gemini client/service or advisor route was found. |
| Reports/export | NOT IMPLEMENTED | No report/export endpoint or frontend implementation was found in the inspected inventory. |
| PostgreSQL deployment readiness | UNVERIFIED | Requirements and design material mention database options, but no approved migration or PostgreSQL deployment/runtime verification was established in this inspection. |

“IMPLEMENTED” above means implementation source is present. It does not mean runtime or acceptance tests passed. Current test status remains unverified here.

## 6. Research Findings: Dataset Summary and Limitations

The approved System Brief documents `data/raw/Coffeeshop_Personalization_Campaign_Data.csv` parameters as 1,872 weekly observations, 11 columns, 36 campaign configurations, and 52 weekly observations per configuration, spanning 2024-08-04 to 2025-07-27. These are figures stated in the System Brief, not a fresh verification or recalculation of the CSV in this task. The documented fields include campaign configuration, date, audience size, CTR, conversions, ROAS, and spend.

Interpretation requirements from the System Brief:

- Treat the observations as repeated weekly measurements of 36 configurations, not as 1,872 independent campaigns.
- CTR is a rate. Because the dataset has no Clicks or Impressions fields, do not claim pooled CTR; label the arithmetic mean of weekly CTR observations.
- Revenue is not a raw dataset field. It is derived as `Spend × ROAS` if the source ROAS definition is confirmed; label it as derived/estimated revenue.
- CPA is undefined for zero conversions. Do not replace an undefined ratio with zero.
- Describe group differences as observed associations, not causal effects.
- Do not infer CRM customer outcomes, invent missing measures, or claim a spend-response curve/optimal budget unsupported by the data.

Detailed historical calculations and validation notes are linked in [data audit](../phase-1/data_audit.md), [EDA](../phase-1/eda_initial.md), and [metric validation](../phase-1/metric_validation.md). Their reported numeric findings are historical research results and should be reproduced before being presented as current verified results.

## 7. Technology stack

| Area | Verified in current source/inventory | Target direction in System Brief |
|---|---|---|
| Backend | Python source imports FastAPI; `backend/requirements.txt` declares FastAPI and Uvicorn. Exact installed versions were not checked here. | Python, FastAPI, Uvicorn. |
| Data/API schemas | SQLAlchemy ORM and Pydantic schemas appear in backend source; requirements declare SQLAlchemy and Pydantic. | SQLAlchemy-based modular monolith; migration strategy must be reviewed. |
| Database | App settings default to SQLite `backend/platform.db`; two campaign ORM model classes are present. Database contents were not inspected in this task. | Continue SQLite during stabilization; PostgreSQL only after an approved migration and tests. |
| Frontend | No frontend source/package files were found. | React + Vite. |
| Data/ML | Research scripts import/use the project’s Python data/ML dependencies; requirements declare Pandas, NumPy, scikit-learn, SciPy, and joblib. Production inference is absent. | Python data/ML tools appropriate to verified code and approved evaluation protocol. |
| Authentication / AI | Requirements declare security libraries; no auth/RBAC or Gemini application code was found. | Backend-enforced role permissions; Gemini as a bounded explanation layer when requested. |

## 8. Out-of-scope boundaries

The System Brief excludes the following unless the project owner explicitly changes scope:

- Automatically starting, stopping, or changing real Facebook/Google Ads campaigns or budgets.
- Automatically assigning CRM leads.
- Predicting CRM close probability from the current advertising dataset.
- Claiming predictions for all listed services without corresponding data/model evidence.
- Microservices or unnecessary distributed/cloud infrastructure, including premature Redis/Celery, Kubernetes, vector database/RAG, or autonomous-agent scope.
- Gemini direct unrestricted database/CRM access, autonomous decisions, or official KPI calculation.
- Fabricated demo metrics presented as actual or predicted results.

See the canonical brief’s out-of-scope section for the full authoritative list.

## 9. Known Risks and Unresolved Decisions

- Runtime validation of the current analytics changes is UNVERIFIED. During the environment audit performed on 2026-11-13, the project venv launcher could not find its Python 3.11 base executable in that execution environment. This observation is environment-specific and does not establish a permanent project limitation; no environment repair is part of this document update.
- The System Brief leaves `MARKETING_MANAGER` as a possible role or permission profile. Existing Phase 1 names (`ADMIN`, `CONSULTANT`, `CLIENT`, `PUBLIC`, `STAFF`) do not establish the final role mapping. Do not finalize it in this overview.
- CRM request/appointment states, assignment-history schema, role boundaries, and permission matrix require a separate approved contract before implementation.
- Historical database design names and current ORM names differ (`campaign_metrics` versus `campaign_weekly_metrics`). This overview does not propose a schema rename.
- The API design includes older illustrative routes and response examples. Use source for current implementation status and the System Brief for target scope.
- Dataset research figures and ML feasibility scores are historical; reproduce before relying on them as current results.
- PostgreSQL support, migrations, production deployment, and frontend/API integration have not been verified.

## 10. References

- [Canonical System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)
- [Documentation audit and migration map](../documentation_audit.md)
- [Historical Phase 1 data audit](../phase-1/data_audit.md)
- [Historical Phase 1 EDA](../phase-1/eda_initial.md)
- [Historical metric validation](../phase-1/metric_validation.md)
- [Historical ML feasibility review](../phase-1/ml_feasibility_review.md)
- [Historical What-If feasibility review](../phase-1/budget_simulator_feasibility.md)
- [Historical implementation audit snapshot](../project-audit/02_implementation_status.md)
