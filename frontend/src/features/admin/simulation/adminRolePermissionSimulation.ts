import { CAPABILITY_PERMISSIONS } from "../../../services/permissions";
import { ApiClientError, type ValidationFieldError } from "../../../types/api";
import type {
  AdminPermissionRecord,
  AdminPermissionsListResponse,
  AdminRolePermissionsDiff,
  AdminRolePermissionsSimulationResponse,
  AdminRolePermissionsUpdatePayload,
  AdminRoleRecord,
  AdminRolesListResponse,
  AdminSimulationActor,
  AdminUserRecord,
} from "../../../types/admin";
import type { UserRole } from "../../../types/auth";
import {
  CORE_ADMIN_PROTECTED_PERMISSIONS,
  FRONTEND_SIMULATION_HIGH_RISK_PERMISSIONS,
  cloneAdminPermissionRecord,
  createCanonicalPermissionCatalog,
} from "./adminRolePermissionFixtures";
import {
  adminSimulationRoleStore,
  createAdminSimulationRoleStore,
  type AdminSimulationRoleStore,
} from "./adminSimulationRoleStore";
import {
  SIMULATION_ACTOR_ID,
  resolveSimulationActorForCapability,
} from "./adminUserFixtures";
import {
  adminUserLifecycleSimulation,
  type AdminUserLifecycleSimulator,
} from "./adminUserLifecycleSimulation";

/**
 * Offline in-memory role-permission governance simulator.
 *
 * Contract fidelity (`backend/app/api/v1/endpoints/admin.py:286-329`,
 * `backend/app/schemas/iam.py:173-177`, `backend/app/services/admin_service.py:641-752`):
 * - Simulates ONLY `PUT /api/v1/admin/roles/{role_id}/permissions` (bulk replacement semantics).
 * - Requires canonical `iam:user:manage` permission via fail-closed fixed synthetic actor #1.
 * - Does NOT implement role creation, role deletion, or permission creation/deletion.
 * - Enforces canonical backend rules:
 *   1. `RolePermissionsUpdateRequest` (`extra="forbid"`, `min_length=1`).
 *   2. Unknown permission codes rejected with HTTP 422.
 *   3. `ADMIN` role cannot lose `CORE_ADMIN_PROTECTED_PERMISSIONS` (`iam:user:manage`,
 *      `iam:role:read`, `audit:log:read_all`) -> HTTP 409.
 *   4. `MARKETING_ANALYST` role cannot be granted any `crm:*` permission -> HTTP 409.
 * - Adds documented frontend-only simulation safeguards (NOT verified backend constraints):
 *   1. Explicit duplicate-code rejection (`422`) to prevent duplicate assignments.
 *   2. Own-role modification block (`403 FORBIDDEN`): prevents synthetic actor #1 from
 *      modifying the permission set of its own live role (anti-self-role escalation).
 *   3. Post-await TOCTOU re-verification of actor/user/role state immediately before
 *      applying any permission replacement.
 *   4. High-risk privilege-escalation and critical-access warnings in Before/After preview.
 * - Zero network calls, zero persistent browser storage, zero real credentials or PII.
 */

export interface RoleGovernanceSimulationUiState {
  readonly canExecuteMutations: boolean;
  readonly isSyntheticActorUnauthorized: boolean;
  readonly canResetSimulation: boolean;
  readonly syntheticActorRoleCode: UserRole | null;
}

export interface RolePermissionsValidationOutcome {
  readonly ok: boolean;
  readonly status: number;
  readonly code: ApiClientError["code"] | null;
  readonly message: string | null;
  readonly normalizedCodes: readonly string[];
  readonly fieldErrors: readonly ValidationFieldError[];
}

export interface GovernanceSafeguardNotice {
  readonly kind: "backend_constraint" | "simulation_safeguard";
  readonly severity: "warning" | "info";
  readonly message: string;
}

const CANONICAL_PERMISSION_CODE_SET: ReadonlySet<string> = new Set(
  createCanonicalPermissionCatalog().map((p) => p.code)
);
const CORE_ADMIN_PROTECTED_SET: ReadonlySet<string> = new Set(CORE_ADMIN_PROTECTED_PERMISSIONS);
const HIGH_RISK_PERMISSION_SET: ReadonlySet<string> = new Set(
  FRONTEND_SIMULATION_HIGH_RISK_PERMISSIONS
);

function makeFieldError(field: string, message: string): ValidationFieldError {
  return { field, loc: ["body", field], message };
}

function makeSimError(
  status: number,
  code: ApiClientError["code"],
  message: string,
  fieldErrors: readonly ValidationFieldError[] = []
): ApiClientError {
  return new ApiClientError({
    status,
    code,
    message,
    fieldErrors,
    requestId: null,
    isTransient: false,
  });
}

function makeAbortError(): ApiClientError {
  return new ApiClientError({
    status: 0,
    code: "ABORTED",
    message: "Yêu cầu mô phỏng quản trị vai trò & quyền đã bị hủy.",
    isAborted: true,
    isTransient: false,
  });
}

function makeResetCancelledError(roleScoped = false): ApiClientError {
  return new ApiClientError({
    status: 0,
    code: "ABORTED",
    message: roleScoped
      ? "Thao tác mô phỏng cập nhật quyền vai trò đã bị hủy vì vai trò này vừa được hoàn tác về cấu hình gốc."
      : "Thao tác mô phỏng quản trị vai trò & quyền đã bị hủy vì trạng thái mô phỏng vừa được khôi phục về ban đầu.",
    isAborted: true,
    isTransient: false,
  });
}

function waitAbortable(ms: number, signal?: AbortSignal): Promise<void> {
  if (signal?.aborted) {
    return Promise.reject(makeAbortError());
  }
  if (ms <= 0) {
    return Promise.resolve();
  }
  return new Promise<void>((resolve, reject) => {
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      reject(makeAbortError());
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

/**
 * Pure Before/After diff calculator comparing a role's current permissions against
 * a proposed replacement set.
 */
export function computeRolePermissionsDiff(
  role: Pick<AdminRoleRecord, "id" | "code" | "permissions">,
  proposedPermissionCodes: readonly string[]
): AdminRolePermissionsDiff {
  const originalSorted = Array.from(new Set(role.permissions)).sort();
  const nextSorted = Array.from(
    new Set(proposedPermissionCodes.map((c) => c.trim()).filter((c) => c.length > 0))
  ).sort();

  const origSet = new Set(originalSorted);
  const nextSet = new Set(nextSorted);

  const added = nextSorted.filter((c) => !origSet.has(c));
  const removed = originalSorted.filter((c) => !nextSet.has(c));

  return {
    role_id: role.id,
    role_code: role.code,
    original_permissions: originalSorted,
    next_permissions: nextSorted,
    added_permissions: added,
    removed_permissions: removed,
    has_changes: added.length > 0 || removed.length > 0,
  };
}

/**
 * Checks whether a single permission is locked/forbidden for a canonical role by verified
 * backend rules (`admin_service.py:69-75, 700-714`).
 */
export function getBackendPermissionLockReason(
  roleCode: UserRole,
  permissionCode: string
): { readonly locked: "required" | "forbidden" | null; readonly reason: string | null } {
  if (roleCode === "ADMIN" && CORE_ADMIN_PROTECTED_SET.has(permissionCode)) {
    return {
      locked: "required",
      reason: `Ràng buộc Backend (HTTP 409): Quyền cốt lõi '${permissionCode}' không thể gỡ khỏi vai trò ADMIN.`,
    };
  }
  if (roleCode === "MARKETING_ANALYST" && permissionCode.startsWith("crm:")) {
    return {
      locked: "forbidden",
      reason: `Ràng buộc Backend (HTTP 409): Kiến trúc bảo mật cấm cấp quyền CRM ('${permissionCode}') cho MARKETING_ANALYST.`,
    };
  }
  return { locked: null, reason: null };
}

/**
 * Strict contract + governance validator for `PUT /api/v1/admin/roles/{role_id}/permissions`.
 */
export function validateRolePermissionsUpdate(
  role: Pick<AdminRoleRecord, "id" | "code">,
  rawPayload: AdminRolePermissionsUpdatePayload | Readonly<Record<string, unknown>>
): RolePermissionsValidationOutcome {
  if (!rawPayload || typeof rawPayload !== "object" || Array.isArray(rawPayload)) {
    return {
      ok: false,
      status: 422,
      code: "VALIDATION_ERROR",
      message: "Payload cập nhật quyền cho vai trò phải là đối tượng JSON hợp lệ.",
      normalizedCodes: [],
      fieldErrors: [makeFieldError("permission_codes", "Payload không hợp lệ.")],
    };
  }

  // Enforce Pydantic `extra="forbid"` (`RolePermissionsUpdateRequest`, `iam.py:173-177`)
  const extraKeys = Object.keys(rawPayload).filter((k) => k !== "permission_codes");
  if (extraKeys.length > 0) {
    return {
      ok: false,
      status: 422,
      code: "VALIDATION_ERROR",
      message: `Hợp đồng RolePermissionsUpdateRequest (extra='forbid') không chấp nhận trường lạ: ${extraKeys.join(", ")}.`,
      normalizedCodes: [],
      fieldErrors: extraKeys.map((k) =>
        makeFieldError(k, `Trường '${k}' không được phép trong yêu cầu cập nhật quyền vai trò.`)
      ),
    };
  }

  const rawCodes = (rawPayload as { readonly permission_codes?: unknown }).permission_codes;
  if (!Array.isArray(rawCodes) || rawCodes.length === 0) {
    return {
      ok: false,
      status: 422,
      code: "VALIDATION_ERROR",
      message: "Danh sách permission_codes phải là mảng có ít nhất 1 mã quyền (min_length=1).",
      normalizedCodes: [],
      fieldErrors: [makeFieldError("permission_codes", "Phải chọn ít nhất 1 quyền hợp lệ cho vai trò.")],
    };
  }

  const seen = new Set<string>();
  const duplicates: string[] = [];
  const nonStrings: number[] = [];
  const trimmedList: string[] = [];

  rawCodes.forEach((item, idx) => {
    if (typeof item !== "string") {
      nonStrings.push(idx);
      return;
    }
    const cleaned = item.trim();
    if (!cleaned) {
      nonStrings.push(idx);
      return;
    }
    if (seen.has(cleaned)) {
      if (!duplicates.includes(cleaned)) {
        duplicates.push(cleaned);
      }
      return;
    }
    seen.add(cleaned);
    trimmedList.push(cleaned);
  });

  if (nonStrings.length > 0) {
    return {
      ok: false,
      status: 422,
      code: "VALIDATION_ERROR",
      message: "Tất cả phần tử trong permission_codes phải là chuỗi mã quyền không rỗng.",
      normalizedCodes: [],
      fieldErrors: [makeFieldError("permission_codes", "Chứa mã quyền rỗng hoặc sai kiểu dữ liệu.")],
    };
  }

  // Simulation validation safeguard: explicitly reject duplicate permission assignments
  if (duplicates.length > 0) {
    return {
      ok: false,
      status: 422,
      code: "VALIDATION_ERROR",
      message: `Phát hiện mã quyền bị trùng lặp trong danh sách gán: ${duplicates.sort().join(", ")}.`,
      normalizedCodes: [],
      fieldErrors: [
        makeFieldError("permission_codes", `Không cho phép gán trùng mã quyền: ${duplicates.sort().join(", ")}.`),
      ],
    };
  }

  const sortedCodes = trimmedList.sort();
  if (sortedCodes.length === 0) {
    return {
      ok: false,
      status: 422,
      code: "VALIDATION_ERROR",
      message: "Danh sách permission_codes không được rỗng sau khi chuẩn hóa.",
      normalizedCodes: [],
      fieldErrors: [makeFieldError("permission_codes", "Phải có ít nhất 1 mã quyền hợp lệ.")],
    };
  }

  // Canonical catalog check (`admin_service.py:693-698`)
  const unknownCodes = sortedCodes.filter((c) => !CANONICAL_PERMISSION_CODE_SET.has(c));
  if (unknownCodes.length > 0) {
    return {
      ok: false,
      status: 422,
      code: "VALIDATION_ERROR",
      message: `Danh sách quyền chứa mã không thuộc danh mục chuẩn (27 quyền): [${unknownCodes.join(", ")}].`,
      normalizedCodes: [],
      fieldErrors: [
        makeFieldError("permission_codes", `Mã quyền không hợp lệ: ${unknownCodes.join(", ")}.`),
      ],
    };
  }

  // Backend canonical protection #1: ADMIN core permissions (`admin_service.py:700-706`)
  if (role.code === "ADMIN") {
    const missingCore = CORE_ADMIN_PROTECTED_PERMISSIONS.filter((c) => !seen.has(c));
    if (missingCore.length > 0) {
      return {
        ok: false,
        status: 409,
        code: "CONFLICT",
        message: `Không thể gỡ các quyền quản trị cốt lõi khỏi vai trò ADMIN: [${missingCore.join(", ")}].`,
        normalizedCodes: [],
        fieldErrors: [
          makeFieldError(
            "permission_codes",
            `Vai trò ADMIN bắt buộc phải giữ: ${missingCore.join(", ")}.`
          ),
        ],
      };
    }
  }

  // Backend canonical protection #2: MARKETING_ANALYST zero CRM PII boundary (`admin_service.py:708-714`)
  if (role.code === "MARKETING_ANALYST") {
    const crmForbidden = sortedCodes.filter((c) => c.startsWith("crm:"));
    if (crmForbidden.length > 0) {
      return {
        ok: false,
        status: 409,
        code: "CONFLICT",
        message: `Kiến trúc bảo mật cấm cấp quyền CRM cho MARKETING_ANALYST: [${crmForbidden.join(", ")}].`,
        normalizedCodes: [],
        fieldErrors: [
          makeFieldError(
            "permission_codes",
            `Không được gán quyền CRM cho MARKETING_ANALYST: ${crmForbidden.join(", ")}.`
          ),
        ],
      };
    }
  }

  return {
    ok: true,
    status: 200,
    code: null,
    message: null,
    normalizedCodes: sortedCodes,
    fieldErrors: [],
  };
}

/**
 * Evaluates non-blocking governance warnings for Before/After preview.
 * Explicitly distinguishes frontend-only simulation safeguards from backend constraints.
 */
export function evaluateGovernanceSafeguards(
  roleCode: UserRole,
  diff: AdminRolePermissionsDiff
): readonly GovernanceSafeguardNotice[] {
  const notices: GovernanceSafeguardNotice[] = [];

  if (roleCode !== "ADMIN") {
    const highRiskAdded = diff.added_permissions.filter((c) => HIGH_RISK_PERMISSION_SET.has(c));
    if (highRiskAdded.length > 0) {
      notices.push({
        kind: "simulation_safeguard",
        severity: "warning",
        message: `[Cảnh báo mô phỏng Frontend — không phải lỗi chặn của Backend] Bạn đang cấp quyền quản trị/nhạy cảm mức cao (${highRiskAdded.join(", ")}) cho vai trò phi-ADMIN (${roleCode}). Trong môi trường thật cần phê duyệt bảo mật trước khi áp dụng.`,
      });
    }
  }

  if (roleCode === "ADMIN") {
    const sensitiveRemoved = diff.removed_permissions.filter((c) =>
      HIGH_RISK_PERMISSION_SET.has(c)
    );
    if (sensitiveRemoved.length > 0) {
      notices.push({
        kind: "simulation_safeguard",
        severity: "warning",
        message: `[Cảnh báo mô phỏng Frontend] Bạn đang gỡ quyền quản trị (${sensitiveRemoved.join(", ")}) khỏi vai trò ADMIN. Thao tác chỉ mô phỏng cục bộ; kiểm tra lại nhu cầu vận hành trước khi xác nhận.`,
      });
    }
  }

  if (diff.added_permissions.length > 0 || diff.removed_permissions.length > 0) {
    notices.push({
      kind: "simulation_safeguard",
      severity: "info",
      message:
        "Thay đổi được áp dụng theo cơ chế thay thế toàn bộ danh sách quyền (PUT /api/v1/admin/roles/{role_id}/permissions) chỉ trong bộ nhớ trình duyệt hiện tại.",
    });
  }

  return notices;
}

/**
 * Derives UI governance controls strictly from BOTH real authenticated permission gate
 * (`iam:role:read` + `iam:user:manage`) AND live synthetic actor snapshot (#1).
 */
export function deriveRoleGovernanceUiPermissions(
  realCanManageRolePerms: boolean,
  syntheticActor: AdminSimulationActor | null
): RoleGovernanceSimulationUiState {
  const actorCanManage =
    syntheticActor !== null &&
    syntheticActor.is_active === true &&
    Array.isArray(syntheticActor.permissions) &&
    syntheticActor.permissions.includes(CAPABILITY_PERMISSIONS.adminUserManage);

  return {
    canExecuteMutations: realCanManageRolePerms && actorCanManage,
    isSyntheticActorUnauthorized: realCanManageRolePerms && !actorCanManage,
    canResetSimulation: realCanManageRolePerms,
    syntheticActorRoleCode: syntheticActor ? syntheticActor.role_code : null,
  };
}

/**
 * FRONTEND-ONLY SIMULATION SAFEGUARD (NOT a verified backend HTTP constraint).
 * Returns true when `roleCode` matches the synthetic actor's current live role.
 */
export function isActorOwnRole(
  actor: AdminSimulationActor | null,
  roleCode: UserRole
): boolean {
  return actor !== null && actor.role_code === roleCode;
}

/**
 * FRONTEND-ONLY SIMULATION SAFEGUARD (NOT a verified backend HTTP constraint).
 * Prevents the fixed synthetic actor (#1) from modifying the permission set of its own
 * live role (e.g., ADMIN actor modifying ADMIN permissions) to block self-role escalation.
 */
function assertNotActorOwnRole(
  liveActor: AdminSimulationActor,
  targetRole: Pick<AdminRoleRecord, "id" | "code">
): void {
  if (liveActor.role_code === targetRole.code) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      `[Frontend-Only Simulation Safeguard — không phải ràng buộc HTTP của Backend] Tác nhân mô phỏng cố định (#${liveActor.id}, vai trò ${liveActor.role_code}) không được phép chỉnh sửa danh sách quyền của chính vai trò ${targetRole.code} nhằm ngăn tự leo thang đặc quyền trong mô phỏng.`
    );
  }
}

/**
 * Strict Fail-Closed Actor Authorization for Role-Permission Governance (`iam:user:manage`).
 * - Actor must be non-null, active, strictly match `SIMULATION_ACTOR_ID` (#1), and hold `iam:user:manage`.
 * - Live fixture #1 must exist, be active, match email, and hold `iam:user:manage` in BOTH
 *   its user record AND its live role definition (prevents stale actor bypass & self-escalation).
 */
function assertRoleGovernanceActorAuthorized(
  actor: AdminSimulationActor | null,
  liveUsers: readonly AdminUserRecord[],
  liveRoles: readonly AdminRoleRecord[]
): AdminSimulationActor {
  if (!actor) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      "Không có tác nhân mô phỏng hợp lệ được cấp quyền `iam:user:manage`."
    );
  }
  if (actor.id !== SIMULATION_ACTOR_ID) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      `Chỉ tác nhân mô phỏng cố định (#${SIMULATION_ACTOR_ID}) mới được phép cập nhật ma trận vai trò & quyền trong trình mô phỏng.`
    );
  }
  if (
    actor.is_active !== true ||
    !Array.isArray(actor.permissions) ||
    !actor.permissions.includes(CAPABILITY_PERMISSIONS.adminUserManage)
  ) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      "Tác nhân mô phỏng hiện tại không hoạt động hoặc thiếu quyền `iam:user:manage`."
    );
  }

  const liveFixture = liveUsers.find((u) => u.id === SIMULATION_ACTOR_ID);
  if (!liveFixture) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      `Không tìm thấy bản ghi tác nhân mô phỏng cố định (#${SIMULATION_ACTOR_ID}) — từ chối theo nguyên tắc fail-closed.`
    );
  }
  if (!liveFixture.is_active) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      `Tác nhân mô phỏng cố định (#${SIMULATION_ACTOR_ID}) hiện đang ngừng kích hoạt.`
    );
  }
  if (actor.email.trim().toLowerCase() !== liveFixture.email.trim().toLowerCase()) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      `Email tác nhân mô phỏng không khớp trạng thái hiện hành của tác nhân cố định (#${SIMULATION_ACTOR_ID}).`
    );
  }
  if (!liveFixture.permissions.includes(CAPABILITY_PERMISSIONS.adminUserManage)) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      `Tác nhân mô phỏng cố định (${liveFixture.role_code}) không còn quyền \`iam:user:manage\` — cấm tự leo thang đặc quyền.`
    );
  }

  const actorRoleRecord = liveRoles.find((r) => r.code === liveFixture.role_code);
  if (
    !actorRoleRecord ||
    !actorRoleRecord.permissions.includes(CAPABILITY_PERMISSIONS.adminUserManage)
  ) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      `Vai trò hiện hành (${liveFixture.role_code}) của tác nhân mô phỏng không có quyền \`iam:user:manage\`.`
    );
  }

  return Object.freeze({
    id: liveFixture.id,
    email: liveFixture.email,
    role_code: liveFixture.role_code,
    permissions: Object.freeze([...liveFixture.permissions]),
    is_active: liveFixture.is_active,
  });
}

export interface AdminRolePermissionSimulatorOptions {
  readonly userSimulator?: AdminUserLifecycleSimulator;
  readonly roleStore?: AdminSimulationRoleStore;
  readonly initialRoles?: readonly AdminRoleRecord[];
  readonly permissionCatalog?: readonly AdminPermissionRecord[];
  readonly simulatedLatencyMs?: number;
  /** Optional internal test seam for deterministic async barrier testing of mutations. */
  readonly waitForMutationLatency?: (ms: number) => Promise<void>;
}

export interface AdminRolePermissionSimulator {
  readonly roleStore: AdminSimulationRoleStore;
  listRoles: (signal?: AbortSignal) => Promise<AdminRolesListResponse>;
  listPermissions: (signal?: AbortSignal) => Promise<AdminPermissionsListResponse>;
  getInitialRolesSnapshot: () => readonly AdminRoleRecord[];
  updateRolePermissions: (
    roleId: number,
    payload: AdminRolePermissionsUpdatePayload,
    actor: AdminSimulationActor | null
  ) => Promise<AdminRolePermissionsSimulationResponse>;
  getCurrentSimulationActor: (
    canSimulateRolePermissionGovernance: boolean
  ) => AdminSimulationActor | null;
  invalidatePendingMutations: () => void;
  resetRolePermissions: (roleId?: number) => void;
  resetSimulationState: (alsoResetUsers?: boolean) => void;
  getSnapshot: () => readonly AdminRoleRecord[];
}

export function createAdminRolePermissionSimulator(
  options: AdminRolePermissionSimulatorOptions = {}
): AdminRolePermissionSimulator {
  const userSim = options.userSimulator ?? adminUserLifecycleSimulation;
  const roleStore: AdminSimulationRoleStore =
    options.roleStore ??
    (options.initialRoles
      ? createAdminSimulationRoleStore(options.initialRoles)
      : userSim.roleStore ?? createAdminSimulationRoleStore());
  const catalog = options.permissionCatalog
    ? options.permissionCatalog.map(cloneAdminPermissionRecord)
    : createCanonicalPermissionCatalog();
  const latencyMs =
    typeof options.simulatedLatencyMs === "number" && options.simulatedLatencyMs >= 0
      ? options.simulatedLatencyMs
      : 0;
  const waitForMutation = options.waitForMutationLatency ?? waitAbortable;

  let simulationGeneration = 0;
  const roleGenerations = new Map<number, number>();
  const inFlightLocks = new Map<string, symbol>();

  function getRoleGeneration(roleId: number): number {
    return roleGenerations.get(roleId) ?? 0;
  }

  function assertGenerationCurrent(
    capturedGeneration: number,
    roleId: number,
    capturedRoleGeneration: number
  ): void {
    if (simulationGeneration !== capturedGeneration) {
      throw makeResetCancelledError(false);
    }
    if (getRoleGeneration(roleId) !== capturedRoleGeneration) {
      throw makeResetCancelledError(true);
    }
  }

  async function withSingleFlight<T>(lockKey: string, work: () => Promise<T>): Promise<T> {
    if (inFlightLocks.has(lockKey)) {
      throw makeSimError(
        409,
        "CONFLICT",
        "Thao tác cập nhật quyền cho vai trò này đang được xử lý. Vui lòng chờ hoàn tất trước khi gửi lại."
      );
    }
    const lockToken = Symbol(lockKey);
    inFlightLocks.set(lockKey, lockToken);
    try {
      return await work();
    } finally {
      if (inFlightLocks.get(lockKey) === lockToken) {
        inFlightLocks.delete(lockKey);
      }
    }
  }

  return {
    roleStore,

    async listRoles(signal) {
      await waitAbortable(latencyMs, signal);
      if (signal?.aborted) throw makeAbortError();
      return { success: true, data: roleStore.getRoles() };
    },

    async listPermissions(signal) {
      await waitAbortable(latencyMs, signal);
      if (signal?.aborted) throw makeAbortError();
      return {
        success: true,
        data: catalog.map(cloneAdminPermissionRecord),
      };
    },

    getInitialRolesSnapshot() {
      return roleStore.getInitialRoles();
    },

    updateRolePermissions(roleId, payload, actor) {
      return withSingleFlight(`update-role-perms:${roleId}`, async () => {
        const capturedGeneration = simulationGeneration;
        const capturedRoleGeneration = getRoleGeneration(roleId);

        // 1. Pre-flight authorization, own-role safeguard, and contract validation
        const liveUsersBefore = userSim.getSnapshot();
        const liveRolesBefore = roleStore.getRoles();
        const preActor = assertRoleGovernanceActorAuthorized(
          actor,
          liveUsersBefore,
          liveRolesBefore
        );

        if (!Number.isInteger(roleId) || roleId <= 0) {
          throw makeSimError(
            422,
            "VALIDATION_ERROR",
            "Mã định danh vai trò (role_id) phải là số nguyên dương."
          );
        }

        const preRole = roleStore.getRoleById(roleId);
        if (!preRole) {
          throw makeSimError(404, "NOT_FOUND", `Không tìm thấy vai trò chuẩn với ID #${roleId}.`);
        }

        assertNotActorOwnRole(preActor, preRole);

        const preValidation = validateRolePermissionsUpdate(preRole, payload);
        if (!preValidation.ok) {
          throw makeSimError(
            preValidation.status,
            preValidation.code ?? "VALIDATION_ERROR",
            preValidation.message ?? "Danh sách quyền cập nhật không hợp lệ.",
            preValidation.fieldErrors
          );
        }

        // Simulate async latency boundary
        await waitForMutation(latencyMs);

        // 2. Post-await reset / single-role revert invalidation check BEFORE actor re-authorization
        assertGenerationCurrent(capturedGeneration, roleId, capturedRoleGeneration);

        // 3. Post-await TOCTOU re-verification immediately before applying replacement:
        //    re-read live user & role snapshots and re-run fail-closed actor + own-role checks.
        const liveUsersAfter = userSim.getSnapshot();
        const liveRolesAfter = roleStore.getRoles();
        const postActor = assertRoleGovernanceActorAuthorized(
          actor,
          liveUsersAfter,
          liveRolesAfter
        );

        const currentRole = roleStore.getRoleById(roleId);
        if (!currentRole) {
          throw makeSimError(404, "NOT_FOUND", `Không tìm thấy vai trò chuẩn với ID #${roleId}.`);
        }

        assertNotActorOwnRole(postActor, currentRole);

        const validation = validateRolePermissionsUpdate(currentRole, payload);
        if (!validation.ok) {
          throw makeSimError(
            validation.status,
            validation.code ?? "VALIDATION_ERROR",
            validation.message ?? "Danh sách quyền cập nhật không hợp lệ.",
            validation.fieldErrors
          );
        }

        const diff = computeRolePermissionsDiff(currentRole, validation.normalizedCodes);
        const safeguardWarnings = evaluateGovernanceSafeguards(currentRole.code, diff)
          .filter((n) => n.severity === "warning")
          .map((n) => n.message);

        if (!diff.has_changes) {
          return {
            success: true,
            simulated: true,
            audit_action: "ROLE_PERMISSION_CHANGED",
            message: `[Mô phỏng] Không có thay đổi nào so với danh sách quyền hiện tại của vai trò ${currentRole.code}.`,
            data: {
              id: currentRole.id,
              code: currentRole.code,
              display_name: currentRole.display_name,
              permissions: [...currentRole.permissions],
            },
            diff,
            warnings: [],
          };
        }

        // F-02 Single Source of Truth mutation: updates shared store and notifies User simulator immediately
        const updatedRole = roleStore.replaceRolePermissions(roleId, diff.next_permissions);

        return {
          success: true,
          simulated: true,
          audit_action: "ROLE_PERMISSION_CHANGED",
          message: `[Mô phỏng] Đã cập nhật danh sách quyền vai trò ${updatedRole.code} (+${diff.added_permissions.length} thêm, −${diff.removed_permissions.length} gỡ; tổng ${updatedRole.permissions.length} quyền) trong bộ nhớ cục bộ — chưa lưu lên máy chủ.`,
          data: {
            id: updatedRole.id,
            code: updatedRole.code,
            display_name: updatedRole.display_name,
            permissions: [...updatedRole.permissions],
          },
          diff,
          warnings: safeguardWarnings,
        };
      });
    },

    getCurrentSimulationActor(canSimulateRolePermissionGovernance) {
      return resolveSimulationActorForCapability(
        canSimulateRolePermissionGovernance,
        userSim.getSnapshot()
      );
    },

    invalidatePendingMutations() {
      simulationGeneration += 1;
      roleGenerations.clear();
      inFlightLocks.clear();
    },

    resetRolePermissions(roleId) {
      if (roleId === undefined) {
        simulationGeneration += 1;
        roleGenerations.clear();
        inFlightLocks.clear();
        roleStore.resetAll();
        return;
      }
      // Role-scoped generation invalidation + lock release so unrelated roles' in-flight updates stay intact
      roleGenerations.set(roleId, getRoleGeneration(roleId) + 1);
      inFlightLocks.delete(`update-role-perms:${roleId}`);
      roleStore.resetRole(roleId);
    },

    resetSimulationState(alsoResetUsers = false) {
      simulationGeneration += 1;
      roleGenerations.clear();
      inFlightLocks.clear();
      roleStore.resetAll();
      if (alsoResetUsers) {
        userSim.resetSimulationState();
      }
    },

    getSnapshot() {
      return roleStore.getRoles();
    },
  };
}

/** Session-local in-memory Role-Permission Governance simulator (zero live backend writes). */
export const adminRolePermissionSimulation = createAdminRolePermissionSimulator({
  userSimulator: adminUserLifecycleSimulation,
  roleStore: adminSimulationRoleStore,
  simulatedLatencyMs: 0,
});
