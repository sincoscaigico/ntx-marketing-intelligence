import React from "react";
import { Link } from "react-router-dom";

interface CompactServiceItem {
  readonly title: string;
  readonly copy: string;
  readonly to: string;
  readonly icon: React.ReactNode;
}

const COMPACT_SERVICES: readonly CompactServiceItem[] = [
  {
    title: "Gom nhóm cấu hình chiến dịch",
    copy: "Phân cụm tự động các cấu hình có hành vi chi tiêu và hiệu suất chuyển đổi tương đồng.",
    to: "/du-an?tab=clustering",
    icon: (
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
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
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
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
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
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
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3" strokeLinejoin="round" />
      </svg>
    ),
  },
  {
    title: "Chuẩn hóa dữ liệu CSV",
    copy: "Đối soát cấu trúc bảng, phát hiện giá trị bất thường và đồng bộ chuỗi dữ liệu hàng tuần.",
    to: "/services/MARKETING_ANALYTICS",
    icon: (
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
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
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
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
            <span className="ntx-section-eyebrow">Hệ sinh thái 9 giải pháp NTX</span>
            <h2 id="home-services-heading" className="home-section-title">
              Từ phân tích đa chiều, dự báo hiệu quả đến mô phỏng ngân sách
            </h2>
            <p className="home-section-lead">
              Mỗi quyết định phân bổ ngân sách được đặt trên chuỗi dữ liệu chuẩn hóa, mô hình dự báo có giải thích và luồng quản trị khách hàng liền mạch.
            </p>
          </div>
          <Link to="/services" className="ntx-btn-outline-navy">
            Xem trọn bộ 9 dịch vụ →
          </Link>
        </div>

        {/* 3 Featured Large Bento Cards with Rich UI Mockups */}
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
                <span className="mono">BI · 52 TUẦN QUAN SÁT</span>
              </div>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: "10px" }}>
                <div>
                  <div style={{ fontSize: "0.7rem", color: "#94a3b8" }}>ROAS trung bình kỳ</div>
                  <div className="mono" style={{ fontSize: "1.28rem", fontWeight: 800, color: "#fbbf24" }}>
                    3.84x <span style={{ fontSize: "0.74rem", color: "#34d399" }}>+18.4%</span>
                  </div>
                </div>
                <div style={{ textAlign: "right" }}>
                  <div style={{ fontSize: "0.7rem", color: "#94a3b8" }}>CPA tối ưu</div>
                  <div className="mono" style={{ fontSize: "1.02rem", fontWeight: 700, color: "#e2e8f0" }}>
                    -28%
                  </div>
                </div>
              </div>
              <svg viewBox="0 0 280 86" width="100%" height="86" fill="none">
                <line x1="0" y1="74" x2="280" y2="74" stroke="rgba(255,255,255,0.12)" />
                <rect x="12" y="44" width="22" height="30" rx="4" fill="#3b82f6" fillOpacity="0.45" />
                <rect x="52" y="34" width="22" height="40" rx="4" fill="#3b82f6" fillOpacity="0.55" />
                <rect x="92" y="38" width="22" height="36" rx="4" fill="#3b82f6" fillOpacity="0.55" />
                <rect x="132" y="24" width="22" height="50" rx="4" fill="#3b82f6" fillOpacity="0.7" />
                <rect x="172" y="18" width="22" height="56" rx="4" fill="#f59e0b" fillOpacity="0.85" />
                <rect x="212" y="12" width="22" height="62" rx="4" fill="#f59e0b" />
                <rect x="248" y="8" width="22" height="66" rx="4" fill="#10b981" />
                <polyline
                  points="23,40 63,31 103,35 143,21 183,15 223,10 259,6"
                  stroke="#fde68a"
                  strokeWidth="2.4"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            </div>

            <div>
              <h3 className="ntx-bento-card-title">Phân tích chiến dịch đa chiều (BI)</h3>
              <p className="ntx-bento-card-desc" style={{ marginTop: "8px" }}>
                Biểu đồ ROI, CPA, ROAS và chuỗi chi tiêu tuần trực quan theo từng tầng phễu, định dạng sáng tạo và nhóm đối tượng mục tiêu.
              </p>
            </div>

            <Link to="/services/MARKETING_ANALYTICS" className="ntx-bento-card-link">
              <span>Khám phá phân tích BI</span>
              <span aria-hidden="true">→</span>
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
                <span className="mono">ML & GIẢI THÍCH YẾU TỐ</span>
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: "9px", padding: "2px 0" }}>
                <div>
                  <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.73rem", marginBottom: "4px" }}>
                    <span style={{ color: "#e2e8f0" }}>Nhắm mục tiêu & Tầng phễu</span>
                    <span className="mono" style={{ color: "#fbbf24", fontWeight: 700 }}>+41.2% đóng góp</span>
                  </div>
                  <div style={{ height: "7px", background: "rgba(255,255,255,0.1)", borderRadius: "999px", overflow: "hidden" }}>
                    <div style={{ width: "84%", height: "100%", background: "linear-gradient(90deg, #f59e0b, #fbbf24)", borderRadius: "999px" }} />
                  </div>
                </div>
                <div>
                  <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.73rem", marginBottom: "4px" }}>
                    <span style={{ color: "#e2e8f0" }}>Định dạng sáng tạo (Dynamic/Video)</span>
                    <span className="mono" style={{ color: "#34d399", fontWeight: 700 }}>+29.6% đóng góp</span>
                  </div>
                  <div style={{ height: "7px", background: "rgba(255,255,255,0.1)", borderRadius: "999px", overflow: "hidden" }}>
                    <div style={{ width: "64%", height: "100%", background: "linear-gradient(90deg, #10b981, #34d399)", borderRadius: "999px" }} />
                  </div>
                </div>
                <div>
                  <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.73rem", marginBottom: "4px" }}>
                    <span style={{ color: "#e2e8f0" }}>Động lượng doanh thu tuần trễ</span>
                    <span className="mono" style={{ color: "#93c5fd", fontWeight: 700 }}>+22.8% đóng góp</span>
                  </div>
                  <div style={{ height: "7px", background: "rgba(255,255,255,0.1)", borderRadius: "999px", overflow: "hidden" }}>
                    <div style={{ width: "51%", height: "100%", background: "linear-gradient(90deg, #3b82f6, #60a5fa)", borderRadius: "999px" }} />
                  </div>
                </div>
              </div>
              <div style={{ marginTop: "12px", paddingTop: "10px", borderTop: "1px solid rgba(255,255,255,0.1)", display: "flex", justifyContent: "space-between", fontSize: "0.72rem" }}>
                <span style={{ color: "#94a3b8" }}>Độ chính xác kiểm định</span>
                <span className="mono" style={{ color: "#fde68a", fontWeight: 700 }}>Minh bạch 100% quy gán</span>
              </div>
            </div>

            <div>
              <h3 className="ntx-bento-card-title">Dự báo hiệu quả & Giải thích</h3>
              <p className="ntx-bento-card-desc" style={{ marginTop: "8px" }}>
                Dự báo xu hướng doanh thu, lượt chuyển đổi và bóc tách rõ mức độ đóng góp của từng yếu tố nhắm mục tiêu & sáng tạo.
              </p>
            </div>

            <Link to="/services/PAID_ADS" className="ntx-bento-card-link">
              <span>Xem năng lực dự báo ML</span>
              <span aria-hidden="true">→</span>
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
                <span className="mono">MÔ PHỎNG KỊCH BẢN</span>
              </div>
              <div style={{ background: "rgba(255,255,255,0.06)", borderRadius: "9px", padding: "10px 12px", marginBottom: "10px" }}>
                <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.73rem", marginBottom: "6px" }}>
                  <span style={{ color: "#cbd5e1" }}>Ngân sách tuần mô phỏng</span>
                  <span className="mono" style={{ color: "#fbbf24", fontWeight: 700 }}>$320 → $480 / tuần</span>
                </div>
                <div style={{ position: "relative", height: "6px", background: "rgba(255,255,255,0.16)", borderRadius: "999px" }}>
                  <div style={{ width: "72%", height: "100%", background: "#f59e0b", borderRadius: "999px" }} />
                  <span
                    style={{
                      position: "absolute",
                      top: "-4px",
                      left: "70%",
                      width: "14px",
                      height: "14px",
                      borderRadius: "50%",
                      background: "#ffffff",
                      border: "3px solid #f59e0b",
                    }}
                  />
                </div>
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "8px" }}>
                <div style={{ background: "rgba(16, 185, 129, 0.14)", border: "1px solid rgba(52, 211, 153, 0.3)", borderRadius: "8px", padding: "8px 10px" }}>
                  <div style={{ fontSize: "0.68rem", color: "#a7f3d0" }}>Doanh thu kỳ vọng</div>
                  <div className="mono" style={{ fontSize: "0.98rem", fontWeight: 800, color: "#34d399" }}>
                    $1,940 / tuần
                  </div>
                </div>
                <div style={{ background: "rgba(245, 158, 11, 0.16)", border: "1px solid rgba(251, 191, 36, 0.35)", borderRadius: "8px", padding: "8px 10px" }}>
                  <div style={{ fontSize: "0.68rem", color: "#fde68a" }}>Khuyến nghị tối ưu</div>
                  <div className="mono" style={{ fontSize: "0.86rem", fontWeight: 800, color: "#fbbf24" }}>
                    MỞ RỘNG AN TOÀN
                  </div>
                </div>
              </div>
            </div>

            <div>
              <h3 className="ntx-bento-card-title">Mô phỏng kịch bản ngân sách</h3>
              <p className="ntx-bento-card-desc" style={{ marginTop: "8px" }}>
                Đối chiếu song song nhiều kịch bản phân bổ ngân sách, kiểm tra điểm hòa vốn và tối ưu hóa phương án trước khi quyết định chi tiền.
              </p>
            </div>

            <Link to="/du-an?tab=decision" className="ntx-bento-card-link">
              <span>Trải nghiệm kịch bản mẫu</span>
              <span aria-hidden="true">→</span>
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
