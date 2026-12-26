import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, Outlet, useLocation, useNavigate } from "react-router-dom";
import { ToastProvider } from "../components/internal/Toast";
import { useAuth } from "../context/AuthContext";
import { CAPABILITY_PERMISSIONS, hasAnyPermission } from "../services/permissions";
import "../styles/internal.css";
import type { AuthUser } from "../types/auth";

interface InternalSidebarItem {
  readonly id: string;
  readonly to: string;
  readonly label: string;
  readonly icon: React.ReactNode;
  readonly isVisible: (
    user: AuthUser | null,
    canAccessModule: (key: "dashboard" | "crm" | "analytics" | "ml" | "decision-support" | "admin") => boolean
  ) => boolean;
  readonly isActive: (pathname: string) => boolean;
}

interface InternalSidebarGroup {
  readonly id: string;
  readonly title: string;
  readonly items: readonly InternalSidebarItem[];
}

interface BreadcrumbSegment {
  readonly label: string;
  readonly to?: string;
}

const ROLE_DISPLAY_NAMES: Readonly<Record<string, string>> = {
  ADMIN: "Quản trị viên",
  SALES_MANAGER: "Trưởng phòng Kinh doanh",
  SALES_STAFF: "Nhân viên Kinh doanh",
  MARKETING_ANALYST: "Chuyên viên Phân tích",
};

const SIDEBAR_GROUPS: readonly InternalSidebarGroup[] = [
  {
    id: "overview",
    title: "Tổng quan",
    items: [
      {
        id: "dashboard",
        to: "/internal/dashboard",
        label: "Bảng điều khiển",
        icon: (
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <rect x="3" y="3" width="7" height="7" rx="1.5" />
            <rect x="14" y="3" width="7" height="7" rx="1.5" />
            <rect x="3" y="14" width="7" height="7" rx="1.5" />
            <rect x="14" y="14" width="7" height="7" rx="1.5" />
          </svg>
        ),
        isVisible: (_user, canAccessModule) => canAccessModule("dashboard"),
        isActive: (p) => p === "/internal/dashboard" || p === "/internal",
      },
    ],
  },
  {
    id: "crm",
    title: "Khách hàng (CRM)",
    items: [
      {
        id: "crm-leads",
        to: "/internal/crm/leads",
        label: "Khách hàng tiềm năng",
        icon: (
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" strokeLinecap="round" />
            <circle cx="9" cy="7" r="4" />
            <path d="M19 8v6M16 11h6" strokeLinecap="round" />
          </svg>
        ),
        isVisible: (user, canAccessModule) =>
          canAccessModule("crm") &&
          hasAnyPermission(user, [
            CAPABILITY_PERMISSIONS.crmLeadReadAll,
            CAPABILITY_PERMISSIONS.crmLeadReadOwned,
          ]),
        isActive: (p) => p === "/internal/crm" || p.startsWith("/internal/crm/leads"),
      },
      {
        id: "crm-accounts",
        to: "/internal/crm/accounts",
        label: "Doanh nghiệp & Liên hệ",
        icon: (
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M3 21h18M5 21V7l8-4v18M19 21V11l-6-4" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        ),
        isVisible: (user, canAccessModule) =>
          canAccessModule("crm") &&
          hasAnyPermission(user, [
            CAPABILITY_PERMISSIONS.crmAccountReadAll,
            CAPABILITY_PERMISSIONS.crmAccountReadOwned,
            CAPABILITY_PERMISSIONS.crmAccountReadSharedMasked,
          ]),
        isActive: (p) =>
          p.startsWith("/internal/crm/accounts") || p.startsWith("/internal/crm/contacts"),
      },
      {
        id: "crm-followups",
        to: "/internal/crm/follow-ups",
        label: "Lịch chăm sóc & Hẹn",
        icon: (
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <rect x="3" y="4" width="18" height="18" rx="2" />
            <path d="M16 2v4M8 2v4M3 10h18" strokeLinecap="round" />
          </svg>
        ),
        isVisible: (user, canAccessModule) =>
          canAccessModule("crm") &&
          hasAnyPermission(user, [
            CAPABILITY_PERMISSIONS.crmLeadReadAll,
            CAPABILITY_PERMISSIONS.crmLeadReadOwned,
          ]),
        isActive: (p) =>
          p.startsWith("/internal/crm/follow-ups") || p.startsWith("/internal/crm/appointments"),
      },
      {
        id: "crm-inquiries",
        to: "/internal/crm/inquiries",
        label: "Liên hệ chung & Phân công",
        icon: (
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z" />
            <polyline points="22,6 12,13 2,6" />
          </svg>
        ),
        isVisible: (user, canAccessModule) =>
          canAccessModule("crm") &&
          hasAnyPermission(user, [CAPABILITY_PERMISSIONS.crmLeadReadAll]),
        isActive: (p) =>
          p.startsWith("/internal/crm/inquiries") || p.startsWith("/internal/crm/consultations"),
      },
    ],
  },
  {
    id: "intelligence",
    title: "Phân tích & Dự báo",
    items: [
      {
        id: "analytics",
        to: "/internal/analytics",
        label: "Phân tích chiến dịch",
        icon: (
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M3 3v18h18" strokeLinecap="round" strokeLinejoin="round" />
            <path d="M7 16l4-5 4 3 5-7" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        ),
        isVisible: (user, canAccessModule) =>
          canAccessModule("analytics") &&
          hasAnyPermission(user, [
            CAPABILITY_PERMISSIONS.analyticsCampaignRead,
            CAPABILITY_PERMISSIONS.analyticsFunnelAnonymousRead,
          ]),
        isActive: (p) =>
          p === "/internal/analytics" ||
          p.startsWith("/internal/analytics/campaigns") ||
          p.startsWith("/internal/analytics/lead-funnel"),
      },
      {
        id: "ml",
        to: "/internal/ml",
        label: "Dự báo & Giải thích",
        icon: (
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <circle cx="12" cy="12" r="3" />
            <path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4" strokeLinecap="round" />
          </svg>
        ),
        isVisible: (_user, canAccessModule) => canAccessModule("ml"),
        isActive: (p) => p.startsWith("/internal/ml"),
      },
      {
        id: "decision-support",
        to: "/internal/decision-support",
        label: "Hỗ trợ ra quyết định",
        icon: (
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6" strokeLinecap="round" />
          </svg>
        ),
        isVisible: (_user, canAccessModule) => canAccessModule("decision-support"),
        isActive: (p) => p.startsWith("/internal/decision-support"),
      },
      {
        id: "datasets",
        to: "/internal/analytics/datasets",
        label: "Dữ liệu CSV",
        icon: (
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <ellipse cx="12" cy="5" rx="9" ry="3" />
            <path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3" />
            <path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5" />
          </svg>
        ),
        isVisible: (user, canAccessModule) =>
          canAccessModule("analytics") &&
          hasAnyPermission(user, [
            CAPABILITY_PERMISSIONS.analyticsCampaignRead,
            CAPABILITY_PERMISSIONS.analyticsDatasetImport,
          ]),
        isActive: (p) => p.startsWith("/internal/analytics/datasets"),
      },
    ],
  },
  {
    id: "system",
    title: "Hệ thống",
    items: [
      {
        id: "admin-iam",
        to: "/internal/admin",
        label: "Tài khoản & Phân quyền",
        icon: (
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" strokeLinejoin="round" />
          </svg>
        ),
        isVisible: (_user, canAccessModule) => canAccessModule("admin"),
        isActive: (p) =>
          p === "/internal/admin" ||
          p.startsWith("/internal/admin/users") ||
          p.startsWith("/internal/admin/employees") ||
          p.startsWith("/internal/admin/roles"),
      },
      {
        id: "audit-logs",
        to: "/internal/admin/audit-logs",
        label: "Nhật ký hoạt động",
        icon: (
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" strokeLinejoin="round" />
            <polyline points="14 2 14 8 20 8" strokeLinejoin="round" />
            <path d="M8 13h8M8 17h6" strokeLinecap="round" />
          </svg>
        ),
        isVisible: (user, canAccessModule) =>
          canAccessModule("admin") &&
          hasAnyPermission(user, [
            CAPABILITY_PERMISSIONS.adminAuditReadAll,
            CAPABILITY_PERMISSIONS.crmAuditRead,
          ]),
        isActive: (p) => p.startsWith("/internal/admin/audit-logs"),
      },
    ],
  },
];

const SEGMENT_LABELS: Readonly<Record<string, string>> = {
  dashboard: "Bảng điều khiển",
  crm: "Khách hàng (CRM)",
  analytics: "Phân tích chiến dịch",
  ml: "Dự báo & Giải thích",
  "decision-support": "Hỗ trợ ra quyết định",
  admin: "Hệ thống & Phân quyền",
  leads: "Khách hàng tiềm năng",
  accounts: "Doanh nghiệp",
  contacts: "Người liên hệ",
  consultations: "Yêu cầu tư vấn",
  inquiries: "Liên hệ chung",
  "follow-ups": "Lịch chăm sóc",
  appointments: "Lịch hẹn",
  activities: "Hoạt động",
  datasets: "Dữ liệu CSV",
  campaigns: "Cấu hình chiến dịch",
  "lead-funnel": "Phễu chuyển đổi ẩn danh",
  benchmarks: "Chẩn đoán mô hình",
  explainability: "Giải thích mô hình",
  predictions: "Dự báo chiến dịch",
  recommendations: "Khuyến nghị tối ưu",
  "what-if": "Mô phỏng kịch bản",
  compare: "So sánh kịch bản",
  evaluate: "Đánh giá phương án",
  explain: "Gợi ý & diễn giải",
  users: "Tài khoản người dùng",
  employees: "Hồ sơ nhân sự",
  roles: "Vai trò & Phân quyền",
  "roles-permissions": "Vai trò & Phân quyền",
  privacy: "Bảo mật dữ liệu",
  "audit-logs": "Nhật ký hoạt động",
};

const MOBILE_DRAWER_QUERY = "(max-width: 1024px)";
const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

function buildInternalBreadcrumbs(pathname: string): BreadcrumbSegment[] {
  const cleanPath = pathname.replace(/\/+$/, "");
  const segments = cleanPath.split("/").filter(Boolean);
  if (segments.length === 0 || segments[0] !== "internal") {
    return [{ label: "Hệ thống nội bộ" }];
  }

  const crumbs: BreadcrumbSegment[] = [{ label: "Hệ thống nội bộ", to: "/internal/dashboard" }];
  let currentPath = "/internal";

  for (let i = 1; i < segments.length; i += 1) {
    const seg = segments[i];
    currentPath = `${currentPath}/${seg}`;
    const isLast = i === segments.length - 1;
    const label = SEGMENT_LABELS[seg] ?? decodeURIComponent(seg);
    crumbs.push({
      label,
      to: isLast ? undefined : currentPath,
    });
  }

  return crumbs;
}

const InternalLayoutShell: React.FC = () => {
  const { user, isRefreshing, logout, canAccessModule } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();

  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [isLoggingOut, setIsLoggingOut] = useState(false);
  const [isMobileViewport, setIsMobileViewport] = useState<boolean>(() =>
    typeof window !== "undefined" ? window.matchMedia(MOBILE_DRAWER_QUERY).matches : false
  );

  const sidebarRef = useRef<HTMLElement>(null);
  const menuTriggerRef = useRef<HTMLButtonElement>(null);
  const closeButtonRef = useRef<HTMLButtonElement>(null);

  const visibleGroups = useMemo(() => {
    return SIDEBAR_GROUPS.map((group) => ({
      ...group,
      items: group.items.filter((item) => item.isVisible(user, canAccessModule)),
    })).filter((group) => group.items.length > 0);
  }, [user, canAccessModule]);

  const breadcrumbs = useMemo(
    () => buildInternalBreadcrumbs(location.pathname),
    [location.pathname]
  );

  const closeSidebar = useCallback((restoreFocus: boolean) => {
    setSidebarOpen(false);
    if (restoreFocus) {
      queueMicrotask(() => menuTriggerRef.current?.focus());
    }
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const mediaQuery = window.matchMedia(MOBILE_DRAWER_QUERY);
    const updateMatch = (event?: MediaQueryListEvent) => {
      const matches = event ? event.matches : mediaQuery.matches;
      setIsMobileViewport(matches);
      if (!matches) {
        setSidebarOpen(false);
      }
    };
    updateMatch();
    mediaQuery.addEventListener("change", updateMatch);
    return () => mediaQuery.removeEventListener("change", updateMatch);
  }, []);

  useEffect(() => {
    const sidebarEl = sidebarRef.current as (HTMLElement & { inert?: boolean }) | null;
    if (!sidebarEl) return;
    sidebarEl.inert = isMobileViewport && !sidebarOpen;
  }, [isMobileViewport, sidebarOpen]);

  useEffect(() => {
    if (!isMobileViewport || !sidebarOpen) return;

    queueMicrotask(() => {
      closeButtonRef.current?.focus();
    });

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        closeSidebar(true);
        return;
      }
      if (event.key !== "Tab" || !sidebarRef.current) return;

      const focusables = Array.from(
        sidebarRef.current.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)
      ).filter((el) => el.offsetParent !== null);

      if (focusables.length === 0) return;

      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const active = document.activeElement as HTMLElement | null;

      if (event.shiftKey) {
        if (!active || active === first || !sidebarRef.current.contains(active)) {
          event.preventDefault();
          last.focus();
        }
      } else if (!active || active === last || !sidebarRef.current.contains(active)) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [isMobileViewport, sidebarOpen, closeSidebar]);

  const handleLogout = async () => {
    if (isLoggingOut) return;
    setIsLoggingOut(true);
    try {
      await logout();
      navigate("/internal/login", { replace: true });
    } finally {
      setIsLoggingOut(false);
    }
  };

  const roleLabelVi = user
    ? ROLE_DISPLAY_NAMES[user.role_code] ?? user.role_name
    : "Chưa xác thực";

  return (
    <div className="internal-shell">
      <a href="#internal-main-content" className="skip-link">
        Chuyển tới nội dung chính
      </a>

      {isMobileViewport && sidebarOpen && (
        <div
          className="internal-sidebar-backdrop"
          aria-hidden="true"
          onClick={() => closeSidebar(true)}
        />
      )}

      <aside
        ref={sidebarRef}
        id="internal-sidebar"
        className={`internal-sidebar ${sidebarOpen ? "open" : ""}`}
        aria-label="Điều hướng nền tảng nội bộ"
        aria-hidden={isMobileViewport && !sidebarOpen ? true : undefined}
        role={isMobileViewport && sidebarOpen ? "dialog" : undefined}
        aria-modal={isMobileViewport && sidebarOpen ? true : undefined}
      >
        <div className="internal-sidebar-brand">
          <div className="internal-sidebar-brand-group">
            <svg
              width="32"
              height="32"
              viewBox="0 0 38 38"
              fill="none"
              aria-hidden="true"
              style={{ flexShrink: 0 }}
            >
              <rect width="38" height="38" rx="10" fill="#1D4ED8" />
              <path d="M26 0H29C33.97 0 38 4.03 38 9V12L26 0Z" fill="#D98A1C" />
              <path
                d="M5 24V12H7.5L11.3 19.3V12H13.8V24H11.3L7.5 16.7V24H5ZM15.5 12H22.9V14.4H20.4V24H17.9V14.4H15.5V12ZM24.4 12H27.1L28.6 16L30.1 12H32.8L30 18L32.8 24H30.1L28.6 20L27.1 24H24.4L27.2 18L24.4 12Z"
                fill="#FFFFFF"
              />
              <rect x="5" y="28.2" width="28" height="2.6" rx="1.3" fill="#F5B041" />
            </svg>
            <div>
              <span className="internal-brand-title">Hệ thống NTX</span>
              <span className="internal-brand-subtitle">Quản trị & Phân tích dữ liệu</span>
            </div>
          </div>
          <button
            ref={closeButtonRef}
            type="button"
            className="mobile-menu-toggle"
            aria-label="Đóng thanh điều hướng nội bộ"
            onClick={() => closeSidebar(true)}
          >
            ✕
          </button>
        </div>

        <nav className="internal-nav-groups" aria-label="Các phân hệ nghiệp vụ">
          {visibleGroups.length === 0 ? (
            <p
              style={{
                padding: "var(--space-3)",
                fontSize: "var(--text-xs)",
                color: "var(--color-internal-sidebar-muted)",
              }}
            >
              Chưa có phân hệ nào được cấp quyền hiển thị.
            </p>
          ) : (
            visibleGroups.map((group) => (
              <div key={group.id} className="internal-nav-group">
                <span className="internal-nav-group-heading">{group.title}</span>
                {group.items.map((item) => {
                  const active = item.isActive(location.pathname);
                  return (
                    <Link
                      key={item.id}
                      to={item.to}
                      aria-current={active ? "page" : undefined}
                      className={`internal-nav-item-link ${active ? "active" : ""}`}
                      onClick={() => closeSidebar(false)}
                    >
                      <span className="internal-nav-item-icon">{item.icon}</span>
                      <span>{item.label}</span>
                    </Link>
                  );
                })}
              </div>
            ))
          )}
        </nav>

        <div className="internal-sidebar-footer">
          <div className="internal-sidebar-identity">
            <div style={{ color: "#ffffff", fontWeight: 600 }}>
              {user ? user.full_name : "Chưa xác thực"}
            </div>
            {user && (
              <div style={{ color: "var(--color-internal-sidebar-muted)", fontSize: "11px" }}>
                {user.email}
              </div>
            )}
            <span className="internal-sidebar-role-badge">
              {roleLabelVi}
            </span>
          </div>
          <Link to="/" style={{ color: "var(--color-internal-sidebar-text)" }}>
            ← Về Website công khai
          </Link>
        </div>
      </aside>

      <div className="internal-content-column">
        <header className="internal-topbar">
          <div className="internal-topbar-left">
            <button
              ref={menuTriggerRef}
              type="button"
              className="mobile-menu-toggle"
              aria-label="Mở thanh điều hướng nội bộ"
              aria-expanded={sidebarOpen}
              aria-controls="internal-sidebar"
              onClick={() => setSidebarOpen((prev) => !prev)}
            >
              <svg
                width="20"
                height="20"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                aria-hidden="true"
              >
                <path d="M4 6h16M4 12h16M4 18h16" />
              </svg>
            </button>
            <nav aria-label="Đường dẫn điều hướng">
              <ol className="internal-breadcrumb-list">
                {breadcrumbs.map((crumb, index) => (
                  <li key={`${crumb.label}-${index}`} style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}>
                    {index > 0 && <span aria-hidden="true">/</span>}
                    {crumb.to ? (
                      <Link to={crumb.to} className="internal-breadcrumb-link">
                        {crumb.label}
                      </Link>
                    ) : (
                      <span className="internal-breadcrumb-current" aria-current="page">
                        {crumb.label}
                      </span>
                    )}
                  </li>
                ))}
              </ol>
            </nav>
          </div>

          <div className="internal-topbar-right">
            {isRefreshing && (
              <span className="badge badge-info" role="status" aria-live="polite">
                Đang làm mới phiên...
              </span>
            )}
            {user && (
              <div className="internal-user-chip">
                <span className="internal-user-name">{user.full_name}</span>
                <span className="internal-user-meta">
                  {roleLabelVi}
                  {user.employee_code ? ` · ${user.employee_code}` : ""}
                </span>
              </div>
            )}
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={handleLogout}
              disabled={isLoggingOut}
              aria-busy={isLoggingOut}
            >
              {isLoggingOut ? "Đang đăng xuất..." : "Đăng xuất"}
            </button>
          </div>
        </header>

        <main id="internal-main-content" className="internal-main">
          <Outlet />
        </main>
      </div>
    </div>
  );
};

export const InternalLayout: React.FC = () => (
  <ToastProvider>
    <InternalLayoutShell />
  </ToastProvider>
);
