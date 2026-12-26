"""Public Service Detail & Contact Inquiry Service.

Strict Product & Privacy Boundaries:
- `GET /api/v1/public/services/{service_code}` exposes ONLY active public service fields
 (never internal DB IDs, internal cost, or private configuration).
- `POST /api/v1/public/contact-inquiries` is strictly separate from `consultation_requests`:
 requires zero service selection, creates zero fake consultation requests or leads,
 never auto-assigns staff, and returns zero internal DB IDs.
- Enforces honeypot, privacy consent, HTML/script sanitization, IP rate limiting,
 60s / idempotency_key SHA-256 deduplication, and zero-PII audit logging.
- Internal Contact Inquiry inbox is restricted strictly to `crm:lead:read_all` (ADMIN &
 SALES_MANAGER); `SALES_STAFF` and `MARKETING_ANALYST` are denied with HTTP 403.
"""

from __future__ import annotations

from app.core.db_ownership import assert_owned_database

from datetime import datetime
import hashlib
import re
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import ensure_utc, get_user_permission_codes, utc_now
from app.models.crm import (
    CANONICAL_CONTACT_INQUIRY_STATUSES,
    ContactInquiry,
    ServiceCatalog,
    User,
)
from app.schemas.crm_workflow import ContactInquiryUpdateRequest, PublicContactInquiryCreate
from app.services.audit_service import (
    AUDIT_ADMIN_OVERRIDE,
    AUDIT_CONTACT_INQUIRY_RECEIVED,
    AUDIT_CONTACT_INQUIRY_UPDATED,
    AuditService,
)
from app.services.crm_query_service import (
    _apply_allowlisted_sort,
    _paginate_query,
    _paginated_envelope,
    _validate_datetime_range,
)
from app.services.crm_service import (
    _authorize_crm_write_permissions,
    _format_iso_utc,
    ensure_static_catalog_only,
)
from app.services.crm_workflow_service import (
    PUBLIC_INTAKE_IDEMPOTENCY_WINDOW_SECONDS,
    _enforce_public_ip_rate_limit,
    _hash_ip,
    _next_code,
    claim_public_intake_idempotency,
    normalize_email,
    normalize_phone,
    strip_html_and_scripts,
)

_VALID_SERVICE_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{2,50}$")


def get_public_service_detail(db: Session, service_code: str) -> dict[str, Any]:
    """Return strictly public metadata for a single active Marketing Service."""
    assert_owned_database(db)
    ensure_static_catalog_only(db)
    cleaned = (service_code or "").strip()
    if not _VALID_SERVICE_CODE_RE.match(cleaned):
        raise HTTPException(status_code=422, detail="Mã dịch vụ (service_code) không hợp lệ.")

    srv = db.scalar(
        select(ServiceCatalog).where(
            ServiceCatalog.code == cleaned.upper(),
            ServiceCatalog.is_active.is_(True),
        )
    )
    if srv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy dịch vụ công khai với mã '{cleaned.upper()}'.",
        )

    return {
        "success": True,
        "data": {
            "code": srv.code,
            "name": srv.name,
            "category": srv.category,
            "description": srv.description,
            "has_empirical_ml_dataset": bool(srv.has_empirical_ml_dataset),
            "display_order": int(srv.display_order),
        },
    }


def _serialize_contact_inquiry_internal(inq: ContactInquiry) -> dict[str, Any]:
    return {
        "id": inq.id,
        "inquiry_code": inq.inquiry_code,
        "full_name": inq.full_name,
        "email": inq.email,
        "phone": inq.phone,
        "company_name": inq.company_name,
        "subject": inq.subject,
        "message": inq.message,
        "source_code": inq.source_code,
        "status": inq.status,
        "internal_notes": inq.internal_notes,
        "privacy_consent_accepted": bool(inq.privacy_consent_accepted),
        "privacy_consent_at": _format_iso_utc(inq.privacy_consent_at),
        "created_at": _format_iso_utc(inq.created_at),
        "updated_at": _format_iso_utc(inq.updated_at),
    }


def submit_public_contact_inquiry(
    db: Session,
    payload: PublicContactInquiryCreate,
    *,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    """Accept an unauthenticated general Contact Inquiry without requiring service selection."""
    assert_owned_database(db)
    # 1. Honeypot anti-bot check (silent fast rejection, zero DB mutation)
    if payload.website_url_honeypot and payload.website_url_honeypot.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Yêu cầu gửi lên không hợp lệ.")

    # 2. Mandatory privacy consent
    if payload.privacy_consent_accepted is not True:
        raise HTTPException(
            status_code=422,
            detail="Quý khách cần đồng ý chính sách bảo mật thông tin trước khi gửi liên hệ.",
        )

    # 3. Multi-worker PostgreSQL IP rate limiting (independent TX, fail-closed)
    _enforce_public_ip_rate_limit(db, ip_address)

    # 4. Sanitize and validate all fields
    clean_name = strip_html_and_scripts(payload.full_name) or ""
    clean_subject = strip_html_and_scripts(payload.subject) or ""
    clean_message = strip_html_and_scripts(payload.message) or ""
    clean_company = strip_html_and_scripts(payload.company_name)

    if len(clean_name) < 2:
        raise HTTPException(status_code=422, detail="Họ tên sau khi làm sạch phải có ít nhất 2 ký tự.")
    if len(clean_subject) < 3:
        raise HTTPException(status_code=422, detail="Tiêu đề liên hệ sau khi làm sạch phải có ít nhất 3 ký tự.")
    if len(clean_message) < 5:
        raise HTTPException(status_code=422, detail="Nội dung liên hệ sau khi làm sạch phải có ít nhất 5 ký tự.")

    norm_email = normalize_email(payload.email)
    if not norm_email:
        raise HTTPException(status_code=422, detail="Email là trường bắt buộc.")
    norm_phone = normalize_phone(payload.phone)

    # 5. Atomic multi-worker idempotency claim (PostgreSQL advisory lock + UNIQUE scope/hash)
    now = utc_now()
    auto_fp_raw = f"{norm_email}|{clean_subject.lower()}|{clean_message.lower()}"
    if payload.idempotency_key and payload.idempotency_key.strip():
        legacy_fp = hashlib.sha256(f"inq-key:{payload.idempotency_key.strip()}".encode("utf-8")).hexdigest()
    else:
        legacy_fp = hashlib.sha256(f"inq-auto:{auto_fp_raw}".encode("utf-8")).hexdigest()

    idem_claim = claim_public_intake_idempotency(
        db,
        scope="contact_inquiry",
        explicit_key=payload.idempotency_key,
        auto_fingerprint_raw=auto_fp_raw,
        legacy_model=ContactInquiry,
        legacy_fingerprint=legacy_fp,
        now=now,
        window_seconds=PUBLIC_INTAKE_IDEMPOTENCY_WINDOW_SECONDS,
        conflict_detail_explicit="Yêu cầu liên hệ trùng lặp đã được tiếp nhận trước đó.",
        conflict_detail_auto="Yêu cầu liên hệ giống hệt vừa được gửi trong vòng 60 giây. Vui lòng không gửi trùng lặp.",
    )
    fingerprint = idem_claim.dedup_key_hash

    inq_code = _next_code(db, ContactInquiry, ContactInquiry.inquiry_code, "INQ", start=1001)
    inq = ContactInquiry(
        inquiry_code=inq_code,
        full_name=clean_name,
        email=norm_email,
        normalized_email=norm_email,
        phone=payload.phone.strip() if payload.phone else None,
        normalized_phone=norm_phone,
        company_name=clean_company,
        subject=clean_subject,
        message=clean_message,
        source_code="WEBSITE",
        status="NEW",
        privacy_consent_accepted=True,
        privacy_consent_at=now,
        client_ip_hash=_hash_ip(ip_address),
        idempotency_fingerprint=fingerprint,
    )
    db.add(inq)
    db.flush()
    idem_claim.status = "COMPLETED"
    idem_claim.resource_code = inq_code

    # Privacy-safe Audit Log (ZERO raw PII, ZERO raw message, ZERO raw IP)
    AuditService.record_event(
        db,
        actor_user_id=None,
        actor_role="PUBLIC",
        action=AUDIT_CONTACT_INQUIRY_RECEIVED,
        entity_type="ContactInquiry",
        entity_id=inq_code,
        new_value={
            "inquiry_code": inq_code,
            "source_code": "WEBSITE",
            "status": "NEW",
            "privacy_consent_accepted": True,
        },
        ip_address=None,
        user_agent=user_agent,
    )
    db.commit()

    # Strictly public receipt (ZERO internal DB IDs or sensitive data)
    return {
        "success": True,
        "data": {
            "inquiry_code": inq_code,
            "status": "NEW",
            "source_code": "WEBSITE",
            "received_at": now.isoformat(),
            "message": "Thông tin liên hệ của quý khách đã được tiếp nhận. Đội ngũ MIP sẽ phản hồi trong thời gian sớm nhất.",
        },
    }


def list_contact_inquiries_paginated(
    db: Session,
    current_user: User,
    *,
    status_filter: Optional[str] = None,
    search: Optional[str] = None,
    created_from: Optional[datetime] = None,
    created_to: Optional[datetime] = None,
    page: int = 1,
    page_size: int = 20,
    sort_by: Optional[str] = None,
    sort_order: str = "desc",
) -> dict[str, Any]:
    """Internal inbox for general Contact Inquiries (restricted strictly to `crm:lead:read_all`)."""
    assert_owned_database(db)
    user_perms = get_user_permission_codes(db, current_user)
    if "crm:lead:read_all" not in user_perms:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chỉ quản trị viên hoặc Sales Manager (crm:lead:read_all) mới có quyền xem hộp thư Contact Inquiries.",
        )

    from_u, to_u = _validate_datetime_range(created_from, created_to, "created_from/created_to")
    stmt = select(ContactInquiry)

    if status_filter:
        norm_st = status_filter.strip().upper()
        if norm_st not in CANONICAL_CONTACT_INQUIRY_STATUSES:
            raise HTTPException(status_code=422, detail=f"Trạng thái Contact Inquiry không hợp lệ: {status_filter}")
        stmt = stmt.where(ContactInquiry.status == norm_st)
    if from_u is not None:
        stmt = stmt.where(ContactInquiry.created_at >= from_u)
    if to_u is not None:
        stmt = stmt.where(ContactInquiry.created_at <= to_u)
    if search and search.strip():
        pat = f"%{search.strip().lower()}%"
        stmt = stmt.where(
            func.lower(ContactInquiry.inquiry_code).like(pat)
            | func.lower(ContactInquiry.full_name).like(pat)
            | func.lower(ContactInquiry.subject).like(pat)
            | func.lower(func.coalesce(ContactInquiry.company_name, "")).like(pat)
        )

    allowlist = {
        "id": ContactInquiry.id,
        "created_at": ContactInquiry.created_at,
        "status": ContactInquiry.status,
        "inquiry_code": ContactInquiry.inquiry_code,
    }
    stmt = _apply_allowlisted_sort(
        stmt,
        sort_by=sort_by,
        sort_order=sort_order,
        allowlist=allowlist,
        pk_col=ContactInquiry.id,
        default_key="created_at",
    )
    rows, pagination = _paginate_query(db, stmt, page=page, page_size=page_size)
    return _paginated_envelope([_serialize_contact_inquiry_internal(r) for r in rows], pagination)


def get_contact_inquiry_detail(
    db: Session,
    inquiry_id: int,
    current_user: User,
) -> dict[str, Any]:
    assert_owned_database(db)
    user_perms = get_user_permission_codes(db, current_user)
    if "crm:lead:read_all" not in user_perms:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Không có quyền xem chi tiết Contact Inquiry.",
        )

    inq = db.scalar(select(ContactInquiry).where(ContactInquiry.id == inquiry_id))
    if inq is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Contact Inquiry.")
    return _serialize_contact_inquiry_internal(inq)


def update_contact_inquiry_scoped(
    db: Session,
    inquiry_id: int,
    payload: ContactInquiryUpdateRequest,
    *,
    current_user: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    """Triage status / internal notes on a Contact Inquiry (SALES_MANAGER or ADMIN Override)."""
    assert_owned_database(db)
    _user_perms, is_override, override_reason = _authorize_crm_write_permissions(
        db,
        current_user,
        standard_perms=("crm:lead:write_all",),
        is_admin_override=payload.is_admin_override,
        override_reason=payload.override_reason,
        denied_detail="Không có quyền cập nhật trạng thái Contact Inquiry.",
    )

    inq = db.scalar(select(ContactInquiry).where(ContactInquiry.id == inquiry_id))
    if inq is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Contact Inquiry.")

    prev_vals: dict[str, Any] = {}
    new_vals: dict[str, Any] = {}
    if payload.status is not None and payload.status != inq.status:
        prev_vals["status"] = inq.status
        inq.status = payload.status
        new_vals["status"] = inq.status
    if payload.internal_notes is not None:
        clean_notes = strip_html_and_scripts(payload.internal_notes)
        if clean_notes != inq.internal_notes:
            inq.internal_notes = clean_notes
            new_vals["changed_pii_or_freetext_fields"] = ["internal_notes"]

    AuditService.record_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role_code,
        action=AUDIT_CONTACT_INQUIRY_UPDATED,
        entity_type="ContactInquiry",
        entity_id=str(inq.id),
        previous_value=prev_vals or None,
        new_value=new_vals or {"outcome": "NO_OP"},
        is_admin_override=is_override,
        override_reason=override_reason,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    if is_override:
        AuditService.record_event(
            db,
            actor_user_id=current_user.id,
            actor_role=current_user.role_code,
            action=AUDIT_ADMIN_OVERRIDE,
            entity_type="ContactInquiry",
            entity_id=str(inq.id),
            new_value={"override_action": AUDIT_CONTACT_INQUIRY_UPDATED},
            is_admin_override=True,
            override_reason=override_reason,
            ip_address=ip_address,
            user_agent=user_agent,
        )
    db.commit()
    db.refresh(inq)
    return _serialize_contact_inquiry_internal(inq)
