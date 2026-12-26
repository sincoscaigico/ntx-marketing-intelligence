# Decision Engine and Gemini Integration Specification

**Version:** 1.0  
**Last updated:** 2026-11-13  
**Status:** DRAFT  
**Document owner:** Project maintainer (name to be assigned)  
**Source of truth:** [Marketing Intelligence System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)  
**Related requirements:** SRS `FR-MI-006`, `FR-MI-007`; proposed detailed requirements `DEC-FR-*`, `DEC-NFR-*`, `GEM-FR-*` below.

This is a target specification only. It does not establish current implementation, approve business thresholds, define a database schema, or authorize a Gemini integration.

## 1. Purpose and current status

### Current State

- The inspected inventory records no Decision Engine or Gemini advisor route/service/model. Status: **NOT IMPLEMENTED** in inspected source.
- The production ML model and serving path are not implemented. Analytics source is documented separately; runtime verification status remains as recorded in the Project Overview.
- The current database design contains no What-If/Decision/Gemini result persistence. No schema change is proposed by this document.
- No application, tests, or Gemini API were run for this specification.

### Target State

The Decision Engine is a deterministic backend rule component that evaluates validated analytics or What-If outputs against explicitly approved rules. Gemini is an optional, backend-mediated explanation layer for those validated outputs. A human retains final decision authority.

The Decision Engine is not another ML model, an autonomous agent, an ad executor, or a replacement for a Marketing Manager. Gemini does not make the decision or control backend state.

## 2. Inputs and evidence provenance

Candidate inputs, only when available and validated:

- Backend-computed analytics metrics and date/reference window.
- Validated prediction outputs with target, unit, model version, and evaluation context.
- What-If result, validated inputs, readiness status, and warnings.
- Historical reference with defined population and period.
- Model metadata/readiness state.
- Data-quality, extrapolation, and comparability warnings.

Every input must carry enough provenance to identify whether it is observed, derived, predicted, or simulated. The rule engine must not silently substitute one evidence class for another. No CRM/customer data is required for campaign recommendation rules; any CRM linkage is out of scope and needs separate approval. Gemini never queries the database or CRM directly.

## 3. Deterministic rule model

Each target rule should have:

| Attribute | Meaning |
|---|---|
| `rule_id`, `name`, `version` | Stable identity and version of the approved rule. |
| `purpose` | Business or safety question addressed. |
| `conditions` | Explicit machine-evaluable conditions; thresholds must come from an approved source. |
| `required_inputs` | Named fields, units, evidence classes, and provenance requirements. |
| `result` | Status and/or recommendation emitted when conditions match. |
| `priority` | Approved ordering/conflict handling. Exact policy: **NEEDS_CONFIRMATION**. |
| `warnings` | Evidence, extrapolation, uncertainty, or applicability caveats. |
| `effective_version` / approval | Owner and effective date/version for the rule set. |

Rules execute deterministically for the same validated input and rule-set version. They must not compute a competing definition of an official KPI; use the backend analytics/scenario values. Do not add ROAS, CPA, conversion, spend, confidence, or other business thresholds until approved by the project owner. Existing example statuses in the System Brief are illustrative, not an approved mapping from thresholds to actions.

### Candidate rule catalog (no business thresholds asserted)

| Proposed rule ID | Purpose and condition | Safe outcome | Status |
|---|---|---|---|
| `DEC-R-001` Readiness gate | Required input is missing/invalid, source provenance is absent, or model/scenario status is not ready. | Do not evaluate business recommendation; return a not-evaluated/insufficient-evidence result with reason. Exact status enum: **NEEDS_CONFIRMATION**. | Proposed system safety rule. |
| `DEC-R-002` Extrapolation disclosure | Input is outside documented historical support or comparable evidence is unavailable. | Attach a warning and prevent an unqualified recommendation. Whether the engine emits `CAUTION` or a separate non-decision status is **NEEDS_CONFIRMATION**. | Proposed; no spend threshold beyond data-supported descriptive bounds. |
| `DEC-R-003` Approved KPI policy | Validated KPI meets or fails a business-approved threshold/condition. | Emit the corresponding approved status/recommendation and evidence. Thresholds, units, population, effective period, and owner are **NEEDS_CONFIRMATION**; no rule can be activated before then. | Template only; inactive. |
| `DEC-R-004` Invalid model output | Prediction is missing, non-finite, incompatible with target/version, or fails output validation. | Fail closed; no recommendation based on that prediction. | Proposed system safety rule. |
| `DEC-R-005` Unavailable uncertainty | No validated uncertainty estimate is available. | State uncertainty is unavailable; do not invent a confidence level. Whether this alone changes decision status is **NEEDS_CONFIRMATION**. | Proposed disclosure rule. |
| `DEC-R-006` Conflicting rules | More than one applicable rule yields incompatible outcomes and no approved precedence resolves it. | Return unresolved/conflict state for human review; do not select an outcome arbitrarily. Exact status enum: **NEEDS_CONFIRMATION**. | Proposed safety rule. |

Rule conditions and outputs must be reviewable and testable. Rule changes require versioning and explicit approval; runtime user input cannot create or change system rules.

## 4. Decision output contract (target proposal)

Proposed structured result:

```json
{
  "status": "NEEDS_CONFIRMATION",
  "recommendation": null,
  "explanation": "",
  "supporting_metrics": [],
  "evidence": [],
  "model_version": null,
  "rule_set_version": null,
  "warnings": [],
  "human_review_required": true
}
```

The example is a shape illustration, not a current response, fixed enum, recommendation, or approved value. Before implementation, define:

- Status enum and whether to use illustrative System Brief examples (`RECOMMEND`, `MAINTAIN`, `ADJUST`, `CAUTION`) or an approved alternative.
- Representation of “not evaluated,” “insufficient data,” “model unavailable,” and rule conflict.
- Recommendation vocabulary, localization, rule priority, and resolution policy.
- Required evidence and whether `human_review_required` is always true or can vary by workflow. Final business decision remains with a human in all cases.

Each returned metric should include name, value, unit, evidence class, source/window, and relevant version. Never return an unsupported recommendation merely to populate the response.

## 5. Gemini explanation boundary

### Allowed role

If the user/workflow is authorized and explicitly requests explanation, backend may provide Gemini the minimum validated structured result needed to:

- Explain existing KPIs, predictions, or Decision Engine output in plain language.
- Summarize the already-produced recommendation and its rule-based reasons.
- Explain warnings, uncertainty availability, assumptions, and limitations.
- Format a user-facing explanation, optionally using the System Brief's suggested structure: `title`, `summary`, `analysis`, `reasons[]`, `actions[]`, `risks[]`, `limitations[]`.

### Prohibited role

Gemini must not:

- Access database, CRM, raw dataset, secrets, or model artifacts directly.
- Calculate or redefine official KPI; change prediction values or model status.
- Change/override Decision Engine status, create rules, or make the final decision.
- Invent evidence, metrics, thresholds, causes, confidence, or historical comparisons.
- Trigger or execute campaigns, budget changes, CRM actions, or other side effects.
- Receive unnecessary PII or data outside the caller's approved scope.

Backend structured outputs remain authoritative. Treat generated text as untrusted explanatory content: validate its shape, bind statements to provided evidence, prevent unsupported claims from being presented as official values, and retain the original backend status and KPI unchanged. Exact content validation/retention policy is **NEEDS_CONFIRMATION**.

### Failure and fallback behavior

| Condition | Required behavior |
|---|---|
| Gemini key/service unavailable, timeout, quota, or provider error | Keep KPI, prediction, and Decision Engine result intact; mark explanation unavailable and allow safe retry where approved. Do not fabricate a fallback explanation as Gemini output. |
| Model unavailable / What-If not ready | Decision Engine returns a not-evaluated/insufficient-evidence outcome; Gemini may explain that state only if the backend has a validated status and the user is authorized. |
| Invalid or incomplete input / invalid prediction | Fail closed; do not generate a business recommendation. Preserve field/error details safely. |
| Out-of-range scenario | Preserve extrapolation warnings and do not summarize it as validated in-range evidence. |
| Gemini response is malformed or unsupported by supplied evidence | Reject or suppress the generated explanation; retain original backend result and mark explanation unavailable/needs review. |
| Gemini text conflicts with structured backend fields | Structured backend values and status prevail; conflicting text must not be displayed as authoritative. |

The exact HTTP/error contract is subject to the shared API specification. Never expose stack traces, provider credentials, prompts containing secrets, SQL, or connection details.

## 6. Functional and non-functional requirements

| ID | Requirement | Related SRS | Acceptance intent |
|---|---|---|---|
| DEC-FR-001 | Evaluate only validated backend inputs with provenance and approved rule-set version. | FR-MI-006 | Reject/not-evaluate when required evidence is absent. |
| DEC-FR-002 | Apply deterministic, versioned rules without recalculating official KPIs. | FR-MI-006 | Same inputs and same rule version yield the same outcome. |
| DEC-FR-003 | Attach supporting metrics, evidence, warnings, model and rule versions. | FR-MI-006 | Recommendation can be traced to inputs and conditions. |
| DEC-FR-004 | Fail closed for missing, invalid, unsupported, or conflicting evidence/rules. | FR-MI-006 | No forced recommendation or arbitrary conflict resolution. |
| DEC-FR-005 | Preserve a human as final decision-maker. | FR-MI-006 | No autonomous campaign or budget execution. |
| DEC-NFR-001 | Keep rules reviewable, testable, deterministic, and versioned. | FR-MI-006 | Rule approval and precedence are auditable. |
| DEC-NFR-002 | Enforce role/scope in backend and minimize sensitive inputs. | FR-MI-006 | Authorization does not depend on frontend visibility. |
| DEC-NFR-003 | Keep evidence class and provenance intact from source through response. | FR-MI-006 | Observed, derived, predicted, and simulated values remain distinct. |
| GEM-FR-001 | Generate an explanation only from backend-validated, caller-permitted structured results. | FR-MI-007 | The LLM has no direct DB/CRM path. |
| GEM-FR-002 | Explain rather than calculate, modify, or override authoritative values/status. | FR-MI-007 | Backend response remains unchanged by explanation output. |
| GEM-FR-003 | Return unavailable/review status for provider errors or unsupported output. | FR-MI-007 | Core backend result remains available and intact. |
| GEM-FR-004 | Request explanation only under approved user/workflow authorization. | FR-MI-007 | Permission and scope are enforced before provider call. |

## 7. Target API proposals (not implemented)

Paths below are proposals to reconcile with the shared [API Specification](../04_API_Specification/api_specification.md). None is a Current API endpoint in the inspected inventory. Authentication, shared envelope, error semantics, role grants, and versioning require approval.

| ID / method and path | Purpose and proposed input | Proposed output | Intended caller / status |
|---|---|---|---|
| TGT-DEC-001 `POST /api/v1/decisions/evaluate` | Evaluate a validated analytics/What-If result reference or permitted structured result; include evidence provenance and applicable context. Do not accept client-supplied rules or thresholds. | Decision status/recommendation if supported, reasons, evidence/metrics, warnings, rule/model versions, human-review flag. | Marketing Analyst; Marketing Manager only if authorized. **PLANNED; schema and grants NEEDS_CONFIRMATION.** |
| TGT-GEM-001 `POST /api/v1/decision-explanations` | Request an explanation for an authorized backend result reference; backend resolves permitted data and sends minimum structured fields to Gemini. | Structured explanation or safe unavailable/review status, with source result reference. Original decision/KPIs remain authoritative. | Permitted user according to role/scope. **PLANNED; provider and privacy policy NEEDS_CONFIRMATION.** |

API must not allow clients to submit arbitrary rule definitions, override decision status, or use Gemini text as an authoritative KPI/recommendation field. A direct Gemini endpoint exposed to clients is not proposed.

## 8. Future audit/persistence considerations

If later approved in Database Design, possible audit metadata includes decision/result ID, input/result reference, evidence snapshot or immutable reference, data window, model version, rule-set version, matched rule IDs, status, warnings, actor, timestamp, human review outcome, and (only if approved) Gemini provider/model/version, request reference, response-validation state, and retention metadata.

Do not store API keys, unnecessary prompts/PII, or Gemini explanations by default. Whether to persist the full input/output, retention period, access, correction/deletion policy, and provider metadata is **NEEDS_CONFIRMATION**. This document does not add tables or change the current database design.

## 9. Decisions required before implementation

- Approve rule governance: owner, review/versioning, priority, conflict behavior, release and rollback.
- Define business KPI thresholds, units, population and effective date; none are set here.
- Approve output status and recommendation enums and the safe not-evaluated states.
- Confirm which validated Analytics/What-If inputs are eligible and how observed/predicted/simulated evidence is handled.
- Confirm whether missing uncertainty alone affects recommendation status.
- Confirm Marketing Manager and any other role grants/scopes in the permission matrix.
- Confirm Gemini provider/model, data residency/privacy review, allowed content, output validation, user trigger, quotas, retention and fallback behavior.
- Confirm whether audit data or generated explanations are persisted and for how long.
- Approve API envelope, schema, error codes, and relationship between scenario and decision endpoints.

## 10. Responsibility boundaries

| Component | Responsibility | Must not |
|---|---|---|
| Frontend | Request authorized evaluation/explanation and render structured values, status, evidence and warnings. | Calculate official KPIs or elevate generated text to authoritative status. |
| Backend | Authorize, validate, apply deterministic rules, preserve official outputs, mediate Gemini, validate explanation response. | Expose secrets or make a decision unsupported by approved rules/evidence. |
| ML Service | Return supported predictions and provenance. | Decide business actions or assert causal impact. |
| What-If | Produce validated scenario outputs and warnings (see [What-If specification](what_if_specification.md)). | Guarantee or execute an outcome. |
| Decision Engine | Evaluate approved deterministic rules and explain matched evidence. | Change ML/KPI outputs or autonomously act. |
| Gemini | Explain supplied, validated and permitted backend results. | Access DB/CRM, calculate official values, change status, create rules, or decide. |
| Human | Review context and make final business decision. | Treat model/simulation language as causal proof. |

## 11. References

- [System Brief, Decision Engine and Gemini sections](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)
- [SRS](../01_SRS/software_requirements_specification.md)
- [System Architecture](../02_System_Architecture/system_architecture.md)
- [Database Design](../03_Database_Design/database_design.md)
- [API Specification](../04_API_Specification/api_specification.md)
- [Data Dictionary & Analytics](../05_Data_Dictionary_Analytics/data_dictionary_analytics.md)
- [ML Specification](../06_ML_Specification/ml_specification.md)
- [Role-Permission Matrix](../08_CRM_RBAC/role_permission_matrix.md)
- [What-If Scenario Explorer Specification](what_if_specification.md)
