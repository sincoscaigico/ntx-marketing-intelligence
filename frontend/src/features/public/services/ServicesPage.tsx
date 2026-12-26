import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { EmptyState, ErrorState, LoadingState } from "../../../components/feedback/FeedbackStates";
import { getPublicServices } from "../../../services/publicServices";
import { ApiClientError } from "../../../types/api";
import type { PublicServiceListItem } from "../../../types/services";
import { getPublicCategoryDisplayLabel } from "../about/aboutContent";

const CATEGORY_DESCRIPTIONS: Record<string, string> = {
  "Digital Marketing":
    "Hoạch định và triển khai đồng bộ các kênh tăng trưởng nhằm thu hút đúng tệp khách hàng mục tiêu và kiểm soát chất lượng chuyển đổi.",
  "Marketing Intelligence":
    "Chuẩn hóa đo lường hiệu suất, dự báo doanh thu & ROAS có giải thích và mô phỏng kịch bản phân bổ ngân sách trước khi quyết định chi tiền.",
  "Website & Digital Solutions":
    "Xây dựng hạ tầng website chuẩn chuyển đổi và liên thông quy trình quản trị khách hàng làm nền tảng cho hoạt động tiếp thị và kinh doanh.",
};

interface ServiceCategoryGroup {
  category: string;
  slug: string;
  description: string;
  items: PublicServiceListItem[];
}

function toDomIdSlug(value: string): string {
  return value
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

const ServiceDirectoryCard: React.FC<{ service: PublicServiceListItem }> = ({ service }) => (
  <article className="home-service-item">
    <div className="home-service-meta">
      <span className="home-service-category">
        {getPublicCategoryDisplayLabel(service.category)}
      </span>
      {service.has_empirical_ml_dataset && (
        <span className="home-service-ml-tag">Có dữ liệu ML thực nghiệm</span>
      )}
    </div>

    <h3 className="home-service-title">{service.name}</h3>
    <p className="home-service-desc">{service.description}</p>

    <div className="home-service-footer">
      <Link
        to={`/services/${encodeURIComponent(service.code)}`}
        className="home-service-link"
        aria-label={`Xem chi tiết dịch vụ ${service.name}`}
      >
        <span>Xem chi tiết dịch vụ</span>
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
      <span className="home-service-code">{service.code}</span>
    </div>
  </article>
);

export const ServicesPage: React.FC = () => {
  const [services, setServices] = useState<PublicServiceListItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<ApiClientError | null>(null);
  const [selectedCategory, setSelectedCategory] = useState<string>("ALL");
  const [mlOnly, setMlOnly] = useState<boolean>(false);
  const [reloadTick, setReloadTick] = useState<number>(0);

  const loadServices = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError(null);
    try {
      const items = await getPublicServices(signal);
      setServices(items);
    } catch (err: unknown) {
      if (err instanceof ApiClientError && err.isAborted) {
        return;
      }
      setError(
        err instanceof ApiClientError
          ? err
          : new ApiClientError({
              message: "Không thể tải danh mục dịch vụ công khai.",
              status: 0,
              code: "HTTP_ERROR",
            })
      );
    } finally {
      if (!signal?.aborted) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadServices(controller.signal);
    return () => controller.abort();
  }, [loadServices, reloadTick]);

  const categories = useMemo(() => {
    const unique = Array.from(new Set(services.map((s) => s.category))).sort();
    return ["ALL", ...unique];
  }, [services]);

  const mlSupportedCount = useMemo(
    () => services.filter((item) => item.has_empirical_ml_dataset).length,
    [services]
  );

  const filteredServices = useMemo(() => {
    return services.filter((item) => {
      if (selectedCategory !== "ALL" && item.category !== selectedCategory) {
        return false;
      }
      if (mlOnly && !item.has_empirical_ml_dataset) {
        return false;
      }
      return true;
    });
  }, [services, selectedCategory, mlOnly]);

  const groupedServices = useMemo<ServiceCategoryGroup[]>(() => {
    const map = new Map<string, PublicServiceListItem[]>();
    for (const item of filteredServices) {
      const list = map.get(item.category);
      if (list) {
        list.push(item);
      } else {
        map.set(item.category, [item]);
      }
    }
    return Array.from(map.entries()).map(([category, items]) => ({
      category,
      slug: toDomIdSlug(category) || "category",
      description:
        CATEGORY_DESCRIPTIONS[category] ??
        "Nhóm dịch vụ thuộc danh mục công khai của NTX — Enterprise Data Intelligence.",
      items,
    }));
  }, [filteredServices]);

  const isFiltered = selectedCategory !== "ALL" || mlOnly;
  const resetFilters = () => {
    setSelectedCategory("ALL");
    setMlOnly(false);
  };

  return (
    <div>
      {/* Directory Header */}
      <section className="ntx-poster-hero" aria-labelledby="services-page-heading">
        <div className="home-inner">
          <nav className="pub-breadcrumb" aria-label="Breadcrumb">
            <Link to="/">Trang chủ</Link>
            <span aria-hidden="true">/</span>
            <span aria-current="page">Dịch vụ</span>
          </nav>

          <div className="services-hero-grid">
            <div>
              <span className="ntx-section-eyebrow">Danh mục 9 giải pháp</span>
              <h1 id="services-page-heading" className="pub-page-title">
                Danh mục giải pháp tiếp thị số & phân tích dữ liệu NTX
              </h1>
              <p className="pub-page-lead" style={{ marginBottom: 0 }}>
                Toàn bộ 9 giải pháp của NTX được phân nhóm theo đúng bài toán kinh doanh — từ vận hành đa kênh, nền tảng chuyển đổi đến phân tích dữ liệu và mô phỏng ngân sách.
              </p>
            </div>

            <div style={{ display: "flex", flexWrap: "wrap", gap: "var(--space-3)", alignItems: "center" }}>
              <Link to="/lien-he" className="ntx-btn-amber">
                Nhận tư vấn giải pháp →
              </Link>
              <Link to="/du-an" className="ntx-btn-outline-navy">
                Xem dự án thực tế
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* Catalog Discovery & Listing */}
      <section className="home-band home-band-muted" aria-label="Khám phá danh mục dịch vụ">
        <div className="home-inner">
          {!loading && !error && services.length > 0 && (
            <div className="services-filter-panel">
              <div className="services-filter-controls">
                <div className="chip-group" role="group" aria-label="Lọc dịch vụ theo danh mục">
                  {categories.map((cat) => (
                    <button
                      key={cat}
                      type="button"
                      className="filter-chip"
                      aria-pressed={selectedCategory === cat}
                      onClick={() => setSelectedCategory(cat)}
                    >
                      {cat === "ALL"
                        ? `Tất cả (${services.length})`
                        : getPublicCategoryDisplayLabel(cat)}
                    </button>
                  ))}
                </div>

                {mlSupportedCount > 0 && (
                  <button
                    type="button"
                    className="services-ml-toggle"
                    aria-pressed={mlOnly}
                    onClick={() => setMlOnly((prev) => !prev)}
                  >
                    <span>Có dữ liệu ML thực nghiệm ({mlSupportedCount})</span>
                  </button>
                )}
              </div>

              <span style={{ fontSize: "0.86rem", color: "var(--color-text-muted)" }}>
                Hiển thị {filteredServices.length} / {services.length} dịch vụ
              </span>
            </div>
          )}

          {!loading && !error && (
            <div role="status" aria-live="polite" className="sr-only">
              {selectedCategory === "ALL" && !mlOnly
                ? `Đang hiển thị toàn bộ ${filteredServices.length} dịch vụ công khai.`
                : `Đang hiển thị ${filteredServices.length} dịch vụ phù hợp với bộ lọc hiện tại.`}
            </div>
          )}

          {loading && (
            <LoadingState
              title="Đang tải danh mục dịch vụ..."
              description="Hệ thống đang đồng bộ danh mục dịch vụ tiếp thị số."
              variant="cards"
              count={6}
            />
          )}

          {!loading && error && (
            <ErrorState
              title="Không thể tải danh mục dịch vụ"
              message={error.message}
              code={error.code}
              requestId={error.requestId}
              onRetry={() => setReloadTick((prev) => prev + 1)}
              secondaryAction={
                <Link to="/consultation" className="btn btn-accent">
                  Đăng ký tư vấn trực tiếp
                </Link>
              }
            />
          )}

          {!loading && !error && filteredServices.length === 0 && (
            <EmptyState
              title="Chưa có dịch vụ phù hợp"
              description={
                isFiltered
                  ? "Không có dịch vụ nào khớp đồng thời với nhóm danh mục và bộ lọc dữ liệu ML đang chọn."
                  : "Danh mục dịch vụ hiện chưa có dữ liệu hiển thị. Bạn có thể tải lại hoặc gửi yêu cầu tư vấn trực tiếp."
              }
              action={
                isFiltered ? (
                  <button type="button" className="btn btn-secondary" onClick={resetFilters}>
                    Hiển thị tất cả dịch vụ
                  </button>
                ) : (
                  <div style={{ display: "flex", gap: "var(--space-3)", flexWrap: "wrap", justifyContent: "center" }}>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => setReloadTick((prev) => prev + 1)}
                    >
                      Tải lại danh mục
                    </button>
                    <Link to="/consultation" className="btn btn-accent">
                      Đăng ký tư vấn
                    </Link>
                  </div>
                )
              }
            />
          )}

          {!loading && !error && filteredServices.length > 0 && !isFiltered && (
            <div className="services-groups-stack">
              {groupedServices.map((group) => (
                <section key={group.category} aria-labelledby={`service-cat-${group.slug}`}>
                  <div className="services-group-header">
                    <div>
                      <h2 id={`service-cat-${group.slug}`} className="services-group-title">
                        {getPublicCategoryDisplayLabel(group.category)}
                      </h2>
                      <p className="services-group-subtitle">{group.description}</p>
                    </div>
                    <span className="home-service-category">
                      {group.items.length} dịch vụ
                    </span>
                  </div>

                  <div className="home-services-grid">
                    {group.items.map((service) => (
                      <ServiceDirectoryCard key={service.id} service={service} />
                    ))}
                  </div>
                </section>
              ))}
            </div>
          )}

          {!loading && !error && filteredServices.length > 0 && isFiltered && (
            <section aria-labelledby="services-filtered-heading">
              <div className="services-group-header">
                <div>
                  <h2 id="services-filtered-heading" className="services-group-title">
                    {selectedCategory === "ALL"
                      ? "Dịch vụ có dữ liệu ML thực nghiệm"
                      : mlOnly
                        ? `${getPublicCategoryDisplayLabel(selectedCategory)} — Có dữ liệu ML thực nghiệm`
                        : getPublicCategoryDisplayLabel(selectedCategory)}
                  </h2>
                </div>
                <button type="button" className="btn btn-secondary btn-sm" onClick={resetFilters}>
                  Xóa bộ lọc
                </button>
              </div>

              <div className="home-services-grid">
                {filteredServices.map((service) => (
                  <ServiceDirectoryCard key={service.id} service={service} />
                ))}
              </div>
            </section>
          )}

          {/* Scope Transparency & Consultation Routing */}
          <div className="services-transparency-strip">
            <div>
              <h2>Kết hợp đa giải pháp theo đúng mục tiêu tăng trưởng</h2>
              <p>
                Các dịch vụ mang nhãn <strong>Có dữ liệu ML thực nghiệm</strong> cho phép doanh nghiệp phân tích hiệu suất lịch sử, dự báo doanh thu và mô phỏng kịch bản ngân sách trước khi giải ngân. Bạn có thể chọn nhiều giải pháp cùng lúc khi gửi yêu cầu tư vấn.
              </p>
            </div>
            <Link to="/lien-he" className="ntx-btn-amber">
              Nhận tư vấn ngay →
            </Link>
          </div>
        </div>
      </section>
    </div>
  );
};

export default ServicesPage;
