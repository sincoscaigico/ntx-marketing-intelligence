import React from "react";
import { Link } from "react-router-dom";

interface CompactServiceItem {
  readonly title: string;
  readonly copy: string;
  readonly to: string;
  readonly icon: React.ReactNode;
}

const ARROW_RIGHT_ICON = (
  <span className="ntx-arrow-icon" aria-hidden="true">
    <svg width="15" height="15" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
      <path d="M4 10h12M11 5l5 5-5 5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  </span>
);

const COMPACT_SERVICES: readonly CompactServiceItem[] = [
  {
    title: "Gom nhóm cấu hình chiến dịch",
    copy: "Phân cụm tự động các cấu hình có hành vi chi tiêu và hiệu suất chuyển đổi tương đồng.",
    to: "/du-an?tab=clustering",
    icon: (
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" aria-hidden="true">
        <circle cx="7" cy="7" r="3" />
        <circle cx="17" cy="7" r="3" />
        <circle cx="12" cy="17" r="3" />
        <path d="M9.5 8.5l2 5.5M14.5 8.5l-2 5.5" strokeLinecap="round" />
      </svg>
    ),
  },
  {
    title: "Quản lý khách hàng (CRM)",
    copy: "Theo dõi xuyên suốt khách hàng tiềm năng, hồ sơ doanh nghiệp, lịch chăm sóc và lịch hẹn.",
    to: "/services/DIGITAL_TRANSFORMATION",
    icon: (
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" aria-hidden="true">
        <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" strokeLinecap="round" />
        <circle cx="9" cy="7" r="4" />
        <path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75" strokeLinecap="round" />
      </svg>
    ),
  },
  {
    title: "Phân quyền bảo mật dữ liệu",
    copy: "Kiểm soát truy cập độc lập theo 4 vai trò nghiệp vụ kèm nhật ký hoạt động minh bạch.",
    to: "/du-an?tab=crm",
    icon: (
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" aria-hidden="true">
        <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" strokeLinejoin="round" />
        <path d="M9 12l2 2 4-4" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    ),
  },
  {
    title: "Tư vấn tối ưu phễu",
    copy: "Chuẩn hóa điểm chạm chuyển đổi từ chiến dịch quảng cáo đến luồng tiếp nhận tư vấn B2B.",
    to: "/services/WEB_DESIGN",
    icon: (
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" aria-hidden="true">
        <polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3" strokeLinejoin="round" />
      </svg>
    ),
  },
  {
    title: "Chuẩn hóa dữ liệu CSV",
    copy: "Đối soát cấu trúc bảng, phát hiện giá trị bất thường và đồng bộ chuỗi dữ liệu hàng tuần.",
    to: "/services/MARKETING_ANALYTICS",
    icon: (
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" aria-hidden="true">
        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" strokeLinejoin="round" />
        <polyline points="14 2 14 8 20 8" strokeLinejoin="round" />
        <path d="M8 13h8M8 17h5" strokeLinecap="round" />
      </svg>
    ),
  },
  {
    title: "Báo cáo điều hành",
    copy: "Tổng hợp chỉ số cốt lõi theo từng vai trò giúp ban lãnh đạo ra quyết định nhanh và sát thực tế.",
    to: "/services/DIGITAL_MARKETING",
    icon: (
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" aria-hidden="true">
        <rect x="3" y="3" width="18" height="18" rx="2" />
        <path d="M3 9h18M9 21V9" />
      </svg>
    ),
  },
];

export const HomeServicesSection: React.FC = () => {
  return (
    <section
      id="bento-dich-vu"
      className="ntx-bento-section"
      aria-labelledby="home-services-heading"
    >
      <div className="ntx-bento-inner">
        <div className="home-section-head">
          <div>
            <h2 id="home-services-heading" className="home-section-title">
              Từ phân tích đa chiều, dự báo hiệu quả đến mô phỏng ngân sách
            </h2>
            <p className="home-section-lead">
              Mỗi quyết định phân bổ ngân sách được đặt trên chuỗi dữ liệu chuẩn hóa, mô hình dự báo có giải thích và luồng quản trị khách hàng liền mạch.
            </p>
          </div>
          <Link to="/services" className="ntx-btn-outline-navy">
            <span>Xem trọn bộ 9 dịch vụ</span>
            {ARROW_RIGHT_ICON}
          </Link>
        </div>

        {/* 3 Featured Bento Cards with Live Product Previews */}
        <div className="ntx-featured-grid">
          {/* Card 1: Phân tích chiến dịch đa chiều (BI) */}
          <article className="ntx-bento-card ntx-reveal ntx-delay-1">
            <div className="ntx-mockup-box" aria-hidden="true">
              <div className="ntx-mockup-topbar">
                <div className="ntx-mockup-dots">
                  <span />
                  <span />
                  <span />
                </div>
                <span className="mono">BI · 52 tuần quan sát</span>
              </div>
              <div className="ntx-mockup-kpi-row">
                <div>
                  <div className="ntx-mockup-kpi-label">ROAS gộp lịch sử</div>
                  <div className="mono ntx-mockup-kpi-primary">
                    2,42x <span className="ntx-mockup-kpi-delta">Dynamic 2,99x</span>
                  </div>
                </div>
                <div className="ntx-mockup-kpi-right">
                  <div className="ntx-mockup-kpi-label">CPA gộp</div>
                  <div className="mono ntx-mockup-kpi-secondary">$193,92</div>
                </div>
              </div>
              <svg viewBox="0 0 280 86" width="100%" height="86" fill="none" aria-hidden="true">
                <line x1="0" y1="74" x2="280" y2="74" stroke="var(--public-rule-dark)" />
                <rect x="12" y="44" width="22" height="30" rx="4" fill="var(--chart-series-blue-soft)" />
                <rect x="52" y="34" width="22" height="40" rx="4" fill="var(--chart-series-blue-soft)" />
                <rect x="92" y="38" width="22" height="36" rx="4" fill="var(--chart-series-blue)" />
                <rect x="132" y="24" width="22" height="50" rx="4" fill="var(--chart-series-blue)" />
                <rect x="172" y="18" width="22" height="56" rx="4" fill="var(--chart-series-amber-light)" />
                <rect x="212" y="12" width="22" height="62" rx="4" fill="var(--chart-series-amber)" />
                <rect x="248" y="8" width="22" height="66" rx="4" fill="var(--chart-series-teal)" />
                <polyline
                  points="23,40 63,31 103,35 143,21 183,15 223,10 259,6"
                  stroke="var(--chart-series-amber-pale)"
                  strokeWidth="2.4"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            </div>

            <div className="ntx-bento-card-copy">
              <h3 className="ntx-bento-card-title">Phân tích chiến dịch đa chiều (BI)</h3>
              <p className="ntx-bento-card-desc">
                Biểu đồ ROI, CPA, ROAS và chuỗi chi tiêu tuần trực quan theo từng tầng phễu, định dạng sáng tạo và nhóm đối tượng mục tiêu.
              </p>
            </div>

            <Link to="/services/MARKETING_ANALYTICS" className="ntx-bento-card-link">
              <span>Khám phá phân tích BI</span>
              {ARROW_RIGHT_ICON}
            </Link>
          </article>

          {/* Card 2: Dự báo hiệu quả & Giải thích */}
          <article className="ntx-bento-card ntx-reveal ntx-delay-2">
            <div className="ntx-mockup-box" aria-hidden="true">
              <div className="ntx-mockup-topbar">
                <div className="ntx-mockup-dots">
                  <span />
                  <span />
                  <span />
                </div>
                <span className="mono">ML &amp; giải thích yếu tố</span>
              </div>
              <div className="ntx-mockup-bars">
                <div className="ntx-mockup-bar-item">
                  <div className="ntx-mockup-bar-meta">
                    <span>Cơ chế Retargeting (dẫn dắt ROAS)</span>
                    <span className="mono ntx-mockup-val-amber">Cao nhất</span>
                  </div>
                  <div className="ntx-mockup-track">
                    <div className="ntx-mockup-fill ntx-mockup-fill-amber ntx-w-84" />
                  </div>
                </div>
                <div className="ntx-mockup-bar-item">
                  <div className="ntx-mockup-bar-meta">
                    <span>Định dạng Creative (dẫn dắt chuyển đổi)</span>
                    <span className="mono ntx-mockup-val-teal">Mạnh</span>
                  </div>
                  <div className="ntx-mockup-track">
                    <div className="ntx-mockup-fill ntx-mockup-fill-teal ntx-w-68" />
                  </div>
                </div>
                <div className="ntx-mockup-bar-item">
                  <div className="ntx-mockup-bar-meta">
                    <span>Quy mô tệp đối tượng &amp; Tầng phễu</span>
                    <span className="mono ntx-mockup-val-blue">Bổ trợ</span>
                  </div>
                  <div className="ntx-mockup-track">
                    <div className="ntx-mockup-fill ntx-mockup-fill-blue ntx-w-48" />
                  </div>
                </div>
              </div>
              <div className="ntx-mockup-footer-row">
                <span>Phương pháp kiểm định</span>
                <span className="mono ntx-mockup-val-pale">Minh bạch 100% quy gán</span>
              </div>
            </div>

            <div className="ntx-bento-card-copy">
              <h3 className="ntx-bento-card-title">Dự báo hiệu quả &amp; Giải thích</h3>
              <p className="ntx-bento-card-desc">
                Dự báo xu hướng chuyển đổi, ROAS và bóc tách rõ mức độ đóng góp của từng yếu tố nhắm mục tiêu &amp; sáng tạo.
              </p>
            </div>

            <Link to="/services/PAID_ADS" className="ntx-bento-card-link">
              <span>Xem năng lực dự báo ML</span>
              {ARROW_RIGHT_ICON}
            </Link>
          </article>

          {/* Card 3: Mô phỏng kịch bản ngân sách */}
          <article className="ntx-bento-card ntx-reveal ntx-delay-3">
            <div className="ntx-mockup-box" aria-hidden="true">
              <div className="ntx-mockup-topbar">
                <div className="ntx-mockup-dots">
                  <span />
                  <span />
                  <span />
                </div>
                <span className="mono">Mô phỏng kịch bản</span>
              </div>
              <div className="ntx-mockup-slider-box">
                <div className="ntx-mockup-slider-meta">
                  <span>Ngân sách tuần mô phỏng</span>
                  <span className="mono ntx-mockup-val-amber">$240 → $360 / tuần</span>
                </div>
                <div className="ntx-mockup-slider-track">
                  <div className="ntx-mockup-slider-fill" />
                  <span className="ntx-mockup-slider-thumb" />
                </div>
              </div>
              <div className="ntx-mockup-outcome-grid">
                <div className="ntx-mockup-outcome ntx-mockup-outcome-teal">
                  <div className="ntx-mockup-outcome-lbl">ROAS dự kiến</div>
                  <div className="mono ntx-mockup-outcome-val">2,95x</div>
                </div>
                <div className="ntx-mockup-outcome ntx-mockup-outcome-amber">
                  <div className="ntx-mockup-outcome-lbl">Kiểm tra biên</div>
                  <div className="mono ntx-mockup-outcome-val-sm">TRONG BIÊN AN TOÀN</div>
                </div>
              </div>
            </div>

            <div className="ntx-bento-card-copy">
              <h3 className="ntx-bento-card-title">Mô phỏng kịch bản ngân sách</h3>
              <p className="ntx-bento-card-desc">
                Đối chiếu song song nhiều kịch bản phân bổ ngân sách, kiểm tra điểm hòa vốn và cảnh báo vượt biên trước khi giải ngân.
              </p>
            </div>

            <Link to="/du-an?tab=decision" className="ntx-bento-card-link">
              <span>Trải nghiệm kịch bản mẫu</span>
              {ARROW_RIGHT_ICON}
            </Link>
          </article>
        </div>

        {/* 6 Compact Bento Service Cards */}
        <div className="ntx-compact-grid">
          {COMPACT_SERVICES.map((item) => (
            <Link key={item.title} to={item.to} className="ntx-compact-card">
              <span className="ntx-compact-icon">{item.icon}</span>
              <div>
                <h3 className="ntx-compact-title">{item.title}</h3>
                <p className="ntx-compact-copy">{item.copy}</p>
              </div>
            </Link>
          ))}
        </div>
      </div>
    </section>
  );
};
