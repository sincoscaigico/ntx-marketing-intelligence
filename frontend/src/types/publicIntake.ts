/**
 * Strictly verified TypeScript contracts for Public Website intake endpoints.
 * Source of truth:
 * - backend/app/api/v1/endpoints/crm.py
 * - backend/app/schemas/crm_workflow.py (`ConfigDict(extra="forbid")`)
 * - backend/app/services/public_contact_service.py
 * - backend/app/services/crm_workflow_service.py
 */

export type CanonicalAccountType = "INDIVIDUAL" | "BUSINESS" | "PARTNER";

export type PublicSubmissionPhase =
  | "idle"
  | "validating"
  | "submitting"
  | "success"
  | "error";

export type PublicIntakeErrorKind =
  | "validation"
  | "consent"
  | "honeypot"
  | "duplicate"
  | "rate_limit"
  | "network"
  | "server";

export interface ClassifiedIntakeError {
  kind: PublicIntakeErrorKind;
  title: string;
  message: string;
  code: string;
  requestId: string | null;
}

/**
 * Request body for POST /api/v1/public/contact-inquiries
 * Matches Pydantic `PublicContactInquiryCreate` (`extra="forbid"`).
 */
export interface PublicContactInquiryRequest {
  full_name: string;
  email: string;
  phone?: string | null;
  company_name?: string | null;
  subject: string;
  message: string;
  privacy_consent_accepted: boolean;
  website_url_honeypot?: string | null;
  idempotency_key?: string | null;
}

/**
 * Public confirmation receipt for POST /api/v1/public/contact-inquiries (HTTP 201).
 * Contains zero internal database IDs.
 */
export interface PublicContactInquiryReceipt {
  inquiry_code: string;
  status: "NEW";
  source_code: string;
  received_at: string;
  message: string;
}

/**
 * Request body for POST /api/v1/public/consultation-requests
 * Matches Pydantic `PublicConsultationRequestCreate` (`extra="forbid"`).
 */
export interface PublicConsultationRequestPayload {
  full_name: string;
  email: string;
  phone?: string | null;
  company_name?: string | null;
  account_type?: CanonicalAccountType | null;
  budget_range?: string | null;
  service_codes: string[];
  message: string;
  privacy_consent_accepted: boolean;
  website_url_honeypot?: string | null;
  utm_source?: string | null;
  utm_medium?: string | null;
  utm_campaign?: string | null;
  utm_content?: string | null;
  utm_term?: string | null;
  referrer_url?: string | null;
  idempotency_key?: string | null;
}

export interface ConsultationReceiptServiceItem {
  service_code: string;
  service_name: string;
}

/**
 * Public confirmation receipt for POST /api/v1/public/consultation-requests (HTTP 201).
 * Contains zero internal database IDs.
 */
export interface PublicConsultationReceipt {
  request_code: string;
  status: string;
  source_code: string;
  services: ConsultationReceiptServiceItem[];
  received_at: string;
  message: string;
}

