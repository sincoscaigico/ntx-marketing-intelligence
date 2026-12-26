"""DB-Level Pagination, Filtering, Sorting & SQL Dashboard Summary.

Guarantees:
- ALL pagination (`COUNT(*)`, `OFFSET`, `LIMIT`), filtering, and allowlisted sorting execute
 strictly at the database layer AFTER applying canonical RBAC & owner/team scopes.
- Zero SQL string concatenation; explicit per-endpoint sort column allowlists with stable PK tie-breaker.
- Zero leakage of out-of-scope records or out-of-scope totals.
- CRM Dashboard Summary uses pure SQL aggregates (`COUNT`, `SUM`, `GROUP BY`) with ZERO PII.
"""

from __future__ import annotations

from app.core.db_ownership import assert_owned_database

from datetime import datetime, timedelta
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.security import ensure_utc, get_user_permission_codes, utc_now
from app.models.crm import (
    Appointment,
    CANONICAL_ACCOUNT_TYPES,
    CANONICAL_APPOINTMENT_STATUSES,
    CANONICAL_CREATION_MODES,
    CANONICAL_FOLLOW_UP_PRIORITIES,
    CANONICAL_FOLLOW_UP_STATUSES,
    CANONICAL_LEAD_SOURCES,
    CANONICAL_PIPELINE_STAGES,
    ConsultationRequest,
    ConsultationRequestService,
    Contact,
    ContactInquiry,
    CrmAccount,
    FollowUp,
    Interaction,
    Lead,
    LeadSource,
    StatusHistory,
    User,
)
from app.schemas.common import build_pagination_meta
from app.services.crm_service import (
    _format_iso_utc,
    _get_current_employee,
    _get_manager_team_employee_ids,
    _serialize_account_full,
    _serialize_account_masked,
    _serialize_lead_full,
    _should_apply_department_scope,
)
from app.services.crm_workflow_service import (
    _load_and_authorize_account,
    _load_and_authorize_lead,
    _require_crm_read_permissions,
    _serialize_appointment,
    _serialize_contact,
    _serialize_follow_up,
    _serialize_interaction,
)


def _apply_allowlisted_sort(
    stmt: Select,
    *,
    sort_by: Optional[str],
    sort_order: str,
    allowlist: dict[str, Any],
    pk_col: Any,
    default_key: str,
) -> Select:
    key = (sort_by or default_key).strip().lower()
    if key not in allowlist:
        raise HTTPException(
            status_code=422,
            detail=f"Trường sắp xếp sort_by='{key}' không hợp lệ. Chỉ chấp nhận: {sorted(allowlist.keys())}",
        )
    direction = (sort_order or "desc").strip().lower()
    if direction not in {"asc", "desc"}:
        raise HTTPException(status_code=422, detail="sort_order chỉ chấp nhận 'asc' hoặc 'desc'.")

    col = allowlist[key]
    if direction == "asc":
        return stmt.order_by(col.asc(), pk_col.asc())
    return stmt.order_by(col.desc(), pk_col.desc())


def _paginate_query(
    db: Session,
    filtered_stmt: Select,
    *,
    page: int,
    page_size: int,
    eager_options: tuple[Any, ...] = (),
) -> tuple[list[Any], dict[str, Any]]:
    """Run SQL COUNT(*) on scoped statement, then fetch exact page slice via OFFSET/LIMIT."""
    assert_owned_database(db)
    count_subq = filtered_stmt.order_by(None).subquery()
    total = int(db.scalar(select(func.count()).select_from(count_subq)) or 0)
    pagination = build_pagination_meta(page=page, page_size=page_size, total=total)

    if total == 0:
        return [], pagination

    page_stmt = filtered_stmt
    if eager_options:
        page_stmt = page_stmt.options(*eager_options)
    page_stmt = page_stmt.offset((page - 1) * page_size).limit(page_size)
    rows = list(db.scalars(page_stmt).all())
    return rows, pagination


def _validate_datetime_range(start_dt: Optional[datetime], end_dt: Optional[datetime], label: str) -> tuple[Optional[datetime], Optional[datetime]]:
    start_u = ensure_utc(start_dt) if start_dt is not None else None
    end_u = ensure_utc(end_dt) if end_dt is not None else None
    if start_u is not None and end_u is not None and start_u > end_u:
        raise HTTPException(status_code=422, detail=f"Khoảng thời gian {label} không hợp lệ: ngày bắt đầu phải <= ngày kết thúc.")
    return start_u, end_u


def _paginated_envelope(items: list[dict[str, Any]], pagination: dict[str, Any]) -> dict[str, Any]:
    """Return paginated response envelope with `data`, `items`, and `pagination`."""
    return {
        "success": True,
        "data": items,
        "items": items,
        "pagination": pagination,
    }


# 1. Paginated, Filtered & Sorted CRM List Endpoints


def list_crm_accounts_paginated(
    db: Session,
    current_user: User,
    *,
    search: Optional[str] = None,
    account_type: Optional[str] = None,
    owner_employee_id: Optional[int] = None,
    has_duplicate_warning: Optional[bool] = None,
    unassigned_only: bool = False,
    page: int = 1,
    page_size: int = 20,
    sort_by: Optional[str] = None,
    sort_order: str = "asc",
) -> dict[str, Any]:
    assert_owned_database(db)
    user_perms = get_user_permission_codes(db, current_user)
    can_read_all = "crm:account:read_all" in user_perms
    can_read_owned = "crm:account:read_owned" in user_perms
    can_read_shared_masked = "crm:account:read_shared_masked" in user_perms

    if not (can_read_all or can_read_owned or can_read_shared_masked):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Không có quyền truy cập tài khoản CRM.")

    stmt = select(CrmAccount).where(CrmAccount.is_archived.is_(False))
    emp = _get_current_employee(db, current_user)
    my_emp_id = emp.id if emp else None

    # Scope enforcement IN SQL before counting/filtering
    if can_read_all:
        if _should_apply_department_scope(db, current_user, user_perms):
            team_ids = _get_manager_team_employee_ids(db, current_user)
            if team_ids is not None:
                stmt = stmt.where(
                    CrmAccount.account_owner_employee_id.is_(None)
                    | CrmAccount.account_owner_employee_id.in_(sorted(team_ids))
                )
    else:
        if not can_read_shared_masked:
            if my_emp_id is None:
                return _paginated_envelope([], build_pagination_meta(page=page, page_size=page_size, total=0))
            stmt = stmt.where(CrmAccount.account_owner_employee_id == my_emp_id)

    if search and search.strip():
        pat = f"%{search.strip().lower()}%"
        stmt = stmt.where(
            func.lower(CrmAccount.account_name).like(pat)
            | func.lower(CrmAccount.account_code).like(pat)
            | func.lower(func.coalesce(CrmAccount.industry, "")).like(pat)
        )
    if account_type:
        norm_type = account_type.strip().upper()
        if norm_type not in CANONICAL_ACCOUNT_TYPES:
            raise HTTPException(status_code=422, detail=f"account_type không hợp lệ: {account_type}")
        stmt = stmt.where(CrmAccount.account_type == norm_type)
    if owner_employee_id is not None:
        stmt = stmt.where(CrmAccount.account_owner_employee_id == owner_employee_id)
    if unassigned_only:
        stmt = stmt.where(CrmAccount.account_owner_employee_id.is_(None))
    if has_duplicate_warning is not None:
        if not can_read_all:
            # Restricted user may only filter duplicate_warning within their owned accounts (no probing others)
            if my_emp_id is None:
                return _paginated_envelope([], build_pagination_meta(page=page, page_size=page_size, total=0))
            stmt = stmt.where(
                CrmAccount.account_owner_employee_id == my_emp_id,
                CrmAccount.has_duplicate_warning.is_(has_duplicate_warning),
            )
        else:
            stmt = stmt.where(CrmAccount.has_duplicate_warning.is_(has_duplicate_warning))

    allowlist = {
        "id": CrmAccount.id,
        "account_name": CrmAccount.account_name,
        "account_code": CrmAccount.account_code,
        "created_at": CrmAccount.created_at,
        "updated_at": CrmAccount.updated_at,
    }
    stmt = _apply_allowlisted_sort(
        stmt,
        sort_by=sort_by,
        sort_order=sort_order,
        allowlist=allowlist,
        pk_col=CrmAccount.id,
        default_key="id",
    )

    rows, pagination = _paginate_query(
        db,
        stmt,
        page=page,
        page_size=page_size,
        eager_options=(
            selectinload(CrmAccount.account_owner),
            selectinload(CrmAccount.contacts),
            selectinload(CrmAccount.account_assignments),
        ),
    )

    items: list[dict[str, Any]] = []
    for acc in rows:
        if can_read_all:
            items.append(_serialize_account_full(acc, user_perms=user_perms))
        elif my_emp_id is not None and acc.account_owner_employee_id == my_emp_id:
            if can_read_owned:
                items.append(_serialize_account_full(acc, user_perms=user_perms))
            elif can_read_shared_masked:
                items.append(_serialize_account_masked(acc))
        elif can_read_shared_masked:
            items.append(_serialize_account_masked(acc))

    return _paginated_envelope(items, pagination)


def list_account_contacts_paginated(
    db: Session,
    account_id: int,
    current_user: User,
    *,
    is_primary: Optional[bool] = None,
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    sort_by: Optional[str] = None,
    sort_order: str = "desc",
) -> dict[str, Any]:
    assert_owned_database(db)
    acc, _ = _load_and_authorize_account(db, account_id, current_user, for_write=False)
    stmt = select(Contact).where(Contact.account_id == acc.id, Contact.is_archived.is_(False))
    if is_primary is not None:
        stmt = stmt.where(Contact.is_primary.is_(is_primary))
    if search and search.strip():
        pat = f"%{search.strip().lower()}%"
        stmt = stmt.where(
            func.lower(Contact.full_name).like(pat)
            | func.lower(func.coalesce(Contact.email, "")).like(pat)
            | func.lower(func.coalesce(Contact.job_title, "")).like(pat)
        )

    allowlist = {
        "id": Contact.id,
        "full_name": Contact.full_name,
        "is_primary": Contact.is_primary,
        "created_at": Contact.created_at,
    }
    stmt = _apply_allowlisted_sort(
        stmt,
        sort_by=sort_by,
        sort_order=sort_order,
        allowlist=allowlist,
        pk_col=Contact.id,
        default_key="is_primary",
    )
    rows, pagination = _paginate_query(db, stmt, page=page, page_size=page_size)
    items = [_serialize_contact(c) for c in rows]
    return _paginated_envelope(items, pagination)


def list_crm_leads_paginated(
    db: Session,
    current_user: User,
    *,
    stage_code: Optional[str] = None,
    source_code: Optional[str] = None,
    owner_employee_id: Optional[int] = None,
    account_id: Optional[int] = None,
    creation_mode: Optional[str] = None,
    has_duplicate_warning: Optional[bool] = None,
    unassigned_only: bool = False,
    created_from: Optional[datetime] = None,
    created_to: Optional[datetime] = None,
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    sort_by: Optional[str] = None,
    sort_order: str = "asc",
) -> dict[str, Any]:
    assert_owned_database(db)
    user_perms = get_user_permission_codes(db, current_user)
    can_read_all = "crm:lead:read_all" in user_perms
    can_read_owned = "crm:lead:read_owned" in user_perms

    if not (can_read_all or can_read_owned):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Không có quyền truy cập Lead CRM.")

    from_u, to_u = _validate_datetime_range(created_from, created_to, "created_from/created_to")
    stmt = select(Lead).where(Lead.is_archived.is_(False))

    # Strict scope enforcement in SQL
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
            return _paginated_envelope([], build_pagination_meta(page=page, page_size=page_size, total=0))
        stmt = stmt.where(Lead.lead_owner_employee_id == emp.id)

    if stage_code:
        norm_stage = stage_code.strip().upper()
        if norm_stage not in CANONICAL_PIPELINE_STAGES:
            raise HTTPException(status_code=422, detail=f"stage_code không hợp lệ: {stage_code}")
        stmt = stmt.where(Lead.current_stage_code == norm_stage)
    if source_code:
        norm_src = source_code.strip().upper()
        if norm_src not in CANONICAL_LEAD_SOURCES:
            raise HTTPException(status_code=422, detail=f"source_code không hợp lệ: {source_code}")
        stmt = stmt.where(Lead.source.has(LeadSource.code == norm_src))
    if owner_employee_id is not None:
        stmt = stmt.where(Lead.lead_owner_employee_id == owner_employee_id)
    if account_id is not None:
        stmt = stmt.where(Lead.account_id == account_id)
    if creation_mode:
        norm_cm = creation_mode.strip().upper()
        if norm_cm not in CANONICAL_CREATION_MODES:
            raise HTTPException(status_code=422, detail=f"creation_mode không hợp lệ: {creation_mode}")
        stmt = stmt.where(Lead.creation_mode == norm_cm)
    if has_duplicate_warning is not None:
        stmt = stmt.where(Lead.has_duplicate_warning.is_(has_duplicate_warning))
    if unassigned_only:
        stmt = stmt.where(Lead.lead_owner_employee_id.is_(None))
    if from_u is not None:
        stmt = stmt.where(Lead.created_at >= from_u)
    if to_u is not None:
        stmt = stmt.where(Lead.created_at <= to_u)
    if search and search.strip():
        pat = f"%{search.strip().lower()}%"
        stmt = stmt.where(
            func.lower(Lead.title).like(pat)
            | func.lower(Lead.lead_code).like(pat)
        )

    allowlist = {
        "id": Lead.id,
        "created_at": Lead.created_at,
        "updated_at": Lead.updated_at,
        "estimated_value": Lead.estimated_value,
        "current_stage_code": Lead.current_stage_code,
        "title": Lead.title,
    }
    stmt = _apply_allowlisted_sort(
        stmt,
        sort_by=sort_by,
        sort_order=sort_order,
        allowlist=allowlist,
        pk_col=Lead.id,
        default_key="id",
    )

    rows, pagination = _paginate_query(
        db,
        stmt,
        page=page,
        page_size=page_size,
        eager_options=(
            selectinload(Lead.source),
            selectinload(Lead.lead_owner),
            selectinload(Lead.customer_need),
            selectinload(Lead.interactions),
            selectinload(Lead.follow_ups),
            selectinload(Lead.lead_assignments),
        ),
    )
    items = [_serialize_lead_full(l, user_perms=user_perms) for l in rows]
    return _paginated_envelope(items, pagination)


def list_consultation_requests_paginated(
    db: Session,
    current_user: User,
    *,
    account_id: Optional[int] = None,
    lead_id: Optional[int] = None,
    source_code: Optional[str] = None,
    service_code: Optional[str] = None,
    created_from: Optional[datetime] = None,
    created_to: Optional[datetime] = None,
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    sort_by: Optional[str] = None,
    sort_order: str = "desc",
) -> dict[str, Any]:
    assert_owned_database(db)
    user_perms = _require_crm_read_permissions(
        db,
        current_user,
        required_any=("crm:lead:read_all", "crm:lead:read_owned"),
        denied_detail="Không có quyền xem lịch sử yêu cầu tư vấn CRM.",
    )
    from_u, to_u = _validate_datetime_range(created_from, created_to, "created_from/created_to")
    stmt = select(ConsultationRequest)

    if "crm:lead:read_all" in user_perms:
        if _should_apply_department_scope(db, current_user, user_perms):
            team_ids = _get_manager_team_employee_ids(db, current_user)
            if team_ids is not None:
                stmt = stmt.where(
                    ConsultationRequest.lead.has(
                        or_(
                            Lead.lead_owner_employee_id.is_(None),
                            Lead.lead_owner_employee_id.in_(sorted(team_ids)),
                        )
                    )
                )
    else:
        emp = _get_current_employee(db, current_user)
        if emp is None:
            return _paginated_envelope([], build_pagination_meta(page=page, page_size=page_size, total=0))
        stmt = stmt.where(ConsultationRequest.lead.has(Lead.lead_owner_employee_id == emp.id))

    if account_id is not None:
        stmt = stmt.where(ConsultationRequest.account_id == account_id)
    if lead_id is not None:
        stmt = stmt.where(ConsultationRequest.lead_id == lead_id)
    if source_code:
        norm_src = source_code.strip().upper()
        if norm_src not in CANONICAL_LEAD_SOURCES:
            raise HTTPException(status_code=422, detail=f"source_code không hợp lệ: {source_code}")
        stmt = stmt.where(ConsultationRequest.source.has(LeadSource.code == norm_src))
    if service_code:
        norm_svc = service_code.strip().upper()
        stmt = stmt.where(
            ConsultationRequest.selected_services.any(
                ConsultationRequestService.service_code == norm_svc
            )
        )
    if from_u is not None:
        stmt = stmt.where(ConsultationRequest.created_at >= from_u)
    if to_u is not None:
        stmt = stmt.where(ConsultationRequest.created_at <= to_u)
    if search and search.strip():
        pat = f"%{search.strip().lower()}%"
        stmt = stmt.where(
            func.lower(ConsultationRequest.request_code).like(pat)
            | func.lower(ConsultationRequest.submitted_name).like(pat)
            | func.lower(func.coalesce(ConsultationRequest.company_name, "")).like(pat)
        )

    allowlist = {
        "id": ConsultationRequest.id,
        "created_at": ConsultationRequest.created_at,
        "request_code": ConsultationRequest.request_code,
    }
    stmt = _apply_allowlisted_sort(
        stmt,
        sort_by=sort_by,
        sort_order=sort_order,
        allowlist=allowlist,
        pk_col=ConsultationRequest.id,
        default_key="id",
    )

    rows, pagination = _paginate_query(
        db,
        stmt,
        page=page,
        page_size=page_size,
        eager_options=(
            selectinload(ConsultationRequest.selected_services),
            selectinload(ConsultationRequest.lead),
            selectinload(ConsultationRequest.source),
        ),
    )

    items = [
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
            "created_at": _format_iso_utc(r.created_at),
        }
        for r in rows
    ]
    return _paginated_envelope(items, pagination)


def list_lead_interactions_paginated(
    db: Session,
    lead_id: int,
    current_user: User,
    *,
    interaction_channel: Optional[str] = None,
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    sort_by: Optional[str] = None,
    sort_order: str = "desc",
) -> dict[str, Any]:
    assert_owned_database(db)
    lead, _ = _load_and_authorize_lead(db, lead_id, current_user, for_write=False)
    stmt = select(Interaction).where(Interaction.lead_id == lead.id)
    if interaction_channel:
        stmt = stmt.where(Interaction.interaction_channel == interaction_channel.strip().upper())
    if search and search.strip():
        pat = f"%{search.strip().lower()}%"
        stmt = stmt.where(func.lower(Interaction.summary).like(pat))

    allowlist = {
        "id": Interaction.id,
        "interacted_at": Interaction.interacted_at,
        "created_at": Interaction.created_at,
    }
    stmt = _apply_allowlisted_sort(
        stmt,
        sort_by=sort_by,
        sort_order=sort_order,
        allowlist=allowlist,
        pk_col=Interaction.id,
        default_key="interacted_at",
    )
    rows, pagination = _paginate_query(db, stmt, page=page, page_size=page_size)
    return _paginated_envelope([_serialize_interaction(r) for r in rows], pagination)


def list_lead_status_histories_paginated(
    db: Session,
    lead_id: int,
    current_user: User,
    *,
    page: int = 1,
    page_size: int = 50,
    sort_order: str = "asc",
) -> dict[str, Any]:
    assert_owned_database(db)
    lead, _ = _load_and_authorize_lead(db, lead_id, current_user, for_write=False)
    stmt = select(StatusHistory).where(StatusHistory.lead_id == lead.id)
    stmt = _apply_allowlisted_sort(
        stmt,
        sort_by="id",
        sort_order=sort_order,
        allowlist={"id": StatusHistory.id, "changed_at": StatusHistory.changed_at},
        pk_col=StatusHistory.id,
        default_key="id",
    )
    rows, pagination = _paginate_query(db, stmt, page=page, page_size=page_size)
    items = [
        {
            "id": h.id,
            "lead_id": h.lead_id,
            "from_stage_code": h.from_stage_code,
            "to_stage_code": h.to_stage_code,
            "changed_by_user_id": h.changed_by_user_id,
            "is_reopen_transition": h.is_reopen_transition,
            "change_note": h.change_note,
            "changed_at": _format_iso_utc(h.changed_at),
        }
        for h in rows
    ]
    return _paginated_envelope(items, pagination)


def list_follow_ups_paginated(
    db: Session,
    current_user: User,
    *,
    lead_id: Optional[int] = None,
    assigned_employee_id: Optional[int] = None,
    status_filter: Optional[str] = None,
    priority: Optional[str] = None,
    overdue_only: bool = False,
    due_from: Optional[datetime] = None,
    due_to: Optional[datetime] = None,
    page: int = 1,
    page_size: int = 20,
    sort_by: Optional[str] = None,
    sort_order: str = "asc",
) -> dict[str, Any]:
    assert_owned_database(db)
    user_perms = _require_crm_read_permissions(
        db,
        current_user,
        required_any=("crm:lead:read_all", "crm:lead:read_owned"),
        denied_detail="Không có quyền xem danh sách Follow-up CRM.",
    )
    due_from_u, due_to_u = _validate_datetime_range(due_from, due_to, "due_from/due_to")
    now = utc_now()
    stmt = select(FollowUp)

    if "crm:lead:read_all" in user_perms:
        if _should_apply_department_scope(db, current_user, user_perms):
            team_ids = _get_manager_team_employee_ids(db, current_user)
            if team_ids is not None:
                stmt = stmt.where(FollowUp.assigned_employee_id.in_(sorted(team_ids)))
    else:
        emp = _get_current_employee(db, current_user)
        if emp is None:
            return _paginated_envelope([], build_pagination_meta(page=page, page_size=page_size, total=0))
        stmt = stmt.where(
            or_(
                FollowUp.assigned_employee_id == emp.id,
                FollowUp.lead.has(Lead.lead_owner_employee_id == emp.id),
            )
        )

    if lead_id is not None:
        stmt = stmt.where(FollowUp.lead_id == lead_id)
    if assigned_employee_id is not None:
        stmt = stmt.where(FollowUp.assigned_employee_id == assigned_employee_id)
    if status_filter:
        norm_st = status_filter.strip().upper()
        if norm_st not in CANONICAL_FOLLOW_UP_STATUSES:
            raise HTTPException(status_code=422, detail=f"status Follow-up không hợp lệ: {status_filter}")
        stmt = stmt.where(FollowUp.status == norm_st)
    if priority:
        norm_pr = priority.strip().upper()
        if norm_pr not in CANONICAL_FOLLOW_UP_PRIORITIES:
            raise HTTPException(status_code=422, detail=f"priority Follow-up không hợp lệ: {priority}")
        stmt = stmt.where(FollowUp.priority == norm_pr)
    if overdue_only:
        stmt = stmt.where(FollowUp.status == "PENDING", FollowUp.due_at < now)
    if due_from_u is not None:
        stmt = stmt.where(FollowUp.due_at >= due_from_u)
    if due_to_u is not None:
        stmt = stmt.where(FollowUp.due_at <= due_to_u)

    allowlist = {
        "id": FollowUp.id,
        "due_at": FollowUp.due_at,
        "priority": FollowUp.priority,
        "status": FollowUp.status,
        "created_at": FollowUp.created_at,
    }
    stmt = _apply_allowlisted_sort(
        stmt,
        sort_by=sort_by,
        sort_order=sort_order,
        allowlist=allowlist,
        pk_col=FollowUp.id,
        default_key="due_at",
    )

    rows, pagination = _paginate_query(
        db,
        stmt,
        page=page,
        page_size=page_size,
        eager_options=(selectinload(FollowUp.lead),),
    )
    items = [_serialize_follow_up(f, now=now) for f in rows]
    return _paginated_envelope(items, pagination)


def list_appointments_paginated(
    db: Session,
    current_user: User,
    *,
    lead_id: Optional[int] = None,
    host_employee_id: Optional[int] = None,
    status_filter: Optional[str] = None,
    meeting_format: Optional[str] = None,
    start_from: Optional[datetime] = None,
    start_to: Optional[datetime] = None,
    page: int = 1,
    page_size: int = 20,
    sort_by: Optional[str] = None,
    sort_order: str = "asc",
) -> dict[str, Any]:
    assert_owned_database(db)
    user_perms = _require_crm_read_permissions(
        db,
        current_user,
        required_any=("crm:lead:read_all", "crm:lead:read_owned"),
        denied_detail="Không có quyền xem danh sách lịch hẹn CRM.",
    )
    from_u, to_u = _validate_datetime_range(start_from, start_to, "start_from/start_to")
    stmt = select(Appointment)

    if "crm:lead:read_all" in user_perms:
        if _should_apply_department_scope(db, current_user, user_perms):
            team_ids = _get_manager_team_employee_ids(db, current_user)
            if team_ids is not None:
                stmt = stmt.where(
                    or_(
                        Appointment.host_employee_id.in_(sorted(team_ids)),
                        Appointment.lead.has(Lead.lead_owner_employee_id.in_(sorted(team_ids))),
                    )
                )
    else:
        emp = _get_current_employee(db, current_user)
        if emp is None:
            return _paginated_envelope([], build_pagination_meta(page=page, page_size=page_size, total=0))
        stmt = stmt.where(
            or_(
                Appointment.host_employee_id == emp.id,
                Appointment.lead.has(Lead.lead_owner_employee_id == emp.id),
            )
        )

    if lead_id is not None:
        stmt = stmt.where(Appointment.lead_id == lead_id)
    if host_employee_id is not None:
        stmt = stmt.where(Appointment.host_employee_id == host_employee_id)
    if status_filter:
        norm_st = status_filter.strip().upper()
        if norm_st not in CANONICAL_APPOINTMENT_STATUSES:
            raise HTTPException(status_code=422, detail=f"status Appointment không hợp lệ: {status_filter}")
        stmt = stmt.where(Appointment.status == norm_st)
    if meeting_format:
        norm_mf = meeting_format.strip().upper()
        if norm_mf not in {"ONLINE_MEETING", "IN_PERSON", "PHONE_CALL"}:
            raise HTTPException(status_code=422, detail=f"meeting_format không hợp lệ: {meeting_format}")
        stmt = stmt.where(Appointment.meeting_format == norm_mf)
    if from_u is not None:
        stmt = stmt.where(Appointment.scheduled_start_at >= from_u)
    if to_u is not None:
        stmt = stmt.where(Appointment.scheduled_start_at <= to_u)

    allowlist = {
        "id": Appointment.id,
        "scheduled_start_at": Appointment.scheduled_start_at,
        "status": Appointment.status,
        "created_at": Appointment.created_at,
    }
    stmt = _apply_allowlisted_sort(
        stmt,
        sort_by=sort_by,
        sort_order=sort_order,
        allowlist=allowlist,
        pk_col=Appointment.id,
        default_key="scheduled_start_at",
    )

    rows, pagination = _paginate_query(
        db,
        stmt,
        page=page,
        page_size=page_size,
        eager_options=(selectinload(Appointment.lead),),
    )
    items = [_serialize_appointment(a) for a in rows]
    return _paginated_envelope(items, pagination)


# 2. Role-Scoped Pure SQL CRM Dashboard Summary (Zero PII)


def get_crm_dashboard_summary_scoped(
    db: Session,
    current_user: User,
    *,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
) -> dict[str, Any]:
    """Compute role- and permission-scoped CRM KPI aggregates strictly in SQL with ZERO PII."""
    assert_owned_database(db)
    user_perms = _require_crm_read_permissions(
        db,
        current_user,
        required_any=(
            "crm:lead:read_all",
            "crm:lead:read_owned",
            "crm:account:read_all",
            "crm:account:read_owned",
        ),
        denied_detail="Bạn không có quyền truy cập CRM Dashboard Summary.",
    )

    now = utc_now()
    if date_from is None and date_to is None:
        period_to = now
        period_from = now - timedelta(days=30)
    elif date_from is not None and date_to is None:
        period_from = ensure_utc(date_from)
        period_to = now
    elif date_from is None and date_to is not None:
        period_to = ensure_utc(date_to)
        period_from = period_to - timedelta(days=30)
    else:
        period_from, period_to = _validate_datetime_range(date_from, date_to, "from/to")

    assert period_from is not None and period_to is not None
    if period_from > period_to:
        raise HTTPException(status_code=422, detail="Khoảng thời gian không hợp lệ: 'from' phải <= 'to'.")

    can_read_all_leads = "crm:lead:read_all" in user_perms
    can_read_all_accounts = "crm:account:read_all" in user_perms
    is_dept_scoped = _should_apply_department_scope(db, current_user, user_perms)
    team_ids = _get_manager_team_employee_ids(db, current_user) if is_dept_scoped else None
    emp = _get_current_employee(db, current_user)
    my_emp_id = emp.id if emp else None

    if can_read_all_leads or can_read_all_accounts:
        scope_label = "TEAM" if (is_dept_scoped and team_ids is not None) else "GLOBAL"
    else:
        scope_label = "OWNED"

    # Build SQL scope predicates (never leaking company-wide totals to SALES_STAFF)
    acc_scope_filters = [CrmAccount.is_archived.is_(False)]
    if can_read_all_accounts:
        if is_dept_scoped and team_ids is not None:
            acc_scope_filters.append(
                or_(
                    CrmAccount.account_owner_employee_id.is_(None),
                    CrmAccount.account_owner_employee_id.in_(sorted(team_ids)),
                )
            )
    else:
        if my_emp_id is not None:
            acc_scope_filters.append(CrmAccount.account_owner_employee_id == my_emp_id)
        else:
            acc_scope_filters.append(CrmAccount.id == -1)

    lead_scope_filters = [Lead.is_archived.is_(False)]
    if can_read_all_leads:
        if is_dept_scoped and team_ids is not None:
            lead_scope_filters.append(
                or_(
                    Lead.lead_owner_employee_id.is_(None),
                    Lead.lead_owner_employee_id.in_(sorted(team_ids)),
                )
            )
    else:
        if my_emp_id is not None:
            lead_scope_filters.append(Lead.lead_owner_employee_id == my_emp_id)
        else:
            lead_scope_filters.append(Lead.id == -1)

    fu_scope_filters = []
    if can_read_all_leads:
        if is_dept_scoped and team_ids is not None:
            fu_scope_filters.append(FollowUp.assigned_employee_id.in_(sorted(team_ids)))
    else:
        if my_emp_id is not None:
            fu_scope_filters.append(
                or_(
                    FollowUp.assigned_employee_id == my_emp_id,
                    FollowUp.lead.has(Lead.lead_owner_employee_id == my_emp_id),
                )
            )
        else:
            fu_scope_filters.append(FollowUp.id == -1)

    appt_scope_filters = []
    if can_read_all_leads:
        if is_dept_scoped and team_ids is not None:
            appt_scope_filters.append(
                or_(
                    Appointment.host_employee_id.in_(sorted(team_ids)),
                    Appointment.lead.has(Lead.lead_owner_employee_id.in_(sorted(team_ids))),
                )
            )
    else:
        if my_emp_id is not None:
            appt_scope_filters.append(
                or_(
                    Appointment.host_employee_id == my_emp_id,
                    Appointment.lead.has(Lead.lead_owner_employee_id == my_emp_id),
                )
            )
        else:
            appt_scope_filters.append(Appointment.id == -1)

    # Account aggregates
    acc_row = db.execute(
        select(
            func.count(CrmAccount.id).label("total_accounts"),
            func.count(CrmAccount.id).filter(CrmAccount.is_anonymized.is_(False)).label("active_accounts"),
            func.count(CrmAccount.id)
            .filter(and_(CrmAccount.created_at >= period_from, CrmAccount.created_at <= period_to))
            .label("created_in_period"),
            func.count(CrmAccount.id)
            .filter(CrmAccount.account_owner_employee_id.is_(None))
            .label("unassigned_accounts"),
            func.count(CrmAccount.id)
            .filter(CrmAccount.has_duplicate_warning.is_(True))
            .label("duplicate_warning_accounts"),
        ).where(*acc_scope_filters)
    ).one()
    total_accounts = int(acc_row.total_accounts or 0)
    active_accounts = int(acc_row.active_accounts or 0)
    accounts_created_in_period = int(acc_row.created_in_period or 0)
    unassigned_accounts = int(acc_row.unassigned_accounts or 0)
    duplicate_warning_accounts = int(acc_row.duplicate_warning_accounts or 0)

    # Lead & pipeline aggregates
    stage_rows = db.execute(
        select(
            Lead.current_stage_code,
            func.count(Lead.id).label("cnt"),
            func.coalesce(func.sum(Lead.estimated_value), 0).label("stage_val"),
        )
        .where(*lead_scope_filters)
        .group_by(Lead.current_stage_code)
    ).all()
    stage_counts: dict[str, int] = {code: 0 for code in CANONICAL_PIPELINE_STAGES}
    open_pipeline_val = 0.0
    won_value = 0.0
    for code, cnt, sval in stage_rows:
        if code in stage_counts:
            stage_counts[code] = int(cnt)
        val_f = float(sval or 0.0)
        if code == "WON":
            won_value += val_f
        elif code != "LOST":
            open_pipeline_val += val_f

    total_leads = sum(stage_counts.values())
    won_leads = stage_counts["WON"]
    lost_leads = stage_counts["LOST"]
    open_leads = total_leads - won_leads - lost_leads
    closed_total = won_leads + lost_leads
    win_rate_closed = round(won_leads / closed_total, 4) if closed_total > 0 else None

    lead_extra_row = db.execute(
        select(
            func.count(Lead.id)
            .filter(and_(Lead.created_at >= period_from, Lead.created_at <= period_to))
            .label("created_in_period"),
            func.count(Lead.id)
            .filter(Lead.lead_owner_employee_id.is_(None))
            .label("unassigned_leads"),
        ).where(*lead_scope_filters)
    ).one()
    leads_created_in_period = int(lead_extra_row.created_in_period or 0)
    unassigned_leads = int(lead_extra_row.unassigned_leads or 0)

    # Follow-up aggregates
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today_end = today_start + timedelta(days=1)

    fu_row = db.execute(
        select(
            func.count(FollowUp.id).filter(FollowUp.status == "PENDING").label("pending"),
            func.count(FollowUp.id)
            .filter(and_(FollowUp.status == "PENDING", FollowUp.due_at < now))
            .label("overdue"),
            func.count(FollowUp.id)
            .filter(
                and_(
                    FollowUp.status == "PENDING",
                    FollowUp.due_at >= today_start,
                    FollowUp.due_at < today_end,
                )
            )
            .label("due_today"),
            func.count(FollowUp.id)
            .filter(and_(FollowUp.status == "PENDING", FollowUp.due_at >= now))
            .label("upcoming"),
            func.count(FollowUp.id)
            .filter(
                and_(
                    FollowUp.status == "COMPLETED",
                    FollowUp.completed_at.is_not(None),
                    FollowUp.completed_at >= period_from,
                    FollowUp.completed_at <= period_to,
                )
            )
            .label("completed_in_period"),
        ).where(*fu_scope_filters)
    ).one()
    fu_pending = int(fu_row.pending or 0)
    fu_overdue = int(fu_row.overdue or 0)
    fu_due_today = int(fu_row.due_today or 0)
    fu_upcoming = int(fu_row.upcoming or 0)
    fu_completed_in_period = int(fu_row.completed_in_period or 0)

    # Appointment aggregates
    appt_row = db.execute(
        select(
            func.count(Appointment.id)
            .filter(
                and_(
                    Appointment.status.in_(("SCHEDULED", "RESCHEDULED")),
                    Appointment.scheduled_start_at >= now,
                )
            )
            .label("upcoming"),
            func.count(Appointment.id)
            .filter(
                and_(
                    Appointment.status == "COMPLETED",
                    Appointment.scheduled_start_at >= period_from,
                    Appointment.scheduled_start_at <= period_to,
                )
            )
            .label("completed_in_period"),
            func.count(Appointment.id)
            .filter(
                and_(
                    Appointment.status == "CANCELLED",
                    Appointment.scheduled_start_at >= period_from,
                    Appointment.scheduled_start_at <= period_to,
                )
            )
            .label("cancelled_in_period"),
        ).where(*appt_scope_filters)
    ).one()
    appt_upcoming = int(appt_row.upcoming or 0)
    appt_completed_in_period = int(appt_row.completed_in_period or 0)
    appt_cancelled_in_period = int(appt_row.cancelled_in_period or 0)

    # 5. General Contact Inquiries (only visible to `crm:lead:read_all` — ADMIN / SALES_MANAGER)
    new_contact_inquiries: Optional[int] = None
    if can_read_all_leads:
        new_contact_inquiries = int(
            db.scalar(
                select(func.count(ContactInquiry.id)).where(ContactInquiry.status == "NEW")
            )
            or 0
        )

    return {
        "success": True,
        "data": {
            "scope": scope_label,
            "period": {
                "from": period_from.isoformat(),
                "to": period_to.isoformat(),
            },
            "accounts": {
                "total_accounts": total_accounts,
                "active_accounts": active_accounts,
                "created_in_period": accounts_created_in_period,
                "unassigned_accounts": unassigned_accounts,
                "duplicate_warning_accounts": duplicate_warning_accounts,
            },
            "leads": {
                "total_leads": total_leads,
                "open_leads": open_leads,
                "created_in_period": leads_created_in_period,
                "unassigned_leads": unassigned_leads,
                "won_leads": won_leads,
                "lost_leads": lost_leads,
                "win_rate_closed": win_rate_closed,
                "total_open_pipeline_value": round(float(open_pipeline_val or 0), 2),
                "total_won_value": round(float(won_value or 0), 2),
                "by_stage": stage_counts,
            },
            "follow_ups": {
                "pending_total": fu_pending,
                "due_today": fu_due_today,
                "overdue": fu_overdue,
                "upcoming": fu_upcoming,
                "completed_in_period": fu_completed_in_period,
            },
            "appointments": {
                "upcoming_scheduled": appt_upcoming,
                "completed_in_period": appt_completed_in_period,
                "cancelled_in_period": appt_cancelled_in_period,
            },
            "contact_inquiries": {
                "new_unassigned_inquiries": new_contact_inquiries,
            },
            "notes": [
                "All KPI counts are descriptive operational SQL aggregates strictly scoped to the caller's RBAC and ownership boundaries.",
                "win_rate_closed = won_leads / (won_leads + lost_leads) when closed_total > 0, else null; does not imply causal conversion lift.",
                "CRM tables use TIMESTAMPTZ in UTC and are unaffected by DB-03 (which applies to 5 Analytics/ML columns deferred to M6.1C).",
            ],
        },
    }
