import type {
  AnalyticsSummaryResponse,
  AnonymousLeadFunnelResponse,
  DatasetImportItem,
  DatasetLineageSummary,
  FunnelAnalyticsItem,
  PaginatedListEnvelope,
} from "./dashboard";

/*
 * Analytics & Dataset Management Contracts
 * Strictly source-verified against:
 * - `backend/app/api/v1/endpoints/analytics.py`
 * - `backend/app/schemas/analytics.py`
 * - `backend/app/api/v1/endpoints/datasets.py`
 * - `backend/app/schemas/dataset.py`
 * - `backend/app/services/data_pipeline_service.py`
 */

export const CANONICAL_FUNNEL_STAGES = ["TOFU", "MOFU", "BOFU"] as const;
export type CampaignFunnelStage = (typeof CANONICAL_FUNNEL_STAGES)[number];

export const CANONICAL_RETARGETING_TYPES = ["Standard", "Dynamic"] as const;
export type CampaignRetargetingType = (typeof CANONICAL_RETARGETING_TYPES)[number];

export const CANONICAL_AUDIENCE_TYPES = ["Custom", "Lookalike_1%", "Lookalike_5%"] as const;
export type CampaignAudienceType = (typeof CANONICAL_AUDIENCE_TYPES)[number];

export const CANONICAL_CREATIVE_TYPES = ["Low", "High"] as const;
export type CampaignCreativeType = (typeof CANONICAL_CREATIVE_TYPES)[number];

export type AnalyticsDimensionKey = "funnel" | "audience" | "retargeting" | "creative";

export interface AnalyticsDateRangeQuery {
  readonly start_date?: string;
  readonly end_date?: string;
}

export interface CampaignPerformanceQuery extends AnalyticsDateRangeQuery {
  readonly funnel?: CampaignFunnelStage | "";
  readonly retargeting?: CampaignRetargetingType | "";
  readonly audience?: CampaignAudienceType | "";
  readonly creative?: CampaignCreativeType | "";
}

export interface AnalyticsQueryMetadata {
  readonly source: string;
  readonly start_date: string | null;
  readonly end_date: string | null;
  readonly filters: Readonly<Record<string, string>>;
  readonly dataset_lineage: DatasetLineageSummary | null;
  readonly kpi_governance_version: string;
  readonly notes: readonly string[];
}

export interface AnalyticsBreakdownMetrics {
  readonly record_count: number;
  readonly campaign_count: number;
  readonly spend: number;
  readonly conversions: number;
  readonly derived_revenue: number;
  readonly blended_roas: number | null;
  readonly blended_cpa: number | null;
  readonly arithmetic_mean_weekly_ctr: number | null;
  readonly mean_weekly_audience_size: number | null;
}

export interface AudienceAnalyticsItem extends AnalyticsBreakdownMetrics {
  readonly audience: string;
}

export interface RetargetingAnalyticsItem extends AnalyticsBreakdownMetrics {
  readonly retargeting: string;
}

export interface CreativeAnalyticsItem extends AnalyticsBreakdownMetrics {
  readonly creative: string;
}

export interface AnalyticsTimelineItem extends AnalyticsBreakdownMetrics {
  readonly date: string;
}

export interface AudienceAnalyticsResponse {
  readonly success: boolean;
  readonly data: readonly AudienceAnalyticsItem[];
  readonly metadata: AnalyticsQueryMetadata;
}

export interface RetargetingAnalyticsResponse {
  readonly success: boolean;
  readonly data: readonly RetargetingAnalyticsItem[];
  readonly metadata: AnalyticsQueryMetadata;
}

export interface CreativeAnalyticsResponse {
  readonly success: boolean;
  readonly data: readonly CreativeAnalyticsItem[];
  readonly metadata: AnalyticsQueryMetadata;
}

export interface AnalyticsTimelineResponse {
  readonly success: boolean;
  readonly data: readonly AnalyticsTimelineItem[];
  readonly metadata: AnalyticsQueryMetadata;
}

export interface CampaignPerformanceItem {
  readonly campaign_id: string;
  readonly funnel: string;
  readonly retargeting: string;
  readonly audience: string;
  readonly creative: string;
  readonly record_count: number;
  readonly spend: number;
  readonly conversions: number;
  readonly derived_revenue: number;
  readonly blended_roas: number | null;
  readonly blended_cpa: number | null;
  readonly arithmetic_mean_weekly_ctr: number | null;
  readonly mean_weekly_audience_size: number | null;
  readonly min_weekly_spend: number | null;
  readonly max_weekly_spend: number | null;
}

export interface CampaignPerformanceResponse {
  readonly success: boolean;
  readonly data: readonly CampaignPerformanceItem[];
  readonly metadata: AnalyticsQueryMetadata;
}

export interface KpiGovernanceDefinition {
  readonly formula: string;
  readonly companion_weighted_formula?: string;
  readonly aggregation_type: string;
  readonly unit: string;
  readonly is_derived?: boolean;
  readonly null_when?: string;
  readonly description?: string;
  readonly limitation?: string;
}

export interface KpiGovernanceSpecData {
  readonly kpi_governance_version: string;
  readonly dataset_lineage: DatasetLineageSummary | null;
  readonly definitions: Readonly<Record<string, KpiGovernanceDefinition>>;
  readonly anti_double_counting_policy: string;
}

export interface DataQualityIssue {
  readonly code: string;
  readonly severity: "ERROR" | "WARNING" | string;
  readonly count?: number;
  readonly message: string;
}

export interface DataQualityReportData {
  readonly status: "PASS" | "WARNING" | "FAIL" | string;
  readonly checked_at: string;
  readonly handling_policy: string;
  readonly dataset_lineage: DatasetLineageSummary | null;
  readonly dataset_imports_summary: {
    readonly total_imports: number;
    readonly active_imports: number;
    readonly inactive_archived_imports: number;
  };
  readonly database_metrics: {
    readonly campaign_count: number;
    readonly weekly_row_count: number;
    readonly weeks_per_campaign_min: number | null;
    readonly weeks_per_campaign_max: number | null;
    readonly period_start: string | null;
    readonly period_end: string | null;
    readonly duplicate_campaign_date_pairs: number;
    readonly missing_or_null_rows: number;
    readonly invalid_kpi_value_rows: number;
    readonly derived_revenue_mismatch_rows: number;
    readonly kpi_totals: {
      readonly total_spend: number;
      readonly total_conversions: number;
      readonly total_revenue: number;
      readonly overall_roas: number | null;
      readonly average_ctr: number | null;
    };
  };
  readonly lineage_consistency: {
    readonly import_metadata_consistent: boolean;
    readonly active_model_run_version: string | null;
    readonly active_model_lineage_consistent: boolean;
  };
  readonly issues_count: number;
  readonly issues: readonly DataQualityIssue[];
}

/*
 * Dataset Management Contracts (`GET /datasets`, `GET /datasets/{id}`, `POST /datasets/import`)
 */

export type DatasetSortField =
  | "id"
  | "imported_at"
  | "dataset_version"
  | "weekly_row_count"
  | "campaign_count";

export interface DatasetListQuery {
  readonly is_active?: boolean;
  readonly search?: string;
  readonly page?: number;
  readonly page_size?: number;
  readonly sort_by?: DatasetSortField;
  readonly sort_order?: "asc" | "desc";
}

export interface DatasetImportRecord extends DatasetImportItem {
  readonly source_sha256: string;
  readonly imported_by_user_id: number | null;
}

export interface DatasetKpiSummary {
  readonly total_spend: number;
  readonly total_conversions: number;
  readonly derived_revenue: number;
  readonly blended_roas: number | null;
  readonly blended_cpa: number | null;
  readonly average_weekly_ctr: number | null;
}

export interface DatasetImportDetailData extends DatasetImportRecord {
  readonly related_campaigns_count: number;
  readonly validation_status: "VALIDATED";
  readonly kpi_summary: DatasetKpiSummary;
  readonly active_runtime_model_version: string | null;
}

export interface DatasetValidationSummary {
  readonly pipeline_version: string;
  readonly required_columns_verified: number;
  readonly campaign_configurations_count: number;
  readonly weeks_per_configuration_min: number;
  readonly duplicate_rows: number;
  readonly missing_values_total: number;
  readonly period_start: string;
  readonly period_end: string;
}

export interface DatasetImportExecutionData {
  readonly import_id: number;
  readonly dataset_version: string;
  readonly dataset_name: string;
  readonly status: "COMPLETED";
  readonly checksum: string;
  readonly rows_processed: number;
  readonly campaigns_imported: number;
  readonly validation_summary: DatasetValidationSummary;
  readonly active_dataset_state: "ACTIVE" | "INACTIVE_STAGED";
  readonly active_runtime_model_version: string | null;
  readonly created_at: string | null;
}

export type DatasetImportListEnvelope = PaginatedListEnvelope<DatasetImportRecord>;

export interface KagBenchmarkKpis {
  readonly row_count: number;
  readonly unique_campaigns: number;
  readonly unique_ad_sets: number;
  readonly unique_interests: number;
  readonly total_impressions: number;
  readonly total_clicks: number;
  readonly total_spent_usd: number;
  readonly total_conversions_enquiries: number;
  readonly approved_conversions_sales: number;
  readonly weighted_ctr_pct: number;
  readonly click_to_enquiry_cvr_pct: number;
  readonly enquiry_to_approved_rate_pct: number;
  readonly blended_cpc_usd: number;
  readonly blended_cpm_usd: number;
  readonly blended_cpa_enquiry_usd: number;
  readonly blended_cpa_approved_usd: number;
}

export interface KagSegmentBreakdownRow {
  readonly segment: string;
  readonly ads: number;
  readonly impressions: number;
  readonly clicks: number;
  readonly spent_usd: number;
  readonly total_conversions: number;
  readonly approved_conversions: number;
  readonly weighted_ctr_pct: number;
  readonly cvr_pct: number;
  readonly approval_rate_pct: number;
  readonly cpc_usd: number | null;
  readonly cpa_approved_usd: number | null;
}

export interface KagMlModelMetrics {
  readonly mae: number;
  readonly rmse: number;
  readonly r2: number;
  readonly wape_pct: number;
}

export interface KagMlTargetResult {
  readonly target_column: string;
  readonly selected_by_5fold_cv_rmse: string;
  readonly cv_5fold_train80: Readonly<Record<string, KagMlModelMetrics>>;
  readonly holdout_test20: Readonly<Record<string, KagMlModelMetrics>>;
}

export interface KagBenchmarkReport {
  readonly benchmark_id: string;
  readonly dataset_name: string;
  readonly source_file: string;
  readonly source_sha256: string;
  readonly generated_at_utc: string;
  readonly anti_leakage_policy: string;
  readonly kpis: KagBenchmarkKpis;
  readonly breakdowns: {
    readonly by_campaign: readonly KagSegmentBreakdownRow[];
    readonly by_age: readonly KagSegmentBreakdownRow[];
    readonly by_gender: readonly KagSegmentBreakdownRow[];
    readonly top_interests: readonly KagSegmentBreakdownRow[];
  };
  readonly ml_benchmark: {
    readonly total_conversion: KagMlTargetResult;
    readonly approved_conversion: KagMlTargetResult;
  };
}

export interface KagPredictionOptions {
  readonly campaigns: readonly string[];
  readonly ages: readonly string[];
  readonly genders: readonly string[];
  readonly interests: readonly string[];
  readonly spent_min_usd: number;
  readonly spent_max_usd: number;
  readonly spent_median_usd: number;
}

export interface KagPredictRequest {
  readonly campaign_id: string;
  readonly age: string;
  readonly gender: string;
  readonly interest: string;
  readonly spent_usd: number;
}

export interface KagPredictionInterval {
  readonly low: number;
  readonly high: number;
  readonly basis: string;
}

export interface KagTargetingRecommendation {
  readonly campaign_id: string;
  readonly age: string;
  readonly gender: string;
  readonly interest: string;
  readonly historical_interest_ads: number;
  readonly predicted_total_conversion: number;
  readonly predicted_approved_conversion: number;
  readonly estimated_cpa_approved_usd: number | null;
  readonly uplift_approved_vs_selected: number;
  readonly is_selected: boolean;
}

export interface KagPredictResponse {
  readonly input: KagPredictRequest;
  readonly models_used: {
    readonly total_conversion: string;
    readonly approved_conversion: string;
  };
  readonly prediction: {
    readonly total_conversion: number;
    readonly total_conversion_interval: KagPredictionInterval;
    readonly approved_conversion: number;
    readonly approved_conversion_interval: KagPredictionInterval;
    readonly estimated_cpa_enquiry_usd: number | null;
    readonly estimated_cpa_approved_usd: number | null;
  };
  readonly funnel_reference: {
    readonly estimated_impressions: number;
    readonly estimated_clicks: number;
    readonly blended_cpm_usd: number;
    readonly blended_cpc_usd: number;
    readonly enquiry_to_approved_rate_pct: number;
    readonly note: string;
  };
  readonly top_recommendations: readonly KagTargetingRecommendation[];
  readonly combinations_evaluated: number;
  readonly warnings: readonly string[];
  readonly reliability_status: "IN_DISTRIBUTION" | "EXTRAPOLATED_SPEND";
}

export type {
  AnalyticsSummaryResponse,
  AnonymousLeadFunnelResponse,
  FunnelAnalyticsItem,
};

