import React, { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  AccessDeniedState,
  DataTable,
  InlineFeedback,
  SkeletonBlock,
  type DataTableColumn,
} from "../../../components/internal";
import { Badge, PageHeader } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import {
  decisionSupportService,
  parseLagFeatureInputsDraft,
  parseOptionalNumberInput,
  parseRequiredNumberInput,
  validateWhatIfScenarioRequest,
} from "../../../services/decisionSupportService";
import {
  DECISION_AUDIENCES,
  DECISION_CREATIVES,
  DECISION_FUNNELS,
  DECISION_PREDICTION_MODES,
  DECISION_RETARGETING,
  ROAS_ASSUMPTION_MODES,
  type BudgetTierEvaluation,
  type ConfigurationAlternativeComparison,
  type DecisionAudience,
  type DecisionCreative,
  type DecisionFunnel,
  type DecisionPredictionMode,
  type DecisionRetargeting,
  type RoasAssumptionMode,
  type WhatIfScenarioRequest,
  type WhatIfScenarioResponse,
} from "../../../types/decisionSupport";
import {
  beginPostResultRequest,
  clearSubmittingIfStillPending,
  createInitialPostResultState,
  DecisionEngineResultView,
  DecisionSupportErrorBanner,
  formatDecimal,
  formatRoas,
  formatUsd,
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

function parseSpendTiers(raw: string): { tiers: number[] | null; error: string | null } {
  const trimmed = raw.trim();
  if (!trimmed) return { tiers: null, error: null };
  const parts = trimmed.split(",").map((s) => s.trim()).filter(Boolean);
  const tiers: number[] = [];
  for (const part of parts) {
    const val = Number(part);
    if (!Number.isFinite(val) || val <= 0) {
      return {
        tiers: null,
        error: "Danh sách các mức ngân sách so sánh phải gồm các số dương cách nhau bởi dấu phẩy (VD: 200, 300, 400).",
      };
    }
    tiers.push(val);
  }
  return { tiers: tiers.length > 0 ? tiers : null, error: null };
}

interface WhatIfPreset {
  readonly id: string;
  readonly label: string;
  readonly scenarioName: string;
  readonly funnel: DecisionFunnel;
  readonly retargeting: DecisionRetargeting;
  readonly audience: DecisionAudience;
  readonly creative: DecisionCreative;
  readonly spend: string;
}

const WHATIF_PRESETS: readonly WhatIfPreset[] = [
  {
    id: "scale-bofu",
    label: "Tăng tốc chuyển đổi ($350)",
    scenarioName: "Tăng tốc chuyển đổi BOFU",
    funnel: "BOFU",
    retargeting: "Dynamic",
    audience: "Custom",
    creative: "High",
    spend: "350",
  },
  {
    id: "balanced-mofu",
    label: "Cân bằng hiệu quả ($250)",
    scenarioName: "Cân bằng hiệu quả MOFU",
    funnel: "MOFU",
    retargeting: "Dynamic",
    audience: "Custom",
    creative: "High",
    spend: "250",
  },
  {
    id: "reach-tofu",
    label: "Mở rộng nhận diện ($180)",
    scenarioName: "Mở rộng nhận diện TOFU",
    funnel: "TOFU",
    retargeting: "Standard",
    audience: "Lookalike_1%",
    creative: "Low",
    spend: "180",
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

export const WhatIfExplorerPage: React.FC = () => {
  const { user } = useAuth();
  const navigate = useNavigate();
  const caps = useMemo(() => getDecisionSupportCapabilities(user), [user]);

  const [scenarioName, setScenarioName] = useState("Cân bằng hiệu quả MOFU");
  const [campaignId, setCampaignId] = useState("");
  const [funnel, setFunnel] = useState<DecisionFunnel>("MOFU");
  const [retargeting, setRetargeting] = useState<DecisionRetargeting>("Dynamic");
  const [audience, setAudience] = useState<DecisionAudience>("Custom");
  const [creative, setCreative] = useState<DecisionCreative>("High");
  const [spendStr, setSpendStr] = useState("300");
  const [audienceSizeStr, setAudienceSizeStr] = useState("");
  const [roasMode, setRoasMode] = useState<RoasAssumptionMode>("historical_config_blended");
  const [customRoasStr, setCustomRoasStr] = useState("");
  const [predictionMode, setPredictionMode] =
    useState<DecisionPredictionMode>("configuration_estimate");

  const [convLag1Str, setConvLag1Str] = useState("");
  const [roasLag1Str, setRoasLag1Str] = useState("");
  const [ctrLag1Str, setCtrLag1Str] = useState("");
  const [spendLag1Str, setSpendLag1Str] = useState("");
  const [convRoll4Str, setConvRoll4Str] = useState("");
  const [roasRoll4Str, setRoasRoll4Str] = useState("");

  const [grossMarginStr, setGrossMarginStr] = useState("");
  const [customBreakEvenStr, setCustomBreakEvenStr] = useState("");
  const [tiersStr, setTiersStr] = useState("200, 300, 400");

  const [validationError, setValidationError] = useState<string | null>(null);
  const [postState, setPostState] = useState<PostResultState<WhatIfScenarioResponse>>(() =>
    createInitialPostResultState<WhatIfScenarioResponse>()
  );

  const activeAbortRef = useRef<AbortController | null>(null);
  const editEpochRef = useRef(0);

  useEffect(() => {
    return () => {
      const pending = activeAbortRef.current;
      activeAbortRef.current = null;
      pending?.abort();
    };
  }, []);

  const markInputsEdited = () => {
    editEpochRef.current += 1;
    const pending = activeAbortRef.current;
    activeAbortRef.current = null;
    pending?.abort();
    setValidationError(null);
    setPostState((prev) => invalidatePostResultOnEdit(prev));
  };

  const tierColumns = useMemo<readonly DataTableColumn<BudgetTierEvaluation>[]>(
    () => [
      {
        key: "spend",
        header: "Ngân sách tuần",
        render: (row) => (
          <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
            <strong className="mono">{formatUsd(row.spend)}</strong>
            {row.is_current_scenario_spend && <Badge variant="primary">Hiện tại</Badge>}
          </div>
        ),
      },
      {
        key: "formula_rev",
        header: "Formula Revenue (Math)",
        align: "right",
        render: (row) => (
          <span className="mono">
            {formatUsd(row.simulated_formula_revenue)} ({formatRoas(row.reference_roas)})
          </span>
        ),
      },
      {
        key: "ml_roas",
        header: "Estimated ROAS (ML)",
        align: "right",
        render: (row) => <span className="mono">{formatRoas(row.estimated_roas)}</span>,
      },
      {
        key: "ml_conv",
        header: "Estimated Conv (ML)",
        align: "right",
        render: (row) => <span className="mono">{formatDecimal(row.estimated_conversions)}</span>,
      },
      {
        key: "ml_rev",
        header: "Derived Revenue (ML)",
        align: "right",
        render: (row) => <span className="mono">{formatUsd(row.estimated_revenue)}</span>,
      },
      {
        key: "reliability",
        header: "Reliability",
        align: "right",
        render: (row) => (
          <Badge
            variant={
              row.reliability_status === "STANDARD_IN_DISTRIBUTION" ? "success" : "warning"
            }
          >
            <span className="mono">{row.reliability_status ?? "N/A"}</span>
          </Badge>
        ),
      },
    ],
    []
  );

  const configColumns = useMemo<readonly DataTableColumn<ConfigurationAlternativeComparison>[]>(
    () => [
      {
        key: "lever",
        header: "Yếu tố cấu hình",
        render: (row) => (
          <div>
            <strong>{row.lever}</strong>
            <div className="mono" style={{ fontSize: "var(--text-xs)" }}>
              {row.from_value} → {row.to_value}
              {row.alternative_campaign_id ? ` (${row.alternative_campaign_id})` : ""}
            </div>
          </div>
        ),
      },
      {
        key: "hist_roas",
        header: "Historical ROAS (Observed)",
        align: "right",
        render: (row) => (
          <span className="mono">
            {formatRoas(row.alternative_historical_blended_roas)} (Δ{" "}
            {formatDecimal(row.historical_roas_difference, 2)}x)
          </span>
        ),
      },
      {
        key: "ml_roas",
        header: "Estimated ROAS (ML)",
        align: "right",
        render: (row) => (
          <span className="mono">
            {formatRoas(row.alternative_predicted_roas)} (Δ{" "}
            {formatDecimal(row.predicted_roas_delta, 2)}x)
          </span>
        ),
      },
      {
        key: "ml_conv",
        header: "Estimated Conv (ML)",
        align: "right",
        render: (row) => (
          <span className="mono">
            {formatDecimal(row.alternative_predicted_conversions)} (Δ{" "}
            {formatDecimal(row.predicted_conversions_delta, 2)})
          </span>
        ),
      },
      {
        key: "ml_rev",
        header: "Derived Revenue Δ (ML)",
        align: "right",
        render: (row) => <span className="mono">{formatUsd(row.estimated_revenue_delta)}</span>,
      },
      {
        key: "obs",
        header: "Quan sát (N)",
        align: "right",
        render: (row) => <span className="mono">{row.supporting_observations ?? "—"}</span>,
      },
    ],
    []
  );

  if (!caps.canRunWhatIf) {
    return (
      <AccessDeniedState
        moduleLabel="Mô phỏng kịch bản"
        roleCode={user?.role_code ?? null}
        backHref="/internal/dashboard"
        backLabel="Quay về Dashboard"
      />
    );
  }

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setValidationError(null);

    const parsedTiers = parseSpendTiers(tiersStr);
    if (parsedTiers.error) {
      setValidationError(parsedTiers.error);
      return;
    }

    const spendNum = parseRequiredNumberInput(spendStr);
    const audienceSizeNum = parseOptionalNumberInput(audienceSizeStr);
    const customRoasNum = parseOptionalNumberInput(customRoasStr);
    const grossMarginNum = parseOptionalNumberInput(grossMarginStr);
    const customBeNum = parseOptionalNumberInput(customBreakEvenStr);

    let parsedLagInputs = null;
    if (predictionMode === "next_week_forecast") {
      const lagCheck = parseLagFeatureInputsDraft({
        conversions_lag1: convLag1Str,
        roas_lag1: roasLag1Str,
        ctr_lag1: ctrLag1Str,
        spend_lag1: spendLag1Str,
        conversions_roll4_mean: convRoll4Str,
        roas_roll4_mean: roasRoll4Str,
      });
      if (lagCheck.error || !lagCheck.lagInputs) {
        setValidationError(
          lagCheck.error ?? "Chế độ 'next_week_forecast' yêu cầu nhập đầy đủ 6 chỉ số lag_inputs."
        );
        return;
      }
      parsedLagInputs = lagCheck.lagInputs;
    }

    const payload: WhatIfScenarioRequest = {
      scenario_name: scenarioName.trim() || "Scenario A",
      campaign_id: campaignId.trim() ? campaignId.trim().toUpperCase() : null,
      funnel,
      retargeting,
      audience,
      creative,
      spend: spendNum,
      audience_size: audienceSizeNum,
      roas_assumption_mode: roasMode,
      custom_roas_assumption: roasMode === "custom_roas" ? customRoasNum : null,
      prediction_mode: predictionMode,
      lag_inputs: parsedLagInputs,
      gross_margin_pct: grossMarginNum,
      custom_break_even_roas: customBeNum,
      comparison_spend_tiers: parsedTiers.tiers,
    };

    const clientError = validateWhatIfScenarioRequest(payload);
    if (clientError) {
      setValidationError(clientError);
      return;
    }

    const previousController = activeAbortRef.current;
    const controller = new AbortController();
    activeAbortRef.current = controller;
    previousController?.abort();
    const requestEpoch = editEpochRef.current;

    setPostState(beginPostResultRequest<WhatIfScenarioResponse>());
    try {
      const response = await decisionSupportService.runWhatIfScenario(payload, controller.signal);
      if (
        !isActivePostRequest(activeAbortRef.current, controller, editEpochRef.current, requestEpoch)
      ) {
        return;
      }
      setPostState(resolvePostResultSuccess(response));
    } catch (err: unknown) {
      if (
        !isActivePostRequest(activeAbortRef.current, controller, editEpochRef.current, requestEpoch)
      ) {
        return;
      }
      setPostState(
        resolvePostResultError(
          mapDecisionSupportError(err, "Không thể chạy mô phỏng kịch bản.")
        )
      );
    } finally {
      if (activeAbortRef.current === controller) {
        activeAbortRef.current = null;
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
  const isOutOfHistoricalSpend =
    Number.isFinite(numericSpend) &&
    numericSpend > 0 &&
    (numericSpend < 81.64 || numericSpend > 446.18);

  const applyPreset = (preset: WhatIfPreset) => {
    setScenarioName(preset.scenarioName);
    setCampaignId("");
    setFunnel(preset.funnel);
    setRetargeting(preset.retargeting);
    setAudience(preset.audience);
    setCreative(preset.creative);
    setSpendStr(preset.spend);
    markInputsEdited();
  };

  const handleHandoffToEvaluate = () => {
    if (!result) return;
    navigate("/internal/decision-support/evaluate", {
      state: {
        funnel,
        retargeting,
        audience,
        creative,
        spend: spendStr,
        predictedRoas:
          result.ml_prediction?.predicted_roas !== null &&
          result.ml_prediction?.predicted_roas !== undefined
            ? String(Number(result.ml_prediction.predicted_roas.toFixed(2)))
            : "",
        predictedConversions:
          result.ml_prediction?.predicted_conversions !== null &&
          result.ml_prediction?.predicted_conversions !== undefined
            ? String(Number(result.ml_prediction.predicted_conversions.toFixed(2)))
            : "",
        historicalRoas:
          result.historical_observed_baseline?.historical_blended_roas !== null &&
          result.historical_observed_baseline?.historical_blended_roas !== undefined
            ? String(Number(result.historical_observed_baseline.historical_blended_roas.toFixed(2)))
            : "",
        grossMargin: grossMarginStr,
        customBreakEven: customBreakEvenStr,
      },
    });
  };

  const handleHandoffToAdvisor = () => {
    navigate("/internal/decision-support/explain", {
      state: {
        scenarioName,
        funnel,
        retargeting,
        audience,
        creative,
        spend: spendStr,
        grossMargin: grossMarginStr,
        customBreakEven: customBreakEvenStr,
      },
    });
  };

  return (
    <div className="stack-md">
      <PageHeader
        title="Mô phỏng kịch bản ngân sách"
        subtitle="Điều chỉnh cấu hình chiến dịch và kéo mức chi tiêu tuần ở cột trái để đối chiếu doanh thu, ROAS và điểm hòa vốn ngay bên cạnh."
      />

      <GovernanceDisclaimerBox compact />

      <div className="ntx-wb-layout">
        <form className="ntx-wb-controls" onSubmit={handleSubmit} noValidate>
          <div className="ntx-wb-controls-head">
            <h2 className="ntx-wb-controls-title">Bảng điều khiển kịch bản</h2>
            <p className="ntx-wb-controls-sub">Chọn mẫu có sẵn hoặc tùy biến cấu hình &amp; ngân sách</p>
          </div>

          <div className="ntx-wb-presets">
            <span className="ntx-wb-presets-label">Kịch bản mẫu 1-click</span>
            <div className="ntx-wb-preset-row">
              {WHATIF_PRESETS.map((preset) => {
                const isSelected =
                  funnel === preset.funnel &&
                  retargeting === preset.retargeting &&
                  audience === preset.audience &&
                  creative === preset.creative &&
                  spendStr === preset.spend;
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

          <label htmlFor="ds-whatif-scenario-name" className="mip-crm-form-field">
            <span className="mip-crm-form-label">Tên kịch bản</span>
            <input
              id="ds-whatif-scenario-name"
              name="scenario_name"
              type="text"
              className="form-input mip-crm-input-compact"
              value={scenarioName}
              onChange={(e) => {
                setScenarioName(e.target.value);
                markInputsEdited();
              }}
              placeholder="Ví dụ: Kịch bản tăng ngân sách Q4"
            />
          </label>

          <div className="ntx-wb-grid-2">
            <label htmlFor="ds-whatif-funnel" className="mip-crm-form-field">
              <span className="mip-crm-form-label">Tầng phễu</span>
              <select
                id="ds-whatif-funnel"
                name="funnel"
                className="form-input mip-crm-select-compact"
                value={funnel}
                onChange={(e) => {
                  setFunnel(e.target.value as DecisionFunnel);
                  markInputsEdited();
                }}
              >
                {DECISION_FUNNELS.map((opt) => (
                  <option key={opt} value={opt}>
                    {FUNNEL_VI[opt] ?? opt}
                  </option>
                ))}
              </select>
            </label>

            <label htmlFor="ds-whatif-retargeting" className="mip-crm-form-field">
              <span className="mip-crm-form-label">Nhắm lại</span>
              <select
                id="ds-whatif-retargeting"
                name="retargeting"
                className="form-input mip-crm-select-compact"
                value={retargeting}
                onChange={(e) => {
                  setRetargeting(e.target.value as DecisionRetargeting);
                  markInputsEdited();
                }}
              >
                {DECISION_RETARGETING.map((opt) => (
                  <option key={opt} value={opt}>
                    {RETARGETING_VI[opt] ?? opt}
                  </option>
                ))}
              </select>
            </label>

            <label htmlFor="ds-whatif-audience" className="mip-crm-form-field">
              <span className="mip-crm-form-label">Tệp đối tượng</span>
              <select
                id="ds-whatif-audience"
                name="audience"
                className="form-input mip-crm-select-compact"
                value={audience}
                onChange={(e) => {
                  setAudience(e.target.value as DecisionAudience);
                  markInputsEdited();
                }}
              >
                {DECISION_AUDIENCES.map((opt) => (
                  <option key={opt} value={opt}>
                    {AUDIENCE_VI[opt] ?? opt}
                  </option>
                ))}
              </select>
            </label>

            <label htmlFor="ds-whatif-creative" className="mip-crm-form-field">
              <span className="mip-crm-form-label">Cá nhân hóa</span>
              <select
                id="ds-whatif-creative"
                name="creative"
                className="form-input mip-crm-select-compact"
                value={creative}
                onChange={(e) => {
                  setCreative(e.target.value as DecisionCreative);
                  markInputsEdited();
                }}
              >
                {DECISION_CREATIVES.map((opt) => (
                  <option key={opt} value={opt}>
                    {CREATIVE_VI[opt] ?? opt}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="ntx-wb-slider-block">
            <div className="ntx-wb-slider-top">
              <label htmlFor="ds-whatif-spend" className="mip-crm-form-label">
                Ngân sách tuần (USD) *
              </label>
              <span className="mip-crm-form-hint mono">Lịch sử: $82 – $446</span>
            </div>
            <input
              type="range"
              min="50"
              max="600"
              step="5"
              aria-label="Thanh trượt ngân sách mô phỏng"
              className="ntx-wb-range-input"
              value={sliderSpendValue}
              onChange={(e) => {
                setSpendStr(e.target.value);
                markInputsEdited();
              }}
              disabled={isSubmitting}
            />
            <input
              id="ds-whatif-spend"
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
            <div className="ntx-wb-range-scale">
              <span>$50</span>
              <span>$250</span>
              <span>$450</span>
              <span>$600</span>
            </div>
            {isOutOfHistoricalSpend && (
              <div className="ntx-wb-range-warning">
                Mức chi tiêu vượt ngoài biên lịch sử ($81.64 – $446.18); hệ thống sẽ gắn cờ ngoại suy.
              </div>
            )}
          </div>

          <details className="ntx-wb-advanced">
            <summary>Tùy chọn nâng cao (Hòa vốn, Dải so sánh, Biến trễ)</summary>
            <div className="ntx-wb-advanced-body">
              <label htmlFor="ds-whatif-gross-margin" className="mip-crm-form-field">
                <span className="mip-crm-form-label">Biên lợi nhuận gộp (%)</span>
                <input
                  id="ds-whatif-gross-margin"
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
                  placeholder="Ví dụ: 40 (tính ROAS hòa vốn 2.5x)"
                />
              </label>

              <label htmlFor="ds-whatif-custom-be" className="mip-crm-form-field">
                <span className="mip-crm-form-label">Hoặc nhập ROAS hòa vốn mục tiêu</span>
                <input
                  id="ds-whatif-custom-be"
                  name="custom_break_even_roas"
                  type="number"
                  step="any"
                  min="0.01"
                  className="form-input mip-crm-input-compact mono"
                  value={customBreakEvenStr}
                  onChange={(e) => {
                    setCustomBreakEvenStr(e.target.value);
                    markInputsEdited();
                  }}
                  placeholder="Ví dụ: 2.2"
                />
              </label>

              <label htmlFor="ds-whatif-spend-tiers" className="mip-crm-form-field">
                <span className="mip-crm-form-label">Các mức ngân sách đối chiếu (USD)</span>
                <input
                  id="ds-whatif-spend-tiers"
                  name="comparison_spend_tiers"
                  type="text"
                  className="form-input mip-crm-input-compact mono"
                  value={tiersStr}
                  onChange={(e) => {
                    setTiersStr(e.target.value);
                    markInputsEdited();
                  }}
                  placeholder="200, 300, 400"
                />
              </label>

              <label htmlFor="ds-whatif-campaign-id" className="mip-crm-form-field">
                <span className="mip-crm-form-label">Mã chiến dịch tham chiếu (tùy chọn)</span>
                <input
                  id="ds-whatif-campaign-id"
                  name="campaign_id"
                  type="text"
                  className="form-input mip-crm-input-compact mono"
                  value={campaignId}
                  onChange={(e) => {
                    setCampaignId(e.target.value);
                    markInputsEdited();
                  }}
                  placeholder="VD: CAMP_01"
                />
              </label>

              <label htmlFor="ds-whatif-audience-size" className="mip-crm-form-field">
                <span className="mip-crm-form-label">Quy mô tệp tuần (tùy chọn)</span>
                <input
                  id="ds-whatif-audience-size"
                  name="audience_size"
                  type="number"
                  step="1"
                  min="1"
                  className="form-input mip-crm-input-compact mono"
                  value={audienceSizeStr}
                  onChange={(e) => {
                    setAudienceSizeStr(e.target.value);
                    markInputsEdited();
                  }}
                  placeholder="Bỏ trống = dùng TB lịch sử"
                />
              </label>

              <label htmlFor="ds-whatif-roas-mode" className="mip-crm-form-field">
                <span className="mip-crm-form-label">Nguồn ROAS tham chiếu công thức</span>
                <select
                  id="ds-whatif-roas-mode"
                  name="roas_assumption_mode"
                  className="form-input mip-crm-select-compact"
                  value={roasMode}
                  onChange={(e) => {
                    setRoasMode(e.target.value as RoasAssumptionMode);
                    markInputsEdited();
                  }}
                >
                  {ROAS_ASSUMPTION_MODES.map((opt) => (
                    <option key={opt} value={opt}>
                      {opt === "historical_config_blended"
                        ? "ROAS lịch sử của cấu hình"
                        : opt === "custom_roas"
                          ? "Tự nhập ROAS giả định"
                          : opt}
                    </option>
                  ))}
                </select>
              </label>

              {roasMode === "custom_roas" && (
                <label htmlFor="ds-whatif-custom-roas" className="mip-crm-form-field">
                  <span className="mip-crm-form-label">ROAS giả định (&ge; 0) *</span>
                  <input
                    id="ds-whatif-custom-roas"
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
                    placeholder="VD: 2.5"
                    required
                  />
                </label>
              )}

              <label htmlFor="ds-whatif-prediction-mode" className="mip-crm-form-field">
                <span className="mip-crm-form-label">Chế độ dự báo</span>
                <select
                  id="ds-whatif-prediction-mode"
                  name="prediction_mode"
                  className="form-input mip-crm-select-compact"
                  value={predictionMode}
                  onChange={(e) => {
                    setPredictionMode(e.target.value as DecisionPredictionMode);
                    markInputsEdited();
                  }}
                >
                  {DECISION_PREDICTION_MODES.map((opt) => (
                    <option key={opt} value={opt}>
                      {opt === "configuration_estimate"
                        ? "Ước lượng theo cấu hình"
                        : "Dự báo tuần kế tiếp (t+1)"}
                    </option>
                  ))}
                </select>
              </label>

              {predictionMode === "next_week_forecast" && (
                <fieldset className="mip-ds-fieldset">
                  <legend className="mip-ds-legend">Chỉ số thực tế tuần trước (t-1 &amp; TB 4 tuần)</legend>
                  <div className="ntx-wb-grid-2">
                    <label htmlFor="ds-whatif-conv-lag1" className="mip-crm-form-field">
                      <span className="mip-crm-form-label">Chuyển đổi t-1 *</span>
                      <input
                        id="ds-whatif-conv-lag1"
                        name="conversions_lag1"
                        type="number"
                        step="any"
                        min="0"
                        className="form-input mip-crm-input-compact mono"
                        value={convLag1Str}
                        onChange={(e) => {
                          setConvLag1Str(e.target.value);
                          markInputsEdited();
                        }}
                        required
                      />
                    </label>
                    <label htmlFor="ds-whatif-roas-lag1" className="mip-crm-form-field">
                      <span className="mip-crm-form-label">ROAS t-1 *</span>
                      <input
                        id="ds-whatif-roas-lag1"
                        name="roas_lag1"
                        type="number"
                        step="any"
                        min="0"
                        className="form-input mip-crm-input-compact mono"
                        value={roasLag1Str}
                        onChange={(e) => {
                          setRoasLag1Str(e.target.value);
                          markInputsEdited();
                        }}
                        required
                      />
                    </label>
                    <label htmlFor="ds-whatif-ctr-lag1" className="mip-crm-form-field">
                      <span className="mip-crm-form-label">CTR t-1 (%) *</span>
                      <input
                        id="ds-whatif-ctr-lag1"
                        name="ctr_lag1"
                        type="number"
                        step="any"
                        min="0"
                        max="100"
                        className="form-input mip-crm-input-compact mono"
                        value={ctrLag1Str}
                        onChange={(e) => {
                          setCtrLag1Str(e.target.value);
                          markInputsEdited();
                        }}
                        required
                      />
                    </label>
                    <label htmlFor="ds-whatif-spend-lag1" className="mip-crm-form-field">
                      <span className="mip-crm-form-label">Chi tiêu t-1 ($) *</span>
                      <input
                        id="ds-whatif-spend-lag1"
                        name="spend_lag1"
                        type="number"
                        step="any"
                        min="0"
                        className="form-input mip-crm-input-compact mono"
                        value={spendLag1Str}
                        onChange={(e) => {
                          setSpendLag1Str(e.target.value);
                          markInputsEdited();
                        }}
                        required
                      />
                    </label>
                    <label htmlFor="ds-whatif-conv-roll4" className="mip-crm-form-field">
                      <span className="mip-crm-form-label">TB chuyển đổi 4w *</span>
                      <input
                        id="ds-whatif-conv-roll4"
                        name="conversions_roll4_mean"
                        type="number"
                        step="any"
                        min="0"
                        className="form-input mip-crm-input-compact mono"
                        value={convRoll4Str}
                        onChange={(e) => {
                          setConvRoll4Str(e.target.value);
                          markInputsEdited();
                        }}
                        required
                      />
                    </label>
                    <label htmlFor="ds-whatif-roas-roll4" className="mip-crm-form-field">
                      <span className="mip-crm-form-label">TB ROAS 4w *</span>
                      <input
                        id="ds-whatif-roas-roll4"
                        name="roas_roll4_mean"
                        type="number"
                        step="any"
                        min="0"
                        className="form-input mip-crm-input-compact mono"
                        value={roasRoll4Str}
                        onChange={(e) => {
                          setRoasRoll4Str(e.target.value);
                          markInputsEdited();
                        }}
                        required
                      />
                    </label>
                  </div>
                </fieldset>
              )}
            </div>
          </details>

          {validationError && (
            <InlineFeedback variant="warning" title="Kiểm tra dữ liệu đầu vào" message={validationError} />
          )}

          {apiError && <DecisionSupportErrorBanner error={apiError} />}

          <button type="submit" className="btn btn-primary ntx-wb-submit-btn" disabled={isSubmitting}>
            {isSubmitting ? "Đang mô phỏng kịch bản..." : "Chạy mô phỏng kịch bản"}
          </button>
        </form>

        <div className="ntx-wb-output">
          {invalidatedByEdit && !result && !isSubmitting && !apiError && (
            <InlineFeedback
              variant="info"
              title="Thông số kịch bản vừa thay đổi"
              message="Nhấn 'Chạy mô phỏng kịch bản' ở cột trái để cập nhật bảng kết quả theo thông số mới."
            />
          )}

          {isSubmitting && (
            <div className="stack-md" role="status" aria-busy="true">
              <SkeletonBlock height="220px" />
              <SkeletonBlock height="220px" />
            </div>
          )}

          {!isSubmitting && !result && !invalidatedByEdit && (
            <div className="ntx-wb-empty">
              <h3 className="ntx-wb-empty-title">Bắt đầu mô phỏng tác động ngân sách</h3>
              <p className="ntx-wb-empty-copy">
                Chọn một kịch bản mẫu hoặc kéo thanh trượt ngân sách tuần ở bên trái rồi nhấn{" "}
                <strong>Chạy mô phỏng kịch bản</strong>. Hệ thống sẽ đối chiếu đồng thời dữ liệu lịch sử, phép tính công thức, ước lượng ML và khuyến nghị hành động ngay tại đây.
              </p>
            </div>
          )}

          {!isSubmitting && result && (
            <div className="stack-md">
              <div className="mip-dash-panel">
                <div className="mip-dash-panel-title-row">
                  <h2 className="mip-dash-panel-title">{result.scenario_name}</h2>
                  <Badge variant={result.readiness_status === "READY" ? "success" : "warning"}>
                    {result.readiness_status === "READY" ? "Đủ dữ liệu đánh giá" : result.readiness_status}
                  </Badge>
                  {result.scenario_reliability?.extrapolation_level && (
                    <Badge
                      variant={
                        result.scenario_reliability.extrapolation_level === "NONE"
                          ? "success"
                          : "danger"
                      }
                    >
                      {result.scenario_reliability.extrapolation_level === "NONE"
                        ? "Trong biên lịch sử"
                        : `Ngoại suy (${result.scenario_reliability.extrapolation_level})`}
                    </Badge>
                  )}
                  {result.decision_engine.break_even_analysis &&
                    !result.decision_engine.break_even_analysis.break_even_configured && (
                      <Badge variant="warning">
                        Chưa cấu hình biên lợi nhuận gộp
                      </Badge>
                    )}
                </div>
                {result.scenario_inputs && (
                  <p className="mip-dash-panel-meta mono">
                    {result.scenario_inputs.funnel} / {result.scenario_inputs.retargeting} /{" "}
                    {result.scenario_inputs.audience} / {result.scenario_inputs.creative} · Ngân sách{" "}
                    {formatUsd(result.scenario_inputs.spend)}/tuần
                  </p>
                )}

                <div className="ntx-wb-handoff-bar">
                  <span className="ntx-wb-handoff-label">Chuyển nhanh kết quả sang:</span>
                  {caps.canEvaluateDecision && (
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={handleHandoffToEvaluate}
                    >
                      Đánh giá phương án →
                    </button>
                  )}
                  {caps.canExplainDecision && (
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={handleHandoffToAdvisor}
                    >
                      Xin gợi ý &amp; diễn giải →
                    </button>
                  )}
                </div>
              </div>

              <ThreeEvidenceComparisonGrid
                historical={result.historical_observed_baseline}
                simulated={result.simulated_reference_math}
                ml={result.ml_prediction}
              />

              <DecisionEngineResultView result={result.decision_engine} />

              {result.recommended_alternatives && result.recommended_alternatives.length > 0 && (
                <section className="mip-dash-panel" aria-label="Gợi ý phương án tối ưu hơn">
                  <div className="mip-dash-panel-title-row">
                    <h2 className="mip-dash-panel-title">Gợi ý cấu hình tối ưu hơn (trong biên an toàn)</h2>
                    <Badge variant="info">{result.recommended_alternatives.length} đề xuất</Badge>
                  </div>
                  <div className="stack-xs" style={{ marginTop: "8px" }}>
                    {result.recommended_alternatives.map((alt) => (
                      <div
                        key={alt.title}
                        style={{
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "center",
                          gap: "12px",
                          padding: "10px 12px",
                          border: "1px solid var(--mip-int-border)",
                          borderRadius: "8px",
                          flexWrap: "wrap",
                        }}
                      >
                        <div style={{ flex: "1 1 260px" }}>
                          <div style={{ fontWeight: 700, fontSize: "13px" }}>{alt.title}</div>
                          <div style={{ fontSize: "12px", color: "var(--mip-int-text-secondary)", marginTop: "2px" }}>
                            {alt.reason}
                          </div>
                          <div className="mono" style={{ fontSize: "11px", color: "var(--mip-int-text-muted)", marginTop: "4px" }}>
                            {alt.funnel} / {alt.retargeting} / {alt.audience} / {alt.creative} · Ngân sách {formatUsd(alt.suggested_spend)} · ROAS {formatRoas(alt.predicted_roas)} · Chuyển đổi {formatDecimal(alt.predicted_conversions, 2)}/tuần
                          </div>
                        </div>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={() => {
                            setFunnel(alt.funnel);
                            setRetargeting(alt.retargeting);
                            setAudience(alt.audience);
                            setCreative(alt.creative);
                            setSpendStr(String(alt.suggested_spend));
                            setScenarioName(alt.title.slice(0, 60));
                            markInputsEdited();
                          }}
                        >
                          Áp dụng vào biểu mẫu
                        </button>
                      </div>
                    ))}
                  </div>
                </section>
              )}

              <WhatIfComparisonBlocksPanel
                budgetVsConfig={result.budget_vs_configuration_comparison}
                actualVsSimulated={result.actual_vs_simulated_comparison}
                clarity={result.scenario_comparison_clarity}
              />

              <WhatIfReliabilityDiagnosticsPanel diagnostics={result.reliability_diagnostics} />

              <WhatIfLocalExplanationPanel localExplanation={result.local_explanation} />

              {result.budget_scenario_comparison && (
                <section className="mip-dash-panel" aria-label="So sánh các mức ngân sách trên cùng cấu hình">
                  <div className="mip-dash-panel-header">
                    <div className="mip-dash-panel-heading">
                      <h2 className="mip-dash-panel-title">
                        So sánh đa mức ngân sách trên cùng cấu hình
                      </h2>
                      {result.budget_scenario_comparison.non_causal_budget_disclaimer && (
                        <p className="mip-dash-panel-subtitle">
                          {result.budget_scenario_comparison.non_causal_budget_disclaimer}
                        </p>
                      )}
                    </div>
                  </div>
                  <DataTable
                    columns={tierColumns}
                    rows={result.budget_scenario_comparison.spend_tiers}
                    getRowKey={(row) => String(row.spend)}
                    ariaLabel="So sánh các mức ngân sách tuần"
                    emptyTitle="Không có mức ngân sách nào để so sánh"
                    emptyDescription="Máy chủ không trả về danh sách mức ngân sách đối chiếu."
                  />
                </section>
              )}

              {result.configuration_comparison && (
                <section className="mip-dash-panel" aria-label="So sánh thay đổi từng yếu tố cấu hình ở cùng mức ngân sách">
                  <div className="mip-dash-panel-header">
                    <div className="mip-dash-panel-heading">
                      <h2 className="mip-dash-panel-title">
                        So sánh đổi cấu hình tại cùng ngân sách ({formatUsd(result.configuration_comparison.fixed_spend)})
                      </h2>
                      {result.configuration_comparison.non_causal_configuration_disclaimer && (
                        <p className="mip-dash-panel-subtitle">
                          {result.configuration_comparison.non_causal_configuration_disclaimer}
                        </p>
                      )}
                    </div>
                  </div>
                  <DataTable
                    columns={configColumns}
                    rows={result.configuration_comparison.comparisons}
                    getRowKey={(row) => `${row.lever}-${row.from_value}-${row.to_value}`}
                    ariaLabel="So sánh 4 yếu tố cấu hình chiến dịch"
                    emptyTitle="Không có cấu hình đối chiếu nào"
                    emptyDescription="Máy chủ không trả về bảng đối chiếu cấu hình."
                  />
                </section>
              )}

              {(result.warnings.length > 0 || result.assumptions.length > 0 || result.limitations.length > 0) && (
                <details className="ntx-wb-advanced">
                  <summary>
                    Giả định, cảnh báo &amp; giới hạn mô hình (
                    {result.warnings.length + result.assumptions.length + result.limitations.length})
                  </summary>
                  <div className="ntx-wb-advanced-body">
                    {result.warnings.length > 0 && (
                      <InlineFeedback
                        variant="warning"
                        title={`Cảnh báo (${result.warnings.length})`}
                        message={result.warnings.join(" • ")}
                      />
                    )}
                    {result.assumptions.length > 0 && (
                      <ul className="mip-ml-list">
                        {result.assumptions.map((item, idx) => (
                          <li key={`a-${idx}`}>{item}</li>
                        ))}
                      </ul>
                    )}
                    {result.limitations.length > 0 && (
                      <ul className="mip-ml-list">
                        {result.limitations.map((item, idx) => (
                          <li key={`l-${idx}`}>{item}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                </details>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

export default WhatIfExplorerPage;
