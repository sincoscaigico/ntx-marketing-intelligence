import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AccessDeniedState,
  ConfirmDialog,
  DataTable,
  Drawer,
  FilterBar,
  FilterGroup,
  InlineFeedback,
  Modal,
  SkeletonBlock,
  Tabs,
  useToast,
  type DataTableColumn,
} from "../../../components/internal";
import { Badge, PageHeader, type BadgeVariant } from "../../../components/ui/Primitives";
import { useAuth } from "../../../context/AuthContext";
import {
  analyticsService,
  DATASET_UPLOAD_LIMITS,
  validateDatasetImportInput,
} from "../../../services/analyticsService";
import {
  formatDateShort,
  formatDateTimeShort,
  formatInteger,
  formatPercent,
  formatRoas,
  formatUsd,
} from "../../../services/dashboardService";
import { ApiClientError } from "../../../types/api";
import type {
  DataQualityReportData,
  DatasetImportDetailData,
  DatasetImportRecord,
  DatasetSortField,
  KpiGovernanceDefinition,
  KpiGovernanceSpecData,
} from "../../../types/analytics";
import type { PaginationMeta } from "../../../types/dashboard";
import { getAnalyticsCapabilities } from "../analyticsAccess";
import {
  AnalyticsErrorBanner,
  AnalyticsMutationErrorBox,
  AnalyticsPaginationControls,
  formatAnalyticsMutationError,
  type AnalyticsErrorInfo,
  type AnalyticsMutationError,
} from "../components/AnalyticsShared";

const DEFAULT_PAGINATION: PaginationMeta = {
  page: 1,
  page_size: 20,
  total: 0,
  total_pages: 1,
};

function mapReadError(err: unknown, fallback: string): AnalyticsErrorInfo {
  if (err instanceof ApiClientError) {
    const status: AnalyticsErrorInfo["status"] =
      err.status === 403
        ? "forbidden"
        : err.status === 422
          ? "validation"
          : err.status === 429
            ? "rate_limited"
            : err.isNetworkError || err.status === 503
              ? "unavailable"
              : "error";
    return { status, message: err.message || fallback, requestId: err.requestId };
  }
  return { status: "error", message: fallback, requestId: null };
}

function qualityBadgeVariant(status: string): BadgeVariant {
  if (status === "PASS") return "success";
  if (status === "WARNING") return "warning";
  return "danger";
}

export const DatasetsPage: React.FC = () => {
  const { user } = useAuth();
  const { pushToast } = useToast();
  const caps = useMemo(() => getAnalyticsCapabilities(user), [user]);

  // Catalog state
  const [searchInput, setSearchInput] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [activeFilter, setActiveFilter] = useState<"" | "true" | "false">("");
  const [sortBy, setSortBy] = useState<DatasetSortField>("imported_at");
  const [sortOrder, setSortOrder] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [reloadNonce, setReloadNonce] = useState(0);

  const [rows, setRows] = useState<readonly DatasetImportRecord[]>([]);
  const [pagination, setPagination] = useState<PaginationMeta>(DEFAULT_PAGINATION);
  const [isLoading, setIsLoading] = useState(true);
  const [listError, setListError] = useState<AnalyticsErrorInfo | null>(null);

  // Detail Drawer state (`GET /api/v1/datasets/{id}`)
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<DatasetImportDetailData | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<AnalyticsErrorInfo | null>(null);

  // Data Quality & KPI Governance tabs
  const [quality, setQuality] = useState<DataQualityReportData | null>(null);
  const [qualityLoading, setQualityLoading] = useState(true);
  const [qualityError, setQualityError] = useState<AnalyticsErrorInfo | null>(null);

  const [governance, setGovernance] = useState<KpiGovernanceSpecData | null>(null);
  const [governanceLoading, setGovernanceLoading] = useState(true);
  const [governanceError, setGovernanceError] = useState<AnalyticsErrorInfo | null>(null);

  // CSV Import Modal state (`POST /api/v1/datasets/import`, strictly `analytics:dataset:import`)
  const [importOpen, setImportOpen] = useState(false);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [datasetName, setDatasetName] = useState("");
  const [datasetVersion, setDatasetVersion] = useState("");
  const [activateOnImport, setActivateOnImport] = useState(false);
  const [confirmImportOpen, setConfirmImportOpen] = useState(false);
  const [isImporting, setIsImporting] = useState(false);
  const [importError, setImportError] = useState<AnalyticsMutationError | null>(null);
  const importingRef = useRef(false);

  // 1. Load dataset catalog
  useEffect(() => {
    if (!caps.canReadDatasets) {
      setIsLoading(false);
      return;
    }

    const controller = new AbortController();
    setIsLoading(true);
    setListError(null);

    analyticsService
      .listDatasets(
        {
          is_active: activeFilter === "" ? undefined : activeFilter === "true",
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
        setListError(mapReadError(err, "Không thể tải danh mục Dataset."));
        setIsLoading(false);
      });

    return () => controller.abort();
  }, [caps.canReadDatasets, activeFilter, appliedSearch, page, pageSize, sortBy, sortOrder, reloadNonce]);

  // 2. Load dataset detail on Drawer open
  useEffect(() => {
    if (!caps.canReadDatasets || selectedId === null) {
      setDetail(null);
      setDetailError(null);
      setDetailLoading(false);
      return;
    }

    const controller = new AbortController();
    setDetailLoading(true);
    setDetailError(null);

    analyticsService
      .getDatasetDetail(selectedId, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setDetail(res);
        setDetailLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;
        setDetail(null);
        setDetailError(mapReadError(err, "Không thể tải chi tiết phiên bản Dataset."));
        setDetailLoading(false);
      });

    return () => controller.abort();
  }, [caps.canReadDatasets, selectedId]);

  // 3. Load Data Quality & KPI Governance
  useEffect(() => {
    if (!caps.canReadCampaignAnalytics) {
      setQualityLoading(false);
      setGovernanceLoading(false);
      return;
    }
    const controller = new AbortController();

    setQualityLoading(true);
    setQualityError(null);
    analyticsService
      .getDataQuality(controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setQuality(res);
        setQualityLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;
        setQuality(null);
        setQualityError(mapReadError(err, "Không thể tải báo cáo kiểm định chất lượng dữ liệu."));
        setQualityLoading(false);
      });

    setGovernanceLoading(true);
    setGovernanceError(null);
    analyticsService
      .getKpiGovernance(controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setGovernance(res);
        setGovernanceLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;
        setGovernance(null);
        setGovernanceError(mapReadError(err, "Không thể tải bảng quy chuẩn công thức KPI."));
        setGovernanceLoading(false);
      });

    return () => controller.abort();
  }, [caps.canReadCampaignAnalytics, reloadNonce]);

  const openImportModal = () => {
    setSelectedFile(null);
    setDatasetName("");
    setDatasetVersion("");
    setActivateOnImport(false);
    setImportError(null);
    setConfirmImportOpen(false);
    setImportOpen(true);
  };

  const handleRequestImportConfirm = (e: React.FormEvent) => {
    e.preventDefault();
    setImportError(null);
    const errMsg = validateDatasetImportInput({
      file: selectedFile,
      datasetName,
      datasetVersion,
    });
    if (errMsg) {
      setImportError({ message: errMsg, status: null, requestId: null, fieldErrors: [] });
      return;
    }
    setConfirmImportOpen(true);
  };

  const handleConfirmImport = async () => {
    if (importingRef.current || !selectedFile || !caps.canImportDataset) return;
    importingRef.current = true;
    setIsImporting(true);
    setImportError(null);
    try {
      const result = await analyticsService.importDatasetCsv({
        file: selectedFile,
        datasetName: datasetName.trim(),
        datasetVersion: datasetVersion.trim() || undefined,
        activate: activateOnImport,
      });
      setConfirmImportOpen(false);
      setImportOpen(false);
      setReloadNonce((n) => n + 1);
      pushToast({
        variant: "success",
        title: `Đã nhập Dataset ${result.dataset_version}`,
        message: `Đã xử lý ${formatInteger(result.rows_processed)} dòng tuần (${formatInteger(
          result.campaigns_imported
        )} cấu hình) — Trạng thái: ${result.active_dataset_state}.`,
      });
    } catch (err: unknown) {
      setConfirmImportOpen(false);
      setImportError(formatAnalyticsMutationError(err, "Không thể nhập tệp CSV Dataset."));
    } finally {
      importingRef.current = false;
      setIsImporting(false);
    }
  };

  const catalogColumns = useMemo<readonly DataTableColumn<DatasetImportRecord>[]>(
    () => [
      {
        key: "version",
        header: "Phiên bản & Tên Dataset",
        render: (row) => (
          <div style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
            <strong className="mono">{row.dataset_version}</strong>
            <span style={{ fontSize: "var(--text-xs)", color: "var(--mip-int-text-secondary)" }}>
              {row.dataset_name}
            </span>
          </div>
        ),
      },
      {
        key: "status",
        header: "Trạng thái Active",
        render: (row) =>
          row.is_active ? (
            <Badge variant="success">ACTIVE</Badge>
          ) : (
            <Badge variant="neutral">INACTIVE / STAGED</Badge>
          ),
      },
      {
        key: "granularity",
        header: "Cấu hình / Dòng tuần",
        align: "right",
        render: (row) => (
          <span className="mono">
            {formatInteger(row.campaign_count)} / {formatInteger(row.weekly_row_count)}
          </span>
        ),
      },
      {
        key: "period",
        header: "Kỳ quan sát",
        render: (row) => (
          <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {formatDateShort(row.period_start)} → {formatDateShort(row.period_end)}
          </span>
        ),
      },
      {
        key: "imported_at",
        header: "Thời điểm nhập",
        render: (row) => (
          <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {formatDateTimeShort(row.imported_at)}
          </span>
        ),
      },
      {
        key: "actions",
        header: "Metadata",
        align: "right",
        render: (row) => (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setSelectedId(row.id)}
          >
            Xem chi tiết
          </button>
        ),
      },
    ],
    []
  );

  const governanceRows = useMemo(() => {
    if (!governance) return [];
    return Object.entries(governance.definitions).map(([key, def]) => ({
      key,
      ...(def as KpiGovernanceDefinition),
    }));
  }, [governance]);

  const governanceColumns = useMemo<
    readonly DataTableColumn<KpiGovernanceDefinition & { readonly key: string }>[]
  >(
    () => [
      {
        key: "metric",
        header: "Chỉ số KPI",
        render: (row) => (
          <div style={{ display: "flex", gap: "6px", alignItems: "center", flexWrap: "wrap" }}>
            <strong className="mono">{row.key}</strong>
            {row.is_derived && <Badge variant="warning">Derived</Badge>}
          </div>
        ),
      },
      {
        key: "formula",
        header: "Công thức tính chuẩn",
        render: (row) => (
          <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
            <code className="mono">{row.formula}</code>
            {row.companion_weighted_formula && (
              <span style={{ fontSize: "11px", color: "var(--mip-int-text-muted)" }}>
                Đối chiếu: <code className="mono">{row.companion_weighted_formula}</code>
              </span>
            )}
          </div>
        ),
      },
      {
        key: "unit",
        header: "Đơn vị & Kiểu tổng hợp",
        render: (row) => (
          <div style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
            <span className="mono">{row.unit}</span>
            <span style={{ fontSize: "11px", color: "var(--mip-int-text-muted)" }}>
              {row.aggregation_type}
            </span>
          </div>
        ),
      },
      {
        key: "null_when",
        header: "Mẫu số bằng 0",
        render: (row) => <span className="mono">{row.null_when ?? "—"}</span>,
      },
      {
        key: "desc",
        header: "Giải thích / Giới hạn",
        render: (row) => row.description ?? row.limitation ?? "—",
      },
    ],
    []
  );

  if (!user || !caps.canReadDatasets) {
    return (
      <AccessDeniedState
        moduleLabel="Dữ liệu CSV"
        roleCode={user?.role_code ?? null}
        backHref="/internal/dashboard"
      />
    );
  }

  return (
    <div className="stack-lg">
      <PageHeader
        title="Quản lý Dữ liệu CSV & Kiểm định Chất lượng"
        subtitle="Tra cứu danh mục phiên bản dữ liệu chiến dịch, kiểm tra độ toàn vẹn lược đồ và tải lên tệp dữ liệu CSV mới."
        actions={
          caps.canImportDataset ? (
            <button type="button" className="btn btn-primary btn-sm" onClick={openImportModal}>
              + Tải lên tệp CSV mới
            </button>
          ) : undefined
        }
      />

      <section className="mip-dash-panel" aria-label="Phân hệ quản lý dữ liệu CSV">
        <Tabs
          ariaLabel="Nội dung quản lý dữ liệu CSV"
          items={[
            {
              id: "catalog",
              label: `Danh mục dữ liệu (${formatInteger(pagination.total)})`,
              content: (
                <div className="stack-md">
                  <FilterBar
                    ariaLabel="Lọc danh mục Dataset"
                    actions={
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={() => {
                          setSearchInput("");
                          setAppliedSearch("");
                          setActiveFilter("");
                          setSortBy("imported_at");
                          setSortOrder("desc");
                          setPage(1);
                        }}
                      >
                        Đặt lại bộ lọc
                      </button>
                    }
                  >
                    <FilterGroup label="Tìm theo tên hoặc phiên bản" htmlFor="mip-ds-search">
                      <div style={{ display: "flex", gap: "var(--space-2)" }}>
                        <input
                          id="mip-ds-search"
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
                          placeholder="Tên hoặc dataset_version..."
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

                    <FilterGroup label="Trạng thái Active" htmlFor="mip-ds-active">
                      <select
                        id="mip-ds-active"
                        className="form-input mip-crm-select-compact"
                        value={activeFilter}
                        onChange={(e) => {
                          setActiveFilter(e.target.value as "" | "true" | "false");
                          setPage(1);
                        }}
                      >
                        <option value="">Tất cả trạng thái</option>
                        <option value="true">Chỉ dataset đang ACTIVE</option>
                        <option value="false">Chỉ dataset INACTIVE / STAGED</option>
                      </select>
                    </FilterGroup>

                    <FilterGroup label="Sắp xếp" htmlFor="mip-ds-sort">
                      <select
                        id="mip-ds-sort"
                        className="form-input mip-crm-select-compact"
                        value={`${sortBy}:${sortOrder}`}
                        onChange={(e) => {
                          const [f, o] = e.target.value.split(":") as [DatasetSortField, "asc" | "desc"];
                          setSortBy(f);
                          setSortOrder(o);
                          setPage(1);
                        }}
                      >
                        <option value="imported_at:desc">Nhập gần đây nhất</option>
                        <option value="imported_at:asc">Nhập cũ nhất</option>
                        <option value="dataset_version:asc">Phiên bản (A → Z)</option>
                        <option value="weekly_row_count:desc">Số dòng tuần (giảm dần)</option>
                      </select>
                    </FilterGroup>
                  </FilterBar>

                  {listError ? (
                    <AnalyticsErrorBanner
                      error={listError}
                      onRetry={() => setReloadNonce((n) => n + 1)}
                    />
                  ) : (
                    <>
                      <DataTable
                        columns={catalogColumns}
                        rows={rows}
                        getRowKey={(row) => row.id}
                        ariaLabel="Danh mục phiên bản Dataset đã nhập"
                        isLoading={isLoading}
                        emptyTitle="Chưa có phiên bản Dataset nào"
                        emptyDescription="Không tìm thấy phiên bản dataset nào khớp với bộ lọc hiện tại."
                      />
                      <AnalyticsPaginationControls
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
              ),
            },
            {
              id: "quality",
              label: "Kiểm định chất lượng dữ liệu",
              content: qualityLoading ? (
                <SkeletonBlock height="180px" />
              ) : qualityError ? (
                <AnalyticsErrorBanner
                  error={qualityError}
                  onRetry={() => setReloadNonce((n) => n + 1)}
                />
              ) : !quality ? (
                <InlineFeedback
                  variant="info"
                  title="Chưa có báo cáo kiểm định"
                  message="Chưa có dữ liệu kiểm định chất lượng."
                />
              ) : (
                <div className="stack-md">
                  <div className="mip-crm-section-toolbar">
                    <div style={{ display: "flex", gap: "var(--space-2)", alignItems: "center", flexWrap: "wrap" }}>
                      <strong>Trạng thái kiểm định:</strong>
                      <Badge variant={qualityBadgeVariant(quality.status)}>{quality.status}</Badge>
                      <span className="mono" style={{ fontSize: "var(--text-xs)", color: "var(--mip-int-text-muted)" }}>
                        Kiểm tra lúc: {formatDateTimeShort(quality.checked_at)}
                      </span>
                    </div>
                    <Badge variant="neutral">{quality.issues_count} cảnh báo</Badge>
                  </div>

                  <dl className="mip-crm-dl">
                    <div>
                      <dt>Cấu hình chiến dịch / Bản ghi tuần</dt>
                      <dd className="mono">
                        {formatInteger(quality.database_metrics.campaign_count)} cấu hình /{" "}
                        {formatInteger(quality.database_metrics.weekly_row_count)} tuần
                      </dd>
                    </div>
                    <div>
                      <dt>Số tuần / cấu hình (Min – Max)</dt>
                      <dd className="mono">
                        {quality.database_metrics.weeks_per_campaign_min ?? "—"} –{" "}
                        {quality.database_metrics.weeks_per_campaign_max ?? "—"}
                      </dd>
                    </div>
                    <div>
                      <dt>Cặp (Campaign, Date) trùng lặp</dt>
                      <dd className="mono">
                        {formatInteger(quality.database_metrics.duplicate_campaign_date_pairs)}
                      </dd>
                    </div>
                    <div>
                      <dt>Dòng thiếu / NULL / KPI không hợp lệ</dt>
                      <dd className="mono">
                        {formatInteger(quality.database_metrics.missing_or_null_rows)} missing ·{" "}
                        {formatInteger(quality.database_metrics.invalid_kpi_value_rows)} invalid
                      </dd>
                    </div>
                    <div>
                      <dt>Độ nhất quán Derived Revenue</dt>
                      <dd className="mono">
                        {formatInteger(quality.database_metrics.derived_revenue_mismatch_rows)} sai lệch
                      </dd>
                    </div>
                    <div>
                      <dt>Liên kết Metadata & Passive ML Model</dt>
                      <dd>
                        Metadata:{" "}
                        <strong>
                          {quality.lineage_consistency.import_metadata_consistent ? "Khớp" : "Lệch"}
                        </strong>{" "}
                        · Model:{" "}
                        <span className="mono">
                          {quality.lineage_consistency.active_model_run_version ?? "N/A"}
                        </span>
                      </dd>
                    </div>
                  </dl>

                  {quality.issues.length > 0 && (
                    <div className="stack-xs">
                      {quality.issues.map((issue, idx) => (
                        <InlineFeedback
                          key={`${issue.code}-${idx}`}
                          variant={issue.severity === "ERROR" ? "error" : "warning"}
                          title={`${issue.severity} — ${issue.code}`}
                          message={issue.message}
                        />
                      ))}
                    </div>
                  )}
                </div>
              ),
            },
            {
              id: "governance",
              label: "Chuẩn Công thức KPI (Governance)",
              content: governanceLoading ? (
                <SkeletonBlock height="180px" />
              ) : governanceError ? (
                <AnalyticsErrorBanner
                  error={governanceError}
                  onRetry={() => setReloadNonce((n) => n + 1)}
                />
              ) : !governance ? (
                <InlineFeedback
                  variant="info"
                  title="Chưa có đặc tả KPI Governance"
                  message="Chưa có đặc tả công thức chỉ số."
                />
              ) : (
                <div className="stack-md">
                  <InlineFeedback
                    variant="info"
                    title={`Quy chuẩn chỉ số KPI v${governance.kpi_governance_version}`}
                    message={governance.anti_double_counting_policy}
                  />
                  <DataTable
                    columns={governanceColumns}
                    rows={governanceRows}
                    getRowKey={(row) => row.key}
                    ariaLabel="Bảng quy chuẩn định nghĩa công thức KPI chính thức"
                    emptyTitle="Không có định nghĩa KPI"
                    emptyDescription="Danh mục định nghĩa KPI hiện đang trống."
                  />
                </div>
              ),
            },
          ]}
        />
      </section>

      {/* Dataset Detail Drawer (`GET /api/v1/datasets/{id}`) */}
      <Drawer
        isOpen={selectedId !== null}
        title={detail ? `${detail.dataset_version} — ${detail.dataset_name}` : "Chi tiết phiên bản Dataset"}
        description="Thông tin nguồn gốc và chỉ số tổng hợp của bộ dữ liệu (không hiển thị đường dẫn nội bộ máy chủ)."
        size="md"
        onClose={() => setSelectedId(null)}
        footer={
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => setSelectedId(null)}>
            Đóng
          </button>
        }
      >
        {detailLoading ? (
          <SkeletonBlock height="200px" />
        ) : detailError ? (
          <AnalyticsErrorBanner error={detailError} />
        ) : detail ? (
          <div className="stack-md">
            <div style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap" }}>
              {detail.is_active ? (
                <Badge variant="success">ACTIVE DATASET</Badge>
              ) : (
                <Badge variant="neutral">INACTIVE / STAGED</Badge>
              )}
              <Badge variant="info">{detail.validation_status}</Badge>
              <Badge variant="neutral">Campaign × Week</Badge>
            </div>

            <dl className="mip-crm-dl">
              <div>
                <dt>Tên tệp nguồn (đã chuẩn hóa)</dt>
                <dd className="mono">{detail.source_filename}</dd>
              </div>
              <div>
                <dt>Mã kiểm tra toàn vẹn</dt>
                <dd className="mono" style={{ fontSize: "11px" }}>
                  {detail.source_sha256}
                </dd>
              </div>
              <div>
                <dt>Cấu hình / Số dòng tuần</dt>
                <dd className="mono">
                  {formatInteger(detail.related_campaigns_count)} configs /{" "}
                  {formatInteger(detail.weekly_row_count)} weekly rows
                </dd>
              </div>
              <div>
                <dt>Kỳ quan sát</dt>
                <dd className="mono">
                  {formatDateShort(detail.period_start)} → {formatDateShort(detail.period_end)}
                </dd>
              </div>
              <div>
                <dt>Mô hình dự báo liên kết</dt>
                <dd className="mono">{detail.active_runtime_model_version ?? "Chưa ghi nhận"}</dd>
              </div>
              <div>
                <dt>Thời điểm nhập</dt>
                <dd className="mono">{formatDateTimeShort(detail.imported_at)}</dd>
              </div>
            </dl>

            <div className="mip-crm-message-box">
              <div className="mip-crm-form-label">Tổng hợp chỉ số của phiên bản dữ liệu</div>
              <dl className="mip-crm-dl">
                <div>
                  <dt>Tổng chi tiêu</dt>
                  <dd className="mono">{formatUsd(detail.kpi_summary.total_spend)}</dd>
                </div>
                <div>
                  <dt>Tổng chuyển đổi</dt>
                  <dd className="mono">{formatInteger(detail.kpi_summary.total_conversions)}</dd>
                </div>
                <div>
                  <dt>Doanh thu ước tính</dt>
                  <dd className="mono">{formatUsd(detail.kpi_summary.derived_revenue)}</dd>
                </div>
                <div>
                  <dt>ROAS tổng hợp</dt>
                  <dd className="mono">
                    {detail.kpi_summary.blended_roas !== null
                      ? formatRoas(detail.kpi_summary.blended_roas)
                      : "N/A"}
                  </dd>
                </div>
                <div>
                  <dt>CPA trung bình</dt>
                  <dd className="mono">
                    {detail.kpi_summary.blended_cpa !== null
                      ? formatUsd(detail.kpi_summary.blended_cpa)
                      : "N/A"}
                  </dd>
                </div>
                <div>
                  <dt>CTR trung bình tuần</dt>
                  <dd className="mono">
                    {detail.kpi_summary.average_weekly_ctr !== null
                      ? formatPercent(detail.kpi_summary.average_weekly_ctr, true)
                      : "N/A"}
                  </dd>
                </div>
              </dl>
            </div>
          </div>
        ) : null}
      </Drawer>

      {/* Validated CSV Import Modal (`POST /api/v1/datasets/import`, strictly `analytics:dataset:import`) */}
      {caps.canImportDataset && (
        <>
          <Modal
            isOpen={importOpen}
            title="Nhập phiên bản Dataset Chiến dịch CSV mới"
            description="Tệp CSV (UTF-8, tối đa 10 MB, 11 cột chiến dịch chuẩn) sẽ được hệ thống tự động kiểm tra định dạng. Không tự động huấn luyện lại mô hình dự báo."
            size="md"
            closeOnBackdrop={!isImporting}
            closeOnEscape={!isImporting}
            onClose={() => setImportOpen(false)}
          >
            <form className="stack-md" onSubmit={handleRequestImportConfirm}>
              <InlineFeedback
                variant="info"
                title="11 cột bắt buộc cấp độ Chiến dịch × Tuần"
                message={DATASET_UPLOAD_LIMITS.requiredColumns.join(", ")}
              />

              <AnalyticsMutationErrorBox error={importError} />

              <div className="mip-crm-form-field">
                <label htmlFor="mip-ds-file" className="mip-crm-form-label">
                  Tệp CSV chiến dịch (.csv, ≤ 10 MB) <span aria-hidden="true">*</span>
                </label>
                <input
                  id="mip-ds-file"
                  type="file"
                  accept=".csv,text/csv"
                  className="form-input"
                  disabled={isImporting}
                  onChange={(e) => setSelectedFile(e.target.files?.[0] ?? null)}
                  required
                />
                {selectedFile && (
                  <span className="mip-crm-form-hint mono">
                    Đã chọn: {selectedFile.name} ({formatInteger(selectedFile.size)} bytes)
                  </span>
                )}
              </div>

              <div className="mip-crm-form-field">
                <label htmlFor="mip-ds-name" className="mip-crm-form-label">
                  Tên hiển thị Dataset (dataset_name) <span aria-hidden="true">*</span>
                </label>
                <input
                  id="mip-ds-name"
                  type="text"
                  minLength={2}
                  maxLength={120}
                  className="form-input"
                  value={datasetName}
                  onChange={(e) => setDatasetName(e.target.value)}
                  disabled={isImporting}
                  placeholder="Ví dụ: Campaign Weekly Metrics 2025 Q4"
                  required
                />
              </div>

              <div className="mip-crm-form-field">
                <label htmlFor="mip-ds-ver" className="mip-crm-form-label">
                  Mã phiên bản (tùy chọn — để trống để hệ thống tự sinh)
                </label>
                <input
                  id="mip-ds-ver"
                  type="text"
                  maxLength={40}
                  className="form-input mono"
                  value={datasetVersion}
                  onChange={(e) => setDatasetVersion(e.target.value)}
                  disabled={isImporting}
                  placeholder="Ví dụ: ds-2025-q4-v1"
                />
              </div>

              <label htmlFor="dataset-import-activate" className="mip-crm-checkbox-inline">
                <input
                  id="dataset-import-activate"
                  name="activate_on_import"
                  type="checkbox"
                  checked={activateOnImport}
                  onChange={(e) => setActivateOnImport(e.target.checked)}
                  disabled={isImporting}
                />
                <span>
                  Kích hoạt ngay sau khi kiểm định đạt (<code>activate=true</code> — mặc định giữ{" "}
                  <code>INACTIVE_STAGED</code>)
                </span>
              </label>

              {activateOnImport && (
                <InlineFeedback
                  variant="warning"
                  title="Cảnh báo chuyển đổi Active Dataset"
                  message="Nếu kiểm định đạt và lưu thành công, dataset mới sẽ thay thế dataset đang active cho các truy vấn Analytics (mô hình ML runtime hiện hành KHÔNG bị tự động huấn luyện lại)."
                />
              )}

              <div className="mip-crm-form-actions">
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => setImportOpen(false)}
                  disabled={isImporting}
                >
                  Hủy
                </button>
                <button
                  type="submit"
                  className="btn btn-primary btn-sm"
                  disabled={isImporting}
                >
                  Tiếp tục xác nhận nhập CSV
                </button>
              </div>
            </form>
          </Modal>

          <ConfirmDialog
            isOpen={confirmImportOpen}
            title="Xác nhận tải lên và kiểm định Dataset CSV"
            description={`Gửi tệp "${selectedFile?.name ?? ""}" (${datasetName.trim()}) lên POST /api/v1/datasets/import ở chế độ ${
              activateOnImport ? "ACTIVE ngay sau kiểm định" : "INACTIVE_STAGED (an toàn)"
            }?`}
            confirmLabel="Xác nhận nhập Dataset"
            tone={activateOnImport ? "danger" : "default"}
            isConfirming={isImporting}
            onConfirm={() => {
              void handleConfirmImport();
            }}
            onCancel={() => setConfirmImportOpen(false)}
          />
        </>
      )}
    </div>
  );
};

export default DatasetsPage;
