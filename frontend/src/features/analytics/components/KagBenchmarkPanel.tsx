import React, { useEffect, useState } from "react";
import { DataTable, InlineFeedback, SkeletonBlock, type DataTableColumn } from "../../../components/internal";
import { Badge } from "../../../components/ui/Primitives";
import { analyticsService } from "../../../services/analyticsService";
import { formatInteger, formatPercent, formatUsd } from "../../../services/dashboardService";
import type {
  KagBenchmarkReport,
  KagPredictionOptions,
  KagPredictResponse,
  KagSegmentBreakdownRow,
  KagTargetingRecommendation,
} from "../../../types/analytics";

interface MlRow {
  readonly model: string;
  readonly target: string;
  readonly mae: number;
  readonly rmse: number;
  readonly r2: number;
  readonly wape: number;
  readonly isWinner: boolean;
}

const MODEL_LABELS: Readonly<Record<string, string>> = {
  baseline_global_mean: "Trung bình toàn cục (Baseline)",
  ridge_alpha_1: "Ridge (α = 1.0)",
  ridge_alpha_10: "Ridge (α = 10.0)",
  poisson_alpha_0_1: "Poisson Regressor (α = 0.1)",
  random_forest: "Random Forest",
  gradient_boosting: "Gradient Boosting",
};

export const KagBenchmarkPanel: React.FC = () => {
  const [report, setReport] = useState<KagBenchmarkReport | null>(null);
  const [options, setOptions] = useState<KagPredictionOptions | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [dim, setDim] = useState<"by_campaign" | "by_age" | "by_gender">("by_campaign");

  const [campaignId, setCampaignId] = useState("936");
  const [age, setAge] = useState("30-34");
  const [gender, setGender] = useState("M");
  const [interest, setInterest] = useState("15");
  const [spentUsd, setSpentUsd] = useState("50");
  const [predicting, setPredicting] = useState(false);
  const [predictError, setPredictError] = useState<string | null>(null);
  const [predictResult, setPredictResult] = useState<KagPredictResponse | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setErrorMsg(null);
    Promise.all([
      analyticsService.getExternalKagBenchmark(controller.signal),
      analyticsService.getKagPredictionOptions(controller.signal).catch(() => null),
    ])
      .then(([data, opts]) => {
        if (!controller.signal.aborted) {
          setReport(data);
          setOptions(opts);
          setLoading(false);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setErrorMsg("Không thể tải dữ liệu đối chứng Facebook Ads (KAG).");
          setLoading(false);
        }
      });
    return () => controller.abort();
  }, []);

  const handlePredict = async (e: React.FormEvent) => {
    e.preventDefault();
    const numericSpent = Number(spentUsd);
    if (!Number.isFinite(numericSpent) || numericSpent <= 0 || numericSpent > 1000) {
      setPredictError("Ngân sách cần nằm trong khoảng từ $1 đến $1,000.");
      return;
    }
    setPredicting(true);
    setPredictError(null);
    try {
      const res = await analyticsService.predictKagTargeting({
        campaign_id: campaignId,
        age,
        gender,
        interest,
        spent_usd: numericSpent,
      });
      setPredictResult(res);
    } catch {
      setPredictError("Không thể chạy dự báo KAG. Vui lòng thử lại.");
    } finally {
      setPredicting(false);
    }
  };

  if (loading) return <SkeletonBlock height="220px" />;
  if (errorMsg || !report) {
    return (
      <InlineFeedback
        variant="warning"
        title="Chưa tải được dữ liệu đối chứng KAG"
        message={errorMsg ?? "Dữ liệu chưa sẵn sàng."}
      />
    );
  }

  const k = report.kpis;
  const segRows = report.breakdowns[dim];

  const segColumns: readonly DataTableColumn<KagSegmentBreakdownRow>[] = [
    {
      key: "segment",
      header: dim === "by_campaign" ? "Mã chiến dịch" : dim === "by_age" ? "Nhóm tuổi" : "Giới tính",
      render: (r) => <strong>{r.segment}</strong>,
    },
    { key: "impressions", header: "Impressions", align: "right", render: (r) => <span className="mono">{formatInteger(r.impressions)}</span> },
    { key: "clicks", header: "Clicks", align: "right", render: (r) => <span className="mono">{formatInteger(r.clicks)}</span> },
    { key: "ctr", header: "CTR thật", align: "right", render: (r) => <span className="mono">{r.weighted_ctr_pct.toFixed(4)}%</span> },
    { key: "spent", header: "Chi tiêu", align: "right", render: (r) => <span className="mono">{formatUsd(r.spent_usd)}</span> },
    { key: "enq", header: "Lead (Enquiry)", align: "right", render: (r) => <span className="mono">{formatInteger(r.total_conversions)}</span> },
    { key: "app", header: "Chốt đơn (Approved)", align: "right", render: (r) => <span className="mono">{formatInteger(r.approved_conversions)}</span> },
    { key: "cvr", header: "CVR (Click→Lead)", align: "right", render: (r) => <span className="mono">{formatPercent(r.cvr_pct, true)}</span> },
    { key: "cpa", header: "CPA chốt đơn", align: "right", render: (r) => <span className="mono">{r.cpa_approved_usd !== null ? formatUsd(r.cpa_approved_usd) : "N/A"}</span> },
  ];

  const mlRows: MlRow[] = [];
  for (const [tKey, tLabel] of [
    ["total_conversion", "Total Conversion (Lead)"],
    ["approved_conversion", "Approved Conversion (Chốt đơn)"],
  ] as const) {
    const block = report.ml_benchmark[tKey];
    for (const [mKey, mVal] of Object.entries(block.holdout_test20)) {
      mlRows.push({
        model: MODEL_LABELS[mKey] ?? mKey,
        target: tLabel,
        mae: mVal.mae,
        rmse: mVal.rmse,
        r2: mVal.r2,
        wape: mVal.wape_pct,
        isWinner: mKey === block.selected_by_5fold_cv_rmse,
      });
    }
  }

  const mlColumns: readonly DataTableColumn<MlRow>[] = [
    { key: "target", header: "Mục tiêu", render: (r) => <span>{r.target}</span> },
    {
      key: "model",
      header: "Mô hình (Holdout 20%)",
      render: (r) => (
        <span style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}>
          <strong>{r.model}</strong>
          {r.isWinner && <Badge variant="success">Chọn theo 5-Fold CV</Badge>}
        </span>
      ),
    },
    { key: "mae", header: "MAE", align: "right", render: (r) => <span className="mono">{r.mae.toFixed(4)}</span> },
    { key: "rmse", header: "RMSE", align: "right", render: (r) => <span className="mono">{r.rmse.toFixed(4)}</span> },
    { key: "r2", header: "R²", align: "right", render: (r) => <span className="mono">{r.r2.toFixed(4)}</span> },
    { key: "wape", header: "WAPE (%)", align: "right", render: (r) => <span className="mono">{r.wape.toFixed(2)}%</span> },
  ];

  const recColumns: readonly DataTableColumn<KagTargetingRecommendation>[] = [
    {
      key: "seg",
      header: "Phân khúc đề xuất",
      render: (r) => (
        <span style={{ display: "inline-flex", alignItems: "center", gap: "6px", flexWrap: "wrap" }}>
          <strong>
            Tuổi {r.age} · {r.gender === "M" ? "Nam" : "Nữ"} · Sở thích #{r.interest}
          </strong>
          {r.is_selected && <Badge variant="info">Đang chọn</Badge>}
        </span>
      ),
    },
    {
      key: "ads",
      header: "Mẫu lịch sử",
      align: "right",
      render: (r) => <span className="mono">{r.historical_interest_ads} mẫu</span>,
    },
    {
      key: "tot",
      header: "Lead dự kiến",
      align: "right",
      render: (r) => <span className="mono">{r.predicted_total_conversion.toFixed(2)}</span>,
    },
    {
      key: "app",
      header: "Đơn duyệt dự kiến",
      align: "right",
      render: (r) => (
        <span className="mono" style={{ fontWeight: 700, color: "#0f766e" }}>
          {r.predicted_approved_conversion.toFixed(2)}
        </span>
      ),
    },
    {
      key: "cpa",
      header: "CPA đơn duyệt",
      align: "right",
      render: (r) => (
        <span className="mono">
          {r.estimated_cpa_approved_usd !== null ? formatUsd(r.estimated_cpa_approved_usd) : "N/A"}
        </span>
      ),
    },
    {
      key: "uplift",
      header: "Chênh lệch",
      align: "right",
      render: (r) => (
        <span className="mono" style={{ color: r.uplift_approved_vs_selected > 0 ? "#0f766e" : "var(--mip-int-text-muted)" }}>
          {r.uplift_approved_vs_selected >= 0 ? "+" : ""}
          {r.uplift_approved_vs_selected.toFixed(2)} đơn
        </span>
      ),
    },
  ];

  const campaignOptions = options?.campaigns ?? ["916", "936", "1178"];
  const ageOptions = options?.ages ?? ["30-34", "35-39", "40-44", "45-49"];
  const genderOptions = options?.genders ?? ["F", "M"];
  const interestOptions = options?.interests ?? ["10", "15", "16", "18", "20", "27", "28", "29", "32", "63"];

  return (
    <div className="stack-md">
      <div className="mip-dash-panel">
        <div className="mip-dash-panel-title-row">
          <h2 className="mip-dash-panel-title">{report.dataset_name}</h2>
          <Badge variant="info">
            <span className="mono">{formatInteger(k.row_count)} quảng cáo · 0% PII</span>
          </Badge>
        </div>
        <p className="mip-dash-panel-subtitle">
          Bộ dữ liệu quảng cáo thực tế có đầy đủ lượt hiển thị (Impressions), lượt nhấp (Clicks) và phân tách hai tầng chuyển đổi (Enquiry vs Approved Sale), giúp bổ sung các chỉ số phễu mà tập dữ liệu chiến dịch chính chưa có.
        </p>

        <div
          className="ntx-kpi-strip"
          style={{ marginTop: "12px", gridTemplateColumns: "repeat(5, minmax(0, 1fr))" }}
        >
          <div className="ntx-kpi-cell">
            <span className="ntx-kpi-cell-label">Tổng lượt hiển thị</span>
            <span className="ntx-kpi-cell-val">{formatInteger(k.total_impressions)}</span>
            <span className="ntx-kpi-cell-sub">CPM: {formatUsd(k.blended_cpm_usd)}</span>
          </div>
          <div className="ntx-kpi-cell">
            <span className="ntx-kpi-cell-label">Lượt nhấp &amp; CTR thật</span>
            <span className="ntx-kpi-cell-val" style={{ color: "#1d4ed8" }}>
              {formatInteger(k.total_clicks)}
            </span>
            <span className="ntx-kpi-cell-sub">
              CTR gộp: {k.weighted_ctr_pct.toFixed(4)}% · CPC: {formatUsd(k.blended_cpc_usd)}
            </span>
          </div>
          <div className="ntx-kpi-cell">
            <span className="ntx-kpi-cell-label">Tổng chi tiêu</span>
            <span className="ntx-kpi-cell-val">{formatUsd(k.total_spent_usd)}</span>
            <span className="ntx-kpi-cell-sub">{k.unique_campaigns} chiến dịch · {k.unique_interests} nhóm sở thích</span>
          </div>
          <div className="ntx-kpi-cell">
            <span className="ntx-kpi-cell-label">Lead (Total Conversion)</span>
            <span className="ntx-kpi-cell-val" style={{ color: "#0f766e" }}>
              {formatInteger(k.total_conversions_enquiries)}
            </span>
            <span className="ntx-kpi-cell-sub">CVR: {k.click_to_enquiry_cvr_pct.toFixed(2)}% · CPA: {formatUsd(k.blended_cpa_enquiry_usd)}</span>
          </div>
          <div className="ntx-kpi-cell">
            <span className="ntx-kpi-cell-label">Chốt đơn (Approved)</span>
            <span className="ntx-kpi-cell-val" style={{ color: "#0f766e" }}>
              {formatInteger(k.approved_conversions_sales)}
            </span>
            <span className="ntx-kpi-cell-sub">
              Tỷ lệ duyệt: {k.enquiry_to_approved_rate_pct.toFixed(2)}% · CPA: {formatUsd(k.blended_cpa_approved_usd)}
            </span>
          </div>
        </div>
      </div>

      <section className="mip-dash-panel" aria-label="Dự báo và gợi ý nhắm mục tiêu Facebook Ads">
        <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
          <h3 className="mip-dash-panel-title">Dự báo &amp; Gợi ý thử nghiệm nhắm mục tiêu (Facebook Ads)</h3>
          <p className="mip-dash-panel-subtitle">
            Chức năng mở rộng trên dữ liệu quảng cáo Facebook (KAG): nhập nhóm nhân khẩu học, sở thích và mức chi tiêu tham chiếu để ước lượng và gợi ý 3 phân khúc thử nghiệm (lưu ý Spent là chi tiêu thực tế sau chạy, tương quan r = 0,993 với Clicks).
          </p>
        </div>

        <form onSubmit={handlePredict} className="stack-md">
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))",
              gap: "10px",
              alignItems: "end",
            }}
          >
            <div className="mip-crm-form-field">
              <label htmlFor="kag-camp" className="mip-crm-form-label">Chiến dịch</label>
              <select
                id="kag-camp"
                className="form-input mip-crm-select-compact"
                value={campaignId}
                onChange={(e) => setCampaignId(e.target.value)}
                disabled={predicting}
              >
                {campaignOptions.map((c) => (
                  <option key={c} value={c}>Chiến dịch {c}</option>
                ))}
              </select>
            </div>

            <div className="mip-crm-form-field">
              <label htmlFor="kag-age" className="mip-crm-form-label">Độ tuổi</label>
              <select
                id="kag-age"
                className="form-input mip-crm-select-compact"
                value={age}
                onChange={(e) => setAge(e.target.value)}
                disabled={predicting}
              >
                {ageOptions.map((a) => (
                  <option key={a} value={a}>{a} tuổi</option>
                ))}
              </select>
            </div>

            <div className="mip-crm-form-field">
              <label htmlFor="kag-gender" className="mip-crm-form-label">Giới tính</label>
              <select
                id="kag-gender"
                className="form-input mip-crm-select-compact"
                value={gender}
                onChange={(e) => setGender(e.target.value)}
                disabled={predicting}
              >
                {genderOptions.map((g) => (
                  <option key={g} value={g}>{g === "M" ? "Nam (M)" : "Nữ (F)"}</option>
                ))}
              </select>
            </div>

            <div className="mip-crm-form-field">
              <label htmlFor="kag-interest" className="mip-crm-form-label">Nhóm sở thích</label>
              <select
                id="kag-interest"
                className="form-input mip-crm-select-compact"
                value={interest}
                onChange={(e) => setInterest(e.target.value)}
                disabled={predicting}
              >
                {interestOptions.map((intr) => (
                  <option key={intr} value={intr}>Nhóm #{intr}</option>
                ))}
              </select>
            </div>

            <div className="mip-crm-form-field">
              <label htmlFor="kag-spent" className="mip-crm-form-label">Ngân sách (USD)</label>
              <input
                id="kag-spent"
                type="number"
                min="1"
                max="1000"
                step="1"
                className="form-input mip-crm-input-compact"
                value={spentUsd}
                onChange={(e) => setSpentUsd(e.target.value)}
                disabled={predicting}
              />
            </div>

            <div>
              <button type="submit" className="btn btn-primary btn-sm" disabled={predicting} style={{ width: "100%" }}>
                {predicting ? "Đang dự báo..." : "Dự báo & Gợi ý"}
              </button>
            </div>
          </div>

          {predictError && (
            <InlineFeedback variant="error" title="Dữ liệu chưa hợp lệ" message={predictError} />
          )}
        </form>

        {predictResult && (
          <div className="stack-md" style={{ marginTop: "14px" }}>
            <div className="ntx-kpi-strip ntx-kpi-strip-4">
              <div className="ntx-kpi-cell">
                <span className="ntx-kpi-cell-label">Lead dự kiến (Enquiry)</span>
                <span className="ntx-kpi-cell-val">{predictResult.prediction.total_conversion.toFixed(2)}</span>
                <span className="ntx-kpi-cell-sub">
                  Khoảng {predictResult.prediction.total_conversion_interval.low.toFixed(2)} – {predictResult.prediction.total_conversion_interval.high.toFixed(2)} ({predictResult.prediction.total_conversion_interval.basis})
                </span>
              </div>
              <div className="ntx-kpi-cell">
                <span className="ntx-kpi-cell-label">Đơn duyệt dự kiến (Approved)</span>
                <span className="ntx-kpi-cell-val" style={{ color: "#0f766e" }}>
                  {predictResult.prediction.approved_conversion.toFixed(2)}
                </span>
                <span className="ntx-kpi-cell-sub">
                  Khoảng {predictResult.prediction.approved_conversion_interval.low.toFixed(2)} – {predictResult.prediction.approved_conversion_interval.high.toFixed(2)} ({predictResult.prediction.approved_conversion_interval.basis})
                </span>
              </div>
              <div className="ntx-kpi-cell">
                <span className="ntx-kpi-cell-label">CPA đơn duyệt ước tính</span>
                <span className="ntx-kpi-cell-val">
                  {predictResult.prediction.estimated_cpa_approved_usd !== null
                    ? formatUsd(predictResult.prediction.estimated_cpa_approved_usd)
                    : "N/A"}
                </span>
                <span className="ntx-kpi-cell-sub">
                  CPA Enquiry: {predictResult.prediction.estimated_cpa_enquiry_usd !== null ? formatUsd(predictResult.prediction.estimated_cpa_enquiry_usd) : "N/A"}
                </span>
              </div>
              <div className="ntx-kpi-cell">
                <span className="ntx-kpi-cell-label">Ước lượng phễu tham chiếu</span>
                <span className="ntx-kpi-cell-val" style={{ color: "#1d4ed8" }}>
                  {formatInteger(predictResult.funnel_reference.estimated_clicks)} clicks
                </span>
                <span className="ntx-kpi-cell-sub">
                  ~{formatInteger(predictResult.funnel_reference.estimated_impressions)} hiển thị (CPM {formatUsd(predictResult.funnel_reference.blended_cpm_usd)})
                </span>
              </div>
            </div>

            {predictResult.warnings.length > 0 && (
              <InlineFeedback
                variant="warning"
                title="Cảnh báo rủi ro & phạm vi dữ liệu"
                message={predictResult.warnings.join(" ")}
              />
            )}

            <div>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", flexWrap: "wrap", marginBottom: "8px" }}>
                <strong style={{ fontSize: "var(--text-sm)" }}>
                  3 phân khúc gợi ý thử nghiệm cho Chiến dịch {predictResult.input.campaign_id} ({formatUsd(predictResult.input.spent_usd)})
                </strong>
                <span style={{ fontSize: "var(--text-xs)", color: "var(--mip-int-text-muted)" }}>
                  Quét {predictResult.combinations_evaluated} tổ hợp từ các nhóm sở thích có mẫu lịch sử dày (≥33 mẫu)
                </span>
              </div>
              <DataTable
                columns={recColumns}
                rows={predictResult.top_recommendations}
                getRowKey={(r) => `${r.campaign_id}-${r.age}-${r.gender}-${r.interest}`}
                ariaLabel="Top 3 phân khúc mục tiêu đề xuất"
              />
            </div>
          </div>
        )}
      </section>

      <section className="mip-dash-panel">
        <div className="mip-dash-panel-header">
          <div className="mip-dash-panel-heading">
            <h3 className="mip-dash-panel-title">Phân rã phễu thực tế (Impressions → Clicks → Lead → Chốt đơn)</h3>
          </div>
          <div style={{ display: "flex", gap: "6px" }}>
            {(
              [
                ["by_campaign", "Theo chiến dịch"],
                ["by_age", "Theo độ tuổi"],
                ["by_gender", "Theo giới tính"],
              ] as const
            ).map(([kDim, lbl]) => (
              <button
                key={kDim}
                type="button"
                className={`btn btn-sm ${dim === kDim ? "btn-primary" : "btn-secondary"}`}
                onClick={() => setDim(kDim)}
              >
                {lbl}
              </button>
            ))}
          </div>
        </div>
        <DataTable columns={segColumns} rows={segRows} getRowKey={(r) => r.segment} />
      </section>

      <section className="mip-dash-panel">
        <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
          <h3 className="mip-dash-panel-title">Kiểm chứng chéo mô hình ML (Chống rò rỉ: loại Impressions &amp; Clicks)</h3>
          <p className="mip-dash-panel-subtitle">
            Chỉ dùng cấu hình mục tiêu và chi tiêu (Spent) để dự báo trước khi chạy; Ridge tiếp tục vượt Random Forest, Gradient Boosting và Poisson trên Holdout 20%.
          </p>
        </div>
        <DataTable columns={mlColumns} rows={mlRows} getRowKey={(r) => `${r.target}-${r.model}`} />
      </section>
    </div>
  );
};
