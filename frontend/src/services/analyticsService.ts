import { apiRequest } from "./apiClient";
import { ApiClientError } from "../types/api";
import type {
  AnalyticsDateRangeQuery,
  AnalyticsSummaryResponse,
  AnalyticsTimelineResponse,
  AnonymousLeadFunnelResponse,
  AudienceAnalyticsResponse,
  CampaignPerformanceQuery,
  CampaignPerformanceResponse,
  CreativeAnalyticsResponse,
  DataQualityReportData,
  DatasetImportDetailData,
  DatasetImportExecutionData,
  DatasetImportListEnvelope,
  DatasetListQuery,
  KagBenchmarkReport,
  KagPredictionOptions,
  KagPredictRequest,
  KagPredictResponse,
  KpiGovernanceSpecData,
  RetargetingAnalyticsResponse,
} from "../types/analytics";
import type { FunnelAnalyticsResponse } from "../types/dashboard";

interface SingleDataEnvelope<T> {
  readonly success: boolean;
  readonly data: T;
}

function invalidAnalyticsResponse(endpoint: string, detail: string): ApiClientError {
  return new ApiClientError({
    message: `Phản hồi Analytics từ ${endpoint} không hợp lệ (${detail}).`,
    status: 502,
    code: "INVALID_RESPONSE",
    isTransient: false,
  });
}

function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isFiniteNum(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function isNullableFiniteNum(value: unknown): value is number | null {
  return value === null || isFiniteNum(value);
}

function isNullableString(value: unknown): value is string | null {
  return value === null || typeof value === "string";
}

function isNonNegInt(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 0;
}

function isPosInt(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 1;
}

function assertAnalyticsSuccess(raw: unknown, endpoint: string): Record<string, unknown> {
  if (!isPlainRecord(raw)) {
    throw invalidAnalyticsResponse(endpoint, "thiếu nội dung JSON hoặc sai kiểu đối tượng");
  }
  if (raw.success !== true) {
    throw invalidAnalyticsResponse(endpoint, "cờ success không hợp lệ");
  }
  return raw;
}

function assertAnalyticsMetadata(meta: unknown, endpoint: string): void {
  if (!isPlainRecord(meta) || typeof meta.source !== "string") {
    throw invalidAnalyticsResponse(endpoint, "thiếu đối tượng metadata hợp lệ");
  }
  if ("start_date" in meta && meta.start_date !== undefined && !isNullableString(meta.start_date)) {
    throw invalidAnalyticsResponse(endpoint, "metadata.start_date không hợp lệ");
  }
  if ("end_date" in meta && meta.end_date !== undefined && !isNullableString(meta.end_date)) {
    throw invalidAnalyticsResponse(endpoint, "metadata.end_date không hợp lệ");
  }
  if (
    "dataset_lineage" in meta &&
    meta.dataset_lineage !== undefined &&
    meta.dataset_lineage !== null &&
    !isPlainRecord(meta.dataset_lineage)
  ) {
    throw invalidAnalyticsResponse(endpoint, "metadata.dataset_lineage phải là đối tượng hoặc null");
  }
}

function assertSummaryEnvelope(raw: unknown): AnalyticsSummaryResponse {
  const endpoint = "/analytics/summary";
  const env = assertAnalyticsSuccess(raw, endpoint);
  if (!isPlainRecord(env.data)) {
    throw invalidAnalyticsResponse(endpoint, "thiếu đối tượng data");
  }
  assertAnalyticsMetadata(env.metadata, endpoint);
  const d = env.data;
  if (
    !isFiniteNum(d.total_campaigns) ||
    !isFiniteNum(d.total_records) ||
    !isFiniteNum(d.total_spend) ||
    !isFiniteNum(d.total_conversions) ||
    !isFiniteNum(d.total_revenue) ||
    !isFiniteNum(d.average_ctr) ||
    !isNullableFiniteNum(d.overall_roas) ||
    !isNullableFiniteNum(d.overall_cpa)
  ) {
    throw invalidAnalyticsResponse(endpoint, "thiếu chỉ số tổng hợp bắt buộc trong data");
  }
  return env as unknown as AnalyticsSummaryResponse;
}

function assertBreakdownEnvelope<T>(
  raw: unknown,
  endpoint: string,
  dimensionKey: string
): T {
  const env = assertAnalyticsSuccess(raw, endpoint);
  if (!Array.isArray(env.data)) {
    throw invalidAnalyticsResponse(endpoint, "trường data phải là mảng");
  }
  assertAnalyticsMetadata(env.metadata, endpoint);
  for (const row of env.data) {
    if (
      !isPlainRecord(row) ||
      typeof row[dimensionKey] !== "string" ||
      !isFiniteNum(row.record_count) ||
      !isFiniteNum(row.campaign_count) ||
      !isFiniteNum(row.spend) ||
      !isFiniteNum(row.conversions) ||
      !isFiniteNum(row.derived_revenue) ||
      !isNullableFiniteNum(row.blended_roas) ||
      !isNullableFiniteNum(row.blended_cpa) ||
      !isNullableFiniteNum(row.arithmetic_mean_weekly_ctr) ||
      !isNullableFiniteNum(row.mean_weekly_audience_size)
    ) {
      throw invalidAnalyticsResponse(endpoint, `bản ghi ${dimensionKey} không hợp lệ`);
    }
  }
  return env as unknown as T;
}

function assertCampaignPerformanceEnvelope(raw: unknown): CampaignPerformanceResponse {
  const endpoint = "/analytics/campaign-performance";
  const env = assertAnalyticsSuccess(raw, endpoint);
  if (!Array.isArray(env.data)) {
    throw invalidAnalyticsResponse(endpoint, "trường data phải là mảng");
  }
  assertAnalyticsMetadata(env.metadata, endpoint);
  for (const row of env.data) {
    if (
      !isPlainRecord(row) ||
      typeof row.campaign_id !== "string" ||
      typeof row.funnel !== "string" ||
      typeof row.retargeting !== "string" ||
      typeof row.audience !== "string" ||
      typeof row.creative !== "string" ||
      !isFiniteNum(row.record_count) ||
      !isFiniteNum(row.spend) ||
      !isFiniteNum(row.conversions) ||
      !isFiniteNum(row.derived_revenue) ||
      !isNullableFiniteNum(row.blended_roas) ||
      !isNullableFiniteNum(row.blended_cpa) ||
      !isNullableFiniteNum(row.arithmetic_mean_weekly_ctr) ||
      !isNullableFiniteNum(row.mean_weekly_audience_size) ||
      !isNullableFiniteNum(row.min_weekly_spend) ||
      !isNullableFiniteNum(row.max_weekly_spend)
    ) {
      throw invalidAnalyticsResponse(endpoint, "bản ghi campaign-performance không hợp lệ");
    }
  }
  return env as unknown as CampaignPerformanceResponse;
}

function assertAnonymousLeadFunnelEnvelope(raw: unknown): AnonymousLeadFunnelResponse {
  const endpoint = "/analytics/lead-funnel-summary";
  const env = assertAnalyticsSuccess(raw, endpoint);
  if (
    typeof env.privacy_guarantee !== "string" ||
    typeof env.generated_at !== "string" ||
    !isPlainRecord(env.totals) ||
    !isFiniteNum(env.totals.total_leads) ||
    !isFiniteNum(env.totals.active_leads) ||
    !isFiniteNum(env.totals.won_leads) ||
    !isFiniteNum(env.totals.lost_leads) ||
    !isFiniteNum(env.totals.total_consultation_requests) ||
    !Array.isArray(env.by_pipeline_stage) ||
    !Array.isArray(env.by_lead_source) ||
    !Array.isArray(env.by_service)
  ) {
    throw invalidAnalyticsResponse(endpoint, "thiếu totals hoặc danh sách phễu ẩn danh");
  }
  for (const row of env.by_pipeline_stage) {
    if (
      !isPlainRecord(row) ||
      typeof row.stage_code !== "string" ||
      typeof row.display_name !== "string" ||
      !isFiniteNum(row.stage_order) ||
      typeof row.is_terminal !== "boolean" ||
      !isNonNegInt(row.lead_count)
    ) {
      throw invalidAnalyticsResponse(endpoint, "bản ghi by_pipeline_stage không hợp lệ");
    }
  }
  for (const row of env.by_lead_source) {
    if (
      !isPlainRecord(row) ||
      typeof row.source_code !== "string" ||
      typeof row.display_name !== "string" ||
      typeof row.category !== "string" ||
      !isNonNegInt(row.lead_count)
    ) {
      throw invalidAnalyticsResponse(endpoint, "bản ghi by_lead_source không hợp lệ");
    }
  }
  for (const row of env.by_service) {
    if (
      !isPlainRecord(row) ||
      typeof row.service_code !== "string" ||
      typeof row.service_name !== "string" ||
      typeof row.category !== "string" ||
      typeof row.has_empirical_ml_dataset !== "boolean" ||
      !isNonNegInt(row.request_count)
    ) {
      throw invalidAnalyticsResponse(endpoint, "bản ghi by_service không hợp lệ");
    }
  }
  return env as unknown as AnonymousLeadFunnelResponse;
}

function isDatasetImportRow(row: unknown): boolean {
  if (!isPlainRecord(row)) return false;
  return (
    isPosInt(row.id) &&
    typeof row.dataset_version === "string" &&
    typeof row.dataset_name === "string" &&
    typeof row.source_filename === "string" &&
    typeof row.status === "string" &&
    isNonNegInt(row.campaign_count) &&
    isNonNegInt(row.weekly_row_count) &&
    typeof row.is_active === "boolean" &&
    isNullableString(row.imported_at)
  );
}

function assertSingleObjectData<T>(
  raw: unknown,
  endpoint: string,
  validateObj?: (obj: Record<string, unknown>) => boolean
): T {
  const env = assertAnalyticsSuccess(raw, endpoint);
  if (!isPlainRecord(env.data)) {
    throw invalidAnalyticsResponse(endpoint, "thiếu đối tượng data");
  }
  if (validateObj && !validateObj(env.data)) {
    throw invalidAnalyticsResponse(endpoint, "thiếu trường bắt buộc trong đối tượng data");
  }
  return env.data as unknown as T;
}

function assertDatasetListEnvelope(raw: unknown): DatasetImportListEnvelope {
  const endpoint = "/datasets";
  const env = assertAnalyticsSuccess(raw, endpoint);
  if (!Array.isArray(env.data)) {
    throw invalidAnalyticsResponse(endpoint, "trường data phải là mảng");
  }
  for (let i = 0; i < env.data.length; i += 1) {
    if (!isDatasetImportRow(env.data[i])) {
      throw invalidAnalyticsResponse(endpoint, `bản ghi dataset data[${i}] không hợp lệ`);
    }
  }
  if (!isPlainRecord(env.pagination)) {
    throw invalidAnalyticsResponse(endpoint, "thiếu đối tượng pagination");
  }
  const p = env.pagination;
  if (!isPosInt(p.page) || !isPosInt(p.page_size) || !isNonNegInt(p.total) || !isNonNegInt(p.total_pages)) {
    throw invalidAnalyticsResponse(endpoint, "thông số pagination không hợp lệ");
  }
  return env as unknown as DatasetImportListEnvelope;
}

/**
 * Verified Backend dataset CSV upload limits (`backend/app/core/config.py:263-264`).
 */
export const DATASET_UPLOAD_LIMITS = {
  maxBytes: 10 * 1024 * 1024, // 10 MB
  maxRows: 100_000,
  safeFilenameRegex: /^[A-Za-z0-9._ -]{1,120}$/,
  versionRegex: /^[A-Za-z0-9._-]{2,40}$/,
  requiredColumns: [
    "Campaign_ID",
    "Date",
    "Funnel",
    "Retargeting",
    "Audience",
    "Creative",
    "Audience_Size",
    "CTR",
    "Conversions",
    "ROAS",
    "Spend",
  ] as const,
} as const;

/**
 * Validate inclusive ISO `YYYY-MM-DD` date range prior to issuing backend request.
 * Returns null if valid, or a Vietnamese validation message if invalid.
 */
export function validateAnalyticsDateRange(
  startDate?: string,
  endDate?: string
): string | null {
  const s = startDate?.trim() ?? "";
  const e = endDate?.trim() ?? "";
  const isoDateRe = /^\d{4}-\d{2}-\d{2}$/;
  if (s && !isoDateRe.test(s)) {
    return "Ngày bắt đầu (start_date) phải có định dạng YYYY-MM-DD.";
  }
  if (e && !isoDateRe.test(e)) {
    return "Ngày kết thúc (end_date) phải có định dạng YYYY-MM-DD.";
  }
  if (s && e && s > e) {
    return "Ngày bắt đầu (start_date) không được lớn hơn ngày kết thúc (end_date).";
  }
  return null;
}

/**
 * Validate dataset CSV upload inputs against exact backend constraints in
 * `backend/app/services/dataset_service.py:209-267` before submitting `FormData`.
 */
export function validateDatasetImportInput(input: {
  readonly file: File | null;
  readonly datasetName: string;
  readonly datasetVersion?: string;
}): string | null {
  const cleanName = input.datasetName.trim();
  if (cleanName.length < 2 || cleanName.length > 120) {
    return "Tên dataset (dataset_name) bắt buộc từ 2 đến 120 ký tự.";
  }
  const cleanVersion = input.datasetVersion?.trim() ?? "";
  if (cleanVersion && !DATASET_UPLOAD_LIMITS.versionRegex.test(cleanVersion)) {
    return "Phiên bản dataset (dataset_version) chỉ chấp nhận 2–40 ký tự ASCII (chữ, số, '.', '_', '-').";
  }
  if (!input.file) {
    return "Vui lòng chọn tệp CSV chiến dịch để tải lên.";
  }
  const name = input.file.name.trim();
  if (!name || name.includes("..") || name.includes("/") || name.includes("\\")) {
    return "Tên tệp tải lên không hợp lệ hoặc chứa ký tự đường dẫn.";
  }
  if (!name.toLowerCase().endsWith(".csv")) {
    return "Chỉ chấp nhận tệp định dạng .csv (UTF-8, chuẩn 11 cột chiến dịch).";
  }
  if (!DATASET_UPLOAD_LIMITS.safeFilenameRegex.test(name)) {
    return "Tên tệp chỉ được chứa chữ cái, số, khoảng trắng, '.', '_' hoặc '-'.";
  }
  if (input.file.size === 0) {
    return "Tệp CSV tải lên đang rỗng (0 bytes).";
  }
  if (input.file.size > DATASET_UPLOAD_LIMITS.maxBytes) {
    return "Dung lượng tệp vượt quá giới hạn tối đa 10 MB của máy chủ.";
  }
  return null;
}

/**
 * Centralized Analytics & Dataset Management API Service.
 * - Uses ONLY centralized `apiRequest` (`apiClient.ts`) with in-memory auth & single-flight refresh.
 * - Never calls `/api/v1/crm/*`, `/api/v1/ml/*`, or `/api/v1/decision-support/*`.
 * - Never fabricates metrics, previews, or lifecycle operations absent in Backend.
 */
export const analyticsService = {
  /** `GET /api/v1/analytics/summary` (`analytics:campaign:read`) */
  async getSummary(signal?: AbortSignal): Promise<AnalyticsSummaryResponse> {
    const res = await apiRequest<AnalyticsSummaryResponse>("/analytics/summary", {
      method: "GET",
      signal,
    });
    return assertSummaryEnvelope(res);
  },

  /** `GET /api/v1/analytics/funnel` (`analytics:campaign:read`) */
  async getFunnelBreakdown(
    query: AnalyticsDateRangeQuery = {},
    signal?: AbortSignal
  ): Promise<FunnelAnalyticsResponse> {
    const res = await apiRequest<FunnelAnalyticsResponse>("/analytics/funnel", {
      method: "GET",
      params: {
        start_date: query.start_date || undefined,
        end_date: query.end_date || undefined,
      },
      signal,
    });
    return assertBreakdownEnvelope<FunnelAnalyticsResponse>(res, "/analytics/funnel", "funnel");
  },

  /** `GET /api/v1/analytics/audience` (`analytics:campaign:read`) */
  async getAudienceBreakdown(
    query: AnalyticsDateRangeQuery = {},
    signal?: AbortSignal
  ): Promise<AudienceAnalyticsResponse> {
    const res = await apiRequest<AudienceAnalyticsResponse>("/analytics/audience", {
      method: "GET",
      params: {
        start_date: query.start_date || undefined,
        end_date: query.end_date || undefined,
      },
      signal,
    });
    return assertBreakdownEnvelope<AudienceAnalyticsResponse>(res, "/analytics/audience", "audience");
  },

  /** `GET /api/v1/analytics/retargeting` (`analytics:campaign:read`) */
  async getRetargetingBreakdown(
    query: AnalyticsDateRangeQuery = {},
    signal?: AbortSignal
  ): Promise<RetargetingAnalyticsResponse> {
    const res = await apiRequest<RetargetingAnalyticsResponse>("/analytics/retargeting", {
      method: "GET",
      params: {
        start_date: query.start_date || undefined,
        end_date: query.end_date || undefined,
      },
      signal,
    });
    return assertBreakdownEnvelope<RetargetingAnalyticsResponse>(
      res,
      "/analytics/retargeting",
      "retargeting"
    );
  },

  /** `GET /api/v1/analytics/creative` (`analytics:campaign:read`) */
  async getCreativeBreakdown(
    query: AnalyticsDateRangeQuery = {},
    signal?: AbortSignal
  ): Promise<CreativeAnalyticsResponse> {
    const res = await apiRequest<CreativeAnalyticsResponse>("/analytics/creative", {
      method: "GET",
      params: {
        start_date: query.start_date || undefined,
        end_date: query.end_date || undefined,
      },
      signal,
    });
    return assertBreakdownEnvelope<CreativeAnalyticsResponse>(res, "/analytics/creative", "creative");
  },

  /** `GET /api/v1/analytics/timeline` (`analytics:campaign:read`) */
  async getTimeline(
    query: AnalyticsDateRangeQuery = {},
    signal?: AbortSignal
  ): Promise<AnalyticsTimelineResponse> {
    const res = await apiRequest<AnalyticsTimelineResponse>("/analytics/timeline", {
      method: "GET",
      params: {
        start_date: query.start_date || undefined,
        end_date: query.end_date || undefined,
      },
      signal,
    });
    return assertBreakdownEnvelope<AnalyticsTimelineResponse>(res, "/analytics/timeline", "date");
  },

  /** `GET /api/v1/analytics/campaign-performance` (`analytics:campaign:read`) */
  async getCampaignPerformance(
    query: CampaignPerformanceQuery = {},
    signal?: AbortSignal
  ): Promise<CampaignPerformanceResponse> {
    const res = await apiRequest<CampaignPerformanceResponse>("/analytics/campaign-performance", {
      method: "GET",
      params: {
        start_date: query.start_date || undefined,
        end_date: query.end_date || undefined,
        funnel: query.funnel || undefined,
        retargeting: query.retargeting || undefined,
        audience: query.audience || undefined,
        creative: query.creative || undefined,
      },
      signal,
    });
    return assertCampaignPerformanceEnvelope(res);
  },

  /** `GET /api/v1/analytics/data-quality` (`analytics:campaign:read`) */
  async getDataQuality(signal?: AbortSignal): Promise<DataQualityReportData> {
    const res = await apiRequest<SingleDataEnvelope<DataQualityReportData>>(
      "/analytics/data-quality",
      {
        method: "GET",
        signal,
      }
    );
    return assertSingleObjectData<DataQualityReportData>(
      res,
      "/analytics/data-quality",
      (d) =>
        typeof d.status === "string" &&
        typeof d.checked_at === "string" &&
        isPlainRecord(d.database_metrics) &&
        isPlainRecord(d.dataset_imports_summary)
    );
  },

  /** `GET /api/v1/analytics/kpi-governance` (`analytics:campaign:read`) */
  async getKpiGovernance(signal?: AbortSignal): Promise<KpiGovernanceSpecData> {
    const res = await apiRequest<SingleDataEnvelope<KpiGovernanceSpecData>>(
      "/analytics/kpi-governance",
      {
        method: "GET",
        signal,
      }
    );
    return assertSingleObjectData<KpiGovernanceSpecData>(
      res,
      "/analytics/kpi-governance",
      (d) => typeof d.kpi_governance_version === "string" && isPlainRecord(d.definitions)
    );
  },

  /** `GET /api/v1/analytics/lead-funnel-summary` (`analytics:funnel:read_anonymous` — 0% PII) */
  async getAnonymousLeadFunnel(signal?: AbortSignal): Promise<AnonymousLeadFunnelResponse> {
    const res = await apiRequest<AnonymousLeadFunnelResponse>("/analytics/lead-funnel-summary", {
      method: "GET",
      signal,
    });
    return assertAnonymousLeadFunnelEnvelope(res);
  },

  /** `GET /api/v1/datasets` (`analytics:campaign:read`) */
  async listDatasets(
    query: DatasetListQuery = {},
    signal?: AbortSignal
  ): Promise<DatasetImportListEnvelope> {
    const res = await apiRequest<DatasetImportListEnvelope>("/datasets", {
      method: "GET",
      params: {
        is_active: query.is_active,
        search: query.search,
        page: query.page ?? 1,
        page_size: query.page_size ?? 20,
        sort_by: query.sort_by,
        sort_order: query.sort_order ?? "desc",
      },
      signal,
    });
    return assertDatasetListEnvelope(res);
  },

  /** `GET /api/v1/datasets/{dataset_import_id}` (`analytics:campaign:read`) */
  async getDatasetDetail(
    datasetImportId: number,
    signal?: AbortSignal
  ): Promise<DatasetImportDetailData> {
    const endpoint = `/datasets/${encodeURIComponent(String(datasetImportId))}`;
    const res = await apiRequest<SingleDataEnvelope<DatasetImportDetailData>>(endpoint, {
      method: "GET",
      signal,
    });
    return assertSingleObjectData<DatasetImportDetailData>(res, endpoint);
  },

  /**
   * `POST /api/v1/datasets/import` (`analytics:dataset:import`)
   * Multipart upload strictly matching FastAPI `File` + `Form` contract (`datasets.py:67-92`).
   * Defaults `activate` to `false` (staged) unless explicitly confirmed by authorized user.
   */
  async importDatasetCsv(
    payload: {
      readonly file: File;
      readonly datasetName: string;
      readonly datasetVersion?: string;
      readonly activate?: boolean;
    },
    signal?: AbortSignal
  ): Promise<DatasetImportExecutionData> {
    const formData = new FormData();
    formData.append("file", payload.file, payload.file.name);
    formData.append("dataset_name", payload.datasetName.trim());
    if (payload.datasetVersion?.trim()) {
      formData.append("dataset_version", payload.datasetVersion.trim());
    }
    formData.append("activate", payload.activate ? "true" : "false");

    const res = await apiRequest<SingleDataEnvelope<DatasetImportExecutionData>>(
      "/datasets/import",
      {
        method: "POST",
        body: formData,
        signal,
      }
    );
    return assertSingleObjectData<DatasetImportExecutionData>(res, "/datasets/import");
  },

  /** `GET /api/v1/analytics/external/kag-benchmark` (`analytics:campaign:read`) */
  async getExternalKagBenchmark(signal?: AbortSignal): Promise<KagBenchmarkReport> {
    const endpoint = "/analytics/external/kag-benchmark";
    const res = await apiRequest<SingleDataEnvelope<KagBenchmarkReport>>(endpoint, {
      method: "GET",
      signal,
    });
    return assertSingleObjectData<KagBenchmarkReport>(
      res,
      endpoint,
      (obj) => typeof obj.benchmark_id === "string" && isPlainRecord(obj.kpis)
    );
  },

  async getKagPredictionOptions(signal?: AbortSignal): Promise<KagPredictionOptions> {
    const endpoint = "/analytics/external/kag-options";
    const res = await apiRequest<SingleDataEnvelope<KagPredictionOptions>>(endpoint, {
      method: "GET",
      signal,
    });
    return assertSingleObjectData<KagPredictionOptions>(
      res,
      endpoint,
      (obj) => Array.isArray(obj.campaigns) && Array.isArray(obj.interests)
    );
  },

  async predictKagTargeting(
    payload: KagPredictRequest,
    signal?: AbortSignal
  ): Promise<KagPredictResponse> {
    const endpoint = "/analytics/external/kag-predict";
    const res = await apiRequest<SingleDataEnvelope<KagPredictResponse>>(endpoint, {
      method: "POST",
      body: {
        campaign_id: payload.campaign_id,
        age: payload.age,
        gender: payload.gender,
        interest: payload.interest,
        spent_usd: payload.spent_usd,
      },
      signal,
    });
    return assertSingleObjectData<KagPredictResponse>(
      res,
      endpoint,
      (obj) => isPlainRecord(obj.prediction) && Array.isArray(obj.top_recommendations)
    );
  },
};

