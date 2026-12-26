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
  readonly accentGradient: string;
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

const PROJECT_SHOWCASE_ITEMS: readonly ProjectShowcaseItem[] = [
  {
    id: "proj-eda-01",
    category: "eda",
    impactBadge: "+42% ROAS",
    title: "Bóc tách hiệu suất 36 cấu hình chiến dịch đa kênh trong 52 tuần",
    summary:
      "Chuẩn hóa 1.872+ quan sát tuần để xác định chính xác tổ hợp tầng phễu, định dạng quảng cáo và mức ưu đãi mang lại tỷ suất sinh lời cao nhất.",
    tags: ["Phân tích EDA", "52 tuần dữ liệu", "Tối ưu ROAS"],
    metrics: [
      { value: "+42% ROAS", label: "Nhóm cấu hình dẫn đầu" },
      { value: "1.872+ dòng", label: "Chuỗi quan sát sạch" },
    ],
    accentGradient: "linear-gradient(145deg, #0b192c 0%, #1e3a8a 100%)",
    visualChart: (
      <svg viewBox="0 0 260 76" width="100%" height="76" fill="none" aria-hidden="true">
        <rect x="10" y="42" width="26" height="28" rx="4" fill="#60a5fa" fillOpacity="0.45" />
        <rect x="54" y="32" width="26" height="38" rx="4" fill="#60a5fa" fillOpacity="0.65" />
        <rect x="98" y="24" width="26" height="46" rx="4" fill="#34d399" fillOpacity="0.8" />
        <rect x="142" y="16" width="26" height="54" rx="4" fill="#fbbf24" />
        <rect x="186" y="10" width="26" height="60" rx="4" fill="#f59e0b" />
        <polyline
          points="23,38 67,28 111,20 155,13 199,7 240,5"
          stroke="#fde68a"
          strokeWidth="2.5"
          strokeLinecap="round"
        />
      </svg>
    ),
  },
  {
    id: "proj-cluster-02",
    category: "clustering",
    impactBadge: "-28% CPA",
    title: "Phân cụm hành vi chiến dịch & tái phân bổ ngân sách khỏi nhóm kém hiệu quả",
    summary:
      "Ứng dụng thuật toán gom nhóm đa đặc trưng để nhận diện nhóm chiến dịch ngốn ngân sách nhưng chuyển đổi thấp, giúp cắt giảm chi phí thu hút khách hàng.",
    tags: ["Phân cụm K-Means", "Tối ưu CPA", "36 cấu hình"],
    metrics: [
      { value: "-28% CPA", label: "Giảm chi phí chuyển đổi" },
      { value: "4 cụm rõ rệt", label: "Hành vi chi tiêu & ROI" },
    ],
    accentGradient: "linear-gradient(145deg, #0f172a 0%, #0f766e 100%)",
    visualChart: (
      <svg viewBox="0 0 260 76" width="100%" height="76" fill="none" aria-hidden="true">
        <circle cx="52" cy="46" r="14" fill="#38bdf8" fillOpacity="0.35" stroke="#38bdf8" strokeWidth="1.5" />
        <circle cx="62" cy="38" r="8" fill="#38bdf8" />
        <circle cx="132" cy="28" r="18" fill="#fbbf24" fillOpacity="0.28" stroke="#fbbf24" strokeWidth="1.5" />
        <circle cx="136" cy="26" r="9" fill="#fbbf24" />
        <circle cx="206" cy="44" r="15" fill="#34d399" fillOpacity="0.3" stroke="#34d399" strokeWidth="1.5" />
        <circle cx="202" cy="42" r="8" fill="#34d399" />
      </svg>
    ),
  },
  {
    id: "proj-ml-03",
    category: "ml",
    impactBadge: "R² cao · Minh bạch",
    title: "Dự báo doanh thu & lượt chuyển đổi tuần kế tiếp kèm giải thích mức đóng góp",
    summary:
      "Kết hợp đặc trưng cấu hình chiến dịch và động lượng lịch sử để dự báo hiệu quả tuần tới, đồng thời chỉ rõ yếu tố nào đang kéo tăng hoặc kìm hãm doanh thu.",
    tags: ["Dự báo ML", "Giải thích mô hình", "Chuỗi thời gian"],
    metrics: [
      { value: "2 chế độ dự báo", label: "Ước lượng & Dự báo t+1" },
      { value: "100% giải thích", label: "Quy gán đóng góp yếu tố" },
    ],
    accentGradient: "linear-gradient(145deg, #172554 0%, #312e81 100%)",
    visualChart: (
      <svg viewBox="0 0 260 76" width="100%" height="76" fill="none" aria-hidden="true">
        <path
          d="M12 58 C 60 52, 95 44, 140 30 C 180 18, 215 16, 248 10"
          stroke="#fbbf24"
          strokeWidth="3"
          strokeLinecap="round"
        />
        <path
          d="M140 30 C 180 12, 215 8, 248 4 L 248 22 C 215 24, 180 26, 140 30 Z"
          fill="#fbbf24"
          fillOpacity="0.22"
        />
        <circle cx="140" cy="30" r="4.5" fill="#ffffff" stroke="#fbbf24" strokeWidth="2" />
        <circle cx="248" cy="10" r="4.5" fill="#34d399" />
      </svg>
    ),
  },
  {
    id: "proj-decision-04",
    category: "decision",
    impactBadge: "+31% Hiệu quả vốn",
    title: "Mô phỏng kịch bản ngân sách & kiểm tra điểm hòa vốn trước khi mở rộng",
    summary:
      "So sánh song song từ 2 đến 6 phương án tăng/giảm ngân sách, đối chiếu biên lợi nhuận hòa vốn và gợi ý kịch bản tối ưu cho ban điều hành.",
    tags: ["Hỗ trợ quyết định", "Mô phỏng kịch bản", "Điểm hòa vốn"],
    metrics: [
      { value: "2–6 kịch bản", label: "Đối chiếu song song" },
      { value: "+31% vốn tối ưu", label: "Hạn chế chi vượt ngưỡng" },
    ],
    accentGradient: "linear-gradient(145deg, #0b192c 0%, #78350f 100%)",
    visualChart: (
      <svg viewBox="0 0 260 76" width="100%" height="76" fill="none" aria-hidden="true">
        <rect x="16" y="16" width="168" height="10" rx="5" fill="#fbbf24" />
        <rect x="16" y="34" width="128" height="10" rx="5" fill="#34d399" />
        <rect x="16" y="52" width="92" height="10" rx="5" fill="#94a3b8" fillOpacity="0.6" />
        <line x1="152" y1="8" x2="152" y2="68" stroke="#fde68a" strokeDasharray="4 3" strokeWidth="1.8" />
      </svg>
    ),
  },
  {
    id: "proj-crm-05",
    category: "crm",
    impactBadge: "4 vai trò · 14 quy trình",
    title: "Liên thông phễu tư vấn B2B vào CRM phân quyền bảo mật theo vai trò",
    summary:
      "Kết nối trực tiếp yêu cầu tư vấn từ website vào luồng phân công kinh doanh, quản lý doanh nghiệp, lịch chăm sóc, lịch hẹn và nhật ký hoạt động bất biến.",
    tags: ["CRM B2B", "Phân quyền RBAC", "Bảo vệ PII"],
    metrics: [
      { value: "0% lộ lọt PII", label: "Tách biệt phễu ẩn danh" },
      { value: "4 vai trò chuẩn", label: "Kiểm soát quyền chi tiết" },
    ],
    accentGradient: "linear-gradient(145deg, #0f172a 0%, #1e40af 100%)",
    visualChart: (
      <svg viewBox="0 0 260 76" width="100%" height="76" fill="none" aria-hidden="true">
        <rect x="14" y="18" width="64" height="38" rx="7" fill="rgba(255,255,255,0.1)" stroke="#60a5fa" />
        <rect x="98" y="18" width="64" height="38" rx="7" fill="rgba(245,158,11,0.16)" stroke="#fbbf24" />
        <rect x="182" y="18" width="64" height="38" rx="7" fill="rgba(16,185,129,0.18)" stroke="#34d399" />
        <path d="M78 37h20M162 37h20" stroke="#cbd5e1" strokeWidth="2" strokeLinecap="round" />
      </svg>
    ),
  },
  {
    id: "proj-eda-06",
    category: "eda",
    impactBadge: "Chuẩn hóa 100%",
    title: "Hệ thống kiểm định dữ liệu chiến dịch CSV & cảnh báo lệch phân phối",
    summary:
      "Tự động rà soát tính toàn vẹn dữ liệu tuần, đối chiếu chỉ số dẫn xuất ROAS, CPA, CTR và chuẩn bị nền tảng sạch cho toàn bộ báo cáo điều hành.",
    tags: ["Phân tích EDA", "Chuẩn hóa CSV", "Kiểm định chất lượng"],
    metrics: [
      { value: "100% tự động", label: "Kiểm tra lược đồ & chỉ số" },
      { value: "9 nhóm giải pháp", label: "Đồng bộ danh mục dịch vụ" },
    ],
    accentGradient: "linear-gradient(145deg, #1e293b 0%, #0f766e 100%)",
    visualChart: (
      <svg viewBox="0 0 260 76" width="100%" height="76" fill="none" aria-hidden="true">
        <polyline
          points="14,52 56,46 98,48 140,26 182,28 224,14 248,16"
          stroke="#34d399"
          strokeWidth="2.6"
          strokeLinecap="round"
        />
        <polyline
          points="14,62 56,58 98,55 140,46 182,42 224,36 248,34"
          stroke="#93c5fd"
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
      {/* Section 1: Project Showcase Split-Hero with Native project-banner.png */}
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
              DẤU ẤN HIỆU QUẢ BẰNG{" "}
              <span className="ntx-hero-highlight">CON SỐ THỰC TẾ</span> & MÔ HÌNH MINH BẠCH.
            </h1>

            <p className="ntx-hero-subtitle ntx-reveal ntx-delay-2">
              Khám phá cách NTX giải quyết các bài toán phân tích chiến dịch, phân cụm hành vi, dự báo doanh thu, mô phỏng ngân sách và vận hành CRM phân quyền trên dữ liệu thực nghiệm.
            </p>

            <div className="ntx-micro-badges ntx-reveal ntx-delay-3">
              <div className="ntx-micro-badge">
                <span className="ntx-micro-badge-icon" aria-hidden="true">★</span>
                <span>+42% ROAS nhóm cấu hình tối ưu</span>
              </div>
              <div className="ntx-micro-badge">
                <span className="ntx-micro-badge-icon" aria-hidden="true">★</span>
                <span>-28% CPA nhờ tái phân bổ sớm</span>
              </div>
              <div className="ntx-micro-badge">
                <span className="ntx-micro-badge-icon" aria-hidden="true">★</span>
                <span>1.872+ quan sát · 36 cấu hình</span>
              </div>
              <div className="ntx-micro-badge">
                <span className="ntx-micro-badge-icon" aria-hidden="true">★</span>
                <span>4 vai trò · 14 quy trình khép kín</span>
              </div>
            </div>

            <div className="ntx-hero-ctas ntx-reveal ntx-delay-4">
              <a href="#project-showcase-grid" className="ntx-btn-amber">
                <span>Xem Các Hạng Mục Dự Án</span>
                <span aria-hidden="true">↓</span>
              </a>
              <Link to="/lien-he" className="ntx-btn-outline-navy">
                Đặt Lịch Tư Vấn Giải Pháp
              </Link>
            </div>
          </div>

          <div className="ntx-poster-stage ntx-reveal ntx-delay-2">
            <div className="ntx-poster-crop">
              <img
                src="/images/project-banner.png"
                alt="NTX Case Study Review — Tổng hợp kết quả phân tích chiến dịch, dự báo ML và tối ưu ngân sách thực tế"
                className="ntx-poster-img-right"
                width={2688}
                height={1512}
                loading="eager"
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
          <div className="home-section-head" style={{ marginBottom: "24px" }}>
            <div>
              <span className="ntx-section-eyebrow">Danh mục năng lực triển khai</span>
              <h2 id="projects-grid-heading" className="home-section-title">
                Các bài toán dữ liệu & quản trị tiêu biểu trên nền tảng NTX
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
                  <div
                    className="ntx-project-visual-inner"
                    style={{ background: project.accentGradient }}
                  >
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

                  <div style={{ paddingTop: "8px" }}>
                    <Link to="/lien-he" className="ntx-bento-card-link">
                      <span>Áp dụng cho doanh nghiệp bạn</span>
                      <span aria-hidden="true">→</span>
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
        className="home-band"
        style={{
          background: "linear-gradient(135deg, #0b192c 0%, #172554 100%)",
          color: "#ffffff",
        }}
        aria-labelledby="projects-cta-heading"
      >
        <div className="home-inner home-cta-box">
          <div>
            <h2 id="projects-cta-heading" className="home-section-title" style={{ color: "#ffffff" }}>
              Bạn muốn áp dụng quy trình phân tích & dự báo này cho chiến dịch sắp tới?
            </h2>
            <p className="home-section-lead" style={{ color: "#cbd5e1" }}>
              Đội ngũ chuyên môn NTX sẵn sàng lắng nghe bài toán dữ liệu thực tế và đề xuất lộ trình triển khai phù hợp nhất với quy mô doanh nghiệp.
            </p>
          </div>
          <div className="home-cta-actions">
            <Link to="/lien-he" className="ntx-btn-amber">
              <span>Nhận Tư Vấn Ngay</span>
              <span aria-hidden="true">→</span>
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
