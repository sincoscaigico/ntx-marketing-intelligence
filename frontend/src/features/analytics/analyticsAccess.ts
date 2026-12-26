import {
  canAccessInternalModule,
  CAPABILITY_PERMISSIONS,
  hasPermission,
} from "../../services/permissions";
import type { AuthUser } from "../../types/auth";

export interface AnalyticsCapabilities {
  readonly canEnterAnalytics: boolean;
  /** `analytics:campaign:read` — summary, funnel, audience, retargeting, creative, timeline, campaign-performance, data-quality, kpi-governance, dataset catalog/detail. */
  readonly canReadCampaignAnalytics: boolean;
  /** `analytics:funnel:read_anonymous` — strictly aggregate anonymous lead funnel (`0% PII`). */
  readonly canReadAnonymousLeadFunnel: boolean;
  /** `analytics:campaign:read` — list & inspect dataset metadata (`GET /datasets`, `GET /datasets/{id}`). */
  readonly canReadDatasets: boolean;
  /** `analytics:dataset:import` — validated CSV upload (`POST /datasets/import`). Denied to SALES_MANAGER and SALES_STAFF. */
  readonly canImportDataset: boolean;
}

/**
 * Pure, permission-driven Analytics & Dataset capabilities.
 * - Fails closed for null, inactive, or empty-permission users.
 * - Never checks role names as an authorization shortcut (zero ADMIN bypass).
 * - Never grants dataset import merely from `analytics:campaign:read`.
 * - Never grants anonymous lead funnel merely from `analytics:campaign:read`.
 */
export function getAnalyticsCapabilities(user: AuthUser | null): AnalyticsCapabilities {
  if (!user || !user.is_active || !canAccessInternalModule(user, "analytics")) {
    return {
      canEnterAnalytics: false,
      canReadCampaignAnalytics: false,
      canReadAnonymousLeadFunnel: false,
      canReadDatasets: false,
      canImportDataset: false,
    };
  }

  const canReadCampaignAnalytics = hasPermission(
    user,
    CAPABILITY_PERMISSIONS.analyticsCampaignRead
  );
  const canReadAnonymousLeadFunnel = hasPermission(
    user,
    CAPABILITY_PERMISSIONS.analyticsFunnelAnonymousRead
  );
  const canImportDataset = hasPermission(user, CAPABILITY_PERMISSIONS.analyticsDatasetImport);

  return {
    canEnterAnalytics:
      canReadCampaignAnalytics || canReadAnonymousLeadFunnel || canImportDataset,
    canReadCampaignAnalytics,
    canReadAnonymousLeadFunnel,
    canReadDatasets: canReadCampaignAnalytics,
    canImportDataset,
  };
}
