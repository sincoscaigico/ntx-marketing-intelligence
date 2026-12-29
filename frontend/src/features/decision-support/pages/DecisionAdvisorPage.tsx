import React, { useEffect, useMemo, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import {
  AccessDeniedState,
  InlineFeedback,
  SkeletonBlock,
  Tabs,
} from "../../../components/internal";
import { PageHeader } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import {
  decisionSupportService,
  parseOptionalNumberInput,
  parseRequiredNumberInput,
  validateDecisionExplanationRequest,
} from "../../../services/decisionSupportService";
import {
  DECISION_AUDIENCES,
  DECISION_CREATIVES,
  DECISION_FUNNELS,
  DECISION_RETARGETING,
  ROAS_ASSUMPTION_MODES,
  type DecisionAudience,
  type DecisionCreative,
  type DecisionExplanationRequest,
  type DecisionExplanationResponse,
  type DecisionFunnel,
  type DecisionRetargeting,
  type RoasAssumptionMode,
} from "../../../types/decisionSupport";
import {
  beginPostResultRequest,
  clearSubmittingIfStillPending,
  createInitialPostResultState,
  DecisionEngineResultView,
  DecisionStatusBadge,
  DecisionSupportErrorBanner,
  GeminiStatusBadge,
  GovernanceDisclaimerBox,
  invalidatePostResultOnEdit,
  isActivePostRequest,
  mapDecisionSupportError,
  resolvePostResultError,
  resolvePostResultSuccess,
  ThreeEvidenceComparisonGrid,
  WhatIfComparisonBlocksPanel,
  WhatIfLocalExplanationPanel,
  WhatIfReliabilityDiagnosticsPanel,
  type PostResultState,
} from "../components/DecisionSupportShared";
import { getDecisionSupportCapabilities } from "../decisionSupportAccess";

interface AdvisorHandoffState {
  readonly scenarioName?: string;
  readonly funnel?: DecisionFunnel;
  readonly retargeting?: DecisionRetargeting;
  readonly audience?: DecisionAudience;
  readonly creative?: DecisionCreative;
  readonly spend?: string;
  readonly grossMargin?: string;
  readonly customBreakEven?: string;
}

const SUGGESTED_QUESTIONS: readonly { readonly label: string; readonly prompt: string }[] = [
  {
    label: "Lý do xếp loại & rủi ro",
    prompt: "Vì sao kịch bản này được xếp loại như vậy và cần chú ý rủi ro gì?",
  },
  {
    label: "Yếu tố nên tối ưu trước",
    prompt: "Nên tối ưu yếu tố cấu hình nào trước khi tăng thêm ngân sách?",
  },
  {
    label: "Kiểm tra ngưỡng bão hòa",
    prompt: "Mức chi tiêu tuần này có gần ngưỡng bão hòa hay ngoại suy không?",
  },
];

const ADVISOR_FUNNEL_LABELS: Readonly<Record<DecisionFunnel, string>> = {
  TOFU: "Đầu phễu · Nhận diện",
  MOFU: "Giữa phễu · Cân nhắc",
  BOFU: "Cuối phễu · Chốt đơn",
};

const ADVISOR_RETARGETING_LABELS: Readonly<Record<DecisionRetargeting, string>> = {
  Standard: "Mẫu cố định (Chuẩn)",
  Dynamic: "Động (SP vừa xem)",
};

const ADVISOR_AUDIENCE_LABELS: Readonly<Record<DecisionAudience, string>> = {
  Custom: "Khách quen (Custom)",
  "Lookalike_1%": "Tương tự 1% (Gần)",
  "Lookalike_5%": "Mở rộng 5% (Rộng)",
};

const ADVISOR_CREATIVE_LABELS: Readonly<Record<DecisionCreative, string>> = {
  Low: "Nội dung chung (Thấp)",
  High: "Nội dung riêng (Cao)",
};

export const DecisionAdvisorPage: React.FC = () => {
  const { user } = useAuth();
  const location = useLocation();
  const handoff = (location.state as AdvisorHandoffState | null) ?? null;
  const caps = useMemo(() => getDecisionSupportCapabilities(user), [user]);

  const [scenarioName, setScenarioName] = useState(handoff?.scenarioName ?? "Kịch bản tối ưu tuần");
  const [funnel, setFunnel] = useState<DecisionFunnel>(handoff?.funnel ?? "MOFU");
  const [retargeting, setRetargeting] = useState<DecisionRetargeting>(handoff?.retargeting ?? "Dynamic");
  const [audience, setAudience] = useState<DecisionAudience>(handoff?.audience ?? "Custom");
  const [creative, setCreative] = useState<DecisionCreative>(handoff?.creative ?? "High");
  const [spendStr, setSpendStr] = useState(handoff?.spend ?? "300");
  const [roasMode, setRoasMode] = useState<RoasAssumptionMode>("historical_config_blended");
  const [customRoasStr, setCustomRoasStr] = useState("");
  const [grossMarginStr, setGrossMarginStr] = useState(handoff?.grossMargin ?? "");
  const [customBeStr, setCustomBeStr] = useState(handoff?.customBreakEven ?? "");
  const [userQuestion, setUserQuestion] = useState("");

  const [validationError, setValidationError] = useState<string | null>(null);
  const [postState, setPostState] = useState<PostResultState<DecisionExplanationResponse>>(() =>
    createInitialPostResultState<DecisionExplanationResponse>()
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

  if (!caps.canExplainDecision) {
    return (
      <AccessDeniedState
        moduleLabel="Decision Advisor Explanation"
        roleCode={user?.role_code ?? null}
        backHref="/internal/dashboard"
        backLabel="Quay về Dashboard"
      />
    );
  }

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setValidationError(null);

    const payload: DecisionExplanationRequest = {
      scenario_request: {
        scenario_name: scenarioName.trim() || "Advisor Scenario A",
        funnel,
        retargeting,
        audience,
        creative,
        spend: parseRequiredNumberInput(spendStr),
        roas_assumption_mode: roasMode,
        custom_roas_assumption:
          roasMode === "custom_roas" ? parseRequiredNumberInput(customRoasStr) : null,
        prediction_mode: "configuration_estimate",
        gross_margin_pct: parseOptionalNumberInput(grossMarginStr),
        custom_break_even_roas: parseOptionalNumberInput(customBeStr),
      },
      user_question: userQuestion.trim() ? userQuestion.trim() : null,
    };

    const clientErr = validateDecisionExplanationRequest(payload);
    if (clientErr) {
      setValidationError(clientErr);
      return;
    }

    const previousController = abortRef.current;
    const controller = new AbortController();
    abortRef.current = controller;
    previousController?.abort();
    const requestEpoch = editEpochRef.current;

    setPostState(beginPostResultRequest<DecisionExplanationResponse>());
    try {
      const response = await decisionSupportService.explainDecision(payload, controller.signal);
      if (
        !isActivePostRequest(abortRef.current, controller, editEpochRef.current, requestEpoch)
      ) {
        return;
      }
      setPostState(resolvePostResultSuccess(response));
    } catch (err: unknown) {
      if (
        !isActivePostRequest(abortRef.current, controller, editEpochRef.current, requestEpoch)
      ) {
        return;
      }
      setPostState(
        resolvePostResultError(
          mapDecisionSupportError(err, "Không thể tạo giải thích từ Decision Advisor.")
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

  const numericSpend = Number(spendStr);
  const sliderSpendValue = Number.isFinite(numericSpend)
    ? Math.min(600, Math.max(50, numericSpend))
    : 300;

  return (
    <div className="stack-md">
      <PageHeader
        title="Gợi ý & diễn giải quyết định"
        subtitle="Tạo bản tóm tắt điều hành gồm lý do xếp loại, hành động đề xuất và rủi ro cần lưu ý cho kịch bản chiến dịch đang cân nhắc."
      />

      <GovernanceDisclaimerBox compact />

      <div className="ntx-wb-layout">
        <form className="ntx-wb-controls" onSubmit={handleSubmit} noValidate>
          <div className="ntx-wb-controls-head">
            <h2 className="ntx-wb-controls-title">Kịch bản cần tư vấn</h2>
            <p className="ntx-wb-controls-sub">
              {handoff
                ? "Đã tự động điền thông số từ màn Mô phỏng kịch bản"
                : "Chọn cấu hình chiến dịch và câu hỏi trọng tâm"}
            </p>
          </div>

          <label htmlFor="ds-advisor-scenario-name" className="mip-crm-form-field">
            <span className="mip-crm-form-label">Tên kịch bản</span>
            <input
              id="ds-advisor-scenario-name"
              name="scenario_name"
              type="text"
              className="form-input mip-crm-input-compact"
              value={scenarioName}
              onChange={(e) => {
                setScenarioName(e.target.value);
                markInputsEdited();
              }}
            />
          </label>

          <div className="ntx-wb-grid-2">
            <label htmlFor="ds-advisor-funnel" className="mip-crm-form-field">
              <span className="mip-crm-form-label">Tầng phễu</span>
              <select
                id="ds-advisor-funnel"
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
                    {ADVISOR_FUNNEL_LABELS[o]}
                  </option>
                ))}
              </select>
            </label>

            <label htmlFor="ds-advisor-retargeting" className="mip-crm-form-field">
              <span className="mip-crm-form-label">Nhắm lại</span>
              <select
                id="ds-advisor-retargeting"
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
                    {ADVISOR_RETARGETING_LABELS[o]}
                  </option>
                ))}
              </select>
            </label>

            <label htmlFor="ds-advisor-audience" className="mip-crm-form-field">
              <span className="mip-crm-form-label">Tệp đối tượng</span>
              <select
                id="ds-advisor-audience"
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
                    {ADVISOR_AUDIENCE_LABELS[o]}
                  </option>
                ))}
              </select>
            </label>

            <label htmlFor="ds-advisor-creative" className="mip-crm-form-field">
              <span className="mip-crm-form-label">Cá nhân hóa</span>
              <select
                id="ds-advisor-creative"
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
                    {ADVISOR_CREATIVE_LABELS[o]}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="ntx-wb-slider-block">
            <div className="ntx-wb-slider-top">
              <label htmlFor="ds-advisor-spend" className="mip-crm-form-label">
                Ngân sách tuần (USD) *
              </label>
              <span className="mip-crm-form-hint mono">Lịch sử: $82 – $446</span>
            </div>
            <input
              type="range"
              min="50"
              max="600"
              step="5"
              aria-label="Thanh trượt ngân sách cần tư vấn"
              className="ntx-wb-range-input"
              value={sliderSpendValue}
              onChange={(e) => {
                setSpendStr(e.target.value);
                markInputsEdited();
              }}
              disabled={isSubmitting}
            />
            <input
              id="ds-advisor-spend"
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
          </div>

          <div className="ntx-wb-presets">
            <span className="ntx-wb-presets-label">Câu hỏi gợi ý nhanh</span>
            <div className="ntx-wb-preset-row">
              {SUGGESTED_QUESTIONS.map((item, i) => (
                <button
                  key={i}
                  type="button"
                  className={`ntx-wb-preset-btn ${userQuestion === item.prompt ? "active" : ""}`}
                  onClick={() => {
                    setUserQuestion(item.prompt);
                    markInputsEdited();
                  }}
                  disabled={isSubmitting}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>

          <label htmlFor="ds-advisor-user-question" className="mip-crm-form-field">
            <div className="mip-crm-section-toolbar">
              <span className="mip-crm-form-label">Câu hỏi cụ thể (tùy chọn)</span>
              <span className="mip-crm-form-hint mono">{userQuestion.length} / 500</span>
            </div>
            <textarea
              id="ds-advisor-user-question"
              name="user_question"
              className="form-input"
              rows={3}
              maxLength={500}
              value={userQuestion}
              onChange={(e) => {
                setUserQuestion(e.target.value);
                markInputsEdited();
              }}
              placeholder="Đặt câu hỏi về rủi ro, điểm mạnh hoặc hướng điều chỉnh kịch bản..."
            />
          </label>

          <details className="ntx-wb-advanced">
            <summary>Tùy chọn nâng cao (Điểm hòa vốn, Nguồn ROAS)</summary>
            <div className="ntx-wb-advanced-body">
              <label htmlFor="ds-advisor-gross-margin" className="mip-crm-form-field">
                <span className="mip-crm-form-label">Biên lợi nhuận gộp (%)</span>
                <input
                  id="ds-advisor-gross-margin"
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

              <label htmlFor="ds-advisor-custom-be" className="mip-crm-form-field">
                <span className="mip-crm-form-label">ROAS hòa vốn mục tiêu</span>
                <input
                  id="ds-advisor-custom-be"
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

              <label htmlFor="ds-advisor-roas-mode" className="mip-crm-form-field">
                <span className="mip-crm-form-label">Nguồn ROAS tham chiếu</span>
                <select
                  id="ds-advisor-roas-mode"
                  name="roas_assumption_mode"
                  className="form-input mip-crm-select-compact"
                  value={roasMode}
                  onChange={(e) => {
                    setRoasMode(e.target.value as RoasAssumptionMode);
                    markInputsEdited();
                  }}
                >
                  {ROAS_ASSUMPTION_MODES.map((o) => (
                    <option key={o} value={o}>
                      {o === "historical_config_blended"
                        ? "ROAS lịch sử của cấu hình"
                        : o === "custom_roas"
                          ? "Tự nhập ROAS giả định"
                          : o}
                    </option>
                  ))}
                </select>
              </label>

              {roasMode === "custom_roas" && (
                <label htmlFor="ds-advisor-custom-roas" className="mip-crm-form-field">
                  <span className="mip-crm-form-label">ROAS giả định (&ge; 0) *</span>
                  <input
                    id="ds-advisor-custom-roas"
                    name="custom_roas_assumption"
                    type="number"
                    step="any"
                    min="0"
                    className="form-input mip-crm-input-compact mono"
                    value={customRoasStr}
                    onChange={(e) => {
                      setCustomRoasStr(e.target.value);
                      markInputsEdited();
                    }}
                    required
                  />
                </label>
              )}
            </div>
          </details>

          {validationError && (
            <InlineFeedback variant="warning" title="Kiểm tra dữ liệu đầu vào" message={validationError} />
          )}

          {apiError && <DecisionSupportErrorBanner error={apiError} />}

          <button type="submit" className="btn btn-primary ntx-wb-submit-btn" disabled={isSubmitting}>
            {isSubmitting ? "Đang tạo bản diễn giải..." : "Tạo gợi ý & diễn giải"}
          </button>
        </form>

        <div className="ntx-wb-output">
          {invalidatedByEdit && !result && !isSubmitting && !apiError && (
            <InlineFeedback
              variant="info"
              title="Kịch bản hoặc câu hỏi vừa thay đổi"
              message="Nhấn 'Tạo gợi ý & diễn giải' ở cột trái để tạo bản phân tích mới khớp với thông số hiện tại."
            />
          )}

          {isSubmitting && (
            <div className="stack-md" role="status" aria-busy="true">
              <SkeletonBlock height="240px" />
            </div>
          )}

          {!isSubmitting && !result && !invalidatedByEdit && (
            <div className="ntx-wb-empty">
              <h3 className="ntx-wb-empty-title">Bản diễn giải điều hành có cấu trúc</h3>
              <p className="ntx-wb-empty-copy">
                Chọn một câu hỏi gợi ý ở cột trái hoặc nhấn trực tiếp{" "}
                <strong>Tạo gợi ý &amp; diễn giải</strong> để hệ thống tổng hợp tóm tắt, lý do xếp loại, hành động đề xuất và rủi ro chính của kịch bản.
              </p>
            </div>
          )}

          {!isSubmitting && result && (
            <section className="mip-dash-panel" aria-label="Kết quả giải thích Decision Advisor">
              <div className="mip-dash-panel-header">
                <div className="mip-dash-panel-heading">
                  <div className="mip-dash-panel-title-row">
                    <h2 className="mip-dash-panel-title">{result.explanation.title}</h2>
                    <DecisionStatusBadge status={result.authoritative_decision_status} />
                    <GeminiStatusBadge status={result.gemini_status} />
                  </div>
                </div>
              </div>

              <Tabs
                ariaLabel="Chi tiết giải thích Decision Advisor và kịch bản đối chiếu"
                items={[
                  {
                    id: "explanation",
                    label: "Tóm tắt & Khuyến nghị",
                    content: (
                      <div className="stack-md">
                        <div className="mip-ds-subcard">
                          <h3 className="mip-ds-subcard-title">Tóm tắt điều hành</h3>
                          <p className="mip-ds-body-text">{result.explanation.summary}</p>
                        </div>

                        {result.explanation.analysis && (
                          <div className="mip-ds-subcard">
                            <h3 className="mip-ds-subcard-title">Phân tích đối chiếu</h3>
                            <p className="mip-ds-body-text">{result.explanation.analysis}</p>
                          </div>
                        )}

                        <div className="mip-dash-grid-2">
                          <div className="mip-ds-subcard">
                            <h3 className="mip-ds-subcard-title">Lý do chính</h3>
                            {result.explanation.reasons.length > 0 ? (
                              <ul className="mip-ml-list">
                                {result.explanation.reasons.map((item, idx) => (
                                  <li key={idx}>{item}</li>
                                ))}
                              </ul>
                            ) : (
                              <p className="mip-ds-note-text">Không có mục lý do bổ sung.</p>
                            )}
                          </div>

                          <div className="mip-ds-subcard">
                            <h3 className="mip-ds-subcard-title">Hành động gợi ý</h3>
                            {result.explanation.actions.length > 0 ? (
                              <ul className="mip-ml-list">
                                {result.explanation.actions.map((item, idx) => (
                                  <li key={idx}>{item}</li>
                                ))}
                              </ul>
                            ) : (
                              <p className="mip-ds-note-text">Không có hành động gợi ý.</p>
                            )}
                          </div>

                          <div className="mip-ds-subcard">
                            <h3 className="mip-ds-subcard-title">Rủi ro &amp; Cảnh báo</h3>
                            {result.explanation.risks.length > 0 ? (
                              <ul className="mip-ml-list">
                                {result.explanation.risks.map((item, idx) => (
                                  <li key={idx}>{item}</li>
                                ))}
                              </ul>
                            ) : (
                              <p className="mip-ds-note-text">Không có rủi ro bổ sung.</p>
                            )}
                          </div>

                          <div className="mip-ds-subcard">
                            <h3 className="mip-ds-subcard-title">Giới hạn lưu ý</h3>
                            {result.explanation.limitations.length > 0 ? (
                              <ul className="mip-ml-list">
                                {result.explanation.limitations.map((item, idx) => (
                                  <li key={idx}>{item}</li>
                                ))}
                              </ul>
                            ) : (
                              <p className="mip-ds-note-text">Không có giới hạn bổ sung.</p>
                            )}
                          </div>
                        </div>
                      </div>
                    ),
                  },
                  {
                    id: "validated_scenario",
                    label: "Số liệu kịch bản đối chiếu",
                    content: result.validated_scenario_result ? (
                      <div className="stack-md">
                        <ThreeEvidenceComparisonGrid
                          historical={result.validated_scenario_result.historical_observed_baseline}
                          simulated={result.validated_scenario_result.simulated_reference_math}
                          ml={result.validated_scenario_result.ml_prediction}
                        />
                        <DecisionEngineResultView
                          result={result.validated_scenario_result.decision_engine}
                          heading="Kết quả kiểm định phương án"
                        />
                        <WhatIfComparisonBlocksPanel
                          budgetVsConfig={
                            result.validated_scenario_result.budget_vs_configuration_comparison
                          }
                          actualVsSimulated={
                            result.validated_scenario_result.actual_vs_simulated_comparison
                          }
                          clarity={result.validated_scenario_result.scenario_comparison_clarity}
                        />
                        <WhatIfReliabilityDiagnosticsPanel
                          diagnostics={result.validated_scenario_result.reliability_diagnostics}
                        />
                        <WhatIfLocalExplanationPanel
                          localExplanation={result.validated_scenario_result.local_explanation}
                        />
                      </div>
                    ) : (
                      <InlineFeedback
                        variant="info"
                        title="Không có chi tiết kịch bản đính kèm"
                        message="Phản hồi không đính kèm chi tiết kịch bản gốc."
                      />
                    ),
                  },
                ]}
              />
            </section>
          )}
        </div>
      </div>
    </div>
  );
};

export default DecisionAdvisorPage;
