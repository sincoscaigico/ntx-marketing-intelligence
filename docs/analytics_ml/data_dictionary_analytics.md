# Data Dictionary and Marketing Analytics

**Version:** 1.0  
**Last updated:** 2026-11-13  
**Status:** DRAFT  
**Document owner:** Project maintainer (name to be assigned)  
**Source of truth:** [Marketing Intelligence System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md); actual field values and structure checked read-only in the CSV named below  
**References:** [Documentation Index](../README.md), [Project Overview](../00_Project_Overview/project_overview.md), [SRS](../01_SRS/software_requirements_specification.md), [System Architecture](../02_System_Architecture/system_architecture.md), [Database Design](../03_Database_Design/database_design.md), [API Specification](../04_API_Specification/api_specification.md), [ML Specification](../06_ML_Specification/ml_specification.md)

> This document records a direct, read-only inspection of the CSV on 2026-11-13. No data was changed. Descriptive statistics are not causal findings and do not prove system implementation.

## 1. Dataset overview

| Attribute | Direct CSV inspection |
|---|---|
| File | `data/raw/Coffeeshop_Personalization_Campaign_Data.csv` |
| Project-relative path | `data/raw/Coffeeshop_Personalization_Campaign_Data.csv` |
| Rows / columns | 1,872 data rows / 11 columns (header excluded from row count) |
| Observation unit | One weekly observation for one campaign configuration (`Campaign_ID`, `Date`) |
| Configurations | 36 distinct `Campaign_ID` values; each keeps one fixed combination of Funnel, Retargeting, Audience and Creative in the observed file |
| Observations per configuration | 52 for each of the 36 IDs |
| Dates | 2024-08-04 through 2025-07-27; 52 distinct dates, each 7 days apart |
| Data character | Repeated weekly/panel observations, not 1,872 independent campaigns |
| Intended use | Descriptive advertising campaign analysis and research on supported campaign-level prediction tasks |

The observed categorical levels are Funnel `{TOFU, MOFU, BOFU}`, Retargeting `{Standard, Dynamic}`, Audience `{Custom, Lookalike_1%, Lookalike_5%}`, and Creative `{Low, High}`. The file contains one observation for each campaign configuration/date key. There are no Clicks, Impressions, customer IDs, session IDs, CRM outcomes, or independent transaction-revenue field.

### Provenance distinctions

- **Direct inspection (this task):** file path, row/column count, columns, parseable value types, ranges, date cadence, category levels, configuration consistency, missing values and duplicate checks below.
- **System Brief:** approved statement of dataset purpose, named fields, panel interpretation and product/data limitations. The direct inspection agrees with its stated size, configuration count and date span.
- **Historical research:** `docs/phase-1/data_audit.md`, `eda_initial.md`, and `metric_validation.md` report earlier analyses. Those remain dated research; their findings are not asserted to have been rerun in this task unless explicitly identified as direct checks/calculations below.

## 2. Data dictionary

CSV files do not carry a declared type system. “Observed type” below means the type inferred by parsing the values in this inspection; source libraries may initially load CSV columns as text before type inference.

| Field | Meaning | Observed/inferred type | Unit | Analysis role | Handling rule | Limitation / status |
|---|---|---|---|---|---|---|
| `Campaign_ID` | Identifier for a fixed campaign configuration in this file | Text/category | None | Repeated-observation grouping key | Keep as identifier; verify its four configuration attributes remain constant; never count each weekly row as an independent campaign | It identifies a configuration in this dataset; relationship to an external ad-platform campaign ID is `NEEDS_CONFIRMATION`. |
| `Date` | Date attached to the weekly observation | ISO date string (`YYYY-MM-DD`) | Calendar date; observations are 7 days apart | Time index and inclusive analytics filter | Parse as date; sort chronologically; do not create missing dates | Exact measurement window/time zone and whether the date labels week start/end are not defined in the CSV; `NEEDS_CONFIRMATION`. Dates fall on Sundays in the observed file. |
| `Funnel` | Campaign funnel stage | Categorical text | None | Grouping/model feature | Preserve allowed source labels; do not infer that stages are customer events | Labels are TOFU/MOFU/BOFU; mapping to platform-specific delivery rules is not encoded. |
| `Retargeting` | Retargeting configuration | Categorical text | None | Grouping/model feature | Preserve `Standard` and `Dynamic` labels | Exact platform implementation/eligibility definitions are not in the CSV; `NEEDS_CONFIRMATION`. |
| `Audience` | Configured audience segment label | Categorical text | None | Grouping/model feature | Preserve `Custom`, `Lookalike_1%`, `Lookalike_5%` | These are campaign configuration labels, not customer identities or observed behavioral clusters. |
| `Creative` | Creative personalization category | Categorical text | None | Grouping/model feature | Preserve `Low`/`High` labels | Operational definition and treatment assignment details are not in the CSV; `NEEDS_CONFIRMATION`. |
| `Audience_Size` | Audience-size value associated with the weekly observation | Integer-valued numeric | Historical research describes people/accounts; exact count semantics need confirmation | Descriptive measure / candidate feature | Treat as numeric count as recorded; grouped audience size is a mean of weekly values, not a sum across weeks | Whether this is estimated reachable audience, unique people, or platform audience size is `NEEDS_CONFIRMATION`; no individual identifiers. |
| `CTR` | Click-through rate as recorded | Decimal-valued numeric | Percent (%) per source schema and historical data dictionary; stored values appear on a percentage-point scale (e.g. `1.26`) | Observed weekly rate; arithmetic mean for summary/group analysis | Use arithmetic mean of weekly CTR values; do not call it pooled CTR | No Clicks or Impressions, so pooled CTR cannot be computed. Click definition, denominator, attribution window and scale convention should be confirmed with dataset provenance. |
| `Conversions` | Weekly conversion count as recorded | Integer | Count per weekly observation | Count outcome and sum for totals | Sum for aggregate conversions; 0 is a valid observation; do not use it as a CRM customer label | Exact event type (purchase, registration or other), attribution window and deduplication are not specified in the CSV; `NEEDS_CONFIRMATION`. |
| `ROAS` | Return on advertising spend value as recorded | Decimal-valued numeric | Ratio multiple (`x`) per historical data dictionary | Observed weekly outcome; compare arithmetic weekly mean separately from spend-weighted blended ROAS | Do not take arithmetic mean and call it blended ROAS; use Spend weights for portfolio blended value | Formula is documented historically as revenue/ad spend, but underlying revenue and attribution rules are not present; confirmation of source definition is required before treating derived revenue as accounting revenue. |
| `Spend` | Weekly advertising spend value | Decimal-valued numeric | USD per System Brief and historical data dictionary | Observed spend; sum for total; denominator in blended ROAS and CPA | Preserve as observed spend; no budget-response assumption | Currency is not encoded as a CSV column; formally confirm currency, timezone/accounting period and whether values are gross/net spend. |

The imported CSV values were checked as non-empty and parseable according to the types above. These are data-level observations, not Pydantic or database schema guarantees.

## 3. Direct data-quality results

| Check | Result on 2026-11-13 | Interpretation |
|---|---|---|
| Missing/blank values | 0 across all 11 columns | No imputation was needed or performed. |
| Exact duplicate rows | 0 | No identical full-row duplicates found. |
| Duplicate (`Campaign_ID`, `Date`) keys | 0 | Each configuration/date pair is unique in this file. |
| Date parsing / range | All values parsed as `YYYY-MM-DD`; min 2024-08-04, max 2025-07-27 | Matches the System Brief. |
| Date cadence | 52 distinct dates; adjacent dates are 7 days apart | Each observed date has a weekly cadence; no date gap in this sequence. |
| Campaign configuration | 36 IDs; 52 rows per ID; four config fields stay constant per ID | Matches the System Brief's 36 × 52 panel structure. |
| Configuration combinations | 36 distinct combinations of Funnel × Retargeting × Audience × Creative | Matches the stated 3 × 2 × 3 × 2 combination count. |
| Empty/non-numeric required values | None observed in checked fields | No row was changed or excluded. |
| Negative numeric values | None in `Audience_Size`, `CTR`, `Conversions`, `ROAS`, `Spend` | This is a basic sanity check, not proof all values are business-valid. |

### Observed numeric ranges

| Field | Min | Max | Additional observation |
|---|---:|---:|---|
| `Audience_Size` | 800 | 1,499 | Integer-valued; 658 distinct values. |
| `CTR` | 0.30 | 2.50 | 220 distinct values; interpreted as percent points according to existing source documentation, formal source definition still merits confirmation. |
| `Conversions` | 0 | 6 | Integer-valued; 7 distinct values; 586 rows have zero conversions. |
| `ROAS` | 0.80 | 5.00 | 402 distinct values. |
| `Spend` | 81.64 | 446.18 | 1,825 distinct values; currency interpretation is USD per Brief/history. |

No statistical outlier rule or approved business bounds were supplied for classifying outliers. Accordingly, this audit reports ranges and basic non-negative checks; it does not label an in-range observation erroneous or remove it. All 36 configurations and dates have balanced counts in this file, but any future filtered/subset analysis must report group sample sizes and avoid overstating small-sample comparisons.

## 4. KPI definitions and aggregation rules

Let each row `i` be a weekly observation, with spend `Sᵢ`, conversions `Cᵢ`, CTR `Tᵢ`, and ROAS `Rᵢ`.

| Metric | Definition | Interpretation and edge cases |
|---|---|---|
| Spend | `Σ Sᵢ` | Sum of recorded spend over the selected observations. |
| Conversions | `Σ Cᵢ` | Sum of recorded weekly conversion counts; do not interpret as unique CRM customers. |
| Arithmetic mean weekly CTR | `AVG(Tᵢ)` | Mean of weekly rate values. It is not pooled `Σ Clicks / Σ Impressions`; those source fields are absent. |
| Arithmetic mean weekly ROAS | `AVG(Rᵢ)` | Descriptive unweighted mean of weekly ROAS. It answers a different question from portfolio efficiency. |
| Derived Revenue | `Σ(Sᵢ × Rᵢ)` | Derived from the Spend and ROAS fields, assuming ROAS means revenue/spend. Not independent observed transaction revenue; label `Derived Revenue`. |
| Blended ROAS | `Σ(Sᵢ × Rᵢ) / Σ Sᵢ` | Spend-weighted portfolio ratio implied by the derived revenue calculation. Return `null`/undefined when total spend is zero. Do not substitute arithmetic mean weekly ROAS. |
| Blended CPA | `Σ Sᵢ / Σ Cᵢ` | Cost per recorded conversion for the selected aggregate. When total conversions are zero, CPA is undefined and must be `null`, never `0`. |
| Mean weekly Audience Size | `AVG(Audience_Sizeᵢ)` | Mean of weekly audience-size measurements; do not sum repeated weekly audience values as if they were distinct people. |

Rounding is a presentation decision and should occur after aggregation. Any report/API must state metric method and avoid presenting a derived value as observed.

### Directly recomputed dataset-level checks

These calculations were made directly from the inspected CSV in this task and are not model results:

| Statistic | Recomputed value | Note |
|---|---:|---|
| Total Spend | USD 433,804.48 | Matches the System Brief after rounding. |
| Total Conversions | 2,237 | Matches the System Brief. |
| Derived Revenue | USD 1,050,993.21 | `Σ(Spend × ROAS)`; derived, not transaction revenue. |
| Blended ROAS | 2.4227x (2.42x rounded) | `Derived Revenue / Total Spend`. |
| Arithmetic mean weekly ROAS | 2.4324x | Not the blended ROAS. |
| Arithmetic mean weekly CTR | 1.1928 (about 1.19%) | Arithmetic weekly mean, not pooled CTR. |
| Blended CPA | USD 193.9224 (USD 193.92 rounded) | Denominator 2,237 is nonzero. |

These values match the System Brief's rounded figures. Confirm dataset ROAS definition and currency provenance before using derived revenue as a business/accounting amount.

## 5. Current Analytics API mapping

Source was read statically from `backend/app/api/v1/endpoints/analytics.py`, `backend/app/services/analytics_service.py`, and `backend/app/schemas/analytics.py`. No API calls or tests were run. The source definitions have `IMPLEMENTED` status; runtime remains `UNVERIFIED`.

| Endpoint | Source calculation / grain | Filters | Empty / undefined handling in source |
|---|---|---|---|
| `GET /api/v1/analytics/summary` | Campaign count, weekly record count, total spend/conversions, `Σ(spend × roas)`, arithmetic mean weekly CTR, blended ROAS, blended CPA, period min/max | No date filters in current signature | Empty totals/counts become 0; period dates null; `average_ctr` becomes 0.0; ROAS/CPA null when denominators are zero. |
| `GET /api/v1/analytics/funnel` | Grouped KPIs by Funnel | Inclusive `start_date`, `end_date`; reversed range → 422 | No groups → `data: []`; undefined ratios null. |
| `GET /api/v1/analytics/audience` | Grouped KPIs by Audience | Same inclusive date bounds | No groups → `data: []`; undefined ratios null. |
| `GET /api/v1/analytics/retargeting` | Grouped KPIs by Retargeting | Same inclusive date bounds | No groups → `data: []`; undefined ratios null. |
| `GET /api/v1/analytics/creative` | Grouped KPIs by Creative | Same inclusive date bounds | No groups → `data: []`; undefined ratios null. |
| `GET /api/v1/analytics/timeline` | Weekly metrics grouped by recorded date, ordered ascending | Same inclusive date bounds | Returns only dates present in data; does not fill missing dates. |

Grouped/timeline rows expose `record_count`, distinct `campaign_count`, spend, conversions, derived revenue, blended ROAS, blended CPA, arithmetic mean weekly CTR, and mean weekly Audience Size. Grouped differences are descriptive, not causal. Grouped routes do not expose filter parameters for all the other dimensions in the current source.

### Zero-conversion CPA check

The suspected `CPA = 0` defect is **not present in the inspected current source**: `get_analytics_summary`, `get_grouped_analytics`, and `get_timeline_analytics` return `None` for CPA when the conversion denominator is zero; the response schema fields are optional. Test definitions in `tests/test_analytics.py` and `tests/test_analytics_breakdowns.py` assert null behavior for zero denominators, but tests were not executed in this task. Do not change current behavior to zero. Retain runtime verification as pending, and keep a regression check in the future test run.

## 6. Interpretation limits

- The CSV has campaign configuration and aggregate weekly measures, not customer/person/session identifiers or CRM purchase labels.
- It cannot support customer-level CRM conversion probability or attribution. Do not join it to CRM by fabricated keys.
- The campaign dataset does not support outcome prediction for all eight business services; current coverage is campaign advertising performance.
- Revenue is derived from Spend × ROAS and is not an independently verified transaction amount.
- No Clicks/Impressions means no pooled CTR and no reconstruction of its denominator.
- Observed differences across Funnel/Audience/Retargeting/Creative are associations in the recorded design; do not state treatment causality without a valid causal design and assumptions.
- Spend is observational in this file. It does not identify a dose-response curve; increasing spend cannot be claimed to increase ROAS.
- The observed spend interval is USD 81.64–446.18 per weekly record as documented; scenario values beyond observed support are extrapolations, not validated predictions. No “optimal budget” can be established from this data alone.
- Repeated rows are clustered by 36 configurations. Inferential analysis must account for dependence by configuration and time; row count is not an independent sample count.
- Formal measurement/attribution definitions for conversions, CTR, ROAS, audience size and currency are not encoded in the file; see `NEEDS_CONFIRMATION` entries in the dictionary.

## 7. References

- [System Brief, §§4–5](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)
- [Project Overview](../00_Project_Overview/project_overview.md)
- [SRS](../01_SRS/software_requirements_specification.md)
- [System Architecture](../02_System_Architecture/system_architecture.md)
- [Database Design](../03_Database_Design/database_design.md)
- [API Specification](../04_API_Specification/api_specification.md)
- [Historical Phase 1 data audit](../phase-1/data_audit.md)
- [Historical EDA](../phase-1/eda_initial.md)
- [Historical metric validation](../phase-1/metric_validation.md)
- [ML Specification](../06_ML_Specification/ml_specification.md)
