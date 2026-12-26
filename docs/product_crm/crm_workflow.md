# CRM Consultation Workflow — Marketing Intelligence Platform

**Version:** 1.0  
**Last updated:** 2026-11-13  
**Status:** DRAFT  
**Document owner:** Project maintainer (name to be assigned)  
**Source of truth:** [Marketing Intelligence System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)  
**References:** [SRS](../01_SRS/software_requirements_specification.md), [Role-Permission Matrix](role_permission_matrix.md), [Workspace Requirements](../09_UI_UX_Workspaces/workspace_requirements.md), [Historical Phase 1 requirements](../phase-1/requirements.md), [Historical database design](../phase-1/database_design.md)

> This is a target workflow draft, not evidence of a live CRM. The inspected repository overview records CRM models/routes as absent. No schema, state enum, lead-distribution mechanism, or migration is authorized by this document.

## 1. Scope and actors

The workflow covers public/customer consultation intake, manual operational assignment, sales follow-up, interaction and appointment records, customer-visible progress, and completion or continued care. The actor set is Guest, Customer, Sales Staff, and Admin/Sales Manager. Exact role identifiers and CRM field visibility are governed by the [single canonical Role-Permission Matrix](role_permission_matrix.md).

## 2. End-to-end target workflow

| Step | Responsible actor | Data created or updated (logical; not a schema instruction) | Transition/condition | Current / target |
|---|---|---|---|---|
| 1. Submit consultation request | Guest or Customer | Request details, selected service(s), contact/context supplied by submitter; authenticated request is linked to the existing customer | Guest may submit without login. Signed-in customer creating another request must not create a duplicate customer. Required fields and identity matching are `NEEDS_CONFIRMATION`. | Target; intake not implemented in inspected source. |
| 2. Record request | System | Persist the request and its service selections; retain customer relationship when authenticated | Brief describes an initially unassigned request and gives `UNASSIGNED` as an example only if the status is agreed. Exact initial state is `NEEDS_CONFIRMATION`. | Target; CRM not implemented. |
| 3. Review queue | Admin / Sales Manager | Read request and relevant CRM context; record review action if the audit policy requires it | Queue visibility follows management scope. Review outcome/status semantics are `NEEDS_CONFIRMATION`. | Target; CRM not implemented. |
| 4. Manually assign staff | Admin / Sales Manager | Assignment actor, selected staff member, timestamp, and prior/new assignment history; reason/note if approved | Admin chooses the staff member. No automatic distribution or load balancing. Reassignment adds a history entry and does not overwrite prior assignment history. | Target; CRM not implemented. |
| 5. Accept and contact | Assigned Sales Staff | Contact/care event and follow-up information | Staff scope is limited to assigned records. Whether an explicit acceptance action/state exists is `NEEDS_CONFIRMATION`. | Target; CRM not implemented. |
| 6. Record care interactions | Assigned Sales Staff | Interaction record and any notes, with customer-visible/internal visibility classification | Do not expose internal notes to customers. Allowed interaction types, required fields, and visibility defaults are `NEEDS_CONFIRMATION`. | Target; CRM not implemented. |
| 7. Create/manage appointment when needed | Customer and/or assigned Sales Staff; Admin for operational oversight | Appointment time, format, permitted details, responsible staff, and history as authorized | Booking actor, confirmation/rejection, rescheduling, cancellation, conflict handling, and notifications are `NEEDS_CONFIRMATION`; do not infer rules from historical API examples. | Target; CRM not implemented. |
| 8. Update request progress | Assigned Sales Staff; Admin/Sales Manager within management scope | Request progress and timestamp/actor history | Only owner-approved states/transitions may be used. System Brief's example states are proposed, not final. | Target; CRM not implemented. |
| 9. Customer follows progress | Customer | No required write; optional customer response/additional information | Customer sees own request and only fields/history explicitly marked customer-visible. | Target; CRM not implemented. |
| 10. Complete or continue care | Assigned Sales Staff; Admin/Sales Manager oversees | Final/ongoing care record and permitted closure reason if defined | Completion, reopening, cancellation, and retention rules are `NEEDS_CONFIRMATION`. Do not silently delete or overwrite history. | Target; CRM not implemented. |

## 3. State model and transition policy

No final CRM request state enum or transition graph is approved by this draft. The System Brief lists `UNASSIGNED`, `ASSIGNED`, `IN_PROGRESS`, `WAITING_FOR_CUSTOMER`, `COMPLETED`, and `CANCELLED` as proposed states that must be reconciled with existing source/schema before approval. They are not asserted to exist in current code or database.

Before implementation, the owner must confirm:

- State names, initial state, allowed transitions, and whether transitions differ by actor.
- Whether “waiting for customer” can be entered/exited by Sales Staff, the customer, or both.
- Conditions for completion, cancellation, reopening, and reassignment after work starts.
- Appointment states and links between appointment outcome and request state.
- Required reason/audit fields for assignment, reassignment, and state changes.

## 4. Data visibility and audit principles

- Customer sees only their own request and content designated customer-visible.
- Sales Staff sees requests/customers assigned to them and the information needed for that work.
- Admin/Sales Manager operates on CRM within confirmed management scope; this is not technical system administration.
- Marketing roles receive no CRM PII by default. Any Intelligence insight shown in CRM must have explicit authorization and avoid attributing campaign-level observations to an individual customer without valid data.
- Preserve assignment and important status-change history; reassignment must not erase the prior assignment.
- Exact audit events, retention, deletion, and redaction policy are `NEEDS_CONFIRMATION`.

## 5. Exceptions and unresolved business rules

The System Brief does not define enough detail to prescribe behavior for duplicate guest submissions, spam/invalid requests, staff absence, reassignment after contact, failed contact attempts, appointment conflicts, customer cancellation, deletion/retention requests, or service availability changes. These cases require owner decisions before implementation. No status names, SLA, automated lead distribution, or automatic retry policy is introduced here.

## 6. Current and target state

### Current State

The Project Overview's inspected source inventory found no CRM models/routes or authentication/RBAC enforcement. Historical Phase 1 requirements and API/database design contain older examples, but are not evidence of current implementation or approved workflow rules.

### Target State

Implement an auditable CRM process with customer-owned requests, manually selected staff assignment, scope-limited care and appointment management, and customer-safe progress visibility, after the unresolved role, state, field, and exception decisions are approved.

## 7. References

- [System Brief, §2, §8–9](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)
- [Role-Permission Matrix](role_permission_matrix.md)
- [SRS](../01_SRS/software_requirements_specification.md)
- [Workspace Requirements](../09_UI_UX_Workspaces/workspace_requirements.md)
- [Phase 1 requirements (historical)](../phase-1/requirements.md)
- [Phase 1 database design (historical)](../phase-1/database_design.md)
- [Phase 1 API design (historical/supplementary)](../phase-1/api_design.md)
