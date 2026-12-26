"""Admin IAM, User/Employee Management, RBAC & Audit Endpoints (/api/v1/admin/*) — Milestone M3."""

from __future__ import annotations

from app.core.db_ownership import assert_owned_database

from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.security import get_user_permission_codes, require_permissions
from app.db.session import get_db
from app.models.crm import User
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
from app.services.admin_service import (
    activate_user,
    anonymize_contact_pii,
    change_user_role,
    create_employee,
    create_user,
    deactivate_user,
    get_user_detail,
    list_employees,
    list_permissions,
    list_roles_with_permissions,
    list_users,
    reset_user_password,
    unlock_user_account,
    update_employee,
    update_role_permissions,
    update_user,
)
from app.services.audit_service import AuditService, extract_request_metadata

router = APIRouter(prefix="/admin", tags=["admin-iam-audit"])


# User Management (strictly `iam:user:manage` -> ADMIN)


@router.get("/users", summary="Danh sách tài khoản nhân sự nội bộ (ADMIN)")
def admin_list_users(
    role_code: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    search: Optional[str] = Query(None),
    current_user: User = Depends(require_permissions("iam:user:manage")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    _ = current_user
    return {
        "success": True,
        "data": list_users(db, role_code=role_code, is_active=is_active, search=search),
    }


@router.get("/users/{user_id}", summary="Chi tiết một tài khoản nhân sự (ADMIN)")
def admin_get_user(
    user_id: int,
    current_user: User = Depends(require_permissions("iam:user:manage")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    _ = current_user
    return {
        "success": True,
        "data": get_user_detail(db, user_id),
    }


@router.post("/users", status_code=201, summary="Tạo tài khoản nhân sự nội bộ mới (ADMIN)")
def admin_create_user(
    payload: AdminUserCreateRequest,
    request: Request,
    current_user: User = Depends(require_permissions("iam:user:manage")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": create_user(
            db,
            payload,
            actor=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.patch("/users/{user_id}", summary="Cập nhật thông tin tài khoản nhân sự (ADMIN)")
def admin_update_user(
    user_id: int,
    payload: AdminUserUpdateRequest,
    request: Request,
    current_user: User = Depends(require_permissions("iam:user:manage")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": update_user(
            db,
            user_id,
            payload,
            actor=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.patch("/users/{user_id}/role", summary="Thay đổi vai trò hợp lệ cho tài khoản nhân sự (ADMIN)")
def admin_change_user_role(
    user_id: int,
    payload: AdminUserRoleChangeRequest,
    request: Request,
    current_user: User = Depends(require_permissions("iam:user:manage")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": change_user_role(
            db,
            user_id,
            payload,
            actor=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.post("/users/{user_id}/activate", summary="Kích hoạt tài khoản nhân sự (ADMIN)")
def admin_activate_user(
    user_id: int,
    request: Request,
    current_user: User = Depends(require_permissions("iam:user:manage")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": activate_user(
            db,
            user_id,
            actor=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.post("/users/{user_id}/deactivate", summary="Vô hiệu hóa tài khoản nhân sự (ADMIN)")
def admin_deactivate_user(
    user_id: int,
    request: Request,
    current_user: User = Depends(require_permissions("iam:user:manage")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": deactivate_user(
            db,
            user_id,
            actor=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.post("/users/{user_id}/unlock", summary="Mở khóa tài khoản bị khóa do đăng nhập sai (ADMIN)")
def admin_unlock_user(
    user_id: int,
    request: Request,
    current_user: User = Depends(require_permissions("iam:user:manage")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": unlock_user_account(
            db,
            user_id,
            actor=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.post("/users/{user_id}/reset-password", summary="Đặt lại mật khẩu cho tài khoản nhân sự (ADMIN)")
def admin_reset_password(
    user_id: int,
    payload: AdminPasswordResetRequest,
    request: Request,
    current_user: User = Depends(require_permissions("iam:user:manage")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return reset_user_password(
        db,
        user_id,
        payload,
        actor=current_user,
        ip_address=ip_address,
        user_agent=user_agent,
    )


# Employee Directory & Management


@router.get("/employees", summary="Danh sách nhân viên nội bộ (ADMIN / SALES_MANAGER)")
def admin_list_employees(
    current_user: User = Depends(require_permissions("iam:employee:read")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    _ = current_user
    return {
        "success": True,
        "data": list_employees(db),
    }


@router.post("/employees", status_code=201, summary="Tạo hồ sơ nhân viên nội bộ (ADMIN)")
def admin_create_employee(
    payload: AdminEmployeeCreateRequest,
    request: Request,
    current_user: User = Depends(require_permissions("iam:employee:manage")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": create_employee(
            db,
            payload,
            actor=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.patch("/employees/{employee_id}", summary="Cập nhật hồ sơ nhân viên nội bộ (ADMIN)")
def admin_update_employee(
    employee_id: int,
    payload: AdminEmployeeUpdateRequest,
    request: Request,
    current_user: User = Depends(require_permissions("iam:employee:manage")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": update_employee(
            db,
            employee_id,
            payload,
            actor=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


# Roles & Permissions Catalog


@router.get("/roles", summary="Danh sách 4 vai trò chuẩn kèm quyền (RBAC)")
def admin_list_roles(
    current_user: User = Depends(require_permissions("iam:role:read")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    _ = current_user
    return {
        "success": True,
        "data": list_roles_with_permissions(db),
    }


@router.get("/permissions", summary="Danh mục 27 quyền chuẩn (Permissions Catalog)")
def admin_list_permissions(
    current_user: User = Depends(require_permissions("iam:role:read")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    _ = current_user
    return {
        "success": True,
        "data": list_permissions(db),
    }


@router.put("/roles/{role_id}/permissions", summary="Cập nhật danh sách quyền cho vai trò chuẩn (ADMIN)")
def admin_update_role_permissions(
    role_id: int,
    payload: RolePermissionsUpdateRequest,
    request: Request,
    current_user: User = Depends(require_permissions("iam:user:manage")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": update_role_permissions(
            db,
            role_id,
            payload,
            actor=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


# Audit Ledger (Read-Only, Scoped by `audit:log:read_all` vs `audit:log:read_crm`)


@router.get("/audit-logs", summary="Xem nhật ký kiểm toán hệ thống (ADMIN: toàn bộ; SALES_MANAGER: CRM)")
def admin_list_audit_logs(
    action: Optional[str] = Query(None),
    entity_type: Optional[str] = Query(None),
    actor_user_id: Optional[int] = Query(None),
    is_admin_override: Optional[bool] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(
        require_permissions("audit:log:read_all", "audit:log:read_crm", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    perms = get_user_permission_codes(db, current_user)
    crm_scope_only = "audit:log:read_all" not in perms
    return {
        "success": True,
        "scope": "CRM_ONLY" if crm_scope_only else "ALL",
        "data": AuditService.list_logs(
            db,
            crm_scope_only=crm_scope_only,
            action=action,
            entity_type=entity_type,
            actor_user_id=actor_user_id,
            is_admin_override=is_admin_override,
            limit=limit,
            offset=offset,
        ),
    }


# Privacy Contact Anonymization (ADMIN only)


@router.post(
    "/privacy/contacts/{contact_id}/anonymize",
    summary="Ẩn danh hóa dữ liệu cá nhân Contact theo yêu cầu bảo mật (ADMIN)",
)
def admin_anonymize_contact(
    contact_id: int,
    payload: ContactAnonymizeRequest,
    request: Request,
    current_user: User = Depends(require_permissions("privacy:contact:anonymize")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return anonymize_contact_pii(
        db,
        contact_id,
        payload,
        actor=current_user,
        ip_address=ip_address,
        user_agent=user_agent,
    )
