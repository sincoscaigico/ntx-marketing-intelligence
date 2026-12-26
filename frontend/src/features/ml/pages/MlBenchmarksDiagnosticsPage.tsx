import React, { useEffect, useMemo, useState } from "react";
import {
  AccessDeniedState,
  DataTable,
  InlineFeedback,
  SkeletonBlock,
  Tabs,
  type DataTableColumn,
} from "../../../components/internal";
import { PageHeader } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import { ML_BENCHMARKS_LOCK_REASON, mlService } from "../../../services/mlService";
import { ApiClientError } from "../../../types/api";
import type { MlDiagnosticsData, MlEvaluationMetricBlock } from "../../../types/ml";
import {
  formatMlMetric,
  formatWapePct,
  mapMlApiError,
  MlErrorBanner,
  type MlErrorInfo,
} from "../components/MlShared";
import { getMlCapabilities } from "../mlAccess";

interface HorizonMetricRow {
  readonly modelKey: string;
  readonly mae: number | null;
  readonly rmse: number | null;
  readonly r2: number | null;
  readonly wape_pct: number | null;
}

function toHorizonRows(
  block: Readonly<Record<string, MlEvaluationMetricBlock>> | undefined
): readonly HorizonMetricRow[] {
  if (!block) return [];
  return Object.entries(block).map(([modelKey, m]) => ({
    modelKey,
    mae: m.mae ?? null,
    rmse: m.rmse ?? null,
    r2: m.r2 ?? null,
    wape_pct: m.wape_pct ?? null,
  }));
}

export const MlBenchmarksDiagnosticsPage: React.FC = () => {
  const { user } = useAuth();
  const caps = useMemo(() => getMlCapabilities(user), [user]);

  const [diagnostics, setDiagnostics] = useState<MlDiagnosticsData | null>(null);
  const [diagLoading, setDiagLoading] = useState(true);
  const [diagError, setDiagError] = useState<MlErrorInfo | null>(null);

  const [selectedHorizon, setSelectedHorizon] = useState<"1_week" | "4_week" | "12_week">("1_week");
  const [selectedTarget, setSelectedTarget] = useState<"conversions" | "roas">("conversions");
  const [reloadNonce, setReloadNonce] = useState(0);

  // Unit 3 (AC01-06): Decouple Diagnostics from Benchmarks completely.
  // Only `GET /api/v1/ml/diagnostics` is invoked here; Benchmarks is hard-locked
  // with zero automatic or manual call triggers.
  useEffect(() => {
    if (!caps.canReadDiagnostics) {
      setDiagLoading(false);
      return;
    }

    const controller = new AbortController();

    setDiagLoading(true);
    setDiagError(null);
    mlService
      .getDiagnostics(controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setDiagnostics(res);
        setDiagLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;
        setDiagnostics(null);
        setDiagError(mapMlApiError(err, "Không thể tải đánh giá đa tầm nhìn (/ml/diagnostics)."));
        setDiagLoading(false);
      });

    return () => controller.abort();
  }, [caps.canReadDiagnostics, reloadNonce]);

  const metricColumns = useMemo<readonly DataTableColumn<HorizonMetricRow>[]>(
    () => [
      {
        key: "model",
        header: "Mô hình / Baseline",
        render: (row) => <strong className="mono">{row.modelKey}</strong>,
      },
      {
        key: "r2",
        header: "R² (↑ Cao hơn tốt hơn)",
        align: "right",
        render: (row) => <span className="mono">{formatMlMetric(row.r2, 4)}</span>,
      },
      {
        key: "rmse",
        header: "RMSE (↓ Thấp hơn tốt hơn)",
        align: "right",
        render: (row) => <span className="mono">{formatMlMetric(row.rmse, 4)}</span>,
      },
      {
        key: "mae",
        header: "MAE (↓ Thấp hơn tốt hơn)",
        align: "right",
        render: (row) => <span className="mono">{formatMlMetric(row.mae, 4)}</span>,
      },
      {
        key: "wape",
        header: "WAPE % (↓ Thấp hơn tốt hơn)",
        align: "right",
        render: (row) => <span className="mono">{formatWapePct(row.wape_pct)}</span>,
      },
    ],
    []
  );

  if (!user || !caps.canReadDiagnostics) {
    return (
      <AccessDeniedState
        moduleLabel="Chẩn đoán & Khung đánh giá"
        roleCode={user?.role_code ?? null}
        backHref="/internal/ml"
        backLabel="Về Tổng quan dự báo"
      />
    );
  }

  const activeHorizonBlock =
    diagnostics?.multi_horizon_evaluation?.horizons?.[selectedHorizon] ?? null;
  const horizonConvRows =
    selectedHorizon === "1_week"
      ? toHorizonRows(activeHorizonBlock?.conversions)
      : selectedHorizon === "4_week"
        ? toHorizonRows(activeHorizonBlock?.conversions_cumulative_4w_scale)
        : toHorizonRows(activeHorizonBlock?.conversions_cumulative_12w_scale);
  const horizonWeeklyEqRows = toHorizonRows(activeHorizonBlock?.conversions_weekly_rate_equivalent);
  const horizonRoasRows = toHorizonRows(activeHorizonBlock?.roas);

  return (
    <div className="stack-lg">
      <PageHeader
        title="Chẩn đoán mô hình & Khung đánh giá (1 tuần / 4 tuần / 12 tuần)"
        subtitle="Đối chiếu chỉ số sai số của mô hình dự báo qua nhiều khung thời gian đánh giá."
        actions={
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setReloadNonce((n) => n + 1)}
          >
            Làm mới Diagnostics
          </button>
        }
      />

      <div className="mip-crm-section-toolbar">
        <div className="mip-dash-window-group" role="group" aria-label="Chọn tầm nhìn đánh giá">
          {(["1_week", "4_week", "12_week"] as const).map((h) => (
            <button
              key={h}
              type="button"
              className={`btn btn-sm ${selectedHorizon === h ? "btn-primary" : "btn-secondary"}`}
              aria-pressed={selectedHorizon === h}
              onClick={() => setSelectedHorizon(h)}
            >
              Horizon {h.replace("_", " ")}
            </button>
          ))}
        </div>

        <div className="mip-dash-window-group" role="group" aria-label="Chọn biến mục tiêu">
          {(["conversions", "roas"] as const).map((tgt) => (
            <button
              key={tgt}
              type="button"
              className={`btn btn-sm ${selectedTarget === tgt ? "btn-primary" : "btn-secondary"}`}
              aria-pressed={selectedTarget === tgt}
              onClick={() => setSelectedTarget(tgt)}
            >
              Target: {tgt.toUpperCase()}
            </button>
          ))}
        </div>
      </div>

      <section className="mip-dash-panel" aria-label="Kết quả Diagnostics và trạng thái Benchmarks">
        <Tabs
          ariaLabel="Phân tách kết quả Diagnostics và khu vực Benchmarks đang khóa"
          items={[
            {
              id: "horizons",
              label: "Evaluation Horizons & Poisson (M5.2)",
              content: diagLoading ? (
                <SkeletonBlock height="220px" />
              ) : diagError ? (
                <MlErrorBanner error={diagError} onRetry={() => setReloadNonce((n) => n + 1)} />
              ) : activeHorizonBlock ? (
                <div className="stack-md">
                  <dl className="mip-crm-dl">
                    <div>
                      <dt>Phân loại đánh giá</dt>
                      <dd>{activeHorizonBlock.evaluation_classification}</dd>
                    </div>
                    <div>
                      <dt>Cửa sổ tổng hợp</dt>
                      <dd>{activeHorizonBlock.aggregation_window}</dd>
                    </div>
                    <div>
                      <dt>Số cấu hình / Quan sát đánh giá</dt>
                      <dd className="mono">
                        {activeHorizonBlock.evaluated_configurations_count} configs / N=
                        {activeHorizonBlock.evaluated_observations_count}
                      </dd>
                    </div>
                    <div>
                      <dt>Biến mục tiêu</dt>
                      <dd>{activeHorizonBlock.prediction_target}</dd>
                    </div>
                  </dl>

                  <h3 style={{ fontSize: "var(--text-sm)", margin: 0 }}>
                    {selectedTarget === "conversions"
                      ? `Conversions (${selectedHorizon === "1_week" ? "Weekly Scale" : `${selectedHorizon} Cumulative Scale`})`
                      : `ROAS (${selectedHorizon} Mean Scale)`}
                  </h3>
                  <DataTable
                    columns={metricColumns}
                    rows={selectedTarget === "conversions" ? horizonConvRows : horizonRoasRows}
                    getRowKey={(r) => r.modelKey}
                    ariaLabel="Bảng chỉ số đánh giá đa tầm nhìn"
                    emptyTitle="Không có số liệu đánh giá"
                    emptyDescription="Không có bản ghi chỉ số cho tầm nhìn đã chọn."
                  />

                  {selectedTarget === "conversions" && horizonWeeklyEqRows.length > 0 && (
                    <div className="stack-xs">
                      <h3 style={{ fontSize: "var(--text-sm)", margin: 0 }}>
                        Quy đổi tương đương tốc độ tuần (weekly_rate_equivalent — dùng để đối chiếu chéo tầm nhìn)
                      </h3>
                      <DataTable
                        columns={metricColumns}
                        rows={horizonWeeklyEqRows}
                        getRowKey={(r) => `eq-${r.modelKey}`}
                        ariaLabel="Bảng chỉ số Conversions quy đổi theo tốc độ tuần"
                        emptyTitle="Không có dữ liệu quy đổi"
                        emptyDescription="Không áp dụng cho tầm nhìn 1 tuần."
                      />
                    </div>
                  )}

                  {diagnostics?.poisson_experiment?.production_governance_decision && (
                    <InlineFeedback
                      variant="info"
                      title={`Quyết định thực nghiệm Poisson (Giữ nguyên v${diagnostics.poisson_experiment.production_governance_decision.active_production_model_version})`}
                      message={diagnostics.poisson_experiment.production_governance_decision.rationale}
                    />
                  )}
                </div>
              ) : (
                <InlineFeedback
                  variant="info"
                  title="Chưa có dữ liệu tầm nhìn"
                  message="Backend không trả về dữ liệu cho tầm nhìn đánh giá đã chọn."
                />
              ),
            },
            {
              id: "benchmarks",
              label: "Track A & Track B Benchmarks (M5.3 — Tạm khóa)",
              content: (
                <div className="stack-md">
                  <InlineFeedback
                    variant="warning"
                    title="NTX Predictive Lab — M5.3 Benchmarks đang tạm khóa"
                    message={ML_BENCHMARKS_LOCK_REASON}
                  />
                  <InlineFeedback
                    variant="info"
                    title="Chính sách không hiển thị số liệu giả lập"
                    message="Hệ thống không tạo hoặc hiển thị số liệu Track A / Track B giả khi endpoint bị khóa. Chỉ số đánh giá đa tầm nhìn và kiểm định Poisson (M5.2) từ /api/v1/ml/diagnostics vẫn hoạt động độc lập tại tab Evaluation Horizons."
                  />
                </div>
              ),
            },
            {
              id: "verdicts",
              label: "Candidate Verdicts (Tạm khóa)",
              content: (
                <div className="stack-md">
                  <InlineFeedback
                    variant="warning"
                    title="NTX Predictive Lab — Candidate Verdicts đang tạm khóa"
                    message={ML_BENCHMARKS_LOCK_REASON}
                  />
                  <InlineFeedback
                    variant="info"
                    title="Phạm vi bảo vệ & cô lập"
                    message="Kết luận đánh giá ứng viên (model_selection_verdicts) phụ thuộc trực tiếp vào GET /api/v1/ml/benchmarks nên tạm ẩn để đảm bảo không phát sinh request tới endpoint đang khóa và không hiển thị dữ liệu giả. Khóa Frontend này chỉ mang tính bổ trợ và không thay thế kiểm soát phía Backend."
                  />
                </div>
              ),
            },
          ]}
        />
      </section>
    </div>
  );
};

export default MlBenchmarksDiagnosticsPage;

