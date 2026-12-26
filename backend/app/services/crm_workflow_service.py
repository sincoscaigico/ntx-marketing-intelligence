"""Milestone M4 — Complete CRM Business Workflow Service Layer.

Implements:
- Unauthenticated Public Consultation Intake (sanitization, honeypot, IP rate limit,
  60s idempotency guard, deterministic Tier-1 exact match / Tier-2 conflict deduplication).
- CRM Accounts, Contacts, Manual Leads (12 canonical sources separate from creation_mode),
  and Consultation Requests history.
- Explicit 8-Stage Pipeline Transition Matrix (Baseline Section 6.2 & 6.3) with terminal reopen guard.
- Versioned Customer Needs & Immutable `customer_need_histories`.
- Interactions, Follow-ups (including overdue filtering), and Appointments (time-range validation).
- Full reuse of M3 RBAC, independent Account vs. Lead ownership, department scoping,
  Admin Override enforcement, and Dual-Gate privacy-preserving AuditService.
"""

from __future__ import annotations

from app.core.db_ownership import assert_owned_database

from datetime import datetime, timedelta
from decimal import Decimal
import hashlib
import html
import re
import time
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, selectinload

from app.core.security import ensure_utc, get_user_permission_codes, utc_now
from app.models.crm import (
    AccountAssignment,
    Appointment,
    CANONICAL_LEAD_SOURCES,
    CANONICAL_PIPELINE_STAGES,
    ConsultationRequest,
    ConsultationRequestService,
    Contact,
    CrmAccount,
    CustomerNeed,
    CustomerNeedHistory,
    Employee,
    FollowUp,
    Interaction,
    Lead,
    LeadAssignment,
    LeadSource,
    PipelineStage,
    ServiceCatalog,
    StatusHistory,
    TERMINAL_PIPELINE_STAGES,
    User,
)
from app.schemas.crm_workflow import (
    AppointmentCreateRequest,
    AppointmentUpdateRequest,
    CrmAccountCreateRequest,
    CrmContactCreateRequest,
    CrmContactUpdateRequest,
    CrmLeadCreateRequest,
    CustomerNeedUpsertRequest,
    FollowUpCreateRequest,
    FollowUpUpdateRequest,
    InteractionCreateRequest,
    InteractionUpdateRequest,
    LeadStageTransitionRequest,
    PublicConsultationRequestCreate,
)
from app.services.audit_service import (
    AUDIT_ACCOUNT_CREATED,
    AUDIT_ADMIN_OVERRIDE,
    AUDIT_APPOINTMENT_CANCELLED,
    AUDIT_APPOINTMENT_CREATED,
    AUDIT_APPOINTMENT_UPDATED,
    AUDIT_CONSULTATION_REQUEST_RECEIVED,
    AUDIT_CONTACT_CREATED,
    AUDIT_CONTACT_UPDATED,
    AUDIT_CUSTOMER_NEED_CREATED,
    AUDIT_CUSTOMER_NEED_UPDATED,
    AUDIT_FOLLOW_UP_CANCELLED,
    AUDIT_FOLLOW_UP_COMPLETED,
    AUDIT_FOLLOW_UP_CREATED,
    AUDIT_FOLLOW_UP_UPDATED,
    AUDIT_INTERACTION_CREATED,
    AUDIT_INTERACTION_UPDATED,
    AUDIT_LEAD_CREATED,
    AUDIT_LEAD_REOPENED,
    AUDIT_LEAD_STAGE_CHANGED,
    AUDIT_LEAD_STAGE_LOST,
    AUDIT_LEAD_STAGE_WON,
    AuditService,
)
from app.services.crm_service import (
    _assert_sales_manager_owner_in_scope,
    _authorize_crm_write_permissions,
    _get_current_employee,
    _get_manager_team_employee_ids,
    _serialize_account_full,
    _serialize_lead_full,
    _should_apply_department_scope,
    ensure_static_catalog_only,
    get_crm_account_detail_scoped,
    get_crm_lead_detail_scoped,
)

from app.services.public_intake_guard_service import (
    PUBLIC_INTAKE_IDEMPOTENCY_WINDOW_SECONDS,
    PUBLIC_INTAKE_RATE_LIMIT_MAX,
    PUBLIC_INTAKE_RATE_LIMIT_WINDOW_SECONDS,
    claim_public_intake_idempotency,
    clear_public_intake_rate_limits,
    compute_keyed_hmac,
    enforce_public_rate_limit,
    hash_client_ip,
    next_atomic_code,
)

# Input Sanitization, Normalization & Multi-Worker Public Guard Wrappers (DB-06)

_SCRIPT_STYLE_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", flags=re.IGNORECASE | re.DOTALL)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_JS_PROTO_RE = re.compile(r"javascript\s*:", flags=re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s+")
_VALID_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def strip_html_and_scripts(value: Optional[str]) -> Optional[str]:
    """Remove HTML tags, script/style blocks, and javascript: URIs safely."""
    if value is None:
        return None
    cleaned = html.unescape(value)
    cleaned = _SCRIPT_STYLE_RE.sub(" ", cleaned)
    cleaned = _HTML_TAG_RE.sub(" ", cleaned)
    cleaned = _JS_PROTO_RE.sub("", cleaned)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    return cleaned


def normalize_email(email: Optional[str]) -> Optional[str]:
    if email is None:
        return None
    norm = email.strip().lower()
    if not norm:
        return None
    if not _VALID_EMAIL_RE.match(norm):
        raise HTTPException(status_code=422, detail="Định dạng email không hợp lệ.")
    return norm


def normalize_phone(phone: Optional[str]) -> Optional[str]:
    if phone is None:
        return None
    cleaned = re.sub(r"[^0-9+]", "", phone.strip())
    if not cleaned:
        return None
    if cleaned.startswith("+84"):
        cleaned = "0" + cleaned[3:]
    elif cleaned.startswith("84") and len(cleaned) >= 10:
        cleaned = "0" + cleaned[2:]
    if len(re.sub(r"\D", "", cleaned)) < 7:
        raise HTTPException(status_code=422, detail="Số điện thoại không hợp lệ.")
    return cleaned


def _normalize_company(name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    cleaned = _WHITESPACE_RE.sub(" ", name.strip().lower())
    return cleaned or None


def _hash_ip(ip_address: Optional[str]) -> Optional[str]:
    return hash_client_ip(ip_address)


def _enforce_public_ip_rate_limit(db: Session, ip_address: Optional[str]) -> None:
    assert_owned_database(db)
    enforce_public_rate_limit(
        db,
        ip_address,
        endpoint_scope="public_intake",
        max_requests=PUBLIC_INTAKE_RATE_LIMIT_MAX,
        window_seconds=PUBLIC_INTAKE_RATE_LIMIT_WINDOW_SECONDS,
    )


def _next_code(db: Session, model_cls: Any, code_attr: Any, prefix: str, start: int = 1001) -> str:
    assert_owned_database(db)
    return next_atomic_code(db, model_cls, code_attr, prefix, start=start)


def _resolve_public_source_code(payload: PublicConsultationRequestCreate) -> str:
    utm_src = (payload.utm_source or "").strip().lower()
    utm_med = (payload.utm_medium or "").strip().lower()
    if any(tok in utm_src for tok in ("facebook", "fb", "meta")):
        return "FACEBOOK"
    if "zalo" in utm_src:
        return "ZALO"
    if "whatsapp" in utm_src:
        return "WHATSAPP"
    if utm_med == "email":
        return "EMAIL"
    return "WEBSITE"


# Shared Authorization / Scope Helpers (Based)


def _require_crm_read_permissions(
    db: Session,
    current_user: User,
    *,
    required_any: tuple[str, ...],
    denied_detail: str = "Bạn không có quyền truy cập dữ liệu CRM.",
) -> set[str]:
    assert_owned_database(db)
    user_perms = get_user_permission_codes(db, current_user)
    if not any(p in user_perms for p in required_any):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=denied_detail)
    return user_perms


def _load_and_authorize_account(
    db: Session,
    account_id: int,
    current_user: User,
    *,
    for_write: bool = False,
    is_admin_override: bool = False,
    override_reason: Optional[str] = None,
) -> tuple[CrmAccount, Optional[str]]:
    assert_owned_database(db)
    if for_write:
        user_perms, is_override, scrubbed_reason = _authorize_crm_write_permissions(
            db,
            current_user,
            standard_perms=("crm:account:write",),
            is_admin_override=is_admin_override,
            override_reason=override_reason,
            denied_detail="Không có quyền ghi dữ liệu CRM Account/Contact.",
        )
    else:
        user_perms = _require_crm_read_permissions(
            db,
            current_user,
            required_any=("crm:account:read_all", "crm:account:read_owned"),
            denied_detail="Không có quyền xem dữ liệu CRM Account/Contact.",
        )
        is_override, scrubbed_reason = False, None

    acc = db.scalar(
        select(CrmAccount)
        .options(selectinload(CrmAccount.contacts), selectinload(CrmAccount.account_owner))
        .where(CrmAccount.id == account_id)
    )
    if acc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy CRM Account.")

    if not is_override:
        if "crm:account:read_all" in user_perms:
            if _should_apply_department_scope(db, current_user, user_perms):
                _assert_sales_manager_owner_in_scope(db, current_user, acc.account_owner_employee_id)
        else:
            emp = _get_current_employee(db, current_user)
            if emp is None or acc.account_owner_employee_id != emp.id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Chỉ được thao tác trên CRM Account do mình phụ trách.",
                )
    return acc, scrubbed_reason


def _load_and_authorize_lead(
    db: Session,
    lead_id: int,
    current_user: User,
    *,
    for_write: bool = False,
    standard_write_perms: tuple[str, ...] = ("crm:activity:manage_all", "crm:activity:manage_owned"),
    is_admin_override: bool = False,
    override_reason: Optional[str] = None,
) -> tuple[Lead, Optional[str]]:
    assert_owned_database(db)
    if for_write:
        user_perms, is_override, scrubbed_reason = _authorize_crm_write_permissions(
            db,
            current_user,
            standard_perms=standard_write_perms,
            is_admin_override=is_admin_override,
            override_reason=override_reason,
            denied_detail="Không có quyền thực hiện thao tác ghi trên Lead CRM.",
        )
    else:
        user_perms = _require_crm_read_permissions(
            db,
            current_user,
            required_any=("crm:lead:read_all", "crm:lead:read_owned"),
            denied_detail="Không có quyền xem dữ liệu Lead CRM.",
        )
        is_override, scrubbed_reason = False, None

    lead = db.scalar(
        select(Lead)
        .options(
            selectinload(Lead.source),
            selectinload(Lead.lead_owner),
            selectinload(Lead.customer_need),
            selectinload(Lead.interactions),
            selectinload(Lead.lead_assignments),
            selectinload(Lead.status_histories),
        )
        .where(Lead.id == lead_id)
    )
    if lead is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Lead.")

    if not is_override:
        has_all_scope = (
            ("crm:lead:read_all" in user_perms)
            or ("crm:lead:write_all" in user_perms)
            or ("crm:activity:manage_all" in user_perms)
        )
        if has_all_scope:
            if _should_apply_department_scope(db, current_user, user_perms):
                _assert_sales_manager_owner_in_scope(db, current_user, lead.lead_owner_employee_id)
        else:
            emp = _get_current_employee(db, current_user)
            # Strictly independent: Lead access depends ONLY on lead_owner_employee_id
            if emp is None or lead.lead_owner_employee_id != emp.id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Chỉ được truy cập hoặc thao tác trên Lead do chính mình phụ trách.",
                )
    return lead, scrubbed_reason


def _record_admin_override_if_needed(
    db: Session,
    *,
    current_user: User,
    override_reason: Optional[str],
    entity_type: str,
    entity_id: str | int,
    override_action: str,
    ip_address: Optional[str],
    user_agent: Optional[str],
) -> None:
    assert_owned_database(db)
    if override_reason:
        AuditService.record_event(
            db,
            actor_user_id=current_user.id,
            actor_role=current_user.role_code,
            action=AUDIT_ADMIN_OVERRIDE,
            entity_type=entity_type,
            entity_id=str(entity_id),
            new_value={"override_action": override_action},
            is_admin_override=True,
            override_reason=override_reason,
            ip_address=ip_address,
            user_agent=user_agent,
        )


# 1. Public Consultation Intake (B4)


def submit_public_consultation_request(
    db: Session,
    payload: PublicConsultationRequestCreate,
    *,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    """Process an unauthenticated public consultation submission with full spam/dedup/privacy protection."""
    assert_owned_database(db)
    ensure_static_catalog_only(db)

    # 1. Honeypot anti-bot check (silent fast rejection, zero DB mutation)
    if payload.website_url_honeypot and payload.website_url_honeypot.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Yêu cầu gửi lên không hợp lệ.")

    # 2. Mandatory privacy consent
    if payload.privacy_consent_accepted is not True:
        raise HTTPException(
            status_code=422,
            detail="Quý khách cần đồng ý chính sách bảo mật thông tin trước khi gửi yêu cầu tư vấn.",
        )

    # 3. Multi-worker PostgreSQL IP rate limiting (5 req / 15 min, independent TX, fail-closed)
    _enforce_public_ip_rate_limit(db, ip_address)

    # 4. Sanitize and validate all fields
    clean_name = strip_html_and_scripts(payload.full_name) or ""
    clean_message = strip_html_and_scripts(payload.message) or ""
    clean_company = strip_html_and_scripts(payload.company_name)
    clean_budget = strip_html_and_scripts(payload.budget_range)
    if len(clean_name) < 2:
        raise HTTPException(status_code=422, detail="Họ tên sau khi làm sạch phải có ít nhất 2 ký tự.")
    if len(clean_message) < 5:
        raise HTTPException(status_code=422, detail="Nội dung nhu cầu sau khi làm sạch phải có ít nhất 5 ký tự.")

    norm_email = normalize_email(payload.email)
    if not norm_email:
        raise HTTPException(status_code=422, detail="Email là trường bắt buộc.")
    norm_phone = normalize_phone(payload.phone)

    # 5. Validate requested services against active catalog (all requested codes must exist & be active)
    requested_codes = sorted({c.strip().upper() for c in payload.service_codes if c and c.strip()})
    if not requested_codes:
        raise HTTPException(status_code=422, detail="Cần chọn ít nhất 1 dịch vụ tư vấn.")

    active_services = db.scalars(
        select(ServiceCatalog).where(
            ServiceCatalog.code.in_(requested_codes),
            ServiceCatalog.is_active.is_(True),
        )
    ).all()
    active_by_code = {s.code: s for s in active_services}
    invalid_codes = sorted(set(requested_codes) - set(active_by_code.keys()))
    if invalid_codes:
        raise HTTPException(
            status_code=422,
            detail=f"Một hoặc nhiều dịch vụ không tồn tại hoặc đã ngừng cung cấp: {invalid_codes}",
        )

    # 6. Atomic multi-worker idempotency claim (PostgreSQL advisory lock + UNIQUE scope/hash)
    now = utc_now()
    auto_fp_raw = f"{norm_email}|{','.join(requested_codes)}|{clean_message.lower()}"
    if payload.idempotency_key and payload.idempotency_key.strip():
        legacy_fp = hashlib.sha256(f"key:{payload.idempotency_key.strip()}".encode("utf-8")).hexdigest()
    else:
        legacy_fp = hashlib.sha256(f"auto:{auto_fp_raw}".encode("utf-8")).hexdigest()

    idem_claim = claim_public_intake_idempotency(
        db,
        scope="consultation_request",
        explicit_key=payload.idempotency_key,
        auto_fingerprint_raw=auto_fp_raw,
        legacy_model=ConsultationRequest,
        legacy_fingerprint=legacy_fp,
        now=now,
        window_seconds=PUBLIC_INTAKE_IDEMPOTENCY_WINDOW_SECONDS,
        conflict_detail_explicit="Yêu cầu tư vấn trùng lặp đã được tiếp nhận trước đó.",
        conflict_detail_auto="Yêu cầu tư vấn giống hệt vừa được gửi trong vòng 60 giây. Vui lòng không gửi trùng lặp.",
    )
    fingerprint = idem_claim.dedup_key_hash

    # 7. Resolve canonical LeadSource & initial NEW_LEAD PipelineStage
    source_code = _resolve_public_source_code(payload)
    source_obj = db.scalar(select(LeadSource).where(LeadSource.code == source_code))
    stage_new = db.scalar(select(PipelineStage).where(PipelineStage.code == "NEW_LEAD"))
    if source_obj is None or stage_new is None:
        raise HTTPException(status_code=500, detail="Thiếu danh mục chuẩn lead_sources hoặc pipeline_stages.")

    # 8. Deterministic Tier-1 Exact Match vs. Tier-2 Identity Conflict Deduplication (never merge on name!)
    # Serialize concurrent submissions sharing the same normalized email on PostgreSQL so Tier-1
    # never creates duplicate Account/Contact rows under race conditions.
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        email_lock = f"mip_contact_dedup:{compute_keyed_hmac('contact-email', norm_email)}"
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
            {"lock_key": email_lock},
        )
    email_matches = db.scalars(
        select(Contact)
        .options(selectinload(Contact.account))
        .where(
            Contact.normalized_email == norm_email,
            Contact.is_anonymized.is_(False),
            Contact.is_archived.is_(False),
        )
        .order_by(Contact.id.asc())
    ).all()
    phone_matches: list[Contact] = []
    if norm_phone:
        phone_matches = db.scalars(
            select(Contact)
            .options(selectinload(Contact.account))
            .where(
                Contact.normalized_phone == norm_phone,
                Contact.is_anonymized.is_(False),
                Contact.is_archived.is_(False),
            )
            .order_by(Contact.id.asc())
        ).all()

    account_obj: Optional[CrmAccount] = None
    contact_obj: Optional[Contact] = None
    has_duplicate_warning = False
    duplicate_notes: Optional[str] = None
    submitted_company_norm = _normalize_company(clean_company)

    if email_matches:
        matched_contact = email_matches[0]
        matched_account = matched_contact.account
        phone_conflict = bool(
            norm_phone and matched_contact.normalized_phone and matched_contact.normalized_phone != norm_phone
        )
        existing_company_norm = _normalize_company(matched_account.account_name) if matched_account else None
        company_conflict = bool(
            submitted_company_norm
            and matched_account is not None
            and matched_account.account_type == "BUSINESS"
            and existing_company_norm
            and existing_company_norm != submitted_company_norm
        )

        if not phone_conflict and not company_conflict and matched_account is not None and not matched_account.is_archived:
            # Tier 1: Exact match without conflict -> reuse Account & Contact WITHOUT overwriting existing fields
            account_obj = matched_account
            contact_obj = matched_contact
        else:
            # Tier 2: Conflict detected -> NEVER silently overwrite/merge! Flag warning and create distinct record.
            has_duplicate_warning = True
            duplicate_notes = (
                f"Identity conflict on normalized email with existing Contact #{matched_contact.id} "
                f"(Account #{matched_contact.account_id}); manual Sales Manager review required."
            )
            if matched_account is not None:
                matched_account.has_duplicate_warning = True
                if not matched_account.duplicate_warning_notes:
                    matched_account.duplicate_warning_notes = duplicate_notes
    elif phone_matches:
        # Phone matched an existing contact with a DIFFERENT email -> Tier 2 conflict (never silently merge)
        matched_contact = phone_matches[0]
        matched_account = matched_contact.account
        has_duplicate_warning = True
        duplicate_notes = (
            f"Identity conflict on normalized phone with existing Contact #{matched_contact.id} "
            f"(Account #{matched_contact.account_id}); manual Sales Manager review required."
        )
        if matched_account is not None:
            matched_account.has_duplicate_warning = True
            if not matched_account.duplicate_warning_notes:
                matched_account.duplicate_warning_notes = duplicate_notes

    if account_obj is None or contact_obj is None:
        inferred_type = payload.account_type or ("BUSINESS" if clean_company else "INDIVIDUAL")
        account_name = clean_company if clean_company else clean_name
        acc_code = _next_code(db, CrmAccount, CrmAccount.account_code, "ACC", start=1)
        account_obj = CrmAccount(
            account_code=acc_code,
            account_name=account_name,
            account_type=inferred_type,
            account_owner_employee_id=None,  # Public intake NEVER auto-assigns staff
            monthly_budget_hint=clean_budget,
            normalized_primary_email=norm_email,
            normalized_primary_phone=norm_phone,
            has_duplicate_warning=has_duplicate_warning,
            duplicate_warning_notes=duplicate_notes,
        )
        db.add(account_obj)
        db.flush()

        contact_obj = Contact(
            account_id=account_obj.id,
            full_name=clean_name,
            email=norm_email,
            normalized_email=norm_email,
            phone=payload.phone.strip() if payload.phone else None,
            normalized_phone=norm_phone,
            is_primary=True,
        )
        db.add(contact_obj)
        db.flush()

    # 9. Always create a NEW Lead (`lead_owner_employee_id=None`) & NEW ConsultationRequest snapshot
    lead_code = _next_code(db, Lead, Lead.lead_code, "LEAD", start=1001)
    svc_label = ", ".join(active_by_code[c].name for c in requested_codes[:2])
    if len(requested_codes) > 2:
        svc_label += f" (+{len(requested_codes) - 2})"
    lead_title = f"{account_obj.account_name} — {svc_label}"[:180]

    lead_obj = Lead(
        lead_code=lead_code,
        title=lead_title,
        account_id=account_obj.id,
        primary_contact_id=contact_obj.id,
        source_id=source_obj.id,
        creation_mode="PUBLIC_FORM",
        utm_source=strip_html_and_scripts(payload.utm_source),
        utm_medium=strip_html_and_scripts(payload.utm_medium),
        utm_campaign=strip_html_and_scripts(payload.utm_campaign),
        utm_content=strip_html_and_scripts(payload.utm_content),
        utm_term=strip_html_and_scripts(payload.utm_term),
        referrer_url=strip_html_and_scripts(payload.referrer_url),
        current_stage_id=stage_new.id,
        current_stage_code="NEW_LEAD",
        lead_owner_employee_id=None,  # Strictly unassigned on public intake
        budget_range_hint=clean_budget,
        has_duplicate_warning=has_duplicate_warning,
        duplicate_warning_notes=duplicate_notes,
    )
    db.add(lead_obj)
    db.flush()

    req_code = _next_code(db, ConsultationRequest, ConsultationRequest.request_code, "REQ", start=1001)
    req_obj = ConsultationRequest(
        request_code=req_code,
        account_id=account_obj.id,
        contact_id=contact_obj.id,
        lead_id=lead_obj.id,
        source_id=source_obj.id,
        submitted_name=clean_name,
        submitted_email=norm_email,
        submitted_phone=norm_phone,
        company_name=clean_company,
        budget_range=clean_budget,
        message=clean_message,
        utm_source=strip_html_and_scripts(payload.utm_source),
        utm_medium=strip_html_and_scripts(payload.utm_medium),
        utm_campaign=strip_html_and_scripts(payload.utm_campaign),
        utm_content=strip_html_and_scripts(payload.utm_content),
        utm_term=strip_html_and_scripts(payload.utm_term),
        referrer_url=strip_html_and_scripts(payload.referrer_url),
        privacy_consent_accepted=True,
        privacy_consent_at=now,
        client_ip_hash=_hash_ip(ip_address),
        idempotency_fingerprint=fingerprint,
    )
    db.add(req_obj)
    db.flush()
    idem_claim.status = "COMPLETED"
    idem_claim.resource_code = req_code

    for code in requested_codes:
        srv = active_by_code[code]
        db.add(
            ConsultationRequestService(
                request_id=req_obj.id,
                service_id=srv.id,
                service_code=srv.code,
                service_name=srv.name,
            )
        )

    db.add(
        StatusHistory(
            lead_id=lead_obj.id,
            from_stage_id=None,
            from_stage_code=None,
            to_stage_id=stage_new.id,
            to_stage_code="NEW_LEAD",
            changed_by_user_id=None,
            is_reopen_transition=False,
            change_note="Public consultation intake created initial NEW_LEAD opportunity.",
        )
    )

    # 10. Privacy-safe Audit Log (ZERO raw PII, ZERO raw message, ZERO raw IP)
    AuditService.record_event(
        db,
        actor_user_id=None,
        actor_role="PUBLIC",
        action=AUDIT_CONSULTATION_REQUEST_RECEIVED,
        entity_type="ConsultationRequest",
        entity_id=req_code,
        new_value={
            "request_code": req_code,
            "lead_code": lead_code,
            "source_code": source_code,
            "creation_mode": "PUBLIC_FORM",
            "interested_service_codes_json": requested_codes,
            "privacy_consent_accepted": True,
            "has_duplicate_warning": has_duplicate_warning,
        },
        ip_address=None,
        user_agent=user_agent,
    )
    db.commit()

    # 11. Minimal public confirmation response (ZERO internal DB IDs or sensitive data)
    return {
        "success": True,
        "data": {
            "request_code": req_code,
            "status": "RECEIVED",
            "source_code": source_code,
            "services": [
                {"service_code": active_by_code[c].code, "service_name": active_by_code[c].name}
                for c in requested_codes
            ],
            "received_at": now.isoformat(),
            "message": "Yêu cầu tư vấn của quý khách đã được tiếp nhận thành công. Đội ngũ chuyên viên sẽ liên hệ sớm nhất.",
        },
    }


# 2. CRM Accounts, Contacts, Leads & Consultation Requests (B5)


def create_crm_account_scoped(
    db: Session,
    payload: CrmAccountCreateRequest,
    *,
    current_user: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    ensure_static_catalog_only(db)
    user_perms, is_override, override_reason = _authorize_crm_write_permissions(
        db,
        current_user,
        standard_perms=("crm:account:write",),
        is_admin_override=payload.is_admin_override,
        override_reason=payload.override_reason,
        denied_detail="Không có quyền tạo CRM Account.",
    )

    owner_emp_id: Optional[int] = payload.account_owner_employee_id
    if not is_override:
        if "crm:account:assign" in user_perms or "crm:account:read_all" in user_perms:
            if owner_emp_id is not None and _should_apply_department_scope(db, current_user, user_perms):
                _assert_sales_manager_owner_in_scope(db, current_user, owner_emp_id)
        else:
            emp = _get_current_employee(db, current_user)
            if emp is None:
                raise HTTPException(status_code=403, detail="Tài khoản chưa liên kết hồ sơ nhân viên.")
            if owner_emp_id is not None and owner_emp_id != emp.id:
                raise HTTPException(
                    status_code=403,
                    detail="Không có quyền phân công Account Owner cho nhân viên khác.",
                )
            owner_emp_id = emp.id

    if owner_emp_id is not None:
        emp_check = db.scalar(select(Employee).where(Employee.id == owner_emp_id, Employee.is_active.is_(True)))
        if emp_check is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy nhân viên phụ trách hợp lệ.")

    norm_email = normalize_email(payload.primary_contact_email)
    norm_phone = normalize_phone(payload.primary_contact_phone)
    acc_code = _next_code(db, CrmAccount, CrmAccount.account_code, "ACC", start=1)

    acc = CrmAccount(
        account_code=acc_code,
        account_name=strip_html_and_scripts(payload.account_name) or payload.account_name.strip(),
        account_type=payload.account_type,
        account_owner_employee_id=owner_emp_id,
        industry=strip_html_and_scripts(payload.industry),
        website_url=strip_html_and_scripts(payload.website_url),
        tax_id=strip_html_and_scripts(payload.tax_id),
        company_size_hint=strip_html_and_scripts(payload.company_size_hint),
        monthly_budget_hint=strip_html_and_scripts(payload.monthly_budget_hint),
        normalized_primary_email=norm_email,
        normalized_primary_phone=norm_phone,
    )
    db.add(acc)
    db.flush()

    contact = Contact(
        account_id=acc.id,
        full_name=strip_html_and_scripts(payload.primary_contact_name) or payload.primary_contact_name.strip(),
        email=norm_email,
        normalized_email=norm_email,
        phone=payload.primary_contact_phone.strip() if payload.primary_contact_phone else None,
        normalized_phone=norm_phone,
        job_title=strip_html_and_scripts(payload.primary_contact_job_title),
        is_primary=True,
    )
    db.add(contact)
    db.flush()

    if owner_emp_id is not None:
        db.add(
            AccountAssignment(
                account_id=acc.id,
                previous_owner_employee_id=None,
                new_owner_employee_id=owner_emp_id,
                assigned_by_user_id=current_user.id,
                assignment_reason="Initial Account Owner set at account creation.",
                is_active=True,
            )
        )

    AuditService.record_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role_code,
        action=AUDIT_ACCOUNT_CREATED,
        entity_type="CrmAccount",
        entity_id=str(acc.id),
        new_value={
            "account_code": acc.account_code,
            "account_type": acc.account_type,
            "account_owner_employee_id": acc.account_owner_employee_id,
            "industry": acc.industry,
        },
        is_admin_override=(override_reason is not None),
        override_reason=override_reason,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    _record_admin_override_if_needed(
        db,
        current_user=current_user,
        override_reason=override_reason,
        entity_type="CrmAccount",
        entity_id=acc.id,
        override_action=AUDIT_ACCOUNT_CREATED,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    return get_crm_account_detail_scoped(db, acc.id, current_user)


def _serialize_contact(c: Contact) -> dict[str, Any]:
    return {
        "id": c.id,
        "account_id": c.account_id,
        "full_name": c.full_name,
        "email": c.email,
        "phone": c.phone,
        "job_title": c.job_title,
        "is_primary": c.is_primary,
        "is_anonymized": c.is_anonymized,
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }


def list_account_contacts_scoped(db: Session, account_id: int, current_user: User) -> list[dict[str, Any]]:
    assert_owned_database(db)
    acc, _ = _load_and_authorize_account(db, account_id, current_user, for_write=False)
    contacts = db.scalars(
        select(Contact)
        .where(Contact.account_id == acc.id, Contact.is_archived.is_(False))
        .order_by(Contact.is_primary.desc(), Contact.id.asc())
    ).all()
    return [_serialize_contact(c) for c in contacts]


def create_contact_scoped(
    db: Session,
    account_id: int,
    payload: CrmContactCreateRequest,
    *,
    current_user: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    acc, override_reason = _load_and_authorize_account(
        db,
        account_id,
        current_user,
        for_write=True,
        is_admin_override=payload.is_admin_override,
        override_reason=payload.override_reason,
    )
    norm_email = normalize_email(payload.email)
    norm_phone = normalize_phone(payload.phone)

    if payload.is_primary:
        for existing_primary in db.scalars(
            select(Contact).where(
                Contact.account_id == acc.id,
                Contact.is_primary.is_(True),
                Contact.is_archived.is_(False),
            )
        ).all():
            existing_primary.is_primary = False
        db.flush()

    contact = Contact(
        account_id=acc.id,
        full_name=strip_html_and_scripts(payload.full_name) or payload.full_name.strip(),
        email=norm_email,
        normalized_email=norm_email,
        phone=payload.phone.strip() if payload.phone else None,
        normalized_phone=norm_phone,
        job_title=strip_html_and_scripts(payload.job_title),
        is_primary=payload.is_primary,
    )
    db.add(contact)
    db.flush()

    if contact.is_primary:
        acc.normalized_primary_email = norm_email
        acc.normalized_primary_phone = norm_phone

    AuditService.record_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role_code,
        action=AUDIT_CONTACT_CREATED,
        entity_type="Contact",
        entity_id=str(contact.id),
        new_value={
            "account_id": acc.id,
            "is_primary": contact.is_primary,
            "changed_pii_or_freetext_fields": ["full_name"]
            + (["email"] if norm_email else [])
            + (["phone"] if norm_phone else []),
        },
        is_admin_override=(override_reason is not None),
        override_reason=override_reason,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    _record_admin_override_if_needed(
        db,
        current_user=current_user,
        override_reason=override_reason,
        entity_type="Contact",
        entity_id=contact.id,
        override_action=AUDIT_CONTACT_CREATED,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    db.refresh(contact)
    return _serialize_contact(contact)


def update_contact_scoped(
    db: Session,
    contact_id: int,
    payload: CrmContactUpdateRequest,
    *,
    current_user: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    contact = db.scalar(select(Contact).where(Contact.id == contact_id))
    if contact is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy Contact.")

    acc, override_reason = _load_and_authorize_account(
        db,
        contact.account_id,
        current_user,
        for_write=True,
        is_admin_override=payload.is_admin_override,
        override_reason=payload.override_reason,
    )

    changed_pii: list[str] = []
    prev_vals: dict[str, Any] = {}
    new_vals: dict[str, Any] = {}

    if payload.full_name is not None:
        clean_fn = strip_html_and_scripts(payload.full_name) or payload.full_name.strip()
        if clean_fn != contact.full_name:
            contact.full_name = clean_fn
            changed_pii.append("full_name")
    if payload.email is not None:
        norm_email = normalize_email(payload.email)
        if norm_email != contact.normalized_email:
            contact.email = norm_email
            contact.normalized_email = norm_email
            changed_pii.append("email")
    if payload.phone is not None:
        norm_phone = normalize_phone(payload.phone)
        if norm_phone != contact.normalized_phone:
            contact.phone = payload.phone.strip()
            contact.normalized_phone = norm_phone
            changed_pii.append("phone")
    if payload.job_title is not None:
        clean_jt = strip_html_and_scripts(payload.job_title)
        if clean_jt != contact.job_title:
            contact.job_title = clean_jt
            changed_pii.append("job_title")
    if payload.is_primary is not None and payload.is_primary != contact.is_primary:
        if payload.is_primary:
            for other in db.scalars(
                select(Contact).where(
                    Contact.account_id == acc.id,
                    Contact.id != contact.id,
                    Contact.is_primary.is_(True),
                    Contact.is_archived.is_(False),
                )
            ).all():
                other.is_primary = False
            db.flush()
        prev_vals["is_primary"] = contact.is_primary
        contact.is_primary = payload.is_primary
        new_vals["is_primary"] = payload.is_primary

    if contact.is_primary:
        acc.normalized_primary_email = contact.normalized_email
        acc.normalized_primary_phone = contact.normalized_phone

    if changed_pii:
        new_vals["changed_pii_or_freetext_fields"] = sorted(changed_pii)

    AuditService.record_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role_code,
        action=AUDIT_CONTACT_UPDATED,
        entity_type="Contact",
        entity_id=str(contact.id),
        previous_value=prev_vals or None,
        new_value=new_vals or {"outcome": "NO_OP"},
        is_admin_override=(override_reason is not None),
        override_reason=override_reason,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    _record_admin_override_if_needed(
        db,
        current_user=current_user,
        override_reason=override_reason,
        entity_type="Contact",
        entity_id=contact.id,
        override_action=AUDIT_CONTACT_UPDATED,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    db.refresh(contact)
    return _serialize_contact(contact)


def create_crm_lead_scoped(
    db: Session,
    payload: CrmLeadCreateRequest,
    *,
    current_user: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    """Create a manual Sales Lead (`creation_mode='SALES_MANUAL'`) with canonical `source_code`."""
    assert_owned_database(db)
    ensure_static_catalog_only(db)
    user_perms, is_override, override_reason = _authorize_crm_write_permissions(
        db,
        current_user,
        standard_perms=("crm:lead:write_all", "crm:lead:write_owned"),
        is_admin_override=payload.is_admin_override,
        override_reason=payload.override_reason,
        denied_detail="Không có quyền tạo Lead CRM.",
    )

    acc = db.scalar(select(CrmAccount).options(selectinload(CrmAccount.contacts)).where(CrmAccount.id == payload.account_id))
    if acc is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy CRM Account.")

    if not is_override and "crm:lead:write_all" in user_perms and _should_apply_department_scope(db, current_user, user_perms):
        _assert_sales_manager_owner_in_scope(db, current_user, acc.account_owner_employee_id)

    # Resolve primary_contact_id under this account
    if payload.primary_contact_id is not None:
        contact = db.scalar(
            select(Contact).where(Contact.id == payload.primary_contact_id, Contact.account_id == acc.id)
        )
        if contact is None:
            raise HTTPException(status_code=422, detail="primary_contact_id không thuộc CRM Account đã chọn.")
    else:
        contact = next((c for c in acc.contacts if c.is_primary and not c.is_archived), None)
        if contact is None and acc.contacts:
            contact = acc.contacts[0]
        if contact is None:
            raise HTTPException(status_code=422, detail="CRM Account chưa có Contact để liên kết với Lead.")

    source_obj = db.scalar(select(LeadSource).where(LeadSource.code == payload.source_code))
    stage_new = db.scalar(select(PipelineStage).where(PipelineStage.code == "NEW_LEAD"))
    if source_obj is None or stage_new is None:
        raise HTTPException(status_code=422, detail="source_code hoặc pipeline_stage không hợp lệ.")

    lead_owner_id: Optional[int] = payload.lead_owner_employee_id
    if not is_override:
        if "crm:lead:write_all" in user_perms or "crm:lead:assign" in user_perms:
            if lead_owner_id is not None and _should_apply_department_scope(db, current_user, user_perms):
                _assert_sales_manager_owner_in_scope(db, current_user, lead_owner_id)
        else:
            emp = _get_current_employee(db, current_user)
            if emp is None:
                raise HTTPException(status_code=403, detail="Tài khoản chưa có hồ sơ nhân viên.")
            if lead_owner_id is not None and lead_owner_id != emp.id:
                raise HTTPException(
                    status_code=403,
                    detail="Không có quyền phân công Lead cho nhân viên khác.",
                )
            lead_owner_id = emp.id

    if lead_owner_id is not None:
        emp_check = db.scalar(select(Employee).where(Employee.id == lead_owner_id, Employee.is_active.is_(True)))
        if emp_check is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy nhân viên Lead Owner hợp lệ.")

    lead_code = _next_code(db, Lead, Lead.lead_code, "LEAD", start=1001)
    lead = Lead(
        lead_code=lead_code,
        title=strip_html_and_scripts(payload.title) or payload.title.strip(),
        account_id=acc.id,
        primary_contact_id=contact.id,
        source_id=source_obj.id,
        creation_mode="SALES_MANUAL",
        source_detail=strip_html_and_scripts(payload.source_detail),
        utm_source=strip_html_and_scripts(payload.utm_source),
        utm_medium=strip_html_and_scripts(payload.utm_medium),
        utm_campaign=strip_html_and_scripts(payload.utm_campaign),
        utm_content=strip_html_and_scripts(payload.utm_content),
        utm_term=strip_html_and_scripts(payload.utm_term),
        referrer_url=strip_html_and_scripts(payload.referrer_url),
        current_stage_id=stage_new.id,
        current_stage_code="NEW_LEAD",
        lead_owner_employee_id=lead_owner_id,
        estimated_value=Decimal(str(payload.estimated_value)) if payload.estimated_value is not None else None,
        budget_range_hint=strip_html_and_scripts(payload.budget_range_hint),
    )
    db.add(lead)
    db.flush()

    db.add(
        StatusHistory(
            lead_id=lead.id,
            from_stage_id=None,
            from_stage_code=None,
            to_stage_id=stage_new.id,
            to_stage_code="NEW_LEAD",
            changed_by_user_id=current_user.id,
            is_reopen_transition=False,
            change_note="Manual lead created in NEW_LEAD stage.",
        )
    )

    if lead_owner_id is not None:
        db.add(
            LeadAssignment(
                lead_id=lead.id,
                previous_owner_employee_id=None,
                new_owner_employee_id=lead_owner_id,
                assigned_by_user_id=current_user.id,
                assignment_reason="Initial Lead Owner set at manual lead creation.",
                is_active=True,
            )
        )

    AuditService.record_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role_code,
        action=AUDIT_LEAD_CREATED,
        entity_type="Lead",
        entity_id=str(lead.id),
        new_value={
            "lead_code": lead.lead_code,
            "account_id": acc.id,
            "primary_contact_id": contact.id,
            "source_id": source_obj.id,
            "source_code": source_obj.code,
            "creation_mode": "SALES_MANUAL",
            "current_stage_code": "NEW_LEAD",
            "lead_owner_employee_id": lead_owner_id,
            "estimated_value": float(lead.estimated_value) if lead.estimated_value is not None else None,
        },
        is_admin_override=(override_reason is not None),
        override_reason=override_reason,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    _record_admin_override_if_needed(
        db,
        current_user=current_user,
        override_reason=override_reason,
        entity_type="Lead",
        entity_id=lead.id,
        override_action=AUDIT_LEAD_CREATED,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    return get_crm_lead_detail_scoped(db, lead.id, current_user)


def list_consultation_requests_scoped(
    db: Session,
    current_user: User,
    *,
    account_id: Optional[int] = None,
    lead_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    assert_owned_database(db)
    user_perms = _require_crm_read_permissions(
        db,
        current_user,
        required_any=("crm:lead:read_all", "crm:lead:read_owned"),
        denied_detail="Không có quyền xem lịch sử yêu cầu tư vấn CRM.",
    )
    stmt = (
        select(ConsultationRequest)
        .options(
            selectinload(ConsultationRequest.selected_services),
            selectinload(ConsultationRequest.lead),
            selectinload(ConsultationRequest.source),
        )
        .order_by(ConsultationRequest.id.desc())
    )
    if account_id is not None:
        stmt = stmt.where(ConsultationRequest.account_id == account_id)
    if lead_id is not None:
        stmt = stmt.where(ConsultationRequest.lead_id == lead_id)

    rows = db.scalars(stmt).all()
    if "crm:lead:read_all" in user_perms:
        if _should_apply_department_scope(db, current_user, user_perms):
            team_ids = _get_manager_team_employee_ids(db, current_user)
            if team_ids is not None:
                rows = [
                    r
                    for r in rows
                    if r.lead is not None
                    and (r.lead.lead_owner_employee_id is None or r.lead.lead_owner_employee_id in team_ids)
                ]
    else:
        emp = _get_current_employee(db, current_user)
        if emp is None:
            return []
        rows = [r for r in rows if r.lead is not None and r.lead.lead_owner_employee_id == emp.id]

    return [
        {
            "id": r.id,
            "request_code": r.request_code,
            "account_id": r.account_id,
            "contact_id": r.contact_id,
            "lead_id": r.lead_id,
            "lead_code": r.lead.lead_code if r.lead else None,
            "source_code": r.source.code if r.source else None,
            "submitted_name": r.submitted_name,
            "submitted_email": r.submitted_email,
            "submitted_phone": r.submitted_phone,
            "company_name": r.company_name,
            "budget_range": r.budget_range,
            "message": r.message,
            "services": [
                {"service_id": s.service_id, "service_code": s.service_code, "service_name": s.service_name}
                for s in r.selected_services
            ],
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


def list_lead_sources_catalog(db: Session) -> list[dict[str, Any]]:
    assert_owned_database(db)
    ensure_static_catalog_only(db)
    rows = db.scalars(
        select(LeadSource).where(LeadSource.is_active.is_(True)).order_by(LeadSource.display_order, LeadSource.id)
    ).all()
    return [
        {
            "id": r.id,
            "code": r.code,
            "display_name": r.display_name,
            "category": r.category,
            "display_order": r.display_order,
        }
        for r in rows
    ]


def list_pipeline_stages_catalog(db: Session) -> list[dict[str, Any]]:
    assert_owned_database(db)
    ensure_static_catalog_only(db)
    rows = db.scalars(select(PipelineStage).order_by(PipelineStage.stage_order)).all()
    return [
        {
            "id": r.id,
            "code": r.code,
            "display_name": r.display_name,
            "stage_order": r.stage_order,
            "is_terminal": r.is_terminal,
            "win_probability": float(r.win_probability),
        }
        for r in rows
    ]


# 3. 8-Stage Pipeline Transition Engine (B7 — Baseline Section 6.2 & 6.3)

_ONE_STEP_FORWARD: dict[str, str] = {
    "NEW_LEAD": "CONTACTED",
    "CONTACTED": "QUALIFIED",
    "QUALIFIED": "CONSULTATION",
    "CONSULTATION": "PROPOSAL",
    "PROPOSAL": "NEGOTIATION",
    "NEGOTIATION": "WON",
}

_ALLOWED_SKIP_FORWARD: dict[str, set[str]] = {
    "NEW_LEAD": {"QUALIFIED"},
    "CONTACTED": {"CONSULTATION"},
    "QUALIFIED": {"PROPOSAL"},
    "CONSULTATION": {"NEGOTIATION"},
    "PROPOSAL": {"WON"},
}

_ALLOWED_BACKWARD: dict[str, set[str]] = {
    "QUALIFIED": {"CONTACTED"},
    "CONSULTATION": {"QUALIFIED"},
    "PROPOSAL": {"CONSULTATION"},
    "NEGOTIATION": {"PROPOSAL", "CONSULTATION"},
}

_ALLOWED_REOPEN_TARGETS: dict[str, set[str]] = {
    "WON": {"CONSULTATION", "PROPOSAL", "NEGOTIATION"},
    "LOST": {"CONTACTED", "QUALIFIED", "CONSULTATION", "PROPOSAL", "NEGOTIATION"},
}


def transition_lead_stage_scoped(
    db: Session,
    lead_id: int,
    payload: LeadStageTransitionRequest,
    *,
    current_user: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    """Enforce the frozen 8-stage transition matrix, terminal prerequisites, and canonical permission governance (SEC-01)."""
    assert_owned_database(db)
    lead, override_reason = _load_and_authorize_lead(
        db,
        lead_id,
        current_user,
        for_write=True,
        standard_write_perms=(
            "crm:pipeline:transition_standard",
            "crm:pipeline:transition_fast_track",
            "crm:pipeline:reopen_terminal",
        ),
        is_admin_override=payload.is_admin_override,
        override_reason=payload.override_reason,
    )
    user_perms = get_user_permission_codes(db, current_user)
    is_override = override_reason is not None
    can_fast_track = ("crm:pipeline:transition_fast_track" in user_perms) or is_override
    can_reopen_terminal = ("crm:pipeline:reopen_terminal" in user_perms) or is_override
    can_standard_transition = ("crm:pipeline:transition_standard" in user_perms) or is_override

    from_code = lead.current_stage_code
    to_code = payload.to_stage_code

    if from_code == to_code:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Lead hiện đã ở giai đoạn '{to_code}'.",
        )

    target_stage = db.scalar(select(PipelineStage).where(PipelineStage.code == to_code))
    if target_stage is None:
        raise HTTPException(status_code=422, detail=f"Giai đoạn pipeline '{to_code}' không tồn tại.")

    change_note = strip_html_and_scripts(payload.change_note) or ""
    lost_reason = strip_html_and_scripts(payload.lost_reason) or ""
    reopen_reason = strip_html_and_scripts(payload.reopen_reason) or ""
    has_need = lead.customer_need is not None
    now = utc_now()

    is_reopen = False
    audit_action = AUDIT_LEAD_STAGE_CHANGED
    effective_note = change_note or None

    # CASE A: Reopening from terminal WON or LOST
    if from_code in TERMINAL_PIPELINE_STAGES:
        if to_code in TERMINAL_PIPELINE_STAGES:
            raise HTTPException(
                status_code=422,
                detail=f"Không thể chuyển trực tiếp giữa hai giai đoạn kết thúc ({from_code} -> {to_code}). Phải mở lại trước.",
            )
        if not can_reopen_terminal:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Không có quyền (crm:pipeline:reopen_terminal) để mở lại Lead đã đóng (WON/LOST).",
            )
        if to_code not in _ALLOWED_REOPEN_TARGETS[from_code]:
            raise HTTPException(
                status_code=422,
                detail=f"Không được phép mở lại từ '{from_code}' sang '{to_code}'.",
            )
        if len(reopen_reason) < 15:
            raise HTTPException(
                status_code=422,
                detail="Mở lại giai đoạn WON/LOST bắt buộc có reopen_reason tối thiểu 15 ký tự.",
            )
        is_reopen = True
        lead.closed_at = None
        lead.lost_reason = None
        lead.reopened_count = int(lead.reopened_count or 0) + 1
        effective_note = reopen_reason
        audit_action = AUDIT_LEAD_REOPENED

    # CASE B: Closing as LOST from any non-terminal stage
    elif to_code == "LOST":
        if not can_standard_transition:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Không có quyền (crm:pipeline:transition_standard) để đóng Lead LOST.",
            )
        if len(lost_reason) < 10:
            raise HTTPException(
                status_code=422,
                detail="Đóng Lead ở giai đoạn LOST bắt buộc có lost_reason tối thiểu 10 ký tự.",
            )
        lead.lost_reason = lost_reason
        lead.closed_at = now
        effective_note = lost_reason
        audit_action = AUDIT_LEAD_STAGE_LOST

    # CASE C: Closing as WON (ONLY from PROPOSAL or NEGOTIATION + full prerequisites)
    elif to_code == "WON":
        if not can_standard_transition:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Không có quyền (crm:pipeline:transition_standard) để đóng Lead WON.",
            )
        if from_code not in {"PROPOSAL", "NEGOTIATION"}:
            raise HTTPException(
                status_code=422,
                detail=f"Không thể chuyển trực tiếp từ '{from_code}' sang 'WON'. Phải đạt tối thiểu giai đoạn PROPOSAL.",
            )
        if lead.lead_owner_employee_id is None:
            raise HTTPException(status_code=422, detail="Lead phải có Lead Owner trước khi đóng WON.")
        if not has_need:
            raise HTTPException(status_code=422, detail="Lead phải có hồ sơ Customer Need trước khi đóng WON.")
        eff_value = Decimal(str(payload.estimated_value)) if payload.estimated_value is not None else lead.estimated_value
        if eff_value is None or eff_value <= 0:
            raise HTTPException(status_code=422, detail="Lead phải có estimated_value > 0 trước khi đóng WON.")
        if len(change_note) < 10:
            raise HTTPException(status_code=422, detail="Đóng WON bắt buộc có change_note tối thiểu 10 ký tự.")
        lead.estimated_value = eff_value
        lead.lost_reason = None
        lead.closed_at = now
        effective_note = change_note
        audit_action = AUDIT_LEAD_STAGE_WON

    # CASE D: 1-step forward active transition
    elif _ONE_STEP_FORWARD.get(from_code) == to_code:
        if not can_standard_transition:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Không có quyền (crm:pipeline:transition_standard) để chuyển giai đoạn pipeline.",
            )
        if from_code == "NEW_LEAD" and to_code == "CONTACTED" and lead.lead_owner_employee_id is None:
            raise HTTPException(status_code=422, detail="Lead cần được phân công Lead Owner trước khi chuyển sang CONTACTED.")
        if from_code == "CONSULTATION" and to_code == "PROPOSAL" and not has_need:
            raise HTTPException(status_code=422, detail="Lead cần có hồ sơ Customer Need trước khi chuyển sang PROPOSAL.")

    # CASE E: Fast-track forward skip
    elif to_code in _ALLOWED_SKIP_FORWARD.get(from_code, set()):
        if len(change_note) < 10:
            raise HTTPException(status_code=422, detail="Chuyển vượt giai đoạn bắt buộc có change_note tối thiểu 10 ký tự.")
        if from_code == "NEW_LEAD" and to_code == "QUALIFIED":
            if not (can_standard_transition or can_fast_track):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Không có quyền chuyển giai đoạn pipeline.",
                )
            if lead.lead_owner_employee_id is None:
                raise HTTPException(status_code=422, detail="Lead cần có Lead Owner trước khi chuyển sang QUALIFIED.")
        elif from_code == "CONTACTED" and to_code == "CONSULTATION":
            if not (can_standard_transition or can_fast_track):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Không có quyền chuyển giai đoạn pipeline.",
                )
            if not can_fast_track and not has_need:
                raise HTTPException(
                    status_code=422,
                    detail="Cần có Customer Need hoặc quyền crm:pipeline:transition_fast_track để chuyển vượt CONTACTED -> CONSULTATION.",
                )
        elif from_code in {"QUALIFIED", "CONSULTATION"}:
            if not can_fast_track:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Không có quyền (crm:pipeline:transition_fast_track) để chuyển vượt {from_code} -> {to_code}.",
                )
            if not has_need:
                raise HTTPException(status_code=422, detail=f"Chuyển vượt {from_code} -> {to_code} yêu cầu có Customer Need.")

    # CASE F: Allowed backward step-back
    elif to_code in _ALLOWED_BACKWARD.get(from_code, set()):
        if not can_standard_transition:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Không có quyền (crm:pipeline:transition_standard) để lùi giai đoạn pipeline.",
            )
        if len(change_note) < 10:
            raise HTTPException(status_code=422, detail="Lùi giai đoạn pipeline bắt buộc có change_note tối thiểu 10 ký tự.")

    # CASE G: Prohibited transition
    else:
        raise HTTPException(
            status_code=422,
            detail=f"Chuyển giai đoạn pipeline từ '{from_code}' sang '{to_code}' không hợp lệ theo transition matrix.",
        )

    prev_stage_id = lead.current_stage_id
    lead.current_stage_id = target_stage.id
    lead.current_stage_code = target_stage.code

    db.add(
        StatusHistory(
            lead_id=lead.id,
            from_stage_id=prev_stage_id,
            from_stage_code=from_code,
            to_stage_id=target_stage.id,
            to_stage_code=target_stage.code,
            changed_by_user_id=current_user.id,
            is_reopen_transition=is_reopen,
            change_note=effective_note,
            changed_at=now,
        )
    )

    AuditService.record_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role_code,
        action=audit_action,
        entity_type="Lead",
        entity_id=str(lead.id),
        previous_value={"current_stage_code": from_code},
        new_value={
            "from_stage_code": from_code,
            "to_stage_code": target_stage.code,
            "current_stage_code": target_stage.code,
            "is_reopen_transition": is_reopen,
            "reopened_count": lead.reopened_count,
            "closed_at": lead.closed_at.isoformat() if lead.closed_at else None,
        },
        is_admin_override=is_override,
        override_reason=override_reason,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    _record_admin_override_if_needed(
        db,
        current_user=current_user,
        override_reason=override_reason,
        entity_type="Lead",
        entity_id=lead.id,
        override_action=audit_action,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    return get_crm_lead_detail_scoped(db, lead.id, current_user)


def list_lead_status_histories_scoped(db: Session, lead_id: int, current_user: User) -> list[dict[str, Any]]:
    assert_owned_database(db)
    lead, _ = _load_and_authorize_lead(db, lead_id, current_user, for_write=False)
    rows = db.scalars(
        select(StatusHistory).where(StatusHistory.lead_id == lead.id).order_by(StatusHistory.id.asc())
    ).all()
    return [
        {
            "id": h.id,
            "lead_id": h.lead_id,
            "from_stage_code": h.from_stage_code,
            "to_stage_code": h.to_stage_code,
            "changed_by_user_id": h.changed_by_user_id,
            "is_reopen_transition": h.is_reopen_transition,
            "change_note": h.change_note,
            "changed_at": h.changed_at.isoformat() if h.changed_at else None,
        }
        for h in rows
    ]


# 4. Customer Needs & Version History (B8)


def _serialize_customer_need(need: CustomerNeed) -> dict[str, Any]:
    return {
        "id": need.id,
        "lead_id": need.lead_id,
        "version_number": need.version_number,
        "primary_objective": need.primary_objective,
        "interested_service_codes": need.interested_service_codes_json or [],
        "target_channels": need.target_channels_json or [],
        "estimated_weekly_budget_min": float(need.estimated_weekly_budget_min)
        if need.estimated_weekly_budget_min is not None
        else None,
        "estimated_weekly_budget_max": float(need.estimated_weekly_budget_max)
        if need.estimated_weekly_budget_max is not None
        else None,
        "timeline_expectation": need.timeline_expectation,
        "pain_points": need.pain_points,
        "internal_qualification_notes": need.internal_qualification_notes,
        "updated_by_employee_id": need.updated_by_employee_id,
        "updated_at": need.updated_at.isoformat() if need.updated_at else None,
    }


def get_lead_customer_need_scoped(db: Session, lead_id: int, current_user: User) -> Optional[dict[str, Any]]:
    assert_owned_database(db)
    lead, _ = _load_and_authorize_lead(db, lead_id, current_user, for_write=False)
    if lead.customer_need is None:
        return None
    return _serialize_customer_need(lead.customer_need)


def upsert_lead_customer_need_scoped(
    db: Session,
    lead_id: int,
    payload: CustomerNeedUpsertRequest,
    *,
    current_user: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    lead, override_reason = _load_and_authorize_lead(
        db,
        lead_id,
        current_user,
        for_write=True,
        is_admin_override=payload.is_admin_override,
        override_reason=payload.override_reason,
    )
    if (
        payload.estimated_weekly_budget_min is not None
        and payload.estimated_weekly_budget_max is not None
        and payload.estimated_weekly_budget_min > payload.estimated_weekly_budget_max
    ):
        raise HTTPException(
            status_code=422,
            detail="estimated_weekly_budget_min không được lớn hơn estimated_weekly_budget_max.",
        )

    emp = _get_current_employee(db, current_user)
    emp_id = emp.id if emp else None
    clean_obj = strip_html_and_scripts(payload.primary_objective) or payload.primary_objective.strip()
    clean_svcs = sorted({c.strip().upper() for c in payload.interested_service_codes if c.strip()})
    clean_chans = sorted({c.strip().upper() for c in payload.target_channels if c.strip()})
    clean_timeline = strip_html_and_scripts(payload.timeline_expectation)
    clean_pain = strip_html_and_scripts(payload.pain_points)
    clean_notes = strip_html_and_scripts(payload.internal_qualification_notes)

    existing = db.scalar(select(CustomerNeed).where(CustomerNeed.lead_id == lead.id))
    is_create = existing is None
    if existing is None:
        need = CustomerNeed(
            lead_id=lead.id,
            version_number=1,
            primary_objective=clean_obj,
            interested_service_codes_json=clean_svcs,
            target_channels_json=clean_chans,
            estimated_weekly_budget_min=Decimal(str(payload.estimated_weekly_budget_min))
            if payload.estimated_weekly_budget_min is not None
            else None,
            estimated_weekly_budget_max=Decimal(str(payload.estimated_weekly_budget_max))
            if payload.estimated_weekly_budget_max is not None
            else None,
            timeline_expectation=clean_timeline,
            pain_points=clean_pain,
            internal_qualification_notes=clean_notes,
            updated_by_employee_id=emp_id,
        )
        db.add(need)
        db.flush()
        prev_ver = None
    else:
        need = existing
        prev_ver = need.version_number
        need.version_number = int(need.version_number) + 1
        need.primary_objective = clean_obj
        need.interested_service_codes_json = clean_svcs
        need.target_channels_json = clean_chans
        need.estimated_weekly_budget_min = (
            Decimal(str(payload.estimated_weekly_budget_min))
            if payload.estimated_weekly_budget_min is not None
            else None
        )
        need.estimated_weekly_budget_max = (
            Decimal(str(payload.estimated_weekly_budget_max))
            if payload.estimated_weekly_budget_max is not None
            else None
        )
        need.timeline_expectation = clean_timeline
        need.pain_points = clean_pain
        need.internal_qualification_notes = clean_notes
        need.updated_by_employee_id = emp_id
        db.flush()

    snapshot = {
        "version_number": need.version_number,
        "primary_objective": need.primary_objective,
        "interested_service_codes_json": need.interested_service_codes_json,
        "target_channels_json": need.target_channels_json,
        "estimated_weekly_budget_min": float(need.estimated_weekly_budget_min)
        if need.estimated_weekly_budget_min is not None
        else None,
        "estimated_weekly_budget_max": float(need.estimated_weekly_budget_max)
        if need.estimated_weekly_budget_max is not None
        else None,
        "timeline_expectation": need.timeline_expectation,
        "pain_points": need.pain_points,
        "internal_qualification_notes": need.internal_qualification_notes,
    }
    db.add(
        CustomerNeedHistory(
            customer_need_id=need.id,
            lead_id=lead.id,
            version_number=need.version_number,
            snapshot_payload=snapshot,
            change_summary=(strip_html_and_scripts(payload.change_summary) or f"Version {need.version_number} saved")[:255],
            updated_by_employee_id=emp_id,
        )
    )

    action_name = AUDIT_CUSTOMER_NEED_CREATED if is_create else AUDIT_CUSTOMER_NEED_UPDATED
    # STRICT PRIVACY: never place raw pain_points, internal_qualification_notes, or primary_objective free-text raw notes if sensitive
    AuditService.record_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role_code,
        action=action_name,
        entity_type="CustomerNeed",
        entity_id=str(need.id),
        previous_value={"version_number": prev_ver} if prev_ver is not None else None,
        new_value={
            "lead_id": lead.id,
            "version_number": need.version_number,
            "interested_service_codes_json": clean_svcs,
            "target_channels_json": clean_chans,
            "changed_pii_or_freetext_fields": [
                f
                for f, present in (
                    ("pain_points", bool(clean_pain)),
                    ("internal_qualification_notes", bool(clean_notes)),
                )
                if present
            ],
        },
        is_admin_override=(override_reason is not None),
        override_reason=override_reason,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    _record_admin_override_if_needed(
        db,
        current_user=current_user,
        override_reason=override_reason,
        entity_type="CustomerNeed",
        entity_id=need.id,
        override_action=action_name,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    db.refresh(need)
    return _serialize_customer_need(need)


def list_lead_customer_need_histories_scoped(db: Session, lead_id: int, current_user: User) -> list[dict[str, Any]]:
    assert_owned_database(db)
    lead, _ = _load_and_authorize_lead(db, lead_id, current_user, for_write=False)
    rows = db.scalars(
        select(CustomerNeedHistory)
        .where(CustomerNeedHistory.lead_id == lead.id)
        .order_by(CustomerNeedHistory.version_number.asc())
    ).all()
    return [
        {
            "id": h.id,
            "customer_need_id": h.customer_need_id,
            "lead_id": h.lead_id,
            "version_number": h.version_number,
            "snapshot_payload": h.snapshot_payload,
            "change_summary": h.change_summary,
            "updated_by_employee_id": h.updated_by_employee_id,
            "created_at": h.created_at.isoformat() if h.created_at else None,
        }
        for h in rows
    ]


# 5. Interactions (B9)


def _serialize_interaction(item: Interaction) -> dict[str, Any]:
    return {
        "id": item.id,
        "lead_id": item.lead_id,
        "account_id": item.account_id,
        "contact_id": item.contact_id,
        "actor_user_id": item.actor_user_id,
        "employee_id": item.employee_id,
        "interaction_channel": item.interaction_channel,
        "summary": item.summary,
        "internal_notes": item.internal_notes,
        "interacted_at": item.interacted_at.isoformat() if item.interacted_at else None,
        "created_at": item.created_at.isoformat() if item.created_at else None,
    }


def list_lead_interactions_scoped(db: Session, lead_id: int, current_user: User) -> list[dict[str, Any]]:
    assert_owned_database(db)
    lead, _ = _load_and_authorize_lead(db, lead_id, current_user, for_write=False)
    rows = db.scalars(
        select(Interaction).where(Interaction.lead_id == lead.id).order_by(Interaction.interacted_at.desc(), Interaction.id.desc())
    ).all()
    return [_serialize_interaction(r) for r in rows]


def create_lead_interaction_scoped(
    db: Session,
    lead_id: int,
    payload: InteractionCreateRequest,
    *,
    current_user: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    lead, override_reason = _load_and_authorize_lead(
        db,
        lead_id,
        current_user,
        for_write=True,
        is_admin_override=payload.is_admin_override,
        override_reason=payload.override_reason,
    )
    contact_id = payload.contact_id or lead.primary_contact_id
    if payload.contact_id is not None:
        valid_c = db.scalar(select(Contact.id).where(Contact.id == payload.contact_id, Contact.account_id == lead.account_id))
        if valid_c is None:
            raise HTTPException(status_code=422, detail="contact_id không thuộc CRM Account của Lead.")

    emp = _get_current_employee(db, current_user)
    inter = Interaction(
        lead_id=lead.id,
        account_id=lead.account_id,
        contact_id=contact_id,
        actor_user_id=current_user.id,
        employee_id=emp.id if emp else None,
        interaction_channel=payload.interaction_channel,
        summary=strip_html_and_scripts(payload.summary) or payload.summary.strip(),
        internal_notes=strip_html_and_scripts(payload.internal_notes),
        interacted_at=payload.interacted_at or utc_now(),
    )
    db.add(inter)
    db.flush()

    AuditService.record_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role_code,
        action=AUDIT_INTERACTION_CREATED,
        entity_type="Interaction",
        entity_id=str(inter.id),
        new_value={
            "lead_id": lead.id,
            "account_id": lead.account_id,
            "interaction_channel": inter.interaction_channel,
            "changed_pii_or_freetext_fields": ["summary"] + (["internal_notes"] if inter.internal_notes else []),
        },
        is_admin_override=(override_reason is not None),
        override_reason=override_reason,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    _record_admin_override_if_needed(
        db,
        current_user=current_user,
        override_reason=override_reason,
        entity_type="Interaction",
        entity_id=inter.id,
        override_action=AUDIT_INTERACTION_CREATED,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    db.refresh(inter)
    return _serialize_interaction(inter)


def update_interaction_scoped(
    db: Session,
    interaction_id: int,
    payload: InteractionUpdateRequest,
    *,
    current_user: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    inter = db.scalar(select(Interaction).where(Interaction.id == interaction_id))
    if inter is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy bản ghi tương tác.")
    _, override_reason = _load_and_authorize_lead(
        db,
        inter.lead_id,
        current_user,
        for_write=True,
        is_admin_override=payload.is_admin_override,
        override_reason=payload.override_reason,
    )

    prev_vals: dict[str, Any] = {}
    new_vals: dict[str, Any] = {}
    changed_text: list[str] = []
    if payload.interaction_channel is not None and payload.interaction_channel != inter.interaction_channel:
        prev_vals["interaction_channel"] = inter.interaction_channel
        inter.interaction_channel = payload.interaction_channel
        new_vals["interaction_channel"] = payload.interaction_channel
    if payload.summary is not None:
        inter.summary = strip_html_and_scripts(payload.summary) or payload.summary.strip()
        changed_text.append("summary")
    if payload.internal_notes is not None:
        inter.internal_notes = strip_html_and_scripts(payload.internal_notes)
        changed_text.append("internal_notes")
    if changed_text:
        new_vals["changed_pii_or_freetext_fields"] = sorted(changed_text)

    AuditService.record_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role_code,
        action=AUDIT_INTERACTION_UPDATED,
        entity_type="Interaction",
        entity_id=str(inter.id),
        previous_value=prev_vals or None,
        new_value=new_vals or {"outcome": "NO_OP"},
        is_admin_override=(override_reason is not None),
        override_reason=override_reason,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    _record_admin_override_if_needed(
        db,
        current_user=current_user,
        override_reason=override_reason,
        entity_type="Interaction",
        entity_id=inter.id,
        override_action=AUDIT_INTERACTION_UPDATED,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    db.refresh(inter)
    return _serialize_interaction(inter)


# 6. Follow-Ups (B10)


def _serialize_follow_up(fu: FollowUp, now: Optional[datetime] = None) -> dict[str, Any]:
    ref_now = ensure_utc(now or utc_now())
    due_utc = ensure_utc(fu.due_at)
    is_overdue = bool(fu.status == "PENDING" and due_utc is not None and due_utc < ref_now)
    return {
        "id": fu.id,
        "lead_id": fu.lead_id,
        "assigned_employee_id": fu.assigned_employee_id,
        "created_by_user_id": fu.created_by_user_id,
        "task_title": fu.task_title,
        "task_notes": fu.task_notes,
        "priority": fu.priority,
        "status": fu.status,
        "due_at": fu.due_at.isoformat() if fu.due_at else None,
        "completed_at": fu.completed_at.isoformat() if fu.completed_at else None,
        "is_overdue": is_overdue,
        "created_at": fu.created_at.isoformat() if fu.created_at else None,
    }


def list_follow_ups_scoped(
    db: Session,
    current_user: User,
    *,
    lead_id: Optional[int] = None,
    assigned_employee_id: Optional[int] = None,
    status_filter: Optional[str] = None,
    overdue_only: bool = False,
) -> list[dict[str, Any]]:
    assert_owned_database(db)
    user_perms = _require_crm_read_permissions(
        db,
        current_user,
        required_any=("crm:lead:read_all", "crm:lead:read_owned"),
        denied_detail="Không có quyền xem danh sách Follow-up CRM.",
    )
    stmt = select(FollowUp).options(selectinload(FollowUp.lead)).order_by(FollowUp.due_at.asc(), FollowUp.id.asc())
    if lead_id is not None:
        stmt = stmt.where(FollowUp.lead_id == lead_id)
    if assigned_employee_id is not None:
        stmt = stmt.where(FollowUp.assigned_employee_id == assigned_employee_id)
    if status_filter:
        stmt = stmt.where(FollowUp.status == status_filter.strip().upper())

    rows = db.scalars(stmt).all()
    if "crm:lead:read_all" in user_perms:
        if _should_apply_department_scope(db, current_user, user_perms):
            team_ids = _get_manager_team_employee_ids(db, current_user)
            if team_ids is not None:
                rows = [f for f in rows if f.assigned_employee_id in team_ids]
    else:
        emp = _get_current_employee(db, current_user)
        if emp is None:
            return []
        rows = [
            f
            for f in rows
            if f.assigned_employee_id == emp.id or (f.lead is not None and f.lead.lead_owner_employee_id == emp.id)
        ]

    now = utc_now()
    serialized = [_serialize_follow_up(f, now=now) for f in rows]
    if overdue_only:
        serialized = [s for s in serialized if s["is_overdue"]]
    return serialized


def create_follow_up_scoped(
    db: Session,
    payload: FollowUpCreateRequest,
    *,
    current_user: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    lead, override_reason = _load_and_authorize_lead(
        db,
        payload.lead_id,
        current_user,
        for_write=True,
        is_admin_override=payload.is_admin_override,
        override_reason=payload.override_reason,
    )
    user_perms = get_user_permission_codes(db, current_user)
    is_override = override_reason is not None
    emp = _get_current_employee(db, current_user)

    target_emp_id = payload.assigned_employee_id or lead.lead_owner_employee_id or (emp.id if emp else None)
    if target_emp_id is None:
        raise HTTPException(status_code=422, detail="Cần chỉ định assigned_employee_id cho Follow-up.")
    if not is_override:
        if "crm:activity:manage_all" in user_perms:
            if _should_apply_department_scope(db, current_user, user_perms):
                _assert_sales_manager_owner_in_scope(db, current_user, target_emp_id)
        else:
            if emp is None or target_emp_id != emp.id:
                raise HTTPException(status_code=403, detail="Chỉ được tạo Follow-up gán cho chính mình.")

    if db.scalar(select(Employee.id).where(Employee.id == target_emp_id, Employee.is_active.is_(True))) is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy nhân viên được gán Follow-up.")

    fu = FollowUp(
        lead_id=lead.id,
        assigned_employee_id=target_emp_id,
        created_by_user_id=current_user.id,
        task_title=strip_html_and_scripts(payload.task_title) or payload.task_title.strip(),
        task_notes=strip_html_and_scripts(payload.task_notes),
        priority=payload.priority,
        status="PENDING",
        due_at=ensure_utc(payload.due_at),
    )
    db.add(fu)
    db.flush()

    AuditService.record_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role_code,
        action=AUDIT_FOLLOW_UP_CREATED,
        entity_type="FollowUp",
        entity_id=str(fu.id),
        new_value={
            "lead_id": lead.id,
            "priority": fu.priority,
            "status": fu.status,
            "due_at": fu.due_at.isoformat() if fu.due_at else None,
            "changed_pii_or_freetext_fields": ["task_title"] + (["task_notes"] if fu.task_notes else []),
        },
        is_admin_override=(override_reason is not None),
        override_reason=override_reason,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    _record_admin_override_if_needed(
        db,
        current_user=current_user,
        override_reason=override_reason,
        entity_type="FollowUp",
        entity_id=fu.id,
        override_action=AUDIT_FOLLOW_UP_CREATED,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    db.refresh(fu)
    return _serialize_follow_up(fu)


def _load_and_authorize_follow_up(
    db: Session,
    follow_up_id: int,
    current_user: User,
    *,
    is_admin_override: bool,
    override_reason: Optional[str],
) -> tuple[FollowUp, Optional[str]]:
    assert_owned_database(db)
    fu = db.scalar(select(FollowUp).where(FollowUp.id == follow_up_id))
    if fu is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy Follow-up.")
    _, scrubbed_reason = _load_and_authorize_lead(
        db,
        fu.lead_id,
        current_user,
        for_write=True,
        is_admin_override=is_admin_override,
        override_reason=override_reason,
    )
    return fu, scrubbed_reason


def update_follow_up_scoped(
    db: Session,
    follow_up_id: int,
    payload: FollowUpUpdateRequest,
    *,
    current_user: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    fu, override_reason = _load_and_authorize_follow_up(
        db,
        follow_up_id,
        current_user,
        is_admin_override=payload.is_admin_override,
        override_reason=payload.override_reason,
    )
    if fu.status != "PENDING":
        raise HTTPException(status_code=409, detail=f"Không thể chỉnh sửa Follow-up đã ở trạng thái '{fu.status}'.")

    prev_vals: dict[str, Any] = {}
    new_vals: dict[str, Any] = {}
    changed_text: list[str] = []
    if payload.priority is not None and payload.priority != fu.priority:
        prev_vals["priority"] = fu.priority
        fu.priority = payload.priority
        new_vals["priority"] = payload.priority
    if payload.due_at is not None:
        prev_vals["due_at"] = fu.due_at.isoformat() if fu.due_at else None
        fu.due_at = ensure_utc(payload.due_at)
        new_vals["due_at"] = fu.due_at.isoformat()
    if payload.task_title is not None:
        fu.task_title = strip_html_and_scripts(payload.task_title) or payload.task_title.strip()
        changed_text.append("task_title")
    if payload.task_notes is not None:
        fu.task_notes = strip_html_and_scripts(payload.task_notes)
        changed_text.append("task_notes")
    if changed_text:
        new_vals["changed_pii_or_freetext_fields"] = sorted(changed_text)

    AuditService.record_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role_code,
        action=AUDIT_FOLLOW_UP_UPDATED,
        entity_type="FollowUp",
        entity_id=str(fu.id),
        previous_value=prev_vals or None,
        new_value=new_vals or {"outcome": "NO_OP"},
        is_admin_override=(override_reason is not None),
        override_reason=override_reason,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    _record_admin_override_if_needed(
        db,
        current_user=current_user,
        override_reason=override_reason,
        entity_type="FollowUp",
        entity_id=fu.id,
        override_action=AUDIT_FOLLOW_UP_UPDATED,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    db.refresh(fu)
    return _serialize_follow_up(fu)


def transition_follow_up_status_scoped(
    db: Session,
    follow_up_id: int,
    *,
    target_status: str,
    current_user: User,
    is_admin_override: bool = False,
    override_reason: Optional[str] = None,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    fu, scrubbed_reason = _load_and_authorize_follow_up(
        db,
        follow_up_id,
        current_user,
        is_admin_override=is_admin_override,
        override_reason=override_reason,
    )
    if fu.status != "PENDING":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Follow-up hiện đã ở trạng thái '{fu.status}', không thể chuyển sang '{target_status}'.",
        )

    prev_status = fu.status
    fu.status = target_status
    if target_status == "COMPLETED":
        fu.completed_at = utc_now()
        action = AUDIT_FOLLOW_UP_COMPLETED
    else:
        action = AUDIT_FOLLOW_UP_CANCELLED

    AuditService.record_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role_code,
        action=action,
        entity_type="FollowUp",
        entity_id=str(fu.id),
        previous_value={"status": prev_status},
        new_value={
            "status": fu.status,
            "completed_at": fu.completed_at.isoformat() if fu.completed_at else None,
        },
        is_admin_override=(scrubbed_reason is not None),
        override_reason=scrubbed_reason,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    _record_admin_override_if_needed(
        db,
        current_user=current_user,
        override_reason=scrubbed_reason,
        entity_type="FollowUp",
        entity_id=fu.id,
        override_action=action,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    db.refresh(fu)
    return _serialize_follow_up(fu)


# 7. Appointments (B11)


def _serialize_appointment(ap: Appointment) -> dict[str, Any]:
    return {
        "id": ap.id,
        "lead_id": ap.lead_id,
        "account_id": ap.account_id,
        "contact_id": ap.contact_id,
        "host_employee_id": ap.host_employee_id,
        "scheduled_start_at": ap.scheduled_start_at.isoformat() if ap.scheduled_start_at else None,
        "scheduled_end_at": ap.scheduled_end_at.isoformat() if ap.scheduled_end_at else None,
        "meeting_format": ap.meeting_format,
        "meeting_link_or_location": ap.meeting_link_or_location,
        "status": ap.status,
        "agenda_notes": ap.agenda_notes,
        "internal_notes": ap.internal_notes,
        "created_at": ap.created_at.isoformat() if ap.created_at else None,
    }


def list_appointments_scoped(
    db: Session,
    current_user: User,
    *,
    lead_id: Optional[int] = None,
    host_employee_id: Optional[int] = None,
    status_filter: Optional[str] = None,
    start_from: Optional[datetime] = None,
    start_to: Optional[datetime] = None,
) -> list[dict[str, Any]]:
    assert_owned_database(db)
    user_perms = _require_crm_read_permissions(
        db,
        current_user,
        required_any=("crm:lead:read_all", "crm:lead:read_owned"),
        denied_detail="Không có quyền xem danh sách lịch hẹn CRM.",
    )
    stmt = (
        select(Appointment)
        .options(selectinload(Appointment.lead))
        .order_by(Appointment.scheduled_start_at.asc(), Appointment.id.asc())
    )
    if lead_id is not None:
        stmt = stmt.where(Appointment.lead_id == lead_id)
    if host_employee_id is not None:
        stmt = stmt.where(Appointment.host_employee_id == host_employee_id)
    if status_filter:
        stmt = stmt.where(Appointment.status == status_filter.strip().upper())
    if start_from is not None:
        stmt = stmt.where(Appointment.scheduled_start_at >= ensure_utc(start_from))
    if start_to is not None:
        stmt = stmt.where(Appointment.scheduled_start_at <= ensure_utc(start_to))

    rows = db.scalars(stmt).all()
    if "crm:lead:read_all" in user_perms:
        if _should_apply_department_scope(db, current_user, user_perms):
            team_ids = _get_manager_team_employee_ids(db, current_user)
            if team_ids is not None:
                rows = [
                    a
                    for a in rows
                    if (a.host_employee_id in team_ids)
                    or (a.lead is not None and a.lead.lead_owner_employee_id in team_ids)
                ]
    else:
        emp = _get_current_employee(db, current_user)
        if emp is None:
            return []
        rows = [
            a
            for a in rows
            if a.host_employee_id == emp.id or (a.lead is not None and a.lead.lead_owner_employee_id == emp.id)
        ]
    return [_serialize_appointment(a) for a in rows]


def create_appointment_scoped(
    db: Session,
    payload: AppointmentCreateRequest,
    *,
    current_user: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    start_utc = ensure_utc(payload.scheduled_start_at)
    end_utc = ensure_utc(payload.scheduled_end_at)
    if end_utc <= start_utc:
        raise HTTPException(
            status_code=422,
            detail="Thời gian kết thúc (scheduled_end_at) phải lớn hơn thời gian bắt đầu (scheduled_start_at).",
        )

    lead, override_reason = _load_and_authorize_lead(
        db,
        payload.lead_id,
        current_user,
        for_write=True,
        is_admin_override=payload.is_admin_override,
        override_reason=payload.override_reason,
    )
    user_perms = get_user_permission_codes(db, current_user)
    is_override = override_reason is not None
    emp = _get_current_employee(db, current_user)
    host_emp_id = payload.host_employee_id or lead.lead_owner_employee_id or (emp.id if emp else None)

    if not is_override and host_emp_id is not None:
        if "crm:activity:manage_all" in user_perms:
            if _should_apply_department_scope(db, current_user, user_perms):
                _assert_sales_manager_owner_in_scope(db, current_user, host_emp_id)
        else:
            if emp is None or host_emp_id != emp.id:
                raise HTTPException(status_code=403, detail="Chỉ được tạo lịch hẹn do mình chủ trì.")

    contact_id = payload.contact_id or lead.primary_contact_id
    if payload.contact_id is not None:
        valid_c = db.scalar(select(Contact.id).where(Contact.id == payload.contact_id, Contact.account_id == lead.account_id))
        if valid_c is None:
            raise HTTPException(status_code=422, detail="contact_id không thuộc CRM Account của Lead.")

    appt = Appointment(
        lead_id=lead.id,
        account_id=lead.account_id,
        contact_id=contact_id,
        host_employee_id=host_emp_id,
        scheduled_start_at=start_utc,
        scheduled_end_at=end_utc,
        meeting_format=payload.meeting_format,
        meeting_link_or_location=strip_html_and_scripts(payload.meeting_link_or_location),
        status="SCHEDULED",
        agenda_notes=strip_html_and_scripts(payload.agenda_notes),
        internal_notes=strip_html_and_scripts(payload.internal_notes),
    )
    db.add(appt)
    db.flush()

    AuditService.record_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role_code,
        action=AUDIT_APPOINTMENT_CREATED,
        entity_type="Appointment",
        entity_id=str(appt.id),
        new_value={
            "lead_id": lead.id,
            "account_id": lead.account_id,
            "meeting_format": appt.meeting_format,
            "status": appt.status,
            "scheduled_start_at": appt.scheduled_start_at.isoformat(),
            "scheduled_end_at": appt.scheduled_end_at.isoformat() if appt.scheduled_end_at else None,
            "changed_pii_or_freetext_fields": [
                f
                for f, v in (
                    ("agenda_notes", appt.agenda_notes),
                    ("internal_notes", appt.internal_notes),
                    ("meeting_link_or_location", appt.meeting_link_or_location),
                )
                if v
            ],
        },
        is_admin_override=(override_reason is not None),
        override_reason=override_reason,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    _record_admin_override_if_needed(
        db,
        current_user=current_user,
        override_reason=override_reason,
        entity_type="Appointment",
        entity_id=appt.id,
        override_action=AUDIT_APPOINTMENT_CREATED,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    db.refresh(appt)
    return _serialize_appointment(appt)


def update_appointment_scoped(
    db: Session,
    appointment_id: int,
    payload: AppointmentUpdateRequest,
    *,
    current_user: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    appt = db.scalar(select(Appointment).where(Appointment.id == appointment_id))
    if appt is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy lịch hẹn.")
    _, override_reason = _load_and_authorize_lead(
        db,
        appt.lead_id,
        current_user,
        for_write=True,
        is_admin_override=payload.is_admin_override,
        override_reason=payload.override_reason,
    )

    if appt.status in {"CANCELLED", "COMPLETED"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Không thể chỉnh sửa lịch hẹn đã ở trạng thái kết thúc '{appt.status}'.",
        )

    new_start = ensure_utc(payload.scheduled_start_at) if payload.scheduled_start_at is not None else ensure_utc(appt.scheduled_start_at)
    new_end = ensure_utc(payload.scheduled_end_at) if payload.scheduled_end_at is not None else ensure_utc(appt.scheduled_end_at)
    if new_start is not None and new_end is not None and new_end <= new_start:
        raise HTTPException(
            status_code=422,
            detail="Thời gian kết thúc (scheduled_end_at) phải lớn hơn thời gian bắt đầu (scheduled_start_at).",
        )

    prev_vals: dict[str, Any] = {}
    new_vals: dict[str, Any] = {}
    changed_text: list[str] = []

    if payload.scheduled_start_at is not None:
        prev_vals["scheduled_start_at"] = appt.scheduled_start_at.isoformat() if appt.scheduled_start_at else None
        appt.scheduled_start_at = new_start
        new_vals["scheduled_start_at"] = new_start.isoformat()
    if payload.scheduled_end_at is not None:
        prev_vals["scheduled_end_at"] = appt.scheduled_end_at.isoformat() if appt.scheduled_end_at else None
        appt.scheduled_end_at = new_end
        new_vals["scheduled_end_at"] = new_end.isoformat()
    if payload.meeting_format is not None and payload.meeting_format != appt.meeting_format:
        prev_vals["meeting_format"] = appt.meeting_format
        appt.meeting_format = payload.meeting_format
        new_vals["meeting_format"] = payload.meeting_format
    if payload.status is not None and payload.status != appt.status:
        prev_vals["status"] = appt.status
        appt.status = payload.status
        new_vals["status"] = payload.status
    if payload.meeting_link_or_location is not None:
        appt.meeting_link_or_location = strip_html_and_scripts(payload.meeting_link_or_location)
        changed_text.append("meeting_link_or_location")
    if payload.agenda_notes is not None:
        appt.agenda_notes = strip_html_and_scripts(payload.agenda_notes)
        changed_text.append("agenda_notes")
    if payload.internal_notes is not None:
        appt.internal_notes = strip_html_and_scripts(payload.internal_notes)
        changed_text.append("internal_notes")

    if changed_text:
        new_vals["changed_pii_or_freetext_fields"] = sorted(changed_text)

    action_name = AUDIT_APPOINTMENT_CANCELLED if appt.status == "CANCELLED" else AUDIT_APPOINTMENT_UPDATED
    AuditService.record_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role_code,
        action=action_name,
        entity_type="Appointment",
        entity_id=str(appt.id),
        previous_value=prev_vals or None,
        new_value=new_vals or {"outcome": "NO_OP"},
        is_admin_override=(override_reason is not None),
        override_reason=override_reason,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    _record_admin_override_if_needed(
        db,
        current_user=current_user,
        override_reason=override_reason,
        entity_type="Appointment",
        entity_id=appt.id,
        override_action=action_name,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    db.refresh(appt)
    return _serialize_appointment(appt)


def cancel_appointment_scoped(
    db: Session,
    appointment_id: int,
    *,
    current_user: User,
    is_admin_override: bool = False,
    override_reason: Optional[str] = None,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    return update_appointment_scoped(
        db,
        appointment_id,
        AppointmentUpdateRequest(
            status="CANCELLED",
            is_admin_override=is_admin_override,
            override_reason=override_reason,
        ),
        current_user=current_user,
        ip_address=ip_address,
        user_agent=user_agent,
    )
