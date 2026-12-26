import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ConfirmDialog,
  DataTable,
  FilterBar,
  FilterGroup,
  InlineFeedback,
  Modal,
  SkeletonBlock,
  useToast,
  type DataTableColumn,
} from "../../../components/internal";
import { Badge, type BadgeVariant } from "../../../components/ui/Primitives";
import { crmService } from "../../../services/crmService";
import { formatDateTimeShort, formatPipelineValue } from "../../../services/dashboardService";
import { ApiClientError, type ValidationFieldError } from "../../../types/api";
import {
  CANONICAL_INTERACTION_CHANNELS,
  type CrmEmployeeOption,
  type CrmInteractionRecord,
  type CrmLeadDetail,
  type CustomerNeedDetail,
  type CustomerNeedHistoryItem,
  type InteractionChannel,
} from "../../../types/crm";
import type { PaginationMeta } from "../../../types/dashboard";
import {
  getAvailableStageTransitions,
  type AllowedStageTransition,
  type CrmWorkflowCapabilities,
} from "../crmAccess";
import { CrmPaginationControls, CrmStageBadge } from "./CrmShared";

export const CANONICAL_MARKETING_SERVICE_CODES = [
  "PAID_ADS",
  "MARKETING_ANALYTICS",
  "DIGITAL_MARKETING",
  "DIGITAL_TRANSFORMATION",
  "WEB_DESIGN",
  "LOCAL_SEO_MAPS",
  "CONTENT_SOCIAL",
  "INFLUENCER_KOL",
  "EMAIL_AUTOMATION",
] as const;

export const INTERACTION_CHANNEL_LABELS: Readonly<Record<InteractionChannel, string>> = {
  CALL: "Cuộc gọi (CALL)",
  EMAIL: "Email (EMAIL)",
  MEETING: "Cuộc họp (MEETING)",
  ZALO: "Zalo (ZALO)",
  WHATSAPP: "WhatsApp (WHATSAPP)",
  INTERNAL_NOTE: "Ghi chú nội bộ (INTERNAL_NOTE)",
  OTHER: "Khác (OTHER)",
};

export interface FormattedMutationError {
  readonly message: string;
  readonly status: number | null;
  readonly requestId: string | null;
  readonly fieldErrors: readonly ValidationFieldError[];
}

export function formatMutationError(
  err: unknown,
  fallbackMessage: string
): FormattedMutationError {
  if (err instanceof ApiClientError) {
    let prefix = "";
    if (err.status === 403) {
      prefix = "Không đủ quyền hoặc ngoài phạm vi dữ liệu cho phép: ";
    } else if (err.status === 409) {
      prefix = "Xung đột trạng thái dữ liệu từ máy chủ: ";
    } else if (err.status === 422) {
      prefix = "Dữ liệu gửi lên chưa đáp ứng yêu cầu kiểm tra: ";
    } else if (err.status === 429) {
      prefix = "Vượt quá giới hạn tần suất thao tác: ";
    }
    return {
      message: `${prefix}${err.message || fallbackMessage}`,
      status: err.status,
      requestId: err.requestId,
      fieldErrors: err.fieldErrors,
    };
  }
  return {
    message: fallbackMessage,
    status: null,
    requestId: null,
    fieldErrors: [],
  };
}

export function toDateTimeLocalInput(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
    date.getHours()
  )}:${pad(date.getMinutes())}`;
}

export function fromDateTimeLocalInput(localValue: string): string | null {
  if (!localValue.trim()) return null;
  const date = new Date(localValue);
  if (Number.isNaN(date.getTime())) return null;
  return date.toISOString();
}

export const CrmMutationErrorBox: React.FC<{
  readonly error: FormattedMutationError | null;
}> = ({ error }) => {
  if (!error) return null;
  return (
    <div className="stack-xs" role="alert">
      <InlineFeedback
        variant={error.status === 403 || error.status === 409 || error.status === 429 ? "warning" : "error"}
        title="Thao tác chưa được máy chủ chấp nhận"
        message={error.message}
      />
      {error.fieldErrors.length > 0 && (
        <ul className="mip-crm-field-error-list">
          {error.fieldErrors.map((fe, idx) => (
            <li key={`${fe.field}-${idx}`}>
              <code className="mono">{fe.field || "payload"}</code>: {fe.message}
            </li>
          ))}
        </ul>
      )}
      {error.requestId && (
        <div className="mono mip-dash-request-id">Request ID: {error.requestId}</div>
      )}
    </div>
  );
};

function interactionChannelBadgeVariant(channel: InteractionChannel): BadgeVariant {
  if (channel === "INTERNAL_NOTE") return "warning";
  if (channel === "MEETING" || channel === "CALL") return "primary";
  if (channel === "EMAIL") return "info";
  return "neutral";
}

function transitionKindLabel(kind: AllowedStageTransition["kind"]): string {
  switch (kind) {
    case "standard":
      return "Chuyển bước tiêu chuẩn";
    case "fast_track":
      return "Chuyển vượt bước";
    case "backward":
      return "Lùi giai đoạn";
    case "terminal_loss":
      return "Đóng thất bại (LOST)";
    case "reopen":
      return "Mở lại cơ hội (Reopen)";
  }
}

/*
 * 1. Lead Assign / Reassign Modal (`POST /api/v1/crm/leads/{lead_id}/assign`)
 */

export const LeadAssignModal: React.FC<{
  readonly isOpen: boolean;
  readonly lead: CrmLeadDetail;
  readonly canLoadEmployees: boolean;
  readonly onClose: () => void;
  readonly onAssigned: () => void;
}> = ({ isOpen, lead, canLoadEmployees, onClose, onAssigned }) => {
  const { pushToast } = useToast();
  const [employees, setEmployees] = useState<readonly CrmEmployeeOption[]>([]);
  const [employeesLoading, setEmployeesLoading] = useState(false);
  const [employeesError, setEmployeesError] = useState<string | null>(null);

  const [selectedEmployeeId, setSelectedEmployeeId] = useState<string>(
    lead.lead_owner_employee_id ? String(lead.lead_owner_employee_id) : ""
  );
  const [reason, setReason] = useState("");
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [mutationError, setMutationError] = useState<FormattedMutationError | null>(null);
  const submittingRef = useRef(false);

  useEffect(() => {
    if (!isOpen) return;
    setSelectedEmployeeId(lead.lead_owner_employee_id ? String(lead.lead_owner_employee_id) : "");
    setReason("");
    setMutationError(null);
    setConfirmOpen(false);

    if (!canLoadEmployees) {
      setEmployees([]);
      setEmployeesError("Tài khoản không có quyền đọc danh sách nhân viên phụ trách (/crm/employees).");
      return;
    }

    const controller = new AbortController();
    setEmployeesLoading(true);
    setEmployeesError(null);
    crmService
      .listSalesEmployees(controller.signal)
      .then((list) => {
        if (controller.signal.aborted) return;
        setEmployees(list);
        setEmployeesLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;
        setEmployees([]);
        setEmployeesError(
          err instanceof ApiClientError
            ? err.message
            : "Không thể tải danh sách nhân viên Sales từ máy chủ."
        );
        setEmployeesLoading(false);
      });

    return () => controller.abort();
  }, [isOpen, lead.lead_owner_employee_id, canLoadEmployees]);

  const numericEmployeeId = Number(selectedEmployeeId);
  const selectedEmployee = employees.find((emp) => emp.id === numericEmployeeId) ?? null;
  const trimmedReason = reason.trim();

  const handleRequestConfirm = (e: React.FormEvent) => {
    e.preventDefault();
    setMutationError(null);
    if (!Number.isInteger(numericEmployeeId) || numericEmployeeId <= 0) {
      setMutationError({
        message: "Vui lòng chọn nhân viên phụ trách Lead hợp lệ.",
        status: null,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }
    if (trimmedReason.length < 5) {
      setMutationError({
        message: "Lý do phân công (assignment_reason) bắt buộc tối thiểu 5 ký tự.",
        status: null,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }
    setConfirmOpen(true);
  };

  const handleConfirmAssign = async () => {
    if (submittingRef.current) return;
    submittingRef.current = true;
    setIsSubmitting(true);
    setMutationError(null);
    try {
      await crmService.assignLeadOwner(lead.id, {
        employee_id: numericEmployeeId,
        assignment_reason: trimmedReason,
      });
      setConfirmOpen(false);
      pushToast({
        variant: "success",
        title: "Đã cập nhật người phụ trách",
        message: `Lead ${lead.lead_code} đã được phân công cho ${selectedEmployee?.full_name ?? `#${numericEmployeeId}`}.`,
      });
      onAssigned();
      onClose();
    } catch (err: unknown) {
      setConfirmOpen(false);
      setMutationError(formatMutationError(err, "Không thể phân công Lead."));
    } finally {
      submittingRef.current = false;
      setIsSubmitting(false);
    }
  };

  return (
    <>
      <Modal
        isOpen={isOpen}
        title={lead.lead_owner_employee_id ? "Chuyển người phụ trách cơ hội" : "Phân công phụ trách cơ hội"}
        description={`Cơ hội ${lead.lead_code} — ${lead.title}. Thay đổi này không làm thay đổi người phụ trách doanh nghiệp.`}
        size="md"
        closeOnBackdrop={!isSubmitting}
        closeOnEscape={!isSubmitting}
        onClose={onClose}
      >
        <form className="stack-md" onSubmit={handleRequestConfirm}>
          <InlineFeedback
            variant="info"
            title="Nguyên tắc tách bạch quyền sở hữu"
            message="Thao tác này chỉ cập nhật người phụ trách cơ hội và lưu lịch sử phân công. Người phụ trách doanh nghiệp được giữ nguyên."
          />

          {employeesError && (
            <InlineFeedback variant="warning" title="Không tải được danh sách nhân viên" message={employeesError} />
          )}

          <CrmMutationErrorBox error={mutationError} />

          <div className="mip-crm-form-field">
            <label htmlFor="mip-assign-employee" className="mip-crm-form-label">
              Nhân viên phụ trách <span aria-hidden="true">*</span>
            </label>
            {employeesLoading ? (
              <SkeletonBlock height="40px" />
            ) : (
              <select
                id="mip-assign-employee"
                className="form-input"
                value={selectedEmployeeId}
                onChange={(e) => setSelectedEmployeeId(e.target.value)}
                disabled={isSubmitting || employees.length === 0}
                required
              >
                <option value="">— Chọn nhân viên trong phạm vi phân quyền —</option>
                {employees.map((emp) => (
                  <option key={emp.id} value={emp.id}>
                    {emp.full_name} ({emp.employee_code}
                    {emp.job_title ? ` · ${emp.job_title}` : ""})
                  </option>
                ))}
              </select>
            )}
          </div>

          <div className="mip-crm-form-field">
            <label htmlFor="mip-assign-reason" className="mip-crm-form-label">
              Lý do phân công / tái phân công <span aria-hidden="true">*</span>
            </label>
            <textarea
              id="mip-assign-reason"
              className="form-input"
              rows={3}
              maxLength={500}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              disabled={isSubmitting}
              placeholder="Ví dụ: Chuyển phụ trách theo khu vực/ngành hàng phù hợp (tối thiểu 5 ký tự)..."
              required
            />
            <span className="mip-crm-form-hint">{trimmedReason.length} / 500 ký tự (tối thiểu 5 ký tự)</span>
          </div>

          <div className="mip-crm-form-actions">
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={onClose}
              disabled={isSubmitting}
            >
              Hủy
            </button>
            <button
              type="submit"
              className="btn btn-primary btn-sm"
              disabled={isSubmitting || employeesLoading || employees.length === 0}
            >
              Tiếp tục xác nhận phân công
            </button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        isOpen={confirmOpen}
        title="Xác nhận phân công phụ trách"
        description={`Bạn sắp phân công Lead ${lead.lead_code} cho ${
          selectedEmployee ? `${selectedEmployee.full_name} (${selectedEmployee.employee_code})` : `#${numericEmployeeId}`
        }. Người phụ trách doanh nghiệp hiện tại sẽ được giữ nguyên.`}
        confirmLabel="Xác nhận phân công"
        isConfirming={isSubmitting}
        onConfirm={handleConfirmAssign}
        onCancel={() => setConfirmOpen(false)}
      >
        <p style={{ fontSize: "var(--text-xs)", color: "var(--mip-int-text-secondary)" }}>
          Lý do ghi nhận vào Audit / Assignment History: <strong>{trimmedReason}</strong>
        </p>
      </ConfirmDialog>
    </>
  );
};

/*
 * 2. Pipeline Stage Transition Modal (`PATCH /api/v1/crm/leads/{lead_id}/stage`)
 */

export const LeadStageTransitionModal: React.FC<{
  readonly isOpen: boolean;
  readonly lead: CrmLeadDetail;
  readonly caps: CrmWorkflowCapabilities;
  readonly hasCustomerNeed: boolean;
  readonly onClose: () => void;
  readonly onTransitioned: () => void;
}> = ({ isOpen, lead, caps, hasCustomerNeed, onClose, onTransitioned }) => {
  const { pushToast } = useToast();
  const allowedOptions = useMemo(
    () => getAvailableStageTransitions(lead.current_stage_code, caps, hasCustomerNeed),
    [lead.current_stage_code, caps, hasCustomerNeed]
  );

  const [toStageCode, setToStageCode] = useState<string>("");
  const [changeNote, setChangeNote] = useState("");
  const [lostReason, setLostReason] = useState("");
  const [reopenReason, setReopenReason] = useState("");
  const [estimatedValueInput, setEstimatedValueInput] = useState("");
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [mutationError, setMutationError] = useState<FormattedMutationError | null>(null);
  const submittingRef = useRef(false);

  useEffect(() => {
    if (!isOpen) return;
    setToStageCode(allowedOptions[0]?.toStageCode ?? "");
    setChangeNote("");
    setLostReason("");
    setReopenReason("");
    setEstimatedValueInput(lead.estimated_value !== null ? String(lead.estimated_value) : "");
    setMutationError(null);
    setConfirmOpen(false);
  }, [isOpen, allowedOptions, lead.estimated_value]);

  const selectedOption =
    allowedOptions.find((opt) => opt.toStageCode === toStageCode) ?? null;

  const executeTransition = async () => {
    if (submittingRef.current || !selectedOption) return;
    submittingRef.current = true;
    setIsSubmitting(true);
    setMutationError(null);

    try {
      const parsedEst = estimatedValueInput.trim() ? Number(estimatedValueInput.trim()) : undefined;
      await crmService.transitionLeadStage(lead.id, {
        to_stage_code: selectedOption.toStageCode,
        change_note: changeNote.trim() || undefined,
        lost_reason: selectedOption.requiresLostReason ? lostReason.trim() : undefined,
        reopen_reason: selectedOption.requiresReopenReason ? reopenReason.trim() : undefined,
        estimated_value:
          parsedEst !== undefined && Number.isFinite(parsedEst) ? parsedEst : undefined,
      });
      setConfirmOpen(false);
      pushToast({
        variant: "success",
        title: "Đã chuyển giai đoạn Pipeline",
        message: `Lead ${lead.lead_code}: ${lead.current_stage_code} → ${selectedOption.toStageCode}.`,
      });
      onTransitioned();
      onClose();
    } catch (err: unknown) {
      setConfirmOpen(false);
      setMutationError(formatMutationError(err, "Máy chủ từ chối chuyển giai đoạn."));
    } finally {
      submittingRef.current = false;
      setIsSubmitting(false);
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setMutationError(null);
    if (!selectedOption) {
      setMutationError({
        message: "Không có bước chuyển giai đoạn hợp lệ cho quyền hiện tại.",
        status: null,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }
    if (selectedOption.requiresLostReason && lostReason.trim().length < 5) {
      setMutationError({
        message: "Khi chuyển sang LOST, bắt buộc nhập lý do thất bại tối thiểu 5 ký tự.",
        status: null,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }
    if (selectedOption.requiresReopenReason && reopenReason.trim().length < 5) {
      setMutationError({
        message: "Khi mở lại Lead từ WON/LOST, bắt buộc nhập lý do mở lại tối thiểu 5 ký tự.",
        status: null,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }
    if (estimatedValueInput.trim()) {
      const parsed = Number(estimatedValueInput.trim());
      if (!Number.isFinite(parsed) || parsed < 0) {
        setMutationError({
          message: "Giá trị ước tính phải là số không âm.",
          status: null,
          requestId: null,
          fieldErrors: [],
        });
        return;
      }
    }

    if (selectedOption.requiresConfirmation) {
      setConfirmOpen(true);
    } else {
      void executeTransition();
    }
  };

  return (
    <>
      <Modal
        isOpen={isOpen}
        title="Chuyển giai đoạn Pipeline (8 giai đoạn chuẩn)"
        description={`Cơ hội ${lead.lead_code} hiện đang ở giai đoạn ${lead.current_stage_code}. Hệ thống sẽ tự động kiểm tra điều kiện chuyển bước.`}
        size="md"
        closeOnBackdrop={!isSubmitting}
        closeOnEscape={!isSubmitting}
        onClose={onClose}
      >
        {allowedOptions.length === 0 ? (
          <div className="stack-md">
            <InlineFeedback
              variant="warning"
              title="Không có bước chuyển giai đoạn khả dụng"
              message={
                lead.current_stage_code === "WON" || lead.current_stage_code === "LOST"
                  ? "Lead đang ở trạng thái kết thúc (WON/LOST). Chỉ vai trò có quyền crm:pipeline:reopen_terminal mới được mở lại."
                  : "Tài khoản hiện tại không có quyền thực hiện chuyển giai đoạn tiếp theo cho Lead này."
              }
            />
            <div className="mip-crm-form-actions">
              <button type="button" className="btn btn-secondary btn-sm" onClick={onClose}>
                Đóng
              </button>
            </div>
          </div>
        ) : (
          <form className="stack-md" onSubmit={handleSubmit}>
            <div style={{ display: "flex", alignItems: "center", gap: "var(--space-3)", flexWrap: "wrap" }}>
              <span style={{ fontSize: "var(--text-xs)", color: "var(--mip-int-text-muted)" }}>
                Giai đoạn hiện tại:
              </span>
              <CrmStageBadge stageCode={lead.current_stage_code} />
            </div>

            <CrmMutationErrorBox error={mutationError} />

            <div className="mip-crm-form-field">
              <label htmlFor="mip-stage-target" className="mip-crm-form-label">
                Giai đoạn đích hợp lệ <span aria-hidden="true">*</span>
              </label>
              <select
                id="mip-stage-target"
                className="form-input"
                value={toStageCode}
                onChange={(e) => setToStageCode(e.target.value)}
                disabled={isSubmitting}
                required
              >
                {allowedOptions.map((opt) => (
                  <option key={opt.toStageCode} value={opt.toStageCode}>
                    {opt.toStageCode} — {transitionKindLabel(opt.kind)}
                  </option>
                ))}
              </select>
            </div>

            {selectedOption?.requiresLostReason && (
              <div className="mip-crm-form-field">
                <label htmlFor="mip-stage-lost-reason" className="mip-crm-form-label">
                  Lý do thất bại (lost_reason) <span aria-hidden="true">*</span>
                </label>
                <textarea
                  id="mip-stage-lost-reason"
                  className="form-input"
                  rows={3}
                  maxLength={500}
                  value={lostReason}
                  onChange={(e) => setLostReason(e.target.value)}
                  disabled={isSubmitting}
                  placeholder="Ghi rõ lý do khách hàng không tiếp tục (tối thiểu 5 ký tự)..."
                  required
                />
              </div>
            )}

            {selectedOption?.requiresReopenReason && (
              <div className="mip-crm-form-field">
                <label htmlFor="mip-stage-reopen-reason" className="mip-crm-form-label">
                  Lý do mở lại cơ hội (reopen_reason) <span aria-hidden="true">*</span>
                </label>
                <textarea
                  id="mip-stage-reopen-reason"
                  className="form-input"
                  rows={3}
                  maxLength={500}
                  value={reopenReason}
                  onChange={(e) => setReopenReason(e.target.value)}
                  disabled={isSubmitting}
                  placeholder="Ghi rõ cơ sở nghiệp vụ khi mở lại từ WON/LOST (tối thiểu 5 ký tự)..."
                  required
                />
              </div>
            )}

            <div className="mip-crm-form-field">
              <label htmlFor="mip-stage-estimated-value" className="mip-crm-form-label">
                Giá trị ước tính (VND, tùy chọn)
              </label>
              <input
                id="mip-stage-estimated-value"
                type="number"
                min={0}
                step="1000"
                className="form-input mono"
                value={estimatedValueInput}
                onChange={(e) => setEstimatedValueInput(e.target.value)}
                disabled={isSubmitting}
                placeholder="Để trống nếu giữ nguyên"
              />
            </div>

            <div className="mip-crm-form-field">
              <label htmlFor="mip-stage-change-note" className="mip-crm-form-label">
                {selectedOption?.kind === "fast_track" ? (
                  <>
                    Ghi chú chuyển đổi (bắt buộc ≥ 10 ký tự khi vượt bước){" "}
                    <span aria-hidden="true">*</span>
                  </>
                ) : (
                  "Ghi chú chuyển đổi (tùy chọn)"
                )}
              </label>
              <textarea
                id="mip-stage-change-note"
                className="form-input"
                rows={2}
                maxLength={1000}
                minLength={selectedOption?.kind === "fast_track" ? 10 : undefined}
                required={selectedOption?.kind === "fast_track"}
                value={changeNote}
                onChange={(e) => setChangeNote(e.target.value)}
                disabled={isSubmitting}
                placeholder={
                  selectedOption?.kind === "fast_track"
                    ? "Nhập lý do vượt bước (tối thiểu 10 ký tự), ví dụ: Khách đã xác nhận nhu cầu qua điện thoại..."
                    : "Ghi chú lý do hoặc bối cảnh chuyển giai đoạn..."
                }
              />
              {selectedOption?.kind === "fast_track" && (
                <span className="mip-crm-form-hint">
                  Đã nhập {changeNote.trim().length} / tối thiểu 10 ký tự.
                </span>
              )}
            </div>

            <div className="mip-crm-form-actions">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={onClose}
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
                {isSubmitting
                  ? "Đang chuyển giai đoạn..."
                  : selectedOption?.requiresConfirmation
                    ? "Tiếp tục xác nhận chuyển bước"
                    : "Chuyển giai đoạn"}
              </button>
            </div>
          </form>
        )}
      </Modal>

      <ConfirmDialog
        isOpen={confirmOpen}
        title="Xác nhận chuyển giai đoạn Pipeline"
        description={
          selectedOption
            ? `Chuyển Lead ${lead.lead_code} từ ${lead.current_stage_code} sang ${selectedOption.toStageCode} (${transitionKindLabel(
                selectedOption.kind
              )}). Hành động này được ghi nhận vào lịch sử pipeline.`
            : ""
        }
        confirmLabel="Xác nhận chuyển giai đoạn"
        tone={selectedOption?.kind === "terminal_loss" ? "danger" : "default"}
        isConfirming={isSubmitting}
        onConfirm={() => {
          void executeTransition();
        }}
        onCancel={() => setConfirmOpen(false)}
      />
    </>
  );
};

/*
 * 3. Versioned Customer Need Panel (`GET/PUT /leads/{id}/needs` + histories)
 */

export const LeadCustomerNeedPanel: React.FC<{
  readonly leadId: number;
  readonly canManageActivities: boolean;
  readonly reloadNonce: number;
  readonly onNeedSaved: () => void;
}> = ({ leadId, canManageActivities, reloadNonce, onNeedSaved }) => {
  const { pushToast } = useToast();
  const [need, setNeed] = useState<CustomerNeedDetail | null>(null);
  const [histories, setHistories] = useState<readonly CustomerNeedHistoryItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [localReload, setLocalReload] = useState(0);

  const [editOpen, setEditOpen] = useState(false);
  const [primaryObjective, setPrimaryObjective] = useState("");
  const [selectedServices, setSelectedServices] = useState<string[]>([]);
  const [targetChannelsInput, setTargetChannelsInput] = useState("");
  const [budgetMinInput, setBudgetMinInput] = useState("");
  const [budgetMaxInput, setBudgetMaxInput] = useState("");
  const [timelineExpectation, setTimelineExpectation] = useState("");
  const [painPoints, setPainPoints] = useState("");
  const [qualificationNotes, setQualificationNotes] = useState("");
  const [changeSummary, setChangeSummary] = useState("");
  const [isSaving, setIsSaving] = useState(false);
  const [saveError, setSaveError] = useState<FormattedMutationError | null>(null);
  const savingRef = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    setIsLoading(true);
    setLoadError(null);

    Promise.all([
      crmService.getLeadCustomerNeed(leadId, controller.signal).catch((err: unknown) => {
        if (err instanceof ApiClientError && err.status === 404) return null;
        throw err;
      }),
      crmService.listLeadCustomerNeedHistories(leadId, controller.signal).catch((err: unknown) => {
        if (err instanceof ApiClientError && err.status === 404) return [];
        throw err;
      }),
    ])
      .then(([needData, historyData]) => {
        if (controller.signal.aborted) return;
        setNeed(needData);
        setHistories(historyData);
        setIsLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;
        setLoadError(
          err instanceof ApiClientError ? err.message : "Không thể tải hồ sơ Customer Need."
        );
        setIsLoading(false);
      });

    return () => controller.abort();
  }, [leadId, reloadNonce, localReload]);

  const openEditor = () => {
    setPrimaryObjective(need?.primary_objective ?? "");
    setSelectedServices(need ? [...need.interested_service_codes] : []);
    setTargetChannelsInput(need ? need.target_channels.join(", ") : "");
    setBudgetMinInput(
      need?.estimated_weekly_budget_min != null ? String(need.estimated_weekly_budget_min) : ""
    );
    setBudgetMaxInput(
      need?.estimated_weekly_budget_max != null ? String(need.estimated_weekly_budget_max) : ""
    );
    setTimelineExpectation(need?.timeline_expectation ?? "");
    setPainPoints(need?.pain_points ?? "");
    setQualificationNotes(need?.internal_qualification_notes ?? "");
    setChangeSummary("");
    setSaveError(null);
    setEditOpen(true);
  };

  const toggleService = (code: string) => {
    setSelectedServices((prev) =>
      prev.includes(code) ? prev.filter((item) => item !== code) : [...prev, code]
    );
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (savingRef.current) return;
    setSaveError(null);

    if (primaryObjective.trim().length < 5) {
      setSaveError({
        message: "Mục tiêu chính (primary_objective) bắt buộc tối thiểu 5 ký tự.",
        status: null,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }

    const minBudget = budgetMinInput.trim() ? Number(budgetMinInput.trim()) : null;
    const maxBudget = budgetMaxInput.trim() ? Number(budgetMaxInput.trim()) : null;
    if (
      (minBudget !== null && (!Number.isFinite(minBudget) || minBudget < 0)) ||
      (maxBudget !== null && (!Number.isFinite(maxBudget) || maxBudget < 0))
    ) {
      setSaveError({
        message: "Ngân sách tuần dự kiến phải là số không âm.",
        status: null,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }
    if (minBudget !== null && maxBudget !== null && minBudget > maxBudget) {
      setSaveError({
        message: "Ngân sách tối thiểu không được vượt quá ngân sách tối đa.",
        status: null,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }

    const channels = targetChannelsInput
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);

    savingRef.current = true;
    setIsSaving(true);
    try {
      const updated = await crmService.upsertLeadCustomerNeed(leadId, {
        primary_objective: primaryObjective.trim(),
        interested_service_codes: selectedServices,
        target_channels: channels,
        estimated_weekly_budget_min: minBudget,
        estimated_weekly_budget_max: maxBudget,
        timeline_expectation: timelineExpectation.trim() || null,
        pain_points: painPoints.trim() || null,
        internal_qualification_notes: qualificationNotes.trim() || null,
        change_summary: changeSummary.trim() || null,
      });
      setNeed(updated);
      setEditOpen(false);
      setLocalReload((n) => n + 1);
      onNeedSaved();
      pushToast({
        variant: "success",
        title: `Đã lưu nhu cầu khách hàng v${updated.version_number}`,
        message: "Phiên bản nhu cầu mới đã được ghi nhận và lưu snapshot lịch sử.",
      });
    } catch (err: unknown) {
      setSaveError(formatMutationError(err, "Không thể lưu Customer Need."));
    } finally {
      savingRef.current = false;
      setIsSaving(false);
    }
  };

  const historyColumns = useMemo<readonly DataTableColumn<CustomerNeedHistoryItem>[]>(
    () => [
      {
        key: "version",
        header: "Phiên bản",
        render: (row) => <Badge variant="primary">v{row.version_number}</Badge>,
      },
      {
        key: "summary",
        header: "Tóm tắt thay đổi",
        render: (row) => row.change_summary ?? "Cập nhật hồ sơ Customer Need",
      },
      {
        key: "created_at",
        header: "Thời điểm lưu snapshot",
        align: "right",
        render: (row) => (
          <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {formatDateTimeShort(row.created_at)}
          </span>
        ),
      },
    ],
    []
  );

  if (isLoading) {
    return <SkeletonBlock height="140px" />;
  }

  if (loadError) {
    return (
      <InlineFeedback
        variant="error"
        title="Không thể tải Customer Need"
        message={loadError}
      />
    );
  }

  return (
    <div className="stack-md">
      <div className="mip-crm-section-toolbar">
        <div>
          <strong style={{ fontSize: "var(--text-sm)" }}>
            Hồ sơ Customer Need (tách biệt với Lead)
          </strong>
          {need && (
            <span style={{ marginLeft: "8px" }}>
              <Badge variant="primary">Phiên bản v{need.version_number}</Badge>
            </span>
          )}
        </div>
        {canManageActivities && (
          <button type="button" className="btn btn-primary btn-sm" onClick={openEditor}>
            {need ? "Cập nhật Customer Need (tạo phiên bản mới)" : "+ Tạo hồ sơ Customer Need"}
          </button>
        )}
      </div>

      {need ? (
        <dl className="mip-crm-dl">
          <div>
            <dt>Mục tiêu chính (primary_objective)</dt>
            <dd>{need.primary_objective}</dd>
          </div>
          <div>
            <dt>Dịch vụ quan tâm</dt>
            <dd>
              {need.interested_service_codes.length > 0 ? (
                <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                  {need.interested_service_codes.map((code) => (
                    <Badge key={code} variant="info">
                      <span className="mono">{code}</span>
                    </Badge>
                  ))}
                </div>
              ) : (
                "—"
              )}
            </dd>
          </div>
          <div>
            <dt>Kênh mục tiêu (target_channels)</dt>
            <dd>{need.target_channels.length > 0 ? need.target_channels.join(", ") : "—"}</dd>
          </div>
          <div>
            <dt>Ngân sách tuần ước tính</dt>
            <dd className="mono">
              {need.estimated_weekly_budget_min != null || need.estimated_weekly_budget_max != null
                ? `${
                    need.estimated_weekly_budget_min != null
                      ? formatPipelineValue(need.estimated_weekly_budget_min)
                      : "—"
                  } → ${
                    need.estimated_weekly_budget_max != null
                      ? formatPipelineValue(need.estimated_weekly_budget_max)
                      : "—"
                  }`
                : "—"}
            </dd>
          </div>
          <div>
            <dt>Kỳ vọng tiến độ (timeline_expectation)</dt>
            <dd>{need.timeline_expectation ?? "—"}</dd>
          </div>
          <div>
            <dt>Vấn đề / Nhu cầu (pain_points)</dt>
            <dd>{need.pain_points ?? "—"}</dd>
          </div>
          <div>
            <dt>Ghi chú đánh giá nội bộ</dt>
            <dd>{need.internal_qualification_notes ?? "—"}</dd>
          </div>
        </dl>
      ) : (
        <InlineFeedback
          variant="info"
          title="Chưa có hồ sơ Customer Need"
          message={
            canManageActivities
              ? "Lead này chưa có hồ sơ Customer Need. Nhấn '+ Tạo hồ sơ Customer Need' để ghi nhận phiên bản v1."
              : "Lead này chưa có hồ sơ Customer Need (tài khoản hiện tại ở chế độ chỉ đọc)."
          }
        />
      )}

      <div className="stack-xs">
        <h3 style={{ fontSize: "var(--text-sm)", fontWeight: 700, margin: 0 }}>
          Lịch sử phiên bản Customer Need ({histories.length})
        </h3>
        <DataTable
          columns={historyColumns}
          rows={histories}
          getRowKey={(row) => row.id}
          ariaLabel="Lịch sử các phiên bản Customer Need"
          emptyTitle="Chưa có snapshot lịch sử"
          emptyDescription="Mỗi lần cập nhật nhu cầu sẽ tự động tăng số phiên bản và lưu lại bản sao lịch sử."
        />
      </div>

      <Modal
        isOpen={editOpen}
        title={need ? `Cập nhật nhu cầu khách hàng (phiên bản v${need.version_number})` : "Tạo hồ sơ nhu cầu khách hàng"}
        description="Mỗi lần lưu sẽ tạo một phiên bản mới trong lịch sử nhu cầu."
        size="lg"
        closeOnBackdrop={!isSaving}
        closeOnEscape={!isSaving}
        onClose={() => setEditOpen(false)}
      >
        <form className="stack-md" onSubmit={handleSave}>
          <CrmMutationErrorBox error={saveError} />

          <div className="mip-crm-form-field">
            <label htmlFor="mip-need-objective" className="mip-crm-form-label">
              Mục tiêu chính (primary_objective) <span aria-hidden="true">*</span>
            </label>
            <textarea
              id="mip-need-objective"
              className="form-input"
              rows={2}
              maxLength={1000}
              value={primaryObjective}
              onChange={(e) => setPrimaryObjective(e.target.value)}
              disabled={isSaving}
              required
            />
          </div>

          <div className="mip-crm-form-field">
            <span className="mip-crm-form-label">Dịch vụ quan tâm (9 mã dịch vụ chuẩn)</span>
            <div className="mip-crm-checkbox-grid">
              {CANONICAL_MARKETING_SERVICE_CODES.map((code) => (
                <label key={code} htmlFor={`lead-need-service-${code}`} className="mip-crm-checkbox-item">
                  <input
                    id={`lead-need-service-${code}`}
                    name="service_codes"
                    type="checkbox"
                    checked={selectedServices.includes(code)}
                    onChange={() => toggleService(code)}
                    disabled={isSaving}
                  />
                  <span className="mono">{code}</span>
                </label>
              ))}
            </div>
          </div>

          <div className="mip-crm-form-grid-2">
            <div className="mip-crm-form-field">
              <label htmlFor="mip-need-budget-min" className="mip-crm-form-label">
                Ngân sách tuần tối thiểu (VND)
              </label>
              <input
                id="mip-need-budget-min"
                type="number"
                min={0}
                step="1000"
                className="form-input mono"
                value={budgetMinInput}
                onChange={(e) => setBudgetMinInput(e.target.value)}
                disabled={isSaving}
              />
            </div>
            <div className="mip-crm-form-field">
              <label htmlFor="mip-need-budget-max" className="mip-crm-form-label">
                Ngân sách tuần tối đa (VND)
              </label>
              <input
                id="mip-need-budget-max"
                type="number"
                min={0}
                step="1000"
                className="form-input mono"
                value={budgetMaxInput}
                onChange={(e) => setBudgetMaxInput(e.target.value)}
                disabled={isSaving}
              />
            </div>
          </div>

          <div className="mip-crm-form-grid-2">
            <div className="mip-crm-form-field">
              <label htmlFor="mip-need-channels" className="mip-crm-form-label">
                Kênh mục tiêu (cách nhau bằng dấu phẩy)
              </label>
              <input
                id="mip-need-channels"
                type="text"
                className="form-input"
                value={targetChannelsInput}
                onChange={(e) => setTargetChannelsInput(e.target.value)}
                disabled={isSaving}
                placeholder="Google Search, Meta Ads, TikTok..."
              />
            </div>
            <div className="mip-crm-form-field">
              <label htmlFor="mip-need-timeline" className="mip-crm-form-label">
                Kỳ vọng tiến độ
              </label>
              <input
                id="mip-need-timeline"
                type="text"
                maxLength={120}
                className="form-input"
                value={timelineExpectation}
                onChange={(e) => setTimelineExpectation(e.target.value)}
                disabled={isSaving}
                placeholder="Ví dụ: Triển khai trong Q3"
              />
            </div>
          </div>

          <div className="mip-crm-form-field">
            <label htmlFor="mip-need-pain" className="mip-crm-form-label">
              Vấn đề / Nhu cầu hiện tại (pain_points)
            </label>
            <textarea
              id="mip-need-pain"
              className="form-input"
              rows={2}
              maxLength={2000}
              value={painPoints}
              onChange={(e) => setPainPoints(e.target.value)}
              disabled={isSaving}
            />
          </div>

          <div className="mip-crm-form-field">
            <label htmlFor="mip-need-notes" className="mip-crm-form-label">
              Ghi chú đánh giá nội bộ
            </label>
            <textarea
              id="mip-need-notes"
              className="form-input"
              rows={2}
              maxLength={2000}
              value={qualificationNotes}
              onChange={(e) => setQualificationNotes(e.target.value)}
              disabled={isSaving}
            />
          </div>

          <div className="mip-crm-form-field">
            <label htmlFor="mip-need-change-summary" className="mip-crm-form-label">
              Tóm tắt thay đổi cho phiên bản này (change_summary)
            </label>
            <input
              id="mip-need-change-summary"
              type="text"
              maxLength={500}
              className="form-input"
              value={changeSummary}
              onChange={(e) => setChangeSummary(e.target.value)}
              disabled={isSaving}
              placeholder="Ví dụ: Cập nhật ngân sách tuần sau buổi tư vấn đầu tiên"
            />
          </div>

          <div className="mip-crm-form-actions">
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => setEditOpen(false)}
              disabled={isSaving}
            >
              Hủy
            </button>
            <button
              type="submit"
              className="btn btn-primary btn-sm"
              disabled={isSaving}
              aria-busy={isSaving}
            >
              {isSaving ? "Đang lưu phiên bản..." : "Lưu Customer Need"}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};

/*
 * 4. Lead Interactions & Notes Panel (`GET/POST /leads/{id}/interactions`, `PATCH /interactions/{id}`)
 */

const DEFAULT_PAGINATION: PaginationMeta = {
  page: 1,
  page_size: 10,
  total: 0,
  total_pages: 1,
};

export const LeadInteractionsPanel: React.FC<{
  readonly leadId: number;
  readonly primaryContactId: number;
  readonly canManageActivities: boolean;
  readonly reloadNonce: number;
}> = ({ leadId, primaryContactId, canManageActivities, reloadNonce }) => {
  const { pushToast } = useToast();
  const [rows, setRows] = useState<readonly CrmInteractionRecord[]>([]);
  const [pagination, setPagination] = useState<PaginationMeta>(DEFAULT_PAGINATION);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [localReload, setLocalReload] = useState(0);

  const [channelFilter, setChannelFilter] = useState<InteractionChannel | "">("");
  const [searchInput, setSearchInput] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [page, setPage] = useState(1);

  const [modalMode, setModalMode] = useState<"create" | "edit" | null>(null);
  const [editingRow, setEditingRow] = useState<CrmInteractionRecord | null>(null);
  const [channelValue, setChannelValue] = useState<InteractionChannel>("CALL");
  const [summaryValue, setSummaryValue] = useState("");
  const [notesValue, setNotesValue] = useState("");
  const [interactedAtValue, setInteractedAtValue] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [mutationError, setMutationError] = useState<FormattedMutationError | null>(null);
  const submittingRef = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    setIsLoading(true);
    setLoadError(null);

    crmService
      .listLeadInteractions(
        leadId,
        {
          interaction_channel: channelFilter,
          search: appliedSearch || undefined,
          page,
          page_size: 10,
          sort_by: "interacted_at",
          sort_order: "desc",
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
        setLoadError(
          err instanceof ApiClientError ? err.message : "Không thể tải danh sách tương tác."
        );
        setIsLoading(false);
      });

    return () => controller.abort();
  }, [leadId, channelFilter, appliedSearch, page, reloadNonce, localReload]);

  const openCreateModal = () => {
    setEditingRow(null);
    setChannelValue("CALL");
    setSummaryValue("");
    setNotesValue("");
    setInteractedAtValue(toDateTimeLocalInput(new Date().toISOString()));
    setMutationError(null);
    setModalMode("create");
  };

  const openEditModal = (row: CrmInteractionRecord) => {
    setEditingRow(row);
    setChannelValue(row.interaction_channel);
    setSummaryValue(row.summary);
    setNotesValue(row.internal_notes ?? "");
    setInteractedAtValue("");
    setMutationError(null);
    setModalMode("edit");
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submittingRef.current || !modalMode) return;
    setMutationError(null);

    if (summaryValue.trim().length < 3) {
      setMutationError({
        message: "Tóm tắt tương tác (summary) bắt buộc tối thiểu 3 ký tự.",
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
        const interactedIso = interactedAtValue ? fromDateTimeLocalInput(interactedAtValue) : null;
        await crmService.createLeadInteraction(leadId, {
          interaction_channel: channelValue,
          summary: summaryValue.trim(),
          internal_notes: notesValue.trim() || undefined,
          contact_id: primaryContactId || undefined,
          interacted_at: interactedIso ?? undefined,
        });
        pushToast({
          variant: "success",
          title: "Đã ghi nhận tương tác mới",
          message: `Đã lưu bản ghi kênh ${channelValue} vào lịch sử Lead.`,
        });
      } else if (editingRow) {
        await crmService.updateInteraction(editingRow.id, {
          interaction_channel: channelValue,
          summary: summaryValue.trim(),
          internal_notes: notesValue.trim(),
        });
        pushToast({
          variant: "success",
          title: "Đã cập nhật tương tác",
          message: `Bản ghi tương tác #${editingRow.id} đã được cập nhật.`,
        });
      }
      setModalMode(null);
      setLocalReload((n) => n + 1);
    } catch (err: unknown) {
      setMutationError(formatMutationError(err, "Không thể lưu bản ghi tương tác."));
    } finally {
      submittingRef.current = false;
      setIsSubmitting(false);
    }
  };

  const columns = useMemo<readonly DataTableColumn<CrmInteractionRecord>[]>(
    () => [
      {
        key: "time",
        header: "Thời điểm",
        render: (row) => (
          <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {formatDateTimeShort(row.interacted_at ?? row.created_at)}
          </span>
        ),
      },
      {
        key: "channel",
        header: "Kênh / Loại",
        render: (row) => (
          <Badge variant={interactionChannelBadgeVariant(row.interaction_channel)}>
            <span className="mono">{row.interaction_channel}</span>
          </Badge>
        ),
      },
      {
        key: "summary",
        header: "Nội dung tóm tắt & Ghi chú nội bộ",
        render: (row) => (
          <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
            <span>{row.summary}</span>
            {row.internal_notes && (
              <span style={{ fontSize: "var(--text-xs)", color: "var(--mip-int-text-secondary)" }}>
                Ghi chú: {row.internal_notes}
              </span>
            )}
          </div>
        ),
      },
      ...(canManageActivities
        ? [
            {
              key: "actions",
              header: "Thao tác",
              align: "right" as const,
              render: (row: CrmInteractionRecord) => (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => openEditModal(row)}
                >
                  Chỉnh sửa
                </button>
              ),
            },
          ]
        : []),
    ],
    [canManageActivities]
  );

  return (
    <div className="stack-md">
      <div className="mip-crm-section-toolbar">
        <span style={{ fontSize: "var(--text-xs)", color: "var(--mip-int-text-secondary)" }}>
          Ghi chú nội bộ được chuẩn hóa là kênh <code className="mono">INTERNAL_NOTE</code> trong 7 kênh tương tác chuẩn (không xóa cứng lịch sử).
        </span>
        {canManageActivities && (
          <button type="button" className="btn btn-primary btn-sm" onClick={openCreateModal}>
            + Ghi nhận tương tác / Ghi chú
          </button>
        )}
      </div>

      <FilterBar
        ariaLabel="Lọc tương tác theo kênh và từ khóa"
        actions={
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => {
              setChannelFilter("");
              setSearchInput("");
              setAppliedSearch("");
              setPage(1);
            }}
          >
            Đặt lại
          </button>
        }
      >
        <FilterGroup label="Kênh tương tác" htmlFor="mip-int-channel-filter">
          <select
            id="mip-int-channel-filter"
            className="form-input mip-crm-select-compact"
            value={channelFilter}
            onChange={(e) => {
              setChannelFilter(e.target.value as InteractionChannel | "");
              setPage(1);
            }}
          >
            <option value="">Tất cả 7 kênh</option>
            {CANONICAL_INTERACTION_CHANNELS.map((ch) => (
              <option key={ch} value={ch}>
                {INTERACTION_CHANNEL_LABELS[ch]}
              </option>
            ))}
          </select>
        </FilterGroup>
        <FilterGroup label="Tìm theo nội dung" htmlFor="mip-int-search">
          <div style={{ display: "flex", gap: "var(--space-2)" }}>
            <input
              id="mip-int-search"
              type="search"
              className="form-input mip-crm-input-compact"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  setAppliedSearch(searchInput.trim());
                  setPage(1);
                }
              }}
              placeholder="Từ khóa trong tóm tắt..."
            />
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => {
                setAppliedSearch(searchInput.trim());
                setPage(1);
              }}
            >
              Lọc
            </button>
          </div>
        </FilterGroup>
      </FilterBar>

      {loadError ? (
        <InlineFeedback variant="error" title="Không thể tải tương tác" message={loadError} />
      ) : (
        <>
          <DataTable
            columns={columns}
            rows={rows}
            getRowKey={(row) => row.id}
            ariaLabel="Danh sách tương tác và ghi chú nội bộ của Lead"
            isLoading={isLoading}
            emptyTitle="Chưa có bản ghi tương tác nào"
            emptyDescription="Không có tương tác hoặc ghi chú nội bộ nào khớp bộ lọc hiện tại."
          />
          <CrmPaginationControls
            pagination={pagination}
            isLoading={isLoading}
            onPageChange={setPage}
          />
        </>
      )}

      <Modal
        isOpen={modalMode !== null}
        title={
          modalMode === "edit"
            ? `Chỉnh sửa tương tác #${editingRow?.id ?? ""}`
            : "Ghi nhận tương tác / Ghi chú nội bộ"
        }
        description="Quyền xem và chỉnh sửa áp dụng theo người phụ trách cơ hội và vai trò tài khoản."
        size="md"
        closeOnBackdrop={!isSubmitting}
        closeOnEscape={!isSubmitting}
        onClose={() => setModalMode(null)}
      >
        <form className="stack-md" onSubmit={handleSubmit}>
          <CrmMutationErrorBox error={mutationError} />

          <div className="mip-crm-form-field">
            <label htmlFor="mip-int-channel" className="mip-crm-form-label">
              Kênh tương tác <span aria-hidden="true">*</span>
            </label>
            <select
              id="mip-int-channel"
              className="form-input"
              value={channelValue}
              onChange={(e) => setChannelValue(e.target.value as InteractionChannel)}
              disabled={isSubmitting}
              required
            >
              {CANONICAL_INTERACTION_CHANNELS.map((ch) => (
                <option key={ch} value={ch}>
                  {INTERACTION_CHANNEL_LABELS[ch]}
                </option>
              ))}
            </select>
          </div>

          {modalMode === "create" && (
            <div className="mip-crm-form-field">
              <label htmlFor="mip-int-time" className="mip-crm-form-label">
                Thời điểm tương tác (tùy chọn)
              </label>
              <input
                id="mip-int-time"
                type="datetime-local"
                className="form-input"
                value={interactedAtValue}
                onChange={(e) => setInteractedAtValue(e.target.value)}
                disabled={isSubmitting}
              />
            </div>
          )}

          <div className="mip-crm-form-field">
            <label htmlFor="mip-int-summary" className="mip-crm-form-label">
              Tóm tắt tương tác (summary) <span aria-hidden="true">*</span>
            </label>
            <textarea
              id="mip-int-summary"
              className="form-input"
              rows={3}
              maxLength={2000}
              value={summaryValue}
              onChange={(e) => setSummaryValue(e.target.value)}
              disabled={isSubmitting}
              placeholder="Ghi nhận ngắn gọn nội dung trao đổi hoặc ghi chú nội bộ..."
              required
            />
          </div>

          <div className="mip-crm-form-field">
            <label htmlFor="mip-int-notes" className="mip-crm-form-label">
              Ghi chú chi tiết nội bộ (internal_notes, tùy chọn)
            </label>
            <textarea
              id="mip-int-notes"
              className="form-input"
              rows={3}
              maxLength={2000}
              value={notesValue}
              onChange={(e) => setNotesValue(e.target.value)}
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
              {isSubmitting ? "Đang lưu..." : modalMode === "edit" ? "Lưu thay đổi" : "Ghi nhận"}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
