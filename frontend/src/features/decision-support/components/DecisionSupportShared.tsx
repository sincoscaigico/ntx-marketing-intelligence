import React, { useMemo } from "react";
import { NavLink, Outlet } from "react-router-dom";
import {
  DataTable,
  InlineFeedback,
  KpiCard,
  Tabs,
  type DataTableColumn,
} from "../../../components/internal";
import { Badge } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import { ApiClientError, type ValidationFieldError } from "../../../types/api";
import type {
  ActualVsSimulatedComparison,
  BreakEvenAnalysis,
  BudgetVsConfigurationComparison,
  DecisionEngineResult,
  DecisionMatchedRule,
  DecisionStatus,
  EvidenceDataNature,
  GeminiStatus,
  HistoricalObservedBaseline,
  LocalFeatureContribution,
  PredictionReliabilityDiagnostics,
  ScenarioComparisonClarity,
  SimulatedReferenceMath,
  TargetLocalExplanation,
  WhatIfLocalExplanation,
  WhatIfMlPrediction,
} from "../../../types/decisionSupport";
import { getDecisionSupportCapabilities } from "../decisionSupportAccess";

// Pure Stale-Result State Machine (Shared by All 4 POST Pages & Unit Tests)

export interface PostResultState<T> {
  readonly result: T | null;
  readonly isSubmitting: boolean;
  readonly apiError: DecisionSupportErrorInfo | null;
  readonly invalidatedByEdit: boolean;
}

export function createInitialPostResultState<T>(): PostResultState<T> {
  return {
    result: null,
    isSubmitting: false,
    apiError: null,
    invalidatedByEdit: false,
  };
}

export function invalidatePostResultOnEdit<T>(prev: PostResultState<T>): PostResultState<T> {
  if (
    prev.result === null &&
    !prev.isSubmitting &&
    !prev.invalidatedByEdit &&
    prev.apiError === null
  ) {
    return prev;
  }
  return {
    result: null,
    isSubmitting: false,
    apiError: null,
    invalidatedByEdit: prev.result !== null || prev.isSubmitting || prev.invalidatedByEdit,
  };
}

export function isActivePostRequest(
  activeController: AbortController | null,
  requestController: AbortController,
  currentEpoch: number,
  requestEpoch: number
): boolean {
  return (
    !requestController.signal.aborted &&
    activeController === requestController &&
    currentEpoch === requestEpoch
  );
}

export function clearSubmittingIfStillPending<T>(prev: PostResultState<T>): PostResultState<T> {
  if (!prev.isSubmitting) return prev;
  return {
    ...prev,
    isSubmitting: false,
  };
}

export function beginPostResultRequest<T>(): PostResultState<T> {
  return {
    result: null,
    isSubmitting: true,
    apiError: null,
    invalidatedByEdit: false,
  };
}

export function resolvePostResultSuccess<T>(data: T): PostResultState<T> {
  return {
    result: data,
    isSubmitting: false,
    apiError: null,
    invalidatedByEdit: false,
  };
}

export function resolvePostResultError<T>(error: DecisionSupportErrorInfo): PostResultState<T> {
  return {
    result: null,
    isSubmitting: false,
    apiError: error,
    invalidatedByEdit: false,
  };
}

// Workspace Shell (Mirrors MlWorkspaceShell Pattern)

export const DecisionSupportWorkspaceShell: React.FC = () => {
  const { user } = useAuth();
  const caps = useMemo(() => getDecisionSupportCapabilities(user), [user]);

  return (
    <div className="stack-md">
      <nav className="mip-crm-subnav" aria-label="Điều hướng phân hệ Hỗ trợ ra quyết định">
        {caps.canReadRecommendations && (
          <NavLink
            to="/internal/decision-support"
            end
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Tổng quan &amp; Hướng dẫn
          </NavLink>
        )}
        {caps.canRunWhatIf && (
          <NavLink
            to="/internal/decision-support/what-if"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Mô phỏng kịch bản
          </NavLink>
        )}
        {caps.canCompareScenarios && (
          <NavLink
            to="/internal/decision-support/compare"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            So sánh kịch bản
          </NavLink>
        )}
        {caps.canEvaluateDecision && (
          <NavLink
            to="/internal/decision-support/evaluate"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Đánh giá phương án
          </NavLink>
        )}
        {caps.canExplainDecision && (
          <NavLink
            to="/internal/decision-support/explain"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Gợi ý & diễn giải
          </NavLink>
        )}
      </nav>

      <Outlet />
    </div>
  );
};

// Error Mapping & Banner (Aligned with MlErrorBanner Pattern)

export interface DecisionSupportErrorInfo {
  readonly status:
    | "forbidden"
    | "validation"
    | "model_unavailable"
    | "invalid_response"
    | "network"
    | "error";
  readonly message: string;
  readonly requestId: string | null;
  readonly fieldErrors: readonly ValidationFieldError[];
}

export function mapDecisionSupportError(err: unknown, fallback: string): DecisionSupportErrorInfo {
  if (err instanceof ApiClientError) {
    if (err.status === 403) {
      return {
        status: "forbidden",
        message: err.message || "Tài khoản không có quyền ml:model:execute để sử dụng NTX Decision Hub.",
        requestId: err.requestId,
        fieldErrors: [],
      };
    }
    if (err.status === 422) {
      return {
        status: "validation",
        message: err.message || "Dữ liệu đầu vào kịch bản chưa đạt yêu cầu kiểm tra.",
        requestId: err.requestId,
        fieldErrors: err.fieldErrors,
      };
    }
    if (err.status === 503) {
      return {
        status: "model_unavailable",
        message:
          "Mô hình dự báo v2 hoặc thành phần hỗ trợ quyết định hiện chưa sẵn sàng. Vui lòng kiểm tra trạng thái hệ thống.",
        requestId: err.requestId,
        fieldErrors: [],
      };
    }
    if (err.code === "INVALID_RESPONSE") {
      return {
        status: "invalid_response",
        message: err.message || "Phản hồi từ máy chủ NTX Decision Hub không đúng cấu trúc mong đợi.",
        requestId: err.requestId,
        fieldErrors: [],
      };
    }
    if (err.isNetworkError) {
      return {
        status: "network",
        message: err.message || "Không thể kết nối tới máy chủ NTX Decision Hub API.",
        requestId: err.requestId,
        fieldErrors: [],
      };
    }
    return {
      status: "error",
      message: err.message || fallback,
      requestId: err.requestId,
      fieldErrors: err.fieldErrors,
    };
  }
  return {
    status: "error",
    message: fallback,
    requestId: null,
    fieldErrors: [],
  };
}

export const DecisionSupportErrorBanner: React.FC<{
  readonly error: DecisionSupportErrorInfo;
  readonly onRetry?: () => void;
}> = ({ error, onRetry }) => {
  const titles: Record<DecisionSupportErrorInfo["status"], string> = {
    forbidden: "Không có quyền truy cập Trung tâm Quyết định",
    validation: "Dữ liệu đầu vào không hợp lệ",
    model_unavailable: "Dịch vụ dự báo / mô phỏng hiện chưa sẵn sàng",
    invalid_response: "Phản hồi API không đúng cấu trúc chuẩn",
    network: "Mất kết nối tới máy chủ API",
    error: "Không thể hoàn tất yêu cầu NTX Decision Hub",
  };

  return (
    <div className="stack-xs" role="alert">
      <InlineFeedback
        variant={
          error.status === "forbidden" ||
          error.status === "validation" ||
          error.status === "model_unavailable"
            ? "warning"
            : "error"
        }
        title={titles[error.status]}
        message={error.message}
      />
      {error.fieldErrors.length > 0 && (
        <ul className="mip-crm-field-error-list">
          {error.fieldErrors.map((fe, idx) => (
            <li key={`${fe.field}-${idx}`}>
              <code className="mono">{fe.field || "payload"}</code>: {fe.message}
            </li>
          ))}
        </ul>
      )}
      <div className="mip-dash-error-footer">
        {error.requestId && (
          <span className="mono mip-dash-request-id">Request ID: {error.requestId}</span>
        )}
        {onRetry && error.status !== "forbidden" && (
          <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>
            Thử lại
          </button>
        )}
      </div>
    </div>
  );
};

// Formatting Helpers

export function formatUsd(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "N/A";
  return `$${value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function formatRoas(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "N/A";
  return `${value.toFixed(2)}x`;
}

export function formatDecimal(value: number | null | undefined, digits = 2): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "N/A";
  return value.toFixed(digits);
}

export function formatPercent(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "N/A";
  return `${value.toFixed(2)}%`;
}

// Semantic Badges & Tri-State Break-Even Presentation Helper

export interface BreakEvenBadgePresentation {
  readonly state: "assumption_required" | "meets" | "below" | "unknown";
  readonly variant: "warning" | "success" | "danger" | "neutral";
  readonly label: string;
}

/**
 * Pure presentation mapper for Break-Even analysis (`meets_break_even` tri-state).
 * - `true`  -> `"success"`
 * - `false` -> `"danger"`
 * - `null`  -> `"neutral"` (insufficient / undetermined data — NEVER presented as confirmed failure)
 */
export function getBreakEvenPresentation(
  analysis: BreakEvenAnalysis | null
): BreakEvenBadgePresentation {
  if (!analysis || !analysis.break_even_configured || analysis.business_assumption_required) {
    return {
      state: "assumption_required",
      variant: "warning",
      label: analysis?.profitability_verdict ?? "Cần bổ sung giả định biên lợi nhuận",
    };
  }
  if (analysis.meets_break_even === true) {
    return {
      state: "meets",
      variant: "success",
      label: analysis.profitability_verdict,
    };
  }
  if (analysis.meets_break_even === false) {
    return {
      state: "below",
      variant: "danger",
      label: analysis.profitability_verdict,
    };
  }
  return {
    state: "unknown",
    variant: "neutral",
    label: "CHƯA ĐỦ DỮ LIỆU XÁC ĐỊNH (UNKNOWN)",
  };
}

const DECISION_STATUS_VI: Readonly<Record<string, string>> = {
  RECOMMEND: "Đề xuất mở rộng",
  MAINTAIN: "Duy trì ổn định",
  ADJUST: "Cần điều chỉnh",
  PAUSE: "Khuyến nghị tạm dừng",
  STOP: "Khuyến nghị dừng",
};

export const DecisionStatusBadge: React.FC<{ readonly status: DecisionStatus | string }> = ({
  status,
}) => {
  const normalized = status.toUpperCase();
  const variant =
    normalized === "RECOMMEND"
      ? "success"
      : normalized === "MAINTAIN"
        ? "primary"
        : normalized === "ADJUST"
          ? "warning"
          : "danger";
  return <Badge variant={variant}>{DECISION_STATUS_VI[normalized] ?? normalized}</Badge>;
};

export const EvidenceClassBadge: React.FC<{ readonly nature: EvidenceDataNature }> = ({
  nature,
}) => {
  if (nature === "ACTUAL_HISTORICAL") {
    return <Badge variant="success">Dữ liệu lịch sử</Badge>;
  }
  if (nature === "SIMULATED_FORMULA_MATH") {
    return <Badge variant="warning">Công thức đối chiếu</Badge>;
  }
  return <Badge variant="primary">Dự báo ML</Badge>;
};

export const GeminiStatusBadge: React.FC<{ readonly status: GeminiStatus }> = ({ status }) => {
  if (status === "GEMINI_LIVE_VERIFIED") {
    return <Badge variant="success">Diễn giải AI trực tuyến</Badge>;
  }
  return <Badge variant="info">Tổng hợp quy tắc chuẩn</Badge>;
};

export const GovernanceDisclaimerBox: React.FC<{
  readonly compact?: boolean;
  readonly extraNote?: string | null;
}> = () => null;

// Three-Class Evidence Separation Grid (ACTUAL / FORMULA / ML)

export const ThreeEvidenceComparisonGrid: React.FC<{
  readonly historical: HistoricalObservedBaseline | null;
  readonly simulated: SimulatedReferenceMath | null;
  readonly ml: WhatIfMlPrediction | null;
}> = ({ historical, simulated, ml }) => {
  const histRev = historical?.historical_mean_weekly_derived_revenue ?? 0;
  const simRev = simulated?.simulated_revenue ?? 0;
  const mlRev = ml?.derived_revenue ?? 0;
  const maxRev = Math.max(histRev, simRev, mlRev, 1);

  return (
    <section className="mip-dash-panel" aria-label="Phân tách 3 lớp bằng chứng dữ liệu">
      <div className="mip-dash-panel-header">
        <div className="mip-dash-panel-heading">
          <h2 className="mip-dash-panel-title">
            Đối chiếu 3 nguồn số liệu (Thực tế · Công thức · Dự báo ML)
          </h2>
          <p className="mip-dash-panel-subtitle">
            Tách biệt rõ số liệu quan sát lịch sử, phép tính công thức tham chiếu và ước lượng từ mô hình Ridge v2.0.0.
          </p>
        </div>
      </div>

      {(histRev > 0 || simRev > 0 || mlRev > 0) && (
        <div className="ntx-evidence-compare-bars" aria-label="Biểu đồ so sánh doanh thu ước tính tuần giữa 3 nguồn">
          <div className="ntx-hbar-row">
            <div className="ntx-hbar-top">
              <span className="ntx-hbar-label">Trung bình lịch sử thực tế</span>
              <span className="mono ntx-hbar-metric">
                <strong>{formatUsd(histRev)}</strong> · ROAS {formatRoas(historical?.historical_blended_roas)}
              </span>
            </div>
            <div className="ntx-hbar-track">
              <div
                className="ntx-hbar-fill ntx-hbar-fill-teal"
                style={{ width: `${Math.max(3, Math.round((histRev / maxRev) * 100))}%` }}
              />
            </div>
          </div>
          <div className="ntx-hbar-row">
            <div className="ntx-hbar-top">
              <span className="ntx-hbar-label">Công thức tham chiếu (Chi tiêu × ROAS)</span>
              <span className="mono ntx-hbar-metric">
                <strong>{formatUsd(simRev)}</strong> · ROAS {formatRoas(simulated?.reference_roas_used)}
              </span>
            </div>
            <div className="ntx-hbar-track">
              <div
                className="ntx-hbar-fill ntx-hbar-fill-amber"
                style={{ width: `${Math.max(3, Math.round((simRev / maxRev) * 100))}%` }}
              />
            </div>
          </div>
          <div className="ntx-hbar-row">
            <div className="ntx-hbar-top">
              <span className="ntx-hbar-label">Ước lượng mô hình ML (Ridge v2)</span>
              <span className="mono ntx-hbar-metric">
                <strong>{formatUsd(mlRev)}</strong> · ROAS {formatRoas(ml?.predicted_roas)}
              </span>
            </div>
            <div className="ntx-hbar-track">
              <div
                className="ntx-hbar-fill ntx-hbar-fill-cobalt"
                style={{ width: `${Math.max(3, Math.round((mlRev / maxRev) * 100))}%` }}
              />
            </div>
          </div>
        </div>
      )}

    <div className="mip-ds-evidence-grid">
      <article className="mip-ds-evidence-card mip-ds-evidence-historical">
        <div className="mip-ds-evidence-head">
          <EvidenceClassBadge nature="ACTUAL_HISTORICAL" />
          <span className="mip-ds-evidence-caption">Số liệu quan sát thực tế</span>
        </div>
        {historical ? (
          <dl className="mip-crm-dl">
            <div>
              <dt>Cấu hình tham chiếu</dt>
              <dd className="mono">{historical.campaign_id ?? "N/A"}</dd>
            </div>
            <div>
              <dt>Số tuần quan sát (N)</dt>
              <dd className="mono">{historical.observations_count ?? "N/A"}</dd>
            </div>
            <div>
              <dt>ROAS lịch sử</dt>
              <dd className="mono">
                <strong>{formatRoas(historical.historical_blended_roas)}</strong>
              </dd>
            </div>
            <div>
              <dt>Chuyển đổi TB / tuần</dt>
              <dd className="mono">{formatDecimal(historical.historical_mean_conversions)}</dd>
            </div>
            <div>
              <dt>Chi tiêu TB / tuần</dt>
              <dd className="mono">{formatUsd(historical.spend_mean)}</dd>
            </div>
            <div>
              <dt>Dải chi tiêu lịch sử</dt>
              <dd className="mono">
                {formatUsd(historical.spend_min)} – {formatUsd(historical.spend_max)}
              </dd>
            </div>
            <div>
              <dt>Doanh thu ước tính / tuần</dt>
              <dd className="mono">{formatUsd(historical.historical_mean_weekly_derived_revenue)}</dd>
            </div>
            <div>
              <dt>CTR trung bình tuần</dt>
              <dd className="mono">{formatPercent(historical.historical_mean_ctr)}</dd>
            </div>
          </dl>
        ) : (
          <p className="mip-ds-note-text">Không có khối dữ liệu lịch sử trong phản hồi.</p>
        )}
      </article>

      <article className="mip-ds-evidence-card mip-ds-evidence-formula">
        <div className="mip-ds-evidence-head">
          <EvidenceClassBadge nature="SIMULATED_FORMULA_MATH" />
          <span className="mip-ds-evidence-caption">Nhân tuyến tính (không dùng ML)</span>
        </div>
        {simulated ? (
          <dl className="mip-crm-dl">
            <div>
              <dt>ROAS tham chiếu</dt>
              <dd className="mono">
                <strong>{formatRoas(simulated.reference_roas_used)}</strong>
              </dd>
            </div>
            <div>
              <dt>Doanh thu theo công thức</dt>
              <dd className="mono">
                <strong>{formatUsd(simulated.simulated_revenue)}</strong>
              </dd>
            </div>
            <div>
              <dt>Chênh lệch so với lịch sử</dt>
              <dd className="mono">{formatUsd(simulated.revenue_delta_vs_historical_mean)}</dd>
            </div>
          </dl>
        ) : (
          <p className="mip-ds-note-text">Không có khối công thức tham chiếu trong phản hồi.</p>
        )}
      </article>

      <article className="mip-ds-evidence-card mip-ds-evidence-ml">
        <div className="mip-ds-evidence-head">
          <EvidenceClassBadge nature="ESTIMATED_ML" />
          <span className="mip-ds-evidence-caption">
            Mô hình dự báo ({ml?.model_version ? `v${ml.model_version}` : "Ridge v2.0.0"})
          </span>
        </div>
        {ml ? (
          <dl className="mip-crm-dl">
            <div>
              <dt>ROAS dự kiến (ML)</dt>
              <dd className="mono">
                <strong>{formatRoas(ml.predicted_roas)}</strong>
              </dd>
            </div>
            <div>
              <dt>Chuyển đổi dự kiến / tuần</dt>
              <dd className="mono">
                <strong>{formatDecimal(ml.predicted_conversions)}</strong>
              </dd>
            </div>
            <div>
              <dt>Doanh thu dự kiến</dt>
              <dd className="mono">{formatUsd(ml.derived_revenue)}</dd>
            </div>
            <div>
              <dt>Chi phí / chuyển đổi (CPA)</dt>
              <dd className="mono">{formatUsd(ml.derived_cpa)}</dd>
            </div>
            <div>
              <dt>Sai số chuẩn tham chiếu</dt>
              <dd className="mono">
                ±{formatDecimal(ml.roas_holdout_rmse, 2)}x / ±
                {formatDecimal(ml.conversions_holdout_rmse, 2)}
              </dd>
            </div>
            <div>
              <dt>Chênh lệch doanh thu vs lịch sử</dt>
              <dd className="mono">{formatUsd(ml.revenue_delta_vs_historical_mean)}</dd>
            </div>
          </dl>
        ) : (
          <p className="mip-ds-note-text">Không có khối ước lượng ML trong phản hồi.</p>
        )}
        <p className="mip-ds-note-text">
          Chỉ công bố ước lượng điểm và sai số thực nghiệm tham chiếu.
        </p>
      </article>
    </div>
  </section>
  );
};

// Break-Even Analysis Card (Tri-State `true | false | null` + Assumption Gate)

export const BreakEvenAnalysisCard: React.FC<{
  readonly analysis: BreakEvenAnalysis | null;
}> = ({ analysis }) => {
  const presentation = getBreakEvenPresentation(analysis);

  if (presentation.state === "assumption_required") {
    return (
      <InlineFeedback
        variant="warning"
        title={`Cổng giả định điểm hòa vốn: ${presentation.label}`}
        message={
          analysis?.business_assumption_required_message ??
          analysis?.note ??
          "Cần cấu hình gross_margin_pct hoặc custom_break_even_roas từ người dùng để đánh giá điểm hòa vốn; hệ thống không tự đặt Break-Even ROAS mặc định."
        }
      />
    );
  }

  return (
    <div className="mip-ds-subcard">
      <div className="mip-dash-panel-title-row">
        <h3 className="mip-ds-subcard-title">Đánh giá điểm hòa vốn (Theo giả định người dùng)</h3>
        <Badge variant={presentation.variant}>
          <span className="mono">{presentation.label}</span>
        </Badge>
      </div>
      {analysis && (
        <>
          <dl className="mip-crm-dl">
            <div>
              <dt>Break-Even ROAS (User Assumption)</dt>
              <dd className="mono">
                <strong>{formatRoas(analysis.break_even_roas)}</strong>
              </dd>
            </div>
            <div>
              <dt>Biên lợi nhuận gộp tham chiếu</dt>
              <dd className="mono">{formatPercent(analysis.gross_margin_pct_input)}</dd>
            </div>
            <div>
              <dt>Predicted ROAS − Break-Even</dt>
              <dd className="mono">{formatDecimal(analysis.predicted_roas_vs_break_even_delta, 4)}x</dd>
            </div>
            <div>
              <dt>Nguồn giả định</dt>
              <dd className="mono">{analysis.source}</dd>
            </div>
          </dl>
          {analysis.note && <p className="mip-ds-note-text">{analysis.note}</p>}
        </>
      )}
    </div>
  );
};

// Complete What-If Diagnostics, Local Explanation & Comparison Blocks

export const WhatIfComparisonBlocksPanel: React.FC<{
  readonly budgetVsConfig: BudgetVsConfigurationComparison | null;
  readonly actualVsSimulated: ActualVsSimulatedComparison | null;
  readonly clarity: ScenarioComparisonClarity | null;
}> = ({ budgetVsConfig, actualVsSimulated, clarity }) => {
  if (!budgetVsConfig && !actualVsSimulated && !clarity) return null;

  return (
    <section
      className="mip-dash-panel"
      aria-label="Đối chiếu ngân sách vs cấu hình và làm rõ 3 lớp kết quả"
    >
      <div className="mip-dash-panel-header">
        <div className="mip-dash-panel-heading">
          <h2 className="mip-dash-panel-title">
            Đối chiếu Ngân sách &amp; Đòn bẩy cấu hình
          </h2>
        </div>
      </div>

      {budgetVsConfig && (
        <div className="mip-dash-grid-2">
          {budgetVsConfig.budget_change_on_same_configuration && (
            <div className="mip-ds-subcard">
              <h3 className="mip-ds-subcard-title">
                Thay đổi ngân sách trên cùng cấu hình (Budget Change Only)
              </h3>
              <dl className="mip-crm-dl">
                <div>
                  <dt>Spend TB lịch sử → Kịch bản</dt>
                  <dd className="mono">
                    {formatUsd(
                      budgetVsConfig.budget_change_on_same_configuration
                        .reference_historical_mean_spend
                    )}{" "}
                    → {formatUsd(budgetVsConfig.budget_change_on_same_configuration.scenario_spend)}{" "}
                    (Δ {formatUsd(budgetVsConfig.budget_change_on_same_configuration.spend_delta)})
                  </dd>
                </div>
                <div>
                  <dt>Δ Predicted ROAS (ML)</dt>
                  <dd className="mono">
                    {formatDecimal(
                      budgetVsConfig.budget_change_on_same_configuration.predicted_roas_delta,
                      4
                    )}
                    x
                  </dd>
                </div>
                <div>
                  <dt>Δ Predicted Conversions (ML)</dt>
                  <dd className="mono">
                    {formatDecimal(
                      budgetVsConfig.budget_change_on_same_configuration
                        .predicted_conversions_delta,
                      4
                    )}
                  </dd>
                </div>
              </dl>
              {budgetVsConfig.budget_change_on_same_configuration.interpretation && (
                <p className="mip-ds-note-text">
                  {budgetVsConfig.budget_change_on_same_configuration.interpretation}
                </p>
              )}
            </div>
          )}

          {budgetVsConfig.configuration_changes_at_same_spend.length > 0 && (
            <div className="mip-ds-subcard">
              <h3 className="mip-ds-subcard-title">
                Đổi đòn bẩy cấu hình tại cùng ngân sách (Retargeting / Creative)
              </h3>
              <ul className="mip-ml-list">
                {budgetVsConfig.configuration_changes_at_same_spend.map((ch, idx) => (
                  <li key={`${ch.lever}-${idx}`}>
                    <strong>{ch.lever}:</strong>{" "}
                    <span className="mono">
                      {ch.from_value} → {ch.to_value}
                    </span>
                    {ch.alternative_campaign_id ? ` (${ch.alternative_campaign_id})` : ""} · Δ
                    Pred ROAS:{" "}
                    <span className="mono">{formatDecimal(ch.predicted_roas_delta, 4)}x</span> · Δ
                    Pred Conv:{" "}
                    <span className="mono">{formatDecimal(ch.predicted_conversions_delta, 4)}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {actualVsSimulated && (
        <div className="mip-ds-subcard">
          <h3 className="mip-ds-subcard-title">
            So sánh trực tiếp Thực tế lịch sử vs Công thức vs Ước lượng ML (actual_vs_simulated_comparison)
          </h3>
          <dl className="mip-crm-dl">
            {actualVsSimulated.actual_historical_configuration_mean && (
              <div>
                <dt>Dữ liệu lịch sử thực tế (Doanh thu / ROAS TB tuần)</dt>
                <dd className="mono">
                  {formatUsd(
                    actualVsSimulated.actual_historical_configuration_mean.weekly_derived_revenue
                  )}{" "}
                  / {formatRoas(actualVsSimulated.actual_historical_configuration_mean.roas)} (N=
                  {actualVsSimulated.actual_historical_configuration_mean.observations_count ?? "—"}
                  )
                </dd>
              </div>
            )}
            {actualVsSimulated.simulated_formula_reference && (
              <div>
                <dt>Tính toán công thức (Doanh thu / Chênh lệch vs thực tế)</dt>
                <dd className="mono">
                  {formatUsd(actualVsSimulated.simulated_formula_reference.weekly_derived_revenue)}{" "}
                  (Δ{" "}
                  {formatUsd(
                    actualVsSimulated.simulated_formula_reference.revenue_delta_vs_actual_historical
                  )}
                  )
                </dd>
              </div>
            )}
            {actualVsSimulated.ml_model_estimation && (
              <div>
                <dt>Ước tính mô hình (Doanh thu / Δ ROAS / Δ Chuyển đổi)</dt>
                <dd className="mono">
                  {formatUsd(actualVsSimulated.ml_model_estimation.predicted_weekly_derived_revenue)}{" "}
                  (Δ ROAS{" "}
                  {formatDecimal(
                    actualVsSimulated.ml_model_estimation.roas_delta_vs_actual_historical,
                    2
                  )}
                  x, Δ Conv{" "}
                  {formatDecimal(
                    actualVsSimulated.ml_model_estimation.conversions_delta_vs_actual_historical,
                    2
                  )}
                  )
                </dd>
              </div>
            )}
          </dl>
        </div>
      )}

      {clarity && clarity.result_types.length > 0 && (
        <div className="mip-ds-subcard">
          <h3 className="mip-ds-subcard-title">Phân loại minh bạch (scenario_comparison_clarity)</h3>
          <ul className="mip-ml-list">
            {clarity.result_types.map((rt) => (
              <li key={rt.label}>
                <span className="mono">
                  <strong>{rt.label}</strong>
                </span>
                {rt.description ? `: ${rt.description}` : ""}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
};

export const WhatIfReliabilityDiagnosticsPanel: React.FC<{
  readonly diagnostics: PredictionReliabilityDiagnostics | null;
}> = ({ diagnostics }) => {
  if (!diagnostics) return null;

  return (
    <section
      className="mip-dash-panel"
      aria-label="Chẩn đoán độ tin cậy và khoảng cách phân phối huấn luyện"
    >
      <div className="mip-dash-panel-header">
        <div className="mip-dash-panel-heading">
          <div className="mip-dash-panel-title-row">
            <h2 className="mip-dash-panel-title">
              Chẩn đoán độ tin cậy & OOD (reliability_diagnostics)
            </h2>
            {diagnostics.reliability_status && (
              <Badge
                variant={
                  diagnostics.reliability_status === "SUFFICIENT_DATA" ? "success" : "warning"
                }
              >
                <span className="mono">{diagnostics.reliability_status}</span>
              </Badge>
            )}
            {diagnostics.triggered_reliability_flags.map((flag) => (
              <Badge key={flag} variant={flag === "SUFFICIENT_DATA" ? "success" : "warning"}>
                <span className="mono">{flag}</span>
              </Badge>
            ))}
          </div>
        </div>
      </div>

      <div className="mip-dash-grid-2">
        {diagnostics.spend_range_check && (
          <div className="mip-ds-subcard">
            <h3 className="mip-ds-subcard-title">Kiểm tra miền Spend & Audience Size</h3>
            <dl className="mip-crm-dl">
              <div>
                <dt>Spend Z-Score / Độ lệch vs TB cấu hình</dt>
                <dd className="mono">
                  z = {formatDecimal(diagnostics.spend_range_check.standardized_z_score, 4)} ·{" "}
                  {formatPercent(
                    diagnostics.spend_range_check.relative_deviation_from_config_mean_pct
                  )}
                </dd>
              </div>
              <div>
                <dt>Trong dải cấu hình / toàn cục (Spend)</dt>
                <dd className="mono">
                  Config:{" "}
                  {diagnostics.spend_range_check.is_within_config_range === null
                    ? "N/A"
                    : diagnostics.spend_range_check.is_within_config_range
                      ? "YES"
                      : "OUT"}{" "}
                  · Global:{" "}
                  {diagnostics.spend_range_check.is_within_global_range === null
                    ? "N/A"
                    : diagnostics.spend_range_check.is_within_global_range
                      ? "YES"
                      : "OUT"}
                </dd>
              </div>
              {diagnostics.audience_size_range_check && (
                <div>
                  <dt>Audience Size Z-Score</dt>
                  <dd className="mono">
                    {diagnostics.audience_size_range_check.input_value ?? "N/A"} (z ={" "}
                    {formatDecimal(diagnostics.audience_size_range_check.standardized_z_score, 4)})
                  </dd>
                </div>
              )}
            </dl>
          </div>
        )}

        {diagnostics.distance_from_training_distribution && (
          <div className="mip-ds-subcard">
            <h3 className="mip-ds-subcard-title">Khoảng cách phân phối huấn luyện (OOD)</h3>
            <dl className="mip-crm-dl">
              <div>
                <dt>Standardized Euclidean Distance</dt>
                <dd className="mono">
                  <strong>
                    {formatDecimal(
                      diagnostics.distance_from_training_distribution
                        .standardized_euclidean_distance,
                      4
                    )}
                  </strong>{" "}
                  (p95:{" "}
                  {formatDecimal(
                    diagnostics.distance_from_training_distribution
                      .training_95th_percentile_distance,
                    2
                  )}
                  , OOD &gt;{" "}
                  {formatDecimal(
                    diagnostics.distance_from_training_distribution.out_of_distribution_threshold,
                    1
                  )}
                  )
                </dd>
              </div>
              <div>
                <dt>Cảnh báo ngoài vùng dữ liệu lịch sử</dt>
                <dd className="mono">
                  {diagnostics.distance_from_training_distribution.is_out_of_distribution === null
                    ? "N/A"
                    : diagnostics.distance_from_training_distribution.is_out_of_distribution
                      ? "TRUE (OOD)"
                      : "FALSE"}
                </dd>
              </div>
            </dl>
          </div>
        )}
      </div>

      {diagnostics.prediction_interval_assessment?.justification && (
        <p className="mip-ds-note-text">
          <strong>Đánh giá khoảng dự báo (chưa cung cấp khoảng tin cậy):</strong>{" "}
          {diagnostics.prediction_interval_assessment.justification}
        </p>
      )}
    </section>
  );
};

const LocalTargetTable: React.FC<{ readonly target: TargetLocalExplanation }> = ({ target }) => {
  const columns = useMemo<readonly DataTableColumn<LocalFeatureContribution>[]>(
    () => [
      {
        key: "rank",
        header: "#",
        render: (row) => <span className="mono">{row.importance_rank_in_prediction ?? "—"}</span>,
      },
      {
        key: "feature",
        header: "Thuộc tính đầu vào",
        render: (row) => (
          <span>
            <strong>{row.input_feature}</strong> = <code className="mono">{row.input_value}</code>
          </span>
        ),
      },
      {
        key: "centered",
        header: "Đóng góp vs TB huấn luyện",
        align: "right",
        render: (row) => (
          <span className="mono">
            {row.centered_contribution_vs_training_mean !== null
              ? `${row.centered_contribution_vs_training_mean >= 0 ? "+" : ""}${row.centered_contribution_vs_training_mean.toFixed(4)}`
              : "N/A"}
          </span>
        ),
      },
      {
        key: "intercept",
        header: "Đóng góp từ Intercept",
        align: "right",
        render: (row) => (
          <span className="mono">
            {row.contribution_from_intercept !== null
              ? `${row.contribution_from_intercept >= 0 ? "+" : ""}${row.contribution_from_intercept.toFixed(4)}`
              : "N/A"}
          </span>
        ),
      },
      {
        key: "direction",
        header: "Hướng tác động",
        align: "right",
        render: (row) => (
          <Badge
            variant={
              row.impact_direction === "POSITIVE"
                ? "success"
                : row.impact_direction === "NEGATIVE"
                  ? "warning"
                  : "neutral"
            }
          >
            <span className="mono">{row.impact_direction ?? "NEUTRAL"}</span>
          </Badge>
        ),
      },
    ],
    []
  );

  return (
    <div className="stack-sm">
      <p className="mip-dash-panel-meta mono">
        Target: {target.prediction_target} · Estimator: {target.estimator_type ?? "Ridge"} ·
        Training Mean Baseline: {formatDecimal(target.training_mean_prediction_baseline, 4)} ·
        Rounded Prediction: {formatDecimal(target.rounded_prediction, 2)} · Additivity Verified:{" "}
        {target.additivity_verified === null ? "N/A" : target.additivity_verified ? "TRUE" : "FALSE"}
      </p>
      <DataTable
        columns={columns}
        rows={target.feature_contributions}
        getRowKey={(row) => `${target.prediction_target}-${row.input_feature}`}
        ariaLabel={`Đóng góp đặc trưng cục bộ cho ${target.prediction_target}`}
        emptyTitle="Không có chi tiết đóng góp đặc trưng"
        emptyDescription="Hệ thống chưa trả về bảng đóng góp từng yếu tố."
      />
    </div>
  );
};

export const WhatIfLocalExplanationPanel: React.FC<{
  readonly localExplanation: WhatIfLocalExplanation | null;
}> = ({ localExplanation }) => {
  if (!localExplanation) return null;
  const tabItems = [];
  if (localExplanation.targets.roas) {
    tabItems.push({
      id: "roas",
      label: "Local Explanation — ROAS",
      content: <LocalTargetTable target={localExplanation.targets.roas} />,
    });
  }
  if (localExplanation.targets.conversions) {
    tabItems.push({
      id: "conversions",
      label: "Local Explanation — Conversions",
      content: <LocalTargetTable target={localExplanation.targets.conversions} />,
    });
  }
  if (tabItems.length === 0) return null;

  return (
    <section
      className="mip-dash-panel"
      aria-label="Giải thích dự đoán cục bộ mô hình Ridge (local_explanation)"
    >
      <div className="mip-dash-panel-header">
        <div className="mip-dash-panel-heading">
          <div className="mip-dash-panel-title-row">
            <h2 className="mip-dash-panel-title">
              Giải thích dự đoán cục bộ (Model-Specific Local Explanation)
            </h2>
            {localExplanation.model_version && (
              <Badge variant="primary">
                <span className="mono">Ridge v{localExplanation.model_version}</span>
              </Badge>
            )}
            <Badge variant="neutral">Non-Causal Model Contribution</Badge>
          </div>
          <p className="mip-dash-panel-subtitle">
            Phân rã đóng góp tuyến tính chính xác trên pipeline Ridge đang active; phản ánh trọng số mô hình trên dữ liệu quan sát, không phải tác động nhân quả.
          </p>
        </div>
      </div>

      <Tabs ariaLabel="Đóng góp đặc trưng theo mục tiêu dự đoán" items={tabItems} />
    </section>
  );
};

// Reusable Deterministic Decision Engine Result Renderer

export const DecisionEngineResultView: React.FC<{
  readonly result: DecisionEngineResult;
  readonly heading?: string;
}> = ({ result, heading = "Kết quả đánh giá phương án" }) => {
  const ruleColumns = useMemo<readonly DataTableColumn<DecisionMatchedRule>[]>(
    () => [
      {
        key: "rule_id",
        header: "Mã quy tắc",
        render: (row) => <span className="mono">{row.rule_id}</span>,
      },
      {
        key: "name",
        header: "Tên quy tắc kiểm tra",
        render: (row) => row.name,
      },
      {
        key: "outcome",
        header: "Phân loại",
        align: "right",
        render: (row) => <DecisionStatusBadge status={row.outcome} />,
      },
    ],
    []
  );

  return (
    <section className="mip-dash-panel" aria-label={heading}>
      <div className="mip-dash-panel-header">
        <div className="mip-dash-panel-heading">
          <div className="mip-dash-panel-title-row">
            <h2 className="mip-dash-panel-title">{heading}</h2>
            <DecisionStatusBadge status={result.status} />
            <Badge variant="neutral">
              <span className="mono">Phiên bản {result.rule_set_version}</span>
            </Badge>
          </div>
        </div>
      </div>

      {result.supporting_metrics && (
        <div className="mip-dash-kpi-grid-4">
          <KpiCard label="Spend tuần" value={formatUsd(result.supporting_metrics.spend)} />
          <KpiCard
            label="Predicted ROAS"
            value={formatRoas(result.supporting_metrics.predicted_roas)}
            helperText={
              result.supporting_metrics.historical_blended_roas !== null
                ? `Lịch sử: ${formatRoas(result.supporting_metrics.historical_blended_roas)}`
                : undefined
            }
          />
          <KpiCard
            label="Predicted Conversions"
            value={formatDecimal(result.supporting_metrics.predicted_conversions)}
          />
          <KpiCard
            label="Derived Revenue / CPA"
            value={formatUsd(result.supporting_metrics.derived_revenue)}
            helperText={`CPA: ${formatUsd(result.supporting_metrics.derived_cpa)}`}
          />
        </div>
      )}

      <BreakEvenAnalysisCard analysis={result.break_even_analysis} />

      {result.warnings.length > 0 && (
        <InlineFeedback
          variant="warning"
          title={`Cảnh báo từ hệ thống quy tắc (${result.warnings.length})`}
          message={result.warnings.join(" • ")}
        />
      )}

      <DataTable
        columns={ruleColumns}
        rows={result.matched_rules}
        getRowKey={(row) => `${row.rule_id}-${row.outcome}`}
        ariaLabel="Các quy tắc nghiệp vụ đã kích hoạt"
        emptyTitle="Không có quy tắc kích hoạt nào trong phản hồi"
        emptyDescription="Không có quy tắc nào được trả về cho phương án này."
      />

      <div className="mip-dash-grid-2">
        <div className="mip-ds-subcard">
          <h3 className="mip-ds-subcard-title">Lý do phân loại (Reasons)</h3>
          {result.reasons.length > 0 ? (
            <ul className="mip-ml-list">
              {result.reasons.map((item, idx) => (
                <li key={idx}>{item}</li>
              ))}
            </ul>
          ) : (
            <p className="mip-ds-note-text">Không có lý do chi tiết.</p>
          )}
        </div>

        <div className="mip-ds-subcard">
          <h3 className="mip-ds-subcard-title">Hành động khuyến nghị (Recommended Actions)</h3>
          {result.recommended_actions.length > 0 ? (
            <ul className="mip-ml-list">
              {result.recommended_actions.map((item, idx) => (
                <li key={idx}>{item}</li>
              ))}
            </ul>
          ) : (
            <p className="mip-ds-note-text">Không có hành động khuyến nghị.</p>
          )}
        </div>
      </div>

      {result.decision_reliability &&
        result.decision_reliability.when_recommendation_is_reference_only.length > 0 && (
          <div className="mip-ds-subcard">
            <h3 className="mip-ds-subcard-title">
              Ranh giới độ tin cậy (Reference Advisory Conditions)
            </h3>
            <ul className="mip-ml-list">
              {result.decision_reliability.when_recommendation_is_reference_only.map((item, idx) => (
                <li key={idx}>{item}</li>
              ))}
            </ul>
          </div>
        )}

      {result.supporting_data_source && (
        <p className="mip-dash-footnote mono">
          Nguồn dữ liệu: {result.supporting_data_source.source ?? "N/A"} · Dataset{" "}
          {result.supporting_data_source.dataset_version ?? "N/A"} ·{" "}
          {result.supporting_data_source.total_campaigns ?? "N/A"} cấu hình /{" "}
          {result.supporting_data_source.total_observations ?? "N/A"} quan sát
          {result.supporting_data_source.period_start && result.supporting_data_source.period_end
            ? ` (${result.supporting_data_source.period_start} → ${result.supporting_data_source.period_end})`
            : ""}
          .
        </p>
      )}
    </section>
  );
};
