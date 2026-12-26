import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { EmptyState, ErrorState, LoadingState } from "../../../components/feedback/FeedbackStates";
import {
  CONSULTATION_MESSAGE_MAX_LENGTH,
  composeConsultationMessage,
  extractWebsiteAttribution,
  submitPublicConsultationRequest,
} from "../../../services/consultationService";
import {
  classifyPublicIntakeError,
  createIntakeIdempotencyKey,
} from "../../../services/contactInquiryService";
import { getPublicServices } from "../../../services/publicServices";
import { ApiClientError } from "../../../types/api";
import type {
  CanonicalAccountType,
  ClassifiedIntakeError,
  PublicConsultationReceipt,
  PublicSubmissionPhase,
} from "../../../types/publicIntake";
import type { PublicServiceListItem } from "../../../types/services";
import { getPublicCategoryDisplayLabel } from "../about/aboutContent";

interface ConsultationFormValues {
  selectedServiceCodes: string[];
  fullName: string;
  email: string;
  phone: string;
  companyName: string;
  accountType: CanonicalAccountType;
  industry: string;
  objective: string;
  details: string;
  budgetRange: string;
  expectedTimeline: string;
  privacyConsent: boolean;
  honeypot: string;
}

type ConsultationFieldName =
  | "selectedServiceCodes"
  | "fullName"
  | "email"
  | "phone"
  | "companyName"
  | "details"
  | "budgetRange"
  | "privacyConsent";

type ConsultationFieldErrors = Partial<Record<ConsultationFieldName, string>>;

const INITIAL_CONSULTATION_VALUES: ConsultationFormValues = {
  selectedServiceCodes: [],
  fullName: "",
  email: "",
  phone: "",
  companyName: "",
  accountType: "BUSINESS",
  industry: "",
  objective: "",
  details: "",
  budgetRange: "",
  expectedTimeline: "",
  privacyConsent: false,
  honeypot: "",
};

const FIELD_IDS: Record<ConsultationFieldName, string> = {
  selectedServiceCodes: "consultation-services-group",
  fullName: "consultation-full-name",
  email: "consultation-email",
  phone: "consultation-phone",
  companyName: "consultation-company-name",
  details: "consultation-details",
  budgetRange: "consultation-budget-range",
  privacyConsent: "consultation-privacy-consent",
};

const BUDGET_PRESETS = [
  "",
  "Dưới 30 triệu VNĐ / tháng",
  "30 - 80 triệu VNĐ / tháng",
  "80 - 200 triệu VNĐ / tháng",
  "Trên 200 triệu VNĐ / tháng",
  "Chưa xác định, cần tư vấn dự toán",
] as const;

const TIMELINE_OPTIONS = [
  "",
  "Triển khai ngay trong 2 tuần tới",
  "Trong vòng 1 tháng tới",
  "Trong quý tới (1 - 3 tháng)",
  "Đang khảo sát và lập kế hoạch",
] as const;

const EMAIL_PATTERN = /^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/;

function validateConsultationField(
  field: ConsultationFieldName,
  values: ConsultationFormValues
): string | undefined {
  switch (field) {
    case "selectedServiceCodes": {
      if (values.selectedServiceCodes.length < 1) {
        return "Vui lòng chọn ít nhất 1 dịch vụ bạn cần tư vấn.";
      }
      if (values.selectedServiceCodes.length > 9) {
        return "Số lượng dịch vụ tối đa cho mỗi yêu cầu là 9 dịch vụ.";
      }
      return undefined;
    }
    case "fullName": {
      const v = values.fullName.trim();
      if (!v) return "Vui lòng nhập họ và tên người liên hệ.";
      if (v.length < 2) return "Họ và tên cần có ít nhất 2 ký tự.";
      if (v.length > 120) return "Họ và tên không được vượt quá 120 ký tự.";
      return undefined;
    }
    case "email": {
      const v = values.email.trim().toLowerCase();
      if (!v) return "Vui lòng nhập địa chỉ email liên hệ.";
      if (v.length < 5 || v.length > 120 || !EMAIL_PATTERN.test(v)) {
        return "Định dạng email chưa hợp lệ (ví dụ: name@company.com).";
      }
      return undefined;
    }
    case "phone": {
      const v = values.phone.trim();
      if (!v) return undefined;
      if (v.length > 30) return "Số điện thoại không được vượt quá 30 ký tự.";
      const digits = v.replace(/\D/g, "");
      if (digits.length < 7) return "Số điện thoại cần có ít nhất 7 chữ số hợp lệ.";
      return undefined;
    }
    case "companyName": {
      if (values.companyName.trim().length > 150) {
        return "Tên doanh nghiệp không được vượt quá 150 ký tự.";
      }
      return undefined;
    }
    case "budgetRange": {
      if (values.budgetRange.trim().length > 60) {
        return "Mức ngân sách không được vượt quá 60 ký tự.";
      }
      return undefined;
    }
    case "details": {
      const composed = composeConsultationMessage({
        industry: values.industry,
        objective: values.objective,
        expectedTimeline: values.expectedTimeline,
        details: values.details,
      });
      if (values.details.trim().length < 5) {
        return "Vui lòng mô tả nhu cầu tư vấn tối thiểu 5 ký tự.";
      }
      if (composed.length > CONSULTATION_MESSAGE_MAX_LENGTH) {
        return `Tổng nội dung nhu cầu vượt quá ${CONSULTATION_MESSAGE_MAX_LENGTH} ký tự.`;
      }
      return undefined;
    }
    case "privacyConsent": {
      if (!values.privacyConsent) {
        return "Vui lòng xác nhận đồng ý chính sách bảo mật thông tin trước khi gửi yêu cầu.";
      }
      return undefined;
    }
  }
}

function validateAllConsultationFields(values: ConsultationFormValues): ConsultationFieldErrors {
  const fields: ConsultationFieldName[] = [
    "selectedServiceCodes",
    "fullName",
    "email",
    "phone",
    "companyName",
    "budgetRange",
    "details",
    "privacyConsent",
  ];
  const errors: ConsultationFieldErrors = {};
  for (const field of fields) {
    const err = validateConsultationField(field, values);
    if (err) errors[field] = err;
  }
  return errors;
}

export const ConsultationPage: React.FC = () => {
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const preselectParam = searchParams.get("service")?.trim().toUpperCase() ?? null;

  const [services, setServices] = useState<PublicServiceListItem[]>([]);
  const [loadingServices, setLoadingServices] = useState<boolean>(true);
  const [servicesError, setServicesError] = useState<ApiClientError | null>(null);
  const [reloadServicesTick, setReloadServicesTick] = useState<number>(0);
  const [activeCategory, setActiveCategory] = useState<string>("ALL");

  const [values, setValues] = useState<ConsultationFormValues>(INITIAL_CONSULTATION_VALUES);
  const [fieldErrors, setFieldErrors] = useState<ConsultationFieldErrors>({});
  const [phase, setPhase] = useState<PublicSubmissionPhase>("idle");
  const [apiError, setApiError] = useState<ClassifiedIntakeError | null>(null);
  const [receipt, setReceipt] = useState<PublicConsultationReceipt | null>(null);

  const preselectAppliedRef = useRef<boolean>(false);
  const idempotencyKeyRef = useRef<string>(createIntakeIdempotencyKey("cons"));
  const errorSummaryRef = useRef<HTMLDivElement>(null);
  const receiptRef = useRef<HTMLDivElement>(null);

  const isSubmitting = phase === "submitting";

  const loadServices = useCallback(async (signal?: AbortSignal) => {
    setLoadingServices(true);
    setServicesError(null);
    try {
      const items = await getPublicServices(signal);
      setServices(items);
    } catch (err: unknown) {
      if (err instanceof ApiClientError && err.isAborted) {
        return;
      }
      setServicesError(
        err instanceof ApiClientError
          ? err
          : new ApiClientError({
              message: "Không thể tải danh mục dịch vụ từ máy chủ.",
              status: 0,
              code: "HTTP_ERROR",
            })
      );
    } finally {
      if (!signal?.aborted) {
        setLoadingServices(false);
      }
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadServices(controller.signal);
    return () => controller.abort();
  }, [loadServices, reloadServicesTick]);

  useEffect(() => {
    if (preselectAppliedRef.current || !preselectParam || services.length === 0) return;
    const matched = services.find((item) => item.code.toUpperCase() === preselectParam);
    if (matched) {
      preselectAppliedRef.current = true;
      setValues((prev) =>
        prev.selectedServiceCodes.includes(matched.code)
          ? prev
          : { ...prev, selectedServiceCodes: [...prev.selectedServiceCodes, matched.code] }
      );
    }
  }, [preselectParam, services]);

  const categories = useMemo(() => {
    const unique = Array.from(new Set(services.map((item) => item.category))).sort();
    return ["ALL", ...unique];
  }, [services]);

  const visibleServices = useMemo(() => {
    if (activeCategory === "ALL") return services;
    return services.filter((item) => item.category === activeCategory);
  }, [services, activeCategory]);

  const selectedServiceObjects = useMemo(() => {
    const codeSet = new Set(values.selectedServiceCodes);
    return services.filter((item) => codeSet.has(item.code));
  }, [services, values.selectedServiceCodes]);

  const composedMessage = useMemo(
    () =>
      composeConsultationMessage({
        industry: values.industry,
        objective: values.objective,
        expectedTimeline: values.expectedTimeline,
        details: values.details,
      }),
    [values.industry, values.objective, values.expectedTimeline, values.details]
  );

  const updateField = <K extends keyof ConsultationFormValues>(
    field: K,
    nextValue: ConsultationFormValues[K]
  ) => {
    setValues((prev) => ({ ...prev, [field]: nextValue }));
    const fieldKey = field as keyof ConsultationFormValues;
    if (
      fieldKey === "selectedServiceCodes" ||
      fieldKey === "fullName" ||
      fieldKey === "email" ||
      fieldKey === "phone" ||
      fieldKey === "companyName" ||
      fieldKey === "budgetRange" ||
      fieldKey === "details" ||
      fieldKey === "privacyConsent"
    ) {
      if (fieldErrors[fieldKey]) {
        setFieldErrors((prev) => ({ ...prev, [fieldKey]: undefined }));
      }
    }
    if (apiError) {
      if (apiError.kind === "duplicate") {
        idempotencyKeyRef.current = createIntakeIdempotencyKey("cons");
      }
      setApiError(null);
      setPhase("idle");
    }
  };

  const toggleServiceCode = (code: string) => {
    setValues((prev) => {
      const exists = prev.selectedServiceCodes.includes(code);
      const nextCodes = exists
        ? prev.selectedServiceCodes.filter((c) => c !== code)
        : [...prev.selectedServiceCodes, code];
      return { ...prev, selectedServiceCodes: nextCodes };
    });
    if (fieldErrors.selectedServiceCodes) {
      setFieldErrors((prev) => ({ ...prev, selectedServiceCodes: undefined }));
    }
    if (apiError) {
      if (apiError.kind === "duplicate") {
        idempotencyKeyRef.current = createIntakeIdempotencyKey("cons");
      }
      setApiError(null);
      setPhase("idle");
    }
  };

  const handleFieldBlur = (field: ConsultationFieldName) => {
    const err = validateConsultationField(field, values);
    setFieldErrors((prev) => ({ ...prev, [field]: err }));
  };

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (isSubmitting) return;

    setPhase("validating");
    setApiError(null);

    const nextErrors = validateAllConsultationFields(values);
    if (Object.keys(nextErrors).length > 0) {
      setFieldErrors(nextErrors);
      setPhase("idle");
      queueMicrotask(() => errorSummaryRef.current?.focus());
      return;
    }

    setFieldErrors({});
    setPhase("submitting");

    try {
      const attribution = extractWebsiteAttribution(location.search);
      const result = await submitPublicConsultationRequest({
        full_name: values.fullName,
        email: values.email,
        phone: values.phone || undefined,
        company_name: values.companyName || undefined,
        account_type: values.accountType,
        budget_range: values.budgetRange || undefined,
        service_codes: values.selectedServiceCodes,
        message: composedMessage,
        privacy_consent_accepted: values.privacyConsent,
        website_url_honeypot: values.honeypot,
        attribution,
        idempotency_key: idempotencyKeyRef.current,
      });

      setReceipt(result);
      setPhase("success");
      queueMicrotask(() => receiptRef.current?.focus());
    } catch (err: unknown) {
      const classified = classifyPublicIntakeError(err);
      setApiError(classified);
      setPhase("error");
      queueMicrotask(() => errorSummaryRef.current?.focus());
    }
  };

  const handleStartNewConsultation = () => {
    setValues(INITIAL_CONSULTATION_VALUES);
    setFieldErrors({});
    setApiError(null);
    setReceipt(null);
    setPhase("idle");
    preselectAppliedRef.current = true;
    idempotencyKeyRef.current = createIntakeIdempotencyKey("cons");
  };

  const composedLength = composedMessage.length;
  const remainingComposedChars = CONSULTATION_MESSAGE_MAX_LENGTH - composedLength;
  const isNearMessageLimit =
    composedLength >= CONSULTATION_MESSAGE_MAX_LENGTH - 200 &&
    composedLength <= CONSULTATION_MESSAGE_MAX_LENGTH;
  const isOverMessageLimit = composedLength > CONSULTATION_MESSAGE_MAX_LENGTH;

  const summaryEntries = (Object.keys(fieldErrors) as ConsultationFieldName[])
    .filter((key) => Boolean(fieldErrors[key]))
    .map((key) => ({ field: key, id: FIELD_IDS[key], message: fieldErrors[key] as string }));

  return (
    <div>
      {/* Header Band */}
      <section
        className="ntx-poster-hero"
        style={{ padding: "36px 24px 40px" }}
        aria-labelledby="consultation-hero-heading"
      >
        <div className="home-inner">
          <span className="ntx-section-eyebrow">Liên hệ & Tư vấn giải pháp</span>
          <h1 id="consultation-hero-heading" className="pub-page-title" style={{ maxWidth: "24ch" }}>
            Nhận tư vấn phân tích dữ liệu & tối ưu ngân sách cùng NTX
          </h1>
          <p className="pub-page-lead" style={{ marginBottom: 0 }}>
            Chia sẻ bài toán tiếp thị và nhóm giải pháp ưu tiên — yêu cầu của bạn được chuyển thẳng tới đội ngũ chuyên gia để chuẩn bị phương án làm việc sát thực tế.
          </p>
        </div>
      </section>

      {/* Split Section: Left Info + NTX App Mockup | Right Sleek White Consultation Form */}
      <section className="ntx-bento-section" aria-label="Thông tin và biểu mẫu nhận tư vấn">
        <div role="status" aria-live="polite" className="sr-only">
          {phase === "submitting" && "Đang gửi yêu cầu tư vấn tới hệ thống..."}
          {phase === "success" && "Yêu cầu tư vấn của bạn đã được tiếp nhận thành công."}
          {phase === "error" && apiError
            ? `Gửi yêu cầu tư vấn không thành công: ${apiError.title}`
            : ""}
        </div>

        <div className="ntx-consult-split">
          {/* Left Column: Info + App Preview Mockup */}
          <aside className="ntx-consult-left" aria-label="Thông tin hỗ trợ và mô phỏng nền tảng">
            <div className="ntx-app-preview-card ntx-reveal">
              <div className="ntx-mockup-topbar">
                <div className="ntx-mockup-dots">
                  <span />
                  <span />
                  <span />
                </div>
                <span className="mono">NTX WORKSPACE · DỰ BÁO & KỊCH BẢN</span>
              </div>

              <h2 style={{ fontSize: "1.15rem", fontWeight: 700, color: "#ffffff", marginBottom: "8px" }}>
                Quy trình chuẩn bị phiên tư vấn 1:1
              </h2>
              <p style={{ fontSize: "0.86rem", color: "#cbd5e1", lineHeight: 1.6, marginBottom: "16px" }}>
                Ngay khi tiếp nhận yêu cầu, hệ thống phân loại bài toán theo nhóm năng lực để chuyên gia phân tích và trưởng nhóm tư vấn chuẩn bị sẵn khung đối chiếu:
              </p>

              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "10px", marginBottom: "16px" }}>
                <div style={{ background: "rgba(255,255,255,0.06)", borderRadius: "10px", padding: "12px" }}>
                  <div style={{ fontSize: "0.7rem", color: "#94a3b8" }}>Chuỗi phân tích mẫu</div>
                  <div className="mono" style={{ fontSize: "1.1rem", fontWeight: 800, color: "#fbbf24" }}>
                    52 tuần · 36 cấu hình
                  </div>
                </div>
                <div style={{ background: "rgba(255,255,255,0.06)", borderRadius: "10px", padding: "12px" }}>
                  <div style={{ fontSize: "0.7rem", color: "#94a3b8" }}>Dịch vụ đang chọn</div>
                  <div className="mono" style={{ fontSize: "1.1rem", fontWeight: 800, color: "#34d399" }}>
                    {selectedServiceObjects.length} giải pháp
                  </div>
                </div>
              </div>

              <svg viewBox="0 0 320 82" width="100%" height="82" fill="none" aria-hidden="true">
                <rect x="0" y="0" width="320" height="82" rx="10" fill="rgba(15,23,42,0.55)" />
                <polyline
                  points="18,62 68,54 118,46 168,36 218,22 268,18 302,12"
                  stroke="#fbbf24"
                  strokeWidth="2.6"
                  strokeLinecap="round"
                />
                <polyline
                  points="18,68 68,62 118,58 168,50 218,44 268,40 302,38"
                  stroke="#38bdf8"
                  strokeWidth="2"
                  strokeDasharray="4 4"
                  strokeLinecap="round"
                />
                <circle cx="218" cy="22" r="4" fill="#34d399" />
                <circle cx="302" cy="12" r="4.5" fill="#fbbf24" />
              </svg>

              {selectedServiceObjects.length > 0 && (
                <div style={{ marginTop: "14px", paddingTop: "12px", borderTop: "1px solid rgba(255,255,255,0.12)" }}>
                  <div style={{ fontSize: "0.76rem", fontWeight: 700, color: "#fde68a", marginBottom: "8px" }}>
                    Giải pháp bạn đã đánh dấu:
                  </div>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: "6px" }}>
                    {selectedServiceObjects.map((srv) => (
                      <button
                        key={srv.code}
                        type="button"
                        onClick={() => toggleServiceCode(srv.code)}
                        disabled={isSubmitting}
                        style={{
                          padding: "4px 10px",
                          borderRadius: "999px",
                          border: "1px solid rgba(251,191,36,0.45)",
                          background: "rgba(245,158,11,0.18)",
                          color: "#ffffff",
                          fontSize: "0.76rem",
                          fontWeight: 600,
                        }}
                        aria-label={`Bỏ chọn dịch vụ ${srv.name}`}
                      >
                        {srv.name} ✕
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>

            <div className="card" style={{ borderRadius: "16px" }}>
              <h3 style={{ fontSize: "1.02rem", fontWeight: 700, color: "#0b192c", marginBottom: "12px" }}>
                Cam kết làm việc của NTX
              </h3>
              <ul className="stack-sm" style={{ listStyle: "none", fontSize: "0.88rem", color: "#334155" }}>
                <li style={{ display: "flex", gap: "10px" }}>
                  <span style={{ color: "#d98a1c", fontWeight: 800 }}>01.</span>
                  <span>Phân tích đúng trọng tâm hiệu quả đầu tư, không chào gói dịch vụ dàn trải.</span>
                </li>
                <li style={{ display: "flex", gap: "10px" }}>
                  <span style={{ color: "#d98a1c", fontWeight: 800 }}>02.</span>
                  <span>Minh bạch giả định dự báo, điểm hòa vốn và phạm vi dữ liệu áp dụng.</span>
                </li>
                <li style={{ display: "flex", gap: "10px" }}>
                  <span style={{ color: "#d98a1c", fontWeight: 800 }}>03.</span>
                  <span>Bảo mật nghiêm ngặt thông tin doanh nghiệp theo phân quyền nội bộ.</span>
                </li>
              </ul>

              <div style={{ marginTop: "16px", paddingTop: "14px", borderTop: "1px solid #e2e8f0", fontSize: "0.84rem" }}>
                <span style={{ color: "#64748b" }}>Cần gửi câu hỏi hợp tác chung? </span>
                <Link to="/contact" style={{ fontWeight: 700, color: "#b87112" }}>
                  Mở biểu mẫu liên hệ nhanh →
                </Link>
              </div>
            </div>
          </aside>

          {/* Right Column: Sleek White Consultation Form or Confirmation Receipt */}
          <div className="ntx-form-card-sleek ntx-reveal ntx-delay-1">
            {phase === "success" && receipt ? (
              <div
                ref={receiptRef}
                tabIndex={-1}
                className="pub-receipt-panel"
                aria-labelledby="consultation-receipt-heading"
              >
                <span className="home-service-ml-tag">Đã tiếp nhận yêu cầu tư vấn</span>
                <h2 id="consultation-receipt-heading" className="pub-receipt-title">
                  Yêu cầu tư vấn của bạn đã được ghi nhận
                </h2>
                <p className="pub-receipt-message">{receipt.message}</p>

                <dl className="pub-receipt-meta">
                  <div>
                    <dt>Mã yêu cầu tư vấn</dt>
                    <dd className="mono">{receipt.request_code}</dd>
                  </div>
                  <div>
                    <dt>Trạng thái tiếp nhận</dt>
                    <dd className="mono">{receipt.status}</dd>
                  </div>
                  <div>
                    <dt>Nguồn ghi nhận</dt>
                    <dd className="mono">{receipt.source_code}</dd>
                  </div>
                  <div>
                    <dt>Thời điểm tiếp nhận</dt>
                    <dd className="mono">
                      {new Date(receipt.received_at).toLocaleString("vi-VN")}
                    </dd>
                  </div>
                </dl>

                {receipt.services.length > 0 && (
                  <div className="pub-receipt-services">
                    <h3>Dịch vụ đã đăng ký tư vấn ({receipt.services.length})</h3>
                    <ul>
                      {receipt.services.map((srv) => (
                        <li key={srv.service_code}>
                          <span>{srv.service_name}</span>
                          <span className="mono">{srv.service_code}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                <div className="pub-receipt-actions">
                  <button
                    type="button"
                    className="ntx-btn-amber"
                    onClick={handleStartNewConsultation}
                  >
                    Gửi thêm yêu cầu tư vấn khác
                  </button>
                  <Link to="/du-an" className="btn btn-secondary">
                    Xem dự án thực tế
                  </Link>
                </div>
              </div>
            ) : (
              <form className="consult-form-stack" onSubmit={handleSubmit} noValidate>
                <div className="pub-form-header" style={{ marginBottom: "8px" }}>
                  <h2>Đăng ký tư vấn giải pháp doanh nghiệp</h2>
                  <p>
                    Điền thông tin liên hệ và chọn ít nhất 1 dịch vụ quan tâm để kết nối trực tiếp với chuyên gia NTX.
                  </p>
                </div>

                {/* Anti-bot honeypot field */}
                <div className="pub-honeypot" aria-hidden="true">
                  <label htmlFor="consultation-website-url">Website</label>
                  <input
                    id="consultation-website-url"
                    name="website_url_honeypot"
                    type="text"
                    tabIndex={-1}
                    autoComplete="off"
                    value={values.honeypot}
                    onChange={(e) => updateField("honeypot", e.target.value)}
                  />
                </div>

                {(summaryEntries.length > 0 || apiError) && (
                  <div
                    ref={errorSummaryRef}
                    tabIndex={-1}
                    role="alert"
                    className={`pub-error-summary ${
                      apiError?.kind === "duplicate" ? "pub-error-summary-warn" : ""
                    }`}
                    aria-labelledby="consultation-error-summary-title"
                  >
                    <h3 id="consultation-error-summary-title">
                      {apiError
                        ? apiError.title
                        : "Vui lòng kiểm tra lại các thông tin bắt buộc trước khi gửi"}
                    </h3>

                    {apiError && (
                      <div className="stack-sm">
                        <p>{apiError.message}</p>
                      </div>
                    )}

                    {summaryEntries.length > 0 && (
                      <ul>
                        {summaryEntries.map((item) => (
                          <li key={item.field}>
                            <a href={`#${item.id}`}>{item.message}</a>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}

                {/* 1. Chọn dịch vụ */}
                <fieldset
                  id={FIELD_IDS.selectedServiceCodes}
                  tabIndex={-1}
                  className="consult-fieldset"
                  style={{ border: "none", padding: 0 }}
                  aria-describedby={
                    fieldErrors.selectedServiceCodes ? "consultation-services-error" : undefined
                  }
                >
                  <legend className="consult-step-legend">
                    <span className="consult-step-num" aria-hidden="true">01</span>
                    <span>
                      Chọn giải pháp quan tâm <span className="pub-required-mark">*</span>
                    </span>
                  </legend>

                  {!loadingServices && !servicesError && services.length > 0 && (
                    <div className="consult-category-bar">
                      <div className="chip-group" role="group" aria-label="Lọc danh sách dịch vụ chọn">
                        {categories.map((cat) => (
                          <button
                            key={cat}
                            type="button"
                            className="filter-chip"
                            aria-pressed={activeCategory === cat}
                            onClick={() => setActiveCategory(cat)}
                          >
                            {cat === "ALL"
                              ? `Tất cả (${services.length})`
                              : getPublicCategoryDisplayLabel(cat)}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  {loadingServices && (
                    <LoadingState
                      title="Đang tải danh mục giải pháp..."
                      description="Đang đồng bộ 9 dịch vụ từ hệ thống."
                      variant="cards"
                      count={4}
                    />
                  )}

                  {!loadingServices && servicesError && (
                    <ErrorState
                      title="Chưa kết nối được danh mục dịch vụ"
                      message={servicesError.message}
                      code={servicesError.code}
                      requestId={servicesError.requestId}
                      onRetry={() => setReloadServicesTick((prev) => prev + 1)}
                    />
                  )}

                  {!loadingServices && !servicesError && services.length === 0 && (
                    <EmptyState
                      title="Danh mục dịch vụ hiện chưa có dữ liệu"
                      description="Vui lòng tải lại hoặc chuyển sang biểu mẫu liên hệ chung."
                      action={
                        <button
                          type="button"
                          className="btn btn-secondary"
                          onClick={() => setReloadServicesTick((prev) => prev + 1)}
                        >
                          Tải lại danh mục
                        </button>
                      }
                    />
                  )}

                  {!loadingServices && !servicesError && visibleServices.length > 0 && (
                    <div className="consult-services-grid">
                      {visibleServices.map((service) => {
                        const checked = values.selectedServiceCodes.includes(service.code);
                        const checkboxId = `consult-srv-${service.code.toLowerCase()}`;
                        return (
                          <label
                            key={service.id}
                            htmlFor={checkboxId}
                            className={`consult-service-option ${checked ? "selected" : ""}`}
                          >
                            <div className="consult-service-option-top">
                              <input
                                id={checkboxId}
                                type="checkbox"
                                checked={checked}
                                onChange={() => toggleServiceCode(service.code)}
                                disabled={isSubmitting}
                              />
                              <span className="consult-service-option-name">{service.name}</span>
                            </div>
                            <span className="consult-service-option-desc">
                              {service.description}
                            </span>
                          </label>
                        );
                      })}
                    </div>
                  )}

                  {fieldErrors.selectedServiceCodes && (
                    <p id="consultation-services-error" className="form-field-error">
                      {fieldErrors.selectedServiceCodes}
                    </p>
                  )}
                </fieldset>

                {/* 2. Thông tin liên hệ */}
                <fieldset className="consult-fieldset" style={{ border: "none", padding: 0 }}>
                  <legend className="consult-step-legend">
                    <span className="consult-step-num" aria-hidden="true">02</span>
                    <span>Thông tin người liên hệ & doanh nghiệp</span>
                  </legend>

                  <div className="pub-form-grid-2">
                    <div className="form-field">
                      <label htmlFor={FIELD_IDS.fullName} className="form-label">
                        Họ và tên <span className="pub-required-mark">*</span>
                      </label>
                      <input
                        id={FIELD_IDS.fullName}
                        name="full_name"
                        type="text"
                        autoComplete="name"
                        required
                        maxLength={120}
                        className={`form-input ${fieldErrors.fullName ? "form-input-invalid" : ""}`}
                        placeholder="Nguyễn Minh Anh"
                        value={values.fullName}
                        onChange={(e) => updateField("fullName", e.target.value)}
                        onBlur={() => handleFieldBlur("fullName")}
                        aria-invalid={Boolean(fieldErrors.fullName)}
                        disabled={isSubmitting}
                      />
                      {fieldErrors.fullName && (
                        <p className="form-field-error">{fieldErrors.fullName}</p>
                      )}
                    </div>

                    <div className="form-field">
                      <label htmlFor={FIELD_IDS.email} className="form-label">
                        Email công việc <span className="pub-required-mark">*</span>
                      </label>
                      <input
                        id={FIELD_IDS.email}
                        name="email"
                        type="email"
                        inputMode="email"
                        autoComplete="email"
                        required
                        maxLength={120}
                        className={`form-input ${fieldErrors.email ? "form-input-invalid" : ""}`}
                        placeholder="name@company.com"
                        value={values.email}
                        onChange={(e) => updateField("email", e.target.value)}
                        onBlur={() => handleFieldBlur("email")}
                        aria-invalid={Boolean(fieldErrors.email)}
                        disabled={isSubmitting}
                      />
                      {fieldErrors.email && (
                        <p className="form-field-error">{fieldErrors.email}</p>
                      )}
                    </div>
                  </div>

                  <div className="pub-form-grid-2">
                    <div className="form-field">
                      <label htmlFor={FIELD_IDS.phone} className="form-label">
                        Số điện thoại
                      </label>
                      <input
                        id={FIELD_IDS.phone}
                        name="phone"
                        type="tel"
                        inputMode="tel"
                        autoComplete="tel"
                        maxLength={30}
                        className={`form-input ${fieldErrors.phone ? "form-input-invalid" : ""}`}
                        placeholder="0909 000 000"
                        value={values.phone}
                        onChange={(e) => updateField("phone", e.target.value)}
                        onBlur={() => handleFieldBlur("phone")}
                        aria-invalid={Boolean(fieldErrors.phone)}
                        disabled={isSubmitting}
                      />
                      {fieldErrors.phone && (
                        <p className="form-field-error">{fieldErrors.phone}</p>
                      )}
                    </div>

                    <div className="form-field">
                      <label htmlFor={FIELD_IDS.companyName} className="form-label">
                        Tên doanh nghiệp / Thương hiệu
                      </label>
                      <input
                        id={FIELD_IDS.companyName}
                        name="company_name"
                        type="text"
                        autoComplete="organization"
                        maxLength={150}
                        className={`form-input ${fieldErrors.companyName ? "form-input-invalid" : ""}`}
                        placeholder="Công ty / Thương hiệu"
                        value={values.companyName}
                        onChange={(e) => updateField("companyName", e.target.value)}
                        onBlur={() => handleFieldBlur("companyName")}
                        aria-invalid={Boolean(fieldErrors.companyName)}
                        disabled={isSubmitting}
                      />
                      {fieldErrors.companyName && (
                        <p className="form-field-error">{fieldErrors.companyName}</p>
                      )}
                    </div>
                  </div>

                  <div className="pub-form-grid-2">
                    <div className="form-field">
                      <label htmlFor="consultation-account-type" className="form-label">
                        Loại hình tổ chức
                      </label>
                      <select
                        id="consultation-account-type"
                        name="account_type"
                        className="form-input"
                        value={values.accountType}
                        onChange={(e) =>
                          updateField("accountType", e.target.value as CanonicalAccountType)
                        }
                        disabled={isSubmitting}
                      >
                        <option value="BUSINESS">Doanh nghiệp</option>
                        <option value="INDIVIDUAL">Cá nhân / Hộ kinh doanh</option>
                        <option value="PARTNER">Đối tác / Agency</option>
                      </select>
                    </div>

                    <div className="form-field">
                      <label htmlFor="consultation-industry" className="form-label">
                        Ngành hàng / Lĩnh vực
                      </label>
                      <input
                        id="consultation-industry"
                        name="industry"
                        type="text"
                        maxLength={100}
                        className="form-input"
                        placeholder="Bán lẻ, F&B, SaaS, Giáo dục..."
                        value={values.industry}
                        onChange={(e) => updateField("industry", e.target.value)}
                        disabled={isSubmitting}
                      />
                    </div>
                  </div>
                </fieldset>

                {/* 3. Nhu cầu & Ngân sách */}
                <fieldset className="consult-fieldset" style={{ border: "none", padding: 0 }}>
                  <legend className="consult-step-legend">
                    <span className="consult-step-num" aria-hidden="true">03</span>
                    <span>Bài toán tiếp thị & ngân sách dự kiến</span>
                  </legend>

                  <div className="pub-form-grid-2">
                    <div className="form-field">
                      <label htmlFor={FIELD_IDS.budgetRange} className="form-label">
                        Ngân sách tiếp thị dự kiến
                      </label>
                      <select
                        id={FIELD_IDS.budgetRange}
                        name="budget_range"
                        className="form-input"
                        value={values.budgetRange}
                        onChange={(e) => updateField("budgetRange", e.target.value)}
                        onBlur={() => handleFieldBlur("budgetRange")}
                        disabled={isSubmitting}
                      >
                        <option value="">-- Chọn mức ngân sách --</option>
                        {BUDGET_PRESETS.filter(Boolean).map((option) => (
                          <option key={option} value={option}>
                            {option}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div className="form-field">
                      <label htmlFor="consultation-timeline" className="form-label">
                        Thời điểm triển khai
                      </label>
                      <select
                        id="consultation-timeline"
                        name="expected_timeline"
                        className="form-input"
                        value={values.expectedTimeline}
                        onChange={(e) => updateField("expectedTimeline", e.target.value)}
                        disabled={isSubmitting}
                      >
                        <option value="">-- Chọn khung thời gian --</option>
                        {TIMELINE_OPTIONS.filter(Boolean).map((option) => (
                          <option key={option} value={option}>
                            {option}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>

                  <div className="form-field">
                    <label htmlFor="consultation-objective" className="form-label">
                      Mục tiêu ưu tiên
                    </label>
                    <input
                      id="consultation-objective"
                      name="objective"
                      type="text"
                      maxLength={180}
                      className="form-input"
                      placeholder="Ví dụ: Tối ưu ROAS đa kênh, dự báo ngân sách quý tới..."
                      value={values.objective}
                      onChange={(e) => updateField("objective", e.target.value)}
                      disabled={isSubmitting}
                    />
                  </div>

                  <div className="form-field">
                    <div className="pub-field-label-row">
                      <label htmlFor={FIELD_IDS.details} className="form-label">
                        Mô tả bài toán cần tư vấn <span className="pub-required-mark">*</span>
                      </label>
                      <span
                        className="pub-char-counter mono"
                        style={
                          isOverMessageLimit
                            ? { color: "var(--color-danger)", fontWeight: 700 }
                            : isNearMessageLimit
                              ? { color: "var(--color-warning)", fontWeight: 700 }
                              : undefined
                        }
                      >
                        {composedLength} / {CONSULTATION_MESSAGE_MAX_LENGTH}
                      </span>
                    </div>
                    <textarea
                      id={FIELD_IDS.details}
                      name="details"
                      rows={4}
                      required
                      className={`form-input pub-textarea ${
                        fieldErrors.details || isOverMessageLimit ? "form-input-invalid" : ""
                      }`}
                      placeholder="Chia sẻ các kênh đang triển khai, khó khăn về đo lường/chuyển đổi hoặc quyết định ngân sách bạn cần phân tích..."
                      value={values.details}
                      onChange={(e) => updateField("details", e.target.value)}
                      onBlur={() => handleFieldBlur("details")}
                      aria-invalid={Boolean(fieldErrors.details || isOverMessageLimit)}
                      disabled={isSubmitting}
                    />
                    {isOverMessageLimit && (
                      <p role="alert" className="form-field-error">
                        Nội dung đang vượt giới hạn {CONSULTATION_MESSAGE_MAX_LENGTH} ký tự (dư {Math.abs(remainingComposedChars)} ký tự).
                      </p>
                    )}
                    {fieldErrors.details && !isOverMessageLimit && (
                      <p className="form-field-error">{fieldErrors.details}</p>
                    )}
                  </div>
                </fieldset>

                {/* 4. Xác nhận & Gửi */}
                <div className="pub-consent-box">
                  <label htmlFor={FIELD_IDS.privacyConsent} className="pub-checkbox-label">
                    <input
                      id={FIELD_IDS.privacyConsent}
                      name="privacy_consent_accepted"
                      type="checkbox"
                      required
                      aria-required="true"
                      checked={values.privacyConsent}
                      onChange={(e) => updateField("privacyConsent", e.target.checked)}
                      onBlur={() => handleFieldBlur("privacyConsent")}
                      aria-invalid={Boolean(fieldErrors.privacyConsent)}
                      disabled={isSubmitting}
                    />
                    <span>
                      Tôi đồng ý để NTX sử dụng thông tin liên hệ này nhằm phục vụ trao đổi chuyên môn và đề xuất giải pháp phù hợp. <span className="pub-required-mark">*</span>
                    </span>
                  </label>
                  {fieldErrors.privacyConsent && (
                    <p className="form-field-error">{fieldErrors.privacyConsent}</p>
                  )}
                </div>

                <div className="pub-form-submit-row">
                  <button
                    type="submit"
                    className="ntx-btn-amber"
                    disabled={isSubmitting || loadingServices || services.length === 0}
                    aria-busy={isSubmitting}
                  >
                    <span>
                      {isSubmitting ? "Đang gửi yêu cầu..." : "Gửi Yêu Cầu Nhận Tư Vấn"}
                    </span>
                    <span aria-hidden="true">→</span>
                  </button>
                  <span className="pub-submit-hint">
                    Đã chọn {values.selectedServiceCodes.length} giải pháp
                  </span>
                </div>
              </form>
            )}
          </div>
        </div>
      </section>
    </div>
  );
};

export default ConsultationPage;
