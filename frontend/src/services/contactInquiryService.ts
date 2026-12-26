import { ApiClientError, type ApiSuccessEnvelope } from "../types/api";
import type {
  ClassifiedIntakeError,
  PublicContactInquiryReceipt,
  PublicContactInquiryRequest,
} from "../types/publicIntake";
import { apiRequest } from "./apiClient";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isContactInquiryReceipt(value: unknown): value is PublicContactInquiryReceipt {
  if (!isRecord(value)) return false;
  return (
    typeof value.inquiry_code === "string" &&
    value.status === "NEW" &&
    typeof value.source_code === "string" &&
    typeof value.received_at === "string" &&
    typeof value.message === "string"
  );
}

/**
 * Generate a <= 64-char client idempotency key for one logical submission.
 * Callers must keep this key stable across retries of the same logical submission,
 * and regenerate only when starting a brand-new submission.
 */
export function createIntakeIdempotencyKey(prefix: "inq" | "cons"): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `${prefix}-${crypto.randomUUID()}`.slice(0, 64);
  }
  const rand = Math.random().toString(36).slice(2, 12);
  return `${prefix}-${Date.now().toString(36)}-${rand}`.slice(0, 64);
}

/**
 * Map normalized ApiClientError to user-safe Vietnamese public intake feedback.
 * Never exposes stack traces or internal server details.
 */
export function classifyPublicIntakeError(err: unknown): ClassifiedIntakeError {
  if (err instanceof ApiClientError) {
    if (err.isNetworkError) {
      return {
        kind: "network",
        title: "Không thể kết nối tới máy chủ",
        message:
          "Vui lòng kiểm tra kết nối mạng và thử gửi lại. Thông tin bạn đã điền vẫn được giữ nguyên.",
        code: err.code,
        requestId: err.requestId,
      };
    }

    if (err.status === 429 || err.code === "RATE_LIMITED") {
      return {
        kind: "rate_limit",
        title: "Bạn đã gửi quá nhiều yêu cầu trong thời gian ngắn",
        message:
          "Hệ thống giới hạn số lần gửi liên tiếp để chống spam (tối đa 5 yêu cầu mỗi 15 phút). Vui lòng đợi ít phút rồi thử lại.",
        code: err.code,
        requestId: err.requestId,
      };
    }

    if (err.status === 409 || err.code === "CONFLICT") {
      return {
        kind: "duplicate",
        title: "Yêu cầu tương tự đã được tiếp nhận",
        message:
          err.message ||
          "Hệ thống ghi nhận yêu cầu trùng lặp vừa được gửi trước đó. Bạn không cần gửi lại nhiều lần.",
        code: err.code,
        requestId: err.requestId,
      };
    }

    if (err.status === 400) {
      return {
        kind: "honeypot",
        title: "Yêu cầu gửi lên không hợp lệ",
        message:
          "Hệ thống từ chối yêu cầu do phát hiện dữ liệu không hợp lệ. Vui lòng tải lại trang và kiểm tra thông tin trước khi gửi.",
        code: err.code,
        requestId: err.requestId,
      };
    }

    if (err.status === 422 || err.code === "VALIDATION_ERROR") {
      const lower = err.message.toLowerCase();
      const isConsent = lower.includes("bảo mật") || lower.includes("consent");
      return {
        kind: isConsent ? "consent" : "validation",
        title: isConsent ? "Chưa xác nhận chính sách bảo mật" : "Thông tin gửi lên chưa hợp lệ",
        message: err.message || "Vui lòng kiểm tra lại các trường bắt buộc và thử gửi lại.",
        code: err.code,
        requestId: err.requestId,
      };
    }

    if (err.status >= 500) {
      return {
        kind: "server",
        title: "Hệ thống tạm thời gián đoạn",
        message:
          "Không thể xử lý yêu cầu vào lúc này. Thông tin bạn đã nhập vẫn được giữ nguyên — vui lòng thử lại sau ít phút.",
        code: err.code,
        requestId: err.requestId,
      };
    }

    return {
      kind: "server",
      title: "Không thể gửi yêu cầu",
      message: err.message || "Đã xảy ra lỗi khi gửi yêu cầu. Vui lòng thử lại.",
      code: err.code,
      requestId: err.requestId,
    };
  }

  return {
    kind: "server",
    title: "Không thể gửi yêu cầu",
    message: "Đã xảy ra sự cố ngoài dự kiến. Vui lòng kiểm tra lại thông tin và thử lại.",
    code: "HTTP_ERROR",
    requestId: null,
  };
}

/**
 * Submit a general Contact Inquiry to POST /api/v1/public/contact-inquiries.
 * Strictly sends only fields allowed by `PublicContactInquiryCreate` (`extra="forbid"`).
 */
export async function submitPublicContactInquiry(
  payload: PublicContactInquiryRequest,
  signal?: AbortSignal
): Promise<PublicContactInquiryReceipt> {
  const sanitizedBody: PublicContactInquiryRequest = {
    full_name: payload.full_name.trim(),
    email: payload.email.trim().toLowerCase(),
    phone: payload.phone && payload.phone.trim() ? payload.phone.trim() : null,
    company_name:
      payload.company_name && payload.company_name.trim() ? payload.company_name.trim() : null,
    subject: payload.subject.trim(),
    message: payload.message.trim(),
    privacy_consent_accepted: payload.privacy_consent_accepted,
    website_url_honeypot: payload.website_url_honeypot ?? "",
    idempotency_key: payload.idempotency_key ? payload.idempotency_key.slice(0, 64) : null,
  };

  const response = await apiRequest<ApiSuccessEnvelope<unknown>>("/public/contact-inquiries", {
    method: "POST",
    body: sanitizedBody,
    signal,
    skipAuth: true,
  });

  if (!response || response.success !== true || !isContactInquiryReceipt(response.data)) {
    throw new ApiClientError({
      message: "Phản hồi xác nhận tiếp nhận liên hệ từ máy chủ không đúng định dạng.",
      status: 201,
      code: "INVALID_RESPONSE",
    });
  }

  return response.data;
}

