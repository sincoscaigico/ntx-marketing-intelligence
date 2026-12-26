import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AccessDeniedState,
  DataTable,
  Drawer,
  FilterBar,
  FilterGroup,
  InlineFeedback,
  type DataTableColumn,
} from "../../../components/internal";
import { Badge, PageHeader } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import {
  adminService,
  validateAuditLogsQueryParams,
} from "../../../services/adminService";
import { formatDateTimeShort } from "../../../services/dashboardService";
import {
  AUDIT_LOGS_DEFAULT_LIMIT,
  KNOWN_AUDIT_ENTITY_TYPES,
  type AdminAuditLogRecord,
  type AdminAuditLogScope,
  type AdminAuditLogsQueryParams,
} from "../../../types/admin";
import { getAdminCapabilities } from "../adminAccess";
import {
  AdminErrorBanner,
  AdminReadOnlyBanner,
  AuditScopeBadge,
  computeAuditPaginationState,
  isActiveFetchRequest,
  mapAdminError,
  SafeJsonBlock,
  truncatePreview,
  type AdminErrorInfo,
} from "../components/AdminShared";

type OverrideFilter = "all" | "true" | "false";
const CUSTOM_ENTITY_OPTION = "__custom__";
const LIMIT_OPTIONS = [25, 50, 100, 200] as const;

export const AdminAuditLogsPage: React.FC = () => {
  const { user } = useAuth();
  const caps = useMemo(() => getAdminCapabilities(user), [user]);

  // Filter draft controls
  const [actionDraft, setActionDraft] = useState("");
  const [entitySelectDraft, setEntitySelectDraft] = useState("");
  const [customEntityDraft, setCustomEntityDraft] = useState("");
  const [actorIdDraft, setActorIdDraft] = useState("");
  const [overrideDraft, setOverrideDraft] = useState<OverrideFilter>("all");
  const [limitDraft, setLimitDraft] = useState<number>(AUDIT_LOGS_DEFAULT_LIMIT);

  // Applied query state (resets offset to 0 on filter or limit change)
  const [appliedQuery, setAppliedQuery] = useState<AdminAuditLogsQueryParams>({
    limit: AUDIT_LOGS_DEFAULT_LIMIT,
    offset: 0,
  });
  const [reloadNonce, setReloadNonce] = useState(0);
  const [validationError, setValidationError] = useState<string | null>(null);

  // Result state
  const [rows, setRows] = useState<readonly AdminAuditLogRecord[]>([]);
  const [scope, setScope] = useState<AdminAuditLogScope | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [apiError, setApiError] = useState<AdminErrorInfo | null>(null);

  // Selected record for Audit Detail Drawer
  const [selectedLog, setSelectedLog] = useState<AdminAuditLogRecord | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const epochRef = useRef(0);

  useEffect(() => {
    if (!caps.canReadAuditLogs) {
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
    setApiError(null);
    setRows([]);

    adminService
      .listAuditLogs(appliedQuery, controller.signal)
      .then((res) => {
        if (!isActiveFetchRequest(abortRef.current, controller, epochRef.current, requestEpoch)) {
          return;
        }
        setScope(res.scope);
        setRows(res.data);
      })
      .catch((err: unknown) => {
        if (!isActiveFetchRequest(abortRef.current, controller, epochRef.current, requestEpoch)) {
          return;
        }
        setRows([]);
        setApiError(mapAdminError(err, "Không thể tải nhật ký kiểm toán hệ thống."));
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
  }, [caps.canReadAuditLogs, appliedQuery, reloadNonce]);

  const activeLimit = appliedQuery.limit ?? AUDIT_LOGS_DEFAULT_LIMIT;
  const activeOffset = appliedQuery.offset ?? 0;
  const pagination = useMemo(
    () => computeAuditPaginationState(activeOffset, activeLimit, rows.length),
    [activeOffset, activeLimit, rows.length]
  );

  const handleApplyFilters = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setValidationError(null);

    let parsedActorId: number | null = null;
    const trimmedActor = actorIdDraft.trim();
    if (trimmedActor.length > 0) {
      const parsed = Number(trimmedActor);
      if (!Number.isInteger(parsed) || parsed <= 0) {
        setValidationError("Mã tài khoản thực hiện (actor_user_id) phải là số nguyên dương (> 0).");
        return;
      }
      parsedActorId = parsed;
    }

    const resolvedEntityType =
      entitySelectDraft === CUSTOM_ENTITY_OPTION
        ? customEntityDraft.trim() || undefined
        : entitySelectDraft || undefined;

    const nextQuery: AdminAuditLogsQueryParams = {
      action: actionDraft.trim() ? actionDraft.trim().toUpperCase() : undefined,
      entity_type: resolvedEntityType,
      actor_user_id: parsedActorId,
      is_admin_override: overrideDraft === "all" ? null : overrideDraft === "true",
      limit: limitDraft,
      offset: 0,
    };

    const queryErr = validateAuditLogsQueryParams(nextQuery);
    if (queryErr) {
      setValidationError(queryErr);
      return;
    }

    setSelectedLog(null);
    setAppliedQuery(nextQuery);
  };

  const handleResetFilters = () => {
    setValidationError(null);
    setActionDraft("");
    setEntitySelectDraft("");
    setCustomEntityDraft("");
    setActorIdDraft("");
    setOverrideDraft("all");
    setLimitDraft(AUDIT_LOGS_DEFAULT_LIMIT);
    setSelectedLog(null);
    setAppliedQuery({
      limit: AUDIT_LOGS_DEFAULT_LIMIT,
      offset: 0,
    });
  };

  const handleGoPrevious = () => {
    if (!pagination.hasPrevious || isLoading) return;
    setSelectedLog(null);
    setAppliedQuery((prev) => ({
      ...prev,
      offset: pagination.previousOffset,
    }));
  };

  const handleGoNext = () => {
    if (!pagination.hasNext || isLoading) return;
    setSelectedLog(null);
    setAppliedQuery((prev) => ({
      ...prev,
      offset: pagination.nextOffset,
    }));
  };

  const columns = useMemo<readonly DataTableColumn<AdminAuditLogRecord>[]>(
    () => [
      {
        key: "id",
        header: "ID",
        width: "74px",
        render: (row) => <span className="mono">#{row.id}</span>,
      },
      {
        key: "created_at",
        header: "Thời điểm",
        render: (row) => (
          <span className="mono mip-admin-cell-muted">{formatDateTimeShort(row.created_at)}</span>
        ),
      },
      {
        key: "action",
        header: "Hành động",
        render: (row) => <strong className="mono">{row.action}</strong>,
      },
      {
        key: "entity",
        header: "Đối tượng",
        render: (row) => (
          <span className="mono">
            {row.entity_type} #{row.entity_id}
          </span>
        ),
      },
      {
        key: "actor",
        header: "Người thực hiện",
        render: (row) => (
          <div className="mip-admin-cell-stack">
            <Badge variant="neutral">
              <span className="mono">{row.actor_role}</span>
            </Badge>
            <span className="mono mip-admin-cell-muted">
              {row.actor_user_id !== null ? `User #${row.actor_user_id}` : "System / Unauthenticated"}
            </span>
          </div>
        ),
      },
      {
        key: "override",
        header: "Ghi đè quản trị",
        render: (row) =>
          row.is_admin_override ? (
            <div className="mip-admin-cell-stack">
              <Badge variant="warning">OVERRIDE</Badge>
              <span className="mip-admin-cell-muted">
                {truncatePreview(row.override_reason, 36)}
              </span>
            </div>
          ) : (
            <span className="mip-admin-cell-muted">—</span>
          ),
      },
      {
        key: "detail",
        header: "Chi tiết",
        align: "right",
        render: (row) => (
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={(e) => {
              e.stopPropagation();
              setSelectedLog(row);
            }}
          >
            Xem bản ghi
          </button>
        ),
      },
    ],
    []
  );

  if (!caps.canReadAuditLogs) {
    return (
      <AccessDeniedState
        moduleLabel="Nhật ký hoạt động"
        roleCode={user?.role_code ?? null}
        backHref="/internal/admin"
        backLabel="Quay về Hệ thống"
      />
    );
  }

  // Live Server audit logs viewer
  return (
    <div className="stack-lg">
      <PageHeader
        title="Nhật ký hoạt động hệ thống"
        subtitle="Tra cứu lịch sử thao tác, phân quyền và cập nhật dữ liệu theo thời gian thực trên hệ thống."
        badge={scope ? <AuditScopeBadge scope={scope} /> : undefined}
        actions={
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setReloadNonce((n) => n + 1)}
            disabled={isLoading}
          >
            {isLoading ? "Đang tải..." : "Làm mới"}
          </button>
        }
      />

      <AdminReadOnlyBanner compact />

      {scope === "CRM_ONLY" && (
        <InlineFeedback
          variant="warning"
          title="Phạm vi nhật ký bị giới hạn (Scope: CRM_ONLY)"
          message="Phản hồi hiện tại chỉ bao gồm các đối tượng thuộc nghiệp vụ CRM theo quyền audit:log:read_crm, KHÔNG phải toàn bộ lịch sử kiểm toán IAM/hệ thống."
        />
      )}

      <form onSubmit={handleApplyFilters}>
        <FilterBar
          ariaLabel="Lọc nhật ký kiểm toán"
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
          <FilterGroup label="Hành động (action)" htmlFor="audit-action">
            <input
              id="audit-action"
              type="text"
              className="form-input mip-crm-input-compact mono"
              value={actionDraft}
              onChange={(e) => setActionDraft(e.target.value)}
              placeholder="VD: LOGIN_SUCCESS, USER_CREATED"
            />
          </FilterGroup>

          <FilterGroup label="Loại đối tượng (entity_type — phân biệt hoa/thường)" htmlFor="audit-entity">
            <select
              id="audit-entity"
              className="form-input mip-crm-select-compact mono"
              value={entitySelectDraft}
              onChange={(e) => setEntitySelectDraft(e.target.value)}
            >
              <option value="">Tất cả đối tượng</option>
              {KNOWN_AUDIT_ENTITY_TYPES.map((et) => (
                <option key={et} value={et}>
                  {et}
                </option>
              ))}
              <option value={CUSTOM_ENTITY_OPTION}>Khác (nhập chính xác hoa/thường)...</option>
            </select>
          </FilterGroup>

          {entitySelectDraft === CUSTOM_ENTITY_OPTION && (
            <FilterGroup label="entity_type tùy chỉnh (exact case)" htmlFor="audit-entity-custom">
              <input
                id="audit-entity-custom"
                type="text"
                className="form-input mip-crm-input-compact mono"
                value={customEntityDraft}
                onChange={(e) => setCustomEntityDraft(e.target.value)}
                placeholder="VD: CrmAccount"
              />
            </FilterGroup>
          )}

          <FilterGroup label="Actor User ID" htmlFor="audit-actor-id">
            <input
              id="audit-actor-id"
              type="number"
              min="1"
              step="1"
              className="form-input mip-crm-input-compact mono"
              value={actorIdDraft}
              onChange={(e) => setActorIdDraft(e.target.value)}
              placeholder="VD: 1"
            />
          </FilterGroup>

          <FilterGroup label="Ghi đè quản trị" htmlFor="audit-override">
            <select
              id="audit-override"
              className="form-input mip-crm-select-compact"
              value={overrideDraft}
              onChange={(e) => setOverrideDraft(e.target.value as OverrideFilter)}
            >
              <option value="all">Tất cả</option>
              <option value="true">Chỉ bản ghi ghi đè quản trị</option>
              <option value="false">Không phải ghi đè quản trị</option>
            </select>
          </FilterGroup>

          <FilterGroup label="Số dòng / trang (1–200)" htmlFor="audit-limit">
            <select
              id="audit-limit"
              className="form-input mip-crm-select-compact mono"
              value={limitDraft}
              onChange={(e) => setLimitDraft(Number(e.target.value))}
            >
              {LIMIT_OPTIONS.map((opt) => (
                <option key={opt} value={opt}>
                  {opt} bản ghi
                </option>
              ))}
            </select>
          </FilterGroup>
        </FilterBar>
      </form>

      {validationError && (
        <InlineFeedback variant="warning" title="Kiểm tra tham số lọc" message={validationError} />
      )}

      {apiError && (
        <AdminErrorBanner error={apiError} onRetry={() => setReloadNonce((n) => n + 1)} />
      )}

      <DataTable
        columns={columns}
        rows={rows}
        getRowKey={(row) => row.id}
        isLoading={isLoading}
        ariaLabel="Bảng nhật ký kiểm toán hệ thống"
        emptyTitle="Không có bản ghi kiểm toán nào"
        emptyDescription="Không có sự kiện nào khớp bộ lọc tại vị trí offset hiện tại."
        onRowClick={(row) => setSelectedLog(row)}
      />

      <div className="mip-admin-pagination" aria-label="Phân trang offset nhật ký kiểm toán">
        <span className="mip-admin-cell-muted mono">
          {pagination.rangeLabel} · offset={pagination.offset} · limit={pagination.limit}
        </span>
        <div className="mip-admin-pagination-actions">
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={handleGoPrevious}
            disabled={!pagination.hasPrevious || isLoading}
          >
            ← Trang trước
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={handleGoNext}
            disabled={!pagination.hasNext || isLoading}
          >
            Trang sau →
          </button>
        </div>
      </div>

      <Drawer
        isOpen={selectedLog !== null}
        title={selectedLog ? `Chi tiết Audit Log #${selectedLog.id}` : "Chi tiết Audit Log"}
        description="Hiển thị thông tin vận hành và dữ liệu chi tiết đã được lọc bảo mật theo quy định."
        size="lg"
        onClose={() => setSelectedLog(null)}
      >
        {selectedLog && (
          <div className="stack-md">
            <div className="mip-admin-detail-section">
              <h3 className="mip-admin-section-subtitle">Siêu dữ liệu sự kiện & Kết nối</h3>
              <dl className="mip-crm-dl">
                <div>
                  <dt>Log ID</dt>
                  <dd className="mono">#{selectedLog.id}</dd>
                </div>
                <div>
                  <dt>Thời điểm (created_at)</dt>
                  <dd className="mono">{formatDateTimeShort(selectedLog.created_at)}</dd>
                </div>
                <div>
                  <dt>Hành động (action)</dt>
                  <dd className="mono">
                    <strong>{selectedLog.action}</strong>
                  </dd>
                </div>
                <div>
                  <dt>Đối tượng</dt>
                  <dd className="mono">
                    {selectedLog.entity_type} #{selectedLog.entity_id}
                  </dd>
                </div>
                <div>
                  <dt>Vai trò / Actor ID</dt>
                  <dd className="mono">
                    {selectedLog.actor_role} (
                    {selectedLog.actor_user_id !== null ? `User #${selectedLog.actor_user_id}` : "null"}
                    )
                  </dd>
                </div>
                <div>
                  <dt>Ghi đè quản trị</dt>
                  <dd>
                    <Badge variant={selectedLog.is_admin_override ? "warning" : "neutral"}>
                      {selectedLog.is_admin_override ? "TRUE" : "FALSE"}
                    </Badge>
                  </dd>
                </div>
                <div>
                  <dt>Lý do ghi đè</dt>
                  <dd>{selectedLog.override_reason ?? "—"}</dd>
                </div>
                <div>
                  <dt>IP Address</dt>
                  <dd className="mono">{selectedLog.ip_address ?? "—"}</dd>
                </div>
                <div>
                  <dt>User-Agent</dt>
                  <dd className="mono mip-admin-wrap-anywhere">{selectedLog.user_agent ?? "—"}</dd>
                </div>
              </dl>
            </div>

            <SafeJsonBlock
              label="Giá trị trước thay đổi"
              value={selectedLog.previous_value}
            />
            <SafeJsonBlock
              label="Giá trị sau thay đổi"
              value={selectedLog.new_value}
            />
          </div>
        )}
      </Drawer>
    </div>
  );
};

export default AdminAuditLogsPage;
