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
import { formatDateTimeShort, formatPipelineValue } from "../../../services/dashboardService";
import { ApiClientError } from "../../../types/api";
import type {
  CrmConsultationRequestSummary,
  CrmLeadAssignmentSummary,
  CrmLeadDetail,
  CrmStatusHistoryItem,
} from "../../../types/crm";
import {
  CrmCreationModeBadge,
  CrmErrorBanner,
  CrmStageBadge,
} from "../components/CrmShared";
import {
  LeadAssignModal,
  LeadCustomerNeedPanel,
  LeadInteractionsPanel,
  LeadStageTransitionModal,
} from "../components/LeadWorkflowPanels";
import { LeadEditModal } from "../components/CrmEntityModals";
import { getAvailableStageTransitions, getCrmWorkflowCapabilities } from "../crmAccess";

export const LeadDetailPage: React.FC = () => {
  const { leadId } = useParams();
  const { user } = useAuth();
  const caps = useMemo(() => getCrmWorkflowCapabilities(user), [user]);

  const numericId = Number(leadId);
  const isValidId = Number.isInteger(numericId) && numericId > 0;

  const [lead, setLead] = useState<CrmLeadDetail | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [reloadNonce, setReloadNonce] = useState(0);
  const [errorState, setErrorState] = useState<{
    status: "forbidden" | "not_found" | "validation" | "rate_limited" | "error";
    message: string;
    requestId: string | null;
  } | null>(null);

  const [histories, setHistories] = useState<readonly CrmStatusHistoryItem[]>([]);
  const [historiesLoading, setHistoriesLoading] = useState(false);

  const [consultations, setConsultations] = useState<readonly CrmConsultationRequestSummary[]>([]);
  const [consultationsLoading, setConsultationsLoading] = useState(false);

  const [assignModalOpen, setAssignModalOpen] = useState(false);
  const [stageModalOpen, setStageModalOpen] = useState(false);
  const [editModalOpen, setEditModalOpen] = useState(false);

  useEffect(() => {
    if (!caps.canViewLeadDetail || !isValidId) {
      setIsLoading(false);
      return;
    }

    const controller = new AbortController();
    setIsLoading(true);
    setErrorState(null);

    crmService
      .getLeadDetail(numericId, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return;
        setLead(data);
        setIsLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;
        setLead(null);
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
            message: "Không thể tải chi tiết Lead.",
            requestId: null,
          });
        }
        setIsLoading(false);
      });

    return () => controller.abort();
  }, [caps.canViewLeadDetail, isValidId, numericId, reloadNonce]);

  useEffect(() => {
    if (!lead) return;
    const controller = new AbortController();

    setHistoriesLoading(true);
    crmService
      .listLeadStatusHistories(lead.id, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setHistories(res.data ?? []);
        setHistoriesLoading(false);
      })
      .catch(() => {
        if (controller.signal.aborted) return;
        setHistories([]);
        setHistoriesLoading(false);
      });

    setConsultationsLoading(true);
    crmService
      .listConsultationRequestsByEntity({ leadId: lead.id }, controller.signal)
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
  }, [lead]);

  const availableTransitions = useMemo(() => {
    if (!lead) return [];
    return getAvailableStageTransitions(
      lead.current_stage_code,
      caps,
      Boolean(lead.customer_need)
    );
  }, [lead, caps]);

  const historyColumns = useMemo<readonly DataTableColumn<CrmStatusHistoryItem>[]>(
    () => [
      {
        key: "time",
        header: "Thời điểm",
        render: (row) => (
          <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {formatDateTimeShort(row.changed_at)}
          </span>
        ),
      },
      {
        key: "transition",
        header: "Chuyển đổi giai đoạn",
        render: (row) => (
          <div style={{ display: "flex", alignItems: "center", gap: "6px", flexWrap: "wrap" }}>
            <span className="mono">{row.from_stage_code ?? "INITIAL"}</span>
            <span aria-hidden="true">→</span>
            <CrmStageBadge stageCode={row.to_stage_code} />
            {row.is_reopen && <Badge variant="warning">REOPEN</Badge>}
          </div>
        ),
      },
      {
        key: "note",
        header: "Ghi chú",
        render: (row) => row.change_note ?? "—",
      },
    ],
    []
  );

  const assignmentColumns = useMemo<readonly DataTableColumn<CrmLeadAssignmentSummary>[]>(
    () => [
      {
        key: "assigned_at",
        header: "Thời điểm phân công",
        render: (row) => (
          <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {formatDateTimeShort(row.assigned_at)}
          </span>
        ),
      },
      {
        key: "change",
        header: "Phụ trách cơ hội",
        render: (row) => (
          <span className="mono" style={{ fontSize: "var(--text-xs)" }}>
            {row.previous_owner_employee_id ? `Nhân viên #${row.previous_owner_employee_id}` : "Chưa phân công"} →{" "}
            <strong>Nhân viên #{row.new_owner_employee_id}</strong>
          </span>
        ),
      },
      {
        key: "reason",
        header: "Lý do phân công",
        render: (row) => row.assignment_reason,
      },
      {
        key: "status",
        header: "Trạng thái",
        align: "right",
        render: (row) =>
          row.is_active ? (
            <Badge variant="success">Đang hiệu lực</Badge>
          ) : (
            <Badge variant="neutral">Lịch sử</Badge>
          ),
      },
    ],
    []
  );

  const consultationColumns = useMemo<readonly DataTableColumn<CrmConsultationRequestSummary>[]>(
    () => [
      {
        key: "code",
        header: "Mã yêu cầu tư vấn",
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

  if (!caps.canViewLeadDetail) {
    return (
      <AccessDeniedState
        moduleLabel="CRM Lead Detail"
        roleCode={user?.role_code ?? null}
        backHref="/internal/crm/leads"
        backLabel="Về danh sách Leads"
      />
    );
  }

  if (!isValidId) {
    return (
      <CrmErrorBanner
        status="not_found"
        message="Mã định danh Lead trong đường dẫn không hợp lệ."
        requestId={null}
        backHref="/internal/crm/leads"
        backLabel="Về danh sách Leads"
      />
    );
  }

  if (isLoading) {
    return (
      <div className="stack-md" role="status" aria-busy="true">
        <SkeletonBlock height="48px" width="50%" />
        <SkeletonBlock height="220px" />
      </div>
    );
  }

  if (errorState || !lead) {
    return (
      <CrmErrorBanner
        status={errorState?.status ?? "error"}
        message={errorState?.message ?? "Không thể tải chi tiết Lead."}
        requestId={errorState?.requestId ?? null}
        onRetry={() => setReloadNonce((n) => n + 1)}
        backHref="/internal/crm/leads"
        backLabel="Về danh sách Leads"
      />
    );
  }

  const refreshAll = () => setReloadNonce((n) => n + 1);

  return (
    <div className="stack-lg">
      <PageHeader
        title={lead.title}
        subtitle={`Mã cơ hội: ${lead.lead_code} · ${
          caps.isReadOnlyOversight
            ? "Chế độ giám sát hồ sơ."
            : "Quản lý tiến độ chăm sóc và chuyển đổi khách hàng tiềm năng."
        }`}
        badge={
          <div style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap" }}>
            <CrmStageBadge stageCode={lead.current_stage_code} />
            <CrmCreationModeBadge creationMode={lead.creation_mode} />
            {lead.has_duplicate_warning && <Badge variant="warning">Cảnh báo trùng lặp</Badge>}
            {caps.isReadOnlyOversight && <Badge variant="info">Chế độ giám sát</Badge>}
          </div>
        }
        actions={
          <div style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap" }}>
            {caps.canWriteLead && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setEditModalOpen(true)}
              >
                Chỉnh sửa
              </button>
            )}
            {caps.canAssignLead && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setAssignModalOpen(true)}
              >
                {lead.lead_owner_employee_id ? "Phân công lại" : "Phân công phụ trách"}
              </button>
            )}
            {caps.canTransitionAnyStage && availableTransitions.length > 0 && (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => setStageModalOpen(true)}
              >
                Chuyển giai đoạn
              </button>
            )}
            <Link to="/internal/crm/leads" className="btn btn-secondary btn-sm">
              ← Khách hàng tiềm năng
            </Link>
          </div>
        }
      />

      {lead.has_duplicate_warning && lead.duplicate_warning_notes && (
        <InlineFeedback
          variant="warning"
          title="Lưu ý kiểm tra trùng lặp"
          message={lead.duplicate_warning_notes}
        />
      )}

      {lead.lead_intelligence && (
        <section className="mip-dash-panel" aria-label="Đánh giá ưu tiên và SLA chăm sóc">
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              gap: "var(--space-3)",
              flexWrap: "wrap",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: "var(--space-2)", flexWrap: "wrap" }}>
              <strong style={{ fontSize: "var(--text-sm)" }}>Ưu tiên & SLA:</strong>
              <Badge
                variant={
                  lead.lead_intelligence.priority_tier === "HIGH"
                    ? "success"
                    : lead.lead_intelligence.priority_tier === "MEDIUM"
                      ? "info"
                      : "neutral"
                }
              >
                {lead.lead_intelligence.priority_label} ({lead.lead_intelligence.priority_score} điểm)
              </Badge>
              {lead.lead_intelligence.sla_overdue && (
                <Badge variant="danger">
                  Quá hạn SLA
                  {lead.lead_intelligence.overdue_followup_count > 0
                    ? ` (${lead.lead_intelligence.overdue_followup_count} lịch chăm sóc)`
                    : ""}
                </Badge>
              )}
            </div>
            <span className="mono" style={{ fontSize: "var(--text-xs)", color: "var(--mip-int-text-muted)" }}>
              Cập nhật cách đây {lead.lead_intelligence.days_since_update} ngày
            </span>
          </div>
          {lead.lead_intelligence.priority_reasons.length > 0 && (
            <div
              style={{
                display: "flex",
                gap: "8px",
                flexWrap: "wrap",
                marginTop: "var(--space-2)",
                fontSize: "var(--text-xs)",
                color: "var(--mip-int-text-secondary)",
              }}
            >
              {lead.lead_intelligence.priority_reasons.map((reason, idx) => (
                <span key={idx} className="ntx-filter-chip">
                  {reason}
                </span>
              ))}
            </div>
          )}
          {lead.lead_intelligence.sla_alert_message && (
            <div style={{ marginTop: "var(--space-2)" }}>
              <InlineFeedback
                variant="warning"
                title="Cảnh báo tiến độ chăm sóc"
                message={lead.lead_intelligence.sla_alert_message}
              />
            </div>
          )}
        </section>
      )}

      <div className="mip-dash-grid-2">
        <section className="mip-dash-panel" aria-label="Tổng quan và quyền sở hữu cơ hội">
          <h2 className="mip-dash-panel-title">Phụ trách & Quan hệ hồ sơ</h2>
          <dl className="mip-crm-dl">
            <div>
              <dt>Người phụ trách cơ hội</dt>
              <dd>
                {lead.lead_owner_name ? (
                  <strong>{lead.lead_owner_name}</strong>
                ) : (
                  <Badge variant="warning">Chưa phân công</Badge>
                )}
              </dd>
            </div>
            <div>
              <dt>Doanh nghiệp liên kết</dt>
              <dd>
                {caps.canViewAccountDetail ? (
                  <Link to={`/internal/crm/accounts/${lead.account_id}`} className="mono">
                    Mở doanh nghiệp #{lead.account_id} →
                  </Link>
                ) : (
                  <span className="mono">Doanh nghiệp #{lead.account_id}</span>
                )}
              </dd>
            </div>
            <div>
              <dt>Mã liên hệ chính</dt>
              <dd className="mono">Liên hệ #{lead.primary_contact_id}</dd>
            </div>
            <div>
              <dt>Giá trị ước tính / Ngân sách gợi ý</dt>
              <dd>
                <span className="mono">
                  {lead.estimated_value !== null ? formatPipelineValue(lead.estimated_value) : "—"}
                </span>{" "}
                {lead.budget_range_hint ? `(${lead.budget_range_hint})` : ""}
              </dd>
            </div>
            {lead.lost_reason && (
              <div>
                <dt>Lý do thất bại</dt>
                <dd>{lead.lost_reason}</dd>
              </div>
            )}
          </dl>
        </section>

        <section className="mip-dash-panel" aria-label="Nguồn cơ hội và Thời gian">
          <h2 className="mip-dash-panel-title">Nguồn gốc & Kênh tiếp cận</h2>
          <dl className="mip-crm-dl">
            <div>
              <dt>Nguồn cơ hội</dt>
              <dd>
                <Badge variant="neutral">
                  <span className="mono">{lead.source_code ?? "N/A"}</span>
                </Badge>
                {lead.source_detail && (
                  <span style={{ marginLeft: "8px", fontSize: "var(--text-xs)" }}>
                    {lead.source_detail}
                  </span>
                )}
              </dd>
            </div>
            <div>
              <dt>Hình thức tạo</dt>
              <dd>
                <CrmCreationModeBadge creationMode={lead.creation_mode} />
              </dd>
            </div>
            {(lead.utm_source || lead.utm_medium || lead.utm_campaign) && (
              <div>
                <dt>Thông số chiến dịch (UTM)</dt>
                <dd className="mono" style={{ fontSize: "var(--text-xs)" }}>
                  {[lead.utm_source, lead.utm_medium, lead.utm_campaign].filter(Boolean).join(" / ")}
                </dd>
              </div>
            )}
            <div>
              <dt>Ngày tạo / Cập nhật</dt>
              <dd className="mono" style={{ fontSize: "var(--text-xs)" }}>
                {formatDateTimeShort(lead.created_at)} · {formatDateTimeShort(lead.updated_at)}
              </dd>
            </div>
            <div>
              <dt>Số lần mở lại (Reopened)</dt>
              <dd className="mono">{lead.reopened_count}</dd>
            </div>
          </dl>
        </section>
      </div>

      <section className="mip-dash-panel" aria-label="Chi tiết quy trình xử lý Lead">
        <Tabs
          ariaLabel="Thông tin và quy trình xử lý Lead"
          items={[
            {
              id: "history",
              label: `Lịch sử giai đoạn (${histories.length})`,
              content: (
                <DataTable
                  columns={historyColumns}
                  rows={histories}
                  getRowKey={(row) => row.id}
                  ariaLabel="Lịch sử chuyển giai đoạn của khách hàng tiềm năng"
                  isLoading={historiesLoading}
                  emptyTitle="Chưa có lịch sử chuyển đổi giai đoạn"
                  emptyDescription="Hồ sơ hiện chưa ghi nhận bước chuyển giai đoạn nào."
                />
              ),
            },
            {
              id: "interactions",
              label: "Trao đổi & Ghi chú",
              content: (
                <LeadInteractionsPanel
                  leadId={lead.id}
                  primaryContactId={lead.primary_contact_id}
                  canManageActivities={caps.canManageActivities}
                  reloadNonce={reloadNonce}
                />
              ),
            },
            {
              id: "need",
              label: "Nhu cầu dịch vụ",
              content: (
                <LeadCustomerNeedPanel
                  leadId={lead.id}
                  canManageActivities={caps.canManageActivities}
                  reloadNonce={reloadNonce}
                  onNeedSaved={refreshAll}
                />
              ),
            },
            {
              id: "assignments",
              label: `Lịch sử phân công (${lead.lead_assignments.length})`,
              content: (
                <DataTable
                  columns={assignmentColumns}
                  rows={lead.lead_assignments}
                  getRowKey={(row) => row.id}
                  ariaLabel="Lịch sử phân công phụ trách"
                  emptyTitle="Chưa có lịch sử phân công"
                  emptyDescription="Hồ sơ hiện chưa được phân công nhân sự phụ trách."
                />
              ),
            },
            {
              id: "consultations",
              label: `Yêu cầu tư vấn (${consultations.length})`,
              content: (
                <DataTable
                  columns={consultationColumns}
                  rows={consultations}
                  getRowKey={(row) => row.id}
                  ariaLabel="Yêu cầu tư vấn liên kết"
                  isLoading={consultationsLoading}
                  emptyTitle="Chưa có yêu cầu tư vấn liên kết"
                  emptyDescription="Không có yêu cầu tư vấn nào gắn với cơ hội kinh doanh này."
                />
              ),
            },
          ]}
        />
      </section>

      {caps.canAssignLead && (
        <LeadAssignModal
          isOpen={assignModalOpen}
          lead={lead}
          canLoadEmployees={caps.canLoadEmployeeDirectory}
          onClose={() => setAssignModalOpen(false)}
          onAssigned={refreshAll}
        />
      )}

      {caps.canTransitionAnyStage && (
        <LeadStageTransitionModal
          isOpen={stageModalOpen}
          lead={lead}
          caps={caps}
          hasCustomerNeed={Boolean(lead.customer_need)}
          onClose={() => setStageModalOpen(false)}
          onTransitioned={refreshAll}
        />
      )}

      {caps.canWriteLead && (
        <LeadEditModal
          isOpen={editModalOpen}
          lead={lead}
          onClose={() => setEditModalOpen(false)}
          onUpdated={refreshAll}
        />
      )}
    </div>
  );
};

export default LeadDetailPage;
