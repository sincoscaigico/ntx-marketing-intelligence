import React, { useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  classifyPublicIntakeError,
  createIntakeIdempotencyKey,
  submitPublicContactInquiry,
} from "../../../services/contactInquiryService";
import type {
  ClassifiedIntakeError,
  PublicContactInquiryReceipt,
  PublicSubmissionPhase,
} from "../../../types/publicIntake";

interface ContactFormValues {
  fullName: string;
  email: string;
  phone: string;
  companyName: string;
  subject: string;
  message: string;
  privacyConsent: boolean;
  honeypot: string;
}

type ContactFieldName =
  | "fullName"
  | "email"
  | "phone"
  | "companyName"
  | "subject"
  | "message"
  | "privacyConsent";

type ContactFieldErrors = Partial<Record<ContactFieldName, string>>;

const INITIAL_VALUES: ContactFormValues = {
  fullName: "",
  email: "",
  phone: "",
  companyName: "",
  subject: "",
  message: "",
  privacyConsent: false,
  honeypot: "",
};

const FIELD_IDS: Record<ContactFieldName, string> = {
  fullName: "contact-full-name",
  email: "contact-email",
  phone: "contact-phone",
  companyName: "contact-company-name",
  subject: "contact-subject",
  message: "contact-message",
  privacyConsent: "contact-privacy-consent",
};

const EMAIL_PATTERN = /^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/;

function validateContactField(
  name: ContactFieldName,
  values: ContactFormValues
): string | undefined {
  switch (name) {
    case "fullName": {
      const v = values.fullName.trim();
      if (!v) return "Vui lòng nhập họ và tên người liên hệ.";
      if (v.length < 2) return "Họ và tên cần có ít nhất 2 ký tự.";
      if (v.length > 120) return "Họ và tên không được vượt quá 120 ký tự.";
      return undefined;
    }
    case "email": {
      const v = values.email.trim().toLowerCase();
      if (!v) return "Vui lòng nhập địa chỉ email.";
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
    case "subject": {
      const v = values.subject.trim();
      if (!v) return "Vui lòng nhập tiêu đề nội dung liên hệ.";
      if (v.length < 3) return "Tiêu đề cần có ít nhất 3 ký tự.";
      if (v.length > 180) return "Tiêu đề không được vượt quá 180 ký tự.";
      return undefined;
    }
    case "message": {
      const v = values.message.trim();
      if (!v) return "Vui lòng nhập nội dung bạn muốn trao đổi.";
      if (v.length < 5) return "Nội dung liên hệ cần có ít nhất 5 ký tự.";
      if (v.length > 2000) return "Nội dung liên hệ không được vượt quá 2.000 ký tự.";
      return undefined;
    }
    case "privacyConsent": {
      if (!values.privacyConsent) {
        return "Vui lòng xác nhận đồng ý chính sách bảo mật thông tin trước khi gửi.";
      }
      return undefined;
    }
  }
}

function validateAllContactFields(values: ContactFormValues): ContactFieldErrors {
  const fields: ContactFieldName[] = [
    "fullName",
    "email",
    "phone",
    "companyName",
    "subject",
    "message",
    "privacyConsent",
  ];
  const errors: ContactFieldErrors = {};
  for (const field of fields) {
    const msg = validateContactField(field, values);
    if (msg) errors[field] = msg;
  }
  return errors;
}

export const ContactPage: React.FC = () => {
  const [values, setValues] = useState<ContactFormValues>(INITIAL_VALUES);
  const [fieldErrors, setFieldErrors] = useState<ContactFieldErrors>({});
  const [phase, setPhase] = useState<PublicSubmissionPhase>("idle");
  const [apiError, setApiError] = useState<ClassifiedIntakeError | null>(null);
  const [receipt, setReceipt] = useState<PublicContactInquiryReceipt | null>(null);

  // Stable idempotency key per logical submission (reused across retries; reset only for a new inquiry).
  const idempotencyKeyRef = useRef<string>(createIntakeIdempotencyKey("inq"));
  const errorSummaryRef = useRef<HTMLDivElement>(null);
  const receiptRef = useRef<HTMLDivElement>(null);

  const isSubmitting = phase === "submitting";

  const updateField = <K extends keyof ContactFormValues>(
    field: K,
    nextValue: ContactFormValues[K]
  ) => {
    setValues((prev) => ({ ...prev, [field]: nextValue }));
    const fieldKey = field as keyof ContactFormValues;
    if (fieldKey !== "honeypot" && fieldErrors[fieldKey]) {
      setFieldErrors((prev) => ({ ...prev, [fieldKey]: undefined }));
    }
    if (apiError) {
      // Regenerate idempotency key only when the user edits fields after an explicit 409 duplicate;
      // retries after transient network/5xx/rate-limit errors keep the exact same logical key.
      if (apiError.kind === "duplicate") {
        idempotencyKeyRef.current = createIntakeIdempotencyKey("inq");
      }
      setApiError(null);
      setPhase("idle");
    }
  };

  const handleFieldBlur = (field: ContactFieldName) => {
    const err = validateContactField(field, values);
    setFieldErrors((prev) => ({ ...prev, [field]: err }));
  };

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (isSubmitting) return;

    setPhase("validating");
    setApiError(null);

    const nextErrors = validateAllContactFields(values);
    if (Object.keys(nextErrors).length > 0) {
      setFieldErrors(nextErrors);
      setPhase("idle");
      queueMicrotask(() => errorSummaryRef.current?.focus());
      return;
    }

    setFieldErrors({});
    setPhase("submitting");

    try {
      const result = await submitPublicContactInquiry({
        full_name: values.fullName,
        email: values.email,
        phone: values.phone || null,
        company_name: values.companyName || null,
        subject: values.subject,
        message: values.message,
        privacy_consent_accepted: values.privacyConsent,
        website_url_honeypot: values.honeypot,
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

  const handleStartNewInquiry = () => {
    setValues(INITIAL_VALUES);
    setFieldErrors({});
    setApiError(null);
    setReceipt(null);
    setPhase("idle");
    idempotencyKeyRef.current = createIntakeIdempotencyKey("inq");
  };

  const trimmedMessageLength = values.message.trim().length;
  const remainingContactChars = 2000 - trimmedMessageLength;
  const isNearContactLimit = trimmedMessageLength >= 1800 && trimmedMessageLength <= 2000;
  const isOverContactLimit = trimmedMessageLength > 2000;

  const summaryEntries = (Object.keys(fieldErrors) as ContactFieldName[])
    .filter((key) => Boolean(fieldErrors[key]))
    .map((key) => ({ field: key, id: FIELD_IDS[key], message: fieldErrors[key] as string }));

  return (
    <div>
      {/* Section 1: Contact Hero */}
      <section className="pub-page-hero" aria-labelledby="contact-hero-heading">
        <div className="home-inner">
          <nav className="pub-breadcrumb" aria-label="Breadcrumb">
            <Link to="/">Trang chủ</Link>
            <span aria-hidden="true">/</span>
            <span aria-current="page">Liên hệ</span>
          </nav>

          <div className="services-hero-grid">
            <div>
              <h1 id="contact-hero-heading" className="pub-page-title">
                Kết nối trực tiếp cùng đội ngũ chuyên môn NTX
              </h1>
              <p className="pub-page-lead" style={{ marginBottom: 0 }}>
                Dành cho các trao đổi hợp tác doanh nghiệp, câu hỏi về phương pháp luận dữ liệu hoặc đề xuất kết nối ban đầu — tiếp nhận trực tiếp, không bắt buộc chọn dịch vụ và không cần tạo tài khoản.
              </p>
            </div>

            <div>
              <Link to="/consultation" className="btn btn-accent home-hero-btn-lg">
                Đặt lịch tư vấn theo dịch vụ cụ thể
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* Section 2 & 3: Contact Info + General Contact Form */}
      <section className="home-band home-band-muted" aria-label="Biểu mẫu và thông tin liên hệ">
        <div className="home-inner contact-layout-grid">
          {/* Main Column: General Contact Inquiry Form or Receipt */}
          <div className="pub-form-surface">
            <div role="status" aria-live="polite" className="sr-only">
              {phase === "submitting" && "Đang gửi yêu cầu liên hệ tới hệ thống..."}
              {phase === "success" && "Yêu cầu liên hệ đã được tiếp nhận thành công."}
              {phase === "error" && apiError ? `Gửi liên hệ không thành công: ${apiError.title}` : ""}
            </div>

            {phase === "success" && receipt ? (
              <div
                ref={receiptRef}
                tabIndex={-1}
                className="pub-receipt-panel"
                aria-labelledby="contact-receipt-heading"
              >
                <span className="home-service-ml-tag">Đã tiếp nhận liên hệ</span>
                <h2 id="contact-receipt-heading" className="pub-receipt-title">
                  Cảm ơn bạn đã gửi thông tin liên hệ
                </h2>
                <p className="pub-receipt-message">{receipt.message}</p>

                <dl className="pub-receipt-meta">
                  <div>
                    <dt>Mã tiếp nhận</dt>
                    <dd className="mono">{receipt.inquiry_code}</dd>
                  </div>
                  <div>
                    <dt>Trạng thái</dt>
                    <dd className="mono">{receipt.status}</dd>
                  </div>
                  <div>
                    <dt>Kênh ghi nhận</dt>
                    <dd className="mono">{receipt.source_code}</dd>
                  </div>
                  <div>
                    <dt>Thời điểm tiếp nhận</dt>
                    <dd className="mono">
                      {new Date(receipt.received_at).toLocaleString("vi-VN")}
                    </dd>
                  </div>
                </dl>

                <div className="pub-receipt-actions">
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={handleStartNewInquiry}
                  >
                    Gửi một liên hệ khác
                  </button>
                  <Link to="/services" className="btn btn-secondary">
                    Khám phá danh mục dịch vụ
                  </Link>
                  <Link to="/" className="btn btn-ghost">
                    Quay về trang chủ
                  </Link>
                </div>
              </div>
            ) : (
              <div>
                <div className="pub-form-header">
                  <h2>Gửi thông tin liên hệ chung</h2>
                  <p>
                    Các trường có dấu <span className="pub-required-mark">*</span> là bắt buộc. Thông tin của bạn chỉ được dùng để phản hồi đúng nội dung trao đổi.
                  </p>
                </div>

                {(summaryEntries.length > 0 || apiError) && (
                  <div
                    ref={errorSummaryRef}
                    tabIndex={-1}
                    role="alert"
                    className={`pub-error-summary ${
                      apiError?.kind === "duplicate" ? "pub-error-summary-warn" : ""
                    }`}
                    aria-labelledby="contact-error-summary-title"
                  >
                    <h3 id="contact-error-summary-title">
                      {apiError
                        ? apiError.title
                        : "Vui lòng kiểm tra lại các trường thông tin sau"}
                    </h3>

                    {apiError && (
                      <div className="stack-sm">
                        <p>{apiError.message}</p>
                        {(apiError.code || apiError.requestId) && (
                          <p className="mono" style={{ fontSize: "0.78rem", color: "var(--color-text-muted)" }}>
                            Mã lỗi: {apiError.code}
                            {apiError.requestId ? ` | Request ID: ${apiError.requestId}` : ""}
                          </p>
                        )}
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

                <form className="stack-md" onSubmit={handleSubmit} noValidate>
                  {/* Anti-bot honeypot field (hidden from humans and screen readers) */}
                  <div className="pub-honeypot" aria-hidden="true">
                    <label htmlFor="contact-website-url">Website</label>
                    <input
                      id="contact-website-url"
                      name="website_url_honeypot"
                      type="text"
                      tabIndex={-1}
                      autoComplete="off"
                      value={values.honeypot}
                      onChange={(e) => updateField("honeypot", e.target.value)}
                    />
                  </div>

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
                        aria-describedby={fieldErrors.fullName ? "contact-full-name-error" : undefined}
                        disabled={isSubmitting}
                      />
                      {fieldErrors.fullName && (
                        <p id="contact-full-name-error" className="form-field-error">
                          {fieldErrors.fullName}
                        </p>
                      )}
                    </div>

                    <div className="form-field">
                      <label htmlFor={FIELD_IDS.email} className="form-label">
                        Email liên hệ <span className="pub-required-mark">*</span>
                      </label>
                      <input
                        id={FIELD_IDS.email}
                        name="email"
                        type="email"
                        inputMode="email"
                        autoComplete="email"
                        autoCapitalize="none"
                        autoCorrect="off"
                        spellCheck={false}
                        required
                        maxLength={120}
                        className={`form-input ${fieldErrors.email ? "form-input-invalid" : ""}`}
                        placeholder="name@company.com"
                        value={values.email}
                        onChange={(e) => updateField("email", e.target.value)}
                        onBlur={() => handleFieldBlur("email")}
                        aria-invalid={Boolean(fieldErrors.email)}
                        aria-describedby={fieldErrors.email ? "contact-email-error" : undefined}
                        disabled={isSubmitting}
                      />
                      {fieldErrors.email && (
                        <p id="contact-email-error" className="form-field-error">
                          {fieldErrors.email}
                        </p>
                      )}
                    </div>
                  </div>

                  <div className="pub-form-grid-2">
                    <div className="form-field">
                      <label htmlFor={FIELD_IDS.phone} className="form-label">
                        Số điện thoại <span className="pub-optional-tag">(Không bắt buộc)</span>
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
                        aria-describedby={fieldErrors.phone ? "contact-phone-error" : undefined}
                        disabled={isSubmitting}
                      />
                      {fieldErrors.phone && (
                        <p id="contact-phone-error" className="form-field-error">
                          {fieldErrors.phone}
                        </p>
                      )}
                    </div>

                    <div className="form-field">
                      <label htmlFor={FIELD_IDS.companyName} className="form-label">
                        Tên doanh nghiệp / Tổ chức <span className="pub-optional-tag">(Không bắt buộc)</span>
                      </label>
                      <input
                        id={FIELD_IDS.companyName}
                        name="company_name"
                        type="text"
                        autoComplete="organization"
                        maxLength={150}
                        className={`form-input ${fieldErrors.companyName ? "form-input-invalid" : ""}`}
                        placeholder="Tên công ty hoặc thương hiệu"
                        value={values.companyName}
                        onChange={(e) => updateField("companyName", e.target.value)}
                        onBlur={() => handleFieldBlur("companyName")}
                        aria-invalid={Boolean(fieldErrors.companyName)}
                        aria-describedby={
                          fieldErrors.companyName ? "contact-company-error" : undefined
                        }
                        disabled={isSubmitting}
                      />
                      {fieldErrors.companyName && (
                        <p id="contact-company-error" className="form-field-error">
                          {fieldErrors.companyName}
                        </p>
                      )}
                    </div>
                  </div>

                  <div className="form-field">
                    <label htmlFor={FIELD_IDS.subject} className="form-label">
                      Tiêu đề liên hệ <span className="pub-required-mark">*</span>
                    </label>
                    <input
                      id={FIELD_IDS.subject}
                      name="subject"
                      type="text"
                      required
                      maxLength={180}
                      className={`form-input ${fieldErrors.subject ? "form-input-invalid" : ""}`}
                      placeholder="Ví dụ: Đề xuất trao đổi hợp tác hoặc hỏi về phương pháp phân tích dữ liệu NTX"
                      value={values.subject}
                      onChange={(e) => updateField("subject", e.target.value)}
                      onBlur={() => handleFieldBlur("subject")}
                      aria-invalid={Boolean(fieldErrors.subject)}
                      aria-describedby={fieldErrors.subject ? "contact-subject-error" : undefined}
                      disabled={isSubmitting}
                    />
                    {fieldErrors.subject && (
                      <p id="contact-subject-error" className="form-field-error">
                        {fieldErrors.subject}
                      </p>
                    )}
                  </div>

                  <div className="form-field">
                    <div className="pub-field-label-row">
                      <label htmlFor={FIELD_IDS.message} className="form-label">
                        Nội dung trao đổi <span className="pub-required-mark">*</span>
                      </label>
                      <span
                        className="pub-char-counter mono"
                        style={
                          isOverContactLimit
                            ? { color: "var(--color-danger)", fontWeight: 700 }
                            : isNearContactLimit
                              ? { color: "var(--color-warning)", fontWeight: 700 }
                              : undefined
                        }
                      >
                        {trimmedMessageLength} / 2000
                      </span>
                    </div>
                    <textarea
                      id={FIELD_IDS.message}
                      name="message"
                      rows={5}
                      required
                      className={`form-input pub-textarea ${
                        fieldErrors.message || isOverContactLimit ? "form-input-invalid" : ""
                      }`}
                      placeholder="Chia sẻ ngắn gọn bối cảnh doanh nghiệp, câu hỏi hoặc nội dung bạn muốn trao đổi cùng đội ngũ NTX..."
                      value={values.message}
                      onChange={(e) => updateField("message", e.target.value)}
                      onBlur={() => handleFieldBlur("message")}
                      aria-invalid={Boolean(fieldErrors.message || isOverContactLimit)}
                      aria-describedby={
                        [
                          fieldErrors.message ? "contact-message-error" : undefined,
                          isNearContactLimit || isOverContactLimit
                            ? "contact-message-limit-status"
                            : undefined,
                        ]
                          .filter(Boolean)
                          .join(" ") || undefined
                      }
                      disabled={isSubmitting}
                    />
                    {isNearContactLimit && (
                      <p
                        id="contact-message-limit-status"
                        role="status"
                        aria-live="polite"
                        style={{ color: "var(--color-warning)", fontSize: "var(--text-xs)", fontWeight: 600 }}
                      >
                        Nội dung sắp đạt giới hạn 2.000 ký tự (còn {remainingContactChars} ký tự).
                      </p>
                    )}
                    {isOverContactLimit && (
                      <p id="contact-message-limit-status" role="alert" className="form-field-error">
                        Nội dung đang vượt giới hạn 2.000 ký tự (dư {Math.abs(remainingContactChars)} ký tự). Vui lòng rút gọn trước khi gửi.
                      </p>
                    )}
                    {fieldErrors.message && !isOverContactLimit && (
                      <p id="contact-message-error" className="form-field-error">
                        {fieldErrors.message}
                      </p>
                    )}
                  </div>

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
                        aria-describedby={
                          fieldErrors.privacyConsent ? "contact-consent-error" : undefined
                        }
                        disabled={isSubmitting}
                      />
                      <span>
                        Tôi đồng ý để NTX — Enterprise Data Intelligence tiếp nhận và xử lý thông tin liên hệ trên nhằm mục đích phản hồi yêu cầu trao đổi này. <span className="pub-required-mark">*</span>
                      </span>
                    </label>
                    {fieldErrors.privacyConsent && (
                      <p id="contact-consent-error" className="form-field-error">
                        {fieldErrors.privacyConsent}
                      </p>
                    )}
                  </div>

                  <div className="pub-form-submit-row">
                    <button
                      type="submit"
                      className="btn btn-primary home-hero-btn-lg"
                      disabled={isSubmitting}
                      aria-busy={isSubmitting}
                    >
                      {isSubmitting ? "Đang gửi thông tin liên hệ..." : "Gửi liên hệ"}
                    </button>
                    <span className="pub-submit-hint">
                      Thông tin được tiếp nhận và phân loại trực tiếp tới bộ phận phụ trách, tách biệt với luồng đặt lịch tư vấn dịch vụ.
                    </span>
                  </div>
                </form>
              </div>
            )}
          </div>

          {/* Side Column: Verified Channel Information & Consultation Alternative */}
          <aside className="detail-aside-column" aria-label="Thông tin kênh tiếp nhận và phương án tư vấn">
            <section className="detail-spec-card">
              <h2>Quy trình tiếp nhận & phản hồi</h2>
              <p className="pub-aside-copy">
                Mọi liên hệ gửi qua biểu mẫu này được ghi nhận chính thức vào hệ thống điều phối của NTX — Enterprise Data Intelligence để đúng bộ phận chuyên môn rà soát và phản hồi.
              </p>
              <dl className="detail-spec-list" style={{ marginTop: "var(--space-4)" }}>
                <div className="detail-spec-row">
                  <dt>Phạm vi phù hợp</dt>
                  <dd>Hỏi đáp chung, trao đổi hợp tác, thông tin truyền thông</dd>
                </div>
                <div className="detail-spec-row">
                  <dt>Yêu cầu tài khoản</dt>
                  <dd>Không yêu cầu đăng ký hay đăng nhập</dd>
                </div>
                <div className="detail-spec-row">
                  <dt>Thông tin liên hệ ngoại tuyến</dt>
                  <dd style={{ fontWeight: 500, color: "var(--color-text-secondary)" }}>
                    Địa chỉ văn phòng, hotline và kênh mạng xã hội chính thức chưa được công bố trong cấu hình hiện tại; vui lòng trao đổi trực tiếp qua biểu mẫu này.
                  </dd>
                </div>
              </dl>
            </section>

            {/* Section 4: Consultation Alternative */}
            <section className="detail-cta-card">
              <h2>Đã xác định nhóm giải pháp cần trao đổi?</h2>
              <p>
                Nếu doanh nghiệp đã có bài toán triển khai cụ thể thuộc danh mục 9 giải pháp của NTX (kèm mục tiêu, ngân sách và tiến độ dự kiến), hãy đặt lịch tư vấn chuyên sâu để đội ngũ chuẩn bị sẵn phương án.
              </p>
              <Link to="/consultation" className="btn btn-accent">
                Đặt lịch tư vấn chuyên sâu
              </Link>
              <Link to="/services" className="btn home-btn-on-dark-outline">
                Xem danh mục 9 dịch vụ
              </Link>
            </section>
          </aside>
        </div>
      </section>
    </div>
  );
};

export default ContactPage;
