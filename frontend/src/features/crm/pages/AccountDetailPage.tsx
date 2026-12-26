import React, { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  AccessDeniedState,
  DataTable,
  InlineFeedback,
  SkeletonBlock,
  Tabs,
  type DataTableColumn,
} from "../../../components/internal";
import { Badge, PageHeader } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import { crmService } from "../../../services/crmService";
import { formatDateTimeShort } from "../../../services/dashboardService";
import { ApiClientError } from "../../../types/api";
import type {
  CrmAccountFull,
  CrmConsultationRequestSummary,
  CrmContactRecord,
  CrmLeadDetail,
} from "../../../types/crm";
import type { PaginationMeta } from "../../../types/dashboard";
import {
  ContactDetailDrawer,
  CrmAccountTierBadge,
  CrmCreationModeBadge,
  CrmErrorBanner,
  CrmPaginationControls,
  CrmStageBadge,
} from "../components/CrmShared";
import {
  AccountAssignModal,
  AccountEditModal,
  ContactFormModal,
} from "../components/CrmEntityModals";
import { getCrmWorkflowCapabilities } from "../crmAccess";

export const AccountDetailPage: React.FC = () => {
  const { accountId } = useParams();
  const { user } = useAuth();
  const caps = useMemo(() => getCrmWorkflowCapabilities(user), [user]);
  const [editModalOpen, setEditModalOpen] = useState(false);
  const [assignModalOpen, setAssignModalOpen] = useState(false);
  const [contactModalOpen, setContactModalOpen] = useState(false);
  const [editingContact, setEditingContact] = useState<CrmContactRecord | null>(null);
  const [contactsReloadNonce, setContactsReloadNonce] = useState(0);

  const numericId = Number(accountId);
  const isValidId = Number.isInteger(numericId) && numericId > 0;

  const [account, setAccount] = useState<CrmAccountFull | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [reloadNonce, setReloadNonce] = useState(0);
  const [errorState, setErrorState] = useState<{
    status: "forbidden" | "not_found" | "validation" | "rate_limited" | "error";
    message: string;
    requestId: string | null;
  } | null>(null);

  // Account-scoped Contacts sub-state (`GET /api/v1/crm/accounts/{id}/contacts`)
  const [contactSearch, setContactSearch] = useState("");
  const [contactPage, setContactPage] = useState(1);
  const [contacts, setContacts] = useState<readonly CrmContactRecord[]>([]);
  const [contactsMeta, setContactsMeta] = useState<PaginationMeta>({
    page: 1,
    page_size: 20,
    total: 0,
    total_pages: 1,
  });
  const [contactsLoading, setContactsLoading] = useState(false);
  const [selectedContact, setSelectedContact] = useState<CrmContactRecord | null>(null);

  // Linked Leads sub-state (`GET /api/v1/crm/leads?account_id=...`)
  const [linkedLeads, setLinkedLeads] = useState<readonly CrmLeadDetail[]>([]);
  const [leadsLoading, setLeadsLoading] = useState(false);

  // Linked Consultations read-only summary (`GET /api/v1/crm/consultation-requests?account_id=...`)
  const [consultations, setConsultations] = useState<readonly CrmConsultationRequestSummary[]>([]);
  const [consultationsLoading, setConsultationsLoading] = useState(false);

  useEffect(() => {
    if (!caps.canViewAccountDetail || !isValidId) {
      setIsLoading(false);
      return;
    }
    const controller = new AbortController();
    setIsLoading(true);
    setErrorState(null);

    crmService
      .getAccountDetail(numericId, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return;
        setAccount(data);
        setIsLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;
        setAccount(null);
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
            message: "Không thể tải chi tiết Account.",
            requestId: null,
          });
        }
        setIsLoading(false);
      });

    return () => controller.abort();
  }, [caps.canViewAccountDetail, isValidId, numericId, reloadNonce]);

  useEffect(() => {
    if (!account || !caps.canViewAccountContacts) return;
    const controller = new AbortController();
    setContactsLoading(true);
    crmService
      .listAccountContacts(
        account.id,
        {
          search: contactSearch.trim() || undefined,
          page: contactPage,
          page_size: 20,
          sort_by: "is_primary",
          sort_order: "desc",
        },
        controller.signal
      )
      .then((res) => {
        if (controller.signal.aborted) return;
        setContacts(res.data ?? []);
        setContactsMeta(res.pagination);
        setContactsLoading(false);
      })
      .catch(() => {
        if (controller.signal.aborted) return;
        setContacts([]);
        setContactsLoading(false);
      });
    return () => controller.abort();
  }, [account, caps.canViewAccountContacts, contactSearch, contactPage, contactsReloadNonce]);

  useEffect(() => {
    if (!account || !caps.canListLeads) return;
    const controller = new AbortController();
    setLeadsLoading(true);
    crmService
      .listLeads({ account_id: account.id, page: 1, page_size: 20 }, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setLinkedLeads(res.data ?? []);
        setLeadsLoading(false);
      })
      .catch(() => {
        if (controller.signal.aborted) return;
        setLinkedLeads([]);
        setLeadsLoading(false);
      });

    setConsultationsLoading(true);
    crmService
      .listConsultationRequestsByEntity({ accountId: account.id }, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setConsultations(res.data ?? []);
        setConsultationsLoading(false);
      })
      .catch(() => {
        if (controller.signal.aborted) return;
        setConsultations([]);
        setConsultationsLoading(false);
      });

    return () => controller.abort();
  }, [account, caps.canListLeads]);

  const contactColumns = useMemo<readonly DataTableColumn<CrmContactRecord>[]>(
    () => [
      {
        key: "name",
        header: "Họ tên Contact",
        render: (row) => (
          <div style={{ display: "flex", alignItems: "center", gap: "var(--space-2)", flexWrap: "wrap" }}>
            <strong>{row.full_name}</strong>
            {row.is_primary && <Badge variant="primary">Primary</Badge>}
            {row.is_anonymized && <Badge variant="warning">ANONYMIZED</Badge>}
          </div>
        ),
      },
      {
        key: "title",
        header: "Chức danh",
        render: (row) => row.job_title ?? "—",
      },
      {
        key: "email",
        header: "Email",
        render: (row) => <span className="mono">{row.email ?? "—"}</span>,
      },
      {
        key: "phone",
        header: "Số điện thoại",
        render: (row) => <span className="mono">{row.phone ?? "—"}</span>,
      },
      {
        key: "detail",
        header: "Thao tác",
        align: "right",
        render: (row) => (
          <div style={{ display: "inline-flex", gap: "var(--space-2)", justifyContent: "flex-end" }}>
            {caps.canWriteAccount && !row.is_anonymized && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => {
                  setEditingContact(row);
                  setContactModalOpen(true);
                }}
              >
                Sửa
              </button>
            )}
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => setSelectedContact(row)}
            >
              Chi tiết
            </button>
          </div>
        ),
      },
    ],
    [caps.canWriteAccount]
  );

  const leadColumns = useMemo<readonly DataTableColumn<CrmLeadDetail>[]>(
    () => [
      {
        key: "code",
        header: "Mã Lead",
        render: (row) => <span className="mono">{row.lead_code}</span>,
      },
      {
        key: "title",
        header: "Cơ hội",
        render: (row) => (
          <Link to={`/internal/crm/leads/${row.id}`} style={{ fontWeight: 700 }}>
            {row.title}
          </Link>
        ),
      },
      {
        key: "stage",
        header: "Giai đoạn",
        render: (row) => <CrmStageBadge stageCode={row.current_stage_code} />,
      },
      {
        key: "source",
        header: "Nguồn / Chế độ tạo",
        render: (row) => (
          <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
            <Badge variant="neutral">
              <span className="mono">{row.source_code ?? "N/A"}</span>
            </Badge>
            <CrmCreationModeBadge creationMode={row.creation_mode} />
          </div>
        ),
      },
      {
        key: "owner",
        header: "Phụ trách cơ hội",
        render: (row) =>
          row.lead_owner_name ? (
            <span>{row.lead_owner_name}</span>
          ) : (
            <Badge variant="warning">Chưa phân công</Badge>
          ),
      },
    ],
    []
  );

  const consultationColumns = useMemo<readonly DataTableColumn<CrmConsultationRequestSummary>[]>(
    () => [
      {
        key: "code",
        header: "Mã yêu cầu",
        render: (row) => <span className="mono">{row.request_code}</span>,
      },
      {
        key: "source",
        header: "Nguồn",
        render: (row) => (
          <Badge variant="neutral">
            <span className="mono">{row.source_code ?? "WEBSITE"}</span>
          </Badge>
        ),
      },
      {
        key: "budget",
        header: "Ngân sách gợi ý",
        render: (row) => row.budget_range ?? "—",
      },
      {
        key: "created",
        header: "Thời điểm gửi",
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

  if (!caps.canViewAccountDetail) {
    return (
      <AccessDeniedState
        moduleLabel="CRM Account Detail"
        roleCode={user?.role_code ?? null}
        backHref="/internal/crm/accounts"
        backLabel="Về danh sách Accounts"
      />
    );
  }

  if (!isValidId) {
    return (
      <CrmErrorBanner
        status="not_found"
        message="Mã định danh Account trong đường dẫn không hợp lệ."
        requestId={null}
        backHref="/internal/crm/accounts"
        backLabel="Về danh sách Accounts"
      />
    );
  }

  if (isLoading) {
    return (
      <div className="stack-md" role="status" aria-busy="true">
        <SkeletonBlock height="48px" width="45%" />
        <SkeletonBlock height="220px" />
      </div>
    );
  }

  if (errorState || !account) {
    return (
      <CrmErrorBanner
        status={errorState?.status ?? "error"}
        message={errorState?.message ?? "Không thể tải chi tiết Account."}
        requestId={errorState?.requestId ?? null}
        onRetry={() => setReloadNonce((n) => n + 1)}
        backHref="/internal/crm/accounts"
        backLabel="Về danh sách Accounts"
      />
    );
  }

  return (
    <div className="stack-lg">
      <PageHeader
        title={account.account_name}
        subtitle={`Mã doanh nghiệp: ${account.account_code} · Loại hình: ${account.account_type}`}
        badge={
          <div style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap" }}>
            <CrmAccountTierBadge accessTier={account.access_tier} />
            {account.has_duplicate_warning && <Badge variant="warning">Cảnh báo trùng lặp</Badge>}
            {account.is_anonymized && <Badge variant="danger">Đã ẩn danh</Badge>}
          </div>
        }
        actions={
          <div style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap" }}>
            {caps.canAssignAccount && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setAssignModalOpen(true)}
              >
                {account.account_owner_employee_id ? "Phân công lại" : "Phân công phụ trách"}
              </button>
            )}
            {caps.canWriteAccount && (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => setEditModalOpen(true)}
              >
                Chỉnh sửa
              </button>
            )}
            <Link to="/internal/crm/accounts" className="btn btn-secondary btn-sm">
              ← Danh sách doanh nghiệp
            </Link>
          </div>
        }
      />

      {account.has_duplicate_warning && account.duplicate_warning_notes && (
        <InlineFeedback
          variant="warning"
          title="Lưu ý kiểm tra trùng lặp"
          message={account.duplicate_warning_notes}
        />
      )}

      <div className="mip-dash-grid-2">
        <section className="mip-dash-panel" aria-label="Thông tin tổng quan Account">
          <h2 className="mip-dash-panel-title">Thông tin tài khoản</h2>
          <dl className="mip-crm-dl">
            <div>
              <dt>Mã Account</dt>
              <dd className="mono">{account.account_code}</dd>
            </div>
            <div>
              <dt>Ngành nghề</dt>
              <dd>{account.industry ?? "—"}</dd>
            </div>
            <div>
              <dt>Website</dt>
              <dd className="mono">{account.website_url ?? "—"}</dd>
            </div>
            <div>
              <dt>Mã số thuế {account.tax_id_masked ? "(Che một phần)" : ""}</dt>
              <dd className="mono">{account.tax_id ?? "—"}</dd>
            </div>
            <div>
              <dt>Quy mô / Ngân sách ước tính</dt>
              <dd>
                {account.company_size_hint ?? "—"} / {account.monthly_budget_hint ?? "—"}
              </dd>
            </div>
            <div>
              <dt>Email & SĐT chính</dt>
              <dd className="mono">
                {account.primary_email ?? "—"} · {account.primary_phone ?? "—"}
              </dd>
            </div>
          </dl>
        </section>

        <section className="mip-dash-panel" aria-label="Phụ trách doanh nghiệp và dấu thời gian">
          <h2 className="mip-dash-panel-title">Nhân sự phụ trách doanh nghiệp</h2>
          <dl className="mip-crm-dl">
            <div>
              <dt>Người phụ trách hiện tại</dt>
              <dd>
                {account.account_owner_name ? (
                  <strong>{account.account_owner_name}</strong>
                ) : (
                  <Badge variant="warning">Chưa phân công</Badge>
                )}
              </dd>
            </div>
            <div>
              <dt>Số lượt phân công</dt>
              <dd className="mono">{account.account_assignments.length}</dd>
            </div>
            <div>
              <dt>Ngày tạo</dt>
              <dd className="mono">{formatDateTimeShort(account.created_at)}</dd>
            </div>
            <div>
              <dt>Cập nhật gần nhất</dt>
              <dd className="mono">{formatDateTimeShort(account.updated_at)}</dd>
            </div>
          </dl>
        </section>
      </div>

      <section className="mip-dash-panel" aria-label="Hồ sơ liên kết với doanh nghiệp">
        <Tabs
          ariaLabel="Danh sách hồ sơ liên kết với doanh nghiệp"
          items={[
            {
              id: "contacts",
              label: `Người liên hệ (${contactsMeta.total})`,
              hidden: !caps.canViewAccountContacts,
              content: (
                <div className="stack-md">
                  <div style={{ display: "flex", gap: "var(--space-3)", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between" }}>
                    <div style={{ flex: "1 1 260px" }}>
                      <label htmlFor="acc-contact-search" className="sr-only">
                        Tìm người liên hệ
                      </label>
                      <input
                        id="acc-contact-search"
                        type="search"
                        className="form-input mip-crm-input-compact"
                        placeholder="Tìm người liên hệ theo tên, email, chức danh..."
                        value={contactSearch}
                        onChange={(e) => {
                          setContactSearch(e.target.value);
                          setContactPage(1);
                        }}
                      />
                    </div>
                    {caps.canWriteAccount && (
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        onClick={() => {
                          setEditingContact(null);
                          setContactModalOpen(true);
                        }}
                      >
                        + Thêm liên hệ
                      </button>
                    )}
                  </div>
                  <DataTable
                    columns={contactColumns}
                    rows={contacts}
                    getRowKey={(row) => row.id}
                    ariaLabel="Danh sách người liên hệ thuộc doanh nghiệp"
                    isLoading={contactsLoading}
                    emptyTitle="Chưa có người liên hệ thuộc doanh nghiệp này"
                    emptyDescription="Hiện chưa ghi nhận người liên hệ phù hợp với bộ lọc."
                  />
                  {!contactsLoading && contactsMeta.total > 0 && (
                    <CrmPaginationControls
                      pagination={contactsMeta}
                      isLoading={contactsLoading}
                      onPageChange={(next) => setContactPage(next)}
                    />
                  )}
                </div>
              ),
            },
            {
              id: "leads",
              label: `Khách hàng tiềm năng (${linkedLeads.length})`,
              hidden: !caps.canListLeads,
              content: (
                <DataTable
                  columns={leadColumns}
                  rows={linkedLeads}
                  getRowKey={(row) => row.id}
                  ariaLabel="Danh sách khách hàng tiềm năng liên kết"
                  isLoading={leadsLoading}
                  emptyTitle="Chưa có khách hàng tiềm năng liên kết"
                  emptyDescription="Chỉ hiển thị các cơ hội kinh doanh thuộc phạm vi quyền của bạn."
                />
              ),
            },
            {
              id: "consultations",
              label: `Yêu cầu tư vấn (${consultations.length})`,
              hidden: !caps.canListLeads,
              content: (
                <div className="stack-sm">
                  <DataTable
                    columns={consultationColumns}
                    rows={consultations}
                    getRowKey={(row) => row.id}
                    ariaLabel="Yêu cầu tư vấn liên kết với doanh nghiệp"
                    isLoading={consultationsLoading}
                    emptyTitle="Chưa có yêu cầu tư vấn liên kết"
                    emptyDescription="Không ghi nhận yêu cầu tư vấn nào cho doanh nghiệp này."
                  />
                </div>
              ),
            },
          ]}
        />
      </section>

      <ContactDetailDrawer
        contact={selectedContact}
        accountName={account.account_name}
        accountId={account.id}
        onClose={() => setSelectedContact(null)}
      />

      {caps.canWriteAccount && (
        <AccountEditModal
          isOpen={editModalOpen}
          account={account}
          onClose={() => setEditModalOpen(false)}
          onUpdated={() => setReloadNonce((n) => n + 1)}
        />
      )}

      {caps.canAssignAccount && (
        <AccountAssignModal
          isOpen={assignModalOpen}
          account={account}
          canLoadEmployees={caps.canLoadEmployeeDirectory}
          onClose={() => setAssignModalOpen(false)}
          onAssigned={() => setReloadNonce((n) => n + 1)}
        />
      )}

      {caps.canWriteAccount && (
        <ContactFormModal
          isOpen={contactModalOpen}
          accountId={account.id}
          accountName={account.account_name}
          contact={editingContact}
          onClose={() => {
            setContactModalOpen(false);
            setEditingContact(null);
          }}
          onSaved={() => {
            setContactsReloadNonce((n) => n + 1);
            setReloadNonce((n) => n + 1);
          }}
        />
      )}
    </div>
  );
};

export default AccountDetailPage;

