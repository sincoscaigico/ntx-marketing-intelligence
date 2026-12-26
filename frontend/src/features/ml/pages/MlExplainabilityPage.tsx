import React, { useEffect, useMemo, useState } from "react";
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
import { mlService } from "../../../services/mlService";
import { ApiClientError } from "../../../types/api";
import type { MlExplainabilityData, MlGlobalFeatureImportanceItem } from "../../../types/ml";
import {
  formatMlMetric,
  mapMlApiError,
  MlErrorBanner,
  type MlErrorInfo,
} from "../components/MlShared";
import { getMlCapabilities } from "../mlAccess";

const FEATURE_LABEL_VI: Readonly<Record<string, string>> = {
  retargeting: "Nhắm lại (Retargeting)",
  funnel: "Tầng phễu (Funnel)",
  spend: "Ngân sách tuần (Spend)",
  creative: "Cá nhân hóa (Creative)",
  audience: "Tệp đối tượng (Audience)",
  audience_size: "Quy mô tệp (Audience Size)",
  conversions_lag1: "Chuyển đổi tuần trước",
  roas_lag1: "ROAS tuần trước",
  ctr_lag1: "CTR tuần trước",
  spend_lag1: "Chi tiêu tuần trước",
  conversions_roll4_mean: "TB chuyển đổi 4 tuần",
  roas_roll4_mean: "TB ROAS 4 tuần",
};

function labelFeatureVi(raw: string): string {
  return FEATURE_LABEL_VI[raw.toLowerCase()] ?? raw;
}

const FeatureImportanceChart: React.FC<{
  readonly title: string;
  readonly rows: readonly MlGlobalFeatureImportanceItem[];
  readonly tone: "cobalt" | "teal";
}> = ({ title, rows, tone }) => {
  if (rows.length === 0) return null;
  const maxPct = rows.reduce(
    (acc, r) => Math.max(acc, r.permutation_relative_importance_pct, r.coefficient_relative_influence_pct),
    1
  );
  return (
    <div className="mip-an-chart-card">
      <div className="mip-an-chart-header">
        <div>
          <h3 className="mip-an-chart-title">{title}</h3>
          <p className="mip-an-chart-subtitle">
            So sánh tỷ trọng tầm quan trọng Permutation (%) giữa các yếu tố đầu vào
          </p>
        </div>
        <Badge variant="neutral">Top {rows.length} yếu tố</Badge>
      </div>
      <div className="mip-an-bar-list">
        {rows.map((row) => {
          const pct = Math.max(3, Math.round((row.permutation_relative_importance_pct / maxPct) * 100));
          return (
            <div key={row.input_feature} className="ntx-hbar-row">
              <div className="ntx-hbar-top">
                <span className="ntx-hbar-label">
                  <span className="mono" style={{ color: "var(--mip-int-text-muted)", marginRight: "6px" }}>
                    #{row.importance_rank}
                  </span>
                  {labelFeatureVi(row.input_feature)}
                </span>
                <span className="mono ntx-hbar-metric">
                  <strong>{row.permutation_relative_importance_pct.toFixed(1)}%</strong> · Hệ số{" "}
                  {row.coefficient_relative_influence_pct.toFixed(1)}%
                </span>
              </div>
              <div className="ntx-hbar-track" aria-hidden="true">
                <div
                  className={`ntx-hbar-fill ntx-hbar-fill-${tone}`}
                  style={{ width: `${pct}%` }}
                />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};

export const MlExplainabilityPage: React.FC = () => {
  const { user } = useAuth();
  const caps = useMemo(() => getMlCapabilities(user), [user]);

  const [data, setData] = useState<MlExplainabilityData | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [errorInfo, setErrorInfo] = useState<MlErrorInfo | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);

  useEffect(() => {
    if (!caps.canReadExplainability) {
      setIsLoading(false);
      return;
    }

    const controller = new AbortController();
    setIsLoading(true);
    setErrorInfo(null);

    mlService
      .getExplainability(controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setData(res);
        setIsLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;
        setData(null);
        setErrorInfo(mapMlApiError(err, "Không thể tải dữ liệu giải thích mô hình (/ml/explainability)."));
        setIsLoading(false);
      });

    return () => controller.abort();
  }, [caps.canReadExplainability, reloadNonce]);

  const importanceColumns = useMemo<readonly DataTableColumn<MlGlobalFeatureImportanceItem>[]>(
    () => [
      {
        key: "rank",
        header: "Hạng",
        render: (row) => <strong className="mono">#{row.importance_rank}</strong>,
      },
      {
        key: "feature",
        header: "Yếu tố đầu vào",
        render: (row) => (
          <div style={{ display: "flex", gap: "6px", alignItems: "center", flexWrap: "wrap" }}>
            <strong>{labelFeatureVi(row.input_feature)}</strong>
            <Badge variant="neutral">{row.feature_type}</Badge>
          </div>
        ),
      },
      {
        key: "coef_swing",
        header: "Biên độ hệ số Ridge",
        align: "right",
        render: (row) => <span className="mono">{formatMlMetric(row.coefficient_effect_swing, 4)}</span>,
      },
      {
        key: "coef_pct",
        header: "Tỷ trọng hệ số (%)",
        align: "right",
        render: (row) => <span className="mono">{row.coefficient_relative_influence_pct.toFixed(2)}%</span>,
      },
      {
        key: "perm_mse",
        header: "Mức tăng sai số (ΔMSE)",
        align: "right",
        render: (row) => <span className="mono">{formatMlMetric(row.permutation_mse_increase_mean, 4)}</span>,
      },
      {
        key: "perm_pct",
        header: "Tỷ trọng quan trọng (%)",
        align: "right",
        render: (row) => (
          <strong className="mono">{row.permutation_relative_importance_pct.toFixed(2)}%</strong>
        ),
      },
    ],
    []
  );

  if (!user || !caps.canReadExplainability) {
    return (
      <AccessDeniedState
        moduleLabel="Giải thích mô hình"
        roleCode={user?.role_code ?? null}
        backHref="/internal/ml"
        backLabel="Về Tổng quan dự báo"
      />
    );
  }

  return (
    <div className="stack-lg">
      <PageHeader
        title="Giải thích mô hình & Mức đóng góp đặc trưng"
        subtitle="Phân tích tầm quan trọng của các yếu tố nhắm mục tiêu, tầng phễu, định dạng sáng tạo và chỉ số độ bất định của mô hình dự báo đang kích hoạt."
        actions={
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setReloadNonce((n) => n + 1)}
          >
            Làm mới
          </button>
        }
      />

      {isLoading ? (
        <SkeletonBlock height="240px" />
      ) : errorInfo ? (
        <MlErrorBanner error={errorInfo} onRetry={() => setReloadNonce((n) => n + 1)} />
      ) : !data ? (
        <InlineFeedback
          variant="info"
          title="Chưa có dữ liệu"
          message="Chưa có dữ liệu giải thích mô hình từ máy chủ."
        />
      ) : (
        <>
          <section className="mip-dash-panel" aria-label="Bảng mức độ đóng góp đặc trưng">
            <Tabs
              ariaLabel="Nội dung giải thích mô hình và độ bất định"
              items={[
                {
                  id: "conversions",
                  label: "Đóng góp yếu tố — Chuyển đổi",
                  content: (
                    <div className="stack-md">
                      <FeatureImportanceChart
                        title="Biểu đồ tầm quan trọng yếu tố — Mô hình dự báo Chuyển đổi"
                        rows={data.targets.conversions.feature_importance_ranking ?? []}
                        tone="cobalt"
                      />
                      <DataTable
                        columns={importanceColumns}
                        rows={data.targets.conversions.feature_importance_ranking ?? []}
                        getRowKey={(r) => `conv-${r.input_feature}`}
                        ariaLabel="Xếp hạng tầm quan trọng biến cho mô hình Conversions"
                        emptyTitle="Chưa có dữ liệu"
                        emptyDescription="Không có bảng xếp hạng yếu tố cho Chuyển đổi."
                      />
                    </div>
                  ),
                },
                {
                  id: "roas",
                  label: "Đóng góp yếu tố — ROAS",
                  content: (
                    <div className="stack-md">
                      <FeatureImportanceChart
                        title="Biểu đồ tầm quan trọng yếu tố — Mô hình dự báo ROAS"
                        rows={data.targets.roas.feature_importance_ranking ?? []}
                        tone="teal"
                      />
                      <DataTable
                        columns={importanceColumns}
                        rows={data.targets.roas.feature_importance_ranking ?? []}
                        getRowKey={(r) => `roas-${r.input_feature}`}
                        ariaLabel="Xếp hạng tầm quan trọng biến cho mô hình ROAS"
                        emptyTitle="Chưa có dữ liệu"
                        emptyDescription="Không có bảng xếp hạng yếu tố cho ROAS."
                      />
                    </div>
                  ),
                },
                {
                  id: "ctr",
                  label: "Phân tích CTR",
                  content: data.targets.ctr ? (
                    <div className="stack-md">
                      <InlineFeedback
                        variant="info"
                        title="CTR được theo dõi bằng phân tích mô tả (không dùng mô hình dự báo)"
                        message={
                          data.targets.ctr.explanation ??
                          "Phiên bản mô hình v2.0.0 tập trung dự báo Chuyển đổi và ROAS; CTR được trình bày theo khác biệt quan sát thực tế."
                        }
                      />
                      {data.targets.ctr.observed_factorial_associations && (
                        <DataTable
                          columns={[
                            {
                              key: "factor",
                              header: "Yếu tố cấu hình",
                              render: (r) => <strong>{labelFeatureVi(r.factor)}</strong>,
                            },
                            {
                              key: "diff",
                              header: "Chênh lệch tối đa giữa các mức (% CTR)",
                              align: "right",
                              render: (r) => (
                                <span className="mono">
                                  {r.max_between_level_difference_pct.toFixed(4)}%
                                </span>
                              ),
                            },
                          ]}
                          rows={data.targets.ctr.observed_factorial_associations}
                          getRowKey={(r) => r.factor}
                          ariaLabel="Tương quan mô tả giai thừa của CTR trên tập huấn luyện"
                          emptyTitle="Không có dữ liệu"
                          emptyDescription="Không có bảng chênh lệch mô tả CTR."
                        />
                      )}
                    </div>
                  ) : (
                    <InlineFeedback
                      variant="info"
                      title="Chưa có dữ liệu"
                      message="Không có dữ liệu CTR từ máy chủ."
                    />
                  ),
                },
                {
                  id: "safety",
                  label: "Nguyên tắc diễn giải & Độ bất định",
                  content: (
                    <div className="stack-md">
                      {data.split_conformal_prediction_assessment?.runtime_interval_decision && (
                        <InlineFeedback
                          variant="warning"
                          title={
                            data.split_conformal_prediction_assessment.runtime_interval_decision
                              .uncertainty_interval_provided
                              ? "Khoảng dự báo độ bất định: Đang bật"
                              : "Khoảng dự báo độ bất định: Tắt tại runtime (Chỉ hiển thị ước lượng điểm)"
                          }
                          message={
                            data.split_conformal_prediction_assessment.runtime_interval_decision
                              .rationale
                          }
                        />
                      )}

                      {data.interpretation_safety_taxonomy && (
                        <div className="mip-dash-grid-2">
                          <div className="mip-crm-message-box">
                            <div className="mip-crm-form-label">
                              Cách diễn giải cần tránh (Không suy diễn nhân quả)
                            </div>
                            <ul className="mip-ml-list">
                              {(
                                data.interpretation_safety_taxonomy
                                  .prohibited_causal_interpretations ?? []
                              ).map((item, idx) => (
                                <li key={idx}>{item}</li>
                              ))}
                            </ul>
                          </div>
                          <div className="mip-crm-message-box">
                            <div className="mip-crm-form-label">
                              Cách diễn giải chuẩn (Theo tương quan quan sát)
                            </div>
                            <ul className="mip-ml-list">
                              {(
                                data.interpretation_safety_taxonomy
                                  .approved_observational_interpretations ?? []
                              ).map((item, idx) => (
                                <li key={idx}>{item}</li>
                              ))}
                            </ul>
                          </div>
                        </div>
                      )}
                    </div>
                  ),
                },
              ]}
            />
          </section>
        </>
      )}
    </div>
  );
};

export default MlExplainabilityPage;

