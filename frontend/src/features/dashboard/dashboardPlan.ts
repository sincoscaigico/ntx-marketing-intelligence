import {
  canAccessInternalModule,
  CAPABILITY_PERMISSIONS,
  hasAnyPermission,
  hasPermission,
} from "../../services/permissions";
import type { AuthUser, InternalModuleKey, UserRole } from "../../types/auth";

export type DashboardWidgetId =
  | "admin_users_oversight"
  | "audit_activity"
  | "crm_summary_kpi"
  | "crm_pipeline_stages"
  | "crm_leads_preview"
  | "crm_follow_ups"
  | "crm_appointments"
  | "analytics_summary"
  | "analytics_funnel"
  | "anonymous_lead_funnel"
  | "datasets_status"
  | "ml_registry_status";

export interface DashboardWorkspacePlan {
  readonly roleCode: UserRole | null;
  readonly widgets: readonly DashboardWidgetId[];
  readonly quickLinks: readonly InternalModuleKey[];
}

const QUICK_LINK_CANDIDATES: readonly InternalModuleKey[] = [
  "crm",
  "analytics",
  "ml",
  "decision-support",
  "admin",
];

/**
 * Pure, permission-driven widget composition planner for `/internal/dashboard`.
 * - Every single widget requires explicit backend permission(s) via `hasPermission`/`hasAnyPermission`.
 * - Role code selects workspace layout focus only AFTER permission gates pass; never grants bypasses.
 * - Strictly enforces zero CRM widgets for `MARKETING_ANALYST` and zero Analytics/ML/Admin widgets for `SALES_STAFF`.
 */
export function getDashboardWidgetPlan(user: AuthUser | null): DashboardWorkspacePlan {
  if (!user || !user.is_active || !canAccessInternalModule(user, "dashboard")) {
    return {
      roleCode: null,
      widgets: [],
      quickLinks: [],
    };
  }

  const canCrmSummary = hasAnyPermission(user, [
    CAPABILITY_PERMISSIONS.crmLeadReadAll,
    CAPABILITY_PERMISSIONS.crmLeadReadOwned,
    CAPABILITY_PERMISSIONS.crmAccountReadAll,
    CAPABILITY_PERMISSIONS.crmAccountReadOwned,
  ]);
  const canCrmLeads = hasAnyPermission(user, [
    CAPABILITY_PERMISSIONS.crmLeadReadAll,
    CAPABILITY_PERMISSIONS.crmLeadReadOwned,
  ]);
  const canAdminUsers = hasPermission(user, CAPABILITY_PERMISSIONS.adminUserManage);
  const canAudit = hasAnyPermission(user, [
    CAPABILITY_PERMISSIONS.adminAuditReadAll,
    CAPABILITY_PERMISSIONS.crmAuditRead,
  ]);
  const canAnalytics = hasPermission(user, CAPABILITY_PERMISSIONS.analyticsCampaignRead);
  const canAnonymousFunnel = hasPermission(
    user,
    CAPABILITY_PERMISSIONS.analyticsFunnelAnonymousRead
  );
  const canMlRegistry = hasPermission(user, CAPABILITY_PERMISSIONS.mlModelExecute);

  const widgets: DashboardWidgetId[] = [];

  if (user.role_code === "ADMIN") {
    if (canAdminUsers) widgets.push("admin_users_oversight");
    if (canAudit) widgets.push("audit_activity");
    if (canCrmSummary) widgets.push("crm_summary_kpi");
    if (canAnalytics) widgets.push("datasets_status");
    if (canMlRegistry) widgets.push("ml_registry_status");
  } else if (user.role_code === "SALES_MANAGER") {
    if (canCrmSummary) {
      widgets.push("crm_summary_kpi");
      widgets.push("crm_pipeline_stages");
    }
    if (canCrmLeads) {
      widgets.push("crm_leads_preview");
      widgets.push("crm_follow_ups");
      widgets.push("crm_appointments");
    }
    if (canAudit) widgets.push("audit_activity");
    if (canAnalytics) widgets.push("analytics_summary");
    if (canMlRegistry) widgets.push("ml_registry_status");
  } else if (user.role_code === "SALES_STAFF") {
    if (canCrmSummary) {
      widgets.push("crm_summary_kpi");
    }
    if (canCrmLeads) {
      widgets.push("crm_leads_preview");
      widgets.push("crm_follow_ups");
      widgets.push("crm_appointments");
    }
    if (canCrmSummary) {
      widgets.push("crm_pipeline_stages");
    }
  } else if (user.role_code === "MARKETING_ANALYST") {
    if (canAnalytics) {
      widgets.push("analytics_summary");
      widgets.push("analytics_funnel");
    }
    if (canAnonymousFunnel) {
      widgets.push("anonymous_lead_funnel");
    }
    if (canAnalytics) {
      widgets.push("datasets_status");
    }
    if (canMlRegistry) {
      widgets.push("ml_registry_status");
    }
  }

  const quickLinks = QUICK_LINK_CANDIDATES.filter((moduleKey) =>
    canAccessInternalModule(user, moduleKey)
  );

  return {
    roleCode: user.role_code,
    widgets,
    quickLinks,
  };
}

