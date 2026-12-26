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
  CANONICAL_APPOINTMENT_STATUSES,
  CANONICAL_MEETING_FORMATS,
  type AppointmentSortField,
  type AppointmentStatus,
  type CrmAppointmentRecord,
  type CrmEmployeeOption,
  type CrmLeadDetail,
  type MeetingFormat,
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

const MEETING_FORMAT_LABELS: Readonly<Record<MeetingFormat, string>> = {
  ONLINE_MEETING: "Họp trực tuyến (ONLINE_MEETING)",
  IN_PERSON: "Gặp trực tiếp (IN_PERSON)",
  PHONE_CALL: "Điện thoại (PHONE_CALL)",
};

function appointmentStatusVariant(status: AppointmentStatus): BadgeVariant {
  if (status === "COMPLETED") return "success";
  if (status === "CANCELLED" || status === "NO_SHOW") return "danger";
  if (status === "RESCHEDULED") return "warning";
  return "primary";
}

export const AppointmentsPage: React.FC = () => {
  const { user } = useAuth();
  const { pushToast } = useToast();
  const caps = useMemo(() => getCrmWorkflowCapabilities(user), [user]);

  const [statusFilter, setStatusFilter] = useState<AppointmentStatus | "">("");
  const [formatFilter, setFormatFilter] = useState<MeetingFormat | "">("");
  const [sortBy, setSortBy] = useState<AppointmentSortField>("scheduled_start_at");
  const [sortOrder, setSortOrder] = useState<SortOrder>("asc");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [reloadNonce, setReloadNonce] = useState(0);

  const [rows, setRows] = useState<readonly CrmAppointmentRecord[]>([]);
  const [pagination, setPagination] = useState<PaginationMeta>(DEFAULT_PAGINATION);
  const [isLoading, setIsLoading] = useState(true);
  const [errorState, setErrorState] = useState<{
    status: "forbidden" | "not_found" | "validation" | "rate_limited" | "error";
    message: string;
    requestId: string | null;
  } | null>(null);

  const [modalMode, setModalMode] = useState<"create" | "edit" | null>(null);
  const [editingRow, setEditingRow] = useState<CrmAppointmentRecord | null>(null);
  const [leadOptions, setLeadOptions] = useState<readonly CrmLeadDetail[]>([]);
  const [employeeOptions, setEmployeeOptions] = useState<readonly CrmEmployeeOption[]>([]);
  const [leadIdInput, setLeadIdInput] = useState("");
  const [hostEmployeeInput, setHostEmployeeInput] = useState("");
  const [startValue, setStartValue] = useState("");
  const [endValue, setEndValue] = useState("");
  const [formatValue, setFormatValue] = useState<MeetingFormat>("ONLINE_MEETING");
  const [statusValue, setStatusValue] = useState<AppointmentStatus>("SCHEDULED");
  const [locationValue, setLocationValue] = useState("");
  const [agendaValue, setAgendaValue] = useState("");
  const [internalNotesValue, setInternalNotesValue] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [mutationError, setMutationError] = useState<FormattedMutationError | null>(null);
  const submittingRef = useRef(false);

  const [cancelTarget, setCancelTarget] = useState<CrmAppointmentRecord | null>(null);
  const [cancelBusy, setCancelBusy] = useState(false);
  const cancelRef = useRef(false);

  useEffect(() => {
    if (!caps.canReadAppointments) {
      setIsLoading(false);
      return;
    }

    const controller = new AbortController();
    setIsLoading(true);
    setErrorState(null);

    crmService
      .listAppointments(
        {
          status: statusFilter,
          meeting_format: formatFilter,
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
            message: "Không thể tải danh sách lịch hẹn từ máy chủ.",
            requestId: null,
          });
        }
        setIsLoading(false);
      });

    return () => controller.abort();
  }, [caps.canReadAppointments, statusFilter, formatFilter, page, pageSize, sortBy, sortOrder, reloadNonce]);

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
    setHostEmployeeInput("");
    const start = new Date(Date.now() + 2 * 60 * 60 * 1000);
    const end = new Date(start.getTime() + 45 * 60 * 1000);
    setStartValue(toDateTimeLocalInput(start.toISOString()));
    setEndValue(toDateTimeLocalInput(end.toISOString()));
    setFormatValue("ONLINE_MEETING");
    setStatusValue("SCHEDULED");
    setLocationValue("");
    setAgendaValue("");
    setInternalNotesValue("");
    setMutationError(null);
    setModalMode("create");
  };

  const openEditModal = (row: CrmAppointmentRecord) => {
    setEditingRow(row);
    setLeadIdInput(String(row.lead_id));
    setHostEmployeeInput(row.host_employee_id ? String(row.host_employee_id) : "");
    setStartValue(toDateTimeLocalInput(row.scheduled_start_at));
    setEndValue(toDateTimeLocalInput(row.scheduled_end_at));
    setFormatValue(row.meeting_format);
    setStatusValue(row.status);
    setLocationValue(row.meeting_link_or_location ?? "");
    setAgendaValue(row.agenda_notes ?? "");
    setInternalNotesValue(row.internal_notes ?? "");
    setMutationError(null);
    setModalMode("edit");
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submittingRef.current || !modalMode) return;
    setMutationError(null);

    const startIso = fromDateTimeLocalInput(startValue);
    const endIso = fromDateTimeLocalInput(endValue);
    if (!startIso || !endIso) {
      setMutationError({
        message: "Vui lòng chọn đầy đủ thời gian bắt đầu và kết thúc hợp lệ.",
        status: null,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }
    if (new Date(endIso).getTime() <= new Date(startIso).getTime()) {
      setMutationError({
        message: "Thời gian kết thúc phải sau thời gian bắt đầu.",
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
            message: "Vui lòng chọn Lead gắn với lịch hẹn.",
            status: null,
            requestId: null,
            fieldErrors: [],
          });
          submittingRef.current = false;
          setIsSubmitting(false);
          return;
        }
        const numericHost = hostEmployeeInput ? Number(hostEmployeeInput) : undefined;
        await crmService.createAppointment({
          lead_id: numericLeadId,
          host_employee_id: numericHost && Number.isInteger(numericHost) ? numericHost : undefined,
          scheduled_start_at: startIso,
          scheduled_end_at: endIso,
          meeting_format: formatValue,
          meeting_link_or_location: locationValue.trim() || undefined,
          agenda_notes: agendaValue.trim() || undefined,
          internal_notes: internalNotesValue.trim() || undefined,
        });
        pushToast({
          variant: "success",
          title: "Đã tạo lịch hẹn mới",
          message: `Lịch hẹn cho cơ hội #${numericLeadId} đã được lưu thành công.`,
        });
      } else if (editingRow) {
        await crmService.updateAppointment(editingRow.id, {
          scheduled_start_at: startIso,
          scheduled_end_at: endIso,
          meeting_format: formatValue,
          meeting_link_or_location: locationValue.trim(),
          status: statusValue,
          agenda_notes: agendaValue.trim(),
          internal_notes: internalNotesValue.trim(),
        });
        pushToast({
          variant: "success",
          title: "Đã cập nhật lịch hẹn",
          message: `Lịch hẹn #${editingRow.id} đã được cập nhật.`,
        });
      }
      setModalMode(null);
      setReloadNonce((n) => n + 1);
    } catch (err: unknown) {
      setMutationError(formatMutationError(err, "Không thể lưu lịch hẹn."));
    } finally {
      submittingRef.current = false;
      setIsSubmitting(false);
    }
  };

  const handleConfirmCancel = async () => {
    if (cancelRef.current || !cancelTarget) return;
    cancelRef.current = true;
    setCancelBusy(true);
    try {
      await crmService.cancelAppointment(cancelTarget.id);
      pushToast({
        variant: "info",
        title: "Đã hủy lịch hẹn",
        message: `Lịch hẹn #${cancelTarget.id} đã chuyển sang CANCELLED.`,
      });
      setCancelTarget(null);
      setReloadNonce((n) => n + 1);
    } catch (err: unknown) {
      const formatted = formatMutationError(err, "Không thể hủy lịch hẹn.");
      setCancelTarget(null);
      pushToast({
        variant: "error",
        title: "Hủy lịch hẹn thất bại",
        message: formatted.message,
      });
    } finally {
      cancelRef.current = false;
      setCancelBusy(false);
    }
  };

  const columns = useMemo<readonly DataTableColumn<CrmAppointmentRecord>[]>(
    () => [
      {
        key: "schedule",
        header: "Thời gian",
        render: (row) => (
          <div className="mono" style={{ fontSize: "var(--text-xs)" }}>
            <div>{formatDateTimeShort(row.scheduled_start_at)}</div>
            <div style={{ color: "var(--mip-int-text-muted)" }}>
              → {formatDateTimeShort(row.scheduled_end_at)}
            </div>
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
        key: "format",
        header: "Hình thức & Địa điểm",
        render: (row) => (
          <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
            <Badge variant="neutral">
              <span className="mono">{row.meeting_format}</span>
            </Badge>
            {row.meeting_link_or_location && (
              <span style={{ fontSize: "var(--text-xs)", color: "var(--mip-int-text-secondary)" }}>
                {row.meeting_link_or_location}
              </span>
            )}
          </div>
        ),
      },
      {
        key: "agenda",
        header: "Nội dung buổi hẹn",
        render: (row) => row.agenda_notes ?? "—",
      },
      {
        key: "status",
        header: "Trạng thái",
        render: (row) => (
          <Badge variant={appointmentStatusVariant(row.status)}>
            <span className="mono">{row.status}</span>
          </Badge>
        ),
      },
      ...(caps.canManageActivities
        ? [
            {
              key: "actions",
              header: "Thao tác",
              align: "right" as const,
              render: (row: CrmAppointmentRecord) =>
                row.status !== "CANCELLED" && row.status !== "COMPLETED" ? (
                  <div style={{ display: "inline-flex", gap: "6px", flexWrap: "wrap", justifyContent: "flex-end" }}>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => openEditModal(row)}
                    >
                      Cập nhật / Dời lịch
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => setCancelTarget(row)}
                    >
                      Hủy lịch
                    </button>
                  </div>
                ) : (
                  <span style={{ fontSize: "var(--text-xs)", color: "var(--mip-int-text-muted)" }}>
                    Đã kết thúc
                  </span>
                ),
            },
          ]
        : []),
    ],
    [caps.canManageActivities]
  );

  if (!caps.canReadAppointments) {
    return (
      <AccessDeniedState
        moduleLabel="Lịch hẹn"
        roleCode={user?.role_code ?? null}
        backHref="/internal/crm"
        backLabel="Về Tổng quan CRM"
      />
    );
  }

  return (
    <div className="stack-md">
      <PageHeader
        title="Lịch hẹn tư vấn"
        subtitle="Quản lý và theo dõi lịch hẹn trao đổi trực tuyến, gặp trực tiếp hoặc điện thoại với khách hàng tiềm năng."
        badge={
          caps.isReadOnlyOversight ? (
            <Badge variant="info">Chế độ giám sát</Badge>
          ) : undefined
        }
        actions={
          caps.canManageActivities ? (
            <button type="button" className="btn btn-primary btn-sm" onClick={openCreateModal}>
              + Tạo lịch hẹn
            </button>
          ) : undefined
        }
      />

      <FilterBar
        ariaLabel="Lọc danh sách lịch hẹn"
        actions={
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => {
              setStatusFilter("");
              setFormatFilter("");
              setSortBy("scheduled_start_at");
              setSortOrder("asc");
              setPage(1);
            }}
          >
            Đặt lại bộ lọc
          </button>
        }
      >
        <FilterGroup label="Trạng thái" htmlFor="mip-apt-status">
          <select
            id="mip-apt-status"
            className="form-input mip-crm-select-compact"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value as AppointmentStatus | "");
              setPage(1);
            }}
          >
            <option value="">Tất cả trạng thái</option>
            {CANONICAL_APPOINTMENT_STATUSES.map((st) => (
              <option key={st} value={st}>
                {st}
              </option>
            ))}
          </select>
        </FilterGroup>

        <FilterGroup label="Hình thức gặp" htmlFor="mip-apt-format">
          <select
            id="mip-apt-format"
            className="form-input mip-crm-select-compact"
            value={formatFilter}
            onChange={(e) => {
              setFormatFilter(e.target.value as MeetingFormat | "");
              setPage(1);
            }}
          >
            <option value="">Tất cả hình thức</option>
            {CANONICAL_MEETING_FORMATS.map((fmt) => (
              <option key={fmt} value={fmt}>
                {MEETING_FORMAT_LABELS[fmt]}
              </option>
            ))}
          </select>
        </FilterGroup>

        <FilterGroup label="Sắp xếp" htmlFor="mip-apt-sort">
          <select
            id="mip-apt-sort"
            className="form-input mip-crm-select-compact"
            value={`${sortBy}:${sortOrder}`}
            onChange={(e) => {
              const [field, ord] = e.target.value.split(":") as [AppointmentSortField, SortOrder];
              setSortBy(field);
              setSortOrder(ord);
              setPage(1);
            }}
          >
            <option value="scheduled_start_at:asc">Thời gian bắt đầu (sớm nhất)</option>
            <option value="scheduled_start_at:desc">Thời gian bắt đầu (muộn nhất)</option>
            <option value="created_at:desc">Mới tạo gần đây</option>
          </select>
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
            ariaLabel="Danh sách lịch hẹn CRM"
            isLoading={isLoading}
            emptyTitle="Không có lịch hẹn phù hợp"
            emptyDescription="Không tìm thấy lịch hẹn nào trong phạm vi quyền khớp bộ lọc hiện tại."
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
              ? `Cập nhật / Dời lịch hẹn #${editingRow?.id ?? ""}`
              : "Tạo lịch hẹn tư vấn mới"
          }
          description="Thời gian kết thúc bắt buộc sau thời gian bắt đầu."
          size="md"
          closeOnBackdrop={!isSubmitting}
          closeOnEscape={!isSubmitting}
          onClose={() => setModalMode(null)}
        >
          <form className="stack-md" onSubmit={handleSave}>
            <CrmMutationErrorBox error={mutationError} />

            {modalMode === "create" && (
              <div className="mip-crm-form-field">
                <label htmlFor="mip-apt-lead" className="mip-crm-form-label">
                  Lead liên kết <span aria-hidden="true">*</span>
                </label>
                <select
                  id="mip-apt-lead"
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
                  <label htmlFor="mip-apt-host" className="mip-crm-form-label">
                    Nhân viên chủ trì (host_employee_id, tùy chọn)
                  </label>
                  <select
                    id="mip-apt-host"
                    className="form-input"
                    value={hostEmployeeInput}
                    onChange={(e) => setHostEmployeeInput(e.target.value)}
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

            <div className="mip-crm-form-grid-2">
              <div className="mip-crm-form-field">
                <label htmlFor="mip-apt-start" className="mip-crm-form-label">
                  Bắt đầu <span aria-hidden="true">*</span>
                </label>
                <input
                  id="mip-apt-start"
                  type="datetime-local"
                  className="form-input"
                  value={startValue}
                  onChange={(e) => setStartValue(e.target.value)}
                  disabled={isSubmitting}
                  required
                />
              </div>

              <div className="mip-crm-form-field">
                <label htmlFor="mip-apt-end" className="mip-crm-form-label">
                  Kết thúc <span aria-hidden="true">*</span>
                </label>
                <input
                  id="mip-apt-end"
                  type="datetime-local"
                  className="form-input"
                  value={endValue}
                  onChange={(e) => setEndValue(e.target.value)}
                  disabled={isSubmitting}
                  required
                />
              </div>
            </div>

            <div className="mip-crm-form-grid-2">
              <div className="mip-crm-form-field">
                <label htmlFor="mip-apt-fmt" className="mip-crm-form-label">
                  Hình thức gặp <span aria-hidden="true">*</span>
                </label>
                <select
                  id="mip-apt-fmt"
                  className="form-input"
                  value={formatValue}
                  onChange={(e) => setFormatValue(e.target.value as MeetingFormat)}
                  disabled={isSubmitting}
                  required
                >
                  {CANONICAL_MEETING_FORMATS.map((fmt) => (
                    <option key={fmt} value={fmt}>
                      {MEETING_FORMAT_LABELS[fmt]}
                    </option>
                  ))}
                </select>
              </div>

              {modalMode === "edit" && (
                <div className="mip-crm-form-field">
                  <label htmlFor="mip-apt-edit-status" className="mip-crm-form-label">
                    Trạng thái lịch hẹn
                  </label>
                  <select
                    id="mip-apt-edit-status"
                    className="form-input"
                    value={statusValue}
                    onChange={(e) => setStatusValue(e.target.value as AppointmentStatus)}
                    disabled={isSubmitting}
                  >
                    {CANONICAL_APPOINTMENT_STATUSES.map((st) => (
                      <option key={st} value={st}>
                        {st}
                      </option>
                    ))}
                  </select>
                </div>
              )}
            </div>

            <div className="mip-crm-form-field">
              <label htmlFor="mip-apt-location" className="mip-crm-form-label">
                Liên kết phòng họp / Địa điểm (tùy chọn)
              </label>
              <input
                id="mip-apt-location"
                type="text"
                maxLength={500}
                className="form-input"
                value={locationValue}
                onChange={(e) => setLocationValue(e.target.value)}
                disabled={isSubmitting}
                placeholder="Google Meet link, số điện thoại hoặc địa chỉ họp..."
              />
            </div>

            <div className="mip-crm-form-field">
              <label htmlFor="mip-apt-agenda" className="mip-crm-form-label">
                Chương trình làm việc (agenda_notes, tùy chọn)
              </label>
              <textarea
                id="mip-apt-agenda"
                className="form-input"
                rows={2}
                maxLength={2000}
                value={agendaValue}
                onChange={(e) => setAgendaValue(e.target.value)}
                disabled={isSubmitting}
              />
            </div>

            <div className="mip-crm-form-field">
              <label htmlFor="mip-apt-notes" className="mip-crm-form-label">
                Ghi chú nội bộ (internal_notes, tùy chọn)
              </label>
              <textarea
                id="mip-apt-notes"
                className="form-input"
                rows={2}
                maxLength={2000}
                value={internalNotesValue}
                onChange={(e) => setInternalNotesValue(e.target.value)}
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
                {isSubmitting ? "Đang lưu..." : modalMode === "edit" ? "Lưu lịch hẹn" : "Tạo lịch hẹn"}
              </button>
            </div>
          </form>
        </Modal>
      )}

      <ConfirmDialog
        isOpen={cancelTarget !== null}
        title="Xác nhận hủy lịch hẹn"
        description={
          cancelTarget
            ? `Chuyển lịch hẹn #${cancelTarget.id} (Lead #${cancelTarget.lead_id}) sang trạng thái CANCELLED?`
            : ""
        }
        confirmLabel="Xác nhận hủy lịch"
        tone="danger"
        isConfirming={cancelBusy}
        onConfirm={() => {
          void handleConfirmCancel();
        }}
        onCancel={() => setCancelTarget(null)}
      />

      {caps.isReadOnlyOversight && (
        <InlineFeedback
          variant="info"
          title="Chế độ giám sát chỉ đọc (Audit/Read)"
          message="Tài khoản hiện tại chỉ xem lịch hẹn theo quyền đọc; không hiển thị thao tác tạo/sửa/hủy."
        />
      )}
    </div>
  );
};

export default AppointmentsPage;

