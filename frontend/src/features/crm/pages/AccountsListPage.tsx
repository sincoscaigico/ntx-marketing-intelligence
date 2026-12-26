import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  AccessDeniedState,
  DataTable,
  FilterGroup,
  type DataTableColumn,
} from "../../../components/internal";
import { Badge, PageHeader } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import { crmService } from "../../../services/crmService";
import { ApiClientError } from "../../../types/api";
import {
  CANONICAL_ACCOUNT_TYPES,
  isFullCrmAccount,
  type AccountSortField,
  type AccountType,
  type CrmAccountListItem,
  type CrmEmployeeOption,
  type SortOrder,
} from "../../../types/crm";
import type { PaginationMeta } from "../../../types/dashboard";
import {
  CrmAccountTierBadge,
  CrmErrorBanner,
  CrmPaginationControls,
} from "../components/CrmShared";
import { AccountCreateModal } from "../components/CrmEntityModals";
import { getCrmWorkflowCapabilities } from "../crmAccess";

const DEFAULT_PAGINATION: PaginationMeta = {
  page: 1,
  page_size: 20,
  total: 0,
  total_pages: 1,
};

export const AccountsListPage: React.FC = () => {
  const { user } = useAuth();
  const caps = useMemo(() => getCrmWorkflowCapabilities(user), [user]);
  const [createModalOpen, setCreateModalOpen] = useState(false);

  const [searchInput, setSearchInput] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [accountType, setAccountType] = useState<AccountType | "">("");
  const [ownerEmployeeId, setOwnerEmployeeId] = useState<string>("");
  const [unassignedOnly, setUnassignedOnly] = useState(false);
  const [duplicateFilter, setDuplicateFilter] = useState<"" | "true" | "false">("");
  const [sortBy, setSortBy] = useState<AccountSortField>("updated_at");
  const [sortOrder, setSortOrder] = useState<SortOrder>("desc");
  const [showAdvancedFilters, setShowAdvancedFilters] = useState(false);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [reloadNonce, setReloadNonce] = useState(0);

  const [rows, setRows] = useState<readonly CrmAccountListItem[]>([]);
  const [pagination, setPagination] = useState<PaginationMeta>(DEFAULT_PAGINATION);
  const [employees, setEmployees] = useState<readonly CrmEmployeeOption[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [errorState, setErrorState] = useState<{
    status: "forbidden" | "not_found" | "validation" | "rate_limited" | "error";
    message: string;
    requestId: string | null;
  } | null>(null);

  // Load authorized employee list for owner filter only when caller holds `iam:employee:read` + `crm:account:read_all`.
  useEffect(() => {
    if (!caps.canFilterAllAccounts || !caps.canLoadEmployeeDirectory) {
      setEmployees([]);
      return;
    }
    const controller = new AbortController();
    crmService
      .listSalesEmployees(controller.signal)
      .then((list) => {
        if (!controller.signal.aborted) setEmployees(list);
      })
      .catch(() => {
        if (!controller.signal.aborted) setEmployees([]);
      });
    return () => controller.abort();
  }, [caps.canFilterAllAccounts, caps.canLoadEmployeeDirectory]);

  useEffect(() => {
    if (!caps.canListAccounts) {
      setIsLoading(false);
      return;
    }

    const controller = new AbortController();
    setIsLoading(true);
    setErrorState(null);

    const parsedOwner =
      caps.canFilterAllAccounts && ownerEmployeeId ? Number(ownerEmployeeId) : undefined;
    const parsedDup =
      duplicateFilter === "true" ? true : duplicateFilter === "false" ? false : undefined;

    crmService
      .listAccounts(
        {
          search: appliedSearch || undefined,
          account_type: accountType || undefined,
          owner_employee_id: parsedOwner && Number.isFinite(parsedOwner) ? parsedOwner : undefined,
          unassigned_only: caps.canFilterAllAccounts ? unassignedOnly : undefined,
          has_duplicate_warning: parsedDup,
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
            message: "Không thể tải danh sách Accounts từ máy chủ.",
            requestId: null,
          });
        }
        setIsLoading(false);
      });

    return () => controller.abort();
  }, [
    caps.canListAccounts,
    caps.canFilterAllAccounts,
    appliedSearch,
    accountType,
    ownerEmployeeId,
    unassignedOnly,
    duplicateFilter,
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

  const handleResetFilters = useCallback(() => {
    setSearchInput("");
    setAppliedSearch("");
    setAccountType("");
    setOwnerEmployeeId("");
    setUnassignedOnly(false);
    setDuplicateFilter("");
    setSortBy("updated_at");
    setSortOrder("desc");
    setPage(1);
  }, []);

  const columns = useMemo<readonly DataTableColumn<CrmAccountListItem>[]>(
    () => [
      {
        key: "code",
        header: "Mã doanh nghiệp",
        render: (row) => <span className="mono">{row.account_code}</span>,
      },
      {
        key: "name",
        header: "Doanh nghiệp / Tổ chức",
        render: (row) => (
          <div style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
            {isFullCrmAccount(row) && caps.canViewAccountDetail ? (
              <Link to={`/internal/crm/accounts/${row.id}`} style={{ fontWeight: 700 }}>
                {row.account_name}
              </Link>
            ) : (
              <strong>{row.account_name}</strong>
            )}
            <div style={{ display: "flex", gap: "6px", flexWrap: "wrap", alignItems: "center" }}>
              <span className="mono" style={{ fontSize: "11px", color: "var(--mip-int-text-muted)" }}>
                {row.account_type}
              </span>
              {row.industry && (
                <span style={{ fontSize: "11px", color: "var(--mip-int-text-muted)" }}>
                  · {row.industry}
                </span>
              )}
              {isFullCrmAccount(row) && row.has_duplicate_warning && (
                <Badge variant="warning">Cảnh báo trùng</Badge>
              )}
            </div>
          </div>
        ),
      },
      {
        key: "contact_summary",
        header: "Thông tin liên hệ",
        render: (row) =>
          isFullCrmAccount(row) ? (
            <div className="mono" style={{ fontSize: "var(--text-xs)" }}>
              <div>{row.primary_email ?? "—"}</div>
              <div style={{ color: "var(--mip-int-text-muted)" }}>{row.primary_phone ?? "—"}</div>
            </div>
          ) : (
            <div className="mono" style={{ fontSize: "var(--text-xs)", color: "var(--mip-int-text-muted)" }}>
              <div>{row.masked_email ?? "—"}</div>
              <div>{row.masked_phone ?? "—"}</div>
            </div>
          ),
      },
      {
        key: "owner",
        header: "Người phụ trách",
        render: (row) =>
          row.account_owner_name ? (
            <span>{row.account_owner_name}</span>
          ) : (
            <Badge variant="warning">Chưa phân công</Badge>
          ),
      },
      {
        key: "tier",
        header: "Mức truy cập",
        render: (row) => <CrmAccountTierBadge accessTier={row.access_tier} />,
      },
      {
        key: "action",
        header: "Chi tiết",
        align: "right",
        render: (row) =>
          isFullCrmAccount(row) && caps.canViewAccountDetail ? (
            <Link to={`/internal/crm/accounts/${row.id}`} className="btn btn-secondary btn-sm">
              Xem chi tiết
            </Link>
          ) : (
            <span style={{ fontSize: "var(--text-xs)", color: "var(--mip-int-text-muted)" }}>
              Chỉ xem tóm tắt
            </span>
          ),
      },
    ],
    [caps.canViewAccountDetail]
  );

  if (!caps.canListAccounts) {
    return (
      <AccessDeniedState
        moduleLabel="Doanh nghiệp"
        roleCode={user?.role_code ?? null}
        backHref="/internal/crm"
        backLabel="Quay về CRM"
      />
    );
  }

  const advancedActiveCount =
    (ownerEmployeeId ? 1 : 0) +
    (unassignedOnly ? 1 : 0) +
    (duplicateFilter ? 1 : 0) +
    (sortBy !== "updated_at" || sortOrder !== "desc" ? 1 : 0);

  const hasAnyActiveFilter =
    Boolean(appliedSearch || accountType) || advancedActiveCount > 0;

  return (
    <div className="stack-md">
      <PageHeader
        title="Danh sách Doanh nghiệp"
        subtitle="Tra cứu và theo dõi hồ sơ khách hàng doanh nghiệp, đối tác và cá nhân theo phạm vi phân quyền."
        actions={
          caps.canWriteAccount ? (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => setCreateModalOpen(true)}
            >
              + Tạo doanh nghiệp
            </button>
          ) : undefined
        }
      />

      <form onSubmit={handleApplySearch} className="ntx-filter-shell" aria-label="Bộ lọc danh sách doanh nghiệp">
        <div className="ntx-filter-primary-row">
          <div className="ntx-filter-search-wrap">
            <label htmlFor="acc-search" className="sr-only">
              Tìm kiếm tên hoặc mã doanh nghiệp
            </label>
            <input
              id="acc-search"
              type="search"
              className="form-input mip-crm-input-compact"
              placeholder="Tìm tên, mã doanh nghiệp hoặc ngành..."
              maxLength={120}
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
            />
          </div>

          <div className="ntx-filter-inline-select">
            <label htmlFor="acc-type" className="sr-only">
              Loại khách hàng
            </label>
            <select
              id="acc-type"
              className="form-input mip-crm-select-compact"
              value={accountType}
              onChange={(e) => {
                setAccountType(e.target.value as AccountType | "");
                setPage(1);
              }}
            >
              <option value="">Tất cả loại hình</option>
              {CANONICAL_ACCOUNT_TYPES.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </div>

          <button
            type="button"
            className="ntx-filter-toggle-btn"
            aria-expanded={showAdvancedFilters}
            onClick={() => setShowAdvancedFilters((prev) => !prev)}
          >
            <span>Bộ lọc nâng cao</span>
            {advancedActiveCount > 0 && (
              <span className="ntx-filter-count-pill">{advancedActiveCount}</span>
            )}
          </button>

          <button type="submit" className="btn btn-primary btn-sm" disabled={isLoading}>
            Tìm kiếm
          </button>

          {hasAnyActiveFilter && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={handleResetFilters}
              disabled={isLoading}
            >
              Xóa lọc
            </button>
          )}
        </div>

        {showAdvancedFilters && (
          <div className="ntx-filter-advanced-grid">
            {caps.canFilterAllAccounts && employees.length > 0 && (
              <FilterGroup label="Người phụ trách" htmlFor="acc-owner">
                <select
                  id="acc-owner"
                  className="form-input mip-crm-select-compact"
                  value={ownerEmployeeId}
                  onChange={(e) => {
                    setOwnerEmployeeId(e.target.value);
                    setPage(1);
                  }}
                >
                  <option value="">Tất cả nhân sự</option>
                  {employees.map((emp) => (
                    <option key={emp.id} value={String(emp.id)}>
                      {emp.full_name} ({emp.employee_code})
                    </option>
                  ))}
                </select>
              </FilterGroup>
            )}

            {caps.canFilterAllAccounts && (
              <FilterGroup label="Phân công" htmlFor="acc-unassigned">
                <select
                  id="acc-unassigned"
                  className="form-input mip-crm-select-compact"
                  value={unassignedOnly ? "true" : "false"}
                  onChange={(e) => {
                    setUnassignedOnly(e.target.value === "true");
                    setPage(1);
                  }}
                >
                  <option value="false">Tất cả</option>
                  <option value="true">Chỉ chưa phân công</option>
                </select>
              </FilterGroup>
            )}

            <FilterGroup label="Cảnh báo trùng" htmlFor="acc-dup">
              <select
                id="acc-dup"
                className="form-input mip-crm-select-compact"
                value={duplicateFilter}
                onChange={(e) => {
                  setDuplicateFilter(e.target.value as "" | "true" | "false");
                  setPage(1);
                }}
              >
                <option value="">Tất cả</option>
                <option value="true">Có cảnh báo trùng</option>
                <option value="false">Không có cảnh báo</option>
              </select>
            </FilterGroup>

            <FilterGroup label="Sắp xếp theo" htmlFor="acc-sort-by">
              <select
                id="acc-sort-by"
                className="form-input mip-crm-select-compact"
                value={sortBy}
                onChange={(e) => {
                  setSortBy(e.target.value as AccountSortField);
                  setPage(1);
                }}
              >
                <option value="updated_at">Ngày cập nhật</option>
                <option value="created_at">Ngày tạo</option>
                <option value="account_name">Tên doanh nghiệp</option>
                <option value="account_code">Mã doanh nghiệp</option>
                <option value="id">ID</option>
              </select>
            </FilterGroup>

            <FilterGroup label="Thứ tự" htmlFor="acc-sort-order">
              <select
                id="acc-sort-order"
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
          </div>
        )}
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
            rows={rows}
            getRowKey={(row) => row.id}
            ariaLabel="Bảng danh sách doanh nghiệp CRM"
            isLoading={isLoading}
            emptyTitle="Không tìm thấy doanh nghiệp phù hợp"
            emptyDescription="Không có hồ sơ nào trong phạm vi quyền của bạn khớp bộ lọc hiện tại."
          />
          {!isLoading && pagination.total > 0 && (
            <CrmPaginationControls
              pagination={pagination}
              isLoading={isLoading}
              onPageChange={(next) => setPage(next)}
              onPageSizeChange={(nextSize) => {
                setPageSize(nextSize);
                setPage(1);
              }}
            />
          )}
        </div>
      )}

      {caps.canWriteAccount && (
        <AccountCreateModal
          isOpen={createModalOpen}
          canAssignOwner={caps.canAssignAccount}
          employees={employees}
          onClose={() => setCreateModalOpen(false)}
          onCreated={() => {
            setPage(1);
            setReloadNonce((n) => n + 1);
          }}
        />
      )}
    </div>
  );
};

export default AccountsListPage;

