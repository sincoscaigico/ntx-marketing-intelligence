import React, { useEffect, useMemo, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import {
  AccessDeniedState,
  InlineFeedback,
  SkeletonBlock,
} from "../../../components/internal";
import { PageHeader } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import {
  decisionSupportService,
  parseOptionalNumberInput,
  parseRequiredNumberInput,
  validateDecisionEvaluationRequest,
} from "../../../services/decisionSupportService";
import {
  DECISION_AUDIENCES,
  DECISION_CREATIVES,
  DECISION_FUNNELS,
  DECISION_RETARGETING,
  type DecisionAudience,
  type DecisionCreative,
  type DecisionEngineResult,
  type DecisionEvaluationRequest,
  type DecisionFunnel,
  type DecisionRetargeting,
} from "../../../types/decisionSupport";
import {
  beginPostResultRequest,
  clearSubmittingIfStillPending,
  createInitialPostResultState,
  DecisionEngineResultView,
  DecisionSupportErrorBanner,
  GovernanceDisclaimerBox,
  invalidatePostResultOnEdit,
  isActivePostRequest,
  mapDecisionSupportError,
  resolvePostResultError,
  resolvePostResultSuccess,
  type PostResultState,
} from "../components/DecisionSupportShared";
import { getDecisionSupportCapabilities } from "../decisionSupportAccess";

interface EvaluateHandoffState {
  readonly funnel?: DecisionFunnel;
  readonly retargeting?: DecisionRetargeting;
  readonly audience?: DecisionAudience;
  readonly creative?: DecisionCreative;
  readonly spend?: string;
  readonly predictedRoas?: string;
  readonly predictedConversions?: string;
  readonly historicalRoas?: string;
  readonly grossMargin?: string;
  readonly customBreakEven?: string;
}

interface EvaluatePreset {
  readonly id: string;
  readonly label: string;
  readonly funnel: DecisionFunnel;
  readonly retargeting: DecisionRetargeting;
  readonly audience: DecisionAudience;
  readonly creative: DecisionCreative;
  readonly spend: string;
  readonly predictedRoas: string;
  readonly predictedConversions: string;
  readonly grossMargin: string;
}

const EVALUATE_PRESETS: readonly EvaluatePreset[] = [
  {
    id: "strong",
    label: "Hiệu quả tốt (ROAS 3.2x)",
    funnel: "BOFU",
    retargeting: "Dynamic",
    audience: "Custom",
    creative: "High",
    spend: "300",
    predictedRoas: "3.2",
    predictedConversions: "16",
    grossMargin: "45",
  },
  {
    id: "moderate",
    label: "Cần theo dõi (ROAS 1.9x)",
    funnel: "MOFU",
    retargeting: "Standard",
    audience: "Lookalike_1%",
    creative: "Low",
    spend: "260",
    predictedRoas: "1.9",
    predictedConversions: "8",
    grossMargin: "45",
  },
  {
    id: "overbudget",
    label: "Vượt biên ngân sách ($550)",
    funnel: "TOFU",
    retargeting: "Standard",
    audience: "Lookalike_5%",
    creative: "Low",
    spend: "550",
    predictedRoas: "1.3",
    predictedConversions: "6",
    grossMargin: "40",
  },
];

const FUNNEL_VI: Readonly<Record<DecisionFunnel, string>> = {
  TOFU: "Đầu phễu · Nhận diện",
  MOFU: "Giữa phễu · Cân nhắc",
  BOFU: "Cuối phễu · Chốt đơn",
};

const RETARGETING_VI: Readonly<Record<DecisionRetargeting, string>> = {
  Standard: "Mẫu cố định (Chuẩn)",
  Dynamic: "Động (SP vừa xem)",
};

const AUDIENCE_VI: Readonly<Record<DecisionAudience, string>> = {
  Custom: "Khách quen (Custom)",
  "Lookalike_1%": "Tương tự 1% (Gần)",
  "Lookalike_5%": "Mở rộng 5% (Rộng)",
};

const CREATIVE_VI: Readonly<Record<DecisionCreative, string>> = {
  Low: "Nội dung chung (Thấp)",
  High: "Nội dung riêng (Cao)",
};

export const DecisionEvaluatePage: React.FC = () => {
  const { user } = useAuth();
  const location = useLocation();
  const handoff = (location.state as EvaluateHandoffState | null) ?? null;
  const caps = useMemo(() => getDecisionSupportCapabilities(user), [user]);

  const [funnel, setFunnel] = useState<DecisionFunnel>(handoff?.funnel ?? "BOFU");
  const [retargeting, setRetargeting] = useState<DecisionRetargeting>(handoff?.retargeting ?? "Dynamic");
  const [audience, setAudience] = useState<DecisionAudience>(handoff?.audience ?? "Custom");
  const [creative, setCreative] = useState<DecisionCreative>(handoff?.creative ?? "High");
  const [spendStr, setSpendStr] = useState(handoff?.spend ?? "300");
  const [predictedRoasStr, setPredictedRoasStr] = useState(handoff?.predictedRoas ?? "3.2");
  const [predictedConvStr, setPredictedConvStr] = useState(handoff?.predictedConversions ?? "16");
  const [histRoasStr, setHistRoasStr] = useState(handoff?.historicalRoas ?? "");
  const [spendMinStr, setSpendMinStr] = useState("");
  const [spendMaxStr, setSpendMaxStr] = useState("");
  const [grossMarginStr, setGrossMarginStr] = useState(handoff?.grossMargin ?? "45");
  const [customBeStr, setCustomBeStr] = useState(handoff?.customBreakEven ?? "");

  const [validationError, setValidationError] = useState<string | null>(null);
  const [postState, setPostState] = useState<PostResultState<DecisionEngineResult>>(() =>
    createInitialPostResultState<DecisionEngineResult>()
  );
  const abortRef = useRef<AbortController | null>(null);
  const editEpochRef = useRef(0);

  useEffect(() => {
    return () => {
      const pending = abortRef.current;
      abortRef.current = null;
      pending?.abort();
    };
  }, []);

  const markInputsEdited = () => {
    editEpochRef.current += 1;
    const pending = abortRef.current;
    abortRef.current = null;
    pending?.abort();
    setValidationError(null);
    setPostState((prev) => invalidatePostResultOnEdit(prev));
  };

  if (!caps.canEvaluateDecision) {
    return (
      <AccessDeniedState
        moduleLabel="Đánh giá phương án"
        roleCode={user?.role_code ?? null}
        backHref="/internal/dashboard"
        backLabel="Quay về Dashboard"
      />
    );
  }

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setValidationError(null);

    const payload: DecisionEvaluationRequest = {
      funnel,
      retargeting,
      audience,
      creative,
      spend: parseRequiredNumberInput(spendStr),
      predicted_roas: parseRequiredNumberInput(predictedRoasStr),
      predicted_conversions: parseRequiredNumberInput(predictedConvStr),
      historical_blended_roas: parseOptionalNumberInput(histRoasStr),
      spend_min_observed: parseOptionalNumberInput(spendMinStr),
      spend_max_observed: parseOptionalNumberInput(spendMaxStr),
      gross_margin_pct: parseOptionalNumberInput(grossMarginStr),
      custom_break_even_roas: parseOptionalNumberInput(customBeStr),
    };

    const clientErr = validateDecisionEvaluationRequest(payload);
    if (clientErr) {
      setValidationError(clientErr);
      return;
    }

    const previousController = abortRef.current;
    const controller = new AbortController();
    abortRef.current = controller;
    previousController?.abort();
    const requestEpoch = editEpochRef.current;

    setPostState(beginPostResultRequest<DecisionEngineResult>());
    try {
      const response = await decisionSupportService.evaluateDecision(payload, controller.signal);
      if (
        !isActivePostRequest(abortRef.current, controller, editEpochRef.current, requestEpoch)
      ) {
        return;
      }
      setPostState(resolvePostResultSuccess(response.data));
    } catch (err: unknown) {
      if (
        !isActivePostRequest(abortRef.current, controller, editEpochRef.current, requestEpoch)
      ) {
        return;
      }
      setPostState(
        resolvePostResultError(
          mapDecisionSupportError(err, "Không thể chạy đánh giá phương án.")
        )
      );
    } finally {
      if (abortRef.current === controller) {
        abortRef.current = null;
        if (editEpochRef.current === requestEpoch && !controller.signal.aborted) {
          setPostState(clearSubmittingIfStillPending);
        }
      }
    }
  };

  const { result, isSubmitting, apiError, invalidatedByEdit } = postState;

  const applyPreset = (preset: EvaluatePreset) => {
    setFunnel(preset.funnel);
    setRetargeting(preset.retargeting);
    setAudience(preset.audience);
    setCreative(preset.creative);
    setSpendStr(preset.spend);
    setPredictedRoasStr(preset.predictedRoas);
    setPredictedConvStr(preset.predictedConversions);
    setGrossMarginStr(preset.grossMargin);
    setCustomBeStr("");
    markInputsEdited();
  };

  return (
    <div className="stack-md">
      <PageHeader
        title="Đánh giá phương án quyết định"
        subtitle="Kiểm định phương án chiến dịch qua bộ quy tắc hiệu quả & điểm hòa vốn để nhận khuyến nghị hành động (Mở rộng / Duy trì / Điều chỉnh / Tạm dừng)."
      />

      <GovernanceDisclaimerBox compact />

      <div className="ntx-wb-layout">
        <form className="ntx-wb-controls" onSubmit={handleSubmit} noValidate>
          <div className="ntx-wb-controls-head">
            <h2 className="ntx-wb-controls-title">Thông số phương án</h2>
            <p className="ntx-wb-controls-sub">
              {handoff
                ? "Đã tự động điền số liệu từ màn Mô phỏng kịch bản"
                : "Chọn nhanh mẫu phương án hoặc nhập chỉ số dự kiến"}
            </p>
          </div>

          <div className="ntx-wb-presets">
            <span className="ntx-wb-presets-label">Phương án mẫu 1-click</span>
            <div className="ntx-wb-preset-row">
              {EVALUATE_PRESETS.map((preset) => (
                <button
                  key={preset.id}
                  type="button"
                  className={`ntx-wb-preset-btn ${
                    spendStr === preset.spend &&
                    predictedRoasStr === preset.predictedRoas &&
                    funnel === preset.funnel
                      ? "active"
                      : ""
                  }`}
                  onClick={() => applyPreset(preset)}
                  disabled={isSubmitting}
                >
                  {preset.label}
                </button>
              ))}
            </div>
          </div>

          <div className="ntx-wb-grid-2">
            <label htmlFor="ds-eval-funnel" className="mip-crm-form-field">
              <span className="mip-crm-form-label">Tầng phễu</span>
              <select
                id="ds-eval-funnel"
                name="funnel"
                className="form-input mip-crm-select-compact"
                value={funnel}
                onChange={(e) => {
                  setFunnel(e.target.value as DecisionFunnel);
                  markInputsEdited();
                }}
              >
                {DECISION_FUNNELS.map((o) => (
                  <option key={o} value={o}>
                    {FUNNEL_VI[o] ?? o}
                  </option>
                ))}
              </select>
            </label>

            <label htmlFor="ds-eval-retargeting" className="mip-crm-form-field">
              <span className="mip-crm-form-label">Nhắm lại</span>
              <select
                id="ds-eval-retargeting"
                name="retargeting"
                className="form-input mip-crm-select-compact"
                value={retargeting}
                onChange={(e) => {
                  setRetargeting(e.target.value as DecisionRetargeting);
                  markInputsEdited();
                }}
              >
                {DECISION_RETARGETING.map((o) => (
                  <option key={o} value={o}>
                    {RETARGETING_VI[o] ?? o}
                  </option>
                ))}
              </select>
            </label>

            <label htmlFor="ds-eval-audience" className="mip-crm-form-field">
              <span className="mip-crm-form-label">Tệp đối tượng</span>
              <select
                id="ds-eval-audience"
                name="audience"
                className="form-input mip-crm-select-compact"
                value={audience}
                onChange={(e) => {
                  setAudience(e.target.value as DecisionAudience);
                  markInputsEdited();
                }}
              >
                {DECISION_AUDIENCES.map((o) => (
                  <option key={o} value={o}>
                    {AUDIENCE_VI[o] ?? o}
                  </option>
                ))}
              </select>
            </label>

            <label htmlFor="ds-eval-creative" className="mip-crm-form-field">
              <span className="mip-crm-form-label">Cá nhân hóa</span>
              <select
                id="ds-eval-creative"
                name="creative"
                className="form-input mip-crm-select-compact"
                value={creative}
                onChange={(e) => {
                  setCreative(e.target.value as DecisionCreative);
                  markInputsEdited();
                }}
              >
                {DECISION_CREATIVES.map((o) => (
                  <option key={o} value={o}>
                    {CREATIVE_VI[o] ?? o}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="ntx-wb-grid-2">
            <label htmlFor="ds-eval-spend" className="mip-crm-form-field">
              <span className="mip-crm-form-label">Ngân sách tuần ($) *</span>
              <input
                id="ds-eval-spend"
                name="spend"
                type="number"
                step="any"
                min="0.01"
                className="form-input mip-crm-input-compact mono"
                value={spendStr}
                onChange={(e) => {
                  setSpendStr(e.target.value);
                  markInputsEdited();
                }}
                required
              />
            </label>

            <label htmlFor="ds-eval-gross-margin" className="mip-crm-form-field">
              <span className="mip-crm-form-label">Biên LN gộp (%)</span>
              <input
                id="ds-eval-gross-margin"
                name="gross_margin_pct"
                type="number"
                step="any"
                min="0.01"
                max="100"
                className="form-input mip-crm-input-compact mono"
                value={grossMarginStr}
                onChange={(e) => {
                  setGrossMarginStr(e.target.value);
                  markInputsEdited();
                }}
                placeholder="VD: 45"
              />
            </label>

            <label htmlFor="ds-eval-predicted-roas" className="mip-crm-form-field">
              <span className="mip-crm-form-label">ROAS dự kiến *</span>
              <input
                id="ds-eval-predicted-roas"
                name="predicted_roas"
                type="number"
                step="any"
                min="0"
                className="form-input mip-crm-input-compact mono"
                value={predictedRoasStr}
                onChange={(e) => {
                  setPredictedRoasStr(e.target.value);
                  markInputsEdited();
                }}
                placeholder="VD: 3.2"
                required
              />
            </label>

            <label htmlFor="ds-eval-predicted-conv" className="mip-crm-form-field">
              <span className="mip-crm-form-label">Chuyển đổi dự kiến *</span>
              <input
                id="ds-eval-predicted-conv"
                name="predicted_conversions"
                type="number"
                step="any"
                min="0"
                className="form-input mip-crm-input-compact mono"
                value={predictedConvStr}
                onChange={(e) => {
                  setPredictedConvStr(e.target.value);
                  markInputsEdited();
                }}
                placeholder="VD: 16"
                required
              />
            </label>
          </div>

          <details className="ntx-wb-advanced">
            <summary>Tùy chọn nâng cao (Biên đối chiếu lịch sử &amp; Hòa vốn)</summary>
            <div className="ntx-wb-advanced-body">
              <label htmlFor="ds-eval-hist-roas" className="mip-crm-form-field">
                <span className="mip-crm-form-label">ROAS lịch sử đối chiếu (tùy chọn)</span>
                <input
                  id="ds-eval-hist-roas"
                  name="historical_blended_roas"
                  type="number"
                  step="any"
                  min="0"
                  className="form-input mip-crm-input-compact mono"
                  value={histRoasStr}
                  onChange={(e) => {
                    setHistRoasStr(e.target.value);
                    markInputsEdited();
                  }}
                  placeholder="VD: 2.45"
                />
              </label>

              <label htmlFor="ds-eval-custom-be" className="mip-crm-form-field">
                <span className="mip-crm-form-label">ROAS hòa vốn mục tiêu (ghi đè biên LN)</span>
                <input
                  id="ds-eval-custom-be"
                  name="custom_break_even_roas"
                  type="number"
                  step="any"
                  min="0.01"
                  className="form-input mip-crm-input-compact mono"
                  value={customBeStr}
                  onChange={(e) => {
                    setCustomBeStr(e.target.value);
                    markInputsEdited();
                  }}
                  placeholder="VD: 2.2"
                />
              </label>

              <div className="ntx-wb-grid-2">
                <label htmlFor="ds-eval-spend-min" className="mip-crm-form-field">
                  <span className="mip-crm-form-label">Chi tiêu Min lịch sử</span>
                  <input
                    id="ds-eval-spend-min"
                    name="spend_min_observed"
                    type="number"
                    step="any"
                    min="0.01"
                    className="form-input mip-crm-input-compact mono"
                    value={spendMinStr}
                    onChange={(e) => {
                      setSpendMinStr(e.target.value);
                      markInputsEdited();
                    }}
                    placeholder="Mặc định dataset"
                  />
                </label>

                <label htmlFor="ds-eval-spend-max" className="mip-crm-form-field">
                  <span className="mip-crm-form-label">Chi tiêu Max lịch sử</span>
                  <input
                    id="ds-eval-spend-max"
                    name="spend_max_observed"
                    type="number"
                    step="any"
                    min="0.01"
                    className="form-input mip-crm-input-compact mono"
                    value={spendMaxStr}
                    onChange={(e) => {
                      setSpendMaxStr(e.target.value);
                      markInputsEdited();
                    }}
                    placeholder="Mặc định dataset"
                  />
                </label>
              </div>
            </div>
          </details>

          {validationError && (
            <InlineFeedback variant="warning" title="Kiểm tra dữ liệu đầu vào" message={validationError} />
          )}

          {apiError && <DecisionSupportErrorBanner error={apiError} />}

          <button type="submit" className="btn btn-primary ntx-wb-submit-btn" disabled={isSubmitting}>
            {isSubmitting ? "Đang đánh giá phương án..." : "Chạy đánh giá phương án"}
          </button>
        </form>

        <div className="ntx-wb-output">
          {invalidatedByEdit && !result && !isSubmitting && !apiError && (
            <InlineFeedback
              variant="info"
              title="Thông số phương án vừa thay đổi"
              message="Nhấn 'Chạy đánh giá phương án' ở cột trái để cập nhật kết quả đánh giá."
            />
          )}

          {isSubmitting && (
            <div className="stack-md" role="status" aria-busy="true">
              <SkeletonBlock height="220px" />
            </div>
          )}

          {!isSubmitting && !result && !invalidatedByEdit && (
            <div className="ntx-wb-empty">
              <h3 className="ntx-wb-empty-title">Kiểm định mức độ khả thi trước khi duyệt ngân sách</h3>
              <p className="ntx-wb-empty-copy">
                Chọn một phương án mẫu bên trái (hoặc chuyển trực tiếp số liệu từ màn{" "}
                <strong>Mô phỏng kịch bản</strong>) rồi nhấn <strong>Chạy đánh giá phương án</strong> để xem xếp loại khuyến nghị, quy tắc kích hoạt và đánh giá điểm hòa vốn.
              </p>
            </div>
          )}

          {!isSubmitting && result && <DecisionEngineResultView result={result} />}
        </div>
      </div>
    </div>
  );
};

export default DecisionEvaluatePage;
