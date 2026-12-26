import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  AccessDeniedState,
  DataTable,
  FilterBar,
  FilterGroup,
  type DataTableColumn,
} from "../../../components/internal";
import { Badge, PageHeader } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import { crmService } from "../../../services/crmService";
import { formatDateShort } from "../../../services/dashboardService";
import { ApiClientError } from "../../../types/api";
import {
  isFullCrmAccount,
  type ContactSortField,
  type CrmAccountFull,
  type CrmContactRecord,
  type SortOrder,
} from "../../../types/crm";
import type { PaginationMeta } from "../../../types/dashboard";
import {
  ContactDetailDrawer,
  CrmErrorBanner,
  CrmPaginationControls,
} from "../components/CrmShared";
import { ContactFormModal } from "../components/CrmEntityModals";
import { getCrmWorkflowCapabilities } from "../crmAccess";

const DEFAULT_META: PaginationMeta = {
  page: 1,
  page_size: 20,
  total: 0,
  total_pages: 1,
};

/**
 * Account-Scoped Contacts Directory (`/internal/crm/contacts`).
 * Backend contract reality (`backend/app/api/v1/endpoints/crm.py:452-480`):
 * - No global `/api/v1/crm/contacts` or standalone `GET /api/v1/crm/contacts/{id}` endpoint exists.
 * - Contacts are strictly scoped to an authorized `FULL`-access Account via
 *   `GET /api/v1/crm/accounts/{account_id}/contacts` (guarded by `crm:account:read_all | read_owned`).
 * - Non-owned `SHARED_MASKED` accounts are excluded from account selection so masked PII is never probed.
 */
export const ContactsDirectoryPage: React.FC = () => {
  const { user } = useAuth();
  const caps = useMemo(() => getCrmWorkflowCapabilities(user), [user]);
  const [contactModalOpen, setContactModalOpen] = useState(false);
  const [editingContact, setEditingContact] = useState<CrmContactRecord | null>(null);

  const [fullAccounts, setFullAccounts] = useState<readonly CrmAccountFull[]>([]);
  const [accountsLoading, setAccountsLoading] = useState(true);
  const [selectedAccountId, setSelectedAccountId] = useState<string>("");

  const [searchInput, setSearchInput] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [primaryFilter, setPrimaryFilter] = useState<"" | "true" | "false">("");
  const [sortBy, setSortBy] = useState<ContactSortField>("is_primary");
  const [sortOrder, setSortOrder] = useState<SortOrder>("desc");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [reloadNonce, setReloadNonce] = useState(0);

  const [contacts, setContacts] = useState<readonly CrmContactRecord[]>([]);
  const [pagination, setPagination] = useState<PaginationMeta>(DEFAULT_META);
  const [contactsLoading, setContactsLoading] = useState(false);
  const [selectedContact, setSelectedContact] = useState<CrmContactRecord | null>(null);
  const [errorState, setErrorState] = useState<{
    status: "forbidden" | "not_found" | "validation" | "rate_limited" | "error";
    message: string;
    requestId: string | null;
  } | null>(null);

  useEffect(() => {
    if (!caps.canViewAccountContacts) {
      setAccountsLoading(false);
      return;
    }

    const controller = new AbortController();
    setAccountsLoading(true);
    setErrorState(null);

    crmService
      .listAccounts({ page: 1, page_size: 50, sort_by: "account_name", sort_order: "asc" }, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        const onlyFull = (res.data ?? []).filter(isFullCrmAccount);
        setFullAccounts(onlyFull);
        if (onlyFull.length > 0) {
          setSelectedAccountId((prev) =>
            prev && onlyFull.some((a) => String(a.id) === prev) ? prev : String(onlyFull[0].id)
          );
        } else {
          setSelectedAccountId("");
        }
        setAccountsLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;
        setFullAccounts([]);
        setAccountsLoading(false);
        if (err instanceof ApiClientError) {
          setErrorState({
            status: err.status === 403 ? "forbidden" : err.status === 429 ? "rate_limited" : "error",
            message: err.message,
            requestId: err.requestId,
          });
        }
      });

    return () => controller.abort();
  }, [caps.canViewAccountContacts, reloadNonce]);

  const numericAccountId = Number(selectedAccountId);
  const selectedAccount = useMemo(
    () => fullAccounts.find((a) => a.id === numericAccountId) ?? null,
    [fullAccounts, numericAccountId]
  );

  useEffect(() => {
    if (!caps.canViewAccountContacts || !selectedAccount) {
      setContacts([]);
      setPagination(DEFAULT_META);
      setContactsLoading(false);
      return;
    }

    const controller = new AbortController();
    setContactsLoading(true);
    setErrorState(null);

    const parsedPrimary =
      primaryFilter === "true" ? true : primaryFilter === "false" ? false : undefined;

    crmService
      .listAccountContacts(
        selectedAccount.id,
        {
          search: appliedSearch || undefined,
          is_primary: parsedPrimary,
          page,
          page_size: pageSize,
          sort_by: sortBy,
          sort_order: sortOrder,
        },
        controller.signal
      )
      .then((res) => {
        if (controller.signal.aborted) return;
        setContacts(res.data ?? []);
        setPagination(res.pagination ?? DEFAULT_META);
        setContactsLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;
        setContacts([]);
        setContactsLoading(false);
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
            message: "Không thể tải danh sách Contact cho Account đã chọn.",
            requestId: null,
          });
        }
      });

    return () => controller.abort();
  }, [
    caps.canViewAccountContacts,
    selectedAccount,
    appliedSearch,
    primaryFilter,
    page,
    pageSize,
    sortBy,
    sortOrder,
    reloadNonce,
  ]);

  const handleApplySearch = useCallback(
    (event: React.FormEvent) => {
      event.preventDefault();
      setPage(1);
      setAppliedSearch(searchInput.trim());
    },
    [searchInput]
  );

  const columns = useMemo<readonly DataTableColumn<CrmContactRecord>[]>(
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
        key: "job",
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
        key: "created",
        header: "Ngày tạo",
        render: (row) => (
          <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {formatDateShort(row.created_at)}
          </span>
        ),
      },
      {
        key: "action",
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
              Xem
            </button>
          </div>
        ),
      },
    ],
    [caps.canWriteAccount]
  );

  if (!caps.canViewAccountContacts) {
    return (
      <AccessDeniedState
        moduleLabel="Người liên hệ"
        roleCode={user?.role_code ?? null}
        backHref="/internal/crm"
        backLabel="Quay về CRM"
      />
    );
  }

  return (
    <div className="stack-md">
      <PageHeader
        title="Danh bạ Người liên hệ"
        subtitle="Tra cứu thông tin người liên hệ chính và phụ gắn với từng hồ sơ doanh nghiệp bạn đang phụ trách."
        actions={
          caps.canWriteAccount && selectedAccount ? (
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
          ) : undefined
        }
      />

      <form onSubmit={handleApplySearch}>
        <FilterBar
          ariaLabel="Bộ lọc tra cứu người liên hệ theo doanh nghiệp"
          actions={
            <>
              <button type="submit" className="btn btn-primary btn-sm" disabled={contactsLoading || !selectedAccount}>
                Áp dụng
              </button>
              {selectedAccount && (
                <Link
                  to={`/internal/crm/accounts/${selectedAccount.id}`}
                  className="btn btn-secondary btn-sm"
                >
                  Mở hồ sơ doanh nghiệp →
                </Link>
              )}
            </>
          }
        >
          <FilterGroup label="Chọn doanh nghiệp" htmlFor="contact-account-select">
            <select
              id="contact-account-select"
              className="form-input mip-crm-select-compact"
              value={selectedAccountId}
              disabled={accountsLoading || fullAccounts.length === 0}
              onChange={(e) => {
                setSelectedAccountId(e.target.value);
                setPage(1);
              }}
            >
              {fullAccounts.length === 0 ? (
                <option value="">Không có Account FULL trong phạm vi</option>
              ) : (
                fullAccounts.map((acc) => (
                  <option key={acc.id} value={String(acc.id)}>
                    {acc.account_code} — {acc.account_name}
                  </option>
                ))
              )}
            </select>
          </FilterGroup>

          <FilterGroup label="Tìm Contact (Tên / Email / Chức danh)" htmlFor="contact-search">
            <input
              id="contact-search"
              type="search"
              className="form-input mip-crm-input-compact"
              placeholder="Nhập từ khóa..."
              maxLength={120}
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
            />
          </FilterGroup>

          <FilterGroup label="Loại liên hệ" htmlFor="contact-primary">
            <select
              id="contact-primary"
              className="form-input mip-crm-select-compact"
              value={primaryFilter}
              onChange={(e) => {
                setPrimaryFilter(e.target.value as "" | "true" | "false");
                setPage(1);
              }}
            >
              <option value="">Tất cả</option>
              <option value="true">Primary Contact</option>
              <option value="false">Secondary Contact</option>
            </select>
          </FilterGroup>

          <FilterGroup label="Sắp xếp" htmlFor="contact-sort-by">
            <select
              id="contact-sort-by"
              className="form-input mip-crm-select-compact"
              value={sortBy}
              onChange={(e) => {
                setSortBy(e.target.value as ContactSortField);
                setPage(1);
              }}
            >
              <option value="is_primary">Ưu tiên Primary</option>
              <option value="full_name">Họ tên</option>
              <option value="created_at">Ngày tạo</option>
              <option value="id">ID</option>
            </select>
          </FilterGroup>

          <FilterGroup label="Thứ tự" htmlFor="contact-sort-order">
            <select
              id="contact-sort-order"
              className="form-input mip-crm-select-compact"
              value={sortOrder}
              onChange={(e) => {
                setSortOrder(e.target.value as SortOrder);
                setPage(1);
              }}
            >
              <option value="desc">Giảm dần</option>
              <option value="asc">Tăng dần</option>
            </select>
          </FilterGroup>
        </FilterBar>
      </form>

      {errorState ? (
        <CrmErrorBanner
          status={errorState.status}
          message={errorState.message}
          requestId={errorState.requestId}
          onRetry={() => setReloadNonce((n) => n + 1)}
        />
      ) : (
        <div className="stack-md">
          <DataTable
            columns={columns}
            rows={contacts}
            getRowKey={(row) => row.id}
            ariaLabel="Bảng danh sách Contact theo Account"
            isLoading={accountsLoading || contactsLoading}
            emptyTitle={
              selectedAccount
                ? "Không có Contact phù hợp cho Account này"
                : "Chưa có Account FULL-access để tra cứu Contact"
            }
            emptyDescription={
              selectedAccount
                ? `Account ${selectedAccount.account_name} chưa có bản ghi Contact khớp bộ lọc.`
                : "Bạn cần quyền sở hữu ít nhất một Account (FULL) để xem danh sách Contact tương ứng."
            }
          />
          {!contactsLoading && pagination.total > 0 && (
            <CrmPaginationControls
              pagination={pagination}
              isLoading={contactsLoading}
              onPageChange={(next) => setPage(next)}
              onPageSizeChange={(nextSize) => {
                setPageSize(nextSize);
                setPage(1);
              }}
            />
          )}
        </div>
      )}

      <ContactDetailDrawer
        contact={selectedContact}
        accountName={selectedAccount?.account_name}
        accountId={selectedAccount?.id}
        onClose={() => setSelectedContact(null)}
      />

      {caps.canWriteAccount && selectedAccount && (
        <ContactFormModal
          isOpen={contactModalOpen}
          accountId={selectedAccount.id}
          accountName={selectedAccount.account_name}
          contact={editingContact}
          onClose={() => {
            setContactModalOpen(false);
            setEditingContact(null);
          }}
          onSaved={() => setReloadNonce((n) => n + 1)}
        />
      )}
    </div>
  );
};

export default ContactsDirectoryPage;

