"""Centralized Audit Service for Marketing Intelligence Platform (M3).

Responsibilities:
- Single reusable entry point for all Auth, IAM, RBAC, Admin Override, and CRM audit logging.
- Enforces Dual-Gate Privacy Filtering via `AuditLog.build_sanitized(...)`:
  * Gate 1: Denylist of secret keys (`password`, `token`, `secret`, `jti`, etc.) -> `"[REDACTED]"`.
  * Gate 2: Allowlist of operational non-PII fields (`AUDITABLE_VALUE_FIELDS_ALLOWLIST`).
  * Gate 3: All other PII / free-text keys emit field names only (`changed_pii_or_freetext_fields`),
    never raw values and never unsalted hashes.
- Transaction Integrity:
  * `record_event(db, ...)` attaches to the caller's database transaction so rollbacks roll back
    the corresponding audit row atomically.
  * `record_independent_event(db, ...)` commits in an isolated transaction so security events
    (`LOGIN_FAILED`, `ACCOUNT_LOCKED`, `ACCESS_DENIED`) survive HTTP 401/403 exceptions.
- Immutability: strictly append-only (`INSERT` and `SELECT` only).
"""

from __future__ import annotations

from app.core.db_ownership import assert_owned_database

from typing import Any, Optional

from fastapi import HTTPException, Request, status
from sqlalchemy import Connection, Engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.models.crm import (
    AuditLog,
    User,
    sanitize_override_reason,
)

# Canonical Audit Action Constants

# Authentication Events
AUDIT_LOGIN_SUCCESS = "LOGIN_SUCCESS"
AUDIT_LOGIN_FAILED = "LOGIN_FAILED"
AUDIT_LOGOUT = "LOGOUT"
AUDIT_TOKEN_REVOKED = "TOKEN_REVOKED"
AUDIT_TOKEN_REFRESHED = "TOKEN_REFRESHED"
AUDIT_TOKEN_REUSE_DETECTED = "TOKEN_REUSE_DETECTED"
AUDIT_PASSWORD_CHANGED = "PASSWORD_CHANGED"
AUDIT_ACCOUNT_LOCKED = "ACCOUNT_LOCKED"
AUDIT_ACCOUNT_UNLOCKED = "ACCOUNT_UNLOCKED"

# IAM Events
AUDIT_USER_CREATED = "USER_CREATED"
AUDIT_USER_UPDATED = "USER_UPDATED"
AUDIT_USER_ACTIVATED = "USER_ACTIVATED"
AUDIT_USER_DEACTIVATED = "USER_DEACTIVATED"
AUDIT_USER_ROLE_CHANGED = "USER_ROLE_CHANGED"
AUDIT_PASSWORD_RESET = "PASSWORD_RESET"
AUDIT_ROLE_CREATED = "ROLE_CREATED"
AUDIT_ROLE_UPDATED = "ROLE_UPDATED"
AUDIT_ROLE_PERMISSION_CHANGED = "ROLE_PERMISSION_CHANGED"
AUDIT_EMPLOYEE_CREATED = "EMPLOYEE_CREATED"
AUDIT_EMPLOYEE_UPDATED = "EMPLOYEE_UPDATED"
AUDIT_PRIVACY_CONTACT_ANONYMIZED = "PRIVACY_CONTACT_ANONYMIZED"

# Authorization / Administrative Events
AUDIT_ACCESS_DENIED = "ACCESS_DENIED"
AUDIT_ADMIN_OVERRIDE = "ADMIN_OVERRIDE"

# CRM Operational Events (M3 & M4)
AUDIT_CONSULTATION_REQUEST_RECEIVED = "CONSULTATION_REQUEST_RECEIVED"
AUDIT_ACCOUNT_CREATED = "ACCOUNT_CREATED"
AUDIT_ACCOUNT_ASSIGNED = "ACCOUNT_ASSIGNED"
AUDIT_ACCOUNT_UPDATED = "ACCOUNT_UPDATED"
AUDIT_CONTACT_CREATED = "CONTACT_CREATED"
AUDIT_CONTACT_UPDATED = "CONTACT_UPDATED"
AUDIT_LEAD_CREATED = "LEAD_CREATED"
AUDIT_LEAD_ASSIGNED = "LEAD_ASSIGNED"
AUDIT_LEAD_UPDATED = "LEAD_UPDATED"
AUDIT_LEAD_STAGE_CHANGED = "LEAD_STAGE_CHANGED"
AUDIT_LEAD_STAGE_WON = "LEAD_STAGE_WON"
AUDIT_LEAD_STAGE_LOST = "LEAD_STAGE_LOST"
AUDIT_LEAD_REOPENED = "LEAD_REOPENED"
AUDIT_CUSTOMER_NEED_CREATED = "CUSTOMER_NEED_CREATED"
AUDIT_CUSTOMER_NEED_UPDATED = "CUSTOMER_NEED_UPDATED"
AUDIT_INTERACTION_CREATED = "INTERACTION_CREATED"
AUDIT_INTERACTION_UPDATED = "INTERACTION_UPDATED"
AUDIT_FOLLOW_UP_CREATED = "FOLLOW_UP_CREATED"
AUDIT_FOLLOW_UP_UPDATED = "FOLLOW_UP_UPDATED"
AUDIT_FOLLOW_UP_COMPLETED = "FOLLOW_UP_COMPLETED"
AUDIT_FOLLOW_UP_CANCELLED = "FOLLOW_UP_CANCELLED"
AUDIT_APPOINTMENT_CREATED = "APPOINTMENT_CREATED"
AUDIT_APPOINTMENT_UPDATED = "APPOINTMENT_UPDATED"
AUDIT_APPOINTMENT_CANCELLED = "APPOINTMENT_CANCELLED"
AUDIT_CONTACT_INQUIRY_RECEIVED = "CONTACT_INQUIRY_RECEIVED"
AUDIT_CONTACT_INQUIRY_UPDATED = "CONTACT_INQUIRY_UPDATED"
AUDIT_DATASET_IMPORTED = "DATASET_IMPORTED"

CRM_AUDIT_ENTITY_TYPES: frozenset[str] = frozenset(
    {
        "CrmAccount",
        "Contact",
        "ContactInquiry",
        "Lead",
        "ConsultationRequest",
        "CustomerNeed",
        "AccountAssignment",
        "LeadAssignment",
        "StatusHistory",
        "Interaction",
        "FollowUp",
        "Appointment",
    }
)


def extract_request_metadata(request: Optional[Request]) -> tuple[Optional[str], Optional[str]]:
    """Extract client IP address (trusted-proxy validated) and User-Agent without inspecting body."""
    if request is None:
        return None, None
    from app.services.public_intake_guard_service import resolve_trusted_client_ip

    ip_address = resolve_trusted_client_ip(request)
    if ip_address:
        ip_address = ip_address[:45]
    user_agent = request.headers.get("user-agent")
    if user_agent:
        user_agent = user_agent[:500]
    return ip_address, user_agent


class AuditService:
    """Centralized, privacy-preserving, transaction-aware Audit Service."""

    @staticmethod
    def record_event(
        db: Session,
        *,
        actor_user_id: Optional[int],
        actor_role: str,
        action: str,
        entity_type: str,
        entity_id: str | int,
        previous_value: Optional[dict[str, Any]] = None,
        new_value: Optional[dict[str, Any]] = None,
        is_admin_override: bool = False,
        override_reason: Optional[str] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> AuditLog:
        """Append a sanitized AuditLog entry inside the caller's active transaction.

        Caller controls `db.commit()` / `db.rollback()`, guaranteeing atomic consistency
        between the business state mutation and its audit record.
        """
        assert_owned_database(db)
        entry = AuditLog.build_sanitized(
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id),
            previous_value=previous_value,
            new_value=new_value,
            is_admin_override=is_admin_override,
            override_reason=override_reason,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        db.add(entry)
        db.flush()
        return entry

    @staticmethod
    def record_independent_event(
        db: Session,
        *,
        actor_user_id: Optional[int],
        actor_role: str,
        action: str,
        entity_type: str,
        entity_id: str | int,
        previous_value: Optional[dict[str, Any]] = None,
        new_value: Optional[dict[str, Any]] = None,
        is_admin_override: bool = False,
        override_reason: Optional[str] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> AuditLog:
        """Commit a security audit event in an isolated transaction.

        Used for `LOGIN_FAILED`, `ACCOUNT_LOCKED`, and `ACCESS_DENIED` events so they are
        durably persisted even when the request aborts with HTTP 401/403.
        """
        assert_owned_database(db)
        entry = AuditLog.build_sanitized(
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id),
            previous_value=previous_value,
            new_value=new_value,
            is_admin_override=is_admin_override,
            override_reason=override_reason,
            ip_address=ip_address,
            user_agent=user_agent,
        )

        bind = db.get_bind()
        engine: Optional[Engine] = None
        if isinstance(bind, Engine):
            engine = bind
        elif isinstance(bind, Connection):
            engine = bind.engine

        # Use a dedicated session when an independent engine connection is available
        # (PostgreSQL or file-backed DB). Note: for SQLite in-memory StaticPool, a second
        # session shares the same underlying connection, so commit cleanly without clobbering
        # an unrelated caller transaction when possible.
        if engine is not None and engine.dialect.name != "sqlite":
            from app.db.session import independent_runtime_session
            with independent_runtime_session(db) as independent_session:
                independent_session.add(entry)
                independent_session.commit()
                independent_session.refresh(entry)
                return entry

        # SQLite fallback (in-memory or test file)
        db.add(entry)
        db.commit()
        db.refresh(entry)
        return entry

    @staticmethod
    def validate_admin_override(
        current_user: User,
        *,
        is_admin_override: bool,
        override_reason: Optional[str],
        user_perms: Optional[set[str]] = None,
    ) -> str:
        """Validate emergency override on CRM mutations using canonical permission `crm:admin:emergency_override`.

        Users holding `crm:admin:emergency_override` without standard CRM write permissions have NO
        default CRM write privilege; any emergency write MUST explicitly pass `is_admin_override=True`
        and a substantive `override_reason` (>= configured min length).
        """
        if user_perms is not None:
            if "crm:admin:emergency_override" not in user_perms:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Không có quyền (crm:admin:emergency_override) để thực hiện cơ chế Admin Override.",
                )
        elif current_user.role_code.upper() != "ADMIN":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Chỉ tài khoản có quyền Admin Override mới được thực hiện thao tác này.",
            )
        if not is_admin_override:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "ADMIN không có quyền chỉnh sửa trực tiếp dữ liệu CRM mặc định. "
                    "Bắt buộc bật cờ is_admin_override=true và cung cấp override_reason hợp lệ."
                ),
            )
        cleaned = (override_reason or "").strip()
        min_len = settings.mip_admin_override_min_reason_length
        if len(cleaned) < min_len:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Cơ chế Admin Override bắt buộc phải có lý do cụ thể (override_reason tối thiểu {min_len} ký tự)."
                ),
            )
        scrubbed = sanitize_override_reason(cleaned) or ""
        if len(scrubbed) < min_len:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"override_reason sau khi loại bỏ PII phải đạt tối thiểu {min_len} ký tự."
                ),
            )
        return scrubbed

    @staticmethod
    def serialize(entry: AuditLog) -> dict[str, Any]:
        return {
            "id": entry.id,
            "actor_user_id": entry.actor_user_id,
            "actor_role": entry.actor_role,
            "action": entry.action,
            "entity_type": entry.entity_type,
            "entity_id": entry.entity_id,
            "previous_value": entry.previous_value,
            "new_value": entry.new_value,
            "is_admin_override": entry.is_admin_override,
            "override_reason": entry.override_reason,
            "ip_address": entry.ip_address,
            "user_agent": entry.user_agent,
            "created_at": entry.created_at.isoformat() if entry.created_at else None,
        }

    @staticmethod
    def list_logs(
        db: Session,
        *,
        crm_scope_only: bool = False,
        action: Optional[str] = None,
        entity_type: Optional[str] = None,
        actor_user_id: Optional[int] = None,
        is_admin_override: Optional[bool] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        assert_owned_database(db)
        stmt = select(AuditLog).order_by(AuditLog.id.desc())
        if crm_scope_only:
            stmt = stmt.where(AuditLog.entity_type.in_(sorted(CRM_AUDIT_ENTITY_TYPES)))
        if action:
            stmt = stmt.where(AuditLog.action == action.strip().upper())
        if entity_type:
            stmt = stmt.where(AuditLog.entity_type == entity_type.strip())
        if actor_user_id is not None:
            stmt = stmt.where(AuditLog.actor_user_id == actor_user_id)
        if is_admin_override is not None:
            stmt = stmt.where(AuditLog.is_admin_override.is_(is_admin_override))
        stmt = stmt.offset(max(offset, 0)).limit(min(max(limit, 1), 200))
        rows = db.scalars(stmt).all()
        return [AuditService.serialize(row) for row in rows]
