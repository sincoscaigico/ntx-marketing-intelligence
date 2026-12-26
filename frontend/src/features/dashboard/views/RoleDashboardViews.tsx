import React, { useState } from "react";
import { Link } from "react-router-dom";
import { Badge } from "../../../components/ui/Primitives";
import type { InternalModuleKey } from "../../../types/auth";
import type { CrmTimeWindowKey } from "../../../types/dashboard";
import type { DashboardWidgetId } from "../dashboardPlan";
import { AdminUsersOversightPanel, AuditActivityPanel } from "../widgets/AdminOversightWidgets";
import {
  CrmAppointmentsPanel,
  CrmFollowUpsPanel,
  CrmLeadsPreviewPanel,
  CrmPipelineStagesPanel,
  CrmSummaryKpiPanel,
  useCrmDashboardSummaryState,
} from "../widgets/CrmDashboardWidgets";
import {
  AnalyticsFunnelPanel,
  AnalyticsSummaryPanel,
  AnonymousLeadFunnelPanel,
  DatasetsStatusPanel,
  MlRegistryStatusPanel,
} from "../widgets/MarketingIntelligenceWidgets";

const MODULE_META: Readonly<
  Record<InternalModuleKey, { readonly to: string; readonly label: string; readonly hint: string }>
> = {
  dashboard: {
    to: "/internal/dashboard",
    label: "Bảng điều khiển",
    hint: "Tổng quan điều hành",
  },
  crm: {
    to: "/internal/crm",
    label: "Khách hàng (CRM)",
    hint: "Khách hàng tiềm năng, Doanh nghiệp & Lịch chăm sóc",
  },
  analytics: {
    to: "/internal/analytics",
    label: "Phân tích chiến dịch",
    hint: "Phân tích chỉ số chiến dịch & Dữ liệu CSV",
  },
  ml: {
    to: "/internal/ml",
    label: "Dự báo & Giải thích",
    hint: "Mô hình dự báo doanh thu & Giải thích yếu tố",
  },
  "decision-support": {
    to: "/internal/decision-support",
    label: "Hỗ trợ ra quyết định",
    hint: "Mô phỏng kịch bản ngân sách & Khuyến nghị",
  },
  admin: {
    to: "/internal/admin",
    label: "Tài khoản & Phân quyền",
    hint: "Quản trị tài khoản, Vai trò & Nhật ký hoạt động",
  },
};

export const AuthorizedQuickLinks: React.FC<{
  readonly modules: readonly InternalModuleKey[];
}> = ({ modules }) => {
  if (modules.length === 0) return null;
  return (
    <nav className="mip-dash-quicklinks" aria-label="Điều hướng nhanh theo phân hệ được cấp quyền">
      {modules.map((key) => {
        const meta = MODULE_META[key];
        return (
          <Link key={key} to={meta.to} className="mip-dash-quicklink-card">
            <span className="mip-dash-quicklink-title">{meta.label}</span>
            <span className="mip-dash-quicklink-hint">{meta.hint}</span>
          </Link>
        );
      })}
    </nav>
  );
};

interface RoleViewProps {
  readonly widgets: ReadonlySet<DashboardWidgetId>;
}

/**
 * 1. ADMIN Dashboard — System Administration & Authorized Read-Only Oversight.
 * Strictly zero ordinary CRM write actions and zero emergency override actions.
 */
export const AdminDashboardView: React.FC<RoleViewProps> = ({ widgets }) => {
  const [crmWindow, setCrmWindow] = useState<CrmTimeWindowKey>("default_30d");
  const crmSummaryState = useCrmDashboardSummaryState(crmWindow);

  return (
    <div className="stack-lg">
      {widgets.has("admin_users_oversight") && <AdminUsersOversightPanel />}

      {widgets.has("audit_activity") && (
        <AuditActivityPanel
          title="Nhật ký hoạt động toàn hệ thống gần đây"
          subtitle="Lịch sử thao tác hệ thống theo thời gian thực."
        />
      )}

      {widgets.has("crm_summary_kpi") && (
        <CrmSummaryKpiPanel
          title="Tổng hợp hoạt động CRM toàn hệ thống"
          subtitle="Số liệu tổng hợp phục vụ giám sát vận hành."
          state={crmSummaryState}
          windowKey={crmWindow}
          onWindowChange={setCrmWindow}
          compact
          showContactInquiries
        />
      )}

      {(widgets.has("datasets_status") || widgets.has("ml_registry_status")) && (
        <div className="stack-md">
          {widgets.has("datasets_status") && <DatasetsStatusPanel />}
          {widgets.has("ml_registry_status") && <MlRegistryStatusPanel />}
        </div>
      )}
    </div>
  );
};

/**
 * 2. SALES_MANAGER Dashboard — Team Sales Operations, 8-Stage Pipeline & Authorized Insights.
 */
export const SalesManagerDashboardView: React.FC<RoleViewProps> = ({ widgets }) => {
  const [crmWindow, setCrmWindow] = useState<CrmTimeWindowKey>("default_30d");
  const crmSummaryState = useCrmDashboardSummaryState(crmWindow);

  return (
    <div className="stack-lg">
      {widgets.has("crm_summary_kpi") && (
        <CrmSummaryKpiPanel
          title="Hiệu suất đội ngũ Kinh doanh"
          subtitle="Số liệu tổng hợp theo phạm vi đội ngũ kinh doanh."
          state={crmSummaryState}
          windowKey={crmWindow}
          onWindowChange={setCrmWindow}
        />
      )}

      {widgets.has("crm_pipeline_stages") && (
        <CrmPipelineStagesPanel
          title="Phân bố phễu khách hàng tiềm năng theo 8 giai đoạn"
          subtitle="Theo dõi tiến độ chuyển đổi xuyên suốt 8 giai đoạn xử lý."
          state={crmSummaryState}
        />
      )}

      {widgets.has("crm_leads_preview") && (
        <CrmLeadsPreviewPanel
          title="Khách hàng tiềm năng & Hàng đợi chờ phân công"
          subtitle="Theo dõi cơ hội mới cập nhật hoặc đang chờ phân công phụ trách."
          allowUnassignedTab
        />
      )}

      {(widgets.has("crm_follow_ups") || widgets.has("crm_appointments")) && (
        <div className="mip-dash-grid-2">
          {widgets.has("crm_follow_ups") && (
            <CrmFollowUpsPanel
              title="Lịch chăm sóc đang chờ của đội ngũ"
              subtitle="Ưu tiên theo hạn xử lý sớm nhất và trạng thái quá hạn."
            />
          )}
          {widgets.has("crm_appointments") && (
            <CrmAppointmentsPanel
              title="Lịch hẹn tư vấn sắp tới của đội ngũ"
              subtitle="Các lịch hẹn sắp diễn ra trong phạm vi đội ngũ kinh doanh."
            />
          )}
        </div>
      )}

      {widgets.has("audit_activity") && (
        <AuditActivityPanel
          title="Nhật ký hoạt động CRM gần đây"
          subtitle="Lịch sử cập nhật trong phạm vi quản lý kinh doanh."
        />
      )}

      {(widgets.has("analytics_summary") || widgets.has("ml_registry_status")) && (
        <div className="stack-md">
          <div style={{ display: "flex", alignItems: "center", gap: "var(--space-2)" }}>
            <h2 style={{ fontSize: "var(--text-base)", fontWeight: 700 }}>
              Thông tin phân tích chiến dịch & dự báo tham khảo
            </h2>
            <Badge variant="neutral">Tham khảo</Badge>
          </div>
          {widgets.has("analytics_summary") && (
            <AnalyticsSummaryPanel
              title="Hiệu suất chiến dịch Marketing"
              subtitle="Tổng hợp từ tập dữ liệu chiến dịch đang kích hoạt."
            />
          )}
          {widgets.has("ml_registry_status") && <MlRegistryStatusPanel />}
        </div>
      )}
    </div>
  );
};

/**
 * 3. SALES_STAFF Dashboard — Personal Sales Workspace (Owned/Assigned Scope Only).
 * Zero Analytics, ML, Admin, or cross-team private data endpoints mounted.
 */
export const SalesStaffDashboardView: React.FC<RoleViewProps> = ({ widgets }) => {
  const [crmWindow, setCrmWindow] = useState<CrmTimeWindowKey>("default_30d");
  const crmSummaryState = useCrmDashboardSummaryState(crmWindow);

  return (
    <div className="stack-lg">
      {widgets.has("crm_summary_kpi") && (
        <CrmSummaryKpiPanel
          title="Tổng quan công việc kinh doanh cá nhân"
          subtitle="Hiển thị khách hàng tiềm năng, doanh nghiệp, lịch chăm sóc và lịch hẹn do bạn phụ trách."
          state={crmSummaryState}
          windowKey={crmWindow}
          onWindowChange={setCrmWindow}
        />
      )}

      {widgets.has("crm_leads_preview") && (
        <CrmLeadsPreviewPanel
          title="Khách hàng tiềm năng được phân công cho tôi"
          subtitle="Danh sách cơ hội kinh doanh thuộc phạm vi bạn trực tiếp phụ trách."
          allowUnassignedTab={false}
        />
      )}

      {(widgets.has("crm_follow_ups") || widgets.has("crm_appointments")) && (
        <div className="mip-dash-grid-2">
          {widgets.has("crm_follow_ups") && (
            <CrmFollowUpsPanel
              title="Lịch chăm sóc cần xử lý của tôi"
              subtitle="Các nhắc việc sắp đến hạn hoặc đã quá hạn."
            />
          )}
          {widgets.has("crm_appointments") && (
            <CrmAppointmentsPanel
              title="Lịch hẹn tư vấn sắp tới của tôi"
              subtitle="Các buổi hẹn tư vấn đã lên lịch do bạn phụ trách."
            />
          )}
        </div>
      )}

      {widgets.has("crm_pipeline_stages") && (
        <CrmPipelineStagesPanel
          title="Phễu khách hàng tiềm năng cá nhân"
          subtitle="Phân bổ cơ hội kinh doanh của bạn theo 8 giai đoạn."
          state={crmSummaryState}
        />
      )}
    </div>
  );
};

/**
 * 4. MARKETING_ANALYST Dashboard — Marketing Intelligence & Anonymous Funnel Only.
 * Strictly ZERO `/api/v1/crm/*` or `/api/v1/admin/*` API calls or CRM PII widgets.
 */
export const MarketingAnalystDashboardView: React.FC<RoleViewProps> = ({ widgets }) => (
  <div className="stack-lg">
    {widgets.has("analytics_summary") && <AnalyticsSummaryPanel />}

    {widgets.has("analytics_funnel") && <AnalyticsFunnelPanel />}

    {widgets.has("anonymous_lead_funnel") && <AnonymousLeadFunnelPanel />}

    {(widgets.has("datasets_status") || widgets.has("ml_registry_status")) && (
      <div className="stack-md">
        {widgets.has("datasets_status") && <DatasetsStatusPanel />}
        {widgets.has("ml_registry_status") && <MlRegistryStatusPanel />}
      </div>
    )}
  </div>
);

