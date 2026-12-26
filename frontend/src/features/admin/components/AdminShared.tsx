import React, { useMemo } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { InlineFeedback } from "../../../components/internal";
import { Badge } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import { ApiClientError, type ValidationFieldError } from "../../../types/api";
import type { AdminAuditLogScope } from "../../../types/admin";
import { getAdminCapabilities } from "../adminAccess";

// Pure Request-Guard, Pagination & Safe JSON Formatting Helpers

export function isActiveFetchRequest(
  activeController: AbortController | null,
  requestController: AbortController,
  currentEpoch: number,
  requestEpoch: number
): boolean {
  return (
    !requestController.signal.aborted &&
    activeController === requestController &&
    currentEpoch === requestEpoch
  );
}

export interface AuditOffsetPaginationState {
  readonly offset: number;
  readonly limit: number;
  readonly returnedCount: number;
  readonly hasPrevious: boolean;
  readonly hasNext: boolean;
  readonly previousOffset: number;
  readonly nextOffset: number;
  readonly rangeLabel: string;
}

/**
 * Honest offset pagination state for `GET /api/v1/admin/audit-logs`.
 * Backend returns `{ success, scope, data }` with NO `total_count`.
 * - `hasPrevious` is true strictly when `offset > 0`.
 * - `hasNext` is true strictly when `returnedCount === limit`.
 * - Never fabricates total record count or total page count.
 */
export function computeAuditPaginationState(
  offset: number,
  limit: number,
  returnedCount: number
): AuditOffsetPaginationState {
  const safeOffset = Number.isInteger(offset) && offset >= 0 ? offset : 0;
  const safeLimit = Number.isInteger(limit) && limit >= 1 ? limit : 50;
  const safeCount = Number.isInteger(returnedCount) && returnedCount >= 0 ? returnedCount : 0;
  return {
    offset: safeOffset,
    limit: safeLimit,
    returnedCount: safeCount,
    hasPrevious: safeOffset > 0,
    hasNext: safeCount === safeLimit,
    previousOffset: Math.max(0, safeOffset - safeLimit),
    nextOffset: safeOffset + safeLimit,
    rangeLabel:
      safeCount === 0
        ? "0 bản ghi trên trang này"
        : `Bản ghi #${safeOffset + 1} – #${safeOffset + safeCount} (không ước đoán tổng số trang)`,
  };
}

export function formatSafeJson(value: Readonly<Record<string, unknown>> | null): string {
  if (value === null) {
    return "Không có dữ liệu (null)";
  }
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return "Không thể định dạng đối tượng JSON.";
  }
}

export function truncatePreview(text: string | null | undefined, maxLen = 48): string {
  if (!text) return "—";
  const trimmed = text.trim();
  if (trimmed.length <= maxLen) return trimmed;
  return `${trimmed.slice(0, maxLen)}…`;
}

// Workspace Shell (Mirrors MlWorkspaceShell & DecisionSupportWorkspaceShell)

export const AdminWorkspaceShell: React.FC = () => {
  const { user } = useAuth();
  const caps = useMemo(() => getAdminCapabilities(user), [user]);

  return (
    <div className="stack-md">
      <nav className="mip-crm-subnav" aria-label="Điều hướng phân hệ Hệ thống & Phân quyền">
        {caps.canEnterAdmin && (
          <NavLink
            to="/internal/admin"
            end
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Tổng quan hệ thống
          </NavLink>
        )}
        {caps.canReadUsers && (
          <NavLink
            to="/internal/admin/users"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Tài khoản người dùng
          </NavLink>
        )}
        {caps.canReadEmployees && (
          <NavLink
            to="/internal/admin/employees"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Hồ sơ nhân sự
          </NavLink>
        )}
        {caps.canReadRolesAndPermissions && (
          <NavLink
            to="/internal/admin/roles-permissions"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Vai trò & Phân quyền
          </NavLink>
        )}
        {caps.canReadAuditLogs && (
          <NavLink
            to="/internal/admin/audit-logs"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Nhật ký hoạt động
          </NavLink>
        )}
      </nav>

      <Outlet />
    </div>
  );
};

// Centralized Admin Error Mapping & Banner

export interface AdminErrorInfo {
  readonly status:
    | "unauthorized"
    | "forbidden"
    | "not_found"
    | "conflict"
    | "validation"
    | "invalid_response"
    | "network"
    | "error";
  readonly message: string;
  readonly requestId: string | null;
  readonly fieldErrors: readonly ValidationFieldError[];
}

export function mapAdminError(err: unknown, fallback: string): AdminErrorInfo {
  if (err instanceof ApiClientError) {
    if (err.status === 401) {
      return {
        status: "unauthorized",
        message: err.message || "Phiên đăng nhập không hợp lệ hoặc đã hết hạn.",
        requestId: err.requestId,
        fieldErrors: [],
      };
    }
    if (err.status === 403) {
      return {
        status: "forbidden",
        message: err.message || "Tài khoản không có đủ quyền truy cập mục quản trị này.",
        requestId: err.requestId,
        fieldErrors: [],
      };
    }
    if (err.status === 404) {
      return {
        status: "not_found",
        message: err.message || "Không tìm thấy bản ghi yêu cầu trên máy chủ.",
        requestId: err.requestId,
        fieldErrors: [],
      };
    }
    if (err.status === 409) {
      return {
        status: "conflict",
        message: err.message || "Thao tác xung đột với trạng thái dữ liệu hiện tại.",
        requestId: err.requestId,
        fieldErrors: [],
      };
    }
    if (err.status === 422) {
      return {
        status: "validation",
        message: err.message || "Tham số lọc chưa đạt yêu cầu kiểm tra.",
        requestId: err.requestId,
        fieldErrors: err.fieldErrors,
      };
    }
    if (err.code === "INVALID_RESPONSE") {
      return {
        status: "invalid_response",
        message: err.message || "Phản hồi từ Admin API không khớp hợp đồng dữ liệu chuẩn.",
        requestId: err.requestId,
        fieldErrors: [],
      };
    }
    if (err.isNetworkError) {
      return {
        status: "network",
        message: err.message || "Không thể kết nối tới máy chủ Admin API.",
        requestId: err.requestId,
        fieldErrors: [],
      };
    }
    return {
      status: "error",
      message: err.message || fallback,
      requestId: err.requestId,
      fieldErrors: err.fieldErrors,
    };
  }
  return {
    status: "error",
    message: fallback,
    requestId: null,
    fieldErrors: [],
  };
}

export const AdminErrorBanner: React.FC<{
  readonly error: AdminErrorInfo;
  readonly onRetry?: () => void;
}> = ({ error, onRetry }) => {
  const titles: Record<AdminErrorInfo["status"], string> = {
    unauthorized: "Phiên xác thực không hợp lệ",
    forbidden: "Không có quyền truy cập mục quản trị",
    not_found: "Không tìm thấy bản ghi",
    conflict: "Xung đột trạng thái dữ liệu",
    validation: "Dữ liệu đầu vào không hợp lệ",
    invalid_response: "Phản hồi Admin API không đúng cấu trúc chuẩn",
    network: "Mất kết nối tới máy chủ API",
    error: "Không thể hoàn tất thao tác quản trị",
  };

  const variant =
    error.status === "forbidden" ||
    error.status === "not_found" ||
    error.status === "conflict" ||
    error.status === "validation"
      ? "warning"
      : "error";

  return (
    <div className="stack-xs" role="alert">
      <InlineFeedback variant={variant} title={titles[error.status]} message={error.message} />
      {error.fieldErrors.length > 0 && (
        <ul className="mip-crm-field-error-list">
          {error.fieldErrors.map((fe, idx) => (
            <li key={`${fe.field}-${idx}`}>
              <code className="mono">{fe.field || "query"}</code>: {fe.message}
            </li>
          ))}
        </ul>
      )}
      <div className="mip-dash-error-footer">
        {error.requestId && (
          <span className="mono mip-dash-request-id">Request ID: {error.requestId}</span>
        )}
        {onRetry && error.status !== "forbidden" && error.status !== "unauthorized" && (
          <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>
            Thử lại
          </button>
        )}
      </div>
    </div>
  );
};

// Reusable Semantic Badges, Read-Only Governance Banner & Safe JSON Renderer

export const AdminReadOnlyBanner: React.FC<{ readonly compact?: boolean }> = () => null;

export const DEFAULT_ADMIN_SIMULATION_BANNER_TITLE =
  "SIMULATION MODE — CHANGES ARE NOT SAVED TO SERVER";

export const DEFAULT_ADMIN_SIMULATION_BANNER_DESCRIPTION = "";

export interface AdminSimulationBannerProps {
  readonly title?: string;
  readonly description?: string;
  readonly metaLabel?: string;
  readonly resetLabel?: string;
  readonly onResetSimulation?: () => void;
  readonly isBusy?: boolean;
}

export const AdminSimulationBanner: React.FC<AdminSimulationBannerProps> = ({
  resetLabel = "Khôi phục dữ liệu mặc định",
  onResetSimulation,
  isBusy = false,
}) => {
  if (!onResetSimulation) return null;
  return (
    <div style={{ display: "flex", justifyContent: "flex-end" }}>
      <button
        type="button"
        className="btn btn-secondary btn-sm"
        onClick={onResetSimulation}
        disabled={isBusy}
      >
        {resetLabel}
      </button>
    </div>
  );
};

export const AuditScopeBadge: React.FC<{ readonly scope: AdminAuditLogScope }> = ({ scope }) =>
  scope === "ALL" ? (
    <Badge variant="primary">Toàn hệ thống</Badge>
  ) : (
    <Badge variant="warning">Phạm vi CRM</Badge>
  );

export const SafeJsonBlock: React.FC<{
  readonly label: string;
  readonly value: Readonly<Record<string, unknown>> | null;
}> = ({ label, value }) => (
  <div className="mip-admin-json-card">
    <h4 className="mip-admin-section-subtitle">{label}</h4>
    <pre className="mip-admin-json-pre mono">{formatSafeJson(value)}</pre>
  </div>
);
