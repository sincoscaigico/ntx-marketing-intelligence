import React, { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  AccessDeniedState,
  InlineFeedback,
  SkeletonBlock,
} from "../../components/internal";
import { Badge, PageHeader } from "../../components/ui/Primitives";
import { useAuth } from "../../context/AuthContext";
import { decisionSupportService } from "../../services/decisionSupportService";
import { ApiClientError } from "../../types/api";
import type {
  MarketingRecommendationsResponse,
  RecommendationItem,
} from "../../types/decisionSupport";
import {
  DecisionStatusBadge,
  DecisionSupportErrorBanner,
  EvidenceClassBadge,
  mapDecisionSupportError,
  type DecisionSupportErrorInfo,
} from "./components/DecisionSupportShared";
import { getDecisionSupportCapabilities } from "./decisionSupportAccess";

function priorityBadgeVariant(priority: string): "danger" | "warning" | "info" | "neutral" {
  const upper = priority.toUpperCase();
  if (upper === "HIGH") return "warning";
  if (upper === "CRITICAL") return "danger";
  if (upper === "MEDIUM") return "info";
  return "neutral";
}

function priorityCardTone(priority: string): string {
  const upper = priority.toUpperCase();
  if (upper === "CRITICAL") return "ntx-rec-card-critical";
  if (upper === "HIGH") return "ntx-rec-card-high";
  if (upper === "MEDIUM") return "ntx-rec-card-medium";
  return "ntx-rec-card-low";
}

const KPI_KEY_VI: Readonly<Record<string, string>> = {
  primary_kpi: "Chỉ tiêu chính",
  portfolio_blended_roas: "ROAS toàn danh mục",
  observed_weekly_spend_range_usd: "Dải chi tiêu tuần (USD)",
  within_campaign_mean_r: "Tương quan nội chiến dịch",
  dynamic_retargeting_roas: "ROAS Nhắm lại động",
  standard_retargeting_roas: "ROAS Nhắm lại chuẩn",
  roas_difference: "Chênh lệch ROAS",
  best_cluster_roas: "ROAS cụm tối ưu",
  holdout_r2_roas: "R² kiểm định ROAS",
  holdout_r2_conversions: "R² kiểm định Chuyển đổi",
};

function labelSupportingKpiKey(raw: string): string {
  const normalized = raw.toLowerCase().trim();
  if (KPI_KEY_VI[normalized]) return KPI_KEY_VI[normalized];
  return raw
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

const PRIORITY_VI: Readonly<Record<string, string>> = {
  CRITICAL: "Ưu tiên khẩn cấp",
  HIGH: "Ưu tiên cao",
  MEDIUM: "Ưu tiên trung bình",
  LOW: "Tham khảo",
};

const RecommendationCard: React.FC<{ readonly item: RecommendationItem }> = ({ item }) => {
  const upperPrio = item.priority.toUpperCase();
  return (
    <article
      className={`ntx-rec-card ${priorityCardTone(item.priority)}`}
      aria-label={item.title}
    >
      <div className="ntx-rec-head">
        <div style={{ minWidth: 0, flex: "1 1 320px" }}>
          <div className="ntx-rec-meta-row">
            <Badge variant={priorityBadgeVariant(item.priority)}>
              {PRIORITY_VI[upperPrio] ?? item.priority}
            </Badge>
            <span>{item.category}</span>
            {item.explicit_data_nature && (
              <EvidenceClassBadge nature={item.explicit_data_nature} />
            )}
          </div>
          <h3 className="ntx-rec-title">{item.title}</h3>
        </div>
        <Link to="/internal/decision-support/what-if" className="btn btn-secondary btn-sm">
          Mô phỏng thử →
        </Link>
      </div>

      <p className="mip-ds-body-text">{item.content}</p>

      {item.recommended_next_action && (
        <p className="mip-ds-note-text">
          <strong>Hành động đề xuất:</strong> {item.recommended_next_action}
        </p>
      )}

      {item.supporting_kpi_entries.length > 0 && (
        <div className="ntx-rec-kpi-chips" aria-label="Chỉ số dẫn chứng">
          {item.supporting_kpi_entries.slice(0, 6).map((entry) => (
            <span key={entry.key} className="ntx-rec-kpi-chip">
              <span>{labelSupportingKpiKey(entry.key)}:</span>
              <strong className="mono">{entry.value}</strong>
            </span>
          ))}
        </div>
      )}

      <details className="ntx-wb-advanced">
        <summary>
          Xem dẫn chứng chi tiết, phạm vi cấu hình &amp; giả định
          {item.observation_count ? ` (${item.observation_count} quan sát)` : ""}
        </summary>
        <div className="ntx-wb-advanced-body">
          {item.rationale && (
            <p className="mip-ds-note-text">
              <strong>Cơ sở phân tích:</strong> {item.rationale}
            </p>
          )}
          {item.applicable_scope && (
            <p className="mip-ds-note-text">
              <strong>Phạm vi áp dụng:</strong> {item.applicable_scope}
            </p>
          )}
          {item.related_campaign_configurations.length > 0 && (
            <div className="mip-ds-tag-list" aria-label="Mã cấu hình chiến dịch liên quan">
              {item.related_campaign_configurations.slice(0, 12).map((cid) => (
                <span key={cid} className="badge badge-neutral mono">
                  {cid}
                </span>
              ))}
              {item.related_campaign_configurations.length > 12 && (
                <span className="badge badge-neutral mono">
                  +{item.related_campaign_configurations.length - 12} cấu hình khác
                </span>
              )}
            </div>
          )}
          {item.business_assumptions.length > 0 && (
            <div className="stack-xs">
              <strong className="mip-ds-mini-label">Giả định kinh doanh:</strong>
              <ul className="mip-ml-list">
                {item.business_assumptions.map((a, idx) => (
                  <li key={idx}>{a}</li>
                ))}
              </ul>
            </div>
          )}
          {item.limitations_and_warnings.length > 0 && (
            <div className="stack-xs">
              <strong className="mip-ds-mini-label">Giới hạn cần lưu ý:</strong>
              <ul className="mip-ml-list">
                {item.limitations_and_warnings.map((w, idx) => (
                  <li key={idx}>{w}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </details>
    </article>
  );
};

export const DecisionSupportPage: React.FC = () => {
  const { user } = useAuth();
  const caps = useMemo(() => getDecisionSupportCapabilities(user), [user]);

  const [data, setData] = useState<MarketingRecommendationsResponse | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<DecisionSupportErrorInfo | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);

  useEffect(() => {
    if (!caps.canReadRecommendations) {
      setIsLoading(false);
      return;
    }

    const controller = new AbortController();
    setIsLoading(true);
    setError(null);

    decisionSupportService
      .getRecommendations(controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setData(res);
        setIsLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;
        setData(null);
        setError(mapDecisionSupportError(err, "Không thể tải danh sách khuyến nghị Marketing."));
        setIsLoading(false);
      });

    return () => controller.abort();
  }, [caps.canReadRecommendations, reloadNonce]);

  if (!caps.canReadRecommendations) {
    return (
      <AccessDeniedState
        moduleLabel="Hỗ trợ ra quyết định"
        roleCode={user?.role_code ?? null}
        backHref="/internal/dashboard"
        backLabel="Quay về Bảng điều khiển"
      />
    );
  }

  return (
    <div className="stack-md">
      <PageHeader
        title="Giới thiệu mô hình & Hướng dẫn sử dụng"
        subtitle="Tổng quan kiến trúc mô hình dự báo Ridge v2, nguyên tắc phân tách 3 nguồn số liệu và quy trình 4 bước ra quyết định phân bổ ngân sách."
        actions={
          caps.canRunWhatIf ? (
            <Link to="/internal/decision-support/what-if" className="btn btn-primary btn-sm">
              Bắt đầu mô phỏng kịch bản →
            </Link>
          ) : undefined
        }
      />

      {/* Live Model & Scope Strip */}
      {isLoading ? (
        <SkeletonBlock height="86px" />
      ) : (
        <div className="ntx-kpi-strip ntx-kpi-strip-4">
          <div className="ntx-kpi-cell">
            <span className="ntx-kpi-cell-label">Mô hình dự báo chính thức</span>
            <span className="ntx-kpi-cell-val" style={{ color: "#1d4ed8" }}>
              Ridge {data?.active_model_version ? `v${data.active_model_version}` : "v2.0.0"}
            </span>
            <span className="ntx-kpi-cell-sub">Dự báo độc lập Chuyển đổi &amp; ROAS</span>
          </div>
          <div className="ntx-kpi-cell">
            <span className="ntx-kpi-cell-label">Dữ liệu huấn luyện</span>
            <span className="ntx-kpi-cell-val">
              {data?.data_scope?.total_campaigns ?? 36} cấu hình ·{" "}
              {data?.data_scope?.total_observations ?? 1872} tuần
            </span>
            <span className="ntx-kpi-cell-sub">
              {data?.data_scope?.period_start && data?.data_scope?.period_end
                ? `${data.data_scope.period_start} → ${data.data_scope.period_end}`
                : "Chuỗi 52 tuần thực nghiệm"}
            </span>
          </div>
          <div className="ntx-kpi-cell">
            <span className="ntx-kpi-cell-label">Biên chi tiêu lịch sử an toàn</span>
            <span className="ntx-kpi-cell-val" style={{ color: "#0f766e" }}>
              $81.64 – $446.18
            </span>
            <span className="ntx-kpi-cell-sub">Mỗi tuần · Vượt biên tự gắn cờ ngoại suy</span>
          </div>
          <div className="ntx-kpi-cell">
            <span className="ntx-kpi-cell-label">Bộ quy tắc đánh giá</span>
            <span className="ntx-kpi-cell-val">{data?.rule_set_version ?? "v1.0"}</span>
            <span className="ntx-kpi-cell-sub">
              {data ? `${data.total_recommendations} khuyến nghị từ dữ liệu` : "Quy tắc tất định"}
            </span>
          </div>
        </div>
      )}

      {/* Section 1: Model Architecture & 3-Layer Evidence Separation */}
      <section className="mip-dash-panel" aria-label="Giới thiệu mô hình và 3 nguồn số liệu">
        <div className="mip-dash-panel-header">
          <div className="mip-dash-panel-heading">
            <h2 className="mip-dash-panel-title">1. Mô hình dự báo hoạt động như thế nào?</h2>
            <p className="mip-dash-panel-subtitle">
              Hệ thống sử dụng hai mô hình hồi quy tuyến tính có điều chuẩn <strong>Ridge Regression v2.0.0</strong> để ước lượng <strong>Lượt chuyển đổi tuần</strong> và <strong>ROAS tuần</strong> từ 4 đòn bẩy cấu hình chiến dịch kết hợp mức chi tiêu. Mọi kết quả luôn được tách bạch thành 3 nguồn độc lập để chuyên viên dễ đối chiếu:
            </p>
          </div>
        </div>

        <div className="ntx-guide-layers">
          <div className="ntx-guide-layer ntx-guide-layer-teal">
            <EvidenceClassBadge nature="ACTUAL_HISTORICAL" />
            <strong style={{ fontSize: "0.9rem", color: "var(--mip-int-text)" }}>
              Dữ liệu lịch sử thực tế
            </strong>
            <p className="mip-ds-note-text">
              Trung bình chi tiêu, ROAS, chuyển đổi và doanh thu ước tính quan sát trực tiếp trên 52 tuần của cấu hình tương ứng. Đây là mốc đối chiếu gốc (baseline).
            </p>
          </div>

          <div className="ntx-guide-layer ntx-guide-layer-amber">
            <EvidenceClassBadge nature="SIMULATED_FORMULA_MATH" />
            <strong style={{ fontSize: "0.9rem", color: "var(--mip-int-text)" }}>
              Công thức tuyến tính tham chiếu
            </strong>
            <p className="mip-ds-note-text">
              Phép tính toán học thuần túy (<strong>Chi tiêu mới × ROAS tham chiếu</strong>), không qua mô hình ML — dùng để kiểm tra giả định tuyến tính nhanh.
            </p>
          </div>

          <div className="ntx-guide-layer ntx-guide-layer-cobalt">
            <EvidenceClassBadge nature="ESTIMATED_ML" />
            <strong style={{ fontSize: "0.9rem", color: "var(--mip-int-text)" }}>
              Ước lượng điểm từ mô hình ML
            </strong>
            <p className="mip-ds-note-text">
              Dự báo từ Ridge v2.0.0 kèm sai số chuẩn thực nghiệm (Holdout RMSE) và kiểm tra phân phối (OOD). Nếu chi tiêu vượt biên lịch sử, hệ thống cảnh báo ngoại suy.
            </p>
          </div>
        </div>
      </section>

      {/* Section 2: 4-Step Analyst Workflow Guide */}
      <section className="stack-xs" aria-label="Hướng dẫn quy trình sử dụng 4 bước">
        <div className="mip-crm-section-toolbar">
          <h2 className="mip-dash-panel-title">2. Quy trình sử dụng 4 bước dành cho Chuyên viên</h2>
          <span style={{ fontSize: "12px", color: "var(--mip-int-text-muted)" }}>
            Số liệu có thể chuyển tiếp 1-click giữa các bước
          </span>
        </div>

        <div className="ntx-guide-steps">
          <article className="ntx-guide-step">
            <div className="ntx-guide-step-head">
              <span className="ntx-guide-num">1</span>
              <h3 className="ntx-guide-step-title">Mô phỏng kịch bản</h3>
            </div>
            <p className="ntx-guide-step-desc">
              Chọn 1 kịch bản mẫu hoặc kéo thanh trượt ngân sách tuần để xem ngay doanh thu dự kiến, ROAS và so sánh đổi từng yếu tố cấu hình ở cùng mức ngân sách.
            </p>
            <div className="ntx-guide-step-meta">
              Đầu vào: 4 thuộc tính cấu hình + Ngân sách tuần
            </div>
            {caps.canRunWhatIf && (
              <Link to="/internal/decision-support/what-if" className="btn btn-secondary btn-sm">
                Mở Mô phỏng kịch bản →
              </Link>
            )}
          </article>

          <article className="ntx-guide-step">
            <div className="ntx-guide-step-head">
              <span className="ntx-guide-num">2</span>
              <h3 className="ntx-guide-step-title">So sánh 2–6 phương án</h3>
            </div>
            <p className="ntx-guide-step-desc">
              Dùng bộ mẫu 1-click (so sánh 3 tầng phễu hoặc 3 mức ngân sách) để đặt nhiều phương án cạnh nhau trên cùng một bảng đối chiếu trực diện.
            </p>
            <div className="ntx-guide-step-meta">
              Đầu vào: Từ 2 đến 6 kịch bản cần chọn lọc
            </div>
            {caps.canCompareScenarios && (
              <Link to="/internal/decision-support/compare" className="btn btn-secondary btn-sm">
                Mở So sánh kịch bản →
              </Link>
            )}
          </article>

          <article className="ntx-guide-step">
            <div className="ntx-guide-step-head">
              <span className="ntx-guide-num">3</span>
              <h3 className="ntx-guide-step-title">Đánh giá điểm hòa vốn</h3>
            </div>
            <p className="ntx-guide-step-desc">
              Nhập biên lợi nhuận gộp (%) hoặc ROAS hòa vốn mục tiêu để hệ thống kiểm định theo bộ quy tắc và xếp loại mức độ ưu tiên hành động.
            </p>
            <div className="ntx-guide-step-meta">
              Công thức: ROAS hòa vốn = 100 / Biên LN gộp (%)
            </div>
            {caps.canEvaluateDecision && (
              <Link to="/internal/decision-support/evaluate" className="btn btn-secondary btn-sm">
                Mở Đánh giá phương án →
              </Link>
            )}
          </article>

          <article className="ntx-guide-step">
            <div className="ntx-guide-step-head">
              <span className="ntx-guide-num">4</span>
              <h3 className="ntx-guide-step-title">Gợi ý &amp; diễn giải</h3>
            </div>
            <p className="ntx-guide-step-desc">
              Tổng hợp bản báo cáo điều hành gồm tóm tắt, lý do xếp loại, hành động đề xuất và rủi ro cần lưu ý — sẵn sàng trình bày với trưởng phòng hoặc ban quản trị.
            </p>
            <div className="ntx-guide-step-meta">
              Hỗ trợ câu hỏi gợi ý nhanh 1-click
            </div>
            {caps.canExplainDecision && (
              <Link to="/internal/decision-support/explain" className="btn btn-secondary btn-sm">
                Mở Gợi ý &amp; diễn giải →
              </Link>
            )}
          </article>
        </div>
      </section>

      {/* Section 3: Quick Reference Glossary & Decision Status Legend */}
      <div className="mip-dash-grid-2">
        <section className="mip-dash-panel" aria-label="Giải thích các tham số cấu hình">
          <h2 className="mip-dash-panel-title">3. Ý nghĩa các tham số cấu hình</h2>
          <div className="ntx-glossary-list">
            <div className="ntx-glossary-row">
              <span className="ntx-glossary-term">Tầng phễu (TOFU · MOFU · BOFU)</span>
              <span className="ntx-glossary-def">
                Giai đoạn hành trình khách hàng: <strong>TOFU</strong> mở rộng nhận diện,{" "}
                <strong>MOFU</strong> nuôi dưỡng cân nhắc, <strong>BOFU</strong> chốt chuyển đổi cuối phễu.
              </span>
            </div>
            <div className="ntx-glossary-row">
              <span className="ntx-glossary-term">Nhắm lại (Standard · Dynamic)</span>
              <span className="ntx-glossary-def">
                <strong>Dynamic</strong> bám đuổi theo hành vi/sản phẩm đã xem (thường có ROAS lịch sử cao hơn),{" "}
                <strong>Standard</strong> hiển thị thông điệp bám đuổi tiêu chuẩn.
              </span>
            </div>
            <div className="ntx-glossary-row">
              <span className="ntx-glossary-term">Tệp đối tượng (Custom · Lookalike 1% · 5%)</span>
              <span className="ntx-glossary-def">
                <strong>Custom</strong> là tệp khách hàng tùy chỉnh sát nhất;{" "}
                <strong>Lookalike 1% / 5%</strong> mở rộng sang nhóm người dùng tương đồng.
              </span>
            </div>
            <div className="ntx-glossary-row">
              <span className="ntx-glossary-term">Cá nhân hóa nội dung (Low · High)</span>
              <span className="ntx-glossary-def">
                Mức độ tùy biến thông điệp và hình ảnh quảng cáo theo phân khúc mục tiêu.
              </span>
            </div>
          </div>
        </section>

        <section className="mip-dash-panel" aria-label="Cách đọc xếp loại khuyến nghị và lưu ý an toàn">
          <h2 className="mip-dash-panel-title">4. Cách đọc xếp loại &amp; Nguyên tắc an toàn</h2>
          <div className="ntx-glossary-list">
            <div className="ntx-glossary-row">
              <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <DecisionStatusBadge status="RECOMMEND" />
                <span className="ntx-glossary-term">Đạt hiệu quả tốt</span>
              </div>
              <span className="ntx-glossary-def">
                ROAS dự kiến vượt ngưỡng hòa vốn và nằm trong vùng phân phối lịch sử an toàn — có thể cân nhắc tăng ngân sách có kiểm soát.
              </span>
            </div>
            <div className="ntx-glossary-row">
              <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <DecisionStatusBadge status="MAINTAIN" />
                <span className="ntx-glossary-term">Ổn định</span>
              </div>
              <span className="ntx-glossary-def">
                Hiệu quả ở mức chấp nhận được hoặc chưa cấu hình biên lợi nhuận gộp — nên giữ ổn định và theo dõi thêm.
              </span>
            </div>
            <div className="ntx-glossary-row">
              <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <DecisionStatusBadge status="ADJUST" />
                <DecisionStatusBadge status="PAUSE" />
              </div>
              <span className="ntx-glossary-def">
                Hiệu quả dự kiến thấp hơn ngưỡng hòa vốn hoặc chi tiêu vượt biên lịch sử (ngoại suy) — cần tối ưu cấu hình trước khi chi thêm.
              </span>
            </div>
            <div className="ntx-glossary-row">
              <span className="ntx-glossary-term">Lưu ý diễn giải quan trọng</span>
              <span className="ntx-glossary-def">
                Dự báo ML là <strong>ước lượng điểm tham chiếu theo tương quan lịch sử</strong> (không phải cam kết nhân quả tuyệt đối và không hiển thị khoảng Split Conformal tại runtime).
              </span>
            </div>
          </div>
        </section>
      </div>

      {/* Section 4: Live Recommendations Collapsible Drawer (Preserves Full Backend Data) */}
      {!isLoading && error && (
        <DecisionSupportErrorBanner
          error={error}
          onRetry={() => setReloadNonce((n) => n + 1)}
        />
      )}

      {!isLoading && !error && data && (
        <details className="ntx-wb-advanced">
          <summary>
            Khuyến nghị tự động từ dữ liệu lịch sử hiện tại ({data.total_recommendations} đề xuất)
          </summary>
          <div className="ntx-wb-advanced-body">
            <div className="mip-crm-section-toolbar">
              <span style={{ fontSize: "12px", color: "var(--mip-int-text-muted)" }}>
                Được tổng hợp tự động từ {data.data_scope?.total_campaigns ?? 36} cấu hình chiến dịch và mô hình v{data.active_model_version ?? "2.0.0"}.
              </span>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setReloadNonce((n) => n + 1)}
                disabled={isLoading}
              >
                Làm mới danh sách
              </button>
            </div>
            {data.recommendations.length === 0 ? (
              <InlineFeedback
                variant="info"
                title="Chưa có khuyến nghị tự động"
                message="Máy chủ trả về danh sách khuyến nghị trống cho tập dữ liệu hiện tại."
              />
            ) : (
              <div className="stack-sm">
                {data.recommendations.map((rec) => (
                  <RecommendationCard key={rec.recommendation_id} item={rec} />
                ))}
              </div>
            )}
          </div>
        </details>
      )}
    </div>
  );
};

export default DecisionSupportPage;
