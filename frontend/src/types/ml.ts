import type {
  CampaignAudienceType,
  CampaignCreativeType,
  CampaignFunnelStage,
  CampaignRetargetingType,
} from "./analytics";
import type { MlModelRunSummary, MlRegistryOverviewData } from "./dashboard";

/*
 * Machine Learning Workspace Contracts
 * Strictly source-verified against:
 * - `backend/app/api/v1/endpoints/ml.py`
 * - `backend/app/schemas/ml.py`
 * - `backend/app/services/ml_service.py`
 * - `backend/artifacts/ml/model_metadata_v2.json`
 * - `backend/artifacts/ml/experiments/m5_3_experiment_metadata.json`
 */

export type MlPredictionMode = "configuration_estimate" | "next_week_forecast";

export interface MlEvaluationMetricBlock {
  readonly mae: number | null;
  readonly rmse: number | null;
  readonly r2: number | null;
  readonly wape_pct: number | null;
  readonly poisson_deviance?: number | null;
}

export interface MlSelectedModelSpec {
  readonly algorithm: string;
  readonly selection_criterion?: string;
  readonly internal_validation_metrics?: MlEvaluationMetricBlock;
  readonly holdout_metrics: MlEvaluationMetricBlock;
  readonly beats_global_baseline_rmse?: boolean;
  readonly beats_naive_persistence_rmse?: boolean;
}

export interface MlDatasetSummary {
  readonly total_rows: number;
  readonly campaign_configurations: number;
  readonly weeks_per_configuration: number;
  readonly global_spend_min: number;
  readonly global_spend_max: number;
  readonly global_spend_mean: number;
  readonly global_audience_size_min: number;
  readonly global_audience_size_max: number;
  readonly global_audience_size_mean: number;
}

export interface MlValidationProtocol {
  readonly primary_split: string;
  readonly inner_train_period?: string;
  readonly inner_validation_period?: string;
  readonly train_period?: string;
  readonly test_period?: string;
  readonly inner_train_rows?: number;
  readonly inner_validation_rows?: number;
  readonly train_rows?: number;
  readonly test_rows?: number;
  readonly secondary_split?: string;
  readonly leakage_controls?: readonly string[];
}

export interface MlFeatureSchema {
  readonly categorical_features: Readonly<Record<string, readonly string[]>>;
  readonly numeric_features_configuration_mode: readonly string[];
  readonly numeric_features_forecast_mode: readonly string[];
}

export interface MlModelCatalogMetadata {
  readonly model_version: string;
  readonly artifact_filename?: string;
  readonly artifact_sha256: string;
  readonly trained_at: string | null;
  readonly status: string;
  readonly training_data_sha256: string;
  readonly dataset_summary?: MlDatasetSummary;
  readonly validation_protocol?: MlValidationProtocol;
  readonly selected_models?: Readonly<Record<string, MlSelectedModelSpec>>;
  readonly feature_schema?: MlFeatureSchema;
  readonly limitations?: readonly string[];
  readonly registry_lineage?: Readonly<Record<string, unknown>> | null;
}

/*
 * Diagnostics & Multi-Horizon Evaluation (`GET /api/v1/ml/diagnostics`)
 */

export interface MlHorizonBlock {
  readonly horizon_key: string;
  readonly evaluation_classification: string;
  readonly prediction_target: string;
  readonly prediction_time?: string;
  readonly aggregation_window: string;
  readonly evaluated_configurations_count: number;
  readonly evaluated_observations_count: number;
  readonly target_scale?: string;
  readonly actual_vs_predicted_calculation?: string;
  readonly conversions?: Readonly<Record<string, MlEvaluationMetricBlock>>;
  readonly conversions_cumulative_4w_scale?: Readonly<Record<string, MlEvaluationMetricBlock>>;
  readonly conversions_cumulative_12w_scale?: Readonly<Record<string, MlEvaluationMetricBlock>>;
  readonly conversions_weekly_rate_equivalent?: Readonly<Record<string, MlEvaluationMetricBlock>>;
  readonly roas?: Readonly<Record<string, MlEvaluationMetricBlock>>;
}

export interface MlDiagnosticsData {
  readonly multi_horizon_evaluation: {
    readonly evaluation_protocol?: string;
    readonly horizons: Readonly<Record<string, MlHorizonBlock>>;
    readonly methodological_notes?: readonly string[];
  };
  readonly poisson_experiment?: {
    readonly production_governance_decision?: {
      readonly active_production_model_version: string;
      readonly production_model_replaced: boolean;
      readonly v3_artifact_created: boolean;
      readonly rationale: string;
    };
  };
  readonly registry_lineage?: Readonly<Record<string, unknown>> | null;
}

/*
 * Benchmarking & Model Selection (`GET /api/v1/ml/benchmarks`)
 */

export interface MlBenchmarkModelMetrics {
  readonly mae_mean?: number | null;
  readonly rmse_mean?: number | null;
  readonly rmse_std_across_folds?: number | null;
  readonly r2_mean?: number | null;
  readonly wape_pct_mean?: number | null;
  readonly weekly_equivalent_rmse_mean?: number | null;
  readonly mae?: number | null;
  readonly rmse?: number | null;
  readonly r2?: number | null;
  readonly wape_pct?: number | null;
}

export interface MlCandidateVerdict {
  readonly verdict: "SELECTED CANDIDATE" | "INSUFFICIENT EVIDENCE" | "NOT BETTER THAN BASELINE" | string;
  readonly role: string;
  readonly rationale: string;
}

export interface MlBenchmarksData {
  readonly benchmark_version: string;
  readonly dataset_and_validation_setup?: {
    readonly total_observations?: number;
    readonly total_configurations?: number;
    readonly weeks_per_configuration?: number;
    readonly track_a_future_week_known_configurations?: string;
    readonly track_b_unseen_configurations?: string;
    readonly historical_holdout_retrospective_reference?: string;
  };
  readonly negative_binomial_eligibility_check?: {
    readonly training_weeks_1_to_40_within_config_dispersion_mean: number;
    readonly overdispersion_threshold: number;
    readonly overdispersion_detected: boolean;
    readonly negative_binomial_included: boolean;
    readonly rationale: string;
  };
  readonly track_a_known_configurations?: Readonly<
    Record<
      string,
      Readonly<{
        readonly horizon_1_week_rolling_summary?: {
          readonly metrics_by_model: Readonly<Record<string, MlBenchmarkModelMetrics>>;
        };
        readonly horizon_4_week_rolling_summary?: {
          readonly metrics_by_model: Readonly<Record<string, MlBenchmarkModelMetrics>>;
        };
        readonly horizon_12_week_in_training_block?: {
          readonly metrics_by_model: Readonly<Record<string, MlBenchmarkModelMetrics>>;
        };
      }>
    >
  >;
  readonly track_b_unseen_configurations?: Readonly<
    Record<
      string,
      Readonly<{
        readonly horizon_1_week?: {
          readonly metrics_by_model: Readonly<Record<string, MlBenchmarkModelMetrics>>;
        };
        readonly horizon_4_week?: {
          readonly metrics_by_model: Readonly<Record<string, MlBenchmarkModelMetrics>>;
        };
        readonly horizon_12_week?: {
          readonly metrics_by_model: Readonly<Record<string, MlBenchmarkModelMetrics>>;
        };
      }>
    >
  >;
  readonly model_selection_verdicts?: {
    readonly conversions?: Readonly<Record<string, MlCandidateVerdict>>;
    readonly roas?: Readonly<Record<string, MlCandidateVerdict>>;
    readonly overall_production_decision?: {
      readonly active_production_model_version: string;
      readonly create_new_production_v3: boolean;
      readonly replace_active_runtime_model: boolean;
      readonly summary: string;
    };
  };
  readonly experiment_artifact_isolation?: {
    readonly is_production_active: boolean;
    readonly registered_in_production_registry: boolean;
    readonly production_v1_untouched: boolean;
    readonly production_v2_untouched: boolean;
  };
}

/*
 * Explainability & Uncertainty (`GET /api/v1/ml/explainability`)
 */

export interface MlGlobalFeatureImportanceItem {
  readonly importance_rank: number;
  readonly input_feature: string;
  readonly feature_type: string;
  readonly coefficient_effect_swing: number;
  readonly coefficient_relative_influence_pct: number;
  readonly permutation_mse_increase_mean: number;
  readonly permutation_rmse_increase_mean: number;
  readonly permutation_r2_drop_mean: number;
  readonly permutation_relative_importance_pct: number;
}

export interface MlTargetExplainability {
  readonly model_supported: boolean;
  readonly target_column: string;
  readonly model_version?: string;
  readonly estimator_type?: string;
  readonly intercept?: number;
  readonly reference_baseline_cell?: string;
  readonly evaluation_window?: string;
  readonly baseline_unpermuted_metrics?: {
    readonly rmse: number;
    readonly r2: number;
  };
  readonly feature_importance_ranking?: readonly MlGlobalFeatureImportanceItem[];
  readonly status?: string;
  readonly explanation?: string;
  readonly observed_factorial_associations?: readonly {
    readonly factor: string;
    readonly level_means_pct: Readonly<Record<string, number>>;
    readonly max_between_level_difference_pct: number;
  }[];
}

export interface MlInterpretationTaxonomy {
  readonly causal_inference_supported: boolean;
  readonly randomized_assignment_evidence: boolean;
  readonly concepts_distinction?: Readonly<
    Record<string, { readonly term: string; readonly definition: string; readonly status?: string }>
  >;
  readonly prohibited_causal_interpretations?: readonly string[];
  readonly approved_observational_interpretations?: readonly string[];
}

export interface MlExplainabilityData {
  readonly m5_4_version: string;
  readonly active_model_version: string;
  readonly artifact_sha256: string;
  readonly model_compatibility_check: {
    readonly explainer_matches_active_model: boolean;
    readonly foreign_model_importance_used: boolean;
    readonly pipeline_preprocessor_verified: boolean;
    readonly supported_targets: readonly string[];
    readonly unsupported_targets: readonly string[];
  };
  readonly targets: {
    readonly conversions: MlTargetExplainability;
    readonly roas: MlTargetExplainability;
    readonly ctr?: MlTargetExplainability;
  };
  readonly interpretation_safety_taxonomy?: MlInterpretationTaxonomy;
  readonly split_conformal_prediction_assessment?: {
    readonly calibration_leakage_check?: Readonly<Record<string, boolean>>;
    readonly runtime_interval_decision?: {
      readonly uncertainty_interval_provided: boolean;
      readonly exceedance_probability_provided: boolean;
      readonly decision_verdict: string;
      readonly rationale: string;
    };
  };
}

/*
 * Campaign Outcome Prediction (`POST /api/v1/ml/predictions`)
 */

export interface LagFeatureInputs {
  readonly conversions_lag1: number;
  readonly roas_lag1: number;
  readonly ctr_lag1: number;
  readonly spend_lag1: number;
  readonly conversions_roll4_mean: number;
  readonly roas_roll4_mean: number;
}

export interface CampaignPredictionRequest {
  readonly funnel: CampaignFunnelStage;
  readonly retargeting: CampaignRetargetingType;
  readonly audience: CampaignAudienceType;
  readonly creative: CampaignCreativeType;
  readonly spend: number;
  readonly audience_size?: number;
  readonly prediction_mode: MlPredictionMode;
  readonly lag_inputs?: LagFeatureInputs;
}

export interface PredictionOutputs {
  readonly predicted_conversions: number;
  readonly predicted_roas: number;
  readonly derived_revenue: number;
  readonly derived_cpa: number | null;
  readonly conversions_error_band_rmse: number;
  readonly roas_error_band_rmse: number;
}

export interface LocalFeatureContribution {
  readonly importance_rank_in_prediction: number;
  readonly input_feature: string;
  readonly input_value: string | number | null;
  readonly contribution_from_intercept: number;
  readonly centered_contribution_vs_training_mean: number;
  readonly impact_direction: string;
  readonly non_causal_explanation: string;
}

export interface LocalTargetExplanation {
  readonly prediction_target: string;
  readonly model_version: string;
  readonly estimator_type: string;
  readonly prediction_mode: string;
  readonly explanation_method: string;
  readonly training_mean_prediction_baseline: number;
  readonly rounded_prediction: number;
  readonly feature_contributions: readonly LocalFeatureContribution[];
}

export interface CampaignPredictionResponse {
  readonly success: boolean;
  readonly status: "READY" | "OUT_OF_HISTORICAL_RANGE" | string;
  readonly evidence_class: string;
  readonly inputs_used: Readonly<Record<string, unknown>>;
  readonly predictions: PredictionOutputs;
  readonly historical_reference: Readonly<Record<string, unknown>>;
  readonly model_info: {
    readonly model_version: string;
    readonly artifact_sha256: string;
    readonly trained_at?: string | null;
    readonly prediction_mode: string;
    readonly validation_protocol?: string;
  };
  readonly local_explanation?: {
    readonly model_version?: string;
    readonly prediction_mode?: string;
    readonly targets?: {
      readonly conversions?: LocalTargetExplanation;
      readonly roas?: LocalTargetExplanation;
    };
  };
  readonly reliability_diagnostics?: {
    readonly distance_from_training_distribution?: {
      readonly standardized_euclidean_distance: number;
      readonly training_95th_percentile_distance: number;
      readonly out_of_distribution_threshold: number;
      readonly is_within_95th_percentile: boolean;
      readonly is_out_of_distribution: boolean;
    };
    readonly prediction_interval_assessment?: {
      readonly uncertainty_interval_provided: boolean;
      readonly decision_status: string;
      readonly justification: string;
    };
    readonly uncertainty_semantics?: {
      readonly semantics_guardrail_note?: string;
      readonly confidence_interval_of_mean?: {
        readonly provided: boolean;
        readonly sample_size_n: number;
        readonly historical_roas_mean_ci95?: readonly [number, number] | null;
        readonly historical_conversions_mean_ci95?: readonly [number, number] | null;
      };
    };
  };
  readonly warnings: readonly string[];
  readonly limitations: readonly string[];
}

export type { MlModelRunSummary, MlRegistryOverviewData };

