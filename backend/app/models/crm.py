"""SQLAlchemy 2.0 ORM Models for Domains B1 (IAM), B2 (CRM), B3 (Sales Ops), and B4 (Audit).

Implements the PostgreSQL IAM & CRM schema (part of the 33-table NTX database architecture, Alembic 0001-0005).
`docs/TASK_FINAL_ARCHITECTURE_BASELINE.md`
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
import re
from typing import Any, Optional

import sqlalchemy as sa
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

JSONBType = JSONB().with_variant(sa.JSON(), "sqlite")
BigIntPKType = BigInteger().with_variant(Integer, "sqlite")

# Canonical Catalogs & Constants (Frozen Architecture Sections 3, 5, 6, 11)

CANONICAL_MVP_ROLES: tuple[str, ...] = (
    "ADMIN",
    "SALES_MANAGER",
    "SALES_STAFF",
    "MARKETING_ANALYST",
)

CANONICAL_LEAD_SOURCES: tuple[str, ...] = (
    "WEBSITE",
    "FACEBOOK",
    "ZALO",
    "WHATSAPP",
    "PHONE",
    "EMAIL",
    "REFERRAL",
    "PARTNER",
    "EVENT",
    "OUTBOUND",
    "DIRECT",
    "OTHER",
)

CANONICAL_SERVICES: tuple[str, ...] = (
    "PAID_ADS",
    "MARKETING_ANALYTICS",
    "DIGITAL_MARKETING",
    "DIGITAL_TRANSFORMATION",
    "WEB_DESIGN",
    "LOCAL_SEO_MAPS",
    "CONTENT_SOCIAL",
    "INFLUENCER_KOL",
    "EMAIL_AUTOMATION",
)

CANONICAL_PIPELINE_STAGES: tuple[str, ...] = (
    "NEW_LEAD",
    "CONTACTED",
    "QUALIFIED",
    "CONSULTATION",
    "PROPOSAL",
    "NEGOTIATION",
    "WON",
    "LOST",
)

TERMINAL_PIPELINE_STAGES: frozenset[str] = frozenset({"WON", "LOST"})

CANONICAL_ACCOUNT_TYPES: tuple[str, ...] = ("INDIVIDUAL", "BUSINESS", "PARTNER")
CANONICAL_CREATION_MODES: tuple[str, ...] = ("PUBLIC_FORM", "SALES_MANUAL", "SYSTEM_MIGRATION")
CANONICAL_FOLLOW_UP_PRIORITIES: tuple[str, ...] = ("LOW", "MEDIUM", "HIGH", "URGENT")
CANONICAL_FOLLOW_UP_STATUSES: tuple[str, ...] = ("PENDING", "COMPLETED", "CANCELLED")
CANONICAL_APPOINTMENT_STATUSES: tuple[str, ...] = (
    "SCHEDULED",
    "COMPLETED",
    "CANCELLED",
    "RESCHEDULED",
    "NO_SHOW",
)
CANONICAL_CONTACT_INQUIRY_STATUSES: tuple[str, ...] = (
    "NEW",
    "IN_REVIEW",
    "RESPONDED",
    "CLOSED",
    "SPAM",
)

# Dual-Gate Audit Privacy Policy (Frozen Architecture Section 11.1)

SECRET_KEYS_DENYLIST: frozenset[str] = frozenset(
    {
        "password",
        "password_hash",
        "hashed_password",
        "old_password",
        "new_password",
        "token",
        "access_token",
        "refresh_token",
        "secret",
        "api_key",
        "authorization",
        "cookie",
        "jwt",
        "jti",
        "jti_secret",
    }
)

AUDITABLE_VALUE_FIELDS_ALLOWLIST: frozenset[str] = frozenset(
    {
        # IAM & Governance
        "id",
        "code",
        "role_id",
        "role_code",
        "permission_code",
        "is_active",
        "is_available",
        "is_system_role",
        "department",
        "job_title",
        "max_active_leads",
        "failed_login_attempts",
        "locked_until",
        "outcome",
        "reason_code",
        "revoked_reason",
        "permission_codes",
        "override_action",
        "http_method",
        "http_path",
        "required_roles",
        "required_permissions",
        "changed_fields",
        "employee_code",
        "token_version",
        "sessions_revoked",
        "inquiry_code",
        "dataset_import_id",
        "dataset_version",
        "source_sha256",
        "campaign_count",
        "weekly_row_count",
        # CRM & Sales Ops Non-PII Operational State
        "account_code",
        "account_type",
        "account_owner_employee_id",
        "industry",
        "company_size_hint",
        "monthly_budget_hint",
        "has_duplicate_warning",
        "is_archived",
        "is_anonymized",
        "is_primary",
        "lead_code",
        "account_id",
        "primary_contact_id",
        "source_id",
        "source_code",
        "creation_mode",
        "current_stage_id",
        "current_stage_code",
        "lead_owner_employee_id",
        "estimated_value",
        "budget_range_hint",
        "reopened_count",
        "closed_at",
        "request_code",
        "service_id",
        "service_code",
        "privacy_consent_accepted",
        "version_number",
        "primary_objective",
        "interested_service_codes_json",
        "target_channels_json",
        "estimated_weekly_budget_min",
        "estimated_weekly_budget_max",
        "timeline_expectation",
        "interaction_channel",
        "priority",
        "status",
        "meeting_format",
        "scheduled_start_at",
        "scheduled_end_at",
        "due_at",
        "completed_at",
        "previous_owner_employee_id",
        "new_owner_employee_id",
        "from_stage_code",
        "to_stage_code",
        "is_reopen_transition",
        # Analytics & ML Registry
        "dataset_version",
        "source_sha256",
        "campaign_count",
        "weekly_row_count",
        "model_version",
        "artifact_sha256",
        "metadata_sha256",
        "is_active_runtime",
    }
)

_EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_PATTERN = re.compile(r"(?:\+?\d[\d\s\-().]{6,}\d)")


def _is_secret_key(key: str) -> bool:
    norm = key.strip().lower()
    if norm in SECRET_KEYS_DENYLIST:
        return True
    return any(tok in norm for tok in ("password", "secret", "token", "api_key", "cookie", "authorization"))


def sanitize_override_reason(reason: Optional[str]) -> Optional[str]:
    """Scrub accidental email addresses or phone numbers from admin override reasons."""
    if reason is None:
        return None
    scrubbed = _EMAIL_PATTERN.sub("[EMAIL_REDACTED]", reason.strip())
    scrubbed = _PHONE_PATTERN.sub("[PHONE_REDACTED]", scrubbed)
    return scrubbed


def _sanitize_scalar_or_collection(value: Any) -> Any:
    """Recursively sanitize nested dicts/lists so secrets or raw PII never slip through."""
    if isinstance(value, dict):
        return sanitize_audit_delta_payload(value)
    if isinstance(value, (list, tuple)):
        return [_sanitize_scalar_or_collection(item) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, str):
        scrubbed = _EMAIL_PATTERN.sub("[EMAIL_REDACTED]", value)
        scrubbed = _PHONE_PATTERN.sub("[PHONE_REDACTED]", scrubbed)
        return scrubbed
    return value


def sanitize_audit_delta_payload(payload: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """Enforce Dual-Gate Audit Privacy Filtering (Section 11.1):

    1. Secret keys are unconditionally replaced with `"[REDACTED]"`.
    2. Allowlisted operational non-PII keys retain their sanitized values.
    3. All other keys (formal PII or free-text fields) have their raw values suppressed
       and only their field names recorded in `changed_pii_or_freetext_fields`.
       Never emits `pii_sha256_prefix` or unsalted hashes of email/phone.
    """
    if payload is None:
        return None
    sanitized: dict[str, Any] = {}
    pii_or_freetext_fields: list[str] = []

    for key, value in payload.items():
        norm_key = str(key).strip()
        lower_key = norm_key.lower()
        if lower_key == "changed_pii_or_freetext_fields" and isinstance(value, list):
            for field_name in value:
                pii_or_freetext_fields.append(str(field_name).strip())
        elif _is_secret_key(lower_key):
            sanitized[norm_key] = "[REDACTED]"
        elif lower_key in AUDITABLE_VALUE_FIELDS_ALLOWLIST:
            sanitized[norm_key] = _sanitize_scalar_or_collection(value)
        else:
            pii_or_freetext_fields.append(norm_key)

    if pii_or_freetext_fields:
        existing = sanitized.get("changed_pii_or_freetext_fields")
        merged = set(existing) if isinstance(existing, list) else set()
        merged.update(pii_or_freetext_fields)
        sanitized["changed_pii_or_freetext_fields"] = sorted(merged)

    return sanitized


# Domain B1: Identity & Access Management (IAM) — 6 Physical Tables


class Role(Base):
    __tablename__ = "roles"
    __table_args__ = (
        CheckConstraint(
            "code IN ('ADMIN', 'SALES_MANAGER', 'SALES_STAFF', 'MARKETING_ANALYST')",
            name="ck_roles_canonical_mvp_code",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_system_role: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=sa.true(), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    users: Mapped[list["User"]] = relationship("User", back_populates="role_rel")
    role_permissions: Mapped[list["RolePermission"]] = relationship(
        "RolePermission", back_populates="role", cascade="all, delete-orphan"
    )


class Permission(Base):
    __tablename__ = "permissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(80), unique=True, index=True, nullable=False)
    module: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    role_permissions: Mapped[list["RolePermission"]] = relationship(
        "RolePermission", back_populates="permission", cascade="all, delete-orphan"
    )


class RolePermission(Base):
    __tablename__ = "role_permissions"
    __table_args__ = (
        UniqueConstraint("role_id", "permission_id", name="uq_role_permissions_pair"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    role_id: Mapped[int] = mapped_column(
        ForeignKey("roles.id", ondelete="CASCADE"), index=True, nullable=False
    )
    permission_id: Mapped[int] = mapped_column(
        ForeignKey("permissions.id", ondelete="CASCADE"), index=True, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    role: Mapped["Role"] = relationship("Role", back_populates="role_permissions")
    permission: Mapped["Permission"] = relationship("Permission", back_populates="role_permissions")


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role_code IN ('ADMIN', 'SALES_MANAGER', 'SALES_STAFF', 'MARKETING_ANALYST')",
            name="ck_users_valid_mvp_role_code",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    role_id: Mapped[int] = mapped_column(
        ForeignKey("roles.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    role_code: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=sa.true(), nullable=False
    )
    failed_login_attempts: Mapped[int] = mapped_column(
        Integer, default=0, server_default=sa.text("0"), nullable=False
    )
    token_version: Mapped[int] = mapped_column(
        Integer, default=1, server_default=sa.text("1"), nullable=False
    )
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
        nullable=False,
    )

    role_rel: Mapped["Role"] = relationship("Role", back_populates="users")
    employee_profile: Mapped[Optional["Employee"]] = relationship(
        "Employee", back_populates="user", uselist=False
    )
    revoked_tokens: Mapped[list["RevokedToken"]] = relationship(
        "RevokedToken", back_populates="user"
    )
    refresh_sessions: Mapped[list["RefreshSession"]] = relationship(
        "RefreshSession", back_populates="user", cascade="all, delete-orphan"
    )


class RevokedToken(Base):
    __tablename__ = "revoked_tokens"

    id: Mapped[int] = mapped_column(BigIntPKType, primary_key=True, autoincrement=True)
    jti: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )
    revoked_reason: Mapped[str] = mapped_column(
        String(80), default="USER_LOGOUT", server_default=sa.text("'USER_LOGOUT'"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    revoked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    user: Mapped[Optional["User"]] = relationship("User", back_populates="revoked_tokens")


class RefreshSession(Base):
    """Persistent refresh token family & rotation tracking.

 Stores strictly the SHA-256 hash of the refresh JWT and JTI/family metadata;
 never persists raw refresh tokens.
    """

    __tablename__ = "refresh_sessions"

    id: Mapped[int] = mapped_column(BigIntPKType, primary_key=True, autoincrement=True)
    jti: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    family_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    token_version: Mapped[int] = mapped_column(
        Integer, default=1, server_default=sa.text("1"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_reason: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    replaced_by_jti: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    reuse_detected_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    user: Mapped["User"] = relationship("User", back_populates="refresh_sessions")


class Employee(Base):
    __tablename__ = "employees"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), unique=True, index=True, nullable=False
    )
    employee_code: Mapped[str] = mapped_column(String(30), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    department: Mapped[str] = mapped_column(String(60), nullable=False)
    job_title: Mapped[str] = mapped_column(String(80), nullable=False)
    phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    max_active_leads: Mapped[int] = mapped_column(
        Integer, default=20, server_default=sa.text("20"), nullable=False
    )
    is_available: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=sa.true(), nullable=False
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=sa.true(), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
        nullable=False,
    )

    user: Mapped["User"] = relationship("User", back_populates="employee_profile")
    owned_accounts: Mapped[list["CrmAccount"]] = relationship(
        "CrmAccount", back_populates="account_owner"
    )
    owned_leads: Mapped[list["Lead"]] = relationship(
        "Lead", back_populates="lead_owner"
    )


# Domain B2: Customer & Lead Management (CRM) — 8 Physical Tables


class LeadSource(Base):
    __tablename__ = "lead_sources"
    __table_args__ = (
        CheckConstraint(
            "code IN ('WEBSITE', 'FACEBOOK', 'ZALO', 'WHATSAPP', 'PHONE', 'EMAIL', "
            "'REFERRAL', 'PARTNER', 'EVENT', 'OUTBOUND', 'DIRECT', 'OTHER')",
            name="ck_lead_sources_canonical_code",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True, index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(80), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=sa.true(), nullable=False
    )
    display_order: Mapped[int] = mapped_column(
        Integer, default=0, server_default=sa.text("0"), nullable=False
    )


class ServiceCatalog(Base):
    __tablename__ = "services"
    __table_args__ = (
        CheckConstraint(
            "code IN ('PAID_ADS', 'MARKETING_ANALYTICS', 'DIGITAL_MARKETING', "
            "'DIGITAL_TRANSFORMATION', 'WEB_DESIGN', 'LOCAL_SEO_MAPS', "
            "'CONTENT_SOCIAL', 'INFLUENCER_KOL', 'EMAIL_AUTOMATION')",
            name="ck_services_canonical_code",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(60), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    has_empirical_ml_dataset: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=sa.true(), nullable=False
    )
    display_order: Mapped[int] = mapped_column(
        Integer, default=0, server_default=sa.text("0"), nullable=False
    )


class CrmAccount(Base):
    __tablename__ = "crm_accounts"
    __table_args__ = (
        CheckConstraint(
            "account_type IN ('INDIVIDUAL', 'BUSINESS', 'PARTNER')",
            name="ck_crm_accounts_account_type",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_code: Mapped[str] = mapped_column(String(30), unique=True, index=True, nullable=False)
    account_name: Mapped[str] = mapped_column(String(150), nullable=False)
    account_type: Mapped[str] = mapped_column(
        String(20), default="BUSINESS", server_default=sa.text("'BUSINESS'"), nullable=False
    )
    account_owner_employee_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("employees.id", ondelete="SET NULL"), index=True, nullable=True
    )
    industry: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    website_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    tax_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    company_size_hint: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    monthly_budget_hint: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    normalized_primary_email: Mapped[Optional[str]] = mapped_column(
        String(120), index=True, nullable=True
    )
    normalized_primary_phone: Mapped[Optional[str]] = mapped_column(
        String(30), index=True, nullable=True
    )
    has_duplicate_warning: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    duplicate_warning_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_anonymized: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    is_archived: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
        nullable=False,
    )

    account_owner: Mapped[Optional["Employee"]] = relationship(
        "Employee", back_populates="owned_accounts"
    )
    contacts: Mapped[list["Contact"]] = relationship(
        "Contact", back_populates="account"
    )
    leads: Mapped[list["Lead"]] = relationship(
        "Lead", back_populates="account"
    )
    consultation_requests: Mapped[list["ConsultationRequest"]] = relationship(
        "ConsultationRequest", back_populates="account"
    )
    account_assignments: Mapped[list["AccountAssignment"]] = relationship(
        "AccountAssignment", back_populates="account"
    )


class Contact(Base):
    __tablename__ = "contacts"
    __table_args__ = (
        Index(
            "uq_contacts_one_primary_per_account",
            "account_id",
            unique=True,
            postgresql_where=sa.text("is_primary = TRUE AND is_archived = FALSE"),
            sqlite_where=sa.text("is_primary = 1 AND is_archived = 0"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("crm_accounts.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[Optional[str]] = mapped_column(String(120), index=True, nullable=True)
    normalized_email: Mapped[Optional[str]] = mapped_column(String(120), index=True, nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(30), index=True, nullable=True)
    normalized_phone: Mapped[Optional[str]] = mapped_column(String(30), index=True, nullable=True)
    job_title: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    is_primary: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    is_anonymized: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    is_archived: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
        nullable=False,
    )

    account: Mapped["CrmAccount"] = relationship("CrmAccount", back_populates="contacts")
    leads: Mapped[list["Lead"]] = relationship("Lead", back_populates="primary_contact")
    consultation_requests: Mapped[list["ConsultationRequest"]] = relationship(
        "ConsultationRequest", back_populates="contact"
    )


class Lead(Base):
    __tablename__ = "leads"
    __table_args__ = (
        CheckConstraint(
            "creation_mode IN ('PUBLIC_FORM', 'SALES_MANUAL', 'SYSTEM_MIGRATION')",
            name="ck_leads_creation_mode",
        ),
        CheckConstraint(
            "current_stage_code IN ('NEW_LEAD', 'CONTACTED', 'QUALIFIED', 'CONSULTATION', "
            "'PROPOSAL', 'NEGOTIATION', 'WON', 'LOST')",
            name="ck_leads_current_stage_code",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lead_code: Mapped[str] = mapped_column(String(30), unique=True, index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("crm_accounts.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    primary_contact_id: Mapped[int] = mapped_column(
        ForeignKey("contacts.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    source_id: Mapped[int] = mapped_column(
        ForeignKey("lead_sources.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    creation_mode: Mapped[str] = mapped_column(
        String(30), default="PUBLIC_FORM", server_default=sa.text("'PUBLIC_FORM'"), nullable=False
    )
    source_detail: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    utm_source: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    utm_medium: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    utm_campaign: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    utm_content: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    utm_term: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    referrer_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    current_stage_id: Mapped[int] = mapped_column(
        ForeignKey("pipeline_stages.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    current_stage_code: Mapped[str] = mapped_column(
        String(30),
        default="NEW_LEAD",
        server_default=sa.text("'NEW_LEAD'"),
        index=True,
        nullable=False,
    )
    lead_owner_employee_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("employees.id", ondelete="SET NULL"), index=True, nullable=True
    )
    estimated_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    budget_range_hint: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    lost_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    reopened_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default=sa.text("0"), nullable=False
    )
    has_duplicate_warning: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    duplicate_warning_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_archived: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
        nullable=False,
    )

    account: Mapped["CrmAccount"] = relationship("CrmAccount", back_populates="leads")
    primary_contact: Mapped["Contact"] = relationship("Contact", back_populates="leads")
    source: Mapped["LeadSource"] = relationship("LeadSource")
    current_stage: Mapped["PipelineStage"] = relationship("PipelineStage")
    lead_owner: Mapped[Optional["Employee"]] = relationship(
        "Employee", back_populates="owned_leads"
    )
    consultation_requests: Mapped[list["ConsultationRequest"]] = relationship(
        "ConsultationRequest", back_populates="lead"
    )
    customer_need: Mapped[Optional["CustomerNeed"]] = relationship(
        "CustomerNeed", back_populates="lead", uselist=False, cascade="all, delete-orphan"
    )
    lead_assignments: Mapped[list["LeadAssignment"]] = relationship(
        "LeadAssignment", back_populates="lead"
    )
    status_histories: Mapped[list["StatusHistory"]] = relationship(
        "StatusHistory", back_populates="lead"
    )
    customer_need_histories: Mapped[list["CustomerNeedHistory"]] = relationship(
        "CustomerNeedHistory", back_populates="lead"
    )
    interactions: Mapped[list["Interaction"]] = relationship(
        "Interaction", back_populates="lead"
    )
    follow_ups: Mapped[list["FollowUp"]] = relationship(
        "FollowUp", back_populates="lead"
    )
    appointments: Mapped[list["Appointment"]] = relationship(
        "Appointment", back_populates="lead"
    )


class ConsultationRequest(Base):
    """Inbound consultation request submission linked to Account, Contact, and Originating Lead.

    Contains NO `assigned_employee_id` column (ownership lives strictly on CrmAccount and Lead).
    """

    __tablename__ = "consultation_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_code: Mapped[str] = mapped_column(String(30), unique=True, index=True, nullable=False)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("crm_accounts.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    contact_id: Mapped[int] = mapped_column(
        ForeignKey("contacts.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    lead_id: Mapped[int] = mapped_column(
        ForeignKey("leads.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    source_id: Mapped[int] = mapped_column(
        ForeignKey("lead_sources.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    submitted_name: Mapped[str] = mapped_column(String(120), nullable=False)
    submitted_email: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    submitted_phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    company_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    budget_range: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    utm_source: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    utm_medium: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    utm_campaign: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    utm_content: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    utm_term: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    referrer_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    privacy_consent_accepted: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=sa.true(), nullable=False
    )
    privacy_consent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    client_ip_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    idempotency_fingerprint: Mapped[Optional[str]] = mapped_column(
        String(64), index=True, nullable=True
    )
    is_anonymized: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    account: Mapped["CrmAccount"] = relationship(
        "CrmAccount", back_populates="consultation_requests"
    )
    contact: Mapped["Contact"] = relationship(
        "Contact", back_populates="consultation_requests"
    )
    lead: Mapped["Lead"] = relationship(
        "Lead", back_populates="consultation_requests"
    )
    source: Mapped["LeadSource"] = relationship("LeadSource")
    selected_services: Mapped[list["ConsultationRequestService"]] = relationship(
        "ConsultationRequestService",
        back_populates="request",
        cascade="all, delete-orphan",
    )


class ConsultationRequestService(Base):
    __tablename__ = "consultation_request_services"
    __table_args__ = (
        UniqueConstraint("request_id", "service_id", name="uq_request_service_pair"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(
        ForeignKey("consultation_requests.id", ondelete="CASCADE"), index=True, nullable=False
    )
    service_id: Mapped[int] = mapped_column(
        ForeignKey("services.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    service_code: Mapped[str] = mapped_column(String(50), nullable=False)
    service_name: Mapped[str] = mapped_column(String(120), nullable=False)

    request: Mapped["ConsultationRequest"] = relationship(
        "ConsultationRequest", back_populates="selected_services"
    )
    service: Mapped["ServiceCatalog"] = relationship("ServiceCatalog")


class CustomerNeed(Base):
    __tablename__ = "customer_needs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lead_id: Mapped[int] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), unique=True, index=True, nullable=False
    )
    version_number: Mapped[int] = mapped_column(
        Integer, default=1, server_default=sa.text("1"), nullable=False
    )
    primary_objective: Mapped[str] = mapped_column(String(180), nullable=False)
    interested_service_codes_json: Mapped[list[str]] = mapped_column(
        JSONBType, default=list, nullable=False
    )
    target_channels_json: Mapped[list[str]] = mapped_column(
        JSONBType, default=list, nullable=False
    )
    estimated_weekly_budget_min: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    estimated_weekly_budget_max: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    timeline_expectation: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    pain_points: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    internal_qualification_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    updated_by_employee_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("employees.id", ondelete="SET NULL"), index=True, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
        nullable=False,
    )

    lead: Mapped["Lead"] = relationship("Lead", back_populates="customer_need")
    histories: Mapped[list["CustomerNeedHistory"]] = relationship(
        "CustomerNeedHistory", back_populates="customer_need", cascade="all, delete-orphan"
    )


# Domain B3: Sales Operations & Pipeline — 8 Physical Tables


class PipelineStage(Base):
    """Canonical 8-Stage Sales Pipeline Catalog.

    `win_probability` is a configurable heuristic business assumption for pipeline
    weighting, not an empirical ML probability (Section 6.1).
    """

    __tablename__ = "pipeline_stages"
    __table_args__ = (
        CheckConstraint(
            "code IN ('NEW_LEAD', 'CONTACTED', 'QUALIFIED', 'CONSULTATION', "
            "'PROPOSAL', 'NEGOTIATION', 'WON', 'LOST')",
            name="ck_pipeline_stages_canonical_code",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True, index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(80), nullable=False)
    stage_order: Mapped[int] = mapped_column(Integer, unique=True, index=True, nullable=False)
    is_terminal: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    win_probability: Mapped[Decimal] = mapped_column(Numeric(4, 2), nullable=False)


class AccountAssignment(Base):
    """Independent Account Owner Assignment History (Section 4.2 & B2)."""

    __tablename__ = "account_assignments"
    __table_args__ = (
        Index(
            "uq_account_assignments_one_active",
            "account_id",
            unique=True,
            postgresql_where=sa.text("is_active = TRUE"),
            sqlite_where=sa.text("is_active = 1"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("crm_accounts.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    previous_owner_employee_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("employees.id", ondelete="SET NULL"), index=True, nullable=True
    )
    new_owner_employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    assigned_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    assignment_reason: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=sa.true(), nullable=False
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    account: Mapped["CrmAccount"] = relationship(
        "CrmAccount", back_populates="account_assignments"
    )


class LeadAssignment(Base):
    """Independent Lead Owner Assignment History (Section 4.2 & B2)."""

    __tablename__ = "lead_assignments"
    __table_args__ = (
        Index(
            "uq_lead_assignments_one_active",
            "lead_id",
            unique=True,
            postgresql_where=sa.text("is_active = TRUE"),
            sqlite_where=sa.text("is_active = 1"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lead_id: Mapped[int] = mapped_column(
        ForeignKey("leads.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    previous_owner_employee_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("employees.id", ondelete="SET NULL"), index=True, nullable=True
    )
    new_owner_employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    assigned_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    assignment_reason: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=sa.true(), nullable=False
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    lead: Mapped["Lead"] = relationship("Lead", back_populates="lead_assignments")


class StatusHistory(Base):
    """8-Stage Pipeline Transition History (strictly separate from LeadAssignment)."""

    __tablename__ = "status_histories"
    __table_args__ = (
        CheckConstraint(
            "to_stage_code IN ('NEW_LEAD', 'CONTACTED', 'QUALIFIED', 'CONSULTATION', "
            "'PROPOSAL', 'NEGOTIATION', 'WON', 'LOST')",
            name="ck_status_histories_to_stage_code",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lead_id: Mapped[int] = mapped_column(
        ForeignKey("leads.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    from_stage_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("pipeline_stages.id", ondelete="RESTRICT"), index=True, nullable=True
    )
    from_stage_code: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    to_stage_id: Mapped[int] = mapped_column(
        ForeignKey("pipeline_stages.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    to_stage_code: Mapped[str] = mapped_column(String(30), nullable=False)
    changed_by_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )
    is_reopen_transition: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    change_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    lead: Mapped["Lead"] = relationship("Lead", back_populates="status_histories")


class CustomerNeedHistory(Base):
    __tablename__ = "customer_need_histories"
    __table_args__ = (
        UniqueConstraint(
            "customer_need_id",
            "version_number",
            name="uq_customer_need_histories_version",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    customer_need_id: Mapped[int] = mapped_column(
        ForeignKey("customer_needs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    lead_id: Mapped[int] = mapped_column(
        ForeignKey("leads.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot_payload: Mapped[dict[str, Any]] = mapped_column(JSONBType, nullable=False)
    change_summary: Mapped[str] = mapped_column(String(255), nullable=False)
    updated_by_employee_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("employees.id", ondelete="SET NULL"), index=True, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    customer_need: Mapped["CustomerNeed"] = relationship(
        "CustomerNeed", back_populates="histories"
    )
    lead: Mapped["Lead"] = relationship("Lead", back_populates="customer_need_histories")


class Interaction(Base):
    __tablename__ = "interactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lead_id: Mapped[int] = mapped_column(
        ForeignKey("leads.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    account_id: Mapped[int] = mapped_column(
        ForeignKey("crm_accounts.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    contact_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL"), index=True, nullable=True
    )
    actor_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    employee_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("employees.id", ondelete="SET NULL"), index=True, nullable=True
    )
    interaction_channel: Mapped[str] = mapped_column(String(40), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    internal_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    interacted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    lead: Mapped["Lead"] = relationship("Lead", back_populates="interactions")


class FollowUp(Base):
    __tablename__ = "follow_ups"
    __table_args__ = (
        CheckConstraint(
            "priority IN ('LOW', 'MEDIUM', 'HIGH', 'URGENT')",
            name="ck_follow_ups_priority",
        ),
        CheckConstraint(
            "status IN ('PENDING', 'COMPLETED', 'CANCELLED')",
            name="ck_follow_ups_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lead_id: Mapped[int] = mapped_column(
        ForeignKey("leads.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    assigned_employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    created_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    task_title: Mapped[str] = mapped_column(String(180), nullable=False)
    task_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    priority: Mapped[str] = mapped_column(
        String(20), default="MEDIUM", server_default=sa.text("'MEDIUM'"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(20), default="PENDING", server_default=sa.text("'PENDING'"), index=True, nullable=False
    )
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    lead: Mapped["Lead"] = relationship("Lead", back_populates="follow_ups")


class Appointment(Base):
    __tablename__ = "appointments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('SCHEDULED', 'COMPLETED', 'CANCELLED', 'RESCHEDULED', 'NO_SHOW')",
            name="ck_appointments_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lead_id: Mapped[int] = mapped_column(
        ForeignKey("leads.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    account_id: Mapped[int] = mapped_column(
        ForeignKey("crm_accounts.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    contact_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL"), index=True, nullable=True
    )
    host_employee_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("employees.id", ondelete="SET NULL"), index=True, nullable=True
    )
    scheduled_start_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )
    scheduled_end_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    meeting_format: Mapped[str] = mapped_column(
        String(40),
        default="ONLINE_MEETING",
        server_default=sa.text("'ONLINE_MEETING'"),
        nullable=False,
    )
    meeting_link_or_location: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(
        String(40),
        default="SCHEDULED",
        server_default=sa.text("'SCHEDULED'"),
        index=True,
        nullable=False,
    )
    agenda_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    internal_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
        nullable=False,
    )

    lead: Mapped["Lead"] = relationship("Lead", back_populates="appointments")


# Domain B4: System Audit Trail — 1 Physical Table


class AuditLog(Base):
    """Append-Only System & Security Audit Ledger (Section 11).

    Protected by Dual-Gate Allowlist/Secret-Denylist sanitization and PostgreSQL
    immutability trigger `trg_audit_logs_immutable`.
    """

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigIntPKType, primary_key=True, autoincrement=True)
    actor_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )
    actor_role: Mapped[str] = mapped_column(String(40), nullable=False)
    action: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    entity_type: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    entity_id: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    previous_value: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONBType, nullable=True)
    new_value: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONBType, nullable=True)
    is_admin_override: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    override_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), index=True, nullable=False
    )

    @classmethod
    def build_sanitized(
        cls,
        *,
        actor_user_id: Optional[int],
        actor_role: str,
        action: str,
        entity_type: str,
        entity_id: str,
        previous_value: Optional[dict[str, Any]] = None,
        new_value: Optional[dict[str, Any]] = None,
        is_admin_override: bool = False,
        override_reason: Optional[str] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> "AuditLog":
        return cls(
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id),
            previous_value=sanitize_audit_delta_payload(previous_value),
            new_value=sanitize_audit_delta_payload(new_value),
            is_admin_override=bool(is_admin_override),
            override_reason=sanitize_override_reason(override_reason),
            ip_address=ip_address if actor_user_id is not None else None,
            user_agent=user_agent[:500] if user_agent else None,
        )


class ContactInquiry(Base):
    """General Public Website Contact Inquiry entity.

 Strictly separated from `consultation_requests`: requires zero service selection,
 never auto-creates fake consultation requests or leads, and never auto-assigns staff.
    """

    __tablename__ = "contact_inquiries"
    __table_args__ = (
        CheckConstraint(
            "status IN ('NEW', 'IN_REVIEW', 'RESPONDED', 'CLOSED', 'SPAM')",
            name="ck_contact_inquiries_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    inquiry_code: Mapped[str] = mapped_column(String(30), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    normalized_email: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    normalized_phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    company_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    subject: Mapped[str] = mapped_column(String(180), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    source_code: Mapped[str] = mapped_column(
        String(30), default="WEBSITE", server_default=sa.text("'WEBSITE'"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(30), default="NEW", server_default=sa.text("'NEW'"), index=True, nullable=False
    )
    internal_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    privacy_consent_accepted: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=sa.true(), nullable=False
    )
    privacy_consent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    client_ip_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    idempotency_fingerprint: Mapped[Optional[str]] = mapped_column(
        String(64), index=True, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), index=True, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
        nullable=False,
    )


class PublicRateLimitEvent(Base):
    """PostgreSQL-backed multi-worker rate-limit event log.

 Stores strictly a keyed HMAC-SHA256 bucket identifier (NEVER raw client IP or PII).
 Enables atomic, multi-worker consistent sliding-window rate limiting with bounded cleanup.
    """

    __tablename__ = "public_rate_limit_events"
    __table_args__ = (
        Index("ix_public_rate_limit_bucket_created", "bucket_key", "created_at"),
        Index("ix_public_rate_limit_expires_at", "expires_at"),
    )

    id: Mapped[int] = mapped_column(BigIntPKType, primary_key=True, autoincrement=True)
    bucket_key: Mapped[str] = mapped_column(String(64), nullable=False)
    endpoint_scope: Mapped[str] = mapped_column(
        String(40), default="public_intake", server_default=sa.text("'public_intake'"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PublicIntakeIdempotency(Base):
    """PostgreSQL-backed atomic idempotency claim registry.

 Stores strictly a keyed HMAC-SHA256 deduplication hash (NEVER raw email, phone, message,
 or explicit idempotency key). Supports permanent explicit keys (`expires_at IS NULL`) and
 60-second auto-fingerprint windows (`expires_at = created_at + 60s`).
    """

    __tablename__ = "public_intake_idempotency"
    __table_args__ = (
        UniqueConstraint("scope", "dedup_key_hash", name="uq_public_intake_idempotency_scope_hash"),
        CheckConstraint(
            "key_type IN ('explicit_key', 'auto_fingerprint')",
            name="ck_public_intake_idempotency_key_type",
        ),
        CheckConstraint(
            "status IN ('CLAIMED', 'COMPLETED')",
            name="ck_public_intake_idempotency_status",
        ),
        Index("ix_public_intake_idempotency_expires_at", "expires_at"),
    )

    id: Mapped[int] = mapped_column(BigIntPKType, primary_key=True, autoincrement=True)
    scope: Mapped[str] = mapped_column(String(30), nullable=False)
    key_type: Mapped[str] = mapped_column(String(20), nullable=False)
    dedup_key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="COMPLETED", server_default=sa.text("'COMPLETED'"), nullable=False
    )
    resource_code: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


# Backward-compatible Python symbol aliases for unmigrated M3/M4 service imports.
# NOTE: These are Python variable references to the canonical 28-table classes above
# and do NOT register any extra tables in Base.metadata.
Customer = CrmAccount
ConsultationHistory = StatusHistory
CustomerInteraction = Interaction
