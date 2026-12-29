import React from "react";
import { Link } from "react-router-dom";
import { WORKFLOW_STAGES } from "./homeContent";
import { HomeServicesSection } from "./HomeServicesSection";

const HERO_MICRO_BADGES = [
  "Phân tích & Gom nhóm hành vi",
  "Dự báo Doanh thu & ROAS",
  "Mô phỏng Kịch bản tối ưu",
  "Đề xuất & Ra quyết định thông minh",
] as const;

const REALITY_STATS_BENTO = [
  {
    number: "9 giải pháp",
    title: "Hệ sinh thái tiếp thị số",
    desc: "Tích hợp từ phân tích dữ liệu, quảng cáo đa kênh, sáng tạo nội dung đến chuyển đổi số doanh nghiệp.",
  },
  {
    number: "3 lớp đối chiếu",
    title: "Minh bạch từng con số",
    desc: "Tách bạch dữ liệu thực tế, công thức hòa vốn và kịch bản dự báo để ban lãnh đạo dễ ra quyết định.",
  },
  {
    number: "Mô phỏng dự báo",
    title: "Thử nghiệm trước khi chi",
    desc: "So sánh song song nhiều phương án phân bổ ngân sách và cảnh báo sớm khi vượt vùng an toàn.",
  },
  {
    number: "Bảo mật 2 tầng",
    title: "Vận hành B2B khép kín",
    desc: "Quản trị yêu cầu tư vấn theo quy trình 8 bước và phân quyền chặt chẽ, bảo vệ dữ liệu khách hàng.",
  },
] as const;

export const HomePage: React.FC = () => (
  <div>
    {/* Section 1: Split-Hero with Optimized WebP Poster */}
    <section className="ntx-poster-hero" aria-labelledby="home-hero-heading">
      <div className="ntx-poster-hero-inner">
        <div className="ntx-hero-copy">
          <div className="ntx-hero-badge ntx-reveal">
            <span className="ntx-hero-badge-dot" aria-hidden="true" />
            <span>NTX — NUMBERS TO EXCELLENCE</span>
            <span className="ntx-hero-badge-sep" aria-hidden="true">|</span>
            <span className="ntx-hero-badge-sub">Nền Tảng Phân Tích & Dự Báo Marketing</span>
          </div>

          <h1 id="home-hero-heading" className="ntx-hero-headline ntx-reveal ntx-delay-1">
            Chi tiền quảng cáo thì dễ.{" "}
            <span className="ntx-hero-highlight">Biết đồng tiền nào sinh lời</span> mới khó.
          </h1>

          <p className="ntx-hero-subtitle ntx-reveal ntx-delay-2">
            Giải pháp dữ liệu thông minh: Tự động phân tích, dự báo ROAS và mô phỏng kịch bản ngân sách trước khi quyết định chi tiền.
          </p>

          <div className="ntx-micro-badges ntx-reveal ntx-delay-3" aria-label="4 năng lực cốt lõi của NTX">
            {HERO_MICRO_BADGES.map((label) => (
              <div key={label} className="ntx-micro-badge">
                <span className="ntx-micro-badge-icon" aria-hidden="true">
                  <svg width="13" height="13" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true">
                    <path d="M4 10.5l4 4L16 6" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                </span>
                <span>{label}</span>
              </div>
            ))}
          </div>

          <div className="ntx-hero-ctas ntx-reveal ntx-delay-4">
            <a href="#bento-dich-vu" className="ntx-btn-amber">
              <span>Khám Phá Giải Pháp</span>
              <span className="ntx-arrow-icon" aria-hidden="true">
                <svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                  <path d="M4 10h12M11 5l5 5-5 5" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </span>
            </a>
            <Link to="/lien-he" className="ntx-btn-outline-navy">
              Nhận Tư Vấn Miễn Phí
            </Link>
          </div>
        </div>

        <div className="ntx-poster-stage ntx-reveal ntx-delay-2">
          <div className="ntx-poster-crop">
            <img
              src="/images/hero-banner-stage.webp"
              alt="NTX — Nền tảng Phân tích, Dự báo ROAS và Mô phỏng Kịch bản Ngân sách Marketing"
              className="ntx-poster-img"
              width={1100}
              height={1213}
              loading="eager"
              decoding="async"
            />
          </div>
        </div>
      </div>
    </section>

    {/* Section 2: Bento Số liệu thực tế (4 High-Contrast Cards) */}
    <section className="ntx-stats-band" aria-label="Số liệu thực tế của nền tảng NTX">
      <div className="ntx-stats-bento">
        {REALITY_STATS_BENTO.map((stat) => (
          <article key={stat.title} className="ntx-stat-card">
            <span className="ntx-stat-number">{stat.number}</span>
            <h2 className="ntx-stat-title">{stat.title}</h2>
            <p className="ntx-stat-desc">{stat.desc}</p>
          </article>
        ))}
      </div>
    </section>

    {/* Section 3: Bento Grid Dịch vụ (9 Services: 3 Featured + 6 Compact) */}
    <HomeServicesSection />

    {/* Section 4: Lộ trình 5 bước triển khai thực chiến */}
    <section className="home-band home-band-paper" aria-labelledby="home-workflow-heading">
      <div className="home-inner">
        <div className="home-section-head">
          <div>
            <span className="ntx-section-eyebrow">Quy trình khép kín</span>
            <h2 id="home-workflow-heading" className="home-section-title">
              Năm bước biến dữ liệu thô thành quyết định ngân sách sinh lời
            </h2>
            <p className="home-section-lead">
              Quy trình phối hợp rõ ràng giúp ban lãnh đạo và đội ngũ tiếp thị thống nhất chuẩn đo lường, dự báo hiệu suất và kiểm soát rủi ro ngay từ đầu.
            </p>
          </div>
          <Link to="/du-an" className="ntx-btn-outline-navy">
            Xem dự án & kết quả thực tế →
          </Link>
        </div>

        <ol className="home-workflow-list">
          {WORKFLOW_STAGES.map((stage) => (
            <li key={stage.step} className="home-workflow-step">
              <span className="home-workflow-num">{stage.step}</span>
              <h3>{stage.title}</h3>
              <p>{stage.description}</p>
            </li>
          ))}
        </ol>
      </div>
    </section>

    {/* Section 5: Executive CTA Banner */}
    <section
      className="home-band home-band-cobalt"
      aria-labelledby="home-cta-heading"
    >
      <div className="home-inner home-cta-box">
        <div>
          <h2 id="home-cta-heading" className="home-section-title">
            Kiểm chứng kịch bản tăng trưởng trước khi giải ngân kỳ tiếp theo
          </h2>
          <p className="home-section-lead">
            Chia sẻ mục tiêu doanh thu, cấu trúc kênh đang chạy và mức ngân sách dự kiến — chuyên gia dữ liệu NTX sẽ cùng doanh nghiệp bạn xây dựng lộ trình tối ưu rõ ràng.
          </p>
        </div>

        <div className="home-cta-actions">
          <Link to="/lien-he" className="ntx-btn-amber">
            <span>Nhận Tư Vấn Miễn Phí</span>
            <span aria-hidden="true">→</span>
          </Link>
          <Link to="/du-an" className="btn home-btn-on-dark-outline home-hero-btn-lg">
            Xem Dự Án Thực Tế
          </Link>
        </div>
      </div>
    </section>
  </div>
);

export default HomePage;
