"""Authentication, Password Hashing (Bcrypt), JWT Token Management, and DB-Backed RBAC Dependencies (M3).

Security Guarantees:
- Zero static/hardcoded fallback JWT secrets in source code; fail-closed in production.
- JWT payload contains strictly minimal claims (`sub`, `jti`, `iat`, `exp`, `type`) —
  zero password, email, phone, or sensitive PII, and backend never trusts client/token roles.
- Persistent token revocation backed by the dedicated `revoked_tokens` table (by unique `jti`).
- Centralized DB-backed RBAC dependencies: `get_current_user`, `require_roles`,
  `require_permissions` (deny-by-default via `roles` + `role_permissions` + `permissions`).
"""

from __future__ import annotations

from app.core.db_ownership import assert_owned_database
from app.core.db_preconnect import PreconnectSafetyError

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import os
import secrets
from typing import Callable, Optional
import uuid

import bcrypt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.config import resolve_app_environment, resolve_secret_value, settings
from app.db.session import get_db
from app.models.crm import (
    CANONICAL_MVP_ROLES,
    Permission,
    RefreshSession,
    RevokedToken,
    RolePermission,
    User,
)
from app.services.audit_service import (
    AUDIT_ACCESS_DENIED,
    AUDIT_LOGOUT,
    AUDIT_TOKEN_REVOKED,
    AuditService,
    extract_request_metadata,
)

JWT_ALGORITHM = settings.mip_jwt_algorithm
ACCESS_TOKEN_EXPIRE_MINUTES = settings.mip_access_token_expire_minutes
MIN_JWT_SECRET_LENGTH = 32
CANONICAL_ROLE_SET = frozenset(CANONICAL_MVP_ROLES)

DISALLOWED_PLACEHOLDER_SECRETS = frozenset(
    {
        "",
        "changeme",
        "secret",
        "default",
        "password",
        "jwt_secret",
        "your-secret-key",
        "mip-local-dev-ephemeral-jwt-signing-key-change-in-prod-2026",
    }
)

# Per-process random ephemeral key for development/testing only (never static in source)
_EPHEMERAL_DEV_SECRET: str = secrets.token_urlsafe(48)
# Process-local fast cache of revoked JTIs; persistent source of truth is `revoked_tokens` table
_REVOKED_JTIS: set[str] = set()

# Precomputed dummy bcrypt hash for timing-safe password check when account does not exist
_DUMMY_PASSWORD_HASH: str = bcrypt.hashpw(b"mip-dummy-timing-guard-2026!", bcrypt.gensalt(rounds=4)).decode("utf-8")

bearer_scheme = HTTPBearer(auto_error=False)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Normalize both timezone-aware (PostgreSQL) and naive (SQLite) datetimes to UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def is_user_locked(user: User, now: Optional[datetime] = None) -> bool:
    """Return True if the user currently has an active account lockout."""
    if user.locked_until is None:
        return False
    ref_now = now or utc_now()
    return ensure_utc(user.locked_until) > ensure_utc(ref_now)


def get_app_environment() -> str:
    """Return normalized environment mode: 'production', 'testing', or 'development'."""
    env_val = (
        os.environ.get("MIP_APP_ENV")
        or os.environ.get("APP_ENV")
        or settings.app_env
        or "development"
    ).strip().lower()
    if env_val in {"prod", "production"}:
        return "production"
    if env_val in {"test", "testing"} or os.environ.get("PYTEST_CURRENT_TEST"):
        return "testing"
    return "development"


def _resolve_and_validate_jwt_secret(*, app_env: str | None = None) -> str:
    """Resolve JWT signing secret from environment/file/settings and enforce security policy."""
    env_mode = resolve_app_environment(app_env) if app_env is not None else get_app_environment()
    raw_secret = resolve_secret_value(
        "MIP_JWT_SECRET_KEY",
        "MIP_JWT_SECRET_KEY_FILE",
        settings_value=settings.mip_jwt_secret_key,
        settings_file_value=settings.mip_jwt_secret_key_file,
    )

    if raw_secret is not None:
        cleaned = raw_secret.strip()
        if (
            cleaned.lower() in DISALLOWED_PLACEHOLDER_SECRETS
            or cleaned.lower().startswith("change_me")
            or raw_secret in DISALLOWED_PLACEHOLDER_SECRETS
        ):
            raise RuntimeError(
                "MIP_JWT_SECRET_KEY uses a disallowed default/placeholder value. "
                "Provide a unique high-entropy secret (>= 32 characters)."
            )
        if len(cleaned) < MIN_JWT_SECRET_LENGTH:
            raise RuntimeError(
                f"MIP_JWT_SECRET_KEY is too short ({len(cleaned)} chars); "
                f"minimum required length is {MIN_JWT_SECRET_LENGTH} characters."
            )
        return cleaned

    if env_mode == "production":
        raise RuntimeError(
            "CRITICAL: MIP_JWT_SECRET_KEY environment variable is required in production. "
            "Application startup refused (fail-closed)."
        )

    return _EPHEMERAL_DEV_SECRET


def resolve_optional_intake_hmac_secret(*, app_env: str | None = None) -> str | None:
    """Resolve optional `MIP_INTAKE_HMAC_SECRET` / `MIP_INTAKE_HMAC_SECRET_FILE`.

    - Returns `None` when genuinely unset so callers may fall back to the JWT secret.
    - Fails closed if a secret file is configured but missing, unreadable, or empty,
      or if both direct and `_FILE` variables are configured.
    - In `production`, rejects explicitly configured placeholder or weak (< 32 chars) values.
    """
    env_mode = resolve_app_environment(app_env) if app_env is not None else get_app_environment()
    resolved = resolve_secret_value(
        "MIP_INTAKE_HMAC_SECRET",
        "MIP_INTAKE_HMAC_SECRET_FILE",
        settings_value=settings.mip_intake_hmac_secret,
        settings_file_value=settings.mip_intake_hmac_secret_file,
    )
    if resolved is None:
        return None

    if env_mode == "production":
        lower = resolved.lower()
        if lower in DISALLOWED_PLACEHOLDER_SECRETS or lower.startswith("change_me"):
            raise RuntimeError(
                "CRITICAL: MIP_INTAKE_HMAC_SECRET uses a disallowed placeholder value in production. "
                "Provide a unique high-entropy secret (>= 32 characters)."
            )
        if len(resolved) < MIN_JWT_SECRET_LENGTH:
            raise RuntimeError(
                f"CRITICAL: MIP_INTAKE_HMAC_SECRET is too short ({len(resolved)} chars); "
                f"minimum required length in production is {MIN_JWT_SECRET_LENGTH} characters."
            )
    return resolved


def validate_security_startup(*, app_env: str | None = None) -> None:
    """Verify security configuration at application startup (fails closed in production)."""
    _resolve_and_validate_jwt_secret(app_env=app_env)
    resolve_optional_intake_hmac_secret(app_env=app_env)


def hash_password(plain_password: str) -> str:
    if not plain_password or len(plain_password) < 8:
        raise ValueError("Mật khẩu phải có ít nhất 8 ký tự.")
    rounds = 4 if os.environ.get("PYTEST_CURRENT_TEST") else 12
    salt = bcrypt.gensalt(rounds=rounds)
    return bcrypt.hashpw(plain_password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    if not plain_password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def verify_dummy_password(plain_password: str) -> None:
    """Constant-work dummy verification to reduce timing oracle on nonexistent accounts."""
    verify_password(plain_password or "x", _DUMMY_PASSWORD_HASH)


def hash_token_sha256(raw_token: str) -> str:
    """Return hex SHA-256 hash of a JWT token (raw refresh tokens are never persisted)."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_access_token(
    *,
    user_id: int,
    token_version: int = 1,
    role_code: Optional[str] = None,  # Kept optional for caller compatibility; NOT trusted or embedded as authz source
    email: Optional[str] = None,  # Kept optional for caller compatibility; NEVER embedded in JWT
    expires_delta: Optional[timedelta] = None,
) -> dict[str, str]:
    """Mint a signed HS256 access JWT containing strictly `sub`, `jti`, `tv`, `iat`, `exp`, and `type`.

    Never embeds password, email, phone, or sensitive PII in the JWT payload.
    Role and permissions are always resolved from PostgreSQL on each request.
    """
    _ = (role_code, email)
    secret = _resolve_and_validate_jwt_secret()
    now = utc_now()
    expire_minutes = int(os.environ.get("MIP_ACCESS_TOKEN_EXPIRE_MINUTES", settings.mip_access_token_expire_minutes))
    expire = now + (expires_delta or timedelta(minutes=expire_minutes))
    jti = str(uuid.uuid4())
    payload = {
        "sub": str(user_id),
        "jti": jti,
        "tv": int(token_version or 1),
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    token = jwt.encode(payload, secret, algorithm=JWT_ALGORITHM)
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_at": expire.isoformat(),
        "jti": jti,
    }


def create_refresh_token(
    db: Session,
    *,
    user_id: int,
    token_version: int = 1,
    family_id: Optional[str] = None,
    expires_delta: Optional[timedelta] = None,
) -> dict[str, str]:
    """Mint a signed HS256 refresh JWT and persist its SHA-256 hash in `refresh_sessions`."""
    assert_owned_database(db)
    secret = _resolve_and_validate_jwt_secret()
    now = utc_now()
    expire_days = int(os.environ.get("MIP_REFRESH_TOKEN_EXPIRE_DAYS", settings.mip_refresh_token_expire_days))
    expire = now + (expires_delta or timedelta(days=expire_days))
    jti = str(uuid.uuid4())
    fid = family_id or str(uuid.uuid4())
    payload = {
        "sub": str(user_id),
        "jti": jti,
        "fid": fid,
        "tv": int(token_version or 1),
        "type": "refresh",
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    token = jwt.encode(payload, secret, algorithm=JWT_ALGORITHM)
    db.add(
        RefreshSession(
            jti=jti,
            token_hash=hash_token_sha256(token),
            family_id=fid,
            user_id=user_id,
            token_version=int(token_version or 1),
            expires_at=expire,
        )
    )
    return {
        "refresh_token": token,
        "refresh_expires_at": expire.isoformat(),
        "jti": jti,
        "family_id": fid,
    }


def decode_refresh_token(token: str) -> dict:
    """Verify refresh JWT signature, algorithm, expiration, required claims, and `type == 'refresh'`."""
    secret = _resolve_and_validate_jwt_secret()
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != JWT_ALGORITHM:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Thuật toán ký refresh token không hợp lệ.",
            )
        payload = jwt.decode(
            token,
            secret,
            algorithms=[JWT_ALGORITHM],
            options={
                "require_exp": True,
                "require_iat": True,
                "require_sub": True,
            },
        )
    except HTTPException:
        raise
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token không hợp lệ hoặc đã hết hạn.",
        ) from exc

    if payload.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Loại token không hợp lệ (bắt buộc refresh token).",
        )
    jti = payload.get("jti")
    fid = payload.get("fid")
    sub = payload.get("sub")
    if not jti or not isinstance(jti, str) or not fid or not isinstance(fid, str) or not sub or not str(sub).isdigit():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token thiếu định danh hợp lệ (sub/jti/fid).",
        )
    return payload


def lock_auth_user(db: Session, user_id: int) -> Optional[User]:
    """Reload and lock the user before reading or changing refresh-session state."""
    assert_owned_database(db)
    return db.scalar(
        select(User)
        .where(User.id == user_id)
        # PostgreSQL FOR NO KEY UPDATE serializes auth writers without
        # conflicting with unrelated foreign-key references to the user.
        .with_for_update(of=User, key_share=True)
        .execution_options(populate_existing=True)
    )


def revoke_all_user_refresh_sessions(db: Session, user_id: int, *, reason: str) -> int:
    """Stage revocation of the user's active refresh sessions under the user lock."""
    assert_owned_database(db)
    now = utc_now()
    active_sessions = db.scalars(
        select(RefreshSession).where(
            RefreshSession.user_id == user_id,
            RefreshSession.revoked_at.is_(None),
        ).order_by(RefreshSession.id).with_for_update().execution_options(populate_existing=True)
    ).all()
    for sess in active_sessions:
        sess.revoked_at = now
        sess.revoked_reason = reason
    return len(active_sessions)


def revoke_refresh_family(db: Session, user_id: int, family_id: str, *, reason: str) -> int:
    """Stage revocation of this user's active family under the user lock."""
    assert_owned_database(db)
    now = utc_now()
    active_sessions = db.scalars(
        select(RefreshSession).where(
            RefreshSession.user_id == user_id,
            RefreshSession.family_id == family_id,
            RefreshSession.revoked_at.is_(None),
        ).order_by(RefreshSession.id).with_for_update().execution_options(populate_existing=True)
    ).all()
    for sess in active_sessions:
        sess.revoked_at = now
        sess.revoked_reason = reason
    return len(active_sessions)


def verify_refresh_token_hash(raw_token: str, stored_hash: str) -> bool:
    """Constant-time comparison between raw refresh token SHA-256 and stored hash."""
    return hmac.compare_digest(hash_token_sha256(raw_token), stored_hash)


def revoke_token(
    token: str,
    db: Optional[Session] = None,
    *,
    actor_user_id: Optional[int] = None,
    actor_role: str = "AUTHENTICATED",
    reason: str = "USER_LOGOUT",
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
    record_logout_audit: bool = False,
) -> bool:
    """Commit a standalone access-token revocation and its audit."""
    if db is None:
        raise PreconnectSafetyError("Token revocation requires a database transaction.")
    jti = stage_token_revocation(
        token, db, actor_user_id=actor_user_id, actor_role=actor_role, reason=reason,
        ip_address=ip_address, user_agent=user_agent, record_logout_audit=record_logout_audit,
    )
    if jti is not None:
        commit_token_revocation(db, jti)
    return jti is not None


def stage_token_revocation(
    token: str,
    db: Session,
    *,
    actor_user_id: Optional[int] = None,
    actor_role: str = "AUTHENTICATED",
    reason: str = "USER_LOGOUT",
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
    record_logout_audit: bool = False,
) -> Optional[str]:
    """Stage the JWT denylist entry and audit in the caller's transaction."""
    assert_owned_database(db)
    secret = _resolve_and_validate_jwt_secret()
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != JWT_ALGORITHM:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Thuật toán ký JWT không hợp lệ.",
            )
        payload = jwt.decode(
            token,
            secret,
            algorithms=[JWT_ALGORITHM],
            options={"verify_exp": False, "require_sub": True},
        )
    except HTTPException:
        raise
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token không hợp lệ, không thể thu hồi.",
        ) from exc

    jti = payload.get("jti")
    sub = payload.get("sub")
    if not jti or not sub or not str(sub).isdigit():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token thiếu định danh hợp lệ (sub/jti).",
        )
    token_user_id = int(sub)
    if actor_user_id is not None and token_user_id != actor_user_id and actor_role.upper() != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Không được phép thu hồi token của người dùng khác.",
        )

    exp_ts = payload.get("exp")
    if isinstance(exp_ts, (int, float)):
        expires_at = datetime.fromtimestamp(exp_ts, tz=timezone.utc)
    else:
        expires_at = utc_now() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)

    # Serialize standalone revocations too. Select only the key so an already
    # locked caller's pending User changes are not refreshed out of its Session.
    db.scalar(select(User.id).where(User.id == token_user_id).with_for_update(key_share=True))

    existing = db.scalar(select(RevokedToken).where(RevokedToken.jti == str(jti)))
    if existing is not None:
        return None

    db.add(
        RevokedToken(
            jti=str(jti),
            user_id=token_user_id,
            revoked_reason=reason,
            expires_at=expires_at,
        )
    )
    AuditService.record_event(
        db,
        actor_user_id=actor_user_id if actor_user_id is not None else token_user_id,
        actor_role=actor_role,
        action=AUDIT_TOKEN_REVOKED,
        entity_type="RevokedToken",
        entity_id=str(token_user_id),
        new_value={"revoked_reason": reason, "outcome": "REVOKED"},
        ip_address=ip_address,
        user_agent=user_agent,
    )
    if record_logout_audit:
        AuditService.record_event(
            db,
            actor_user_id=actor_user_id if actor_user_id is not None else token_user_id,
            actor_role=actor_role,
            action=AUDIT_LOGOUT,
            entity_type="User",
            entity_id=str(token_user_id),
            new_value={"outcome": "SUCCESS"},
            ip_address=ip_address,
            user_agent=user_agent,
        )
    return str(jti)


def commit_token_revocation(db: Session, jti: Optional[str]) -> None:
    """Publish the local denylist entry only after the database commit succeeds."""
    db.commit()
    if jti is not None:
        _REVOKED_JTIS.add(jti)


def decode_access_token(token: str, db: Optional[Session] = None) -> dict:
    """Verify JWT signature, algorithm, expiration, required claims, and revocation status."""
    assert_owned_database(db)
    secret = _resolve_and_validate_jwt_secret()
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != JWT_ALGORITHM:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Thuật toán ký JWT không hợp lệ.",
            )
        payload = jwt.decode(
            token,
            secret,
            algorithms=[JWT_ALGORITHM],
            options={
                "require_exp": True,
                "require_iat": True,
                "require_sub": True,
            },
        )
    except HTTPException:
        raise
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token không hợp lệ hoặc đã hết hạn.",
        ) from exc

    if payload.get("type") != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Loại token không hợp lệ (chỉ chấp nhận access token).",
        )

    jti = payload.get("jti")
    if not jti or not isinstance(jti, str):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token thiếu định danh phiên (jti).",
        )

    if jti in _REVOKED_JTIS:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Phiên đăng nhập đã bị thu hồi (logged out).",
        )

    if db is not None:
        revoked_in_db = db.scalar(select(RevokedToken.id).where(RevokedToken.jti == jti))
        if revoked_in_db is not None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Phiên đăng nhập đã bị thu hồi (logged out).",
            )

    return payload


def get_user_permission_codes(db: Session, user: User) -> set[str]:
    """Resolve the active permission codes for a user strictly from the database.

    Memoizes permissions within the current request's SQLAlchemy Session
 (`db.info`) when no RolePermission/Permission/User mutations are pending in the session,
 eliminating duplicate permission queries between `require_permissions()` and CRM services
 with zero cross-request caching.
    """
    assert_owned_database(db)
    cache_key = (user.id, user.role_id)
    has_pending_rbac_mutation = any(
        isinstance(obj, (RolePermission, Permission, User))
        for obj in (*db.new, *db.dirty, *db.deleted)
    )
    perm_cache: dict[tuple[int, int], frozenset[str]] = db.info.setdefault("_mip_req_role_perms", {})
    if not has_pending_rbac_mutation and cache_key in perm_cache:
        return set(perm_cache[cache_key])

    rows = db.scalars(
        select(Permission.code)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .where(RolePermission.role_id == user.role_id)
    ).all()
    resolved = frozenset(rows)
    if not has_pending_rbac_mutation:
        perm_cache[cache_key] = resolved
    return set(resolved)


def get_optional_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> Optional[User]:
    assert_owned_database(db)
    if credentials is None or not credentials.credentials:
        return None
    payload = decode_access_token(credentials.credentials, db=db)
    user_id_str = payload.get("sub")
    if not user_id_str or not str(user_id_str).isdigit():
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token thiếu định danh người dùng.")

    # Eager-load role_rel and employee_profile in a single LEFT OUTER JOIN query.
    user = db.scalar(
        select(User)
        .options(joinedload(User.role_rel), joinedload(User.employee_profile))
        .where(User.id == int(user_id_str))
    )
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tài khoản không tồn tại hoặc không hợp lệ.",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tài khoản đã bị vô hiệu hóa.",
        )
    if is_user_locked(user):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tài khoản hiện đang bị khóa tạm thời.",
        )
    if user.role_code.upper() not in CANONICAL_ROLE_SET:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Vai trò tài khoản không hợp lệ.",
        )
    if user.role_rel is not None and user.role_rel.code.upper() != user.role_code.upper():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Thông tin vai trò tài khoản không nhất quán.",
        )
    token_tv = payload.get("tv")
    if token_tv is not None:
        try:
            if int(token_tv) != int(user.token_version or 1):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Phiên đăng nhập đã hết hiệu lực do thay đổi bảo mật. Vui lòng đăng nhập lại.",
                )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Thông tin phiên token không hợp lệ.",
            ) from exc
    return user


def get_current_user(
    user: Optional[User] = Depends(get_optional_current_user),
) -> User:
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Yêu cầu đăng nhập để thực hiện thao tác này.",
        )
    return user


def require_roles(*allowed_roles: str) -> Callable:
    """Centralized role guard using the database-backed user role (deny-by-default)."""
    allowed_set = {r.strip().upper() for r in allowed_roles if r.strip()}

    def dependency(
        request: Request,
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> User:
        assert_owned_database(db)
        if current_user.role_code.upper() not in allowed_set:
            ip_addr, ua = extract_request_metadata(request)
            AuditService.record_independent_event(
                db,
                actor_user_id=current_user.id,
                actor_role=current_user.role_code,
                action=AUDIT_ACCESS_DENIED,
                entity_type="Endpoint",
                entity_id=f"{request.method}:{request.url.path}",
                new_value={
                    "http_method": request.method,
                    "http_path": request.url.path,
                    "required_roles": sorted(allowed_set),
                    "outcome": "DENIED",
                },
                ip_address=ip_addr,
                user_agent=ua,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Bạn không có quyền truy cập tài nguyên này.",
            )
        return current_user

    return dependency


def require_permissions(*required_permissions: str, require_all: bool = True) -> Callable:
    """Centralized permission guard backed by `roles` -> `role_permissions` -> `permissions`."""
    required_set = {p.strip() for p in required_permissions if p.strip()}

    def dependency(
        request: Request,
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> User:
        assert_owned_database(db)
        if not required_set:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cấu hình phân quyền không hợp lệ (deny-by-default).",
            )
        user_perms = get_user_permission_codes(db, current_user)
        authorized = required_set.issubset(user_perms) if require_all else bool(required_set.intersection(user_perms))
        if not authorized:
            ip_addr, ua = extract_request_metadata(request)
            AuditService.record_independent_event(
                db,
                actor_user_id=current_user.id,
                actor_role=current_user.role_code,
                action=AUDIT_ACCESS_DENIED,
                entity_type="Endpoint",
                entity_id=f"{request.method}:{request.url.path}",
                new_value={
                    "http_method": request.method,
                    "http_path": request.url.path,
                    "required_permissions": sorted(required_set),
                    "outcome": "DENIED",
                },
                ip_address=ip_addr,
                user_agent=ua,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Bạn không có đủ quyền (permission) để thực hiện thao tác này.",
            )
        return current_user

    return dependency
