import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ErrorState, LoadingState, NotFoundState } from "../../../components/feedback/FeedbackStates";
import { getPublicServiceDetail, getPublicServices } from "../../../services/publicServices";
import { ApiClientError } from "../../../types/api";
import type { PublicServiceDetail, PublicServiceListItem } from "../../../types/services";
import { getPublicCategoryDisplayLabel } from "../about/aboutContent";

const CATEGORY_CONTEXT_COPY: Record<string, string> = {
  "Digital Marketing":
    "Giải pháp thuộc nhóm Tiếp thị số đa kênh — tập trung tối ưu cấu trúc kênh tiếp cận, chất lượng thông điệp và khả năng theo dõi chuyển đổi xuyên suốt hành trình khách hàng.",
  "Marketing Intelligence":
    "Giải pháp thuộc nhóm Phân tích & Dự báo dữ liệu — cung cấp chuẩn đo lường tầng phễu, bóc tách yếu tố tác động và mô phỏng kịch bản hỗ trợ quyết định ngân sách.",
  "Website & Digital Solutions":
    "Giải pháp thuộc nhóm Chuyển đổi số & Website — xây dựng hạ tầng website chuẩn chuyển đổi và liên thông quản trị khách hàng làm nền tảng tăng trưởng bền vững.",
};

export const ServiceDetailPage: React.FC = () => {
  const { serviceCode } = useParams<{ serviceCode: string }>();
  const [service, setService] = useState<PublicServiceDetail | null>(null);
  const [allServices, setAllServices] = useState<PublicServiceListItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<ApiClientError | null>(null);
  const [reloadTick, setReloadTick] = useState<number>(0);

  const loadDetail = useCallback(
    async (signal?: AbortSignal) => {
      if (!serviceCode) {
        setLoading(false);
        setError(
          new ApiClientError({
            message: "Thiếu mã dịch vụ hợp lệ.",
            status: 404,
            code: "NOT_FOUND",
          })
        );
        return;
      }

      setLoading(true);
      setError(null);

      // Fetch primary detail record and non-blocking full catalog for related services in parallel.
      const [detailResult, listResult] = await Promise.allSettled([
        getPublicServiceDetail(serviceCode, signal),
        getPublicServices(signal),
      ]);

      if (signal?.aborted) {
        return;
      }

      if (listResult.status === "fulfilled") {
        setAllServices(listResult.value);
      } else {
        setAllServices([]);
      }

      if (detailResult.status === "fulfilled") {
        setService(detailResult.value);
      } else {
        const err: unknown = detailResult.reason;
        if (err instanceof ApiClientError && err.isAborted) {
          return;
        }
        setService(null);
        setError(
          err instanceof ApiClientError
            ? err
            : new ApiClientError({
                message: "Không thể tải thông tin chi tiết dịch vụ.",
                status: 0,
                code: "HTTP_ERROR",
              })
        );
      }

      setLoading(false);
    },
    [serviceCode]
  );

  useEffect(() => {
    window.scrollTo({ top: 0 });
  }, [serviceCode]);

  useEffect(() => {
    const controller = new AbortController();
    void loadDetail(controller.signal);
    return () => controller.abort();
  }, [loadDetail, reloadTick]);

  const relatedServices = useMemo<PublicServiceListItem[]>(() => {
    if (!service || allServices.length === 0) return [];
    const others = allServices.filter((item) => item.code !== service.code);
    const sameCategory = others.filter((item) => item.category === service.category);
    if (sameCategory.length >= 3) {
      return sameCategory.slice(0, 3);
    }
    // If the category has fewer than 3 other items (e.g. single-service analytics category),
    // prioritize services sharing the empirical ML flag, then remaining catalog items.
    const sameCategoryCodes = new Set(sameCategory.map((item) => item.code));
    const remaining = others.filter((item) => !sameCategoryCodes.has(item.code));
    const mlMatched = service.has_empirical_ml_dataset
      ? remaining.filter((item) => item.has_empirical_ml_dataset)
      : [];
    const mlCodes = new Set(mlMatched.map((item) => item.code));
    const rest = remaining.filter((item) => !mlCodes.has(item.code));
    return [...sameCategory, ...mlMatched, ...rest].slice(0, 3);
  }, [service, allServices]);

  if (loading) {
    return (
      <div className="public-container">
        <LoadingState
          title="Đang tải chi tiết dịch vụ..."
          description="Hệ thống đang chuẩn bị thông tin chi tiết và phạm vi triển khai của dịch vụ."
        />
      </div>
    );
  }

  if (error && (error.status === 404 || error.status === 422)) {
    return (
      <NotFoundState
        title="Không tìm thấy dịch vụ yêu cầu"
        description={error.message}
        backHref="/services"
        backLabel="Quay lại danh mục dịch vụ"
      />
    );
  }

  if (error || !service) {
    return (
      <div className="public-container">
        <ErrorState
          title="Không thể tải chi tiết dịch vụ"
          message={error?.message ?? "Dữ liệu chi tiết dịch vụ không khả dụng."}
          code={error?.code}
          requestId={error?.requestId}
          onRetry={() => setReloadTick((prev) => prev + 1)}
          secondaryAction={
            <Link to="/services" className="btn btn-secondary">
              Quay lại danh mục dịch vụ
            </Link>
          }
        />
      </div>
    );
  }

  const categoryContext =
    CATEGORY_CONTEXT_COPY[service.category] ??
    "Dịch vụ nằm trong hệ giải pháp công khai của NTX — Enterprise Data Intelligence dành cho doanh nghiệp.";

  return (
    <div>
      {/* Service Detail Header */}
      <section className="ntx-poster-hero" aria-labelledby="service-detail-heading">
        <div className="home-inner">
          <nav className="pub-breadcrumb" aria-label="Breadcrumb">
            <Link to="/">Trang chủ</Link>
            <span aria-hidden="true">/</span>
            <Link to="/services">Dịch vụ</Link>
            <span aria-hidden="true">/</span>
            <span aria-current="page">{service.name}</span>
          </nav>

          <div className="detail-hero-badges">
            <span className="home-service-category">
              {getPublicCategoryDisplayLabel(service.category)}
            </span>
            <span className={service.has_empirical_ml_dataset ? "home-service-ml-tag" : "badge badge-neutral"}>
              {service.has_empirical_ml_dataset
                ? "Hỗ trợ dữ liệu phân tích & dự báo ML"
                : "Giải pháp tư vấn & triển khai chuyên sâu"}
            </span>
          </div>

          <h1 id="service-detail-heading" className="pub-page-title">
            {service.name}
          </h1>

          <p className="pub-page-lead">{service.description}</p>

          <div className="ntx-hero-ctas">
            <Link
              to={`/lien-he?service=${encodeURIComponent(service.code)}`}
              className="ntx-btn-amber"
            >
              Nhận tư vấn dịch vụ này →
            </Link>
            <Link to="/services" className="ntx-btn-outline-navy">
              Quay lại danh mục dịch vụ
            </Link>
          </div>
        </div>
      </section>

      {/* Main Specification Sheet */}
      <section className="home-band home-band-muted" aria-label="Chi tiết phạm vi dịch vụ">
        <div className="home-inner detail-layout-grid">
          <div className="detail-main-column">
            <article className="detail-section-block">
              <h2>Tổng quan dịch vụ</h2>
              <p>{service.description}</p>
              <p>{categoryContext}</p>
            </article>

            <article
              className={`detail-section-block ${
                service.has_empirical_ml_dataset
                  ? "detail-scope-callout-ml"
                  : "detail-scope-callout"
              }`}
            >
              <h2>Giá trị dữ liệu & phạm vi hỗ trợ quyết định thực nghiệm</h2>
              {service.has_empirical_ml_dataset ? (
                <>
                  <p>
                    Giải pháp này liên thông trực tiếp với hệ thống phân tích chiến dịch đa chiều, dự báo hiệu quả và mô phỏng kịch bản ngân sách — giúp doanh nghiệp kiểm tra giả định chi tiêu, đối chiếu cấu hình chiến dịch và nhìn rõ yếu tố tác động trước khi mở rộng quy mô.
                  </p>
                </>
              ) : (
                <>
                  <p>
                    Giải pháp này được đội ngũ NTX thiết kế và triển khai theo chuẩn tư vấn chuyên sâu, bám sát mục tiêu tăng trưởng, chu kỳ bán hàng và nguồn lực thực tế của doanh nghiệp.
                  </p>
                  <p>
                    Hiện chưa áp dụng mô hình dự báo Machine Learning riêng cho hạng mục này; bộ tiêu chí đo lường và lộ trình bàn giao sẽ được thống nhất minh bạch ngay trong phiên làm việc đầu tiên.
                  </p>
                </>
              )}
            </article>

            <article className="detail-section-block">
              <h2>Phối hợp trong lộ trình tăng trưởng tổng thể</h2>
              <p>
                Doanh nghiệp có thể đặt lịch trao đổi riêng cho{" "}
                <strong>{service.name}</strong> hoặc kết hợp linh hoạt nhiều hạng mục trong danh mục 9 giải pháp công khai của NTX để nhận đề xuất lộ trình sát với ngành hàng, ngân sách và khung thời gian dự kiến.
              </p>
              <p>
                Mọi trao đổi đều tiếp nhận công khai và trực tiếp — không yêu cầu tạo tài khoản hay đăng nhập cổng khách hàng.
              </p>
            </article>
          </div>

          <aside className="detail-aside-column" aria-label="Thông số dịch vụ và hành động tư vấn">
            <section className="detail-spec-card">
              <h2>Thông tin dịch vụ công khai</h2>
              <dl className="detail-spec-list">
                <div className="detail-spec-row">
                  <dt>Mã dịch vụ</dt>
                  <dd className="mono">{service.code}</dd>
                </div>
                <div className="detail-spec-row">
                  <dt>Nhóm năng lực</dt>
                  <dd>{getPublicCategoryDisplayLabel(service.category)}</dd>
                </div>
                <div className="detail-spec-row">
                  <dt>Thứ tự trong danh mục</dt>
                  <dd className="mono">#{service.display_order}</dd>
                </div>
                <div className="detail-spec-row">
                  <dt>Dữ liệu ML thực nghiệm</dt>
                  <dd>{service.has_empirical_ml_dataset ? "Có liên kết dữ liệu thực nghiệm" : "Không áp dụng mô hình ML riêng"}</dd>
                </div>
              </dl>
            </section>

            <section className="detail-cta-card">
              <h2>Đặt lịch trao đổi cho giải pháp này</h2>
              <p>
                Chia sẻ mục tiêu kinh doanh, quy mô ngân sách và khung thời gian dự kiến để đội ngũ chuyên môn NTX chuẩn bị nội dung làm việc trực tiếp sát với thực tế doanh nghiệp.
              </p>
              <Link
                to={`/lien-he?service=${encodeURIComponent(service.code)}`}
                className="ntx-btn-amber"
              >
                Nhận tư vấn giải pháp →
              </Link>
              <Link to="/contact" className="btn home-btn-on-dark-outline">
                Liên hệ trao đổi chung
              </Link>
            </section>
          </aside>
        </div>
      </section>

      {/* Related Services from Real Backend Catalog */}
      {relatedServices.length > 0 && (
        <section className="home-band home-band-paper" aria-labelledby="detail-related-heading">
          <div className="home-inner">
            <div className="home-section-head">
              <div>
                <h2 id="detail-related-heading" className="home-section-title">
                  Các dịch vụ liên quan khác
                </h2>
                <p className="home-section-lead">
                  Khám phá thêm các dịch vụ cùng nhóm năng lực hoặc có thể kết hợp trong cùng kế hoạch triển khai.
                </p>
              </div>
              <Link to="/services" className="btn btn-secondary">
                Xem toàn bộ {allServices.length} dịch vụ
              </Link>
            </div>

            <div className="detail-related-grid">
              {relatedServices.map((item) => (
                <article key={item.id} className="home-service-item">
                  <div className="home-service-meta">
                    <span className="home-service-category">
                      {getPublicCategoryDisplayLabel(item.category)}
                    </span>
                    {item.has_empirical_ml_dataset && (
                      <span className="home-service-ml-tag">Có dữ liệu ML</span>
                    )}
                  </div>
                  <h3 className="home-service-title">{item.name}</h3>
                  <p className="home-service-desc">{item.description}</p>
                  <div className="home-service-footer">
                    <Link
                      to={`/services/${encodeURIComponent(item.code)}`}
                      className="home-service-link"
                      aria-label={`Xem chi tiết dịch vụ ${item.name}`}
                    >
                      <span>Xem chi tiết</span>
                      <svg
                        width="16"
                        height="16"
                        viewBox="0 0 20 20"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.8"
                        aria-hidden="true"
                      >
                        <path d="M4 10h12M11 5l5 5-5 5" strokeLinecap="round" strokeLinejoin="round" />
                      </svg>
                    </Link>
                    <span className="home-service-code">{item.code}</span>
                  </div>
                </article>
              ))}
            </div>
          </div>
        </section>
      )}
    </div>
  );
};

export default ServiceDetailPage;
