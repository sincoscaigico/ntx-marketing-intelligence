"""CRM service layer with 4-role RBAC, independent ownership, and team scoping."""

from __future__ import annotations

from app.core.db_ownership import assert_owned_database

from datetime import datetime, timezone
from decimal import Decimal
import re
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.security import (
    ensure_utc,
    get_app_environment,
    get_user_permission_codes,
    hash_password,
    utc_now,
)
from app.models.crm import (
    AccountAssignment,
    ConsultationRequest,
    ConsultationRequestService,
    Contact,
    CrmAccount,
    CustomerNeed,
    CustomerNeedHistory,
    Employee,
    Interaction,
    Lead,
    LeadAssignment,
    LeadSource,
    PipelineStage,
    Role,
    ServiceCatalog,
    StatusHistory,
    User,
)
from app.schemas.iam import (
    CrmAccountPatchRequest,
    CrmLeadPatchRequest,
    IndependentOwnerAssignRequest,
)
from app.services.audit_service import (
    AUDIT_ACCOUNT_ASSIGNED,
    AUDIT_ACCOUNT_UPDATED,
    AUDIT_ADMIN_OVERRIDE,
    AUDIT_LEAD_ASSIGNED,
    AUDIT_LEAD_UPDATED,
    AUDIT_USER_CREATED,
    AuditService,
)
from app.services.lead_scoring_service import compute_lead_intelligence
from scripts.seed_canonical_catalogs import seed_canonical_catalogs

_CACHED_DEFAULT_PW_HASH: Optional[str] = None


def _get_default_demo_pw_hash() -> str:
    global _CACHED_DEFAULT_PW_HASH
    if _CACHED_DEFAULT_PW_HASH is None:
        _CACHED_DEFAULT_PW_HASH = hash_password("Mip@2026")
    return _CACHED_DEFAULT_PW_HASH


def mask_email(email: Optional[str]) -> Optional[str]:
    if not email or "@" not in email:
        return None
    local, domain = email.split("@", 1)
    prefix = local[:1] if local else ""
    return f"{prefix}***@{domain}"


def mask_phone(phone: Optional[str]) -> Optional[str]:
    if not phone:
        return None
    digits = re.sub(r"\s+", "", phone)
    if len(digits) <= 4:
        return "***"
    return f"{digits[:3]}***{digits[-2:]}"


def mask_tax_id(tax_id: Optional[str]) -> Optional[str]:
    """Mask sensitive business Tax ID for restricted-permission CRM views."""
    if not tax_id:
        return None
    cleaned = re.sub(r"\s+", "", tax_id.strip())
    if not cleaned:
        return None
    if len(cleaned) <= 4:
        return "***"
    return f"{cleaned[:2]}***{cleaned[-3:]}"


def _format_iso_utc(dt: Optional[datetime]) -> Optional[str]:
    """Serialize datetimes consistently as timezone-aware UTC ISO-8601 strings."""
    if dt is None:
        return None
    normalized = ensure_utc(dt)
    return normalized.isoformat() if normalized is not None else None


def ensure_static_catalog_only(db: Session) -> None:
    """Idempotently ensure only static canonical catalogs exist (4 roles, 27 perms, 12 sources, 9 services, 8 stages).

    NEVER creates any User, Employee, CrmAccount, Contact, or Lead during any API request.
    """
    assert_owned_database(db)
    existing_roles = db.scalar(select(func.count(Role.id))) or 0
    existing_services = db.scalar(select(func.count(ServiceCatalog.id))) or 0
    if existing_roles >= 4 and existing_services >= 9:
        return
    seed_canonical_catalogs(db)
    db.commit()


def bootstrap_initial_admin(
    db: Session,
    *,
    email: str,
    password: str,
    full_name: str = "System Administrator",
    confirm_bootstrap: bool = False,
) -> User:
    """Explicit, guarded one-time Admin bootstrap procedure (never callable from public API)."""
    assert_owned_database(db, operational=True)
    if not confirm_bootstrap:
        raise PermissionError("Admin bootstrap requires explicit confirm_bootstrap=True.")
    if not password or len(password.strip()) < 10:
        raise ValueError("Bootstrap Admin password must be at least 10 characters long.")

    ensure_static_catalog_only(db)
    existing_admin = db.scalar(select(User).where(User.role_code == "ADMIN"))
    if existing_admin is not None:
        raise ValueError(f"An ADMIN account ({existing_admin.email}) already exists; refusing bootstrap.")

    admin_role = db.scalar(select(Role).where(Role.code == "ADMIN"))
    if admin_role is None:
        raise RuntimeError("Canonical ADMIN role is missing from roles catalog.")

    email_norm = email.strip().lower()
    admin_user = User(
        email=email_norm,
        password_hash=hash_password(password),
        full_name=full_name.strip(),
        role_id=admin_role.id,
        role_code="ADMIN",
        is_active=True,
    )
    db.add(admin_user)
    db.flush()
    AuditService.record_event(
        db,
        actor_user_id=admin_user.id,
        actor_role="ADMIN",
        action=AUDIT_USER_CREATED,
        entity_type="User",
        entity_id=str(admin_user.id),
        new_value={"id": admin_user.id, "role_code": "ADMIN", "is_active": True, "reason_code": "BOOTSTRAP_INITIAL_ADMIN"},
    )
    db.commit()
    db.refresh(admin_user)
    return admin_user


def provision_controlled_demo_accounts(
    db: Session,
    *,
    allow_demo_provisioning: bool = False,
    demo_password: str = "Mip@2026",
) -> None:
    """Explicit offline/test-only demo persona provisioning on the frozen 28-table schema.

    Strictly forbidden in production and never invoked by runtime API endpoints.
    Creates strictly the 4 canonical MVP roles (no CUSTOMER, no MARKETING_MANAGER).
    """
    assert_owned_database(db)
    if not allow_demo_provisioning:
        raise PermissionError(
            "Provisioning demo accounts is prohibited unless allow_demo_provisioning=True is explicitly set."
        )
    if get_app_environment() == "production":
        raise RuntimeError("CRITICAL: Provisioning demo accounts is strictly prohibited in production.")

    seed_canonical_catalogs(db)
    db.flush()

    existing_demo = db.scalar(select(User).where(User.email == "admin@mip.vn"))
    if existing_demo is not None:
        return

    role_map = {r.code: r for r in db.scalars(select(Role)).all()}
    source_map = {s.code: s for s in db.scalars(select(LeadSource)).all()}
    service_map = {s.code: s for s in db.scalars(select(ServiceCatalog)).all()}
    stage_map = {st.code: st for st in db.scalars(select(PipelineStage)).all()}
    default_pw_hash = _get_default_demo_pw_hash() if demo_password == "Mip@2026" else hash_password(demo_password)

    admin_user = User(
        email="admin@mip.vn",
        password_hash=default_pw_hash,
        full_name="Lê Quản Trị (Admin)",
        phone="0901000100",
        role_id=role_map["ADMIN"].id,
        role_code="ADMIN",
        is_active=True,
    )
    sales_mgr_user = User(
        email="sales.manager@mip.vn",
        password_hash=default_pw_hash,
        full_name="Phạm Trưởng Phòng Sales",
        phone="0901000101",
        role_id=role_map["SALES_MANAGER"].id,
        role_code="SALES_MANAGER",
        is_active=True,
    )
    sales1_user = User(
        email="sales1@mip.vn",
        password_hash=default_pw_hash,
        full_name="Thanh Nguyễn (Sales 1)",
        phone="0901000201",
        role_id=role_map["SALES_STAFF"].id,
        role_code="SALES_STAFF",
        is_active=True,
    )
    sales2_user = User(
        email="sales2@mip.vn",
        password_hash=default_pw_hash,
        full_name="Trần Nam (Sales 2)",
        phone="0901000202",
        role_id=role_map["SALES_STAFF"].id,
        role_code="SALES_STAFF",
        is_active=True,
    )
    analyst_user = User(
        email="analyst@mip.vn",
        password_hash=default_pw_hash,
        full_name="Hoàng Minh (Marketing Analyst)",
        phone="0901000301",
        role_id=role_map["MARKETING_ANALYST"].id,
        role_code="MARKETING_ANALYST",
        is_active=True,
    )
    db.add_all([admin_user, sales_mgr_user, sales1_user, sales2_user, analyst_user])
    db.flush()

    emp_mgr = Employee(
        user_id=sales_mgr_user.id,
        employee_code="EMP-MGR-01",
        full_name=sales_mgr_user.full_name,
        department="Sales Operations",
        job_title="Sales Manager",
        phone=sales_mgr_user.phone,
        max_active_leads=20,
        is_available=True,
        is_active=True,
    )
    emp1 = Employee(
        user_id=sales1_user.id,
        employee_code="EMP-001",
        full_name=sales1_user.full_name,
        department="Sales Operations",
        job_title="Senior Account Executive",
        phone=sales1_user.phone,
        max_active_leads=10,
        is_available=True,
        is_active=True,
    )
    emp2 = Employee(
        user_id=sales2_user.id,
        employee_code="EMP-002",
        full_name=sales2_user.full_name,
        department="Sales Operations",
        job_title="Account Executive",
        phone=sales2_user.phone,
        max_active_leads=10,
        is_available=True,
        is_active=True,
    )
    db.add_all([emp_mgr, emp1, emp2])
    db.flush()

    acc1 = CrmAccount(
        account_code="ACC-0001",
        account_name="Acme Coffee & Retail Corp",
        account_type="BUSINESS",
        account_owner_employee_id=emp1.id,
        industry="F&B / Coffee Chain",
        monthly_budget_hint="$1,000 - $2,500 / month",
        normalized_primary_email="contact@acmeretail.vn",
        normalized_primary_phone="0909888777",
    )
    acc2 = CrmAccount(
        account_code="ACC-0002",
        account_name="Highland Roastery Partners",
        account_type="BUSINESS",
        account_owner_employee_id=emp2.id,
        industry="F&B / Specialty Coffee",
        monthly_budget_hint="$2,500 - $5,000 / month",
        normalized_primary_email="director@highlandroastery.vn",
        normalized_primary_phone="0912345689",
    )
    db.add_all([acc1, acc2])
    db.flush()

    contact1 = Contact(
        account_id=acc1.id,
        full_name="Nguyễn Minh Quân",
        email="contact@acmeretail.vn",
        normalized_email="contact@acmeretail.vn",
        phone="0909888777",
        normalized_phone="0909888777",
        job_title="Marketing Director",
        is_primary=True,
    )
    contact2 = Contact(
        account_id=acc2.id,
        full_name="Trần Thị Lan",
        email="director@highlandroastery.vn",
        normalized_email="director@highlandroastery.vn",
        phone="0912345689",
        normalized_phone="0912345689",
        job_title="Founder",
        is_primary=True,
    )
    db.add_all([contact1, contact2])
    db.flush()

    db.add_all(
        [
            AccountAssignment(
                account_id=acc1.id,
                previous_owner_employee_id=None,
                new_owner_employee_id=emp1.id,
                assigned_by_user_id=sales_mgr_user.id,
                assignment_reason="Initial Account Owner assignment for Acme Retail.",
                is_active=True,
            ),
            AccountAssignment(
                account_id=acc2.id,
                previous_owner_employee_id=None,
                new_owner_employee_id=emp2.id,
                assigned_by_user_id=sales_mgr_user.id,
                assignment_reason="Initial Account Owner assignment for Highland Roastery.",
                is_active=True,
            ),
        ]
    )

    lead1 = Lead(
        lead_code="LEAD-1001",
        title="Acme Paid Ads & Analytics Optimization",
        account_id=acc1.id,
        primary_contact_id=contact1.id,
        source_id=source_map["WEBSITE"].id,
        creation_mode="PUBLIC_FORM",
        current_stage_id=stage_map["CONSULTATION"].id,
        current_stage_code="CONSULTATION",
        lead_owner_employee_id=emp1.id,
        estimated_value=Decimal("2400.00"),
        budget_range_hint="$200 - $350 / week",
    )
    lead2 = Lead(
        lead_code="LEAD-1002",
        title="Acme Facebook Ads Expansion",
        account_id=acc1.id,
        primary_contact_id=contact1.id,
        source_id=source_map["FACEBOOK"].id,
        creation_mode="SALES_MANUAL",
        current_stage_id=stage_map["QUALIFIED"].id,
        current_stage_code="QUALIFIED",
        lead_owner_employee_id=emp2.id,
        estimated_value=Decimal("3200.00"),
        budget_range_hint="$300 - $450 / week",
    )
    db.add_all([lead1, lead2])
    db.flush()

    db.add_all(
        [
            LeadAssignment(
                lead_id=lead1.id,
                previous_owner_employee_id=None,
                new_owner_employee_id=emp1.id,
                assigned_by_user_id=sales_mgr_user.id,
                assignment_reason="Initial Lead Owner assignment to EMP-001.",
                is_active=True,
            ),
            LeadAssignment(
                lead_id=lead2.id,
                previous_owner_employee_id=None,
                new_owner_employee_id=emp2.id,
                assigned_by_user_id=sales_mgr_user.id,
                assignment_reason="Independent Lead Owner assignment to EMP-002 on shared Account.",
                is_active=True,
            ),
        ]
    )

    need1 = CustomerNeed(
        lead_id=lead1.id,
        version_number=1,
        primary_objective="Improve ROAS on Dynamic Retargeting",
        interested_service_codes_json=["PAID_ADS", "MARKETING_ANALYTICS"],
        target_channels_json=["FACEBOOK", "GOOGLE"],
        pain_points="Private Sales1 note: Acme sensitive to weekly CPA spikes.",
        internal_qualification_notes="Confidential EMP-001 qualification note.",
        updated_by_employee_id=emp1.id,
    )
    need2 = CustomerNeed(
        lead_id=lead2.id,
        version_number=1,
        primary_objective="Scale Facebook Lead Ads for Q4",
        interested_service_codes_json=["PAID_ADS"],
        target_channels_json=["FACEBOOK"],
        pain_points="Private Sales2 note: Confidential Q4 margin ceiling.",
        internal_qualification_notes="Confidential EMP-002 negotiation note.",
        updated_by_employee_id=emp2.id,
    )
    db.add_all([need1, need2])
    db.flush()

    db.add_all(
        [
            CustomerNeedHistory(
                customer_need_id=need1.id,
                lead_id=lead1.id,
                version_number=1,
                snapshot_payload={"primary_objective": need1.primary_objective},
                change_summary="Initial discovery capture",
                updated_by_employee_id=emp1.id,
            ),
            CustomerNeedHistory(
                customer_need_id=need2.id,
                lead_id=lead2.id,
                version_number=1,
                snapshot_payload={"primary_objective": need2.primary_objective},
                change_summary="Initial discovery capture",
                updated_by_employee_id=emp2.id,
            ),
            StatusHistory(
                lead_id=lead1.id,
                from_stage_id=None,
                from_stage_code=None,
                to_stage_id=stage_map["CONSULTATION"].id,
                to_stage_code="CONSULTATION",
                changed_by_user_id=sales1_user.id,
                change_note="Active discovery underway.",
            ),
            StatusHistory(
                lead_id=lead2.id,
                from_stage_id=None,
                from_stage_code=None,
                to_stage_id=stage_map["QUALIFIED"].id,
                to_stage_code="QUALIFIED",
                changed_by_user_id=sales2_user.id,
                change_note="BANT qualified.",
            ),
            Interaction(
                lead_id=lead1.id,
                account_id=acc1.id,
                contact_id=contact1.id,
                actor_user_id=sales1_user.id,
                employee_id=emp1.id,
                interaction_channel="CALL",
                summary="Discovery call completed with Acme team.",
                internal_notes="EMP-001 private strategy note: do not share with other reps.",
            ),
            Interaction(
                lead_id=lead2.id,
                account_id=acc1.id,
                contact_id=contact1.id,
                actor_user_id=sales2_user.id,
                employee_id=emp2.id,
                interaction_channel="MEETING",
                summary="Facebook Ads scoping workshop.",
                internal_notes="EMP-002 private pricing note: max 5% discount.",
            ),
            ConsultationRequest(
                request_code="REQ-1001",
                account_id=acc1.id,
                contact_id=contact1.id,
                lead_id=lead1.id,
                source_id=source_map["WEBSITE"].id,
                submitted_name=contact1.full_name,
                submitted_email=contact1.email or "contact@acmeretail.vn",
                submitted_phone=contact1.phone,
                company_name=acc1.account_name,
                budget_range="$200 - $350 / week",
                message="Requesting Paid Ads & Analytics consultation.",
                privacy_consent_accepted=True,
            ),
        ]
    )
    db.flush()
    req1 = db.scalar(select(ConsultationRequest).where(ConsultationRequest.request_code == "REQ-1001"))
    if req1 is not None:
        db.add(
            ConsultationRequestService(
                request_id=req1.id,
                service_id=service_map["PAID_ADS"].id,
                service_code="PAID_ADS",
                service_name=service_map["PAID_ADS"].name,
            )
        )
    db.commit()


# Data Scope Helpers (Ownership & Team Boundary)


def _get_current_employee(db: Session, user: User) -> Optional[Employee]:
    assert_owned_database(db)
    if user.employee_profile is not None:
        return user.employee_profile
    return db.scalar(select(Employee).where(Employee.user_id == user.id))


def _get_manager_team_employee_ids(db: Session, manager_user: User) -> Optional[set[int]]:
    """Return managed employee IDs for a department-scoped SALES_MANAGER, or None for global scope."""
    assert_owned_database(db)
    mgr_emp = _get_current_employee(db, manager_user)
    if mgr_emp is None or not mgr_emp.department:
        return None
    team_ids = db.scalars(
        select(Employee.id).where(func.lower(Employee.department) == mgr_emp.department.strip().lower())
    ).all()
    return set(team_ids)


def _assert_sales_manager_owner_in_scope(
    db: Session,
    manager_user: User,
    owner_employee_id: Optional[int],
) -> None:
    assert_owned_database(db)
    if owner_employee_id is None:
        return
    team_ids = _get_manager_team_employee_ids(db, manager_user)
    if team_ids is not None and owner_employee_id not in team_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Sales Manager chỉ được phép truy cập hoặc phân công trong phạm vi đội ngũ mình quản lý.",
        )


def _should_apply_department_scope(db: Session, current_user: User, user_perms: set[str]) -> bool:
    """Return True when a team-level CRM user operates within an Employee department boundary.

    Global oversight accounts holding `crm:admin:emergency_override` (or lacking an Employee
    department profile) operate at organization scope; department-bound managers operate
    strictly within their managed department team.
    """
    assert_owned_database(db)
    if "crm:admin:emergency_override" in user_perms:
        return False
    emp = _get_current_employee(db, current_user)
    return emp is not None and bool(emp.department)


def _authorize_crm_write_permissions(
    db: Session,
    current_user: User,
    *,
    standard_perms: tuple[str, ...],
    is_admin_override: bool,
    override_reason: Optional[str],
    denied_detail: str = "Bạn không có quyền thực hiện thao tác ghi dữ liệu CRM này.",
) -> tuple[set[str], bool, Optional[str]]:
    """Authorize a CRM write action strictly via canonical DB permissions (`SEC-01`).

    Returns `(user_perms, is_override, scrubbed_override_reason)`.
    - Grants standard write if the user holds at least one permission in `standard_perms`.
    - Otherwise, if the user holds `crm:admin:emergency_override`, enforces explicit
      `is_admin_override=True` + substantive `override_reason` via `AuditService`.
    - Denies all other callers with HTTP 403.
    """
    assert_owned_database(db)
    user_perms = get_user_permission_codes(db, current_user)
    if any(p in user_perms for p in standard_perms):
        return user_perms, False, None
    if "crm:admin:emergency_override" in user_perms:
        scrubbed_reason = AuditService.validate_admin_override(
            current_user,
            is_admin_override=is_admin_override,
            override_reason=override_reason,
            user_perms=user_perms,
        )
        return user_perms, True, scrubbed_reason
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=denied_detail)


# Serializers (Full vs 2-Tier Masked Shared Directory —)


def _serialize_account_full(
    acc: CrmAccount,
    *,
    user_perms: Optional[set[str]] = None,
) -> dict[str, Any]:
    primary_contact = next((c for c in acc.contacts if c.is_primary and not c.is_archived), None)
    can_view_unmasked_sensitive = bool(user_perms and "crm:account:read_all" in user_perms)
    raw_tax_id = acc.tax_id
    exposed_tax_id = raw_tax_id if can_view_unmasked_sensitive else mask_tax_id(raw_tax_id)
    tax_id_masked = bool(raw_tax_id is not None and not can_view_unmasked_sensitive)

    return {
        "id": acc.id,
        "account_code": acc.account_code,
        "account_name": acc.account_name,
        "account_type": acc.account_type,
        "account_owner_employee_id": acc.account_owner_employee_id,
        "account_owner_name": acc.account_owner.full_name if acc.account_owner else None,
        "industry": acc.industry,
        "website_url": acc.website_url,
        "tax_id": exposed_tax_id,
        "tax_id_masked": tax_id_masked,
        "company_size_hint": acc.company_size_hint,
        "monthly_budget_hint": acc.monthly_budget_hint,
        "primary_email": primary_contact.email if primary_contact else acc.normalized_primary_email,
        "primary_phone": primary_contact.phone if primary_contact else acc.normalized_primary_phone,
        "has_duplicate_warning": bool(acc.has_duplicate_warning),
        "duplicate_warning_notes": acc.duplicate_warning_notes if can_view_unmasked_sensitive else None,
        "is_anonymized": bool(acc.is_anonymized),
        "is_archived": bool(acc.is_archived),
        "archived_at": _format_iso_utc(acc.archived_at),
        "created_at": _format_iso_utc(acc.created_at),
        "updated_at": _format_iso_utc(acc.updated_at),
        "access_tier": "FULL",
        "contacts": [
            {
                "id": c.id,
                "full_name": c.full_name,
                "email": c.email,
                "phone": c.phone,
                "job_title": c.job_title,
                "is_primary": c.is_primary,
                "is_anonymized": c.is_anonymized,
            }
            for c in acc.contacts
        ],
        "account_assignments": [
            {
                "id": aa.id,
                "previous_owner_employee_id": aa.previous_owner_employee_id,
                "new_owner_employee_id": aa.new_owner_employee_id,
                "assigned_by_user_id": aa.assigned_by_user_id,
                "assignment_reason": aa.assignment_reason,
                "is_active": aa.is_active,
                "assigned_at": _format_iso_utc(aa.assigned_at),
            }
            for aa in acc.account_assignments
        ],
    }


def _serialize_account_masked(acc: CrmAccount) -> dict[str, Any]:
    """2-Tier Masked Shared Directory view for non-owned accounts (`crm:account:read_shared_masked`).

    Exposes strictly masked summary fields; zero raw PII, zero tax_id, zero duplicate_warning_notes,
    zero contacts list, and zero private notes/histories.
    """
    return {
        "id": acc.id,
        "account_code": acc.account_code,
        "account_name": acc.account_name,
        "account_type": acc.account_type,
        "account_owner_employee_id": acc.account_owner_employee_id,
        "account_owner_name": acc.account_owner.full_name if acc.account_owner else None,
        "industry": acc.industry,
        "masked_email": mask_email(acc.normalized_primary_email),
        "masked_phone": mask_phone(acc.normalized_primary_phone),
        "access_tier": "SHARED_MASKED",
    }


def _serialize_lead_full(
    lead: Lead,
    *,
    user_perms: Optional[set[str]] = None,
) -> dict[str, Any]:
    can_view_duplicate_notes = bool(user_perms and "crm:lead:read_all" in user_perms)
    return {
        "id": lead.id,
        "lead_code": lead.lead_code,
        "title": lead.title,
        "account_id": lead.account_id,
        "primary_contact_id": lead.primary_contact_id,
        "source_id": lead.source_id,
        "source_code": lead.source.code if lead.source is not None else None,
        "source_detail": lead.source_detail,
        "creation_mode": lead.creation_mode,
        "utm_source": lead.utm_source,
        "utm_medium": lead.utm_medium,
        "utm_campaign": lead.utm_campaign,
        "utm_content": lead.utm_content,
        "utm_term": lead.utm_term,
        "referrer_url": lead.referrer_url,
        "current_stage_code": lead.current_stage_code,
        "lead_owner_employee_id": lead.lead_owner_employee_id,
        "lead_owner_name": lead.lead_owner.full_name if lead.lead_owner else None,
        "estimated_value": float(lead.estimated_value) if lead.estimated_value is not None else None,
        "budget_range_hint": lead.budget_range_hint,
        "lost_reason": lead.lost_reason,
        "closed_at": _format_iso_utc(lead.closed_at),
        "reopened_count": int(lead.reopened_count or 0),
        "has_duplicate_warning": bool(lead.has_duplicate_warning),
        "duplicate_warning_notes": lead.duplicate_warning_notes if can_view_duplicate_notes else None,
        "is_archived": bool(lead.is_archived),
        "archived_at": _format_iso_utc(lead.archived_at),
        "created_at": _format_iso_utc(lead.created_at),
        "updated_at": _format_iso_utc(lead.updated_at),
        "customer_need": (
            {
                "id": lead.customer_need.id,
                "version_number": lead.customer_need.version_number,
                "primary_objective": lead.customer_need.primary_objective,
                "pain_points": lead.customer_need.pain_points,
                "internal_qualification_notes": lead.customer_need.internal_qualification_notes,
            }
            if lead.customer_need
            else None
        ),
        "interactions": [
            {
                "id": i.id,
                "interaction_channel": i.interaction_channel,
                "summary": i.summary,
                "internal_notes": i.internal_notes,
                "interacted_at": _format_iso_utc(i.interacted_at),
            }
            for i in lead.interactions
        ],
        "lead_assignments": [
            {
                "id": la.id,
                "previous_owner_employee_id": la.previous_owner_employee_id,
                "new_owner_employee_id": la.new_owner_employee_id,
                "assigned_by_user_id": la.assigned_by_user_id,
                "assignment_reason": la.assignment_reason,
                "is_active": la.is_active,
                "assigned_at": _format_iso_utc(la.assigned_at),
            }
            for la in lead.lead_assignments
        ],
        "lead_intelligence": compute_lead_intelligence(lead),
    }


# Scoped CRM Account Operations


def list_crm_accounts_scoped(
    db: Session,
    current_user: User,
    *,
    search: Optional[str] = None,
) -> list[dict[str, Any]]:
    assert_owned_database(db)
    user_perms = get_user_permission_codes(db, current_user)
    can_read_all = "crm:account:read_all" in user_perms
    can_read_owned = "crm:account:read_owned" in user_perms
    can_read_shared_masked = "crm:account:read_shared_masked" in user_perms

    if not (can_read_all or can_read_owned or can_read_shared_masked):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Không có quyền truy cập tài khoản CRM.")

    stmt = (
        select(CrmAccount)
        .options(
            selectinload(CrmAccount.account_owner),
            selectinload(CrmAccount.contacts),
            selectinload(CrmAccount.account_assignments),
        )
        .where(CrmAccount.is_archived.is_(False))
        .order_by(CrmAccount.id.asc())
    )
    if search and search.strip():
        pat = f"%{search.strip().lower()}%"
        stmt = stmt.where(
            func.lower(CrmAccount.account_name).like(pat)
            | func.lower(CrmAccount.account_code).like(pat)
        )

    if can_read_all:
        if _should_apply_department_scope(db, current_user, user_perms):
            team_ids = _get_manager_team_employee_ids(db, current_user)
            if team_ids is not None:
                stmt = stmt.where(
                    CrmAccount.account_owner_employee_id.is_(None)
                    | CrmAccount.account_owner_employee_id.in_(sorted(team_ids))
                )
        accounts = db.scalars(stmt).all()
        return [_serialize_account_full(a, user_perms=user_perms) for a in accounts]

    emp = _get_current_employee(db, current_user)
    my_emp_id = emp.id if emp else None
    accounts = db.scalars(stmt).all()
    result: list[dict[str, Any]] = []
    for acc in accounts:
        # Independent check: ONLY account_owner_employee_id grants full account access
        if my_emp_id is not None and acc.account_owner_employee_id == my_emp_id:
            if can_read_owned:
                result.append(_serialize_account_full(acc, user_perms=user_perms))
            elif can_read_shared_masked:
                result.append(_serialize_account_masked(acc))
        elif can_read_shared_masked:
            result.append(_serialize_account_masked(acc))
    return result


def get_crm_account_detail_scoped(db: Session, account_id: int, current_user: User) -> dict[str, Any]:
    assert_owned_database(db)
    user_perms = get_user_permission_codes(db, current_user)
    can_read_all = "crm:account:read_all" in user_perms
    can_read_owned = "crm:account:read_owned" in user_perms

    if not (can_read_all or can_read_owned):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Không có quyền truy cập chi tiết tài khoản CRM.")

    acc = db.scalar(
        select(CrmAccount)
        .options(
            selectinload(CrmAccount.account_owner),
            selectinload(CrmAccount.contacts),
            selectinload(CrmAccount.account_assignments),
        )
        .where(CrmAccount.id == account_id)
    )
    if acc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tài khoản CRM.")

    if can_read_all:
        if _should_apply_department_scope(db, current_user, user_perms):
            _assert_sales_manager_owner_in_scope(db, current_user, acc.account_owner_employee_id)
        return _serialize_account_full(acc, user_perms=user_perms)

    emp = _get_current_employee(db, current_user)
    if emp is None or acc.account_owner_employee_id != emp.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chỉ được xem chi tiết tài khoản CRM do mình phụ trách.",
        )
    return _serialize_account_full(acc, user_perms=user_perms)


def assign_account_owner_scoped(
    db: Session,
    account_id: int,
    payload: IndependentOwnerAssignRequest,
    *,
    current_user: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    """Assign/reassign Account Owner independently (NEVER modifies leads.lead_owner_employee_id)."""
    assert_owned_database(db)
    user_perms, is_override, override_reason = _authorize_crm_write_permissions(
        db,
        current_user,
        standard_perms=("crm:account:assign",),
        is_admin_override=payload.is_admin_override,
        override_reason=payload.override_reason,
        denied_detail="Không có quyền (crm:account:assign) phân công Account Owner.",
    )

    acc = db.scalar(select(CrmAccount).where(CrmAccount.id == account_id))
    if acc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tài khoản CRM.")

    target_emp = db.scalar(select(Employee).where(Employee.id == payload.employee_id, Employee.is_active.is_(True)))
    if target_emp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy nhân viên Sales hợp lệ.")

    if not is_override and _should_apply_department_scope(db, current_user, user_perms):
        _assert_sales_manager_owner_in_scope(db, current_user, acc.account_owner_employee_id)
        _assert_sales_manager_owner_in_scope(db, current_user, target_emp.id)

    prev_owner_id = acc.account_owner_employee_id
    now = utc_now()

    # Deactivate prior active AccountAssignment
    for active_aa in db.scalars(
        select(AccountAssignment).where(
            AccountAssignment.account_id == acc.id,
            AccountAssignment.is_active.is_(True),
        )
    ).all():
        active_aa.is_active = False
        active_aa.ended_at = now
    db.flush()

    acc.account_owner_employee_id = target_emp.id
    db.add(
        AccountAssignment(
            account_id=acc.id,
            previous_owner_employee_id=prev_owner_id,
            new_owner_employee_id=target_emp.id,
            assigned_by_user_id=current_user.id,
            assignment_reason=payload.assignment_reason.strip(),
            is_active=True,
            assigned_at=now,
        )
    )
    db.flush()

    AuditService.record_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role_code,
        action=AUDIT_ACCOUNT_ASSIGNED,
        entity_type="CrmAccount",
        entity_id=str(acc.id),
        previous_value={"account_owner_employee_id": prev_owner_id},
        new_value={"account_owner_employee_id": target_emp.id},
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
            entity_type="CrmAccount",
            entity_id=str(acc.id),
            new_value={"override_action": AUDIT_ACCOUNT_ASSIGNED, "account_owner_employee_id": target_emp.id},
            is_admin_override=True,
            override_reason=override_reason,
            ip_address=ip_address,
            user_agent=user_agent,
        )
    db.commit()
    return get_crm_account_detail_scoped(db, acc.id, current_user)


def update_crm_account_scoped(
    db: Session,
    account_id: int,
    payload: CrmAccountPatchRequest,
    *,
    current_user: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    user_perms, is_override, override_reason = _authorize_crm_write_permissions(
        db,
        current_user,
        standard_perms=("crm:account:write",),
        is_admin_override=payload.is_admin_override,
        override_reason=payload.override_reason,
        denied_detail="Không có quyền chỉnh sửa tài khoản CRM.",
    )

    acc = db.scalar(select(CrmAccount).where(CrmAccount.id == account_id))
    if acc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tài khoản CRM.")

    if not is_override:
        if "crm:account:read_all" in user_perms:
            if _should_apply_department_scope(db, current_user, user_perms):
                _assert_sales_manager_owner_in_scope(db, current_user, acc.account_owner_employee_id)
        else:
            emp = _get_current_employee(db, current_user)
            if emp is None or acc.account_owner_employee_id != emp.id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Chỉ được chỉnh sửa tài khoản CRM do mình phụ trách.",
                )

    prev_vals: dict[str, Any] = {}
    new_vals: dict[str, Any] = {}
    if payload.industry is not None and payload.industry.strip() != acc.industry:
        prev_vals["industry"] = acc.industry
        acc.industry = payload.industry.strip()
        new_vals["industry"] = acc.industry
    if payload.monthly_budget_hint is not None and payload.monthly_budget_hint.strip() != acc.monthly_budget_hint:
        prev_vals["monthly_budget_hint"] = acc.monthly_budget_hint
        acc.monthly_budget_hint = payload.monthly_budget_hint.strip()
        new_vals["monthly_budget_hint"] = acc.monthly_budget_hint
    if payload.company_size_hint is not None and payload.company_size_hint.strip() != acc.company_size_hint:
        prev_vals["company_size_hint"] = acc.company_size_hint
        acc.company_size_hint = payload.company_size_hint.strip()
        new_vals["company_size_hint"] = acc.company_size_hint
    if payload.account_name is not None and payload.account_name.strip() != acc.account_name:
        acc.account_name = payload.account_name.strip()
        new_vals["changed_pii_or_freetext_fields"] = ["account_name"]

    AuditService.record_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role_code,
        action=AUDIT_ACCOUNT_UPDATED,
        entity_type="CrmAccount",
        entity_id=str(acc.id),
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
            entity_type="CrmAccount",
            entity_id=str(acc.id),
            new_value={"override_action": AUDIT_ACCOUNT_UPDATED},
            is_admin_override=True,
            override_reason=override_reason,
            ip_address=ip_address,
            user_agent=user_agent,
        )
    db.commit()
    return get_crm_account_detail_scoped(db, acc.id, current_user)


# Scoped CRM Lead Operations (Independent Lead Ownership)


def list_crm_leads_scoped(db: Session, current_user: User) -> list[dict[str, Any]]:
    assert_owned_database(db)
    user_perms = get_user_permission_codes(db, current_user)
    can_read_all = "crm:lead:read_all" in user_perms
    can_read_owned = "crm:lead:read_owned" in user_perms

    if not (can_read_all or can_read_owned):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Không có quyền truy cập Lead CRM.")

    stmt = (
        select(Lead)
        .options(
            selectinload(Lead.source),
            selectinload(Lead.lead_owner),
            selectinload(Lead.customer_need),
            selectinload(Lead.interactions),
            selectinload(Lead.lead_assignments),
        )
        .where(Lead.is_archived.is_(False))
        .order_by(Lead.id.asc())
    )

    if can_read_all:
        if _should_apply_department_scope(db, current_user, user_perms):
            team_ids = _get_manager_team_employee_ids(db, current_user)
            if team_ids is not None:
                stmt = stmt.where(
                    Lead.lead_owner_employee_id.is_(None)
                    | Lead.lead_owner_employee_id.in_(sorted(team_ids))
                )
    else:
        emp = _get_current_employee(db, current_user)
        if emp is None:
            return []
        # Strictly independent: Lead access is governed ONLY by lead_owner_employee_id
        stmt = stmt.where(Lead.lead_owner_employee_id == emp.id)

    leads = db.scalars(stmt).all()
    return [_serialize_lead_full(l, user_perms=user_perms) for l in leads]


def get_crm_lead_detail_scoped(db: Session, lead_id: int, current_user: User) -> dict[str, Any]:
    assert_owned_database(db)
    user_perms = get_user_permission_codes(db, current_user)
    can_read_all = "crm:lead:read_all" in user_perms
    can_read_owned = "crm:lead:read_owned" in user_perms

    if not (can_read_all or can_read_owned):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Không có quyền truy cập Lead CRM.")

    lead = db.scalar(
        select(Lead)
        .options(
            selectinload(Lead.source),
            selectinload(Lead.lead_owner),
            selectinload(Lead.customer_need),
            selectinload(Lead.interactions),
            selectinload(Lead.lead_assignments),
        )
        .where(Lead.id == lead_id)
    )
    if lead is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Lead.")

    if can_read_all:
        if _should_apply_department_scope(db, current_user, user_perms):
            _assert_sales_manager_owner_in_scope(db, current_user, lead.lead_owner_employee_id)
        return _serialize_lead_full(lead, user_perms=user_perms)

    emp = _get_current_employee(db, current_user)
    # Strictly independent check: owning the parent Account does NOT grant access to another staff's Lead
    if emp is None or lead.lead_owner_employee_id != emp.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chỉ được xem Lead do chính mình phụ trách.",
        )
    return _serialize_lead_full(lead, user_perms=user_perms)


def assign_lead_owner_scoped(
    db: Session,
    lead_id: int,
    payload: IndependentOwnerAssignRequest,
    *,
    current_user: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    """Assign/reassign Lead Owner independently (NEVER modifies crm_accounts.account_owner_employee_id)."""
    assert_owned_database(db)
    user_perms, is_override, override_reason = _authorize_crm_write_permissions(
        db,
        current_user,
        standard_perms=("crm:lead:assign",),
        is_admin_override=payload.is_admin_override,
        override_reason=payload.override_reason,
        denied_detail="Không có quyền (crm:lead:assign) phân công Lead Owner.",
    )

    lead = db.scalar(select(Lead).where(Lead.id == lead_id))
    if lead is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Lead.")

    target_emp = db.scalar(select(Employee).where(Employee.id == payload.employee_id, Employee.is_active.is_(True)))
    if target_emp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy nhân viên Sales hợp lệ.")

    if not is_override and _should_apply_department_scope(db, current_user, user_perms):
        _assert_sales_manager_owner_in_scope(db, current_user, lead.lead_owner_employee_id)
        _assert_sales_manager_owner_in_scope(db, current_user, target_emp.id)

    prev_owner_id = lead.lead_owner_employee_id
    now = utc_now()

    for active_la in db.scalars(
        select(LeadAssignment).where(
            LeadAssignment.lead_id == lead.id,
            LeadAssignment.is_active.is_(True),
        )
    ).all():
        active_la.is_active = False
        active_la.ended_at = now
    db.flush()

    lead.lead_owner_employee_id = target_emp.id
    db.add(
        LeadAssignment(
            lead_id=lead.id,
            previous_owner_employee_id=prev_owner_id,
            new_owner_employee_id=target_emp.id,
            assigned_by_user_id=current_user.id,
            assignment_reason=payload.assignment_reason.strip(),
            is_active=True,
            assigned_at=now,
        )
    )
    db.flush()

    AuditService.record_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role_code,
        action=AUDIT_LEAD_ASSIGNED,
        entity_type="Lead",
        entity_id=str(lead.id),
        previous_value={"lead_owner_employee_id": prev_owner_id},
        new_value={"lead_owner_employee_id": target_emp.id},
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
            entity_type="Lead",
            entity_id=str(lead.id),
            new_value={"override_action": AUDIT_LEAD_ASSIGNED, "lead_owner_employee_id": target_emp.id},
            is_admin_override=True,
            override_reason=override_reason,
            ip_address=ip_address,
            user_agent=user_agent,
        )
    db.commit()
    return get_crm_lead_detail_scoped(db, lead.id, current_user)


def update_crm_lead_scoped(
    db: Session,
    lead_id: int,
    payload: CrmLeadPatchRequest,
    *,
    current_user: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    user_perms, is_override, override_reason = _authorize_crm_write_permissions(
        db,
        current_user,
        standard_perms=("crm:lead:write_all", "crm:lead:write_owned"),
        is_admin_override=payload.is_admin_override,
        override_reason=payload.override_reason,
        denied_detail="Không có quyền chỉnh sửa Lead CRM.",
    )

    lead = db.scalar(select(Lead).where(Lead.id == lead_id))
    if lead is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Lead.")

    if not is_override:
        if "crm:lead:write_all" in user_perms:
            if _should_apply_department_scope(db, current_user, user_perms):
                _assert_sales_manager_owner_in_scope(db, current_user, lead.lead_owner_employee_id)
        else:
            emp = _get_current_employee(db, current_user)
            if emp is None or lead.lead_owner_employee_id != emp.id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Chỉ được chỉnh sửa Lead do mình phụ trách.",
                )

    prev_vals: dict[str, Any] = {}
    new_vals: dict[str, Any] = {}
    if payload.estimated_value is not None:
        new_dec = Decimal(str(payload.estimated_value))
        if lead.estimated_value != new_dec:
            prev_vals["estimated_value"] = float(lead.estimated_value) if lead.estimated_value is not None else None
            lead.estimated_value = new_dec
            new_vals["estimated_value"] = float(new_dec)
    if payload.budget_range_hint is not None and payload.budget_range_hint.strip() != lead.budget_range_hint:
        prev_vals["budget_range_hint"] = lead.budget_range_hint
        lead.budget_range_hint = payload.budget_range_hint.strip()
        new_vals["budget_range_hint"] = lead.budget_range_hint
    if payload.title is not None and payload.title.strip() != lead.title:
        lead.title = payload.title.strip()
        new_vals["changed_pii_or_freetext_fields"] = ["title"]

    AuditService.record_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role_code,
        action=AUDIT_LEAD_UPDATED,
        entity_type="Lead",
        entity_id=str(lead.id),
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
            entity_type="Lead",
            entity_id=str(lead.id),
            new_value={"override_action": AUDIT_LEAD_UPDATED},
            is_admin_override=True,
            override_reason=override_reason,
            ip_address=ip_address,
            user_agent=user_agent,
        )
    db.commit()
    return get_crm_lead_detail_scoped(db, lead.id, current_user)


def list_sales_employees_scoped(db: Session, current_user: User) -> list[dict[str, Any]]:
    assert_owned_database(db)
    user_perms = get_user_permission_codes(db, current_user)
    if "iam:employee:read" not in user_perms:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Không có quyền xem danh sách nhân viên.")
    stmt = select(Employee).options(selectinload(Employee.user), selectinload(Employee.owned_leads)).order_by(Employee.id)
    if "iam:employee:manage" not in user_perms and _should_apply_department_scope(db, current_user, user_perms):
        team_ids = _get_manager_team_employee_ids(db, current_user)
        if team_ids is not None:
            stmt = stmt.where(Employee.id.in_(sorted(team_ids)))
    employees = db.scalars(stmt).all()
    result = []
    for emp in employees:
        active_count = sum(1 for lead in emp.owned_leads if lead.current_stage_code not in {"WON", "LOST"} and not lead.is_archived)
        result.append(
            {
                "id": emp.id,
                "user_id": emp.user_id,
                "employee_code": emp.employee_code,
                "full_name": emp.full_name,
                "department": emp.department,
                "job_title": emp.job_title,
                "active_leads_count": active_count,
                "max_active_leads": emp.max_active_leads,
                "is_available": emp.is_available,
                "is_active": emp.is_active,
            }
        )
    return result


def list_service_catalog(db: Session) -> list[dict[str, Any]]:
    assert_owned_database(db)
    ensure_static_catalog_only(db)
    services = db.scalars(
        select(ServiceCatalog).where(ServiceCatalog.is_active.is_(True)).order_by(ServiceCatalog.display_order, ServiceCatalog.id)
    ).all()
    return [
        {
            "id": s.id,
            "code": s.code,
            "name": s.name,
            "category": s.category,
            "description": s.description,
            "has_empirical_ml_dataset": s.has_empirical_ml_dataset,
        }
        for s in services
    ]
