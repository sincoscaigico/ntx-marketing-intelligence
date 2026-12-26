import React, { useId, useMemo } from "react";
import { Link, NavLink, Outlet } from "react-router-dom";
import { Drawer, InlineFeedback } from "../../../components/internal";
import { Badge, type BadgeVariant } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import { formatDateTimeShort, formatInteger } from "../../../services/dashboardService";
import type { CrmContactRecord } from "../../../types/crm";
import { CANONICAL_PIPELINE_STAGES, type PaginationMeta } from "../../../types/dashboard";
import { getCrmWorkflowCapabilities } from "../crmAccess";

const STAGE_LABEL_MAP: Readonly<Record<string, string>> = Object.fromEntries(
  CANONICAL_PIPELINE_STAGES.map((stage) => [stage.code, stage.label])
);

export function stageBadgeVariant(stageCode: string): BadgeVariant {
  if (stageCode === "WON") return "success";
  if (stageCode === "LOST") return "danger";
  if (stageCode === "NEGOTIATION" || stageCode === "PROPOSAL") return "warning";
  return "primary";
}

export const CrmStageBadge: React.FC<{ readonly stageCode: string }> = ({ stageCode }) => (
  <Badge variant={stageBadgeVariant(stageCode)}>
    {STAGE_LABEL_MAP[stageCode] ?? stageCode}
  </Badge>
);

export const CrmAccountTierBadge: React.FC<{ readonly accessTier: "FULL" | "SHARED_MASKED" }> = ({
  accessTier,
}) =>
  accessTier === "FULL" ? (
    <Badge variant="success">Toàn quyền</Badge>
  ) : (
    <Badge variant="warning">Giới hạn thông tin</Badge>
  );

const CREATION_MODE_LABELS: Readonly<Record<string, string>> = {
  PUBLIC_FORM: "Biểu mẫu Website",
  SALES_MANUAL: "Tạo nội bộ",
};

export const CrmCreationModeBadge: React.FC<{ readonly creationMode: string }> = ({
  creationMode,
}) => {
  const variant: BadgeVariant =
    creationMode === "PUBLIC_FORM"
      ? "info"
      : creationMode === "SALES_MANUAL"
        ? "primary"
        : "neutral";
  return <Badge variant={variant}>{CREATION_MODE_LABELS[creationMode] ?? creationMode}</Badge>;
};

export const CrmWorkspaceShell: React.FC = () => {
  const { user } = useAuth();
  const caps = useMemo(() => getCrmWorkflowCapabilities(user), [user]);

  return (
    <div className="stack-md">
      <nav className="mip-crm-subnav" aria-label="Điều hướng phân hệ Khách hàng (CRM)">
        <NavLink
          to="/internal/crm"
          end
          className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
        >
          Tổng quan CRM
        </NavLink>
        {caps.canListLeads && (
          <NavLink
            to="/internal/crm/leads"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Khách hàng tiềm năng
          </NavLink>
        )}
        {caps.canListAccounts && (
          <NavLink
            to="/internal/crm/accounts"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Doanh nghiệp
          </NavLink>
        )}
        {caps.canViewAccountContacts && (
          <NavLink
            to="/internal/crm/contacts"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Người liên hệ
          </NavLink>
        )}
        {caps.canReadFollowUps && (
          <NavLink
            to="/internal/crm/follow-ups"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Lịch chăm sóc
          </NavLink>
        )}
        {caps.canReadAppointments && (
          <NavLink
            to="/internal/crm/appointments"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Lịch hẹn
          </NavLink>
        )}
        {caps.canReadConsultations && (
          <NavLink
            to="/internal/crm/consultations"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Yêu cầu tư vấn
          </NavLink>
        )}
        {caps.canReadContactInquiries && (
          <NavLink
            to="/internal/crm/inquiries"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Liên hệ chung
          </NavLink>
        )}
      </nav>

      <Outlet />
    </div>
  );
};

export const CrmPaginationControls: React.FC<{
  readonly pagination: PaginationMeta;
  readonly isLoading?: boolean;
  readonly onPageChange: (nextPage: number) => void;
  readonly onPageSizeChange?: (nextSize: number) => void;
}> = ({ pagination, isLoading = false, onPageChange, onPageSizeChange }) => {
  const pageSizeId = useId();
  const totalPages = Math.max(1, pagination.total_pages || 1);
  return (
    <div className="mip-crm-pagination" aria-label="Điều khiển phân trang dữ liệu">
      <span className="mip-crm-pagination-info">
        Trang <strong className="mono">{pagination.page}</strong> /{" "}
        <strong className="mono">{totalPages}</strong> — Tổng{" "}
        <strong className="mono">{formatInteger(pagination.total)}</strong> bản ghi trong phạm vi quyền
      </span>
      <div className="mip-crm-pagination-actions">
        {onPageSizeChange && (
          <label htmlFor={pageSizeId} className="mip-crm-pagesize-label">
            <span>Hiển thị</span>
            <select
              id={pageSizeId}
              name="crm_page_size"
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

export const CrmErrorBanner: React.FC<{
  readonly status: "forbidden" | "not_found" | "validation" | "rate_limited" | "error";
  readonly message: string;
  readonly requestId: string | null;
  readonly onRetry?: () => void;
  readonly backHref?: string;
  readonly backLabel?: string;
}> = ({ status, message, requestId, onRetry, backHref, backLabel }) => {
  const titleMap: Record<typeof status, string> = {
    forbidden: "Không có quyền truy cập bản ghi CRM này",
    not_found: "Không tìm thấy bản ghi CRM yêu cầu",
    validation: "Tham số truy vấn không hợp lệ",
    rate_limited: "Quá giới hạn tần suất truy vấn",
    error: "Không thể tải dữ liệu CRM",
  };

  return (
    <div className="stack-sm">
      <InlineFeedback
        variant={status === "forbidden" || status === "not_found" || status === "rate_limited" ? "warning" : "error"}
        title={titleMap[status]}
        message={message}
      />
      <div className="mip-dash-error-footer">
        {requestId && <span className="mono mip-dash-request-id">Request ID: {requestId}</span>}
        <div style={{ display: "flex", gap: "var(--space-3)", flexWrap: "wrap" }}>
          {onRetry && status !== "forbidden" && status !== "not_found" && (
            <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>
              Thử lại
            </button>
          )}
          {backHref && backLabel && (
            <Link to={backHref} className="btn btn-secondary btn-sm">
              {backLabel}
            </Link>
          )}
        </div>
      </div>
    </div>
  );
};

export const ContactDetailDrawer: React.FC<{
  readonly contact: CrmContactRecord | null;
  readonly accountName?: string;
  readonly accountId?: number;
  readonly onClose: () => void;
}> = ({ contact, accountName, accountId, onClose }) => (
  <Drawer
    isOpen={contact !== null}
    title={contact ? contact.full_name : "Chi tiết người liên hệ"}
    description="Thông tin chi tiết người liên hệ gắn với doanh nghiệp."
    size="sm"
    onClose={onClose}
    footer={
      <button type="button" className="btn btn-secondary btn-sm" onClick={onClose}>
        Đóng
      </button>
    }
  >
    {contact && (
      <dl className="mip-crm-dl">
        <div>
          <dt>Vai trò liên hệ</dt>
          <dd>
            {contact.is_primary ? (
              <Badge variant="primary">Liên hệ chính</Badge>
            ) : (
              <Badge variant="neutral">Liên hệ phụ</Badge>
            )}
            {contact.is_anonymized && (
              <span style={{ marginLeft: "6px" }}>
                <Badge variant="warning">Đã ẩn danh</Badge>
              </span>
            )}
          </dd>
        </div>
        <div>
          <dt>Chức danh</dt>
          <dd>{contact.job_title ?? "—"}</dd>
        </div>
        <div>
          <dt>Email</dt>
          <dd className="mono">{contact.email ?? "—"}</dd>
        </div>
        <div>
          <dt>Số điện thoại</dt>
          <dd className="mono">{contact.phone ?? "—"}</dd>
        </div>
        <div>
          <dt>Doanh nghiệp liên kết</dt>
          <dd>
            {accountId ? (
              <Link to={`/internal/crm/accounts/${accountId}`} onClick={onClose}>
                {accountName ?? `Doanh nghiệp #${accountId}`}
              </Link>
            ) : (
              accountName ?? "—"
            )}
          </dd>
        </div>
        <div>
          <dt>Ngày tạo</dt>
          <dd className="mono">{formatDateTimeShort(contact.created_at)}</dd>
        </div>
      </dl>
    )}
  </Drawer>
);

