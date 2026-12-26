import React, { useMemo } from "react";
import {
  DataTable,
  InlineFeedback,
  KpiCard,
  Tabs,
  type DataTableColumn,
} from "../../../components/internal";
import { Badge } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import {
  dashboardService,
  formatDateShort,
  formatInteger,
  formatPercent,
  formatRoas,
  formatUsd,
} from "../../../services/dashboardService";
import { CAPABILITY_PERMISSIONS } from "../../../services/permissions";
import type {
  AnonymousLeadFunnelServiceItem,
  AnonymousLeadFunnelSourceItem,
  AnonymousLeadFunnelStageItem,
  DatasetImportItem,
  FunnelAnalyticsItem,
  MlWinnerEvaluation,
} from "../../../types/dashboard";
import { DashboardPanel } from "../DashboardWidgetShell";
import { useDashboardWidget } from "../useDashboardWidget";

export const AnalyticsSummaryPanel: React.FC<{
  readonly title?: string;
  readonly subtitle?: string;
}> = ({
  title = "Tổng quan hiệu suất chiến dịch (Marketing Analytics)",
  subtitle = "Chỉ số tổng hợp từ dataset chiến dịch đang kích hoạt (cấp campaign-week).",
}) => {
  const { hasPermission, canAccessModule } = useAuth();
  const canReadAnalytics = hasPermission(CAPABILITY_PERMISSIONS.analyticsCampaignRead);

  const state = useDashboardWidget(
    canReadAnalytics,
    (signal) => dashboardService.getAnalyticsSummary(signal),
    []
  );

  const metaText =
    state.status === "ready" && state.data
      ? [
          state.data.metadata.period_start && state.data.metadata.period_end
            ? `Chu kỳ dữ liệu: ${state.data.metadata.period_start} → ${state.data.metadata.period_end}`
            : null,
          state.data.metadata.dataset_lineage?.dataset_version
            ? `Dataset active: ${state.data.metadata.dataset_lineage.dataset_version}`
            : null,
        ]
          .filter(Boolean)
          .join(" | ") || undefined
      : undefined;

  return (
    <DashboardPanel
      title={title}
      subtitle={subtitle}
      metaText={metaText}
      actionLink={
        canAccessModule("analytics")
          ? { to: "/internal/analytics", label: "Mở Phân tích chiến dịch" }
          : undefined
      }
      state={state}
      skeletonHeight="140px"
    >
      {(summary) => {
        const d = summary.data;
        if (d.total_records === 0) {
          return (
            <InlineFeedback
              variant="info"
              title="Chưa có dữ liệu chiến dịch"
              message="Hiện chưa có dữ liệu chiến dịch tuần nào để tổng hợp chỉ số."
            />
          );
        }

        return (
          <div className="stack-md">
            <div className="mip-dash-kpi-grid-3">
              <KpiCard
                label="Tổng chi tiêu"
                value={formatUsd(d.total_spend)}
                helperText={`${formatInteger(d.total_campaigns)} cấu hình · ${formatInteger(d.total_records)} tuần`}
              />
              <KpiCard
                label="Tổng lượt chuyển đổi"
                value={formatInteger(d.total_conversions)}
                helperText="Lượt chuyển đổi thực tế"
              />
              <KpiCard
                label="Doanh thu ước tính"
                value={formatUsd(d.total_revenue)}
                helperText="Quy đổi từ Chi tiêu × ROAS"
              />
              <KpiCard
                label="ROAS tổng hợp"
                value={formatRoas(d.overall_roas)}
                helperText="Tỷ suất sinh lời trên chi tiêu"
              />
              <KpiCard
                label="CPA trung bình"
                value={formatUsd(d.overall_cpa)}
                helperText="Chi phí trên mỗi chuyển đổi"
              />
              <KpiCard
                label="CTR trung bình tuần"
                value={formatPercent(d.average_ctr, true)}
                helperText="Trung bình theo tuần quan sát"
              />
            </div>
          </div>
        );
      }}
    </DashboardPanel>
  );
};

export const AnalyticsFunnelPanel: React.FC = () => {
  const { hasPermission } = useAuth();
  const canRead = hasPermission(CAPABILITY_PERMISSIONS.analyticsCampaignRead);

  const state = useDashboardWidget(
    canRead,
    (signal) => dashboardService.getAnalyticsFunnelBreakdown(signal),
    []
  );

  const columns = useMemo<readonly DataTableColumn<FunnelAnalyticsItem>[]>(
    () => [
      {
        key: "funnel",
        header: "Tầng phễu (Funnel)",
        render: (row) => (
          <Badge variant="primary">
            <span className="mono">{row.funnel}</span>
          </Badge>
        ),
      },
      {
        key: "spend",
        header: "Spend (USD)",
        align: "right",
        render: (row) => <span className="mono">{formatUsd(row.spend)}</span>,
      },
      {
        key: "conversions",
        header: "Conversions",
        align: "right",
        render: (row) => <span className="mono">{formatInteger(row.conversions)}</span>,
      },
      {
        key: "derived_revenue",
        header: "Doanh thu ước tính",
        align: "right",
        render: (row) => <span className="mono">{formatUsd(row.derived_revenue)}</span>,
      },
      {
        key: "roas",
        header: "ROAS",
        align: "right",
        render: (row) => <strong className="mono">{formatRoas(row.blended_roas)}</strong>,
      },
      {
        key: "cpa",
        header: "CPA",
        align: "right",
        render: (row) => <span className="mono">{formatUsd(row.blended_cpa)}</span>,
      },
      {
        key: "ctr",
        header: "CTR trung bình",
        align: "right",
        render: (row) => (
          <span className="mono">{formatPercent(row.arithmetic_mean_weekly_ctr, true)}</span>
        ),
      },
    ],
    []
  );

  return (
    <DashboardPanel
      title="Phân tách hiệu suất theo tầng phễu (TOFU / MOFU / BOFU)"
      subtitle="Hiệu suất chi tiêu, chuyển đổi và doanh thu theo từng tầng phễu chiến dịch."
      state={state}
      skeletonHeight="180px"
    >
      {(res) => (
        <DataTable
          columns={columns}
          rows={res.data ?? []}
          getRowKey={(row) => row.funnel}
          ariaLabel="Bảng hiệu suất chiến dịch theo tầng phễu"
          emptyTitle="Chưa có dữ liệu phân tách theo Funnel"
          emptyDescription="Dataset kích hoạt chưa có bản ghi phân nhóm theo TOFU/MOFU/BOFU."
        />
      )}
    </DashboardPanel>
  );
};

export const AnonymousLeadFunnelPanel: React.FC = () => {
  const { hasPermission } = useAuth();
  const canReadFunnel = hasPermission(CAPABILITY_PERMISSIONS.analyticsFunnelAnonymousRead);

  const state = useDashboardWidget(
    canReadFunnel,
    (signal) => dashboardService.getAnonymousLeadFunnelSummary(signal),
    []
  );

  const stageColumns = useMemo<readonly DataTableColumn<AnonymousLeadFunnelStageItem>[]>(
    () => [
      {
        key: "stage",
        header: "Giai đoạn Pipeline",
        render: (row) => (
          <span>
            <strong className="mono">{row.stage_code}</strong> — {row.display_name}
          </span>
        ),
      },
      {
        key: "count",
        header: "Số Lead (COUNT)",
        align: "right",
        render: (row) => <strong className="mono">{formatInteger(row.lead_count)}</strong>,
      },
    ],
    []
  );

  const sourceColumns = useMemo<readonly DataTableColumn<AnonymousLeadFunnelSourceItem>[]>(
    () => [
      {
        key: "source",
        header: "Nguồn Lead (12 nguồn chuẩn)",
        render: (row) => (
          <span>
            <strong className="mono">{row.source_code}</strong> — {row.display_name}
          </span>
        ),
      },
      {
        key: "category",
        header: "Nhóm kênh",
        render: (row) => <Badge variant="neutral">{row.category}</Badge>,
      },
      {
        key: "count",
        header: "Số Lead",
        align: "right",
        render: (row) => <strong className="mono">{formatInteger(row.lead_count)}</strong>,
      },
    ],
    []
  );

  const serviceColumns = useMemo<readonly DataTableColumn<AnonymousLeadFunnelServiceItem>[]>(
    () => [
      {
        key: "service",
        header: "Dịch vụ tư vấn (9 dịch vụ)",
        render: (row) => (
          <span>
            <strong className="mono">{row.service_code}</strong> — {row.service_name}
          </span>
        ),
      },
      {
        key: "ml",
        header: "Dataset ML thực nghiệm",
        render: (row) =>
          row.has_empirical_ml_dataset ? (
            <Badge variant="success">Có dữ liệu ML</Badge>
          ) : (
            <Badge variant="neutral">Không có</Badge>
          ),
      },
      {
        key: "count",
        header: "Lượt yêu cầu",
        align: "right",
        render: (row) => <strong className="mono">{formatInteger(row.request_count)}</strong>,
      },
    ],
    []
  );

  return (
    <DashboardPanel
      title="Phễu chuyển đổi ẩn danh"
      subtitle="Thống kê số lượng khách hàng tiềm năng theo giai đoạn, nguồn tiếp nhận và dịch vụ."
      badge={{ label: "Ẩn danh thông tin cá nhân", variant: "success" }}
      state={state}
      skeletonHeight="220px"
    >
      {(res) => (
        <div className="stack-md">
          <div className="mip-dash-kpi-grid-4">
            <KpiCard label="Tổng khách hàng tiềm năng" value={formatInteger(res.totals.total_leads)} />
            <KpiCard label="Đang xử lý" value={formatInteger(res.totals.active_leads)} />
            <KpiCard label="Thành công / Thất bại" value={`${formatInteger(res.totals.won_leads)} / ${formatInteger(res.totals.lost_leads)}`} />
            <KpiCard
              label="Yêu cầu tư vấn"
              value={formatInteger(res.totals.total_consultation_requests)}
            />
          </div>

          <Tabs
            ariaLabel="Chi tiết phễu Lead ẩn danh"
            items={[
              {
                id: "stages",
                label: "Theo 8 giai đoạn",
                content: (
                  <DataTable
                    columns={stageColumns}
                    rows={res.by_pipeline_stage}
                    getRowKey={(row) => row.stage_code}
                    ariaLabel="Tổng hợp ẩn danh theo 8 giai đoạn pipeline"
                  />
                ),
              },
              {
                id: "sources",
                label: "Theo nguồn Lead",
                content: (
                  <DataTable
                    columns={sourceColumns}
                    rows={res.by_lead_source}
                    getRowKey={(row) => row.source_code}
                    ariaLabel="Tổng hợp ẩn danh theo nguồn Lead"
                  />
                ),
              },
              {
                id: "services",
                label: "Theo dịch vụ",
                content: (
                  <DataTable
                    columns={serviceColumns}
                    rows={res.by_service}
                    getRowKey={(row) => row.service_code}
                    ariaLabel="Tổng hợp ẩn danh theo dịch vụ tư vấn"
                  />
                ),
              },
            ]}
          />
        </div>
      )}
    </DashboardPanel>
  );
};

export const DatasetsStatusPanel: React.FC = () => {
  const { hasPermission } = useAuth();
  const canRead = hasPermission(CAPABILITY_PERMISSIONS.analyticsCampaignRead);

  const state = useDashboardWidget(
    canRead,
    (signal) => dashboardService.getDatasetsOverview(signal),
    []
  );

  const columns = useMemo<readonly DataTableColumn<DatasetImportItem>[]>(
    () => [
      {
        key: "version",
        header: "Phiên bản",
        render: (row) => (
          <div style={{ display: "flex", alignItems: "center", gap: "var(--space-2)" }}>
            <strong className="mono">{row.dataset_version}</strong>
            {row.is_active && <Badge variant="success">ACTIVE</Badge>}
          </div>
        ),
      },
      {
        key: "name",
        header: "Tên Dataset",
        render: (row) => row.dataset_name,
      },
      {
        key: "coverage",
        header: "Giai đoạn dữ liệu",
        render: (row) => (
          <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {row.period_start} → {row.period_end}
          </span>
        ),
      },
      {
        key: "rows",
        header: "Cấu hình / Tuần",
        align: "right",
        render: (row) => (
          <span className="mono">
            {formatInteger(row.campaign_count)} / {formatInteger(row.weekly_row_count)}
          </span>
        ),
      },
    ],
    []
  );

  return (
    <DashboardPanel
      title="Trạng thái Dữ liệu CSV"
      subtitle="Danh sách phiên bản dữ liệu chiến dịch trên hệ thống."
      state={state}
      skeletonHeight="160px"
    >
      {(envelope) => (
        <DataTable
          columns={columns}
          rows={envelope.data ?? []}
          getRowKey={(row) => row.id}
          ariaLabel="Danh sách phiên bản dữ liệu chiến dịch"
          emptyTitle="Chưa có phiên bản dữ liệu nào được tải lên"
          emptyDescription="Tải lên tệp CSV chiến dịch hợp lệ tại phân hệ Dữ liệu CSV."
        />
      )}
    </DashboardPanel>
  );
};

export const MlRegistryStatusPanel: React.FC = () => {
  const { hasPermission, canAccessModule } = useAuth();
  const canReadMlRegistry = hasPermission(CAPABILITY_PERMISSIONS.mlModelExecute);

  const state = useDashboardWidget(
    canReadMlRegistry,
    (signal) => dashboardService.getMlRegistryOverview(signal),
    []
  );

  const evalColumns = useMemo<readonly DataTableColumn<MlWinnerEvaluation>[]>(
    () => [
      {
        key: "task",
        header: "Nhiệm vụ dự báo",
        render: (row) => <span className="mono">{row.task_key}</span>,
      },
      {
        key: "algo",
        header: "Thuật toán",
        render: (row) => <span className="mono">{row.algorithm_name}</span>,
      },
      {
        key: "r2",
        header: "Holdout R²",
        align: "right",
        render: (row) => (
          <span className="mono">{row.r2 !== null ? row.r2.toFixed(4) : "N/A"}</span>
        ),
      },
      {
        key: "rmse",
        header: "RMSE",
        align: "right",
        render: (row) => (
          <span className="mono">{row.rmse !== null ? row.rmse.toFixed(4) : "N/A"}</span>
        ),
      },
      {
        key: "wape",
        header: "WAPE (%)",
        align: "right",
        render: (row) => <span className="mono">{formatPercent(row.wape_pct, true)}</span>,
      },
    ],
    []
  );

  return (
    <DashboardPanel
      title="Trạng thái Mô hình Dự báo"
      subtitle="Theo dõi phiên bản mô hình dự báo chiến dịch đang kích hoạt."
      actionLink={
        canAccessModule("ml") ? { to: "/internal/ml", label: "Mở Dự báo & Giải thích" } : undefined
      }
      state={state}
      skeletonHeight="170px"
    >
      {(registry) => {
        const activeRun = registry.active_model_run;
        const verified = registry.runtime_verification.status === "VERIFIED";

        if (!activeRun) {
          return (
            <InlineFeedback
              variant="warning"
              title="Chưa có mô hình dự báo đang kích hoạt"
              message="Hệ thống hiện chưa ghi nhận phiên bản mô hình nào đang hoạt động."
            />
          );
        }

        return (
          <div className="stack-md">
            <div className="mip-dash-kpi-grid-3">
              <KpiCard
                label="Mô hình đang hoạt động"
                value={<span className="mono">v{activeRun.model_version}</span>}
                helperText={`Huấn luyện: ${formatDateShort(activeRun.trained_at)}`}
                badge={
                  <Badge variant={verified ? "success" : "warning"}>
                    {verified ? "Đã xác thực" : registry.runtime_verification.status}
                  </Badge>
                }
              />
              <KpiCard
                label="Phiên bản mô hình"
                value={formatInteger(registry.total_model_runs)}
                helperText={`${formatInteger(registry.total_evaluations)} lượt kiểm định`}
              />
              <KpiCard
                label="Trạng thái dự báo"
                value={activeRun.live_inference_allowed ? "Sẵn sàng" : "Tạm dừng"}
                helperText="Áp dụng cho phân tích & mô phỏng chiến dịch"
              />
            </div>

            {!verified && registry.runtime_verification.detail && (
              <InlineFeedback
                variant="warning"
                title="Cảnh báo xác minh runtime mô hình"
                message={registry.runtime_verification.detail}
              />
            )}

            {activeRun.selected_winner_evaluations.length > 0 && (
              <details className="ntx-wb-advanced">
                <summary>
                  Xem bảng đánh giá mô hình ({activeRun.selected_winner_evaluations.length})
                </summary>
                <div className="ntx-wb-advanced-body">
                  <DataTable
                    columns={evalColumns}
                    rows={activeRun.selected_winner_evaluations}
                    getRowKey={(row) => `${row.task_key}-${row.evaluation_split}`}
                    ariaLabel="Kết quả đánh giá Holdout của mô hình đang kích hoạt"
                  />
                </div>
              </details>
            )}
          </div>
        );
      }}
    </DashboardPanel>
  );
};

