"""Pydantic schemas for Phase F: Authentication, RBAC, and CRM Operations."""

from datetime import datetime
from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, Field

ALLOWED_REQUEST_STATUSES = {
    "UNASSIGNED",
    "ASSIGNED",
    "IN_PROGRESS",
    "WAITING_FOR_CUSTOMER",
    "COMPLETED",
    "CANCELLED",
}

ALLOWED_INTERACTION_TYPES = {
    "CALL",
    "EMAIL",
    "MEETING",
    "INTERNAL_NOTE",
    "CUSTOMER_FEEDBACK",
}


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3)
    password: str = Field(..., min_length=6)


class RegisterCustomerRequest(BaseModel):
    """Public registration schema: strictly forbids role selection or privilege escalation fields."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=5)
    password: str = Field(..., min_length=6)
    full_name: str = Field(..., min_length=2)
    phone: Optional[str] = None
    company_name: Optional[str] = None
    industry: Optional[str] = None


class UserProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str
    phone: Optional[str] = None
    role_code: str
    is_active: bool
    customer_id: Optional[int] = None
    employee_id: Optional[int] = None


class CustomerProfileUpdateRequest(BaseModel):
    full_name: Optional[str] = None
    phone: Optional[str] = None
    company_name: Optional[str] = None
    industry: Optional[str] = None
    monthly_budget_Hint: Optional[str] = None


class ConsultationRequestCreate(BaseModel):
    contact_name: str = Field(..., min_length=2)
    contact_email: str = Field(..., min_length=5)
    contact_phone: Optional[str] = None
    company_name: Optional[str] = None
    budget_range: Optional[str] = None
    service_codes: list[str] = Field(
        default_factory=lambda: ["PAID_ADS"],
        min_length=1,
        description="Danh sách mã dịch vụ khách hàng quan tâm (quan hệ nhiều-nhiều)",
    )
    message: str = Field(..., min_length=5)


class ManualAssignRequest(BaseModel):
    employee_id: int = Field(..., gt=0, description="ID của nhân viên Sales được chọn thủ công")
    assignment_note: Optional[str] = Field(None, description="Ghi chú/lý do phân công của Admin/Sales Manager")


class StatusUpdateRequest(BaseModel):
    status: Literal[
        "UNASSIGNED",
        "ASSIGNED",
        "IN_PROGRESS",
        "WAITING_FOR_CUSTOMER",
        "COMPLETED",
        "CANCELLED",
    ]
    note: Optional[str] = None
    is_customer_visible: bool = True


class InteractionCreateRequest(BaseModel):
    interaction_type: Literal["CALL", "EMAIL", "MEETING", "INTERNAL_NOTE", "CUSTOMER_FEEDBACK"] = "CALL"
    summary: str = Field(..., min_length=3)
    is_customer_visible: bool = Field(
        default=False,
        description="Nếu False, ghi chú này chỉ lưu nội bộ cho Sales/Admin và bị ẩn hoàn toàn khỏi Customer Portal",
    )


class CustomerFeedbackRequest(BaseModel):
    message: str = Field(..., min_length=3, description="Phản hồi hoặc thông tin bổ sung từ khách hàng")


class AppointmentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scheduled_at: datetime
    meeting_format: Literal["ONLINE_MEETING", "IN_PERSON", "PHONE_CALL"] = "ONLINE_MEETING"
    meeting_link_or_location: Optional[str] = None
    notes: Optional[str] = Field(None, description="Ghi chú lịch hẹn hiển thị cho khách hàng")
    internal_notes: Optional[str] = Field(
        None,
        description="Ghi chú nội bộ chỉ dành cho Sales/Admin; tuyệt đối không trả về cho Customer",
    )
    is_customer_visible: bool = Field(
        default=True,
        description="Nếu False, lịch hẹn nội bộ này bị ẩn khỏi Customer Portal",
    )


class AppointmentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Optional[Literal["SCHEDULED", "COMPLETED", "CANCELLED", "RESCHEDULED"]] = None
    scheduled_at: Optional[datetime] = None
    meeting_link_or_location: Optional[str] = None
    notes: Optional[str] = None
    internal_notes: Optional[str] = None
    is_customer_visible: Optional[bool] = None
