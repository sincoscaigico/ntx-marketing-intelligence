import React, { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  DATA_TRANSPARENCY_PRINCIPLES,
  EDITORIAL_ARTICLES,
  FEATURED_INSIGHT,
  INSIGHT_TOPICS,
  type InsightTopic,
} from "./insightsContent";

export const InsightsPage: React.FC = () => {
  const [selectedTopic, setSelectedTopic] = useState<"ALL" | InsightTopic>("ALL");
  const [featuredExpanded, setFeaturedExpanded] = useState<boolean>(false);
  const [expandedArticleIds, setExpandedArticleIds] = useState<Record<string, boolean>>({});

  const filteredArticles = useMemo(() => {
    if (selectedTopic === "ALL") return EDITORIAL_ARTICLES;
    return EDITORIAL_ARTICLES.filter((article) => article.topic === selectedTopic);
  }, [selectedTopic]);

  const toggleArticle = (id: string) => {
    setExpandedArticleIds((prev) => ({
      ...prev,
      [id]: !prev[id],
    }));
  };

  return (
    <div>
      {/* Section 1: Insights Hero */}
      <section className="pub-page-hero" aria-labelledby="insights-hero-heading">
        <div className="home-inner">
          <nav className="pub-breadcrumb" aria-label="Breadcrumb">
            <Link to="/">Trang chủ</Link>
            <span aria-hidden="true">/</span>
            <span aria-current="page">Insights</span>
          </nav>

          <div className="services-hero-grid">
            <div>
              <h1 id="insights-hero-heading" className="pub-page-title">
                Executive Brief: Tư duy quản trị dữ liệu & hiệu suất ngân sách
              </h1>
              <p className="pub-page-lead" style={{ marginBottom: 0 }}>
                Chuyên mục phân tích chuyên sâu theo phương pháp luận From Data to Decisions của NTX dành cho ban lãnh đạo và giám đốc tiếp thị — tập trung vào cách đọc đúng chỉ số, tránh sai lệch khi so sánh chiến dịch và nhận diện ranh giới tin cậy của mô hình định lượng.
              </p>
            </div>

            <div style={{ display: "flex", flexWrap: "wrap", gap: "var(--space-3)" }}>
              <Link to="/consultation" className="btn btn-accent home-hero-btn-lg">
                Đặt lịch trao đổi chiến lược
              </Link>
              <Link to="/services" className="btn btn-secondary home-hero-btn-lg">
                Xem danh mục giải pháp
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* Section 2: Featured Editorial Insight */}
      <section className="home-band home-band-muted" aria-labelledby="insights-featured-heading">
        <div className="home-inner">
          <article className="insights-featured-card">
            <div className="insights-featured-main">
              <div className="insights-meta-row">
                <span className="home-service-category">{FEATURED_INSIGHT.topic}</span>
                <span className="insights-editorial-tag">Bài viết chuyên đề</span>
              </div>

              <h2 id="insights-featured-heading" className="insights-featured-title">
                {FEATURED_INSIGHT.title}
              </h2>

              <p className="insights-featured-summary">{FEATURED_INSIGHT.summary}</p>

              {featuredExpanded && (
                <div className="insights-article-body" id="featured-insight-content">
                  {FEATURED_INSIGHT.body.map((paragraph, idx) => (
                    <p key={idx}>{paragraph}</p>
                  ))}
                </div>
              )}

              <div className="insights-card-actions">
                <button
                  type="button"
                  className="btn btn-primary"
                  aria-expanded={featuredExpanded}
                  aria-controls={featuredExpanded ? "featured-insight-content" : undefined}
                  onClick={() => setFeaturedExpanded((prev) => !prev)}
                >
                  {featuredExpanded ? "Thu gọn nội dung chuyên đề" : "Đọc toàn bộ phân tích chuyên đề"}
                </button>
                <Link
                  to={`/services/${encodeURIComponent(FEATURED_INSIGHT.relatedServiceCode)}`}
                  className="home-service-link"
                >
                  <span>Tìm hiểu dịch vụ {FEATURED_INSIGHT.relatedServiceLabel}</span>
                </Link>
              </div>
            </div>

            <aside className="insights-featured-aside" aria-label="Điểm cốt lõi bài chuyên đề">
              <h3>Điểm cần lưu ý</h3>
              <ul className="insights-takeaways-list">
                {FEATURED_INSIGHT.keyTakeaways.map((point) => (
                  <li key={point}>{point}</li>
                ))}
              </ul>
            </aside>
          </article>
        </div>
      </section>

      {/* Section 3 & 4: Topic Exploration & Educational Articles */}
      <section className="home-band home-band-paper" aria-labelledby="insights-library-heading">
        <div className="home-inner">
          <div className="home-section-head">
            <div>
              <h2 id="insights-library-heading" className="home-section-title">
                Thư viện chủ đề phương pháp luận tiếp thị
              </h2>
              <p className="home-section-lead">
                Chọn chủ đề quan tâm để lọc nhanh các bài phân tích giáo dục về đo lường quảng cáo, phễu chuyển đổi và hỗ trợ ra quyết định.
              </p>
            </div>
          </div>

          <div className="services-filter-panel">
            <div className="chip-group" role="group" aria-label="Lọc bài viết theo chủ đề">
              <button
                type="button"
                className="filter-chip"
                aria-pressed={selectedTopic === "ALL"}
                onClick={() => setSelectedTopic("ALL")}
              >
                Tất cả chủ đề ({EDITORIAL_ARTICLES.length})
              </button>
              {INSIGHT_TOPICS.map((topic) => (
                <button
                  key={topic}
                  type="button"
                  className="filter-chip"
                  aria-pressed={selectedTopic === topic}
                  onClick={() => setSelectedTopic(topic)}
                >
                  {topic}
                </button>
              ))}
            </div>

            <span style={{ fontSize: "0.86rem", color: "var(--color-text-muted)" }}>
              Hiển thị {filteredArticles.length} / {EDITORIAL_ARTICLES.length} bài viết
            </span>
          </div>

          <div role="status" aria-live="polite" className="sr-only">
            {selectedTopic === "ALL"
              ? `Đang hiển thị toàn bộ ${filteredArticles.length} bài viết chuyên môn.`
              : `Đang hiển thị ${filteredArticles.length} bài viết thuộc chủ đề ${selectedTopic}.`}
          </div>

          <div className="insights-library-grid">
            {filteredArticles.map((article) => {
              const isOpen = Boolean(expandedArticleIds[article.id]);
              const contentId = `insight-body-${article.id}`;
              return (
                <article key={article.id} className="insights-article-card">
                  <div className="insights-meta-row">
                    <span className="home-service-category">{article.topic}</span>
                    <span className="insights-editorial-tag">Kiến thức nền tảng</span>
                  </div>

                  <h3 className="insights-article-title">{article.title}</h3>
                  <p className="insights-article-summary">{article.summary}</p>

                  {isOpen && (
                    <div id={contentId} className="insights-article-expanded">
                      <div className="insights-article-body">
                        {article.body.map((paragraph, index) => (
                          <p key={index}>{paragraph}</p>
                        ))}
                      </div>
                      <div className="insights-mini-takeaways">
                        <strong>Tóm tắt áp dụng:</strong>
                        <ul>
                          {article.keyTakeaways.map((item) => (
                            <li key={item}>{item}</li>
                          ))}
                        </ul>
                      </div>
                    </div>
                  )}

                  <div className="insights-article-footer">
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      aria-expanded={isOpen}
                      aria-controls={isOpen ? contentId : undefined}
                      onClick={() => toggleArticle(article.id)}
                    >
                      {isOpen ? "Thu gọn bài viết" : "Đọc chi tiết phân tích"}
                    </button>

                    <Link
                      to={`/services/${encodeURIComponent(article.relatedServiceCode)}`}
                      className="home-service-link"
                      aria-label={`Xem dịch vụ liên quan ${article.relatedServiceLabel}`}
                    >
                      <span>Dịch vụ liên quan</span>
                    </Link>
                  </div>
                </article>
              );
            })}
          </div>

          <p className="home-insight-note">
            Lưu ý biên tập: Toàn bộ nội dung trong chuyên mục Insights là tài liệu chia sẻ phương pháp luận tiếp thị và phân tích dữ liệu (lưu cục bộ trên website công khai, không phải dữ liệu CMS hay tình huống khách hàng giả lập).
          </p>
        </div>
      </section>

      {/* Section 5: Decision-making & Data Transparency */}
      <section className="home-band home-band-ink" aria-labelledby="insights-transparency-heading">
        <div className="home-inner">
          <div className="home-section-head">
            <div>
              <h2 id="insights-transparency-heading" className="home-section-title">
                Nguyên tắc minh bạch dữ liệu trong hỗ trợ ra quyết định
              </h2>
              <p className="home-section-lead">
                Dữ liệu chỉ thực sự giúp ích cho quản trị khi đi kèm sự thừa nhận thẳng thắn về phạm vi đo lường, sai số mô hình và ranh giới giữa tương quan với nhân quả.
              </p>
            </div>
          </div>

          <div className="insights-transparency-grid">
            {DATA_TRANSPARENCY_PRINCIPLES.map((item) => (
              <article key={item.title} className="insights-transparency-item">
                <h3>{item.title}</h3>
                <p>{item.detail}</p>
              </article>
            ))}
          </div>
        </div>
      </section>

      {/* Section 6: Consultation CTA */}
      <section className="home-band home-band-cobalt" aria-labelledby="insights-cta-heading">
        <div className="home-inner home-cta-box">
          <div>
            <h2 id="insights-cta-heading" className="home-section-title">
              Cần rà soát cấu trúc đo lường và hiệu suất ngân sách cho doanh nghiệp?
            </h2>
            <p className="home-section-lead">
              Đặt lịch trao đổi theo nhóm giải pháp quan tâm hoặc gửi câu hỏi trực tiếp cho đội ngũ chuyên môn NTX — hoàn toàn công khai, không cần tạo tài khoản.
            </p>
          </div>

          <div className="home-cta-actions">
            <Link to="/consultation" className="btn btn-accent home-hero-btn-lg">
              Đặt lịch trao đổi chuyên môn
            </Link>
            <Link to="/contact" className="btn home-btn-on-dark-outline home-hero-btn-lg">
              Gửi liên hệ chung
            </Link>
          </div>
        </div>
      </section>
    </div>
  );
};

export default InsightsPage;
