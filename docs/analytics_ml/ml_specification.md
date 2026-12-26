# Machine Learning Specification — Marketing Intelligence Platform

**Version:** 1.0  
**Last updated:** 2026-11-13  
**Status:** DRAFT  
**Document owner:** Project maintainer (name to be assigned)  
**Source of truth:** [Marketing Intelligence System Brief](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)  
**References:** [Documentation Index](../README.md), [Project Overview](../00_Project_Overview/project_overview.md), [SRS](../01_SRS/software_requirements_specification.md), [System Architecture](../02_System_Architecture/system_architecture.md), [Database Design](../03_Database_Design/database_design.md), [API Specification](../04_API_Specification/api_specification.md), [Data Dictionary & Analytics](../05_Data_Dictionary_Analytics/data_dictionary_analytics.md)

> This is a target/research specification, not evidence of a trained or deployed model. The inspected repository inventory has research scripts/reports but no production inference service, model artifact, registry, or prediction route. No training or evaluation was run for this document.

## 1. ML objectives and status

### Target purpose

Use campaign data to characterize campaign behavior, evaluate supported campaign outcome predictions, and provide bounded evidence for Marketing decision support. ML outputs must carry target, model/version, evaluation context and limitations. Analytics, prediction, scenario simulation, deterministic decisions, and generated explanations remain distinct output classes.

### Current State

- The CSV contains 36 repeated campaign configurations with weekly measures; it has no individual customer/session keys or CRM conversion labels.
- Phase 1 has data/EDA/ML feasibility scripts and historical reports. Those are research artifacts, not a production training/inference pipeline.
- No production model artifact, model-serving route, or inference service is recorded in the Project Overview/source inventory.
- Current Campaign and Analytics routes are documented in [API Specification](../04_API_Specification/api_specification.md); no ML endpoint is part of Current API.
- **Production model status: NOT IMPLEMENTED. Current model runtime metrics: NOT EVALUATED.** Historical experiments below are unrerun research results only.

## 2. Candidate ML tasks

| Candidate task | Business objective / task | Target and unit | Candidate features (availability must be verified at prediction time) | Label creation and preprocessing | Candidate algorithms / evaluation | Status, risks and limits |
|---|---|---|---|---|---|---|
| A. Weekly Conversions prediction | Estimate weekly campaign conversion count for supported campaign configurations; count regression | `Conversions` per campaign-configuration/week | `Funnel`, `Retargeting`, `Audience`, `Creative`; prospective/planned `Spend` and `Audience_Size` only if those values are known before the prediction cutoff | Target is the recorded weekly count. Validate integer/nonnegative values; one-hot encode categorical features. Do not include same-week CTR, ROAS, derived Revenue, or CPA for a pre-campaign prediction. Confirm whether `Spend` is planned or realized and whether Audience_Size is available at cutoff. | Baselines: global training mean and configuration-history mean where history is legitimately available. Candidates: Ridge/regularized regression, Poisson/count regression, Random Forest; MAE, RMSE, WAPE (undefined if test sum of actuals is zero), contextual R². | **Research candidate; NOT EVALUATED in this task; not implemented.** Weekly noise, repeated config rows, small number of configurations, timing leakage; no CRM/customer intent inference. |
| B. Weekly ROAS prediction | Estimate the recorded weekly campaign ROAS for supported configurations; regression | `ROAS` per campaign-configuration/week | Campaign setup variables and only prospective budget/audience inputs available at cutoff; lagged features only for next-week forecasting | Target is the recorded weekly ROAS. Do not use same-week Revenue, Conversions, CTR (unless available before cutoff), CPA or target-derived values. Confirm Spend semantics/timing. | Baselines: training mean and permitted configuration-history baseline. Candidates: Ridge and tree-based regression from historical research, subject to new validation. MAE, RMSE, R²; report scale and compare to baseline. | **Research candidate; NOT EVALUATED in this task; not implemented.** ROAS provenance/attribution and small panel limit generalization. Does not predict independent realized revenue. |
| C. Next-week forecast (alternative operational task) | Forecast the next observation for a known configuration using only information available before that week | `Conversions` or `ROAS` for configuration at week `t+1` | Setup variables and lag/rolling features from weeks `≤ t`; no future/current-week outcome features | Construct lag features within each configuration after sorting by date; no backward fill from future; define warm-up rows and forecast origin explicitly | Naive last-value/configuration mean baselines; candidate regression/forecasting methods. Rolling-origin temporal evaluation; MAE/RMSE/WAPE for counts, MAE/RMSE for ROAS. | **Needs a separately approved target and evaluation protocol.** Historical report experiments are not rerun. A single train/test result does not establish deployment readiness. |
| D. Campaign-configuration segmentation | Explore profiles of campaign configurations, not customers | Unit should be one of the 36 configuration IDs, using train-period summaries or explicitly specified stable features | Candidate per-configuration aggregates/variability for weekly measures; categorical setup factors should be handled separately or clearly encoded | Build summaries from a specified period; scale continuous variables; avoid mixing future observations into a historical segment assignment; inspect duplicate/redundant features | Candidate K-means/hierarchical clustering only as exploratory methods; assess silhouette where meaningful, resampling/stability, sensitivity to scaling/feature choices, and domain interpretability. No ground-truth class metric exists. | **Exploratory candidate; not evaluated or implemented.** At most 36 configuration-level units; clusters are not customer segments and can be unstable. |
| E. Customer/session behavioral segmentation | Segment actual customers or sessions | Customer/session unit with stable identifiers and behavior histories | Requires customer/session-level event or transaction features | Requires an approved, privacy-reviewed source and identity/consent policy | Algorithm and evaluation are **NEEDS_CONFIRMATION** after data audit | **Not feasible with the current CSV alone.** It contains no user/session IDs or event-level behavior. Do not label campaign configurations as customer clusters. |
| F. CRM purchase-intent / service-conversion prediction | Predict whether an individual CRM lead buys a service | Customer/lead and outcome window | Requires consented CRM history, service outcome labels, timestamped features, and a leakage-safe observation cutoff | Requires independently defined labels, cohort, attribution and privacy/legal review | Cannot specify a validated algorithm/metric before those data and label definitions exist | **Insufficient data / out of current dataset scope.** Explicitly prohibited to claim this prediction from the campaign CSV. |

### Candidate feature timing and leakage controls

The feature list must be defined by the actual question time, not merely by which columns exist:

- For a **pre-campaign/configuration estimate**, categorical settings are potentially known before launch. Planned spend and audience size may be inputs only if the values are confirmed available at that time. The CSV's `Spend` is described in historical data documentation as actual weekly spend; using it as planned budget without evidence changes feature meaning and is `NEEDS_CONFIRMATION`.
- Same-week `CTR` is an outcome observed after delivery begins; exclude it from a pre-campaign forecast. It may be used as a lag only in a next-week task if recorded before the forecast cutoff.
- Same-week `Conversions` cannot predict same-week ROAS as an input without target leakage/target coupling. `Revenue` is derived from ROAS × Spend and must not be used to predict ROAS. `CPA` is also derived and undefined at zero conversions.
- Never use a future week, held-out outcome, or whole-series statistic when creating a feature for an earlier prediction point.
- `Campaign_ID` is a grouping key for validation, not a generalizable feature by default; otherwise the model may memorize the 36 observed configurations.

## 3. Segmentation specification

### Supported object with current data

The only defensible entity to cluster from the present CSV is a **campaign configuration** (or an explicitly defined campaign-week behavior observation with dependence accounted for). The recommended exploratory unit is one configuration, summarized over a chosen training/reference period, yielding no more than 36 units. It is not an individual customer, customer cohort, or session.

Potential numeric features include period-specific mean and variability of spend, CTR, conversions, ROAS and audience size. Selection must avoid redundant/derived measures and look-ahead. The categorical configuration attributes can be used for post-hoc interpretation or encoded only under a documented method; they should not be mistaken for observed customer traits.

### Proposed exploratory workflow

1. Fix the segmentation unit, reference window, permitted features and missing-value policy before fitting.
2. Aggregate only rows available within the reference/training window; record `n` configurations and period.
3. Inspect feature distributions, units, redundancy and outliers; scale numeric features using parameters fitted only on the analysis/training subset.
4. Compare a small number of interpretable methods (for example, K-means and hierarchical clustering) against simple non-clustered descriptions; no algorithm is selected by this document.
5. Evaluate silhouette only where its assumptions apply, plus cluster stability under resampling/initialization, sensitivity to scaling/feature choice, size balance and domain interpretability.
6. Describe clusters as exploratory campaign-configuration profiles. Do not claim customer behavior, causal effects, or stable deployment segments without new validation.

Customer/session segmentation requires a different, consented dataset with identifiers and behavior events; it is **not supported** by current columns.

## 4. Predictive modeling and validation lifecycle

1. **Data preparation:** load a versioned read-only source; validate expected columns/types/date order, unique configuration/date keys, missingness and permitted values. Do not silently impute or drop rows. Record source/version and any approved transformations.
2. **Feature engineering:** define the prediction cutoff, target horizon and entity. Fit encoding/scaling within each training fold. Create lags within configuration using past data only. Keep target-derived metrics out of predictors.
3. **Train/validation/test:** use forward/rolling temporal evaluation for future-week use. Keep each validation/test period later than its training period. For generalization to unseen configurations, add a GroupKFold/leave-configurations-out analysis grouped by `Campaign_ID`; treat this as a different estimand and note the dataset has only 36 configuration groups. Avoid random row splitting.
4. **Model training:** establish simple global/configuration/naive baselines first. Tune candidate models only within the training/validation region. Freeze preprocessing and hyperparameters before final holdout evaluation.
5. **Evaluation:** report metrics with target units, number of observations/configurations, time period, baseline comparison, and group/time uncertainty. Do not use one historical score as a production guarantee.
6. **Comparison/selection:** select only if a model improves on relevant baseline under the intended evaluation, is stable enough for the use case, and its feature timing is valid. Otherwise retain descriptive analysis and report prediction limitations.
7. **Artifact/versioning:** if later approved, package preprocessing and estimator together; record artifact checksum/reference, target, features, training data version/window, code/dependency version, evaluation and approval. No artifact currently exists in inspected inventory.
8. **Inference:** validate required feature names, types, allowed categories, finite values and supported ranges; return target/unit, model version and limitations. Do not silently coerce unknown categories or extrapolate as validated.
9. **Monitoring/retraining:** define drift, outcome availability, evaluation cadence, approval/rollback and data-retention policy before production. These are currently `NEEDS_CONFIRMATION`.

### Split strategy notes

- **Temporal split / rolling origin** estimates future performance for the observed repeated configurations. The Phase 1 report used a historical 40-week train / 12-week test split. It is a previous experiment design, not a newly approved universal split or rerun result.
- **Configuration-group holdout** estimates transfer to held-out configuration groups, not future time. With 36 total groups and weekly dependence, all dates from a held-out configuration must stay together. It does not establish performance on arbitrary real-world campaigns outside this dataset's design.
- If the intended use is not decided (new configuration vs next-week forecast), both evaluation questions should remain separate; do not choose a split that makes the intended use appear easier.
- For temporal validation, feature scaling/encoding, feature selection and hyperparameter tuning must be fitted only on training data. Any rolling feature must be generated chronologically inside each configuration.

## 5. Model evaluation metrics

| Task | Primary metrics | Notes |
|---|---|---|
| Conversions count regression | MAE (conversions), RMSE (conversions); WAPE if `Σ y > 0`; R² as supplementary context | Zero-heavy targets make MAPE unsuitable/undefined. WAPE is undefined if the evaluation-period sum of actual conversions is zero. Report baseline and errors by time/configuration when sample size permits. |
| ROAS regression | MAE (ROAS x), RMSE (ROAS x), R² as supplementary context | Always compare to a training-only baseline. Avoid interpreting R² alone; no result is accepted without a reproducible split and baseline. |
| Configuration clustering | Silhouette where applicable; stability/sensitivity; cluster size and interpretability | No labels; do not report classification accuracy or imply “true” segments. |
| CRM purchase-intent classification | Not specified | Current dataset lacks CRM-level labels and is insufficient; metric selection follows a separate data/label definition if approved later. |

**Current production model evaluation: `NOT EVALUATED`.** No model training/evaluation ran for this Phase 4 task.

### Historical Phase 1 results (not rerun / not acceptance evidence)

`docs/phase-1/ml_feasibility_review.md` reports a historical 40-week/12-week temporal experiment and leave-configurations-out experiment. Values below are copied as prior research claims only; this task did not reproduce them, inspect a persisted artifact, or establish their reproducibility. They must not be presented as current deployment metrics:

| Historical report result | Reported value | Status |
|---|---:|---|
| Conversions, Ridge, temporal split | MAE 0.7635; RMSE 0.9645; R² 0.1685; WAPE 65.19% | Historical report only; unverified now |
| ROAS, Ridge, temporal split | MAE 0.8437x; RMSE 0.9996; R² 0.1968; WAPE 34.76% | Historical report only; unverified now |
| Conversions, Random Forest, configuration holdout | R² 0.0165 | Historical report only; unverified now |
| ROAS, Random Forest, configuration holdout | R² 0.2099 | Historical report only; unverified now |

The historical `ml_feasibility_review.md` also makes stronger business interpretations about lift/generalization and budget use. The System Brief governs: observed differences are not automatically causal, and no optimal-budget or guaranteed-return claim is allowed. The reported scores do not demonstrate a production model or justify a CRM prediction.

## 6. Target ML integration architecture

### Current State

No ML API route, serving service, model artifact, model metadata store or inference function was found in the inspected implementation inventory. The Current API catalog therefore contains no ML endpoint. Research scripts are offline research, not an online service.

### Target State

```mermaid
flowchart LR
    Caller[Authorized workspace] --> API[FastAPI input validation and RBAC]
    API --> Service[ML service interface]
    Service --> Pipeline[Versioned preprocessing + model artifact]
    Pipeline --> Validate[Output validation and provenance]
    Validate --> API
    API --> Caller
```

Target components:

- **ML Service:** loads an approved versioned pipeline, keeps business/API concerns outside estimator code, and rejects unsupported targets/inputs.
- **Model artifact:** preprocessing plus model, versioned and integrity-checked; no artifact is present/created in this phase.
- **Model metadata:** target, feature list/timing, training data version/window, validation split, metrics, limits, approval and artifact identifier. Persistence mechanism requires separate design.
- **Prediction API:** proposed only in [API Specification](../04_API_Specification/api_specification.md); not Current API. Request/output schemas require approval and must specify whether the task is pre-campaign estimate or next-week forecast.
- **Input validation:** enforce categorical domains, finite numeric values, required fields and empirically supported ranges; distinguish invalid inputs from explicit extrapolation warnings.
- **Output validation:** ensure finite values, target semantics, model version and limitations; never relabel predictions as observed facts.
- **Errors:** return safe errors without secrets, stack traces or filesystem paths. Error envelope and status codes require API contract approval.
- **Authorization:** enforce the canonical Role-Permission Matrix in the backend; no role mapping is assumed here.

ML must not connect directly to Gemini or grant Gemini database/model-artifact access. Any explanation flow is backend-mediated and belongs to the separate target architecture.

## 7. Limits and decisions requiring confirmation

- No CRM conversion or service-purchase prediction from this campaign dataset.
- No independent revenue prediction where revenue is derived from Spend × ROAS; ROAS and Spend semantics must first be confirmed.
- No causal claims from descriptive associations or predictive feature importance.
- No claim that increased spend raises ROAS or that the current data determines an optimal budget.
- No extrapolation beyond the observed design/ranges as validated model behavior.
- No fabricated, oversampled or synthetic rows to improve reported metrics.
- Confirm exact conversion event, attribution window, CTR/ROAS definitions, currency, and whether `Spend`/`Audience_Size` are available before the prediction cutoff.
- Choose primary prediction use: new campaign configuration estimate vs next-week forecast; validation estimand and acceptable performance must follow that choice.
- Approve whether configuration-level exploratory clustering is useful and what evidence threshold is needed before calling segments stable.
- Any customer/session data acquisition, privacy/consent basis, CRM linkage, model monitoring, artifact hosting, retention and inference permissions require separate owner approval.

## 8. References

- [System Brief, §§4–5, 7–8](../Marketing_Intelligence_System_Brief_for_Codex_Antigravity_v1.md)
- [Data Dictionary & Analytics](../05_Data_Dictionary_Analytics/data_dictionary_analytics.md)
- [Project Overview](../00_Project_Overview/project_overview.md)
- [SRS](../01_SRS/software_requirements_specification.md)
- [System Architecture](../02_System_Architecture/system_architecture.md)
- [Database Design](../03_Database_Design/database_design.md)
- [API Specification](../04_API_Specification/api_specification.md)
- [Historical Phase 1 ML problem definition](../phase-1/ml_problem_definition.md)
- [Historical Phase 1 ML feasibility review](../phase-1/ml_feasibility_review.md)
- [Historical Phase 1 data audit](../phase-1/data_audit.md)
- [Historical Phase 1 metric validation](../phase-1/metric_validation.md)
