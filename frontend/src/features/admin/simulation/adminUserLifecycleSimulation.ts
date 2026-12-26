import { CAPABILITY_PERMISSIONS, isCanonicalRole } from "../../../services/permissions";
import { ApiClientError, type ValidationFieldError } from "../../../types/api";
import type {
  AdminPasswordResetPayload,
  AdminPasswordResetSimulationResponse,
  AdminSimulationActor,
  AdminUserCreatePayload,
  AdminUserDetailResponse,
  AdminUserRecord,
  AdminUserRoleChangePayload,
  AdminUserSimulationMutationResponse,
  AdminUsersListResponse,
  AdminUsersQueryParams,
  AdminUserUpdatePayload,
} from "../../../types/admin";
import type { UserRole } from "../../../types/auth";
import {
  CANONICAL_ROLE_CATALOG_SIM,
  SIMULATION_ACTOR_ID,
  cloneAdminUserRecord,
  createInitialSyntheticAdminUsers,
  resolveSimulationActorForCapability,
} from "./adminUserFixtures";
import {
  adminSimulationRoleStore,
  createAdminSimulationRoleStore,
  type AdminSimulationRoleStore,
} from "./adminSimulationRoleStore";

/**
 * Offline in-memory user lifecycle simulation service.
 *
 * Non-negotiable isolation guarantees:
 * - Zero HTTP/network transport calls and zero imports of live API clients or read-only admin services.
 * - Zero persistent browser storage (in-memory only; resets cleanly on page reload).
 * - Zero hidden environment flags or runtime switches capable of enabling live writes.
 * - Zero password persistence, logging, or echoing in errors/toasts/responses.
 * - Enforces exact `iam:user:manage` permission (never bypasses via `role_code === "ADMIN"`).
 * - Enforces synchronous single-flight locking to prevent concurrent duplicate mutations.
 */

const EMAIL_SYNTAX_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
const SYNTHETIC_EMAIL_PATTERN = /^[^\s@]+@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.example\.invalid$/;
const SYNTHETIC_PHONE_PATTERN = /^\+84-000-000-\d{3}$/;
const SYNTHETIC_FULL_NAME_PREFIXES: readonly string[] = ["Synthetic ", "Demo "];
const PASSWORD_MIN_LENGTH = 8;
const PASSWORD_MAX_LENGTH = 128;
const FULL_NAME_MIN_LENGTH = 2;
const FULL_NAME_MAX_LENGTH = 120;
const EMAIL_MIN_LENGTH = 5;
const EMAIL_MAX_LENGTH = 120;
const PHONE_MAX_LENGTH = 30;

export interface CreateUserFormInput {
  readonly email: string;
  readonly password: string;
  readonly confirmPassword: string;
  readonly fullName: string;
  readonly phone: string;
  readonly roleCode: string;
  readonly isActive: boolean;
}

export interface UpdateUserFormInput {
  readonly fullName: string;
  readonly phone: string;
}

export interface ValidationOutcome<T> {
  readonly ok: boolean;
  readonly value: T | null;
  readonly message: string | null;
  readonly fieldErrors: readonly ValidationFieldError[];
}

export interface DirtyUpdateOutcome {
  readonly ok: boolean;
  readonly hasChanges: boolean;
  readonly payload: AdminUserUpdatePayload;
  readonly message: string | null;
  readonly fieldErrors: readonly ValidationFieldError[];
}

export interface RoleChangeRiskAssessment {
  readonly isSameRole: boolean;
  readonly isSelfChange: boolean;
  readonly isSelfDemotion: boolean;
  readonly isEscalationToAdmin: boolean;
  readonly isDemotionFromAdmin: boolean;
}

export interface UserLifecycleSimulationUiState {
  readonly canExecuteMutations: boolean;
  readonly isSyntheticActorDemoted: boolean;
  readonly canResetSimulation: boolean;
  readonly syntheticActorRoleCode: UserRole | null;
}

/**
 * Derives UI control visibility strictly from the real authenticated permission gate
 * (`realCanSimulate`) AND the live synthetic actor snapshot (`syntheticActor`).
 * - Read-only directory access remains governed separately by `caps.canReadUsers`.
 * - Reset simulation remains available whenever the real authenticated user holds `iam:user:manage`.
 */
export function deriveUserLifecycleUiPermissions(
  realCanSimulate: boolean,
  syntheticActor: AdminSimulationActor | null
): UserLifecycleSimulationUiState {
  const actorCanManage =
    syntheticActor !== null &&
    syntheticActor.is_active === true &&
    Array.isArray(syntheticActor.permissions) &&
    syntheticActor.permissions.includes(CAPABILITY_PERMISSIONS.adminUserManage);

  const canExecuteMutations = realCanSimulate && actorCanManage;
  return {
    canExecuteMutations,
    isSyntheticActorDemoted: realCanSimulate && !actorCanManage,
    canResetSimulation: realCanSimulate,
    syntheticActorRoleCode: syntheticActor ? syntheticActor.role_code : null,
  };
}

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
    message: "Yêu cầu mô phỏng đã bị hủy.",
    isAborted: true,
    isTransient: false,
  });
}

function makeResetCancelledError(): ApiClientError {
  return new ApiClientError({
    status: 0,
    code: "ABORTED",
    message:
      "Thao tác mô phỏng đã bị hủy vì trạng thái mô phỏng vừa được khôi phục về ban đầu.",
    isAborted: true,
    isTransient: false,
  });
}

function hasUserManagePermission(actor: AdminSimulationActor | null): boolean {
  if (!actor || actor.is_active !== true || !Array.isArray(actor.permissions)) {
    return false;
  }
  return actor.permissions.includes(CAPABILITY_PERMISSIONS.adminUserManage);
}

function assertActorAuthorized(
  actor: AdminSimulationActor | null,
  liveUsers: readonly AdminUserRecord[]
): AdminSimulationActor {
  // 1. Actor must be non-null.
  if (!actor) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      "Không có tác nhân mô phỏng hợp lệ được phép thực hiện thao tác này (thiếu quyền `iam:user:manage` hoặc tác nhân không hoạt động)."
    );
  }

  // 2. Enforce designated fixed synthetic actor identity (#1 only; never permit backup ADMIN #2 or arbitrary IDs).
  if (actor.id !== SIMULATION_ACTOR_ID) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      `Chỉ tác nhân mô phỏng cố định (#${SIMULATION_ACTOR_ID}) mới được phép thực hiện thao tác ghi trong trình mô phỏng.`
    );
  }

  // 3. Supplied actor snapshot must be active and hold `iam:user:manage` (zero role-name bypass).
  if (actor.is_active !== true) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      "Tác nhân mô phỏng hiện đang ngừng kích hoạt và không được phép thực hiện thao tác ghi."
    );
  }
  if (!hasUserManagePermission(actor)) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      "Tác nhân mô phỏng hiện tại không có quyền `iam:user:manage` để thực hiện thao tác này."
    );
  }

  // 4. Resolve live synthetic fixture strictly by fixed `SIMULATION_ACTOR_ID` (zero fallback / always fail closed).
  const liveFixture = liveUsers.find((u) => u.id === SIMULATION_ACTOR_ID);
  if (!liveFixture) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      `Không tìm thấy bản ghi tác nhân mô phỏng cố định (#${SIMULATION_ACTOR_ID}) trong trạng thái mô phỏng — từ chối theo nguyên tắc fail-closed.`
    );
  }

  // 5. Live fixture must be active.
  if (!liveFixture.is_active) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      `Tác nhân mô phỏng cố định (#${SIMULATION_ACTOR_ID}) hiện đã ngừng kích hoạt trong trạng thái mô phỏng.`
    );
  }

  // 6. Supplied actor email must match current live fixture email (reject stale/mismatched snapshot).
  if (actor.email.trim().toLowerCase() !== liveFixture.email.trim().toLowerCase()) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      `Email tác nhân mô phỏng không khớp trạng thái hiện hành của tác nhân cố định (#${SIMULATION_ACTOR_ID}) — từ chối bản chụp cũ.`
    );
  }

  // 7. Live fixture must currently hold `iam:user:manage` (blocks stale ADMIN snapshot after self-demotion).
  if (!liveFixture.permissions.includes(CAPABILITY_PERMISSIONS.adminUserManage)) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      `Tác nhân mô phỏng cố định (${liveFixture.role_code}) không còn quyền \`iam:user:manage\` sau khi thay đổi vai trò.`
    );
  }

  // 8. Return a fresh frozen snapshot derived exclusively from the verified live fixture.
  return Object.freeze({
    id: liveFixture.id,
    email: liveFixture.email,
    role_code: liveFixture.role_code,
    permissions: Object.freeze([...liveFixture.permissions]),
    is_active: liveFixture.is_active,
  });
}

export function isSameActorIdentity(
  target: Pick<AdminUserRecord, "id" | "email">,
  actor: Pick<AdminSimulationActor, "id" | "email"> | null
): boolean {
  if (!actor) return false;
  if (target.id === actor.id) return true;
  return target.email.trim().toLowerCase() === actor.email.trim().toLowerCase();
}

export function evaluateRoleChangeRisk(
  target: Pick<AdminUserRecord, "id" | "email" | "role_code">,
  nextRoleCode: UserRole,
  actor: Pick<AdminSimulationActor, "id" | "email"> | null
): RoleChangeRiskAssessment {
  const isSameRole = target.role_code === nextRoleCode;
  const isSelfChange = isSameActorIdentity(target, actor);
  const isDemotionFromAdmin = target.role_code === "ADMIN" && nextRoleCode !== "ADMIN";
  const isSelfDemotion = isSelfChange && isDemotionFromAdmin;
  const isEscalationToAdmin = target.role_code !== "ADMIN" && nextRoleCode === "ADMIN";
  return {
    isSameRole,
    isSelfChange,
    isSelfDemotion,
    isEscalationToAdmin,
    isDemotionFromAdmin,
  };
}

function validateSyntheticFullName(rawFullName: string): string | null {
  const trimmed = rawFullName.trim();
  if (trimmed.length < FULL_NAME_MIN_LENGTH || trimmed.length > FULL_NAME_MAX_LENGTH) {
    return `Họ và tên phải có từ ${FULL_NAME_MIN_LENGTH} đến ${FULL_NAME_MAX_LENGTH} ký tự khác khoảng trắng.`;
  }
  const matchedPrefix = SYNTHETIC_FULL_NAME_PREFIXES.find((prefix) => trimmed.startsWith(prefix));
  if (!matchedPrefix) {
    return "Chế độ mô phỏng yêu cầu họ tên bắt đầu bằng tiền tố 'Synthetic ' hoặc 'Demo ' (VD: Synthetic Staff Member). Không nhập tên cá nhân thật.";
  }
  const remainder = trimmed.slice(matchedPrefix.length).trim();
  if (remainder.length < FULL_NAME_MIN_LENGTH) {
    return `Họ và tên cần có ít nhất ${FULL_NAME_MIN_LENGTH} ký tự mô tả sau tiền tố '${matchedPrefix.trim()}'.`;
  }
  return null;
}

function validateSyntheticPhone(rawPhone: string): string | null {
  const trimmed = rawPhone.trim();
  if (trimmed.length === 0) {
    return null;
  }
  if (trimmed.length > PHONE_MAX_LENGTH || !SYNTHETIC_PHONE_PATTERN.test(trimmed)) {
    return "Chế độ mô phỏng chỉ chấp nhận số điện thoại giả lập theo mẫu +84-000-000-XXX (VD: +84-000-000-123) hoặc để trống. Không nhập số điện thoại thật.";
  }
  return null;
}

export function validateCreateUserForm(
  input: CreateUserFormInput
): ValidationOutcome<AdminUserCreatePayload> {
  const fieldErrors: ValidationFieldError[] = [];

  const email = input.email.trim().toLowerCase();
  if (email.length < EMAIL_MIN_LENGTH || email.length > EMAIL_MAX_LENGTH) {
    fieldErrors.push(
      makeFieldError("email", `Email phải từ ${EMAIL_MIN_LENGTH} đến ${EMAIL_MAX_LENGTH} ký tự.`)
    );
  } else if (!EMAIL_SYNTAX_PATTERN.test(email)) {
    fieldErrors.push(
      makeFieldError("email", "Định dạng email không hợp lệ (VD: staff.demo@mip-sim.example.invalid).")
    );
  } else if (!SYNTHETIC_EMAIL_PATTERN.test(email)) {
    fieldErrors.push(
      makeFieldError(
        "email",
        "Chế độ mô phỏng chỉ chấp nhận email có tên miền kết thúc bằng .example.invalid (VD: staff.demo@mip-sim.example.invalid). Không nhập email thật."
      )
    );
  }

  const fullName = input.fullName.trim();
  const fullNameErr = validateSyntheticFullName(fullName);
  if (fullNameErr) {
    fieldErrors.push(makeFieldError("full_name", fullNameErr));
  }

  // Never include raw password characters in any validation error message.
  if (
    input.password.length < PASSWORD_MIN_LENGTH ||
    input.password.length > PASSWORD_MAX_LENGTH
  ) {
    fieldErrors.push(
      makeFieldError(
        "password",
        `Mật khẩu phải có độ dài từ ${PASSWORD_MIN_LENGTH} đến ${PASSWORD_MAX_LENGTH} ký tự.`
      )
    );
  }
  if (input.password !== input.confirmPassword) {
    fieldErrors.push(
      makeFieldError("confirm_password", "Xác nhận mật khẩu không khớp với mật khẩu đã nhập.")
    );
  }

  const phoneTrimmed = input.phone.trim();
  const phoneErr = validateSyntheticPhone(phoneTrimmed);
  if (phoneErr) {
    fieldErrors.push(makeFieldError("phone", phoneErr));
  }

  if (!isCanonicalRole(input.roleCode)) {
    fieldErrors.push(
      makeFieldError(
        "role_code",
        "Vai trò phải thuộc 4 vai trò chuẩn (ADMIN, SALES_MANAGER, SALES_STAFF, MARKETING_ANALYST)."
      )
    );
  }

  if (fieldErrors.length > 0 || !isCanonicalRole(input.roleCode)) {
    return {
      ok: false,
      value: null,
      message: fieldErrors[0]?.message ?? "Dữ liệu tạo tài khoản mô phỏng không hợp lệ.",
      fieldErrors,
    };
  }

  return {
    ok: true,
    value: {
      email,
      password: input.password,
      full_name: fullName,
      phone: phoneTrimmed.length > 0 ? phoneTrimmed : null,
      role_code: input.roleCode,
      is_active: input.isActive,
    },
    message: null,
    fieldErrors: [],
  };
}

export function buildUpdateUserDirtyPayload(
  current: Pick<AdminUserRecord, "full_name" | "phone">,
  draft: UpdateUserFormInput
): DirtyUpdateOutcome {
  const fieldErrors: ValidationFieldError[] = [];
  const trimmedFullName = draft.fullName.trim();
  const trimmedPhone = draft.phone.trim();
  const normalizedPhone: string | null = trimmedPhone.length > 0 ? trimmedPhone : null;

  const fullNameErr = validateSyntheticFullName(trimmedFullName);
  if (fullNameErr) {
    fieldErrors.push(makeFieldError("full_name", fullNameErr));
  }

  const phoneErr = validateSyntheticPhone(trimmedPhone);
  if (phoneErr) {
    fieldErrors.push(makeFieldError("phone", phoneErr));
  }

  if (fieldErrors.length > 0) {
    return {
      ok: false,
      hasChanges: false,
      payload: {},
      message: fieldErrors[0].message,
      fieldErrors,
    };
  }

  const nextPayload: { full_name?: string; phone?: string | null } = {};
  if (trimmedFullName !== current.full_name) {
    nextPayload.full_name = trimmedFullName;
  }
  if (normalizedPhone !== (current.phone ?? null)) {
    nextPayload.phone = normalizedPhone;
  }

  const hasChanges = Object.keys(nextPayload).length > 0;
  return {
    ok: true,
    hasChanges,
    payload: nextPayload,
    message: null,
    fieldErrors: [],
  };
}

export function validatePasswordResetForm(
  newPassword: string,
  confirmPassword: string
): ValidationOutcome<AdminPasswordResetPayload> {
  const fieldErrors: ValidationFieldError[] = [];

  if (
    newPassword.length < PASSWORD_MIN_LENGTH ||
    newPassword.length > PASSWORD_MAX_LENGTH
  ) {
    fieldErrors.push(
      makeFieldError(
        "new_password",
        `Mật khẩu mới phải có độ dài từ ${PASSWORD_MIN_LENGTH} đến ${PASSWORD_MAX_LENGTH} ký tự.`
      )
    );
  }

  if (confirmPassword.length === 0) {
    fieldErrors.push(
      makeFieldError("confirm_password", "Vui lòng nhập lại mật khẩu mới để xác nhận.")
    );
  } else if (newPassword !== confirmPassword) {
    fieldErrors.push(
      makeFieldError("confirm_password", "Mật khẩu xác nhận không khớp với mật khẩu mới.")
    );
  }

  if (fieldErrors.length > 0) {
    return {
      ok: false,
      value: null,
      message: fieldErrors[0].message,
      fieldErrors,
    };
  }

  return {
    ok: true,
    value: { new_password: newPassword },
    message: null,
    fieldErrors: [],
  };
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

const CREATE_USER_ALLOWED_KEYS: ReadonlySet<string> = new Set([
  "email",
  "password",
  "full_name",
  "phone",
  "role_code",
  "is_active",
]);
const UPDATE_USER_ALLOWED_KEYS: ReadonlySet<string> = new Set(["full_name", "phone"]);
const CHANGE_USER_ROLE_ALLOWED_KEYS: ReadonlySet<string> = new Set(["role_code"]);
const RESET_PASSWORD_ALLOWED_KEYS: ReadonlySet<string> = new Set(["new_password"]);

/**
 * Enforces Pydantic `ConfigDict(extra="forbid")` (`backend/app/schemas/iam.py:112-146`)
 * before any mutation state change (F-06 Remediation).
 */
function assertAllowedPayloadKeys(
  rawPayload: unknown,
  allowedKeys: ReadonlySet<string>,
  schemaLabel: string
): void {
  if (!rawPayload || typeof rawPayload !== "object" || Array.isArray(rawPayload)) {
    throw makeSimError(
      422,
      "VALIDATION_ERROR",
      `Payload cho ${schemaLabel} phải là đối tượng JSON hợp lệ.`
    );
  }
  const extraKeys = Object.keys(rawPayload as Record<string, unknown>).filter(
    (k) => !allowedKeys.has(k)
  );
  if (extraKeys.length > 0) {
    throw makeSimError(
      422,
      "VALIDATION_ERROR",
      `Hợp đồng ${schemaLabel} (extra='forbid') không chấp nhận trường lạ: ${extraKeys.join(", ")}.`,
      extraKeys.map((k) =>
        makeFieldError(k, `Trường '${k}' không thuộc hợp đồng ${schemaLabel}.`)
      )
    );
  }
}

export interface UserProfileCascadeFields {
  readonly full_name?: string;
  readonly phone?: string | null;
}

export type UserProfileCascadeListener = (
  userId: number,
  fields: UserProfileCascadeFields
) => void;

export interface AdminUserLifecycleSimulatorOptions {
  readonly initialUsers?: readonly AdminUserRecord[];
  readonly roleStore?: AdminSimulationRoleStore;
  readonly simulatedLatencyMs?: number;
  /** Optional internal test seam for deterministic async barrier testing of mutations. */
  readonly waitForMutationLatency?: (ms: number) => Promise<void>;
}

export interface AdminUserLifecycleSimulator {
  readonly roleStore: AdminSimulationRoleStore;
  listUsers: (
    params?: AdminUsersQueryParams,
    signal?: AbortSignal
  ) => Promise<AdminUsersListResponse>;
  getUserDetail: (userId: number, signal?: AbortSignal) => Promise<AdminUserDetailResponse>;
  createUser: (
    payload: AdminUserCreatePayload,
    actor: AdminSimulationActor | null
  ) => Promise<AdminUserSimulationMutationResponse>;
  updateUser: (
    userId: number,
    payload: AdminUserUpdatePayload,
    actor: AdminSimulationActor | null
  ) => Promise<AdminUserSimulationMutationResponse>;
  changeUserRole: (
    userId: number,
    payload: AdminUserRoleChangePayload,
    actor: AdminSimulationActor | null
  ) => Promise<AdminUserSimulationMutationResponse>;
  activateUser: (
    userId: number,
    actor: AdminSimulationActor | null
  ) => Promise<AdminUserSimulationMutationResponse>;
  deactivateUser: (
    userId: number,
    actor: AdminSimulationActor | null
  ) => Promise<AdminUserSimulationMutationResponse>;
  unlockUser: (
    userId: number,
    actor: AdminSimulationActor | null
  ) => Promise<AdminUserSimulationMutationResponse>;
  resetUserPassword: (
    userId: number,
    payload: AdminPasswordResetPayload,
    actor: AdminSimulationActor | null
  ) => Promise<AdminPasswordResetSimulationResponse>;
  invalidatePendingMutations: () => void;
  resetSimulationState: () => void;
  getCurrentSimulationActor: (canSimulateUserLifecycle: boolean) => AdminSimulationActor | null;
  syncLinkedEmployee: (
    userId: number,
    employeeId: number | null,
    employeeCode: string | null
  ) => void;
  onUserProfileUpdated: (listener: UserProfileCascadeListener) => () => void;
  getSnapshot: () => readonly AdminUserRecord[];
}

export function createAdminUserLifecycleSimulator(
  options: AdminUserLifecycleSimulatorOptions = {}
): AdminUserLifecycleSimulator {
  const roleStore = options.roleStore ?? createAdminSimulationRoleStore();
  const hasCustomInitialUsers = Boolean(options.initialUsers);
  const seedUsers = options.initialUsers
    ? options.initialUsers.map(cloneAdminUserRecord)
    : createInitialSyntheticAdminUsers();
  const latencyMs =
    typeof options.simulatedLatencyMs === "number" && options.simulatedLatencyMs >= 0
      ? options.simulatedLatencyMs
      : 0;
  const waitForMutation = options.waitForMutationLatency ?? waitAbortable;

  let users: AdminUserRecord[] = seedUsers.map((u) =>
    hasCustomInitialUsers
      ? cloneAdminUserRecord(u)
      : {
          ...cloneAdminUserRecord(u),
          permissions: [...roleStore.getPermissionsForRole(u.role_code)],
        }
  );
  let nextId = users.reduce((max, u) => Math.max(max, u.id), 0) + 1;
  let simulationGeneration = 0;
  const inFlightLocks = new Map<string, symbol>();
  const profileCascadeListeners = new Set<UserProfileCascadeListener>();

  // F-02 Single Source of Truth: propagate live Role-Permission updates to all matching Users
  roleStore.subscribe((event) => {
    if (event.kind === "role_updated") {
      users = users.map((u) =>
        u.role_code === event.roleCode
          ? { ...u, permissions: [...event.permissions] }
          : u
      );
      return;
    }
    if (event.kind === "reset_all") {
      users = users.map((u) => ({
        ...u,
        permissions: [...roleStore.getPermissionsForRole(u.role_code)],
      }));
    }
  });

  function countActiveAdmins(excludeUserId?: number): number {
    return users.filter(
      (u) => u.role_code === "ADMIN" && u.is_active && u.id !== excludeUserId
    ).length;
  }

  function findUserIndex(userId: number): number {
    if (!Number.isInteger(userId) || userId <= 0) {
      throw makeSimError(422, "VALIDATION_ERROR", "Mã tài khoản (user_id) phải là số nguyên dương.");
    }
    const idx = users.findIndex((u) => u.id === userId);
    if (idx === -1) {
      throw makeSimError(404, "NOT_FOUND", `Không tìm thấy tài khoản mô phỏng #${userId}.`);
    }
    return idx;
  }

  function assertGenerationCurrent(capturedGeneration: number): void {
    if (simulationGeneration !== capturedGeneration) {
      throw makeResetCancelledError();
    }
  }

  async function withSingleFlight<T>(lockKey: string, work: () => Promise<T>): Promise<T> {
    // Synchronous lock check prevents double-click duplicate simulation before any await yields.
    // Unique Symbol ownership prevents a stale pre-reset operation's finally from deleting a new post-reset lock.
    if (inFlightLocks.has(lockKey)) {
      throw makeSimError(
        409,
        "CONFLICT",
        "Thao tác mô phỏng đang được xử lý. Vui lòng chờ hoàn tất trước khi gửi lại."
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

  function nowIso(): string {
    return new Date().toISOString();
  }

  return {
    roleStore,

    async listUsers(params, signal) {
      await waitAbortable(latencyMs, signal);
      if (signal?.aborted) throw makeAbortError();

      const roleFilter = params?.role_code ? params.role_code.trim().toUpperCase() : "";
      const activeFilter = typeof params?.is_active === "boolean" ? params.is_active : null;
      const searchFilter = params?.search ? params.search.trim().toLowerCase() : "";

      const filtered = users
        .filter((u) => {
          if (roleFilter && u.role_code !== roleFilter) return false;
          if (activeFilter !== null && u.is_active !== activeFilter) return false;
          if (searchFilter) {
            const haystack = `${u.email} ${u.full_name}`.toLowerCase();
            if (!haystack.includes(searchFilter)) return false;
          }
          return true;
        })
        .sort((a, b) => a.id - b.id)
        .map(cloneAdminUserRecord);

      return { success: true, data: filtered };
    },

    async getUserDetail(userId, signal) {
      await waitAbortable(latencyMs, signal);
      if (signal?.aborted) throw makeAbortError();
      const idx = findUserIndex(userId);
      return { success: true, data: cloneAdminUserRecord(users[idx]) };
    },

    createUser(payload, actor) {
      return withSingleFlight("create-user", async () => {
        const capturedGeneration = simulationGeneration;
        // Pre-await authorization + extra="forbid" + input validation
        assertActorAuthorized(actor, users);
        assertAllowedPayloadKeys(payload, CREATE_USER_ALLOWED_KEYS, "AdminUserCreateRequest");

        const validation = validateCreateUserForm({
          email: payload.email,
          password: payload.password,
          confirmPassword: payload.password,
          fullName: payload.full_name,
          phone: payload.phone ?? "",
          roleCode: payload.role_code,
          isActive: payload.is_active,
        });
        if (!validation.ok || !validation.value) {
          throw makeSimError(
            422,
            "VALIDATION_ERROR",
            validation.message ?? "Dữ liệu tạo tài khoản không hợp lệ.",
            validation.fieldErrors
          );
        }

        await waitForMutation(latencyMs);

        // Post-await reset invalidation check BEFORE actor re-authorization
        assertGenerationCurrent(capturedGeneration);
        // Post-await TOCTOU re-verification (F-01)
        assertActorAuthorized(actor, users);

        const clean = validation.value;
        const dupEmail = users.some(
          (u) => u.email.toLowerCase() === clean.email.toLowerCase()
        );
        if (dupEmail) {
          throw makeSimError(
            409,
            "CONFLICT",
            "Email đã tồn tại trong danh sách mô phỏng (mô phỏng HTTP 409 Conflict).",
            [makeFieldError("email", "Email này đã được sử dụng trong phiên mô phỏng.")]
          );
        }

        const roleMeta = CANONICAL_ROLE_CATALOG_SIM[clean.role_code];
        const liveRolePerms = roleStore.getPermissionsForRole(clean.role_code);
        const ts = nowIso();
        // Password is validated and immediately discarded — never stored or returned.
        // Employee profile linkage is strictly deferred to (always null here).
        const created: AdminUserRecord = {
          id: nextId,
          email: clean.email,
          full_name: clean.full_name,
          phone: clean.phone,
          role_id: roleMeta.id,
          role_code: roleMeta.code,
          role_name: roleMeta.display_name,
          is_active: clean.is_active,
          is_locked: false,
          failed_login_attempts: 0,
          locked_until: null,
          last_login_at: null,
          employee_id: null,
          employee_code: null,
          permissions: [...liveRolePerms],
          created_at: ts,
          updated_at: ts,
        };
        nextId += 1;
        users = [...users, created];

        return {
          success: true,
          simulated: true,
          audit_action: "USER_CREATED",
          message: `[Mô phỏng] Đã tạo tài khoản giả lập #${created.id} (${created.email}) trong bộ nhớ cục bộ — chưa lưu lên máy chủ.`,
          data: cloneAdminUserRecord(created),
          warnings: [],
        };
      });
    },

    updateUser(userId, payload, actor) {
      return withSingleFlight(`update-user:${userId}`, async () => {
        const capturedGeneration = simulationGeneration;
        // Pre-await authorization + extra="forbid" + target check
        assertActorAuthorized(actor, users);
        assertAllowedPayloadKeys(payload, UPDATE_USER_ALLOWED_KEYS, "AdminUserUpdateRequest");
        findUserIndex(userId);

        await waitForMutation(latencyMs);

        // Post-await reset invalidation check BEFORE actor re-authorization
        assertGenerationCurrent(capturedGeneration);
        // Post-await TOCTOU re-verification (F-01)
        assertActorAuthorized(actor, users);

        const idx = findUserIndex(userId);
        const current = users[idx];
        const fieldErrors: ValidationFieldError[] = [];

        let nextFullName = current.full_name;
        let nextPhone = current.phone;
        const changedFields: string[] = [];
        const cascadeFields: { full_name?: string; phone?: string | null } = {};

        if (payload.full_name !== undefined) {
          if (typeof payload.full_name !== "string") {
            fieldErrors.push(makeFieldError("full_name", "Họ và tên phải là chuỗi ký tự hợp lệ."));
          } else {
            const trimmed = payload.full_name.trim();
            const fullNameErr = validateSyntheticFullName(trimmed);
            if (fullNameErr) {
              fieldErrors.push(makeFieldError("full_name", fullNameErr));
            } else if (trimmed !== current.full_name) {
              nextFullName = trimmed;
              changedFields.push("full_name");
              cascadeFields.full_name = trimmed;
            }
          }
        }

        if (payload.phone !== undefined) {
          if (payload.phone === null) {
            if (current.phone !== null) {
              nextPhone = null;
              changedFields.push("phone");
              cascadeFields.phone = null;
            }
          } else if (typeof payload.phone !== "string") {
            fieldErrors.push(makeFieldError("phone", "Số điện thoại phải là chuỗi ký tự hoặc null."));
          } else {
            const trimmedPhone = payload.phone.trim();
            const phoneErr = validateSyntheticPhone(trimmedPhone);
            if (phoneErr) {
              fieldErrors.push(makeFieldError("phone", phoneErr));
            } else {
              const normalized = trimmedPhone.length > 0 ? trimmedPhone : null;
              if (normalized !== current.phone) {
                nextPhone = normalized;
                changedFields.push("phone");
                cascadeFields.phone = normalized;
              }
            }
          }
        }

        if (fieldErrors.length > 0) {
          throw makeSimError(422, "VALIDATION_ERROR", fieldErrors[0].message, fieldErrors);
        }

        if (changedFields.length === 0) {
          return {
            success: true,
            simulated: true,
            audit_action: "USER_UPDATED",
            message: `[Mô phỏng] Không có trường nào thay đổi cho tài khoản #${current.id}.`,
            data: cloneAdminUserRecord(current),
            warnings: [],
          };
        }

        const updated: AdminUserRecord = {
          ...current,
          full_name: nextFullName,
          phone: nextPhone,
          updated_at: nowIso(),
        };
        users = users.map((u, i) => (i === idx ? updated : u));

        // F-04 Cascade full_name and/or phone to linked Employee per `backend/app/services/admin_service.py:274-282`
        for (const listener of profileCascadeListeners) {
          listener(updated.id, cascadeFields);
        }

        return {
          success: true,
          simulated: true,
          audit_action: "USER_UPDATED",
          message: `[Mô phỏng] Đã cập nhật ${changedFields.join(", ")} cho tài khoản #${updated.id} trong bộ nhớ cục bộ — chưa lưu lên máy chủ.`,
          data: cloneAdminUserRecord(updated),
          warnings: [],
        };
      });
    },

    changeUserRole(userId, payload, actor) {
      return withSingleFlight(`change-role:${userId}`, async () => {
        const capturedGeneration = simulationGeneration;
        // Pre-await authorization + extra="forbid" + payload validation
        assertActorAuthorized(actor, users);
        assertAllowedPayloadKeys(payload, CHANGE_USER_ROLE_ALLOWED_KEYS, "AdminUserRoleChangeRequest");
        if (!isCanonicalRole(payload.role_code)) {
          throw makeSimError(
            422,
            "VALIDATION_ERROR",
            "Vai trò mục tiêu không thuộc 4 vai trò chuẩn của hệ thống.",
            [makeFieldError("role_code", "Mã vai trò không hợp lệ.")]
          );
        }
        findUserIndex(userId);

        await waitForMutation(latencyMs);

        // Post-await reset invalidation check BEFORE actor re-authorization
        assertGenerationCurrent(capturedGeneration);
        // Post-await TOCTOU re-verification (F-01)
        const verifiedActor = assertActorAuthorized(actor, users);

        const idx = findUserIndex(userId);
        const current = users[idx];

        if (current.role_code === payload.role_code) {
          throw makeSimError(
            409,
            "CONFLICT",
            `Tài khoản #${current.id} hiện đã thuộc vai trò ${payload.role_code}.`
          );
        }

        if (current.role_code === "ADMIN" && payload.role_code !== "ADMIN") {
          if (countActiveAdmins(current.id) === 0) {
            throw makeSimError(
              409,
              "CONFLICT",
              "Không thể hạ quyền tài khoản ADMIN hoạt động cuối cùng trong hệ thống mô phỏng."
            );
          }
        }

        const risk = evaluateRoleChangeRisk(current, payload.role_code, verifiedActor);
        const nextRole = CANONICAL_ROLE_CATALOG_SIM[payload.role_code];
        const liveNextRolePerms = roleStore.getPermissionsForRole(payload.role_code);
        const warnings: string[] = [];
        if (risk.isSelfDemotion) {
          warnings.push(
            "Cảnh báo rủi ro cao: Bạn vừa mô phỏng hạ quyền chính tài khoản ADMIN hiện tại. Trong hệ thống thực tế, bạn sẽ mất quyền quản trị ngay ở yêu cầu tiếp theo."
          );
        }

        const updated: AdminUserRecord = {
          ...current,
          role_id: nextRole.id,
          role_code: nextRole.code,
          role_name: nextRole.display_name,
          permissions: [...liveNextRolePerms],
          updated_at: nowIso(),
        };
        users = users.map((u, i) => (i === idx ? updated : u));

        return {
          success: true,
          simulated: true,
          audit_action: "USER_ROLE_CHANGED",
          message: `[Mô phỏng] Đã đổi vai trò tài khoản #${updated.id} từ ${current.role_code} → ${updated.role_code} trong bộ nhớ cục bộ — chưa lưu lên máy chủ.`,
          data: cloneAdminUserRecord(updated),
          warnings,
        };
      });
    },

    activateUser(userId, actor) {
      return withSingleFlight(`activate:${userId}`, async () => {
        const capturedGeneration = simulationGeneration;
        assertActorAuthorized(actor, users);
        findUserIndex(userId);
        await waitForMutation(latencyMs);

        // Post-await reset invalidation check BEFORE actor re-authorization
        assertGenerationCurrent(capturedGeneration);
        // Post-await TOCTOU re-verification (F-01)
        assertActorAuthorized(actor, users);

        const idx = findUserIndex(userId);
        const current = users[idx];
        if (current.is_active) {
          throw makeSimError(409, "CONFLICT", "Tài khoản hiện đã ở trạng thái kích hoạt.");
        }

        const updated: AdminUserRecord = {
          ...current,
          is_active: true,
          is_locked: false,
          failed_login_attempts: 0,
          locked_until: null,
          updated_at: nowIso(),
        };
        users = users.map((u, i) => (i === idx ? updated : u));

        return {
          success: true,
          simulated: true,
          audit_action: "USER_ACTIVATED",
          message: `[Mô phỏng] Đã kích hoạt lại tài khoản #${updated.id} và xóa trạng thái khóa mô phỏng — chưa lưu lên máy chủ.`,
          data: cloneAdminUserRecord(updated),
          warnings: [],
        };
      });
    },

    deactivateUser(userId, actor) {
      return withSingleFlight(`deactivate:${userId}`, async () => {
        const capturedGeneration = simulationGeneration;
        assertActorAuthorized(actor, users);
        findUserIndex(userId);
        await waitForMutation(latencyMs);

        // Post-await reset invalidation check BEFORE actor re-authorization
        assertGenerationCurrent(capturedGeneration);
        // Post-await TOCTOU re-verification (F-01)
        const verifiedActor = assertActorAuthorized(actor, users);

        const idx = findUserIndex(userId);
        const current = users[idx];
        if (isSameActorIdentity(current, verifiedActor)) {
          throw makeSimError(
            409,
            "CONFLICT",
            "Quản trị viên không thể tự vô hiệu hóa chính tài khoản của mình."
          );
        }
        if (!current.is_active) {
          throw makeSimError(409, "CONFLICT", "Tài khoản hiện đã ở trạng thái ngừng kích hoạt.");
        }
        if (current.role_code === "ADMIN" && countActiveAdmins(current.id) === 0) {
          throw makeSimError(
            409,
            "CONFLICT",
            "Không thể vô hiệu hóa tài khoản ADMIN hoạt động cuối cùng trong hệ thống mô phỏng."
          );
        }

        // Preserves linked employee_id / employee_code untouched (does NOT imply Employee profile change).
        const updated: AdminUserRecord = {
          ...current,
          is_active: false,
          updated_at: nowIso(),
        };
        users = users.map((u, i) => (i === idx ? updated : u));

        return {
          success: true,
          simulated: true,
          audit_action: "USER_DEACTIVATED",
          message: `[Mô phỏng] Đã vô hiệu hóa tài khoản #${updated.id} trong bộ nhớ cục bộ (không thu hồi phiên thực tế và không thay đổi hồ sơ Employee).`,
          data: cloneAdminUserRecord(updated),
          warnings: [
            "Trong hệ thống thực tế, thao tác này sẽ thu hồi toàn bộ phiên đăng nhập của người dùng nhưng không tự động đổi trạng thái hồ sơ Employee.",
          ],
        };
      });
    },

    unlockUser(userId, actor) {
      return withSingleFlight(`unlock:${userId}`, async () => {
        const capturedGeneration = simulationGeneration;
        assertActorAuthorized(actor, users);
        findUserIndex(userId);
        await waitForMutation(latencyMs);

        // Post-await reset invalidation check BEFORE actor re-authorization
        assertGenerationCurrent(capturedGeneration);
        // Post-await TOCTOU re-verification (F-01)
        assertActorAuthorized(actor, users);

        const idx = findUserIndex(userId);
        const current = users[idx];
        if (!current.is_locked && current.failed_login_attempts === 0) {
          throw makeSimError(409, "CONFLICT", "Tài khoản hiện không bị khóa hoặc không có lần đăng nhập sai.");
        }

        const updated: AdminUserRecord = {
          ...current,
          is_locked: false,
          failed_login_attempts: 0,
          locked_until: null,
          updated_at: nowIso(),
        };
        users = users.map((u, i) => (i === idx ? updated : u));

        return {
          success: true,
          simulated: true,
          audit_action: "ACCOUNT_UNLOCKED",
          message: `[Mô phỏng] Đã mở khóa tài khoản #${updated.id} và đặt lại số lần đăng nhập sai về 0 trong bộ nhớ cục bộ.`,
          data: cloneAdminUserRecord(updated),
          warnings: [],
        };
      });
    },

    resetUserPassword(userId, payload, actor) {
      return withSingleFlight(`reset-password:${userId}`, async () => {
        const capturedGeneration = simulationGeneration;
        // Pre-await authorization + extra="forbid" + password validation
        assertActorAuthorized(actor, users);
        assertAllowedPayloadKeys(payload, RESET_PASSWORD_ALLOWED_KEYS, "AdminPasswordResetRequest");
        findUserIndex(userId);

        const validation = validatePasswordResetForm(payload.new_password, payload.new_password);
        if (!validation.ok) {
          throw makeSimError(
            422,
            "VALIDATION_ERROR",
            validation.message ?? "Mật khẩu mới không hợp lệ.",
            validation.fieldErrors
          );
        }

        await waitForMutation(latencyMs);

        // Post-await reset invalidation check BEFORE actor re-authorization
        assertGenerationCurrent(capturedGeneration);
        // Post-await TOCTOU re-verification (F-01)
        const verifiedActor = assertActorAuthorized(actor, users);

        const idx = findUserIndex(userId);
        const current = users[idx];

        // Password is never persisted or returned anywhere.
        const updated: AdminUserRecord = {
          ...current,
          is_locked: false,
          failed_login_attempts: 0,
          locked_until: null,
          updated_at: nowIso(),
        };
        users = users.map((u, i) => (i === idx ? updated : u));

        const warnings: string[] = [
          "Trong hệ thống Backend thực tế, thao tác đặt lại mật khẩu sẽ thu hồi toàn bộ phiên đăng nhập đang hoạt động (would_revoke_sessions = true). Trình mô phỏng ngoại tuyến không lưu mật khẩu và không thu hồi bất kỳ phiên thực tế nào.",
        ];
        if (isSameActorIdentity(current, verifiedActor)) {
          warnings.push(
            "Lưu ý tác nhân mô phỏng: Tài khoản mục tiêu trùng với tác nhân mô phỏng hiện tại. Trong hệ thống thực tế, tự đặt lại mật khẩu sẽ chấm dứt ngay phiên đăng nhập hiện tại."
          );
        }

        return {
          success: true,
          simulated: true,
          audit_action: "PASSWORD_RESET",
          user_id: updated.id,
          message: `[Mô phỏng] Đã giả lập đặt lại mật khẩu cho tài khoản #${updated.id} và xóa trạng thái khóa cục bộ — trình mô phỏng không lưu mật khẩu thực và không thu hồi phiên thực tế (Backend thực tế sẽ thu hồi các phiên đang hoạt động).`,
          would_revoke_sessions: true,
          warnings,
        };
      });
    },

    invalidatePendingMutations() {
      simulationGeneration += 1;
      inFlightLocks.clear();
    },

    resetSimulationState() {
      simulationGeneration += 1;
      inFlightLocks.clear();
      users = seedUsers.map((u) =>
        hasCustomInitialUsers
          ? cloneAdminUserRecord(u)
          : {
              ...cloneAdminUserRecord(u),
              permissions: [...roleStore.getPermissionsForRole(u.role_code)],
            }
      );
      nextId = users.reduce((max, u) => Math.max(max, u.id), 0) + 1;
    },

    getCurrentSimulationActor(canSimulateUserLifecycle) {
      return resolveSimulationActorForCapability(canSimulateUserLifecycle, users);
    },

    syncLinkedEmployee(userId, employeeId, employeeCode) {
      const idx = users.findIndex((u) => u.id === userId);
      if (idx === -1) return;
      const current = users[idx];
      const updated: AdminUserRecord = {
        ...current,
        employee_id: employeeId,
        employee_code: employeeCode,
        updated_at: nowIso(),
      };
      users = users.map((u, i) => (i === idx ? updated : u));
    },

    onUserProfileUpdated(listener) {
      profileCascadeListeners.add(listener);
      return () => {
        profileCascadeListeners.delete(listener);
      };
    },

    getSnapshot() {
      return users.map(cloneAdminUserRecord);
    },
  };
}

/** Session-local in-memory simulator instance used by AdminUsersPage (zero persistence). */
export const adminUserLifecycleSimulation = createAdminUserLifecycleSimulator({
  roleStore: adminSimulationRoleStore,
  simulatedLatencyMs: 0,
});
