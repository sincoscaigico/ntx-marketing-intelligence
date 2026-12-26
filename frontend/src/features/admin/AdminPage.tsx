import React, { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  AccessDeniedState,
  InlineFeedback,
  KpiCard,
  SkeletonBlock,
} from "../../components/internal";
import { Badge, PageHeader } from "../../components/ui/Primitives";
import { useAuth } from "../../context/AuthContext";
import { adminService } from "../../services/adminService";
import { formatDateTimeShort, formatInteger } from "../../services/dashboardService";
import type {
  AdminAuditLogScope,
  AdminEmployeeRecord,
  AdminPermissionRecord,
  AdminRoleRecord,
  AdminUserRecord,
} from "../../types/admin";
import { getAdminCapabilities } from "./adminAccess";
import {
  AdminErrorBanner,
  AdminReadOnlyBanner,
  AuditScopeBadge,
  mapAdminError,
  type AdminErrorInfo,
} from "./components/AdminShared";

interface CardLoadState<T> {
  readonly status: "loading" | "ready" | "error";
  readonly data: T | null;
  readonly error: AdminErrorInfo | null;
}

const UsersOverviewCard: React.FC<{ readonly allowed: boolean; readonly nonce: number }> = ({
  allowed,
  nonce,
}) => {
  const [state, setState] = useState<CardLoadState<readonly AdminUserRecord[]>>({
    status: "loading",
    data: null,
    error: null,
  });

  useEffect(() => {
    if (!allowed) return;
    const controller = new AbortController();
    setState({ status: "loading", data: null, error: null });

    adminService
      .listUsers(undefined, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setState({ status: "ready", data: res.data, error: null });
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setState({
          status: "error",
          data: null,
          error: mapAdminError(err, "Không thể tải thống kê tài khoản nhân sự."),
        });
      });

    return () => controller.abort();
  }, [allowed, nonce]);

  if (!allowed) {
    return (
      <section className="mip-dash-panel" aria-label="Tài khoản nhân sự (Users)">
        <div className="mip-dash-panel-header">
          <div className="mip-dash-panel-heading">
            <h2 className="mip-dash-panel-title">Users Directory</h2>
            <p className="mip-dash-panel-subtitle">Yêu cầu quyền `iam:user:manage`.</p>
          </div>
          <Badge variant="neutral">Không có quyền</Badge>
        </div>
        <InlineFeedback
          variant="warning"
          title="Tài nguyên bị giới hạn quyền"
          message="Tài khoản hiện tại không có quyền iam:user:manage nên hệ thống không gửi yêu cầu tới /api/v1/admin/users."
        />
      </section>
    );
  }

  return (
    <section className="mip-dash-panel" aria-label="Tổng quan tài khoản nhân sự">
      <div className="mip-dash-panel-header">
        <div className="mip-dash-panel-heading">
          <div className="mip-dash-panel-title-row">
            <h2 className="mip-dash-panel-title">Tài khoản người dùng</h2>
          </div>
          <p className="mip-dash-panel-subtitle">
            Trạng thái kích hoạt, vai trò và bảo mật tài khoản nhân sự nội bộ.
          </p>
        </div>
        <div className="mip-dash-panel-actions">
          <Link to="/internal/admin/users" className="btn btn-secondary btn-sm">
            Mở danh sách tài khoản →
          </Link>
        </div>
      </div>

      {state.status === "loading" && <SkeletonBlock height="96px" />}
      {state.status === "error" && state.error && <AdminErrorBanner error={state.error} />}
      {state.status === "ready" && state.data && (
        <div className="mip-admin-mini-kpis">
          <KpiCard label="Tổng tài khoản trả về" value={formatInteger(state.data.length)} />
          <KpiCard
            label="Đang hoạt động"
            value={formatInteger(state.data.filter((u) => u.is_active).length)}
          />
          <KpiCard
            label="Đang bị khóa"
            value={formatInteger(state.data.filter((u) => u.is_locked).length)}
          />
        </div>
      )}
    </section>
  );
};

const EmployeesOverviewCard: React.FC<{ readonly allowed: boolean; readonly nonce: number }> = ({
  allowed,
  nonce,
}) => {
  const [state, setState] = useState<CardLoadState<readonly AdminEmployeeRecord[]>>({
    status: "loading",
    data: null,
    error: null,
  });

  useEffect(() => {
    if (!allowed) return;
    const controller = new AbortController();
    setState({ status: "loading", data: null, error: null });

    adminService
      .listEmployees(controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setState({ status: "ready", data: res.data, error: null });
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setState({
          status: "error",
          data: null,
          error: mapAdminError(err, "Không thể tải thống kê hồ sơ nhân viên."),
        });
      });

    return () => controller.abort();
  }, [allowed, nonce]);

  if (!allowed) {
    return (
      <section className="mip-dash-panel" aria-label="Hồ sơ nhân viên (Employees)">
        <div className="mip-dash-panel-header">
          <div className="mip-dash-panel-heading">
            <h2 className="mip-dash-panel-title">Employees Directory</h2>
            <p className="mip-dash-panel-subtitle">Yêu cầu quyền `iam:employee:read`.</p>
          </div>
          <Badge variant="neutral">Không có quyền</Badge>
        </div>
        <InlineFeedback
          variant="warning"
          title="Tài nguyên bị giới hạn quyền"
          message="Tài khoản hiện tại không có quyền iam:employee:read nên hệ thống không gửi yêu cầu tới /api/v1/admin/employees."
        />
      </section>
    );
  }

  return (
    <section className="mip-dash-panel" aria-label="Tổng quan hồ sơ nhân viên">
      <div className="mip-dash-panel-header">
        <div className="mip-dash-panel-heading">
          <div className="mip-dash-panel-title-row">
            <h2 className="mip-dash-panel-title">Hồ sơ nhân sự</h2>
          </div>
          <p className="mip-dash-panel-subtitle">
            Danh bạ phòng ban, chức danh và trạng thái sẵn sàng tiếp nhận khách hàng tiềm năng.
          </p>
        </div>
        <div className="mip-dash-panel-actions">
          <Link to="/internal/admin/employees" className="btn btn-secondary btn-sm">
            Mở hồ sơ nhân sự →
          </Link>
        </div>
      </div>

      {state.status === "loading" && <SkeletonBlock height="96px" />}
      {state.status === "error" && state.error && <AdminErrorBanner error={state.error} />}
      {state.status === "ready" && state.data && (
        <div className="mip-admin-mini-kpis">
          <KpiCard label="Tổng hồ sơ nhân viên" value={formatInteger(state.data.length)} />
          <KpiCard
            label="Sẵn sàng nhận Lead"
            value={formatInteger(state.data.filter((e) => e.is_active && e.is_available).length)}
          />
          <KpiCard
            label="Số phòng ban"
            value={formatInteger(new Set(state.data.map((e) => e.department)).size)}
          />
        </div>
      )}
    </section>
  );
};

interface RolesCatalogSummary {
  readonly roles: readonly AdminRoleRecord[];
  readonly permissions: readonly AdminPermissionRecord[];
}

const RolesCatalogOverviewCard: React.FC<{ readonly allowed: boolean; readonly nonce: number }> = ({
  allowed,
  nonce,
}) => {
  const [state, setState] = useState<CardLoadState<RolesCatalogSummary>>({
    status: "loading",
    data: null,
    error: null,
  });

  useEffect(() => {
    if (!allowed) return;
    const controller = new AbortController();
    setState({ status: "loading", data: null, error: null });

    Promise.all([
      adminService.listRoles(controller.signal),
      adminService.listPermissions(controller.signal),
    ])
      .then(([rolesRes, permsRes]) => {
        if (controller.signal.aborted) return;
        setState({
          status: "ready",
          data: { roles: rolesRes.data, permissions: permsRes.data },
          error: null,
        });
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setState({
          status: "error",
          data: null,
          error: mapAdminError(err, "Không thể tải danh mục vai trò và quyền hạn."),
        });
      });

    return () => controller.abort();
  }, [allowed, nonce]);

  if (!allowed) {
    return (
      <section className="mip-dash-panel" aria-label="Vai trò và quyền hạn">
        <div className="mip-dash-panel-header">
          <div className="mip-dash-panel-heading">
            <h2 className="mip-dash-panel-title">Roles & Permissions Catalog</h2>
            <p className="mip-dash-panel-subtitle">Yêu cầu quyền `iam:role:read`.</p>
          </div>
          <Badge variant="neutral">Không có quyền</Badge>
        </div>
        <InlineFeedback
          variant="warning"
          title="Tài nguyên bị giới hạn quyền"
          message="Tài khoản hiện tại không có quyền iam:role:read nên hệ thống không gửi yêu cầu tới /api/v1/admin/roles và /permissions."
        />
      </section>
    );
  }

  return (
    <section className="mip-dash-panel" aria-label="Tổng quan vai trò và quyền hạn">
      <div className="mip-dash-panel-header">
        <div className="mip-dash-panel-heading">
          <div className="mip-dash-panel-title-row">
            <h2 className="mip-dash-panel-title">Vai trò & Phân quyền</h2>
          </div>
          <p className="mip-dash-panel-subtitle">
            Danh mục 4 vai trò nghiệp vụ chuẩn và ma trận phân quyền hệ thống.
          </p>
        </div>
        <div className="mip-dash-panel-actions">
          <Link to="/internal/admin/roles-permissions" className="btn btn-secondary btn-sm">
            Xem ma trận phân quyền →
          </Link>
        </div>
      </div>

      {state.status === "loading" && <SkeletonBlock height="96px" />}
      {state.status === "error" && state.error && <AdminErrorBanner error={state.error} />}
      {state.status === "ready" && state.data && (
        <div className="mip-admin-mini-kpis">
          <KpiCard label="Vai trò chuẩn" value={formatInteger(state.data.roles.length)} />
          <KpiCard label="Mã quyền chuẩn" value={formatInteger(state.data.permissions.length)} />
          <KpiCard
            label="Nhóm phân hệ"
            value={formatInteger(new Set(state.data.permissions.map((p) => p.module)).size)}
          />
        </div>
      )}
    </section>
  );
};

interface AuditPreviewSummary {
  readonly scope: AdminAuditLogScope;
  readonly sampleCount: number;
  readonly latestTimestamp: string | null;
  readonly overrideCountInSample: number;
}

const AuditLogsOverviewCard: React.FC<{ readonly allowed: boolean; readonly nonce: number }> = ({
  allowed,
  nonce,
}) => {
  const [state, setState] = useState<CardLoadState<AuditPreviewSummary>>({
    status: "loading",
    data: null,
    error: null,
  });

  useEffect(() => {
    if (!allowed) return;
    const controller = new AbortController();
    setState({ status: "loading", data: null, error: null });

    adminService
      .listAuditLogs({ limit: 10, offset: 0 }, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setState({
          status: "ready",
          data: {
            scope: res.scope,
            sampleCount: res.data.length,
            latestTimestamp: res.data[0]?.created_at ?? null,
            overrideCountInSample: res.data.filter((row) => row.is_admin_override).length,
          },
          error: null,
        });
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setState({
          status: "error",
          data: null,
          error: mapAdminError(err, "Không thể tải mẫu nhật ký kiểm toán gần nhất."),
        });
      });

    return () => controller.abort();
  }, [allowed, nonce]);

  if (!allowed) {
    return (
      <section className="mip-dash-panel" aria-label="Nhật ký kiểm toán (Audit Logs)">
        <div className="mip-dash-panel-header">
          <div className="mip-dash-panel-heading">
            <h2 className="mip-dash-panel-title">Audit Logs Viewer</h2>
            <p className="mip-dash-panel-subtitle">
              Yêu cầu quyền `audit:log:read_all` hoặc `audit:log:read_crm`.
            </p>
          </div>
          <Badge variant="neutral">Không có quyền</Badge>
        </div>
        <InlineFeedback
          variant="warning"
          title="Tài nguyên bị giới hạn quyền"
          message="Tài khoản hiện tại không có quyền đọc nhật ký kiểm toán nên hệ thống không gửi yêu cầu tới /api/v1/admin/audit-logs."
        />
      </section>
    );
  }

  return (
    <section className="mip-dash-panel" aria-label="Tổng quan nhật ký kiểm toán">
      <div className="mip-dash-panel-header">
        <div className="mip-dash-panel-heading">
          <div className="mip-dash-panel-title-row">
            <h2 className="mip-dash-panel-title">Nhật ký hoạt động</h2>
            {state.data && <AuditScopeBadge scope={state.data.scope} />}
          </div>
          <p className="mip-dash-panel-subtitle">
            10 sự kiện hoạt động gần nhất được ghi nhận trên hệ thống.
          </p>
        </div>
        <div className="mip-dash-panel-actions">
          <Link to="/internal/admin/audit-logs" className="btn btn-secondary btn-sm">
            Mở nhật ký hoạt động →
          </Link>
        </div>
      </div>

      {state.status === "loading" && <SkeletonBlock height="96px" />}
      {state.status === "error" && state.error && <AdminErrorBanner error={state.error} />}
      {state.status === "ready" && state.data && (
        <div className="mip-admin-mini-kpis">
          <KpiCard
            label="Số bản ghi mẫu (limit=10)"
            value={formatInteger(state.data.sampleCount)}
          />
          <KpiCard
            label="Ghi đè quản trị (trong mẫu)"
            value={formatInteger(state.data.overrideCountInSample)}
          />
          <KpiCard
            label="Sự kiện gần nhất"
            value={formatDateTimeShort(state.data.latestTimestamp)}
          />
        </div>
      )}
    </section>
  );
};

export const AdminPage: React.FC = () => {
  const { user } = useAuth();
  const caps = useMemo(() => getAdminCapabilities(user), [user]);
  const [reloadNonce, setReloadNonce] = useState(0);

  if (!caps.canEnterAdmin) {
    return (
      <AccessDeniedState
        moduleLabel="Tài khoản & Phân quyền"
        roleCode={user?.role_code ?? null}
        backHref="/internal/dashboard"
        backLabel="Quay về Bảng điều khiển"
      />
    );
  }

  // Live Server read overview
  return (
    <div className="stack-lg">
      <PageHeader
        title="Tổng quan Tài khoản & Phân quyền"
        subtitle="Theo dõi trạng thái tài khoản người dùng, hồ sơ nhân sự, danh mục vai trò phân quyền và hoạt động hệ thống gần đây."
        actions={
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setReloadNonce((n) => n + 1)}
          >
            Làm mới dữ liệu
          </button>
        }
      />

      <AdminReadOnlyBanner />

      <div className="mip-dash-grid-2">
        <UsersOverviewCard allowed={caps.canReadUsers} nonce={reloadNonce} />
        <EmployeesOverviewCard allowed={caps.canReadEmployees} nonce={reloadNonce} />
        <RolesCatalogOverviewCard allowed={caps.canReadRolesAndPermissions} nonce={reloadNonce} />
        <AuditLogsOverviewCard allowed={caps.canReadAuditLogs} nonce={reloadNonce} />
      </div>
    </div>
  );
};

export default AdminPage;
