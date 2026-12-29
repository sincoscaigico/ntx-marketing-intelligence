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
  { key: "eda", label: "Phân tích chiến dịch" },
  { key: "clustering", label: "Phân nhóm hiệu suất" },
  { key: "ml", label: "Dự báo hiệu suất" },
  { key: "decision", label: "Mô phỏng ngân sách" },
  { key: "crm", label: "CRM & Bảo mật" },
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
    impactBadge: "Tới 2,99x ROAS",
    title: "Đo lường & tối ưu hiệu quả chiến dịch đa kênh theo từng tuần",
    summary:
      "Tổng hợp dữ liệu quảng cáo xuyên suốt 52 tuần để so sánh trực tiếp tầng phễu, chiến lược nhắm lại, thông điệp và tệp khách hàng theo ROAS và CPA thực tế.",
    tags: ["Hiệu suất chiến dịch", "52 tuần liên tục"],
    metrics: [
      { value: "2,99x", label: "ROAS nhóm nhắm lại động" },
      { value: "52 tuần", label: "Theo dõi hiệu suất liên tục" },
    ],
    visualVariantClass: "ntx-project-visual-eda",
    visualChart: (
      <svg viewBox="0 0 260 76" width="100%" height="76" fill="none" aria-hidden="true">
        <line x1="10" y1="68" x2="248" y2="68" stroke="#d6c8b0" strokeWidth="1" />
        <rect x="18" y="42" width="26" height="26" rx="5" fill="#cbd5e1" />
        <rect x="62" y="32" width="26" height="36" rx="5" fill="#94a3b8" />
        <rect x="106" y="24" width="26" height="44" rx="5" fill="#0f766e" fillOpacity="0.72" />
        <rect x="150" y="16" width="26" height="52" rx="5" fill="#d97706" fillOpacity="0.82" />
        <rect x="194" y="10" width="26" height="58" rx="5" fill="#b45309" />
        <polyline
          points="31,37 75,27 119,19 163,12 207,6 242,4"
          stroke="#0f172a"
          strokeWidth="2.2"
          strokeLinecap="round"
        />
        <circle cx="207" cy="6" r="3.5" fill="#b45309" stroke="#ffffff" strokeWidth="1.5" />
      </svg>
    ),
  },
  {
    id: "proj-cluster-02",
    category: "clustering",
    impactBadge: "4 nhóm hiệu suất",
    title: "Phân nhóm chiến dịch sinh lời cao & phát hiện ngân sách kém hiệu quả",
    summary:
      "Tách bạch các nhóm chiến dịch mang lại chuyển đổi và hoàn vốn vượt trội khỏi nhóm cần điều chỉnh thông điệp, giúp đội ngũ tập trung ngân sách đúng chỗ.",
    tags: ["Phân nhóm chiến dịch", "Tối ưu thông điệp"],
    metrics: [
      { value: "4 nhóm", label: "Đối chiếu Nhắm lại × Nội dung" },
      { value: "$193,92", label: "Chi phí chuyển đổi (CPA) gộp" },
    ],
    visualVariantClass: "ntx-project-visual-cluster",
    visualChart: (
      <svg viewBox="0 0 260 76" width="100%" height="76" fill="none" aria-hidden="true">
        <line x1="12" y1="68" x2="248" y2="68" stroke="#d6c8b0" strokeWidth="1" />
        <line x1="130" y1="8" x2="130" y2="68" stroke="#d6c8b0" strokeDasharray="3 3" strokeWidth="1" />
        <circle cx="56" cy="46" r="15" fill="#0f766e" fillOpacity="0.16" stroke="#0f766e" strokeWidth="1.5" />
        <circle cx="62" cy="41" r="6.5" fill="#0f766e" />
        <circle cx="132" cy="26" r="19" fill="#d97706" fillOpacity="0.18" stroke="#b45309" strokeWidth="1.6" />
        <circle cx="136" cy="24" r="8" fill="#b45309" />
        <circle cx="206" cy="42" r="14" fill="#1e3a8a" fillOpacity="0.14" stroke="#1e3a8a" strokeWidth="1.5" />
        <circle cx="203" cy="40" r="6.5" fill="#1e3a8a" />
      </svg>
    ),
  },
  {
    id: "proj-ml-03",
    category: "ml",
    impactBadge: "Dự báo minh bạch",
    title: "Dự báo lượt chuyển đổi & ROAS kèm giải thích rõ yếu tố tác động",
    summary:
      "Ước lượng trước hiệu quả cho chiến dịch mới lẫn xu hướng tuần kế tiếp, đồng thời chỉ rõ yếu tố nào đang kéo tăng hoặc làm giảm tỷ suất hoàn vốn.",
    tags: ["Dự báo hiệu suất", "Giải thích nguyên nhân"],
    metrics: [
      { value: "2 kịch bản", label: "Chiến dịch mới & tuần kế tiếp" },
      { value: "Minh bạch", label: "Chỉ rõ đóng góp từng yếu tố" },
    ],
    visualVariantClass: "ntx-project-visual-ml",
    visualChart: (
      <svg viewBox="0 0 260 76" width="100%" height="76" fill="none" aria-hidden="true">
        <line x1="12" y1="68" x2="248" y2="68" stroke="#d6c8b0" strokeWidth="1" />
        <path
          d="M140 30 C 180 14, 215 10, 246 6 L 246 24 C 215 26, 180 28, 140 30 Z"
          fill="#d97706"
          fillOpacity="0.18"
        />
        <path
          d="M14 58 C 60 52, 95 44, 140 30 C 180 18, 215 16, 246 11"
          stroke="#b45309"
          strokeWidth="2.8"
          strokeLinecap="round"
        />
        <circle cx="140" cy="30" r="4.5" fill="#ffffff" stroke="#b45309" strokeWidth="2.2" />
        <circle cx="246" cy="11" r="4.5" fill="#0f766e" stroke="#ffffff" strokeWidth="1.5" />
      </svg>
    ),
  },
  {
    id: "proj-decision-04",
    category: "decision",
    impactBadge: "Mô phỏng & Hòa vốn",
    title: "Mô phỏng phương án phân bổ ngân sách & cảnh báo rủi ro trước khi chi",
    summary:
      "So sánh song song đến 6 kịch bản đầu tư, tự động tính ngưỡng ROAS hòa vốn theo biên lợi nhuận gộp và gắn cảnh báo khi ngân sách vượt vùng an toàn.",
    tags: ["Mô phỏng ngân sách", "Điểm hòa vốn"],
    metrics: [
      { value: "2–6 phương án", label: "Đối chiếu song song trực quan" },
      { value: "Tự động", label: "Tính hòa vốn & cảnh báo rủi ro" },
    ],
    visualVariantClass: "ntx-project-visual-decision",
    visualChart: (
      <svg viewBox="0 0 260 76" width="100%" height="76" fill="none" aria-hidden="true">
        <rect x="16" y="14" width="186" height="12" rx="6" fill="#b45309" />
        <rect x="16" y="34" width="142" height="12" rx="6" fill="#0f766e" />
        <rect x="16" y="54" width="96" height="12" rx="6" fill="#94a3b8" />
        <line x1="158" y1="6" x2="158" y2="70" stroke="#0f172a" strokeDasharray="4 3" strokeWidth="1.6" />
      </svg>
    ),
  },
  {
    id: "proj-crm-05",
    category: "crm",
    impactBadge: "CRM B2B & Bảo mật",
    title: "Liên thông yêu cầu tư vấn từ website vào quy trình chăm sóc CRM B2B",
    summary:
      "Tự động tiếp nhận khách hàng tiềm năng, chấm điểm ưu tiên chăm sóc theo SLA, phân công phụ trách minh bạch và bảo vệ dữ liệu khách hàng theo vai trò.",
    tags: ["Quản trị khách hàng", "Bảo mật phân quyền"],
    metrics: [
      { value: "8 bước", label: "Quy trình chăm sóc khách hàng" },
      { value: "2 tầng", label: "Che thông tin theo vai trò" },
    ],
    visualVariantClass: "ntx-project-visual-crm",
    visualChart: (
      <svg viewBox="0 0 260 76" width="100%" height="76" fill="none" aria-hidden="true">
        <rect x="14" y="18" width="64" height="38" rx="8" fill="#ffffff" stroke="#1e3a8a" strokeWidth="1.5" />
        <rect x="98" y="18" width="64" height="38" rx="8" fill="#fef3c7" stroke="#b45309" strokeWidth="1.5" />
        <rect x="182" y="18" width="64" height="38" rx="8" fill="#ccfbf1" stroke="#0f766e" strokeWidth="1.5" />
        <path d="M78 37h20M162 37h20" stroke="#64748b" strokeWidth="2" strokeLinecap="round" />
      </svg>
    ),
  },
  {
    id: "proj-eda-06",
    category: "eda",
    impactBadge: "Chuẩn hóa dữ liệu",
    title: "Kiểm tra & chuẩn hóa dữ liệu chiến dịch tự động trước khi phân tích",
    summary:
      "Tự động rà soát định dạng, phát hiện bất thường số liệu và đối chiếu chỉ số ROAS, CPA, CTR để mọi báo cáo quản trị luôn nhất quán và tin cậy.",
    tags: ["Kiểm soát chất lượng", "Tự động hóa"],
    metrics: [
      { value: "100%", label: "Kiểm tra tự động khi nhập tệp" },
      { value: "9 giải pháp", label: "Đồng bộ hệ sinh thái NTX" },
    ],
    visualVariantClass: "ntx-project-visual-quality",
    visualChart: (
      <svg viewBox="0 0 260 76" width="100%" height="76" fill="none" aria-hidden="true">
        <line x1="12" y1="68" x2="248" y2="68" stroke="#d6c8b0" strokeWidth="1" />
        <polyline
          points="14,52 56,46 98,48 140,26 182,28 224,14 246,16"
          stroke="#0f766e"
          strokeWidth="2.6"
          strokeLinecap="round"
        />
        <polyline
          points="14,62 56,58 98,55 140,46 182,42 224,36 246,34"
          stroke="#b45309"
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
              <span>DỰ ÁN &amp; GIẢI PHÁP ỨNG DỤNG</span>
              <span className="ntx-hero-badge-sep" aria-hidden="true">|</span>
              <span className="ntx-hero-badge-sub">NTX Case Studies</span>
            </div>

            <h1 id="projects-hero-heading" className="ntx-hero-headline ntx-reveal ntx-delay-1">
              Dấu ấn hiệu quả bằng{" "}
              <span className="ntx-hero-highlight">con số thực tế</span> &amp; quy trình minh bạch.
            </h1>

            <p className="ntx-hero-subtitle ntx-reveal ntx-delay-2">
              Khám phá cách NTX giúp doanh nghiệp đo lường hiệu quả quảng cáo, dự báo doanh thu, mô phỏng ngân sách trước khi chi và quản trị phễu khách hàng B2B trên một nền tảng thống nhất.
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
                <span>Xem Các Hạng Mục</span>
                <span className="ntx-arrow-icon" aria-hidden="true">
                  <svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                    <path d="M10 4v12M5 11l5 5 5-5" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                </span>
              </a>
              <Link to="/lien-he" className="ntx-btn-outline-navy">
                Đặt Lịch Tư Vấn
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
                Các hạng mục giải pháp &amp; ứng dụng tiêu biểu tại NTX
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
