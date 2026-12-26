import React from "react";
import { Link } from "react-router-dom";

export const AccessDeniedState: React.FC<{
  readonly title?: string;
  readonly description?: string;
  readonly moduleLabel?: string;
  readonly roleCode?: string | null;
  readonly backHref?: string;
  readonly backLabel?: string;
}> = ({
  title = "Không có quyền truy cập phân hệ này",
  description = "Tài khoản hiện tại chưa được cấp quyền Backend tương ứng cho khu vực này. Nếu cần bổ sung quyền, vui lòng liên hệ quản trị viên hệ thống.",
  moduleLabel,
  roleCode,
  backHref = "/internal/dashboard",
  backLabel = "Quay về Dashboard",
}) => (
  <div className="state-panel" role="alert">
    <span className="badge badge-warning">HTTP 403 — Access Denied</span>
    <h1 className="page-title">{title}</h1>
    <p style={{ color: "var(--color-text-secondary)", maxWidth: "56ch" }}>{description}</p>
    {(roleCode || moduleLabel) && (
      <p className="mono" style={{ fontSize: "var(--text-xs)", color: "var(--color-text-muted)" }}>
        {roleCode ? `Vai trò: ${roleCode}` : ""}
        {roleCode && moduleLabel ? " | " : ""}
        {moduleLabel ? `Phân hệ: ${moduleLabel}` : ""}
      </p>
    )}
    <Link to={backHref} className="btn btn-primary">
      {backLabel}
    </Link>
  </div>
);

export const SessionExpiredState: React.FC<{
  readonly title?: string;
  readonly description?: string;
  readonly loginHref?: string;
}> = ({
  title = "Phiên làm việc đã hết hạn",
  description = "Phiên xác thực nội bộ không còn hiệu lực hoặc đã bị thu hồi. Vui lòng đăng nhập lại để tiếp tục công việc.",
  loginHref = "/internal/login",
}) => (
  <div className="state-panel" role="alert">
    <span className="badge badge-warning">Session Expired</span>
    <h1 className="page-title">{title}</h1>
    <p style={{ color: "var(--color-text-secondary)", maxWidth: "52ch" }}>{description}</p>
    <Link to={loginHref} className="btn btn-primary">
      Đăng nhập lại
    </Link>
  </div>
);

export type InlineFeedbackVariant = "info" | "success" | "warning" | "error";

export const InlineFeedback: React.FC<{
  readonly variant?: InlineFeedbackVariant;
  readonly title?: string;
  readonly message: string;
}> = ({ variant = "info", title, message }) => {
  const role = variant === "error" || variant === "warning" ? "alert" : "status";
  return (
    <div className={`mip-ui-inline-feedback mip-ui-inline-${variant}`} role={role}>
      {title && <strong>{title}</strong>}
      <span>{message}</span>
    </div>
  );
};

export const SkeletonBlock: React.FC<{
  readonly width?: string;
  readonly height?: string;
  readonly label?: string;
}> = ({ width = "100%", height = "18px", label }) => (
  <span
    className="mip-ui-skeleton"
    style={{ width, height }}
    aria-hidden={label ? undefined : true}
    aria-label={label}
    role={label ? "status" : undefined}
  />
);

