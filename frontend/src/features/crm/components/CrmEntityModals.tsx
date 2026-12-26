import React, { useEffect, useRef, useState } from "react";
import { Modal, SkeletonBlock, useToast } from "../../../components/internal";
import { crmService } from "../../../services/crmService";
import {
  CANONICAL_ACCOUNT_TYPES,
  CANONICAL_LEAD_SOURCE_CODES,
  isFullCrmAccount,
  type AccountType,
  type CrmAccountFull,
  type CrmContactRecord,
  type CrmEmployeeOption,
  type CrmLeadDetail,
  type LeadSourceCatalogItem,
  type LeadSourceCode,
} from "../../../types/crm";
import {
  CrmMutationErrorBox,
  formatMutationError,
  type FormattedMutationError,
} from "./LeadWorkflowPanels";

const MODAL_FOOTER_STYLE: React.CSSProperties = {
  display: "flex",
  justifyContent: "flex-end",
  gap: "var(--space-2)",
  paddingTop: "var(--space-2)",
};

const FORM_GRID_STYLE: React.CSSProperties = {
  display: "grid",
  gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
  gap: "var(--space-3)",
};

export const AccountCreateModal: React.FC<{
  readonly isOpen: boolean;
  readonly canAssignOwner: boolean;
  readonly employees: readonly CrmEmployeeOption[];
  readonly onClose: () => void;
  readonly onCreated: (account: CrmAccountFull) => void;
}> = ({ isOpen, canAssignOwner, employees, onClose, onCreated }) => {
  const { pushToast } = useToast();
  const [accountName, setAccountName] = useState("");
  const [accountType, setAccountType] = useState<AccountType>("BUSINESS");
  const [industry, setIndustry] = useState("");
  const [websiteUrl, setWebsiteUrl] = useState("");
  const [taxId, setTaxId] = useState("");
  const [companySize, setCompanySize] = useState("");
  const [monthlyBudget, setMonthlyBudget] = useState("");
  const [ownerEmployeeId, setOwnerEmployeeId] = useState("");
  const [contactName, setContactName] = useState("");
  const [contactEmail, setContactEmail] = useState("");
  const [contactPhone, setContactPhone] = useState("");
  const [contactJobTitle, setContactJobTitle] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [mutationError, setMutationError] = useState<FormattedMutationError | null>(null);
  const submittingRef = useRef(false);

  useEffect(() => {
    if (!isOpen) return;
    setAccountName("");
    setAccountType("BUSINESS");
    setIndustry("");
    setWebsiteUrl("");
    setTaxId("");
    setCompanySize("");
    setMonthlyBudget("");
    setOwnerEmployeeId("");
    setContactName("");
    setContactEmail("");
    setContactPhone("");
    setContactJobTitle("");
    setMutationError(null);
  }, [isOpen]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submittingRef.current) return;

    const trimmedName = accountName.trim();
    const trimmedContact = contactName.trim();
    if (trimmedName.length < 2 || trimmedContact.length < 2) {
      setMutationError({
        message: "Tên doanh nghiệp và tên người liên hệ chính phải có ít nhất 2 ký tự.",
        status: 422,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }

    submittingRef.current = true;
    setIsSubmitting(true);
    setMutationError(null);
    try {
      const created = await crmService.createAccount({
        account_name: trimmedName,
        account_type: accountType,
        industry: industry.trim() || undefined,
        website_url: websiteUrl.trim() || undefined,
        tax_id: taxId.trim() || undefined,
        company_size_hint: companySize.trim() || undefined,
        monthly_budget_hint: monthlyBudget.trim() || undefined,
        account_owner_employee_id:
          canAssignOwner && ownerEmployeeId ? Number(ownerEmployeeId) : undefined,
        primary_contact_name: trimmedContact,
        primary_contact_email: contactEmail.trim() || undefined,
        primary_contact_phone: contactPhone.trim() || undefined,
        primary_contact_job_title: contactJobTitle.trim() || undefined,
      });
      pushToast({
        variant: "success",
        title: "Đã tạo doanh nghiệp",
        message: `Hồ sơ ${created.account_code} (${created.account_name}) đã được lưu.`,
      });
      onCreated(created);
      onClose();
    } catch (err: unknown) {
      setMutationError(formatMutationError(err, "Không thể tạo doanh nghiệp mới."));
    } finally {
      submittingRef.current = false;
      setIsSubmitting(false);
    }
  };

  return (
    <Modal
      isOpen={isOpen}
      title="Tạo doanh nghiệp mới"
      description="Thêm hồ sơ khách hàng doanh nghiệp kèm thông tin người liên hệ chính."
      size="lg"
      closeOnBackdrop={!isSubmitting}
      closeOnEscape={!isSubmitting}
      onClose={onClose}
    >
      <form className="stack-md" onSubmit={handleSubmit}>
        <CrmMutationErrorBox error={mutationError} />

        <div style={FORM_GRID_STYLE}>
          <div className="mip-crm-form-field">
            <label htmlFor="acc-create-name" className="mip-crm-form-label">
              Tên doanh nghiệp <span aria-hidden="true">*</span>
            </label>
            <input
              id="acc-create-name"
              className="form-input"
              value={accountName}
              onChange={(e) => setAccountName(e.target.value)}
              placeholder="VD: Công ty TNHH Minh Phát"
              minLength={2}
              maxLength={150}
              required
              disabled={isSubmitting}
            />
          </div>

          <div className="mip-crm-form-field">
            <label htmlFor="acc-create-type" className="mip-crm-form-label">
              Loại hình <span aria-hidden="true">*</span>
            </label>
            <select
              id="acc-create-type"
              className="form-input"
              value={accountType}
              onChange={(e) => setAccountType(e.target.value as AccountType)}
              disabled={isSubmitting}
            >
              {CANONICAL_ACCOUNT_TYPES.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </div>

          <div className="mip-crm-form-field">
            <label htmlFor="acc-create-industry" className="mip-crm-form-label">
              Ngành nghề
            </label>
            <input
              id="acc-create-industry"
              className="form-input"
              value={industry}
              onChange={(e) => setIndustry(e.target.value)}
              placeholder="VD: F&B, Bán lẻ, Giáo dục"
              maxLength={80}
              disabled={isSubmitting}
            />
          </div>

          <div className="mip-crm-form-field">
            <label htmlFor="acc-create-size" className="mip-crm-form-label">
              Quy mô nhân sự
            </label>
            <input
              id="acc-create-size"
              className="form-input"
              value={companySize}
              onChange={(e) => setCompanySize(e.target.value)}
              placeholder="VD: 50-100 nhân sự"
              maxLength={50}
              disabled={isSubmitting}
            />
          </div>

          <div className="mip-crm-form-field">
            <label htmlFor="acc-create-budget" className="mip-crm-form-label">
              Ngân sách hàng tháng
            </label>
            <input
              id="acc-create-budget"
              className="form-input"
              value={monthlyBudget}
              onChange={(e) => setMonthlyBudget(e.target.value)}
              placeholder="VD: 50-100 triệu/tháng"
              maxLength={60}
              disabled={isSubmitting}
            />
          </div>

          <div className="mip-crm-form-field">
            <label htmlFor="acc-create-website" className="mip-crm-form-label">
              Website
            </label>
            <input
              id="acc-create-website"
              className="form-input"
              value={websiteUrl}
              onChange={(e) => setWebsiteUrl(e.target.value)}
              placeholder="https://example.vn"
              maxLength={255}
              disabled={isSubmitting}
            />
          </div>

          <div className="mip-crm-form-field">
            <label htmlFor="acc-create-tax" className="mip-crm-form-label">
              Mã số thuế
            </label>
            <input
              id="acc-create-tax"
              className="form-input"
              value={taxId}
              onChange={(e) => setTaxId(e.target.value)}
              placeholder="VD: 0312345678"
              maxLength={50}
              disabled={isSubmitting}
            />
          </div>

          {canAssignOwner && employees.length > 0 && (
            <div className="mip-crm-form-field">
              <label htmlFor="acc-create-owner" className="mip-crm-form-label">
                Người phụ trách (tùy chọn)
              </label>
              <select
                id="acc-create-owner"
                className="form-input"
                value={ownerEmployeeId}
                onChange={(e) => setOwnerEmployeeId(e.target.value)}
                disabled={isSubmitting}
              >
                <option value="">Mặc định theo tài khoản tạo</option>
                {employees.map((emp) => (
                  <option key={emp.id} value={String(emp.id)}>
                    {emp.full_name} ({emp.employee_code})
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>

        <hr style={{ border: "none", borderTop: "1px solid var(--mip-int-border)", margin: "4px 0" }} />

        <div style={FORM_GRID_STYLE}>
          <div className="mip-crm-form-field">
            <label htmlFor="acc-create-contact-name" className="mip-crm-form-label">
              Người liên hệ chính <span aria-hidden="true">*</span>
            </label>
            <input
              id="acc-create-contact-name"
              className="form-input"
              value={contactName}
              onChange={(e) => setContactName(e.target.value)}
              placeholder="VD: Nguyễn Văn A"
              minLength={2}
              maxLength={120}
              required
              disabled={isSubmitting}
            />
          </div>

          <div className="mip-crm-form-field">
            <label htmlFor="acc-create-contact-title" className="mip-crm-form-label">
              Chức danh
            </label>
            <input
              id="acc-create-contact-title"
              className="form-input"
              value={contactJobTitle}
              onChange={(e) => setContactJobTitle(e.target.value)}
              placeholder="VD: Giám đốc Marketing"
              maxLength={80}
              disabled={isSubmitting}
            />
          </div>

          <div className="mip-crm-form-field">
            <label htmlFor="acc-create-contact-email" className="mip-crm-form-label">
              Email liên hệ
            </label>
            <input
              id="acc-create-contact-email"
              type="email"
              className="form-input"
              value={contactEmail}
              onChange={(e) => setContactEmail(e.target.value)}
              placeholder="contact@example.vn"
              maxLength={120}
              disabled={isSubmitting}
            />
          </div>

          <div className="mip-crm-form-field">
            <label htmlFor="acc-create-contact-phone" className="mip-crm-form-label">
              Số điện thoại
            </label>
            <input
              id="acc-create-contact-phone"
              className="form-input"
              value={contactPhone}
              onChange={(e) => setContactPhone(e.target.value)}
              placeholder="0901234567"
              maxLength={30}
              disabled={isSubmitting}
            />
          </div>
        </div>

        <div style={MODAL_FOOTER_STYLE}>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onClose} disabled={isSubmitting}>
            Hủy
          </button>
          <button type="submit" className="btn btn-primary btn-sm" disabled={isSubmitting}>
            {isSubmitting ? "Đang lưu..." : "Tạo doanh nghiệp"}
          </button>
        </div>
      </form>
    </Modal>
  );
};

export const AccountEditModal: React.FC<{
  readonly isOpen: boolean;
  readonly account: CrmAccountFull;
  readonly onClose: () => void;
  readonly onUpdated: (account: CrmAccountFull) => void;
}> = ({ isOpen, account, onClose, onUpdated }) => {
  const { pushToast } = useToast();
  const [accountName, setAccountName] = useState(account.account_name);
  const [industry, setIndustry] = useState(account.industry ?? "");
  const [companySize, setCompanySize] = useState(account.company_size_hint ?? "");
  const [monthlyBudget, setMonthlyBudget] = useState(account.monthly_budget_hint ?? "");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [mutationError, setMutationError] = useState<FormattedMutationError | null>(null);
  const submittingRef = useRef(false);

  useEffect(() => {
    if (!isOpen) return;
    setAccountName(account.account_name);
    setIndustry(account.industry ?? "");
    setCompanySize(account.company_size_hint ?? "");
    setMonthlyBudget(account.monthly_budget_hint ?? "");
    setMutationError(null);
  }, [isOpen, account]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submittingRef.current) return;

    const trimmedName = accountName.trim();
    if (trimmedName.length < 2) {
      setMutationError({
        message: "Tên doanh nghiệp phải có ít nhất 2 ký tự.",
        status: 422,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }

    submittingRef.current = true;
    setIsSubmitting(true);
    setMutationError(null);
    try {
      const updated = await crmService.updateAccount(account.id, {
        account_name: trimmedName,
        industry,
        company_size_hint: companySize,
        monthly_budget_hint: monthlyBudget,
      });
      pushToast({
        variant: "success",
        title: "Đã cập nhật doanh nghiệp",
        message: `Thông tin ${updated.account_code} đã được lưu.`,
      });
      onUpdated(updated);
      onClose();
    } catch (err: unknown) {
      setMutationError(formatMutationError(err, "Không thể cập nhật thông tin doanh nghiệp."));
    } finally {
      submittingRef.current = false;
      setIsSubmitting(false);
    }
  };

  return (
    <Modal
      isOpen={isOpen}
      title="Chỉnh sửa doanh nghiệp"
      description={`Cập nhật thông tin cơ bản cho ${account.account_code}.`}
      size="md"
      closeOnBackdrop={!isSubmitting}
      closeOnEscape={!isSubmitting}
      onClose={onClose}
    >
      <form className="stack-md" onSubmit={handleSubmit}>
        <CrmMutationErrorBox error={mutationError} />

        <div className="mip-crm-form-field">
          <label htmlFor="acc-edit-name" className="mip-crm-form-label">
            Tên doanh nghiệp <span aria-hidden="true">*</span>
          </label>
          <input
            id="acc-edit-name"
            className="form-input"
            value={accountName}
            onChange={(e) => setAccountName(e.target.value)}
            minLength={2}
            maxLength={150}
            required
            disabled={isSubmitting}
          />
        </div>

        <div style={FORM_GRID_STYLE}>
          <div className="mip-crm-form-field">
            <label htmlFor="acc-edit-industry" className="mip-crm-form-label">
              Ngành nghề
            </label>
            <input
              id="acc-edit-industry"
              className="form-input"
              value={industry}
              onChange={(e) => setIndustry(e.target.value)}
              maxLength={80}
              disabled={isSubmitting}
            />
          </div>

          <div className="mip-crm-form-field">
            <label htmlFor="acc-edit-size" className="mip-crm-form-label">
              Quy mô nhân sự
            </label>
            <input
              id="acc-edit-size"
              className="form-input"
              value={companySize}
              onChange={(e) => setCompanySize(e.target.value)}
              maxLength={50}
              disabled={isSubmitting}
            />
          </div>
        </div>

        <div className="mip-crm-form-field">
          <label htmlFor="acc-edit-budget" className="mip-crm-form-label">
            Ngân sách hàng tháng
          </label>
          <input
            id="acc-edit-budget"
            className="form-input"
            value={monthlyBudget}
            onChange={(e) => setMonthlyBudget(e.target.value)}
            maxLength={60}
            disabled={isSubmitting}
          />
        </div>

        <div style={MODAL_FOOTER_STYLE}>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onClose} disabled={isSubmitting}>
            Hủy
          </button>
          <button type="submit" className="btn btn-primary btn-sm" disabled={isSubmitting}>
            {isSubmitting ? "Đang lưu..." : "Lưu thay đổi"}
          </button>
        </div>
      </form>
    </Modal>
  );
};

export const AccountAssignModal: React.FC<{
  readonly isOpen: boolean;
  readonly account: CrmAccountFull;
  readonly canLoadEmployees: boolean;
  readonly onClose: () => void;
  readonly onAssigned: (account: CrmAccountFull) => void;
}> = ({ isOpen, account, canLoadEmployees, onClose, onAssigned }) => {
  const { pushToast } = useToast();
  const [employees, setEmployees] = useState<readonly CrmEmployeeOption[]>([]);
  const [employeesLoading, setEmployeesLoading] = useState(false);
  const [selectedEmployeeId, setSelectedEmployeeId] = useState(
    account.account_owner_employee_id ? String(account.account_owner_employee_id) : ""
  );
  const [reason, setReason] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [mutationError, setMutationError] = useState<FormattedMutationError | null>(null);
  const submittingRef = useRef(false);

  useEffect(() => {
    if (!isOpen) return;
    setSelectedEmployeeId(
      account.account_owner_employee_id ? String(account.account_owner_employee_id) : ""
    );
    setReason("");
    setMutationError(null);

    if (!canLoadEmployees) return;
    const controller = new AbortController();
    setEmployeesLoading(true);
    crmService
      .listSalesEmployees(controller.signal)
      .then((list) => {
        if (!controller.signal.aborted) {
          setEmployees(list);
          setEmployeesLoading(false);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setEmployees([]);
          setEmployeesLoading(false);
        }
      });
    return () => controller.abort();
  }, [isOpen, account, canLoadEmployees]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submittingRef.current) return;

    const numericEmployeeId = Number(selectedEmployeeId);
    const trimmedReason = reason.trim();
    if (!Number.isInteger(numericEmployeeId) || numericEmployeeId <= 0) {
      setMutationError({
        message: "Vui lòng chọn nhân sự phụ trách.",
        status: 422,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }
    if (trimmedReason.length < 5) {
      setMutationError({
        message: "Lý do phân công cần tối thiểu 5 ký tự.",
        status: 422,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }

    submittingRef.current = true;
    setIsSubmitting(true);
    setMutationError(null);
    try {
      const updated = await crmService.assignAccountOwner(account.id, {
        employee_id: numericEmployeeId,
        assignment_reason: trimmedReason,
      });
      pushToast({
        variant: "success",
        title: "Đã phân công doanh nghiệp",
        message: `${updated.account_code} đã được giao cho ${updated.account_owner_name ?? `#${numericEmployeeId}`}.`,
      });
      onAssigned(updated);
      onClose();
    } catch (err: unknown) {
      setMutationError(formatMutationError(err, "Không thể phân công người phụ trách doanh nghiệp."));
    } finally {
      submittingRef.current = false;
      setIsSubmitting(false);
    }
  };

  return (
    <Modal
      isOpen={isOpen}
      title={account.account_owner_employee_id ? "Chuyển phụ trách doanh nghiệp" : "Phân công phụ trách doanh nghiệp"}
      description={`Doanh nghiệp ${account.account_code} — ${account.account_name}. Thay đổi này độc lập với người phụ trách Lead.`}
      size="md"
      closeOnBackdrop={!isSubmitting}
      closeOnEscape={!isSubmitting}
      onClose={onClose}
    >
      <form className="stack-md" onSubmit={handleSubmit}>
        <CrmMutationErrorBox error={mutationError} />

        <div className="mip-crm-form-field">
          <label htmlFor="acc-assign-employee" className="mip-crm-form-label">
            Nhân viên phụ trách <span aria-hidden="true">*</span>
          </label>
          {employeesLoading ? (
            <SkeletonBlock height="40px" />
          ) : (
            <select
              id="acc-assign-employee"
              className="form-input"
              value={selectedEmployeeId}
              onChange={(e) => setSelectedEmployeeId(e.target.value)}
              disabled={isSubmitting || employees.length === 0}
              required
            >
              <option value="">— Chọn nhân sự kinh doanh —</option>
              {employees.map((emp) => (
                <option key={emp.id} value={String(emp.id)}>
                  {emp.full_name} ({emp.employee_code})
                </option>
              ))}
            </select>
          )}
        </div>

        <div className="mip-crm-form-field">
          <label htmlFor="acc-assign-reason" className="mip-crm-form-label">
            Lý do phân công <span aria-hidden="true">*</span>
          </label>
          <textarea
            id="acc-assign-reason"
            className="form-input"
            rows={3}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="Nhập lý do phân công hoặc bàn giao tài khoản (tối thiểu 5 ký tự)..."
            minLength={5}
            maxLength={500}
            required
            disabled={isSubmitting}
          />
        </div>

        <div style={MODAL_FOOTER_STYLE}>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onClose} disabled={isSubmitting}>
            Hủy
          </button>
          <button type="submit" className="btn btn-primary btn-sm" disabled={isSubmitting}>
            {isSubmitting ? "Đang lưu..." : "Xác nhận phân công"}
          </button>
        </div>
      </form>
    </Modal>
  );
};

export const ContactFormModal: React.FC<{
  readonly isOpen: boolean;
  readonly accountId: number;
  readonly accountName: string;
  readonly contact: CrmContactRecord | null;
  readonly onClose: () => void;
  readonly onSaved: (contact: CrmContactRecord) => void;
}> = ({ isOpen, accountId, accountName, contact, onClose, onSaved }) => {
  const { pushToast } = useToast();
  const isEdit = Boolean(contact);
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [jobTitle, setJobTitle] = useState("");
  const [isPrimary, setIsPrimary] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [mutationError, setMutationError] = useState<FormattedMutationError | null>(null);
  const submittingRef = useRef(false);

  useEffect(() => {
    if (!isOpen) return;
    setFullName(contact?.full_name ?? "");
    setEmail(contact?.email ?? "");
    setPhone(contact?.phone ?? "");
    setJobTitle(contact?.job_title ?? "");
    setIsPrimary(Boolean(contact?.is_primary));
    setMutationError(null);
  }, [isOpen, contact]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submittingRef.current) return;

    const trimmedName = fullName.trim();
    if (trimmedName.length < 2) {
      setMutationError({
        message: "Họ tên người liên hệ phải có ít nhất 2 ký tự.",
        status: 422,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }

    submittingRef.current = true;
    setIsSubmitting(true);
    setMutationError(null);
    try {
      const saved = contact
        ? await crmService.updateContact(contact.id, {
            full_name: trimmedName,
            email: email.trim() || undefined,
            phone: phone.trim(),
            job_title: jobTitle.trim(),
            is_primary: isPrimary,
          })
        : await crmService.createAccountContact(accountId, {
            full_name: trimmedName,
            email: email.trim() || undefined,
            phone: phone.trim() || undefined,
            job_title: jobTitle.trim() || undefined,
            is_primary: isPrimary,
          });
      pushToast({
        variant: "success",
        title: isEdit ? "Đã cập nhật người liên hệ" : "Đã thêm người liên hệ",
        message: `${saved.full_name} thuộc ${accountName} đã được lưu.`,
      });
      onSaved(saved);
      onClose();
    } catch (err: unknown) {
      setMutationError(
        formatMutationError(err, isEdit ? "Không thể cập nhật người liên hệ." : "Không thể thêm người liên hệ.")
      );
    } finally {
      submittingRef.current = false;
      setIsSubmitting(false);
    }
  };

  return (
    <Modal
      isOpen={isOpen}
      title={isEdit ? "Chỉnh sửa người liên hệ" : "Thêm người liên hệ"}
      description={`Doanh nghiệp: ${accountName}`}
      size="md"
      closeOnBackdrop={!isSubmitting}
      closeOnEscape={!isSubmitting}
      onClose={onClose}
    >
      <form className="stack-md" onSubmit={handleSubmit}>
        <CrmMutationErrorBox error={mutationError} />

        <div className="mip-crm-form-field">
          <label htmlFor="contact-form-name" className="mip-crm-form-label">
            Họ và tên <span aria-hidden="true">*</span>
          </label>
          <input
            id="contact-form-name"
            className="form-input"
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
            minLength={2}
            maxLength={120}
            required
            disabled={isSubmitting}
          />
        </div>

        <div style={FORM_GRID_STYLE}>
          <div className="mip-crm-form-field">
            <label htmlFor="contact-form-email" className="mip-crm-form-label">
              Email
            </label>
            <input
              id="contact-form-email"
              type="email"
              className="form-input"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              maxLength={120}
              disabled={isSubmitting}
            />
          </div>

          <div className="mip-crm-form-field">
            <label htmlFor="contact-form-phone" className="mip-crm-form-label">
              Số điện thoại
            </label>
            <input
              id="contact-form-phone"
              className="form-input"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              maxLength={30}
              disabled={isSubmitting}
            />
          </div>
        </div>

        <div className="mip-crm-form-field">
          <label htmlFor="contact-form-title" className="mip-crm-form-label">
            Chức danh
          </label>
          <input
            id="contact-form-title"
            className="form-input"
            value={jobTitle}
            onChange={(e) => setJobTitle(e.target.value)}
            placeholder="VD: Trưởng phòng Marketing"
            maxLength={80}
            disabled={isSubmitting}
          />
        </div>

        <label style={{ display: "flex", alignItems: "center", gap: "8px", fontSize: "var(--text-sm)" }}>
          <input
            type="checkbox"
            checked={isPrimary}
            onChange={(e) => setIsPrimary(e.target.checked)}
            disabled={isSubmitting}
          />
          <span>Đặt làm người liên hệ chính của doanh nghiệp</span>
        </label>

        <div style={MODAL_FOOTER_STYLE}>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onClose} disabled={isSubmitting}>
            Hủy
          </button>
          <button type="submit" className="btn btn-primary btn-sm" disabled={isSubmitting}>
            {isSubmitting ? "Đang lưu..." : isEdit ? "Lưu thay đổi" : "Thêm liên hệ"}
          </button>
        </div>
      </form>
    </Modal>
  );
};

export const LeadCreateModal: React.FC<{
  readonly isOpen: boolean;
  readonly sourcesCatalog: readonly LeadSourceCatalogItem[];
  readonly canAssignOwner: boolean;
  readonly employees: readonly CrmEmployeeOption[];
  readonly onClose: () => void;
  readonly onCreated: (lead: CrmLeadDetail) => void;
}> = ({ isOpen, sourcesCatalog, canAssignOwner, employees, onClose, onCreated }) => {
  const { pushToast } = useToast();
  const [accounts, setAccounts] = useState<readonly CrmAccountFull[]>([]);
  const [accountsLoading, setAccountsLoading] = useState(false);

  const [title, setTitle] = useState("");
  const [accountId, setAccountId] = useState("");
  const [sourceCode, setSourceCode] = useState<LeadSourceCode>("DIRECT");
  const [sourceDetail, setSourceDetail] = useState("");
  const [estimatedValue, setEstimatedValue] = useState("");
  const [budgetRangeHint, setBudgetRangeHint] = useState("");
  const [ownerEmployeeId, setOwnerEmployeeId] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [mutationError, setMutationError] = useState<FormattedMutationError | null>(null);
  const submittingRef = useRef(false);

  useEffect(() => {
    if (!isOpen) return;
    setTitle("");
    setSourceCode("DIRECT");
    setSourceDetail("");
    setEstimatedValue("");
    setBudgetRangeHint("");
    setOwnerEmployeeId("");
    setMutationError(null);

    const controller = new AbortController();
    setAccountsLoading(true);
    crmService
      .listAccounts({ page: 1, page_size: 100, sort_by: "account_name", sort_order: "asc" }, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        const full = (res.data ?? []).filter(isFullCrmAccount);
        setAccounts(full);
        setAccountId(full.length > 0 ? String(full[0].id) : "");
        setAccountsLoading(false);
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setAccounts([]);
          setAccountId("");
          setAccountsLoading(false);
        }
      });
    return () => controller.abort();
  }, [isOpen]);

  const sourceOptions =
    sourcesCatalog.length > 0
      ? sourcesCatalog.map((s) => ({ code: s.code as LeadSourceCode, label: s.display_name }))
      : CANONICAL_LEAD_SOURCE_CODES.map((code) => ({ code, label: code }));

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submittingRef.current) return;

    const trimmedTitle = title.trim();
    const numericAccountId = Number(accountId);
    if (trimmedTitle.length < 3 || !Number.isInteger(numericAccountId) || numericAccountId <= 0) {
      setMutationError({
        message: "Vui lòng nhập tiêu đề tối thiểu 3 ký tự và chọn doanh nghiệp.",
        status: 422,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }

    const parsedValue = estimatedValue.trim() ? Number(estimatedValue.trim()) : undefined;
    if (parsedValue !== undefined && (!Number.isFinite(parsedValue) || parsedValue < 0)) {
      setMutationError({
        message: "Giá trị ước tính phải là số không âm.",
        status: 422,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }

    submittingRef.current = true;
    setIsSubmitting(true);
    setMutationError(null);
    try {
      const created = await crmService.createLead({
        title: trimmedTitle,
        account_id: numericAccountId,
        source_code: sourceCode,
        source_detail: sourceDetail.trim() || undefined,
        estimated_value: parsedValue,
        budget_range_hint: budgetRangeHint.trim() || undefined,
        lead_owner_employee_id:
          canAssignOwner && ownerEmployeeId ? Number(ownerEmployeeId) : undefined,
      });
      pushToast({
        variant: "success",
        title: "Đã tạo khách hàng tiềm năng",
        message: `Cơ hội ${created.lead_code} đã được thêm vào pipeline.`,
      });
      onCreated(created);
      onClose();
    } catch (err: unknown) {
      setMutationError(formatMutationError(err, "Không thể tạo cơ hội kinh doanh mới."));
    } finally {
      submittingRef.current = false;
      setIsSubmitting(false);
    }
  };

  return (
    <Modal
      isOpen={isOpen}
      title="Tạo khách hàng tiềm năng mới"
      description="Tạo cơ hội kinh doanh nội bộ gắn với doanh nghiệp có sẵn trong CRM."
      size="md"
      closeOnBackdrop={!isSubmitting}
      closeOnEscape={!isSubmitting}
      onClose={onClose}
    >
      <form className="stack-md" onSubmit={handleSubmit}>
        <CrmMutationErrorBox error={mutationError} />

        <div className="mip-crm-form-field">
          <label htmlFor="lead-create-title" className="mip-crm-form-label">
            Tiêu đề cơ hội <span aria-hidden="true">*</span>
          </label>
          <input
            id="lead-create-title"
            className="form-input"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="VD: Gói tối ưu quảng cáo & phân tích dữ liệu Q1"
            minLength={3}
            maxLength={180}
            required
            disabled={isSubmitting}
          />
        </div>

        <div className="mip-crm-form-field">
          <label htmlFor="lead-create-account" className="mip-crm-form-label">
            Doanh nghiệp <span aria-hidden="true">*</span>
          </label>
          {accountsLoading ? (
            <SkeletonBlock height="40px" />
          ) : (
            <select
              id="lead-create-account"
              className="form-input"
              value={accountId}
              onChange={(e) => setAccountId(e.target.value)}
              disabled={isSubmitting || accounts.length === 0}
              required
            >
              <option value="">— Chọn doanh nghiệp —</option>
              {accounts.map((acc) => (
                <option key={acc.id} value={String(acc.id)}>
                  {acc.account_name} ({acc.account_code})
                </option>
              ))}
            </select>
          )}
        </div>

        <div style={FORM_GRID_STYLE}>
          <div className="mip-crm-form-field">
            <label htmlFor="lead-create-source" className="mip-crm-form-label">
              Nguồn tiếp nhận <span aria-hidden="true">*</span>
            </label>
            <select
              id="lead-create-source"
              className="form-input"
              value={sourceCode}
              onChange={(e) => setSourceCode(e.target.value as LeadSourceCode)}
              disabled={isSubmitting}
            >
              {sourceOptions.map((src) => (
                <option key={src.code} value={src.code}>
                  {src.label}
                </option>
              ))}
            </select>
          </div>

          <div className="mip-crm-form-field">
            <label htmlFor="lead-create-value" className="mip-crm-form-label">
              Giá trị ước tính (USD)
            </label>
            <input
              id="lead-create-value"
              type="number"
              min="0"
              step="any"
              className="form-input"
              value={estimatedValue}
              onChange={(e) => setEstimatedValue(e.target.value)}
              placeholder="VD: 5000"
              disabled={isSubmitting}
            />
          </div>
        </div>

        <div style={FORM_GRID_STYLE}>
          <div className="mip-crm-form-field">
            <label htmlFor="lead-create-budget" className="mip-crm-form-label">
              Khoảng ngân sách gợi ý
            </label>
            <input
              id="lead-create-budget"
              className="form-input"
              value={budgetRangeHint}
              onChange={(e) => setBudgetRangeHint(e.target.value)}
              placeholder="VD: $300 - $500 / tuần"
              maxLength={60}
              disabled={isSubmitting}
            />
          </div>

          <div className="mip-crm-form-field">
            <label htmlFor="lead-create-detail" className="mip-crm-form-label">
              Chi tiết nguồn
            </label>
            <input
              id="lead-create-detail"
              className="form-input"
              value={sourceDetail}
              onChange={(e) => setSourceDetail(e.target.value)}
              placeholder="VD: Giới thiệu từ đối tác"
              maxLength={255}
              disabled={isSubmitting}
            />
          </div>
        </div>

        {canAssignOwner && employees.length > 0 && (
          <div className="mip-crm-form-field">
            <label htmlFor="lead-create-owner" className="mip-crm-form-label">
              Người phụ trách (tùy chọn)
            </label>
            <select
              id="lead-create-owner"
              className="form-input"
              value={ownerEmployeeId}
              onChange={(e) => setOwnerEmployeeId(e.target.value)}
              disabled={isSubmitting}
            >
              <option value="">Mặc định theo người tạo</option>
              {employees.map((emp) => (
                <option key={emp.id} value={String(emp.id)}>
                  {emp.full_name} ({emp.employee_code})
                </option>
              ))}
            </select>
          </div>
        )}

        <div style={MODAL_FOOTER_STYLE}>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onClose} disabled={isSubmitting}>
            Hủy
          </button>
          <button type="submit" className="btn btn-primary btn-sm" disabled={isSubmitting || accounts.length === 0}>
            {isSubmitting ? "Đang tạo..." : "Tạo Lead"}
          </button>
        </div>
      </form>
    </Modal>
  );
};

export const LeadEditModal: React.FC<{
  readonly isOpen: boolean;
  readonly lead: CrmLeadDetail;
  readonly onClose: () => void;
  readonly onUpdated: (lead: CrmLeadDetail) => void;
}> = ({ isOpen, lead, onClose, onUpdated }) => {
  const { pushToast } = useToast();
  const [title, setTitle] = useState(lead.title);
  const [estimatedValue, setEstimatedValue] = useState(
    lead.estimated_value !== null ? String(lead.estimated_value) : ""
  );
  const [budgetRangeHint, setBudgetRangeHint] = useState(lead.budget_range_hint ?? "");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [mutationError, setMutationError] = useState<FormattedMutationError | null>(null);
  const submittingRef = useRef(false);

  useEffect(() => {
    if (!isOpen) return;
    setTitle(lead.title);
    setEstimatedValue(lead.estimated_value !== null ? String(lead.estimated_value) : "");
    setBudgetRangeHint(lead.budget_range_hint ?? "");
    setMutationError(null);
  }, [isOpen, lead]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submittingRef.current) return;

    const trimmedTitle = title.trim();
    if (trimmedTitle.length < 3) {
      setMutationError({
        message: "Tiêu đề cơ hội phải có ít nhất 3 ký tự.",
        status: 422,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }

    const parsedValue = estimatedValue.trim() ? Number(estimatedValue.trim()) : undefined;
    if (parsedValue !== undefined && (!Number.isFinite(parsedValue) || parsedValue < 0)) {
      setMutationError({
        message: "Giá trị ước tính phải là số không âm.",
        status: 422,
        requestId: null,
        fieldErrors: [],
      });
      return;
    }

    submittingRef.current = true;
    setIsSubmitting(true);
    setMutationError(null);
    try {
      const updated = await crmService.updateLead(lead.id, {
        title: trimmedTitle,
        estimated_value: parsedValue,
        budget_range_hint: budgetRangeHint,
      });
      pushToast({
        variant: "success",
        title: "Đã cập nhật Lead",
        message: `Thông tin ${updated.lead_code} đã được lưu.`,
      });
      onUpdated(updated);
      onClose();
    } catch (err: unknown) {
      setMutationError(formatMutationError(err, "Không thể cập nhật thông tin Lead."));
    } finally {
      submittingRef.current = false;
      setIsSubmitting(false);
    }
  };

  return (
    <Modal
      isOpen={isOpen}
      title="Chỉnh sửa thông tin Lead"
      description={`Cập nhật tiêu đề và giá trị dự kiến cho ${lead.lead_code}.`}
      size="md"
      closeOnBackdrop={!isSubmitting}
      closeOnEscape={!isSubmitting}
      onClose={onClose}
    >
      <form className="stack-md" onSubmit={handleSubmit}>
        <CrmMutationErrorBox error={mutationError} />

        <div className="mip-crm-form-field">
          <label htmlFor="lead-edit-title" className="mip-crm-form-label">
            Tiêu đề cơ hội <span aria-hidden="true">*</span>
          </label>
          <input
            id="lead-edit-title"
            className="form-input"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            minLength={3}
            maxLength={180}
            required
            disabled={isSubmitting}
          />
        </div>

        <div style={FORM_GRID_STYLE}>
          <div className="mip-crm-form-field">
            <label htmlFor="lead-edit-value" className="mip-crm-form-label">
              Giá trị ước tính (USD)
            </label>
            <input
              id="lead-edit-value"
              type="number"
              min="0"
              step="any"
              className="form-input"
              value={estimatedValue}
              onChange={(e) => setEstimatedValue(e.target.value)}
              disabled={isSubmitting}
            />
          </div>

          <div className="mip-crm-form-field">
            <label htmlFor="lead-edit-budget" className="mip-crm-form-label">
              Ngân sách gợi ý
            </label>
            <input
              id="lead-edit-budget"
              className="form-input"
              value={budgetRangeHint}
              onChange={(e) => setBudgetRangeHint(e.target.value)}
              maxLength={60}
              disabled={isSubmitting}
            />
          </div>
        </div>

        <div style={MODAL_FOOTER_STYLE}>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onClose} disabled={isSubmitting}>
            Hủy
          </button>
          <button type="submit" className="btn btn-primary btn-sm" disabled={isSubmitting}>
            {isSubmitting ? "Đang lưu..." : "Lưu thay đổi"}
          </button>
        </div>
      </form>
    </Modal>
  );
};
