import { ApiClientError, type ApiSuccessEnvelope } from "../types/api";
import type {
  CanonicalAccountType,
  ConsultationReceiptServiceItem,
  PublicConsultationReceipt,
  PublicConsultationRequestPayload,
} from "../types/publicIntake";
import { apiRequest } from "./apiClient";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isConsultationReceiptService(value: unknown): value is ConsultationReceiptServiceItem {
  if (!isRecord(value)) return false;
  return typeof value.service_code === "string" && typeof value.service_name === "string";
}

function isConsultationReceipt(value: unknown): value is PublicConsultationReceipt {
  if (!isRecord(value)) return false;
  return (
    typeof value.request_code === "string" &&
    typeof value.status === "string" &&
    typeof value.source_code === "string" &&
    Array.isArray(value.services) &&
    value.services.every(isConsultationReceiptService) &&
    typeof value.received_at === "string" &&
    typeof value.message === "string"
  );
}

export interface ConsultationContextFields {
  industry?: string;
  objective?: string;
  expectedTimeline?: string;
  details: string;
}

export const CONSULTATION_MESSAGE_MAX_LENGTH = 2000;

/**
 * Contract-safe message composer:
 * Backend `PublicConsultationRequestCreate` enforces `ConfigDict(extra="forbid")`
 * and does not declare dedicated top-level properties for `industry`, `objective`,
 * or `expected_timeline`. Rather than dropping user context or triggering HTTP 422,
 * filled business-context fields are preserved in structured lines inside `message`.
 */
export function composeConsultationMessage(fields: ConsultationContextFields): string {
  const sections: string[] = [];
  const industry = fields.industry?.trim();
  const objective = fields.objective?.trim();
  const timeline = fields.expectedTimeline?.trim();
  const details = fields.details.trim();

  if (industry) {
    sections.push(`Ngành hàng: ${industry}`);
  }
  if (objective) {
    sections.push(`Mục tiêu chính: ${objective}`);
  }
  if (timeline) {
    sections.push(`Khung thời gian dự kiến: ${timeline}`);
  }
  if (details) {
    sections.push(sections.length > 0 ? `Nhu cầu chi tiết:\n${details}` : details);
  }

  return sections.join("\n");
}

export interface AttributionParams {
  utm_source: string | null;
  utm_medium: string | null;
  utm_campaign: string | null;
  utm_content: string | null;
  utm_term: string | null;
  referrer_url: string | null;
}

/**
 * Read optional UTM parameters from the current URL and `document.referrer`,
 * strictly respecting backend max_length constraints.
 */
export function extractWebsiteAttribution(search: string): AttributionParams {
  try {
    const params = new URLSearchParams(search || "");
    const pick = (key: string, maxLen: number): string | null => {
      const raw = params.get(key)?.trim();
      return raw ? raw.slice(0, maxLen) : null;
    };
    const rawReferrer =
      typeof document !== "undefined" && typeof document.referrer === "string"
        ? document.referrer.trim()
        : "";

    return {
      utm_source: pick("utm_source", 100),
      utm_medium: pick("utm_medium", 100),
      utm_campaign: pick("utm_campaign", 150),
      utm_content: pick("utm_content", 150),
      utm_term: pick("utm_term", 150),
      referrer_url: rawReferrer ? rawReferrer.slice(0, 500) : null,
    };
  } catch {
    return {
      utm_source: null,
      utm_medium: null,
      utm_campaign: null,
      utm_content: null,
      utm_term: null,
      referrer_url: null,
    };
  }
}

export interface SubmitConsultationInput {
  full_name: string;
  email: string;
  phone?: string;
  company_name?: string;
  account_type?: CanonicalAccountType | null;
  budget_range?: string;
  service_codes: string[];
  message: string;
  privacy_consent_accepted: boolean;
  website_url_honeypot?: string;
  attribution?: AttributionParams;
  idempotency_key?: string | null;
}

/**
 * Submit a multi-service Consultation Request to POST /api/v1/public/consultation-requests.
 * Strictly sends only properties accepted by `PublicConsultationRequestCreate` (`extra="forbid"`).
 */
export async function submitPublicConsultationRequest(
  input: SubmitConsultationInput,
  signal?: AbortSignal
): Promise<PublicConsultationReceipt> {
  const normalizedCodes = Array.from(
    new Set(input.service_codes.map((code) => code.trim().toUpperCase()).filter(Boolean))
  ).slice(0, 9);

  const sanitizedBody: PublicConsultationRequestPayload = {
    full_name: input.full_name.trim(),
    email: input.email.trim().toLowerCase(),
    phone: input.phone && input.phone.trim() ? input.phone.trim() : null,
    company_name:
      input.company_name && input.company_name.trim() ? input.company_name.trim() : null,
    account_type: input.account_type ?? null,
    budget_range:
      input.budget_range && input.budget_range.trim()
        ? input.budget_range.trim()
        : null,
    service_codes: normalizedCodes,
    message: input.message.trim(),
    privacy_consent_accepted: input.privacy_consent_accepted,
    website_url_honeypot: input.website_url_honeypot ?? "",
    utm_source: input.attribution?.utm_source ?? null,
    utm_medium: input.attribution?.utm_medium ?? null,
    utm_campaign: input.attribution?.utm_campaign ?? null,
    utm_content: input.attribution?.utm_content ?? null,
    utm_term: input.attribution?.utm_term ?? null,
    referrer_url: input.attribution?.referrer_url ?? null,
    idempotency_key: input.idempotency_key ? input.idempotency_key.slice(0, 64) : null,
  };

  const response = await apiRequest<ApiSuccessEnvelope<unknown>>("/public/consultation-requests", {
    method: "POST",
    body: sanitizedBody,
    signal,
    skipAuth: true,
  });

  if (!response || response.success !== true || !isConsultationReceipt(response.data)) {
    throw new ApiClientError({
      message: "Phản hồi xác nhận yêu cầu tư vấn từ máy chủ không đúng định dạng.",
      status: 201,
      code: "INVALID_RESPONSE",
    });
  }

  return response.data;
}

