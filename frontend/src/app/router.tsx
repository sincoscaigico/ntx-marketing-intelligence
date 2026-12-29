import React, { Suspense, lazy } from "react";
import { Navigate, createBrowserRouter } from "react-router-dom";
import { LoadingState, RouteErrorBoundary } from "../components/feedback/FeedbackStates";
import {
  ModulePermissionGuard,
  ProtectedInternalRoute,
} from "../features/auth/ProtectedInternalRoute";
import { AdminWorkspaceShell } from "../features/admin/components/AdminShared";
import { AnalyticsWorkspaceShell } from "../features/analytics/components/AnalyticsShared";
import { CrmWorkspaceShell } from "../features/crm/components/CrmShared";
import { DecisionSupportWorkspaceShell } from "../features/decision-support/components/DecisionSupportShared";
import { MlWorkspaceShell } from "../features/ml/components/MlShared";
import { InternalLayout } from "../layouts/InternalLayout";
import { PublicLayout } from "../layouts/PublicLayout";
import { CAPABILITY_PERMISSIONS } from "../services/permissions";
import HomePage from "../features/public/home/HomePage";

// Module-scope lazy imports (React 18 + React Router DOM v6 compatible route splitting)
const AboutPage = lazy(() => import("../features/public/about/AboutPage"));
const ServicesPage = lazy(() => import("../features/public/services/ServicesPage"));
const ServiceDetailPage = lazy(() => import("../features/public/services/ServiceDetailPage"));
const InsightsPage = lazy(() => import("../features/public/insights/InsightsPage"));
const ContactPage = lazy(() => import("../features/public/contact/ContactPage"));
const ConsultationPage = lazy(() => import("../features/public/consultation/ConsultationPage"));
const ProjectsPage = lazy(() => import("../features/public/projects/ProjectsPage"));

const InternalLoginPage = lazy(() => import("../features/auth/InternalLoginPage"));
const DashboardPage = lazy(() => import("../features/dashboard/DashboardPage"));
const CrmPage = lazy(() => import("../features/crm/CrmPage"));
const AccountsListPage = lazy(() => import("../features/crm/pages/AccountsListPage"));
const AccountDetailPage = lazy(() => import("../features/crm/pages/AccountDetailPage"));
const ContactsDirectoryPage = lazy(() => import("../features/crm/pages/ContactsDirectoryPage"));
const LeadsListPage = lazy(() => import("../features/crm/pages/LeadsListPage"));
const LeadDetailPage = lazy(() => import("../features/crm/pages/LeadDetailPage"));
const FollowUpsPage = lazy(() => import("../features/crm/pages/FollowUpsPage"));
const AppointmentsPage = lazy(() => import("../features/crm/pages/AppointmentsPage"));
const ConsultationsPage = lazy(() => import("../features/crm/pages/ConsultationsPage"));
const ContactInquiriesPage = lazy(() => import("../features/crm/pages/ContactInquiriesPage"));
const AnalyticsPage = lazy(() => import("../features/analytics/AnalyticsPage"));
const CampaignPerformancePage = lazy(
  () => import("../features/analytics/pages/CampaignPerformancePage")
);
const AnonymousLeadFunnelPage = lazy(
  () => import("../features/analytics/pages/AnonymousLeadFunnelPage")
);
const DatasetsPage = lazy(() => import("../features/analytics/pages/DatasetsPage"));
const MlIntelligencePage = lazy(() => import("../features/ml/MlIntelligencePage"));
const MlBenchmarksDiagnosticsPage = lazy(
  () => import("../features/ml/pages/MlBenchmarksDiagnosticsPage")
);
const MlExplainabilityPage = lazy(() => import("../features/ml/pages/MlExplainabilityPage"));
const MlPredictionPage = lazy(() => import("../features/ml/pages/MlPredictionPage"));
const DecisionSupportPage = lazy(
  () => import("../features/decision-support/DecisionSupportPage")
);
const WhatIfExplorerPage = lazy(
  () => import("../features/decision-support/pages/WhatIfExplorerPage")
);
const ScenarioComparePage = lazy(
  () => import("../features/decision-support/pages/ScenarioComparePage")
);
const DecisionEvaluatePage = lazy(
  () => import("../features/decision-support/pages/DecisionEvaluatePage")
);
const DecisionAdvisorPage = lazy(
  () => import("../features/decision-support/pages/DecisionAdvisorPage")
);
const AdminPage = lazy(() => import("../features/admin/AdminPage"));
const AdminUsersPage = lazy(() => import("../features/admin/pages/AdminUsersPage"));
const AdminEmployeesPage = lazy(() => import("../features/admin/pages/AdminEmployeesPage"));
const AdminRolesPermissionsPage = lazy(
  () => import("../features/admin/pages/AdminRolesPermissionsPage")
);
const AdminAuditLogsPage = lazy(() => import("../features/admin/pages/AdminAuditLogsPage"));
const NotFoundPage = lazy(() => import("../features/NotFoundPage"));

function withRouteSuspense(
  element: React.ReactNode,
  surface: "public" | "internal" = "public"
): React.ReactNode {
  return (
    <RouteErrorBoundary>
      <Suspense
        fallback={
          <div className={surface === "internal" ? "internal-route-loading" : "public-container"}>
            <LoadingState title="Đang tải trang..." />
          </div>
        }
      >
        {element}
      </Suspense>
    </RouteErrorBoundary>
  );
}

function withInternalRouteSuspense(element: React.ReactNode): React.ReactNode {
  return withRouteSuspense(element, "internal");
}

/**
 * Centralized React Router DOM v6 router enforcing strict separation between:
 * 1. Public Website (/, /about, /services, /services/:serviceCode, /insights, /contact, /consultation)
 * 2. Internal Business Platform (/internal/login + permission-guarded /internal/* routes)
 *
 * Strictly excludes any Customer Portal or public customer registration/login routes.
 */
export const router = createBrowserRouter([
  {
    path: "/",
    element: <PublicLayout />,
    children: [
      { index: true, element: withRouteSuspense(<HomePage />) },
      { path: "du-an", element: withRouteSuspense(<ProjectsPage />) },
      { path: "ve-chung-toi", element: withRouteSuspense(<AboutPage />) },
      { path: "about", element: withRouteSuspense(<AboutPage />) },
      { path: "dich-vu", element: withRouteSuspense(<ServicesPage />) },
      { path: "dich-vu/:serviceCode", element: withRouteSuspense(<ServiceDetailPage />) },
      { path: "services", element: withRouteSuspense(<ServicesPage />) },
      { path: "services/:serviceCode", element: withRouteSuspense(<ServiceDetailPage />) },
      { path: "insights", element: withRouteSuspense(<InsightsPage />) },
      { path: "lien-he", element: withRouteSuspense(<ConsultationPage />) },
      { path: "consultation", element: withRouteSuspense(<ConsultationPage />) },
      { path: "contact", element: withRouteSuspense(<ContactPage />) },
    ],
  },
  {
    path: "/internal/login",
    element: withRouteSuspense(<InternalLoginPage />),
  },
  {
    path: "/internal",
    element: <ProtectedInternalRoute />,
    children: [
      {
        element: <InternalLayout />,
        children: [
          { index: true, element: <Navigate to="/internal/dashboard" replace /> },
          {
            path: "dashboard",
            element: withInternalRouteSuspense(
              <ModulePermissionGuard moduleKey="dashboard">
                <DashboardPage />
              </ModulePermissionGuard>
            ),
          },
          {
            path: "crm",
            element: (
              <ModulePermissionGuard moduleKey="crm">
                <CrmWorkspaceShell />
              </ModulePermissionGuard>
            ),
            children: [
              {
                index: true,
                element: withInternalRouteSuspense(<CrmPage />),
              },
              {
                path: "accounts",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="crm"
                    requiredPermissions={[
                      CAPABILITY_PERMISSIONS.crmAccountReadAll,
                      CAPABILITY_PERMISSIONS.crmAccountReadOwned,
                      CAPABILITY_PERMISSIONS.crmAccountReadSharedMasked,
                    ]}
                  >
                    <AccountsListPage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "accounts/:accountId",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="crm"
                    requiredPermissions={[
                      CAPABILITY_PERMISSIONS.crmAccountReadAll,
                      CAPABILITY_PERMISSIONS.crmAccountReadOwned,
                    ]}
                  >
                    <AccountDetailPage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "contacts",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="crm"
                    requiredPermissions={[
                      CAPABILITY_PERMISSIONS.crmAccountReadAll,
                      CAPABILITY_PERMISSIONS.crmAccountReadOwned,
                    ]}
                  >
                    <ContactsDirectoryPage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "leads",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="crm"
                    requiredPermissions={[
                      CAPABILITY_PERMISSIONS.crmLeadReadAll,
                      CAPABILITY_PERMISSIONS.crmLeadReadOwned,
                    ]}
                  >
                    <LeadsListPage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "leads/:leadId",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="crm"
                    requiredPermissions={[
                      CAPABILITY_PERMISSIONS.crmLeadReadAll,
                      CAPABILITY_PERMISSIONS.crmLeadReadOwned,
                    ]}
                  >
                    <LeadDetailPage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "follow-ups",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="crm"
                    requiredPermissions={[
                      CAPABILITY_PERMISSIONS.crmLeadReadAll,
                      CAPABILITY_PERMISSIONS.crmLeadReadOwned,
                    ]}
                  >
                    <FollowUpsPage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "appointments",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="crm"
                    requiredPermissions={[
                      CAPABILITY_PERMISSIONS.crmLeadReadAll,
                      CAPABILITY_PERMISSIONS.crmLeadReadOwned,
                    ]}
                  >
                    <AppointmentsPage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "consultations",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="crm"
                    requiredPermissions={[
                      CAPABILITY_PERMISSIONS.crmLeadReadAll,
                      CAPABILITY_PERMISSIONS.crmLeadReadOwned,
                    ]}
                  >
                    <ConsultationsPage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "inquiries",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="crm"
                    requiredPermissions={[CAPABILITY_PERMISSIONS.crmLeadReadAll]}
                  >
                    <ContactInquiriesPage />
                  </ModulePermissionGuard>
                ),
              },
            ],
          },
          {
            path: "analytics",
            element: (
              <ModulePermissionGuard moduleKey="analytics">
                <AnalyticsWorkspaceShell />
              </ModulePermissionGuard>
            ),
            children: [
              {
                index: true,
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="analytics"
                    requiredPermissions={[CAPABILITY_PERMISSIONS.analyticsCampaignRead]}
                  >
                    <AnalyticsPage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "campaigns",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="analytics"
                    requiredPermissions={[CAPABILITY_PERMISSIONS.analyticsCampaignRead]}
                  >
                    <CampaignPerformancePage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "lead-funnel",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="analytics"
                    requiredPermissions={[CAPABILITY_PERMISSIONS.analyticsFunnelAnonymousRead]}
                  >
                    <AnonymousLeadFunnelPage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "datasets",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="analytics"
                    requiredPermissions={[CAPABILITY_PERMISSIONS.analyticsCampaignRead]}
                  >
                    <DatasetsPage />
                  </ModulePermissionGuard>
                ),
              },
            ],
          },
          {
            path: "ml",
            element: (
              <ModulePermissionGuard moduleKey="ml">
                <MlWorkspaceShell />
              </ModulePermissionGuard>
            ),
            children: [
              {
                index: true,
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="ml"
                    requiredPermissions={[CAPABILITY_PERMISSIONS.mlModelExecute]}
                  >
                    <MlIntelligencePage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "benchmarks",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="ml"
                    requiredPermissions={[CAPABILITY_PERMISSIONS.mlModelExecute]}
                  >
                    <MlBenchmarksDiagnosticsPage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "explainability",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="ml"
                    requiredPermissions={[CAPABILITY_PERMISSIONS.mlModelExecute]}
                  >
                    <MlExplainabilityPage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "predictions",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="ml"
                    requiredPermissions={[CAPABILITY_PERMISSIONS.mlModelExecute]}
                  >
                    <MlPredictionPage />
                  </ModulePermissionGuard>
                ),
              },
            ],
          },
          {
            path: "decision-support",
            element: (
              <ModulePermissionGuard moduleKey="decision-support">
                <DecisionSupportWorkspaceShell />
              </ModulePermissionGuard>
            ),
            children: [
              {
                index: true,
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="decision-support"
                    requiredPermissions={[CAPABILITY_PERMISSIONS.mlModelExecute]}
                  >
                    <DecisionSupportPage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "what-if",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="decision-support"
                    requiredPermissions={[CAPABILITY_PERMISSIONS.mlModelExecute]}
                  >
                    <WhatIfExplorerPage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "compare",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="decision-support"
                    requiredPermissions={[CAPABILITY_PERMISSIONS.mlModelExecute]}
                  >
                    <ScenarioComparePage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "evaluate",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="decision-support"
                    requiredPermissions={[CAPABILITY_PERMISSIONS.mlModelExecute]}
                  >
                    <DecisionEvaluatePage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "explain",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="decision-support"
                    requiredPermissions={[CAPABILITY_PERMISSIONS.mlModelExecute]}
                  >
                    <DecisionAdvisorPage />
                  </ModulePermissionGuard>
                ),
              },
            ],
          },
          {
            path: "admin",
            element: (
              <ModulePermissionGuard moduleKey="admin">
                <AdminWorkspaceShell />
              </ModulePermissionGuard>
            ),
            children: [
              {
                index: true,
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard moduleKey="admin">
                    <AdminPage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "users",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="admin"
                    requiredPermissions={[CAPABILITY_PERMISSIONS.adminUserManage]}
                  >
                    <AdminUsersPage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "employees",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="admin"
                    requiredPermissions={[CAPABILITY_PERMISSIONS.adminEmployeeRead]}
                  >
                    <AdminEmployeesPage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "roles-permissions",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="admin"
                    requiredPermissions={[CAPABILITY_PERMISSIONS.adminRoleRead]}
                  >
                    <AdminRolesPermissionsPage />
                  </ModulePermissionGuard>
                ),
              },
              {
                path: "audit-logs",
                element: withInternalRouteSuspense(
                  <ModulePermissionGuard
                    moduleKey="admin"
                    requiredPermissions={[
                      CAPABILITY_PERMISSIONS.adminAuditReadAll,
                      CAPABILITY_PERMISSIONS.crmAuditRead,
                    ]}
                    permissionMode="any"
                  >
                    <AdminAuditLogsPage />
                  </ModulePermissionGuard>
                ),
              },
            ],
          },
        ],
      },
    ],
  },
  {
    path: "*",
    element: <PublicLayout />,
    children: [{ path: "*", element: withRouteSuspense(<NotFoundPage />) }],
  },
]);
