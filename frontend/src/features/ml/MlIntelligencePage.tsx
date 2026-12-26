import React, { useEffect, useMemo, useState } from "react";
import {
  AccessDeniedState,
  DataTable,
  KpiCard,
  SkeletonBlock,
  Tabs,
  type DataTableColumn,
} from "../../components/internal";
import { Badge, PageHeader } from "../../components/ui/Primitives";
import { useAuth } from "../../context/AuthContext";
import { formatDateTimeShort, formatInteger, formatUsd } from "../../services/dashboardService";
import { mlService } from "../../services/mlService";
import { ApiClientError } from "../../types/api";
import type { MlModelRunSummary, MlRegistryOverviewData, MlWinnerEvaluation } from "../../types/dashboard";
import type { MlModelCatalogMetadata } from "../../types/ml";
import {
  formatMlMetric,
  formatWapePct,
  mapMlApiError,
  MlErrorBanner,
  type MlErrorInfo,
} from "./components/MlShared";
import { getMlCapabilities } from "./mlAccess";

export const MlIntelligencePage: React.FC = () => {
  const { user } = useAuth();
  const caps = useMemo(() => getMlCapabilities(user), [user]);

  const [registry, setRegistry] = useState<MlRegistryOverviewData | null>(null);
  const [registryLoading, setRegistryLoading] = useState(true);
  const [registryError, setRegistryError] = useState<MlErrorInfo | null>(null);

  const [metadata, setMetadata] = useState<MlModelCatalogMetadata | null>(null);
  const [metadataLoading, setMetadataLoading] = useState(true);
  const [metadataError, setMetadataError] = useState<MlErrorInfo | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);

  useEffect(() => {
    if (!caps.canReadRegistry) {
      setRegistryLoading(false);
      setMetadataLoading(false);
      return;
    }

    const controller = new AbortController();

    setRegistryLoading(true);
    setRegistryError(null);
    mlService
      .getRegistry(controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return;
        setRegistry(data);
        setRegistryLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;
        setRegistry(null);
        setRegistryError(mapMlApiError(err, "Không thể tải danh mục phiên bản mô hình."));
        setRegistryLoading(false);
      });

    setMetadataLoading(true);
    setMetadataError(null);
    mlService
      .getModelMetadata(controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return;
        setMetadata(data);
        setMetadataLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;
        setMetadata(null);
        setMetadataError(mapMlApiError(err, "Không thể tải siêu dữ liệu mô hình ML."));
        setMetadataLoading(false);
      });

    return () => controller.abort();
  }, [caps.canReadRegistry, reloadNonce]);

  const allRuns = useMemo<readonly MlModelRunSummary[]>(() => {
    if (!registry) return [];
    const list: MlModelRunSummary[] = [];
    if (registry.active_model_run) list.push(registry.active_model_run);
    for (const run of registry.inactive_model_runs ?? []) {
      list.push(run);
    }
    return list;
  }, [registry]);

  const registryColumns = useMemo<readonly DataTableColumn<MlModelRunSummary>[]>(
    () => [
      {
        key: "version",
        header: "Phiên bản mô hình",
        render: (row) => (
          <div style={{ display: "flex", gap: "6px", alignItems: "center", flexWrap: "wrap" }}>
            <strong className="mono">v{row.model_version}</strong>
            {row.is_active_runtime ? (
              <Badge variant="success">Đang hoạt động</Badge>
            ) : (
              <Badge variant="neutral">Lịch sử</Badge>
            )}
          </div>
        ),
      },
      {
        key: "status",
        header: "Trạng thái vận hành",
        render: (row) => (
          <div style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
            <span style={{ fontSize: "var(--text-xs)", fontWeight: 600 }}>
              {row.is_active_runtime ? "Mô hình chính thức" : "Phiên bản tham chiếu"}
            </span>
            <span style={{ fontSize: "11px", color: "var(--mip-int-text-muted)" }}>
              {row.live_inference_allowed
                ? "Sẵn sàng dự báo"
                : "Ngừng kích hoạt"}
            </span>
          </div>
        ),
      },
      {
        key: "dataset",
        header: "Dataset huấn luyện",
        render: (row) => (
          <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {row.dataset_version ?? "—"}
          </span>
        ),
      },
      {
        key: "trained_at",
        header: "Thời điểm huấn luyện",
        render: (row) => (
          <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {formatDateTimeShort(row.trained_at)}
          </span>
        ),
      },
      {
        key: "evals",
        header: "Bản ghi đánh giá",
        align: "right",
        render: (row) => <span className="mono">{formatInteger(row.evaluation_count)}</span>,
      },
    ],
    []
  );

  const winnerEvalColumns = useMemo<readonly DataTableColumn<MlWinnerEvaluation>[]>(
    () => [
      {
        key: "task",
        header: "Tác vụ & Biến mục tiêu",
        render: (row) => <strong className="mono">{row.task_key}</strong>,
      },
      {
        key: "algo",
        header: "Thuật toán",
        render: (row) => <Badge variant="primary">{row.algorithm_name}</Badge>,
      },
      {
        key: "split",
        header: "Tập đánh giá",
        render: (row) => <span className="mono">{row.evaluation_split}</span>,
      },
      {
        key: "r2",
        header: "R² (Cao hơn tốt hơn)",
        align: "right",
        render: (row) => <span className="mono">{formatMlMetric(row.r2, 4)}</span>,
      },
      {
        key: "rmse",
        header: "RMSE (Thấp hơn tốt hơn)",
        align: "right",
        render: (row) => <span className="mono">{formatMlMetric(row.rmse, 4)}</span>,
      },
      {
        key: "mae",
        header: "MAE (Thấp hơn tốt hơn)",
        align: "right",
        render: (row) => <span className="mono">{formatMlMetric(row.mae, 4)}</span>,
      },
      {
        key: "wape",
        header: "WAPE % (Thấp hơn tốt hơn)",
        align: "right",
        render: (row) => <span className="mono">{formatWapePct(row.wape_pct)}</span>,
      },
      {
        key: "beats",
        header: "Vượt Baseline",
        align: "right",
        render: (row) =>
          row.beats_baseline ? (
            <Badge variant="success">Có</Badge>
          ) : (
            <Badge variant="warning">Không</Badge>
          ),
      },
    ],
    []
  );

  if (!user || !caps.canReadRegistry) {
    return (
      <AccessDeniedState
        moduleLabel="Dự báo & Giải thích"
        roleCode={user?.role_code ?? null}
        backHref="/internal/dashboard"
      />
    );
  }

  const activeRun = registry?.active_model_run ?? null;
  const runtimeStatus = registry?.runtime_verification?.status ?? "UNKNOWN";

  return (
    <div className="stack-lg">
      <PageHeader
        title="Dự báo & Giải thích mô hình — Tổng quan"
        subtitle="Theo dõi phiên bản mô hình dự báo chiến dịch đang kích hoạt, thông số huấn luyện và độ chính xác kiểm định trên tập dữ liệu thực nghiệm."
        actions={
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setReloadNonce((n) => n + 1)}
          >
            Làm mới trạng thái
          </button>
        }
      />

      {/* Section 1: Registry KPI Overview */}
      {registryLoading ? (
        <div className="mip-dash-kpi-grid-4" role="status" aria-busy="true">
          <SkeletonBlock height="96px" />
          <SkeletonBlock height="96px" />
          <SkeletonBlock height="96px" />
          <SkeletonBlock height="96px" />
        </div>
      ) : registryError ? (
        <MlErrorBanner error={registryError} onRetry={() => setReloadNonce((n) => n + 1)} />
      ) : registry ? (
        <div className="mip-dash-kpi-grid-4">
          <KpiCard
            label="Mô hình đang hoạt động"
            value={activeRun ? `v${activeRun.model_version}` : "Chưa kích hoạt"}
            helperText={
              activeRun
                ? `Huấn luyện: ${formatDateTimeShort(activeRun.trained_at)}`
                : "Chưa có phiên bản hoạt động"
            }
          />
          <KpiCard
            label="Xác thực tệp mô hình"
            value={runtimeStatus === "VERIFIED" ? "Đã xác thực" : runtimeStatus}
            helperText={
              runtimeStatus === "VERIFIED"
                ? "Toàn vẹn tệp mô hình hợp lệ"
                : registry.runtime_verification?.detail ?? "Chưa xác thực"
            }
          />
          <KpiCard
            label="Phiên bản mô hình"
            value={formatInteger(registry.total_model_runs)}
            helperText={`${registry.inactive_model_runs.length} phiên bản lịch sử`}
          />
          <KpiCard
            label="Lượt kiểm định"
            value={formatInteger(registry.total_evaluations)}
            helperText="Tổng kết quả đánh giá đã lưu"
          />
        </div>
      ) : null}

      {/* Section 2: Registry + Winner Evaluations + Metadata Tabs */}
      <section className="mip-dash-panel" aria-label="Chi tiết danh sách mô hình và siêu dữ liệu">
        <Tabs
          ariaLabel="Nội dung danh sách mô hình và đánh giá"
          items={[
            {
              id: "registry",
              label: `Danh sách mô hình (${allRuns.length})`,
              content: (
                <div className="stack-md">
                  <DataTable
                    columns={registryColumns}
                    rows={allRuns}
                    getRowKey={(row) => row.model_run_id}
                    ariaLabel="Danh sách các phiên bản mô hình"
                    isLoading={registryLoading}
                    emptyTitle="Chưa có phiên bản mô hình nào"
                    emptyDescription="Hệ thống chưa ghi nhận phiên bản mô hình nào."
                  />
                </div>
              ),
            },
            {
              id: "winners",
              label: `Kết quả đánh giá (${activeRun?.selected_winner_evaluations.length ?? 0})`,
              content: (
                <div className="stack-md">
                  <DataTable
                    columns={winnerEvalColumns}
                    rows={activeRun?.selected_winner_evaluations ?? []}
                    getRowKey={(row) => `${row.task_key}-${row.evaluation_split}`}
                    ariaLabel="Kết quả đánh giá của mô hình đang kích hoạt"
                    isLoading={registryLoading}
                    emptyTitle="Chưa có kết quả đánh giá"
                    emptyDescription="Chưa có dữ liệu đánh giá cho phiên bản hiện tại."
                  />
                </div>
              ),
            },
            {
              id: "metadata",
              label: "Thông số & Phạm vi",
              content: metadataLoading ? (
                <SkeletonBlock height="200px" />
              ) : metadataError ? (
                <MlErrorBanner error={metadataError} onRetry={() => setReloadNonce((n) => n + 1)} />
              ) : metadata ? (
                <div className="stack-md">
                  <dl className="mip-crm-dl">
                    <div>
                      <dt>Phiên bản & Trạng thái Artifact</dt>
                      <dd className="mono">
                        v{metadata.model_version} · {metadata.status}
                      </dd>
                    </div>
                    <div>
                      <dt>Mã kiểm tra tệp mô hình</dt>
                      <dd className="mono" style={{ fontSize: "11px" }}>
                        {metadata.artifact_sha256}
                      </dd>
                    </div>
                    <div>
                      <dt>Mã kiểm tra dữ liệu huấn luyện</dt>
                      <dd className="mono" style={{ fontSize: "11px" }}>
                        {metadata.training_data_sha256}
                      </dd>
                    </div>
                    {metadata.dataset_summary && (
                      <>
                        <div>
                          <dt>Quy mô tập huấn luyện gốc</dt>
                          <dd className="mono">
                            {formatInteger(metadata.dataset_summary.total_rows)} dòng (
                            {metadata.dataset_summary.campaign_configurations} configs ×{" "}
                            {metadata.dataset_summary.weeks_per_configuration} tuần)
                          </dd>
                        </div>
                        <div>
                          <dt>Biên độ Spend lịch sử quan sát</dt>
                          <dd className="mono">
                            {formatUsd(metadata.dataset_summary.global_spend_min)} →{" "}
                            {formatUsd(metadata.dataset_summary.global_spend_max)} (TB{" "}
                            {formatUsd(metadata.dataset_summary.global_spend_mean)})
                          </dd>
                        </div>
                        <div>
                          <dt>Biên độ Audience Size lịch sử</dt>
                          <dd className="mono">
                            {formatInteger(metadata.dataset_summary.global_audience_size_min)} →{" "}
                            {formatInteger(metadata.dataset_summary.global_audience_size_max)}
                          </dd>
                        </div>
                      </>
                    )}
                  </dl>

                  {metadata.validation_protocol && (
                    <div className="mip-crm-message-box">
                      <div className="mip-crm-form-label">Giao thức kiểm định & Chống rò rỉ dữ liệu</div>
                      <p style={{ margin: 0, fontSize: "var(--text-xs)" }}>
                        {metadata.validation_protocol.primary_split}
                      </p>
                      {metadata.validation_protocol.leakage_controls && (
                        <ul className="mip-ml-list">
                          {metadata.validation_protocol.leakage_controls.map((item, idx) => (
                            <li key={idx}>{item}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}

                  {metadata.limitations && metadata.limitations.length > 0 && (
                    <div className="mip-crm-message-box">
                      <div className="mip-crm-form-label">Giới hạn mô hình đã công bố (Model Limitations)</div>
                      <ul className="mip-ml-list">
                        {metadata.limitations.map((lim, idx) => (
                          <li key={idx}>{lim}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              ) : null,
            },
          ]}
        />
      </section>
    </div>
  );
};

export default MlIntelligencePage;
