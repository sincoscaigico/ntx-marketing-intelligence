import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AccessDeniedState,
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
  AdminEmployeeRecord,
  AdminSimulationActor,
  AdminUserRecord,
} from "../../../types/admin";
import { ApiClientError, type ValidationFieldError } from "../../../types/api";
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
  adminEmployeeSimulation,
  buildUpdateEmployeeDirtyPayload,
  deriveEmployeeManagementUiPermissions,
  validateCreateEmployeeForm,
  validateEmployeeCodeUniqueness,
} from "../simulation/adminEmployeeSimulation";
import { resetAllAdminSimulations } from "../simulation/adminSimulationCoordinator";

type BoolFilter = "all" | "true" | "false";

function findFieldError(
  errors: readonly ValidationFieldError[],
  field: string
): string | null {
  const match = errors.find((e) => e.field === field);
  return match ? match.message : null;
}

export const AdminEmployeesPage: React.FC = () => {
  const { user } = useAuth();
  const { pushToast } = useToast();
  const caps = useMemo(() => getAdminCapabilities(user), [user]);

  // Directory list state (offline in-memory simulation — zero live backend calls)
  const [employees, setEmployees] = useState<readonly AdminEmployeeRecord[]>([]);
  const [eligibleUsers, setEligibleUsers] = useState<readonly AdminUserRecord[]>([]);
  const [linkedUserActiveMap, setLinkedUserActiveMap] = useState<Readonly<Record<number, boolean>>>(
    () => adminEmployeeSimulation.getLinkedUserActiveMap()
  );
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<AdminErrorInfo | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);

  // Simulator-state-aware synthetic actor (fixed synthetic #1 — decoupled from real auth ID/email)
  const [simulationActor, setSimulationActor] = useState<AdminSimulationActor | null>(() =>
    adminEmployeeSimulation.getCurrentSimulationActor(caps.canSimulateEmployeeManagement)
  );

  useEffect(() => {
    setSimulationActor(
      adminEmployeeSimulation.getCurrentSimulationActor(caps.canSimulateEmployeeManagement)
    );
  }, [caps.canSimulateEmployeeManagement, reloadNonce]);

  const empUi = useMemo(
    () => deriveEmployeeManagementUiPermissions(caps.canSimulateEmployeeManagement, simulationActor),
    [caps.canSimulateEmployeeManagement, simulationActor]
  );

  // Client-side filters (matches backend GET /api/v1/admin/employees unpaginated contract)
  const [searchText, setSearchText] = useState("");
  const [departmentFilter, setDepartmentFilter] = useState("");
  const [availableFilter, setAvailableFilter] = useState<BoolFilter>("all");
  const [activeFilter, setActiveFilter] = useState<BoolFilter>("all");

  // Abort-safe list request tracking
  const listAbortRef = useRef<AbortController | null>(null);
  const listEpochRef = useRef(0);

  // Employee Detail Drawer state (abort-safe in-memory lookup)
  const [selectedEmployeeId, setSelectedEmployeeId] = useState<number | null>(null);
  const [detailRecord, setDetailRecord] = useState<AdminEmployeeRecord | null>(null);
  const [isLoadingDetail, setIsLoadingDetail] = useState(false);
  const [detailError, setDetailError] = useState<AdminErrorInfo | null>(null);
  const detailAbortRef = useRef<AbortController | null>(null);
  const detailEpochRef = useRef(0);

  // Single-flight mutation lock (prevents duplicate concurrent submissions)
  const isMutatingRef = useRef(false);
  const [isMutating, setIsMutating] = useState(false);
  const [actionNotice, setActionNotice] = useState<{
    readonly variant: "success" | "warning";
    readonly title: string;
    readonly message: string;
  } | null>(null);

  // 1. Create Employee Modal state
  const [isCreateOpen, setIsCreateOpen] = useState(false);
  const [createUserId, setCreateUserId] = useState("");
  const [createEmployeeCode, setCreateEmployeeCode] = useState("");
  const [createFullName, setCreateFullName] = useState("");
  const [createDepartment, setCreateDepartment] = useState("");
  const [createJobTitle, setCreateJobTitle] = useState("");
  const [createPhone, setCreatePhone] = useState("");
  const [createMaxActiveLeads, setCreateMaxActiveLeads] = useState("20");
  const [createIsAvailable, setCreateIsAvailable] = useState(true);
  const [createError, setCreateError] = useState<AdminErrorInfo | null>(null);
  const [createFieldErrors, setCreateFieldErrors] = useState<readonly ValidationFieldError[]>([]);

  // 2. Update Employee Modal state
  const [editTarget, setEditTarget] = useState<AdminEmployeeRecord | null>(null);
  const [editFullName, setEditFullName] = useState("");
  const [editDepartment, setEditDepartment] = useState("");
  const [editJobTitle, setEditJobTitle] = useState("");
  const [editPhone, setEditPhone] = useState("");
  const [editMaxActiveLeads, setEditMaxActiveLeads] = useState("20");
  const [editIsAvailable, setEditIsAvailable] = useState(true);
  const [editIsActive, setEditIsActive] = useState(true);
  const [editError, setEditError] = useState<AdminErrorInfo | null>(null);
  const [editFieldErrors, setEditFieldErrors] = useState<readonly ValidationFieldError[]>([]);

  // Load directory + eligible users from in-memory Employee simulator
  useEffect(() => {
    if (!caps.canReadEmployees) {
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
    setError(null);

    adminEmployeeSimulation
      .listEmployees(controller.signal)
      .then((res) => {
        if (
          !isActiveFetchRequest(listAbortRef.current, controller, listEpochRef.current, requestEpoch)
        ) {
          return;
        }
        setEmployees(res.data);
        setEligibleUsers(adminEmployeeSimulation.listEligibleUsersForEmployee());
        setLinkedUserActiveMap(adminEmployeeSimulation.getLinkedUserActiveMap());
      })
      .catch((err: unknown) => {
        if (
          !isActiveFetchRequest(listAbortRef.current, controller, listEpochRef.current, requestEpoch)
        ) {
          return;
        }
        setEmployees([]);
        setEligibleUsers([]);
        setLinkedUserActiveMap({});
        setError(mapAdminError(err, "Không thể tải danh sách hồ sơ nhân viên mô phỏng."));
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
  }, [caps.canReadEmployees, reloadNonce]);

  // Abort detail lookup on unmount
  useEffect(() => {
    return () => {
      const pending = detailAbortRef.current;
      detailAbortRef.current = null;
      pending?.abort();
    };
  }, []);

  const loadEmployeeDetail = useCallback((employeeId: number) => {
    detailEpochRef.current += 1;
    const requestEpoch = detailEpochRef.current;
    const prev = detailAbortRef.current;
    const controller = new AbortController();
    detailAbortRef.current = controller;
    prev?.abort();

    setIsLoadingDetail(true);
    setDetailError(null);

    adminEmployeeSimulation
      .getEmployeeDetail(employeeId, controller.signal)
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
        setDetailError(mapAdminError(err, "Không thể tải chi tiết hồ sơ nhân viên mô phỏng."));
      })
      .finally(() => {
        if (detailAbortRef.current === controller) {
          detailAbortRef.current = null;
          if (detailEpochRef.current === requestEpoch && !controller.signal.aborted) {
            setIsLoadingDetail(false);
          }
        }
      });
  }, []);

  const openEmployeeDetail = useCallback(
    (employeeId: number) => {
      setSelectedEmployeeId(employeeId);
      setDetailRecord(null);
      loadEmployeeDetail(employeeId);
    },
    [loadEmployeeDetail]
  );

  const closeDetailDrawer = useCallback(() => {
    const pending = detailAbortRef.current;
    detailAbortRef.current = null;
    pending?.abort();
    setSelectedEmployeeId(null);
    setDetailRecord(null);
    setDetailError(null);
    setIsLoadingDetail(false);
  }, []);

  const runSingleFlightMutation = useCallback(async (work: () => Promise<void>) => {
    if (isMutatingRef.current) return;
    isMutatingRef.current = true;
    setIsMutating(true);
    try {
      await work();
    } finally {
      isMutatingRef.current = false;
      setIsMutating(false);
    }
  }, []);

  const refreshAfterMutation = useCallback(
    (affectedEmployeeId: number | null, message: string, warnings: readonly string[]) => {
      const nextActor = adminEmployeeSimulation.getCurrentSimulationActor(
        caps.canSimulateEmployeeManagement
      );
      setSimulationActor(nextActor);
      setEligibleUsers(adminEmployeeSimulation.listEligibleUsersForEmployee());
      setLinkedUserActiveMap(adminEmployeeSimulation.getLinkedUserActiveMap());
      setReloadNonce((n) => n + 1);

      if (affectedEmployeeId !== null && selectedEmployeeId === affectedEmployeeId) {
        loadEmployeeDetail(affectedEmployeeId);
      }

      const fullMessage =
        warnings.length > 0 ? `${message} ${warnings.join(" ")}` : message;
      setActionNotice({
        variant: warnings.length > 0 ? "warning" : "success",
        title: "Thao tác mô phỏng hồ sơ nhân viên hoàn tất (chưa lưu máy chủ)",
        message: fullMessage,
      });
      pushToast({
        variant: warnings.length > 0 ? "warning" : "success",
        title: "Simulation Mode",
        message,
      });
    },
    [caps.canSimulateEmployeeManagement, loadEmployeeDetail, pushToast, selectedEmployeeId]
  );

  const handleResetSimulation = useCallback(() => {
    if (!empUi.canResetSimulation || isMutatingRef.current) return;
    resetAllAdminSimulations();
    closeDetailDrawer();
    setIsCreateOpen(false);
    setEditTarget(null);
    setCreateError(null);
    setCreateFieldErrors([]);
    setEditError(null);
    setEditFieldErrors([]);
    setSimulationActor(
      adminEmployeeSimulation.getCurrentSimulationActor(caps.canSimulateEmployeeManagement)
    );
    setEligibleUsers(adminEmployeeSimulation.listEligibleUsersForEmployee());
    setLinkedUserActiveMap(adminEmployeeSimulation.getLinkedUserActiveMap());
    setReloadNonce((n) => n + 1);
    setActionNotice({
      variant: "success",
      title: "Đã khôi phục toàn bộ dữ liệu mô phỏng Admin về trạng thái ban đầu",
      message:
        "Danh sách nhân sự, tài khoản User giả lập và ma trận vai trò–quyền trong bộ nhớ cục bộ đã được đưa về trạng thái gốc ban đầu.",
    });
    pushToast({
      variant: "info",
      title: "Simulation Reset",
      message: "Đã khôi phục đồng bộ toàn bộ dữ liệu mô phỏng Admin về trạng thái gốc.",
    });
  }, [caps.canSimulateEmployeeManagement, closeDetailDrawer, empUi.canResetSimulation, pushToast]);

  // 1. Create Employee Modal handlers

  const openCreateModal = useCallback(() => {
    if (!empUi.canExecuteMutations) return;
    const latestEligible = adminEmployeeSimulation.listEligibleUsersForEmployee();
    setEligibleUsers(latestEligible);
    setCreateUserId(latestEligible[0] ? String(latestEligible[0].id) : "");
    setCreateEmployeeCode("");
    setCreateFullName("");
    setCreateDepartment("");
    setCreateJobTitle("");
    setCreatePhone("");
    setCreateMaxActiveLeads("20");
    setCreateIsAvailable(true);
    setCreateError(null);
    setCreateFieldErrors([]);
    setIsCreateOpen(true);
  }, [empUi.canExecuteMutations]);

  const closeCreateModal = useCallback(() => {
    if (isMutatingRef.current) return;
    setIsCreateOpen(false);
    setCreateError(null);
    setCreateFieldErrors([]);
  }, []);

  const selectedEligibleUser = useMemo(() => {
    const idNum = Number(createUserId);
    if (!Number.isInteger(idNum) || idNum <= 0) return null;
    return eligibleUsers.find((u) => u.id === idNum) ?? null;
  }, [createUserId, eligibleUsers]);

  const handleCreateSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!empUi.canExecuteMutations) return;

    const validation = validateCreateEmployeeForm({
      userId: createUserId,
      employeeCode: createEmployeeCode,
      fullName: createFullName,
      department: createDepartment,
      jobTitle: createJobTitle,
      phone: createPhone,
      maxActiveLeads: createMaxActiveLeads,
      isAvailable: createIsAvailable,
    });

    if (!validation.ok || !validation.value) {
      setCreateFieldErrors(validation.fieldErrors);
      setCreateError({
        status: "validation",
        message: validation.message ?? "Dữ liệu tạo hồ sơ nhân viên không hợp lệ.",
        requestId: null,
        fieldErrors: validation.fieldErrors,
      });
      return;
    }

    const dupErr = validateEmployeeCodeUniqueness(validation.value.employee_code, employees);
    if (dupErr) {
      const fe: readonly ValidationFieldError[] = [
        { field: "employee_code", loc: ["body", "employee_code"], message: dupErr },
      ];
      setCreateFieldErrors(fe);
      setCreateError({
        status: "conflict",
        message: dupErr,
        requestId: null,
        fieldErrors: fe,
      });
      return;
    }

    setCreateError(null);
    setCreateFieldErrors([]);
    const payload = validation.value;

    await runSingleFlightMutation(async () => {
      try {
        const res = await adminEmployeeSimulation.createEmployee(payload, simulationActor);
        setIsCreateOpen(false);
        setSelectedEmployeeId(res.data.id);
        setDetailRecord(res.data);
        refreshAfterMutation(res.data.id, res.message, res.warnings);
      } catch (err: unknown) {
        setSimulationActor(
          adminEmployeeSimulation.getCurrentSimulationActor(caps.canSimulateEmployeeManagement)
        );
        setEligibleUsers(adminEmployeeSimulation.listEligibleUsersForEmployee());
        setLinkedUserActiveMap(adminEmployeeSimulation.getLinkedUserActiveMap());
        if (err instanceof ApiClientError && err.isAborted) {
          return;
        }
        const mapped = mapAdminError(err, "Không thể mô phỏng tạo hồ sơ nhân viên.");
        setCreateError(mapped);
        setCreateFieldErrors(mapped.fieldErrors);
      }
    });
  };

  // 2. Update Employee Modal handlers (dirty-field detection + immutable code)

  const openEditModal = useCallback(
    (target: AdminEmployeeRecord) => {
      if (!empUi.canExecuteMutations) return;
      setEditTarget(target);
      setEditFullName(target.full_name);
      setEditDepartment(target.department);
      setEditJobTitle(target.job_title);
      setEditPhone(target.phone ?? "");
      setEditMaxActiveLeads(String(target.max_active_leads));
      setEditIsAvailable(target.is_available);
      setEditIsActive(target.is_active);
      setEditError(null);
      setEditFieldErrors([]);
    },
    [empUi.canExecuteMutations]
  );

  const closeEditModal = useCallback(() => {
    if (isMutatingRef.current) return;
    setEditTarget(null);
    setEditError(null);
    setEditFieldErrors([]);
  }, []);

  const editDirtyPreview = useMemo(() => {
    if (!editTarget) return null;
    return buildUpdateEmployeeDirtyPayload(editTarget, {
      fullName: editFullName,
      department: editDepartment,
      jobTitle: editJobTitle,
      phone: editPhone,
      maxActiveLeads: editMaxActiveLeads,
      isAvailable: editIsAvailable,
      isActive: editIsActive,
    });
  }, [
    editTarget,
    editFullName,
    editDepartment,
    editJobTitle,
    editPhone,
    editMaxActiveLeads,
    editIsAvailable,
    editIsActive,
  ]);

  const handleUpdateSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!empUi.canExecuteMutations || !editTarget || !editDirtyPreview) return;

    if (!editDirtyPreview.ok) {
      setEditFieldErrors(editDirtyPreview.fieldErrors);
      setEditError({
        status: "validation",
        message: editDirtyPreview.message ?? "Dữ liệu cập nhật hồ sơ nhân viên không hợp lệ.",
        requestId: null,
        fieldErrors: editDirtyPreview.fieldErrors,
      });
      return;
    }

    if (!editDirtyPreview.hasChanges) {
      setEditFieldErrors([]);
      setEditError({
        status: "validation",
        message: "Chưa có trường nào thay đổi so với hồ sơ nhân viên hiện tại.",
        requestId: null,
        fieldErrors: [],
      });
      return;
    }

    setEditError(null);
    setEditFieldErrors([]);
    const targetId = editTarget.id;
    const dirtyPayload = editDirtyPreview.payload;

    await runSingleFlightMutation(async () => {
      try {
        const res = await adminEmployeeSimulation.updateEmployee(
          targetId,
          dirtyPayload,
          simulationActor
        );
        setEditTarget(null);
        refreshAfterMutation(res.data.id, res.message, res.warnings);
      } catch (err: unknown) {
        setSimulationActor(
          adminEmployeeSimulation.getCurrentSimulationActor(caps.canSimulateEmployeeManagement)
        );
        setLinkedUserActiveMap(adminEmployeeSimulation.getLinkedUserActiveMap());
        if (err instanceof ApiClientError && err.isAborted) {
          return;
        }
        const mapped = mapAdminError(err, "Không thể mô phỏng cập nhật hồ sơ nhân viên.");
        setEditError(mapped);
        setEditFieldErrors(mapped.fieldErrors);
      }
    });
  };

  // Derived filter lists & Table columns

  const departments = useMemo(
    () => Array.from(new Set(employees.map((e) => e.department))).sort(),
    [employees]
  );

  const filteredEmployees = useMemo(() => {
    const q = searchText.trim().toLowerCase();
    return employees.filter((emp) => {
      if (departmentFilter && emp.department !== departmentFilter) return false;
      if (availableFilter !== "all" && emp.is_available !== (availableFilter === "true")) {
        return false;
      }
      if (activeFilter !== "all" && emp.is_active !== (activeFilter === "true")) {
        return false;
      }
      if (q) {
        const haystack = [
          emp.employee_code,
          emp.full_name,
          emp.email ?? "",
          emp.job_title,
          emp.department,
        ]
          .join(" ")
          .toLowerCase();
        if (!haystack.includes(q)) return false;
      }
      return true;
    });
  }, [employees, searchText, departmentFilter, availableFilter, activeFilter]);

  const columns = useMemo<readonly DataTableColumn<AdminEmployeeRecord>[]>(
    () => [
      {
        key: "code",
        header: "Mã nhân viên",
        render: (row) => {
          const isLinkedUserInactive = linkedUserActiveMap[row.user_id] === false;
          return (
            <div className="mip-admin-cell-stack">
              <strong className="mono">{row.employee_code}</strong>
              <div style={{ display: "flex", gap: "var(--space-1)", alignItems: "center", flexWrap: "wrap" }}>
                <span className="mono mip-admin-cell-muted">User #{row.user_id}</span>
                {isLinkedUserInactive && <Badge variant="warning">User ngừng kích hoạt</Badge>}
              </div>
            </div>
          );
        },
      },
      {
        key: "identity",
        header: "Họ tên & Liên hệ",
        render: (row) => (
          <div className="mip-admin-cell-stack">
            <strong>{row.full_name}</strong>
            <span className="mono mip-admin-cell-muted">{row.email ?? "Chưa có email liên kết"}</span>
            {row.phone && <span className="mono mip-admin-cell-muted">{row.phone}</span>}
          </div>
        ),
      },
      {
        key: "org",
        header: "Phòng ban & Chức danh",
        render: (row) => (
          <div className="mip-admin-cell-stack">
            <strong>{row.department}</strong>
            <span className="mip-admin-cell-muted">{row.job_title}</span>
          </div>
        ),
      },
      {
        key: "role",
        header: "Vai trò",
        render: (row) =>
          row.role_code ? (
            <Badge variant="primary">
              <span className="mono">{row.role_code}</span>
            </Badge>
          ) : (
            <span className="mono mip-admin-cell-muted">—</span>
          ),
      },
      {
        key: "capacity",
        header: "Giới hạn Lead",
        align: "right",
        render: (row) => <span className="mono">{formatInteger(row.max_active_leads)}</span>,
      },
      {
        key: "availability",
        header: "Tiếp nhận Lead",
        render: (row) =>
          row.is_available ? (
            <Badge variant="success">Sẵn sàng</Badge>
          ) : (
            <Badge variant="warning">Tạm ngưng</Badge>
          ),
      },
      {
        key: "status",
        header: "Trạng thái",
        render: (row) =>
          row.is_active ? (
            <Badge variant="success">Đang làm việc</Badge>
          ) : (
            <Badge variant="neutral">Ngừng hoạt động</Badge>
          ),
      },
      {
        key: "created_at",
        header: "Ngày tạo",
        align: "right",
        render: (row) => (
          <span className="mono mip-admin-cell-muted">{formatDateTimeShort(row.created_at)}</span>
        ),
      },
      {
        key: "actions",
        header: "Hành động",
        align: "right",
        render: (row) => (
          <div
            style={{ display: "inline-flex", gap: "var(--space-2)", flexWrap: "wrap", justifyContent: "flex-end" }}
            onClick={(e) => e.stopPropagation()}
          >
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => openEmployeeDetail(row.id)}
            >
              Chi tiết
            </button>
            {empUi.canExecuteMutations && (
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
    [empUi.canExecuteMutations, isMutating, linkedUserActiveMap, openEditModal, openEmployeeDetail]
  );

  if (!caps.canReadEmployees) {
    return (
      <AccessDeniedState
        moduleLabel="Employees Directory (iam:employee:read)"
        roleCode={user?.role_code ?? null}
        backHref="/internal/admin"
        backLabel="Quay về Admin Overview"
      />
    );
  }

  const createCodeError = findFieldError(createFieldErrors, "employee_code");
  const createUserError = findFieldError(createFieldErrors, "user_id");
  const createFullNameError = findFieldError(createFieldErrors, "full_name");
  const createDeptError = findFieldError(createFieldErrors, "department");
  const createTitleError = findFieldError(createFieldErrors, "job_title");
  const createPhoneError = findFieldError(createFieldErrors, "phone");
  const createLeadsError = findFieldError(createFieldErrors, "max_active_leads");

  const editFullNameError = findFieldError(editFieldErrors, "full_name");
  const editDeptError = findFieldError(editFieldErrors, "department");
  const editTitleError = findFieldError(editFieldErrors, "job_title");
  const editPhoneError = findFieldError(editFieldErrors, "phone");
  const editLeadsError = findFieldError(editFieldErrors, "max_active_leads");

  const dirtyFieldKeys = editDirtyPreview ? Object.keys(editDirtyPreview.payload) : [];

  return (
    <div className="stack-lg">
      <PageHeader
        title="Hồ sơ nhân sự"
        subtitle="Quản lý danh bạ nhân viên nội bộ, phòng ban, chức danh và hạn mức phân công khách hàng tiềm năng."
        actions={
          <div style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap" }}>
            {empUi.canExecuteMutations && (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={openCreateModal}
                disabled={isLoading || isMutating}
              >
                + Tạo hồ sơ nhân sự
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
        description="Employees Directory đang chạy hoàn toàn ngoại tuyến trong bộ nhớ cục bộ với dữ liệu nhân viên giả lập (SIM_EMP_* / *.example.invalid). Chỉ hỗ trợ mô phỏng Tạo và Cập nhật hồ sơ nhân viên (không xóa nhân viên), đồng bộ trạng thái liên kết 1-1 với Users & ma trận Role-Permission, không gọi API ghi và không tạo bản ghi Audit Log máy chủ."
        metaLabel={`Chế độ mô phỏng ngoại tuyến · Bộ nhớ cục bộ · Tác nhân #${SIMULATION_ACTOR.id} (${empUi.syntheticActorRoleCode ?? "UNAVAILABLE"})`}
        onResetSimulation={empUi.canResetSimulation ? handleResetSimulation : undefined}
        isBusy={isLoading || isMutating}
      />

      {empUi.isSyntheticActorUnauthorized && (
        <InlineFeedback
          variant="warning"
          title="Tác nhân mô phỏng đã mất quyền iam:employee:manage"
          message={`Tác nhân mô phỏng cố định (#${SIMULATION_ACTOR.id}, ${SIMULATION_ACTOR.email}, hiện tại: ${empUi.syntheticActorRoleCode ?? "không hoạt động"}) không còn quyền iam:employee:manage (ví dụ sau khi tự hạ vai trò trong Users Directory). Các nút Tạo/Cập nhật Employee đã được ẩn và khóa theo nguyên tắc fail-closed; hãy nhấn "Khôi phục dữ liệu mô phỏng ban đầu" để thử nghiệm lại.`}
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
          label="Tổng hồ sơ nhân viên"
          value={isLoading ? "..." : formatInteger(employees.length)}
          helperText="Mảng đầy đủ trong bộ nhớ mô phỏng (không phân trang)"
        />
        <KpiCard
          label="Hiển thị sau lọc client"
          value={isLoading ? "..." : formatInteger(filteredEmployees.length)}
        />
        <KpiCard
          label="Đang sẵn sàng nhận Lead"
          value={
            isLoading
              ? "..."
              : formatInteger(employees.filter((e) => e.is_active && e.is_available).length)
          }
        />
        <KpiCard
          label="User chưa có hồ sơ NV"
          value={isLoading ? "..." : formatInteger(eligibleUsers.length)}
          helperText="Tài khoản giả lập đủ điều kiện liên kết 1-1"
        />
      </div>

      <FilterBar
        ariaLabel="Lọc danh sách nhân viên (client-side)"
        actions={
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => {
              setSearchText("");
              setDepartmentFilter("");
              setAvailableFilter("all");
              setActiveFilter("all");
            }}
          >
            Đặt lại bộ lọc
          </button>
        }
      >
        <FilterGroup label="Tìm nhanh (mã NV, họ tên, email, chức danh)" htmlFor="admin-emp-search">
          <input
            id="admin-emp-search"
            type="search"
            className="form-input mip-crm-input-compact"
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
            placeholder="VD: SIM_EMP_001 hoặc Sales..."
          />
        </FilterGroup>

        <FilterGroup label="Phòng ban" htmlFor="admin-emp-dept">
          <select
            id="admin-emp-dept"
            className="form-input mip-crm-select-compact"
            value={departmentFilter}
            onChange={(e) => setDepartmentFilter(e.target.value)}
          >
            <option value="">Tất cả phòng ban</option>
            {departments.map((dept) => (
              <option key={dept} value={dept}>
                {dept}
              </option>
            ))}
          </select>
        </FilterGroup>

        <FilterGroup label="Trạng thái tiếp nhận Lead" htmlFor="admin-emp-avail">
          <select
            id="admin-emp-avail"
            className="form-input mip-crm-select-compact"
            value={availableFilter}
            onChange={(e) => setAvailableFilter(e.target.value as BoolFilter)}
          >
            <option value="all">Tất cả</option>
            <option value="true">Sẵn sàng (is_available = true)</option>
            <option value="false">Tạm ngưng (is_available = false)</option>
          </select>
        </FilterGroup>

        <FilterGroup label="Trạng thái làm việc" htmlFor="admin-emp-active">
          <select
            id="admin-emp-active"
            className="form-input mip-crm-select-compact"
            value={activeFilter}
            onChange={(e) => setActiveFilter(e.target.value as BoolFilter)}
          >
            <option value="all">Tất cả</option>
            <option value="true">Đang làm việc (is_active = true)</option>
            <option value="false">Ngừng hoạt động (is_active = false)</option>
          </select>
        </FilterGroup>
      </FilterBar>

      {error && <AdminErrorBanner error={error} onRetry={() => setReloadNonce((n) => n + 1)} />}

      <DataTable
        columns={columns}
        rows={filteredEmployees}
        getRowKey={(row) => row.id}
        onRowClick={(row) => openEmployeeDetail(row.id)}
        isLoading={isLoading}
        ariaLabel="Bảng danh sách hồ sơ nhân viên nội bộ"
        emptyTitle="Không có hồ sơ nhân viên phù hợp"
        emptyDescription="Không tìm thấy hồ sơ nhân viên khớp điều kiện lọc hiện tại."
      />

      {/* ====================================================================
          Employee Detail Drawer
         ==================================================================== */}
      <Drawer
        isOpen={selectedEmployeeId !== null}
        title={
          detailRecord
            ? `${detailRecord.employee_code} — ${detailRecord.full_name}`
            : selectedEmployeeId !== null
              ? `Chi tiết hồ sơ nhân viên #${selectedEmployeeId}`
              : "Chi tiết hồ sơ nhân viên"
        }
        description="SIMULATION MODE — Dữ liệu nhân viên giả lập trong bộ nhớ cục bộ (không lưu lên máy chủ)."
        size="md"
        onClose={closeDetailDrawer}
      >
        {isLoadingDetail && (
          <div className="stack-md" role="status" aria-busy="true">
            <SkeletonBlock height="80px" />
            <SkeletonBlock height="140px" />
          </div>
        )}

        {!isLoadingDetail && detailError && (
          <AdminErrorBanner
            error={detailError}
            onRetry={
              selectedEmployeeId !== null ? () => loadEmployeeDetail(selectedEmployeeId) : undefined
            }
          />
        )}

        {!isLoadingDetail && !detailError && detailRecord && (
          <div className="stack-md">
            {empUi.canExecuteMutations ? (
              <div className="mip-admin-detail-section">
                <h3 className="mip-admin-section-subtitle">
                  Thao tác hồ sơ nhân viên (Mô phỏng ngoại tuyến)
                </h3>
                <div style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    onClick={() => openEditModal(detailRecord)}
                    disabled={isMutating}
                  >
                    Cập nhật hồ sơ nhân viên
                  </button>
                </div>
                <p className="mip-admin-cell-muted" style={{ marginTop: "var(--space-2)" }}>
                  Hệ thống chỉ hỗ trợ tạo và cập nhật hồ sơ nhân viên; không hỗ trợ xóa
                  nhân viên và không cho phép sửa mã nhân viên (<span className="mono">employee_code</span>)
                  hoặc định danh/vai trò User từ màn hình này.
                </p>
              </div>
            ) : empUi.isSyntheticActorUnauthorized ? (
              <InlineFeedback
                variant="warning"
                title="Chế độ chỉ đọc — Tác nhân mô phỏng thiếu quyền iam:employee:manage"
                message="Khôi phục dữ liệu mô phỏng ban đầu để thử nghiệm lại thao tác cập nhật hồ sơ nhân viên."
              />
            ) : null}

            <div className="mip-admin-detail-section">
              <h3 className="mip-admin-section-subtitle">Định danh nhân viên & Tài khoản User liên kết</h3>
              <dl className="mip-crm-dl">
                <div>
                  <dt>Employee ID</dt>
                  <dd className="mono">#{detailRecord.id}</dd>
                </div>
                <div>
                  <dt>Mã nhân viên (Bất biến)</dt>
                  <dd className="mono">{detailRecord.employee_code}</dd>
                </div>
                <div>
                  <dt>User ID liên kết</dt>
                  <dd className="mono">User #{detailRecord.user_id}</dd>
                </div>
                <div>
                  <dt>Trạng thái tài khoản User liên kết</dt>
                  <dd>
                    {linkedUserActiveMap[detailRecord.user_id] === false ? (
                      <Badge variant="warning">User ngừng kích hoạt (is_active = false)</Badge>
                    ) : linkedUserActiveMap[detailRecord.user_id] === true ? (
                      <Badge variant="success">User đang hoạt động (is_active = true)</Badge>
                    ) : (
                      <span className="mono">—</span>
                    )}
                  </dd>
                </div>
                <div>
                  <dt>Email tài khoản User</dt>
                  <dd className="mono">{detailRecord.email ?? "—"}</dd>
                </div>
                <div>
                  <dt>Vai trò tài khoản (role_code)</dt>
                  <dd>
                    {detailRecord.role_code ? (
                      <Badge variant="primary">
                        <span className="mono">{detailRecord.role_code}</span>
                      </Badge>
                    ) : (
                      <span className="mono">—</span>
                    )}
                  </dd>
                </div>
                <div>
                  <dt>Họ và tên trên hồ sơ</dt>
                  <dd>{detailRecord.full_name}</dd>
                </div>
                <div>
                  <dt>Số điện thoại liên hệ</dt>
                  <dd className="mono">{detailRecord.phone ?? "—"}</dd>
                </div>
              </dl>
              {linkedUserActiveMap[detailRecord.user_id] === false && (
                <div style={{ marginTop: "var(--space-2)" }}>
                  <InlineFeedback
                    variant="warning"
                    title="Tài khoản User liên kết đang ngừng kích hoạt"
                    message="Tài khoản đăng nhập của người dùng này đang bị vô hiệu hóa. Trạng thái hồ sơ nhân viên được quản lý độc lập — vui lòng kiểm tra mục Người dùng nếu cần kích hoạt lại tài khoản đăng nhập."
                  />
                </div>
              )}
            </div>

            <div className="mip-admin-detail-section">
              <h3 className="mip-admin-section-subtitle">Tổ chức, công suất Lead & Trạng thái</h3>
              <dl className="mip-crm-dl">
                <div>
                  <dt>Phòng ban</dt>
                  <dd>{detailRecord.department}</dd>
                </div>
                <div>
                  <dt>Chức danh</dt>
                  <dd>{detailRecord.job_title}</dd>
                </div>
                <div>
                  <dt>Giới hạn Lead hoạt động (max_active_leads)</dt>
                  <dd className="mono">{formatInteger(detailRecord.max_active_leads)}</dd>
                </div>
                <div>
                  <dt>Sẵn sàng tiếp nhận Lead (is_available)</dt>
                  <dd>
                    <Badge variant={detailRecord.is_available ? "success" : "warning"}>
                      {detailRecord.is_available ? "Sẵn sàng (TRUE)" : "Tạm ngưng (FALSE)"}
                    </Badge>
                  </dd>
                </div>
                <div>
                  <dt>Trạng thái làm việc (is_active)</dt>
                  <dd>
                    <Badge variant={detailRecord.is_active ? "success" : "neutral"}>
                      {detailRecord.is_active ? "Đang làm việc (TRUE)" : "Ngừng hoạt động (FALSE)"}
                    </Badge>
                  </dd>
                </div>
                <div>
                  <dt>Ngày tạo hồ sơ</dt>
                  <dd className="mono">{formatDateTimeShort(detailRecord.created_at)}</dd>
                </div>
              </dl>
            </div>
          </div>
        )}
      </Drawer>

      {/* ====================================================================
          Modal 1: Create Employee (Offline Simulation)
         ==================================================================== */}
      <Modal
        isOpen={isCreateOpen}
        title="Tạo hồ sơ nhân viên (Mô phỏng ngoại tuyến)"
        description="SIMULATION MODE — Tạo hồ sơ nhân viên giả lập liên kết 1-1 với tài khoản User chưa có Employee. Thay đổi chỉ tồn tại trong bộ nhớ cục bộ."
        size="md"
        onClose={closeCreateModal}
      >
        <form onSubmit={handleCreateSubmit} className="stack-md" noValidate>
          {eligibleUsers.length === 0 && (
            <InlineFeedback
              variant="info"
              title="Không còn tài khoản User nào chưa liên kết nhân viên"
              message="Tất cả tài khoản User giả lập hiện tại đã có hồ sơ Employee 1-1. Bạn có thể tạo thêm User trong Users Directory hoặc khôi phục dữ liệu mô phỏng ban đầu."
            />
          )}

          {createError && <AdminErrorBanner error={createError} />}

          <div className="form-group">
            <label htmlFor="emp-create-user" className="form-label">
              Tài khoản User liên kết (bắt buộc, quan hệ 1-1)
            </label>
            <select
              id="emp-create-user"
              className="form-input"
              value={createUserId}
              onChange={(e) => setCreateUserId(e.target.value)}
              disabled={isMutating || eligibleUsers.length === 0}
              aria-invalid={createUserError !== null}
              aria-describedby={createUserError ? "emp-create-user-err" : undefined}
              required
            >
              {eligibleUsers.length === 0 ? (
                <option value="">Không có tài khoản khả dụng</option>
              ) : (
                eligibleUsers.map((u) => (
                  <option key={u.id} value={String(u.id)}>
                    #{u.id} — {u.email} — {u.role_code} ({u.full_name})
                    {!u.is_active ? " [Ngừng kích hoạt]" : ""}
                  </option>
                ))
              )}
            </select>
            {createUserError && (
              <span id="emp-create-user-err" className="form-error" role="alert">
                {createUserError}
              </span>
            )}
          </div>

          {selectedEligibleUser && !selectedEligibleUser.is_active && (
            <InlineFeedback
              variant="warning"
              title="Lưu ý hợp đồng: Tài khoản User đang ngừng kích hoạt"
              message={`Tài khoản #${selectedEligibleUser.id} (${selectedEligibleUser.email}) đang ở trạng thái tạm khóa. Hệ thống vẫn cho phép tạo hồ sơ nhân viên liên kết, nhưng người dùng sẽ chưa thể đăng nhập cho tới khi tài khoản được kích hoạt lại.`}
            />
          )}

          <div className="form-group">
            <label htmlFor="emp-create-code" className="form-label">
              Mã nhân viên giả lập (bắt buộc, bất biến sau khi tạo)
            </label>
            <input
              id="emp-create-code"
              type="text"
              className="form-input mono"
              value={createEmployeeCode}
              onChange={(e) => setCreateEmployeeCode(e.target.value)}
              placeholder="VD: SIM_EMP_004 hoặc DEMO_EMP_004"
              disabled={isMutating || eligibleUsers.length === 0}
              aria-invalid={createCodeError !== null}
              aria-describedby="emp-create-code-help"
              required
            />
            <span id="emp-create-code-help" className="mip-admin-cell-muted">
              Định dạng giả lập: <code className="mono">SIM_EMP_XXX</code> hoặc{" "}
              <code className="mono">DEMO_EMP_XXX</code> (3–30 ký tự, tự động chuẩn hóa chữ hoa, duy
              nhất không phân biệt hoa thường).
            </span>
            {createCodeError && (
              <span className="form-error" role="alert">
                {createCodeError}
              </span>
            )}
          </div>

          <div className="form-group">
            <label htmlFor="emp-create-name" className="form-label">
              Họ và tên giả lập (tùy chọn — để trống sẽ kế thừa từ User)
            </label>
            <input
              id="emp-create-name"
              type="text"
              className="form-input"
              value={createFullName}
              onChange={(e) => setCreateFullName(e.target.value)}
              placeholder={
                selectedEligibleUser
                  ? `Kế thừa: ${selectedEligibleUser.full_name}`
                  : "VD: Synthetic Marketing Analyst"
              }
              disabled={isMutating || eligibleUsers.length === 0}
              aria-invalid={createFullNameError !== null}
            />
            <span className="mip-admin-cell-muted">
              Nếu nhập riêng, bắt buộc bắt đầu bằng <code className="mono">Synthetic </code> hoặc{" "}
              <code className="mono">Demo </code>. Không nhập tên cá nhân thật.
            </span>
            {createFullNameError && (
              <span className="form-error" role="alert">
                {createFullNameError}
              </span>
            )}
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: "var(--space-3)" }}>
            <div className="form-group">
              <label htmlFor="emp-create-dept" className="form-label">
                Phòng ban (bắt buộc)
              </label>
              <input
                id="emp-create-dept"
                type="text"
                className="form-input"
                value={createDepartment}
                onChange={(e) => setCreateDepartment(e.target.value)}
                placeholder="VD: Marketing Analytics"
                disabled={isMutating || eligibleUsers.length === 0}
                aria-invalid={createDeptError !== null}
                aria-describedby={createDeptError ? "emp-create-dept-err" : undefined}
                required
              />
              {createDeptError && (
                <span id="emp-create-dept-err" className="form-error" role="alert">
                  {createDeptError}
                </span>
              )}
            </div>

            <div className="form-group">
              <label htmlFor="emp-create-title" className="form-label">
                Chức danh (bắt buộc)
              </label>
              <input
                id="emp-create-title"
                type="text"
                className="form-input"
                value={createJobTitle}
                onChange={(e) => setCreateJobTitle(e.target.value)}
                placeholder="VD: Synthetic Growth Analyst"
                disabled={isMutating || eligibleUsers.length === 0}
                aria-invalid={createTitleError !== null}
                aria-describedby={createTitleError ? "emp-create-title-err" : undefined}
                required
              />
              {createTitleError && (
                <span id="emp-create-title-err" className="form-error" role="alert">
                  {createTitleError}
                </span>
              )}
            </div>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: "var(--space-3)" }}>
            <div className="form-group">
              <label htmlFor="emp-create-phone" className="form-label">
                Số điện thoại giả lập (tùy chọn / nullable)
              </label>
              <input
                id="emp-create-phone"
                type="text"
                className="form-input mono"
                value={createPhone}
                onChange={(e) => setCreatePhone(e.target.value)}
                placeholder="+84-000-000-105 (hoặc để trống)"
                disabled={isMutating || eligibleUsers.length === 0}
                aria-invalid={createPhoneError !== null}
                aria-describedby={createPhoneError ? "emp-create-phone-err" : undefined}
              />
              <span className="mip-admin-cell-muted">
                Để trống sẽ lưu <code className="mono">null</code>. Không nhập số điện thoại thật.
              </span>
              {createPhoneError && (
                <span id="emp-create-phone-err" className="form-error" role="alert">
                  {createPhoneError}
                </span>
              )}
            </div>

            <div className="form-group">
              <label htmlFor="emp-create-leads" className="form-label">
                Giới hạn Lead hoạt động (1–500)
              </label>
              <input
                id="emp-create-leads"
                type="number"
                min={1}
                max={500}
                step={1}
                className="form-input mono"
                value={createMaxActiveLeads}
                onChange={(e) => setCreateMaxActiveLeads(e.target.value)}
                disabled={isMutating || eligibleUsers.length === 0}
                aria-invalid={createLeadsError !== null}
                aria-describedby={createLeadsError ? "emp-create-leads-err" : undefined}
                required
              />
              {createLeadsError && (
                <span id="emp-create-leads-err" className="form-error" role="alert">
                  {createLeadsError}
                </span>
              )}
            </div>
          </div>

          <div className="form-group">
            <label
              htmlFor="emp-create-avail"
              style={{ display: "inline-flex", alignItems: "center", gap: "var(--space-2)", cursor: "pointer" }}
            >
              <input
                id="emp-create-avail"
                type="checkbox"
                checked={createIsAvailable}
                onChange={(e) => setCreateIsAvailable(e.target.checked)}
                disabled={isMutating || eligibleUsers.length === 0}
              />
              <span>Sẵn sàng tiếp nhận phân bổ Lead (is_available = true)</span>
            </label>
            <span className="mip-admin-cell-muted">
              Mặc định, hồ sơ nhân viên mới luôn được khởi tạo với{" "}
              <code className="mono">is_active = true</code>.
            </span>
          </div>

          <div style={{ display: "flex", justifyContent: "flex-end", gap: "var(--space-2)" }}>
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
              className="btn btn-primary btn-sm"
              disabled={isMutating || eligibleUsers.length === 0}
            >
              {isMutating ? "Đang mô phỏng..." : "Tạo hồ sơ nhân viên (Mô phỏng)"}
            </button>
          </div>
        </form>
      </Modal>

      {/* ====================================================================
          Modal 2: Update Employee (Dirty-field PATCH Simulation)
         ==================================================================== */}
      <Modal
        isOpen={editTarget !== null}
        title={
          editTarget
            ? `Cập nhật hồ sơ ${editTarget.employee_code} (Mô phỏng)`
            : "Cập nhật hồ sơ nhân viên"
        }
        description="SIMULATION MODE — Chỉ gửi các trường có thay đổi (dirty fields). Không sửa mã nhân viên hay định danh/vai trò User."
        size="md"
        onClose={closeEditModal}
      >
        {editTarget && (
          <form onSubmit={handleUpdateSubmit} className="stack-md" noValidate>
            <div className="mip-admin-detail-section">
              <h4 className="mip-admin-section-subtitle">
                Thông tin cố định (chỉ đọc)
              </h4>
              <dl className="mip-crm-dl">
                <div>
                  <dt>Mã nhân viên (employee_code)</dt>
                  <dd className="mono">{editTarget.employee_code}</dd>
                </div>
                <div>
                  <dt>Tài khoản User liên kết</dt>
                  <dd className="mono">
                    User #{editTarget.user_id} · {editTarget.email ?? "—"} ·{" "}
                    {editTarget.role_code ?? "—"}
                  </dd>
                </div>
              </dl>
              <p className="mip-admin-cell-muted" style={{ marginTop: "var(--space-2)" }}>
                Hợp đồng cập nhật Employee (<span className="mono">extra=&quot;forbid&quot;</span>) không
                cho phép thay đổi <span className="mono">employee_code</span>,{" "}
                <span className="mono">user_id</span>, email hoặc vai trò User tại đây.
              </p>
            </div>

            {editError && <AdminErrorBanner error={editError} />}

            <div className="form-group">
              <label htmlFor="emp-edit-name" className="form-label">
                Họ và tên giả lập (bắt buộc)
              </label>
              <input
                id="emp-edit-name"
                type="text"
                className="form-input"
                value={editFullName}
                onChange={(e) => setEditFullName(e.target.value)}
                disabled={isMutating}
                aria-invalid={editFullNameError !== null}
                required
              />
              <span className="mip-admin-cell-muted">
                Phải bắt đầu bằng <code className="mono">Synthetic </code> hoặc{" "}
                <code className="mono">Demo </code>. Không nhập tên cá nhân thật.
              </span>
              {editFullNameError && (
                <span className="form-error" role="alert">
                  {editFullNameError}
                </span>
              )}
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: "var(--space-3)" }}>
              <div className="form-group">
                <label htmlFor="emp-edit-dept" className="form-label">
                  Phòng ban (bắt buộc)
                </label>
                <input
                  id="emp-edit-dept"
                  type="text"
                  className="form-input"
                  value={editDepartment}
                  onChange={(e) => setEditDepartment(e.target.value)}
                  disabled={isMutating}
                  aria-invalid={editDeptError !== null}
                  aria-describedby={editDeptError ? "emp-edit-dept-err" : undefined}
                  required
                />
                {editDeptError && (
                  <span id="emp-edit-dept-err" className="form-error" role="alert">
                    {editDeptError}
                  </span>
                )}
              </div>

              <div className="form-group">
                <label htmlFor="emp-edit-title" className="form-label">
                  Chức danh (bắt buộc)
                </label>
                <input
                  id="emp-edit-title"
                  type="text"
                  className="form-input"
                  value={editJobTitle}
                  onChange={(e) => setEditJobTitle(e.target.value)}
                  disabled={isMutating}
                  aria-invalid={editTitleError !== null}
                  aria-describedby={editTitleError ? "emp-edit-title-err" : undefined}
                  required
                />
                {editTitleError && (
                  <span id="emp-edit-title-err" className="form-error" role="alert">
                    {editTitleError}
                  </span>
                )}
              </div>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: "var(--space-3)" }}>
              <div className="form-group">
                <label htmlFor="emp-edit-phone" className="form-label">
                  Số điện thoại giả lập (xóa trắng để đặt null)
                </label>
                <input
                  id="emp-edit-phone"
                  type="text"
                  className="form-input mono"
                  value={editPhone}
                  onChange={(e) => setEditPhone(e.target.value)}
                  placeholder="+84-000-000-XXX hoặc để trống"
                  disabled={isMutating}
                  aria-invalid={editPhoneError !== null}
                  aria-describedby={editPhoneError ? "emp-edit-phone-err" : undefined}
                />
                {editPhoneError && (
                  <span id="emp-edit-phone-err" className="form-error" role="alert">
                    {editPhoneError}
                  </span>
                )}
              </div>

              <div className="form-group">
                <label htmlFor="emp-edit-leads" className="form-label">
                  Giới hạn Lead hoạt động (1–500)
                </label>
                <input
                  id="emp-edit-leads"
                  type="number"
                  min={1}
                  max={500}
                  step={1}
                  className="form-input mono"
                  value={editMaxActiveLeads}
                  onChange={(e) => setEditMaxActiveLeads(e.target.value)}
                  disabled={isMutating}
                  aria-invalid={editLeadsError !== null}
                  aria-describedby={editLeadsError ? "emp-edit-leads-err" : undefined}
                  required
                />
                {editLeadsError && (
                  <span id="emp-edit-leads-err" className="form-error" role="alert">
                    {editLeadsError}
                  </span>
                )}
              </div>
            </div>

            <div className="stack-xs">
              <label
                htmlFor="emp-edit-avail"
                style={{ display: "inline-flex", alignItems: "center", gap: "var(--space-2)", cursor: "pointer" }}
              >
                <input
                  id="emp-edit-avail"
                  type="checkbox"
                  checked={editIsAvailable}
                  onChange={(e) => setEditIsAvailable(e.target.checked)}
                  disabled={isMutating}
                />
                <span>Sẵn sàng tiếp nhận Lead (is_available)</span>
              </label>

              <label
                htmlFor="emp-edit-active"
                style={{ display: "inline-flex", alignItems: "center", gap: "var(--space-2)", cursor: "pointer" }}
              >
                <input
                  id="emp-edit-active"
                  type="checkbox"
                  checked={editIsActive}
                  onChange={(e) => setEditIsActive(e.target.checked)}
                  disabled={isMutating}
                />
                <span>Hồ sơ nhân viên đang hoạt động (is_active)</span>
              </label>
            </div>

            {editTarget.is_active && !editIsActive && (
              <InlineFeedback
                variant="warning"
                title="Lưu ý phạm vi ngừng hoạt động hồ sơ Employee"
                message="Chuyển is_active = false chỉ ngừng hoạt động hồ sơ nhân viên trong bảng employees; không tự động vô hiệu hóa tài khoản User liên kết và không tự động bàn giao lại CRM Accounts/Leads."
              />
            )}

            <div className="mip-admin-cell-muted" aria-live="polite">
              {editDirtyPreview && !editDirtyPreview.ok
                ? `Kiểm tra hợp lệ: ${editDirtyPreview.message}`
                : dirtyFieldKeys.length > 0
                  ? `Trường sẽ gửi cập nhật (${dirtyFieldKeys.length}): ${dirtyFieldKeys.join(", ")}`
                  : "Chưa có thay đổi nào so với hồ sơ nhân viên hiện tại."}
            </div>

            <div style={{ display: "flex", justifyContent: "flex-end", gap: "var(--space-2)" }}>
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
                className="btn btn-primary btn-sm"
                disabled={
                  isMutating ||
                  !editDirtyPreview ||
                  !editDirtyPreview.ok ||
                  !editDirtyPreview.hasChanges
                }
              >
                {isMutating ? "Đang lưu mô phỏng..." : "Lưu thay đổi (Mô phỏng)"}
              </button>
            </div>
          </form>
        )}
      </Modal>
    </div>
  );
};

export default AdminEmployeesPage;
