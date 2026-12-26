import React from "react";
import { Link } from "react-router-dom";
import { InlineFeedback, SkeletonBlock } from "../../components/internal/InternalStates";
import { Badge, type BadgeVariant } from "../../components/ui/Primitives";
import type { DashboardWidgetState } from "./useDashboardWidget";

export interface DashboardPanelProps<T> {
  readonly title: string;
  readonly subtitle?: string;
  readonly badge?: { readonly label: string; readonly variant?: BadgeVariant };
  readonly metaText?: string;
  readonly actionLink?: { readonly to: string; readonly label: string };
  readonly headerExtra?: React.ReactNode;
  readonly state: DashboardWidgetState<T>;
  readonly skeletonHeight?: string;
  readonly children: (data: T) => React.ReactNode;
}

/**
 * Reusable Dashboard Panel Shell.
 * Isolates loading, 403 forbidden, 503 service unavailable, and recoverable errors
 * strictly within each widget boundary so sibling widgets remain operational.
 */
export function DashboardPanel<T>({
  title,
  subtitle,
  badge,
  metaText,
  actionLink,
  headerExtra,
  state,
  skeletonHeight = "140px",
  children,
}: DashboardPanelProps<T>): React.ReactElement | null {
  if (state.status === "disabled") {
    return null;
  }

  return (
    <section className="mip-dash-panel" aria-label={title}>
      <header className="mip-dash-panel-header">
        <div className="mip-dash-panel-heading">
          <div className="mip-dash-panel-title-row">
            <h2 className="mip-dash-panel-title">{title}</h2>
            {badge && <Badge variant={badge.variant ?? "neutral"}>{badge.label}</Badge>}
          </div>
          {subtitle && <p className="mip-dash-panel-subtitle">{subtitle}</p>}
          {metaText && <p className="mip-dash-panel-meta mono">{metaText}</p>}
        </div>

        {(headerExtra || actionLink) && (
          <div className="mip-dash-panel-actions">
            {headerExtra}
            {actionLink && (
              <Link to={actionLink.to} className="btn btn-secondary btn-sm">
                {actionLink.label}
              </Link>
            )}
          </div>
        )}
      </header>

      <div className="mip-dash-panel-body">
        {state.status === "loading" && (
          <div className="stack-sm" role="status" aria-live="polite" aria-busy="true">
            <SkeletonBlock height={skeletonHeight} label={`Đang tải ${title}`} />
          </div>
        )}

        {state.status === "forbidden" && (
          <InlineFeedback
            variant="warning"
            title="Không đủ quyền truy cập nguồn dữ liệu này"
            message={
              state.errorMessage ??
              "Tài khoản hiện tại không có quyền xem dữ liệu này. Các mục khác vẫn hoạt động bình thường."
            }
          />
        )}

        {state.status === "unavailable" && (
          <div className="stack-sm">
            <InlineFeedback
              variant="warning"
              title="Dịch vụ dữ liệu tạm thời chưa sẵn sàng"
              message={
                state.errorMessage ??
                "Nguồn dữ liệu hoặc mô hình liên quan hiện chưa khả dụng trong môi trường này."
              }
            />
            <div className="mip-dash-error-footer">
              {state.requestId && (
                <span className="mono mip-dash-request-id">Request ID: {state.requestId}</span>
              )}
              <button type="button" className="btn btn-secondary btn-sm" onClick={state.retry}>
                Thử lại
              </button>
            </div>
          </div>
        )}

        {state.status === "error" && (
          <div className="stack-sm">
            <InlineFeedback
              variant="error"
              title="Không thể tải dữ liệu widget"
              message={state.errorMessage ?? "Đã xảy ra lỗi khi truy xuất dữ liệu từ máy chủ."}
            />
            <div className="mip-dash-error-footer">
              {state.requestId && (
                <span className="mono mip-dash-request-id">Request ID: {state.requestId}</span>
              )}
              <button type="button" className="btn btn-secondary btn-sm" onClick={state.retry}>
                Thử lại
              </button>
            </div>
          </div>
        )}

        {state.status === "ready" && state.data !== null && children(state.data)}
      </div>
    </section>
  );
}

