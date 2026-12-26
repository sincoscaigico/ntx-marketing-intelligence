import { apiRequest } from "./apiClient";
import { ApiClientError } from "../types/api";
import {
  DECISION_AUDIENCES,
  DECISION_CREATIVES,
  DECISION_FUNNELS,
  DECISION_PREDICTION_MODES,
  DECISION_RETARGETING,
  DECISION_STATUSES,
  EVIDENCE_DATA_NATURES,
  GEMINI_STATUSES,
  ROAS_ASSUMPTION_MODES,
  type ActualVsSimulatedComparison,
  type BreakEvenAnalysis,
  type BudgetScenarioComparison,
  type BudgetTierEvaluation,
  type BudgetVsConfigurationComparison,
  type ConfigurationAlternativeComparison,
  type ConfigurationComparison,
  type DecisionDataScope,
  type DecisionEngineResult,
  type DecisionEvaluationRequest,
  type DecisionEvaluationResponse,
  type DecisionExplanationRequest,
  type DecisionExplanationResponse,
  type DecisionLagFeatureInputDraft,
  type DecisionLagFeatureInputs,
  type DecisionMatchedRule,
  type DecisionProvisionalThresholds,
  type DecisionReliability,
  type DecisionReliabilityGovernance,
  type DecisionStatus,
  type DecisionSupportingMetrics,
  type DecisionThresholdGovernance,
  type EvidenceDataNature,
  type GeminiStatus,
  type HistoricalObservedBaseline,
  type LocalFeatureContribution,
  type MarketingRecommendationsResponse,
  type PredictionReliabilityDiagnostics,
  type RecommendationItem,
  type ScenarioComparisonClarity,
  type ScenarioComparisonClarityEntry,
  type ScenarioReliabilityBlock,
  type SimulatedReferenceMath,
  type StructuredAdvisorExplanation,
  type SupportingDataSource,
  type TargetLocalExplanation,
  type WhatIfAlternativeSuggestion,
  type WhatIfCompareRequest,
  type WhatIfCompareResponse,
  type WhatIfLocalExplanation,
  type WhatIfMlPrediction,
  type WhatIfScenarioInputsEcho,
  type WhatIfScenarioRequest,
  type WhatIfScenarioResponse,
} from "../types/decisionSupport";

// Strict Numeric Form Parsing Helpers (Never Convert Blank String to 0)

/**
 * Parses a required numeric text input without ever converting blank/whitespace to `0`.
 * Returns `Number.NaN` when blank or non-finite so validators reject it explicitly.
 */
export function parseRequiredNumberInput(raw: string): number {
  const trimmed = raw.trim();
  if (trimmed.length === 0) return Number.NaN;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) ? parsed : Number.NaN;
}

/**
 * Parses an optional numeric text input.
 * Returns `null` when blank; returns `Number.NaN` when non-blank but invalid.
 */
export function parseOptionalNumberInput(raw: string): number | null {
  const trimmed = raw.trim();
  if (trimmed.length === 0) return null;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) ? parsed : Number.NaN;
}

/**
 * Parses all 6 required `LagFeatureInputs` fields from string inputs without defaulting blanks to `0`.
 */
export function parseLagFeatureInputsDraft(
  draft: DecisionLagFeatureInputDraft
): { readonly lagInputs: DecisionLagFeatureInputs | null; readonly error: string | null } {
  const fields: readonly [keyof DecisionLagFeatureInputDraft, string, number | null][] = [
    ["conversions_lag1", "conversions_lag1", null],
    ["roas_lag1", "roas_lag1", null],
    ["ctr_lag1", "ctr_lag1", 100],
    ["spend_lag1", "spend_lag1", null],
    ["conversions_roll4_mean", "conversions_roll4_mean", null],
    ["roas_roll4_mean", "roas_roll4_mean", null],
  ];

  const parsed: Record<string, number> = {};
  for (const [key, label, maxVal] of fields) {
    const raw = draft[key];
    if (typeof raw !== "string" || raw.trim().length === 0) {
      return {
        lagInputs: null,
        error: `Chế độ 'next_week_forecast' yêu cầu nhập đầy đủ ${label} (không tự điền mặc định 0).`,
      };
    }
    const val = parseRequiredNumberInput(raw);
    if (!Number.isFinite(val) || val < 0) {
      return {
        lagInputs: null,
        error: `Chỉ số ${label} phải là số hữu hạn không âm (>= 0).`,
      };
    }
    if (maxVal !== null && val > maxVal) {
      return {
        lagInputs: null,
        error: `Chỉ số ${label} (%) phải nằm trong khoảng [0, ${maxVal}].`,
      };
    }
    parsed[key] = val;
  }

  return {
    lagInputs: {
      conversions_lag1: parsed.conversions_lag1,
      roas_lag1: parsed.roas_lag1,
      ctr_lag1: parsed.ctr_lag1,
      spend_lag1: parsed.spend_lag1,
      conversions_roll4_mean: parsed.conversions_roll4_mean,
      roas_roll4_mean: parsed.roas_roll4_mean,
    },
    error: null,
  };
}

// Strict Runtime Validation & Defensive Normalization Helpers (Zero `any`)

type UnknownRecord = Readonly<Record<string, unknown>>;

function invalidResponseError(message: string): ApiClientError {
  return new ApiClientError({
    message,
    status: 500,
    code: "INVALID_RESPONSE",
    isTransient: false,
  });
}

function asRecord(value: unknown): UnknownRecord | null {
  if (value !== null && typeof value === "object" && !Array.isArray(value)) {
    return value as UnknownRecord;
  }
  return null;
}

function asString(value: unknown): string | null {
  if (typeof value === "string") {
    const trimmed = value.trim();
    return trimmed.length > 0 ? trimmed : null;
  }
  return null;
}

function asNumber(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) {
    return value;
  }
  return null;
}

function asBoolean(value: unknown, fallback = false): boolean {
  if (typeof value === "boolean") return value;
  return fallback;
}

function asNullableBoolean(value: unknown): boolean | null {
  if (typeof value === "boolean") return value;
  return null;
}

function asStringArray(value: unknown): readonly string[] {
  if (!Array.isArray(value)) return [];
  const items: string[] = [];
  for (const entry of value) {
    if (typeof entry === "string" && entry.trim().length > 0) {
      items.push(entry.trim());
    }
  }
  return items;
}

function asNumericTuple2(value: unknown): readonly [number, number] | null {
  if (!Array.isArray(value) || value.length < 2) return null;
  const first = asNumber(value[0]);
  const second = asNumber(value[1]);
  if (first === null || second === null) return null;
  return [first, second];
}

function assertSuccessEnvelope(raw: unknown, endpointLabel: string): UnknownRecord {
  const rec = asRecord(raw);
  if (!rec) {
    throw invalidResponseError(`Phản hồi ${endpointLabel} không đúng định dạng đối tượng JSON.`);
  }
  if (typeof rec.success !== "boolean") {
    throw invalidResponseError(
      `Phản hồi ${endpointLabel} thiếu trường boolean bắt buộc \`success\`.`
    );
  }
  if (rec.success !== true) {
    const detail = asString(rec.detail) ?? asString(rec.message);
    throw invalidResponseError(
      detail ?? `Máy chủ trả về \`success: false\` cho ${endpointLabel}.`
    );
  }
  return rec;
}

function requireNonEmptyString(value: unknown, fieldPath: string): string {
  const str = asString(value);
  if (!str) {
    throw invalidResponseError(`Phản hồi API thiếu hoặc rỗng trường bắt buộc \`${fieldPath}\`.`);
  }
  return str;
}

function requireExactBoolean<T extends boolean>(
  value: unknown,
  expected: T,
  fieldPath: string
): T {
  if (typeof value !== "boolean") {
    throw invalidResponseError(
      `Phản hồi Decision Engine thiếu trường quản trị boolean bắt buộc \`${fieldPath}\`.`
    );
  }
  if (value !== expected) {
    throw invalidResponseError(
      `Trường quản trị \`${fieldPath}\` (${String(value)}) mâu thuẫn với hợp đồng Backend bắt buộc (${String(expected)}).`
    );
  }
  return expected;
}

function requireDecisionStatus(value: unknown, fieldPath: string): DecisionStatus {
  const s = asString(value)?.toUpperCase();
  if (s && (DECISION_STATUSES as readonly string[]).includes(s)) {
    return s as DecisionStatus;
  }
  throw invalidResponseError(
    `Trạng thái quyết định không hợp lệ hoặc bị thiếu tại \`${fieldPath}\` (chỉ chấp nhận RECOMMEND, MAINTAIN, ADJUST, CAUTION).`
  );
}

function requireGeminiStatus(value: unknown): GeminiStatus {
  const s = asString(value);
  if (s && (GEMINI_STATUSES as readonly string[]).includes(s)) {
    return s as GeminiStatus;
  }
  throw invalidResponseError(
    "Trạng thái bộ giải thích (`gemini_status`) không hợp lệ hoặc không được hỗ trợ; hệ thống từ chối gán nhầm fallback."
  );
}

function asOptionalEvidenceDataNature(value: unknown): EvidenceDataNature | null {
  const s = asString(value);
  if (s && (EVIDENCE_DATA_NATURES as readonly string[]).includes(s)) {
    return s as EvidenceDataNature;
  }
  return null;
}

function formatKpiValue(value: unknown): string {
  if (value === null || value === undefined) return "N/A";
  if (typeof value === "string") return value;
  if (typeof value === "number" && Number.isFinite(value)) {
    return Number.isInteger(value) ? String(value) : value.toFixed(4).replace(/\.?0+$/, "");
  }
  if (typeof value === "boolean") return value ? "Có" : "Không";
  if (Array.isArray(value)) {
    return value.map((item) => formatKpiValue(item)).join(" – ");
  }
  return "—";
}

function normalizeDataScope(raw: unknown): DecisionDataScope | null {
  const rec = asRecord(raw);
  if (!rec) return null;
  return {
    dataset_import_id: asNumber(rec.dataset_import_id),
    dataset_version: asString(rec.dataset_version),
    source_sha256: asString(rec.source_sha256),
    period_start: asString(rec.period_start),
    period_end: asString(rec.period_end),
    total_campaigns: asNumber(rec.total_campaigns),
    total_observations: asNumber(rec.total_observations),
  };
}

function normalizeSupportingDataSource(raw: unknown): SupportingDataSource | null {
  const rec = asRecord(raw);
  if (!rec) return null;
  const base = normalizeDataScope(rec);
  const retRec = asRecord(rec.retargeting_empirical_comparison);
  const crRec = asRecord(rec.creative_empirical_comparison);

  return {
    source: asString(rec.source),
    dataset_import_id: base?.dataset_import_id ?? null,
    dataset_version: base?.dataset_version ?? null,
    source_sha256: base?.source_sha256 ?? null,
    period_start: base?.period_start ?? null,
    period_end: base?.period_end ?? null,
    total_campaigns: base?.total_campaigns ?? null,
    total_observations: base?.total_observations ?? null,
    retargeting_empirical_comparison: retRec
      ? {
          dynamic_blended_roas: asNumber(retRec.dynamic_blended_roas),
          standard_blended_roas: asNumber(retRec.standard_blended_roas),
          dynamic_record_count: asNumber(retRec.dynamic_record_count),
          standard_record_count: asNumber(retRec.standard_record_count),
        }
      : null,
    creative_empirical_comparison: crRec
      ? {
          high_mean_ctr: asNumber(crRec.high_mean_ctr),
          low_mean_ctr: asNumber(crRec.low_mean_ctr),
          high_conversions: asNumber(crRec.high_conversions),
          low_conversions: asNumber(crRec.low_conversions),
          high_record_count: asNumber(crRec.high_record_count),
          low_record_count: asNumber(crRec.low_record_count),
        }
      : null,
  };
}

function normalizeBreakEvenAnalysis(raw: unknown): BreakEvenAnalysis | null {
  const rec = asRecord(raw);
  if (!rec) return null;
  return {
    break_even_configured: asBoolean(rec.break_even_configured, false),
    break_even_status_label: asString(rec.break_even_status_label),
    break_even_status_vi: asString(rec.break_even_status_vi),
    is_user_assumption: asBoolean(rec.is_user_assumption, false),
    business_assumption_required: asBoolean(rec.business_assumption_required, true),
    business_assumption_required_message: asString(rec.business_assumption_required_message),
    profitability_verdict:
      asString(rec.profitability_verdict) ?? "ASSUMPTION_REQUIRED_NO_CERTAIN_PROFIT_CLAIM",
    source: asString(rec.source) ?? "NOT_PROVIDED",
    formula: asString(rec.formula),
    gross_margin_pct_input: asNumber(rec.gross_margin_pct_input),
    break_even_roas: asNumber(rec.break_even_roas),
    predicted_roas_vs_break_even_delta: asNumber(rec.predicted_roas_vs_break_even_delta),
    historical_roas_vs_break_even_delta: asNumber(rec.historical_roas_vs_break_even_delta),
    meets_break_even: asNullableBoolean(rec.meets_break_even),
    exceedance_probability_provided: asBoolean(rec.exceedance_probability_provided, false),
    exceedance_probability: asNumber(rec.exceedance_probability),
    probability_of_meeting_target: asNumber(rec.probability_of_meeting_target),
    calibration_verified_for_probability: asBoolean(rec.calibration_verified_for_probability, false),
    note: asString(rec.note),
  };
}

function normalizeProvisionalThresholds(raw: unknown): DecisionProvisionalThresholds | null {
  const rec = asRecord(raw);
  if (!rec) return null;
  return {
    rule_set_version: asString(rec.rule_set_version),
    is_provisional: asBoolean(rec.is_provisional, true),
    portfolio_blended_roas_benchmark: asNumber(rec.portfolio_blended_roas_benchmark),
    strong_roas_threshold: asNumber(rec.strong_roas_threshold),
    minimum_acceptable_roas: asNumber(rec.minimum_acceptable_roas),
    minimum_weekly_conversions: asNumber(rec.minimum_weekly_conversions),
    maximum_acceptable_cpa: asNumber(rec.maximum_acceptable_cpa),
    global_historical_spend_min: asNumber(rec.global_historical_spend_min),
    global_historical_spend_max: asNumber(rec.global_historical_spend_max),
    governance_note: asString(rec.governance_note),
  };
}

function requireDecisionReliability(
  raw: unknown,
  contextPrefix: string
): DecisionReliability {
  const rec = asRecord(raw);
  if (!rec) {
    throw invalidResponseError(
      `Thiếu khối quản trị bắt buộc \`${contextPrefix}.decision_reliability\`.`
    );
  }
  const isReferenceAdvisoryOnly = requireExactBoolean(
    rec.is_reference_advisory_only,
    true,
    `${contextPrefix}.decision_reliability.is_reference_advisory_only`
  );
  const exceedanceProbabilityProvided = requireExactBoolean(
    rec.exceedance_probability_provided,
    false,
    `${contextPrefix}.decision_reliability.exceedance_probability_provided`
  );
  const uncertaintyIntervalProvided = requireExactBoolean(
    rec.uncertainty_interval_provided,
    false,
    `${contextPrefix}.decision_reliability.uncertainty_interval_provided`
  );

  return {
    is_reference_advisory_only: isReferenceAdvisoryOnly,
    advisory_status_label: asString(rec.advisory_status_label),
    exceedance_probability_provided: exceedanceProbabilityProvided,
    exceedance_probability: asNumber(rec.exceedance_probability),
    probability_of_meeting_target: asNumber(rec.probability_of_meeting_target),
    calibration_verified_for_probability: asBoolean(rec.calibration_verified_for_probability, false),
    uncertainty_interval_provided: uncertaintyIntervalProvided,
    when_recommendation_is_reference_only: asStringArray(rec.when_recommendation_is_reference_only),
  };
}

function normalizeSupportingMetrics(raw: unknown): DecisionSupportingMetrics | null {
  const rec = asRecord(raw);
  if (!rec) return null;
  return {
    spend: asNumber(rec.spend),
    predicted_roas: asNumber(rec.predicted_roas),
    predicted_conversions: asNumber(rec.predicted_conversions),
    derived_revenue: asNumber(rec.derived_revenue),
    derived_cpa: asNumber(rec.derived_cpa),
    historical_blended_roas: asNumber(rec.historical_blended_roas),
    historical_observations_count: asNumber(rec.historical_observations_count),
  };
}

export function normalizeDecisionEngineResult(
  raw: unknown,
  contextPrefix = "decision_engine"
): DecisionEngineResult {
  const rec = asRecord(raw);
  if (!rec) {
    throw invalidResponseError(`Thiếu khối đối tượng bắt buộc \`${contextPrefix}\`.`);
  }

  const status = requireDecisionStatus(rec.status, `${contextPrefix}.status`);
  const ruleSetVersion = requireNonEmptyString(
    rec.rule_set_version,
    `${contextPrefix}.rule_set_version`
  );
  if (!Array.isArray(rec.matched_rules)) {
    throw invalidResponseError(`Thiếu mảng bắt buộc \`${contextPrefix}.matched_rules\`.`);
  }

  const matchedRules: DecisionMatchedRule[] = [];
  for (const item of rec.matched_rules) {
    const r = asRecord(item);
    if (!r) {
      throw invalidResponseError(`Phần tử trong \`${contextPrefix}.matched_rules\` không hợp lệ.`);
    }
    const ruleId = requireNonEmptyString(r.rule_id, `${contextPrefix}.matched_rules[].rule_id`);
    const name = requireNonEmptyString(r.name, `${contextPrefix}.matched_rules[].name`);
    const outcome = requireDecisionStatus(r.outcome, `${contextPrefix}.matched_rules[].outcome`);
    matchedRules.push({ rule_id: ruleId, name, outcome });
  }

  const thresholdsAreProvisional = requireExactBoolean(
    rec.thresholds_are_provisional,
    true,
    `${contextPrefix}.thresholds_are_provisional`
  );
  const humanReviewRequired = requireExactBoolean(
    rec.human_review_required,
    true,
    `${contextPrefix}.human_review_required`
  );
  const decisionReliability = requireDecisionReliability(rec.decision_reliability, contextPrefix);

  return {
    status,
    rule_set_version: ruleSetVersion,
    thresholds_are_provisional: thresholdsAreProvisional,
    provisional_thresholds: normalizeProvisionalThresholds(rec.provisional_thresholds),
    matched_rules: matchedRules,
    reasons: asStringArray(rec.reasons),
    recommended_actions: asStringArray(rec.recommended_actions),
    supporting_metrics: normalizeSupportingMetrics(rec.supporting_metrics),
    break_even_analysis: normalizeBreakEvenAnalysis(rec.break_even_analysis),
    decision_reliability: decisionReliability,
    supporting_data_source: normalizeSupportingDataSource(rec.supporting_data_source),
    warnings: asStringArray(rec.warnings),
    human_review_required: humanReviewRequired,
  };
}

export function normalizeRecommendationsResponse(raw: unknown): MarketingRecommendationsResponse {
  const rec = assertSuccessEnvelope(raw, "Marketing Recommendations");

  if (!Array.isArray(rec.recommendations)) {
    throw invalidResponseError(
      "Phản hồi Marketing Recommendations thiếu mảng bắt buộc `recommendations`."
    );
  }

  const recommendations: RecommendationItem[] = [];
  for (let idx = 0; idx < rec.recommendations.length; idx += 1) {
    const item = asRecord(rec.recommendations[idx]);
    if (!item) {
      throw invalidResponseError(
        `Phần tử recommendations[${idx}] không đúng định dạng đối tượng JSON.`
      );
    }
    const id = requireNonEmptyString(
      item.recommendation_id,
      `recommendations[${idx}].recommendation_id`
    );
    const title = requireNonEmptyString(item.title, `recommendations[${idx}].title`);
    const content = requireNonEmptyString(item.content, `recommendations[${idx}].content`);

    const predUnc = asRecord(item.prediction_and_uncertainty);
    const kpiRec = asRecord(item.supporting_kpi);
    const kpiEntries: { readonly key: string; readonly value: string }[] = [];
    if (kpiRec) {
      for (const [k, v] of Object.entries(kpiRec)) {
        kpiEntries.push({ key: k, value: formatKpiValue(v) });
      }
    }

    recommendations.push({
      recommendation_id: id,
      category: asString(item.category) ?? "NTX Decision Hub",
      priority: asString(item.priority) ?? "MEDIUM",
      title,
      content,
      rationale: asString(item.rationale),
      explicit_data_nature: asOptionalEvidenceDataNature(item.data_nature),
      related_campaign_configurations: asStringArray(item.related_campaign_configurations),
      observation_count: asNumber(item.observation_count),
      model_used: asBoolean(item.model_used, false),
      model_version: asString(item.model_version),
      prediction_and_uncertainty: predUnc
        ? {
            model_version: asString(predUnc.model_version),
            active_reference_model_version: asString(predUnc.active_reference_model_version),
            uncertainty_interval_provided: asBoolean(predUnc.uncertainty_interval_provided, false),
            exceedance_probability_provided: asBoolean(
              predUnc.exceedance_probability_provided,
              false
            ),
            is_reference_advisory_only: asBoolean(predUnc.is_reference_advisory_only, true),
          }
        : null,
      data_scope: normalizeDataScope(item.data_scope),
      logic_explanation: asString(item.logic_explanation),
      business_assumptions: asStringArray(item.business_assumptions),
      applicable_scope: asString(item.applicable_scope),
      limitations_and_warnings: asStringArray(item.limitations_and_warnings),
      confidence_and_limitations: asString(item.confidence_and_limitations),
      recommended_next_action: asString(item.recommended_next_action),
      supporting_kpi_entries: kpiEntries,
    });
  }

  const threshGov = asRecord(rec.decision_threshold_governance);
  const relGov = asRecord(rec.decision_reliability_governance);

  const thresholdGovernance: DecisionThresholdGovernance | null = threshGov
    ? {
        hardcoded_break_even_roas_used: asBoolean(threshGov.hardcoded_break_even_roas_used, false),
        requires_user_gross_margin_or_custom_break_even: asBoolean(
          threshGov.requires_user_gross_margin_or_custom_break_even,
          true
        ),
        business_assumption_prompt: asString(threshGov.business_assumption_prompt),
      }
    : null;

  const reliabilityGovernance: DecisionReliabilityGovernance | null = relGov
    ? {
        is_reference_advisory_only: asBoolean(relGov.is_reference_advisory_only, true),
        exceedance_probability_provided: asBoolean(relGov.exceedance_probability_provided, false),
        uncertainty_interval_provided: asBoolean(relGov.uncertainty_interval_provided, false),
        advisory_disclaimer: asString(relGov.advisory_disclaimer),
      }
    : null;

  return {
    success: true,
    generated_at: asString(rec.generated_at),
    rule_set_version: asString(rec.rule_set_version),
    active_model_version: asString(rec.active_model_version),
    data_scope: normalizeDataScope(rec.data_scope),
    total_recommendations: asNumber(rec.total_recommendations) ?? recommendations.length,
    recommendations,
    decision_threshold_governance: thresholdGovernance,
    decision_reliability_governance: reliabilityGovernance,
    governance_notes: asStringArray(rec.governance_notes),
  };
}

function normalizeScenarioInputsEcho(raw: unknown): WhatIfScenarioInputsEcho | null {
  const rec = asRecord(raw);
  if (!rec) return null;
  return {
    campaign_id: asString(rec.campaign_id),
    funnel: asString(rec.funnel) ?? "—",
    retargeting: asString(rec.retargeting) ?? "—",
    audience: asString(rec.audience) ?? "—",
    creative: asString(rec.creative) ?? "—",
    spend: asNumber(rec.spend),
    audience_size: asNumber(rec.audience_size),
    prediction_mode: asString(rec.prediction_mode) ?? "configuration_estimate",
    roas_assumption_mode: asString(rec.roas_assumption_mode) ?? "historical_config_blended",
    gross_margin_pct: asNumber(rec.gross_margin_pct),
    custom_break_even_roas: asNumber(rec.custom_break_even_roas),
  };
}

function requireHistoricalBaseline(raw: unknown): HistoricalObservedBaseline {
  const rec = asRecord(raw);
  if (!rec) {
    throw invalidResponseError("Phản hồi What-If thiếu khối bắt buộc `historical_observed_baseline`.");
  }
  const nature = asString(rec.data_nature);
  if (nature !== "ACTUAL_HISTORICAL") {
    throw invalidResponseError(
      "Trường `historical_observed_baseline.data_nature` phải là `ACTUAL_HISTORICAL`."
    );
  }
  return {
    data_nature: "ACTUAL_HISTORICAL",
    evidence_class: asString(rec.evidence_class),
    source: asString(rec.source),
    campaign_id: asString(rec.campaign_id),
    observations_count: asNumber(rec.observations_count),
    period_start: asString(rec.period_start),
    period_end: asString(rec.period_end),
    spend_min: asNumber(rec.spend_min),
    spend_max: asNumber(rec.spend_max),
    spend_mean: asNumber(rec.spend_mean),
    historical_blended_roas: asNumber(rec.historical_blended_roas),
    historical_mean_conversions: asNumber(rec.historical_mean_conversions),
    historical_mean_ctr: asNumber(rec.historical_mean_ctr),
    historical_blended_cpa: asNumber(rec.historical_blended_cpa),
    historical_mean_weekly_derived_revenue: asNumber(rec.historical_mean_weekly_derived_revenue),
  };
}

function requireSimulatedReferenceMath(raw: unknown): SimulatedReferenceMath {
  const rec = asRecord(raw);
  if (!rec) {
    throw invalidResponseError("Phản hồi What-If thiếu khối bắt buộc `simulated_reference_math`.");
  }
  const nature = asString(rec.data_nature);
  if (nature !== "SIMULATED_FORMULA_MATH") {
    throw invalidResponseError(
      "Trường `simulated_reference_math.data_nature` phải là `SIMULATED_FORMULA_MATH`."
    );
  }
  return {
    data_nature: "SIMULATED_FORMULA_MATH",
    evidence_class: asString(rec.evidence_class),
    formula: asString(rec.formula),
    reference_roas_used: asNumber(rec.reference_roas_used),
    reference_roas_source: asString(rec.reference_roas_source),
    simulated_revenue: asNumber(rec.simulated_revenue),
    revenue_delta_vs_historical_mean: asNumber(rec.revenue_delta_vs_historical_mean),
    note: asString(rec.note),
  };
}

function requireWhatIfMlPrediction(raw: unknown): WhatIfMlPrediction {
  const rec = asRecord(raw);
  if (!rec) {
    throw invalidResponseError("Phản hồi What-If thiếu khối bắt buộc `ml_prediction`.");
  }
  const nature = asString(rec.data_nature);
  if (nature !== "ESTIMATED_ML") {
    throw invalidResponseError("Trường `ml_prediction.data_nature` phải là `ESTIMATED_ML`.");
  }
  const predictedRoas = asNumber(rec.predicted_roas);
  const predictedConversions = asNumber(rec.predicted_conversions);
  if (predictedRoas === null || predictedConversions === null) {
    throw invalidResponseError(
      "Khối `ml_prediction` thiếu giá trị số hợp lệ `predicted_roas` hoặc `predicted_conversions`."
    );
  }
  return {
    data_nature: "ESTIMATED_ML",
    evidence_class: asString(rec.evidence_class),
    model_version: asString(rec.model_version),
    predicted_conversions: predictedConversions,
    predicted_roas: predictedRoas,
    derived_revenue: asNumber(rec.derived_revenue),
    derived_cpa: asNumber(rec.derived_cpa),
    conversions_holdout_rmse: asNumber(rec.conversions_holdout_rmse),
    roas_holdout_rmse: asNumber(rec.roas_holdout_rmse),
    revenue_delta_vs_historical_mean: asNumber(rec.revenue_delta_vs_historical_mean),
  };
}

function normalizeBudgetVsConfigurationComparison(
  raw: unknown
): BudgetVsConfigurationComparison | null {
  const rec = asRecord(raw);
  if (!rec) return null;

  const budgetRec = asRecord(rec.budget_change_on_same_configuration);
  const changes: {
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
  }[] = [];

  if (Array.isArray(rec.configuration_changes_at_same_spend)) {
    for (const item of rec.configuration_changes_at_same_spend) {
      const c = asRecord(item);
      if (!c) continue;
      const lever = asString(c.lever);
      const fromValue = asString(c.from_value);
      const toValue = asString(c.to_value);
      if (!lever || !fromValue || !toValue) continue;
      changes.push({
        lever,
        from_value: fromValue,
        to_value: toValue,
        alternative_campaign_id: asString(c.alternative_campaign_id),
        same_spend: asNumber(c.same_spend),
        alternative_predicted_roas: asNumber(c.alternative_predicted_roas),
        predicted_roas_delta: asNumber(c.predicted_roas_delta),
        alternative_predicted_conversions: asNumber(c.alternative_predicted_conversions),
        predicted_conversions_delta: asNumber(c.predicted_conversions_delta),
        alternative_historical_blended_roas: asNumber(c.alternative_historical_blended_roas),
        alternative_historical_mean_conversions: asNumber(c.alternative_historical_mean_conversions),
      });
    }
  }

  return {
    budget_change_on_same_configuration: budgetRec
      ? {
          reference_historical_mean_spend: asNumber(budgetRec.reference_historical_mean_spend),
          scenario_spend: asNumber(budgetRec.scenario_spend),
          spend_delta: asNumber(budgetRec.spend_delta),
          predicted_roas_at_historical_mean_spend: asNumber(
            budgetRec.predicted_roas_at_historical_mean_spend
          ),
          predicted_roas_at_scenario_spend: asNumber(budgetRec.predicted_roas_at_scenario_spend),
          predicted_roas_delta: asNumber(budgetRec.predicted_roas_delta),
          predicted_conversions_at_historical_mean_spend: asNumber(
            budgetRec.predicted_conversions_at_historical_mean_spend
          ),
          predicted_conversions_at_scenario_spend: asNumber(
            budgetRec.predicted_conversions_at_scenario_spend
          ),
          predicted_conversions_delta: asNumber(budgetRec.predicted_conversions_delta),
          interpretation: asString(budgetRec.interpretation),
        }
      : null,
    configuration_changes_at_same_spend: changes,
  };
}

function normalizeActualVsSimulatedComparison(raw: unknown): ActualVsSimulatedComparison | null {
  const rec = asRecord(raw);
  if (!rec) return null;
  const histRec = asRecord(rec.actual_historical_configuration_mean);
  const simRec = asRecord(rec.simulated_formula_reference);
  const mlRec = asRecord(rec.ml_model_estimation);

  return {
    actual_historical_configuration_mean: histRec
      ? {
          data_nature: "ACTUAL_HISTORICAL",
          weekly_spend: asNumber(histRec.weekly_spend),
          roas: asNumber(histRec.roas),
          weekly_conversions: asNumber(histRec.weekly_conversions),
          weekly_derived_revenue: asNumber(histRec.weekly_derived_revenue),
          observations_count: asNumber(histRec.observations_count),
        }
      : null,
    simulated_formula_reference: simRec
      ? {
          data_nature: "SIMULATED_FORMULA_MATH",
          weekly_spend: asNumber(simRec.weekly_spend),
          roas_assumed: asNumber(simRec.roas_assumed),
          weekly_derived_revenue: asNumber(simRec.weekly_derived_revenue),
          revenue_delta_vs_actual_historical: asNumber(simRec.revenue_delta_vs_actual_historical),
        }
      : null,
    ml_model_estimation: mlRec
      ? {
          data_nature: "ESTIMATED_ML",
          model_version: asString(mlRec.model_version),
          weekly_spend: asNumber(mlRec.weekly_spend),
          predicted_roas: asNumber(mlRec.predicted_roas),
          predicted_weekly_conversions: asNumber(mlRec.predicted_weekly_conversions),
          predicted_weekly_derived_revenue: asNumber(mlRec.predicted_weekly_derived_revenue),
          roas_delta_vs_actual_historical: asNumber(mlRec.roas_delta_vs_actual_historical),
          conversions_delta_vs_actual_historical: asNumber(
            mlRec.conversions_delta_vs_actual_historical
          ),
          revenue_delta_vs_actual_historical: asNumber(mlRec.revenue_delta_vs_actual_historical),
        }
      : null,
  };
}

function normalizeScenarioComparisonClarity(raw: unknown): ScenarioComparisonClarity | null {
  const rec = asRecord(raw);
  if (!rec) return null;
  const typesRec = asRecord(rec.result_types);
  const entries: ScenarioComparisonClarityEntry[] = [];
  if (typesRec) {
    for (const nature of EVIDENCE_DATA_NATURES) {
      const entryRec = asRecord(typesRec[nature]);
      if (!entryRec) continue;
      entries.push({
        label: nature,
        description: asString(entryRec.description),
        source_blocks: asStringArray(entryRec.source_blocks),
      });
    }
  }
  return {
    strict_separation_enforced: asBoolean(rec.strict_separation_enforced, false),
    result_types: entries,
  };
}

function normalizeTargetLocalExplanation(raw: unknown): TargetLocalExplanation | null {
  const rec = asRecord(raw);
  if (!rec) return null;
  const target = asString(rec.prediction_target);
  if (!target) return null;
  const consistency = asRecord(rec.consistency_verification);
  const contribs: LocalFeatureContribution[] = [];
  if (Array.isArray(rec.feature_contributions)) {
    for (const item of rec.feature_contributions) {
      const c = asRecord(item);
      if (!c) continue;
      const feature = asString(c.input_feature);
      if (!feature) continue;
      contribs.push({
        importance_rank_in_prediction: asNumber(c.importance_rank_in_prediction),
        input_feature: feature,
        input_value: formatKpiValue(c.input_value),
        contribution_from_intercept: asNumber(c.contribution_from_intercept),
        centered_contribution_vs_training_mean: asNumber(c.centered_contribution_vs_training_mean),
        impact_direction: asString(c.impact_direction),
        non_causal_explanation: asString(c.non_causal_explanation),
      });
    }
  }
  return {
    prediction_target: target,
    estimator_type: asString(rec.estimator_type),
    explanation_method: asString(rec.explanation_method),
    training_mean_prediction_baseline: asNumber(rec.training_mean_prediction_baseline),
    rounded_prediction: asNumber(rec.rounded_prediction),
    additivity_verified: asNullableBoolean(consistency?.additivity_from_training_mean_verified),
    feature_contributions: contribs,
  };
}

function normalizeWhatIfLocalExplanation(raw: unknown): WhatIfLocalExplanation | null {
  const rec = asRecord(raw);
  if (!rec) return null;
  const targetsRec = asRecord(rec.targets);
  return {
    model_version: asString(rec.model_version),
    prediction_mode: asString(rec.prediction_mode),
    model_compatibility_verified: asNullableBoolean(rec.model_compatibility_verified),
    foreign_model_importance_used: asNullableBoolean(rec.foreign_model_importance_used),
    targets: {
      roas: normalizeTargetLocalExplanation(targetsRec?.roas),
      conversions: normalizeTargetLocalExplanation(targetsRec?.conversions),
    },
    limitations_and_warnings: asStringArray(rec.limitations_and_warnings),
  };
}

function normalizeReliabilityDiagnostics(raw: unknown): PredictionReliabilityDiagnostics | null {
  const rec = asRecord(raw);
  if (!rec) return null;
  const covRec = asRecord(rec.configuration_coverage);
  const frcRec = asRecord(rec.feature_range_checks);
  const spendRec = asRecord(frcRec?.spend);
  const audRec = asRecord(frcRec?.audience_size);
  const distRec = asRecord(rec.distance_from_training_distribution);
  const piRec = asRecord(rec.prediction_interval_assessment);

  return {
    reliability_status: asString(rec.reliability_status),
    triggered_reliability_flags: asStringArray(rec.triggered_reliability_flags),
    configuration_coverage: covRec
      ? {
          is_known_configuration: asNullableBoolean(covRec.is_known_configuration),
          campaign_id: asString(covRec.campaign_id),
          historical_observations_count: asNumber(covRec.historical_observations_count),
          minimum_recommended_observations: asNumber(covRec.minimum_recommended_observations),
          has_sufficient_observations: asNullableBoolean(covRec.has_sufficient_observations),
        }
      : null,
    spend_range_check: spendRec
      ? {
          input_value: asNumber(spendRec.input_value),
          config_historical_range: asNumericTuple2(spendRec.config_historical_range),
          global_historical_range: asNumericTuple2(spendRec.global_historical_range),
          is_within_config_range: asNullableBoolean(spendRec.is_within_config_range),
          is_within_global_range: asNullableBoolean(spendRec.is_within_global_range),
          standardized_z_score: asNumber(spendRec.standardized_z_score),
          relative_deviation_from_config_mean_pct: asNumber(
            spendRec.relative_deviation_from_config_mean_pct
          ),
        }
      : null,
    audience_size_range_check: audRec
      ? {
          input_value: asNumber(audRec.input_value),
          config_historical_range: asNumericTuple2(audRec.config_historical_range),
          global_historical_range: asNumericTuple2(audRec.global_historical_range),
          is_within_config_range: asNullableBoolean(audRec.is_within_config_range),
          is_within_global_range: asNullableBoolean(audRec.is_within_global_range),
          standardized_z_score: asNumber(audRec.standardized_z_score),
        }
      : null,
    distance_from_training_distribution: distRec
      ? {
          metric: asString(distRec.metric),
          standardized_euclidean_distance: asNumber(distRec.standardized_euclidean_distance),
          training_95th_percentile_distance: asNumber(distRec.training_95th_percentile_distance),
          training_99th_percentile_distance: asNumber(distRec.training_99th_percentile_distance),
          out_of_distribution_threshold: asNumber(distRec.out_of_distribution_threshold),
          is_within_95th_percentile: asNullableBoolean(distRec.is_within_95th_percentile),
          is_out_of_distribution: asNullableBoolean(distRec.is_out_of_distribution),
        }
      : null,
    prediction_interval_assessment: piRec
      ? {
          uncertainty_interval_provided: asBoolean(piRec.uncertainty_interval_provided, false),
          decision_status: asString(piRec.decision_status),
          justification: asString(piRec.justification),
        }
      : null,
  };
}

function normalizeBudgetComparison(raw: unknown): BudgetScenarioComparison | null {
  const rec = asRecord(raw);
  if (!rec) return null;
  const rangeRec = asRecord(rec.historical_spend_range);
  const tiers: BudgetTierEvaluation[] = [];
  if (Array.isArray(rec.spend_tiers)) {
    for (const item of rec.spend_tiers) {
      const t = asRecord(item);
      if (!t) continue;
      const spend = asNumber(t.spend);
      if (spend === null) continue;
      tiers.push({
        spend,
        is_current_scenario_spend: asBoolean(t.is_current_scenario_spend, false),
        estimated_conversions: asNumber(t.estimated_conversions),
        estimated_roas: asNumber(t.estimated_roas),
        estimated_revenue: asNumber(t.estimated_revenue),
        reference_roas: asNumber(t.reference_roas),
        simulated_formula_revenue: asNumber(t.simulated_formula_revenue),
        model_version: asString(t.model_version),
        reliability_status: asString(t.reliability_status),
        triggered_reliability_flags: asStringArray(t.triggered_reliability_flags),
        extrapolation_warnings: asStringArray(t.extrapolation_warnings),
      });
    }
  }
  return {
    model_version: asString(rec.model_version),
    config_historical_spend_range: asNumericTuple2(rangeRec?.config_historical_spend_range),
    global_historical_spend_range: asNumericTuple2(rangeRec?.global_historical_spend_range),
    spend_tiers: tiers,
    non_causal_budget_disclaimer: asString(rec.non_causal_budget_disclaimer),
  };
}

function normalizeConfigurationComparison(raw: unknown): ConfigurationComparison | null {
  const rec = asRecord(raw);
  if (!rec) return null;
  const rows: ConfigurationAlternativeComparison[] = [];
  if (Array.isArray(rec.comparisons)) {
    for (const item of rec.comparisons) {
      const c = asRecord(item);
      if (!c) continue;
      const lever = asString(c.lever);
      const fromVal = asString(c.from_value);
      const toVal = asString(c.to_value);
      if (!lever || !fromVal || !toVal) continue;
      const altCfg = asRecord(c.alternative_configuration);
      const histComp = asRecord(c.actual_historical_comparison);
      const mlComp = asRecord(c.model_estimate);
      const uncRec = asRecord(c.uncertainty);
      rows.push({
        lever,
        from_value: fromVal,
        to_value: toVal,
        same_spend: asNumber(c.same_spend),
        alternative_campaign_id: asString(altCfg?.campaign_id),
        current_historical_blended_roas: asNumber(histComp?.current_historical_blended_roas),
        alternative_historical_blended_roas: asNumber(histComp?.alternative_historical_blended_roas),
        historical_roas_difference: asNumber(histComp?.historical_roas_difference),
        current_predicted_roas: asNumber(mlComp?.current_predicted_roas),
        alternative_predicted_roas: asNumber(mlComp?.alternative_predicted_roas),
        predicted_roas_delta: asNumber(mlComp?.predicted_roas_delta),
        current_predicted_conversions: asNumber(mlComp?.current_predicted_conversions),
        alternative_predicted_conversions: asNumber(mlComp?.alternative_predicted_conversions),
        predicted_conversions_delta: asNumber(mlComp?.predicted_conversions_delta),
        alternative_estimated_revenue: asNumber(mlComp?.alternative_estimated_revenue),
        estimated_revenue_delta: asNumber(mlComp?.estimated_revenue_delta),
        supporting_observations: asNumber(c.supporting_observations),
        uncertainty_interval_provided: asBoolean(uncRec?.uncertainty_interval_provided, false),
        limitations: asStringArray(c.limitations),
      });
    }
  }
  return {
    fixed_spend: asNumber(rec.fixed_spend),
    evaluated_levers: asStringArray(rec.evaluated_levers),
    comparisons: rows,
    non_causal_configuration_disclaimer: asString(rec.non_causal_configuration_disclaimer),
  };
}

function normalizeScenarioReliability(raw: unknown): ScenarioReliabilityBlock | null {
  const rec = asRecord(raw);
  if (!rec) return null;
  return {
    reliability_status: asString(rec.reliability_status),
    triggered_reliability_flags: asStringArray(rec.triggered_reliability_flags),
    historical_observations_count: asNumber(rec.historical_observations_count),
    minimum_recommended_observations: asNumber(rec.minimum_recommended_observations),
    has_sufficient_historical_data: asNullableBoolean(rec.has_sufficient_historical_data),
    is_within_config_spend_range: asNullableBoolean(rec.is_within_config_spend_range),
    is_within_global_spend_range: asNullableBoolean(rec.is_within_global_spend_range),
    is_extrapolation: asNullableBoolean(rec.is_extrapolation),
    extrapolation_level: asString(rec.extrapolation_level),
    global_historical_spend_range: asNumericTuple2(rec.global_historical_spend_range),
    config_historical_spend_range: asNumericTuple2(rec.config_historical_spend_range),
    uncertainty_interval_provided: asBoolean(rec.uncertainty_interval_provided, false),
    exceedance_probability_provided: asBoolean(rec.exceedance_probability_provided, false),
    uncertainty_interval_note: asString(rec.uncertainty_interval_note),
  };
}

function normalizeRecommendedAlternatives(raw: unknown): readonly WhatIfAlternativeSuggestion[] {
  if (!Array.isArray(raw)) return [];
  const out: WhatIfAlternativeSuggestion[] = [];
  for (const item of raw) {
    const r = asRecord(item);
    if (!r) continue;
    const title = asString(r.title);
    const funnel = asString(r.funnel);
    const retargeting = asString(r.retargeting);
    const audience = asString(r.audience);
    const creative = asString(r.creative);
    const spend = asNumber(r.suggested_spend);
    const pRoas = asNumber(r.predicted_roas);
    const dRoas = asNumber(r.predicted_roas_delta);
    const pConv = asNumber(r.predicted_conversions);
    const dConv = asNumber(r.predicted_conversions_delta);
    const reason = asString(r.reason);
    if (
      title &&
      funnel &&
      retargeting &&
      audience &&
      creative &&
      spend !== null &&
      pRoas !== null &&
      dRoas !== null &&
      pConv !== null &&
      dConv !== null &&
      reason
    ) {
      out.push({
        title,
        funnel: funnel as WhatIfAlternativeSuggestion["funnel"],
        retargeting: retargeting as WhatIfAlternativeSuggestion["retargeting"],
        audience: audience as WhatIfAlternativeSuggestion["audience"],
        creative: creative as WhatIfAlternativeSuggestion["creative"],
        suggested_spend: spend,
        predicted_roas: pRoas,
        predicted_roas_delta: dRoas,
        predicted_conversions: pConv,
        predicted_conversions_delta: dConv,
        reason,
      });
    }
  }
  return out;
}

export function normalizeWhatIfScenarioResponse(raw: unknown): WhatIfScenarioResponse {
  const rec = assertSuccessEnvelope(raw, "What-If Scenario");

  const scenarioName = requireNonEmptyString(rec.scenario_name, "scenario_name");
  const readinessStatus = requireNonEmptyString(rec.readiness_status, "readiness_status");
  const historical = requireHistoricalBaseline(rec.historical_observed_baseline);
  const simulated = requireSimulatedReferenceMath(rec.simulated_reference_math);
  const mlPrediction = requireWhatIfMlPrediction(rec.ml_prediction);
  const decisionEngine = normalizeDecisionEngineResult(rec.decision_engine, "decision_engine");

  return {
    success: true,
    scenario_name: scenarioName,
    readiness_status: readinessStatus,
    scenario_inputs: normalizeScenarioInputsEcho(rec.scenario_inputs),
    historical_observed_baseline: historical,
    simulated_reference_math: simulated,
    ml_prediction: mlPrediction,
    budget_vs_configuration_comparison: normalizeBudgetVsConfigurationComparison(
      rec.budget_vs_configuration_comparison
    ),
    budget_scenario_comparison: normalizeBudgetComparison(rec.budget_scenario_comparison),
    configuration_comparison: normalizeConfigurationComparison(rec.configuration_comparison),
    actual_vs_simulated_comparison: normalizeActualVsSimulatedComparison(
      rec.actual_vs_simulated_comparison
    ),
    scenario_comparison_clarity: normalizeScenarioComparisonClarity(
      rec.scenario_comparison_clarity
    ),
    scenario_reliability: normalizeScenarioReliability(rec.scenario_reliability),
    reliability_diagnostics: normalizeReliabilityDiagnostics(rec.reliability_diagnostics),
    local_explanation: normalizeWhatIfLocalExplanation(rec.local_explanation),
    decision_engine: decisionEngine,
    recommended_alternatives: normalizeRecommendedAlternatives(rec.recommended_alternatives),
    supporting_data_source: normalizeSupportingDataSource(rec.supporting_data_source),
    assumptions: asStringArray(rec.assumptions),
    warnings: asStringArray(rec.warnings),
    limitations: asStringArray(rec.limitations),
  };
}

export function normalizeWhatIfCompareResponse(raw: unknown): WhatIfCompareResponse {
  const rec = assertSuccessEnvelope(raw, "Scenario Comparison");

  if (!Array.isArray(rec.scenarios) || rec.scenarios.length < 2) {
    throw invalidResponseError(
      "Phản hồi Scenario Comparison thiếu mảng `scenarios` hợp lệ (yêu cầu tối thiểu 2 kịch bản)."
    );
  }
  const modelVersion = requireNonEmptyString(rec.model_version, "model_version");
  const ruleSetVersion = requireNonEmptyString(rec.rule_set_version, "rule_set_version");

  const scenarios: WhatIfScenarioResponse[] = rec.scenarios.map((item) =>
    normalizeWhatIfScenarioResponse(item)
  );

  return {
    success: true,
    scenario_count: asNumber(rec.scenario_count) ?? scenarios.length,
    model_version: modelVersion,
    rule_set_version: ruleSetVersion,
    scenarios,
    comparison_notes: asStringArray(rec.comparison_notes),
  };
}

export function normalizeDecisionEvaluationResponse(raw: unknown): DecisionEvaluationResponse {
  const rec = assertSuccessEnvelope(raw, "Decision Engine");
  const normalizedData = normalizeDecisionEngineResult(rec.data, "data");
  return {
    success: true,
    data: normalizedData,
  };
}

export function normalizeDecisionExplanationResponse(raw: unknown): DecisionExplanationResponse {
  const rec = assertSuccessEnvelope(raw, "Decision Advisor");

  const geminiStatus = requireGeminiStatus(rec.gemini_status);
  const authoritativeStatus = requireDecisionStatus(
    rec.authoritative_decision_status,
    "authoritative_decision_status"
  );
  const ruleSetVersion = requireNonEmptyString(rec.rule_set_version, "rule_set_version");
  const modelVersion = requireNonEmptyString(rec.model_version, "model_version");

  const expRec = asRecord(rec.explanation);
  if (!expRec) {
    throw invalidResponseError("Phản hồi Decision Advisor thiếu khối bắt buộc `explanation`.");
  }
  const title = requireNonEmptyString(expRec.title, "explanation.title");
  const summary = requireNonEmptyString(expRec.summary, "explanation.summary");
  const analysis = requireNonEmptyString(expRec.analysis, "explanation.analysis");

  const explanation: StructuredAdvisorExplanation = {
    title,
    summary,
    analysis,
    reasons: asStringArray(expRec.reasons),
    actions: asStringArray(expRec.actions),
    risks: asStringArray(expRec.risks),
    limitations: asStringArray(expRec.limitations),
  };

  if (rec.validated_scenario_result === undefined || rec.validated_scenario_result === null) {
    throw invalidResponseError(
      "Phản hồi Decision Advisor thiếu khối bắt buộc `validated_scenario_result`."
    );
  }
  const validatedScenario = normalizeWhatIfScenarioResponse(rec.validated_scenario_result);

  if (validatedScenario.decision_engine.status !== authoritativeStatus) {
    throw invalidResponseError(
      `Trạng thái quyết định \`authoritative_decision_status\` (${authoritativeStatus}) không khớp với \`validated_scenario_result.decision_engine.status\` (${validatedScenario.decision_engine.status}).`
    );
  }

  return {
    success: true,
    gemini_status: geminiStatus,
    provider_note: asString(rec.provider_note),
    authoritative_decision_status: authoritativeStatus,
    rule_set_version: ruleSetVersion,
    model_version: modelVersion,
    explanation,
    validated_scenario_result: validatedScenario,
  };
}

// Pure Client-Side Request Validators (Matched to Backend Pydantic Constraints)

export function validateWhatIfScenarioRequest(req: WhatIfScenarioRequest): string | null {
  if (!(DECISION_FUNNELS as readonly string[]).includes(req.funnel)) {
    return "Funnel phải thuộc TOFU, MOFU hoặc BOFU.";
  }
  if (!(DECISION_RETARGETING as readonly string[]).includes(req.retargeting)) {
    return "Retargeting phải thuộc Standard hoặc Dynamic.";
  }
  if (!(DECISION_AUDIENCES as readonly string[]).includes(req.audience)) {
    return "Audience phải thuộc Custom, Lookalike_1% hoặc Lookalike_5%.";
  }
  if (!(DECISION_CREATIVES as readonly string[]).includes(req.creative)) {
    return "Creative phải thuộc Low hoặc High.";
  }
  if (typeof req.spend !== "number" || !Number.isFinite(req.spend) || req.spend <= 0) {
    return "Ngân sách tuần (spend) phải là số dương lớn hơn 0.";
  }
  if (req.audience_size !== undefined && req.audience_size !== null) {
    if (
      typeof req.audience_size !== "number" ||
      !Number.isInteger(req.audience_size) ||
      req.audience_size <= 0
    ) {
      return "Quy mô tệp đối tượng (audience_size) phải là số nguyên dương.";
    }
  }
  if (!(ROAS_ASSUMPTION_MODES as readonly string[]).includes(req.roas_assumption_mode)) {
    return "Chế độ giả định ROAS không hợp lệ.";
  }
  if (req.roas_assumption_mode === "custom_roas") {
    if (
      req.custom_roas_assumption === undefined ||
      req.custom_roas_assumption === null ||
      !Number.isFinite(req.custom_roas_assumption) ||
      req.custom_roas_assumption < 0
    ) {
      return "Khi chọn chế độ 'custom_roas', bắt buộc nhập custom_roas_assumption >= 0.";
    }
  } else if (
    req.custom_roas_assumption !== undefined &&
    req.custom_roas_assumption !== null &&
    (!Number.isFinite(req.custom_roas_assumption) || req.custom_roas_assumption < 0)
  ) {
    return "custom_roas_assumption phải >= 0.";
  }

  if (req.gross_margin_pct !== undefined && req.gross_margin_pct !== null) {
    if (
      typeof req.gross_margin_pct !== "number" ||
      !Number.isFinite(req.gross_margin_pct) ||
      req.gross_margin_pct <= 0 ||
      req.gross_margin_pct > 100
    ) {
      return "Biên lợi nhuận gộp (gross_margin_pct) phải nằm trong khoảng (0, 100].";
    }
  }
  if (req.custom_break_even_roas !== undefined && req.custom_break_even_roas !== null) {
    if (
      typeof req.custom_break_even_roas !== "number" ||
      !Number.isFinite(req.custom_break_even_roas) ||
      req.custom_break_even_roas <= 0
    ) {
      return "Ngưỡng Break-Even ROAS tùy chỉnh (custom_break_even_roas) phải > 0.";
    }
  }
  if (req.comparison_spend_tiers !== undefined && req.comparison_spend_tiers !== null) {
    for (const tier of req.comparison_spend_tiers) {
      if (typeof tier !== "number" || !Number.isFinite(tier) || tier <= 0) {
        return "Mọi mức ngân sách trong comparison_spend_tiers phải là số dương > 0.";
      }
    }
  }
  if (!(DECISION_PREDICTION_MODES as readonly string[]).includes(req.prediction_mode)) {
    return "Chế độ dự đoán (prediction_mode) không hợp lệ.";
  }
  if (req.prediction_mode === "next_week_forecast") {
    if (!req.lag_inputs) {
      return "Chế độ 'next_week_forecast' bắt buộc nhập đầy đủ 6 chỉ số lag_inputs.";
    }
    const l = req.lag_inputs;
    const nonNegFields: readonly [string, number][] = [
      ["conversions_lag1", l.conversions_lag1],
      ["roas_lag1", l.roas_lag1],
      ["ctr_lag1", l.ctr_lag1],
      ["spend_lag1", l.spend_lag1],
      ["conversions_roll4_mean", l.conversions_roll4_mean],
      ["roas_roll4_mean", l.roas_roll4_mean],
    ];
    for (const [label, val] of nonNegFields) {
      if (typeof val !== "number" || !Number.isFinite(val) || val < 0) {
        return `Chỉ số ${label} phải là số hữu hạn không âm (>= 0).`;
      }
    }
    if (l.ctr_lag1 > 100) {
      return "Chỉ số ctr_lag1 (%) phải nằm trong khoảng [0, 100].";
    }
  }
  return null;
}

export function validateWhatIfCompareRequest(req: WhatIfCompareRequest): string | null {
  if (!Array.isArray(req.scenarios) || req.scenarios.length < 2 || req.scenarios.length > 6) {
    return "So sánh kịch bản yêu cầu tối thiểu 2 và tối đa 6 kịch bản.";
  }
  for (let i = 0; i < req.scenarios.length; i += 1) {
    const err = validateWhatIfScenarioRequest(req.scenarios[i]);
    if (err) {
      const label = req.scenarios[i].scenario_name?.trim() || `Kịch bản #${i + 1}`;
      return `${label}: ${err}`;
    }
  }
  return null;
}

export function validateDecisionEvaluationRequest(req: DecisionEvaluationRequest): string | null {
  if (!(DECISION_FUNNELS as readonly string[]).includes(req.funnel)) {
    return "Funnel phải thuộc TOFU, MOFU hoặc BOFU.";
  }
  if (!(DECISION_RETARGETING as readonly string[]).includes(req.retargeting)) {
    return "Retargeting phải thuộc Standard hoặc Dynamic.";
  }
  if (!(DECISION_AUDIENCES as readonly string[]).includes(req.audience)) {
    return "Audience phải thuộc Custom, Lookalike_1% hoặc Lookalike_5%.";
  }
  if (!(DECISION_CREATIVES as readonly string[]).includes(req.creative)) {
    return "Creative phải thuộc Low hoặc High.";
  }
  if (typeof req.spend !== "number" || !Number.isFinite(req.spend) || req.spend <= 0) {
    return "Ngân sách tuần (spend) phải > 0.";
  }
  if (
    typeof req.predicted_roas !== "number" ||
    !Number.isFinite(req.predicted_roas) ||
    req.predicted_roas < 0
  ) {
    return "Bắt buộc nhập ROAS dự đoán do người dùng cung cấp (predicted_roas >= 0).";
  }
  if (
    typeof req.predicted_conversions !== "number" ||
    !Number.isFinite(req.predicted_conversions) ||
    req.predicted_conversions < 0
  ) {
    return "Bắt buộc nhập lượt chuyển đổi dự đoán do người dùng cung cấp (predicted_conversions >= 0).";
  }
  if (
    req.historical_blended_roas !== undefined &&
    req.historical_blended_roas !== null &&
    (!Number.isFinite(req.historical_blended_roas) || req.historical_blended_roas < 0)
  ) {
    return "historical_blended_roas phải >= 0.";
  }
  if (
    req.spend_min_observed !== undefined &&
    req.spend_min_observed !== null &&
    (!Number.isFinite(req.spend_min_observed) || req.spend_min_observed <= 0)
  ) {
    return "spend_min_observed phải > 0.";
  }
  if (
    req.spend_max_observed !== undefined &&
    req.spend_max_observed !== null &&
    (!Number.isFinite(req.spend_max_observed) || req.spend_max_observed <= 0)
  ) {
    return "spend_max_observed phải > 0.";
  }
  if (
    req.spend_min_observed !== undefined &&
    req.spend_min_observed !== null &&
    req.spend_max_observed !== undefined &&
    req.spend_max_observed !== null &&
    req.spend_min_observed > req.spend_max_observed
  ) {
    return "spend_min_observed không được lớn hơn spend_max_observed.";
  }
  if (req.gross_margin_pct !== undefined && req.gross_margin_pct !== null) {
    if (
      !Number.isFinite(req.gross_margin_pct) ||
      req.gross_margin_pct <= 0 ||
      req.gross_margin_pct > 100
    ) {
      return "Biên lợi nhuận gộp (gross_margin_pct) phải nằm trong khoảng (0, 100].";
    }
  }
  if (
    req.custom_break_even_roas !== undefined &&
    req.custom_break_even_roas !== null &&
    (!Number.isFinite(req.custom_break_even_roas) || req.custom_break_even_roas <= 0)
  ) {
    return "custom_break_even_roas phải > 0.";
  }
  return null;
}

export function validateDecisionExplanationRequest(req: DecisionExplanationRequest): string | null {
  const scenarioErr = validateWhatIfScenarioRequest(req.scenario_request);
  if (scenarioErr) return scenarioErr;
  if (req.user_question && req.user_question.trim().length > 500) {
    return "Câu hỏi phân tích (user_question) không được vượt quá 500 ký tự.";
  }
  return null;
}

// Payload Sanitizer Builders (Strip Empty Optional Fields Cleanly)

function serializeWhatIfPayload(req: WhatIfScenarioRequest): Record<string, unknown> {
  const body: Record<string, unknown> = {
    funnel: req.funnel,
    retargeting: req.retargeting,
    audience: req.audience,
    creative: req.creative,
    spend: req.spend,
    roas_assumption_mode: req.roas_assumption_mode,
    prediction_mode: req.prediction_mode,
  };
  if (req.campaign_id && req.campaign_id.trim().length > 0) {
    body.campaign_id = req.campaign_id.trim().toUpperCase();
  }
  if (req.audience_size !== undefined && req.audience_size !== null) {
    body.audience_size = req.audience_size;
  }
  if (
    req.roas_assumption_mode === "custom_roas" &&
    req.custom_roas_assumption !== undefined &&
    req.custom_roas_assumption !== null
  ) {
    body.custom_roas_assumption = req.custom_roas_assumption;
  }
  if (req.prediction_mode === "next_week_forecast" && req.lag_inputs) {
    body.lag_inputs = {
      conversions_lag1: req.lag_inputs.conversions_lag1,
      roas_lag1: req.lag_inputs.roas_lag1,
      ctr_lag1: req.lag_inputs.ctr_lag1,
      spend_lag1: req.lag_inputs.spend_lag1,
      conversions_roll4_mean: req.lag_inputs.conversions_roll4_mean,
      roas_roll4_mean: req.lag_inputs.roas_roll4_mean,
    };
  }
  if (req.scenario_name && req.scenario_name.trim().length > 0) {
    body.scenario_name = req.scenario_name.trim();
  }
  if (req.gross_margin_pct !== undefined && req.gross_margin_pct !== null) {
    body.gross_margin_pct = req.gross_margin_pct;
  }
  if (req.custom_break_even_roas !== undefined && req.custom_break_even_roas !== null) {
    body.custom_break_even_roas = req.custom_break_even_roas;
  }
  if (req.comparison_spend_tiers && req.comparison_spend_tiers.length > 0) {
    body.comparison_spend_tiers = [...req.comparison_spend_tiers];
  }
  return body;
}

// Centralized Decision Support Service — 5 Canonical Endpoints ONLY

export const decisionSupportService = {
  /** `GET /api/v1/recommendations` (`ml:model:execute`) */
  async getRecommendations(signal?: AbortSignal): Promise<MarketingRecommendationsResponse> {
    const raw = await apiRequest<unknown>("/recommendations", {
      method: "GET",
      signal,
    });
    return normalizeRecommendationsResponse(raw);
  },

  /** `POST /api/v1/what-if/scenarios` (`ml:model:execute`) */
  async runWhatIfScenario(
    payload: WhatIfScenarioRequest,
    signal?: AbortSignal
  ): Promise<WhatIfScenarioResponse> {
    const raw = await apiRequest<unknown>("/what-if/scenarios", {
      method: "POST",
      body: serializeWhatIfPayload(payload),
      signal,
    });
    return normalizeWhatIfScenarioResponse(raw);
  },

  /** `POST /api/v1/what-if/scenarios/compare` (`ml:model:execute`) */
  async compareWhatIfScenarios(
    payload: WhatIfCompareRequest,
    signal?: AbortSignal
  ): Promise<WhatIfCompareResponse> {
    const raw = await apiRequest<unknown>("/what-if/scenarios/compare", {
      method: "POST",
      body: {
        scenarios: payload.scenarios.map(serializeWhatIfPayload),
      },
      signal,
    });
    return normalizeWhatIfCompareResponse(raw);
  },

  /** `POST /api/v1/decisions/evaluate` (`ml:model:execute`) */
  async evaluateDecision(
    payload: DecisionEvaluationRequest,
    signal?: AbortSignal
  ): Promise<DecisionEvaluationResponse> {
    const body: Record<string, unknown> = {
      funnel: payload.funnel,
      retargeting: payload.retargeting,
      audience: payload.audience,
      creative: payload.creative,
      spend: payload.spend,
      predicted_roas: payload.predicted_roas,
      predicted_conversions: payload.predicted_conversions,
    };
    if (payload.historical_blended_roas !== undefined && payload.historical_blended_roas !== null) {
      body.historical_blended_roas = payload.historical_blended_roas;
    }
    if (payload.spend_min_observed !== undefined && payload.spend_min_observed !== null) {
      body.spend_min_observed = payload.spend_min_observed;
    }
    if (payload.spend_max_observed !== undefined && payload.spend_max_observed !== null) {
      body.spend_max_observed = payload.spend_max_observed;
    }
    if (payload.gross_margin_pct !== undefined && payload.gross_margin_pct !== null) {
      body.gross_margin_pct = payload.gross_margin_pct;
    }
    if (payload.custom_break_even_roas !== undefined && payload.custom_break_even_roas !== null) {
      body.custom_break_even_roas = payload.custom_break_even_roas;
    }

    const raw = await apiRequest<unknown>("/decisions/evaluate", {
      method: "POST",
      body,
      signal,
    });
    return normalizeDecisionEvaluationResponse(raw);
  },

  /** `POST /api/v1/decision-explanations` (`ml:model:execute`) */
  async explainDecision(
    payload: DecisionExplanationRequest,
    signal?: AbortSignal
  ): Promise<DecisionExplanationResponse> {
    const body: Record<string, unknown> = {
      scenario_request: serializeWhatIfPayload(payload.scenario_request),
    };
    if (payload.user_question && payload.user_question.trim().length > 0) {
      body.user_question = payload.user_question.trim();
    }

    const raw = await apiRequest<unknown>("/decision-explanations", {
      method: "POST",
      body,
      signal,
    });
    return normalizeDecisionExplanationResponse(raw);
  },
};
