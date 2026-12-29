import { apiRequest } from "./apiClient";
import { ApiClientError } from "../types/api";
import {
  CANONICAL_AUDIENCE_TYPES,
  CANONICAL_CREATIVE_TYPES,
  CANONICAL_FUNNEL_STAGES,
  CANONICAL_RETARGETING_TYPES,
} from "../types/analytics";
import type {
  CampaignPredictionRequest,
  CampaignPredictionResponse,
  LagFeatureInputs,
  MlBenchmarksData,
  MlDiagnosticsData,
  MlExplainabilityData,
  MlModelCatalogMetadata,
  MlRegistryOverviewData,
} from "../types/ml";

interface SingleEnvelope<T> {
  readonly success: boolean;
  readonly data: T;
}

export const ML_HISTORICAL_REFERENCE_BOUNDS = {
  spendMinUsd: 81.64,
  spendMaxUsd: 446.18,
  audienceSizeMin: 800,
  audienceSizeMax: 1499,
} as const;

export const ML_METRIC_DEFINITIONS = {
  r2: {
    label: "R²",
    direction: "higher_is_better" as const,
    unit: "dimensionless (≤ 1.0)",
    formula: "1 - SUM((y - y_hat)²) / SUM((y - y_bar)²)",
  },
  rmse: {
    label: "RMSE",
    direction: "lower_is_better" as const,
    unit: "target unit (conversions hoặc ROAS x)",
    formula: "sqrt(MEAN((y - y_hat)²))",
  },
  mae: {
    label: "MAE",
    direction: "lower_is_better" as const,
    unit: "target unit (conversions hoặc ROAS x)",
    formula: "MEAN(|y - y_hat|)",
  },
  wape_pct: {
    label: "WAPE (%)",
    direction: "lower_is_better" as const,
    unit: "%",
    formula: "100 × SUM(|y - y_hat|) / SUM(|y|)",
  },
} as const;

/**
 * Frontend safety lock for `GET /api/v1/ml/benchmarks` (NTX-FE-AC02 Unit 3 / AC01-06).
 * Defense-in-depth client guard only: this lock is supplementary and does NOT replace
 * authoritative Backend enforcement or runtime resource controls.
 */
export const ML_BENCHMARKS_FRONTEND_LOCKED: boolean = true;

export const ML_BENCHMARKS_LOCK_REASON =
  "Chức năng so sánh mở rộng đa thuật toán (/api/v1/ml/benchmarks) được khóa chủ động ở chế độ vận hành nhằm cố định mô hình sản xuất Ridge v2.0.0 đã kiểm định và tránh chạy lại benchmark nặng ở runtime. Toàn bộ số liệu đối chiếu đã được lưu cố định ngoại tuyến; khóa Frontend chỉ mang tính bảo vệ bổ trợ và không thay thế cơ chế kiểm soát từ Backend." as const;

const STRICT_FINITE_NUMBER_RE = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/;
const NON_ZERO_DIGIT_RE = /[1-9]/;

export interface RawLagFeatureInputs {
  readonly conversions_lag1: string | number;
  readonly roas_lag1: string | number;
  readonly ctr_lag1: string | number;
  readonly spend_lag1: string | number;
  readonly conversions_roll4_mean: string | number;
  readonly roas_roll4_mean: string | number;
}

/**
 * Strict finite numeric parser for form inputs (NTX-FE-AC02 Unit 2 / AC01-04).
 *
 * Explicit rules:
 * - Empty/whitespace strings, non-numeric strings, and non-finite inputs
 *   (`NaN`, `Infinity`, `-Infinity`, overflow to `±Infinity`) return `Number.NaN`.
 * - Inspects the trimmed raw string BEFORE calling `Number(...)`:
 *   - Mathematically negative underflow (leading `-` with a non-zero significand digit
 *     whose IEEE-754 conversion underflows to `-0`, e.g. `"-1e-324"`, `"-1e-400"`) returns
 *     `-Number.MIN_VALUE` (strictly `< 0`) so non-negative validators reject it as negative
 *     rather than normalizing it to `0`.
 *   - Signed-zero policy (explicit fail-closed): negative-zero inputs (`"-0"`, `"-0.0"`,
 *     `"-0e0"`, or numeric `-0`) are REJECTED (return `Number.NaN`) and never normalized to `0`.
 * - Valid unsigned/positive zero (`"0"`, `"0.0"`, `"+0"`, `"+0.0"`, `0`) returns `+0`.
 */
export function parseStrictNumericInput(raw: string | number | null | undefined): number {
  if (typeof raw === "number") {
    if (!Number.isFinite(raw) || Object.is(raw, -0)) {
      return Number.NaN;
    }
    return raw;
  }
  if (typeof raw !== "string") {
    return Number.NaN;
  }
  const trimmed = raw.trim();
  if (trimmed.length === 0 || !STRICT_FINITE_NUMBER_RE.test(trimmed)) {
    return Number.NaN;
  }

  const isNegativeSign = trimmed.startsWith("-");
  const mantissa = trimmed.split(/[eE]/)[0] ?? "";
  const hasNonZeroMantissaDigit = NON_ZERO_DIGIT_RE.test(mantissa);

  // Explicit signed-zero policy: reject "-0", "-0.0", "-0e0" before Number() conversion.
  if (isNegativeSign && !hasNonZeroMantissaDigit) {
    return Number.NaN;
  }

  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed)) {
    return Number.NaN;
  }

  // Reject mathematically negative values that underflow to -0 (e.g. "-1e-324", "-1e-400")
  // as strictly negative rather than normalizing them to 0.
  if (isNegativeSign && hasNonZeroMantissaDigit && parsed === 0) {
    return -Number.MIN_VALUE;
  }

  return Object.is(parsed, -0) ? Number.NaN : parsed;
}

/**
 * Parse all 6 manual `lag_inputs` fields strictly without empty-string-to-zero coercion.
 */
export function parseManualLagInputs(raw: RawLagFeatureInputs): LagFeatureInputs {
  return {
    conversions_lag1: parseStrictNumericInput(raw.conversions_lag1),
    roas_lag1: parseStrictNumericInput(raw.roas_lag1),
    ctr_lag1: parseStrictNumericInput(raw.ctr_lag1),
    spend_lag1: parseStrictNumericInput(raw.spend_lag1),
    conversions_roll4_mean: parseStrictNumericInput(raw.conversions_roll4_mean),
    roas_roll4_mean: parseStrictNumericInput(raw.roas_roll4_mean),
  };
}

/**
 * Validate `CampaignPredictionRequest` strictly against `backend/app/schemas/ml.py`
 * before submitting POST `/api/v1/ml/predictions`.
 * Never invents missing defaults or silently coerces invalid inputs.
 */
export function validatePredictionRequest(
  req: Partial<CampaignPredictionRequest>,
  options: { readonly includeLagInputs?: boolean } = {}
): string | null {
  if (!req.funnel || !(CANONICAL_FUNNEL_STAGES as readonly string[]).includes(req.funnel)) {
    return "Funnel phải thuộc TOFU, MOFU hoặc BOFU.";
  }
  if (
    !req.retargeting ||
    !(CANONICAL_RETARGETING_TYPES as readonly string[]).includes(req.retargeting)
  ) {
    return "Retargeting phải thuộc Standard hoặc Dynamic.";
  }
  if (!req.audience || !(CANONICAL_AUDIENCE_TYPES as readonly string[]).includes(req.audience)) {
    return "Audience phải thuộc Custom, Lookalike_1% hoặc Lookalike_5%.";
  }
  if (!req.creative || !(CANONICAL_CREATIVE_TYPES as readonly string[]).includes(req.creative)) {
    return "Creative phải thuộc Low hoặc High.";
  }
  if (
    typeof req.spend !== "number" ||
    !Number.isFinite(req.spend) ||
    Object.is(req.spend, -0) ||
    req.spend <= 0
  ) {
    return "Ngân sách tuần dự kiến (spend) bắt buộc là số dương (> 0 USD).";
  }
  if (req.audience_size !== undefined) {
    if (
      typeof req.audience_size !== "number" ||
      !Number.isInteger(req.audience_size) ||
      Object.is(req.audience_size, -0) ||
      req.audience_size <= 0
    ) {
      return "Quy mô tệp đối tượng tuần (audience_size) nếu nhập phải là số nguyên dương (> 0).";
    }
  }
  if (
    req.prediction_mode !== "configuration_estimate" &&
    req.prediction_mode !== "next_week_forecast"
  ) {
    return "Chế độ dự đoán (prediction_mode) phải là configuration_estimate hoặc next_week_forecast.";
  }

  const shouldValidateLags =
    req.prediction_mode === "next_week_forecast" &&
    (Boolean(options.includeLagInputs) || req.lag_inputs !== undefined);

  if (shouldValidateLags) {
    const lag = req.lag_inputs as Partial<LagFeatureInputs> | undefined;
    if (!lag) {
      return "Vui lòng nhập đầy đủ 6 thông số trễ (lag_inputs) hoặc bỏ chọn nhập thủ công để dùng mặc định lịch sử.";
    }
    const nonNegativeFields: Array<[keyof LagFeatureInputs, string]> = [
      ["conversions_lag1", "Conversions tuần t (conversions_lag1)"],
      ["roas_lag1", "ROAS tuần t (roas_lag1)"],
      ["spend_lag1", "Spend tuần t (spend_lag1)"],
      ["conversions_roll4_mean", "Trung bình Conversions 4 tuần (conversions_roll4_mean)"],
      ["roas_roll4_mean", "Trung bình ROAS 4 tuần (roas_roll4_mean)"],
    ];
    for (const [key, label] of nonNegativeFields) {
      const val = lag[key];
      if (typeof val !== "number" || !Number.isFinite(val)) {
        return `${label} bắt buộc là số hữu hạn hợp lệ (không để trống, không nhận NaN/Infinity hoặc -0; giá trị 0 vẫn hợp lệ).`;
      }
      if (Object.is(val, -0) || val < 0) {
        return `${label} phải là số không âm (>= 0; không chấp nhận số âm hoặc -0).`;
      }
    }
    if (typeof lag.ctr_lag1 !== "number" || !Number.isFinite(lag.ctr_lag1)) {
      return "CTR tuần t (ctr_lag1) bắt buộc là số hữu hạn hợp lệ từ 0 đến 100 (%) (không để trống, không nhận -0; giá trị 0 vẫn hợp lệ).";
    }
    if (Object.is(lag.ctr_lag1, -0) || lag.ctr_lag1 < 0 || lag.ctr_lag1 > 100) {
      return "CTR tuần t (ctr_lag1) phải nằm trong khoảng 0 đến 100 (%) (không chấp nhận số âm hoặc -0).";
    }
  }

  return null;
}

/**
 * Centralized Phase 3F Machine Learning Workspace API Service.
 * - Uses ONLY centralized `apiRequest` (`apiClient.ts`) with in-memory Bearer auth & single-flight refresh.
 * - Strictly implements ONLY the 6 verified routes in `backend/app/api/v1/endpoints/ml.py`.
 * - Never calls `/api/v1/crm/*`, `/api/v1/analytics/*`, or `/api/v1/decision-support/*`.
 * - Contains ZERO training, deployment, activation, or deletion endpoints.
 */
export const mlService = {
  /** `GET /api/v1/ml/registry` (`ml:model:execute`) */
  async getRegistry(signal?: AbortSignal): Promise<MlRegistryOverviewData> {
    const res = await apiRequest<SingleEnvelope<MlRegistryOverviewData>>("/ml/registry", {
      method: "GET",
      signal,
    });
    return res.data;
  },

  /** `GET /api/v1/ml/models` (`ml:model:execute`) */
  async getModelMetadata(signal?: AbortSignal): Promise<MlModelCatalogMetadata> {
    const res = await apiRequest<SingleEnvelope<MlModelCatalogMetadata>>("/ml/models", {
      method: "GET",
      signal,
    });
    return res.data;
  },

  /** `GET /api/v1/ml/diagnostics` (`ml:model:execute` — requires raw CSV in runtime) */
  async getDiagnostics(signal?: AbortSignal): Promise<MlDiagnosticsData> {
    const res = await apiRequest<SingleEnvelope<MlDiagnosticsData>>("/ml/diagnostics", {
      method: "GET",
      signal,
    });
    return res.data;
  },

  /**
   * `GET /api/v1/ml/benchmarks` (`ml:model:execute` — requires raw CSV in runtime)
   * Hard-locked at the Frontend service boundary while `ML_BENCHMARKS_FRONTEND_LOCKED` is `true`
   * so neither automatic nor manual UI/service callers can emit `/ml/benchmarks` requests.
   * Preserves exact method signature and `Promise<MlBenchmarksData>` return type for contract stability.
   * NOTE: Supplementary client-side defense-in-depth only; does not replace Backend enforcement.
   */
  async getBenchmarks(signal?: AbortSignal): Promise<MlBenchmarksData> {
    if (ML_BENCHMARKS_FRONTEND_LOCKED) {
      throw new ApiClientError({
        message: ML_BENCHMARKS_LOCK_REASON,
        status: 403,
        code: "BENCHMARKS_LOCKED_FRONTEND",
        isTransient: false,
      });
    }
    const res = await apiRequest<SingleEnvelope<MlBenchmarksData>>("/ml/benchmarks", {
      method: "GET",
      signal,
    });
    return res.data;
  },

  /** `GET /api/v1/ml/explainability` (`ml:model:execute` — requires raw CSV in runtime) */
  async getExplainability(signal?: AbortSignal): Promise<MlExplainabilityData> {
    const res = await apiRequest<SingleEnvelope<MlExplainabilityData>>("/ml/explainability", {
      method: "GET",
      signal,
    });
    return res.data;
  },

  /**
   * `POST /api/v1/ml/predictions` (`ml:model:execute`)
   * Explicit user action only — NEVER invoked automatically on page load.
   * Sends ONLY schema-verified keys (`CampaignPredictionRequest`).
   */
  async predictCampaignOutcomes(
    payload: CampaignPredictionRequest,
    signal?: AbortSignal
  ): Promise<CampaignPredictionResponse> {
    const validationError = validatePredictionRequest(payload, {
      includeLagInputs:
        payload.prediction_mode === "next_week_forecast" && payload.lag_inputs !== undefined,
    });
    if (validationError) {
      throw new ApiClientError({
        message: validationError,
        status: 400,
        code: "VALIDATION_ERROR",
        isTransient: false,
      });
    }

    const body: Record<string, unknown> = {
      funnel: payload.funnel,
      retargeting: payload.retargeting,
      audience: payload.audience,
      creative: payload.creative,
      spend: payload.spend,
      prediction_mode: payload.prediction_mode,
    };
    if (payload.audience_size !== undefined) {
      body.audience_size = payload.audience_size;
    }
    if (payload.prediction_mode === "next_week_forecast" && payload.lag_inputs) {
      body.lag_inputs = {
        conversions_lag1: payload.lag_inputs.conversions_lag1,
        roas_lag1: payload.lag_inputs.roas_lag1,
        ctr_lag1: payload.lag_inputs.ctr_lag1,
        spend_lag1: payload.lag_inputs.spend_lag1,
        conversions_roll4_mean: payload.lag_inputs.conversions_roll4_mean,
        roas_roll4_mean: payload.lag_inputs.roas_roll4_mean,
      };
    }

    return apiRequest<CampaignPredictionResponse>("/ml/predictions", {
      method: "POST",
      body,
      signal,
    });
  },
};

