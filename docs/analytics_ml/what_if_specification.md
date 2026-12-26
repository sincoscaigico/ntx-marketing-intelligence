# What-If Scenario Explorer Specification

**Version:** 1.0  
**Last updated:** 2026-11-13  
**Status:** DRAFT  
**Document owner:** Project maintainer (name to be assigned)  
**Source of truth:** [Marketing Intelligence System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)  
**Related requirement:** SRS `FR-MI-005`; proposed detailed requirements `WIF-FR-*` and `WIF-NFR-*` below.

This is a target specification, not an implementation record or approval to change source code, database design, model policy, or business thresholds. Where evidence or a decision is missing, this document marks it `UNVERIFIED` or `NEEDS_CONFIRMATION`.

## 1. Purpose and boundaries

The What-If Scenario Explorer is intended to let authorized Marketing Intelligence users compare campaign configurations under an evaluated, supported model. It is decision support only. It does not establish causality, guarantee revenue, prove an optimal budget, execute advertising campaigns, or replace a human decision.

### Current State

- The inspected project inventory records no What-If API, service, model, or runtime. Status: **NOT IMPLEMENTED** in inspected source.
- The production ML model and inference path are not implemented; production model status is **NOT IMPLEMENTED** and runtime performance is **NOT EVALUATED**, as recorded in the [ML Specification](../06_ML_Specification/ml_specification.md).
- The database design documents campaign and weekly metric records; no What-If persistence is currently specified. See [Database Design](../03_Database_Design/database_design.md).
- These are source/documentation inventory findings, not a fresh runtime test.

### Target State

Accept a validated scenario, run only a model/target that has been trained, evaluated, approved, and declared compatible with the request, compute derived KPIs in backend code, attach data/model limitations, and return a result suitable for human review. If those prerequisites are absent, return a safe not-ready result without fabricated predictions.

## 2. Users, permissions, and scope

The System Brief names Marketing Analyst and Marketing Manager as intended Marketing Intelligence workspace users. `FR-MI-005` assigns the capability to Marketing Analyst and allows other roles only if granted. The current [Role-Permission Matrix](../08_CRM_RBAC/role_permission_matrix.md) records unresolved access for other roles. Therefore:

- Marketing Analyst: target primary user, subject to backend authorization.
- Marketing Manager: access is **NEEDS_CONFIRMATION** against the canonical permission matrix; do not infer access from the workspace audience alone.
- Customer, Sales Staff, Admin/Sales Operations, and other roles: disabled unless separately approved and scoped in the permission matrix.
- Frontend visibility is not authorization; the backend must enforce the approved role and scope.

## 3. Inputs and provenance

| Input | Source / target meaning | Validation and limits |
|---|---|---|
| `Funnel`, `Retargeting`, `Audience`, `Creative` | Dataset campaign-configuration factors; may be selected by the user from supported values. | Allowed categories must come from a verified source/model contract. Exact enumerations and whether every combination is supported: **NEEDS_CONFIRMATION**. |
| `spend` / planned budget | User-entered scenario amount in USD per campaign-week, if the use case and feature timing are approved. | The dataset `Spend` is historical weekly spend. Equivalence to prospective planned budget is **NEEDS_CONFIRMATION**; never silently relabel realized spend as planned. Require finite positive or otherwise policy-valid amount; exact validation rules need owner approval. |
| `model_version` | Backend-selected approved model version; a caller may request a version only if policy permits. | Must resolve to an available, evaluated model with compatible target/features. No such production model is currently recorded. |
| ROAS reference / baseline | Optional backend-supplied historical reference, with defined source period and population. | Do not accept an arbitrary number as validated evidence. Reference definition and comparability are **NEEDS_CONFIRMATION**. |
| Date/window or historical comparison selector | Optional reference period for observed comparisons. | Must identify exact observation window and aggregation; must not imply forecast labels are observations. Exact user-facing filters are **NEEDS_CONFIRMATION**. |

Current data documentation describes 36 repeated campaign configurations and 52 weekly observations per configuration (1,872 configuration-week observations), not 1,872 independent campaigns. The System Brief reports observed weekly Spend of approximately USD 81.64–446.18. These are historical documented bounds, not a model-validity guarantee or an approved business threshold. See the [Data Dictionary & Analytics](../05_Data_Dictionary_Analytics/data_dictionary_analytics.md).

Do not add customer identifiers, CRM records, or CRM service outcomes to this scenario input. The campaign dataset does not link to individual customers or CRM conversion labels.

## 4. Target processing flow

1. An authorized user selects a supported configuration and enters the scenario inputs.
2. The backend authenticates/authorizes the caller and validates types, allowed categories, finite values, required fields, model target, feature timing, and model compatibility.
3. The backend checks model availability, evaluation/approval state, and applicable data support. Unsupported or unavailable models fail closed.
4. The ML service returns only its declared prediction target, units, model version, and any validated uncertainty information.
5. The backend validates prediction shape/range and computes derived KPIs. It does not ask an LLM to calculate official values.
6. The backend classifies historical-range and comparable-data warnings. A result within historical Spend bounds is still not guaranteed; an out-of-range scenario must be explicitly flagged as extrapolation. Whether to suppress or display a model estimate outside the range is **NEEDS_CONFIRMATION**; never present it as validated in-range performance.
7. The backend returns observed references separately from predicted, derived, or simulated values. It may pass validated results to the Decision Engine under its separate specification.
8. The UI labels every quantity by evidence class and presents warnings and limitations alongside the result.

## 5. Target outputs and KPI rules

Proposed response fields (not a current API contract):

| Field | Meaning |
|---|---|
| `status` | Proposed readiness/result status; see §7. |
| `scenario` | Validated configuration and scenario inputs, including units and input provenance. |
| `estimates.conversions` | Model-predicted conversions, only for a supported/evaluated conversions target. |
| `estimates.roas` | Model-predicted ROAS, only for a supported/evaluated ROAS target. |
| `estimates.derived_revenue` | `scenario spend × estimated ROAS` only if ROAS definition, period, attribution, and currency support this calculation; label as derived, never independent revenue prediction. Otherwise `null` with a reason. |
| `estimates.derived_cpa` | `scenario spend / estimated conversions` only when predicted conversions are valid and greater than zero; otherwise `null` with an undefined reason. |
| `uncertainty` | Optional interval only where a documented, validated, calibrated method exists. Include interval type, coverage/level if approved, method, target and model version. Otherwise omit or return `null` with `unavailable`; do not invent a confidence percentage. |
| `model` | Model identifier/version, target, evaluation reference, and readiness provenance. |
| `comparison` | Optional historical baseline with population/window/source and comparability notes. |
| `warnings` / `limitations` | Machine-readable and user-readable warnings including extrapolation, sparse comparison, unsupported inputs, and non-causal interpretation. |
| `metadata` | Request time, units, source/reference period, and API contract version as later specified. Persistence and identifiers are **NEEDS_CONFIRMATION**. |

Observed analytics must remain separate from predicted outputs. Backend formulas and null behavior must follow the approved analytics definitions; the scenario service must not independently redefine them. No scenario outputs are presently implemented.

## 6. Uncertainty policy

- A **prediction interval** describes uncertainty for a future observation under a defined predictive procedure; a **confidence interval** describes uncertainty about a parameter or estimated quantity. They are not interchangeable.
- Do not use mean ± standard deviation, a historical range, or a model score as a prediction interval without a justified, evaluated method and stated interpretation.
- Do not emit a default 90%, 95%, or other coverage level without an approved method and calibration evidence.
- If the selected model cannot provide validated uncertainty, return no interval and state that uncertainty is unavailable. A point estimate, if otherwise ready, must not be presented as certainty.
- Interval type, coverage, calibration, subgroup behavior, and minimum evidence policy are **NEEDS_CONFIRMATION** before implementation.

## 7. Readiness and warning states

These are proposed target statuses, not values present in current source:

| Proposed status | Meaning / handling |
|---|---|
| `READY` | Required inputs validate and an approved compatible model is available. Does not mean guaranteed accuracy. |
| `INVALID_INPUT` | Request violates an approved schema or value constraint; return safe field-level validation details. |
| `NOT_READY` | Required model, evaluation, or approval prerequisite is missing. Return no fabricated estimate. |
| `MODEL_UNAVAILABLE` | Required model/version cannot be loaded or is unavailable. Return no prediction. |
| `INSUFFICIENT_DATA` | Available evidence cannot support a comparable estimate under approved policy. Return no unsupported comparison. |
| `OUT_OF_HISTORICAL_RANGE` | Scenario crosses documented historical support and is explicitly flagged as extrapolation. Whether to also return a model estimate is **NEEDS_CONFIRMATION**; it must never be described as validated by historical range. |

The approximate USD 81.64–446.18 weekly observed Spend range is descriptive context only. Values inside it do not establish reliability. Missing comparable configuration history must be disclosed and handled according to an approved policy; no synthetic/fallback predictions may fill the gap.

## 8. Scenario comparison

Target comparison should run scenarios against the same approved model version, target, data/model evaluation context, reference period, and fixed inputs. Any changed input must be declared. If those conditions differ, the response must disclose the difference or refuse direct comparison.

Comparisons are model outputs under specified assumptions, not A/B tests, causal lift, or proof that changing one factor will cause the observed difference. Repeated weeks for the same configuration are not independent campaign experiments. Do not rank a scenario as optimal without a separate, approved objective, constraints, and supporting validation.

## 9. Functional and non-functional requirements

| ID | Requirement | Related SRS | Acceptance intent |
|---|---|---|---|
| WIF-FR-001 | Accept only authorized, schema-valid scenario requests. | FR-MI-005 | Backend validates role, fields, units, and supported values. |
| WIF-FR-002 | Preserve provenance and distinguish user inputs from backend/model metadata. | FR-MI-005 | Response identifies inputs, units, target, source/model version. |
| WIF-FR-003 | Run predictions only through an available, evaluated, approved compatible model. | FR-MI-004/005 | Missing or unsupported model returns not-ready/unavailable without predictions. |
| WIF-FR-004 | Compute supported derived KPIs in backend code and preserve null/undefined semantics. | FR-MI-001/005 | Derived revenue/CPA are labeled and only calculated when valid. |
| WIF-FR-005 | Expose uncertainty only when method and calibration are documented and validated. | FR-MI-005 | Otherwise explicitly report unavailable; no fabricated band. |
| WIF-FR-006 | Detect and disclose historical-range and comparability limitations. | FR-MI-005 | Out-of-range and insufficient evidence are not silently treated as supported. |
| WIF-FR-007 | Compare scenarios only with model/context provenance and declared changed inputs. | FR-MI-005 | Differences are labeled non-causal and non-experimental. |
| WIF-FR-008 | Separate observed, derived, predicted, and simulated values in the response and UI. | FR-MI-001/005 | Each value carries an evidence class and source. |
| WIF-NFR-001 | Fail safely on invalid inputs, unavailable dependencies, or invalid model output. | FR-MI-005 | No exception details, SQL, secret, or fabricated KPI is exposed. |
| WIF-NFR-002 | Enforce backend authorization and approved result scope. | FR-MI-005 | UI-only access controls are insufficient. |
| WIF-NFR-003 | Make results reproducible and traceable to inputs, model, data/evaluation context, and warnings. | FR-MI-005 | Exact persistence/retention mechanism remains subject to approval. |
| WIF-NFR-004 | Avoid causal, guarantee, and optimal-budget claims. | FR-MI-005 | User-facing text states simulation assumptions and limits. |

## 10. Target API proposals (not implemented)

These proposals complement the [API Specification](../04_API_Specification/api_specification.md); they are **PLANNED**, not Current API contracts. Shared envelope, error format, idempotency, persistence, role policy, and versioning must be reconciled with that document before implementation.

| ID / method and path | Purpose and proposed input | Proposed output | Intended role / status |
|---|---|---|---|
| TGT-WIF-001 `POST /api/v1/what-if/scenarios` | Validate and evaluate one scenario. Inputs: configuration factors, spend plus currency/period, optional permitted baseline/reference, optional requested model version. | Readiness status, validated scenario, estimates or no estimates, provenance, warnings, limitations. | Marketing Analyst; Marketing Manager only if authorized. **PLANNED; role and schema NEEDS_CONFIRMATION.** |
| TGT-WIF-002 `POST /api/v1/what-if/scenarios/compare` | Evaluate a bounded list of scenarios with shared model/evaluation context and explicit changed inputs. Maximum list size is **NEEDS_CONFIRMATION**; do not invent a limit. | Per-scenario result plus comparability metadata/warnings; no causal lift field. | Same authorization as scenario run. **PLANNED; list limits/persistence NEEDS_CONFIRMATION.** |
| TGT-WIF-003 `GET /api/v1/what-if/scenarios/{scenario_id}` | Retrieve a saved result only if scenario persistence, retention, ownership, and access are approved. | Stored result with original provenance and status. | **Conditional proposal; persistence and retention NEEDS_CONFIRMATION.** |

## 11. Persistence considerations (not a database change)

If persistence is approved in a later database-design phase, candidate audit data may include a scenario identifier, actor and timestamp, validated input snapshot, model/data/evaluation version, predictions, derived values, warnings, status, comparison grouping, and human review outcome. Retention, privacy, immutable audit requirements, and whether to save Gemini explanations require confirmation. No table or schema is defined or added here; current database design remains unchanged.

## 12. Decisions required before implementation

- What is the intended question: estimate a new configuration, forecast next week for a known configuration, or both? These need separate feature timing and validation.
- Is `Spend` an input representing planned spend, or a historical realized value? What period and currency contract applies?
- Which model targets, versions, evaluation gates, and approval owner qualify as ready?
- Which factor categories/configurations are supported, and how is insufficient comparable history determined?
- Should an out-of-range scenario return no estimate or an explicitly unvalidated extrapolation estimate?
- What uncertainty method, if any, is calibrated and approved?
- Is Marketing Manager authorized? Are any other roles allowed, and with what output scope?
- Are scenarios saved? If so, who can view them and what are retention/audit requirements?
- Which historical baseline is comparable, and how is its reference window selected?
- Confirm response envelope/error conventions and scenario comparison limits in the API specification.

## 13. Responsibility boundaries

| Component | Responsibility | Must not |
|---|---|---|
| Frontend | Collect inputs, display validated outputs and warnings. | Calculate official KPIs or independently set readiness/decision status. |
| Backend | Authorize, validate, orchestrate, calculate derived KPIs, validate output, label evidence and warnings. | Claim unverified results are validated or expose implementation secrets. |
| ML Service | Produce only supported target predictions from an approved evaluated model. | Claim causality or business action. |
| What-If | Package assumptions and scenario-specific outputs for comparison. | Guarantee outcomes, establish optimal spend, or execute campaigns. |
| Decision Engine | Apply deterministic rules to validated results (see companion specification). | Rewrite ML outputs or automatically execute an action. |
| Gemini | Explain backend-validated results only under approved workflow. | Calculate/alter KPI, predictions or decision status; access DB/CRM. |
| Human decision-maker | Review evidence, context and recommendations; make final decision. | Treat a simulation as experimental causal proof. |

## 14. References

- [System Brief, dataset, ML, What-If, Decision Engine and Gemini sections](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)
- [SRS](../01_SRS/software_requirements_specification.md)
- [System Architecture](../02_System_Architecture/system_architecture.md)
- [Database Design](../03_Database_Design/database_design.md)
- [API Specification](../04_API_Specification/api_specification.md)
- [Data Dictionary & Analytics](../05_Data_Dictionary_Analytics/data_dictionary_analytics.md)
- [ML Specification](../06_ML_Specification/ml_specification.md)
- [Role-Permission Matrix](../08_CRM_RBAC/role_permission_matrix.md)
- [Workspace Requirements](../09_UI_UX_Workspaces/workspace_requirements.md)
- [Historical Phase 1 budget simulator feasibility study](../phase-1/budget_simulator_feasibility.md) — historical research only; not implementation or policy evidence.
