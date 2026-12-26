import React, { useMemo } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { InlineFeedback } from "../../../components/internal";
import { useAuth } from "../../../context/AuthContext";
import { ApiClientError, type ValidationFieldError } from "../../../types/api";
import { getMlCapabilities } from "../mlAccess";

export const MlWorkspaceShell: React.FC = () => {
  const { user } = useAuth();
  const caps = useMemo(() => getMlCapabilities(user), [user]);

  return (
    <div className="stack-md">
      <nav className="mip-crm-subnav" aria-label="Điều hướng phân hệ Dự báo & Giải thích">
        {caps.canReadRegistry && (
          <NavLink
            to="/internal/ml"
            end
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Tổng quan mô hình
          </NavLink>
        )}
        {caps.canReadBenchmarks && (
          <NavLink
            to="/internal/ml/benchmarks"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Chẩn đoán & Khung đánh giá
          </NavLink>
        )}
        {caps.canReadExplainability && (
          <NavLink
            to="/internal/ml/explainability"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Giải thích mô hình
          </NavLink>
        )}
        {caps.canExecutePredictions && (
          <NavLink
            to="/internal/ml/predictions"
            className={({ isActive }) => `mip-crm-subnav-link ${isActive ? "active" : ""}`}
          >
            Dự báo chiến dịch
          </NavLink>
        )}
      </nav>

      <Outlet />
    </div>
  );
};

export interface MlErrorInfo {
  readonly status: "forbidden" | "validation" | "model_unavailable" | "network" | "error";
  readonly message: string;
  readonly requestId: string | null;
  readonly fieldErrors: readonly ValidationFieldError[];
}

export function mapMlApiError(err: unknown, fallback: string): MlErrorInfo {
  if (err instanceof ApiClientError) {
    if (err.status === 403) {
      return {
        status: "forbidden",
        message: err.message || "Tài khoản không có quyền ml:model:execute.",
        requestId: err.requestId,
        fieldErrors: [],
      };
    }
    if (err.status === 422) {
      return {
        status: "validation",
        message: err.message || "Dữ liệu đầu vào ML không đạt ràng buộc kiểm định.",
        requestId: err.requestId,
        fieldErrors: err.fieldErrors,
      };
    }
    if (err.status === 503) {
      return {
        status: "model_unavailable",
        message:
          "Dịch vụ dự báo hoặc tệp mô hình hiện chưa sẵn sàng (HTTP 503 MODEL_UNAVAILABLE). Vui lòng kiểm tra trạng thái hệ thống.",
        requestId: err.requestId,
        fieldErrors: [],
      };
    }
    if (err.isNetworkError) {
      return {
        status: "network",
        message: err.message || "Không thể kết nối tới máy chủ ML API.",
        requestId: err.requestId,
        fieldErrors: [],
      };
    }
    return {
      status: "error",
      message: err.message || fallback,
      requestId: err.requestId,
      fieldErrors: err.fieldErrors,
    };
  }
  return {
    status: "error",
    message: fallback,
    requestId: null,
    fieldErrors: [],
  };
}

export const MlErrorBanner: React.FC<{
  readonly error: MlErrorInfo;
  readonly onRetry?: () => void;
}> = ({ error, onRetry }) => {
  const titles: Record<MlErrorInfo["status"], string> = {
    forbidden: "Không có quyền truy cập mục Dự báo",
    validation: "Dữ liệu đầu vào dự đoán không hợp lệ",
    model_unavailable: "Dịch vụ dự báo hiện chưa sẵn sàng (HTTP 503 MODEL_UNAVAILABLE)",
    network: "Mất kết nối tới máy chủ ML API",
    error: "Không thể tải dữ liệu từ ML API",
  };

  return (
    <div className="stack-xs" role="alert">
      <InlineFeedback
        variant={
          error.status === "forbidden" ||
          error.status === "validation" ||
          error.status === "model_unavailable"
            ? "warning"
            : "error"
        }
        title={titles[error.status]}
        message={error.message}
      />
      {error.fieldErrors.length > 0 && (
        <ul className="mip-crm-field-error-list">
          {error.fieldErrors.map((fe, idx) => (
            <li key={`${fe.field}-${idx}`}>
              <code className="mono">{fe.field || "payload"}</code>: {fe.message}
            </li>
          ))}
        </ul>
      )}
      <div className="mip-dash-error-footer">
        {error.requestId && (
          <span className="mono mip-dash-request-id">Request ID: {error.requestId}</span>
        )}
        {onRetry && error.status !== "forbidden" && (
          <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>
            Thử lại
          </button>
        )}
      </div>
    </div>
  );
};

export function formatMlMetric(value: number | null | undefined, digits = 4): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "N/A";
  return value.toFixed(digits);
}

export function formatWapePct(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "N/A";
  return `${value.toFixed(2)}%`;
}

