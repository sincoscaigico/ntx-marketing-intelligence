import {
  canAccessInternalModule,
  CAPABILITY_PERMISSIONS,
  hasPermission,
} from "../../services/permissions";
import type { AuthUser } from "../../types/auth";

export interface DecisionSupportCapabilities {
  readonly canEnterDecisionSupport: boolean;
  /** All 5 canonical Decision Support routes require canonical `ml:model:execute` (`decision_support.py:24-31`). */
  readonly canReadRecommendations: boolean;
  readonly canRunWhatIf: boolean;
  readonly canCompareScenarios: boolean;
  readonly canEvaluateDecision: boolean;
  readonly canExplainDecision: boolean;
  /** Strictly false — Decision Support scenarios are session-only and never persisted to DB or browser storage. */
  readonly canPersistScenarios: false;
}

/**
 * Pure, permission-driven Decision Support Workspace capabilities.
 * - Fails closed for null, inactive, or empty-permission users.
 * - Strictly checks canonical `ml:model:execute` (`decision_support.py:24-31`, `seed_canonical_catalogs.py:102`).
 * - Granted to ADMIN, SALES_MANAGER, and MARKETING_ANALYST when backend grants `ml:model:execute`.
 * - Strictly denied for SALES_STAFF (zero Decision Support API requests issued).
 * - Never uses ADMIN role-name bypass and never invents custom permission codes.
 */
export function getDecisionSupportCapabilities(
  user: AuthUser | null
): DecisionSupportCapabilities {
  if (!user || !user.is_active || !canAccessInternalModule(user, "decision-support")) {
    return {
      canEnterDecisionSupport: false,
      canReadRecommendations: false,
      canRunWhatIf: false,
      canCompareScenarios: false,
      canEvaluateDecision: false,
      canExplainDecision: false,
      canPersistScenarios: false,
    };
  }

  const hasExecute = hasPermission(user, CAPABILITY_PERMISSIONS.mlModelExecute);

  return {
    canEnterDecisionSupport: hasExecute,
    canReadRecommendations: hasExecute,
    canRunWhatIf: hasExecute,
    canCompareScenarios: hasExecute,
    canEvaluateDecision: hasExecute,
    canExplainDecision: hasExecute,
    canPersistScenarios: false,
  };
}

