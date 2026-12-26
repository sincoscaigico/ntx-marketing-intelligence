import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AccessDeniedState,
  ConfirmDialog,
  Drawer,
  FilterBar,
  FilterGroup,
  InlineFeedback,
  KpiCard,
  Modal,
  SkeletonBlock,
  useToast,
} from "../../../components/internal";
import { Badge, PageHeader } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import { formatInteger } from "../../../services/dashboardService";
import type {
  AdminPermissionRecord,
  AdminRolePermissionsDiff,
  AdminRoleRecord,
  AdminSimulationActor,
} from "../../../types/admin";
import { ApiClientError } from "../../../types/api";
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
  CORE_ADMIN_PROTECTED_PERMISSIONS,
  FRONTEND_SIMULATION_HIGH_RISK_PERMISSIONS,
} from "../simulation/adminRolePermissionFixtures";
import {
  adminRolePermissionSimulation,
  computeRolePermissionsDiff,
  deriveRoleGovernanceUiPermissions,
  evaluateGovernanceSafeguards,
  getBackendPermissionLockReason,
  isActorOwnRole,
  validateRolePermissionsUpdate,
} from "../simulation/adminRolePermissionSimulation";
import { resetAllAdminSimulations } from "../simulation/adminSimulationCoordinator";

interface RolesPermissionsData {
  readonly roles: readonly AdminRoleRecord[];
  readonly baselineRoles: readonly AdminRoleRecord[];
  readonly permissions: readonly AdminPermissionRecord[];
}

interface PendingConfirmState {
  readonly role: AdminRoleRecord;
  readonly permissionCodes: readonly string[];
  readonly diff: AdminRolePermissionsDiff;
  readonly warningMessages: readonly string[];
}

export const AdminRolesPermissionsPage: React.FC = () => {
  const { user } = useAuth();
  const { pushToast } = useToast();
  const caps = useMemo(() => getAdminCapabilities(user), [user]);

  // Catalog & Matrix state (offline in-memory simulation — zero live backend calls)
  const [data, setData] = useState<RolesPermissionsData | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<AdminErrorInfo | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);

  // Matrix filters
  const [moduleFilter, setModuleFilter] = useState("");
  const [searchText, setSearchText] = useState("");
  const [onlyChangedFilter, setOnlyChangedFilter] = useState(false);

  // Simulator-state-aware synthetic actor (fixed #1 — decoupled from real AuthContext ID/email)
  const [simulationActor, setSimulationActor] = useState<AdminSimulationActor | null>(() =>
    adminRolePermissionSimulation.getCurrentSimulationActor(
      caps.canSimulateRolePermissionGovernance
    )
  );

  useEffect(() => {
    setSimulationActor(
      adminRolePermissionSimulation.getCurrentSimulationActor(
        caps.canSimulateRolePermissionGovernance
      )
    );
  }, [caps.canSimulateRolePermissionGovernance, reloadNonce]);

  const govUi = useMemo(
    () =>
      deriveRoleGovernanceUiPermissions(
        caps.canSimulateRolePermissionGovernance,
        simulationActor
      ),
    [caps.canSimulateRolePermissionGovernance, simulationActor]
  );

  // Abort-safe list loading
  const abortRef = useRef<AbortController | null>(null);
  const epochRef = useRef(0);

  // Single-flight mutation lock (prevents duplicate concurrent submissions)
  const isMutatingRef = useRef(false);
  const [isMutating, setIsMutating] = useState(false);
  const [actionNotice, setActionNotice] = useState<{
    readonly variant: "success" | "warning" | "info";
    readonly title: string;
    readonly message: string;
  } | null>(null);

  // Inspection Drawers (Role Detail & Permission Detail)
  const [selectedRoleId, setSelectedRoleId] = useState<number | null>(null);
  const [selectedPermissionCode, setSelectedPermissionCode] = useState<string | null>(null);

  // Role-Permission Editor Modal (step 1: draft selection + before/after preview)
  const [editorRoleId, setEditorRoleId] = useState<number | null>(null);
  const [draftPermissionSet, setDraftPermissionSet] = useState<ReadonlySet<string>>(
    () => new Set()
  );
  const [editorSearch, setEditorSearch] = useState("");
  const [editorModuleFilter, setEditorModuleFilter] = useState("");
  const [editorError, setEditorError] = useState<AdminErrorInfo | null>(null);

  // Step 2: Explicit Confirmation Dialog before applying simulated assignment update
  const [confirmState, setConfirmState] = useState<PendingConfirmState | null>(null);
  const [confirmError, setConfirmError] = useState<AdminErrorInfo | null>(null);

  useEffect(() => {
    if (!caps.canReadRolesAndPermissions) {
      setIsLoading(false);
      return;
    }

    epochRef.current += 1;
    const requestEpoch = epochRef.current;
    const prev = abortRef.current;
    const controller = new AbortController();
    abortRef.current = controller;
    prev?.abort();

    setIsLoading(true);
    setError(null);

    Promise.all([
      adminRolePermissionSimulation.listRoles(controller.signal),
      adminRolePermissionSimulation.listPermissions(controller.signal),
    ])
      .then(([rolesRes, permsRes]) => {
        if (!isActiveFetchRequest(abortRef.current, controller, epochRef.current, requestEpoch)) {
          return;
        }
        setData({
          roles: rolesRes.data,
          baselineRoles: adminRolePermissionSimulation.getInitialRolesSnapshot(),
          permissions: permsRes.data,
        });
      })
      .catch((err: unknown) => {
        if (!isActiveFetchRequest(abortRef.current, controller, epochRef.current, requestEpoch)) {
          return;
        }
        setData(null);
        setError(mapAdminError(err, "Không thể tải danh mục vai trò và quyền mô phỏng."));
      })
      .finally(() => {
        if (abortRef.current === controller) {
          abortRef.current = null;
          if (epochRef.current === requestEpoch && !controller.signal.aborted) {
            setIsLoading(false);
          }
        }
      });

    return () => {
      const pending = abortRef.current;
      abortRef.current = null;
      pending?.abort();
    };
  }, [caps.canReadRolesAndPermissions, reloadNonce]);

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

  // Baseline vs current permission sets per role
  const baselinePermSets = useMemo(() => {
    const map = new Map<number, ReadonlySet<string>>();
    for (const role of data?.baselineRoles ?? []) {
      map.set(role.id, new Set(role.permissions));
    }
    return map;
  }, [data]);

  const currentPermSets = useMemo(() => {
    const map = new Map<number, ReadonlySet<string>>();
    for (const role of data?.roles ?? []) {
      map.set(role.id, new Set(role.permissions));
    }
    return map;
  }, [data]);

  // Diff vs canonical baseline per role (tracks all simulated changes clearly)
  const roleBaselineDiffs = useMemo(() => {
    const map = new Map<number, AdminRolePermissionsDiff>();
    for (const role of data?.roles ?? []) {
      const base = data?.baselineRoles.find((b) => b.id === role.id) ?? role;
      map.set(role.id, computeRolePermissionsDiff(base, role.permissions));
    }
    return map;
  }, [data]);

  const totalSimulatedChanges = useMemo(() => {
    let rolesModified = 0;
    let totalAdded = 0;
    let totalRemoved = 0;
    for (const diff of roleBaselineDiffs.values()) {
      if (diff.has_changes) {
        rolesModified += 1;
        totalAdded += diff.added_permissions.length;
        totalRemoved += diff.removed_permissions.length;
      }
    }
    return { rolesModified, totalAdded, totalRemoved };
  }, [roleBaselineDiffs]);

  const modules = useMemo(() => {
    const set = new Set<string>();
    for (const p of data?.permissions ?? []) {
      set.add(p.module);
    }
    return Array.from(set);
  }, [data]);

  const groupedPermissions = useMemo(() => {
    const q = searchText.trim().toLowerCase();
    const groups = new Map<string, AdminPermissionRecord[]>();
    for (const perm of data?.permissions ?? []) {
      if (moduleFilter && perm.module !== moduleFilter) continue;
      if (onlyChangedFilter) {
        const hasDiffInAnyRole = (data?.roles ?? []).some((role) => {
          const baseHas = baselinePermSets.get(role.id)?.has(perm.code) ?? false;
          const currHas = currentPermSets.get(role.id)?.has(perm.code) ?? false;
          return baseHas !== currHas;
        });
        if (!hasDiffInAnyRole) continue;
      }
      if (q) {
        const hay = `${perm.code} ${perm.module} ${perm.description ?? ""}`.toLowerCase();
        if (!hay.includes(q)) continue;
      }
      const list = groups.get(perm.module) ?? [];
      list.push(perm);
      groups.set(perm.module, list);
    }
    return Array.from(groups.entries());
  }, [data, moduleFilter, searchText, onlyChangedFilter, baselinePermSets, currentPermSets]);

  // Selected Role & Permission records for Detail Drawers
  const selectedRole = useMemo(
    () => (data?.roles ?? []).find((r) => r.id === selectedRoleId) ?? null,
    [data, selectedRoleId]
  );

  const selectedPermission = useMemo(
    () => (data?.permissions ?? []).find((p) => p.code === selectedPermissionCode) ?? null,
    [data, selectedPermissionCode]
  );

  const editorRole = useMemo(
    () => (data?.roles ?? []).find((r) => r.id === editorRoleId) ?? null,
    [data, editorRoleId]
  );

  const editorGroupedPermissions = useMemo(() => {
    const q = editorSearch.trim().toLowerCase();
    const groups = new Map<string, AdminPermissionRecord[]>();
    for (const perm of data?.permissions ?? []) {
      if (editorModuleFilter && perm.module !== editorModuleFilter) continue;
      if (q) {
        const hay = `${perm.code} ${perm.module} ${perm.description ?? ""}`.toLowerCase();
        if (!hay.includes(q)) continue;
      }
      const list = groups.get(perm.module) ?? [];
      list.push(perm);
      groups.set(perm.module, list);
    }
    return Array.from(groups.entries());
  }, [data, editorModuleFilter, editorSearch]);

  // Live draft diff, validation & safeguard evaluation inside Editor Modal
  const draftCodesSorted = useMemo(() => Array.from(draftPermissionSet).sort(), [draftPermissionSet]);

  const editorDraftDiff = useMemo(() => {
    if (!editorRole) return null;
    return computeRolePermissionsDiff(editorRole, draftCodesSorted);
  }, [editorRole, draftCodesSorted]);

  const editorDraftValidation = useMemo(() => {
    if (!editorRole) return null;
    return validateRolePermissionsUpdate(editorRole, { permission_codes: draftCodesSorted });
  }, [editorRole, draftCodesSorted]);

  const editorSafeguards = useMemo(() => {
    if (!editorRole || !editorDraftDiff) return [];
    return evaluateGovernanceSafeguards(editorRole.code, editorDraftDiff);
  }, [editorRole, editorDraftDiff]);

  // Handlers: Editor Modal, Confirmation Dialog, Single-Role & Full Reset

  const openRoleEditor = useCallback(
    (role: AdminRoleRecord) => {
      if (!govUi.canExecuteMutations || isActorOwnRole(simulationActor, role.code)) return;
      setEditorRoleId(role.id);
      setDraftPermissionSet(new Set(role.permissions));
      setEditorSearch("");
      setEditorModuleFilter("");
      setEditorError(null);
    },
    [govUi.canExecuteMutations, simulationActor]
  );

  const closeRoleEditor = useCallback(() => {
    if (isMutatingRef.current) return;
    setEditorRoleId(null);
    setEditorError(null);
  }, []);

  const toggleDraftPermission = useCallback(
    (permCode: string) => {
      if (!editorRole || isMutatingRef.current) return;
      const lock = getBackendPermissionLockReason(editorRole.code, permCode);
      if (lock.locked !== null) return;
      setDraftPermissionSet((prev) => {
        const next = new Set(prev);
        if (next.has(permCode)) {
          next.delete(permCode);
        } else {
          next.add(permCode);
        }
        return next;
      });
      setEditorError(null);
    },
    [editorRole]
  );

  const handleOpenConfirmFromEditor = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!govUi.canExecuteMutations || !editorRole || !editorDraftDiff || !editorDraftValidation) {
      return;
    }
    if (isActorOwnRole(simulationActor, editorRole.code)) {
      setEditorError({
        status: "forbidden",
        message: `[Frontend-Only Simulation Safeguard] Tác nhân mô phỏng cố định (#${SIMULATION_ACTOR.id}) không được phép chỉnh sửa danh sách quyền của chính vai trò ${editorRole.code}.`,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }
    if (!editorDraftValidation.ok) {
      setEditorError({
        status: editorDraftValidation.status === 409 ? "conflict" : "validation",
        message: editorDraftValidation.message ?? "Danh sách quyền không hợp lệ.",
        requestId: null,
        fieldErrors: editorDraftValidation.fieldErrors,
      });
      return;
    }
    if (!editorDraftDiff.has_changes) {
      setEditorError({
        status: "validation",
        message: "Chưa có thay đổi nào so với danh sách quyền hiện tại của vai trò này.",
        requestId: null,
        fieldErrors: [],
      });
      return;
    }

    setConfirmError(null);
    setConfirmState({
      role: editorRole,
      permissionCodes: editorDraftValidation.normalizedCodes,
      diff: editorDraftDiff,
      warningMessages: editorSafeguards
        .filter((s) => s.severity === "warning")
        .map((s) => s.message),
    });
  };

  const closeConfirmDialog = useCallback(() => {
    if (isMutatingRef.current) return;
    setConfirmState(null);
    setConfirmError(null);
  }, []);

  const handleConfirmApplyUpdate = async () => {
    if (!govUi.canExecuteMutations || !confirmState) return;
    const pending = confirmState;
    setConfirmError(null);

    await runSingleFlightMutation(async () => {
      try {
        const res = await adminRolePermissionSimulation.updateRolePermissions(
          pending.role.id,
          { permission_codes: pending.permissionCodes },
          simulationActor
        );
        setConfirmState(null);
        setEditorRoleId(null);
        setEditorError(null);
        setSimulationActor(
          adminRolePermissionSimulation.getCurrentSimulationActor(
            caps.canSimulateRolePermissionGovernance
          )
        );
        setReloadNonce((n) => n + 1);

        const fullMsg =
          res.warnings.length > 0 ? `${res.message} ${res.warnings.join(" ")}` : res.message;
        setActionNotice({
          variant: res.warnings.length > 0 ? "warning" : "success",
          title: `Mô phỏng cập nhật quyền vai trò ${res.data.code} hoàn tất (chưa lưu máy chủ)`,
          message: fullMsg,
        });
        pushToast({
          variant: res.warnings.length > 0 ? "warning" : "success",
          title: "Simulation Mode",
          message: res.message,
        });
      } catch (err: unknown) {
        setSimulationActor(
          adminRolePermissionSimulation.getCurrentSimulationActor(
            caps.canSimulateRolePermissionGovernance
          )
        );
        if (err instanceof ApiClientError && err.isAborted) {
          return;
        }
        const mapped = mapAdminError(err, "Không thể mô phỏng cập nhật quyền vai trò.");
        setConfirmError(mapped);
      }
    });
  };

  const handleResetSingleRole = useCallback(
    (role: AdminRoleRecord) => {
      if (!govUi.canResetSimulation || isMutatingRef.current) return;
      adminRolePermissionSimulation.resetRolePermissions(role.id);
      setReloadNonce((n) => n + 1);
      setActionNotice({
        variant: "info",
        title: `Đã hoàn tác vai trò ${role.code} về ma trận gốc`,
        message: `Danh sách quyền của vai trò ${role.code} trong bộ nhớ cục bộ đã được khôi phục về cấu hình chuẩn ban đầu.`,
      });
      pushToast({
        variant: "info",
        title: "Role Reset",
        message: `Đã hoàn tác quyền vai trò ${role.code} về cấu hình gốc.`,
      });
    },
    [govUi.canResetSimulation, pushToast]
  );

  const handleResetAllSimulation = useCallback(() => {
    if (!govUi.canResetSimulation || isMutatingRef.current) return;
    resetAllAdminSimulations();
    setEditorRoleId(null);
    setConfirmState(null);
    setEditorError(null);
    setConfirmError(null);
    setSimulationActor(
      adminRolePermissionSimulation.getCurrentSimulationActor(
        caps.canSimulateRolePermissionGovernance
      )
    );
    setReloadNonce((n) => n + 1);
    setActionNotice({
      variant: "success",
      title: "Đã khôi phục đồng bộ toàn bộ dữ liệu mô phỏng Admin về trạng thái ban đầu",
      message:
        "Toàn bộ thay đổi mô phỏng trong ma trận Role-Permission, danh bạ Users và hồ sơ Employees (bao gồm tác nhân mô phỏng #1) đã được đưa về trạng thái chuẩn ban đầu.",
    });
    pushToast({
      variant: "info",
      title: "Simulation Reset",
      message: "Đã khôi phục đồng bộ toàn bộ ma trận quyền & dữ liệu mô phỏng Admin gốc.",
    });
  }, [caps.canSimulateRolePermissionGovernance, govUi.canResetSimulation, pushToast]);

  if (!caps.canReadRolesAndPermissions) {
    return (
      <AccessDeniedState
        moduleLabel="Roles & Permissions Catalog (iam:role:read)"
        roleCode={user?.role_code ?? null}
        backHref="/internal/admin"
        backLabel="Quay về Admin Overview"
      />
    );
  }

  return (
    <div className="stack-lg">
      <PageHeader
        title="Vai trò & Phân quyền"
        subtitle="Quản trị ma trận phân quyền trên 4 vai trò nghiệp vụ chuẩn và 27 mã quyền chi tiết của hệ thống."
        actions={
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setReloadNonce((n) => n + 1)}
            disabled={isLoading || isMutating}
          >
            {isLoading ? "Đang tải..." : "Làm mới"}
          </button>
        }
      />

      <AdminSimulationBanner
        title="SIMULATION MODE — CHANGES ARE NOT SAVED TO SERVER"
        description="Trang Phân quyền chạy ở chế độ mô phỏng ngoại tuyến với 4 vai trò và 27 mã quyền chuẩn của hệ thống. Thay đổi sẽ đồng bộ sang mục Người dùng và Nhân viên trong phiên hiện tại nhưng không lưu xuống máy chủ."
        metaLabel={`Chế độ mô phỏng ngoại tuyến · Bộ nhớ cục bộ · Tác nhân #${SIMULATION_ACTOR.id} (${govUi.syntheticActorRoleCode ?? "UNAVAILABLE"}) · ${totalSimulatedChanges.rolesModified} vai trò có thay đổi (+${totalSimulatedChanges.totalAdded} / −${totalSimulatedChanges.totalRemoved})`}
        resetLabel="Khôi phục ma trận gốc ban đầu"
        onResetSimulation={govUi.canResetSimulation ? handleResetAllSimulation : undefined}
        isBusy={isLoading || isMutating}
      />

      {govUi.isSyntheticActorUnauthorized && (
        <InlineFeedback
          variant="warning"
          title="Tác nhân mô phỏng đã mất quyền iam:user:manage — Chế độ chỉ đọc (Fail-Closed)"
          message={`Tác nhân mô phỏng cố định (#${SIMULATION_ACTOR.id}, ${SIMULATION_ACTOR.email}, hiện tại: ${govUi.syntheticActorRoleCode ?? "không hoạt động"}) không còn quyền iam:user:manage. Toàn bộ nút chỉnh sửa gán quyền đã bị ẩn và chặn để chống tự leo thang đặc quyền. Nhấn "Khôi phục ma trận gốc ban đầu" để đặt lại.`}
        />
      )}

      {actionNotice && (
        <InlineFeedback
          variant={actionNotice.variant}
          title={actionNotice.title}
          message={actionNotice.message}
        />
      )}

      {isLoading && (
        <div className="stack-md" role="status" aria-busy="true">
          <div className="mip-dash-kpi-grid-4">
            <SkeletonBlock height="92px" />
            <SkeletonBlock height="92px" />
            <SkeletonBlock height="92px" />
            <SkeletonBlock height="92px" />
          </div>
          <SkeletonBlock height="280px" />
        </div>
      )}

      {!isLoading && error && (
        <AdminErrorBanner error={error} onRetry={() => setReloadNonce((n) => n + 1)} />
      )}

      {!isLoading && !error && data && (
        <>
          <div className="mip-dash-kpi-grid-4">
            <KpiCard
              label="Vai trò chuẩn (Canonical)"
              value={formatInteger(data.roles.length)}
              helperText="Cố định 4 vai trò hệ thống (không tạo/xóa)"
            />
            <KpiCard
              label="Danh mục quyền chuẩn"
              value={formatInteger(data.permissions.length)}
              helperText={`${modules.length} nhóm phân hệ (modules)`}
            />
            <KpiCard
              label="Vai trò có thay đổi mô phỏng"
              value={formatInteger(totalSimulatedChanges.rolesModified)}
              helperText={
                totalSimulatedChanges.rolesModified > 0
                  ? `+${totalSimulatedChanges.totalAdded} thêm · −${totalSimulatedChanges.totalRemoved} gỡ`
                  : "Trùng khớp 100% cấu hình chuẩn ban đầu"
              }
            />
            <KpiCard
              label="Chế độ phân quyền hiện tại"
              value={govUi.canExecuteMutations ? "Mô phỏng ghi" : "Chỉ đọc"}
              helperText={
                govUi.canExecuteMutations
                  ? "Đủ iam:role:read + iam:user:manage"
                  : "Chỉ xem ma trận (chưa mở thao tác ghi)"
              }
            />
          </div>

          {/* 4 Canonical Role Cards */}
          <section className="mip-dash-panel" aria-label="Danh sách 4 vai trò chuẩn">
            <div className="mip-dash-panel-header">
              <div className="mip-dash-panel-heading">
                <h2 className="mip-dash-panel-title">
                  4 Vai trò chuẩn của hệ thống (Canonical Roles)
                </h2>
                <p className="mip-dash-panel-subtitle">
                  Không suy diễn quyền từ tên vai trò. Mỗi vai trò hiển thị chính xác tập mã quyền
                  đang được gán và chênh lệch so với cấu hình chuẩn gốc.
                </p>
              </div>
            </div>

            <div className="mip-dash-grid-2">
              {data.roles.map((role) => {
                const diff = roleBaselineDiffs.get(role.id);
                const isModified = Boolean(diff?.has_changes);
                const isOwnRole = isActorOwnRole(simulationActor, role.code);
                return (
                  <article key={role.id} className="mip-admin-role-card">
                    <div className="mip-dash-panel-title-row">
                      <Badge variant="primary">
                        <span className="mono">{role.code}</span>
                      </Badge>
                      {role.is_system_role && <Badge variant="info">System Role</Badge>}
                      <Badge variant="neutral">
                        <span className="mono">{role.permissions.length} quyền</span>
                      </Badge>
                      {govUi.canExecuteMutations && isOwnRole && (
                        <Badge variant="warning">Vai trò của tác nhân mô phỏng</Badge>
                      )}
                      {isModified && diff ? (
                        <Badge variant="warning">
                          <span className="mono">
                            Mô phỏng: +{diff.added_permissions.length} / −
                            {diff.removed_permissions.length}
                          </span>
                        </Badge>
                      ) : (
                        <Badge variant="success">Nguyên bản</Badge>
                      )}
                    </div>
                    <h3 className="mip-admin-role-title">{role.display_name}</h3>
                    <p className="mip-admin-cell-muted">
                      {role.description ?? "Không có mô tả bổ sung."}
                    </p>
                    <div
                      style={{
                        display: "flex",
                        gap: "var(--space-2)",
                        flexWrap: "wrap",
                        marginTop: "var(--space-3)",
                      }}
                    >
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={() => setSelectedRoleId(role.id)}
                      >
                        Chi tiết vai trò
                      </button>
                      {govUi.canExecuteMutations && (
                        <button
                          type="button"
                          className="btn btn-primary btn-sm"
                          onClick={() => openRoleEditor(role)}
                          disabled={isMutating || isOwnRole}
                          title={
                            isOwnRole
                              ? `Frontend-Only Simulation Safeguard: Tác nhân mô phỏng (#${SIMULATION_ACTOR.id}, ${role.code}) không được tự sửa quyền của chính vai trò mình.`
                              : `Mô phỏng chỉnh sửa danh sách quyền cho ${role.code}`
                          }
                        >
                          {isOwnRole
                            ? "Khóa sửa vai trò hiện tại (Frontend Safeguard)"
                            : "Chỉnh sửa quyền (Mô phỏng)"}
                        </button>
                      )}
                      {isModified && govUi.canResetSimulation && (
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={() => handleResetSingleRole(role)}
                          disabled={isMutating}
                        >
                          Hoàn tác về gốc
                        </button>
                      )}
                    </div>
                    {govUi.canExecuteMutations && isOwnRole && (
                      <p className="mip-admin-cell-muted" style={{ marginTop: "var(--space-2)" }}>
                        Bảo vệ an toàn mô phỏng: tác nhân mô phỏng
                        cố định (#{SIMULATION_ACTOR.id}) bị chặn tự sửa quyền của chính vai trò{" "}
                        <span className="mono">{role.code}</span>.
                      </p>
                    )}
                  </article>
                );
              })}
            </div>
          </section>

          {/* Interactive Role-Permission Matrix */}
          <section className="mip-dash-panel" aria-label="Ma trận phân quyền theo nhóm phân hệ">
            <div className="mip-dash-panel-header">
              <div className="mip-dash-panel-heading">
                <h2 className="mip-dash-panel-title">
                  Ma trận Vai trò × Quyền hạn (Role-Permission Matrix)
                </h2>
                <p className="mip-dash-panel-subtitle">
                  Nhóm theo 6 phân hệ chức năng. Nhấp vào mã quyền để
                  xem chi tiết ràng buộc bảo mật và lịch sử phân bổ gốc vs mô phỏng.
                </p>
              </div>
            </div>

            {/* Matrix Legend */}
            <div
              style={{
                display: "flex",
                gap: "var(--space-3)",
                flexWrap: "wrap",
                alignItems: "center",
                marginBottom: "var(--space-3)",
              }}
              aria-label="Chú giải trạng thái ô ma trận phân quyền"
            >
              <span className="mip-admin-cell-muted">Chú giải:</span>
              <Badge variant="success">✓ Gốc (Nguyên bản)</Badge>
              <Badge variant="warning">+ Mô phỏng (Mới thêm)</Badge>
              <Badge variant="danger">− Đã gỡ (Mô phỏng)</Badge>
              <span className="mip-admin-cell-muted mono">— Chưa cấp</span>
            </div>

            <FilterBar
              ariaLabel="Lọc ma trận phân quyền"
              actions={
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => {
                    setModuleFilter("");
                    setSearchText("");
                    setOnlyChangedFilter(false);
                  }}
                >
                  Đặt lại bộ lọc
                </button>
              }
            >
              <FilterGroup label="Nhóm phân hệ (module)" htmlFor="admin-perm-module">
                <select
                  id="admin-perm-module"
                  className="form-input mip-crm-select-compact"
                  value={moduleFilter}
                  onChange={(e) => setModuleFilter(e.target.value)}
                >
                  <option value="">Tất cả nhóm ({modules.length})</option>
                  {modules.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              </FilterGroup>

              <FilterGroup label="Tìm mã quyền hoặc mô tả" htmlFor="admin-perm-search">
                <input
                  id="admin-perm-search"
                  type="search"
                  className="form-input mip-crm-input-compact"
                  value={searchText}
                  onChange={(e) => setSearchText(e.target.value)}
                  placeholder="VD: iam:, crm:, audit:..."
                />
              </FilterGroup>

              <FilterGroup label="Phạm vi thay đổi" htmlFor="admin-perm-only-changed">
                <label
                  htmlFor="admin-perm-only-changed"
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: "var(--space-2)",
                    cursor: "pointer",
                    minHeight: "36px",
                  }}
                >
                  <input
                    id="admin-perm-only-changed"
                    type="checkbox"
                    checked={onlyChangedFilter}
                    onChange={(e) => setOnlyChangedFilter(e.target.checked)}
                  />
                  <span>Chỉ hiển thị quyền có thay đổi mô phỏng</span>
                </label>
              </FilterGroup>
            </FilterBar>

            {groupedPermissions.length === 0 ? (
              <InlineFeedback
                variant="info"
                title="Không có quyền phù hợp bộ lọc"
                message={
                  onlyChangedFilter
                    ? "Hiện chưa có quyền nào thay đổi so với ma trận chuẩn gốc, hoặc không khớp từ khóa lọc."
                    : "Hãy đặt lại bộ lọc để xem toàn bộ danh mục 27 quyền chuẩn."
                }
              />
            ) : (
              <div className="stack-md">
                {groupedPermissions.map(([moduleName, perms]) => (
                  <div key={moduleName} className="mip-admin-module-block">
                    <div className="mip-admin-module-header">
                      <Badge variant="info">
                        <span className="mono">{moduleName}</span>
                      </Badge>
                      <span className="mip-admin-cell-muted mono">{perms.length} quyền</span>
                    </div>
                    <div className="mip-ui-table-card">
                      <div className="mip-ui-table-scroll">
                        <table
                          className="mip-ui-table"
                          aria-label={`Ma trận quyền nhóm ${moduleName}`}
                        >
                          <thead>
                            <tr>
                              <th scope="col">Mã quyền & Mô tả</th>
                              {data.roles.map((role) => (
                                <th key={role.id} scope="col" className="mip-ui-align-center">
                                  <span className="mono">{role.code}</span>
                                </th>
                              ))}
                            </tr>
                          </thead>
                          <tbody>
                            {perms.map((perm) => (
                              <tr key={perm.id}>
                                <td>
                                  <div className="mip-admin-cell-stack">
                                    <button
                                      type="button"
                                      className="btn btn-secondary btn-sm"
                                      style={{
                                        alignSelf: "flex-start",
                                        padding: "2px 8px",
                                        fontWeight: 600,
                                      }}
                                      onClick={() => setSelectedPermissionCode(perm.code)}
                                      aria-label={`Xem chi tiết quyền ${perm.code}`}
                                    >
                                      <code className="mono">{perm.code}</code>
                                    </button>
                                    <span className="mip-admin-cell-muted">
                                      {perm.description ?? "—"}
                                    </span>
                                  </div>
                                </td>
                                {data.roles.map((role) => {
                                  const origGranted =
                                    baselinePermSets.get(role.id)?.has(perm.code) ?? false;
                                  const currGranted =
                                    currentPermSets.get(role.id)?.has(perm.code) ?? false;

                                  return (
                                    <td
                                      key={`${perm.id}-${role.id}`}
                                      className="mip-ui-align-center"
                                    >
                                      {origGranted && currGranted ? (
                                        <Badge variant="success">
                                          <span
                                            aria-label={`${role.code} có quyền gốc ${perm.code}`}
                                          >
                                            ✓ Gốc
                                          </span>
                                        </Badge>
                                      ) : !origGranted && currGranted ? (
                                        <Badge variant="warning">
                                          <span
                                            aria-label={`${role.code} được thêm mô phỏng quyền ${perm.code}`}
                                          >
                                            + Mô phỏng
                                          </span>
                                        </Badge>
                                      ) : origGranted && !currGranted ? (
                                        <Badge variant="danger">
                                          <span
                                            aria-label={`${role.code} bị gỡ mô phỏng quyền ${perm.code}`}
                                          >
                                            − Đã gỡ
                                          </span>
                                        </Badge>
                                      ) : (
                                        <span
                                          className="mip-admin-cell-muted mono"
                                          aria-label={`${role.code} không có ${perm.code}`}
                                        >
                                          —
                                        </span>
                                      )}
                                    </td>
                                  );
                                })}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      )}

      {/* ====================================================================
          Drawer 1: Role Detail Inspector
         ==================================================================== */}
      <Drawer
        isOpen={selectedRole !== null}
        title={selectedRole ? `Vai trò ${selectedRole.code} — ${selectedRole.display_name}` : "Chi tiết vai trò"}
        description="SIMULATION MODE — So sánh quyền chuẩn gốc và quyền mô phỏng trong bộ nhớ cục bộ."
        size="md"
        onClose={() => setSelectedRoleId(null)}
      >
        {selectedRole && (() => {
          const diff = roleBaselineDiffs.get(selectedRole.id);
          const drawerIsOwnRole = isActorOwnRole(simulationActor, selectedRole.code);
          return (
            <div className="stack-md">
              {govUi.canExecuteMutations && (
                <div className="mip-admin-detail-section">
                  <h3 className="mip-admin-section-subtitle">Thao tác quản trị (Mô phỏng ngoại tuyến)</h3>
                  <div style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap" }}>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={() => openRoleEditor(selectedRole)}
                      disabled={isMutating || drawerIsOwnRole}
                      title={
                        drawerIsOwnRole
                          ? `Frontend-Only Simulation Safeguard: Tác nhân mô phỏng (#${SIMULATION_ACTOR.id}) không được tự chỉnh sửa vai trò ${selectedRole.code}.`
                          : undefined
                      }
                    >
                      {drawerIsOwnRole
                        ? "Khóa sửa vai trò hiện tại (Frontend Safeguard)"
                        : "Chỉnh sửa quyền vai trò này"}
                    </button>
                    {diff?.has_changes && (
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={() => handleResetSingleRole(selectedRole)}
                        disabled={isMutating}
                      >
                        Hoàn tác về cấu hình gốc
                      </button>
                    )}
                  </div>
                  {drawerIsOwnRole && (
                    <div style={{ marginTop: "var(--space-2)" }}>
                      <InlineFeedback
                        variant="warning"
                        title="Bảo vệ mô phỏng Frontend (Frontend-Only Simulation Safeguard)"
                        message={`Nhằm ngăn tự thay đổi đặc quyền, tác nhân mô phỏng (#${SIMULATION_ACTOR.id}, vai trò ${selectedRole.code}) không thể chỉnh sửa danh sách quyền của chính vai trò ${selectedRole.code}.`}
                      />
                    </div>
                  )}
                </div>
              )}

              <div className="mip-admin-detail-section">
                <h3 className="mip-admin-section-subtitle">Siêu dữ liệu vai trò chuẩn</h3>
                <dl className="mip-crm-dl">
                  <div>
                    <dt>Role ID</dt>
                    <dd className="mono">#{selectedRole.id}</dd>
                  </div>
                  <div>
                    <dt>Mã vai trò (code)</dt>
                    <dd className="mono">{selectedRole.code}</dd>
                  </div>
                  <div>
                    <dt>Tên hiển thị</dt>
                    <dd>{selectedRole.display_name}</dd>
                  </div>
                  <div>
                    <dt>Vai trò hệ thống (is_system_role)</dt>
                    <dd>
                      <Badge variant="info">{selectedRole.is_system_role ? "TRUE" : "FALSE"}</Badge>
                    </dd>
                  </div>
                  <div>
                    <dt>Số quyền hiện hành / gốc</dt>
                    <dd className="mono">
                      {selectedRole.permissions.length} / {diff?.original_permissions.length ?? selectedRole.permissions.length}
                    </dd>
                  </div>
                </dl>
                <p className="mip-admin-cell-muted" style={{ marginTop: "var(--space-2)" }}>
                  {selectedRole.description ?? "—"}
                </p>
              </div>

              {selectedRole.code === "ADMIN" && (
                <InlineFeedback
                  variant="info"
                  title="Quy tắc bảo vệ cho vai trò ADMIN"
                  message={`Không thể gỡ 3 quyền quản trị cốt lõi khỏi vai trò ADMIN: ${CORE_ADMIN_PROTECTED_PERMISSIONS.join(", ")}.`}
                />
              )}

              {selectedRole.code === "MARKETING_ANALYST" && (
                <InlineFeedback
                  variant="info"
                  title="Quy tắc bảo mật cho MARKETING_ANALYST"
                  message="Không thể cấp quyền truy cập thông tin khách hàng CRM cho vai trò MARKETING_ANALYST."
                />
              )}

              {diff && diff.has_changes && (
                <div className="mip-admin-detail-section">
                  <h3 className="mip-admin-section-subtitle">
                    Chênh lệch mô phỏng so với cấu hình chuẩn gốc
                  </h3>
                  {diff.added_permissions.length > 0 && (
                    <div className="stack-xs" style={{ marginBottom: "var(--space-2)" }}>
                      <strong>Quyền mới thêm (+{diff.added_permissions.length}):</strong>
                      <div className="mip-admin-perm-tags">
                        {diff.added_permissions.map((code) => (
                          <Badge key={code} variant="warning">
                            <span className="mono">+ {code}</span>
                          </Badge>
                        ))}
                      </div>
                    </div>
                  )}
                  {diff.removed_permissions.length > 0 && (
                    <div className="stack-xs">
                      <strong>Quyền đã gỡ (−{diff.removed_permissions.length}):</strong>
                      <div className="mip-admin-perm-tags">
                        {diff.removed_permissions.map((code) => (
                          <Badge key={code} variant="danger">
                            <span className="mono">− {code}</span>
                          </Badge>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}

              <div className="mip-admin-detail-section">
                <h3 className="mip-admin-section-subtitle">
                  Danh sách quyền hiện hành ({selectedRole.permissions.length})
                </h3>
                <div className="mip-admin-perm-tags">
                  {selectedRole.permissions.map((code) => {
                    const isOrig = baselinePermSets.get(selectedRole.id)?.has(code) ?? false;
                    return (
                      <Badge key={code} variant={isOrig ? "success" : "warning"}>
                        <span className="mono">
                          {isOrig ? code : `+ ${code}`}
                        </span>
                      </Badge>
                    );
                  })}
                </div>
              </div>
            </div>
          );
        })()}
      </Drawer>

      {/* ====================================================================
          Drawer 2: Permission Detail Inspector
         ==================================================================== */}
      <Drawer
        isOpen={selectedPermission !== null}
        title={selectedPermission ? `Mã quyền ${selectedPermission.code}` : "Chi tiết mã quyền"}
        description="Thông tin chi tiết mã quyền chuẩn và trạng thái phân bổ cho 4 vai trò (Gốc vs Mô phỏng)."
        size="md"
        onClose={() => setSelectedPermissionCode(null)}
      >
        {selectedPermission && (
          <div className="stack-md">
            <div className="mip-admin-detail-section">
              <h3 className="mip-admin-section-subtitle">Định nghĩa chuẩn của hệ thống</h3>
              <dl className="mip-crm-dl">
                <div>
                  <dt>Permission ID</dt>
                  <dd className="mono">#{selectedPermission.id}</dd>
                </div>
                <div>
                  <dt>Mã quyền (code)</dt>
                  <dd className="mono">{selectedPermission.code}</dd>
                </div>
                <div>
                  <dt>Phân hệ (module)</dt>
                  <dd>
                    <Badge variant="info">
                      <span className="mono">{selectedPermission.module}</span>
                    </Badge>
                  </dd>
                </div>
                <div>
                  <dt>Mô tả nghiệp vụ</dt>
                  <dd>{selectedPermission.description ?? "—"}</dd>
                </div>
              </dl>
            </div>

            {CORE_ADMIN_PROTECTED_PERMISSIONS.includes(selectedPermission.code) && (
              <InlineFeedback
                variant="info"
                title="Quyền quản trị cốt lõi được bảo vệ"
                message="Quyền này bắt buộc phải duy trì cho vai trò ADMIN và không thể gỡ bỏ."
              />
            )}

            {selectedPermission.code.startsWith("crm:") && (
              <InlineFeedback
                variant="info"
                title="Ràng buộc tách biệt dữ liệu CRM PII"
                message="Không thể gán quyền CRM cho vai trò MARKETING_ANALYST."
              />
            )}

            {FRONTEND_SIMULATION_HIGH_RISK_PERMISSIONS.includes(selectedPermission.code) && (
              <InlineFeedback
                variant="warning"
                title="Cảnh báo phân quyền nhạy cảm (Frontend Simulation Safeguard)"
                message="Quyền có tác động quản trị hoặc bảo mật cao. Giao diện mô phỏng sẽ hiển thị cảnh báo xác nhận nếu gán cho vai trò phi-ADMIN hoặc gỡ khỏi ADMIN."
              />
            )}

            <div className="mip-admin-detail-section">
              <h3 className="mip-admin-section-subtitle">Phân bổ theo 4 vai trò chuẩn</h3>
              <div className="mip-ui-table-card">
                <div className="mip-ui-table-scroll">
                  <table className="mip-ui-table" aria-label="Phân bổ mã quyền theo vai trò">
                    <thead>
                      <tr>
                        <th scope="col">Vai trò</th>
                        <th scope="col" className="mip-ui-align-center">Gốc</th>
                        <th scope="col" className="mip-ui-align-center">Hiện tại (Mô phỏng)</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(data?.roles ?? []).map((role) => {
                        const orig = baselinePermSets.get(role.id)?.has(selectedPermission.code) ?? false;
                        const curr = currentPermSets.get(role.id)?.has(selectedPermission.code) ?? false;
                        return (
                          <tr key={role.id}>
                            <td className="mono">{role.code}</td>
                            <td className="mip-ui-align-center">
                              {orig ? <Badge variant="success">✓</Badge> : <span className="mono">—</span>}
                            </td>
                            <td className="mip-ui-align-center">
                              {orig && curr ? (
                                <Badge variant="success">✓ Gốc</Badge>
                              ) : !orig && curr ? (
                                <Badge variant="warning">+ Thêm</Badge>
                              ) : orig && !curr ? (
                                <Badge variant="danger">− Đã gỡ</Badge>
                              ) : (
                                <span className="mono">—</span>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          </div>
        )}
      </Drawer>

      {/* ====================================================================
          Modal: Role-Permission Assignment Editor (Step 1 + Live Diff Preview)
         ==================================================================== */}
      <Modal
        isOpen={editorRole !== null}
        title={
          editorRole
            ? `Mô phỏng cập nhật quyền — ${editorRole.code} (${editorRole.display_name})`
            : "Mô phỏng cập nhật quyền vai trò"
        }
        description="SIMULATION MODE — Thay thế toàn bộ danh sách quyền (PUT /api/v1/admin/roles/{role_id}/permissions) chỉ trong bộ nhớ cục bộ."
        size="lg"
        onClose={closeRoleEditor}
      >
        {editorRole && editorDraftDiff && editorDraftValidation && (
          <form onSubmit={handleOpenConfirmFromEditor} className="stack-md" noValidate>
            {editorError && <AdminErrorBanner error={editorError} />}

            {!editorDraftValidation.ok && (
              <InlineFeedback
                variant="warning"
                title={
                  editorDraftValidation.status === 409
                    ? "Vi phạm quy tắc bảo vệ phân quyền"
                    : "Danh sách quyền chưa hợp lệ"
                }
                message={editorDraftValidation.message ?? "Vui lòng kiểm tra lại lựa chọn quyền."}
              />
            )}

            {/* Live Before/After Diff Preview */}
            <div className="mip-admin-detail-section" aria-live="polite">
              <h4 className="mip-admin-section-subtitle">
                Xem trước Trước / Sau (Before / After Preview)
              </h4>
              <p className="mip-admin-cell-muted">
                Số quyền hiện hành:{" "}
                <strong className="mono">{editorDraftDiff.original_permissions.length}</strong> → Sau
                khi áp dụng:{" "}
                <strong className="mono">{editorDraftDiff.next_permissions.length}</strong> (
                <strong className="mono">+{editorDraftDiff.added_permissions.length}</strong> thêm,{" "}
                <strong className="mono">−{editorDraftDiff.removed_permissions.length}</strong> gỡ).
              </p>

              {editorDraftDiff.added_permissions.length > 0 && (
                <div style={{ marginTop: "var(--space-2)" }}>
                  <span className="mip-admin-cell-muted">Sẽ thêm: </span>
                  <div className="mip-admin-perm-tags" style={{ marginTop: "var(--space-1)" }}>
                    {editorDraftDiff.added_permissions.map((c) => (
                      <Badge key={c} variant="warning">
                        <span className="mono">+ {c}</span>
                      </Badge>
                    ))}
                  </div>
                </div>
              )}

              {editorDraftDiff.removed_permissions.length > 0 && (
                <div style={{ marginTop: "var(--space-2)" }}>
                  <span className="mip-admin-cell-muted">Sẽ gỡ: </span>
                  <div className="mip-admin-perm-tags" style={{ marginTop: "var(--space-1)" }}>
                    {editorDraftDiff.removed_permissions.map((c) => (
                      <Badge key={c} variant="danger">
                        <span className="mono">− {c}</span>
                      </Badge>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {editorSafeguards
              .filter((s) => s.severity === "warning")
              .map((s, idx) => (
                <InlineFeedback
                  key={idx}
                  variant="warning"
                  title="Cảnh báo an toàn mô phỏng (Frontend Safeguard)"
                  message={s.message}
                />
              ))}

            {/* Modal Filters */}
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
                gap: "var(--space-3)",
              }}
            >
              <div className="form-group">
                <label htmlFor="role-editor-search" className="form-label">
                  Tìm nhanh mã quyền
                </label>
                <input
                  id="role-editor-search"
                  type="search"
                  className="form-input"
                  value={editorSearch}
                  onChange={(e) => setEditorSearch(e.target.value)}
                  placeholder="VD: analytics:, crm:, iam:..."
                  disabled={isMutating}
                />
              </div>

              <div className="form-group">
                <label htmlFor="role-editor-module" className="form-label">
                  Lọc theo phân hệ (module)
                </label>
                <select
                  id="role-editor-module"
                  className="form-input"
                  value={editorModuleFilter}
                  onChange={(e) => setEditorModuleFilter(e.target.value)}
                  disabled={isMutating}
                >
                  <option value="">Tất cả phân hệ ({modules.length})</option>
                  {modules.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {/* Grouped Permission Checkboxes */}
            <div
              className="stack-md"
              style={{ maxHeight: "340px", overflowY: "auto", paddingRight: "var(--space-1)" }}
              role="group"
              aria-label={`Chọn danh sách quyền cho vai trò ${editorRole.code}`}
            >
              {editorGroupedPermissions.map(([moduleName, perms]) => (
                <div key={moduleName} className="mip-admin-detail-section">
                  <div className="mip-admin-module-header" style={{ marginBottom: "var(--space-2)" }}>
                    <Badge variant="info">
                      <span className="mono">{moduleName}</span>
                    </Badge>
                    <span className="mip-admin-cell-muted mono">{perms.length} quyền</span>
                  </div>
                  <div className="stack-xs">
                    {perms.map((perm) => {
                      const checked = draftPermissionSet.has(perm.code);
                      const lock = getBackendPermissionLockReason(editorRole.code, perm.code);
                      const inputId = `role-edit-perm-${perm.id}`;
                      return (
                        <label
                          key={perm.id}
                          htmlFor={inputId}
                          style={{
                            display: "flex",
                            alignItems: "flex-start",
                            gap: "var(--space-2)",
                            cursor: lock.locked ? "not-allowed" : "pointer",
                            opacity: lock.locked === "forbidden" ? 0.65 : 1,
                          }}
                          title={lock.reason ?? undefined}
                        >
                          <input
                            id={inputId}
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleDraftPermission(perm.code)}
                            disabled={isMutating || lock.locked !== null}
                            style={{ marginTop: "3px" }}
                          />
                          <div className="mip-admin-cell-stack">
                            <div
                              style={{
                                display: "flex",
                                gap: "var(--space-2)",
                                alignItems: "center",
                                flexWrap: "wrap",
                              }}
                            >
                              <code className="mono">{perm.code}</code>
                              {lock.locked === "required" && (
                                <Badge variant="info">Bắt buộc</Badge>
                              )}
                              {lock.locked === "forbidden" && (
                                <Badge variant="danger">Cấm CRM</Badge>
                              )}
                            </div>
                            <span className="mip-admin-cell-muted">
                              {perm.description ?? "—"}
                            </span>
                          </div>
                        </label>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>

            <div style={{ display: "flex", justifyContent: "space-between", gap: "var(--space-2)", flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => {
                  setDraftPermissionSet(new Set(editorRole.permissions));
                  setEditorError(null);
                }}
                disabled={isMutating || !editorDraftDiff.has_changes}
              >
                Khôi phục lựa chọn hiện tại
              </button>
              <div style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap" }}>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={closeRoleEditor}
                  disabled={isMutating}
                >
                  Hủy
                </button>
                <button
                  type="submit"
                  className="btn btn-primary btn-sm"
                  disabled={
                    isMutating || !editorDraftDiff.has_changes || !editorDraftValidation.ok
                  }
                >
                  Xem trước & Xác nhận áp dụng (Mô phỏng)
                </button>
              </div>
            </div>
          </form>
        )}
      </Modal>

      {/* ====================================================================
          Step 2: Explicit Confirmation Dialog before Applying Simulated Change
         ==================================================================== */}
      <ConfirmDialog
        isOpen={confirmState !== null}
        title={
          confirmState
            ? `Xác nhận mô phỏng cập nhật quyền cho ${confirmState.role.code}`
            : "Xác nhận mô phỏng"
        }
        description={
          confirmState
            ? `SIMULATION MODE — Áp dụng thay thế toàn bộ ${confirmState.permissionCodes.length} quyền cho vai trò ${confirmState.role.code} (+${confirmState.diff.added_permissions.length} thêm, −${confirmState.diff.removed_permissions.length} gỡ) trong bộ nhớ cục bộ. Thay đổi KHÔNG được lưu lên máy chủ.`
            : ""
        }
        confirmLabel={isMutating ? "Đang áp dụng..." : "Xác nhận áp dụng (Mô phỏng)"}
        cancelLabel="Quay lại chỉnh sửa"
        tone={confirmState && confirmState.warningMessages.length > 0 ? "danger" : "default"}
        isConfirming={isMutating}
        onCancel={closeConfirmDialog}
        onConfirm={handleConfirmApplyUpdate}
      >
        {confirmState && (
          <div className="stack-sm">
            {confirmError && <AdminErrorBanner error={confirmError} />}

            {confirmState.warningMessages.map((msg, idx) => (
              <InlineFeedback
                key={idx}
                variant="warning"
                title="Cảnh báo quản trị (Frontend Safeguard)"
                message={msg}
              />
            ))}

            {confirmState.diff.added_permissions.length > 0 && (
              <div className="stack-xs">
                <strong>Quyền sẽ thêm (+{confirmState.diff.added_permissions.length}):</strong>
                <div className="mip-admin-perm-tags">
                  {confirmState.diff.added_permissions.map((c) => (
                    <Badge key={c} variant="warning">
                      <span className="mono">+ {c}</span>
                    </Badge>
                  ))}
                </div>
              </div>
            )}

            {confirmState.diff.removed_permissions.length > 0 && (
              <div className="stack-xs">
                <strong>Quyền sẽ gỡ (−{confirmState.diff.removed_permissions.length}):</strong>
                <div className="mip-admin-perm-tags">
                  {confirmState.diff.removed_permissions.map((c) => (
                    <Badge key={c} variant="danger">
                      <span className="mono">− {c}</span>
                    </Badge>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </ConfirmDialog>
    </div>
  );
};

export default AdminRolesPermissionsPage;
