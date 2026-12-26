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
import { formatDateShort, formatPipelineValue } from "../../../services/dashboardService";
import { ApiClientError } from "../../../types/api";
import {
  CANONICAL_CREATION_MODES,
  type CrmEmployeeOption,
  type CrmLeadDetail,
  type LeadCreationMode,
  type LeadSortField,
  type LeadSourceCatalogItem,
  type PipelineStageCatalogItem,
  type SortOrder,
} from "../../../types/crm";
import { CANONICAL_PIPELINE_STAGES, type PaginationMeta } from "../../../types/dashboard";
import {
  CrmCreationModeBadge,
  CrmErrorBanner,
  CrmPaginationControls,
  CrmStageBadge,
} from "../components/CrmShared";
import { LeadCreateModal } from "../components/CrmEntityModals";
import { getCrmWorkflowCapabilities } from "../crmAccess";

const DEFAULT_META: PaginationMeta = {
  page: 1,
  page_size: 20,
  total: 0,
  total_pages: 1,
};

export const LeadsListPage: React.FC = () => {
  const { user } = useAuth();
  const caps = useMemo(() => getCrmWorkflowCapabilities(user), [user]);
  const [createModalOpen, setCreateModalOpen] = useState(false);

  const [searchInput, setSearchInput] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [stageCode, setStageCode] = useState("");
  const [sourceCode, setSourceCode] = useState("");
  const [creationMode, setCreationMode] = useState<LeadCreationMode | "">("");
  const [ownerEmployeeId, setOwnerEmployeeId] = useState("");
  const [unassignedOnly, setUnassignedOnly] = useState(false);
  const [duplicateFilter, setDuplicateFilter] = useState<"" | "true" | "false">("");
  const [sortBy, setSortBy] = useState<LeadSortField>("updated_at");
  const [sortOrder, setSortOrder] = useState<SortOrder>("desc");
  const [showAdvancedFilters, setShowAdvancedFilters] = useState(false);
  const [quickIntelFilter, setQuickIntelFilter] = useState<"" | "HIGH" | "SLA_OVERDUE">("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [reloadNonce, setReloadNonce] = useState(0);

  const [rows, setRows] = useState<readonly CrmLeadDetail[]>([]);
  const [pagination, setPagination] = useState<PaginationMeta>(DEFAULT_META);
  const [sourcesCatalog, setSourcesCatalog] = useState<readonly LeadSourceCatalogItem[]>([]);
  const [stagesCatalog, setStagesCatalog] = useState<readonly PipelineStageCatalogItem[]>([]);
  const [employees, setEmployees] = useState<readonly CrmEmployeeOption[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [errorState, setErrorState] = useState<{
    status: "forbidden" | "not_found" | "validation" | "rate_limited" | "error";
    message: string;
    requestId: string | null;
  } | null>(null);

  // Load real Backend Lead Sources (12) and Pipeline Stages (8) catalogs.
  useEffect(() => {
    if (!caps.canListLeads) return;
    const controller = new AbortController();

    crmService
      .getLeadSourcesCatalog(controller.signal)
      .then((list) => {
        if (!controller.signal.aborted) setSourcesCatalog(list);
      })
      .catch(() => {
        if (!controller.signal.aborted) setSourcesCatalog([]);
      });

    crmService
      .getPipelineStagesCatalog(controller.signal)
      .then((list) => {
        if (!controller.signal.aborted) setStagesCatalog(list);
      })
      .catch(() => {
        if (!controller.signal.aborted) setStagesCatalog([]);
      });

    if (caps.canFilterAllLeads && caps.canLoadEmployeeDirectory) {
      crmService
        .listSalesEmployees(controller.signal)
        .then((list) => {
          if (!controller.signal.aborted) setEmployees(list);
        })
        .catch(() => {
          if (!controller.signal.aborted) setEmployees([]);
        });
    }

    return () => controller.abort();
  }, [caps.canListLeads, caps.canFilterAllLeads, caps.canLoadEmployeeDirectory]);

  useEffect(() => {
    if (!caps.canListLeads) {
      setIsLoading(false);
      return;
    }

    const controller = new AbortController();
    setIsLoading(true);
    setErrorState(null);

    const parsedOwner =
      caps.canFilterAllLeads && ownerEmployeeId ? Number(ownerEmployeeId) : undefined;
    const parsedDup =
      duplicateFilter === "true" ? true : duplicateFilter === "false" ? false : undefined;

    crmService
      .listLeads(
        {
          search: appliedSearch || undefined,
          stage_code: stageCode || undefined,
          source_code: sourceCode || undefined,
          creation_mode: creationMode || undefined,
          owner_employee_id: parsedOwner && Number.isFinite(parsedOwner) ? parsedOwner : undefined,
          unassigned_only: caps.canFilterAllLeads ? unassignedOnly : undefined,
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
        setPagination(res.pagination ?? DEFAULT_META);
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
            message: "Không thể tải danh sách Leads từ máy chủ.",
            requestId: null,
          });
        }
        setIsLoading(false);
      });

    return () => controller.abort();
  }, [
    caps.canListLeads,
    caps.canFilterAllLeads,
    appliedSearch,
    stageCode,
    sourceCode,
    creationMode,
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
    setStageCode("");
    setSourceCode("");
    setCreationMode("");
    setOwnerEmployeeId("");
    setUnassignedOnly(false);
    setDuplicateFilter("");
    setQuickIntelFilter("");
    setSortBy("updated_at");
    setSortOrder("desc");
    setPage(1);
  }, []);

  const columns = useMemo<readonly DataTableColumn<CrmLeadDetail>[]>(
    () => [
      {
        key: "code",
        header: "Mã Lead",
        render: (row) => <span className="mono">{row.lead_code}</span>,
      },
      {
        key: "title",
        header: "Cơ hội kinh doanh",
        render: (row) => (
          <div style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
            <Link to={`/internal/crm/leads/${row.id}`} style={{ fontWeight: 700 }}>
              {row.title}
            </Link>
            <div style={{ display: "flex", gap: "6px", flexWrap: "wrap", alignItems: "center" }}>
              <span className="mono" style={{ fontSize: "11px", color: "var(--mip-int-text-muted)" }}>
                Account #{row.account_id}
              </span>
              {row.has_duplicate_warning && <Badge variant="warning">Cảnh báo trùng</Badge>}
            </div>
          </div>
        ),
      },
      {
        key: "stage",
        header: "Giai đoạn",
        render: (row) => <CrmStageBadge stageCode={row.current_stage_code} />,
      },
      {
        key: "intelligence",
        header: "Ưu tiên & SLA",
        render: (row) => {
          const intel = row.lead_intelligence;
          if (!intel) return <span style={{ color: "var(--mip-int-text-muted)" }}>—</span>;
          const variant =
            intel.priority_tier === "HIGH"
              ? "success"
              : intel.priority_tier === "MEDIUM"
                ? "info"
                : "neutral";
          return (
            <div
              style={{ display: "flex", flexDirection: "column", gap: "4px", alignItems: "flex-start" }}
              title={[...intel.priority_reasons, intel.sla_alert_message].filter(Boolean).join(" • ")}
            >
              <Badge variant={variant}>
                {intel.priority_label} ({intel.priority_score})
              </Badge>
              {intel.sla_overdue && (
                <Badge variant="danger">
                  Quá hạn SLA{intel.overdue_followup_count > 0 ? ` (${intel.overdue_followup_count})` : ""}
                </Badge>
              )}
            </div>
          );
        },
      },
      {
        key: "source",
        header: "Nguồn tiếp nhận",
        render: (row) => (
          <Badge variant="neutral">
            <span className="mono">{row.source_code ?? "N/A"}</span>
          </Badge>
        ),
      },
      {
        key: "mode",
        header: "Hình thức tạo",
        render: (row) => <CrmCreationModeBadge creationMode={row.creation_mode} />,
      },
      {
        key: "owner",
        header: "Người phụ trách",
        render: (row) =>
          row.lead_owner_name ? (
            <span>{row.lead_owner_name}</span>
          ) : (
            <Badge variant="warning">Chưa phân công</Badge>
          ),
      },
      {
        key: "value",
        header: "Giá trị ước tính",
        align: "right",
        render: (row) => (
          <span className="mono">
            {row.estimated_value !== null ? formatPipelineValue(row.estimated_value) : "—"}
          </span>
        ),
      },
      {
        key: "updated",
        header: "Cập nhật",
        align: "right",
        render: (row) => (
          <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {formatDateShort(row.updated_at ?? row.created_at)}
          </span>
        ),
      },
    ],
    []
  );

  if (!caps.canListLeads) {
    return (
      <AccessDeniedState
        moduleLabel="Khách hàng tiềm năng"
        roleCode={user?.role_code ?? null}
        backHref="/internal/crm"
        backLabel="Quay về CRM"
      />
    );
  }

  const stageOptions =
    stagesCatalog.length > 0
      ? stagesCatalog.map((s) => ({ code: s.code, label: s.display_name }))
      : CANONICAL_PIPELINE_STAGES.map((s) => ({ code: s.code, label: s.label }));

  const advancedActiveCount =
    (sourceCode ? 1 : 0) +
    (creationMode ? 1 : 0) +
    (ownerEmployeeId ? 1 : 0) +
    (unassignedOnly ? 1 : 0) +
    (duplicateFilter ? 1 : 0) +
    (sortBy !== "updated_at" || sortOrder !== "desc" ? 1 : 0);

  const hasAnyActiveFilter =
    Boolean(appliedSearch || stageCode) || advancedActiveCount > 0;

  const activeStageLabel =
    stageOptions.find((s) => s.code === stageCode)?.label ?? stageCode;
  const activeSourceLabel =
    sourcesCatalog.find((s) => s.code === sourceCode)?.display_name ?? sourceCode;
  const activeOwnerLabel =
    employees.find((e) => String(e.id) === ownerEmployeeId)?.full_name ?? ownerEmployeeId;

  return (
    <div className="stack-md">
      <PageHeader
        title="Khách hàng tiềm năng"
        subtitle="Theo dõi cơ hội kinh doanh, nguồn tiếp nhận, nhân sự phụ trách và tiến độ chuyển đổi qua 8 giai đoạn."
        actions={
          caps.canWriteLead ? (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => setCreateModalOpen(true)}
            >
              + Tạo Lead mới
            </button>
          ) : undefined
        }
      />

      <form onSubmit={handleApplySearch} className="ntx-filter-shell" aria-label="Bộ lọc danh sách CRM Leads">
        <div className="ntx-filter-primary-row">
          <div className="ntx-filter-search-wrap">
            <label htmlFor="lead-search" className="sr-only">
              Tìm kiếm tiêu đề hoặc mã Lead
            </label>
            <input
              id="lead-search"
              type="search"
              className="form-input mip-crm-input-compact"
              placeholder="Tìm tiêu đề, mã Lead..."
              maxLength={120}
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
            />
          </div>

          <div className="ntx-filter-inline-select">
            <label htmlFor="lead-stage" className="sr-only">
              Giai đoạn Pipeline
            </label>
            <select
              id="lead-stage"
              className="form-input mip-crm-select-compact"
              value={stageCode}
              onChange={(e) => {
                setStageCode(e.target.value);
                setPage(1);
              }}
            >
              <option value="">Tất cả giai đoạn</option>
              {stageOptions.map((st) => (
                <option key={st.code} value={st.code}>
                  {st.label}
                </option>
              ))}
            </select>
          </div>

          <button
            type="button"
            className={`btn btn-sm ${quickIntelFilter === "HIGH" ? "btn-primary" : "btn-secondary"}`}
            onClick={() => setQuickIntelFilter((prev) => (prev === "HIGH" ? "" : "HIGH"))}
          >
            Ưu tiên cao
          </button>

          <button
            type="button"
            className={`btn btn-sm ${quickIntelFilter === "SLA_OVERDUE" ? "btn-primary" : "btn-secondary"}`}
            onClick={() => setQuickIntelFilter((prev) => (prev === "SLA_OVERDUE" ? "" : "SLA_OVERDUE"))}
          >
            Quá hạn SLA
          </button>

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

        {hasAnyActiveFilter && (
          <div className="ntx-filter-chips-row" aria-label="Bộ lọc đang áp dụng">
            {appliedSearch && (
              <span className="ntx-filter-chip">
                Từ khóa: <strong>{appliedSearch}</strong>
                <button
                  type="button"
                  aria-label="Xóa từ khóa tìm kiếm"
                  onClick={() => {
                    setSearchInput("");
                    setAppliedSearch("");
                    setPage(1);
                  }}
                >
                  ✕
                </button>
              </span>
            )}
            {stageCode && (
              <span className="ntx-filter-chip">
                Giai đoạn: <strong>{activeStageLabel}</strong>
                <button type="button" aria-label="Bỏ lọc giai đoạn" onClick={() => { setStageCode(""); setPage(1); }}>
                  ✕
                </button>
              </span>
            )}
            {sourceCode && (
              <span className="ntx-filter-chip">
                Nguồn: <strong>{activeSourceLabel}</strong>
                <button type="button" aria-label="Bỏ lọc nguồn" onClick={() => { setSourceCode(""); setPage(1); }}>
                  ✕
                </button>
              </span>
            )}
            {creationMode && (
              <span className="ntx-filter-chip">
                Hình thức: <strong>{creationMode === "PUBLIC_FORM" ? "Biểu mẫu Website" : "Tạo nội bộ"}</strong>
                <button type="button" aria-label="Bỏ lọc hình thức tạo" onClick={() => { setCreationMode(""); setPage(1); }}>
                  ✕
                </button>
              </span>
            )}
            {ownerEmployeeId && (
              <span className="ntx-filter-chip">
                Phụ trách: <strong>{activeOwnerLabel}</strong>
                <button type="button" aria-label="Bỏ lọc người phụ trách" onClick={() => { setOwnerEmployeeId(""); setPage(1); }}>
                  ✕
                </button>
              </span>
            )}
            {unassignedOnly && (
              <span className="ntx-filter-chip">
                <strong>Chỉ chưa phân công</strong>
                <button type="button" aria-label="Bỏ lọc chưa phân công" onClick={() => { setUnassignedOnly(false); setPage(1); }}>
                  ✕
                </button>
              </span>
            )}
            {duplicateFilter && (
              <span className="ntx-filter-chip">
                Cảnh báo trùng: <strong>{duplicateFilter === "true" ? "Có" : "Không"}</strong>
                <button type="button" aria-label="Bỏ lọc cảnh báo trùng" onClick={() => { setDuplicateFilter(""); setPage(1); }}>
                  ✕
                </button>
              </span>
            )}
          </div>
        )}

        {showAdvancedFilters && (
          <div className="ntx-filter-advanced-grid">
            <FilterGroup label="Nguồn tiếp nhận" htmlFor="lead-source">
              <select
                id="lead-source"
                className="form-input mip-crm-select-compact"
                value={sourceCode}
                onChange={(e) => {
                  setSourceCode(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">Tất cả nguồn</option>
                {sourcesCatalog.map((src) => (
                  <option key={src.code} value={src.code}>
                    {src.display_name}
                  </option>
                ))}
              </select>
            </FilterGroup>

            <FilterGroup label="Hình thức tạo" htmlFor="lead-mode">
              <select
                id="lead-mode"
                className="form-input mip-crm-select-compact"
                value={creationMode}
                onChange={(e) => {
                  setCreationMode(e.target.value as LeadCreationMode | "");
                  setPage(1);
                }}
              >
                <option value="">Tất cả hình thức</option>
                {CANONICAL_CREATION_MODES.map((m) => (
                  <option key={m} value={m}>
                    {m === "PUBLIC_FORM" ? "Biểu mẫu Website" : m === "SALES_MANUAL" ? "Tạo nội bộ" : m}
                  </option>
                ))}
              </select>
            </FilterGroup>

            {caps.canFilterAllLeads && employees.length > 0 && (
              <FilterGroup label="Người phụ trách" htmlFor="lead-owner">
                <select
                  id="lead-owner"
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

            {caps.canFilterAllLeads && (
              <FilterGroup label="Trạng thái phân công" htmlFor="lead-unassigned">
                <select
                  id="lead-unassigned"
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

            <FilterGroup label="Cảnh báo trùng" htmlFor="lead-dup">
              <select
                id="lead-dup"
                className="form-input mip-crm-select-compact"
                value={duplicateFilter}
                onChange={(e) => {
                  setDuplicateFilter(e.target.value as "" | "true" | "false");
                  setPage(1);
                }}
              >
                <option value="">Tất cả</option>
                <option value="true">Có cảnh báo</option>
                <option value="false">Không cảnh báo</option>
              </select>
            </FilterGroup>

            <FilterGroup label="Sắp xếp theo" htmlFor="lead-sort-by">
              <select
                id="lead-sort-by"
                className="form-input mip-crm-select-compact"
                value={sortBy}
                onChange={(e) => {
                  setSortBy(e.target.value as LeadSortField);
                  setPage(1);
                }}
              >
                <option value="updated_at">Ngày cập nhật</option>
                <option value="created_at">Ngày tạo</option>
                <option value="estimated_value">Giá trị ước tính</option>
                <option value="current_stage_code">Giai đoạn</option>
                <option value="title">Tiêu đề</option>
                <option value="id">ID</option>
              </select>
            </FilterGroup>

            <FilterGroup label="Thứ tự" htmlFor="lead-sort-order">
              <select
                id="lead-sort-order"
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
            rows={
              quickIntelFilter === "HIGH"
                ? rows.filter((r) => r.lead_intelligence?.priority_tier === "HIGH")
                : quickIntelFilter === "SLA_OVERDUE"
                  ? rows.filter((r) => Boolean(r.lead_intelligence?.sla_overdue))
                  : rows
            }
            getRowKey={(row) => row.id}
            ariaLabel="Bảng danh sách CRM Leads"
            isLoading={isLoading}
            emptyTitle="Không tìm thấy Lead phù hợp"
            emptyDescription="Không có cơ hội nào trong phạm vi quyền của bạn khớp bộ lọc hiện tại."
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

      {caps.canWriteLead && (
        <LeadCreateModal
          isOpen={createModalOpen}
          sourcesCatalog={sourcesCatalog}
          canAssignOwner={caps.canAssignLead}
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

export default LeadsListPage;

