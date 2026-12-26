import React, { useEffect, useMemo, useState } from "react";
import {
  AccessDeniedState,
  DataTable,
  FilterBar,
  FilterGroup,
  InlineFeedback,
  type DataTableColumn,
} from "../../../components/internal";
import { Badge, PageHeader } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import { analyticsService, validateAnalyticsDateRange } from "../../../services/analyticsService";
import {
  formatInteger,
  formatPercent,
  formatRoas,
  formatUsd,
} from "../../../services/dashboardService";
import { ApiClientError } from "../../../types/api";
import {
  CANONICAL_AUDIENCE_TYPES,
  CANONICAL_CREATIVE_TYPES,
  CANONICAL_FUNNEL_STAGES,
  CANONICAL_RETARGETING_TYPES,
  type CampaignAudienceType,
  type CampaignCreativeType,
  type CampaignFunnelStage,
  type CampaignPerformanceItem,
  type CampaignRetargetingType,
} from "../../../types/analytics";
import { getAnalyticsCapabilities } from "../analyticsAccess";
import { AnalyticsErrorBanner, type AnalyticsErrorInfo } from "../components/AnalyticsShared";

export const CampaignPerformancePage: React.FC = () => {
  const { user } = useAuth();
  const caps = useMemo(() => getAnalyticsCapabilities(user), [user]);

  const [funnel, setFunnel] = useState<CampaignFunnelStage | "">("");
  const [retargeting, setRetargeting] = useState<CampaignRetargetingType | "">("");
  const [audience, setAudience] = useState<CampaignAudienceType | "">("");
  const [creative, setCreative] = useState<CampaignCreativeType | "">("");
  const [startDateInput, setStartDateInput] = useState("");
  const [endDateInput, setEndDateInput] = useState("");
  const [appliedStartDate, setAppliedStartDate] = useState("");
  const [appliedEndDate, setAppliedEndDate] = useState("");
  const [dateError, setDateError] = useState<string | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);

  const [rows, setRows] = useState<readonly CampaignPerformanceItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [errorInfo, setErrorInfo] = useState<AnalyticsErrorInfo | null>(null);

  useEffect(() => {
    if (!caps.canReadCampaignAnalytics) {
      setIsLoading(false);
      return;
    }

    const controller = new AbortController();
    setIsLoading(true);
    setErrorInfo(null);

    analyticsService
      .getCampaignPerformance(
        {
          start_date: appliedStartDate || undefined,
          end_date: appliedEndDate || undefined,
          funnel,
          retargeting,
          audience,
          creative,
        },
        controller.signal
      )
      .then((res) => {
        if (controller.signal.aborted) return;
        setRows(res.data ?? []);
        setIsLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;
        setRows([]);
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
            message: "Không thể tải bảng hiệu suất cấu hình chiến dịch.",
            requestId: null,
          });
        }
        setIsLoading(false);
      });

    return () => controller.abort();
  }, [
    caps.canReadCampaignAnalytics,
    funnel,
    retargeting,
    audience,
    creative,
    appliedStartDate,
    appliedEndDate,
    reloadNonce,
  ]);

  const handleApplyDates = (e: React.FormEvent) => {
    e.preventDefault();
    const err = validateAnalyticsDateRange(startDateInput, endDateInput);
    if (err) {
      setDateError(err);
      return;
    }
    setDateError(null);
    setAppliedStartDate(startDateInput.trim());
    setAppliedEndDate(endDateInput.trim());
  };

  const handleReset = () => {
    setFunnel("");
    setRetargeting("");
    setAudience("");
    setCreative("");
    setStartDateInput("");
    setEndDateInput("");
    setAppliedStartDate("");
    setAppliedEndDate("");
    setDateError(null);
  };

  const columns = useMemo<readonly DataTableColumn<CampaignPerformanceItem>[]>(
    () => [
      {
        key: "campaign",
        header: "Mã cấu hình",
        render: (row) => <strong className="mono">{row.campaign_id}</strong>,
      },
      {
        key: "config",
        header: "Cấu hình (Phễu · Nhắm lại · Tệp · Sáng tạo)",
        render: (row) => (
          <div style={{ display: "flex", gap: "6px", flexWrap: "wrap", alignItems: "center", fontSize: "12px" }}>
            <Badge variant="neutral">{row.funnel}</Badge>
            <span style={{ color: "var(--mip-int-text-secondary)" }}>{row.retargeting}</span>
            <span style={{ color: "var(--mip-int-text-muted)" }}>·</span>
            <span style={{ color: "var(--mip-int-text-secondary)" }}>{row.audience}</span>
            <span style={{ color: "var(--mip-int-text-muted)" }}>·</span>
            <span style={{ color: "var(--mip-int-text-muted)" }}>{row.creative}</span>
          </div>
        ),
      },
      {
        key: "weeks",
        header: "Số tuần",
        align: "right",
        render: (row) => <span className="mono">{formatInteger(row.record_count)}</span>,
      },
      {
        key: "spend",
        header: "Chi tiêu",
        align: "right",
        render: (row) => <span className="mono">{formatUsd(row.spend)}</span>,
      },
      {
        key: "conversions",
        header: "Chuyển đổi",
        align: "right",
        render: (row) => <span className="mono">{formatInteger(row.conversions)}</span>,
      },
      {
        key: "revenue",
        header: "Doanh thu ước tính",
        align: "right",
        render: (row) => <span className="mono" style={{ fontWeight: 600 }}>{formatUsd(row.derived_revenue)}</span>,
      },
      {
        key: "roas",
        header: "ROAS",
        align: "right",
        render: (row) => (
          <span className="mono" style={{ fontWeight: 600, color: "#0f766e" }}>
            {row.blended_roas !== null ? formatRoas(row.blended_roas) : "N/A"}
          </span>
        ),
      },
      {
        key: "cpa",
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
        header: "CTR TB",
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
        moduleLabel="Cấu hình chiến dịch"
        roleCode={user?.role_code ?? null}
        backHref="/internal/dashboard"
      />
    );
  }

  return (
    <div className="stack-md">
      <PageHeader
        title="Hiệu suất theo Cấu hình Chiến dịch"
        subtitle="Đối chiếu chỉ số chi tiêu, chuyển đổi, CPA và ROAS theo từng tổ hợp tầng phễu, định dạng sáng tạo và tệp đối tượng."
        badge={<Badge variant="neutral">{formatInteger(rows.length)} cấu hình</Badge>}
      />

      <form onSubmit={handleApplyDates} className="stack-xs">
        <FilterBar
          ariaLabel="Lọc hiệu suất cấu hình chiến dịch theo chiều và ngày"
          actions={
            <div style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap" }}>
              <button type="submit" className="btn btn-primary btn-sm">
                Áp dụng ngày
              </button>
              <button type="button" className="btn btn-secondary btn-sm" onClick={handleReset}>
                Đặt lại tất cả
              </button>
            </div>
          }
        >
          <FilterGroup label="Funnel" htmlFor="mip-cp-funnel">
            <select
              id="mip-cp-funnel"
              className="form-input mip-crm-select-compact"
              value={funnel}
              onChange={(e) => setFunnel(e.target.value as CampaignFunnelStage | "")}
            >
              <option value="">Tất cả Funnel</option>
              {CANONICAL_FUNNEL_STAGES.map((f) => (
                <option key={f} value={f}>
                  {f}
                </option>
              ))}
            </select>
          </FilterGroup>

          <FilterGroup label="Retargeting" htmlFor="mip-cp-retargeting">
            <select
              id="mip-cp-retargeting"
              className="form-input mip-crm-select-compact"
              value={retargeting}
              onChange={(e) => setRetargeting(e.target.value as CampaignRetargetingType | "")}
            >
              <option value="">Tất cả Retargeting</option>
              {CANONICAL_RETARGETING_TYPES.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          </FilterGroup>

          <FilterGroup label="Audience" htmlFor="mip-cp-audience">
            <select
              id="mip-cp-audience"
              className="form-input mip-crm-select-compact"
              value={audience}
              onChange={(e) => setAudience(e.target.value as CampaignAudienceType | "")}
            >
              <option value="">Tất cả Audience</option>
              {CANONICAL_AUDIENCE_TYPES.map((a) => (
                <option key={a} value={a}>
                  {a}
                </option>
              ))}
            </select>
          </FilterGroup>

          <FilterGroup label="Creative" htmlFor="mip-cp-creative">
            <select
              id="mip-cp-creative"
              className="form-input mip-crm-select-compact"
              value={creative}
              onChange={(e) => setCreative(e.target.value as CampaignCreativeType | "")}
            >
              <option value="">Tất cả Creative</option>
              {CANONICAL_CREATIVE_TYPES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </FilterGroup>

          <FilterGroup label="Từ ngày" htmlFor="mip-cp-start">
            <input
              id="mip-cp-start"
              type="date"
              className="form-input mip-crm-input-compact mono"
              value={startDateInput}
              onChange={(e) => setStartDateInput(e.target.value)}
            />
          </FilterGroup>

          <FilterGroup label="Đến ngày" htmlFor="mip-cp-end">
            <input
              id="mip-cp-end"
              type="date"
              className="form-input mip-crm-input-compact mono"
              value={endDateInput}
              onChange={(e) => setEndDateInput(e.target.value)}
            />
          </FilterGroup>
        </FilterBar>
        {dateError && (
          <InlineFeedback variant="warning" title="Khoảng ngày không hợp lệ" message={dateError} />
        )}
      </form>

      {errorInfo ? (
        <AnalyticsErrorBanner error={errorInfo} onRetry={() => setReloadNonce((n) => n + 1)} />
      ) : (
        <DataTable
          columns={columns}
          rows={rows}
          getRowKey={(row) => row.campaign_id}
          ariaLabel="Bảng hiệu suất các cấu hình chiến dịch"
          isLoading={isLoading}
          emptyTitle="Không có cấu hình chiến dịch khớp bộ lọc"
          emptyDescription="Thử thay đổi hoặc đặt lại các bộ lọc chiều chiến dịch và khoảng ngày."
        />
      )}
    </div>
  );
};

export default CampaignPerformancePage;

