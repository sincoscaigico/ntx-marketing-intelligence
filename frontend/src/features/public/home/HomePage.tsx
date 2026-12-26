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
    number: "1.872",
    title: "Quan sát chiến dịch",
    desc: "Bản ghi hiệu suất thực nghiệm chuẩn hóa theo từng cấu hình chiến dịch và chu kỳ tuần.",
  },
  {
    number: "36",
    title: "Cấu hình đa chiều",
    desc: "Tổ hợp tầng phễu mục tiêu, định dạng sáng tạo, tệp đối tượng và mức ưu đãi.",
  },
  {
    number: "52 tuần",
    title: "Chuỗi dữ liệu",
    desc: "Theo dõi xuyên suốt biến động chi tiêu, chuyển đổi và doanh thu liên tục cả năm.",
  },
  {
    number: "4 vai trò · 14 quy trình",
    title: "Marketing & CRM kết hợp",
    desc: "Liên thông phân tích dữ liệu, hỗ trợ quyết định và quản trị khách hàng phân quyền chặt chẽ.",
  },
] as const;

export const HomePage: React.FC = () => (
  <div>
    {/* Section 1: MIMADIGI Split-Hero with Native High-Res hero-banner.png */}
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
            CHI TIỀN QUẢNG CÁO THÌ DỄ.{" "}
            <span className="ntx-hero-highlight">BIẾT ĐỒNG TIỀN NÀO SINH LỜI</span> MỚI KHÓ.
          </h1>

          <p className="ntx-hero-subtitle ntx-reveal ntx-delay-2">
            Giải pháp dữ liệu thông minh: Tự động phân tích, dự báo ROAS và mô phỏng kịch bản ngân sách trước khi quyết định chi tiền.
          </p>

          <div className="ntx-micro-badges ntx-reveal ntx-delay-3" aria-label="4 năng lực cốt lõi của NTX">
            {HERO_MICRO_BADGES.map((label) => (
              <div key={label} className="ntx-micro-badge">
                <span className="ntx-micro-badge-icon" aria-hidden="true">
                  <svg width="13" height="13" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2.4">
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
              <span aria-hidden="true">→</span>
            </a>
            <Link to="/lien-he" className="ntx-btn-outline-navy">
              Nhận Tư Vấn Miễn Phí
            </Link>
          </div>
        </div>

        <div className="ntx-poster-stage ntx-reveal ntx-delay-2" style={{ padding: "24px", background: "#ffffff" }}>
          <div style={{ display: "flex", flexDirection: "column", gap: "18px" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", borderBottom: "1px solid #e5e7eb", paddingBottom: "12px" }}>
              <div>
                <div style={{ fontSize: "12px", fontWeight: 700, letterSpacing: "0.06em", color: "#b45309", textTransform: "uppercase" }}>
                  Hồ sơ dữ liệu &amp; mô hình thực nghiệm
                </div>
                <div style={{ fontSize: "18px", fontWeight: 700, color: "#0b192c", marginTop: "2px" }}>
                  NTX Marketing Intelligence
                </div>
              </div>
              <span style={{ fontSize: "12px", fontWeight: 600, color: "#0f766e", background: "#ecfdf5", border: "1px solid #a7f3d0", borderRadius: "999px", padding: "4px 10px" }}>
                Ridge v2.0.0
              </span>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: "12px" }}>
              <div style={{ background: "#f8fafc", border: "1px solid #e2e8f0", borderRadius: "12px", padding: "12px 14px" }}>
                <div style={{ fontSize: "12px", color: "#64748b" }}>Quy mô tập chiến dịch chính</div>
                <div style={{ fontSize: "22px", fontWeight: 800, color: "#0b192c", marginTop: "2px" }}>1.872 quan sát</div>
                <div style={{ fontSize: "12px", color: "#475569" }}>36 cấu hình × 52 tuần liên tục</div>
              </div>
              <div style={{ background: "#f8fafc", border: "1px solid #e2e8f0", borderRadius: "12px", padding: "12px 14px" }}>
                <div style={{ fontSize: "12px", color: "#64748b" }}>ROAS gộp lịch sử (Observed)</div>
                <div style={{ fontSize: "22px", fontWeight: 800, color: "#0f766e", marginTop: "2px" }}>2,42x</div>
                <div style={{ fontSize: "12px", color: "#475569" }}>Tổng chi tiêu quan sát: $433.804</div>
              </div>
              <div style={{ background: "#f8fafc", border: "1px solid #e2e8f0", borderRadius: "12px", padding: "12px 14px" }}>
                <div style={{ fontSize: "12px", color: "#64748b" }}>Lượt chuyển đổi ghi nhận</div>
                <div style={{ fontSize: "22px", fontWeight: 800, color: "#1d4ed8", marginTop: "2px" }}>2.237 lượt</div>
                <div style={{ fontSize: "12px", color: "#475569" }}>CPA gộp lịch sử: $193,92</div>
              </div>
              <div style={{ background: "#f8fafc", border: "1px solid #e2e8f0", borderRadius: "12px", padding: "12px 14px" }}>
                <div style={{ fontSize: "12px", color: "#64748b" }}>Kiến trúc phân quyền nội bộ</div>
                <div style={{ fontSize: "22px", fontWeight: 800, color: "#0b192c", marginTop: "2px" }}>4 vai trò RBAC</div>
                <div style={{ fontSize: "12px", color: "#475569" }}>14 quy trình · Phân tách 0 PII</div>
              </div>
            </div>

            <div style={{ background: "#fcfaf5", border: "1px solid #f3e5c3", borderRadius: "12px", padding: "14px" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "10px" }}>
                <span style={{ fontSize: "13px", fontWeight: 700, color: "#0b192c" }}>
                  ROAS gộp theo nhóm Retargeting × Creative (52 tuần)
                </span>
                <span style={{ fontSize: "11px", color: "#64748b" }}>Số liệu thực nghiệm</span>
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                {[
                  { label: "Dynamic × Creative Low", val: "2,99x", pct: "94%", color: "#0f766e" },
                  { label: "Dynamic × Creative High", val: "2,94x", pct: "92%", color: "#2563eb" },
                  { label: "Standard × Creative Low", val: "1,90x", pct: "60%", color: "#d97706" },
                  { label: "Standard × Creative High", val: "1,89x", pct: "59%", color: "#64748b" },
                ].map((row) => (
                  <div key={row.label} style={{ display: "grid", gridTemplateColumns: "155px 1fr 44px", alignItems: "center", gap: "10px", fontSize: "12px" }}>
                    <span style={{ color: "#334155", fontWeight: 600 }}>{row.label}</span>
                    <div style={{ height: "9px", background: "#e2e8f0", borderRadius: "999px", overflow: "hidden" }}>
                      <div style={{ width: row.pct, height: "100%", background: row.color, borderRadius: "999px" }} />
                    </div>
                    <span style={{ fontWeight: 700, color: "#0b192c", textAlign: "right" }}>{row.val}</span>
                  </div>
                ))}
              </div>
            </div>

            <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
              <span style={{ fontSize: "12px", fontWeight: 600, color: "#1e293b", background: "#f1f5f9", borderRadius: "8px", padding: "6px 10px" }}>
                Biên ngân sách lịch sử: $82 – $446/tuần
              </span>
              <span style={{ fontSize: "12px", fontWeight: 600, color: "#1e293b", background: "#f1f5f9", borderRadius: "8px", padding: "6px 10px" }}>
                Quy gán tuyến tính &amp; Permutation Importance
              </span>
              <span style={{ fontSize: "12px", fontWeight: 600, color: "#1e293b", background: "#f1f5f9", borderRadius: "8px", padding: "6px 10px" }}>
                Mô phỏng What-If &amp; Hòa vốn
              </span>
            </div>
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
      className="home-band"
      style={{
        background: "linear-gradient(135deg, #0b192c 0%, #172554 100%)",
        color: "#ffffff",
      }}
      aria-labelledby="home-cta-heading"
    >
      <div className="home-inner home-cta-box">
        <div>
          <span
            className="ntx-section-eyebrow"
            style={{
              background: "rgba(245, 158, 11, 0.16)",
              borderColor: "rgba(251, 191, 36, 0.4)",
              color: "#fde68a",
            }}
          >
            Sẵn sàng tối ưu ngân sách
          </span>
          <h2 id="home-cta-heading" className="home-section-title" style={{ color: "#ffffff" }}>
            Kiểm chứng kịch bản tăng trưởng trước khi giải ngân kỳ tiếp theo
          </h2>
          <p className="home-section-lead" style={{ color: "#cbd5e1" }}>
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
