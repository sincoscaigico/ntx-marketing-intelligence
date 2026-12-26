import { CAPABILITY_PERMISSIONS } from "../../../services/permissions";
import { ApiClientError, type ValidationFieldError } from "../../../types/api";
import type {
  AdminEmployeeCreatePayload,
  AdminEmployeeDetailResponse,
  AdminEmployeeRecord,
  AdminEmployeeSimulationMutationResponse,
  AdminEmployeesListResponse,
  AdminEmployeeUpdatePayload,
  AdminSimulationActor,
  AdminUserRecord,
} from "../../../types/admin";
import type { UserRole } from "../../../types/auth";
import {
  cloneAdminEmployeeRecord,
  createInitialSyntheticAdminEmployees,
} from "./adminEmployeeFixtures";
import {
  SIMULATION_ACTOR_ID,
  resolveSimulationActorForCapability,
} from "./adminUserFixtures";
import {
  adminUserLifecycleSimulation,
  type AdminUserLifecycleSimulator,
  type ValidationOutcome,
} from "./adminUserLifecycleSimulation";

/**
 * Offline in-memory employee simulation service.
 *
 * Contract fidelity (`backend/app/schemas/iam.py:148-171`, `admin_service.py:523-634`):
 * - Implements ONLY Create Employee and Update Employee (no Employee deletion).
 * - Requires canonical `iam:employee:manage` permission via fail-closed fixed actor #1.
 * - Preserves `AdminEmployeeUpdateRequest` (`extra="forbid"`): `employee_code` & `user_id`
 *   are immutable on update; `updateEmployee` never overwrites linked User identity/role.
 * - Keeps 1-to-1 User <-> Employee linkage synchronized in-memory with `adminUserLifecycleSimulation`.
 * - Zero HTTP/network transport calls, zero persistent browser storage, zero real PII.
 */

const SYNTHETIC_EMPLOYEE_CODE_PATTERN = /^(?:SIM|DEMO)_EMP_[A-Z0-9_-]{1,20}$/;
const SYNTHETIC_PHONE_PATTERN = /^\+84-000-000-\d{3}$/;
const SYNTHETIC_FULL_NAME_PREFIXES: readonly string[] = ["Synthetic ", "Demo "];

const EMPLOYEE_CODE_MIN_LENGTH = 3;
const EMPLOYEE_CODE_MAX_LENGTH = 30;
const FULL_NAME_MIN_LENGTH = 2;
const FULL_NAME_MAX_LENGTH = 120;
const DEPARTMENT_MIN_LENGTH = 2;
const DEPARTMENT_MAX_LENGTH = 60;
const JOB_TITLE_MIN_LENGTH = 2;
const JOB_TITLE_MAX_LENGTH = 80;
const PHONE_MAX_LENGTH = 30;
const MAX_ACTIVE_LEADS_MIN = 1;
const MAX_ACTIVE_LEADS_MAX = 500;

export interface CreateEmployeeFormInput {
  readonly userId: string;
  readonly employeeCode: string;
  readonly fullName: string;
  readonly department: string;
  readonly jobTitle: string;
  readonly phone: string;
  readonly maxActiveLeads: string;
  readonly isAvailable: boolean;
}

export interface UpdateEmployeeFormInput {
  readonly fullName: string;
  readonly department: string;
  readonly jobTitle: string;
  readonly phone: string;
  readonly maxActiveLeads: string;
  readonly isAvailable: boolean;
  readonly isActive: boolean;
}

export interface DirtyEmployeeUpdateOutcome {
  readonly ok: boolean;
  readonly hasChanges: boolean;
  readonly payload: AdminEmployeeUpdatePayload;
  readonly message: string | null;
  readonly fieldErrors: readonly ValidationFieldError[];
}

export interface EmployeeManagementSimulationUiState {
  readonly canExecuteMutations: boolean;
  readonly isSyntheticActorUnauthorized: boolean;
  readonly canResetSimulation: boolean;
  readonly syntheticActorRoleCode: UserRole | null;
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
    message: "Yêu cầu mô phỏng hồ sơ nhân viên đã bị hủy.",
    isAborted: true,
    isTransient: false,
  });
}

function makeResetCancelledError(): ApiClientError {
  return new ApiClientError({
    status: 0,
    code: "ABORTED",
    message:
      "Thao tác mô phỏng hồ sơ nhân viên đã bị hủy vì trạng thái mô phỏng vừa được khôi phục về ban đầu.",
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

function validateSyntheticEmployeeCode(rawCode: string): string | null {
  const trimmed = rawCode.trim().toUpperCase();
  if (trimmed.length < EMPLOYEE_CODE_MIN_LENGTH || trimmed.length > EMPLOYEE_CODE_MAX_LENGTH) {
    return `Mã nhân viên phải có từ ${EMPLOYEE_CODE_MIN_LENGTH} đến ${EMPLOYEE_CODE_MAX_LENGTH} ký tự.`;
  }
  if (!SYNTHETIC_EMPLOYEE_CODE_PATTERN.test(trimmed)) {
    return "Chế độ mô phỏng chỉ chấp nhận mã nhân viên giả lập theo mẫu SIM_EMP_XXX hoặc DEMO_EMP_XXX (chỉ chữ hoa, số, '_' hoặc '-').";
  }
  return null;
}

/**
 * Pure uniqueness helper verifying case-insensitive employee-code uniqueness across the
 * in-memory directory (supports both Create and update-time uniqueness assertions).
 */
export function validateEmployeeCodeUniqueness(
  rawCode: string,
  employees: readonly AdminEmployeeRecord[],
  excludeEmployeeId?: number
): string | null {
  const normalized = rawCode.trim().toUpperCase();
  if (!normalized) return null;
  const dup = employees.find(
    (emp) =>
      emp.employee_code.trim().toUpperCase() === normalized &&
      (excludeEmployeeId === undefined || emp.id !== excludeEmployeeId)
  );
  if (dup) {
    return `Mã nhân viên '${normalized}' đã tồn tại (hồ sơ #${dup.id}).`;
  }
  return null;
}

function validateSyntheticFullNameOptional(rawName: string, required: boolean): string | null {
  const trimmed = rawName.trim();
  if (trimmed.length === 0) {
    return required ? "Họ và tên giả lập là trường bắt buộc." : null;
  }
  if (trimmed.length < FULL_NAME_MIN_LENGTH || trimmed.length > FULL_NAME_MAX_LENGTH) {
    return `Họ và tên phải có từ ${FULL_NAME_MIN_LENGTH} đến ${FULL_NAME_MAX_LENGTH} ký tự khác khoảng trắng.`;
  }
  const matchedPrefix = SYNTHETIC_FULL_NAME_PREFIXES.find((prefix) => trimmed.startsWith(prefix));
  if (!matchedPrefix) {
    return "Chế độ mô phỏng yêu cầu họ tên bắt đầu bằng 'Synthetic ' hoặc 'Demo '. Không nhập tên cá nhân thật.";
  }
  const remainder = trimmed.slice(matchedPrefix.length).trim();
  if (remainder.length < FULL_NAME_MIN_LENGTH) {
    return `Họ và tên cần có ít nhất ${FULL_NAME_MIN_LENGTH} ký tự mô tả sau tiền tố '${matchedPrefix.trim()}'.`;
  }
  return null;
}

function validateSyntheticPhoneOptional(rawPhone: string): string | null {
  const trimmed = rawPhone.trim();
  if (trimmed.length === 0) return null;
  if (trimmed.length > PHONE_MAX_LENGTH || !SYNTHETIC_PHONE_PATTERN.test(trimmed)) {
    return "Chế độ mô phỏng chỉ chấp nhận số điện thoại giả lập theo mẫu +84-000-000-XXX hoặc để trống. Không nhập số điện thoại thật.";
  }
  return null;
}

function validateDepartment(rawDept: string): string | null {
  const trimmed = rawDept.trim();
  if (trimmed.length < DEPARTMENT_MIN_LENGTH || trimmed.length > DEPARTMENT_MAX_LENGTH) {
    return `Phòng ban phải có từ ${DEPARTMENT_MIN_LENGTH} đến ${DEPARTMENT_MAX_LENGTH} ký tự khác khoảng trắng.`;
  }
  return null;
}

function validateJobTitle(rawTitle: string): string | null {
  const trimmed = rawTitle.trim();
  if (trimmed.length < JOB_TITLE_MIN_LENGTH || trimmed.length > JOB_TITLE_MAX_LENGTH) {
    return `Chức danh phải có từ ${JOB_TITLE_MIN_LENGTH} đến ${JOB_TITLE_MAX_LENGTH} ký tự khác khoảng trắng.`;
  }
  return null;
}

function parseMaxActiveLeads(rawValue: string): { readonly ok: boolean; readonly value: number | null; readonly error: string | null } {
  const trimmed = rawValue.trim();
  if (trimmed.length === 0 || !/^\d+$/.test(trimmed)) {
    return {
      ok: false,
      value: null,
      error: `Giới hạn Lead hoạt động phải là số nguyên từ ${MAX_ACTIVE_LEADS_MIN} đến ${MAX_ACTIVE_LEADS_MAX}.`,
    };
  }
  const num = Number(trimmed);
  if (!Number.isInteger(num) || num < MAX_ACTIVE_LEADS_MIN || num > MAX_ACTIVE_LEADS_MAX) {
    return {
      ok: false,
      value: null,
      error: `Giới hạn Lead hoạt động phải nằm trong khoảng ${MAX_ACTIVE_LEADS_MIN}–${MAX_ACTIVE_LEADS_MAX}.`,
    };
  }
  return { ok: true, value: num, error: null };
}

export function validateCreateEmployeeForm(
  input: CreateEmployeeFormInput
): ValidationOutcome<AdminEmployeeCreatePayload> {
  const fieldErrors: ValidationFieldError[] = [];

  const userIdTrimmed = input.userId.trim();
  const parsedUserId = /^\d+$/.test(userIdTrimmed) ? Number(userIdTrimmed) : 0;
  if (!Number.isInteger(parsedUserId) || parsedUserId <= 0) {
    fieldErrors.push(makeFieldError("user_id", "Vui lòng chọn một tài khoản User hợp lệ để liên kết."));
  }

  const codeErr = validateSyntheticEmployeeCode(input.employeeCode);
  if (codeErr) {
    fieldErrors.push(makeFieldError("employee_code", codeErr));
  }

  const fullNameErr = validateSyntheticFullNameOptional(input.fullName, false);
  if (fullNameErr) {
    fieldErrors.push(makeFieldError("full_name", fullNameErr));
  }

  const deptErr = validateDepartment(input.department);
  if (deptErr) {
    fieldErrors.push(makeFieldError("department", deptErr));
  }

  const titleErr = validateJobTitle(input.jobTitle);
  if (titleErr) {
    fieldErrors.push(makeFieldError("job_title", titleErr));
  }

  const phoneErr = validateSyntheticPhoneOptional(input.phone);
  if (phoneErr) {
    fieldErrors.push(makeFieldError("phone", phoneErr));
  }

  const leadsParsed = parseMaxActiveLeads(input.maxActiveLeads);
  if (!leadsParsed.ok || leadsParsed.value === null) {
    fieldErrors.push(
      makeFieldError("max_active_leads", leadsParsed.error ?? "Giới hạn Lead không hợp lệ.")
    );
  }

  if (fieldErrors.length > 0 || leadsParsed.value === null) {
    return {
      ok: false,
      value: null,
      message: fieldErrors[0]?.message ?? "Dữ liệu tạo hồ sơ nhân viên không hợp lệ.",
      fieldErrors,
    };
  }

  const fullNameTrimmed = input.fullName.trim();
  const phoneTrimmed = input.phone.trim();

  return {
    ok: true,
    value: {
      user_id: parsedUserId,
      employee_code: input.employeeCode.trim().toUpperCase(),
      full_name: fullNameTrimmed.length > 0 ? fullNameTrimmed : null,
      department: input.department.trim(),
      job_title: input.jobTitle.trim(),
      phone: phoneTrimmed.length > 0 ? phoneTrimmed : null,
      max_active_leads: leadsParsed.value,
      is_available: input.isAvailable,
    },
    message: null,
    fieldErrors: [],
  };
}

export function buildUpdateEmployeeDirtyPayload(
  current: Pick<
    AdminEmployeeRecord,
    "full_name" | "department" | "job_title" | "phone" | "max_active_leads" | "is_available" | "is_active"
  >,
  draft: UpdateEmployeeFormInput
): DirtyEmployeeUpdateOutcome {
  const fieldErrors: ValidationFieldError[] = [];

  const fullNameErr = validateSyntheticFullNameOptional(draft.fullName, true);
  if (fullNameErr) {
    fieldErrors.push(makeFieldError("full_name", fullNameErr));
  }

  const deptErr = validateDepartment(draft.department);
  if (deptErr) {
    fieldErrors.push(makeFieldError("department", deptErr));
  }

  const titleErr = validateJobTitle(draft.jobTitle);
  if (titleErr) {
    fieldErrors.push(makeFieldError("job_title", titleErr));
  }

  const phoneErr = validateSyntheticPhoneOptional(draft.phone);
  if (phoneErr) {
    fieldErrors.push(makeFieldError("phone", phoneErr));
  }

  const leadsParsed = parseMaxActiveLeads(draft.maxActiveLeads);
  if (!leadsParsed.ok || leadsParsed.value === null) {
    fieldErrors.push(
      makeFieldError("max_active_leads", leadsParsed.error ?? "Giới hạn Lead không hợp lệ.")
    );
  }

  if (fieldErrors.length > 0 || leadsParsed.value === null) {
    return {
      ok: false,
      hasChanges: false,
      payload: {},
      message: fieldErrors[0]?.message ?? "Dữ liệu cập nhật hồ sơ nhân viên không hợp lệ.",
      fieldErrors,
    };
  }

  const trimmedName = draft.fullName.trim();
  const trimmedDept = draft.department.trim();
  const trimmedTitle = draft.jobTitle.trim();
  const trimmedPhone = draft.phone.trim();
  const normalizedPhone: string | null = trimmedPhone.length > 0 ? trimmedPhone : null;

  const nextPayload: {
    full_name?: string;
    department?: string;
    job_title?: string;
    phone?: string | null;
    max_active_leads?: number;
    is_available?: boolean;
    is_active?: boolean;
  } = {};

  if (trimmedName !== current.full_name) {
    nextPayload.full_name = trimmedName;
  }
  if (trimmedDept !== current.department) {
    nextPayload.department = trimmedDept;
  }
  if (trimmedTitle !== current.job_title) {
    nextPayload.job_title = trimmedTitle;
  }
  if (normalizedPhone !== (current.phone ?? null)) {
    nextPayload.phone = normalizedPhone;
  }
  if (leadsParsed.value !== current.max_active_leads) {
    nextPayload.max_active_leads = leadsParsed.value;
  }
  if (draft.isAvailable !== current.is_available) {
    nextPayload.is_available = draft.isAvailable;
  }
  if (draft.isActive !== current.is_active) {
    nextPayload.is_active = draft.isActive;
  }

  return {
    ok: true,
    hasChanges: Object.keys(nextPayload).length > 0,
    payload: nextPayload,
    message: null,
    fieldErrors: [],
  };
}

/**
 * Derives Employee UI mutation capability strictly from the real authenticated permission
 * gate (`realCanManageEmployees`) AND the live synthetic actor snapshot (`syntheticActor`).
 */
export function deriveEmployeeManagementUiPermissions(
  realCanManageEmployees: boolean,
  syntheticActor: AdminSimulationActor | null
): EmployeeManagementSimulationUiState {
  const actorCanManage =
    syntheticActor !== null &&
    syntheticActor.is_active === true &&
    Array.isArray(syntheticActor.permissions) &&
    syntheticActor.permissions.includes(CAPABILITY_PERMISSIONS.adminEmployeeManage);

  return {
    canExecuteMutations: realCanManageEmployees && actorCanManage,
    isSyntheticActorUnauthorized: realCanManageEmployees && !actorCanManage,
    canResetSimulation: realCanManageEmployees,
    syntheticActorRoleCode: syntheticActor ? syntheticActor.role_code : null,
  };
}

/**
 * Strict Fail-Closed Actor Authorization for Employee Management (`iam:employee:manage`).
 * Mirrors fail-closed rules:
 * - Actor must be non-null, active, and strictly match `SIMULATION_ACTOR_ID` (#1).
 * - Live fixture #1 must exist, be active, match email, and hold `iam:employee:manage`.
 * - Zero role-name bypass and zero fallback authorization path.
 */
function assertEmployeeActorAuthorized(
  actor: AdminSimulationActor | null,
  liveUsers: readonly AdminUserRecord[]
): AdminSimulationActor {
  if (!actor) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      "Không có tác nhân mô phỏng hợp lệ được cấp quyền `iam:employee:manage`."
    );
  }
  if (actor.id !== SIMULATION_ACTOR_ID) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      `Chỉ tác nhân mô phỏng cố định (#${SIMULATION_ACTOR_ID}) mới được phép thực hiện thao tác quản lý Employee trong trình mô phỏng.`
    );
  }
  if (
    actor.is_active !== true ||
    !Array.isArray(actor.permissions) ||
    !actor.permissions.includes(CAPABILITY_PERMISSIONS.adminEmployeeManage)
  ) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      "Tác nhân mô phỏng hiện tại không hoạt động hoặc thiếu quyền `iam:employee:manage`."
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
  if (!liveFixture.permissions.includes(CAPABILITY_PERMISSIONS.adminEmployeeManage)) {
    throw makeSimError(
      403,
      "FORBIDDEN",
      `Tác nhân mô phỏng cố định (${liveFixture.role_code}) không còn quyền \`iam:employee:manage\`.`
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

export interface AdminEmployeeSimulatorOptions {
  readonly userSimulator?: AdminUserLifecycleSimulator;
  readonly initialEmployees?: readonly AdminEmployeeRecord[];
  readonly simulatedLatencyMs?: number;
  /** Optional internal test seam for deterministic async barrier testing of mutations. */
  readonly waitForMutationLatency?: (ms: number) => Promise<void>;
}

export interface AdminEmployeeSimulator {
  listEmployees: (signal?: AbortSignal) => Promise<AdminEmployeesListResponse>;
  getEmployeeDetail: (
    employeeId: number,
    signal?: AbortSignal
  ) => Promise<AdminEmployeeDetailResponse>;
  listEligibleUsersForEmployee: () => readonly AdminUserRecord[];
  createEmployee: (
    payload: AdminEmployeeCreatePayload,
    actor: AdminSimulationActor | null
  ) => Promise<AdminEmployeeSimulationMutationResponse>;
  updateEmployee: (
    employeeId: number,
    payload: AdminEmployeeUpdatePayload,
    actor: AdminSimulationActor | null
  ) => Promise<AdminEmployeeSimulationMutationResponse>;
  getCurrentSimulationActor: (canSimulateEmployeeManagement: boolean) => AdminSimulationActor | null;
  getLinkedUserActiveMap: () => Readonly<Record<number, boolean>>;
  invalidatePendingMutations: () => void;
  resetSimulationState: (alsoResetUsers?: boolean) => void;
  getSnapshot: () => readonly AdminEmployeeRecord[];
}

export function createAdminEmployeeSimulator(
  options: AdminEmployeeSimulatorOptions = {}
): AdminEmployeeSimulator {
  const userSim = options.userSimulator ?? adminUserLifecycleSimulation;
  const seedEmployees = options.initialEmployees
    ? options.initialEmployees.map(cloneAdminEmployeeRecord)
    : createInitialSyntheticAdminEmployees();
  const latencyMs =
    typeof options.simulatedLatencyMs === "number" && options.simulatedLatencyMs >= 0
      ? options.simulatedLatencyMs
      : 0;
  const waitForMutation = options.waitForMutationLatency ?? waitAbortable;

  let employees: AdminEmployeeRecord[] = seedEmployees.map(cloneAdminEmployeeRecord);
  let nextEmployeeId = employees.reduce((max, e) => Math.max(max, e.id), 100) + 1;
  let simulationGeneration = 0;
  const inFlightLocks = new Map<string, symbol>();

  // F-04 Cascade full_name and/or phone from User Lifecycle updateUser() to linked Employee
  // per verified backend contract (`backend/app/services/admin_service.py:274-282`).
  // Never overwrites unchanged fields and never fabricates an Employee if none is linked.
  if (typeof userSim.onUserProfileUpdated === "function") {
    userSim.onUserProfileUpdated((userId, fields) => {
      const idx = employees.findIndex((e) => e.user_id === userId);
      if (idx === -1) return;
      const current = employees[idx];
      const nextFullName = fields.full_name !== undefined ? fields.full_name : current.full_name;
      const nextPhone = fields.phone !== undefined ? fields.phone : current.phone;
      if (nextFullName === current.full_name && nextPhone === current.phone) return;
      const updated: AdminEmployeeRecord = {
        ...current,
        full_name: nextFullName,
        phone: nextPhone,
      };
      employees = employees.map((e, i) => (i === idx ? updated : e));
    });
  }

  function nowIso(): string {
    return new Date().toISOString();
  }

  function hydrateWithLiveUser(emp: AdminEmployeeRecord): AdminEmployeeRecord {
    const liveUsers = userSim.getSnapshot();
    const linkedUser = liveUsers.find((u) => u.id === emp.user_id);
    if (!linkedUser) {
      return cloneAdminEmployeeRecord(emp);
    }
    return {
      ...emp,
      email: linkedUser.email,
      role_code: linkedUser.role_code,
    };
  }

  function findEmployeeIndex(employeeId: number): number {
    if (!Number.isInteger(employeeId) || employeeId <= 0) {
      throw makeSimError(422, "VALIDATION_ERROR", "Mã hồ sơ nhân viên (employee_id) phải là số nguyên dương.");
    }
    const idx = employees.findIndex((e) => e.id === employeeId);
    if (idx === -1) {
      throw makeSimError(404, "NOT_FOUND", `Không tìm thấy hồ sơ nhân viên mô phỏng #${employeeId}.`);
    }
    return idx;
  }

  function assertGenerationCurrent(capturedGeneration: number): void {
    if (simulationGeneration !== capturedGeneration) {
      throw makeResetCancelledError();
    }
  }

  async function withSingleFlight<T>(lockKey: string, work: () => Promise<T>): Promise<T> {
    if (inFlightLocks.has(lockKey)) {
      throw makeSimError(
        409,
        "CONFLICT",
        "Thao tác mô phỏng hồ sơ nhân viên đang được xử lý. Vui lòng chờ hoàn tất trước khi gửi lại."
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
    async listEmployees(signal) {
      await waitAbortable(latencyMs, signal);
      if (signal?.aborted) throw makeAbortError();
      const hydrated = employees
        .slice()
        .sort((a, b) => a.id - b.id)
        .map(hydrateWithLiveUser);
      return { success: true, data: hydrated };
    },

    async getEmployeeDetail(employeeId, signal) {
      await waitAbortable(latencyMs, signal);
      if (signal?.aborted) throw makeAbortError();
      const idx = findEmployeeIndex(employeeId);
      return { success: true, data: hydrateWithLiveUser(employees[idx]) };
    },

    listEligibleUsersForEmployee() {
      const linkedUserIds = new Set(employees.map((e) => e.user_id));
      return userSim
        .getSnapshot()
        .filter((u) => !linkedUserIds.has(u.id) && u.employee_id === null);
    },

    createEmployee(payload, actor) {
      return withSingleFlight(`create-employee:${payload.user_id}`, async () => {
        const capturedGeneration = simulationGeneration;
        // 1. Pre-await authorization + input validation
        const liveUsersBefore = userSim.getSnapshot();
        assertEmployeeActorAuthorized(actor, liveUsersBefore);

        const validation = validateCreateEmployeeForm({
          userId: String(payload.user_id ?? ""),
          employeeCode: payload.employee_code ?? "",
          fullName: payload.full_name ?? "",
          department: payload.department ?? "",
          jobTitle: payload.job_title ?? "",
          phone: payload.phone ?? "",
          maxActiveLeads: String(payload.max_active_leads ?? ""),
          isAvailable: Boolean(payload.is_available),
        });
        if (!validation.ok || !validation.value) {
          throw makeSimError(
            422,
            "VALIDATION_ERROR",
            validation.message ?? "Dữ liệu tạo hồ sơ nhân viên không hợp lệ.",
            validation.fieldErrors
          );
        }

        await waitForMutation(latencyMs);

        // 2. Post-await reset invalidation check BEFORE actor re-authorization
        assertGenerationCurrent(capturedGeneration);
        // 3. Post-await TOCTOU re-verification (F-01): re-read latest live Users snapshot,
        //    re-verify actor, target User existence, 1:1 linkage, and duplicate code.
        const liveUsersAfter = userSim.getSnapshot();
        assertEmployeeActorAuthorized(actor, liveUsersAfter);

        const clean = validation.value;
        const targetUser = liveUsersAfter.find((u) => u.id === clean.user_id);
        if (!targetUser) {
          throw makeSimError(
            404,
            "NOT_FOUND",
            `Không tìm thấy tài khoản User #${clean.user_id} trong danh sách mô phỏng.`
          );
        }

        const alreadyLinked =
          targetUser.employee_id !== null ||
          employees.some((e) => e.user_id === targetUser.id);
        if (alreadyLinked) {
          throw makeSimError(
            409,
            "CONFLICT",
            `Tài khoản User #${targetUser.id} (${targetUser.email}) đã có hồ sơ nhân viên liên kết.`,
            [makeFieldError("user_id", "Tài khoản User này đã liên kết với một hồ sơ nhân viên.")]
          );
        }

        const dupCodeErr = validateEmployeeCodeUniqueness(clean.employee_code, employees);
        if (dupCodeErr) {
          throw makeSimError(409, "CONFLICT", dupCodeErr, [
            makeFieldError("employee_code", dupCodeErr),
          ]);
        }

        // Matches `admin_service.py:544-555`: full_name/phone fallback to linked User when omitted/null;
        // `is_active` is always initialized to `true`; linked User's identity/email/role/is_active remain untouched.
        const resolvedFullName = clean.full_name ?? targetUser.full_name;
        const resolvedPhone =
          payload.phone !== undefined ? (clean.phone ?? null) : targetUser.phone;

        const created: AdminEmployeeRecord = {
          id: nextEmployeeId,
          user_id: targetUser.id,
          employee_code: clean.employee_code,
          full_name: resolvedFullName,
          email: targetUser.email,
          role_code: targetUser.role_code,
          department: clean.department,
          job_title: clean.job_title,
          phone: resolvedPhone,
          max_active_leads: clean.max_active_leads,
          is_available: clean.is_available,
          is_active: true,
          created_at: nowIso(),
        };
        nextEmployeeId += 1;
        employees = [...employees, created];

        // Keep User Directory & User Detail Drawer 1-to-1 linkage synchronized in memory
        userSim.syncLinkedEmployee(targetUser.id, created.id, created.employee_code);

        const warnings: string[] = [];
        if (!targetUser.is_active) {
          warnings.push(
            `Lưu ý hợp đồng: Tài khoản User #${targetUser.id} hiện đang ngừng kích hoạt (is_active = false). Backend cho phép tạo hồ sơ Employee liên kết, nhưng người dùng sẽ không thể đăng nhập cho tới khi tài khoản User được kích hoạt lại.`
          );
        }

        return {
          success: true,
          simulated: true,
          audit_action: "EMPLOYEE_CREATED",
          message: `[Mô phỏng] Đã tạo hồ sơ nhân viên giả lập ${created.employee_code} (ID #${created.id}) liên kết User #${targetUser.id} trong bộ nhớ cục bộ — chưa lưu lên máy chủ.`,
          data: hydrateWithLiveUser(created),
          warnings,
        };
      });
    },

    updateEmployee(employeeId, payload, actor) {
      return withSingleFlight(`update-employee:${employeeId}`, async () => {
        const capturedGeneration = simulationGeneration;
        // 1. Pre-await authorization + target lookup
        const liveUsersBefore = userSim.getSnapshot();
        assertEmployeeActorAuthorized(actor, liveUsersBefore);
        findEmployeeIndex(employeeId);

        await waitForMutation(latencyMs);

        // 2. Post-await reset invalidation check BEFORE actor re-authorization
        assertGenerationCurrent(capturedGeneration);
        // 3. Post-await TOCTOU re-verification (F-01): re-read latest live Users snapshot,
        //    re-verify actor, target Employee existence, and linked User integrity.
        const liveUsersAfter = userSim.getSnapshot();
        assertEmployeeActorAuthorized(actor, liveUsersAfter);

        const idx = findEmployeeIndex(employeeId);
        const current = employees[idx];
        const linkedUser = liveUsersAfter.find((u) => u.id === current.user_id);
        if (!linkedUser) {
          throw makeSimError(
            409,
            "CONFLICT",
            `Tài khoản User liên kết (#${current.user_id}) của hồ sơ nhân viên #${current.id} không còn tồn tại trong trạng thái mô phỏng.`
          );
        }

        // Strict `extra="forbid"` enforcement matching `AdminEmployeeUpdateRequest` (`iam.py:161-170`):
        // reject forbidden runtime fields (`employee_code`, `user_id`, `email`, `role_code`)!
        const rawPayloadRec = payload as Readonly<Record<string, unknown>>;
        if ("employee_code" in rawPayloadRec && rawPayloadRec.employee_code !== undefined) {
          const suppliedCode = String(rawPayloadRec.employee_code);
          const dupMsg = validateEmployeeCodeUniqueness(suppliedCode, employees, current.id);
          if (dupMsg) {
            throw makeSimError(
              409,
              "CONFLICT",
              `${dupMsg} Ngoài ra, mã nhân viên (employee_code) là bất biến trên PATCH /api/v1/admin/employees/{employee_id}.`,
              [makeFieldError("employee_code", dupMsg)]
            );
          }
          throw makeSimError(
            422,
            "VALIDATION_ERROR",
            "Hợp đồng Backend (AdminEmployeeUpdateRequest, extra='forbid') không cho phép thay đổi employee_code khi cập nhật hồ sơ nhân viên.",
            [makeFieldError("employee_code", "Không được phép chỉnh sửa employee_code.")]
          );
        }
        for (const forbiddenField of ["user_id", "email", "role_code"]) {
          if (forbiddenField in rawPayloadRec && rawPayloadRec[forbiddenField] !== undefined) {
            throw makeSimError(
              422,
              "VALIDATION_ERROR",
              `Không được phép ghi đè trường định danh/vai trò User '${forbiddenField}' qua cập nhật Employee (extra='forbid').`,
              [makeFieldError(forbiddenField, `Trường '${forbiddenField}' không thuộc hợp đồng cập nhật Employee.`)]
            );
          }
        }

        const fieldErrors: ValidationFieldError[] = [];
        const changedFields: string[] = [];

        let nextFullName = current.full_name;
        let nextDept = current.department;
        let nextTitle = current.job_title;
        let nextPhone = current.phone;
        let nextMaxLeads = current.max_active_leads;
        let nextAvailable = current.is_available;
        let nextActive = current.is_active;

        if (payload.full_name !== undefined) {
          const err = validateSyntheticFullNameOptional(payload.full_name, true);
          if (err) {
            fieldErrors.push(makeFieldError("full_name", err));
          } else {
            const cleaned = payload.full_name.trim();
            if (cleaned !== current.full_name) {
              nextFullName = cleaned;
              changedFields.push("full_name");
            }
          }
        }

        if (payload.department !== undefined) {
          const err = validateDepartment(payload.department);
          if (err) {
            fieldErrors.push(makeFieldError("department", err));
          } else {
            const cleaned = payload.department.trim();
            if (cleaned !== current.department) {
              nextDept = cleaned;
              changedFields.push("department");
            }
          }
        }

        if (payload.job_title !== undefined) {
          const err = validateJobTitle(payload.job_title);
          if (err) {
            fieldErrors.push(makeFieldError("job_title", err));
          } else {
            const cleaned = payload.job_title.trim();
            if (cleaned !== current.job_title) {
              nextTitle = cleaned;
              changedFields.push("job_title");
            }
          }
        }

        if (payload.phone !== undefined) {
          if (payload.phone === null) {
            if (current.phone !== null) {
              nextPhone = null;
              changedFields.push("phone");
            }
          } else {
            const err = validateSyntheticPhoneOptional(payload.phone);
            if (err) {
              fieldErrors.push(makeFieldError("phone", err));
            } else {
              const cleaned = payload.phone.trim();
              const normalized = cleaned.length > 0 ? cleaned : null;
              if (normalized !== current.phone) {
                nextPhone = normalized;
                changedFields.push("phone");
              }
            }
          }
        }

        if (payload.max_active_leads !== undefined) {
          if (
            typeof payload.max_active_leads !== "number" ||
            !Number.isInteger(payload.max_active_leads) ||
            payload.max_active_leads < MAX_ACTIVE_LEADS_MIN ||
            payload.max_active_leads > MAX_ACTIVE_LEADS_MAX
          ) {
            fieldErrors.push(
              makeFieldError(
                "max_active_leads",
                `Giới hạn Lead hoạt động phải là số nguyên từ ${MAX_ACTIVE_LEADS_MIN} đến ${MAX_ACTIVE_LEADS_MAX}.`
              )
            );
          } else if (payload.max_active_leads !== current.max_active_leads) {
            nextMaxLeads = payload.max_active_leads;
            changedFields.push("max_active_leads");
          }
        }

        if (payload.is_available !== undefined && payload.is_available !== current.is_available) {
          nextAvailable = payload.is_available;
          changedFields.push("is_available");
        }

        if (payload.is_active !== undefined && payload.is_active !== current.is_active) {
          nextActive = payload.is_active;
          changedFields.push("is_active");
        }

        if (fieldErrors.length > 0) {
          throw makeSimError(422, "VALIDATION_ERROR", fieldErrors[0].message, fieldErrors);
        }

        if (changedFields.length === 0) {
          return {
            success: true,
            simulated: true,
            audit_action: "EMPLOYEE_UPDATED",
            message: `[Mô phỏng] Không có trường nào thay đổi cho hồ sơ nhân viên #${current.id}.`,
            data: hydrateWithLiveUser(current),
            warnings: [],
          };
        }

        // Updates ONLY the Employee record (matching `admin_service.py:582-633`: never overwrites User identity/role)
        const updated: AdminEmployeeRecord = {
          ...current,
          full_name: nextFullName,
          department: nextDept,
          job_title: nextTitle,
          phone: nextPhone,
          max_active_leads: nextMaxLeads,
          is_available: nextAvailable,
          is_active: nextActive,
        };
        employees = employees.map((e, i) => (i === idx ? updated : e));

        const warnings: string[] = [];
        if (payload.is_active === false && current.is_active === true) {
          warnings.push(
            "Lưu ý: Ngừng hoạt động hồ sơ Employee không tự động vô hiệu hóa tài khoản User liên kết hoặc tự động bàn giao lại CRM Accounts/Leads."
          );
        }

        return {
          success: true,
          simulated: true,
          audit_action: "EMPLOYEE_UPDATED",
          message: `[Mô phỏng] Đã cập nhật ${changedFields.join(", ")} cho hồ sơ ${updated.employee_code} (#${updated.id}) trong bộ nhớ cục bộ — chưa lưu lên máy chủ.`,
          data: hydrateWithLiveUser(updated),
          warnings,
        };
      });
    },

    getCurrentSimulationActor(canSimulateEmployeeManagement) {
      return resolveSimulationActorForCapability(
        canSimulateEmployeeManagement,
        userSim.getSnapshot()
      );
    },

    getLinkedUserActiveMap() {
      const map: Record<number, boolean> = {};
      for (const u of userSim.getSnapshot()) {
        map[u.id] = u.is_active;
      }
      return map;
    },

    invalidatePendingMutations() {
      simulationGeneration += 1;
      inFlightLocks.clear();
    },

    resetSimulationState(alsoResetUsers = true) {
      simulationGeneration += 1;
      inFlightLocks.clear();
      if (alsoResetUsers) {
        userSim.resetSimulationState();
      }
      employees = seedEmployees.map(cloneAdminEmployeeRecord);
      nextEmployeeId = employees.reduce((max, e) => Math.max(max, e.id), 100) + 1;
    },

    getSnapshot() {
      return employees.map(hydrateWithLiveUser);
    },
  };
}

/* * Session-local in-memory Employee simulator instance synchronized with User simulator. */
export const adminEmployeeSimulation = createAdminEmployeeSimulator({
  userSimulator: adminUserLifecycleSimulation,
  simulatedLatencyMs: 0,
});
