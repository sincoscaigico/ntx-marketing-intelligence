import React, { useMemo } from "react";
import { DataTable, KpiCard, type DataTableColumn } from "../../../components/internal";
import { Badge } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import {
  dashboardService,
  formatDateTimeShort,
  formatInteger,
} from "../../../services/dashboardService";
import { CAPABILITY_PERMISSIONS } from "../../../services/permissions";
import type { AdminUserOversightItem, AuditLogItem } from "../../../types/dashboard";
import { DashboardPanel } from "../DashboardWidgetShell";
import { useDashboardWidget } from "../useDashboardWidget";

export const AdminUsersOversightPanel: React.FC = () => {
  const { hasPermission, canAccessModule } = useAuth();
  const canReadUsers = hasPermission(CAPABILITY_PERMISSIONS.adminUserManage);

  const state = useDashboardWidget(
    canReadUsers,
    (signal) => dashboardService.getAdminUsersOverview(signal),
    []
  );

  const columns = useMemo<readonly DataTableColumn<AdminUserOversightItem>[]>(
    () => [
      {
        key: "name",
        header: "Nhân sự",
        render: (row) => (
          <div style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
            <strong>{row.full_name}</strong>
            <span className="mono" style={{ fontSize: "var(--text-xs)", color: "var(--mip-int-text-muted)" }}>
              {row.email}
            </span>
          </div>
        ),
      },
      {
        key: "role",
        header: "Vai trò",
        render: (row) => (
          <Badge variant="primary">
            <span className="mono">{row.role_code}</span>
          </Badge>
        ),
      },
      {
        key: "status",
        header: "Trạng thái tài khoản",
        render: (row) =>
          row.is_locked ? (
            <Badge variant="danger">Đang bị khóa</Badge>
          ) : row.is_active ? (
            <Badge variant="success">Hoạt động</Badge>
          ) : (
            <Badge variant="neutral">Ngừng hoạt động</Badge>
          ),
      },
      {
        key: "last_login",
        header: "Đăng nhập gần nhất",
        align: "right",
        render: (row) => (
          <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {formatDateTimeShort(row.last_login_at)}
          </span>
        ),
      },
    ],
    []
  );

  return (
    <DashboardPanel
      title="Giám sát tài khoản nhân sự nội bộ"
      subtitle="Tổng quan trạng thái kích hoạt và bảo mật tài khoản nhân sự."
      actionLink={
        canAccessModule("admin")
          ? { to: "/internal/admin", label: "Mở Tài khoản & Phân quyền" }
          : undefined
      }
      state={state}
      skeletonHeight="180px"
    >
      {(users) => {
        const activeCount = users.filter((u) => u.is_active).length;
        const inactiveCount = users.length - activeCount;
        const lockedCount = users.filter((u) => u.is_locked).length;

        return (
          <div className="stack-md">
            <div className="mip-dash-kpi-grid-4">
              <KpiCard label="Tổng tài khoản" value={formatInteger(users.length)} />
              <KpiCard label="Đang hoạt động" value={formatInteger(activeCount)} />
              <KpiCard label="Ngừng kích hoạt" value={formatInteger(inactiveCount)} />
              <KpiCard
                label="Đang bị khóa"
                value={formatInteger(lockedCount)}
                badge={
                  lockedCount > 0 ? (
                    <Badge variant="danger">Cần kiểm tra</Badge>
                  ) : (
                    <Badge variant="success">Bình thường</Badge>
                  )
                }
              />
            </div>

            <DataTable
              columns={columns}
              rows={users.slice(0, 6)}
              getRowKey={(row) => row.id}
              ariaLabel="Danh sách giám sát tài khoản nhân sự"
              emptyTitle="Chưa có tài khoản nội bộ nào"
              emptyDescription="Không có bản ghi tài khoản trả về từ /api/v1/admin/users."
            />
          </div>
        );
      }}
    </DashboardPanel>
  );
};

export const AuditActivityPanel: React.FC<{
  readonly title: string;
  readonly subtitle: string;
}> = ({ title, subtitle }) => {
  const { hasAnyPermission, canAccessModule } = useAuth();
  const canReadAudit = hasAnyPermission([
    CAPABILITY_PERMISSIONS.adminAuditReadAll,
    CAPABILITY_PERMISSIONS.crmAuditRead,
  ]);

  const state = useDashboardWidget(
    canReadAudit,
    (signal) => dashboardService.getRecentAuditLogs(8, signal),
    []
  );

  const columns = useMemo<readonly DataTableColumn<AuditLogItem>[]>(
    () => [
      {
        key: "time",
        header: "Thời điểm",
        render: (row) => (
          <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {formatDateTimeShort(row.created_at)}
          </span>
        ),
      },
      {
        key: "action",
        header: "Hành động",
        render: (row) => (
          <div style={{ display: "flex", alignItems: "center", gap: "var(--space-2)", flexWrap: "wrap" }}>
            <strong className="mono" style={{ fontSize: "var(--text-xs)" }}>
              {row.action}
            </strong>
            {row.is_admin_override && <Badge variant="warning">Ghi đè quản trị</Badge>}
          </div>
        ),
      },
      {
        key: "entity",
        header: "Đối tượng",
        render: (row) => (
          <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {row.entity_type}
            {row.entity_id ? ` #${row.entity_id}` : ""}
          </span>
        ),
      },
      {
        key: "role",
        header: "Vai trò thực hiện",
        align: "right",
        render: (row) => (
          <Badge variant="neutral">
            <span className="mono">{row.actor_role}</span>
          </Badge>
        ),
      },
    ],
    []
  );

  return (
    <DashboardPanel
      title={title}
      subtitle={subtitle}
      badge={
        state.status === "ready" && state.data
          ? { label: state.data.scope === "ALL" ? "Toàn hệ thống" : "Phạm vi CRM", variant: "info" }
          : undefined
      }
      actionLink={
        canAccessModule("admin")
          ? { to: "/internal/admin/audit-logs", label: "Xem nhật ký đầy đủ" }
          : undefined
      }
      state={state}
      skeletonHeight="200px"
    >
      {(envelope) => (
        <DataTable
          columns={columns}
          rows={envelope.data ?? []}
          getRowKey={(row) => row.id}
          ariaLabel={title}
          emptyTitle="Chưa có bản ghi kiểm toán gần đây"
          emptyDescription="Hệ thống chưa ghi nhận sự kiện audit nào trong phạm vi quyền của bạn."
        />
      )}
    </DashboardPanel>
  );
};

