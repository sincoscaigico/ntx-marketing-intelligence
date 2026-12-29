import React, { useMemo } from "react";
import { Link, useSearchParams } from "react-router-dom";

type ProjectFilterKey = "all" | "eda" | "clustering" | "ml" | "decision" | "crm";

interface FilterTabItem {
  readonly key: ProjectFilterKey;
  readonly label: string;
}

interface ProjectShowcaseItem {
  readonly id: string;
  readonly category: Exclude<ProjectFilterKey, "all">;
  readonly impactBadge: string;
  readonly title: string;
  readonly summary: string;
  readonly tags: readonly string[];
  readonly metrics: readonly { readonly value: string; readonly label: string }[];
  readonly visualVariantClass: string;
  readonly visualChart: React.ReactNode;
}

const FILTER_TABS: readonly FilterTabItem[] = [
  { key: "all", label: "Tất cả" },
  { key: "eda", label: "Phân tích EDA" },
  { key: "clustering", label: "Phân cụm" },
  { key: "ml", label: "Dự báo ML" },
  { key: "decision", label: "Hỗ trợ quyết định" },
  { key: "crm", label: "CRM & RBAC" },
];

const HERO_CHECK_ICON = (
  <svg width="13" height="13" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true">
    <path d="M4 10.5l4 4L16 6" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

const PROJECT_SHOWCASE_ITEMS: readonly ProjectShowcaseItem[] = [
  {
    id: "proj-eda-01",
    category: "eda",
    impactBadge: "2,99x ROAS · Dynamic",
    title: "Bóc tách hiệu suất 36 cấu hình chiến dịch trong 52 tuần liên tục",
    summary:
      "Chuẩn hóa 1.872 quan sát tuần để so sánh trực tiếp tầng phễu, cơ chế bám đuổi, định dạng sáng tạo và tệp đối tượng theo ROAS và CPA thực tế.",
    tags: ["Phân tích EDA", "52 tuần dữ liệu", "ROAS 2,42x gộp"],
    metrics: [
      { value: "2,99x ROAS", label: "Nhóm Dynamic Retargeting" },
      { value: "1.872 dòng", label: "Chuỗi quan sát chuẩn hóa" },
    ],
    visualVariantClass: "ntx-project-visual-eda",
    visualChart: (
      <svg viewBox="0 0 260 76" width="100%" height="76" fill="none" aria-hidden="true">
        <rect x="10" y="42" width="26" height="28" rx="4" fill="var(--chart-series-blue-soft)" />
        <rect x="54" y="32" width="26" height="38" rx="4" fill="var(--chart-series-blue)" />
        <rect x="98" y="24" width="26" height="46" rx="4" fill="var(--chart-series-teal)" />
        <rect x="142" y="16" width="26" height="54" rx="4" fill="var(--chart-series-amber-light)" />
        <rect x="186" y="10" width="26" height="60" rx="4" fill="var(--chart-series-amber)" />
        <polyline
          points="23,38 67,28 111,20 155,13 199,7 240,5"
          stroke="var(--chart-series-amber-pale)"
          strokeWidth="2.5"
          strokeLinecap="round"
        />
      </svg>
    ),
  },
  {
    id: "proj-cluster-02",
    category: "clustering",
    impactBadge: "K = 4 cụm hành vi",
    title: "Phân cụm cấu hình chiến dịch & nhận diện nhóm cần tối ưu lại ngân sách",
    summary:
      "Gom nhóm 36 cấu hình chiến dịch theo đặc trưng chi tiêu, chuyển đổi, CTR và ROAS nhằm tách rõ nhóm hiệu suất cao khỏi nhóm cần rà soát lại thông điệp.",
    tags: ["Phân cụm K-Means", "36 cấu hình", "Hồ sơ cụm"],
    metrics: [
      { value: "4 cụm rõ rệt", label: "Theo Retargeting × Creative" },
      { value: "$193,92 CPA", label: "CPA gộp toàn tập lịch sử" },
    ],
    visualVariantClass: "ntx-project-visual-cluster",
    visualChart: (
      <svg viewBox="0 0 260 76" width="100%" height="76" fill="none" aria-hidden="true">
        <circle cx="52" cy="46" r="14" fill="var(--chart-series-sky-soft)" stroke="var(--chart-series-sky)" strokeWidth="1.5" />
        <circle cx="62" cy="38" r="8" fill="var(--chart-series-sky)" />
        <circle cx="132" cy="28" r="18" fill="var(--chart-series-amber-soft)" stroke="var(--chart-series-amber-light)" strokeWidth="1.5" />
        <circle cx="136" cy="26" r="9" fill="var(--chart-series-amber-light)" />
        <circle cx="206" cy="44" r="15" fill="var(--chart-series-teal-soft)" stroke="var(--chart-series-teal)" strokeWidth="1.5" />
        <circle cx="202" cy="42" r="8" fill="var(--chart-series-teal)" />
      </svg>
    ),
  },
  {
    id: "proj-ml-03",
    category: "ml",
    impactBadge: "Ridge · Giải thích XAI",
    title: "Dự báo chuyển đổi & ROAS kèm quy gán hệ số tuyến tính minh bạch",
    summary:
      "Triển khai mô hình hồi quy Ridge ở hai chế độ ước lượng cấu hình và dự báo tuần kế tiếp (t+1), kèm quy gán từng biến và Permutation Importance.",
    tags: ["Dự báo ML", "Giải thích mô hình", "Chống rò rỉ dữ liệu"],
    metrics: [
      { value: "2 chế độ dự báo", label: "Ước lượng & Dự báo t+1" },
      { value: "100% giải thích", label: "Quy gán đóng góp yếu tố" },
    ],
    visualVariantClass: "ntx-project-visual-ml",
    visualChart: (
      <svg viewBox="0 0 260 76" width="100%" height="76" fill="none" aria-hidden="true">
        <path
          d="M12 58 C 60 52, 95 44, 140 30 C 180 18, 215 16, 248 10"
          stroke="var(--chart-series-amber-light)"
          strokeWidth="3"
          strokeLinecap="round"
        />
        <path
          d="M140 30 C 180 12, 215 8, 248 4 L 248 22 C 215 24, 180 26, 140 30 Z"
          fill="var(--chart-series-amber-soft)"
        />
        <circle cx="140" cy="30" r="4.5" fill="var(--color-surface)" stroke="var(--chart-series-amber-light)" strokeWidth="2" />
        <circle cx="248" cy="10" r="4.5" fill="var(--chart-series-teal)" />
      </svg>
    ),
  },
  {
    id: "proj-decision-04",
    category: "decision",
    impactBadge: "What-If & Hòa vốn",
    title: "Mô phỏng kịch bản ngân sách & cảnh báo vượt biên dữ liệu lịch sử",
    summary:
      "So sánh song song từ 2 đến 6 phương án cấu hình, tính điểm hòa vốn theo biên lợi nhuận gộp và tự động gắn cảnh báo khi ngân sách vượt dải quan sát.",
    tags: ["Hỗ trợ quyết định", "Mô phỏng What-If", "Điểm hòa vốn"],
    metrics: [
      { value: "2–6 kịch bản", label: "Đối chiếu song song" },
      { value: "$82–$446/tuần", label: "Biên ngân sách an toàn" },
    ],
    visualVariantClass: "ntx-project-visual-decision",
    visualChart: (
      <svg viewBox="0 0 260 76" width="100%" height="76" fill="none" aria-hidden="true">
        <rect x="16" y="16" width="168" height="10" rx="5" fill="var(--chart-series-amber-light)" />
        <rect x="16" y="34" width="128" height="10" rx="5" fill="var(--chart-series-teal)" />
        <rect x="16" y="52" width="92" height="10" rx="5" fill="var(--chart-series-muted)" />
        <line x1="152" y1="8" x2="152" y2="68" stroke="var(--chart-series-amber-pale)" strokeDasharray="4 3" strokeWidth="1.8" />
      </svg>
    ),
  },
  {
    id: "proj-crm-05",
    category: "crm",
    impactBadge: "4 vai trò · 14 quy trình",
    title: "Liên thông phễu tư vấn B2B vào CRM phân quyền bảo mật theo vai trò",
    summary:
      "Kết nối trực tiếp yêu cầu tư vấn từ website vào luồng phân công kinh doanh, quản lý doanh nghiệp, lịch chăm sóc, lịch hẹn và nhật ký kiểm toán bất biến.",
    tags: ["CRM B2B", "Phân quyền RBAC", "Bảo vệ PII"],
    metrics: [
      { value: "0% lộ lọt PII", label: "Tách biệt phễu ẩn danh" },
      { value: "4 vai trò · 27 quyền", label: "Kiểm soát truy cập chặt" },
    ],
    visualVariantClass: "ntx-project-visual-crm",
    visualChart: (
      <svg viewBox="0 0 260 76" width="100%" height="76" fill="none" aria-hidden="true">
        <rect x="14" y="18" width="64" height="38" rx="7" fill="var(--chart-node-blue-bg)" stroke="var(--chart-series-blue)" />
        <rect x="98" y="18" width="64" height="38" rx="7" fill="var(--chart-series-amber-soft)" stroke="var(--chart-series-amber-light)" />
        <rect x="182" y="18" width="64" height="38" rx="7" fill="var(--chart-series-teal-soft)" stroke="var(--chart-series-teal)" />
        <path d="M78 37h20M162 37h20" stroke="var(--chart-series-muted)" strokeWidth="2" strokeLinecap="round" />
      </svg>
    ),
  },
  {
    id: "proj-eda-06",
    category: "eda",
    impactBadge: "Kiểm định CSV tự động",
    title: "Hệ thống kiểm định dữ liệu chiến dịch CSV & đối chiếu nguồn dữ liệu",
    summary:
      "Tự động rà soát lược đồ cột, phát hiện giá trị bất thường, đối chiếu chỉ số dẫn xuất ROAS, CPA, CTR và lưu vết nguồn gốc bản ghi (lineage).",
    tags: ["Phân tích EDA", "Chuẩn hóa CSV", "Kiểm định chất lượng"],
    metrics: [
      { value: "100% tự động", label: "Kiểm tra lược đồ & biên" },
      { value: "9 nhóm giải pháp", label: "Đồng bộ danh mục dịch vụ" },
    ],
    visualVariantClass: "ntx-project-visual-quality",
    visualChart: (
      <svg viewBox="0 0 260 76" width="100%" height="76" fill="none" aria-hidden="true">
        <polyline
          points="14,52 56,46 98,48 140,26 182,28 224,14 248,16"
          stroke="var(--chart-series-teal)"
          strokeWidth="2.6"
          strokeLinecap="round"
        />
        <polyline
          points="14,62 56,58 98,55 140,46 182,42 224,36 248,34"
          stroke="var(--chart-series-blue)"
          strokeWidth="2"
          strokeDasharray="4 4"
          strokeLinecap="round"
        />
      </svg>
    ),
  },
];

const VALID_TABS = new Set<ProjectFilterKey>([
  "all",
  "eda",
  "clustering",
  "ml",
  "decision",
  "crm",
]);

export const ProjectsPage: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const rawTab = (searchParams.get("tab") ?? "all").toLowerCase() as ProjectFilterKey;
  const activeTab: ProjectFilterKey = VALID_TABS.has(rawTab) ? rawTab : "all";

  const visibleProjects = useMemo(() => {
    if (activeTab === "all") return PROJECT_SHOWCASE_ITEMS;
    return PROJECT_SHOWCASE_ITEMS.filter((item) => item.category === activeTab);
  }, [activeTab]);

  const handleSelectTab = (nextTab: ProjectFilterKey) => {
    if (nextTab === "all") {
      setSearchParams({}, { replace: true });
    } else {
      setSearchParams({ tab: nextTab }, { replace: true });
    }
  };

  return (
    <div>
      {/* Section 1: Project Showcase Split-Hero */}
      <section className="ntx-poster-hero" aria-labelledby="projects-hero-heading">
        <div className="ntx-poster-hero-inner">
          <div className="ntx-hero-copy">
            <div className="ntx-hero-badge ntx-reveal">
              <span className="ntx-hero-badge-dot" aria-hidden="true" />
              <span>DỰ ÁN & BẰNG CHỨNG THỰC NGHIỆM</span>
              <span className="ntx-hero-badge-sep" aria-hidden="true">|</span>
              <span className="ntx-hero-badge-sub">NTX Case Studies</span>
            </div>

            <h1 id="projects-hero-heading" className="ntx-hero-headline ntx-reveal ntx-delay-1">
              Dấu ấn hiệu quả bằng{" "}
              <span className="ntx-hero-highlight">con số thực tế</span> &amp; mô hình minh bạch.
            </h1>

            <p className="ntx-hero-subtitle ntx-reveal ntx-delay-2">
              Khám phá cách NTX giải quyết các bài toán phân tích chiến dịch, phân cụm hành vi, dự báo chuyển đổi, mô phỏng ngân sách và vận hành CRM phân quyền trên dữ liệu thực nghiệm.
            </p>

            <div className="ntx-micro-badges ntx-reveal ntx-delay-3">
              <div className="ntx-micro-badge">
                <span className="ntx-micro-badge-icon" aria-hidden="true">{HERO_CHECK_ICON}</span>
                <span>Tối ưu hiệu quả lên tới 2,99x ROAS</span>
              </div>
              <div className="ntx-micro-badge">
                <span className="ntx-micro-badge-icon" aria-hidden="true">{HERO_CHECK_ICON}</span>
                <span>Theo dõi hiệu suất minh bạch suốt 52 tuần</span>
              </div>
              <div className="ntx-micro-badge">
                <span className="ntx-micro-badge-icon" aria-hidden="true">{HERO_CHECK_ICON}</span>
                <span>Dự báo &amp; mô phỏng ngân sách trước khi chi</span>
              </div>
              <div className="ntx-micro-badge">
                <span className="ntx-micro-badge-icon" aria-hidden="true">{HERO_CHECK_ICON}</span>
                <span>Đồng bộ Marketing – CRM, bảo mật chặt chẽ</span>
              </div>
            </div>

            <div className="ntx-hero-ctas ntx-reveal ntx-delay-4">
              <a href="#project-showcase-grid" className="ntx-btn-amber">
                <span>Xem Các Hạng Mục Dự Án</span>
                <span className="ntx-arrow-icon" aria-hidden="true">
                  <svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                    <path d="M10 4v12M5 11l5 5 5-5" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                </span>
              </a>
              <Link to="/lien-he" className="ntx-btn-outline-navy">
                Đặt Lịch Tư Vấn Giải Pháp
              </Link>
            </div>
          </div>

          <div className="ntx-poster-stage ntx-reveal ntx-delay-2">
            <div className="ntx-poster-crop">
              <img
                src="/images/project-banner-stage.webp"
                alt="NTX Case Study Review — Tổng hợp kết quả phân tích chiến dịch, dự báo ML và mô phỏng ngân sách"
                className="ntx-poster-img"
                width={1100}
                height={1204}
                loading="eager"
                decoding="async"
              />
            </div>
          </div>
        </div>
      </section>

      {/* Section 2: Pill Tabs Filter & Interactive Project Card Grid */}
      <section
        id="project-showcase-grid"
        className="ntx-bento-section"
        aria-labelledby="projects-grid-heading"
      >
        <div className="ntx-bento-inner">
          <div className="home-section-head ntx-section-head-compact">
            <div>
              <h2 id="projects-grid-heading" className="home-section-title">
                Các bài toán dữ liệu &amp; quản trị tiêu biểu trên nền tảng NTX
              </h2>
            </div>
          </div>

          <div className="ntx-pill-tabs" role="tablist" aria-label="Lọc dự án theo nhóm chuyên môn">
            {FILTER_TABS.map((tab) => {
              const isSelected = activeTab === tab.key;
              return (
                <button
                  key={tab.key}
                  type="button"
                  role="tab"
                  aria-selected={isSelected}
                  className={`ntx-pill-tab ${isSelected ? "active" : ""}`}
                  onClick={() => handleSelectTab(tab.key)}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>

          <div className="ntx-projects-grid">
            {visibleProjects.map((project) => (
              <article key={project.id} className="ntx-project-card ntx-reveal">
                <div className="ntx-project-visual-wrap">
                  <div className={`ntx-project-visual-inner ${project.visualVariantClass}`}>
                    <span className="ntx-project-impact-pill">{project.impactBadge}</span>
                    {project.visualChart}
                  </div>
                </div>

                <div className="ntx-project-body">
                  <div className="ntx-project-tags">
                    {project.tags.map((tag) => (
                      <span key={tag} className="ntx-project-tag">
                        {tag}
                      </span>
                    ))}
                  </div>

                  <h3 className="ntx-project-title">{project.title}</h3>
                  <p className="ntx-project-summary">{project.summary}</p>

                  <div className="ntx-project-metrics">
                    {project.metrics.map((m) => (
                      <div key={m.label}>
                        <span className="ntx-project-metric-val">{m.value}</span>
                        <span className="ntx-project-metric-lbl">{m.label}</span>
                      </div>
                    ))}
                  </div>

                  <div className="ntx-project-cta-wrap">
                    <Link to="/lien-he" className="ntx-bento-card-link">
                      <span>Áp dụng cho doanh nghiệp bạn</span>
                      <span className="ntx-arrow-icon" aria-hidden="true">
                        <svg width="15" height="15" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                          <path d="M4 10h12M11 5l5 5-5 5" strokeLinecap="round" strokeLinejoin="round" />
                        </svg>
                      </span>
                    </Link>
                  </div>
                </div>
              </article>
            ))}
          </div>
        </div>
      </section>

      {/* Section 3: Bottom CTA */}
      <section
        className="home-band home-band-cobalt"
        aria-labelledby="projects-cta-heading"
      >
        <div className="home-inner home-cta-box">
          <div>
            <h2 id="projects-cta-heading" className="home-section-title">
              Bạn muốn áp dụng quy trình phân tích &amp; dự báo này cho chiến dịch sắp tới?
            </h2>
            <p className="home-section-lead">
              Đội ngũ chuyên môn NTX sẵn sàng lắng nghe bài toán dữ liệu thực tế và đề xuất lộ trình triển khai phù hợp nhất với quy mô doanh nghiệp.
            </p>
          </div>
          <div className="home-cta-actions">
            <Link to="/lien-he" className="ntx-btn-amber">
              <span>Nhận Tư Vấn Ngay</span>
              <span className="ntx-arrow-icon" aria-hidden="true">
                <svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                  <path d="M4 10h12M11 5l5 5-5 5" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </span>
            </Link>
            <Link to="/services" className="btn home-btn-on-dark-outline home-hero-btn-lg">
              Xem 9 Dịch Vụ
            </Link>
          </div>
        </div>
      </section>
    </div>
  );
};

export default ProjectsPage;
