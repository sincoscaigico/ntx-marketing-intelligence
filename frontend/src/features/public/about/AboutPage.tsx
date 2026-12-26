import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { EmptyState, ErrorState, LoadingState } from "../../../components/feedback/FeedbackStates";
import { getPublicServices } from "../../../services/publicServices";
import { ApiClientError } from "../../../types/api";
import type { PublicServiceListItem } from "../../../types/services";
import {
  ABOUT_HERO_PILLARS,
  ABOUT_METHODOLOGY_STEPS,
  ABOUT_PHILOSOPHY_PRINCIPLES,
  CAPABILITY_CATEGORY_NOTES,
  getPublicCategoryDisplayLabel,
} from "./aboutContent";

interface CapabilityGroup {
  category: string;
  description: string;
  services: PublicServiceListItem[];
}

export const AboutPage: React.FC = () => {
  const [services, setServices] = useState<PublicServiceListItem[]>([]);
  const [loadingServices, setLoadingServices] = useState<boolean>(true);
  const [servicesError, setServicesError] = useState<ApiClientError | null>(null);
  const [reloadTick, setReloadTick] = useState<number>(0);

  const loadCapabilities = useCallback(async (signal?: AbortSignal) => {
    setLoadingServices(true);
    setServicesError(null);
    try {
      const items = await getPublicServices(signal);
      setServices(items);
    } catch (err: unknown) {
      if (err instanceof ApiClientError && err.isAborted) {
        return;
      }
      setServicesError(
        err instanceof ApiClientError
          ? err
          : new ApiClientError({
              message: "Không thể đồng bộ danh mục năng lực dịch vụ từ máy chủ.",
              status: 0,
              code: "HTTP_ERROR",
            })
      );
    } finally {
      if (!signal?.aborted) {
        setLoadingServices(false);
      }
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadCapabilities(controller.signal);
    return () => controller.abort();
  }, [loadCapabilities, reloadTick]);

  const capabilityGroups = useMemo<CapabilityGroup[]>(() => {
    const map = new Map<string, PublicServiceListItem[]>();
    for (const item of services) {
      const existing = map.get(item.category);
      if (existing) {
        existing.push(item);
      } else {
        map.set(item.category, [item]);
      }
    }
    return Array.from(map.entries()).map(([category, groupServices]) => ({
      category,
      description:
        CAPABILITY_CATEGORY_NOTES[category] ??
        "Nhóm dịch vụ chuyên biệt được cung cấp trong danh mục công khai của NTX — Enterprise Data Intelligence.",
      services: groupServices,
    }));
  }, [services]);

  return (
    <div>
      {/* Section 1: About Hero */}
      <section className="ntx-poster-hero" aria-labelledby="about-hero-heading">
        <div className="home-inner">
          <nav className="pub-breadcrumb" aria-label="Breadcrumb">
            <Link to="/">Trang chủ</Link>
            <span aria-hidden="true">/</span>
            <span aria-current="page">Về chúng tôi</span>
          </nav>

          <div className="about-hero-grid">
            <div>
              <span className="ntx-section-eyebrow">NTX — Numbers To Excellence</span>
              <h1 id="about-hero-heading" className="pub-page-title">
                Biến dữ liệu tiếp thị thành quyết định ngân sách sinh lời và minh bạch
              </h1>
              <p className="pub-page-lead">
                NTX kết hợp phân tích dữ liệu đa chiều, mô hình dự báo hiệu quả chiến dịch, mô phỏng kịch bản ngân sách và quản trị khách hàng B2B trên một chuẩn dữ liệu thống nhất cho doanh nghiệp.
              </p>
              <div className="ntx-hero-ctas">
                <Link to="/lien-he" className="ntx-btn-amber">
                  <span>Nhận tư vấn miễn phí</span>
                  <span aria-hidden="true">→</span>
                </Link>
                <Link to="/du-an" className="ntx-btn-outline-navy">
                  Xem dự án thực tế
                </Link>
              </div>
            </div>

            <aside className="about-hero-pillars" aria-label="Bốn trụ cột tiếp cận của NTX">
              <h2 className="about-pillars-heading">Bốn trụ cột định hướng</h2>
              <dl className="about-pillars-list">
                {ABOUT_HERO_PILLARS.map((pillar) => (
                  <div key={pillar.label} className="about-pillar-row">
                    <dt>{pillar.label}</dt>
                    <dd>{pillar.summary}</dd>
                  </div>
                ))}
              </dl>
            </aside>
          </div>
        </div>
      </section>

      {/* Section 2: Our Approach */}
      <section className="home-band home-band-muted" aria-labelledby="about-approach-heading">
        <div className="home-inner about-essay-grid">
          <div>
            <h2 id="about-approach-heading" className="home-section-title">
              Kết nối dữ liệu lịch sử với mô hình định lượng trong một vòng lặp kiểm chứng
            </h2>
          </div>

          <div className="home-intro-copy">
            <p>
              Trong nhiều tổ chức, bản kế hoạch ngân sách, chiến dịch vận hành hằng tuần và báo cáo tổng kết cuối kỳ tồn tại tách biệt. Khi dữ liệu chỉ dừng ở mức tổng hợp sau sự việc, lãnh đạo buộc phải điều chỉnh nguồn lực theo phản xạ chậm hoặc phán đoán chủ quan.
            </p>
            <p>
              NTX tổ chức ba lớp công việc liền mạch: <strong>hoạch định mục tiêu và cấu trúc kênh</strong> làm kim chỉ nam, <strong>triển khai đồng bộ trên nền tảng số</strong> tạo nguồn tín hiệu thực tế, và <strong>hệ thống phân tích đa chiều, dự báo hiệu quả & mô phỏng kịch bản</strong> chuyển hóa dữ liệu lịch sử thành phương án so sánh rõ ràng trước khi xuống tiền.
            </p>
            <p>
              Giá trị cốt lõi của phương pháp này nằm ở khả năng giải trình: doanh nghiệp nhìn rõ yếu tố nào đang chi phối hiệu suất, giới hạn tin cậy nằm ở đâu và phương án nào cân bằng tốt nhất giữa mục tiêu tăng trưởng với kỷ luật ngân sách.
            </p>
          </div>
        </div>
      </section>

      {/* Section 3: Our Philosophy */}
      <section className="home-band home-band-ink" aria-labelledby="about-philosophy-heading">
        <div className="home-inner">
          <div className="home-section-head">
            <div>
              <h2 id="about-philosophy-heading" className="home-section-title">
                Triết lý dữ liệu: Minh bạch, kiểm chứng được và tôn trọng giới hạn
              </h2>
              <p className="home-section-lead">
                Năm nguyên tắc quản trị chi phối cách NTX chuẩn hóa dữ liệu lịch sử, vận hành mô hình định lượng và xây dựng khuyến nghị cho ban lãnh đạo.
              </p>
            </div>
          </div>

          <ol className="about-philosophy-list">
            {ABOUT_PHILOSOPHY_PRINCIPLES.map((principle) => (
              <li key={principle.index} className="about-philosophy-row">
                <span className="about-philosophy-num" aria-hidden="true">
                  {principle.index}
                </span>
                <h3>{principle.title}</h3>
                <p>{principle.description}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      {/* Section 4: Capabilities (Grounded in Real Backend Services) */}
      <section className="home-band home-band-paper" aria-labelledby="about-capabilities-heading">
        <div className="home-inner">
          <div className="home-section-head">
            <div>
              <h2 id="about-capabilities-heading" className="home-section-title">
                Các nhóm năng lực dịch vụ hiện có
              </h2>
              <p className="home-section-lead">
                Phạm vi năng lực dưới đây được đồng bộ trực tiếp từ danh mục dịch vụ công khai của hệ thống, phân tách rõ giữa các dịch vụ triển khai tiêu chuẩn và các dịch vụ có dữ liệu thực nghiệm hỗ trợ phân tích ML.
              </p>
            </div>
            <Link to="/services" className="btn btn-secondary">
              Xem toàn bộ trang Dịch vụ
            </Link>
          </div>

          {loadingServices && (
            <LoadingState
              title="Đang đồng bộ các nhóm năng lực dịch vụ..."
              description="Hệ thống đang tải danh sách dịch vụ công khai."
              variant="cards"
              count={3}
            />
          )}

          {!loadingServices && servicesError && (
            <ErrorState
              title="Không thể tải danh mục năng lực dịch vụ"
              message={servicesError.message}
              code={servicesError.code}
              requestId={servicesError.requestId}
              onRetry={() => setReloadTick((prev) => prev + 1)}
            />
          )}

          {!loadingServices && !servicesError && capabilityGroups.length === 0 && (
            <EmptyState
              title="Chưa có dữ liệu nhóm năng lực dịch vụ"
              description="Danh mục dịch vụ công khai hiện chưa trả về bản ghi nào. Bạn có thể tải lại hoặc mở trang Dịch vụ."
              action={
                <div style={{ display: "flex", gap: "var(--space-3)", flexWrap: "wrap", justifyContent: "center" }}>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => setReloadTick((prev) => prev + 1)}
                  >
                    Tải lại danh mục
                  </button>
                  <Link to="/services" className="btn btn-primary">
                    Mở trang Dịch vụ
                  </Link>
                </div>
              }
            />
          )}

          {!loadingServices && !servicesError && capabilityGroups.length > 0 && (
            <div className="about-capabilities-grid">
              {capabilityGroups.map((group) => (
                <article key={group.category} className="about-capability-block">
                  <div className="about-capability-head">
                    <h3>{getPublicCategoryDisplayLabel(group.category)}</h3>
                    <span className="home-service-category">
                      {group.services.length} dịch vụ
                    </span>
                  </div>
                  <p className="about-capability-desc">{group.description}</p>
                  <ul className="about-capability-services">
                    {group.services.map((service) => (
                      <li key={service.id}>
                        <Link
                          to={`/services/${encodeURIComponent(service.code)}`}
                          className="about-capability-link"
                        >
                          <span>{service.name}</span>
                          {service.has_empirical_ml_dataset && (
                            <span className="home-service-ml-tag">Hỗ trợ ML</span>
                          )}
                        </Link>
                      </li>
                    ))}
                  </ul>
                </article>
              ))}
            </div>
          )}
        </div>
      </section>

      {/* Section 5: Working Methodology */}
      <section className="home-band home-band-muted" aria-labelledby="about-methodology-heading">
        <div className="home-inner">
          <div className="home-section-head">
            <div>
              <h2 id="about-methodology-heading" className="home-section-title">
                Phương pháp phối hợp và triển khai sáu bước
              </h2>
              <p className="home-section-lead">
                Khung quy trình tư vấn tiêu chuẩn giúp hai bên thống nhất phạm vi, giả định phân tích và cách đánh giá tiến độ ngay từ đầu.
              </p>
            </div>
          </div>

          <ol className="about-methodology-grid">
            {ABOUT_METHODOLOGY_STEPS.map((item) => (
              <li key={item.step} className="about-methodology-item">
                <span className="home-workflow-num">{item.step}</span>
                <h3>{item.title}</h3>
                <p>{item.description}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      {/* Section 6: Final CTA */}
      <section
        className="home-band"
        style={{ background: "linear-gradient(135deg, #0b192c 0%, #172554 100%)", color: "#ffffff" }}
        aria-labelledby="about-cta-heading"
      >
        <div className="home-inner home-cta-box">
          <div>
            <h2 id="about-cta-heading" className="home-section-title" style={{ color: "#ffffff" }}>
              Đồng hành cùng NTX tối ưu hiệu quả tiếp thị bằng dữ liệu
            </h2>
            <p className="home-section-lead" style={{ color: "#cbd5e1" }}>
              Trao đổi trực tiếp bài toán ngân sách và tăng trưởng của doanh nghiệp bạn với đội ngũ chuyên gia dữ liệu NTX.
            </p>
          </div>

          <div className="home-cta-actions">
            <Link to="/lien-he" className="ntx-btn-amber">
              <span>Nhận tư vấn ngay</span>
              <span aria-hidden="true">→</span>
            </Link>
            <Link to="/services" className="btn home-btn-on-dark-outline home-hero-btn-lg">
              Xem 9 dịch vụ
            </Link>
          </div>
        </div>
      </section>
    </div>
  );
};

export default AboutPage;
