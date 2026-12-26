import {
  canAccessInternalModule,
  CAPABILITY_PERMISSIONS,
  hasAnyPermission,
  hasPermission,
} from "../../services/permissions";
import type { AuthUser } from "../../types/auth";
import type { CanonicalPipelineStageCode } from "../../types/dashboard";

export interface CrmReadCapabilities {
  readonly canEnterCrm: boolean;
  readonly canListAccounts: boolean;
  readonly canViewAccountDetail: boolean;
  readonly canViewAccountContacts: boolean;
  readonly canListLeads: boolean;
  readonly canViewLeadDetail: boolean;
  readonly canFilterAllAccounts: boolean;
  readonly canFilterAllLeads: boolean;
  readonly canLoadEmployeeDirectory: boolean;
  readonly isReadOnlyOversight: boolean;
}

export interface CrmWorkflowCapabilities extends CrmReadCapabilities {
  /** `crm:account:write` — SALES_MANAGER & SALES_STAFF (owned). */
  readonly canWriteAccount: boolean;
  /** `crm:account:assign` — strictly SALES_MANAGER. */
  readonly canAssignAccount: boolean;
  /** `crm:lead:write_all` | `crm:lead:write_owned`. */
  readonly canWriteLead: boolean;
  /** `crm:lead:assign` — strictly SALES_MANAGER (zero ADMIN ordinary write bypass). */
  readonly canAssignLead: boolean;
  /** `crm:pipeline:transition_standard` */
  readonly canTransitionStandard: boolean;
  /** `crm:pipeline:transition_fast_track` */
  readonly canTransitionFastTrack: boolean;
  /** `crm:pipeline:reopen_terminal` */
  readonly canReopenTerminal: boolean;
  /** True if caller holds at least one ordinary pipeline transition permission. */
  readonly canTransitionAnyStage: boolean;
  /** `crm:activity:manage_all` | `crm:activity:manage_owned` (Needs, Interactions, Follow-ups, Appointments). */
  readonly canManageActivities: boolean;
  readonly canManageAllActivities: boolean;
  /** `crm:lead:read_all` | `crm:lead:read_owned` — read Consultation Requests, Follow-ups, Appointments. */
  readonly canReadFollowUps: boolean;
  readonly canReadAppointments: boolean;
  readonly canReadConsultations: boolean;
  /** `crm:lead:read_all` — strictly ADMIN & SALES_MANAGER (denied to SALES_STAFF & MARKETING_ANALYST). */
  readonly canReadContactInquiries: boolean;
  /** `crm:lead:write_all` — strictly SALES_MANAGER in ordinary workflow (zero ADMIN bypass). */
  readonly canTriageContactInquiries: boolean;
}

export interface AllowedStageTransition {
  readonly toStageCode: CanonicalPipelineStageCode;
  readonly kind: "standard" | "fast_track" | "backward" | "terminal_loss" | "reopen";
  readonly requiresLostReason: boolean;
  readonly requiresReopenReason: boolean;
  readonly requiresConfirmation: boolean;
}

/**
 * Frozen 8-stage transition matrix mirrored strictly from
 * `backend/app/services/crm_workflow_service.py:1274-1302`.
 */
const NEXT_STANDARD_STAGE: Readonly<Partial<Record<CanonicalPipelineStageCode, CanonicalPipelineStageCode>>> = {
  NEW_LEAD: "CONTACTED",
  CONTACTED: "QUALIFIED",
  QUALIFIED: "CONSULTATION",
  CONSULTATION: "PROPOSAL",
  PROPOSAL: "NEGOTIATION",
  NEGOTIATION: "WON",
};

const SKIP_FORWARD_STAGES: Readonly<Partial<Record<CanonicalPipelineStageCode, readonly CanonicalPipelineStageCode[]>>> = {
  NEW_LEAD: ["QUALIFIED"],
  CONTACTED: ["CONSULTATION"],
  QUALIFIED: ["PROPOSAL"],
  CONSULTATION: ["NEGOTIATION"],
  PROPOSAL: ["WON"],
};

const BACKWARD_STAGES: Readonly<Partial<Record<CanonicalPipelineStageCode, readonly CanonicalPipelineStageCode[]>>> = {
  QUALIFIED: ["CONTACTED"],
  CONSULTATION: ["QUALIFIED"],
  PROPOSAL: ["CONSULTATION"],
  NEGOTIATION: ["PROPOSAL", "CONSULTATION"],
};

const REOPEN_TARGETS: Readonly<Partial<Record<CanonicalPipelineStageCode, readonly CanonicalPipelineStageCode[]>>> = {
  WON: ["CONSULTATION", "PROPOSAL", "NEGOTIATION"],
  LOST: ["CONTACTED", "QUALIFIED", "CONSULTATION", "PROPOSAL", "NEGOTIATION"],
};

/**
 * Compute permitted next pipeline stage actions strictly from backend transition rules
 * and caller's canonical permissions. Never invents transitions or stages (`ASSIGNED`/`CONVERTED`).
 */
export function getAvailableStageTransitions(
  currentStageCode: string,
  caps: Pick<
    CrmWorkflowCapabilities,
    "canTransitionStandard" | "canTransitionFastTrack" | "canReopenTerminal"
  >,
  hasCustomerNeed: boolean
): readonly AllowedStageTransition[] {
  const stage = currentStageCode as CanonicalPipelineStageCode;
  const options: AllowedStageTransition[] = [];

  if (stage === "WON" || stage === "LOST") {
    if (!caps.canReopenTerminal) return [];
    const targets = REOPEN_TARGETS[stage] ?? [];
    for (const target of targets) {
      options.push({
        toStageCode: target,
        kind: "reopen",
        requiresLostReason: false,
        requiresReopenReason: true,
        requiresConfirmation: true,
      });
    }
    return options;
  }

  const nextStandard = NEXT_STANDARD_STAGE[stage];
  if (nextStandard && (caps.canTransitionStandard || caps.canTransitionFastTrack)) {
    options.push({
      toStageCode: nextStandard,
      kind: "standard",
      requiresLostReason: false,
      requiresReopenReason: false,
      requiresConfirmation: nextStandard === "WON",
    });
  }

  const skips = SKIP_FORWARD_STAGES[stage] ?? [];
  for (const target of skips) {
    // Mirrors crm_workflow_service.py:1459: CONTACTED -> CONSULTATION permitted with CustomerNeed OR fast_track
    const allowedByNeed = stage === "CONTACTED" && target === "CONSULTATION" && hasCustomerNeed && caps.canTransitionStandard;
    if (caps.canTransitionFastTrack || allowedByNeed) {
      options.push({
        toStageCode: target,
        kind: "fast_track",
        requiresLostReason: false,
        requiresReopenReason: false,
        requiresConfirmation: true,
      });
    }
  }

  const backs = BACKWARD_STAGES[stage] ?? [];
  if (caps.canTransitionStandard || caps.canTransitionFastTrack) {
    for (const target of backs) {
      options.push({
        toStageCode: target,
        kind: "backward",
        requiresLostReason: false,
        requiresReopenReason: false,
        requiresConfirmation: true,
      });
    }
  }

  if (caps.canTransitionStandard || caps.canTransitionFastTrack) {
    options.push({
      toStageCode: "LOST",
      kind: "terminal_loss",
      requiresLostReason: true,
      requiresReopenReason: false,
      requiresConfirmation: true,
    });
  }

  return options;
}

/**
 * Pure, permission-driven CRM read capabilities.
 */
export function getCrmReadCapabilities(user: AuthUser | null): CrmReadCapabilities {
  if (!user || !user.is_active || !canAccessInternalModule(user, "crm")) {
    return {
      canEnterCrm: false,
      canListAccounts: false,
      canViewAccountDetail: false,
      canViewAccountContacts: false,
      canListLeads: false,
      canViewLeadDetail: false,
      canFilterAllAccounts: false,
      canFilterAllLeads: false,
      canLoadEmployeeDirectory: false,
      isReadOnlyOversight: true,
    };
  }

  const canReadAllAccounts = hasPermission(user, CAPABILITY_PERMISSIONS.crmAccountReadAll);
  const canReadOwnedAccounts = hasPermission(user, CAPABILITY_PERMISSIONS.crmAccountReadOwned);
  const canReadSharedMasked = hasPermission(user, CAPABILITY_PERMISSIONS.crmAccountReadSharedMasked);
  const canReadAllLeads = hasPermission(user, CAPABILITY_PERMISSIONS.crmLeadReadAll);
  const canReadOwnedLeads = hasPermission(user, CAPABILITY_PERMISSIONS.crmLeadReadOwned);

  const hasStandardCrmWrite = hasAnyPermission(user, [
    CAPABILITY_PERMISSIONS.crmAccountWrite,
    CAPABILITY_PERMISSIONS.crmLeadWriteOwned,
    CAPABILITY_PERMISSIONS.crmLeadWriteAll,
    CAPABILITY_PERMISSIONS.crmActivityManageOwned,
    CAPABILITY_PERMISSIONS.crmActivityManageAll,
  ]);

  return {
    canEnterCrm: true,
    canListAccounts: canReadAllAccounts || canReadOwnedAccounts || canReadSharedMasked,
    canViewAccountDetail: canReadAllAccounts || canReadOwnedAccounts,
    canViewAccountContacts: canReadAllAccounts || canReadOwnedAccounts,
    canListLeads: canReadAllLeads || canReadOwnedLeads,
    canViewLeadDetail: canReadAllLeads || canReadOwnedLeads,
    canFilterAllAccounts: canReadAllAccounts,
    canFilterAllLeads: canReadAllLeads,
    canLoadEmployeeDirectory: hasPermission(user, CAPABILITY_PERMISSIONS.adminEmployeeRead),
    isReadOnlyOversight: !hasStandardCrmWrite,
  };
}

/**
 * Pure, permission-driven CRM workflow capabilities.
 * - Zero ADMIN ordinary write bypass (`crm:admin:emergency_override` is NEVER treated as ordinary write).
 * - MARKETING_ANALYST evaluates to `false` on every capability.
 * - SALES_STAFF cannot assign leads or access Contact Inquiries.
 */
export function getCrmWorkflowCapabilities(user: AuthUser | null): CrmWorkflowCapabilities {
  const base = getCrmReadCapabilities(user);
  if (!user || !base.canEnterCrm) {
    return {
      ...base,
      canWriteAccount: false,
      canAssignAccount: false,
      canWriteLead: false,
      canAssignLead: false,
      canTransitionStandard: false,
      canTransitionFastTrack: false,
      canReopenTerminal: false,
      canTransitionAnyStage: false,
      canManageActivities: false,
      canManageAllActivities: false,
      canReadFollowUps: false,
      canReadAppointments: false,
      canReadConsultations: false,
      canReadContactInquiries: false,
      canTriageContactInquiries: false,
    };
  }

  const canTransitionStandard = hasPermission(
    user,
    CAPABILITY_PERMISSIONS.crmPipelineTransitionStandard
  );
  const canTransitionFastTrack = hasPermission(
    user,
    CAPABILITY_PERMISSIONS.crmPipelineTransitionFastTrack
  );
  const canReopenTerminal = hasPermission(
    user,
    CAPABILITY_PERMISSIONS.crmPipelineReopenTerminal
  );
  const canManageAllActivities = hasPermission(user, CAPABILITY_PERMISSIONS.crmActivityManageAll);
  const canManageOwnedActivities = hasPermission(
    user,
    CAPABILITY_PERMISSIONS.crmActivityManageOwned
  );

  return {
    ...base,
    canWriteAccount: hasPermission(user, CAPABILITY_PERMISSIONS.crmAccountWrite),
    canAssignAccount: hasPermission(user, CAPABILITY_PERMISSIONS.crmAccountAssign),
    canWriteLead: hasAnyPermission(user, [
      CAPABILITY_PERMISSIONS.crmLeadWriteAll,
      CAPABILITY_PERMISSIONS.crmLeadWriteOwned,
    ]),
    canAssignLead: hasPermission(user, CAPABILITY_PERMISSIONS.crmLeadAssign),
    canTransitionStandard,
    canTransitionFastTrack,
    canReopenTerminal,
    canTransitionAnyStage:
      canTransitionStandard || canTransitionFastTrack || canReopenTerminal,
    canManageActivities: canManageAllActivities || canManageOwnedActivities,
    canManageAllActivities,
    canReadFollowUps: base.canListLeads,
    canReadAppointments: base.canListLeads,
    canReadConsultations: base.canListLeads,
    canReadContactInquiries: hasPermission(user, CAPABILITY_PERMISSIONS.crmLeadReadAll),
    canTriageContactInquiries: hasPermission(user, CAPABILITY_PERMISSIONS.crmLeadWriteAll),
  };
}
