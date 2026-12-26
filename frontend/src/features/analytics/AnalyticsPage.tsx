import React, { useEffect, useMemo, useState } from "react";
import {
  AccessDeniedState,
  DataTable,
  FilterBar,
  FilterGroup,
  InlineFeedback,
  SkeletonBlock,
  Tabs,
  type DataTableColumn,
} from "../../components/internal";
import { Badge, PageHeader } from "../../components/ui/Primitives";
import { useAuth } from "../../context/AuthContext";
import { analyticsService, validateAnalyticsDateRange } from "../../services/analyticsService";
import {
  formatDateShort,
  formatInteger,
  formatPercent,
  formatRoas,
  formatUsd,
} from "../../services/dashboardService";
import { ApiClientError } from "../../types/api";
import type {
  AnalyticsBreakdownMetrics,
  AnalyticsDimensionKey,
  AnalyticsSummaryResponse,
  AnalyticsTimelineItem,
  AudienceAnalyticsItem,
  CreativeAnalyticsItem,
  FunnelAnalyticsItem,
  RetargetingAnalyticsItem,
} from "../../types/analytics";
import { getAnalyticsCapabilities } from "./analyticsAccess";
import {
  AnalyticsErrorBanner,
  AnalyticsHorizontalBars,
  AnalyticsTimelineChart,
  type AnalyticsErrorInfo,
} from "./components/AnalyticsShared";
import { KagBenchmarkPanel } from "./components/KagBenchmarkPanel";

function mapApiError(err: unknown, fallback: string): AnalyticsErrorInfo {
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
    return { status, message: err.message || fallback, requestId: err.requestId };
  }
  return { status: "error", message: fallback, requestId: null };
}

interface DimensionRow extends AnalyticsBreakdownMetrics {
  readonly label: string;
}

const DIMENSION_META: Readonly<
  Record<AnalyticsDimensionKey, { readonly label: string; readonly colHeader: string }>
> = {
  funnel: { label: "Tầng phễu (TOFU/MOFU/BOFU)", colHeader: "Tầng phễu" },
  audience: { label: "Tệp đối tượng", colHeader: "Tệp đối tượng" },
  retargeting: { label: "Nhắm lại (Retargeting)", colHeader: "Nhắm lại" },
  creative: { label: "Cá nhân hóa sáng tạo", colHeader: "Cá nhân hóa" },
};

export const AnalyticsPage: React.FC = () => {
  const { user } = useAuth();
  const caps = useMemo(() => getAnalyticsCapabilities(user), [user]);

  const [summary, setSummary] = useState<AnalyticsSummaryResponse | null>(null);
  const [summaryLoading, setSummaryLoading] = useState(true);
  const [summaryError, setSummaryError] = useState<AnalyticsErrorInfo | null>(null);

  const [startDateInput, setStartDateInput] = useState("");
  const [endDateInput, setEndDateInput] = useState("");
  const [appliedStartDate, setAppliedStartDate] = useState("");
  const [appliedEndDate, setAppliedEndDate] = useState("");
  const [dateValidationError, setDateValidationError] = useState<string | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);
  const [datasetView, setDatasetView] = useState<"primary" | "kag">("primary");

  const [activeDimension, setActiveDimension] = useState<AnalyticsDimensionKey>("funnel");
  const [dimensionRows, setDimensionRows] = useState<readonly DimensionRow[]>([]);
  const [dimensionLoading, setDimensionLoading] = useState(true);
  const [dimensionError, setDimensionError] = useState<AnalyticsErrorInfo | null>(null);

  const [timelineRows, setTimelineRows] = useState<readonly AnalyticsTimelineItem[]>([]);
  const [timelineLoading, setTimelineLoading] = useState(true);
  const [timelineError, setTimelineError] = useState<AnalyticsErrorInfo | null>(null);

  // 1. Portfolio summary (`GET /api/v1/analytics/summary`)
  useEffect(() => {
    if (!caps.canReadCampaignAnalytics) {
      setSummaryLoading(false);
      return;
    }
    const controller = new AbortController();
    setSummaryLoading(true);
    setSummaryError(null);

    analyticsService
      .getSummary(controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setSummary(res);
        setSummaryLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;
        setSummary(null);
        setSummaryError(mapApiError(err, "Không thể tải tổng quan KPI chiến dịch."));
        setSummaryLoading(false);
      });

    return () => controller.abort();
  }, [caps.canReadCampaignAnalytics, reloadNonce]);

  // 2. Dimension breakdown (`GET /api/v1/analytics/{funnel|audience|retargeting|creative}`)
  useEffect(() => {
    if (!caps.canReadCampaignAnalytics) {
      setDimensionLoading(false);
      return;
    }
    const controller = new AbortController();
    setDimensionLoading(true);
    setDimensionError(null);

    const query = {
      start_date: appliedStartDate || undefined,
      end_date: appliedEndDate || undefined,
    };

    const fetcher: Promise<readonly DimensionRow[]> =
      activeDimension === "funnel"
        ? analyticsService.getFunnelBreakdown(query, controller.signal).then((r) =>
            (r.data ?? []).map((item: FunnelAnalyticsItem) => ({ ...item, label: item.funnel }))
          )
        : activeDimension === "audience"
          ? analyticsService.getAudienceBreakdown(query, controller.signal).then((r) =>
              (r.data ?? []).map((item: AudienceAnalyticsItem) => ({
                ...item,
                label: item.audience,
              }))
            )
          : activeDimension === "retargeting"
            ? analyticsService.getRetargetingBreakdown(query, controller.signal).then((r) =>
                (r.data ?? []).map((item: RetargetingAnalyticsItem) => ({
                  ...item,
                  label: item.retargeting,
                }))
              )
            : analyticsService.getCreativeBreakdown(query, controller.signal).then((r) =>
                (r.data ?? []).map((item: CreativeAnalyticsItem) => ({
                  ...item,
                  label: item.creative,
                }))
              );

    fetcher
      .then((rows) => {
        if (controller.signal.aborted) return;
        setDimensionRows(rows);
        setDimensionLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;
        setDimensionRows([]);
        setDimensionError(mapApiError(err, "Không thể tải phân tách KPI theo chiều chiến dịch."));
        setDimensionLoading(false);
      });

    return () => controller.abort();
  }, [caps.canReadCampaignAnalytics, activeDimension, appliedStartDate, appliedEndDate, reloadNonce]);

  // 3. Weekly observed timeline (`GET /api/v1/analytics/timeline`)
  useEffect(() => {
    if (!caps.canReadCampaignAnalytics) {
      setTimelineLoading(false);
      return;
    }
    const controller = new AbortController();
    setTimelineLoading(true);
    setTimelineError(null);

    analyticsService
      .getTimeline(
        {
          start_date: appliedStartDate || undefined,
          end_date: appliedEndDate || undefined,
        },
        controller.signal
      )
      .then((res) => {
        if (controller.signal.aborted) return;
        setTimelineRows(res.data ?? []);
        setTimelineLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;
        setTimelineRows([]);
        setTimelineError(mapApiError(err, "Không thể tải chuỗi thời gian theo tuần."));
        setTimelineLoading(false);
      });

    return () => controller.abort();
  }, [caps.canReadCampaignAnalytics, appliedStartDate, appliedEndDate, reloadNonce]);

  const handleApplyDateFilter = (e: React.FormEvent) => {
    e.preventDefault();
    const validationErr = validateAnalyticsDateRange(startDateInput, endDateInput);
    if (validationErr) {
      setDateValidationError(validationErr);
      return;
    }
    setDateValidationError(null);
    setAppliedStartDate(startDateInput.trim());
    setAppliedEndDate(endDateInput.trim());
  };

  const handleResetFilters = () => {
    setStartDateInput("");
    setEndDateInput("");
    setAppliedStartDate("");
    setAppliedEndDate("");
    setDateValidationError(null);
  };

  const periodLabel = useMemo(() => {
    if (appliedStartDate || appliedEndDate) {
      return `${appliedStartDate ? formatDateShort(appliedStartDate) : "Đầu kỳ"} → ${
        appliedEndDate ? formatDateShort(appliedEndDate) : "Cuối kỳ"
      }`;
    }
    if (summary?.metadata.period_start && summary?.metadata.period_end) {
      return `${formatDateShort(summary.metadata.period_start)} → ${formatDateShort(
        summary.metadata.period_end
      )}`;
    }
    return "Toàn bộ kỳ quan sát của active dataset";
  }, [appliedStartDate, appliedEndDate, summary]);

  const breakdownColumns = useMemo<readonly DataTableColumn<DimensionRow>[]>(
    () => [
      {
        key: "label",
        header: DIMENSION_META[activeDimension].colHeader,
        render: (row) => <strong>{row.label}</strong>,
      },
      {
        key: "counts",
        header: "Cấu hình / Tuần",
        align: "right",
        render: (row) => (
          <span className="mono">
            {formatInteger(row.campaign_count)} / {formatInteger(row.record_count)}
          </span>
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
        header: "Doanh thu ước tính (USD)",
        align: "right",
        render: (row) => <span className="mono">{formatUsd(row.derived_revenue)}</span>,
      },
      {
        key: "blended_roas",
        header: "ROAS",
        align: "right",
        render: (row) => (
          <span className="mono">
            {row.blended_roas !== null ? formatRoas(row.blended_roas) : "N/A"}
          </span>
        ),
      },
      {
        key: "blended_cpa",
        header: "CPA",
        align: "right",
        render: (row) => (
          <span className="mono">
            {row.blended_cpa !== null ? formatUsd(row.blended_cpa) : "N/A"}
          </span>
        ),
      },
      {
        key: "ctr",
        header: "CTR trung bình",
        align: "right",
        render: (row) => (
          <span className="mono">
            {row.arithmetic_mean_weekly_ctr !== null
              ? formatPercent(row.arithmetic_mean_weekly_ctr, true)
              : "N/A"}
          </span>
        ),
      },
    ],
    [activeDimension]
  );

  const timelineColumns = useMemo<readonly DataTableColumn<AnalyticsTimelineItem>[]>(
    () => [
      {
        key: "date",
        header: "Tuần quan sát",
        render: (row) => <span className="mono">{formatDateShort(row.date)}</span>,
      },
      {
        key: "records",
        header: "Bản ghi tuần",
        align: "right",
        render: (row) => <span className="mono">{formatInteger(row.record_count)}</span>,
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
        header: "Doanh thu ước tính (USD)",
        align: "right",
        render: (row) => <span className="mono">{formatUsd(row.derived_revenue)}</span>,
      },
      {
        key: "blended_roas",
        header: "ROAS",
        align: "right",
        render: (row) => (
          <span className="mono">
            {row.blended_roas !== null ? formatRoas(row.blended_roas) : "N/A"}
          </span>
        ),
      },
      {
        key: "blended_cpa",
        header: "CPA",
        align: "right",
        render: (row) => (
          <span className="mono">
            {row.blended_cpa !== null ? formatUsd(row.blended_cpa) : "N/A"}
          </span>
        ),
      },
      {
        key: "ctr",
        header: "CTR trung bình",
        align: "right",
        render: (row) => (
          <span className="mono">
            {row.arithmetic_mean_weekly_ctr !== null
              ? formatPercent(row.arithmetic_mean_weekly_ctr, true)
              : "N/A"}
          </span>
        ),
      },
    ],
    []
  );

  if (!user || !caps.canReadCampaignAnalytics) {
    return (
      <AccessDeniedState
        moduleLabel="Phân tích chiến dịch"
        roleCode={user?.role_code ?? null}
        backHref="/internal/dashboard"
      />
    );
  }

  const sData = summary?.data ?? null;
  const sMeta = summary?.metadata ?? null;
  const hasPortfolioData = Boolean(sData && sData.total_records > 0);

  return (
    <div className="stack-md">
      <PageHeader
        title="Phân tích chiến dịch đa chiều"
        subtitle="Tổng hợp hiệu suất chi tiêu, doanh thu ước tính, chuyển đổi và ROAS theo tuần quan sát và từng chiều cấu hình."
        badge={
          sMeta?.dataset_lineage?.dataset_version ? (
            <Badge variant="neutral">
              <span className="mono">{sMeta.dataset_lineage.dataset_version}</span>
            </Badge>
          ) : undefined
        }
        actions={
          <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
            <div style={{ display: "inline-flex", gap: "4px" }} role="tablist" aria-label="Chọn bộ dữ liệu phân tích">
              <button
                type="button"
                role="tab"
                aria-selected={datasetView === "primary"}
                className={`btn btn-sm ${datasetView === "primary" ? "btn-primary" : "btn-secondary"}`}
                onClick={() => setDatasetView("primary")}
              >
                Coffee Shop (36×52)
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={datasetView === "kag"}
                className={`btn btn-sm ${datasetView === "kag" ? "btn-primary" : "btn-secondary"}`}
                onClick={() => setDatasetView("kag")}
              >
                Đối chứng Facebook Ads (KAG)
              </button>
            </div>
            {datasetView === "primary" && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setReloadNonce((n) => n + 1)}
              >
                Làm mới
              </button>
            )}
          </div>
        }
      />

      {datasetView === "kag" ? (
        <KagBenchmarkPanel />
      ) : (
        <>

      {/* Section 1: Unified 6-Metric Stripe KPI Strip */}
      <section className="stack-xs" aria-label="Tổng quan chỉ số chiến dịch">
        <div className="mip-crm-section-toolbar">
          <span style={{ fontSize: "12px", fontWeight: 600, color: "var(--mip-int-text-secondary)" }}>
            Toàn danh mục
            {sMeta?.period_start && sMeta?.period_end
              ? ` · ${formatDateShort(sMeta.period_start)} – ${formatDateShort(sMeta.period_end)}`
              : ""}
          </span>
          {sData && (
            <span className="mono" style={{ fontSize: "12px", color: "var(--mip-int-text-muted)" }}>
              {formatInteger(sData.total_campaigns)} cấu hình · {formatInteger(sData.total_records)} bản ghi tuần
            </span>
          )}
        </div>

        {summaryLoading ? (
          <SkeletonBlock height="92px" />
        ) : summaryError ? (
          <AnalyticsErrorBanner
            error={summaryError}
            onRetry={() => setReloadNonce((n) => n + 1)}
          />
        ) : !hasPortfolioData || !sData ? (
          <InlineFeedback
            variant="info"
            title="Chưa có dữ liệu chiến dịch trong tập dữ liệu hiện tại"
            message="Tập dữ liệu hiện có 0 bản ghi tuần."
          />
        ) : (
          <div className="ntx-kpi-strip">
            <div className="ntx-kpi-cell">
              <span className="ntx-kpi-cell-label">Doanh thu ước tính</span>
              <span className="ntx-kpi-cell-val" style={{ color: "#1d4ed8" }}>
                {formatUsd(sData.total_revenue)}
              </span>
              <span className="ntx-kpi-cell-sub">Chi tiêu × ROAS</span>
            </div>
            <div className="ntx-kpi-cell">
              <span className="ntx-kpi-cell-label">Tổng chi tiêu</span>
              <span className="ntx-kpi-cell-val">{formatUsd(sData.total_spend)}</span>
              <span className="ntx-kpi-cell-sub">USD thực tế</span>
            </div>
            <div className="ntx-kpi-cell">
              <span className="ntx-kpi-cell-label">ROAS tổng hợp</span>
              <span className="ntx-kpi-cell-val" style={{ color: "#0f766e" }}>
                {sData.overall_roas !== null ? formatRoas(sData.overall_roas) : "N/A"}
              </span>
              <span className="ntx-kpi-cell-sub">Hiệu suất đầu tư</span>
            </div>
            <div className="ntx-kpi-cell">
              <span className="ntx-kpi-cell-label">Tổng chuyển đổi</span>
              <span className="ntx-kpi-cell-val">{formatInteger(sData.total_conversions)}</span>
              <span className="ntx-kpi-cell-sub">Lượt thực tế</span>
            </div>
            <div className="ntx-kpi-cell">
              <span className="ntx-kpi-cell-label">CPA trung bình</span>
              <span className="ntx-kpi-cell-val">
                {sData.overall_cpa !== null ? formatUsd(sData.overall_cpa) : "N/A"}
              </span>
              <span className="ntx-kpi-cell-sub">Chi phí / chuyển đổi</span>
            </div>
            <div className="ntx-kpi-cell">
              <span className="ntx-kpi-cell-label">CTR trung bình</span>
              <span className="ntx-kpi-cell-val">{formatPercent(sData.average_ctr, true)}</span>
              <span className="ntx-kpi-cell-sub">TB theo tuần</span>
            </div>
          </div>
        )}
      </section>

      {/* Section 2: Compact Date Filter */}
      <form onSubmit={handleApplyDateFilter} className="stack-xs">
        <FilterBar
          ariaLabel="Lọc theo khoảng thời gian quan sát"
          actions={
            <div style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap" }}>
              <button type="submit" className="btn btn-primary btn-sm">
                Áp dụng
              </button>
              {(appliedStartDate || appliedEndDate || startDateInput || endDateInput) && (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={handleResetFilters}
                >
                  Đặt lại
                </button>
              )}
            </div>
          }
        >
          <FilterGroup label="Từ ngày" htmlFor="mip-an-start">
            <input
              id="mip-an-start"
              type="date"
              className="form-input mip-crm-input-compact mono"
              value={startDateInput}
              onChange={(e) => setStartDateInput(e.target.value)}
            />
          </FilterGroup>
          <FilterGroup label="Đến ngày" htmlFor="mip-an-end">
            <input
              id="mip-an-end"
              type="date"
              className="form-input mip-crm-input-compact mono"
              value={endDateInput}
              onChange={(e) => setEndDateInput(e.target.value)}
            />
          </FilterGroup>
        </FilterBar>
        {dateValidationError && (
          <InlineFeedback
            variant="warning"
            title="Khoảng thời gian chưa hợp lệ"
            message={dateValidationError}
          />
        )}
      </form>

      {/* Section 3: Interactive Weekly Trend Chart (First visual below KPI strip) */}
      <section className="mip-dash-panel" aria-label="Chuỗi thời gian hiệu suất theo tuần">
        <Tabs
          ariaLabel="Chế độ xem chuỗi thời gian tuần"
          items={[
            {
              id: "chart",
              label: `Biểu đồ xu hướng (${timelineRows.length} tuần)`,
              content: timelineLoading ? (
                <SkeletonBlock height="256px" />
              ) : timelineError ? (
                <AnalyticsErrorBanner
                  error={timelineError}
                  onRetry={() => setReloadNonce((n) => n + 1)}
                />
              ) : (
                <AnalyticsTimelineChart rows={timelineRows} periodLabel={periodLabel} />
              ),
            },
            {
              id: "table",
              label: "Bảng chi tiết theo tuần",
              content: timelineError ? (
                <AnalyticsErrorBanner
                  error={timelineError}
                  onRetry={() => setReloadNonce((n) => n + 1)}
                />
              ) : (
                <DataTable
                  columns={timelineColumns}
                  rows={timelineRows}
                  getRowKey={(row) => row.date}
                  ariaLabel="Bảng số liệu KPI chi tiết theo từng tuần quan sát"
                  isLoading={timelineLoading}
                  emptyTitle="Không có bản ghi tuần khớp bộ lọc"
                  emptyDescription="Thử mở rộng khoảng ngày để xem thêm dữ liệu."
                />
              ),
            },
          ]}
        />
      </section>

      {/* Section 4: Dimension Breakdown with Segmented Control & Dual-Tone Bars */}
      <section className="mip-dash-panel" aria-label="Phân tách KPI theo chiều chiến dịch">
        <div className="mip-crm-section-toolbar">
          <div>
            <h2 className="mip-dash-panel-title">
              Phân tách hiệu suất theo {DIMENSION_META[activeDimension].colHeader.toLowerCase()}
            </h2>
            <p className="mip-dash-panel-subtitle">Kỳ áp dụng: {periodLabel}</p>
          </div>
          <div className="ntx-seg-control" role="group" aria-label="Chọn chiều phân tách">
            {(["funnel", "audience", "retargeting", "creative"] as const).map((dim) => (
              <button
                key={dim}
                type="button"
                className={`ntx-seg-btn ${activeDimension === dim ? "active" : ""}`}
                aria-pressed={activeDimension === dim}
                onClick={() => setActiveDimension(dim)}
              >
                {DIMENSION_META[dim].colHeader}
              </button>
            ))}
          </div>
        </div>

        {dimensionError ? (
          <AnalyticsErrorBanner
            error={dimensionError}
            onRetry={() => setReloadNonce((n) => n + 1)}
          />
        ) : (
          <div className="stack-md">
            {!dimensionLoading && (
              <div className="mip-dash-grid-2">
                <AnalyticsHorizontalBars
                  title={`Doanh thu ước tính theo ${DIMENSION_META[activeDimension].colHeader}`}
                  subtitle="Kèm ROAS tổng hợp & tỷ trọng doanh thu"
                  unitLabel="USD"
                  tone="cobalt"
                  items={dimensionRows.map((row) => ({
                    label: row.label,
                    value: row.derived_revenue,
                    displayValue: formatUsd(row.derived_revenue),
                    subLabel:
                      row.blended_roas !== null ? `ROAS ${formatRoas(row.blended_roas)}` : undefined,
                  }))}
                />
                <AnalyticsHorizontalBars
                  title={`Chi tiêu theo ${DIMENSION_META[activeDimension].colHeader}`}
                  subtitle="Kèm lượt chuyển đổi & tỷ trọng ngân sách"
                  unitLabel="USD"
                  tone="amber"
                  items={dimensionRows.map((row) => ({
                    label: row.label,
                    value: row.spend,
                    displayValue: formatUsd(row.spend),
                    subLabel: `${formatInteger(row.conversions)} chuyển đổi`,
                  }))}
                />
              </div>
            )}

            <DataTable
              columns={breakdownColumns}
              rows={dimensionRows}
              getRowKey={(row) => row.label}
              ariaLabel={`Bảng phân tách KPI theo ${DIMENSION_META[activeDimension].colHeader}`}
              isLoading={dimensionLoading}
              emptyTitle="Không có dữ liệu khớp bộ lọc ngày"
              emptyDescription="Thử mở rộng hoặc đặt lại bộ lọc ngày để xem toàn bộ kỳ quan sát."
            />
          </div>
        )}
      </section>
        </>
      )}
    </div>
  );
};

export default AnalyticsPage;
