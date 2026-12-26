"""Pydantic schemas for authentication, IAM user management, RBAC, and audit logs."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


CanonicalRoleCode = Literal["ADMIN", "SALES_MANAGER", "SALES_STAFF", "MARKETING_ANALYST"]


# Authentication Schemas


class LoginRequest(BaseModel):
    """Strict internal login request: forbids any client-supplied role/permission fields."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=3, max_length=120)
    password: str = Field(..., min_length=1, max_length=256)


class CurrentUserResponse(BaseModel):
    id: int
    email: str
    full_name: str
    phone: Optional[str] = None
    role_code: CanonicalRoleCode
    role_name: str
    is_active: bool
    employee_id: Optional[int] = None
    employee_code: Optional[str] = None
    permissions: list[str]
    last_login_at: Optional[str] = None


class RefreshTokenRequest(BaseModel):
    """Refresh session request."""

    model_config = ConfigDict(extra="forbid")

    refresh_token: str = Field(..., min_length=20, max_length=2048)


class LogoutRequest(BaseModel):
    """Optional logout payload allowing explicit refresh token / all-session revocation."""

    model_config = ConfigDict(extra="forbid")

    refresh_token: Optional[str] = Field(None, min_length=20, max_length=2048)
    revoke_all_sessions: bool = False


class ChangePasswordRequest(BaseModel):
    """Self-service password change request."""

    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(..., min_length=1, max_length=256)
    new_password: str = Field(..., min_length=8, max_length=128)
    confirm_new_password: Optional[str] = Field(None, min_length=8, max_length=128)


class AuthLoginResponse(BaseModel):
    success: bool = True
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: str
    refresh_token: str
    refresh_expires_at: str
    user: CurrentUserResponse


class AuthRefreshResponse(BaseModel):
    success: bool = True
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: str
    refresh_token: str
    refresh_expires_at: str
    user: CurrentUserResponse


class LogoutResponse(BaseModel):
    success: bool = True
    message: str
    sessions_revoked: int = 0


class ChangePasswordResponse(BaseModel):
    success: bool = True
    message: str
    sessions_revoked: int
    relogin_required: bool = True
    changed_at: str


class AuthMeResponse(BaseModel):
    success: bool = True
    data: CurrentUserResponse


# Admin User & Employee Management Schemas


class AdminUserCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=5, max_length=120)
    password: str = Field(..., min_length=8, max_length=128)
    full_name: str = Field(..., min_length=2, max_length=120)
    phone: Optional[str] = Field(None, max_length=30)
    role_code: CanonicalRoleCode
    is_active: bool = True
    # Optional inline employee profile creation for Sales / Internal Staff
    create_employee_profile: bool = False
    employee_code: Optional[str] = Field(None, min_length=3, max_length=30)
    department: Optional[str] = Field(None, min_length=2, max_length=60)
    job_title: Optional[str] = Field(None, min_length=2, max_length=80)
    max_active_leads: int = Field(default=20, ge=1, le=500)


class AdminUserUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: Optional[str] = Field(None, min_length=2, max_length=120)
    phone: Optional[str] = Field(None, max_length=30)


class AdminUserRoleChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_code: CanonicalRoleCode


class AdminPasswordResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    new_password: str = Field(..., min_length=8, max_length=128)


class AdminEmployeeCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(..., gt=0)
    employee_code: str = Field(..., min_length=3, max_length=30)
    full_name: Optional[str] = Field(None, min_length=2, max_length=120)
    department: str = Field(..., min_length=2, max_length=60)
    job_title: str = Field(..., min_length=2, max_length=80)
    phone: Optional[str] = Field(None, max_length=30)
    max_active_leads: int = Field(default=20, ge=1, le=500)
    is_available: bool = True


class AdminEmployeeUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: Optional[str] = Field(None, min_length=2, max_length=120)
    department: Optional[str] = Field(None, min_length=2, max_length=60)
    job_title: Optional[str] = Field(None, min_length=2, max_length=80)
    phone: Optional[str] = Field(None, max_length=30)
    max_active_leads: Optional[int] = Field(None, ge=1, le=500)
    is_available: Optional[bool] = None
    is_active: Optional[bool] = None


class RolePermissionsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    permission_codes: list[str] = Field(..., min_length=1)


class ContactAnonymizeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    erasure_reason: str = Field(..., min_length=15, max_length=500)


# M3 CRM RBAC, Ownership & Admin Override Schemas


class AdminOverrideFields(BaseModel):
    is_admin_override: bool = False
    override_reason: Optional[str] = Field(None, max_length=500)


class IndependentOwnerAssignRequest(AdminOverrideFields):
    model_config = ConfigDict(extra="forbid")

    employee_id: int = Field(..., gt=0)
    assignment_reason: str = Field(..., min_length=5, max_length=500)


class CrmAccountPatchRequest(AdminOverrideFields):
    model_config = ConfigDict(extra="forbid")

    account_name: Optional[str] = Field(None, min_length=2, max_length=150)
    industry: Optional[str] = Field(None, max_length=80)
    monthly_budget_hint: Optional[str] = Field(None, max_length=60)
    company_size_hint: Optional[str] = Field(None, max_length=50)


class CrmLeadPatchRequest(AdminOverrideFields):
    model_config = ConfigDict(extra="forbid")

    title: Optional[str] = Field(None, min_length=3, max_length=180)
    estimated_value: Optional[float] = Field(None, ge=0)
    budget_range_hint: Optional[str] = Field(None, max_length=60)
