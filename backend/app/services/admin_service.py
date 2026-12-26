"""Admin IAM, user/employee management, RBAC, and privacy service.

Strictly enforces:
- Canonical 4-role catalog (`ADMIN`, `SALES_MANAGER`, `SALES_STAFF`, `MARKETING_ANALYST`) — never creates ad-hoc roles/permissions.
- Zero `password_hash` exposure in responses or audit logs.
- Atomic AuditService event logging in the same DB transaction as every IAM state mutation.
- Guardrails against invalid state transitions, self-deactivation, and removing the last active ADMIN.
"""

from __future__ import annotations

from app.core.db_ownership import assert_owned_database

from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.security import (
    get_user_permission_codes,
    hash_password,
    is_user_locked,
    lock_auth_user,
    revoke_all_user_refresh_sessions,
)
from app.models.crm import (
    AccountAssignment,
    Appointment,
    ConsultationRequest,
    Contact,
    CrmAccount,
    CustomerNeed,
    CustomerNeedHistory,
    Employee,
    FollowUp,
    Interaction,
    Lead,
    LeadAssignment,
    Permission,
    Role,
    RolePermission,
    StatusHistory,
    User,
    sanitize_override_reason,
)
from app.schemas.iam import (
    AdminEmployeeCreateRequest,
    AdminEmployeeUpdateRequest,
    AdminPasswordResetRequest,
    AdminUserCreateRequest,
    AdminUserRoleChangeRequest,
    AdminUserUpdateRequest,
    ContactAnonymizeRequest,
    RolePermissionsUpdateRequest,
)
from app.services.audit_service import (
    AUDIT_ACCOUNT_UNLOCKED,
    AUDIT_EMPLOYEE_CREATED,
    AUDIT_EMPLOYEE_UPDATED,
    AUDIT_PASSWORD_RESET,
    AUDIT_PRIVACY_CONTACT_ANONYMIZED,
    AUDIT_ROLE_PERMISSION_CHANGED,
    AUDIT_USER_ACTIVATED,
    AUDIT_USER_CREATED,
    AUDIT_USER_DEACTIVATED,
    AUDIT_USER_ROLE_CHANGED,
    AUDIT_USER_UPDATED,
    AuditService,
)

CORE_ADMIN_PROTECTED_PERMISSIONS: frozenset[str] = frozenset(
    {
        "iam:user:manage",
        "iam:role:read",
        "audit:log:read_all",
    }
)


def _serialize_user_admin(db: Session, user: User) -> dict[str, Any]:
    assert_owned_database(db)
    emp = user.employee_profile
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "phone": user.phone,
        "role_id": user.role_id,
        "role_code": user.role_code,
        "role_name": user.role_rel.display_name if user.role_rel else user.role_code,
        "is_active": user.is_active,
        "is_locked": is_user_locked(user),
        "failed_login_attempts": user.failed_login_attempts,
        "locked_until": user.locked_until.isoformat() if user.locked_until else None,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        "employee_id": emp.id if emp else None,
        "employee_code": emp.employee_code if emp else None,
        "permissions": sorted(get_user_permission_codes(db, user)),
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "updated_at": user.updated_at.isoformat() if user.updated_at else None,
    }


def _serialize_employee(emp: Employee) -> dict[str, Any]:
    return {
        "id": emp.id,
        "user_id": emp.user_id,
        "employee_code": emp.employee_code,
        "full_name": emp.full_name,
        "email": emp.user.email if emp.user else None,
        "role_code": emp.user.role_code if emp.user else None,
        "department": emp.department,
        "job_title": emp.job_title,
        "phone": emp.phone,
        "max_active_leads": emp.max_active_leads,
        "is_available": emp.is_available,
        "is_active": emp.is_active,
        "created_at": emp.created_at.isoformat() if emp.created_at else None,
    }


def _count_active_admins(db: Session, *, exclude_user_id: Optional[int] = None) -> int:
    assert_owned_database(db)
    stmt = select(func.count(User.id)).where(
        User.role_code == "ADMIN",
        User.is_active.is_(True),
    )
    if exclude_user_id is not None:
        stmt = stmt.where(User.id != exclude_user_id)
    return int(db.scalar(stmt) or 0)


# User Management (ADMIN only)


def list_users(
    db: Session,
    *,
    role_code: Optional[str] = None,
    is_active: Optional[bool] = None,
    search: Optional[str] = None,
) -> list[dict[str, Any]]:
    assert_owned_database(db)
    stmt = (
        select(User)
        .options(selectinload(User.role_rel), selectinload(User.employee_profile))
        .order_by(User.id.asc())
    )
    if role_code:
        stmt = stmt.where(User.role_code == role_code.strip().upper())
    if is_active is not None:
        stmt = stmt.where(User.is_active.is_(is_active))
    if search and search.strip():
        pat = f"%{search.strip().lower()}%"
        stmt = stmt.where(func.lower(User.email).like(pat) | func.lower(User.full_name).like(pat))
    users = db.scalars(stmt).all()
    return [_serialize_user_admin(db, u) for u in users]


def get_user_detail(db: Session, user_id: int) -> dict[str, Any]:
    assert_owned_database(db)
    user = db.scalar(
        select(User)
        .options(selectinload(User.role_rel), selectinload(User.employee_profile))
        .where(User.id == user_id)
    )
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tài khoản người dùng.")
    return _serialize_user_admin(db, user)


def create_user(
    db: Session,
    payload: AdminUserCreateRequest,
    *,
    actor: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    email_norm = payload.email.strip().lower()
    existing = db.scalar(select(User).where(func.lower(User.email) == email_norm))
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email đã tồn tại trong hệ thống.")

    role_obj = db.scalar(select(Role).where(Role.code == payload.role_code))
    if role_obj is None:
        raise HTTPException(
            status_code=422,
            detail=f"Vai trò '{payload.role_code}' không tồn tại trong danh mục vai trò chuẩn.",
        )

    try:
        pw_hash = hash_password(payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    user = User(
        email=email_norm,
        password_hash=pw_hash,
        full_name=payload.full_name.strip(),
        phone=payload.phone.strip() if payload.phone else None,
        role_id=role_obj.id,
        role_code=role_obj.code,
        is_active=payload.is_active,
    )
    db.add(user)
    db.flush()

    created_emp: Optional[Employee] = None
    if payload.create_employee_profile:
        if not payload.employee_code or not payload.department or not payload.job_title:
            raise HTTPException(
                status_code=422,
                detail="Khi tạo kèm hồ sơ nhân viên, bắt buộc nhập employee_code, department và job_title.",
            )
        dup_emp = db.scalar(
            select(Employee).where(func.lower(Employee.employee_code) == payload.employee_code.strip().lower())
        )
        if dup_emp is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Mã nhân viên (employee_code) đã tồn tại.")
        created_emp = Employee(
            user_id=user.id,
            employee_code=payload.employee_code.strip().upper(),
            full_name=user.full_name,
            department=payload.department.strip(),
            job_title=payload.job_title.strip(),
            phone=user.phone,
            max_active_leads=payload.max_active_leads,
            is_available=True,
            is_active=payload.is_active,
        )
        db.add(created_emp)
        db.flush()

    AuditService.record_event(
        db,
        actor_user_id=actor.id,
        actor_role=actor.role_code,
        action=AUDIT_USER_CREATED,
        entity_type="User",
        entity_id=str(user.id),
        new_value={
            "id": user.id,
            "role_id": user.role_id,
            "role_code": user.role_code,
            "is_active": user.is_active,
            "employee_code": created_emp.employee_code if created_emp else None,
            "changed_pii_or_freetext_fields": ["email", "full_name"] + (["phone"] if user.phone else []),
        },
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    return get_user_detail(db, user.id)


def update_user(
    db: Session,
    user_id: int,
    payload: AdminUserUpdateRequest,
    *,
    actor: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    user = db.scalar(
        select(User)
        .options(selectinload(User.role_rel), selectinload(User.employee_profile))
        .where(User.id == user_id)
    )
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tài khoản người dùng.")

    changed_fields: list[str] = []
    if payload.full_name is not None and payload.full_name.strip() != user.full_name:
        user.full_name = payload.full_name.strip()
        changed_fields.append("full_name")
        if user.employee_profile is not None:
            user.employee_profile.full_name = user.full_name
    if payload.phone is not None:
        cleaned_phone = payload.phone.strip() or None
        if cleaned_phone != user.phone:
            user.phone = cleaned_phone
            changed_fields.append("phone")
            if user.employee_profile is not None:
                user.employee_profile.phone = cleaned_phone

    if not changed_fields:
        return _serialize_user_admin(db, user)

    AuditService.record_event(
        db,
        actor_user_id=actor.id,
        actor_role=actor.role_code,
        action=AUDIT_USER_UPDATED,
        entity_type="User",
        entity_id=str(user.id),
        new_value={
            "id": user.id,
            "changed_pii_or_freetext_fields": sorted(changed_fields),
        },
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    return get_user_detail(db, user.id)


def change_user_role(
    db: Session,
    user_id: int,
    payload: AdminUserRoleChangeRequest,
    *,
    actor: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    user = db.scalar(
        select(User)
        .options(selectinload(User.role_rel), selectinload(User.employee_profile))
        .where(User.id == user_id)
    )
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tài khoản người dùng.")

    new_role = db.scalar(select(Role).where(Role.code == payload.role_code))
    if new_role is None:
        raise HTTPException(status_code=422, detail=f"Vai trò '{payload.role_code}' không tồn tại.")

    if user.role_code == new_role.code:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Tài khoản hiện đã thuộc vai trò '{new_role.code}'.",
        )

    if user.role_code == "ADMIN" and new_role.code != "ADMIN":
        if _count_active_admins(db, exclude_user_id=user.id) == 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Không thể hạ quyền tài khoản ADMIN hoạt động cuối cùng của hệ thống.",
            )

    prev_role_id = user.role_id
    prev_role_code = user.role_code
    user.role_id = new_role.id
    user.role_code = new_role.code

    AuditService.record_event(
        db,
        actor_user_id=actor.id,
        actor_role=actor.role_code,
        action=AUDIT_USER_ROLE_CHANGED,
        entity_type="User",
        entity_id=str(user.id),
        previous_value={"role_id": prev_role_id, "role_code": prev_role_code},
        new_value={"role_id": new_role.id, "role_code": new_role.code},
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    return get_user_detail(db, user.id)


def activate_user(
    db: Session,
    user_id: int,
    *,
    actor: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    user = db.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tài khoản người dùng.")
    if user.is_active:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Tài khoản hiện đã ở trạng thái kích hoạt.")

    user.is_active = True
    user.failed_login_attempts = 0
    user.locked_until = None

    AuditService.record_event(
        db,
        actor_user_id=actor.id,
        actor_role=actor.role_code,
        action=AUDIT_USER_ACTIVATED,
        entity_type="User",
        entity_id=str(user.id),
        previous_value={"is_active": False},
        new_value={"is_active": True, "failed_login_attempts": 0, "locked_until": None},
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    return get_user_detail(db, user.id)


def deactivate_user(
    db: Session,
    user_id: int,
    *,
    actor: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    user = lock_auth_user(db, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tài khoản người dùng.")
    if user.id == actor.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Quản trị viên không thể tự vô hiệu hóa chính tài khoản của mình.",
        )
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Tài khoản hiện đã bị vô hiệu hóa.")
    if user.role_code == "ADMIN" and _count_active_admins(db, exclude_user_id=user.id) == 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Không thể vô hiệu hóa tài khoản ADMIN hoạt động cuối cùng của hệ thống.",
        )

    user.is_active = False
    user.token_version = int(user.token_version or 1) + 1
    revoke_all_user_refresh_sessions(db, user.id, reason="USER_DEACTIVATED")
    AuditService.record_event(
        db,
        actor_user_id=actor.id,
        actor_role=actor.role_code,
        action=AUDIT_USER_DEACTIVATED,
        entity_type="User",
        entity_id=str(user.id),
        previous_value={"is_active": True},
        new_value={"is_active": False},
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    return get_user_detail(db, user.id)


def unlock_user_account(
    db: Session,
    user_id: int,
    *,
    actor: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    user = db.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tài khoản người dùng.")
    if not is_user_locked(user) and int(user.failed_login_attempts or 0) == 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Tài khoản hiện không bị khóa.",
        )

    prev_attempts = int(user.failed_login_attempts or 0)
    prev_locked = user.locked_until.isoformat() if user.locked_until else None
    user.failed_login_attempts = 0
    user.locked_until = None

    AuditService.record_event(
        db,
        actor_user_id=actor.id,
        actor_role=actor.role_code,
        action=AUDIT_ACCOUNT_UNLOCKED,
        entity_type="User",
        entity_id=str(user.id),
        previous_value={"failed_login_attempts": prev_attempts, "locked_until": prev_locked},
        new_value={"failed_login_attempts": 0, "locked_until": None, "reason_code": "ADMIN_MANUAL_UNLOCK"},
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    return get_user_detail(db, user.id)


def reset_user_password(
    db: Session,
    user_id: int,
    payload: AdminPasswordResetRequest,
    *,
    actor: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    user = lock_auth_user(db, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tài khoản người dùng.")

    try:
        user.password_hash = hash_password(payload.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    user.failed_login_attempts = 0
    user.locked_until = None
    user.token_version = int(user.token_version or 1) + 1
    revoke_all_user_refresh_sessions(db, user.id, reason="ADMIN_PASSWORD_RESET")

    AuditService.record_event(
        db,
        actor_user_id=actor.id,
        actor_role=actor.role_code,
        action=AUDIT_PASSWORD_RESET,
        entity_type="User",
        entity_id=str(user.id),
        new_value={
            "id": user.id,
            "failed_login_attempts": 0,
            "locked_until": None,
            "outcome": "SUCCESS",
        },
        ip_address=ip_address,
        user_agent=user_agent,
    )
    response = {"success": True, "user_id": user.id, "message": "Đặt lại mật khẩu thành công."}
    db.commit()
    return response


# Employee Management


def list_employees(db: Session) -> list[dict[str, Any]]:
    assert_owned_database(db)
    rows = db.scalars(select(Employee).options(selectinload(Employee.user)).order_by(Employee.id.asc())).all()
    return [_serialize_employee(emp) for emp in rows]


def create_employee(
    db: Session,
    payload: AdminEmployeeCreateRequest,
    *,
    actor: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    user = db.scalar(select(User).where(User.id == payload.user_id))
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tài khoản User liên kết.")
    if db.scalar(select(Employee).where(Employee.user_id == user.id)) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Tài khoản User này đã có hồ sơ nhân viên.")
    if db.scalar(select(Employee).where(func.lower(Employee.employee_code) == payload.employee_code.strip().lower())) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Mã nhân viên đã tồn tại.")

    emp = Employee(
        user_id=user.id,
        employee_code=payload.employee_code.strip().upper(),
        full_name=(payload.full_name or user.full_name).strip(),
        department=payload.department.strip(),
        job_title=payload.job_title.strip(),
        phone=(payload.phone or user.phone),
        max_active_leads=payload.max_active_leads,
        is_available=payload.is_available,
        is_active=True,
    )
    db.add(emp)
    db.flush()

    AuditService.record_event(
        db,
        actor_user_id=actor.id,
        actor_role=actor.role_code,
        action=AUDIT_EMPLOYEE_CREATED,
        entity_type="Employee",
        entity_id=str(emp.id),
        new_value={
            "id": emp.id,
            "employee_code": emp.employee_code,
            "department": emp.department,
            "job_title": emp.job_title,
            "max_active_leads": emp.max_active_leads,
            "is_available": emp.is_available,
            "is_active": emp.is_active,
        },
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    emp_loaded = db.scalar(select(Employee).options(selectinload(Employee.user)).where(Employee.id == emp.id))
    return _serialize_employee(emp_loaded)


def update_employee(
    db: Session,
    employee_id: int,
    payload: AdminEmployeeUpdateRequest,
    *,
    actor: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    emp = db.scalar(select(Employee).options(selectinload(Employee.user)).where(Employee.id == employee_id))
    if emp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy hồ sơ nhân viên.")

    prev_vals: dict[str, Any] = {}
    new_vals: dict[str, Any] = {}

    for attr in ("department", "job_title", "max_active_leads", "is_available", "is_active"):
        val = getattr(payload, attr)
        if val is not None:
            cleaned = val.strip() if isinstance(val, str) else val
            old_val = getattr(emp, attr)
            if cleaned != old_val:
                prev_vals[attr] = old_val
                new_vals[attr] = cleaned
                setattr(emp, attr, cleaned)

    pii_changed: list[str] = []
    if payload.full_name is not None and payload.full_name.strip() != emp.full_name:
        emp.full_name = payload.full_name.strip()
        pii_changed.append("full_name")
    if payload.phone is not None and payload.phone.strip() != emp.phone:
        emp.phone = payload.phone.strip() or None
        pii_changed.append("phone")

    if pii_changed:
        new_vals["changed_pii_or_freetext_fields"] = sorted(pii_changed)

    if prev_vals or new_vals:
        AuditService.record_event(
            db,
            actor_user_id=actor.id,
            actor_role=actor.role_code,
            action=AUDIT_EMPLOYEE_UPDATED,
            entity_type="Employee",
            entity_id=str(emp.id),
            previous_value=prev_vals or None,
            new_value=new_vals or None,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        db.commit()
    return _serialize_employee(emp)


# Roles & Permissions Governance


def list_roles_with_permissions(db: Session) -> list[dict[str, Any]]:
    assert_owned_database(db)
    roles = db.scalars(
        select(Role)
        .options(selectinload(Role.role_permissions).selectinload(RolePermission.permission))
        .order_by(Role.id.asc())
    ).all()
    return [
        {
            "id": r.id,
            "code": r.code,
            "display_name": r.display_name,
            "description": r.description,
            "is_system_role": r.is_system_role,
            "permissions": sorted(rp.permission.code for rp in r.role_permissions if rp.permission is not None),
        }
        for r in roles
    ]


def list_permissions(db: Session) -> list[dict[str, Any]]:
    assert_owned_database(db)
    perms = db.scalars(select(Permission).order_by(Permission.module.asc(), Permission.code.asc())).all()
    return [
        {
            "id": p.id,
            "code": p.code,
            "module": p.module,
            "description": p.description,
        }
        for p in perms
    ]


def update_role_permissions(
    db: Session,
    role_id: int,
    payload: RolePermissionsUpdateRequest,
    *,
    actor: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    assert_owned_database(db)
    role = db.scalar(
        select(Role)
        .options(selectinload(Role.role_permissions).selectinload(RolePermission.permission))
        .where(Role.id == role_id)
    )
    if role is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy vai trò.")

    requested_codes = sorted({c.strip() for c in payload.permission_codes if c.strip()})
    valid_perms = db.scalars(select(Permission).where(Permission.code.in_(requested_codes))).all()
    valid_by_code = {p.code: p for p in valid_perms}
    unknown_codes = sorted(set(requested_codes) - set(valid_by_code.keys()))
    if unknown_codes:
        raise HTTPException(
            status_code=422,
            detail=f"Danh sách quyền chứa mã không thuộc danh mục chuẩn: {unknown_codes}",
        )

    if role.code == "ADMIN":
        missing_core = sorted(CORE_ADMIN_PROTECTED_PERMISSIONS - set(requested_codes))
        if missing_core:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Không thể gỡ các quyền quản trị cốt lõi khỏi vai trò ADMIN: {missing_core}",
            )

    if role.code == "MARKETING_ANALYST":
        crm_forbidden = sorted(c for c in requested_codes if c.startswith("crm:"))
        if crm_forbidden:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Kiến trúc bảo mật cấm cấp quyền CRM cho MARKETING_ANALYST: {crm_forbidden}",
            )

    prev_codes = sorted(rp.permission.code for rp in role.role_permissions if rp.permission is not None)
    if prev_codes == requested_codes:
        return {
            "id": role.id,
            "code": role.code,
            "display_name": role.display_name,
            "permissions": requested_codes,
        }

    # Replace role_permissions cleanly
    for rp in list(role.role_permissions):
        db.delete(rp)
    db.flush()

    for code in requested_codes:
        db.add(RolePermission(role_id=role.id, permission_id=valid_by_code[code].id))
    db.flush()

    AuditService.record_event(
        db,
        actor_user_id=actor.id,
        actor_role=actor.role_code,
        action=AUDIT_ROLE_PERMISSION_CHANGED,
        entity_type="Role",
        entity_id=str(role.id),
        previous_value={"code": role.code, "permission_codes": prev_codes},
        new_value={"code": role.code, "permission_codes": requested_codes},
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    return {
        "id": role.id,
        "code": role.code,
        "display_name": role.display_name,
        "permissions": requested_codes,
    }


# Contact Privacy Anonymization (Baseline Section 11.2 & 11.3)


def anonymize_contact_pii(
    db: Session,
    contact_id: int,
    payload: ContactAnonymizeRequest,
    *,
    actor: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    """Atomically scrub formal and free-text PII across all linked CRM tables without mutating audit_logs."""
    assert_owned_database(db)
    scrubbed_reason = sanitize_override_reason(payload.erasure_reason) or ""
    if len(scrubbed_reason) < 15:
        raise HTTPException(
            status_code=422,
            detail="erasure_reason sau khi loại bỏ PII phải có tối thiểu 15 ký tự.",
        )

    contact = db.scalar(select(Contact).where(Contact.id == contact_id))
    if contact is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Contact.")

    account = db.scalar(select(CrmAccount).where(CrmAccount.id == contact.account_id))
    prev_email = contact.normalized_email
    prev_phone = contact.normalized_phone

    # 1. Scrub Contact
    contact.full_name = f"ANONYMIZED_CONTACT_{contact.id}"
    contact.email = None
    contact.normalized_email = None
    contact.phone = None
    contact.normalized_phone = None
    contact.job_title = None
    contact.is_anonymized = True

    # 2. Scrub Account if INDIVIDUAL or all contacts anonymized
    if account is not None:
        other_active_contacts = db.scalar(
            select(func.count(Contact.id)).where(
                Contact.account_id == account.id,
                Contact.id != contact.id,
                Contact.is_anonymized.is_(False),
            )
        )
        if account.account_type == "INDIVIDUAL" or (other_active_contacts or 0) == 0:
            account.account_name = f"ANONYMIZED_ACCOUNT_{account.id}"
            account.tax_id = None
            account.website_url = None
            account.normalized_primary_email = None
            account.normalized_primary_phone = None
            account.duplicate_warning_notes = None
            account.is_anonymized = True
        else:
            if prev_email and account.normalized_primary_email == prev_email:
                account.normalized_primary_email = None
            if prev_phone and account.normalized_primary_phone == prev_phone:
                account.normalized_primary_phone = None
            account.duplicate_warning_notes = None

        for aa in db.scalars(select(AccountAssignment).where(AccountAssignment.account_id == account.id)).all():
            aa.assignment_reason = "[ANONYMIZED]"

    # 3. Scrub Leads, ConsultationRequests, Needs, NeedHistories, Interactions, FollowUps, Appointments, StatusHistories, LeadAssignments
    leads = db.scalars(select(Lead).where(Lead.primary_contact_id == contact.id)).all()
    lead_ids = [lead.id for lead in leads]
    for lead in leads:
        lead.title = f"Anonymized Opportunity #{lead.lead_code}"
        lead.source_detail = None
        if lead.lost_reason is not None:
            lead.lost_reason = "[ANONYMIZED]"
        lead.duplicate_warning_notes = None

    for req in db.scalars(select(ConsultationRequest).where(ConsultationRequest.contact_id == contact.id)).all():
        req.submitted_name = "ANONYMIZED"
        req.submitted_email = f"anonymized_{req.id}@redacted.invalid"
        req.submitted_phone = None
        if account is not None and account.account_type == "INDIVIDUAL":
            req.company_name = None
        req.client_ip_hash = None
        req.message = "[REDACTED PER PRIVACY ERASURE REQUEST]"
        req.referrer_url = None
        req.is_anonymized = True

    if lead_ids:
        for need in db.scalars(select(CustomerNeed).where(CustomerNeed.lead_id.in_(lead_ids))).all():
            need.pain_points = "[ANONYMIZED]"
            need.internal_qualification_notes = "[ANONYMIZED]"
        for nh in db.scalars(select(CustomerNeedHistory).where(CustomerNeedHistory.lead_id.in_(lead_ids))).all():
            snap = dict(nh.snapshot_payload or {})
            snap["pain_points"] = "[ANONYMIZED]"
            snap["internal_qualification_notes"] = "[ANONYMIZED]"
            nh.snapshot_payload = snap
            nh.change_summary = "[ANONYMIZED]"
        for inter in db.scalars(
            select(Interaction).where((Interaction.lead_id.in_(lead_ids)) | (Interaction.contact_id == contact.id))
        ).all():
            inter.summary = "[ANONYMIZED INTERACTION]"
            inter.internal_notes = None
        for fu in db.scalars(select(FollowUp).where(FollowUp.lead_id.in_(lead_ids))).all():
            fu.task_title = f"Anonymized Follow-Up Task #{fu.id}"
            fu.task_notes = None
        for ap in db.scalars(
            select(Appointment).where((Appointment.lead_id.in_(lead_ids)) | (Appointment.contact_id == contact.id))
        ).all():
            ap.meeting_link_or_location = None
            ap.agenda_notes = "[ANONYMIZED]"
            ap.internal_notes = None
        for sh in db.scalars(select(StatusHistory).where(StatusHistory.lead_id.in_(lead_ids))).all():
            sh.change_note = "[ANONYMIZED]"
        for la in db.scalars(select(LeadAssignment).where(LeadAssignment.lead_id.in_(lead_ids))).all():
            la.assignment_reason = "[ANONYMIZED]"

    # 4. Append-only audit entry (zero modification to historical audit_logs rows)
    AuditService.record_event(
        db,
        actor_user_id=actor.id,
        actor_role=actor.role_code,
        action=AUDIT_PRIVACY_CONTACT_ANONYMIZED,
        entity_type="Contact",
        entity_id=str(contact.id),
        new_value={"is_anonymized": True, "outcome": "SUCCESS"},
        override_reason=scrubbed_reason,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()

    return {
        "success": True,
        "contact_id": contact.id,
        "account_id": contact.account_id,
        "anonymized_lead_count": len(lead_ids),
        "is_anonymized": True,
    }
