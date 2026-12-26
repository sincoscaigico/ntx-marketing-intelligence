import React, { useCallback, useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import "../styles/public.css";

interface MegaMenuColumn {
  readonly title: string;
  readonly icon: React.ReactNode;
  readonly items: readonly {
    readonly to: string;
    readonly title: string;
    readonly desc: string;
  }[];
}

const MEGA_MENU_COLUMNS: readonly MegaMenuColumn[] = [
  {
    title: "Phân tích & BI",
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <path d="M3 3v18h18" strokeLinecap="round" strokeLinejoin="round" />
        <path d="M7 16l4-5 4 3 5-7" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    ),
    items: [
      {
        to: "/services/MARKETING_ANALYTICS",
        title: "Phân tích chiến dịch đa chiều (BI)",
        desc: "Biểu đồ ROI, CPA, ROAS và chuỗi chi tiêu 52 tuần.",
      },
      {
        to: "/du-an?tab=clustering",
        title: "Gom nhóm cấu hình chiến dịch",
        desc: "Phân cụm hành vi & hiệu suất theo từng cấu hình mục tiêu.",
      },
      {
        to: "/services",
        title: "Chuẩn hóa dữ liệu CSV & Báo cáo",
        desc: "Kiểm định chất lượng dữ liệu và báo cáo điều hành trực quan.",
      },
    ],
  },
  {
    title: "Dự báo ML",
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <circle cx="12" cy="12" r="3" />
        <path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4" strokeLinecap="round" />
      </svg>
    ),
    items: [
      {
        to: "/services/PAID_ADS",
        title: "Dự báo hiệu quả & Giải thích",
        desc: "Dự báo doanh thu, ROAS và quy gán mức đóng góp từng yếu tố.",
      },
      {
        to: "/du-an?tab=ml",
        title: "Dự báo Doanh thu & Chuyển đổi",
        desc: "Ước lượng hiệu quả cấu hình và dự báo tuần kế tiếp.",
      },
      {
        to: "/du-an?tab=eda",
        title: "Phân tích yếu tố nhắm mục tiêu",
        desc: "Đánh giá tác động phễu, định dạng sáng tạo và tệp đối tượng.",
      },
    ],
  },
  {
    title: "Mô phỏng kịch bản",
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6" strokeLinecap="round" />
      </svg>
    ),
    items: [
      {
        to: "/du-an?tab=decision",
        title: "Mô phỏng kịch bản ngân sách",
        desc: "Thử nghiệm tăng/giảm ngân sách trước khi quyết định chi tiền.",
      },
      {
        to: "/services/DIGITAL_MARKETING",
        title: "So sánh phương án đa kênh",
        desc: "Đối chiếu song song từ 2 đến 6 kịch bản phân bổ nguồn lực.",
      },
      {
        to: "/lien-he",
        title: "Đề xuất & Ra quyết định tối ưu",
        desc: "Phân tích điểm hòa vốn và gợi ý hành động cho ban lãnh đạo.",
      },
    ],
  },
  {
    title: "Quản lý CRM",
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" strokeLinecap="round" />
        <circle cx="9" cy="7" r="4" />
        <path d="M23 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75" strokeLinecap="round" />
      </svg>
    ),
    items: [
      {
        to: "/services/DIGITAL_TRANSFORMATION",
        title: "Quản lý khách hàng tiềm năng (CRM)",
        desc: "Theo dõi doanh nghiệp, liên hệ, lịch chăm sóc và lịch hẹn B2B.",
      },
      {
        to: "/services/WEB_DESIGN",
        title: "Tư vấn tối ưu phễu chuyển đổi",
        desc: "Liên thông biểu mẫu tư vấn trực tiếp vào luồng phân công kinh doanh.",
      },
      {
        to: "/du-an?tab=crm",
        title: "Phân quyền bảo mật dữ liệu (RBAC)",
        desc: "Kiểm soát truy cập chặt chẽ theo 4 vai trò và nhật ký hoạt động.",
      },
    ],
  },
];

const FOOTER_QUICK_LINKS = [
  { to: "/", label: "Trang chủ" },
  { to: "/ve-chung-toi", label: "Về chúng tôi" },
  { to: "/services", label: "Danh mục 9 dịch vụ" },
  { to: "/du-an", label: "Dự án & Kết quả thực tế" },
  { to: "/insights", label: "Góc nhìn chiến lược" },
  { to: "/lien-he", label: "Nhận tư vấn miễn phí" },
] as const;

const FOOTER_EXPLORE_SERVICES = [
  { to: "/services/MARKETING_ANALYTICS", label: "Phân tích chiến dịch đa chiều (BI)" },
  { to: "/services/PAID_ADS", label: "Dự báo hiệu quả & Tối ưu quảng cáo" },
  { to: "/services/DIGITAL_MARKETING", label: "Chiến lược Digital Marketing tổng thể" },
  { to: "/services/DIGITAL_TRANSFORMATION", label: "Quản lý khách hàng & Chuyển đổi số" },
  { to: "/services/WEB_DESIGN", label: "Thiết kế Website chuẩn chuyển đổi" },
] as const;

export const PublicLayout: React.FC = () => {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [megaOpen, setMegaOpen] = useState(false);
  const headerRef = useRef<HTMLElement>(null);
  const menuToggleRef = useRef<HTMLButtonElement>(null);
  const closeTimerRef = useRef<number | null>(null);
  const location = useLocation();

  const clearMegaTimer = useCallback(() => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  }, []);

  const openMegaMenu = useCallback(() => {
    clearMegaTimer();
    setMegaOpen(true);
  }, [clearMegaTimer]);

  const scheduleCloseMegaMenu = useCallback(() => {
    clearMegaTimer();
    closeTimerRef.current = window.setTimeout(() => {
      setMegaOpen(false);
    }, 140);
  }, [clearMegaTimer]);

  const closeAllMenus = useCallback(
    (restoreFocus = false) => {
      clearMegaTimer();
      setMegaOpen(false);
      setMobileMenuOpen(false);
      if (restoreFocus) {
        queueMicrotask(() => menuToggleRef.current?.focus());
      }
    },
    [clearMegaTimer]
  );

  useEffect(() => {
    closeAllMenus(false);
  }, [location.pathname, location.search, closeAllMenus]);

  useEffect(() => () => clearMegaTimer(), [clearMegaTimer]);

  useEffect(() => {
    if (!mobileMenuOpen && !megaOpen) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        closeAllMenus(mobileMenuOpen);
      }
    };
    const handlePointerDown = (event: MouseEvent) => {
      if (headerRef.current && !headerRef.current.contains(event.target as Node)) {
        closeAllMenus(false);
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    document.addEventListener("mousedown", handlePointerDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      document.removeEventListener("mousedown", handlePointerDown);
    };
  }, [mobileMenuOpen, megaOpen, closeAllMenus]);

  const isAboutActive =
    location.pathname === "/ve-chung-toi" || location.pathname === "/about";
  const isServicesActive =
    location.pathname.startsWith("/services") || location.pathname.startsWith("/dich-vu");
  const isContactActive =
    location.pathname === "/lien-he" ||
    location.pathname === "/consultation" ||
    location.pathname === "/contact";

  return (
    <div className="public-shell">
      <a href="#public-main-content" className="skip-link">
        Chuyển tới nội dung chính
      </a>

      <header ref={headerRef} className="ntx-navbar">
        <div className="ntx-navbar-inner">
          <Link to="/" className="public-brand" onClick={() => closeAllMenus(false)}>
            <svg
              width="38"
              height="38"
              viewBox="0 0 38 38"
              fill="none"
              aria-hidden="true"
              style={{ flexShrink: 0 }}
            >
              <rect width="38" height="38" rx="10" fill="#0B192C" />
              <path d="M26 0H29C33.97 0 38 4.03 38 9V12L26 0Z" fill="#D98A1C" />
              <path
                d="M5 24V12H7.5L11.3 19.3V12H13.8V24H11.3L7.5 16.7V24H5ZM15.5 12H22.9V14.4H20.4V24H17.9V14.4H15.5V12ZM24.4 12H27.1L28.6 16L30.1 12H32.8L30 18L32.8 24H30.1L28.6 20L27.1 24H24.4L27.2 18L24.4 12Z"
                fill="#FFFFFF"
              />
              <rect x="5" y="28.2" width="28" height="2.6" rx="1.3" fill="#F5B041" />
            </svg>
            <span className="public-brand-wordmark">
              <span className="public-brand-name">NTX</span>
              <span className="public-brand-tagline">Numbers To Excellence</span>
            </span>
          </Link>

          <nav
            id="public-primary-nav"
            className={`ntx-nav-menu ${mobileMenuOpen ? "mobile-open" : ""}`}
            aria-label="Điều hướng Website công khai"
          >
            <div className="ntx-nav-item">
              <NavLink
                to="/"
                end
                className={({ isActive }) => `ntx-nav-trigger ${isActive ? "active" : ""}`}
                onClick={() => closeAllMenus(false)}
              >
                Trang chủ
              </NavLink>
            </div>

            <div className="ntx-nav-item">
              <Link
                to="/ve-chung-toi"
                className={`ntx-nav-trigger ${isAboutActive ? "active" : ""}`}
                onClick={() => closeAllMenus(false)}
              >
                Về chúng tôi
              </Link>
            </div>

            <div
              className="ntx-nav-item"
              onMouseEnter={openMegaMenu}
              onMouseLeave={scheduleCloseMegaMenu}
            >
              <Link
                to="/services"
                className={`ntx-nav-trigger ${isServicesActive ? "active" : ""} ${megaOpen ? "open" : ""}`}
                aria-expanded={megaOpen}
                aria-haspopup="true"
                onFocus={openMegaMenu}
                onClick={() => closeAllMenus(false)}
              >
                <span>Dịch vụ</span>
                <svg
                  className="ntx-nav-chevron"
                  width="14"
                  height="14"
                  viewBox="0 0 20 20"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  aria-hidden="true"
                >
                  <path d="M5 7.5L10 12.5L15 7.5" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </Link>

              {megaOpen && (
                <div
                  className="ntx-mega-dropdown"
                  role="region"
                  aria-label="Danh mục giải pháp NTX 4 trụ cột"
                  onMouseEnter={openMegaMenu}
                  onMouseLeave={scheduleCloseMegaMenu}
                >
                  <div className="ntx-mega-grid">
                    {MEGA_MENU_COLUMNS.map((col) => (
                      <div key={col.title} className="ntx-mega-col">
                        <div className="ntx-mega-col-head">
                          <span className="ntx-mega-col-icon">{col.icon}</span>
                          <span className="ntx-mega-col-title">{col.title}</span>
                        </div>
                        <ul className="ntx-mega-links">
                          {col.items.map((item) => (
                            <li key={item.title}>
                              <Link
                                to={item.to}
                                className="ntx-mega-link"
                                onClick={() => closeAllMenus(false)}
                              >
                                <span className="ntx-mega-link-title">{item.title}</span>
                                <span className="ntx-mega-link-desc">{item.desc}</span>
                              </Link>
                            </li>
                          ))}
                        </ul>
                      </div>
                    ))}
                  </div>

                  <div className="ntx-mega-footer">
                    <span>
                      Hệ sinh thái 9 giải pháp kết nối dữ liệu chiến dịch, dự báo ML, mô phỏng ngân sách và CRM.
                    </span>
                    <div style={{ display: "flex", gap: "20px", flexWrap: "wrap" }}>
                      <Link
                        to="/services"
                        className="ntx-mega-footer-link"
                        onClick={() => closeAllMenus(false)}
                      >
                        Xem tất cả 9 dịch vụ →
                      </Link>
                      <Link
                        to="/lien-he"
                        className="ntx-mega-footer-link"
                        onClick={() => closeAllMenus(false)}
                      >
                        Nhận tư vấn theo bài toán →
                      </Link>
                    </div>
                  </div>
                </div>
              )}
            </div>

            <div className="ntx-nav-item">
              <NavLink
                to="/du-an"
                className={({ isActive }) => `ntx-nav-trigger ${isActive ? "active" : ""}`}
                onClick={() => closeAllMenus(false)}
              >
                Dự án
              </NavLink>
            </div>

            <div className="ntx-nav-item">
              <Link
                to="/lien-he"
                className={`ntx-nav-trigger ${isContactActive ? "active" : ""}`}
                onClick={() => closeAllMenus(false)}
              >
                Liên hệ
              </Link>
            </div>

            <div className="public-nav-mobile-actions">
              <Link
                to="/lien-he"
                className="ntx-btn-amber"
                onClick={() => closeAllMenus(false)}
              >
                Nhận tư vấn
              </Link>
              <Link
                to="/internal/login"
                className="btn btn-secondary"
                onClick={() => closeAllMenus(false)}
              >
                Đăng nhập nội bộ
              </Link>
            </div>
          </nav>

          <div className="ntx-navbar-actions">
            <Link to="/internal/login" className="ntx-internal-login-link">
              Đăng nhập nội bộ
            </Link>
            <Link to="/lien-he" className="ntx-btn-amber ntx-btn-amber-sm">
              Nhận tư vấn
            </Link>
            <button
              ref={menuToggleRef}
              type="button"
              className="mobile-menu-toggle"
              aria-label={mobileMenuOpen ? "Đóng menu điều hướng" : "Mở menu điều hướng"}
              aria-expanded={mobileMenuOpen}
              aria-controls="public-primary-nav"
              onClick={() => setMobileMenuOpen((prev) => !prev)}
            >
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                {mobileMenuOpen ? (
                  <path d="M18 6L6 18M6 6l12 12" />
                ) : (
                  <path d="M4 6h16M4 12h16M4 18h16" />
                )}
              </svg>
            </button>
          </div>
        </div>
      </header>

      <main id="public-main-content" className="public-main">
        <Outlet />
      </main>

      <footer className="public-footer">
        <div className="public-footer-inner">
          <div className="stack-md">
            <div className="stack-sm">
              <div style={{ display: "inline-flex", alignItems: "center", gap: "10px" }}>
                <svg
                  width="30"
                  height="30"
                  viewBox="0 0 38 38"
                  fill="none"
                  aria-hidden="true"
                  style={{ flexShrink: 0 }}
                >
                  <rect width="38" height="38" rx="10" fill="#1E293B" />
                  <path d="M26 0H29C33.97 0 38 4.03 38 9V12L26 0Z" fill="#D98A1C" />
                  <path
                    d="M5 24V12H7.5L11.3 19.3V12H13.8V24H11.3L7.5 16.7V24H5ZM15.5 12H22.9V14.4H20.4V24H17.9V14.4H15.5V12ZM24.4 12H27.1L28.6 16L30.1 12H32.8L30 18L32.8 24H30.1L28.6 20L27.1 24H24.4L27.2 18L24.4 12Z"
                    fill="#FFFFFF"
                  />
                  <rect x="5" y="28.2" width="28" height="2.6" rx="1.3" fill="#F5B041" />
                </svg>
                <strong style={{ color: "#ffffff", fontSize: "1.05rem" }}>
                  NTX — Numbers To Excellence
                </strong>
              </div>
              <p className="public-footer-note">
                Nền tảng phân tích dữ liệu, dự báo hiệu quả chiến dịch, mô phỏng kịch bản ngân sách và quản trị khách hàng B2B trên một dòng chảy dữ liệu thống nhất.
              </p>
            </div>
            <div>
              <Link to="/lien-he" className="ntx-btn-amber ntx-btn-amber-sm">
                Nhận tư vấn miễn phí →
              </Link>
            </div>
          </div>

          <div>
            <h2 className="public-footer-heading">Điều hướng</h2>
            <ul className="public-footer-links">
              {FOOTER_QUICK_LINKS.map((item) => (
                <li key={item.to}>
                  <Link to={item.to}>{item.label}</Link>
                </li>
              ))}
            </ul>
          </div>

          <div>
            <h2 className="public-footer-heading">Giải pháp cốt lõi</h2>
            <ul className="public-footer-links">
              {FOOTER_EXPLORE_SERVICES.map((item) => (
                <li key={item.to}>
                  <Link to={item.to}>{item.label}</Link>
                </li>
              ))}
            </ul>
          </div>

          <div className="stack-sm">
            <h2 className="public-footer-heading">Kết nối & Vận hành</h2>
            <ul className="public-footer-links">
              <li>
                <Link to="/lien-he">Đăng ký tư vấn theo dịch vụ</Link>
              </li>
              <li>
                <Link to="/contact">Gửi liên hệ hợp tác chung</Link>
              </li>
              <li>
                <Link to="/internal/login">Cổng đăng nhập nội bộ (RBAC)</Link>
              </li>
            </ul>
            <p className="public-footer-note" style={{ marginTop: "var(--space-2)" }}>
              Khách hàng doanh nghiệp tra cứu giải pháp và gửi yêu cầu tư vấn trực tiếp, không cần đăng ký tài khoản.
            </p>
          </div>
        </div>

        <div className="public-footer-bottom">
          <span>© {new Date().getFullYear()} NTX — Numbers To Excellence.</span>
          <span>Nền Tảng Phân Tích & Dự Báo Marketing Doanh Nghiệp</span>
        </div>
      </footer>
    </div>
  );
};
