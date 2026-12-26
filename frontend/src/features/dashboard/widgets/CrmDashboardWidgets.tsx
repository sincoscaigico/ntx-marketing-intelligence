import React, { useMemo, useState } from "react";
import {
  DataTable,
  InlineFeedback,
  KpiCard,
  Tabs,
  type DataTableColumn,
} from "../../../components/internal";
import { Badge, type BadgeVariant } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import {
  dashboardService,
  formatDateShort,
  formatDateTimeShort,
  formatInteger,
  formatPercent,
  formatPipelineValue,
} from "../../../services/dashboardService";
import { CAPABILITY_PERMISSIONS } from "../../../services/permissions";
import {
  CANONICAL_PIPELINE_STAGES,
  type CrmAppointmentListItem,
  type CrmDashboardSummaryData,
  type CrmFollowUpListItem,
  type CrmLeadListItem,
  type CrmTimeWindowKey,
} from "../../../types/dashboard";
import { DashboardPanel } from "../DashboardWidgetShell";
import { useDashboardWidget, type DashboardWidgetState } from "../useDashboardWidget";

const SCOPE_LABELS: Readonly<Record<CrmDashboardSummaryData["scope"], string>> = {
  GLOBAL: "Toàn hệ thống",
  TEAM: "Đội ngũ kinh doanh",
  OWNED: "Phạm vi phụ trách cá nhân",
};

const STAGE_LABEL_MAP: Readonly<Record<string, string>> = Object.fromEntries(
  CANONICAL_PIPELINE_STAGES.map((stage) => [stage.code, stage.label])
);

const CRM_WINDOW_OPTIONS: ReadonlyArray<{ readonly key: CrmTimeWindowKey; readonly label: string }> = [
  { key: "7d", label: "7 ngày" },
  { key: "default_30d", label: "30 ngày (mặc định)" },
  { key: "90d", label: "90 ngày" },
];

function stageBadgeVariant(stageCode: string): BadgeVariant {
  if (stageCode === "WON") return "success";
  if (stageCode === "LOST") return "danger";
  if (stageCode === "NEGOTIATION" || stageCode === "PROPOSAL") return "warning";
  return "primary";
}

function priorityBadgeVariant(priority: string): BadgeVariant {
  const norm = priority.toUpperCase();
  if (norm === "URGENT" || norm === "HIGH") return "danger";
  if (norm === "MEDIUM") return "warning";
  return "neutral";
}

export function useCrmDashboardSummaryState(
  windowKey: CrmTimeWindowKey
): DashboardWidgetState<CrmDashboardSummaryData> {
  const { hasAnyPermission } = useAuth();
  const canReadSummary = hasAnyPermission([
    CAPABILITY_PERMISSIONS.crmLeadReadAll,
    CAPABILITY_PERMISSIONS.crmLeadReadOwned,
    CAPABILITY_PERMISSIONS.crmAccountReadAll,
    CAPABILITY_PERMISSIONS.crmAccountReadOwned,
  ]);

  return useDashboardWidget(
    canReadSummary,
    (signal) => dashboardService.getCrmDashboardSummary(windowKey, signal),
    [windowKey]
  );
}

export const CrmTimeWindowControls: React.FC<{
  readonly value: CrmTimeWindowKey;
  readonly onChange: (next: CrmTimeWindowKey) => void;
}> = ({ value, onChange }) => (
  <div className="mip-dash-window-group" role="group" aria-label="Khoảng thời gian báo cáo CRM">
    {CRM_WINDOW_OPTIONS.map((opt) => (
      <button
        key={opt.key}
        type="button"
        className="filter-chip"
        aria-pressed={value === opt.key}
        onClick={() => onChange(opt.key)}
      >
        {opt.label}
      </button>
    ))}
  </div>
);

export const CrmSummaryKpiPanel: React.FC<{
  readonly title: string;
  readonly subtitle: string;
  readonly state: DashboardWidgetState<CrmDashboardSummaryData>;
  readonly windowKey: CrmTimeWindowKey;
  readonly onWindowChange: (next: CrmTimeWindowKey) => void;
  readonly compact?: boolean;
  readonly showContactInquiries?: boolean;
}> = ({
  title,
  subtitle,
  state,
  windowKey,
  onWindowChange,
  compact = false,
  showContactInquiries = false,
}) => {
  const { canAccessModule } = useAuth();
  const periodMeta =
    state.status === "ready" && state.data
      ? `Kỳ báo cáo: ${formatDateShort(state.data.period.from)} → ${formatDateShort(state.data.period.to)} | ${SCOPE_LABELS[state.data.scope]}`
      : undefined;

  return (
    <DashboardPanel
      title={title}
      subtitle={subtitle}
      badge={
        state.status === "ready" && state.data
          ? { label: SCOPE_LABELS[state.data.scope], variant: "primary" }
          : undefined
      }
      metaText={periodMeta}
      headerExtra={<CrmTimeWindowControls value={windowKey} onChange={onWindowChange} />}
      actionLink={canAccessModule("crm") ? { to: "/internal/crm", label: "Mở Khách hàng (CRM)" } : undefined}
      state={state}
      skeletonHeight="120px"
    >
      {(summary) => (
        <div className="stack-md">
          <div className={compact ? "mip-dash-kpi-grid-3" : "mip-dash-kpi-grid-4"}>
            <KpiCard
              label="Khách hàng tiềm năng đang mở"
              value={formatInteger(summary.leads.open_leads)}
              helperText={`Tổng: ${formatInteger(summary.leads.total_leads)} | Mới trong kỳ: ${formatInteger(summary.leads.created_in_period)}`}
              badge={
                summary.leads.unassigned_leads > 0 ? (
                  <Badge variant="warning">Chưa gán: {summary.leads.unassigned_leads}</Badge>
                ) : undefined
              }
            />
            <KpiCard
              label="Tài khoản hoạt động (Active Accounts)"
              value={formatInteger(summary.accounts.active_accounts)}
              helperText={`Tổng: ${formatInteger(summary.accounts.total_accounts)} | Chưa gán: ${formatInteger(summary.accounts.unassigned_accounts)}`}
              badge={
                summary.accounts.duplicate_warning_accounts > 0 ? (
                  <Badge variant="warning">Cảnh báo trùng: {summary.accounts.duplicate_warning_accounts}</Badge>
                ) : undefined
              }
            />
            <KpiCard
              label="Tỷ lệ chốt thành công"
              value={
                summary.leads.win_rate_closed !== null
                  ? formatPercent(summary.leads.win_rate_closed, false)
                  : "N/A"
              }
              helperText={`Thành công: ${formatInteger(summary.leads.won_leads)} | Thất bại: ${formatInteger(summary.leads.lost_leads)}`}
            />
            <KpiCard
              label="Lịch chăm sóc chờ xử lý"
              value={formatInteger(summary.follow_ups.pending_total)}
              helperText={`Đến hạn hôm nay: ${formatInteger(summary.follow_ups.due_today)} | Hoàn thành trong kỳ: ${formatInteger(summary.follow_ups.completed_in_period)}`}
              badge={
                summary.follow_ups.overdue > 0 ? (
                  <Badge variant="danger">Quá hạn: {summary.follow_ups.overdue}</Badge>
                ) : (
                  <Badge variant="success">Đúng hạn</Badge>
                )
              }
            />
            {!compact && (
              <>
                <KpiCard
                  label="Giá trị cơ hội đang mở"
                  value={formatPipelineValue(summary.leads.total_open_pipeline_value)}
                  helperText={`Giá trị đã chốt: ${formatPipelineValue(summary.leads.total_won_value)}`}
                />
                <KpiCard
                  label="Lịch hẹn sắp tới"
                  value={formatInteger(summary.appointments.upcoming_scheduled)}
                  helperText={`Hoàn tất trong kỳ: ${formatInteger(summary.appointments.completed_in_period)} | Đã hủy: ${formatInteger(summary.appointments.cancelled_in_period)}`}
                />
              </>
            )}
            {(!compact || showContactInquiries) &&
              summary.contact_inquiries.new_unassigned_inquiries !== null && (
                <KpiCard
                  label="Liên hệ chung mới"
                  value={formatInteger(summary.contact_inquiries.new_unassigned_inquiries)}
                  helperText="Tin nhắn mới từ trang Liên hệ công khai"
                  badge={
                    summary.contact_inquiries.new_unassigned_inquiries > 0 ? (
                      <Badge variant="info">Cần phân loại</Badge>
                    ) : undefined
                  }
                />
              )}
          </div>
        </div>
      )}
    </DashboardPanel>
  );
};

interface PipelineRow {
  readonly code: string;
  readonly label: string;
  readonly isTerminal: boolean;
  readonly count: number;
  readonly sharePct: number | null;
}

export const CrmPipelineStagesPanel: React.FC<{
  readonly title: string;
  readonly subtitle: string;
  readonly state: DashboardWidgetState<CrmDashboardSummaryData>;
}> = ({ title, subtitle, state }) => {
  const columns = useMemo<readonly DataTableColumn<PipelineRow>[]>(
    () => [
      {
        key: "stage",
        header: "Giai đoạn Pipeline (8 giai đoạn chuẩn)",
        render: (row) => (
          <div style={{ display: "flex", alignItems: "center", gap: "var(--space-2)", flexWrap: "wrap" }}>
            <Badge variant={stageBadgeVariant(row.code)}>
              <span className="mono">{row.code}</span>
            </Badge>
            <span>{row.label}</span>
          </div>
        ),
      },
      {
        key: "count",
        header: "Số lượng Lead",
        align: "right",
        render: (row) => <strong className="mono">{formatInteger(row.count)}</strong>,
      },
      {
        key: "share",
        header: "Tỷ trọng / Tổng Lead",
        width: "220px",
        render: (row) =>
          row.sharePct === null ? (
            <span className="mono" style={{ color: "var(--mip-int-text-muted)" }}>
              —
            </span>
          ) : (
            <div className="mip-dash-progress-cell">
              <div className="mip-dash-progress-track" aria-hidden="true">
                <div
                  className="mip-dash-progress-fill"
                  style={{ width: `${Math.min(100, Math.max(0, row.sharePct))}%` }}
                />
              </div>
              <span className="mono">{formatPercent(row.sharePct, true)}</span>
            </div>
          ),
      },
    ],
    []
  );

  return (
    <DashboardPanel
      title={title}
      subtitle={subtitle}
      badge={{ label: "8 giai đoạn chuẩn", variant: "neutral" }}
      state={state}
      skeletonHeight="220px"
    >
      {(summary) => {
        const total = summary.leads.total_leads;
        const rows: PipelineRow[] = CANONICAL_PIPELINE_STAGES.map((stage) => {
          const count = Number(summary.leads.by_stage[stage.code] ?? 0);
          return {
            code: stage.code,
            label: stage.label,
            isTerminal: stage.isTerminal,
            count,
            sharePct: total > 0 ? (count / total) * 100 : null,
          };
        });

        if (total === 0) {
          return (
            <InlineFeedback
              variant="info"
              title="Chưa có Lead trong phạm vi hiện tại"
              message="Hệ thống chưa ghi nhận bản ghi Lead nào thuộc phạm vi quyền truy cập này."
            />
          );
        }

        return (
          <DataTable
            columns={columns}
            rows={rows}
            getRowKey={(row) => row.code}
            ariaLabel="Bảng phân bố Lead theo 8 giai đoạn pipeline chuẩn"
          />
        );
      }}
    </DashboardPanel>
  );
};

export const CrmLeadsPreviewPanel: React.FC<{
  readonly title: string;
  readonly subtitle: string;
  readonly allowUnassignedTab?: boolean;
}> = ({ title, subtitle, allowUnassignedTab = false }) => {
  const { hasAnyPermission, canAccessModule } = useAuth();
  const [activeTab, setActiveTab] = useState<"recent" | "unassigned">("recent");

  const canReadLeads = hasAnyPermission([
    CAPABILITY_PERMISSIONS.crmLeadReadAll,
    CAPABILITY_PERMISSIONS.crmLeadReadOwned,
  ]);
  const canSeeUnassigned =
    allowUnassignedTab && hasAnyPermission([CAPABILITY_PERMISSIONS.crmLeadReadAll]);

  const unassignedOnly = canSeeUnassigned && activeTab === "unassigned";

  const state = useDashboardWidget(
    canReadLeads,
    (signal) =>
      dashboardService.getCrmLeadsPreview({
        unassignedOnly,
        pageSize: 6,
        signal,
      }),
    [unassignedOnly]
  );

  const columns = useMemo<readonly DataTableColumn<CrmLeadListItem>[]>(
    () => [
      {
        key: "code",
        header: "Mã Lead",
        render: (row) => <span className="mono">{row.lead_code}</span>,
      },
      {
        key: "title",
        header: "Tiêu đề cơ hội",
        render: (row) => (
          <div style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
            <strong>{row.title}</strong>
            {row.source_code && (
              <span style={{ fontSize: "var(--text-xs)", color: "var(--mip-int-text-muted)" }}>
                Nguồn: <span className="mono">{row.source_code}</span>
              </span>
            )}
          </div>
        ),
      },
      {
        key: "stage",
        header: "Giai đoạn",
        render: (row) => (
          <Badge variant={stageBadgeVariant(row.current_stage_code)}>
            {STAGE_LABEL_MAP[row.current_stage_code] ?? row.current_stage_code}
          </Badge>
        ),
      },
      {
        key: "owner",
        header: "Phụ trách",
        render: (row) =>
          row.lead_owner_name ? (
            <span>{row.lead_owner_name}</span>
          ) : (
            <Badge variant="warning">Chưa phân công</Badge>
          ),
      },
      {
        key: "updated",
        header: "Cập nhật",
        align: "right",
        render: (row) => (
          <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {formatDateShort(row.updated_at ?? row.created_at)}
          </span>
        ),
      },
    ],
    []
  );

  const renderTable = (rows: readonly CrmLeadListItem[]) => (
    <DataTable
      columns={columns}
      rows={rows}
      getRowKey={(row) => row.id}
      ariaLabel={title}
      emptyTitle={
        unassignedOnly ? "Không có Lead chờ phân công" : "Chưa có Lead được phân công"
      }
      emptyDescription={
        unassignedOnly
          ? "Tất cả Lead trong phạm vi hiện tại đã có nhân viên phụ trách."
          : "Khi có Lead thuộc phạm vi quyền của bạn, danh sách sẽ hiển thị tại đây."
      }
    />
  );

  return (
    <DashboardPanel
      title={title}
      subtitle={subtitle}
      badge={
        state.status === "ready" && state.data
          ? { label: `Tổng: ${formatInteger(state.data.pagination.total)}`, variant: "neutral" }
          : undefined
      }
      actionLink={canAccessModule("crm") ? { to: "/internal/crm", label: "Xem CRM" } : undefined}
      state={state}
      skeletonHeight="200px"
    >
      {(envelope) => {
        const rows = envelope.data ?? [];
        if (!canSeeUnassigned) {
          return renderTable(rows);
        }
        return (
          <Tabs
            activeTabId={activeTab}
            onChange={(tabId) => setActiveTab(tabId === "unassigned" ? "unassigned" : "recent")}
            ariaLabel="Chế độ xem danh sách Lead"
            items={[
              { id: "recent", label: "Cập nhật gần đây", content: renderTable(rows) },
              { id: "unassigned", label: "Chờ phân công (Unassigned)", content: renderTable(rows) },
            ]}
          />
        );
      }}
    </DashboardPanel>
  );
};

export const CrmFollowUpsPanel: React.FC<{
  readonly title: string;
  readonly subtitle: string;
}> = ({ title, subtitle }) => {
  const { hasAnyPermission } = useAuth();
  const canRead = hasAnyPermission([
    CAPABILITY_PERMISSIONS.crmLeadReadAll,
    CAPABILITY_PERMISSIONS.crmLeadReadOwned,
  ]);

  const state = useDashboardWidget(
    canRead,
    (signal) => dashboardService.getCrmPendingFollowUps({ pageSize: 6, signal }),
    []
  );

  const columns = useMemo<readonly DataTableColumn<CrmFollowUpListItem>[]>(
    () => [
      {
        key: "task",
        header: "Công việc Follow-up",
        render: (row) => (
          <div style={{ display: "flex", alignItems: "center", gap: "var(--space-2)", flexWrap: "wrap" }}>
            <strong>{row.task_title}</strong>
            {row.is_overdue && <Badge variant="danger">Quá hạn</Badge>}
          </div>
        ),
      },
      {
        key: "priority",
        header: "Ưu tiên",
        render: (row) => (
          <Badge variant={priorityBadgeVariant(row.priority)}>
            <span className="mono">{row.priority}</span>
          </Badge>
        ),
      },
      {
        key: "due",
        header: "Hạn xử lý",
        align: "right",
        render: (row) => (
          <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {formatDateTimeShort(row.due_at)}
          </span>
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
          ? { label: `Đang chờ: ${formatInteger(state.data.pagination.total)}`, variant: "info" }
          : undefined
      }
      state={state}
      skeletonHeight="180px"
    >
      {(envelope) => (
        <DataTable
          columns={columns}
          rows={envelope.data ?? []}
          getRowKey={(row) => row.id}
          ariaLabel={title}
          emptyTitle="Không có công việc Follow-up chờ xử lý"
          emptyDescription="Hiện không có tác vụ Follow-up nào ở trạng thái PENDING trong phạm vi quyền của bạn."
        />
      )}
    </DashboardPanel>
  );
};

export const CrmAppointmentsPanel: React.FC<{
  readonly title: string;
  readonly subtitle: string;
}> = ({ title, subtitle }) => {
  const { hasAnyPermission, canAccessModule } = useAuth();
  const canRead = hasAnyPermission([
    CAPABILITY_PERMISSIONS.crmLeadReadAll,
    CAPABILITY_PERMISSIONS.crmLeadReadOwned,
  ]);

  const state = useDashboardWidget(
    canRead,
    (signal) => dashboardService.getCrmUpcomingAppointments({ pageSize: 5, signal }),
    []
  );

  const columns = useMemo<readonly DataTableColumn<CrmAppointmentListItem>[]>(
    () => [
      {
        key: "start",
        header: "Thời gian bắt đầu",
        render: (row) => (
          <strong className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {formatDateTimeShort(row.scheduled_start_at)}
          </strong>
        ),
      },
      {
        key: "format",
        header: "Hình thức",
        render: (row) => (
          <Badge variant="info">
            <span className="mono">{row.meeting_format}</span>
          </Badge>
        ),
      },
      {
        key: "status",
        header: "Trạng thái",
        align: "right",
        render: (row) => (
          <Badge variant="primary">
            <span className="mono">{row.status}</span>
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
          ? { label: `Lịch hẹn: ${formatInteger(state.data.pagination.total)}`, variant: "neutral" }
          : undefined
      }
      actionLink={
        canAccessModule("crm")
          ? { to: "/internal/crm/appointments", label: "Xem lịch hẹn" }
          : undefined
      }
      state={state}
      skeletonHeight="160px"
    >
      {(envelope) => (
        <DataTable
          columns={columns}
          rows={envelope.data ?? []}
          getRowKey={(row) => row.id}
          ariaLabel={title}
          emptyTitle="Chưa có lịch hẹn sắp tới"
          emptyDescription="Không tìm thấy lịch hẹn ở trạng thái SCHEDULED thuộc phạm vi của bạn."
        />
      )}
    </DashboardPanel>
  );
};

