import React from "react";
import { Link } from "react-router-dom";

export const LoadingState: React.FC<{
  title?: string;
  description?: string;
  variant?: "cards" | "panel";
  count?: number;
}> = ({
  title = "Đang tải dữ liệu...",
  description = "Hệ thống đang truy xuất thông tin từ máy chủ.",
  variant = "panel",
  count = 6,
}) => {
  if (variant === "cards") {
    return (
      <div role="status" aria-live="polite" aria-label={title} aria-busy="true">
        <div className="skeleton-grid">
          {Array.from({ length: count }).map((_, index) => (
            <div key={index} className="skeleton-card" />
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="state-panel" role="status" aria-live="polite" aria-busy="true">
      <strong>{title}</strong>
      <p style={{ color: "var(--color-text-secondary)", maxWidth: "48ch" }}>{description}</p>
    </div>
  );
};

export const EmptyState: React.FC<{
  title: string;
  description: string;
  action?: React.ReactNode;
}> = ({ title, description, action }) => (
  <div className="state-panel" role="status">
    <strong style={{ fontSize: "var(--text-base)" }}>{title}</strong>
    <p style={{ color: "var(--color-text-secondary)", maxWidth: "52ch" }}>{description}</p>
    {action}
  </div>
);

export const ErrorState: React.FC<{
  title?: string;
  message: string;
  code?: string;
  requestId?: string | null;
  onRetry?: () => void;
  secondaryAction?: React.ReactNode;
}> = ({
  title = "Không thể tải dữ liệu",
  message,
  code,
  requestId,
  onRetry,
  secondaryAction,
}) => (
  <div className="state-panel state-panel-error" role="alert">
    <strong style={{ color: "var(--color-danger)", fontSize: "var(--text-base)" }}>{title}</strong>
    <p style={{ color: "var(--color-text-primary)", maxWidth: "56ch" }}>{message}</p>
    {(code || requestId) && (
      <p className="mono" style={{ fontSize: "var(--text-xs)", color: "var(--color-text-muted)" }}>
        {code ? `Mã lỗi: ${code}` : ""}
        {code && requestId ? " | " : ""}
        {requestId ? `Request ID: ${requestId}` : ""}
      </p>
    )}
    {(onRetry || secondaryAction) && (
      <div style={{ display: "flex", gap: "var(--space-3)", flexWrap: "wrap", justifyContent: "center" }}>
        {onRetry && (
          <button type="button" className="btn btn-primary" onClick={onRetry}>
            Thử lại
          </button>
        )}
        {secondaryAction}
      </div>
    )}
  </div>
);

export const NotFoundState: React.FC<{
  title?: string;
  description?: string;
  backHref?: string;
  backLabel?: string;
}> = ({
  title = "404 — Không tìm thấy trang",
  description = "Đường dẫn bạn truy cập không tồn tại hoặc đã được di chuyển.",
  backHref = "/",
  backLabel = "Quay về trang chủ",
}) => (
  <div className="public-container">
    <div className="state-panel">
      <span className="badge badge-warning">HTTP 404</span>
      <h1 className="page-title">{title}</h1>
      <p style={{ color: "var(--color-text-secondary)", maxWidth: "52ch" }}>{description}</p>
      <div style={{ display: "flex", gap: "var(--space-3)", flexWrap: "wrap", justifyContent: "center" }}>
        <Link to={backHref} className="btn btn-primary">
          {backLabel}
        </Link>
        <Link to="/services" className="btn btn-secondary">
          Xem danh mục dịch vụ
        </Link>
      </div>
    </div>
  </div>
);

interface RouteErrorBoundaryState {
  hasError: boolean;
}

export class RouteErrorBoundary extends React.Component<
  { children: React.ReactNode },
  RouteErrorBoundaryState
> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError(): RouteErrorBoundaryState {
    return { hasError: true };
  }

  override render(): React.ReactNode {
    if (this.state.hasError) {
      return (
        <div className="public-container">
          <ErrorState
            title="Đã xảy ra lỗi hiển thị giao diện"
            message="Một thành phần gặp sự cố ngoài dự kiến. Bạn có thể tải lại trang hoặc quay về trang chủ để tiếp tục."
            onRetry={() => window.location.reload()}
            secondaryAction={
              <a href="/" className="btn btn-secondary">
                Quay về trang chủ
              </a>
            }
          />
        </div>
      );
    }
    return this.props.children;
  }
}

