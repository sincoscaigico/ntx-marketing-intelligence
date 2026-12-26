# Testing and Quality Assurance Strategy

**Version:** 1.0  
**Last updated:** 2026-11-13  
**Status:** DRAFT  
**Document owner:** Project maintainer (name to be assigned)  
**Source of truth:** [Marketing Intelligence System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)  
**References:** [SRS](../01_SRS/software_requirements_specification.md), [Architecture](../02_System_Architecture/system_architecture.md), [API Specification](../04_API_Specification/api_specification.md), [Data Dictionary & Analytics](../05_Data_Dictionary_Analytics/data_dictionary_analytics.md), [ML Specification](../06_ML_Specification/ml_specification.md), [What-If](../07_WhatIf_Decision_Engine/what_if_specification.md), [Decision Engine](../07_WhatIf_Decision_Engine/decision_engine_specification.md), [CRM/RBAC](../08_CRM_RBAC/role_permission_matrix.md), [Workspace Requirements](../09_UI_UX_Workspaces/workspace_requirements.md).

This document specifies future and repeatable QA practice. It is not a test execution report. No application, test suite, migration, or seed script was run while preparing this document.

## 1. Quality principles

- A requirement or feature marked implemented in source is not thereby runtime-verified or accepted.
- Tests must use isolated data stores. Routine tests must never connect to, write to, migrate, seed, or delete the project primary database `backend/platform.db` or its backup.
- Never use `drop_all` against a configured application database. Schema setup/teardown is permitted only against a fixture-created in-memory or uniquely temporary test database whose resolved URL has been checked.
- Preserve the difference between observed, derived, predicted, and simulated values; do not use fabricated data or metrics to make tests pass.
- Record command, interpreter, revision, database target, result counts, warnings, elapsed time, and artifacts for every execution report.

## 2. Current State (source/test definitions inspected; no tests run for this document)

- `tests/conftest.py` creates SQLite in-memory engines using `StaticPool`, enables foreign keys, creates ORM tables on that test engine, and disposes it after fixture use. Its autouse guard replaces the configured app engine's `connect` and `raw_connection` with functions that fail the test.
- The `client` fixture overrides `get_db` with the isolated fixture session. Seed CLI tests in `tests/test_backend.py` use explicit test/temp database targets.
- Current test files cover backend/health/campaign and Analytics Summary/grouped analytics. Test definitions are evidence of planned/executable assertions, not evidence that they pass now.
- The repository overview records a pytest collection attempt that did not complete. Earlier project status messages reported a passing run at a prior point; the exact revision and test scope are not established by those messages. **Current full-suite result for this revision: UNVERIFIED.** Do not treat either historical statement as a current acceptance result without a reproducible run.
- Authentication/RBAC, CRM, frontend workspaces, production ML, What-If, Decision Engine, and Gemini have no recorded implementation in the inspected inventory; their tests below are planned and cannot be reported as executed coverage.

## 3. Target State: Test levels

| Level | Purpose and scope | Planned completion evidence | Current status |
|---|---|---|---|
| Unit | Pure KPI calculations, input validators, rule predicates, serializers, data transformations. | Deterministic tests for boundaries, nulls, invalid values, and edge cases. | Partial source tests exist for Analytics; full scope unverified. |
| Integration | API, service, ORM/session behavior against isolated SQLite; dependency overrides and safe error paths. | Explicit isolated database URL, fixture lifecycle, response contract assertions, no app-engine connections. | Backend fixtures and tests exist; exact current full-suite execution unverified. |
| API/contract | Paths, methods, validation, response schemas/envelopes, date semantics, compatibility. | Contract tests generated from Current API source and approved Target API when implemented. | Campaign and Analytics test definitions exist. Planned endpoints are not current contracts. |
| Database | ORM constraints, relationships, transactions, integrity, approved migration/restore operations. | In-memory/temp DB for routine tests; migration rehearsal only on disposable copy with verified backup/recovery. | ORM test coverage exists; physical primary DB schema and migration state unverified. |
| End-to-end | Browser workflows across workspaces and API integrations. | Deployed test environment, seeded synthetic/non-sensitive fixture data, role-specific workflow evidence. | Not available; frontend is not implemented in the inspected inventory. |
| Security | Authentication, authorization, data scoping, input handling, secret leakage, dependency/security review. | Approved threat model and automated/manual checks for each implemented boundary. | Auth/RBAC source not recorded; security test execution not established. |
| Data validation | Source columns, date/key uniqueness, nulls, value domains, metric semantics, reproducibility. | Versioned data validation report and independently checked results. | Historical research/scripts exist; no fresh dataset scan in this task. |
| ML evaluation | Leakage checks, temporal/group split, baselines, target metrics, artifact/version integrity. | Reproducible evaluation on approved split and acceptance criteria; no production claim from a research score alone. | Production model not implemented; current model status NOT EVALUATED. |
| Regression | Detect behavior changes against accepted API/KPI results and safety invariants. | Versioned regression suite with isolated fixtures and approved expected values. | Existing backend regression test definitions are partial; current execution unverified. |
| UAT | Owner/user acceptance against SRS, workflows, roles, and deadline deliverables. | Signed acceptance record per approved scope and role. | Not run/recorded. |

## 4. Target State: Backend and Analytics test design

For implemented routes, cover HTTP method/path, request validation, schema, status and safe error behavior. Keep Campaign API response compatibility unless an explicit approved change is recorded.

| Test ID | Area | Scenario and expected result | Implementation / verification |
|---|---|---|---|
| QA-API-001 | Health | `SELECT 1` succeeds through the injected DB session; healthy/connected response and HTTP 200. | Source/test definitions present; execution at current revision UNVERIFIED. |
| QA-API-002 | Health | SQLAlchemy query failure returns unhealthy/disconnected and HTTP 503 without exception, SQL, URL, or secret leakage. | Source/test definitions present; execution at current revision UNVERIFIED. |
| QA-CMP-001 | Campaign | List, filters, detail with metrics, and missing identifier preserve current response/404 contract. | Existing tests defined; latest run UNVERIFIED. |
| QA-ANA-001 | Summary | Verify totals and formulas from isolated fixture data; empty set and zero denominators are handled explicitly. | Existing tests defined; latest run UNVERIFIED. |
| QA-ANA-002 | Ratios | CPA is `null` when conversions are zero; undefined aggregate ratios are `null`, not 0. | Existing test definitions; latest run UNVERIFIED. |
| QA-ANA-003 | Revenue | Derived revenue is computed only under documented Spend × ROAS semantics and is labeled derived. | Existing tests/source; ROAS provenance still requires confirmation. |
| QA-ANA-004 | CTR | Report arithmetic mean of weekly CTR values; do not calculate pooled CTR without clicks and impressions. | Existing tests/source define mean; latest run UNVERIFIED. |
| QA-ANA-005 | Grouped analytics | Funnel, audience, retargeting, and creative group by the requested dimension; repeated weeks are not independent campaigns. | Grouped API/test source exists; runtime verification UNVERIFIED. |
| QA-ANA-006 | Date filters | ISO dates, inclusive start/end boundaries, reversed range HTTP 422, invalid date HTTP 422, and empty filtered result are correct. | Test definitions exist; latest run UNVERIFIED. |
| QA-ANA-007 | Audience | Audience size aggregates as mean weekly size, not sum. | Test definition exists; latest run UNVERIFIED. |
| QA-ANA-008 | Timeline | Chronologically ordered weekly observations; no fabricated/interpolated weeks or values. | Test definition exists; latest run UNVERIFIED. |
| QA-ANA-009 | Compatibility | Existing Summary and Campaign APIs remain compatible after grouped analytics changes. | Test definition exists; latest run UNVERIFIED. |

Grouped APIs in source and test definitions do not prove successful execution. Verify actual response models, API envelope, error convention, and current documentation together when running acceptance. Record any discrepancy; do not silently normalize contracts in tests.

## 5. Database isolation and test execution safety

Before running any test suite:

1. Inspect the complete test configuration, fixtures, and test code for database URLs, app engine use, seed/migration calls, file writes, and external service access.
2. Confirm the exact Python interpreter and active environment. Confirm the test DB is in-memory or a uniquely named temporary file outside the primary database path.
3. Verify the fixture's safety guard is active and tests override the database dependency. For file-backed temporary DBs, verify the resolved path is not `backend/platform.db`, any backup, or another user database.
4. Check the test list and any newly added tests. The conftest guard is defense in depth, not permission to skip reviewing a dangerous test.
5. If a test attempts the configured application DB, external API, migration, or seed outside an isolated fixture, stop immediately and report it. Do not disable the guard or reroute production data.
6. Never run test, migration, or seed commands against the primary DB. No routine test may mutate a backup.

### Safe command pattern (not executed in this task)

From project root, using the already approved project environment on the owner machine:

```powershell
& "$env:USERPROFILE\venvs\marketing-intelligence\Scripts\python.exe" -m pytest
```

The environment path is illustrative of the approved external venv location; confirm it exists and inspect the fixtures before execution. Do not substitute the Codex runtime or silently fall back to another Python. A command is not “verified” merely because it is documented here.

### Test data and teardown

- Use deterministic synthetic fixtures only within isolated test engines; do not place fabricated rows in the real campaign dataset or present them as project evidence.
- Prefer in-memory databases. If a temporary file is required, use a unique test temp directory, verify its resolved path, and delete only that test-owned path after the test completes.
- Roll back/close sessions and dispose engines in fixture finalizers. Do not invoke schema teardown against the app engine.
- Do not seed user accounts, secrets, or real CRM/customer data into tests.

## 6. Target State: CRM, RBAC, and workspace QA (planned)

When implemented, tests must derive expected access from the approved [Role-Permission Matrix](../08_CRM_RBAC/role_permission_matrix.md). A role or permission marked `NEEDS_CONFIRMATION` must not become a fixed test expectation.

| Test ID | Planned scenario | Expected security property |
|---|---|---|
| QA-RBAC-001 | Anonymous access to protected CRM/Marketing routes. | Deny consistently; no protected record leakage. |
| QA-RBAC-002 | Customer reads own request vs another customer's request. | Own-scope access only; cross-customer access denied without confirming existence. |
| QA-RBAC-003 | Sales Staff accesses assigned and unassigned/unowned records. | Only approved assignment scope is visible/actionable. |
| QA-RBAC-004 | Admin/Sales Operations manual assignment/reassignment. | Only approved operations role can assign; history/audit semantics follow approved workflow. |
| QA-RBAC-005 | Marketing Analyst/Manager accesses What-If/Gemini. | Enforce backend permission; Manager grants remain pending until confirmed. |
| QA-RBAC-006 | Public consultation intake, authenticated prefill, repeat requests. | Follow approved customer/request linking and duplicate handling; no assumed state names. |
| QA-WS-001 | Each of five workspaces displays only role-permitted functions/data. | UI and API agree; backend authorization remains authoritative. |

## 7. Target State: ML, What-If, Decision Engine, and Gemini QA (planned)

No model, What-If engine, Decision Engine, or Gemini endpoint is represented as implemented by these cases. Execute only after the corresponding target contracts and implementation are approved.

| Test ID | Scenario | Expected result |
|---|---|---|
| QA-ML-001 | Missing or incompatible model artifact/version. | Safe not-ready/unavailable result; no fabricated prediction. |
| QA-ML-002 | Temporal and configuration-group split. | No future leakage; keep repeated configuration weeks grouped as required by approved estimand. |
| QA-ML-003 | Baseline comparison/reproducibility. | Report target, unit, split, sample/configuration counts, baseline, and reproducible metrics. |
| QA-WIF-001 | Invalid or unsupported scenario input. | Validation error; no model invocation. |
| QA-WIF-002 | Spend below/above historical support. | Explicit extrapolation warning; policy for suppressing/displaying estimate must be approved. |
| QA-WIF-003 | Missing comparable history / unsupported model. | Insufficient-data/not-ready state; no fake estimate. |
| QA-WIF-004 | Zero predicted conversions or undefined ratio. | Derived CPA is null; no zero substitution. |
| QA-WIF-005 | Uncertainty not supplied/calibrated. | State unavailable; do not invent interval or confidence level. |
| QA-WIF-006 | Scenario comparison. | Same model and evaluation context or disclose mismatch; never call the difference causal/A-B lift. |
| QA-DEC-001 | Missing evidence, invalid prediction, or rule conflict. | Fail closed and request review; no forced recommendation. |
| QA-DEC-002 | Rule threshold absent/unapproved. | No threshold-based decision rule is activated. |
| QA-GEM-001 | Gemini unavailable, timeout, quota, malformed response. | Preserve backend KPI/prediction/decision status; explanation unavailable. |
| QA-GEM-002 | Gemini returns invented value or attempts to override status. | Reject/suppress unsupported explanation; structured backend result remains authoritative. |
| QA-GEM-003 | Prompt payload inspection. | Only minimum permitted structured data; no secrets, unnecessary PII, direct DB/CRM access. |

## 8. Target State: Data, migration, security, and release gates

- Data validation must record source version, columns, date/key uniqueness, missingness, valid domains, metric definitions, and any approved transformation. No recalc is claimed here.
- Migration testing, if approved later, must rehearse on a disposable copy with verified backup, schema diff, rollback/recovery plan, and explicit owner approval. Never use `backend/platform.db` for migration tests.
- Security testing must include authorization boundaries, safe error messages, secret handling, dependency review, and logging/privacy checks before deployment.
- Release gate requires approved requirements, source implementation review, isolated test results, runtime verification, security/data checks, owner UAT, and documented unresolved issues. Documentation completion is not acceptance.

## 9. Traceability matrix

`Defined` means a case is documented; `UNVERIFIED` means no result is claimed for the current revision.

| Requirement / feature | Component | Test IDs | Type | Expected result | Source status | Verification status |
|---|---|---|---|---|---|---|
| Health checks live DB session safely | System API | QA-API-001–002 | Integration/API | 200 healthy or 503 safe unhealthy | Implemented in source per overview | UNVERIFIED for this revision |
| Campaign contract | Campaign API | QA-CMP-001 | API/regression | Existing response behavior retained | Implemented in source | UNVERIFIED for this revision |
| Analytics Summary | `FR-MI-001` | QA-ANA-001–004, QA-ANA-009 | Unit/API | Correct formulas, null semantics, compatibility | Implemented in source | UNVERIFIED for this revision |
| Grouped Analytics | `FR-MI-001` | QA-ANA-005–009 | API/data | Correct grouping/date/timeline semantics | Implemented in source | UNVERIFIED for this revision |
| Authentication/RBAC | SRS role requirements | QA-RBAC-001–006 | Security/integration | Approved role and object scope enforced | Not implemented in inspected inventory | Not executable |
| CRM workflows | SRS CRM requirements | QA-RBAC-003–004, QA-RBAC-006 | Integration/UAT | Approved transitions and assignment audit | Not implemented in inspected inventory | Not executable |
| Five workspaces | SRS/workspace requirements | QA-WS-001 | E2E/accessibility | Role-appropriate UI and API behavior | Frontend not implemented in inspected inventory | Not executable |
| ML | `FR-MI-004` | QA-ML-001–003 | Data/ML | Approved target, leakage-safe evaluation, reproducibility | Production ML not implemented | Not executable |
| What-If | `FR-MI-005` | QA-WIF-001–006 | Unit/integration | Safe bounded scenario; no fake/causal claims | Not implemented in inspected inventory | Not executable |
| Decision Engine | `FR-MI-006` | QA-DEC-001–002 | Unit/integration | Deterministic approved rules; fail closed | Not implemented in inspected inventory | Not executable |
| Gemini explanation | `FR-MI-007` | QA-GEM-001–003 | Integration/security | Explain only; preserve backend results | Not implemented in inspected inventory | Not executable |

## 10. Reporting template

For every execution, record: date/time and timezone; Git HEAD; exact command; Python executable/version; dependency/environment reference; test database type and resolved path; passed/failed/skipped/error counts; warnings; elapsed time; test report artifact; any collection/teardown failure; and explicit confirmation that primary DB/backup were not touched. Do not report “pass” if tests were skipped, collection failed, or safety was not established.

## 11. Decisions required

- Agree test acceptance thresholds and release owners.
- Resolve role names/scopes and CRM state transitions before RBAC/UAT expected behavior is fixed.
- Approve ML target, forecast horizon, validation estimand and performance criteria before ML acceptance tests.
- Approve What-If extrapolation handling, uncertainty policy, Decision rule thresholds, Gemini provider/privacy and audit retention.
- Approve migration rehearsal and backup/restore policy before any schema-changing workflow.

