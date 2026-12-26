import React from "react";
import { Navigate, Outlet, useLocation } from "react-router-dom";
import { LoadingState } from "../../components/feedback/FeedbackStates";
import { AccessDeniedState, InlineFeedback } from "../../components/internal/InternalStates";
import { useAuth } from "../../context/AuthContext";
import type { InternalModuleKey, PermissionCode } from "../../types/auth";

const MODULE_LABELS: Readonly<Record<InternalModuleKey, string>> = {
  dashboard: "Bảng điều khiển",
  crm: "Khách hàng (CRM)",
  analytics: "Phân tích chiến dịch",
  ml: "Dự báo & Giải thích",
  "decision-support": "Hỗ trợ ra quyết định",
  admin: "Tài khoản & Phân quyền",
};

/**
 * Centralized authentication boundary for the Internal Business Platform.
 * - Never fabricates an authenticated session.
 * - Distinguishes `degraded` (transient/ambiguous refresh failure: preserves mounted UI state
 *   while blocking protected operations until revalidation succeeds), `forbidden` (403 RBAC denial),
 *   and `expired`/unauthenticated (directs cleanly to `/internal/login`).
 */
export const ProtectedInternalRoute: React.FC = () => {
  const {
    isAuthenticated,
    isDegraded,
    isLoading,
    sessionState,
    status,
    user,
    error,
    refreshCurrentUser,
    logout,
  } = useAuth();
  const location = useLocation();

  // Preserve current mounted UI state during transient/degraded revalidation while blocking
  // protected interactions until `refreshCurrentUser()` confirms the session.
  if (user !== null && (isDegraded || (status === "checking" && !isAuthenticated))) {
    const isRevalidating = status === "checking";
    return (
      <div className="stack-md">
        <div role="alert" className="mip-dash-panel stack-sm">
          <InlineFeedback
            variant="warning"
            title={
              isRevalidating
                ? "Đang xác minh lại phiên đăng nhập nội bộ..."
                : "Phiên làm việc tạm gián đoạn (Degraded — lỗi kết nối / máy chủ)"
            }
            message={
              error ??
              "Kết nối xác thực tạm thời bị gián đoạn. Trạng thái màn hình hiện tại vẫn được giữ nguyên, nhưng các thao tác được bảo vệ đã tạm khóa cho đến khi xác minh lại phiên thành công."
            }
          />
          <div style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={isRevalidating}
              onClick={() => {
                void refreshCurrentUser();
              }}
            >
              {isRevalidating ? "Đang xác minh..." : "Xác minh lại phiên"}
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={isRevalidating}
              onClick={() => {
                void logout();
              }}
            >
              Đăng xuất
            </button>
          </div>
        </div>
        <div
          aria-hidden="true"
          data-session-gate="degraded-blocked"
          style={{ pointerEvents: "none", opacity: 0.45, userSelect: "none" }}
        >
          <Outlet />
        </div>
      </div>
    );
  }

  if (sessionState === "forbidden" && user !== null) {
    return (
      <AccessDeniedState
        moduleLabel="Internal Business Platform"
        roleCode={user.role_code}
        backHref="/internal/dashboard"
        backLabel="Quay về Dashboard"
      />
    );
  }

  if (isLoading || status === "checking") {
    return (
      <div className="public-container">
        <LoadingState title="Đang xác minh phiên đăng nhập nội bộ..." />
      </div>
    );
  }

  if (!isAuthenticated) {
    const safeFrom =
      location.pathname.startsWith("/internal/") && location.pathname !== "/internal/login"
        ? location
        : undefined;
    return (
      <Navigate
        to="/internal/login"
        replace
        state={safeFrom ? { from: safeFrom } : undefined}
      />
    );
  }

  return <Outlet />;
};

export interface ModulePermissionGuardProps {
  readonly moduleKey: InternalModuleKey;
  /** Optional stricter permission checks for nested sub-routes in future phases. */
  readonly requiredPermissions?: readonly PermissionCode[];
  readonly permissionMode?: "any" | "all";
  readonly children: React.ReactNode;
}

/**
 * Permission-driven presentation gate inside the authenticated Internal Platform.
 * - Evaluates backend-supplied `user.permissions` (never role shortcuts or ADMIN bypass).
 * - Renders an explicit Access Denied state (never redirects 403 to login).
 * - Backend `require_permissions()` remains the authoritative security enforcement layer.
 */
export const ModulePermissionGuard: React.FC<ModulePermissionGuardProps> = ({
  moduleKey,
  requiredPermissions,
  permissionMode = "any",
  children,
}) => {
  const { canAccessModule, hasAnyPermission, hasAllPermissions, user } = useAuth();

  const hasModuleEntry = canAccessModule(moduleKey);
  const hasExplicitPermissions =
    !requiredPermissions || requiredPermissions.length === 0
      ? true
      : permissionMode === "all"
        ? hasAllPermissions(requiredPermissions)
        : hasAnyPermission(requiredPermissions);

  if (!hasModuleEntry || !hasExplicitPermissions) {
    return (
      <AccessDeniedState
        moduleLabel={MODULE_LABELS[moduleKey]}
        roleCode={user?.role_code ?? null}
        backHref={canAccessModule("dashboard") ? "/internal/dashboard" : "/internal/login"}
        backLabel={canAccessModule("dashboard") ? "Quay về Dashboard" : "Về trang đăng nhập"}
      />
    );
  }

  return <>{children}</>;
};

/** Backward-compatible alias backed strictly by permission-driven gating. */
export const ModuleRoleGuard = ModulePermissionGuard;
