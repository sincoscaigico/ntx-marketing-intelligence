import React, { useId, useMemo, useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { InlineFeedback } from "../../../components/internal";
import { Badge } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import { formatDateShort, formatInteger, formatRoas, formatUsd } from "../../../services/dashboardService";
import { ApiClientError, type ValidationFieldError } from "../../../types/api";
import type { AnalyticsTimelineItem } from "../../../types/analytics";
import type { PaginationMeta } from "../../../types/dashboard";
import { getAnalyticsCapabilities } from "../analyticsAccess";

export const AnalyticsWorkspaceShell: React.FC = () => {
  const { user } = useAuth();
  const caps = useMemo(() => getAnalyticsCapabilities(user), [user]);

  return (
    <div className="stack-md">
      <nav className="mip-crm-subnav" aria-label="Điều hướng phân hệ Phân tích chiến dịch">
        {caps.canReadCampaignAnalytics && (
          <NavLink
            to="/internal/analytics"
            end
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Tổng quan chiến dịch
          </NavLink>
        )}
        {caps.canReadCampaignAnalytics && (
          <NavLink
            to="/internal/analytics/campaigns"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Cấu hình chiến dịch (36)
          </NavLink>
        )}
        {caps.canReadAnonymousLeadFunnel && (
          <NavLink
            to="/internal/analytics/lead-funnel"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Phễu chuyển đổi ẩn danh
          </NavLink>
        )}
        {caps.canReadDatasets && (
          <NavLink
            to="/internal/analytics/datasets"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Dữ liệu CSV
          </NavLink>
        )}
      </nav>

      <Outlet />
    </div>
  );
};

export interface AnalyticsErrorInfo {
  readonly status: "forbidden" | "validation" | "rate_limited" | "unavailable" | "error";
  readonly message: string;
  readonly requestId: string | null;
}

export const AnalyticsErrorBanner: React.FC<{
  readonly error: AnalyticsErrorInfo;
  readonly onRetry?: () => void;
}> = ({ error, onRetry }) => {
  const titles: Record<AnalyticsErrorInfo["status"], string> = {
    forbidden: "Không có quyền truy cập dữ liệu phân tích này",
    validation: "Tham số bộ lọc không hợp lệ",
    rate_limited: "Quá giới hạn tần suất truy vấn",
    unavailable: "Máy chủ Analytics hiện tạm thời không khả dụng",
    error: "Không thể tải dữ liệu Analytics",
  };

  return (
    <div className="stack-xs" role="alert">
      <InlineFeedback
        variant={error.status === "forbidden" || error.status === "validation" || error.status === "rate_limited" ? "warning" : "error"}
        title={titles[error.status]}
        message={error.message}
      />
      <div className="mip-dash-error-footer">
        {error.requestId && (
          <span className="mono mip-dash-request-id">Request ID: {error.requestId}</span>
        )}
        {onRetry && error.status !== "forbidden" && (
          <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>
            Thử lại
          </button>
        )}
      </div>
    </div>
  );
};

export interface BarMetricItem {
  readonly label: string;
  readonly value: number;
  readonly displayValue: string;
  readonly subLabel?: string;
}

/**
 * Accessible horizontal bar comparison without external chart dependencies.
 * Always paired with a structured tabular view for full numeric precision.
 */
export const AnalyticsHorizontalBars: React.FC<{
  readonly title: string;
  readonly subtitle: string;
  readonly unitLabel: string;
  readonly tone?: "cobalt" | "teal" | "amber" | "coral";
  readonly items: readonly BarMetricItem[];
}> = ({ title, subtitle, unitLabel, tone = "cobalt", items }) => {
  const maxVal = items.reduce((acc, item) => (item.value > acc ? item.value : acc), 0);
  const totalVal = items.reduce((acc, item) => acc + Math.max(0, item.value), 0);

  return (
    <div className="mip-an-chart-card">
      <div className="mip-an-chart-header">
        <div>
          <h3 className="mip-an-chart-title">{title}</h3>
          <p className="mip-an-chart-subtitle">{subtitle}</p>
        </div>
        <Badge variant="neutral">{unitLabel}</Badge>
      </div>

      {items.length === 0 ? (
        <p className="mip-an-chart-empty">Không có dữ liệu trong khoảng lọc hiện tại.</p>
      ) : (
        <div className="mip-an-bar-list" role="list" aria-label={title}>
          {items.map((item) => {
            const pct = maxVal > 0 ? Math.max(3, Math.round((item.value / maxVal) * 100)) : 0;
            const sharePct = totalVal > 0 ? Math.round((Math.max(0, item.value) / totalVal) * 100) : 0;
            return (
              <div key={item.label} className="ntx-hbar-row" role="listitem">
                <div className="ntx-hbar-top">
                  <span className="ntx-hbar-label">{item.label}</span>
                  <span className="mono ntx-hbar-metric">
                    <strong>{item.displayValue}</strong>
                    {item.subLabel ? ` · ${item.subLabel}` : ""}
                    {totalVal > 0 ? ` (${sharePct}%)` : ""}
                  </span>
                </div>
                <div className="ntx-hbar-track" aria-hidden="true">
                  <div
                    className={`ntx-hbar-fill ntx-hbar-fill-${tone}`}
                    style={{ width: `${pct}%` }}
                  />
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};

/**
 * Interactive pure-SVG observed weekly timeline chart (`GET /api/v1/analytics/timeline`).
 * Strictly renders ONLY dates present in backend response — ZERO fabricated date interpolation.
 */
export const AnalyticsTimelineChart: React.FC<{
  readonly rows: readonly AnalyticsTimelineItem[];
  readonly periodLabel: string;
}> = ({ rows, periodLabel }) => {
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);
  const gradId = useId();

  if (rows.length === 0) {
    return (
      <div className="mip-an-chart-card">
        <div className="mip-an-chart-header">
          <div>
            <h3 className="mip-an-chart-title">Xu hướng tuần: Chi tiêu &amp; Doanh thu ước tính</h3>
            <p className="mip-an-chart-subtitle">Kỳ báo cáo: {periodLabel}</p>
          </div>
          <Badge variant="neutral">USD</Badge>
        </div>
        <p className="mip-an-chart-empty">
          Không có bản ghi tuần nào khớp với khoảng thời gian đã chọn.
        </p>
      </div>
    );
  }

  const width = 820;
  const height = 256;
  const padLeft = 62;
  const padRight = 20;
  const padTop = 20;
  const padBottom = 34;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  const rawMaxY = rows.reduce((acc, r) => Math.max(acc, r.spend, r.derived_revenue), 1);
  const maxY = rawMaxY * 1.08;

  const xFor = (idx: number) =>
    rows.length === 1 ? padLeft + plotW / 2 : padLeft + (idx / (rows.length - 1)) * plotW;
  const yFor = (val: number) => padTop + plotH - (val / maxY) * plotH;

  const revCoords = rows.map((r, i) => ({ x: xFor(i), y: yFor(r.derived_revenue) }));
  const spendCoords = rows.map((r, i) => ({ x: xFor(i), y: yFor(r.spend) }));

  const revLinePath = revCoords
    .map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.y.toFixed(1)}`)
    .join(" ");
  const spendLinePath = spendCoords
    .map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.y.toFixed(1)}`)
    .join(" ");

  const baselineY = (padTop + plotH).toFixed(1);
  const revAreaPath =
    rows.length > 1
      ? `${revLinePath} L${revCoords[revCoords.length - 1].x.toFixed(1)},${baselineY} L${revCoords[0].x.toFixed(1)},${baselineY} Z`
      : "";
  const spendAreaPath =
    rows.length > 1
      ? `${spendLinePath} L${spendCoords[spendCoords.length - 1].x.toFixed(1)},${baselineY} L${spendCoords[0].x.toFixed(1)},${baselineY} Z`
      : "";

  const firstDate = formatDateShort(rows[0].date);
  const lastDate = formatDateShort(rows[rows.length - 1].date);

  // Pick up to 6 evenly spaced X-axis tick indices
  const tickCount = Math.min(6, rows.length);
  const xTickIndices = Array.from({ length: tickCount }, (_, i) =>
    tickCount === 1 ? 0 : Math.round((i / (tickCount - 1)) * (rows.length - 1))
  );

  const activeIdx = hoveredIdx !== null && hoveredIdx < rows.length ? hoveredIdx : rows.length - 1;
  const activeRow = rows[activeIdx];
  const revGradId = `${gradId}-rev`;
  const spendGradId = `${gradId}-spend`;

  return (
    <div className="mip-an-chart-card">
      <div className="mip-an-chart-header">
        <div>
          <h3 className="mip-an-chart-title">
            Xu hướng theo tuần: Doanh thu ước tính &amp; Chi tiêu
          </h3>
          <p className="mip-an-chart-subtitle">
            {rows.length} tuần quan sát · Kỳ: {periodLabel}
          </p>
        </div>
        <div className="mip-an-legend" aria-label="Chú giải biểu đồ">
          <span className="mip-an-legend-item">
            <span className="mip-an-swatch mip-an-swatch-rev" aria-hidden="true" />
            Doanh thu ước tính
          </span>
          <span className="mip-an-legend-item">
            <span className="mip-an-swatch mip-an-swatch-spend" aria-hidden="true" />
            Chi tiêu
          </span>
        </div>
      </div>

      {activeRow && (
        <div className="ntx-chart-readout" aria-live="polite">
          <span>
            {hoveredIdx !== null ? "Tuần đang xem:" : "Tuần gần nhất:"}{" "}
            <strong>{formatDateShort(activeRow.date)}</strong>
          </span>
          <span>
            Doanh thu: <strong className="ntx-readout-rev">{formatUsd(activeRow.derived_revenue)}</strong>
          </span>
          <span>
            Chi tiêu: <strong className="ntx-readout-spend">{formatUsd(activeRow.spend)}</strong>
          </span>
          <span>
            ROAS: <strong>{activeRow.blended_roas !== null ? formatRoas(activeRow.blended_roas) : "N/A"}</strong>
          </span>
          <span>
            Chuyển đổi: <strong>{formatInteger(activeRow.conversions)}</strong>
          </span>
        </div>
      )}

      <div className="mip-an-svg-wrap">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="mip-an-svg"
          role="img"
          aria-label={`Biểu đồ đường hiển thị ${rows.length} tuần quan sát từ ${firstDate} đến ${lastDate}.`}
          onMouseLeave={() => setHoveredIdx(null)}
        >
          <defs>
            <linearGradient id={revGradId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="var(--color-primary)" stopOpacity="0.18" />
              <stop offset="100%" stopColor="var(--color-primary)" stopOpacity="0.01" />
            </linearGradient>
            <linearGradient id={spendGradId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="var(--chart-series-amber)" stopOpacity="0.14" />
              <stop offset="100%" stopColor="var(--chart-series-amber)" stopOpacity="0.01" />
            </linearGradient>
          </defs>

          {[0, 0.25, 0.5, 0.75, 1].map((ratio) => {
            const y = padTop + plotH * (1 - ratio);
            const val = maxY * ratio;
            return (
              <g key={ratio}>
                <line
                  x1={padLeft}
                  y1={y}
                  x2={width - padRight}
                  y2={y}
                  stroke="var(--chart-grid-line)"
                  strokeOpacity={ratio === 0 ? 1 : 0.7}
                  strokeDasharray={ratio === 0 ? undefined : "3 3"}
                />
                <text
                  x={padLeft - 8}
                  y={y + 3.5}
                  textAnchor="end"
                  fontSize="10"
                  fill="var(--chart-axis-text)"
                >
                  {val >= 1000 ? `$${(val / 1000).toFixed(1)}k` : `$${Math.round(val)}`}
                </text>
              </g>
            );
          })}

          {rows.length > 1 && (
            <>
              <path d={revAreaPath} fill={`url(#${revGradId})`} />
              <path d={spendAreaPath} fill={`url(#${spendGradId})`} />
              <path
                d={revLinePath}
                fill="none"
                stroke="var(--color-primary)"
                strokeWidth="2.2"
                strokeLinejoin="round"
                strokeLinecap="round"
              />
              <path
                d={spendLinePath}
                fill="none"
                stroke="var(--chart-series-amber)"
                strokeWidth="2"
                strokeLinejoin="round"
                strokeLinecap="round"
              />
            </>
          )}

          {hoveredIdx !== null && hoveredIdx < rows.length && (
            <line
              x1={xFor(hoveredIdx)}
              y1={padTop}
              x2={xFor(hoveredIdx)}
              y2={padTop + plotH}
              stroke="var(--chart-axis-text)"
              strokeOpacity="0.5"
              strokeWidth="1"
              strokeDasharray="3 3"
            />
          )}

          {rows.map((r, i) => {
            const cx = xFor(i);
            const isHovered = hoveredIdx === i;
            const bandW = rows.length > 1 ? plotW / (rows.length - 1) : plotW;
            return (
              <g key={r.date}>
                <circle
                  cx={cx}
                  cy={yFor(r.derived_revenue)}
                  r={isHovered ? 5 : 2.5}
                  fill="var(--color-primary)"
                  stroke={isHovered ? "var(--color-surface)" : "none"}
                  strokeWidth={isHovered ? 2 : 0}
                />
                <circle
                  cx={cx}
                  cy={yFor(r.spend)}
                  r={isHovered ? 5 : 2.5}
                  fill="var(--chart-series-amber)"
                  stroke={isHovered ? "var(--color-surface)" : "none"}
                  strokeWidth={isHovered ? 2 : 0}
                />
                <rect
                  x={Math.max(padLeft, cx - bandW / 2)}
                  y={padTop}
                  width={Math.max(8, bandW)}
                  height={plotH}
                  fill="transparent"
                  className="mip-an-svg-hitarea"
                  onMouseEnter={() => setHoveredIdx(i)}
                >
                  <title>{`${formatDateShort(r.date)} · Doanh thu: ${formatUsd(r.derived_revenue)} · Chi tiêu: ${formatUsd(r.spend)}`}</title>
                </rect>
              </g>
            );
          })}

          {xTickIndices.map((idx, pos) => (
            <text
              key={`${idx}-${pos}`}
              x={xFor(idx)}
              y={height - 10}
              textAnchor={pos === 0 ? "start" : pos === xTickIndices.length - 1 ? "end" : "middle"}
              fontSize="10"
              fill="var(--chart-axis-text)"
            >
              {formatDateShort(rows[idx].date)}
            </text>
          ))}
        </svg>
      </div>
    </div>
  );
};

export interface AnalyticsMutationError {
  readonly message: string;
  readonly status: number | null;
  readonly requestId: string | null;
  readonly fieldErrors: readonly ValidationFieldError[];
}

export function formatAnalyticsMutationError(
  err: unknown,
  fallbackMessage: string
): AnalyticsMutationError {
  if (err instanceof ApiClientError) {
    let prefix = "";
    if (err.status === 403) prefix = "Không đủ quyền thực hiện: ";
    else if (err.status === 409) prefix = "Xung đột dữ liệu: ";
    else if (err.status === 413) prefix = "Tệp vượt giới hạn dung lượng: ";
    else if (err.status === 422) prefix = "Dữ liệu chưa đạt yêu cầu kiểm tra: ";
    else if (err.status === 429) prefix = "Vượt giới hạn tần suất: ";
    return {
      message: `${prefix}${err.message || fallbackMessage}`,
      status: err.status,
      requestId: err.requestId,
      fieldErrors: err.fieldErrors,
    };
  }
  return { message: fallbackMessage, status: null, requestId: null, fieldErrors: [] };
}

export const AnalyticsMutationErrorBox: React.FC<{
  readonly error: AnalyticsMutationError | null;
}> = ({ error }) => {
  if (!error) return null;
  return (
    <div className="stack-xs" role="alert">
      <InlineFeedback
        variant={
          error.status === 403 || error.status === 409 || error.status === 413 || error.status === 429
            ? "warning"
            : "error"
        }
        title="Yêu cầu chưa được máy chủ chấp nhận"
        message={error.message}
      />
      {error.fieldErrors.length > 0 && (
        <ul className="mip-crm-field-error-list">
          {error.fieldErrors.map((fe, idx) => (
            <li key={`${fe.field}-${idx}`}>
              <code className="mono">{fe.field || "payload"}</code>: {fe.message}
            </li>
          ))}
        </ul>
      )}
      {error.requestId && (
        <div className="mono mip-dash-request-id">Request ID: {error.requestId}</div>
      )}
    </div>
  );
};

export const AnalyticsPaginationControls: React.FC<{
  readonly pagination: PaginationMeta;
  readonly isLoading?: boolean;
  readonly onPageChange: (nextPage: number) => void;
  readonly onPageSizeChange?: (nextSize: number) => void;
}> = ({ pagination, isLoading = false, onPageChange, onPageSizeChange }) => {
  const pageSizeId = useId();
  const totalPages = Math.max(1, pagination.total_pages || 1);
  return (
    <div className="mip-crm-pagination" aria-label="Điều khiển phân trang dữ liệu Dataset">
      <span className="mip-crm-pagination-info">
        Trang <strong className="mono">{pagination.page}</strong> /{" "}
        <strong className="mono">{totalPages}</strong> — Tổng{" "}
        <strong className="mono">{formatInteger(pagination.total)}</strong> phiên bản Dataset
      </span>
      <div className="mip-crm-pagination-actions">
        {onPageSizeChange && (
          <label htmlFor={pageSizeId} className="mip-crm-pagesize-label">
            <span>Hiển thị</span>
            <select
              id={pageSizeId}
              name="analytics_page_size"
              className="form-input mip-crm-select-compact"
              value={pagination.page_size}
              disabled={isLoading}
              onChange={(e) => onPageSizeChange(Number(e.target.value))}
              aria-label="Số bản ghi mỗi trang"
            >
              <option value={10}>10</option>
              <option value={20}>20</option>
              <option value={50}>50</option>
            </select>
          </label>
        )}
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          disabled={isLoading || pagination.page <= 1}
          onClick={() => onPageChange(pagination.page - 1)}
        >
          ← Trước
        </button>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          disabled={isLoading || pagination.page >= totalPages}
          onClick={() => onPageChange(pagination.page + 1)}
        >
          Sau →
        </button>
      </div>
    </div>
  );
};
