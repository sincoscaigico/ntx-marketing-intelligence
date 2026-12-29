import React, { useMemo, useRef, useState } from "react";
import {
  AccessDeniedState,
  DataTable,
  InlineFeedback,
  KpiCard,
  Tabs,
  useToast,
  type DataTableColumn,
} from "../../../components/internal";
import { Badge, PageHeader } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import { formatRoas, formatUsd } from "../../../services/dashboardService";
import {
  mlService,
  parseManualLagInputs,
  parseStrictNumericInput,
  validatePredictionRequest,
} from "../../../services/mlService";
import {
  CANONICAL_AUDIENCE_TYPES,
  CANONICAL_CREATIVE_TYPES,
  CANONICAL_FUNNEL_STAGES,
  CANONICAL_RETARGETING_TYPES,
  type CampaignAudienceType,
  type CampaignCreativeType,
  type CampaignFunnelStage,
  type CampaignRetargetingType,
} from "../../../types/analytics";
import type {
  CampaignPredictionRequest,
  CampaignPredictionResponse,
  LocalFeatureContribution,
  MlPredictionMode,
} from "../../../types/ml";
import {
  formatMlMetric,
  mapMlApiError,
  MlErrorBanner,
  type MlErrorInfo,
} from "../components/MlShared";
import { getMlCapabilities } from "../mlAccess";

interface MlPreset {
  readonly id: string;
  readonly label: string;
  readonly funnel: CampaignFunnelStage;
  readonly retargeting: CampaignRetargetingType;
  readonly audience: CampaignAudienceType;
  readonly creative: CampaignCreativeType;
  readonly spend: string;
}

const ML_PRESETS: readonly MlPreset[] = [
  {
    id: "bofu-high",
    label: "Chuyển đổi cao ($300)",
    funnel: "BOFU",
    retargeting: "Dynamic",
    audience: "Custom",
    creative: "High",
    spend: "300",
  },
  {
    id: "mofu-balanced",
    label: "Nuôi dưỡng ($220)",
    funnel: "MOFU",
    retargeting: "Standard",
    audience: "Lookalike_1%",
    creative: "High",
    spend: "220",
  },
  {
    id: "tofu-reach",
    label: "Mở rộng tệp ($160)",
    funnel: "TOFU",
    retargeting: "Standard",
    audience: "Lookalike_5%",
    creative: "Low",
    spend: "160",
  },
];

const FUNNEL_LABELS: Readonly<Record<CampaignFunnelStage, string>> = {
  TOFU: "Đầu phễu · Nhận diện",
  MOFU: "Giữa phễu · Cân nhắc",
  BOFU: "Cuối phễu · Chốt đơn",
};

const RETARGETING_LABELS: Readonly<Record<CampaignRetargetingType, string>> = {
  Standard: "Mẫu cố định (Chuẩn)",
  Dynamic: "Động (SP vừa xem)",
};

const AUDIENCE_LABELS: Readonly<Record<CampaignAudienceType, string>> = {
  Custom: "Khách quen (Custom)",
  "Lookalike_1%": "Tương tự 1% (Gần)",
  "Lookalike_5%": "Mở rộng 5% (Rộng)",
};

const CREATIVE_LABELS: Readonly<Record<CampaignCreativeType, string>> = {
  Low: "Nội dung chung (Thấp)",
  High: "Nội dung riêng (Cao)",
};

export const MlPredictionPage: React.FC = () => {
  const { user } = useAuth();
  const { pushToast } = useToast();
  const caps = useMemo(() => getMlCapabilities(user), [user]);

  // Form state — NEVER auto-invokes POST on page load!
  const [funnel, setFunnel] = useState<CampaignFunnelStage>("BOFU");
  const [retargeting, setRetargeting] = useState<CampaignRetargetingType>("Dynamic");
  const [audience, setAudience] = useState<CampaignAudienceType>("Custom");
  const [creative, setCreative] = useState<CampaignCreativeType>("High");
  const [spendInput, setSpendInput] = useState("250");
  const [audienceSizeInput, setAudienceSizeInput] = useState("");
  const [predictionMode, setPredictionMode] = useState<MlPredictionMode>("configuration_estimate");
  const [provideManualLags, setProvideManualLags] = useState(false);

  // Explicit lag inputs (only sent when next_week_forecast + provideManualLags)
  const [convLag1, setConvLag1] = useState("");
  const [roasLag1, setRoasLag1] = useState("");
  const [ctrLag1, setCtrLag1] = useState("");
  const [spendLag1, setSpendLag1] = useState("");
  const [convRoll4, setConvRoll4] = useState("");
  const [roasRoll4, setRoasRoll4] = useState("");

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<MlErrorInfo | null>(null);
  const [result, setResult] = useState<CampaignPredictionResponse | null>(null);
  const submittingRef = useRef(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submittingRef.current || !caps.canExecutePredictions) return;
    setSubmitError(null);

    const parsedSpend = parseStrictNumericInput(spendInput);
    const parsedAud =
      audienceSizeInput.trim().length > 0
        ? parseStrictNumericInput(audienceSizeInput)
        : undefined;

    const payload: Partial<CampaignPredictionRequest> = {
      funnel,
      retargeting,
      audience,
      creative,
      spend: parsedSpend,
      audience_size: parsedAud,
      prediction_mode: predictionMode,
      lag_inputs:
        predictionMode === "next_week_forecast" && provideManualLags
          ? parseManualLagInputs({
              conversions_lag1: convLag1,
              roas_lag1: roasLag1,
              ctr_lag1: ctrLag1,
              spend_lag1: spendLag1,
              conversions_roll4_mean: convRoll4,
              roas_roll4_mean: roasRoll4,
            })
          : undefined,
    };

    const validationMessage = validatePredictionRequest(payload, {
      includeLagInputs: predictionMode === "next_week_forecast" && provideManualLags,
    });
    if (validationMessage) {
      setSubmitError({
        status: "validation",
        message: validationMessage,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }

    submittingRef.current = true;
    setIsSubmitting(true);
    try {
      const response = await mlService.predictCampaignOutcomes(
        payload as CampaignPredictionRequest
      );
      setResult(response);
      pushToast({
        variant: response.status === "OUT_OF_HISTORICAL_RANGE" ? "warning" : "success",
        title: "Đã nhận kết quả ước lượng ML",
        message: `Model v${response.model_info.model_version} · Trạng thái: ${response.status}.`,
      });
    } catch (err: unknown) {
      setSubmitError(mapMlApiError(err, "Không thể thực thi dự đoán chiến dịch."));
    } finally {
      submittingRef.current = false;
      setIsSubmitting(false);
    }
  };

  const localContribColumns = useMemo<readonly DataTableColumn<LocalFeatureContribution>[]>(
    () => [
      {
        key: "rank",
        header: "Hạng",
        render: (row) => <span className="mono">#{row.importance_rank_in_prediction}</span>,
      },
      {
        key: "feat",
        header: "Biến & Giá trị đầu vào",
        render: (row) => (
          <span className="mono">
            <strong>{row.input_feature}</strong> = {String(row.input_value ?? "—")}
          </span>
        ),
      },
      {
        key: "centered",
        header: "Đóng góp so với TB huấn luyện",
        align: "right",
        render: (row) => (
          <span className="mono">
            {row.centered_contribution_vs_training_mean >= 0 ? "+" : ""}
            {formatMlMetric(row.centered_contribution_vs_training_mean, 4)}
          </span>
        ),
      },
      {
        key: "dir",
        header: "Hướng",
        render: (row) => <Badge variant="neutral">{row.impact_direction}</Badge>,
      },
      {
        key: "note",
        header: "Diễn giải phi nhân quả",
        render: (row) => row.non_causal_explanation,
      },
    ],
    []
  );

  if (!user || !caps.canExecutePredictions) {
    return (
      <AccessDeniedState
        moduleLabel="Dự báo chiến dịch"
        roleCode={user?.role_code ?? null}
        backHref="/internal/ml"
        backLabel="Về Tổng quan dự báo"
      />
    );
  }

  const numericSpend = Number(spendInput);
  const sliderSpendValue = Number.isFinite(numericSpend)
    ? Math.min(600, Math.max(50, numericSpend))
    : 250;
  const isOutOfHistoricalSpend =
    Number.isFinite(numericSpend) &&
    numericSpend > 0 &&
    (numericSpend < 81.64 || numericSpend > 446.18);

  const applyPreset = (preset: MlPreset) => {
    setFunnel(preset.funnel);
    setRetargeting(preset.retargeting);
    setAudience(preset.audience);
    setCreative(preset.creative);
    setSpendInput(preset.spend);
    setSubmitError(null);
  };

  return (
    <div className="stack-md">
      <PageHeader
        title="Dự báo hiệu quả chiến dịch"
        subtitle="Chọn nhanh cấu hình mẫu hoặc điều chỉnh ngân sách tuần ở bảng bên trái để ước lượng lượt chuyển đổi và ROAS kỳ vọng."
      />

      <div className="ntx-wb-layout">
        <form
          className="ntx-wb-controls"
          onSubmit={handleSubmit}
          aria-label="Biểu mẫu nhập thông số cấu hình chiến dịch"
        >
          <div className="ntx-wb-controls-head">
            <h2 className="ntx-wb-controls-title">Cấu hình chiến dịch</h2>
            <p className="ntx-wb-controls-sub">4 đòn bẩy cấu hình &amp; mức chi tiêu tuần dự kiến</p>
          </div>

          <div className="ntx-wb-presets">
            <span className="ntx-wb-presets-label">Chọn nhanh mẫu chiến dịch</span>
            <div className="ntx-wb-preset-row">
              {ML_PRESETS.map((preset) => {
                const isSelected =
                  funnel === preset.funnel &&
                  retargeting === preset.retargeting &&
                  audience === preset.audience &&
                  creative === preset.creative &&
                  spendInput === preset.spend;
                return (
                  <button
                    key={preset.id}
                    type="button"
                    className={`ntx-wb-preset-btn ${isSelected ? "active" : ""}`}
                    onClick={() => applyPreset(preset)}
                    disabled={isSubmitting}
                  >
                    {preset.label}
                  </button>
                );
              })}
            </div>
          </div>

          {submitError && <MlErrorBanner error={submitError} />}

          <div className="ntx-wb-grid-2">
            <div className="mip-crm-form-field">
              <label htmlFor="mip-ml-funnel" className="mip-crm-form-label">
                Tầng phễu
              </label>
              <select
                id="mip-ml-funnel"
                className="form-input mip-crm-select-compact"
                value={funnel}
                onChange={(e) => setFunnel(e.target.value as CampaignFunnelStage)}
                disabled={isSubmitting}
              >
                {CANONICAL_FUNNEL_STAGES.map((v) => (
                  <option key={v} value={v}>
                    {FUNNEL_LABELS[v] ?? v}
                  </option>
                ))}
              </select>
            </div>

            <div className="mip-crm-form-field">
              <label htmlFor="mip-ml-ret" className="mip-crm-form-label">
                Nhắm lại (Retargeting)
              </label>
              <select
                id="mip-ml-ret"
                className="form-input mip-crm-select-compact"
                value={retargeting}
                onChange={(e) => setRetargeting(e.target.value as CampaignRetargetingType)}
                disabled={isSubmitting}
              >
                {CANONICAL_RETARGETING_TYPES.map((v) => (
                  <option key={v} value={v}>
                    {RETARGETING_LABELS[v] ?? v}
                  </option>
                ))}
              </select>
            </div>

            <div className="mip-crm-form-field">
              <label htmlFor="mip-ml-aud" className="mip-crm-form-label">
                Tệp đối tượng
              </label>
              <select
                id="mip-ml-aud"
                className="form-input mip-crm-select-compact"
                value={audience}
                onChange={(e) => setAudience(e.target.value as CampaignAudienceType)}
                disabled={isSubmitting}
              >
                {CANONICAL_AUDIENCE_TYPES.map((v) => (
                  <option key={v} value={v}>
                    {AUDIENCE_LABELS[v] ?? v}
                  </option>
                ))}
              </select>
            </div>

            <div className="mip-crm-form-field">
              <label htmlFor="mip-ml-cre" className="mip-crm-form-label">
                Mức cá nhân hóa
              </label>
              <select
                id="mip-ml-cre"
                className="form-input mip-crm-select-compact"
                value={creative}
                onChange={(e) => setCreative(e.target.value as CampaignCreativeType)}
                disabled={isSubmitting}
              >
                {CANONICAL_CREATIVE_TYPES.map((v) => (
                  <option key={v} value={v}>
                    {CREATIVE_LABELS[v] ?? v}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="ntx-wb-slider-block">
            <div className="ntx-wb-slider-top">
              <label htmlFor="mip-ml-spend" className="mip-crm-form-label">
                Ngân sách tuần (USD) *
              </label>
              <span className="mip-crm-form-hint mono">An toàn: $82 – $446</span>
            </div>
            <input
              type="range"
              min="50"
              max="600"
              step="5"
              aria-label="Thanh trượt ngân sách tuần"
              className="ntx-wb-range-input"
              value={sliderSpendValue}
              onChange={(e) => setSpendInput(e.target.value)}
              disabled={isSubmitting}
            />
            <input
              id="mip-ml-spend"
              type="number"
              step="0.01"
              min="0.01"
              className="form-input mip-crm-input-compact mono"
              value={spendInput}
              onChange={(e) => setSpendInput(e.target.value)}
              disabled={isSubmitting}
              placeholder="Ví dụ: 250"
              required
            />
            <div className="ntx-wb-range-scale">
              <span>$50</span>
              <span>$250</span>
              <span>$450</span>
              <span>$600</span>
            </div>
            {isOutOfHistoricalSpend && (
              <div className="ntx-wb-range-warning">
                Mức chi tiêu này nằm ngoài dải lịch sử ($81.64 – $446.18); kết quả mang tính ngoại suy.
              </div>
            )}
          </div>

          <details className="ntx-wb-advanced" open={predictionMode === "next_week_forecast" || undefined}>
            <summary>Tùy chọn nâng cao (Dự báo tuần kế tiếp, Quy mô tệp)</summary>
            <div className="ntx-wb-advanced-body">
              <div className="mip-crm-form-field">
                <label htmlFor="mip-ml-mode" className="mip-crm-form-label">
                  Chế độ dự báo
                </label>
                <select
                  id="mip-ml-mode"
                  className="form-input mip-crm-select-compact"
                  value={predictionMode}
                  onChange={(e) => setPredictionMode(e.target.value as MlPredictionMode)}
                  disabled={isSubmitting}
                >
                  <option value="configuration_estimate">
                    Ước lượng theo cấu hình trước chiến dịch
                  </option>
                  <option value="next_week_forecast">
                    Dự báo tuần kế tiếp (t+1 có biến trễ)
                  </option>
                </select>
              </div>

              <div className="mip-crm-form-field">
                <label htmlFor="mip-ml-aud-size" className="mip-crm-form-label">
                  Quy mô tệp đối tượng tuần (tùy chọn)
                </label>
                <input
                  id="mip-ml-aud-size"
                  type="number"
                  step="1"
                  min="1"
                  className="form-input mip-crm-input-compact mono"
                  value={audienceSizeInput}
                  onChange={(e) => setAudienceSizeInput(e.target.value)}
                  disabled={isSubmitting}
                  placeholder="Bỏ trống = dùng trung bình lịch sử (800 – 1499)"
                />
              </div>

              {predictionMode === "next_week_forecast" && (
                <div className="stack-sm">
                  <label htmlFor="mip-ml-manual-lags" className="mip-crm-checkbox-inline">
                    <input
                      id="mip-ml-manual-lags"
                      name="provide_manual_lags"
                      type="checkbox"
                      checked={provideManualLags}
                      onChange={(e) => setProvideManualLags(e.target.checked)}
                      disabled={isSubmitting}
                    />
                    <span>Tự nhập 6 chỉ số hiệu suất tuần trước (bỏ chọn để dùng mặc định)</span>
                  </label>

                  {provideManualLags && (
                    <div className="ntx-wb-grid-2">
                      <div className="mip-crm-form-field">
                        <label htmlFor="mip-lag-conv1" className="mip-crm-form-label">
                          Chuyển đổi tuần t-1 *
                        </label>
                        <input
                          id="mip-lag-conv1"
                          type="number"
                          step="0.01"
                          min="0"
                          className="form-input mip-crm-input-compact mono"
                          value={convLag1}
                          onChange={(e) => setConvLag1(e.target.value)}
                          disabled={isSubmitting}
                          required
                        />
                      </div>
                      <div className="mip-crm-form-field">
                        <label htmlFor="mip-lag-roas1" className="mip-crm-form-label">
                          ROAS tuần t-1 *
                        </label>
                        <input
                          id="mip-lag-roas1"
                          type="number"
                          step="0.01"
                          min="0"
                          className="form-input mip-crm-input-compact mono"
                          value={roasLag1}
                          onChange={(e) => setRoasLag1(e.target.value)}
                          disabled={isSubmitting}
                          required
                        />
                      </div>
                      <div className="mip-crm-form-field">
                        <label htmlFor="mip-lag-ctr1" className="mip-crm-form-label">
                          CTR tuần t-1 (0–100%) *
                        </label>
                        <input
                          id="mip-lag-ctr1"
                          type="number"
                          step="0.01"
                          min="0"
                          max="100"
                          className="form-input mip-crm-input-compact mono"
                          value={ctrLag1}
                          onChange={(e) => setCtrLag1(e.target.value)}
                          disabled={isSubmitting}
                          required
                        />
                      </div>
                      <div className="mip-crm-form-field">
                        <label htmlFor="mip-lag-spend1" className="mip-crm-form-label">
                          Chi tiêu tuần t-1 ($) *
                        </label>
                        <input
                          id="mip-lag-spend1"
                          type="number"
                          step="0.01"
                          min="0"
                          className="form-input mip-crm-input-compact mono"
                          value={spendLag1}
                          onChange={(e) => setSpendLag1(e.target.value)}
                          disabled={isSubmitting}
                          required
                        />
                      </div>
                      <div className="mip-crm-form-field">
                        <label htmlFor="mip-lag-conv4" className="mip-crm-form-label">
                          TB chuyển đổi 4 tuần *
                        </label>
                        <input
                          id="mip-lag-conv4"
                          type="number"
                          step="0.01"
                          min="0"
                          className="form-input mip-crm-input-compact mono"
                          value={convRoll4}
                          onChange={(e) => setConvRoll4(e.target.value)}
                          disabled={isSubmitting}
                          required
                        />
                      </div>
                      <div className="mip-crm-form-field">
                        <label htmlFor="mip-lag-roas4" className="mip-crm-form-label">
                          TB ROAS 4 tuần *
                        </label>
                        <input
                          id="mip-lag-roas4"
                          type="number"
                          step="0.01"
                          min="0"
                          className="form-input mip-crm-input-compact mono"
                          value={roasRoll4}
                          onChange={(e) => setRoasRoll4(e.target.value)}
                          disabled={isSubmitting}
                          required
                        />
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          </details>

          <button
            type="submit"
            className="btn btn-primary ntx-wb-submit-btn"
            disabled={isSubmitting}
            aria-busy={isSubmitting}
          >
            {isSubmitting ? "Đang tính toán dự báo..." : "Chạy dự báo chiến dịch"}
          </button>
        </form>

        <div className="ntx-wb-output">
          {!result ? (
            <div className="ntx-wb-empty">
              <h3 className="ntx-wb-empty-title">Sẵn sàng ước lượng hiệu quả chiến dịch</h3>
              <p className="ntx-wb-empty-copy">
                Chọn một mẫu chiến dịch ở bảng bên trái hoặc kéo thanh trượt ngân sách tuần, sau đó nhấn{" "}
                <strong>Chạy dự báo chiến dịch</strong>. Kết quả ROAS, số chuyển đổi kỳ vọng, doanh thu ước tính và yếu tố ảnh hưởng sẽ hiển thị trực tiếp tại đây.
              </p>
            </div>
          ) : (
            <section className="mip-dash-panel stack-md" aria-label="Kết quả dự đoán từ mô hình ML">
              <div className="mip-crm-section-toolbar">
                <div>
                  <h2 className="mip-dash-panel-title">
                    Kết quả dự báo — Mô hình v{result.model_info.model_version}
                  </h2>
                  <p className="mip-dash-panel-subtitle">
                    Cấu hình: {funnel} / {retargeting} / {audience} / {creative} · Ngân sách{" "}
                    <span className="mono">{formatUsd(Number(spendInput) || 0)}</span>/tuần
                  </p>
                </div>
                <Badge
                  variant={result.status === "OUT_OF_HISTORICAL_RANGE" ? "warning" : "success"}
                >
                  {result.status === "OUT_OF_HISTORICAL_RANGE"
                    ? "Ngoại suy ngoài dải lịch sử"
                    : "Trong phân phối lịch sử"}
                </Badge>
              </div>

              {result.warnings.length > 0 && (
                <InlineFeedback
                  variant="warning"
                  title="Lưu ý độ tin cậy dự báo"
                  message={result.warnings.join(" | ")}
                />
              )}

              <div className="mip-dash-kpi-grid-4">
                <KpiCard
                  label="Chuyển đổi dự kiến / tuần"
                  value={formatMlMetric(result.predictions.predicted_conversions, 2)}
                  helperText={`Sai số chuẩn tham chiếu: ±${formatMlMetric(
                    result.predictions.conversions_error_band_rmse,
                    2
                  )}`}
                />
                <KpiCard
                  label="ROAS kỳ vọng"
                  value={formatRoas(result.predictions.predicted_roas)}
                  helperText={`Sai số chuẩn tham chiếu: ±${formatMlMetric(
                    result.predictions.roas_error_band_rmse,
                    2
                  )}x`}
                />
                <KpiCard
                  label="Doanh thu ước tính"
                  value={formatUsd(result.predictions.derived_revenue)}
                  helperText="Theo ROAS kỳ vọng của kịch bản"
                />
                <KpiCard
                  label="Chi phí / chuyển đổi (CPA)"
                  value={
                    result.predictions.derived_cpa !== null
                      ? formatUsd(result.predictions.derived_cpa)
                      : "N/A"
                  }
                  helperText="Ước tính theo số chuyển đổi dự kiến"
                />
              </div>

              {result.reliability_diagnostics?.distance_from_training_distribution && (
                <dl className="mip-crm-dl">
                  <div>
                    <dt>Khoảng cách tới dữ liệu huấn luyện</dt>
                    <dd className="mono">
                      {formatMlMetric(
                        result.reliability_diagnostics.distance_from_training_distribution
                          .standardized_euclidean_distance,
                        3
                      )}{" "}
                      (ngưỡng{" "}
                      {
                        result.reliability_diagnostics.distance_from_training_distribution
                          .out_of_distribution_threshold
                      }
                      )
                    </dd>
                  </div>
                  <div>
                    <dt>Độ phủ dữ liệu lịch sử</dt>
                    <dd>
                      {result.reliability_diagnostics.distance_from_training_distribution
                        .is_out_of_distribution ? (
                        <Badge variant="danger">Ngoài phân phối</Badge>
                      ) : (
                        <Badge variant="success">An toàn trong phân phối</Badge>
                      )}
                    </dd>
                  </div>
                </dl>
              )}

              {result.local_explanation?.targets && (
                <Tabs
                  ariaLabel="Các yếu tố tác động tới dự báo"
                  items={[
                    {
                      id: "local-conv",
                      label: "Tác động tới Chuyển đổi",
                      content: (
                        <DataTable
                          columns={localContribColumns}
                          rows={
                            result.local_explanation.targets.conversions?.feature_contributions ?? []
                          }
                          getRowKey={(r) => `lc-${r.input_feature}`}
                          ariaLabel="Đóng góp tuyến tính cục bộ cho dự đoán Conversions"
                          emptyTitle="Chưa có phân rã yếu tố"
                          emptyDescription="Máy chủ không trả về phân rã chi tiết cho chỉ tiêu Chuyển đổi."
                        />
                      ),
                    },
                    {
                      id: "local-roas",
                      label: "Tác động tới ROAS",
                      content: (
                        <DataTable
                          columns={localContribColumns}
                          rows={result.local_explanation.targets.roas?.feature_contributions ?? []}
                          getRowKey={(r) => `lr-${r.input_feature}`}
                          ariaLabel="Đóng góp tuyến tính cục bộ cho dự đoán ROAS"
                          emptyTitle="Chưa có phân rã yếu tố"
                          emptyDescription="Máy chủ không trả về phân rã chi tiết cho chỉ tiêu ROAS."
                        />
                      ),
                    },
                  ]}
                />
              )}

              {result.limitations.length > 0 && (
                <details className="ntx-wb-advanced">
                  <summary>Giới hạn áp dụng ({result.limitations.length})</summary>
                  <div className="ntx-wb-advanced-body">
                    <ul className="mip-ml-list">
                      {result.limitations.map((lim, idx) => (
                        <li key={idx}>{lim}</li>
                      ))}
                    </ul>
                  </div>
                </details>
              )}
            </section>
          )}
        </div>
      </div>
    </div>
  );
};

export default MlPredictionPage;

