"""CRM Business Workflow & Public Consultation Intake Endpoints (Milestones M3 & M4).

Security & Architectural Guarantees:
- Public Agency endpoints (`/api/v1/public/services`, `/api/v1/public/consultation-requests`)
  require zero authentication while enforcing honeypot, rate limiting, HTML sanitization,
  privacy consent, 60s idempotency, and Tier-1/Tier-2 deduplication.
- ALL `/api/v1/crm/*` routes strictly reject `MARKETING_ANALYST` with HTTP 403.
- Account Owner (`account_assignments`) and Lead Owner (`lead_assignments`) are independent.
- 8-stage pipeline transitions enforce Baseline Section 6.2 & 6.3 and terminal reopen rules.
- `ADMIN` has read-only CRM audit visibility by default; any write requires explicit
  `is_admin_override=true` + substantive `override_reason` logged to `audit_logs`.
"""

from __future__ import annotations

from app.core.db_ownership import assert_owned_database

from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Body, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.security import get_user_permission_codes, require_permissions
from app.db.session import get_db
from app.models.crm import User
from app.schemas.crm_workflow import (
    AppointmentCreateRequest,
    AppointmentUpdateRequest,
    ContactInquiryDetailEnvelope,
    ContactInquiryListEnvelope,
    ContactInquiryUpdateRequest,
    CrmAccountCreateRequest,
    CrmAccountDetailEnvelope,
    CrmAccountListEnvelope,
    CrmAppointmentListEnvelope,
    CrmConsultationRequestListEnvelope,
    CrmContactCreateRequest,
    CrmContactListEnvelope,
    CrmContactUpdateRequest,
    CrmDashboardSummaryEnvelope,
    CrmFollowUpListEnvelope,
    CrmInteractionListEnvelope,
    CrmLeadCreateRequest,
    CrmLeadDetailEnvelope,
    CrmLeadListEnvelope,
    CrmStatusHistoryListEnvelope,
    CustomerNeedUpsertRequest,
    FollowUpCreateRequest,
    FollowUpUpdateRequest,
    InteractionCreateRequest,
    InteractionUpdateRequest,
    LeadStageTransitionRequest,
    PublicConsultationRequestCreate,
    PublicContactInquiryCreate,
    PublicContactInquiryReceiptEnvelope,
    PublicServiceDetailEnvelope,
)
from app.schemas.iam import (
    AdminOverrideFields,
    CrmAccountPatchRequest,
    CrmLeadPatchRequest,
    IndependentOwnerAssignRequest,
)
from app.services.audit_service import AuditService, extract_request_metadata
from app.services.crm_query_service import (
    get_crm_dashboard_summary_scoped,
    list_account_contacts_paginated,
    list_appointments_paginated,
    list_consultation_requests_paginated,
    list_crm_accounts_paginated,
    list_crm_leads_paginated,
    list_follow_ups_paginated,
    list_lead_interactions_paginated,
    list_lead_status_histories_paginated,
)
from app.services.crm_service import (
    assign_account_owner_scoped,
    assign_lead_owner_scoped,
    get_crm_account_detail_scoped,
    get_crm_lead_detail_scoped,
    list_sales_employees_scoped,
    list_service_catalog,
    update_crm_account_scoped,
    update_crm_lead_scoped,
)
from app.services.crm_workflow_service import (
    cancel_appointment_scoped,
    create_appointment_scoped,
    create_contact_scoped,
    create_crm_account_scoped,
    create_crm_lead_scoped,
    create_follow_up_scoped,
    create_lead_interaction_scoped,
    get_lead_customer_need_scoped,
    list_lead_customer_need_histories_scoped,
    list_lead_sources_catalog,
    list_pipeline_stages_catalog,
    submit_public_consultation_request,
    transition_follow_up_status_scoped,
    transition_lead_stage_scoped,
    update_appointment_scoped,
    update_contact_scoped,
    update_follow_up_scoped,
    update_interaction_scoped,
    upsert_lead_customer_need_scoped,
)
from app.services.public_contact_service import (
    get_contact_inquiry_detail,
    get_public_service_detail,
    list_contact_inquiries_paginated,
    submit_public_contact_inquiry,
    update_contact_inquiry_scoped,
)

router = APIRouter(tags=["crm"])


# 1. Public Agency Catalog & Unauthenticated Consultation Intake (B4)


@router.get("/services", summary="Danh mục 9 dịch vụ tư vấn Marketing & Chuyển đổi số")
@router.get("/public/services", summary="Danh mục 9 dịch vụ công khai")
def get_services(db: Session = Depends(get_db)) -> dict:
    assert_owned_database(db)
    return {
        "success": True,
        "data": list_service_catalog(db),
    }


@router.get(
    "/public/services/{service_code}",
    response_model=PublicServiceDetailEnvelope,
    summary="Chi tiết một dịch vụ công khai theo mã service_code (không cần đăng nhập)",
)
def get_public_service_by_code(
    service_code: str,
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return get_public_service_detail(db, service_code)


@router.post(
    "/public/contact-inquiries",
    status_code=201,
    response_model=PublicContactInquiryReceiptEnvelope,
    summary="Tiếp nhận liên hệ chung từ trang Contact công khai (không bắt buộc chọn dịch vụ)",
)
def post_public_contact_inquiry(
    payload: PublicContactInquiryCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return submit_public_contact_inquiry(
        db,
        payload,
        ip_address=ip_address,
        user_agent=user_agent,
    )


@router.post(
    "/public/consultation-requests",
    status_code=201,
    summary="Tiếp nhận yêu cầu tư vấn từ website công khai (không cần đăng nhập)",
)
def post_public_consultation_request(
    payload: PublicConsultationRequestCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return submit_public_consultation_request(
        db,
        payload,
        ip_address=ip_address,
        user_agent=user_agent,
    )


# 2. CRM Reference Catalogs (CRM roles only; blocks MARKETING_ANALYST)


@router.get("/crm/lead-sources", summary="Danh mục 12 nguồn khách hàng chuẩn (lead_sources)")
def get_crm_lead_sources(
    current_user: User = Depends(
        require_permissions("crm:lead:read_all", "crm:lead:read_owned", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    _ = current_user
    return {"success": True, "data": list_lead_sources_catalog(db)}


@router.get("/crm/pipeline-stages", summary="Danh mục 8 giai đoạn pipeline chuẩn (pipeline_stages)")
def get_crm_pipeline_stages(
    current_user: User = Depends(
        require_permissions("crm:lead:read_all", "crm:lead:read_owned", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    _ = current_user
    return {"success": True, "data": list_pipeline_stages_catalog(db)}


# 3. CRM Accounts & Contacts (B5 & B6)


@router.get(
    "/crm/dashboard/summary",
    response_model=CrmDashboardSummaryEnvelope,
    summary="Tổng hợp KPI CRM theo vai trò và phạm vi quyền (SQL Aggregates, 0% PII)",
)
def get_crm_dashboard_summary(
    date_from: Optional[datetime] = Query(None, alias="from", description="Ngày bắt đầu kỳ (ISO-8601 UTC)"),
    date_to: Optional[datetime] = Query(None, alias="to", description="Ngày kết thúc kỳ (ISO-8601 UTC)"),
    current_user: User = Depends(
        require_permissions(
            "crm:lead:read_all",
            "crm:lead:read_owned",
            "crm:account:read_all",
            "crm:account:read_owned",
            require_all=False,
        )
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return get_crm_dashboard_summary_scoped(db, current_user, date_from=date_from, date_to=date_to)


@router.get(
    "/crm/contact-inquiries",
    response_model=ContactInquiryListEnvelope,
    summary="Hộp thư Contact Inquiries từ trang Contact công khai (ADMIN / SALES_MANAGER)",
)
def get_crm_contact_inquiries(
    status: Optional[str] = Query(None, description="Lọc theo trạng thái: NEW, IN_REVIEW, RESPONDED, CLOSED, SPAM"),
    search: Optional[str] = Query(None, max_length=120),
    created_from: Optional[datetime] = Query(None),
    created_to: Optional[datetime] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort_by: Optional[str] = Query(None, description="id, created_at, status, inquiry_code"),
    sort_order: Literal["asc", "desc"] = Query("desc"),
    current_user: User = Depends(require_permissions("crm:lead:read_all")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return list_contact_inquiries_paginated(
        db,
        current_user,
        status_filter=status,
        search=search,
        created_from=created_from,
        created_to=created_to,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@router.get(
    "/crm/contact-inquiries/{inquiry_id}",
    response_model=ContactInquiryDetailEnvelope,
    summary="Chi tiết một Contact Inquiry (ADMIN / SALES_MANAGER)",
)
def get_crm_contact_inquiry_detail(
    inquiry_id: int,
    current_user: User = Depends(require_permissions("crm:lead:read_all")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return {
        "success": True,
        "data": get_contact_inquiry_detail(db, inquiry_id, current_user),
    }


@router.patch(
    "/crm/contact-inquiries/{inquiry_id}",
    response_model=ContactInquiryDetailEnvelope,
    summary="Cập nhật trạng thái / ghi chú xử lý Contact Inquiry (SALES_MANAGER hoặc ADMIN Override)",
)
def patch_crm_contact_inquiry(
    inquiry_id: int,
    payload: ContactInquiryUpdateRequest,
    request: Request,
    current_user: User = Depends(
        require_permissions("crm:lead:write_all", "crm:admin:emergency_override", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": update_contact_inquiry_scoped(
            db,
            inquiry_id,
            payload,
            current_user=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.get(
    "/crm/accounts",
    response_model=CrmAccountListEnvelope,
    summary="Danh sách & tra cứu CRM Accounts theo phân quyền và 2-Tier Masking (có phân trang, lọc, sắp xếp)",
)
def get_crm_accounts(
    search: Optional[str] = Query(None, max_length=120),
    account_type: Optional[str] = Query(None, description="INDIVIDUAL, BUSINESS, PARTNER"),
    owner_employee_id: Optional[int] = Query(None, gt=0),
    has_duplicate_warning: Optional[bool] = Query(None),
    unassigned_only: bool = Query(False),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort_by: Optional[str] = Query(None, description="id, account_name, account_code, created_at, updated_at"),
    sort_order: Literal["asc", "desc"] = Query("asc"),
    current_user: User = Depends(
        require_permissions(
            "crm:account:read_all",
            "crm:account:read_owned",
            "crm:account:read_shared_masked",
            require_all=False,
        )
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return list_crm_accounts_paginated(
        db,
        current_user,
        search=search,
        account_type=account_type,
        owner_employee_id=owner_employee_id,
        has_duplicate_warning=has_duplicate_warning,
        unassigned_only=unassigned_only,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@router.post(
    "/crm/accounts",
    status_code=201,
    response_model=CrmAccountDetailEnvelope,
    summary="Tạo mới CRM Account kèm Primary Contact",
)
def post_crm_account(
    payload: CrmAccountCreateRequest,
    request: Request,
    current_user: User = Depends(
        require_permissions("crm:account:write", "crm:admin:emergency_override", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": create_crm_account_scoped(
            db,
            payload,
            current_user=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.get(
    "/crm/accounts/{account_id}",
    response_model=CrmAccountDetailEnvelope,
    summary="Chi tiết một CRM Account theo phạm vi quyền sở hữu",
)
def get_crm_account_detail(
    account_id: int,
    current_user: User = Depends(
        require_permissions("crm:account:read_all", "crm:account:read_owned", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return {
        "success": True,
        "data": get_crm_account_detail_scoped(db, account_id, current_user),
    }


@router.patch(
    "/crm/accounts/{account_id}",
    response_model=CrmAccountDetailEnvelope,
    summary="Cập nhật CRM Account (Sales Manager / Owned Sales Staff / Admin Override)",
)
def patch_crm_account(
    account_id: int,
    payload: CrmAccountPatchRequest,
    request: Request,
    current_user: User = Depends(
        require_permissions("crm:account:write", "crm:admin:emergency_override", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": update_crm_account_scoped(
            db,
            account_id,
            payload,
            current_user=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.post(
    "/crm/accounts/{account_id}/assign",
    response_model=CrmAccountDetailEnvelope,
    summary="Phân công Account Owner độc lập (không làm thay đổi Lead Owner)",
)
def assign_crm_account_owner(
    account_id: int,
    payload: IndependentOwnerAssignRequest,
    request: Request,
    current_user: User = Depends(
        require_permissions("crm:account:assign", "crm:admin:emergency_override", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": assign_account_owner_scoped(
            db,
            account_id,
            payload,
            current_user=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.get(
    "/crm/accounts/{account_id}/contacts",
    response_model=CrmContactListEnvelope,
    summary="Danh sách Contact thuộc CRM Account (có phân trang, lọc, sắp xếp)",
)
def get_account_contacts(
    account_id: int,
    is_primary: Optional[bool] = Query(None),
    search: Optional[str] = Query(None, max_length=120),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort_by: Optional[str] = Query(None, description="id, full_name, is_primary, created_at"),
    sort_order: Literal["asc", "desc"] = Query("desc"),
    current_user: User = Depends(
        require_permissions("crm:account:read_all", "crm:account:read_owned", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return list_account_contacts_paginated(
        db,
        account_id,
        current_user,
        is_primary=is_primary,
        search=search,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@router.post("/crm/accounts/{account_id}/contacts", status_code=201, summary="Tạo thêm Contact cho CRM Account")
def post_account_contact(
    account_id: int,
    payload: CrmContactCreateRequest,
    request: Request,
    current_user: User = Depends(
        require_permissions("crm:account:write", "crm:admin:emergency_override", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": create_contact_scoped(
            db,
            account_id,
            payload,
            current_user=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.patch("/crm/contacts/{contact_id}", summary="Cập nhật thông tin Contact")
def patch_crm_contact(
    contact_id: int,
    payload: CrmContactUpdateRequest,
    request: Request,
    current_user: User = Depends(
        require_permissions("crm:account:write", "crm:admin:emergency_override", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": update_contact_scoped(
            db,
            contact_id,
            payload,
            current_user=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


# 4. CRM Leads, Assignments, 8-Stage Pipeline & Consultation Requests (B5-B7)


@router.get(
    "/crm/leads",
    response_model=CrmLeadListEnvelope,
    summary="Danh sách CRM Leads theo phạm vi quyền sở hữu/đội ngũ (có phân trang, lọc, sắp xếp)",
)
def get_crm_leads(
    stage_code: Optional[str] = Query(None, description="Lọc theo giai đoạn pipeline (8 mã chuẩn)"),
    pipeline_stage: Optional[str] = Query(None, description="Alias của stage_code"),
    source_code: Optional[str] = Query(None, description="Lọc theo 12 nguồn lead chuẩn"),
    lead_source: Optional[str] = Query(None, description="Alias của source_code"),
    owner_employee_id: Optional[int] = Query(None, gt=0),
    account_id: Optional[int] = Query(None, gt=0),
    creation_mode: Optional[str] = Query(None, description="PUBLIC_FORM, SALES_MANUAL, SYSTEM_MIGRATION"),
    has_duplicate_warning: Optional[bool] = Query(None),
    unassigned_only: bool = Query(False),
    created_from: Optional[datetime] = Query(None),
    created_to: Optional[datetime] = Query(None),
    search: Optional[str] = Query(None, max_length=120),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort_by: Optional[str] = Query(None, description="id, created_at, updated_at, estimated_value, current_stage_code, title"),
    sort_order: Literal["asc", "desc"] = Query("asc"),
    current_user: User = Depends(
        require_permissions("crm:lead:read_all", "crm:lead:read_owned", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return list_crm_leads_paginated(
        db,
        current_user,
        stage_code=stage_code or pipeline_stage,
        source_code=source_code or lead_source,
        owner_employee_id=owner_employee_id,
        account_id=account_id,
        creation_mode=creation_mode,
        has_duplicate_warning=has_duplicate_warning,
        unassigned_only=unassigned_only,
        created_from=created_from,
        created_to=created_to,
        search=search,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@router.post(
    "/crm/leads",
    status_code=201,
    response_model=CrmLeadDetailEnvelope,
    summary="Tạo mới Lead thủ công bởi Sales (creation_mode=SALES_MANUAL)",
)
def post_crm_lead(
    payload: CrmLeadCreateRequest,
    request: Request,
    current_user: User = Depends(
        require_permissions("crm:lead:write_all", "crm:lead:write_owned", "crm:admin:emergency_override", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": create_crm_lead_scoped(
            db,
            payload,
            current_user=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.get(
    "/crm/leads/{lead_id}",
    response_model=CrmLeadDetailEnvelope,
    summary="Chi tiết một CRM Lead theo phạm vi quyền sở hữu độc lập",
)
def get_crm_lead_detail(
    lead_id: int,
    current_user: User = Depends(
        require_permissions("crm:lead:read_all", "crm:lead:read_owned", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return {
        "success": True,
        "data": get_crm_lead_detail_scoped(db, lead_id, current_user),
    }


@router.patch(
    "/crm/leads/{lead_id}",
    response_model=CrmLeadDetailEnvelope,
    summary="Cập nhật CRM Lead (Sales Manager / Owned Sales Staff / Admin Override)",
)
def patch_crm_lead(
    lead_id: int,
    payload: CrmLeadPatchRequest,
    request: Request,
    current_user: User = Depends(
        require_permissions("crm:lead:write_all", "crm:lead:write_owned", "crm:admin:emergency_override", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": update_crm_lead_scoped(
            db,
            lead_id,
            payload,
            current_user=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.post(
    "/crm/leads/{lead_id}/assign",
    response_model=CrmLeadDetailEnvelope,
    summary="Phân công Lead Owner độc lập (không làm thay đổi Account Owner)",
)
def assign_crm_lead_owner(
    lead_id: int,
    payload: IndependentOwnerAssignRequest,
    request: Request,
    current_user: User = Depends(
        require_permissions("crm:lead:assign", "crm:admin:emergency_override", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": assign_lead_owner_scoped(
            db,
            lead_id,
            payload,
            current_user=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.patch(
    "/crm/leads/{lead_id}/stage",
    response_model=CrmLeadDetailEnvelope,
    summary="Chuyển giai đoạn Pipeline 8 bước theo transition matrix chuẩn (hỗ trợ Reopen có kiểm soát)",
)
def patch_crm_lead_stage(
    lead_id: int,
    payload: LeadStageTransitionRequest,
    request: Request,
    current_user: User = Depends(
        require_permissions(
            "crm:pipeline:transition_standard",
            "crm:pipeline:transition_fast_track",
            "crm:pipeline:reopen_terminal",
            "crm:admin:emergency_override",
            require_all=False,
        )
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": transition_lead_stage_scoped(
            db,
            lead_id,
            payload,
            current_user=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.get(
    "/crm/leads/{lead_id}/status-histories",
    response_model=CrmStatusHistoryListEnvelope,
    summary="Lịch sử chuyển đổi giai đoạn pipeline của Lead (có phân trang)",
)
def get_crm_lead_status_histories(
    lead_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    sort_order: Literal["asc", "desc"] = Query("asc"),
    current_user: User = Depends(
        require_permissions("crm:lead:read_all", "crm:lead:read_owned", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return list_lead_status_histories_paginated(
        db,
        lead_id,
        current_user,
        page=page,
        page_size=page_size,
        sort_order=sort_order,
    )


@router.get(
    "/crm/consultation-requests",
    response_model=CrmConsultationRequestListEnvelope,
    summary="Lịch sử yêu cầu tư vấn theo phạm vi quyền (có phân trang, lọc, sắp xếp)",
)
def get_crm_consultation_requests(
    account_id: Optional[int] = Query(None, gt=0),
    lead_id: Optional[int] = Query(None, gt=0),
    source_code: Optional[str] = Query(None),
    service_code: Optional[str] = Query(None),
    created_from: Optional[datetime] = Query(None),
    created_to: Optional[datetime] = Query(None),
    search: Optional[str] = Query(None, max_length=120),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort_by: Optional[str] = Query(None, description="id, created_at, request_code"),
    sort_order: Literal["asc", "desc"] = Query("desc"),
    current_user: User = Depends(
        require_permissions("crm:lead:read_all", "crm:lead:read_owned", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return list_consultation_requests_paginated(
        db,
        current_user,
        account_id=account_id,
        lead_id=lead_id,
        source_code=source_code,
        service_code=service_code,
        created_from=created_from,
        created_to=created_to,
        search=search,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
    )


# 5. Customer Needs & Version History (B8)


@router.get("/crm/leads/{lead_id}/needs", summary="Xem hồ sơ nhu cầu khách hàng (Customer Need) hiện hành của Lead")
def get_lead_needs(
    lead_id: int,
    current_user: User = Depends(
        require_permissions("crm:lead:read_all", "crm:lead:read_owned", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return {
        "success": True,
        "data": get_lead_customer_need_scoped(db, lead_id, current_user),
    }


@router.put("/crm/leads/{lead_id}/needs", summary="Tạo hoặc cập nhật nhu cầu khách hàng (tự động tăng version & lưu snapshot)")
def put_lead_needs(
    lead_id: int,
    payload: CustomerNeedUpsertRequest,
    request: Request,
    current_user: User = Depends(
        require_permissions("crm:activity:manage_all", "crm:activity:manage_owned", "crm:admin:emergency_override", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": upsert_lead_customer_need_scoped(
            db,
            lead_id,
            payload,
            current_user=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.get("/crm/leads/{lead_id}/need-histories", summary="Lịch sử toàn bộ phiên bản nhu cầu khách hàng (customer_need_histories)")
def get_lead_need_histories(
    lead_id: int,
    current_user: User = Depends(
        require_permissions("crm:lead:read_all", "crm:lead:read_owned", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return {
        "success": True,
        "data": list_lead_customer_need_histories_scoped(db, lead_id, current_user),
    }


# 6. Interactions (B9)


@router.get(
    "/crm/leads/{lead_id}/interactions",
    response_model=CrmInteractionListEnvelope,
    summary="Lịch sử tương tác chăm sóc khách hàng của Lead (có phân trang, lọc, sắp xếp)",
)
def get_lead_interactions(
    lead_id: int,
    interaction_channel: Optional[str] = Query(None),
    search: Optional[str] = Query(None, max_length=120),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort_by: Optional[str] = Query(None, description="id, interacted_at, created_at"),
    sort_order: Literal["asc", "desc"] = Query("desc"),
    current_user: User = Depends(
        require_permissions("crm:lead:read_all", "crm:lead:read_owned", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return list_lead_interactions_paginated(
        db,
        lead_id,
        current_user,
        interaction_channel=interaction_channel,
        search=search,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@router.post("/crm/leads/{lead_id}/interactions", status_code=201, summary="Ghi nhận tương tác mới cho Lead")
def post_lead_interaction(
    lead_id: int,
    payload: InteractionCreateRequest,
    request: Request,
    current_user: User = Depends(
        require_permissions("crm:activity:manage_all", "crm:activity:manage_owned", "crm:admin:emergency_override", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": create_lead_interaction_scoped(
            db,
            lead_id,
            payload,
            current_user=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.patch("/crm/interactions/{interaction_id}", summary="Cập nhật bản ghi tương tác trong phạm vi quyền")
def patch_crm_interaction(
    interaction_id: int,
    payload: InteractionUpdateRequest,
    request: Request,
    current_user: User = Depends(
        require_permissions("crm:activity:manage_all", "crm:activity:manage_owned", "crm:admin:emergency_override", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": update_interaction_scoped(
            db,
            interaction_id,
            payload,
            current_user=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


# 7. Follow-Ups (B10)


@router.get(
    "/crm/follow-ups",
    response_model=CrmFollowUpListEnvelope,
    summary="Danh sách Follow-up (phân trang, lọc theo trạng thái/ưu tiên/nhân viên/quá hạn, sắp xếp)",
)
def get_crm_follow_ups(
    lead_id: Optional[int] = Query(None, gt=0),
    assigned_employee_id: Optional[int] = Query(None, gt=0),
    status: Optional[str] = Query(None),
    priority: Optional[str] = Query(None),
    overdue_only: bool = Query(False),
    due_from: Optional[datetime] = Query(None),
    due_to: Optional[datetime] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort_by: Optional[str] = Query(None, description="id, due_at, priority, status, created_at"),
    sort_order: Literal["asc", "desc"] = Query("asc"),
    current_user: User = Depends(
        require_permissions("crm:lead:read_all", "crm:lead:read_owned", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return list_follow_ups_paginated(
        db,
        current_user,
        lead_id=lead_id,
        assigned_employee_id=assigned_employee_id,
        status_filter=status,
        priority=priority,
        overdue_only=overdue_only,
        due_from=due_from,
        due_to=due_to,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@router.post("/crm/follow-ups", status_code=201, summary="Tạo công việc Follow-up mới")
def post_crm_follow_up(
    payload: FollowUpCreateRequest,
    request: Request,
    current_user: User = Depends(
        require_permissions("crm:activity:manage_all", "crm:activity:manage_owned", "crm:admin:emergency_override", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": create_follow_up_scoped(
            db,
            payload,
            current_user=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.patch("/crm/follow-ups/{follow_up_id}", summary="Cập nhật Follow-up")
def patch_crm_follow_up(
    follow_up_id: int,
    payload: FollowUpUpdateRequest,
    request: Request,
    current_user: User = Depends(
        require_permissions("crm:activity:manage_all", "crm:activity:manage_owned", "crm:admin:emergency_override", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": update_follow_up_scoped(
            db,
            follow_up_id,
            payload,
            current_user=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.post("/crm/follow-ups/{follow_up_id}/complete", summary="Đánh dấu hoàn thành Follow-up")
def complete_crm_follow_up(
    follow_up_id: int,
    request: Request,
    payload: Optional[AdminOverrideFields] = Body(default=None),
    current_user: User = Depends(
        require_permissions("crm:activity:manage_all", "crm:activity:manage_owned", "crm:admin:emergency_override", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    ovr = payload or AdminOverrideFields()
    return {
        "success": True,
        "data": transition_follow_up_status_scoped(
            db,
            follow_up_id,
            target_status="COMPLETED",
            current_user=current_user,
            is_admin_override=ovr.is_admin_override,
            override_reason=ovr.override_reason,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.post("/crm/follow-ups/{follow_up_id}/cancel", summary="Hủy Follow-up")
def cancel_crm_follow_up(
    follow_up_id: int,
    request: Request,
    payload: Optional[AdminOverrideFields] = Body(default=None),
    current_user: User = Depends(
        require_permissions("crm:activity:manage_all", "crm:activity:manage_owned", "crm:admin:emergency_override", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    ovr = payload or AdminOverrideFields()
    return {
        "success": True,
        "data": transition_follow_up_status_scoped(
            db,
            follow_up_id,
            target_status="CANCELLED",
            current_user=current_user,
            is_admin_override=ovr.is_admin_override,
            override_reason=ovr.override_reason,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


# 8. Appointments (B11)


@router.get(
    "/crm/appointments",
    response_model=CrmAppointmentListEnvelope,
    summary="Danh sách lịch hẹn tư vấn (phân trang, lọc theo thời gian/trạng thái/hình thức/nhân viên, sắp xếp)",
)
def get_crm_appointments(
    lead_id: Optional[int] = Query(None, gt=0),
    host_employee_id: Optional[int] = Query(None, gt=0),
    status: Optional[str] = Query(None),
    meeting_format: Optional[str] = Query(None),
    start_from: Optional[datetime] = Query(None),
    start_to: Optional[datetime] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort_by: Optional[str] = Query(None, description="id, scheduled_start_at, status, created_at"),
    sort_order: Literal["asc", "desc"] = Query("asc"),
    current_user: User = Depends(
        require_permissions("crm:lead:read_all", "crm:lead:read_owned", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return list_appointments_paginated(
        db,
        current_user,
        lead_id=lead_id,
        host_employee_id=host_employee_id,
        status_filter=status,
        meeting_format=meeting_format,
        start_from=start_from,
        start_to=start_to,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@router.post("/crm/appointments", status_code=201, summary="Tạo lịch hẹn tư vấn mới (có kiểm tra thời gian bắt đầu/kết thúc)")
def post_crm_appointment(
    payload: AppointmentCreateRequest,
    request: Request,
    current_user: User = Depends(
        require_permissions("crm:activity:manage_all", "crm:activity:manage_owned", "crm:admin:emergency_override", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": create_appointment_scoped(
            db,
            payload,
            current_user=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.patch("/crm/appointments/{appointment_id}", summary="Cập nhật lịch hẹn tư vấn")
def patch_crm_appointment(
    appointment_id: int,
    payload: AppointmentUpdateRequest,
    request: Request,
    current_user: User = Depends(
        require_permissions("crm:activity:manage_all", "crm:activity:manage_owned", "crm:admin:emergency_override", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    return {
        "success": True,
        "data": update_appointment_scoped(
            db,
            appointment_id,
            payload,
            current_user=current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


@router.post("/crm/appointments/{appointment_id}/cancel", summary="Hủy lịch hẹn tư vấn")
def cancel_crm_appointment(
    appointment_id: int,
    request: Request,
    payload: Optional[AdminOverrideFields] = Body(default=None),
    current_user: User = Depends(
        require_permissions("crm:activity:manage_all", "crm:activity:manage_owned", "crm:admin:emergency_override", require_all=False)
    ),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    ip_address, user_agent = extract_request_metadata(request)
    ovr = payload or AdminOverrideFields()
    return {
        "success": True,
        "data": cancel_appointment_scoped(
            db,
            appointment_id,
            current_user=current_user,
            is_admin_override=ovr.is_admin_override,
            override_reason=ovr.override_reason,
            ip_address=ip_address,
            user_agent=user_agent,
        ),
    }


# 9. CRM Team Employees & Scoped Audit Logs (M3 preserved)


@router.get("/crm/employees", summary="Danh sách nhân viên Sales theo phạm vi quản lý")
def get_crm_employees(
    current_user: User = Depends(require_permissions("iam:employee:read")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    return {
        "success": True,
        "data": list_sales_employees_scoped(db, current_user),
    }


@router.get("/crm/audit-logs", summary="Nhật ký kiểm toán CRM (ADMIN / SALES_MANAGER)")
def get_crm_audit_logs(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(require_permissions("audit:log:read_crm")),
    db: Session = Depends(get_db),
) -> dict:
    assert_owned_database(db)
    perms = get_user_permission_codes(db, current_user)
    crm_scope_only = "audit:log:read_all" not in perms
    return {
        "success": True,
        "scope": "CRM_ONLY" if crm_scope_only else "ALL",
        "data": AuditService.list_logs(db, crm_scope_only=crm_scope_only, limit=limit, offset=offset),
    }
