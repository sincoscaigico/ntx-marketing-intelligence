import React, { useEffect, useMemo, useRef, useState } from "react";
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
  parseOptionalNumberInput,
  parseRequiredNumberInput,
  validateWhatIfCompareRequest,
} from "../../../services/decisionSupportService";
import {
  DECISION_AUDIENCES,
  DECISION_CREATIVES,
  DECISION_FUNNELS,
  DECISION_RETARGETING,
  ROAS_ASSUMPTION_MODES,
  type DecisionAudience,
  type DecisionCreative,
  type DecisionFunnel,
  type DecisionRetargeting,
  type RoasAssumptionMode,
  type WhatIfCompareResponse,
  type WhatIfScenarioRequest,
  type WhatIfScenarioResponse,
} from "../../../types/decisionSupport";
import {
  beginPostResultRequest,
  clearSubmittingIfStillPending,
  createInitialPostResultState,
  DecisionStatusBadge,
  DecisionSupportErrorBanner,
  EvidenceClassBadge,
  formatDecimal,
  formatRoas,
  formatUsd,
  getBreakEvenPresentation,
  GovernanceDisclaimerBox,
  invalidatePostResultOnEdit,
  isActivePostRequest,
  mapDecisionSupportError,
  resolvePostResultError,
  resolvePostResultSuccess,
  type PostResultState,
} from "../components/DecisionSupportShared";
import { getDecisionSupportCapabilities } from "../decisionSupportAccess";

interface ScenarioDraftSlot {
  readonly id: string;
  readonly scenario_name: string;
  readonly funnel: DecisionFunnel;
  readonly retargeting: DecisionRetargeting;
  readonly audience: DecisionAudience;
  readonly creative: DecisionCreative;
  readonly spend: string;
  readonly roas_assumption_mode: RoasAssumptionMode;
  readonly custom_roas_assumption: string;
  readonly gross_margin_pct: string;
}

const INITIAL_SLOTS: readonly ScenarioDraftSlot[] = [
  {
    id: "slot-1",
    scenario_name: "Phương án A — Chuyển đổi cao",
    funnel: "BOFU",
    retargeting: "Dynamic",
    audience: "Custom",
    creative: "High",
    spend: "300",
    roas_assumption_mode: "historical_config_blended",
    custom_roas_assumption: "",
    gross_margin_pct: "",
  },
  {
    id: "slot-2",
    scenario_name: "Phương án B — Cân bằng",
    funnel: "MOFU",
    retargeting: "Standard",
    audience: "Lookalike_1%",
    creative: "Low",
    spend: "300",
    roas_assumption_mode: "historical_config_blended",
    custom_roas_assumption: "",
    gross_margin_pct: "",
  },
];

const COMPARE_TEMPLATES: readonly {
  readonly id: string;
  readonly label: string;
  readonly slots: readonly ScenarioDraftSlot[];
}[] = [
  {
    id: "by-funnel",
    label: "So sánh 3 tầng phễu (TOFU · MOFU · BOFU)",
    slots: [
      {
        id: "tpl-f1",
        scenario_name: "Đầu phễu (TOFU)",
        funnel: "TOFU",
        retargeting: "Standard",
        audience: "Lookalike_5%",
        creative: "Low",
        spend: "250",
        roas_assumption_mode: "historical_config_blended",
        custom_roas_assumption: "",
        gross_margin_pct: "",
      },
      {
        id: "tpl-f2",
        scenario_name: "Giữa phễu (MOFU)",
        funnel: "MOFU",
        retargeting: "Dynamic",
        audience: "Lookalike_1%",
        creative: "High",
        spend: "250",
        roas_assumption_mode: "historical_config_blended",
        custom_roas_assumption: "",
        gross_margin_pct: "",
      },
      {
        id: "tpl-f3",
        scenario_name: "Cuối phễu (BOFU)",
        funnel: "BOFU",
        retargeting: "Dynamic",
        audience: "Custom",
        creative: "High",
        spend: "250",
        roas_assumption_mode: "historical_config_blended",
        custom_roas_assumption: "",
        gross_margin_pct: "",
      },
    ],
  },
  {
    id: "by-budget",
    label: "So sánh 3 mức ngân sách ($200 · $300 · $420)",
    slots: [
      {
        id: "tpl-b1",
        scenario_name: "Ngân sách tiết kiệm ($200)",
        funnel: "BOFU",
        retargeting: "Dynamic",
        audience: "Custom",
        creative: "High",
        spend: "200",
        roas_assumption_mode: "historical_config_blended",
        custom_roas_assumption: "",
        gross_margin_pct: "",
      },
      {
        id: "tpl-b2",
        scenario_name: "Ngân sách tiêu chuẩn ($300)",
        funnel: "BOFU",
        retargeting: "Dynamic",
        audience: "Custom",
        creative: "High",
        spend: "300",
        roas_assumption_mode: "historical_config_blended",
        custom_roas_assumption: "",
        gross_margin_pct: "",
      },
      {
        id: "tpl-b3",
        scenario_name: "Ngân sách mở rộng ($420)",
        funnel: "BOFU",
        retargeting: "Dynamic",
        audience: "Custom",
        creative: "High",
        spend: "420",
        roas_assumption_mode: "historical_config_blended",
        custom_roas_assumption: "",
        gross_margin_pct: "",
      },
    ],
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

export const ScenarioComparePage: React.FC = () => {
  const { user } = useAuth();
  const caps = useMemo(() => getDecisionSupportCapabilities(user), [user]);

  const [slots, setSlots] = useState<readonly ScenarioDraftSlot[]>(INITIAL_SLOTS);
  const [nextSlotSeq, setNextSlotSeq] = useState(3);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [postState, setPostState] = useState<PostResultState<WhatIfCompareResponse>>(() =>
    createInitialPostResultState<WhatIfCompareResponse>()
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

  const markSlotsEdited = () => {
    editEpochRef.current += 1;
    const pending = abortRef.current;
    abortRef.current = null;
    pending?.abort();
    setValidationError(null);
    setPostState((prev) => invalidatePostResultOnEdit(prev));
  };

  const comparisonColumns = useMemo<readonly DataTableColumn<WhatIfScenarioResponse>[]>(
    () => [
      {
        key: "name",
        header: "Kịch bản & Cấu hình",
        render: (row) => (
          <div>
            <strong>{row.scenario_name}</strong>
            {row.scenario_inputs && (
              <div className="mono" style={{ fontSize: "var(--text-xs)" }}>
                {row.scenario_inputs.funnel} / {row.scenario_inputs.retargeting} /{" "}
                {row.scenario_inputs.audience} / {row.scenario_inputs.creative} ·{" "}
                {formatUsd(row.scenario_inputs.spend)}
              </div>
            )}
          </div>
        ),
      },
      {
        key: "hist",
        header: "Lịch sử thực tế (ROAS / Chi tiêu TB)",
        align: "right",
        render: (row) => (
          <div className="mono" style={{ fontSize: "var(--text-xs)" }}>
            <div>{formatRoas(row.historical_observed_baseline?.historical_blended_roas)}</div>
            <div>{formatUsd(row.historical_observed_baseline?.spend_mean)}</div>
          </div>
        ),
      },
      {
        key: "formula",
        header: "Công thức đối chiếu (ROAS / Doanh thu)",
        align: "right",
        render: (row) => (
          <div className="mono" style={{ fontSize: "var(--text-xs)" }}>
            <div>{formatRoas(row.simulated_reference_math?.reference_roas_used)}</div>
            <div>{formatUsd(row.simulated_reference_math?.simulated_revenue)}</div>
          </div>
        ),
      },
      {
        key: "ml",
        header: "Dự báo ML (ROAS / Chuyển đổi / Doanh thu)",
        align: "right",
        render: (row) => (
          <div className="mono" style={{ fontSize: "var(--text-xs)" }}>
            <div>
              <strong>{formatRoas(row.ml_prediction?.predicted_roas)}</strong> ·{" "}
              {formatDecimal(row.ml_prediction?.predicted_conversions)} chuyển đổi
            </div>
            <div>
              {formatUsd(row.ml_prediction?.derived_revenue)} (CPA{" "}
              {formatUsd(row.ml_prediction?.derived_cpa)})
            </div>
          </div>
        ),
      },
      {
        key: "decision",
        header: "Khuyến nghị",
        align: "center",
        render: (row) =>
          row.decision_engine ? (
            <DecisionStatusBadge status={row.decision_engine.status} />
          ) : (
            <span className="mono">—</span>
          ),
      },
      {
        key: "break_even",
        header: "Hòa vốn",
        align: "center",
        render: (row) => {
          const be = row.decision_engine?.break_even_analysis ?? null;
          const presentation = getBreakEvenPresentation(be);
          if (presentation.state === "assumption_required") {
            return <Badge variant="warning">Chưa đặt biên LN</Badge>;
          }
          if (presentation.state === "unknown") {
            return (
              <Badge variant="neutral">
                <span className="mono">Chưa rõ ({formatRoas(be?.break_even_roas)})</span>
              </Badge>
            );
          }
          return (
            <Badge variant={presentation.variant}>
              <span className="mono">{formatRoas(be?.break_even_roas)}</span>
            </Badge>
          );
        },
      },
      {
        key: "extrapolation",
        header: "Độ tin cậy",
        align: "right",
        render: (row) => (
          <div className="mono" style={{ fontSize: "var(--text-xs)" }}>
            <div>
              {row.scenario_reliability?.extrapolation_level === "NONE"
                ? "Trong biên lịch sử"
                : `Ngoại suy (${row.scenario_reliability?.extrapolation_level ?? "N/A"})`}
            </div>
          </div>
        ),
      },
    ],
    []
  );

  if (!caps.canCompareScenarios) {
    return (
      <AccessDeniedState
        moduleLabel="So sánh kịch bản"
        roleCode={user?.role_code ?? null}
        backHref="/internal/dashboard"
        backLabel="Quay về Dashboard"
      />
    );
  }

  const updateSlot = <K extends keyof ScenarioDraftSlot>(
    id: string,
    field: K,
    value: ScenarioDraftSlot[K]
  ) => {
    setSlots((prev) => prev.map((s) => (s.id === id ? { ...s, [field]: value } : s)));
    markSlotsEdited();
  };

  const handleAddSlot = () => {
    if (slots.length >= 6) return;
    const seq = nextSlotSeq;
    setNextSlotSeq(seq + 1);
    setSlots((prev) => [
      ...prev,
      {
        id: `slot-${seq}`,
        scenario_name: `Scenario ${String.fromCharCode(64 + Math.min(seq, 26))}`,
        funnel: "MOFU",
        retargeting: "Dynamic",
        audience: "Custom",
        creative: "High",
        spend: "300",
        roas_assumption_mode: "historical_config_blended",
        custom_roas_assumption: "",
        gross_margin_pct: "",
      },
    ]);
    markSlotsEdited();
  };

  const handleRemoveSlot = (id: string) => {
    if (slots.length <= 2) return;
    setSlots((prev) => prev.filter((s) => s.id !== id));
    markSlotsEdited();
  };

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setValidationError(null);

    const scenarios: WhatIfScenarioRequest[] = slots.map((slot) => ({
      scenario_name: slot.scenario_name.trim() || slot.id,
      funnel: slot.funnel,
      retargeting: slot.retargeting,
      audience: slot.audience,
      creative: slot.creative,
      spend: parseRequiredNumberInput(slot.spend),
      roas_assumption_mode: slot.roas_assumption_mode,
      custom_roas_assumption:
        slot.roas_assumption_mode === "custom_roas"
          ? parseRequiredNumberInput(slot.custom_roas_assumption)
          : null,
      prediction_mode: "configuration_estimate",
      gross_margin_pct: parseOptionalNumberInput(slot.gross_margin_pct),
    }));

    const errMsg = validateWhatIfCompareRequest({ scenarios });
    if (errMsg) {
      setValidationError(errMsg);
      return;
    }

    const previousController = abortRef.current;
    const controller = new AbortController();
    abortRef.current = controller;
    previousController?.abort();
    const requestEpoch = editEpochRef.current;

    setPostState(beginPostResultRequest<WhatIfCompareResponse>());
    try {
      const response = await decisionSupportService.compareWhatIfScenarios(
        { scenarios },
        controller.signal
      );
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
          mapDecisionSupportError(err, "Không thể so sánh các kịch bản.")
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

  return (
    <div className="stack-md">
      <PageHeader
        title="So sánh kịch bản ngân sách"
        subtitle="Chọn bộ kịch bản mẫu hoặc tự cấu hình từ 2 đến 6 phương án để đối chiếu song song ROAS, chuyển đổi và khuyến nghị hành động."
      />

      <form className="mip-dash-panel" onSubmit={handleSubmit} noValidate>
        <div className="mip-dash-panel-header">
          <div className="mip-dash-panel-heading">
            <h2 className="mip-dash-panel-title">
              Các phương án đối chiếu ({slots.length} / 6)
            </h2>
            <div className="ntx-wb-preset-row" style={{ marginTop: "6px" }}>
              {COMPARE_TEMPLATES.map((tpl) => (
                <button
                  key={tpl.id}
                  type="button"
                  className="ntx-wb-preset-btn"
                  disabled={isSubmitting}
                  onClick={() => {
                    setSlots(tpl.slots);
                    markSlotsEdited();
                  }}
                >
                  {tpl.label}
                </button>
              ))}
            </div>
          </div>
          <div className="mip-dash-panel-actions">
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={handleAddSlot}
              disabled={slots.length >= 6 || isSubmitting}
            >
              + Thêm phương án ({slots.length}/6)
            </button>
          </div>
        </div>

        <div className="stack-sm">
          {slots.map((slot, index) => (
            <div key={slot.id} className="mip-ds-slot-card">
              <div className="mip-crm-section-toolbar">
                <strong style={{ fontSize: "0.86rem" }}>Phương án #{index + 1}</strong>
                {slots.length > 2 && (
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => handleRemoveSlot(slot.id)}
                    disabled={isSubmitting}
                  >
                    Xóa
                  </button>
                )}
              </div>

              <div className="mip-ds-form-grid-3">
                <label htmlFor={`ds-compare-${slot.id}-name`} className="mip-crm-form-field">
                  <span className="mip-crm-form-label">Tên phương án</span>
                  <input
                    id={`ds-compare-${slot.id}-name`}
                    name={`compare_${slot.id}_scenario_name`}
                    type="text"
                    className="form-input mip-crm-input-compact"
                    value={slot.scenario_name}
                    onChange={(e) => updateSlot(slot.id, "scenario_name", e.target.value)}
                  />
                </label>

                <label htmlFor={`ds-compare-${slot.id}-spend`} className="mip-crm-form-field">
                  <span className="mip-crm-form-label">Ngân sách tuần ($) *</span>
                  <input
                    id={`ds-compare-${slot.id}-spend`}
                    name={`compare_${slot.id}_spend`}
                    type="number"
                    step="any"
                    min="0.01"
                    className="form-input mip-crm-input-compact mono"
                    value={slot.spend}
                    onChange={(e) => updateSlot(slot.id, "spend", e.target.value)}
                  />
                </label>

                <label htmlFor={`ds-compare-${slot.id}-funnel`} className="mip-crm-form-field">
                  <span className="mip-crm-form-label">Tầng phễu</span>
                  <select
                    id={`ds-compare-${slot.id}-funnel`}
                    name={`compare_${slot.id}_funnel`}
                    className="form-input mip-crm-select-compact"
                    value={slot.funnel}
                    onChange={(e) => updateSlot(slot.id, "funnel", e.target.value as DecisionFunnel)}
                  >
                    {DECISION_FUNNELS.map((o) => (
                      <option key={o} value={o}>
                        {FUNNEL_VI[o] ?? o}
                      </option>
                    ))}
                  </select>
                </label>

                <label htmlFor={`ds-compare-${slot.id}-retargeting`} className="mip-crm-form-field">
                  <span className="mip-crm-form-label">Nhắm lại</span>
                  <select
                    id={`ds-compare-${slot.id}-retargeting`}
                    name={`compare_${slot.id}_retargeting`}
                    className="form-input mip-crm-select-compact"
                    value={slot.retargeting}
                    onChange={(e) =>
                      updateSlot(slot.id, "retargeting", e.target.value as DecisionRetargeting)
                    }
                  >
                    {DECISION_RETARGETING.map((o) => (
                      <option key={o} value={o}>
                        {RETARGETING_VI[o] ?? o}
                      </option>
                    ))}
                  </select>
                </label>

                <label htmlFor={`ds-compare-${slot.id}-audience`} className="mip-crm-form-field">
                  <span className="mip-crm-form-label">Tệp đối tượng</span>
                  <select
                    id={`ds-compare-${slot.id}-audience`}
                    name={`compare_${slot.id}_audience`}
                    className="form-input mip-crm-select-compact"
                    value={slot.audience}
                    onChange={(e) =>
                      updateSlot(slot.id, "audience", e.target.value as DecisionAudience)
                    }
                  >
                    {DECISION_AUDIENCES.map((o) => (
                      <option key={o} value={o}>
                        {AUDIENCE_VI[o] ?? o}
                      </option>
                    ))}
                  </select>
                </label>

                <label htmlFor={`ds-compare-${slot.id}-creative`} className="mip-crm-form-field">
                  <span className="mip-crm-form-label">Cá nhân hóa</span>
                  <select
                    id={`ds-compare-${slot.id}-creative`}
                    name={`compare_${slot.id}_creative`}
                    className="form-input mip-crm-select-compact"
                    value={slot.creative}
                    onChange={(e) =>
                      updateSlot(slot.id, "creative", e.target.value as DecisionCreative)
                    }
                  >
                    {DECISION_CREATIVES.map((o) => (
                      <option key={o} value={o}>
                        {CREATIVE_VI[o] ?? o}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              <details className="ntx-wb-advanced">
                <summary>Tùy chọn nâng cao (Biên lợi nhuận gộp &amp; ROAS công thức)</summary>
                <div className="ntx-wb-advanced-body">
                  <div className="ntx-wb-grid-2">
                    <label htmlFor={`ds-compare-${slot.id}-roas-mode`} className="mip-crm-form-field">
                      <span className="mip-crm-form-label">Nguồn ROAS công thức</span>
                      <select
                        id={`ds-compare-${slot.id}-roas-mode`}
                        name={`compare_${slot.id}_roas_assumption_mode`}
                        className="form-input mip-crm-select-compact"
                        value={slot.roas_assumption_mode}
                        onChange={(e) =>
                          updateSlot(
                            slot.id,
                            "roas_assumption_mode",
                            e.target.value as RoasAssumptionMode
                          )
                        }
                      >
                        {ROAS_ASSUMPTION_MODES.map((o) => (
                          <option key={o} value={o}>
                            {o === "historical_config_blended"
                              ? "ROAS lịch sử cấu hình"
                              : o === "custom_roas"
                                ? "Tự nhập ROAS giả định"
                                : o}
                          </option>
                        ))}
                      </select>
                    </label>

                    {slot.roas_assumption_mode === "custom_roas" ? (
                      <label htmlFor={`ds-compare-${slot.id}-custom-roas`} className="mip-crm-form-field">
                        <span className="mip-crm-form-label">ROAS giả định (&ge; 0) *</span>
                        <input
                          id={`ds-compare-${slot.id}-custom-roas`}
                          name={`compare_${slot.id}_custom_roas_assumption`}
                          type="number"
                          step="any"
                          min="0"
                          className="form-input mip-crm-input-compact mono"
                          value={slot.custom_roas_assumption}
                          onChange={(e) =>
                            updateSlot(slot.id, "custom_roas_assumption", e.target.value)
                          }
                        />
                      </label>
                    ) : (
                      <label htmlFor={`ds-compare-${slot.id}-gross-margin`} className="mip-crm-form-field">
                        <span className="mip-crm-form-label">Biên lợi nhuận gộp (%)</span>
                        <input
                          id={`ds-compare-${slot.id}-gross-margin`}
                          name={`compare_${slot.id}_gross_margin_pct`}
                          type="number"
                          step="any"
                          min="0.01"
                          max="100"
                          className="form-input mip-crm-input-compact mono"
                          value={slot.gross_margin_pct}
                          onChange={(e) => updateSlot(slot.id, "gross_margin_pct", e.target.value)}
                          placeholder="Ví dụ: 45"
                        />
                      </label>
                    )}
                  </div>
                </div>
              </details>
            </div>
          ))}
        </div>

        {invalidatedByEdit && !result && !isSubmitting && !apiError && (
          <InlineFeedback
            variant="info"
            title="Danh sách phương án vừa thay đổi"
            message="Nhấn nút so sánh bên dưới để cập nhật bảng đối chiếu mới."
          />
        )}

        {validationError && (
          <InlineFeedback variant="warning" title="Kiểm tra danh sách phương án" message={validationError} />
        )}

        {apiError && <DecisionSupportErrorBanner error={apiError} />}

        <div className="mip-crm-form-actions">
          <button type="submit" className="btn btn-primary" disabled={isSubmitting}>
            {isSubmitting ? "Đang so sánh..." : `So sánh ${slots.length} phương án`}
          </button>
        </div>
      </form>

      {isSubmitting && (
        <div className="stack-md" role="status" aria-busy="true">
          <SkeletonBlock height="220px" />
        </div>
      )}

      {!isSubmitting && result && (
        <section className="mip-dash-panel" aria-label="Bảng so sánh song song các kịch bản">
          <div className="mip-dash-panel-header">
            <div className="mip-dash-panel-heading">
              <div className="mip-dash-panel-title-row">
                <h2 className="mip-dash-panel-title">
                  Bảng đối chiếu {result.scenario_count} phương án
                </h2>
                <EvidenceClassBadge nature="ACTUAL_HISTORICAL" />
                <EvidenceClassBadge nature="SIMULATED_FORMULA_MATH" />
                <EvidenceClassBadge nature="ESTIMATED_ML" />
              </div>
            </div>
          </div>

          <DataTable
            columns={comparisonColumns}
            rows={result.scenarios}
            getRowKey={(row, idx) => `${row.scenario_name}-${idx}`}
            ariaLabel="So sánh song song các kịch bản"
            emptyTitle="Không có phương án nào trả về"
            emptyDescription="Máy chủ trả về danh sách trống."
          />

          {result.comparison_notes.length > 0 && (
            <details className="ntx-wb-advanced">
              <summary>Ghi chú phân tích ({result.comparison_notes.length})</summary>
              <div className="ntx-wb-advanced-body">
                <ul className="mip-ml-list">
                  {result.comparison_notes.map((note, idx) => (
                    <li key={idx}>{note}</li>
                  ))}
                </ul>
              </div>
            </details>
          )}

          <GovernanceDisclaimerBox compact />
        </section>
      )}
    </div>
  );
};

export default ScenarioComparePage;
