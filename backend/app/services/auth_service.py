"""Authentication and session lifecycle service.

Implements:
- Bcrypt password verification with timing-safe dummy check for nonexistent accounts.
- Anti-enumeration uniform error messaging on login failure, disabled account, or locked account.
- Database-backed account lockout (`users.failed_login_attempts`, `users.locked_until`)
  governed by centralized configuration (`MIP_LOGIN_MAX_FAILED_ATTEMPTS`, `MIP_ACCOUNT_LOCKOUT_MINUTES`).
- Minimal-claim JWT issuance (`sub`, `jti`, `iat`, `exp`) with DB-resolved role & permissions.
- Full AuditService integration (`LOGIN_SUCCESS`, `LOGIN_FAILED`, `ACCOUNT_LOCKED`, `ACCOUNT_UNLOCKED`).
"""

from __future__ import annotations

from app.core.db_ownership import assert_owned_database

from datetime import timedelta
import os
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.core.security import (
    commit_token_revocation,
    create_access_token,
    create_refresh_token,
    decode_access_token,
    decode_refresh_token,
    ensure_utc,
    get_user_permission_codes,
    hash_password,
    is_user_locked,
    lock_auth_user,
    revoke_all_user_refresh_sessions,
    revoke_refresh_family,
    stage_token_revocation,
    utc_now,
    verify_dummy_password,
    verify_password,
    verify_refresh_token_hash,
)
from app.models.crm import RefreshSession, Role, User
from app.schemas.iam import ChangePasswordRequest, LoginRequest, LogoutRequest, RefreshTokenRequest
from app.services.audit_service import (
    AUDIT_ACCOUNT_LOCKED,
    AUDIT_ACCOUNT_UNLOCKED,
    AUDIT_LOGIN_FAILED,
    AUDIT_LOGIN_SUCCESS,
    AUDIT_PASSWORD_CHANGED,
    AUDIT_TOKEN_REFRESHED,
    AUDIT_TOKEN_REUSE_DETECTED,
    AuditService,
)

UNIFORM_LOGIN_FAILURE_DETAIL = "Thông tin đăng nhập không hợp lệ hoặc tài khoản không đủ điều kiện truy cập."


def _get_max_failed_attempts() -> int:
    raw = os.environ.get("MIP_LOGIN_MAX_FAILED_ATTEMPTS")
    if raw and raw.isdigit() and int(raw) > 0:
        return int(raw)
    return max(1, int(settings.mip_login_max_failed_attempts))


def _get_lockout_minutes() -> int:
    raw = os.environ.get("MIP_ACCOUNT_LOCKOUT_MINUTES")
    if raw and raw.isdigit() and int(raw) > 0:
        return int(raw)
    return max(1, int(settings.mip_account_lockout_minutes))


def build_user_profile_dict(db: Session, user: User) -> dict[str, Any]:
    """Serialize current authenticated user without exposing secrets or password hashes."""
    assert_owned_database(db)
    role_obj = user.role_rel
    if role_obj is None:
        role_obj = db.scalar(select(Role).where(Role.id == user.role_id))
    emp = user.employee_profile
    permissions = sorted(get_user_permission_codes(db, user))
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "phone": user.phone,
        "role_code": user.role_code,
        "role_name": role_obj.display_name if role_obj else user.role_code,
        "is_active": user.is_active,
        "employee_id": emp.id if emp else None,
        "employee_code": emp.employee_code if emp else None,
        "permissions": permissions,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
    }


def authenticate_user(
    db: Session,
    payload: LoginRequest,
    *,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    """Authenticate an internal user with lockout enforcement and privacy-safe audit logging."""
    assert_owned_database(db)
    email_norm = payload.email.strip().lower()
    max_attempts = _get_max_failed_attempts()
    lockout_minutes = _get_lockout_minutes()

    user = db.scalar(
        select(User)
        .options(selectinload(User.role_rel), selectinload(User.employee_profile))
        .where(func.lower(User.email) == email_norm)
        .with_for_update(of=User, key_share=True)
        .execution_options(populate_existing=True)
    )

    # 1. Nonexistent account -> constant-work dummy check + independent LOGIN_FAILED audit (no email PII!)
    if user is None:
        verify_dummy_password(payload.password)
        AuditService.record_independent_event(
            db,
            actor_user_id=None,
            actor_role="ANONYMOUS",
            action=AUDIT_LOGIN_FAILED,
            entity_type="AuthSession",
            entity_id="unknown",
            new_value={"outcome": "FAILED", "reason_code": "INVALID_CREDENTIALS"},
            ip_address=None,
            user_agent=user_agent,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=UNIFORM_LOGIN_FAILURE_DETAIL,
        )

    now = utc_now()
    # 2. Auto-unlock if previous temporary lockout window has elapsed
    if user.locked_until is not None and not is_user_locked(user, now):
        prev_locked = user.locked_until.isoformat()
        user.locked_until = None
        user.failed_login_attempts = 0
        AuditService.record_event(
            db,
            actor_user_id=user.id,
            actor_role=user.role_code,
            action=AUDIT_ACCOUNT_UNLOCKED,
            entity_type="User",
            entity_id=str(user.id),
            previous_value={"locked_until": prev_locked},
            new_value={
                "locked_until": None,
                "failed_login_attempts": 0,
                "reason_code": "LOCKOUT_EXPIRED",
            },
            ip_address=ip_address,
            user_agent=user_agent,
        )
    # 3. Refuse disabled accounts (never leak account state via differing error message)
    if not user.is_active:
        verify_dummy_password(payload.password)
        AuditService.record_event(
            db,
            actor_user_id=user.id,
            actor_role=user.role_code,
            action=AUDIT_LOGIN_FAILED,
            entity_type="User",
            entity_id=str(user.id),
            new_value={"outcome": "FAILED", "reason_code": "ACCOUNT_INACTIVE", "is_active": False},
            ip_address=ip_address,
            user_agent=user_agent,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=UNIFORM_LOGIN_FAILURE_DETAIL,
        )

    # 4. Refuse currently locked accounts even if password would match
    if is_user_locked(user, now):
        verify_dummy_password(payload.password)
        AuditService.record_event(
            db,
            actor_user_id=user.id,
            actor_role=user.role_code,
            action=AUDIT_LOGIN_FAILED,
            entity_type="User",
            entity_id=str(user.id),
            new_value={
                "outcome": "FAILED",
                "reason_code": "ACCOUNT_LOCKED",
                "failed_login_attempts": user.failed_login_attempts,
                "locked_until": user.locked_until.isoformat() if user.locked_until else None,
            },
            ip_address=ip_address,
            user_agent=user_agent,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=UNIFORM_LOGIN_FAILURE_DETAIL,
        )

    # 5. Verify password hash
    if not verify_password(payload.password, user.password_hash):
        prev_attempts = int(user.failed_login_attempts or 0)
        new_attempts = prev_attempts + 1
        user.failed_login_attempts = new_attempts

        locked_now = False
        if new_attempts >= max_attempts:
            user.locked_until = now + timedelta(minutes=lockout_minutes)
            locked_now = True

        # Commit failed login counter + failure audit durably before raising HTTP 401
        AuditService.record_event(
            db,
            actor_user_id=user.id,
            actor_role=user.role_code,
            action=AUDIT_LOGIN_FAILED,
            entity_type="User",
            entity_id=str(user.id),
            previous_value={"failed_login_attempts": prev_attempts},
            new_value={
                "outcome": "FAILED",
                "reason_code": "INVALID_PASSWORD",
                "failed_login_attempts": new_attempts,
            },
            ip_address=ip_address,
            user_agent=user_agent,
        )
        if locked_now:
            AuditService.record_event(
                db,
                actor_user_id=user.id,
                actor_role=user.role_code,
                action=AUDIT_ACCOUNT_LOCKED,
                entity_type="User",
                entity_id=str(user.id),
                previous_value={"failed_login_attempts": prev_attempts, "locked_until": None},
                new_value={
                    "failed_login_attempts": new_attempts,
                    "locked_until": user.locked_until.isoformat() if user.locked_until else None,
                    "reason_code": "MAX_FAILED_ATTEMPTS_EXCEEDED",
                },
                ip_address=ip_address,
                user_agent=user_agent,
            )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=UNIFORM_LOGIN_FAILURE_DETAIL,
        )

    # 6. Successful login: reset counters, update last_login_at, issue minimal JWT + refresh session, record LOGIN_SUCCESS
    prev_attempts = int(user.failed_login_attempts or 0)
    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login_at = now
    tv = int(user.token_version or 1)

    token_info = create_access_token(user_id=user.id, token_version=tv)
    refresh_info = create_refresh_token(db, user_id=user.id, token_version=tv)

    AuditService.record_event(
        db,
        actor_user_id=user.id,
        actor_role=user.role_code,
        action=AUDIT_LOGIN_SUCCESS,
        entity_type="User",
        entity_id=str(user.id),
        previous_value={"failed_login_attempts": prev_attempts} if prev_attempts > 0 else None,
        new_value={
            "outcome": "SUCCESS",
            "role_code": user.role_code,
            "failed_login_attempts": 0,
        },
        ip_address=ip_address,
        user_agent=user_agent,
    )
    response = {
        "success": True,
        "access_token": token_info["access_token"],
        "token_type": token_info["token_type"],
        "expires_at": token_info["expires_at"],
        "refresh_token": refresh_info["refresh_token"],
        "refresh_expires_at": refresh_info["refresh_expires_at"],
        "user": build_user_profile_dict(db, user),
    }
    db.commit()
    return response


def _lock_refresh_session(db: Session, user_id: int, jti: str) -> Optional[RefreshSession]:
    return db.scalar(
        select(RefreshSession)
        .where(RefreshSession.user_id == user_id, RefreshSession.jti == jti)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def refresh_user_session(
    db: Session,
    payload: RefreshTokenRequest,
    *,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    """Rotate a valid refresh token and issue a fresh access + refresh token pair.

 Security guarantees:
 - Strictly rejects access tokens, expired tokens, tampered signatures, or unknown JTIs.
 - Detects replay/reuse of an already-rotated refresh token and revokes the entire token family.
 - Refuses inactive, locked, or token_version-mismatched users.
 - Never logs raw tokens.
    """
    assert_owned_database(db)
    decoded = decode_refresh_token(payload.refresh_token)
    jti = str(decoded["jti"])
    user_id = int(decoded["sub"])
    family_id = str(decoded["fid"])
    user = lock_auth_user(db, user_id)
    session = _lock_refresh_session(db, user_id, jti) if user is not None else None
    if user is None or session is None or session.family_id != family_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Phiên refresh token không tồn tại hoặc không hợp lệ.",
        )

    if not verify_refresh_token_hash(payload.refresh_token, session.token_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token không khớp với phiên đã đăng ký.",
        )

    # Verify JWT expiry again after waiting on the user and refresh-row locks.
    decoded = decode_refresh_token(payload.refresh_token)
    now = utc_now()
    # Replay / Reuse Detection
    if session.revoked_at is not None:
        if session.replaced_by_jti is not None:
            session.reuse_detected_at = now
            revoked_count = revoke_refresh_family(db, user_id, session.family_id, reason="TOKEN_REUSE_DETECTED")
            AuditService.record_event(
                db,
                actor_user_id=user_id,
                actor_role="AUTHENTICATED",
                action=AUDIT_TOKEN_REUSE_DETECTED,
                entity_type="RefreshSession",
                entity_id=str(user_id),
                new_value={
                    "outcome": "REVOKED",
                    "reason_code": "REFRESH_TOKEN_REUSE_DETECTED",
                    "sessions_revoked": revoked_count,
                },
                ip_address=ip_address,
                user_agent=user_agent,
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Phát hiện tái sử dụng refresh token đã xoay vòng. Toàn bộ phiên liên quan đã bị thu hồi.",
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token đã bị thu hồi.",
        )

    if ensure_utc(session.expires_at) <= ensure_utc(now):
        session.revoked_at = now
        session.revoked_reason = "EXPIRED"
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token đã hết hạn.",
        )

    if not user.is_active or is_user_locked(user, now):
        session.revoked_at = now
        session.revoked_reason = "USER_INACTIVE_OR_LOCKED"
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tài khoản không còn đủ điều kiện làm mới phiên đăng nhập.",
        )

    current_tv = int(user.token_version or 1)
    session_tv = int(session.token_version or 1)
    if session_tv != current_tv or decoded.get("tv", session_tv) != session_tv:
        revoke_refresh_family(db, user_id, session.family_id, reason="TOKEN_VERSION_MISMATCH")
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Phiên đăng nhập đã hết hiệu lực do thay đổi bảo mật. Vui lòng đăng nhập lại.",
        )

    # Rotate refresh token within the same family
    new_access = create_access_token(user_id=user.id, token_version=current_tv)
    new_refresh = create_refresh_token(
        db,
        user_id=user.id,
        token_version=current_tv,
        family_id=session.family_id,
    )
    session.revoked_at = now
    session.revoked_reason = "ROTATED"
    session.replaced_by_jti = new_refresh["jti"]

    AuditService.record_event(
        db,
        actor_user_id=user.id,
        actor_role=user.role_code,
        action=AUDIT_TOKEN_REFRESHED,
        entity_type="User",
        entity_id=str(user.id),
        new_value={"outcome": "SUCCESS", "token_version": current_tv},
        ip_address=ip_address,
        user_agent=user_agent,
    )
    response = {
        "success": True,
        "access_token": new_access["access_token"],
        "token_type": new_access["token_type"],
        "expires_at": new_access["expires_at"],
        "refresh_token": new_refresh["refresh_token"],
        "refresh_expires_at": new_refresh["refresh_expires_at"],
        "user": build_user_profile_dict(db, user),
    }
    db.commit()
    return response


def _lock_current_auth_user(db: Session, current_user: User, token: Optional[str]) -> User:
    user = lock_auth_user(db, current_user.id)
    if user is not None and user.is_active and not is_user_locked(user):
        if token is None:
            return user
        claims = decode_access_token(token, db=db)
        if str(claims.get("sub")) == str(user.id) and str(
            claims.get("tv", int(user.token_version or 1))
        ) == str(int(user.token_version or 1)):
            return user
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Phiên đăng nhập không còn hiệu lực. Vui lòng đăng nhập lại.",
    )


def change_user_password(
    db: Session,
    current_user: User,
    payload: ChangePasswordRequest,
    *,
    current_access_token: Optional[str] = None,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    """Change current user's password and immediately invalidate ALL active access & refresh sessions."""
    assert_owned_database(db)
    current_user = _lock_current_auth_user(db, current_user, current_access_token)
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Mật khẩu hiện tại không chính xác.",
        )

    if payload.confirm_new_password is not None and payload.confirm_new_password != payload.new_password:
        raise HTTPException(
            status_code=422,
            detail="Mật khẩu xác nhận không khớp với mật khẩu mới.",
        )

    if not payload.new_password.strip() or len(payload.new_password) < 8:
        raise HTTPException(
            status_code=422,
            detail="Mật khẩu mới phải có ít nhất 8 ký tự hợp lệ.",
        )

    if payload.new_password == payload.current_password or verify_password(
        payload.new_password, current_user.password_hash
    ):
        raise HTTPException(
            status_code=422,
            detail="Mật khẩu mới không được trùng với mật khẩu hiện tại.",
        )

    now = utc_now()
    prev_tv = int(current_user.token_version or 1)
    new_tv = prev_tv + 1

    current_user.password_hash = hash_password(payload.new_password)
    current_user.token_version = new_tv
    sessions_revoked = revoke_all_user_refresh_sessions(
        db, current_user.id, reason="PASSWORD_CHANGED"
    )

    AuditService.record_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role_code,
        action=AUDIT_PASSWORD_CHANGED,
        entity_type="User",
        entity_id=str(current_user.id),
        previous_value={"token_version": prev_tv},
        new_value={
            "outcome": "SUCCESS",
            "token_version": new_tv,
            "sessions_revoked": sessions_revoked,
            "reason_code": "SELF_SERVICE_PASSWORD_CHANGE",
        },
        ip_address=ip_address,
        user_agent=user_agent,
    )
    # Also persist current access token JTI in `revoked_tokens` (in addition to token_version bump)
    revoked_jti = None
    if current_access_token:
        revoked_jti = stage_token_revocation(
            current_access_token,
            db=db,
            actor_user_id=current_user.id,
            actor_role=current_user.role_code,
            reason="PASSWORD_CHANGED",
            ip_address=ip_address,
            user_agent=user_agent,
        )
    commit_token_revocation(db, revoked_jti)

    return {
        "success": True,
        "message": "Đổi mật khẩu thành công. Toàn bộ phiên đăng nhập trên mọi thiết bị đã bị thu hồi; vui lòng đăng nhập lại.",
        "sessions_revoked": sessions_revoked,
        "relogin_required": True,
        "changed_at": now.isoformat(),
    }


def logout_user_session(
    db: Session,
    current_user: User,
    *,
    access_token: Optional[str] = None,
    payload: Optional[LogoutRequest] = None,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict[str, Any]:
    """Revoke current access token and associated refresh session(s) cleanly."""
    assert_owned_database(db)
    current_user = _lock_current_auth_user(db, current_user, access_token)
    sessions_revoked = 0

    if payload is not None:
        if payload.revoke_all_sessions:
            current_user.token_version = int(current_user.token_version or 1) + 1
            sessions_revoked += revoke_all_user_refresh_sessions(
                db, current_user.id, reason="USER_LOGOUT_ALL"
            )
        elif payload.refresh_token:
            try:
                decoded = decode_refresh_token(payload.refresh_token)
            except HTTPException:
                # Never block logout of a valid access token due to an already-expired refresh token
                decoded = None
            if decoded is not None and int(decoded["sub"]) == current_user.id:
                session = _lock_refresh_session(db, current_user.id, decoded["jti"])
                current_version = int(current_user.token_version or 1)
                if (
                    session is not None
                    and session.family_id == decoded["fid"]
                    and ensure_utc(session.expires_at) > utc_now()
                    and int(session.token_version or 1) == current_version
                    and decoded.get("tv", current_version) == current_version
                    and verify_refresh_token_hash(payload.refresh_token, session.token_hash)
                ):
                    # A rotated predecessor can still identify the live family.
                    sessions_revoked += revoke_refresh_family(
                        db, current_user.id, session.family_id, reason="USER_LOGOUT"
                    )

    revoked_jti = None
    if access_token:
        revoked_jti = stage_token_revocation(
            access_token,
            db=db,
            actor_user_id=current_user.id,
            actor_role=current_user.role_code,
            reason="USER_LOGOUT",
            ip_address=ip_address,
            user_agent=user_agent,
            record_logout_audit=True,
        )
    commit_token_revocation(db, revoked_jti)

    return {
        "success": True,
        "message": "Đăng xuất và thu hồi phiên làm việc thành công.",
        "sessions_revoked": sessions_revoked,
    }
