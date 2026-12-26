import React, { useEffect, useMemo, useState } from "react";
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
import { formatDateTimeShort } from "../../../services/dashboardService";
import { ApiClientError } from "../../../types/api";
import type {
  ConsultationSortField,
  CrmConsultationRequestSummary,
  SortOrder,
} from "../../../types/crm";
import type { PaginationMeta } from "../../../types/dashboard";
import { CrmErrorBanner, CrmPaginationControls } from "../components/CrmShared";
import { CANONICAL_MARKETING_SERVICE_CODES } from "../components/LeadWorkflowPanels";
import { getCrmWorkflowCapabilities } from "../crmAccess";

const DEFAULT_PAGINATION: PaginationMeta = {
  page: 1,
  page_size: 20,
  total: 0,
  total_pages: 1,
};

export const ConsultationsPage: React.FC = () => {
  const { user } = useAuth();
  const caps = useMemo(() => getCrmWorkflowCapabilities(user), [user]);

  const [searchInput, setSearchInput] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [serviceCodeFilter, setServiceCodeFilter] = useState("");
  const [sortBy, setSortBy] = useState<ConsultationSortField>("created_at");
  const [sortOrder, setSortOrder] = useState<SortOrder>("desc");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [reloadNonce, setReloadNonce] = useState(0);

  const [rows, setRows] = useState<readonly CrmConsultationRequestSummary[]>([]);
  const [pagination, setPagination] = useState<PaginationMeta>(DEFAULT_PAGINATION);
  const [isLoading, setIsLoading] = useState(true);
  const [errorState, setErrorState] = useState<{
    status: "forbidden" | "not_found" | "validation" | "rate_limited" | "error";
    message: string;
    requestId: string | null;
  } | null>(null);

  useEffect(() => {
    if (!caps.canReadConsultations) {
      setIsLoading(false);
      return;
    }

    const controller = new AbortController();
    setIsLoading(true);
    setErrorState(null);

    crmService
      .listConsultationRequests(
        {
          search: appliedSearch || undefined,
          service_code: serviceCodeFilter || undefined,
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
            message: "Không thể tải danh sách yêu cầu tư vấn từ máy chủ.",
            requestId: null,
          });
        }
        setIsLoading(false);
      });

    return () => controller.abort();
  }, [caps.canReadConsultations, appliedSearch, serviceCodeFilter, page, pageSize, sortBy, sortOrder, reloadNonce]);

  const columns = useMemo<readonly DataTableColumn<CrmConsultationRequestSummary>[]>(
    () => [
      {
        key: "code",
        header: "Mã yêu cầu tư vấn",
        render: (row) => (
          <div style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
            <strong className="mono">{row.request_code}</strong>
            <span style={{ fontSize: "var(--text-xs)", color: "var(--mip-int-text-muted)" }}>
              {row.submitted_name ?? "—"} {row.company_name ? `· ${row.company_name}` : ""}
            </span>
          </div>
        ),
      },
      {
        key: "services",
        header: "Dịch vụ yêu cầu (Snapshot)",
        render: (row) => {
          const codes =
            row.requested_service_codes ??
            row.services?.map((s) => s.service_code) ??
            [];
          if (codes.length === 0) return "—";
          return (
            <div style={{ display: "flex", gap: "4px", flexWrap: "wrap" }}>
              {codes.map((code) => (
                <Badge key={code} variant="info">
                  <span className="mono">{code}</span>
                </Badge>
              ))}
            </div>
          );
        },
      },
      {
        key: "budget",
        header: "Ngân sách gợi ý",
        render: (row) => row.budget_range ?? "—",
      },
      {
        key: "links",
        header: "Thực thể liên kết",
        render: (row) => (
          <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
            {caps.canViewAccountDetail ? (
              <Link to={`/internal/crm/accounts/${row.account_id}`} className="mono">
                Account #{row.account_id}
              </Link>
            ) : (
              <span className="mono">Account #{row.account_id}</span>
            )}
            {row.lead_id ? (
              <Link to={`/internal/crm/leads/${row.lead_id}`} className="mono">
                Lead #{row.lead_id} →
              </Link>
            ) : (
              <Badge variant="neutral">Chưa gắn Lead</Badge>
            )}
          </div>
        ),
      },
      {
        key: "created_at",
        header: "Thời điểm gửi",
        align: "right",
        render: (row) => (
          <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {formatDateTimeShort(row.created_at)}
          </span>
        ),
      },
    ],
    [caps.canViewAccountDetail]
  );

  if (!caps.canReadConsultations) {
    return (
      <AccessDeniedState
        moduleLabel="Yêu cầu tư vấn"
        roleCode={user?.role_code ?? null}
        backHref="/internal/crm"
        backLabel="Về Tổng quan CRM"
      />
    );
  }

  return (
    <div className="stack-md">
      <PageHeader
        title="Yêu cầu tư vấn từ Website"
        subtitle="Danh sách các yêu cầu đặt lịch tư vấn dịch vụ gửi từ Website công khai, gắn trực tiếp với hồ sơ khách hàng tiềm năng."
      />

      <FilterBar
        ariaLabel="Lọc danh sách yêu cầu tư vấn"
        actions={
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => {
              setSearchInput("");
              setAppliedSearch("");
              setServiceCodeFilter("");
              setSortBy("created_at");
              setSortOrder("desc");
              setPage(1);
            }}
          >
            Đặt lại bộ lọc
          </button>
        }
      >
        <FilterGroup label="Tìm mã / người gửi / công ty" htmlFor="mip-con-search">
          <div style={{ display: "flex", gap: "var(--space-2)" }}>
            <input
              id="mip-con-search"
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
              placeholder="Mã yêu cầu, tên hoặc công ty..."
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

        <FilterGroup label="Dịch vụ yêu cầu" htmlFor="mip-con-service">
          <select
            id="mip-con-service"
            className="form-input mip-crm-select-compact"
            value={serviceCodeFilter}
            onChange={(e) => {
              setServiceCodeFilter(e.target.value);
              setPage(1);
            }}
          >
            <option value="">Tất cả 9 dịch vụ chuẩn</option>
            {CANONICAL_MARKETING_SERVICE_CODES.map((code) => (
              <option key={code} value={code}>
                {code}
              </option>
            ))}
          </select>
        </FilterGroup>

        <FilterGroup label="Sắp xếp" htmlFor="mip-con-sort">
          <select
            id="mip-con-sort"
            className="form-input mip-crm-select-compact"
            value={`${sortBy}:${sortOrder}`}
            onChange={(e) => {
              const [field, ord] = e.target.value.split(":") as [ConsultationSortField, SortOrder];
              setSortBy(field);
              setSortOrder(ord);
              setPage(1);
            }}
          >
            <option value="created_at:desc">Mới gửi gần đây</option>
            <option value="created_at:asc">Cũ nhất trước</option>
            <option value="request_code:asc">Mã yêu cầu (A → Z)</option>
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
            ariaLabel="Danh sách Consultation Requests"
            isLoading={isLoading}
            emptyTitle="Chưa có Consultation Request phù hợp"
            emptyDescription="Không tìm thấy yêu cầu tư vấn nào trong phạm vi phân quyền khớp bộ lọc hiện tại."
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
    </div>
  );
};

export default ConsultationsPage;

