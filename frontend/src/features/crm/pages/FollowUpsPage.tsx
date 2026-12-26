import React, { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  AccessDeniedState,
  ConfirmDialog,
  DataTable,
  FilterBar,
  FilterGroup,
  InlineFeedback,
  Modal,
  useToast,
  type DataTableColumn,
} from "../../../components/internal";
import { Badge, PageHeader, type BadgeVariant } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import { crmService } from "../../../services/crmService";
import { formatDateTimeShort } from "../../../services/dashboardService";
import { ApiClientError } from "../../../types/api";
import {
  CANONICAL_FOLLOW_UP_PRIORITIES,
  CANONICAL_FOLLOW_UP_STATUSES,
  type CrmEmployeeOption,
  type CrmFollowUpRecord,
  type CrmLeadDetail,
  type FollowUpPriority,
  type FollowUpSortField,
  type FollowUpStatus,
  type SortOrder,
} from "../../../types/crm";
import type { PaginationMeta } from "../../../types/dashboard";
import { CrmErrorBanner, CrmPaginationControls } from "../components/CrmShared";
import {
  CrmMutationErrorBox,
  formatMutationError,
  fromDateTimeLocalInput,
  toDateTimeLocalInput,
  type FormattedMutationError,
} from "../components/LeadWorkflowPanels";
import { getCrmWorkflowCapabilities } from "../crmAccess";

const DEFAULT_PAGINATION: PaginationMeta = {
  page: 1,
  page_size: 20,
  total: 0,
  total_pages: 1,
};

function priorityBadgeVariant(priority: FollowUpPriority): BadgeVariant {
  if (priority === "URGENT") return "danger";
  if (priority === "HIGH") return "warning";
  if (priority === "MEDIUM") return "primary";
  return "neutral";
}

function statusBadgeVariant(status: FollowUpStatus): BadgeVariant {
  if (status === "COMPLETED") return "success";
  if (status === "CANCELLED") return "neutral";
  return "info";
}

export const FollowUpsPage: React.FC = () => {
  const { user } = useAuth();
  const { pushToast } = useToast();
  const caps = useMemo(() => getCrmWorkflowCapabilities(user), [user]);

  const [statusFilter, setStatusFilter] = useState<FollowUpStatus | "">("");
  const [priorityFilter, setPriorityFilter] = useState<FollowUpPriority | "">("");
  const [overdueOnly, setOverdueOnly] = useState(false);
  const [sortBy, setSortBy] = useState<FollowUpSortField>("due_at");
  const [sortOrder, setSortOrder] = useState<SortOrder>("asc");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [reloadNonce, setReloadNonce] = useState(0);

  const [rows, setRows] = useState<readonly CrmFollowUpRecord[]>([]);
  const [pagination, setPagination] = useState<PaginationMeta>(DEFAULT_PAGINATION);
  const [isLoading, setIsLoading] = useState(true);
  const [errorState, setErrorState] = useState<{
    status: "forbidden" | "not_found" | "validation" | "rate_limited" | "error";
    message: string;
    requestId: string | null;
  } | null>(null);

  // Modal state for create / edit
  const [modalMode, setModalMode] = useState<"create" | "edit" | null>(null);
  const [editingRow, setEditingRow] = useState<CrmFollowUpRecord | null>(null);
  const [leadOptions, setLeadOptions] = useState<readonly CrmLeadDetail[]>([]);
  const [employeeOptions, setEmployeeOptions] = useState<readonly CrmEmployeeOption[]>([]);
  const [leadIdInput, setLeadIdInput] = useState("");
  const [assigneeInput, setAssigneeInput] = useState("");
  const [taskTitle, setTaskTitle] = useState("");
  const [taskNotes, setTaskNotes] = useState("");
  const [priorityValue, setPriorityValue] = useState<FollowUpPriority>("MEDIUM");
  const [dueAtValue, setDueAtValue] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [mutationError, setMutationError] = useState<FormattedMutationError | null>(null);
  const submittingRef = useRef(false);

  // Confirm dialog state for complete / cancel
  const [pendingAction, setPendingAction] = useState<{
    readonly kind: "complete" | "cancel";
    readonly row: CrmFollowUpRecord;
  } | null>(null);
  const [actionBusy, setActionBusy] = useState(false);
  const actionRef = useRef(false);

  useEffect(() => {
    if (!caps.canReadFollowUps) {
      setIsLoading(false);
      return;
    }

    const controller = new AbortController();
    setIsLoading(true);
    setErrorState(null);

    crmService
      .listFollowUps(
        {
          status: statusFilter,
          priority: priorityFilter,
          overdue_only: overdueOnly,
          page,
          page_size: pageSize,
          sort_by: sortBy,
          sort_order: sortOrder,
        },
        controller.signal
      )
      .then((res) => {
        if (controller.signal.aborted) return;
        setRows(res.data ?? []);
        setPagination(res.pagination ?? DEFAULT_PAGINATION);
        setIsLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;
        setRows([]);
        if (err instanceof ApiClientError) {
          const mapped =
            err.status === 403
              ? "forbidden"
              : err.status === 404
                ? "not_found"
                : err.status === 422
                  ? "validation"
                  : err.status === 429
                    ? "rate_limited"
                    : "error";
          setErrorState({ status: mapped, message: err.message, requestId: err.requestId });
        } else {
          setErrorState({
            status: "error",
            message: "Không thể tải danh sách lịch chăm sóc từ máy chủ.",
            requestId: null,
          });
        }
        setIsLoading(false);
      });

    return () => controller.abort();
  }, [caps.canReadFollowUps, statusFilter, priorityFilter, overdueOnly, page, pageSize, sortBy, sortOrder, reloadNonce]);

  useEffect(() => {
    if (modalMode !== "create" || !caps.canManageActivities) return;
    const controller = new AbortController();

    crmService
      .listLeads({ page: 1, page_size: 50, sort_by: "updated_at", sort_order: "desc" }, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) setLeadOptions(res.data ?? []);
      })
      .catch(() => {
        if (!controller.signal.aborted) setLeadOptions([]);
      });

    if (caps.canManageAllActivities && caps.canLoadEmployeeDirectory) {
      crmService
        .listSalesEmployees(controller.signal)
        .then((list) => {
          if (!controller.signal.aborted) setEmployeeOptions(list);
        })
        .catch(() => {
          if (!controller.signal.aborted) setEmployeeOptions([]);
        });
    }

    return () => controller.abort();
  }, [modalMode, caps.canManageActivities, caps.canManageAllActivities, caps.canLoadEmployeeDirectory]);

  const openCreateModal = () => {
    setEditingRow(null);
    setLeadIdInput("");
    setAssigneeInput("");
    setTaskTitle("");
    setTaskNotes("");
    setPriorityValue("MEDIUM");
    const tomorrow = new Date(Date.now() + 24 * 60 * 60 * 1000);
    setDueAtValue(toDateTimeLocalInput(tomorrow.toISOString()));
    setMutationError(null);
    setModalMode("create");
  };

  const openEditModal = (row: CrmFollowUpRecord) => {
    setEditingRow(row);
    setLeadIdInput(String(row.lead_id));
    setAssigneeInput(row.assigned_employee_id ? String(row.assigned_employee_id) : "");
    setTaskTitle(row.task_title);
    setTaskNotes(row.task_notes ?? "");
    setPriorityValue(row.priority);
    setDueAtValue(toDateTimeLocalInput(row.due_at));
    setMutationError(null);
    setModalMode("edit");
  };

  const handleSaveFollowUp = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submittingRef.current || !modalMode) return;
    setMutationError(null);

    if (taskTitle.trim().length < 3) {
      setMutationError({
        message: "Tiêu đề lịch chăm sóc bắt buộc tối thiểu 3 ký tự.",
        status: null,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }

    const dueIso = fromDateTimeLocalInput(dueAtValue);
    if (!dueIso) {
      setMutationError({
        message: "Vui lòng chọn thời hạn hợp lệ.",
        status: null,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }

    submittingRef.current = true;
    setIsSubmitting(true);
    try {
      if (modalMode === "create") {
        const numericLeadId = Number(leadIdInput);
        if (!Number.isInteger(numericLeadId) || numericLeadId <= 0) {
          setMutationError({
            message: "Vui lòng chọn Lead gắn với Follow-up.",
            status: null,
            requestId: null,
            fieldErrors: [],
          });
          submittingRef.current = false;
          setIsSubmitting(false);
          return;
        }
        const numericAssignee = assigneeInput ? Number(assigneeInput) : undefined;
        await crmService.createFollowUp({
          lead_id: numericLeadId,
          assigned_employee_id:
            numericAssignee && Number.isInteger(numericAssignee) ? numericAssignee : undefined,
          task_title: taskTitle.trim(),
          task_notes: taskNotes.trim() || undefined,
          priority: priorityValue,
          due_at: dueIso,
        });
        pushToast({
          variant: "success",
          title: "Đã tạo Follow-up mới",
          message: `Nhiệm vụ "${taskTitle.trim()}" đã được ghi nhận vào máy chủ.`,
        });
      } else if (editingRow) {
        await crmService.updateFollowUp(editingRow.id, {
          task_title: taskTitle.trim(),
          task_notes: taskNotes.trim(),
          priority: priorityValue,
          due_at: dueIso,
        });
        pushToast({
          variant: "success",
          title: "Đã cập nhật Follow-up",
          message: `Follow-up #${editingRow.id} đã được cập nhật / dời lịch.`,
        });
      }
      setModalMode(null);
      setReloadNonce((n) => n + 1);
    } catch (err: unknown) {
      setMutationError(formatMutationError(err, "Không thể lưu Follow-up."));
    } finally {
      submittingRef.current = false;
      setIsSubmitting(false);
    }
  };

  const handleConfirmStatusAction = async () => {
    if (actionRef.current || !pendingAction) return;
    actionRef.current = true;
    setActionBusy(true);
    try {
      if (pendingAction.kind === "complete") {
        await crmService.completeFollowUp(pendingAction.row.id);
        pushToast({
          variant: "success",
          title: "Đã hoàn thành Follow-up",
          message: `Follow-up #${pendingAction.row.id} đã chuyển sang COMPLETED.`,
        });
      } else {
        await crmService.cancelFollowUp(pendingAction.row.id);
        pushToast({
          variant: "info",
          title: "Đã hủy Follow-up",
          message: `Follow-up #${pendingAction.row.id} đã chuyển sang CANCELLED.`,
        });
      }
      setPendingAction(null);
      setReloadNonce((n) => n + 1);
    } catch (err: unknown) {
      const formatted = formatMutationError(err, "Không thể cập nhật trạng thái Follow-up.");
      setPendingAction(null);
      pushToast({
        variant: "error",
        title: "Thao tác thất bại",
        message: formatted.message,
      });
    } finally {
      actionRef.current = false;
      setActionBusy(false);
    }
  };

  const columns = useMemo<readonly DataTableColumn<CrmFollowUpRecord>[]>(
    () => [
      {
        key: "task",
        header: "Nhiệm vụ Follow-up",
        render: (row) => (
          <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
            <strong>{row.task_title}</strong>
            {row.task_notes && (
              <span style={{ fontSize: "var(--text-xs)", color: "var(--mip-int-text-secondary)" }}>
                {row.task_notes}
              </span>
            )}
          </div>
        ),
      },
      {
        key: "lead",
        header: "Lead liên kết",
        render: (row) => (
          <Link to={`/internal/crm/leads/${row.lead_id}`} className="mono">
            Lead #{row.lead_id} →
          </Link>
        ),
      },
      {
        key: "priority",
        header: "Độ ưu tiên",
        render: (row) => (
          <Badge variant={priorityBadgeVariant(row.priority)}>
            <span className="mono">{row.priority}</span>
          </Badge>
        ),
      },
      {
        key: "status",
        header: "Trạng thái",
        render: (row) => (
          <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
            <Badge variant={statusBadgeVariant(row.status)}>
              <span className="mono">{row.status}</span>
            </Badge>
            {row.is_overdue && row.status === "PENDING" && (
              <Badge variant="danger">QUÁ HẠN</Badge>
            )}
          </div>
        ),
      },
      {
        key: "due_at",
        header: "Hạn xử lý",
        render: (row) => (
          <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {formatDateTimeShort(row.due_at)}
          </span>
        ),
      },
      ...(caps.canManageActivities
        ? [
            {
              key: "actions",
              header: "Thao tác",
              align: "right" as const,
              render: (row: CrmFollowUpRecord) =>
                row.status === "PENDING" ? (
                  <div style={{ display: "inline-flex", gap: "6px", flexWrap: "wrap", justifyContent: "flex-end" }}>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => openEditModal(row)}
                    >
                      Sửa / Dời lịch
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={() => setPendingAction({ kind: "complete", row })}
                    >
                      Hoàn thành
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => setPendingAction({ kind: "cancel", row })}
                    >
                      Hủy
                    </button>
                  </div>
                ) : (
                  <span style={{ fontSize: "var(--text-xs)", color: "var(--mip-int-text-muted)" }}>
                    Đã đóng
                  </span>
                ),
            },
          ]
        : []),
    ],
    [caps.canManageActivities]
  );

  if (!caps.canReadFollowUps) {
    return (
      <AccessDeniedState
        moduleLabel="Lịch chăm sóc"
        roleCode={user?.role_code ?? null}
        backHref="/internal/crm"
        backLabel="Về Tổng quan CRM"
      />
    );
  }

  return (
    <div className="stack-md">
      <PageHeader
        title="Lịch chăm sóc khách hàng"
        subtitle="Theo dõi, dời lịch, hoàn tất hoặc hủy các nhắc việc chăm sóc khách hàng tiềm năng theo hạn xử lý."
        badge={
          caps.isReadOnlyOversight ? (
            <Badge variant="info">Chế độ giám sát</Badge>
          ) : undefined
        }
        actions={
          caps.canManageActivities ? (
            <button type="button" className="btn btn-primary btn-sm" onClick={openCreateModal}>
              + Tạo lịch chăm sóc
            </button>
          ) : undefined
        }
      />

      <FilterBar
        ariaLabel="Lọc danh sách lịch chăm sóc"
        actions={
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => {
              setStatusFilter("");
              setPriorityFilter("");
              setOverdueOnly(false);
              setSortBy("due_at");
              setSortOrder("asc");
              setPage(1);
            }}
          >
            Đặt lại bộ lọc
          </button>
        }
      >
        <FilterGroup label="Trạng thái" htmlFor="mip-fu-status">
          <select
            id="mip-fu-status"
            className="form-input mip-crm-select-compact"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value as FollowUpStatus | "");
              setPage(1);
            }}
          >
            <option value="">Tất cả trạng thái</option>
            {CANONICAL_FOLLOW_UP_STATUSES.map((st) => (
              <option key={st} value={st}>
                {st}
              </option>
            ))}
          </select>
        </FilterGroup>

        <FilterGroup label="Độ ưu tiên" htmlFor="mip-fu-priority">
          <select
            id="mip-fu-priority"
            className="form-input mip-crm-select-compact"
            value={priorityFilter}
            onChange={(e) => {
              setPriorityFilter(e.target.value as FollowUpPriority | "");
              setPage(1);
            }}
          >
            <option value="">Tất cả độ ưu tiên</option>
            {CANONICAL_FOLLOW_UP_PRIORITIES.map((pr) => (
              <option key={pr} value={pr}>
                {pr}
              </option>
            ))}
          </select>
        </FilterGroup>

        <FilterGroup label="Sắp xếp" htmlFor="mip-fu-sort">
          <select
            id="mip-fu-sort"
            className="form-input mip-crm-select-compact"
            value={`${sortBy}:${sortOrder}`}
            onChange={(e) => {
              const [field, ord] = e.target.value.split(":") as [FollowUpSortField, SortOrder];
              setSortBy(field);
              setSortOrder(ord);
              setPage(1);
            }}
          >
            <option value="due_at:asc">Hạn xử lý (sớm nhất)</option>
            <option value="due_at:desc">Hạn xử lý (muộn nhất)</option>
            <option value="priority:desc">Độ ưu tiên (cao → thấp)</option>
            <option value="created_at:desc">Mới tạo gần đây</option>
          </select>
        </FilterGroup>

        <FilterGroup label="Lọc quá hạn" htmlFor="crm-followups-overdue">
          <label htmlFor="crm-followups-overdue" className="mip-crm-checkbox-inline">
            <input
              id="crm-followups-overdue"
              name="overdue_only"
              type="checkbox"
              checked={overdueOnly}
              onChange={(e) => {
                setOverdueOnly(e.target.checked);
                setPage(1);
              }}
            />
            <span>Chỉ hiển thị quá hạn (overdue_only)</span>
          </label>
        </FilterGroup>
      </FilterBar>

      {errorState ? (
        <CrmErrorBanner
          status={errorState.status}
          message={errorState.message}
          requestId={errorState.requestId}
          onRetry={() => setReloadNonce((n) => n + 1)}
        />
      ) : (
        <>
          <DataTable
            columns={columns}
            rows={rows}
            getRowKey={(row) => row.id}
            ariaLabel="Danh sách nhiệm vụ Follow-up"
            isLoading={isLoading}
            emptyTitle="Không có nhiệm vụ Follow-up phù hợp"
            emptyDescription="Không tìm thấy Follow-up nào trong phạm vi phân quyền khớp với bộ lọc hiện tại."
          />
          <CrmPaginationControls
            pagination={pagination}
            isLoading={isLoading}
            onPageChange={setPage}
            onPageSizeChange={(nextSize) => {
              setPageSize(nextSize);
              setPage(1);
            }}
          />
        </>
      )}

      {caps.canManageActivities && (
        <Modal
          isOpen={modalMode !== null}
          title={
            modalMode === "edit"
              ? `Cập nhật / Dời lịch Follow-up #${editingRow?.id ?? ""}`
              : "Tạo nhiệm vụ Follow-up mới"
          }
          description="Nhiệm vụ Follow-up gắn với một Lead hợp lệ trong phạm vi phân quyền của bạn."
          size="md"
          closeOnBackdrop={!isSubmitting}
          closeOnEscape={!isSubmitting}
          onClose={() => setModalMode(null)}
        >
          <form className="stack-md" onSubmit={handleSaveFollowUp}>
            <CrmMutationErrorBox error={mutationError} />

            {modalMode === "create" && (
              <div className="mip-crm-form-field">
                <label htmlFor="mip-fu-lead" className="mip-crm-form-label">
                  Lead liên kết <span aria-hidden="true">*</span>
                </label>
                <select
                  id="mip-fu-lead"
                  className="form-input"
                  value={leadIdInput}
                  onChange={(e) => setLeadIdInput(e.target.value)}
                  disabled={isSubmitting}
                  required
                >
                  <option value="">— Chọn Lead trong phạm vi được cấp quyền —</option>
                  {leadOptions.map((lead) => (
                    <option key={lead.id} value={lead.id}>
                      {lead.lead_code} — {lead.title} ({lead.current_stage_code})
                    </option>
                  ))}
                </select>
              </div>
            )}

            {modalMode === "create" &&
              caps.canManageAllActivities &&
              employeeOptions.length > 0 && (
                <div className="mip-crm-form-field">
                  <label htmlFor="mip-fu-assignee" className="mip-crm-form-label">
                    Nhân viên phụ trách (tùy chọn — mặc định theo người phụ trách cơ hội)
                  </label>
                  <select
                    id="mip-fu-assignee"
                    className="form-input"
                    value={assigneeInput}
                    onChange={(e) => setAssigneeInput(e.target.value)}
                    disabled={isSubmitting}
                  >
                    <option value="">Mặc định theo người phụ trách / người tạo</option>
                    {employeeOptions.map((emp) => (
                      <option key={emp.id} value={emp.id}>
                        {emp.full_name} ({emp.employee_code})
                      </option>
                    ))}
                  </select>
                </div>
              )}

            <div className="mip-crm-form-field">
              <label htmlFor="mip-fu-title" className="mip-crm-form-label">
                Tiêu đề nhiệm vụ <span aria-hidden="true">*</span>
              </label>
              <input
                id="mip-fu-title"
                type="text"
                maxLength={255}
                className="form-input"
                value={taskTitle}
                onChange={(e) => setTaskTitle(e.target.value)}
                disabled={isSubmitting}
                placeholder="Ví dụ: Gọi lại xác nhận đề xuất ngân sách Q3"
                required
              />
            </div>

            <div className="mip-crm-form-grid-2">
              <div className="mip-crm-form-field">
                <label htmlFor="mip-fu-prio" className="mip-crm-form-label">
                  Độ ưu tiên <span aria-hidden="true">*</span>
                </label>
                <select
                  id="mip-fu-prio"
                  className="form-input"
                  value={priorityValue}
                  onChange={(e) => setPriorityValue(e.target.value as FollowUpPriority)}
                  disabled={isSubmitting}
                  required
                >
                  {CANONICAL_FOLLOW_UP_PRIORITIES.map((pr) => (
                    <option key={pr} value={pr}>
                      {pr}
                    </option>
                  ))}
                </select>
              </div>

              <div className="mip-crm-form-field">
                <label htmlFor="mip-fu-due" className="mip-crm-form-label">
                  Hạn xử lý <span aria-hidden="true">*</span>
                </label>
                <input
                  id="mip-fu-due"
                  type="datetime-local"
                  className="form-input"
                  value={dueAtValue}
                  onChange={(e) => setDueAtValue(e.target.value)}
                  disabled={isSubmitting}
                  required
                />
              </div>
            </div>

            <div className="mip-crm-form-field">
              <label htmlFor="mip-fu-notes" className="mip-crm-form-label">
                Ghi chú công việc (task_notes, tùy chọn)
              </label>
              <textarea
                id="mip-fu-notes"
                className="form-input"
                rows={3}
                maxLength={2000}
                value={taskNotes}
                onChange={(e) => setTaskNotes(e.target.value)}
                disabled={isSubmitting}
              />
            </div>

            <div className="mip-crm-form-actions">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setModalMode(null)}
                disabled={isSubmitting}
              >
                Hủy
              </button>
              <button
                type="submit"
                className="btn btn-primary btn-sm"
                disabled={isSubmitting}
                aria-busy={isSubmitting}
              >
                {isSubmitting ? "Đang lưu..." : modalMode === "edit" ? "Lưu cập nhật" : "Tạo Follow-up"}
              </button>
            </div>
          </form>
        </Modal>
      )}

      <ConfirmDialog
        isOpen={pendingAction !== null}
        title={
          pendingAction?.kind === "complete"
            ? "Xác nhận hoàn thành Follow-up"
            : "Xác nhận hủy Follow-up"
        }
        description={
          pendingAction
            ? pendingAction.kind === "complete"
              ? `Đánh dấu lịch chăm sóc #${pendingAction.row.id} ("${pendingAction.row.task_title}") là Hoàn thành?`
              : `Chuyển lịch chăm sóc #${pendingAction.row.id} ("${pendingAction.row.task_title}") sang Đã hủy?`
            : ""
        }
        confirmLabel={pendingAction?.kind === "complete" ? "Đánh dấu hoàn thành" : "Xác nhận hủy"}
        tone={pendingAction?.kind === "cancel" ? "danger" : "default"}
        isConfirming={actionBusy}
        onConfirm={() => {
          void handleConfirmStatusAction();
        }}
        onCancel={() => setPendingAction(null)}
      />

      {caps.isReadOnlyOversight && (
        <InlineFeedback
          variant="info"
          title="Chế độ giám sát chỉ đọc (Audit/Read)"
          message="Tài khoản hiện tại không giữ quyền crm:activity:manage_owned hoặc crm:activity:manage_all nên các nút tạo/sửa/hoàn thành/hủy Follow-up được ẩn."
        />
      )}
    </div>
  );
};

export default FollowUpsPage;

