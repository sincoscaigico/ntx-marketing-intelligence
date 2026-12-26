import React, { useEffect, useMemo, useState } from "react";
import {
  AccessDeniedState,
  DataTable,
  InlineFeedback,
  KpiCard,
  SkeletonBlock,
  Tabs,
  type DataTableColumn,
} from "../../../components/internal";
import { Badge, PageHeader } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import { analyticsService } from "../../../services/analyticsService";
import { formatDateTimeShort, formatInteger } from "../../../services/dashboardService";
import { ApiClientError } from "../../../types/api";
import type {
  AnonymousLeadFunnelResponse,
  AnonymousLeadFunnelServiceItem,
  AnonymousLeadFunnelSourceItem,
  AnonymousLeadFunnelStageItem,
} from "../../../types/dashboard";
import { getAnalyticsCapabilities } from "../analyticsAccess";
import {
  AnalyticsErrorBanner,
  AnalyticsHorizontalBars,
  type AnalyticsErrorInfo,
} from "../components/AnalyticsShared";

export const AnonymousLeadFunnelPage: React.FC = () => {
  const { user } = useAuth();
  const caps = useMemo(() => getAnalyticsCapabilities(user), [user]);

  const [data, setData] = useState<AnonymousLeadFunnelResponse | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [errorInfo, setErrorInfo] = useState<AnalyticsErrorInfo | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);

  useEffect(() => {
    if (!caps.canReadAnonymousLeadFunnel) {
      setIsLoading(false);
      return;
    }

    const controller = new AbortController();
    setIsLoading(true);
    setErrorInfo(null);

    analyticsService
      .getAnonymousLeadFunnel(controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setData(res);
        setIsLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;
        setData(null);
        if (err instanceof ApiClientError) {
          const status: AnalyticsErrorInfo["status"] =
            err.status === 403
              ? "forbidden"
              : err.status === 422
                ? "validation"
                : err.status === 429
                  ? "rate_limited"
                  : err.isNetworkError || err.status === 503
                    ? "unavailable"
                    : "error";
          setErrorInfo({ status, message: err.message, requestId: err.requestId });
        } else {
          setErrorInfo({
            status: "error",
            message: "Không thể tải tổng hợp Lead Funnel ẩn danh.",
            requestId: null,
          });
        }
        setIsLoading(false);
      });

    return () => controller.abort();
  }, [caps.canReadAnonymousLeadFunnel, reloadNonce]);

  const stageColumns = useMemo<readonly DataTableColumn<AnonymousLeadFunnelStageItem>[]>(
    () => [
      {
        key: "order",
        header: "Thứ tự",
        render: (row) => <span className="mono">#{row.stage_order}</span>,
      },
      {
        key: "stage",
        header: "Giai đoạn Pipeline (8 giai đoạn chuẩn)",
        render: (row) => (
          <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
            <strong className="mono">{row.stage_code}</strong>
            <span>{row.display_name}</span>
            {row.is_terminal && <Badge variant="neutral">Terminal</Badge>}
          </div>
        ),
      },
      {
        key: "count",
        header: "Số lượng khách hàng tiềm năng",
        align: "right",
        render: (row) => <strong className="mono">{formatInteger(row.lead_count)}</strong>,
      },
    ],
    []
  );

  const sourceColumns = useMemo<readonly DataTableColumn<AnonymousLeadFunnelSourceItem>[]>(
    () => [
      {
        key: "code",
        header: "Mã nguồn",
        render: (row) => <span className="mono">{row.source_code}</span>,
      },
      {
        key: "name",
        header: "Tên nguồn Lead (12 nguồn chuẩn)",
        render: (row) => row.display_name,
      },
      {
        key: "cat",
        header: "Nhóm nguồn",
        render: (row) => <Badge variant="neutral">{row.category}</Badge>,
      },
      {
        key: "count",
        header: "Số lượng Lead",
        align: "right",
        render: (row) => <strong className="mono">{formatInteger(row.lead_count)}</strong>,
      },
    ],
    []
  );

  const serviceColumns = useMemo<readonly DataTableColumn<AnonymousLeadFunnelServiceItem>[]>(
    () => [
      {
        key: "code",
        header: "Mã dịch vụ",
        render: (row) => <span className="mono">{row.service_code}</span>,
      },
      {
        key: "name",
        header: "Tên dịch vụ (9 dịch vụ chuẩn)",
        render: (row) => row.service_name,
      },
      {
        key: "ml",
        header: "Dataset thực nghiệm ML",
        render: (row) =>
          row.has_empirical_ml_dataset ? (
            <Badge variant="success">Có dữ liệu thực nghiệm</Badge>
          ) : (
            <Badge variant="neutral">Chỉ phục vụ tư vấn CRM</Badge>
          ),
      },
      {
        key: "count",
        header: "Lượt yêu cầu tư vấn",
        align: "right",
        render: (row) => <strong className="mono">{formatInteger(row.request_count)}</strong>,
      },
    ],
    []
  );

  if (!user || !caps.canReadAnonymousLeadFunnel) {
    return (
      <AccessDeniedState
        moduleLabel="Phễu chuyển đổi ẩn danh"
        roleCode={user?.role_code ?? null}
        backHref="/internal/analytics"
        backLabel="Về Phân tích chiến dịch"
      />
    );
  }

  return (
    <div className="stack-lg">
      <PageHeader
        title="Phễu chuyển đổi ẩn danh"
        subtitle="Thống kê số lượng khách hàng tiềm năng theo 8 giai đoạn chuyển đổi, kênh tiếp nhận và nhóm dịch vụ mà không hiển thị thông tin định danh cá nhân."
        actions={
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setReloadNonce((n) => n + 1)}
          >
            Làm mới
          </button>
        }
      />

      {isLoading ? (
        <div className="stack-md" role="status" aria-busy="true">
          <div className="mip-dash-kpi-grid-4">
            <SkeletonBlock height="96px" />
            <SkeletonBlock height="96px" />
            <SkeletonBlock height="96px" />
            <SkeletonBlock height="96px" />
          </div>
          <SkeletonBlock height="220px" />
        </div>
      ) : errorInfo ? (
        <AnalyticsErrorBanner error={errorInfo} onRetry={() => setReloadNonce((n) => n + 1)} />
      ) : !data ? (
        <InlineFeedback
          variant="info"
          title="Chưa có dữ liệu tổng hợp Lead Funnel"
          message="Máy chủ không trả về bản ghi tổng hợp nào."
        />
      ) : (
        <>
          <div className="mip-dash-kpi-grid-4">
            <KpiCard
              label="Tổng số Lead (Chưa lưu trữ)"
              value={formatInteger(data.totals.total_leads)}
              helperText={`Cập nhật: ${formatDateTimeShort(data.generated_at)}`}
            />
            <KpiCard
              label="Lead đang xử lý (Active)"
              value={formatInteger(data.totals.active_leads)}
              helperText="Loại trừ WON & LOST"
            />
            <KpiCard
              label="WON / LOST"
              value={`${formatInteger(data.totals.won_leads)} / ${formatInteger(data.totals.lost_leads)}`}
              helperText="Số đếm tổng hợp 2 trạng thái kết thúc"
            />
            <KpiCard
              label="Consultation Requests"
              value={formatInteger(data.totals.total_consultation_requests)}
              helperText="Tổng yêu cầu tư vấn dịch vụ"
            />
          </div>

          <section className="mip-dash-panel" aria-label="Phân bổ ẩn danh theo giai đoạn, nguồn và dịch vụ">
            <Tabs
              ariaLabel="Chiều tổng hợp ẩn danh Lead Funnel"
              items={[
                {
                  id: "stages",
                  label: `8 Giai đoạn Pipeline (${data.by_pipeline_stage.length})`,
                  content: (
                    <div className="stack-md">
                      <AnalyticsHorizontalBars
                        title="Phân bổ ẩn danh theo 8 giai đoạn Pipeline"
                        subtitle="Cấp độ: Tổng hợp toàn hệ thống (0% PII) · Không truy vấn từng Lead"
                        unitLabel="Leads (COUNT)"
                        items={data.by_pipeline_stage.map((s) => ({
                          label: `${s.stage_code} — ${s.display_name}`,
                          value: s.lead_count,
                          displayValue: formatInteger(s.lead_count),
                        }))}
                      />
                      <DataTable
                        columns={stageColumns}
                        rows={data.by_pipeline_stage}
                        getRowKey={(row) => row.stage_code}
                        ariaLabel="Bảng phân bổ ẩn danh theo 8 giai đoạn pipeline"
                        emptyTitle="Chưa có giai đoạn pipeline"
                        emptyDescription="Không có dữ liệu giai đoạn từ máy chủ."
                      />
                    </div>
                  ),
                },
                {
                  id: "sources",
                  label: `12 Nguồn Lead (${data.by_lead_source.length})`,
                  content: (
                    <DataTable
                      columns={sourceColumns}
                      rows={data.by_lead_source}
                      getRowKey={(row) => row.source_code}
                      ariaLabel="Bảng phân bổ ẩn danh theo 12 nguồn Lead"
                      emptyTitle="Chưa có nguồn Lead"
                      emptyDescription="Không có dữ liệu nguồn Lead từ máy chủ."
                    />
                  ),
                },
                {
                  id: "services",
                  label: `9 Dịch vụ tư vấn (${data.by_service.length})`,
                  content: (
                    <DataTable
                      columns={serviceColumns}
                      rows={data.by_service}
                      getRowKey={(row) => row.service_code}
                      ariaLabel="Bảng phân bổ ẩn danh theo 9 dịch vụ tư vấn"
                      emptyTitle="Chưa có dữ liệu dịch vụ"
                      emptyDescription="Không có dữ liệu phân bổ dịch vụ từ máy chủ."
                    />
                  ),
                },
              ]}
            />
          </section>
        </>
      )}
    </div>
  );
};

export default AnonymousLeadFunnelPage;
