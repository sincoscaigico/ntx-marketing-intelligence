import {
  canAccessInternalModule,
  CAPABILITY_PERMISSIONS,
  hasPermission,
} from "../../services/permissions";
import type { AuthUser } from "../../types/auth";

export interface MlCapabilities {
  readonly canEnterMl: boolean;
  /** All 6 backend ML endpoints currently require canonical `ml:model:execute` (`ml.py:20-27`). */
  readonly canReadRegistry: boolean;
  readonly canReadModelMetadata: boolean;
  readonly canReadDiagnostics: boolean;
  readonly canReadBenchmarks: boolean;
  readonly canReadExplainability: boolean;
  readonly canExecutePredictions: boolean;
  /** Strictly false — Backend exposes ZERO training, deployment, activation, or model deletion endpoints. */
  readonly canTrainOrDeployModels: false;
}

/**
 * Pure, permission-driven ML Workspace capabilities.
 * - Fails closed for null, inactive, or empty-permission users.
 * - Strictly checks canonical `ml:model:execute` (`ml.py:20-27`, `seed_canonical_catalogs.py:102`).
 * - Never invents non-existent permissions (`ml:read`, `ml:predict`) and never uses ADMIN role-name bypass.
 * - Never exposes model training, activation, deployment, or deletion capabilities.
 */
export function getMlCapabilities(user: AuthUser | null): MlCapabilities {
  if (!user || !user.is_active || !canAccessInternalModule(user, "ml")) {
    return {
      canEnterMl: false,
      canReadRegistry: false,
      canReadModelMetadata: false,
      canReadDiagnostics: false,
      canReadBenchmarks: false,
      canReadExplainability: false,
      canExecutePredictions: false,
      canTrainOrDeployModels: false,
    };
  }

  const hasMlExecute = hasPermission(user, CAPABILITY_PERMISSIONS.mlModelExecute);

  return {
    canEnterMl: hasMlExecute,
    canReadRegistry: hasMlExecute,
    canReadModelMetadata: hasMlExecute,
    canReadDiagnostics: hasMlExecute,
    canReadBenchmarks: hasMlExecute,
    canReadExplainability: hasMlExecute,
    canExecutePredictions: hasMlExecute,
    canTrainOrDeployModels: false,
  };
}

