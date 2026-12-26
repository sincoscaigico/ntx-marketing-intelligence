import React from "react";
import type { PermissionCode } from "../../types/auth";

export type BadgeVariant = "neutral" | "primary" | "success" | "warning" | "danger" | "info";

export const Badge: React.FC<{
  variant?: BadgeVariant;
  children: React.ReactNode;
}> = ({ variant = "neutral", children }) => (
  <span className={`badge badge-${variant}`}>{children}</span>
);

export const PageHeader: React.FC<{
  title: string;
  subtitle?: string;
  badge?: React.ReactNode;
  actions?: React.ReactNode;
}> = ({ title, subtitle, badge, actions }) => (
  <div className="page-header">
    <div>
      {badge && <div style={{ marginBottom: "var(--space-3)" }}>{badge}</div>}
      <h1 className="page-title">{title}</h1>
      {subtitle && <p className="page-subtitle">{subtitle}</p>}
    </div>
    {actions && <div style={{ display: "flex", gap: "var(--space-3)", flexWrap: "wrap" }}>{actions}</div>}
  </div>
);

export const ModulePlaceholder: React.FC<{
  title: string;
  purpose: string;
  requiredPermissions: readonly PermissionCode[];
  permissionSummary?: string;
  plannedEndpoints: readonly string[];
  limitations?: readonly string[];
}> = ({ title, purpose, requiredPermissions, permissionSummary, plannedEndpoints, limitations }) => (
  <div className="stack-lg">
    <PageHeader
      title={title}
      subtitle={purpose}
      badge={<Badge variant="info">Phase 3B Foundation — Chờ triển khai nghiệp vụ ở giai đoạn tiếp theo</Badge>}
    />

    <div className="grid-2">
      <section className="card stack-sm" aria-label="Điều kiện quyền truy cập phân hệ">
        <h2 style={{ fontSize: "var(--text-base)", fontWeight: 700 }}>Mã quyền Backend tương ứng</h2>
        <div style={{ display: "flex", flexWrap: "wrap", gap: "var(--space-2)" }}>
          {requiredPermissions.map((perm) => (
            <Badge key={perm} variant="primary">
              <span className="mono">{perm}</span>
            </Badge>
          ))}
        </div>
        {permissionSummary && (
          <p style={{ color: "var(--color-text-secondary)", fontSize: "var(--text-xs)" }}>
            {permissionSummary}
          </p>
        )}
        <p style={{ color: "var(--color-text-secondary)", fontSize: "var(--text-xs)" }}>
          Lưu ý: Phân quyền trên giao diện chỉ phục vụ điều hướng và hiển thị. Backend FastAPI luôn là nguồn xác thực và ủy quyền chính thức.
        </p>
      </section>

      <section className="card stack-sm" aria-label="Hợp đồng API dự kiến">
        <h2 style={{ fontSize: "var(--text-base)", fontWeight: 700 }}>API Backend liên kết</h2>
        <ul style={{ paddingLeft: "var(--space-5)", color: "var(--color-text-secondary)" }}>
          {plannedEndpoints.map((ep) => (
            <li key={ep} className="mono" style={{ fontSize: "var(--text-xs)", marginBottom: "4px" }}>
              {ep}
            </li>
          ))}
        </ul>
      </section>
    </div>

    {limitations && limitations.length > 0 && (
      <div className="warning-banner" role="note">
        <strong>Ghi chú kỹ thuật & giới hạn đã ghi nhận:</strong>
        <ul style={{ paddingLeft: "var(--space-5)", marginTop: "var(--space-2)" }}>
          {limitations.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </div>
    )}

    <div className="info-banner" role="status">
      Giai đoạn Phase 3B chỉ hoàn thiện nền tảng xác thực, RBAC theo quyền và bộ UI chuẩn. Số liệu nghiệp vụ thật sẽ được kết nối từ Phase 3C trở đi.
    </div>
  </div>
);
