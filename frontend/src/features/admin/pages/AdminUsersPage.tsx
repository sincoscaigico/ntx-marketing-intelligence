import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AccessDeniedState,
  ConfirmDialog,
  DataTable,
  Drawer,
  FilterBar,
  FilterGroup,
  InlineFeedback,
  KpiCard,
  Modal,
  SkeletonBlock,
  useToast,
  type DataTableColumn,
} from "../../../components/internal";
import { Badge, PageHeader } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import { formatDateTimeShort, formatInteger } from "../../../services/dashboardService";
import type {
  AdminSimulationActor,
  AdminUserRecord,
  AdminUsersQueryParams,
} from "../../../types/admin";
import { ApiClientError, type ValidationFieldError } from "../../../types/api";
import { CANONICAL_ROLES, type UserRole } from "../../../types/auth";
import { getAdminCapabilities } from "../adminAccess";
import {
  AdminErrorBanner,
  AdminSimulationBanner,
  isActiveFetchRequest,
  mapAdminError,
  type AdminErrorInfo,
} from "../components/AdminShared";
import { SIMULATION_ACTOR } from "../simulation/adminUserFixtures";
import {
  adminUserLifecycleSimulation,
  buildUpdateUserDirtyPayload,
  deriveUserLifecycleUiPermissions,
  evaluateRoleChangeRisk,
  isSameActorIdentity,
  validateCreateUserForm,
  validatePasswordResetForm,
} from "../simulation/adminUserLifecycleSimulation";
import { resetAllAdminSimulations } from "../simulation/adminSimulationCoordinator";

type ActiveFilterOption = "all" | "true" | "false";

type LifecycleConfirmModalState =
  | { readonly kind: "activate"; readonly target: AdminUserRecord }
  | { readonly kind: "deactivate"; readonly target: AdminUserRecord }
  | { readonly kind: "unlock"; readonly target: AdminUserRecord }
  | { readonly kind: "change_role"; readonly target: AdminUserRecord; readonly nextRole: UserRole }
  | null;

export const AdminUsersPage: React.FC = () => {
  const { user } = useAuth();
  const { pushToast } = useToast();
  const caps = useMemo(() => getAdminCapabilities(user), [user]);

  // Filter form draft + applied query params
  const [searchDraft, setSearchDraft] = useState("");
  const [roleDraft, setRoleDraft] = useState<UserRole | "">("");
  const [activeDraft, setActiveDraft] = useState<ActiveFilterOption>("all");
  const [appliedQuery, setAppliedQuery] = useState<AdminUsersQueryParams>({});
  const [reloadNonce, setReloadNonce] = useState(0);

  // Simulator-state-aware synthetic actor — strictly decoupled from real AuthContext user ID/email.
  // Recalculated whenever real permission gate (`caps.canSimulateUserLifecycle`) or simulation state changes.
  const [simulationActor, setSimulationActor] = useState<AdminSimulationActor | null>(() =>
    adminUserLifecycleSimulation.getCurrentSimulationActor(caps.canSimulateUserLifecycle)
  );

  useEffect(() => {
    setSimulationActor(
      adminUserLifecycleSimulation.getCurrentSimulationActor(caps.canSimulateUserLifecycle)
    );
  }, [caps.canSimulateUserLifecycle, reloadNonce]);

  const simUi = useMemo(
    () => deriveUserLifecycleUiPermissions(caps.canSimulateUserLifecycle, simulationActor),
    [caps.canSimulateUserLifecycle, simulationActor]
  );

  // List state (offline in-memory simulation — zero live backend calls)
  const [users, setUsers] = useState<readonly AdminUserRecord[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [listError, setListError] = useState<AdminErrorInfo | null>(null);
  const listAbortRef = useRef<AbortController | null>(null);
  const listEpochRef = useRef(0);

  // User Detail Drawer state (abort-safe in-memory lookup)
  const [selectedUserId, setSelectedUserId] = useState<number | null>(null);
  const [detailRecord, setDetailRecord] = useState<AdminUserRecord | null>(null);
  const [isLoadingDetail, setIsLoadingDetail] = useState(false);
  const [detailError, setDetailError] = useState<AdminErrorInfo | null>(null);
  const detailAbortRef = useRef<AbortController | null>(null);
  const detailEpochRef = useRef(0);

  // Single-flight mutation lock (prevents double-click duplicate simulations)
  const isMutatingRef = useRef(false);
  const [isMutating, setIsMutating] = useState(false);
  const [actionNotice, setActionNotice] = useState<{
    readonly variant: "success" | "warning";
    readonly title: string;
    readonly message: string;
  } | null>(null);

  // 1. Create User Modal state
  const [isCreateOpen, setIsCreateOpen] = useState(false);
  const [createEmail, setCreateEmail] = useState("");
  const [createFullName, setCreateFullName] = useState("");
  const [createPhone, setCreatePhone] = useState("");
  const [createRoleCode, setCreateRoleCode] = useState<UserRole>("SALES_STAFF");
  const [createIsActive, setCreateIsActive] = useState(true);
  const [createPassword, setCreatePassword] = useState("");
  const [createConfirmPassword, setCreateConfirmPassword] = useState("");
  const [createError, setCreateError] = useState<AdminErrorInfo | null>(null);
  const [createFieldErrors, setCreateFieldErrors] = useState<readonly ValidationFieldError[]>([]);

  // 2. Update User Modal state
  const [editTarget, setEditTarget] = useState<AdminUserRecord | null>(null);
  const [editFullName, setEditFullName] = useState("");
  const [editPhone, setEditPhone] = useState("");
  const [editError, setEditError] = useState<AdminErrorInfo | null>(null);
  const [editFieldErrors, setEditFieldErrors] = useState<readonly ValidationFieldError[]>([]);

  // 3. Change User Role picker Modal state (step 1 before ConfirmDialog step 2)
  const [rolePickerTarget, setRolePickerTarget] = useState<AdminUserRecord | null>(null);
  const [rolePickerValue, setRolePickerValue] = useState<UserRole>("SALES_STAFF");
  const [rolePickerError, setRolePickerError] = useState<string | null>(null);

  // 4, 5, 6 & Role-Confirm Confirmation Dialog state
  const [confirmState, setConfirmState] = useState<LifecycleConfirmModalState>(null);
  const [confirmError, setConfirmError] = useState<AdminErrorInfo | null>(null);

  // 7. Reset Password Modal state (scrubbed on submit, close, cancel, and unmount)
  const [resetPwTarget, setResetPwTarget] = useState<AdminUserRecord | null>(null);
  const [resetNewPassword, setResetNewPassword] = useState("");
  const [resetConfirmPassword, setResetConfirmPassword] = useState("");
  const [resetPwError, setResetPwError] = useState<AdminErrorInfo | null>(null);
  const [resetPwFieldErrors, setResetPwFieldErrors] = useState<readonly ValidationFieldError[]>([]);

  const clearCreatePasswordFields = useCallback(() => {
    setCreatePassword("");
    setCreateConfirmPassword("");
  }, []);

  const clearResetPasswordFields = useCallback(() => {
    setResetNewPassword("");
    setResetConfirmPassword("");
  }, []);

  // Ensure all password state is scrubbed on component unmount
  useEffect(() => {
    return () => {
      setCreatePassword("");
      setCreateConfirmPassword("");
      setResetNewPassword("");
      setResetConfirmPassword("");
    };
  }, []);

  // Load Users Directory strictly from in-memory simulation (zero live network requests)
  useEffect(() => {
    if (!caps.canReadUsers) {
      setIsLoading(false);
      return;
    }

    listEpochRef.current += 1;
    const requestEpoch = listEpochRef.current;
    const prev = listAbortRef.current;
    const controller = new AbortController();
    listAbortRef.current = controller;
    prev?.abort();

    setIsLoading(true);
    setListError(null);

    adminUserLifecycleSimulation
      .listUsers(appliedQuery, controller.signal)
      .then((res) => {
        if (
          !isActiveFetchRequest(listAbortRef.current, controller, listEpochRef.current, requestEpoch)
        ) {
          return;
        }
        setUsers(res.data);
      })
      .catch((err: unknown) => {
        if (
          !isActiveFetchRequest(listAbortRef.current, controller, listEpochRef.current, requestEpoch)
        ) {
          return;
        }
        setUsers([]);
        setListError(mapAdminError(err, "Không thể tải danh sách tài khoản mô phỏng."));
      })
      .finally(() => {
        if (listAbortRef.current === controller) {
          listAbortRef.current = null;
          if (listEpochRef.current === requestEpoch && !controller.signal.aborted) {
            setIsLoading(false);
          }
        }
      });

    return () => {
      const pending = listAbortRef.current;
      listAbortRef.current = null;
      pending?.abort();
    };
  }, [caps.canReadUsers, appliedQuery, reloadNonce]);

  const closeDetailDrawer = useCallback(() => {
    detailEpochRef.current += 1;
    const pending = detailAbortRef.current;
    detailAbortRef.current = null;
    pending?.abort();
    setSelectedUserId(null);
    setDetailRecord(null);
    setDetailError(null);
    setIsLoadingDetail(false);
  }, []);

  const openUserDetail = useCallback(
    (userId: number) => {
      if (!caps.canReadUsers) return;
      detailEpochRef.current += 1;
      const requestEpoch = detailEpochRef.current;
      const prev = detailAbortRef.current;
      const controller = new AbortController();
      detailAbortRef.current = controller;
      prev?.abort();

      setSelectedUserId(userId);
      setDetailRecord(null);
      setDetailError(null);
      setIsLoadingDetail(true);

      adminUserLifecycleSimulation
        .getUserDetail(userId, controller.signal)
        .then((res) => {
          if (
            !isActiveFetchRequest(
              detailAbortRef.current,
              controller,
              detailEpochRef.current,
              requestEpoch
            )
          ) {
            return;
          }
          setDetailRecord(res.data);
        })
        .catch((err: unknown) => {
          if (
            !isActiveFetchRequest(
              detailAbortRef.current,
              controller,
              detailEpochRef.current,
              requestEpoch
            )
          ) {
            return;
          }
          setDetailRecord(null);
          setDetailError(mapAdminError(err, `Không thể tải chi tiết tài khoản mô phỏng #${userId}.`));
        })
        .finally(() => {
          if (detailAbortRef.current === controller) {
            detailAbortRef.current = null;
            if (detailEpochRef.current === requestEpoch && !controller.signal.aborted) {
              setIsLoadingDetail(false);
            }
          }
        });
    },
    [caps.canReadUsers]
  );

  useEffect(() => {
    return () => {
      const pending = detailAbortRef.current;
      detailAbortRef.current = null;
      pending?.abort();
    };
  }, []);

  const refreshAfterMutation = useCallback(
    (affectedUserId: number, noticeMessage: string, warnings: readonly string[] = []) => {
      const nextActor = adminUserLifecycleSimulation.getCurrentSimulationActor(
        caps.canSimulateUserLifecycle
      );
      setSimulationActor(nextActor);
      setReloadNonce((n) => n + 1);
      if (selectedUserId === affectedUserId) {
        openUserDetail(affectedUserId);
      }
      const combinedMessage =
        warnings.length > 0 ? `${noticeMessage} ${warnings.join(" ")}` : noticeMessage;
      setActionNotice({
        variant: warnings.length > 0 ? "warning" : "success",
        title: "Thao tác mô phỏng thành công (chưa lưu lên máy chủ)",
        message: combinedMessage,
      });
      pushToast({
        variant: warnings.length > 0 ? "warning" : "success",
        title: "SIMULATION MODE",
        message: noticeMessage,
      });
    },
    [caps.canSimulateUserLifecycle, openUserDetail, pushToast, selectedUserId]
  );

  // Shared single-flight mutation executor
  const runSingleFlightMutation = useCallback(async (work: () => Promise<void>) => {
    if (isMutatingRef.current) {
      return;
    }
    isMutatingRef.current = true;
    setIsMutating(true);
    try {
      await work();
    } finally {
      isMutatingRef.current = false;
      setIsMutating(false);
    }
  }, []);

  // Reset all in-memory Admin simulations together (Users + Employees + Role-Permission matrix)
  const handleResetSimulation = useCallback(() => {
    if (isMutatingRef.current || !caps.canSimulateUserLifecycle) return;
    resetAllAdminSimulations();
    setSimulationActor(
      adminUserLifecycleSimulation.getCurrentSimulationActor(caps.canSimulateUserLifecycle)
    );
    closeDetailDrawer();
    setActionNotice({
      variant: "success",
      title: "Đã khôi phục toàn bộ dữ liệu mô phỏng Admin về trạng thái ban đầu",
      message:
        "Toàn bộ tài khoản giả lập, hồ sơ nhân viên liên kết, ma trận vai trò–quyền và quyền ADMIN của tác nhân mô phỏng (#1) đã được khôi phục đồng bộ về trạng thái gốc trong bộ nhớ.",
    });
    setReloadNonce((n) => n + 1);
  }, [caps.canSimulateUserLifecycle, closeDetailDrawer]);

  // A. Create User handlers

  const openCreateModal = useCallback(() => {
    if (!simUi.canExecuteMutations) return;
    setCreateEmail("");
    setCreateFullName("");
    setCreatePhone("");
    setCreateRoleCode("SALES_STAFF");
    setCreateIsActive(true);
    clearCreatePasswordFields();
    setCreateError(null);
    setCreateFieldErrors([]);
    setIsCreateOpen(true);
  }, [clearCreatePasswordFields, simUi.canExecuteMutations]);

  const closeCreateModal = useCallback(() => {
    if (isMutatingRef.current) return;
    clearCreatePasswordFields();
    setCreateError(null);
    setCreateFieldErrors([]);
    setIsCreateOpen(false);
  }, [clearCreatePasswordFields]);

  const handleCreateSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!simUi.canExecuteMutations) return;

    const validation = validateCreateUserForm({
      email: createEmail,
      password: createPassword,
      confirmPassword: createConfirmPassword,
      fullName: createFullName,
      phone: createPhone,
      roleCode: createRoleCode,
      isActive: createIsActive,
    });
    if (!validation.ok || !validation.value) {
      setCreateFieldErrors(validation.fieldErrors);
      setCreateError({
        status: "validation",
        message: validation.message ?? "Vui lòng kiểm tra lại các trường thông tin bắt buộc.",
        requestId: null,
        fieldErrors: validation.fieldErrors,
      });
      return;
    }

    const payload = validation.value;
    setCreateError(null);
    setCreateFieldErrors([]);

    await runSingleFlightMutation(async () => {
      try {
        const res = await adminUserLifecycleSimulation.createUser(payload, simulationActor);
        clearCreatePasswordFields();
        setIsCreateOpen(false);
        refreshAfterMutation(res.data.id, res.message, res.warnings);
      } catch (err: unknown) {
        clearCreatePasswordFields();
        setSimulationActor(
          adminUserLifecycleSimulation.getCurrentSimulationActor(caps.canSimulateUserLifecycle)
        );
        if (err instanceof ApiClientError && err.isAborted) {
          return;
        }
        const mapped = mapAdminError(err, "Không thể mô phỏng tạo tài khoản mới.");
        setCreateError(mapped);
        setCreateFieldErrors(mapped.fieldErrors);
      }
    });
  };

  // B. Update User handlers (dirty-field detection, nullable phone)

  const openEditModal = useCallback(
    (target: AdminUserRecord) => {
      if (!simUi.canExecuteMutations) return;
      setEditTarget(target);
      setEditFullName(target.full_name);
      setEditPhone(target.phone ?? "");
      setEditError(null);
      setEditFieldErrors([]);
    },
    [simUi.canExecuteMutations]
  );

  const closeEditModal = useCallback(() => {
    if (isMutatingRef.current) return;
    setEditTarget(null);
    setEditError(null);
    setEditFieldErrors([]);
  }, []);

  const editDirtyCheck = useMemo(() => {
    if (!editTarget) return null;
    return buildUpdateUserDirtyPayload(editTarget, {
      fullName: editFullName,
      phone: editPhone,
    });
  }, [editFullName, editPhone, editTarget]);

  const handleEditSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!simUi.canExecuteMutations || !editTarget) return;

    const dirty = buildUpdateUserDirtyPayload(editTarget, {
      fullName: editFullName,
      phone: editPhone,
    });
    if (!dirty.ok) {
      setEditFieldErrors(dirty.fieldErrors);
      setEditError({
        status: "validation",
        message: dirty.message ?? "Thông tin cập nhật không hợp lệ.",
        requestId: null,
        fieldErrors: dirty.fieldErrors,
      });
      return;
    }
    if (!dirty.hasChanges) {
      setEditError({
        status: "validation",
        message: "Chưa có trường nào thay đổi so với dữ liệu hiện tại.",
        requestId: null,
        fieldErrors: [],
      });
      return;
    }

    setEditError(null);
    setEditFieldErrors([]);
    const targetId = editTarget.id;

    await runSingleFlightMutation(async () => {
      try {
        const res = await adminUserLifecycleSimulation.updateUser(
          targetId,
          dirty.payload,
          simulationActor
        );
        setEditTarget(null);
        refreshAfterMutation(res.data.id, res.message, res.warnings);
      } catch (err: unknown) {
        setSimulationActor(
          adminUserLifecycleSimulation.getCurrentSimulationActor(caps.canSimulateUserLifecycle)
        );
        if (err instanceof ApiClientError && err.isAborted) {
          return;
        }
        const mapped = mapAdminError(err, "Không thể mô phỏng cập nhật thông tin tài khoản.");
        setEditError(mapped);
        setEditFieldErrors(mapped.fieldErrors);
      }
    });
  };

  // C. Change User Role handlers (step 1 picker -> step 2 ConfirmDialog diff)

  const openRolePickerModal = useCallback(
    (target: AdminUserRecord) => {
      if (!simUi.canExecuteMutations) return;
      const fallbackNext =
        CANONICAL_ROLES.find((r) => r !== target.role_code) ?? target.role_code;
      setRolePickerTarget(target);
      setRolePickerValue(fallbackNext);
      setRolePickerError(null);
    },
    [simUi.canExecuteMutations]
  );

  const closeRolePickerModal = useCallback(() => {
    if (isMutatingRef.current) return;
    setRolePickerTarget(null);
    setRolePickerError(null);
  }, []);

  const handleProceedRoleChangeConfirm = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!rolePickerTarget) return;
    if (rolePickerValue === rolePickerTarget.role_code) {
      setRolePickerError("Vui lòng chọn vai trò mới khác với vai trò hiện tại.");
      return;
    }
    const target = rolePickerTarget;
    const nextRole = rolePickerValue;
    setRolePickerTarget(null);
    setRolePickerError(null);
    setConfirmError(null);
    setConfirmState({ kind: "change_role", target, nextRole });
  };

  // D, E, F & Role-Change Confirmation Dialog executor

  const closeConfirmDialog = useCallback(() => {
    if (isMutatingRef.current) return;
    setConfirmState(null);
    setConfirmError(null);
  }, []);

  const handleExecuteConfirm = async () => {
    if (!simUi.canExecuteMutations || !confirmState) return;
    setConfirmError(null);
    const activeConfirm = confirmState;

    await runSingleFlightMutation(async () => {
      try {
        if (activeConfirm.kind === "activate") {
          const res = await adminUserLifecycleSimulation.activateUser(
            activeConfirm.target.id,
            simulationActor
          );
          setConfirmState(null);
          refreshAfterMutation(res.data.id, res.message, res.warnings);
          return;
        }
        if (activeConfirm.kind === "deactivate") {
          const res = await adminUserLifecycleSimulation.deactivateUser(
            activeConfirm.target.id,
            simulationActor
          );
          setConfirmState(null);
          refreshAfterMutation(res.data.id, res.message, res.warnings);
          return;
        }
        if (activeConfirm.kind === "unlock") {
          const res = await adminUserLifecycleSimulation.unlockUser(
            activeConfirm.target.id,
            simulationActor
          );
          setConfirmState(null);
          refreshAfterMutation(res.data.id, res.message, res.warnings);
          return;
        }
        if (activeConfirm.kind === "change_role") {
          const res = await adminUserLifecycleSimulation.changeUserRole(
            activeConfirm.target.id,
            { role_code: activeConfirm.nextRole },
            simulationActor
          );
          setConfirmState(null);
          refreshAfterMutation(res.data.id, res.message, res.warnings);
        }
      } catch (err: unknown) {
        setSimulationActor(
          adminUserLifecycleSimulation.getCurrentSimulationActor(caps.canSimulateUserLifecycle)
        );
        if (err instanceof ApiClientError && err.isAborted) {
          return;
        }
        setConfirmError(mapAdminError(err, "Không thể hoàn tất thao tác mô phỏng."));
      }
    });
  };

  // G. Reset Password handlers (strict password scrubbing & zero leakage)

  const openResetPasswordModal = useCallback(
    (target: AdminUserRecord) => {
      if (!simUi.canExecuteMutations) return;
      clearResetPasswordFields();
      setResetPwError(null);
      setResetPwFieldErrors([]);
      setResetPwTarget(target);
    },
    [clearResetPasswordFields, simUi.canExecuteMutations]
  );

  const closeResetPasswordModal = useCallback(() => {
    if (isMutatingRef.current) return;
    clearResetPasswordFields();
    setResetPwError(null);
    setResetPwFieldErrors([]);
    setResetPwTarget(null);
  }, [clearResetPasswordFields]);

  const handleResetPasswordSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!simUi.canExecuteMutations || !resetPwTarget) return;

    const validation = validatePasswordResetForm(resetNewPassword, resetConfirmPassword);
    if (!validation.ok || !validation.value) {
      setResetPwFieldErrors(validation.fieldErrors);
      setResetPwError({
        status: "validation",
        message: validation.message ?? "Mật khẩu mới hoặc mật khẩu xác nhận không hợp lệ.",
        requestId: null,
        fieldErrors: validation.fieldErrors,
      });
      return;
    }

    const targetId = resetPwTarget.id;
    const payload = validation.value;
    setResetPwError(null);
    setResetPwFieldErrors([]);

    await runSingleFlightMutation(async () => {
      try {
        const res = await adminUserLifecycleSimulation.resetUserPassword(
          targetId,
          payload,
          simulationActor
        );
        clearResetPasswordFields();
        setResetPwTarget(null);
        refreshAfterMutation(res.user_id, res.message, res.warnings);
      } catch (err: unknown) {
        clearResetPasswordFields();
        setSimulationActor(
          adminUserLifecycleSimulation.getCurrentSimulationActor(caps.canSimulateUserLifecycle)
        );
        if (err instanceof ApiClientError && err.isAborted) {
          return;
        }
        const mapped = mapAdminError(err, "Không thể mô phỏng đặt lại mật khẩu.");
        setResetPwError(mapped);
        setResetPwFieldErrors(mapped.fieldErrors);
      }
    });
  };

  // Filter handlers
  const handleApplyFilters = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setAppliedQuery({
      search: searchDraft.trim() || undefined,
      role_code: roleDraft || undefined,
      is_active: activeDraft === "all" ? null : activeDraft === "true",
    });
  };

  const handleResetFilters = () => {
    setSearchDraft("");
    setRoleDraft("");
    setActiveDraft("all");
    setAppliedQuery({});
  };

  const columns = useMemo<readonly DataTableColumn<AdminUserRecord>[]>(
    () => [
      {
        key: "id",
        header: "ID",
        width: "70px",
        render: (row) => <span className="mono">#{row.id}</span>,
      },
      {
        key: "identity",
        header: "Nhân sự & Email (Giả lập)",
        render: (row) => {
          const isSimActor = isSameActorIdentity(row, simulationActor);
          return (
            <div className="mip-admin-cell-stack">
              <div style={{ display: "flex", gap: "var(--space-2)", alignItems: "center", flexWrap: "wrap" }}>
                <strong>{row.full_name}</strong>
                {isSimActor && <Badge variant="info">Tác nhân mô phỏng (#{SIMULATION_ACTOR.id})</Badge>}
              </div>
              <span className="mono mip-admin-cell-muted">{row.email}</span>
            </div>
          );
        },
      },
      {
        key: "role",
        header: "Vai trò",
        render: (row) => (
          <div className="mip-admin-cell-stack">
            <Badge variant="primary">
              <span className="mono">{row.role_code}</span>
            </Badge>
            <span className="mip-admin-cell-muted">{row.role_name}</span>
          </div>
        ),
      },
      {
        key: "status",
        header: "Trạng thái",
        render: (row) =>
          row.is_locked ? (
            <Badge variant="danger">Đang bị khóa</Badge>
          ) : row.is_active ? (
            <Badge variant="success">Hoạt động</Badge>
          ) : (
            <Badge variant="neutral">Ngừng kích hoạt</Badge>
          ),
      },
      {
        key: "employee",
        header: "Mã nhân viên",
        render: (row) => <span className="mono">{row.employee_code ?? "—"}</span>,
      },
      {
        key: "last_login",
        header: "Đăng nhập gần nhất",
        align: "right",
        render: (row) => (
          <span className="mono mip-admin-cell-muted">{formatDateTimeShort(row.last_login_at)}</span>
        ),
      },
      {
        key: "action",
        header: "Thao tác",
        align: "right",
        render: (row) => (
          <div
            style={{ display: "inline-flex", gap: "var(--space-2)", justifyContent: "flex-end", flexWrap: "wrap" }}
            onClick={(e) => e.stopPropagation()}
          >
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => openUserDetail(row.id)}
            >
              Chi tiết
            </button>
            {simUi.canExecuteMutations && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => openEditModal(row)}
                disabled={isMutating}
              >
                Sửa
              </button>
            )}
          </div>
        ),
      },
    ],
    [isMutating, openEditModal, openUserDetail, simUi.canExecuteMutations, simulationActor]
  );

  if (!caps.canReadUsers) {
    return (
      <AccessDeniedState
        moduleLabel="Users Directory (iam:user:manage)"
        roleCode={user?.role_code ?? null}
        backHref="/internal/admin"
        backLabel="Quay về Admin Overview"
      />
    );
  }

  const activeCount = users.filter((u) => u.is_active).length;
  const lockedCount = users.filter((u) => u.is_locked).length;
  const detailIsSimActor = detailRecord ? isSameActorIdentity(detailRecord, simulationActor) : false;
  const detailCanUnlock = detailRecord
    ? detailRecord.is_locked || detailRecord.failed_login_attempts > 0
    : false;

  // Build ConfirmDialog presentation props for Activate / Deactivate / Unlock / Change Role
  const confirmDialogConfig = (() => {
    if (!confirmState) return null;
    if (confirmState.kind === "activate") {
      return {
        title: `Mô phỏng kích hoạt tài khoản #${confirmState.target.id}`,
        description: `Kích hoạt lại tài khoản ${confirmState.target.email} trong phiên mô phỏng ngoại tuyến.`,
        confirmLabel: "Xác nhận kích hoạt (Mô phỏng)",
        tone: "default" as const,
        body: (
          <div className="stack-sm">
            <InlineFeedback
              variant="info"
              title="Tác động mô phỏng"
              message="Thao tác kích hoạt mô phỏng sẽ đặt is_active = true đồng thời xóa trạng thái khóa (locked_until = null, failed_login_attempts = 0) trong bộ nhớ cục bộ. Không có yêu cầu API ghi nào được gửi tới máy chủ."
            />
          </div>
        ),
      };
    }
    if (confirmState.kind === "deactivate") {
      return {
        title: `Mô phỏng vô hiệu hóa tài khoản #${confirmState.target.id}`,
        description: `Ngừng kích hoạt tài khoản ${confirmState.target.email} trong phiên mô phỏng ngoại tuyến.`,
        confirmLabel: "Xác nhận vô hiệu hóa (Mô phỏng)",
        tone: "danger" as const,
        body: (
          <div className="stack-sm">
            <InlineFeedback
              variant="warning"
              title="Cảnh báo thu hồi phiên & hồ sơ Employee"
              message="Trên môi trường vận hành thực tế, vô hiệu hóa tài khoản sẽ lập tức thu hồi toàn bộ phiên đăng nhập đang hoạt động. Ở chế độ mô phỏng này, thay đổi không ảnh hưởng tới phiên đăng nhập thật và không tự động thay đổi hồ sơ nhân viên liên kết."
            />
          </div>
        ),
      };
    }
    if (confirmState.kind === "unlock") {
      return {
        title: `Mô phỏng mở khóa tài khoản #${confirmState.target.id}`,
        description: `Mở khóa tài khoản ${confirmState.target.email} trong phiên mô phỏng ngoại tuyến.`,
        confirmLabel: "Xác nhận mở khóa (Mô phỏng)",
        tone: "default" as const,
        body: (
          <div className="stack-sm">
            <InlineFeedback
              variant="info"
              title="Đặt lại trạng thái khóa mô phỏng"
              message={`Tài khoản hiện có ${confirmState.target.failed_login_attempts} lần đăng nhập sai. Xác nhận sẽ đặt lại failed_login_attempts = 0 và xóa thời điểm khóa (locked_until = null) trong bộ nhớ mô phỏng cục bộ.`}
            />
          </div>
        ),
      };
    }
    const risk = evaluateRoleChangeRisk(
      confirmState.target,
      confirmState.nextRole,
      simulationActor
    );
    return {
      title: `Xác nhận đổi vai trò tài khoản #${confirmState.target.id} (Mô phỏng)`,
      description: `Thay đổi vai trò cho ${confirmState.target.email} trong bộ nhớ mô phỏng cục bộ.`,
      confirmLabel: "Xác nhận đổi vai trò (Mô phỏng)",
      tone: (risk.isSelfDemotion || risk.isDemotionFromAdmin || risk.isEscalationToAdmin
        ? "danger"
        : "default") as "default" | "danger",
      body: (
        <div className="stack-sm">
          <div className="mip-admin-detail-section">
            <p className="mip-admin-section-subtitle">Thay đổi vai trò dự kiến (Diff)</p>
            <div style={{ display: "flex", alignItems: "center", gap: "var(--space-2)", flexWrap: "wrap" }}>
              <Badge variant="neutral">
                <span className="mono">{confirmState.target.role_code}</span>
              </Badge>
              <span aria-hidden="true">→</span>
              <Badge variant="primary">
                <span className="mono">{confirmState.nextRole}</span>
              </Badge>
            </div>
          </div>
          <InlineFeedback
            variant="warning"
            title="Cảnh báo thay đổi phạm vi quyền hạn"
            message="Việc thay đổi vai trò sẽ thay thế toàn bộ tập quyền hiệu lực (permissions) của tài khoản theo danh mục 4 vai trò chuẩn. Trong chế độ mô phỏng, thay đổi chỉ áp dụng trên bộ nhớ cục bộ."
          />
          {risk.isSelfDemotion && (
            <InlineFeedback
              variant="error"
              title="CẢNH BÁO RỦI RO CAO — TỰ HẠ QUYỀN TÁC NHÂN MÔ PHỎNG ADMIN"
              message={`Bạn đang mô phỏng hạ quyền chính tác nhân mô phỏng cố định (${SIMULATION_ACTOR.email}, #${SIMULATION_ACTOR.id}) từ ADMIN xuống vai trò thấp hơn. Trong hệ thống thực tế, tự hạ quyền sẽ khiến quản trị viên mất quyền ngay ở yêu cầu tiếp theo (không ảnh hưởng tài khoản đăng nhập thật).`}
            />
          )}
          {risk.isSelfChange && !risk.isSelfDemotion && (
            <InlineFeedback
              variant="warning"
              title="Đang thao tác trên tác nhân mô phỏng hiện tại"
              message={`Tài khoản mục tiêu trùng với tác nhân mô phỏng cố định (${SIMULATION_ACTOR.email}, #${SIMULATION_ACTOR.id}). Hãy kiểm tra kỹ trước khi xác nhận.`}
            />
          )}
        </div>
      ),
    };
  })();

  const fieldErrorFor = (
    errors: readonly ValidationFieldError[],
    field: string
  ): string | undefined => errors.find((e) => e.field === field)?.message;

  return (
    <div className="stack-lg">
      <PageHeader
        title="Tài khoản người dùng"
        subtitle="Quản lý danh sách tài khoản đăng nhập, phân công vai trò và trạng thái kích hoạt nhân sự nội bộ."
        actions={
          <div style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap" }}>
            {simUi.canExecuteMutations && (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={openCreateModal}
                disabled={isMutating}
              >
                + Tạo tài khoản mới
              </button>
            )}
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => setReloadNonce((n) => n + 1)}
              disabled={isLoading || isMutating}
            >
              {isLoading ? "Đang tải..." : "Làm mới"}
            </button>
          </div>
        }
      />

      <AdminSimulationBanner
        title="SIMULATION MODE — CHANGES ARE NOT SAVED TO SERVER"
        description="Users Directory đang chạy hoàn toàn ngoại tuyến trong bộ nhớ trình duyệt với dữ liệu tài khoản giả lập (*.example.invalid). Mọi thao tác vòng đời User được đồng bộ tức thì với Employees và ma trận Role-Permission mô phỏng, nhưng không gửi API ghi, không lưu cơ sở dữ liệu và không tạo bản ghi Audit Log máy chủ."
        metaLabel={`Offline Simulation · In-Memory Only · Actor #${SIMULATION_ACTOR.id} (${simUi.syntheticActorRoleCode ?? "UNAVAILABLE"})`}
        onResetSimulation={simUi.canResetSimulation ? handleResetSimulation : undefined}
        isBusy={isLoading || isMutating}
      />

      {simUi.isSyntheticActorDemoted && (
        <InlineFeedback
          variant="warning"
          title={`Tác nhân mô phỏng (#${SIMULATION_ACTOR.id}) không còn quyền iam:user:manage`}
          message={`Tác nhân mô phỏng cố định (${SIMULATION_ACTOR.email}) hiện đang ở vai trò ${simUi.syntheticActorRoleCode ?? "không hoạt động"} và không còn quyền iam:user:manage. Toàn bộ thao tác ghi mô phỏng đã bị ẩn/khóa; danh bạ Users Directory vẫn giữ chế độ chỉ đọc theo quyền đăng nhập thật. Nhấn "Khôi phục dữ liệu mô phỏng ban đầu" ở trên để khôi phục tác nhân ADMIN ban đầu.`}
        />
      )}

      {actionNotice && (
        <InlineFeedback
          variant={actionNotice.variant}
          title={actionNotice.title}
          message={actionNotice.message}
        />
      )}

      <div className="mip-dash-kpi-grid-4">
        <KpiCard
          label="Tài khoản mô phỏng"
          value={isLoading ? "..." : formatInteger(users.length)}
          helperText="Dữ liệu tổng hợp trong bộ nhớ (không lưu máy chủ)"
        />
        <KpiCard label="Đang hoạt động" value={isLoading ? "..." : formatInteger(activeCount)} />
        <KpiCard
          label="Ngừng kích hoạt"
          value={isLoading ? "..." : formatInteger(users.length - activeCount)}
        />
        <KpiCard
          label="Đang bị khóa (Locked)"
          value={isLoading ? "..." : formatInteger(lockedCount)}
          badge={lockedCount > 0 ? <Badge variant="danger">Cần lưu ý</Badge> : undefined}
        />
      </div>

      <form onSubmit={handleApplyFilters}>
        <FilterBar
          ariaLabel="Lọc danh sách tài khoản nhân sự mô phỏng"
          actions={
            <>
              <button type="submit" className="btn btn-primary btn-sm" disabled={isLoading}>
                Áp dụng bộ lọc
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={handleResetFilters}
                disabled={isLoading}
              >
                Đặt lại
              </button>
            </>
          }
        >
          <FilterGroup label="Tìm theo email hoặc họ tên" htmlFor="admin-users-search">
            <input
              id="admin-users-search"
              type="search"
              className="form-input mip-crm-input-compact"
              value={searchDraft}
              onChange={(e) => setSearchDraft(e.target.value)}
              placeholder="VD: example.invalid hoặc Synthetic..."
            />
          </FilterGroup>

          <FilterGroup label="Vai trò (role_code)" htmlFor="admin-users-role">
            <select
              id="admin-users-role"
              className="form-input mip-crm-select-compact"
              value={roleDraft}
              onChange={(e) => setRoleDraft(e.target.value as UserRole | "")}
            >
              <option value="">Tất cả 4 vai trò</option>
              {CANONICAL_ROLES.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          </FilterGroup>

          <FilterGroup label="Trạng thái kích hoạt" htmlFor="admin-users-active">
            <select
              id="admin-users-active"
              className="form-input mip-crm-select-compact"
              value={activeDraft}
              onChange={(e) => setActiveDraft(e.target.value as ActiveFilterOption)}
            >
              <option value="all">Tất cả</option>
              <option value="true">Đang hoạt động (is_active = true)</option>
              <option value="false">Ngừng kích hoạt (is_active = false)</option>
            </select>
          </FilterGroup>
        </FilterBar>
      </form>

      {listError && (
        <AdminErrorBanner error={listError} onRetry={() => setReloadNonce((n) => n + 1)} />
      )}

      <DataTable
        columns={columns}
        rows={users}
        getRowKey={(row) => row.id}
        isLoading={isLoading}
        ariaLabel="Bảng danh sách tài khoản nhân sự nội bộ (Chế độ mô phỏng)"
        emptyTitle="Không tìm thấy tài khoản mô phỏng phù hợp"
        emptyDescription="Danh sách giả lập cục bộ trả về 0 tài khoản khớp bộ lọc hiện tại."
        onRowClick={(row) => openUserDetail(row.id)}
      />

      {/* User Detail & Lifecycle Actions Drawer */}
      <Drawer
        isOpen={selectedUserId !== null}
        title={
          detailRecord
            ? `Chi tiết tài khoản #${detailRecord.id} — ${detailRecord.full_name}`
            : selectedUserId !== null
              ? `Chi tiết tài khoản #${selectedUserId}`
              : "Chi tiết tài khoản"
        }
        description="SIMULATION MODE — Dữ liệu cục bộ trong bộ nhớ (không lưu lên máy chủ, không hiển thị mật khẩu hay chuỗi băm xác thực)."
        size="md"
        onClose={closeDetailDrawer}
      >
        {isLoadingDetail && (
          <div className="stack-md" role="status" aria-busy="true">
            <SkeletonBlock height="80px" />
            <SkeletonBlock height="120px" />
          </div>
        )}

        {!isLoadingDetail && detailError && (
          <AdminErrorBanner
            error={detailError}
            onRetry={selectedUserId !== null ? () => openUserDetail(selectedUserId) : undefined}
          />
        )}

        {!isLoadingDetail && !detailError && detailRecord && (
          <div className="stack-md">
            {simUi.canExecuteMutations ? (
              <div className="mip-admin-detail-section">
                <h3 className="mip-admin-section-subtitle">
                  Thao tác vòng đời tài khoản (Mô phỏng ngoại tuyến)
                </h3>
                <div style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => openEditModal(detailRecord)}
                    disabled={isMutating}
                  >
                    Cập nhật thông tin
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => openRolePickerModal(detailRecord)}
                    disabled={isMutating}
                  >
                    Đổi vai trò
                  </button>
                  {detailRecord.is_active ? (
                    <button
                      type="button"
                      className="btn mip-ui-btn-danger btn-sm"
                      onClick={() => {
                        setConfirmError(null);
                        setConfirmState({ kind: "deactivate", target: detailRecord });
                      }}
                      disabled={isMutating || detailIsSimActor}
                      title={
                        detailIsSimActor
                          ? `Không thể tự vô hiệu hóa tác nhân mô phỏng hiện tại (${SIMULATION_ACTOR.email})`
                          : "Mô phỏng vô hiệu hóa tài khoản"
                      }
                    >
                      {detailIsSimActor
                        ? "Vô hiệu hóa (Bị khóa với tác nhân mô phỏng)"
                        : "Vô hiệu hóa"}
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={() => {
                        setConfirmError(null);
                        setConfirmState({ kind: "activate", target: detailRecord });
                      }}
                      disabled={isMutating}
                    >
                      Kích hoạt lại
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => {
                      setConfirmError(null);
                      setConfirmState({ kind: "unlock", target: detailRecord });
                    }}
                    disabled={isMutating || !detailCanUnlock}
                    title={
                      detailCanUnlock
                        ? "Mô phỏng mở khóa và đặt lại số lần đăng nhập sai"
                        : "Tài khoản hiện không bị khóa"
                    }
                  >
                    Mở khóa tài khoản
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => openResetPasswordModal(detailRecord)}
                    disabled={isMutating}
                  >
                    Đặt lại mật khẩu
                  </button>
                </div>
                {detailIsSimActor && (
                  <p className="mip-admin-cell-muted" style={{ marginTop: "var(--space-2)" }}>
                    Lưu ý bảo vệ: Nút tự vô hiệu hóa bị khóa đối với tác nhân mô phỏng cố định (
                    <span className="mono">{SIMULATION_ACTOR.email}</span>, #{SIMULATION_ACTOR.id}) — độc lập với tài khoản đăng nhập thật.
                  </p>
                )}
              </div>
            ) : simUi.isSyntheticActorDemoted ? (
              <InlineFeedback
                variant="warning"
                title="Chế độ chỉ đọc — Tác nhân mô phỏng đã mất quyền iam:user:manage"
                message={`Tác nhân mô phỏng (${SIMULATION_ACTOR.email}, hiện tại: ${simUi.syntheticActorRoleCode ?? "không hoạt động"}) không còn quyền iam:user:manage nên toàn bộ thao tác ghi mô phỏng đã bị tắt. Hãy khôi phục dữ liệu mô phỏng ban đầu để thử nghiệm lại với vai trò ADMIN.`}
              />
            ) : null}

            <div className="mip-admin-detail-section">
              <h3 className="mip-admin-section-subtitle">Thông tin định danh & Liên kết nhân viên</h3>
              <dl className="mip-crm-dl">
                <div>
                  <dt>User ID</dt>
                  <dd className="mono">#{detailRecord.id}</dd>
                </div>
                <div>
                  <dt>Họ và tên</dt>
                  <dd>{detailRecord.full_name}</dd>
                </div>
                <div>
                  <dt>Email nội bộ (Giả lập)</dt>
                  <dd className="mono">{detailRecord.email}</dd>
                </div>
                <div>
                  <dt>Số điện thoại</dt>
                  <dd className="mono">{detailRecord.phone ?? "—"}</dd>
                </div>
                <div>
                  <dt>Vai trò (role_code)</dt>
                  <dd>
                    <Badge variant="primary">
                      <span className="mono">{detailRecord.role_code}</span>
                    </Badge>{" "}
                    <span>({detailRecord.role_name})</span>
                  </dd>
                </div>
                <div>
                  <dt>Hồ sơ nhân viên liên kết</dt>
                  <dd className="mono">
                    {detailRecord.employee_code
                      ? `${detailRecord.employee_code} (ID #${detailRecord.employee_id ?? "—"})`
                      : "Chưa liên kết"}
                  </dd>
                </div>
              </dl>
            </div>

            <div className="mip-admin-detail-section">
              <h3 className="mip-admin-section-subtitle">Siêu dữ liệu bảo mật tài khoản (Mô phỏng)</h3>
              <dl className="mip-crm-dl">
                <div>
                  <dt>Kích hoạt (is_active)</dt>
                  <dd>
                    <Badge variant={detailRecord.is_active ? "success" : "neutral"}>
                      {detailRecord.is_active ? "TRUE" : "FALSE"}
                    </Badge>
                  </dd>
                </div>
                <div>
                  <dt>Khóa bảo mật (is_locked)</dt>
                  <dd>
                    <Badge variant={detailRecord.is_locked ? "danger" : "success"}>
                      {detailRecord.is_locked ? "LOCKED" : "UNLOCKED"}
                    </Badge>
                  </dd>
                </div>
                <div>
                  <dt>Số lần đăng nhập sai</dt>
                  <dd className="mono">{detailRecord.failed_login_attempts}</dd>
                </div>
                <div>
                  <dt>Khóa đến (locked_until)</dt>
                  <dd className="mono">{formatDateTimeShort(detailRecord.locked_until)}</dd>
                </div>
                <div>
                  <dt>Đăng nhập gần nhất</dt>
                  <dd className="mono">{formatDateTimeShort(detailRecord.last_login_at)}</dd>
                </div>
                <div>
                  <dt>Tạo lúc / Cập nhật lúc</dt>
                  <dd className="mono">
                    {formatDateTimeShort(detailRecord.created_at)} ·{" "}
                    {formatDateTimeShort(detailRecord.updated_at)}
                  </dd>
                </div>
              </dl>
            </div>

            <div className="mip-admin-detail-section">
              <h3 className="mip-admin-section-subtitle">
                Danh sách quyền hiệu lực ({detailRecord.permissions.length})
              </h3>
              {detailRecord.permissions.length === 0 ? (
                <InlineFeedback
                  variant="warning"
                  title="Không có mã quyền nào"
                  message="Danh sách permissions hiện đang rỗng."
                />
              ) : (
                <div className="mip-admin-perm-tags" aria-label="Danh sách mã quyền hiệu lực">
                  {detailRecord.permissions.map((perm) => (
                    <Badge key={perm} variant="neutral">
                      <span className="mono">{perm}</span>
                    </Badge>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </Drawer>

      {/* A. Create User Modal */}
      <Modal
        isOpen={isCreateOpen}
        title="Tạo tài khoản nhân sự nội bộ (Mô phỏng)"
        description="SIMULATION MODE — Tài khoản chỉ được thêm vào bộ nhớ cục bộ trong phiên hiện tại, không lưu lên máy chủ."
        size="md"
        closeOnBackdrop={!isMutating}
        closeOnEscape={!isMutating}
        onClose={closeCreateModal}
        footer={
          <>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={closeCreateModal}
              disabled={isMutating}
            >
              Hủy
            </button>
            <button
              type="submit"
              form="admin-sim-create-user-form"
              className="btn btn-primary btn-sm"
              disabled={isMutating}
              aria-busy={isMutating}
            >
              {isMutating ? "Đang mô phỏng..." : "Tạo tài khoản (Mô phỏng)"}
            </button>
          </>
        }
      >
        <form id="admin-sim-create-user-form" className="stack-md" onSubmit={handleCreateSubmit}>
          {createError && <AdminErrorBanner error={createError} />}

          <div className="form-group">
            <label htmlFor="sim-create-email" className="form-label">
              Email giả lập (bắt buộc kết thúc bằng .example.invalid)
            </label>
            <input
              id="sim-create-email"
              type="email"
              className="form-input"
              value={createEmail}
              onChange={(e) => setCreateEmail(e.target.value)}
              placeholder="new.staff@mip-sim.example.invalid"
              autoComplete="off"
              aria-invalid={Boolean(fieldErrorFor(createFieldErrors, "email"))}
              required
            />
            {fieldErrorFor(createFieldErrors, "email") && (
              <span className="mip-admin-cell-muted" role="alert">
                {fieldErrorFor(createFieldErrors, "email")}
              </span>
            )}
          </div>

          <div className="form-group">
            <label htmlFor="sim-create-fullname" className="form-label">
              Họ và tên giả lập (bắt đầu bằng &apos;Synthetic &apos; hoặc &apos;Demo &apos;)
            </label>
            <input
              id="sim-create-fullname"
              type="text"
              className="form-input"
              value={createFullName}
              onChange={(e) => setCreateFullName(e.target.value)}
              placeholder="Synthetic Staff Member"
              aria-invalid={Boolean(fieldErrorFor(createFieldErrors, "full_name"))}
              required
            />
            {fieldErrorFor(createFieldErrors, "full_name") && (
              <span className="mip-admin-cell-muted" role="alert">
                {fieldErrorFor(createFieldErrors, "full_name")}
              </span>
            )}
          </div>

          <div className="form-group">
            <label htmlFor="sim-create-phone" className="form-label">
              Số điện thoại giả lập (tùy chọn, chỉ mẫu +84-000-000-XXX)
            </label>
            <input
              id="sim-create-phone"
              type="tel"
              className="form-input"
              value={createPhone}
              onChange={(e) => setCreatePhone(e.target.value)}
              placeholder="+84-000-000-123"
              aria-invalid={Boolean(fieldErrorFor(createFieldErrors, "phone"))}
            />
            {fieldErrorFor(createFieldErrors, "phone") && (
              <span className="mip-admin-cell-muted" role="alert">
                {fieldErrorFor(createFieldErrors, "phone")}
              </span>
            )}
          </div>

          <div className="form-group">
            <label htmlFor="sim-create-role" className="form-label">
              Vai trò chuẩn (4 vai trò hợp lệ)
            </label>
            <select
              id="sim-create-role"
              className="form-input"
              value={createRoleCode}
              onChange={(e) => setCreateRoleCode(e.target.value as UserRole)}
            >
              {CANONICAL_ROLES.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          </div>

          <InlineFeedback
            variant="warning"
            title="Cảnh báo an toàn mật khẩu mô phỏng"
            message="Chỉ sử dụng mật khẩu giả lập. Không nhập mật khẩu thật của bất kỳ tài khoản nào."
          />

          <div className="form-group">
            <label htmlFor="sim-create-password" className="form-label">
              Mật khẩu giả lập khởi tạo (8–128 ký tự — chỉ kiểm định, không lưu trữ)
            </label>
            <input
              id="sim-create-password"
              type="password"
              className="form-input"
              value={createPassword}
              onChange={(e) => setCreatePassword(e.target.value)}
              autoComplete="new-password"
              aria-invalid={Boolean(fieldErrorFor(createFieldErrors, "password"))}
              required
            />
          </div>

          <div className="form-group">
            <label htmlFor="sim-create-password-confirm" className="form-label">
              Xác nhận mật khẩu giả lập khởi tạo
            </label>
            <input
              id="sim-create-password-confirm"
              type="password"
              className="form-input"
              value={createConfirmPassword}
              onChange={(e) => setCreateConfirmPassword(e.target.value)}
              autoComplete="new-password"
              aria-invalid={Boolean(fieldErrorFor(createFieldErrors, "confirm_password"))}
              required
            />
          </div>

          <label
            htmlFor="admin-user-create-active"
            style={{ display: "inline-flex", alignItems: "center", gap: "var(--space-2)" }}
          >
            <input
              id="admin-user-create-active"
              name="is_active"
              type="checkbox"
              checked={createIsActive}
              onChange={(e) => setCreateIsActive(e.target.checked)}
            />
            <span>Kích hoạt tài khoản ngay khi tạo</span>
          </label>
        </form>
      </Modal>

      {/* B. Update User Modal */}
      <Modal
        isOpen={editTarget !== null}
        title={
          editTarget
            ? `Cập nhật thông tin tài khoản #${editTarget.id} (Mô phỏng)`
            : "Cập nhật tài khoản"
        }
        description="Chỉ gửi các trường thực sự thay đổi (dirty-field detection). Để trống số điện thoại sẽ đặt lại về null."
        size="sm"
        closeOnBackdrop={!isMutating}
        closeOnEscape={!isMutating}
        onClose={closeEditModal}
        footer={
          <>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={closeEditModal}
              disabled={isMutating}
            >
              Hủy
            </button>
            <button
              type="submit"
              form="admin-sim-edit-user-form"
              className="btn btn-primary btn-sm"
              disabled={isMutating || !editDirtyCheck?.hasChanges}
              aria-busy={isMutating}
            >
              {isMutating ? "Đang mô phỏng..." : "Lưu thay đổi (Mô phỏng)"}
            </button>
          </>
        }
      >
        <form id="admin-sim-edit-user-form" className="stack-md" onSubmit={handleEditSubmit}>
          {editError && <AdminErrorBanner error={editError} />}

          {editTarget && (
            <p className="mono mip-admin-cell-muted">
              Email (không thể chỉnh sửa): {editTarget.email}
            </p>
          )}

          <div className="form-group">
            <label htmlFor="sim-edit-fullname" className="form-label">
              Họ và tên giả lập (bắt đầu bằng &apos;Synthetic &apos; hoặc &apos;Demo &apos;)
            </label>
            <input
              id="sim-edit-fullname"
              type="text"
              className="form-input"
              value={editFullName}
              onChange={(e) => setEditFullName(e.target.value)}
              aria-invalid={Boolean(fieldErrorFor(editFieldErrors, "full_name"))}
              required
            />
            {fieldErrorFor(editFieldErrors, "full_name") && (
              <span className="mip-admin-cell-muted" role="alert">
                {fieldErrorFor(editFieldErrors, "full_name")}
              </span>
            )}
          </div>

          <div className="form-group">
            <label htmlFor="sim-edit-phone" className="form-label">
              Số điện thoại giả lập (mẫu +84-000-000-XXX hoặc để trống = null)
            </label>
            <input
              id="sim-edit-phone"
              type="tel"
              className="form-input"
              value={editPhone}
              onChange={(e) => setEditPhone(e.target.value)}
              placeholder="+84-000-000-123 (hoặc để trống = null)"
              aria-invalid={Boolean(fieldErrorFor(editFieldErrors, "phone"))}
            />
            {fieldErrorFor(editFieldErrors, "phone") && (
              <span className="mip-admin-cell-muted" role="alert">
                {fieldErrorFor(editFieldErrors, "phone")}
              </span>
            )}
          </div>

          {editDirtyCheck && editDirtyCheck.ok && !editDirtyCheck.hasChanges && (
            <InlineFeedback
              variant="info"
              message="Chưa có trường nào thay đổi so với giá trị hiện tại — nút lưu đang được khóa để tránh gửi yêu cầu không cần thiết."
            />
          )}
        </form>
      </Modal>

      {/* C (Step 1). Change User Role Picker Modal */}
      <Modal
        isOpen={rolePickerTarget !== null}
        title={
          rolePickerTarget
            ? `Chọn vai trò mới cho tài khoản #${rolePickerTarget.id} (Mô phỏng)`
            : "Đổi vai trò tài khoản"
        }
        description="Bước 1/2: Chọn một trong 4 vai trò chuẩn. Bước tiếp theo sẽ hiển thị hộp thoại xác nhận chi tiết thay đổi quyền."
        size="sm"
        closeOnBackdrop={!isMutating}
        closeOnEscape={!isMutating}
        onClose={closeRolePickerModal}
        footer={
          <>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={closeRolePickerModal}
              disabled={isMutating}
            >
              Hủy
            </button>
            <button
              type="submit"
              form="admin-sim-role-picker-form"
              className="btn btn-primary btn-sm"
              disabled={
                isMutating ||
                !rolePickerTarget ||
                rolePickerValue === rolePickerTarget.role_code
              }
            >
              Tiếp tục tới bước xác nhận
            </button>
          </>
        }
      >
        <form
          id="admin-sim-role-picker-form"
          className="stack-md"
          onSubmit={handleProceedRoleChangeConfirm}
        >
          {rolePickerError && (
            <InlineFeedback variant="warning" title="Chưa thể tiếp tục" message={rolePickerError} />
          )}

          {rolePickerTarget && (
            <div className="mip-admin-detail-section">
              <p className="mip-admin-cell-muted">
                Tài khoản: <span className="mono">{rolePickerTarget.email}</span>
              </p>
              <p className="mip-admin-cell-muted">
                Vai trò hiện tại: <strong className="mono">{rolePickerTarget.role_code}</strong>
              </p>
            </div>
          )}

          <div className="form-group">
            <label htmlFor="sim-change-role-select" className="form-label">
              Vai trò mục tiêu
            </label>
            <select
              id="sim-change-role-select"
              className="form-input"
              value={rolePickerValue}
              onChange={(e) => {
                setRolePickerValue(e.target.value as UserRole);
                setRolePickerError(null);
              }}
            >
              {CANONICAL_ROLES.map((r) => (
                <option key={r} value={r} disabled={rolePickerTarget?.role_code === r}>
                  {r}
                  {rolePickerTarget?.role_code === r ? " (Vai trò hiện tại)" : ""}
                </option>
              ))}
            </select>
          </div>
        </form>
      </Modal>

      {/* C (Step 2), D, E, F. ConfirmDialog for Role Change / Activate / Deactivate / Unlock */}
      {confirmDialogConfig && (
        <ConfirmDialog
          isOpen={confirmState !== null}
          title={confirmDialogConfig.title}
          description={confirmDialogConfig.description}
          confirmLabel={confirmDialogConfig.confirmLabel}
          cancelLabel="Hủy"
          tone={confirmDialogConfig.tone}
          isConfirming={isMutating}
          onConfirm={handleExecuteConfirm}
          onCancel={closeConfirmDialog}
        >
          <div className="stack-sm">
            {confirmError && <AdminErrorBanner error={confirmError} />}
            {confirmDialogConfig.body}
          </div>
        </ConfirmDialog>
      )}

      {/* G. Reset Password Modal */}
      <Modal
        isOpen={resetPwTarget !== null}
        title={
          resetPwTarget
            ? `Đặt lại mật khẩu tài khoản #${resetPwTarget.id} (Mô phỏng)`
            : "Đặt lại mật khẩu"
        }
        description="SIMULATION MODE — Mật khẩu chỉ được kiểm định cú pháp cục bộ, tự động xóa khỏi bộ nhớ ngay sau khi gửi hoặc đóng hộp thoại."
        size="sm"
        closeOnBackdrop={!isMutating}
        closeOnEscape={!isMutating}
        onClose={closeResetPasswordModal}
        footer={
          <>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={closeResetPasswordModal}
              disabled={isMutating}
            >
              Hủy
            </button>
            <button
              type="submit"
              form="admin-sim-reset-pw-form"
              className="btn mip-ui-btn-danger btn-sm"
              disabled={isMutating}
              aria-busy={isMutating}
            >
              {isMutating ? "Đang mô phỏng..." : "Xác nhận đặt lại mật khẩu (Mô phỏng)"}
            </button>
          </>
        }
      >
        <form id="admin-sim-reset-pw-form" className="stack-md" onSubmit={handleResetPasswordSubmit}>
          {resetPwError && <AdminErrorBanner error={resetPwError} />}

          <InlineFeedback
            variant="warning"
            title="Cảnh báo phiên hoạt động & phạm vi mô phỏng"
            message="Trên môi trường vận hành thực tế, thao tác đặt lại mật khẩu sẽ thu hồi toàn bộ phiên đăng nhập đang hoạt động. Ở chế độ mô phỏng này, mật khẩu thật không bị thay đổi. Vui lòng chỉ nhập mật khẩu giả lập."
          />

          {resetPwTarget && isSameActorIdentity(resetPwTarget, simulationActor) && (
            <InlineFeedback
              variant="error"
              title="Cảnh báo thao tác trên tác nhân mô phỏng hiện tại"
              message={`Tài khoản mục tiêu trùng với tác nhân mô phỏng (${SIMULATION_ACTOR.email}, #${SIMULATION_ACTOR.id}). Trên môi trường thực tế, tự đặt lại mật khẩu sẽ khiến phiên hiện tại bị thu hồi ngay lập tức.`}
            />
          )}

          <div className="form-group">
            <label htmlFor="sim-reset-new-password" className="form-label">
              Mật khẩu mới (8–128 ký tự)
            </label>
            <input
              id="sim-reset-new-password"
              type="password"
              className="form-input"
              value={resetNewPassword}
              onChange={(e) => setResetNewPassword(e.target.value)}
              autoComplete="new-password"
              aria-invalid={Boolean(fieldErrorFor(resetPwFieldErrors, "new_password"))}
              required
            />
          </div>

          <div className="form-group">
            <label htmlFor="sim-reset-confirm-password" className="form-label">
              Xác nhận mật khẩu mới
            </label>
            <input
              id="sim-reset-confirm-password"
              type="password"
              className="form-input"
              value={resetConfirmPassword}
              onChange={(e) => setResetConfirmPassword(e.target.value)}
              autoComplete="new-password"
              aria-invalid={Boolean(fieldErrorFor(resetPwFieldErrors, "confirm_password"))}
              required
            />
          </div>
        </form>
      </Modal>
    </div>
  );
};

export default AdminUsersPage;
