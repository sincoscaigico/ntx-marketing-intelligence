import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AccessDeniedState,
  ConfirmDialog,
  DataTable,
  Drawer,
  FilterBar,
  FilterGroup,
  InlineFeedback,
  useToast,
  type DataTableColumn,
} from "../../../components/internal";
import { Badge, PageHeader, type BadgeVariant } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import { crmService } from "../../../services/crmService";
import { formatDateTimeShort } from "../../../services/dashboardService";
import { ApiClientError } from "../../../types/api";
import {
  CANONICAL_CONTACT_INQUIRY_STATUSES,
  type ContactInquirySortField,
  type ContactInquiryStatus,
  type CrmContactInquiryRecord,
  type SortOrder,
} from "../../../types/crm";
import type { PaginationMeta } from "../../../types/dashboard";
import { CrmErrorBanner, CrmPaginationControls } from "../components/CrmShared";
import {
  CrmMutationErrorBox,
  formatMutationError,
  type FormattedMutationError,
} from "../components/LeadWorkflowPanels";
import { getCrmWorkflowCapabilities } from "../crmAccess";

const DEFAULT_PAGINATION: PaginationMeta = {
  page: 1,
  page_size: 20,
  total: 0,
  total_pages: 1,
};

function inquiryStatusVariant(status: ContactInquiryStatus): BadgeVariant {
  if (status === "RESPONDED" || status === "CLOSED") return "success";
  if (status === "IN_REVIEW") return "primary";
  if (status === "SPAM") return "danger";
  return "warning";
}

export const ContactInquiriesPage: React.FC = () => {
  const { user } = useAuth();
  const { pushToast } = useToast();
  const caps = useMemo(() => getCrmWorkflowCapabilities(user), [user]);

  const [statusFilter, setStatusFilter] = useState<ContactInquiryStatus | "">("");
  const [searchInput, setSearchInput] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [sortBy, setSortBy] = useState<ContactInquirySortField>("created_at");
  const [sortOrder, setSortOrder] = useState<SortOrder>("desc");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [reloadNonce, setReloadNonce] = useState(0);

  const [rows, setRows] = useState<readonly CrmContactInquiryRecord[]>([]);
  const [pagination, setPagination] = useState<PaginationMeta>(DEFAULT_PAGINATION);
  const [isLoading, setIsLoading] = useState(true);
  const [errorState, setErrorState] = useState<{
    status: "forbidden" | "not_found" | "validation" | "rate_limited" | "error";
    message: string;
    requestId: string | null;
  } | null>(null);

  const [selectedInquiry, setSelectedInquiry] = useState<CrmContactInquiryRecord | null>(null);
  const [triageStatus, setTriageStatus] = useState<ContactInquiryStatus>("NEW");
  const [triageNotes, setTriageNotes] = useState("");
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [saveError, setSaveError] = useState<FormattedMutationError | null>(null);
  const savingRef = useRef(false);

  useEffect(() => {
    if (!caps.canReadContactInquiries) {
      setIsLoading(false);
      return;
    }

    const controller = new AbortController();
    setIsLoading(true);
    setErrorState(null);

    crmService
      .listContactInquiries(
        {
          status: statusFilter,
          search: appliedSearch || undefined,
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
            message: "Không thể tải danh sách liên hệ chung từ máy chủ.",
            requestId: null,
          });
        }
        setIsLoading(false);
      });

    return () => controller.abort();
  }, [caps.canReadContactInquiries, statusFilter, appliedSearch, page, pageSize, sortBy, sortOrder, reloadNonce]);

  const openInquiryDrawer = (row: CrmContactInquiryRecord) => {
    setSelectedInquiry(row);
    setTriageStatus(row.status);
    setTriageNotes(row.internal_notes ?? "");
    setSaveError(null);
    setConfirmOpen(false);
  };

  const handleRequestTriageConfirm = (e: React.FormEvent) => {
    e.preventDefault();
    setSaveError(null);
    if (!selectedInquiry || !caps.canTriageContactInquiries) return;
    setConfirmOpen(true);
  };

  const handleConfirmTriage = async () => {
    if (savingRef.current || !selectedInquiry || !caps.canTriageContactInquiries) return;
    savingRef.current = true;
    setIsSaving(true);
    setSaveError(null);
    try {
      const updated = await crmService.updateContactInquiry(selectedInquiry.id, {
        status: triageStatus,
        internal_notes: triageNotes.trim(),
      });
      setSelectedInquiry(updated);
      setConfirmOpen(false);
      setReloadNonce((n) => n + 1);
      pushToast({
        variant: "success",
        title: `Đã cập nhật ${updated.inquiry_code}`,
        message: `Trạng thái Contact Inquiry đã chuyển sang ${updated.status}.`,
      });
    } catch (err: unknown) {
      setConfirmOpen(false);
      setSaveError(formatMutationError(err, "Không thể cập nhật Contact Inquiry."));
    } finally {
      savingRef.current = false;
      setIsSaving(false);
    }
  };

  const columns = useMemo<readonly DataTableColumn<CrmContactInquiryRecord>[]>(
    () => [
      {
        key: "code",
        header: "Mã liên hệ",
        render: (row) => (
          <div style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
            <strong className="mono">{row.inquiry_code}</strong>
            <span style={{ fontSize: "var(--text-xs)", color: "var(--mip-int-text-muted)" }}>
              {row.full_name} {row.company_name ? `· ${row.company_name}` : ""}
            </span>
          </div>
        ),
      },
      {
        key: "subject",
        header: "Chủ đề liên hệ",
        render: (row) => row.subject,
      },
      {
        key: "status",
        header: "Trạng thái phân loại",
        render: (row) => (
          <Badge variant={inquiryStatusVariant(row.status)}>
            <span className="mono">{row.status}</span>
          </Badge>
        ),
      },
      {
        key: "created_at",
        header: "Thời điểm gửi",
        render: (row) => (
          <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {formatDateTimeShort(row.created_at)}
          </span>
        ),
      },
      {
        key: "actions",
        header: "Chi tiết",
        align: "right",
        render: (row) => (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => openInquiryDrawer(row)}
          >
            {caps.canTriageContactInquiries ? "Xem & Phân loại" : "Xem chi tiết"}
          </button>
        ),
      },
    ],
    [caps.canTriageContactInquiries]
  );

  if (!caps.canReadContactInquiries) {
    return (
      <AccessDeniedState
        moduleLabel="Liên hệ chung"
        roleCode={user?.role_code ?? null}
        backHref="/internal/crm"
        backLabel="Về Tổng quan CRM"
      />
    );
  }

  return (
    <div className="stack-md">
      <PageHeader
        title="Hộp thư Liên hệ chung"
        subtitle="Tiếp nhận và phân loại các tin nhắn hợp tác, trao đổi chung gửi từ trang Liên hệ công khai."
        badge={
          caps.canTriageContactInquiries ? (
            <Badge variant="success">Cho phép phân loại xử lý</Badge>
          ) : (
            <Badge variant="info">Chế độ giám sát</Badge>
          )
        }
      />

      <FilterBar
        ariaLabel="Lọc danh sách liên hệ chung"
        actions={
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => {
              setStatusFilter("");
              setSearchInput("");
              setAppliedSearch("");
              setSortBy("created_at");
              setSortOrder("desc");
              setPage(1);
            }}
          >
            Đặt lại bộ lọc
          </button>
        }
      >
        <FilterGroup label="Trạng thái phân loại" htmlFor="mip-inq-status">
          <select
            id="mip-inq-status"
            className="form-input mip-crm-select-compact"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value as ContactInquiryStatus | "");
              setPage(1);
            }}
          >
            <option value="">Tất cả trạng thái</option>
            {CANONICAL_CONTACT_INQUIRY_STATUSES.map((st) => (
              <option key={st} value={st}>
                {st}
              </option>
            ))}
          </select>
        </FilterGroup>

        <FilterGroup label="Tìm theo mã / người gửi / chủ đề" htmlFor="mip-inq-search">
          <div style={{ display: "flex", gap: "var(--space-2)" }}>
            <input
              id="mip-inq-search"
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
              placeholder="Mã liên hệ, email, chủ đề..."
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

        <FilterGroup label="Sắp xếp" htmlFor="mip-inq-sort">
          <select
            id="mip-inq-sort"
            className="form-input mip-crm-select-compact"
            value={`${sortBy}:${sortOrder}`}
            onChange={(e) => {
              const [field, ord] = e.target.value.split(":") as [ContactInquirySortField, SortOrder];
              setSortBy(field);
              setSortOrder(ord);
              setPage(1);
            }}
          >
            <option value="created_at:desc">Mới gửi gần đây</option>
            <option value="created_at:asc">Cũ nhất trước</option>
            <option value="status:asc">Theo trạng thái</option>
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
            ariaLabel="Danh sách Contact Inquiries"
            isLoading={isLoading}
            emptyTitle="Chưa có Contact Inquiry phù hợp"
            emptyDescription="Không tìm thấy yêu cầu liên hệ chung nào khớp với bộ lọc hiện tại."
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

      <Drawer
        isOpen={selectedInquiry !== null}
        title={selectedInquiry ? `${selectedInquiry.inquiry_code} — ${selectedInquiry.subject}` : "Chi tiết Contact Inquiry"}
        description="Liên hệ chung từ Website — không phải Consultation Request và không tự động tạo Lead."
        size="md"
        onClose={() => {
          if (!isSaving) setSelectedInquiry(null);
        }}
      >
        {selectedInquiry && (
          <div className="stack-md">
            <dl className="mip-crm-dl">
              <div>
                <dt>Người gửi</dt>
                <dd>
                  <strong>{selectedInquiry.full_name}</strong>
                </dd>
              </div>
              <div>
                <dt>Công ty</dt>
                <dd>{selectedInquiry.company_name ?? "—"}</dd>
              </div>
              <div>
                <dt>Email</dt>
                <dd className="mono">{selectedInquiry.email}</dd>
              </div>
              <div>
                <dt>Số điện thoại</dt>
                <dd className="mono">{selectedInquiry.phone ?? "—"}</dd>
              </div>
              <div>
                <dt>Trạng thái hiện tại</dt>
                <dd>
                  <Badge variant={inquiryStatusVariant(selectedInquiry.status)}>
                    <span className="mono">{selectedInquiry.status}</span>
                  </Badge>
                </dd>
              </div>
              <div>
                <dt>Xác nhận quyền riêng tư</dt>
                <dd>
                  {selectedInquiry.privacy_consent_accepted ? (
                    <Badge variant="success">Đã đồng ý</Badge>
                  ) : (
                    <Badge variant="warning">Chưa xác nhận</Badge>
                  )}{" "}
                  <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
                    {formatDateTimeShort(selectedInquiry.privacy_consent_at)}
                  </span>
                </dd>
              </div>
            </dl>

            <div className="mip-crm-message-box">
              <div className="mip-crm-form-label">Nội dung tin nhắn</div>
              <p style={{ margin: 0, whiteSpace: "pre-wrap", fontSize: "var(--text-sm)" }}>
                {selectedInquiry.message}
              </p>
            </div>

            {caps.canTriageContactInquiries ? (
              <form className="stack-md" onSubmit={handleRequestTriageConfirm}>
                <CrmMutationErrorBox error={saveError} />

                <div className="mip-crm-form-field">
                  <label htmlFor="mip-inq-triage-status" className="mip-crm-form-label">
                    Cập nhật trạng thái phân loại <span aria-hidden="true">*</span>
                  </label>
                  <select
                    id="mip-inq-triage-status"
                    className="form-input"
                    value={triageStatus}
                    onChange={(e) => setTriageStatus(e.target.value as ContactInquiryStatus)}
                    disabled={isSaving}
                    required
                  >
                    {CANONICAL_CONTACT_INQUIRY_STATUSES.map((st) => (
                      <option key={st} value={st}>
                        {st}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="mip-crm-form-field">
                  <label htmlFor="mip-inq-triage-notes" className="mip-crm-form-label">
                    Ghi chú xử lý nội bộ (internal_notes)
                  </label>
                  <textarea
                    id="mip-inq-triage-notes"
                    className="form-input"
                    rows={3}
                    maxLength={2000}
                    value={triageNotes}
                    onChange={(e) => setTriageNotes(e.target.value)}
                    disabled={isSaving}
                    placeholder="Ghi chú phân loại hoặc kết quả phản hồi..."
                  />
                </div>

                <div className="mip-crm-form-actions">
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => setSelectedInquiry(null)}
                    disabled={isSaving}
                  >
                    Đóng
                  </button>
                  <button
                    type="submit"
                    className="btn btn-primary btn-sm"
                    disabled={isSaving}
                  >
                    Lưu phân loại
                  </button>
                </div>
              </form>
            ) : (
              <InlineFeedback
                variant="info"
                title="Chế độ giám sát chỉ đọc (Audit/Read)"
                message="Tài khoản hiện tại không có quyền crm:lead:write_all nên chỉ được xem nội dung Contact Inquiry và ghi chú nội bộ hiện có."
              />
            )}
          </div>
        )}
      </Drawer>

      <ConfirmDialog
        isOpen={confirmOpen}
        title="Xác nhận cập nhật Contact Inquiry"
        description={
          selectedInquiry
            ? `Cập nhật ${selectedInquiry.inquiry_code} sang trạng thái ${triageStatus}?`
            : ""
        }
        confirmLabel="Xác nhận cập nhật"
        tone={triageStatus === "SPAM" ? "danger" : "default"}
        isConfirming={isSaving}
        onConfirm={() => {
          void handleConfirmTriage();
        }}
        onCancel={() => setConfirmOpen(false)}
      />
    </div>
  );
};

export default ContactInquiriesPage;

