"""Authentication & Session Management Endpoints (/api/v1/auth/*).

Strict Product Boundaries:
- Internal enterprise staff login only (`POST /api/v1/auth/login`).
- Public self-registration (`/auth/register`) and Customer Portal are permanently retired.
- Role is resolved strictly from PostgreSQL (`users` + `roles` + `role_permissions`),
  never accepted from client payloads.
- Refresh token rotation + replay/reuse detection (`POST /api/v1/auth/refresh`),
  self-service password change with immediate all-session invalidation (`POST /api/v1/auth/change-password`),
  and refresh-aware logout (`POST /api/v1/auth/logout`).
"""

from __future__ import annotations

from app.core.db_ownership import assert_owned_database

from typing import Optional

from fastapi import APIRouter, Body, Depends, Request
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.core.security import bearer_scheme, get_current_user
from app.db.session import get_db
from app.models.crm import User
from app.schemas.iam import (
    AuthLoginResponse,
    AuthMeResponse,
    AuthRefreshResponse,
    ChangePasswordRequest,
    ChangePasswordResponse,
    LoginRequest,
    LogoutRequest,
    LogoutResponse,
    RefreshTokenRequest,
)
from app.services.audit_service import extract_request_metadata
from app.services.auth_service import (
    authenticate_user,
    build_user_profile_dict,
    change_user_password,
    logout_user_session,
    refresh_user_session,
)

router = APIRouter(prefix="/auth", tags=["authentication"])


@router.post(
    "/login",
    response_model=AuthLoginResponse,
    summary="Đăng nhập nội bộ và nhận JWT Access Token kèm Refresh Token",
)
def login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return authenticate_user(
        db,
        payload,
        ip_address=ip_address,
        user_agent=user_agent,
    )


@router.post(
    "/refresh",
    response_model=AuthRefreshResponse,
    summary="Xoay vòng Refresh Token và cấp mới Access Token (AUTH-01)",
)
def refresh_token(
    payload: RefreshTokenRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return refresh_user_session(
        db,
        payload,
        ip_address=ip_address,
        user_agent=user_agent,
    )


@router.post(
    "/change-password",
    response_model=ChangePasswordResponse,
    summary="Tự đổi mật khẩu và thu hồi toàn bộ phiên đăng nhập hiện có (AUTH-01)",
)
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return change_user_password(
        db,
        current_user,
        payload,
        current_access_token=credentials.credentials if credentials else None,
        ip_address=ip_address,
        user_agent=user_agent,
    )


@router.post(
    "/logout",
    response_model=LogoutResponse,
    summary="Đăng xuất và thu hồi phiên JWT / Refresh Session hiện tại",
)
def logout(
    request: Request,
    payload: Optional[LogoutRequest] = Body(default=None),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return logout_user_session(
        db,
        current_user,
        access_token=credentials.credentials if credentials else None,
        payload=payload,
        ip_address=ip_address,
        user_agent=user_agent,
    )


@router.get(
    "/me",
    response_model=AuthMeResponse,
    summary="Thông tin người dùng hiện tại, vai trò và danh sách quyền (RBAC)",
)
def read_me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return {
        "success": True,
        "data": build_user_profile_dict(db, current_user),
    }
