import React, { useRef, useState } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { InlineFeedback } from "../../components/internal/InternalStates";
import { useAuth } from "../../context/AuthContext";
import "../../styles/internal.css";
import { ApiClientError } from "../../types/api";

interface RedirectState {
  from?: { pathname?: string };
}

interface LoginFieldErrors {
  email?: string;
  password?: string;
}

const BASIC_EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export const InternalLoginPage: React.FC = () => {
  const {
    isAuthenticated,
    status,
    isLoading,
    error,
    lastLogoutOutcome,
    login,
    clearError,
    clearLogoutNotice,
  } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState<LoginFieldErrors>({});

  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  const redirectState = location.state as RedirectState | null;
  const candidatePath = redirectState?.from?.pathname;
  const targetPath =
    candidatePath &&
    candidatePath.startsWith("/internal/") &&
    candidatePath !== "/internal/login"
      ? candidatePath
      : "/internal/dashboard";

  if (isAuthenticated) {
    return <Navigate to={targetPath} replace />;
  }

  const handleEmailChange = (value: string) => {
    setEmail(value);
    if (fieldErrors.email) {
      setFieldErrors((prev) => ({ ...prev, email: undefined }));
    }
    if (error) clearError();
    if (lastLogoutOutcome) clearLogoutNotice();
  };

  const handlePasswordChange = (value: string) => {
    setPassword(value);
    if (fieldErrors.password) {
      setFieldErrors((prev) => ({ ...prev, password: undefined }));
    }
    if (error) clearError();
    if (lastLogoutOutcome) clearLogoutNotice();
  };

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    clearError();
    clearLogoutNotice();

    const normalizedEmail = email.trim().toLowerCase();
    const nextErrors: LoginFieldErrors = {};

    if (!normalizedEmail) {
      nextErrors.email = "Vui lòng nhập email nội bộ của bạn.";
    } else if (!BASIC_EMAIL_PATTERN.test(normalizedEmail)) {
      nextErrors.email = "Định dạng email chưa hợp lệ (ví dụ: name@company.com).";
    }

    if (!password) {
      nextErrors.password = "Vui lòng nhập mật khẩu đăng nhập.";
    }

    if (nextErrors.email || nextErrors.password) {
      setFieldErrors(nextErrors);
      if (nextErrors.email) {
        emailRef.current?.focus();
      } else if (nextErrors.password) {
        passwordRef.current?.focus();
      }
      return;
    }

    setFieldErrors({});
    if (normalizedEmail !== email) {
      setEmail(normalizedEmail);
    }

    try {
      await login({ email: normalizedEmail, password });
      setPassword("");
      navigate(targetPath, { replace: true });
    } catch (err: unknown) {
      // Clear password field on failed auth while preserving normalized email.
      setPassword("");
      if (err instanceof ApiClientError && err.fieldErrors.length > 0) {
        const mapped: LoginFieldErrors = {};
        for (const item of err.fieldErrors) {
          if (item.field === "email" && !mapped.email) mapped.email = item.message;
          if (item.field === "password" && !mapped.password) mapped.password = item.message;
        }
        if (mapped.email || mapped.password) {
          setFieldErrors(mapped);
        }
      }
      passwordRef.current?.focus();
    }
  };

  const emailErrorId = fieldErrors.email ? "internal-email-error" : undefined;
  const passwordErrorId = fieldErrors.password ? "internal-password-error" : undefined;
  const formErrorId = error ? "internal-login-error" : undefined;

  const emailDescribedBy = [emailErrorId, formErrorId].filter(Boolean).join(" ") || undefined;
  const passwordDescribedBy = [passwordErrorId, formErrorId].filter(Boolean).join(" ") || undefined;

  return (
    <div className="internal-login-shell">
      <main className="internal-login-card stack-md" aria-label="Đăng nhập nền tảng nội bộ">
        <div className="stack-sm">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "var(--space-3)" }}>
            <div className="internal-login-brand">
              <svg
                width="34"
                height="34"
                viewBox="0 0 36 36"
                fill="none"
                aria-hidden="true"
                style={{ flexShrink: 0 }}
              >
                <rect width="36" height="36" rx="8" fill="#1E3A8A" />
                <path d="M25 0H28C32.418 0 36 3.582 36 8V11L25 0Z" fill="#0F766E" />
                <path
                  d="M4.5 23V11H6.9L10.6 18.2V11H13V23H10.6L6.9 15.8V23H4.5ZM14.6 11H21.8V13.3H19.4V23H17V13.3H14.6V11ZM23.3 11H25.9L27.35 14.9L28.8 11H31.4L28.75 17L31.4 23H28.8L27.35 19.1L25.9 23H23.3L25.95 17L23.3 11Z"
                  fill="#FFFFFF"
                />
                <rect x="4.5" y="27" width="27" height="2.5" rx="1.25" fill="#2DD4BF" />
              </svg>
              <div>
                <span className="internal-login-brand-name">Hệ thống nội bộ NTX</span>
                <span className="internal-login-brand-tagline">
                  Numbers To Excellence · Phân tích & Quản trị Doanh nghiệp
                </span>
              </div>
            </div>
            <Link to="/" style={{ fontSize: "var(--text-xs)", fontWeight: 600, whiteSpace: "nowrap" }}>
              ← Website công khai
            </Link>
          </div>
          <h1 className="page-title" style={{ marginTop: "var(--space-2)" }}>
            Đăng nhập nội bộ
          </h1>
          <p style={{ color: "var(--color-text-secondary)", fontSize: "var(--text-xs)" }}>
            Cổng làm việc dành cho nhân sự nội bộ theo phân quyền vai trò.
          </p>
        </div>

        {status === "session_expired" && (
          <InlineFeedback
            variant="warning"
            title="Phiên đăng nhập đã hết hạn"
            message="Vui lòng xác thực lại để tiếp tục làm việc trên nền tảng nội bộ."
          />
        )}

        {lastLogoutOutcome && (
          <InlineFeedback
            variant={lastLogoutOutcome.serverRevoked ? "success" : "warning"}
            title={
              lastLogoutOutcome.serverRevoked
                ? "Đã đăng xuất an toàn"
                : "Đã xóa phiên trên trình duyệt"
            }
            message={lastLogoutOutcome.message}
          />
        )}

        {error && (
          <div id="internal-login-error" className="danger-banner" role="alert">
            {error}
          </div>
        )}

        <form className="stack-md" onSubmit={handleSubmit} noValidate>
          <div className="form-field">
            <label htmlFor="internal-email" className="form-label">
              Email nhân sự
            </label>
            <input
              ref={emailRef}
              id="internal-email"
              name="email"
              type="email"
              inputMode="email"
              autoComplete="username"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              required
              className={`form-input ${fieldErrors.email || error ? "form-input-invalid" : ""}`}
              placeholder="name@company.com"
              value={email}
              onChange={(e) => handleEmailChange(e.target.value)}
              aria-invalid={Boolean(fieldErrors.email || error)}
              aria-describedby={emailDescribedBy}
              disabled={isLoading}
            />
            {fieldErrors.email && (
              <p id="internal-email-error" className="form-field-error" role="alert">
                {fieldErrors.email}
              </p>
            )}
          </div>

          <div className="form-field">
            <label htmlFor="internal-password" className="form-label">
              Mật khẩu
            </label>
            <input
              ref={passwordRef}
              id="internal-password"
              name="password"
              type="password"
              autoComplete="current-password"
              required
              className={`form-input ${fieldErrors.password || error ? "form-input-invalid" : ""}`}
              value={password}
              onChange={(e) => handlePasswordChange(e.target.value)}
              aria-invalid={Boolean(fieldErrors.password || error)}
              aria-describedby={passwordDescribedBy}
              disabled={isLoading}
            />
            {fieldErrors.password && (
              <p id="internal-password-error" className="form-field-error" role="alert">
                {fieldErrors.password}
              </p>
            )}
          </div>

          <button
            type="submit"
            className="btn btn-primary"
            disabled={isLoading}
            aria-busy={isLoading}
          >
            {isLoading ? "Đang xác thực..." : "Đăng nhập vào nền tảng nội bộ"}
          </button>
        </form>

        <p className="internal-login-session-note">
          Bảo mật phiên: Phiên làm việc nội bộ được lưu trong bộ nhớ trình duyệt để tăng bảo mật, nên tải lại trang (F5) sẽ yêu cầu đăng nhập lại.
        </p>
      </main>
    </div>
  );
};

export default InternalLoginPage;
