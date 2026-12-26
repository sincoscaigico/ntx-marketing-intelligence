/**
 * Strict TypeScript Contracts for Decision Support Workspace.
 *
 * Verified directly against:
 * - `backend/app/api/v1/endpoints/decision_support.py`
 * - `backend/app/schemas/decision_support.py`
 * - `backend/app/schemas/ml.py`
 * - `backend/app/services/decision_support_service.py`
 * - `backend/app/services/ml_service.py` (`_explain_linear_pipeline_prediction`, `_build_prediction_reliability_diagnostics`)
 *
 * Canonical endpoints ONLY (legacy `/decision-support/*` aliases are never called):
 * - GET  /api/v1/recommendations
 * - POST /api/v1/what-if/scenarios
 * - POST /api/v1/what-if/scenarios/compare
 * - POST /api/v1/decisions/evaluate
 * - POST /api/v1/decision-explanations
 */

export const DECISION_FUNNELS = ["TOFU", "MOFU", "BOFU"] as const;
export type DecisionFunnel = (typeof DECISION_FUNNELS)[number];

export const DECISION_RETARGETING = ["Standard", "Dynamic"] as const;
export type DecisionRetargeting = (typeof DECISION_RETARGETING)[number];

export const DECISION_AUDIENCES = ["Custom", "Lookalike_1%", "Lookalike_5%"] as const;
export type DecisionAudience = (typeof DECISION_AUDIENCES)[number];

export const DECISION_CREATIVES = ["Low", "High"] as const;
export type DecisionCreative = (typeof DECISION_CREATIVES)[number];

export const ROAS_ASSUMPTION_MODES = [
  "historical_config_blended",
  "historical_portfolio_blended",
  "custom_roas",
] as const;
export type RoasAssumptionMode = (typeof ROAS_ASSUMPTION_MODES)[number];

export const DECISION_PREDICTION_MODES = [
  "configuration_estimate",
  "next_week_forecast",
] as const;
export type DecisionPredictionMode = (typeof DECISION_PREDICTION_MODES)[number];

export const DECISION_STATUSES = ["RECOMMEND", "MAINTAIN", "ADJUST", "CAUTION"] as const;
export type DecisionStatus = (typeof DECISION_STATUSES)[number];

export const GEMINI_STATUSES = [
  "GEMINI_LIVE_VERIFIED",
  "UNAVAILABLE_FALLBACK_USED",
  "PROVIDER_INVALID_SCHEMA_FALLBACK_USED",
  "PROVIDER_ERROR_FALLBACK_USED",
] as const;
export type GeminiStatus = (typeof GEMINI_STATUSES)[number];

export const EVIDENCE_DATA_NATURES = [
  "ACTUAL_HISTORICAL",
  "SIMULATED_FORMULA_MATH",
  "ESTIMATED_ML",
] as const;
export type EvidenceDataNature = (typeof EVIDENCE_DATA_NATURES)[number];

// Request Contracts (Verified against Pydantic schemas)

export interface DecisionLagFeatureInputs {
  readonly conversions_lag1: number;
  readonly roas_lag1: number;
  readonly ctr_lag1: number;
  readonly spend_lag1: number;
  readonly conversions_roll4_mean: number;
  readonly roas_roll4_mean: number;
}

export interface DecisionLagFeatureInputDraft {
  readonly conversions_lag1: string;
  readonly roas_lag1: string;
  readonly ctr_lag1: string;
  readonly spend_lag1: string;
  readonly conversions_roll4_mean: string;
  readonly roas_roll4_mean: string;
}

export interface WhatIfScenarioRequest {
  readonly campaign_id?: string | null;
  readonly funnel: DecisionFunnel;
  readonly retargeting: DecisionRetargeting;
  readonly audience: DecisionAudience;
  readonly creative: DecisionCreative;
  readonly spend: number;
  readonly audience_size?: number | null;
  readonly roas_assumption_mode: RoasAssumptionMode;
  readonly custom_roas_assumption?: number | null;
  readonly prediction_mode: DecisionPredictionMode;
  readonly lag_inputs?: DecisionLagFeatureInputs | null;
  readonly scenario_name?: string | null;
  readonly gross_margin_pct?: number | null;
  readonly custom_break_even_roas?: number | null;
  readonly comparison_spend_tiers?: readonly number[] | null;
}

export interface WhatIfCompareRequest {
  readonly scenarios: readonly WhatIfScenarioRequest[];
}

export interface DecisionEvaluationRequest {
  readonly funnel: DecisionFunnel;
  readonly retargeting: DecisionRetargeting;
  readonly audience: DecisionAudience;
  readonly creative: DecisionCreative;
  readonly spend: number;
  readonly predicted_roas: number;
  readonly predicted_conversions: number;
  readonly historical_blended_roas?: number | null;
  readonly spend_min_observed?: number | null;
  readonly spend_max_observed?: number | null;
  readonly gross_margin_pct?: number | null;
  readonly custom_break_even_roas?: number | null;
}

export interface DecisionExplanationRequest {
  readonly scenario_request: WhatIfScenarioRequest;
  readonly user_question?: string | null;
}

// Shared Governance & Sub-Blocks

export interface DecisionDataScope {
  readonly dataset_import_id: number | null;
  readonly dataset_version: string | null;
  readonly source_sha256: string | null;
  readonly period_start: string | null;
  readonly period_end: string | null;
  readonly total_campaigns: number | null;
  readonly total_observations: number | null;
}

export interface SupportingDataSource extends DecisionDataScope {
  readonly source: string | null;
  readonly retargeting_empirical_comparison: {
    readonly dynamic_blended_roas: number | null;
    readonly standard_blended_roas: number | null;
    readonly dynamic_record_count: number | null;
    readonly standard_record_count: number | null;
  } | null;
  readonly creative_empirical_comparison: {
    readonly high_mean_ctr: number | null;
    readonly low_mean_ctr: number | null;
    readonly high_conversions: number | null;
    readonly low_conversions: number | null;
    readonly high_record_count: number | null;
    readonly low_record_count: number | null;
  } | null;
}

export interface BreakEvenAnalysis {
  readonly break_even_configured: boolean;
  readonly break_even_status_label?: string | null;
  readonly break_even_status_vi?: string | null;
  readonly is_user_assumption: boolean;
  readonly business_assumption_required: boolean;
  readonly business_assumption_required_message: string | null;
  readonly profitability_verdict: string;
  readonly source: string;
  readonly formula: string | null;
  readonly gross_margin_pct_input: number | null;
  readonly break_even_roas: number | null;
  readonly predicted_roas_vs_break_even_delta: number | null;
  readonly historical_roas_vs_break_even_delta: number | null;
  readonly meets_break_even: boolean | null;
  readonly exceedance_probability_provided: boolean;
  readonly exceedance_probability: number | null;
  readonly probability_of_meeting_target: number | null;
  readonly calibration_verified_for_probability: boolean;
  readonly note: string | null;
}

export interface DecisionMatchedRule {
  readonly rule_id: string;
  readonly name: string;
  readonly outcome: string;
}

export interface DecisionProvisionalThresholds {
  readonly rule_set_version: string | null;
  readonly is_provisional: boolean;
  readonly portfolio_blended_roas_benchmark: number | null;
  readonly strong_roas_threshold: number | null;
  readonly minimum_acceptable_roas: number | null;
  readonly minimum_weekly_conversions: number | null;
  readonly maximum_acceptable_cpa: number | null;
  readonly global_historical_spend_min: number | null;
  readonly global_historical_spend_max: number | null;
  readonly governance_note: string | null;
}

export interface DecisionReliability {
  readonly is_reference_advisory_only: true;
  readonly advisory_status_label: string | null;
  readonly exceedance_probability_provided: false;
  readonly exceedance_probability: number | null;
  readonly probability_of_meeting_target: number | null;
  readonly calibration_verified_for_probability: boolean;
  readonly uncertainty_interval_provided: false;
  readonly when_recommendation_is_reference_only: readonly string[];
}

export interface DecisionSupportingMetrics {
  readonly spend: number | null;
  readonly predicted_roas: number | null;
  readonly predicted_conversions: number | null;
  readonly derived_revenue: number | null;
  readonly derived_cpa: number | null;
  readonly historical_blended_roas: number | null;
  readonly historical_observations_count: number | null;
}

export interface DecisionEngineResult {
  readonly status: DecisionStatus;
  readonly rule_set_version: string;
  readonly thresholds_are_provisional: true;
  readonly provisional_thresholds: DecisionProvisionalThresholds | null;
  readonly matched_rules: readonly DecisionMatchedRule[];
  readonly reasons: readonly string[];
  readonly recommended_actions: readonly string[];
  readonly supporting_metrics: DecisionSupportingMetrics | null;
  readonly break_even_analysis: BreakEvenAnalysis | null;
  readonly decision_reliability: DecisionReliability;
  readonly supporting_data_source: SupportingDataSource | null;
  readonly warnings: readonly string[];
  readonly human_review_required: true;
}

export interface DecisionEvaluationResponse {
  readonly success: true;
  readonly data: DecisionEngineResult;
}

// 1. Marketing Recommendations (`GET /api/v1/recommendations`)

export interface RecommendationPredictionAndUncertainty {
  readonly model_version: string | null;
  readonly active_reference_model_version: string | null;
  readonly uncertainty_interval_provided: boolean;
  readonly exceedance_probability_provided: boolean;
  readonly is_reference_advisory_only: boolean;
}

export interface RecommendationItem {
  readonly recommendation_id: string;
  readonly category: string;
  readonly priority: string;
  readonly title: string;
  readonly content: string;
  readonly rationale: string | null;
  /** Only populated when backend explicitly provides top-level `data_nature` on the recommendation itself. */
  readonly explicit_data_nature: EvidenceDataNature | null;
  readonly related_campaign_configurations: readonly string[];
  readonly observation_count: number | null;
  readonly model_used: boolean;
  readonly model_version: string | null;
  readonly prediction_and_uncertainty: RecommendationPredictionAndUncertainty | null;
  readonly data_scope: DecisionDataScope | null;
  readonly logic_explanation: string | null;
  readonly business_assumptions: readonly string[];
  readonly applicable_scope: string | null;
  readonly limitations_and_warnings: readonly string[];
  readonly confidence_and_limitations: string | null;
  readonly recommended_next_action: string | null;
  readonly supporting_kpi_entries: readonly { readonly key: string; readonly value: string }[];
}

export interface DecisionThresholdGovernance {
  readonly hardcoded_break_even_roas_used: boolean;
  readonly requires_user_gross_margin_or_custom_break_even: boolean;
  readonly business_assumption_prompt: string | null;
}

export interface DecisionReliabilityGovernance {
  readonly is_reference_advisory_only: boolean;
  readonly exceedance_probability_provided: boolean;
  readonly uncertainty_interval_provided: boolean;
  readonly advisory_disclaimer: string | null;
}

export interface MarketingRecommendationsResponse {
  readonly success: true;
  readonly generated_at: string | null;
  readonly rule_set_version: string | null;
  readonly active_model_version: string | null;
  readonly data_scope: DecisionDataScope | null;
  readonly total_recommendations: number;
  readonly recommendations: readonly RecommendationItem[];
  readonly decision_threshold_governance: DecisionThresholdGovernance | null;
  readonly decision_reliability_governance: DecisionReliabilityGovernance | null;
  readonly governance_notes: readonly string[];
}

// 2 & 3. What-If Scenario Explorer & Compare (Complete Backend Contract)

export interface WhatIfScenarioInputsEcho {
  readonly campaign_id: string | null;
  readonly funnel: string;
  readonly retargeting: string;
  readonly audience: string;
  readonly creative: string;
  readonly spend: number | null;
  readonly audience_size: number | null;
  readonly prediction_mode: string;
  readonly roas_assumption_mode: string;
  readonly gross_margin_pct: number | null;
  readonly custom_break_even_roas: number | null;
}

export interface HistoricalObservedBaseline {
  readonly data_nature: "ACTUAL_HISTORICAL";
  readonly evidence_class: string | null;
  readonly source: string | null;
  readonly campaign_id: string | null;
  readonly observations_count: number | null;
  readonly period_start: string | null;
  readonly period_end: string | null;
  readonly spend_min: number | null;
  readonly spend_max: number | null;
  readonly spend_mean: number | null;
  readonly historical_blended_roas: number | null;
  readonly historical_mean_conversions: number | null;
  readonly historical_mean_ctr: number | null;
  readonly historical_blended_cpa: number | null;
  readonly historical_mean_weekly_derived_revenue: number | null;
}

export interface SimulatedReferenceMath {
  readonly data_nature: "SIMULATED_FORMULA_MATH";
  readonly evidence_class: string | null;
  readonly formula: string | null;
  readonly reference_roas_used: number | null;
  readonly reference_roas_source: string | null;
  readonly simulated_revenue: number | null;
  readonly revenue_delta_vs_historical_mean: number | null;
  readonly note: string | null;
}

export interface WhatIfMlPrediction {
  readonly data_nature: "ESTIMATED_ML";
  readonly evidence_class: string | null;
  readonly model_version: string | null;
  readonly predicted_conversions: number;
  readonly predicted_roas: number;
  readonly derived_revenue: number | null;
  readonly derived_cpa: number | null;
  readonly conversions_holdout_rmse: number | null;
  readonly roas_holdout_rmse: number | null;
  readonly revenue_delta_vs_historical_mean: number | null;
}

export interface BudgetVsConfigurationComparison {
  readonly budget_change_on_same_configuration: {
    readonly reference_historical_mean_spend: number | null;
    readonly scenario_spend: number | null;
    readonly spend_delta: number | null;
    readonly predicted_roas_at_historical_mean_spend: number | null;
    readonly predicted_roas_at_scenario_spend: number | null;
    readonly predicted_roas_delta: number | null;
    readonly predicted_conversions_at_historical_mean_spend: number | null;
    readonly predicted_conversions_at_scenario_spend: number | null;
    readonly predicted_conversions_delta: number | null;
    readonly interpretation: string | null;
  } | null;
  readonly configuration_changes_at_same_spend: readonly {
    readonly lever: string;
    readonly from_value: string;
    readonly to_value: string;
    readonly alternative_campaign_id: string | null;
    readonly same_spend: number | null;
    readonly alternative_predicted_roas: number | null;
    readonly predicted_roas_delta: number | null;
    readonly alternative_predicted_conversions: number | null;
    readonly predicted_conversions_delta: number | null;
    readonly alternative_historical_blended_roas: number | null;
    readonly alternative_historical_mean_conversions: number | null;
  }[];
}

export interface ActualVsSimulatedComparison {
  readonly actual_historical_configuration_mean: {
    readonly data_nature: "ACTUAL_HISTORICAL";
    readonly weekly_spend: number | null;
    readonly roas: number | null;
    readonly weekly_conversions: number | null;
    readonly weekly_derived_revenue: number | null;
    readonly observations_count: number | null;
  } | null;
  readonly simulated_formula_reference: {
    readonly data_nature: "SIMULATED_FORMULA_MATH";
    readonly weekly_spend: number | null;
    readonly roas_assumed: number | null;
    readonly weekly_derived_revenue: number | null;
    readonly revenue_delta_vs_actual_historical: number | null;
  } | null;
  readonly ml_model_estimation: {
    readonly data_nature: "ESTIMATED_ML";
    readonly model_version: string | null;
    readonly weekly_spend: number | null;
    readonly predicted_roas: number | null;
    readonly predicted_weekly_conversions: number | null;
    readonly predicted_weekly_derived_revenue: number | null;
    readonly roas_delta_vs_actual_historical: number | null;
    readonly conversions_delta_vs_actual_historical: number | null;
    readonly revenue_delta_vs_actual_historical: number | null;
  } | null;
}

export interface ScenarioComparisonClarityEntry {
  readonly label: EvidenceDataNature;
  readonly description: string | null;
  readonly source_blocks: readonly string[];
}

export interface ScenarioComparisonClarity {
  readonly strict_separation_enforced: boolean;
  readonly result_types: readonly ScenarioComparisonClarityEntry[];
}

export interface LocalFeatureContribution {
  readonly importance_rank_in_prediction: number | null;
  readonly input_feature: string;
  readonly input_value: string;
  readonly contribution_from_intercept: number | null;
  readonly centered_contribution_vs_training_mean: number | null;
  readonly impact_direction: string | null;
  readonly non_causal_explanation: string | null;
}

export interface TargetLocalExplanation {
  readonly prediction_target: string;
  readonly estimator_type: string | null;
  readonly explanation_method: string | null;
  readonly training_mean_prediction_baseline: number | null;
  readonly rounded_prediction: number | null;
  readonly additivity_verified: boolean | null;
  readonly feature_contributions: readonly LocalFeatureContribution[];
}

export interface WhatIfLocalExplanation {
  readonly model_version: string | null;
  readonly prediction_mode: string | null;
  readonly model_compatibility_verified: boolean | null;
  readonly foreign_model_importance_used: boolean | null;
  readonly targets: {
    readonly roas: TargetLocalExplanation | null;
    readonly conversions: TargetLocalExplanation | null;
  };
  readonly limitations_and_warnings: readonly string[];
}

export interface PredictionReliabilityDiagnostics {
  readonly reliability_status: string | null;
  readonly triggered_reliability_flags: readonly string[];
  readonly configuration_coverage: {
    readonly is_known_configuration: boolean | null;
    readonly campaign_id: string | null;
    readonly historical_observations_count: number | null;
    readonly minimum_recommended_observations: number | null;
    readonly has_sufficient_observations: boolean | null;
  } | null;
  readonly spend_range_check: {
    readonly input_value: number | null;
    readonly config_historical_range: readonly [number, number] | null;
    readonly global_historical_range: readonly [number, number] | null;
    readonly is_within_config_range: boolean | null;
    readonly is_within_global_range: boolean | null;
    readonly standardized_z_score: number | null;
    readonly relative_deviation_from_config_mean_pct: number | null;
  } | null;
  readonly audience_size_range_check: {
    readonly input_value: number | null;
    readonly config_historical_range: readonly [number, number] | null;
    readonly global_historical_range: readonly [number, number] | null;
    readonly is_within_config_range: boolean | null;
    readonly is_within_global_range: boolean | null;
    readonly standardized_z_score: number | null;
  } | null;
  readonly distance_from_training_distribution: {
    readonly metric: string | null;
    readonly standardized_euclidean_distance: number | null;
    readonly training_95th_percentile_distance: number | null;
    readonly training_99th_percentile_distance: number | null;
    readonly out_of_distribution_threshold: number | null;
    readonly is_within_95th_percentile: boolean | null;
    readonly is_out_of_distribution: boolean | null;
  } | null;
  readonly prediction_interval_assessment: {
    readonly uncertainty_interval_provided: boolean;
    readonly decision_status: string | null;
    readonly justification: string | null;
  } | null;
}

export interface BudgetTierEvaluation {
  readonly spend: number;
  readonly is_current_scenario_spend: boolean;
  readonly estimated_conversions: number | null;
  readonly estimated_roas: number | null;
  readonly estimated_revenue: number | null;
  readonly reference_roas: number | null;
  readonly simulated_formula_revenue: number | null;
  readonly model_version: string | null;
  readonly reliability_status: string | null;
  readonly triggered_reliability_flags: readonly string[];
  readonly extrapolation_warnings: readonly string[];
}

export interface BudgetScenarioComparison {
  readonly model_version: string | null;
  readonly config_historical_spend_range: readonly [number, number] | null;
  readonly global_historical_spend_range: readonly [number, number] | null;
  readonly spend_tiers: readonly BudgetTierEvaluation[];
  readonly non_causal_budget_disclaimer: string | null;
}

export interface ConfigurationAlternativeComparison {
  readonly lever: string;
  readonly from_value: string;
  readonly to_value: string;
  readonly same_spend: number | null;
  readonly alternative_campaign_id: string | null;
  readonly current_historical_blended_roas: number | null;
  readonly alternative_historical_blended_roas: number | null;
  readonly historical_roas_difference: number | null;
  readonly current_predicted_roas: number | null;
  readonly alternative_predicted_roas: number | null;
  readonly predicted_roas_delta: number | null;
  readonly current_predicted_conversions: number | null;
  readonly alternative_predicted_conversions: number | null;
  readonly predicted_conversions_delta: number | null;
  readonly alternative_estimated_revenue: number | null;
  readonly estimated_revenue_delta: number | null;
  readonly supporting_observations: number | null;
  readonly uncertainty_interval_provided: boolean;
  readonly limitations: readonly string[];
}

export interface ConfigurationComparison {
  readonly fixed_spend: number | null;
  readonly evaluated_levers: readonly string[];
  readonly comparisons: readonly ConfigurationAlternativeComparison[];
  readonly non_causal_configuration_disclaimer: string | null;
}

export interface ScenarioReliabilityBlock {
  readonly reliability_status: string | null;
  readonly triggered_reliability_flags: readonly string[];
  readonly historical_observations_count: number | null;
  readonly minimum_recommended_observations: number | null;
  readonly has_sufficient_historical_data: boolean | null;
  readonly is_within_config_spend_range: boolean | null;
  readonly is_within_global_spend_range: boolean | null;
  readonly is_extrapolation: boolean | null;
  readonly extrapolation_level: string | null;
  readonly global_historical_spend_range: readonly [number, number] | null;
  readonly config_historical_spend_range: readonly [number, number] | null;
  readonly uncertainty_interval_provided: boolean;
  readonly exceedance_probability_provided: boolean;
  readonly uncertainty_interval_note: string | null;
}

export interface WhatIfAlternativeSuggestion {
  readonly title: string;
  readonly funnel: DecisionFunnel;
  readonly retargeting: DecisionRetargeting;
  readonly audience: DecisionAudience;
  readonly creative: DecisionCreative;
  readonly suggested_spend: number;
  readonly predicted_roas: number;
  readonly predicted_roas_delta: number;
  readonly predicted_conversions: number;
  readonly predicted_conversions_delta: number;
  readonly reason: string;
}

export interface WhatIfScenarioResponse {
  readonly success: true;
  readonly scenario_name: string;
  readonly readiness_status: string;
  readonly scenario_inputs: WhatIfScenarioInputsEcho | null;
  readonly historical_observed_baseline: HistoricalObservedBaseline;
  readonly simulated_reference_math: SimulatedReferenceMath;
  readonly ml_prediction: WhatIfMlPrediction;
  readonly budget_vs_configuration_comparison: BudgetVsConfigurationComparison | null;
  readonly budget_scenario_comparison: BudgetScenarioComparison | null;
  readonly configuration_comparison: ConfigurationComparison | null;
  readonly actual_vs_simulated_comparison: ActualVsSimulatedComparison | null;
  readonly scenario_comparison_clarity: ScenarioComparisonClarity | null;
  readonly scenario_reliability: ScenarioReliabilityBlock | null;
  readonly reliability_diagnostics: PredictionReliabilityDiagnostics | null;
  readonly local_explanation: WhatIfLocalExplanation | null;
  readonly decision_engine: DecisionEngineResult;
  readonly recommended_alternatives?: readonly WhatIfAlternativeSuggestion[];
  readonly supporting_data_source: SupportingDataSource | null;
  readonly assumptions: readonly string[];
  readonly warnings: readonly string[];
  readonly limitations: readonly string[];
}

export interface WhatIfCompareResponse {
  readonly success: true;
  readonly scenario_count: number;
  readonly model_version: string;
  readonly rule_set_version: string;
  readonly scenarios: readonly WhatIfScenarioResponse[];
  readonly comparison_notes: readonly string[];
}

// 5. Decision Advisor Explanation (`POST /api/v1/decision-explanations`)

export interface StructuredAdvisorExplanation {
  readonly title: string;
  readonly summary: string;
  readonly analysis: string;
  readonly reasons: readonly string[];
  readonly actions: readonly string[];
  readonly risks: readonly string[];
  readonly limitations: readonly string[];
}

export interface DecisionExplanationResponse {
  readonly success: true;
  readonly gemini_status: GeminiStatus;
  readonly provider_note: string | null;
  readonly authoritative_decision_status: DecisionStatus;
  readonly rule_set_version: string | null;
  readonly model_version: string | null;
  readonly explanation: StructuredAdvisorExplanation;
  readonly validated_scenario_result: WhatIfScenarioResponse | null;
}
