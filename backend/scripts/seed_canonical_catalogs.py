"""Milestone M2 Objective 1: Idempotent Canonical Catalog Seeder.

Seeds the immutable reference catalogs defined in `docs/TASK_FINAL_ARCHITECTURE_BASELINE.md`:
1. 4 Official MVP Roles (`ADMIN`, `SALES_MANAGER`, `SALES_STAFF`, `MARKETING_ANALYST`).
2. Fine-grained Permissions (`permissions`) and Role-Permission mappings (`role_permissions`).
3. 12 Canonical Lead Sources (`lead_sources`).
4. 9 Canonical Marketing Services (`services`).
5. 8 Canonical Pipeline Stages (`pipeline_stages`).

Idempotency Contract:
- Uses stable unique codes (`code`) for all lookups.
- Re-running never creates duplicate rows and never overwrites user-managed transactional data.
"""

from __future__ import annotations

import argparse
from decimal import Decimal
from pathlib import Path
import sys
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.db_ownership import assert_owned_database
from app.core.config import (  # noqa: E402
    Settings,
    check_primary_db_migration_safety,
    is_protected_sqlite_url,
)
from app.db.session import build_engine  # noqa: E402
from app.models import (  # noqa: E402
    LeadSource,
    Permission,
    PipelineStage,
    Role,
    RolePermission,
    ServiceCatalog,
)

# 1. Four Official MVP Roles (Section 3.1)
CANONICAL_ROLE_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "code": "ADMIN",
        "display_name": "System & Operations Administrator",
        "description": "Manages users, employees, roles, permissions, dataset imports, privacy anonymization, and global audit logs. Read-only CRM audit access with explicit emergency override.",
        "is_system_role": True,
    },
    {
        "code": "SALES_MANAGER",
        "display_name": "Sales Manager",
        "description": "Business owner of CRM workspace. Manages all accounts, contacts, and leads; assigns Account Owners and Lead Owners independently; manages 8-stage pipeline including reopening closed leads.",
        "is_system_role": True,
    },
    {
        "code": "SALES_STAFF",
        "display_name": "Sales Staff (Account Executive)",
        "description": "Manages assigned accounts and leads; views non-owned shared customers in 2-tier masked directory mode.",
        "is_system_role": True,
    },
    {
        "code": "MARKETING_ANALYST",
        "display_name": "Marketing Intelligence Analyst",
        "description": "Executes campaign KPI analytics, breakdowns, timeline, EDA, K-Means campaign segmentation, ML forecasting, What-If simulations, and anonymous funnel summaries. Zero CRM PII access.",
        "is_system_role": True,
    },
)

# 2. Canonical Permissions & Role Assignments (Sections 3 & 9)
CANONICAL_PERMISSION_CATALOG: tuple[dict[str, Any], ...] = (
    {"code": "iam:user:manage", "module": "IAM", "description": "Create, update, lock/unlock internal users and revoke tokens"},
    {"code": "iam:employee:manage", "module": "IAM", "description": "Create and update employee profiles"},
    {"code": "iam:employee:read", "module": "IAM", "description": "View internal employee directory for assignment"},
    {"code": "iam:role:read", "module": "IAM", "description": "View roles and permissions catalog"},
    {"code": "audit:log:read_all", "module": "AUDIT", "description": "View global system and security audit logs"},
    {"code": "audit:log:read_crm", "module": "AUDIT", "description": "View CRM-scoped operational audit logs"},
    {"code": "privacy:contact:anonymize", "module": "PRIVACY", "description": "Execute GDPR/privacy contact PII anonymization"},
    {"code": "crm:account:read_all", "module": "CRM", "description": "View full PII and history for all CRM accounts"},
    {"code": "crm:account:read_owned", "module": "CRM", "description": "View full PII and history for owned CRM accounts"},
    {"code": "crm:account:read_shared_masked", "module": "CRM", "description": "View 2-tier masked summary for non-owned shared accounts"},
    {"code": "crm:account:write", "module": "CRM", "description": "Create and update permitted CRM accounts and contacts"},
    {"code": "crm:account:assign", "module": "CRM", "description": "Assign and reassign Account Owner independently"},
    {"code": "crm:lead:read_all", "module": "CRM", "description": "View all leads across the sales team"},
    {"code": "crm:lead:read_owned", "module": "CRM", "description": "View leads owned by the current employee"},
    {"code": "crm:lead:write_owned", "module": "CRM", "description": "Create leads and update leads owned by the current employee"},
    {"code": "crm:lead:write_all", "module": "CRM", "description": "Create and update any lead across the sales team"},
    {"code": "crm:lead:assign", "module": "CRM", "description": "Assign and reassign Lead Owner independently"},
    {"code": "crm:pipeline:transition_standard", "module": "CRM", "description": "Transition owned active leads through standard non-terminal stages"},
    {"code": "crm:pipeline:transition_fast_track", "module": "CRM", "description": "Fast-track intermediate active pipeline stages with mandatory note"},
    {"code": "crm:pipeline:reopen_terminal", "module": "CRM", "description": "Reopen WON or LOST leads with mandatory reopen_reason"},
    {"code": "crm:activity:manage_owned", "module": "CRM", "description": "Manage customer needs, interactions, follow-ups, and appointments on owned leads"},
    {"code": "crm:activity:manage_all", "module": "CRM", "description": "Manage customer needs, interactions, follow-ups, and appointments across team"},
    {"code": "crm:admin:emergency_override", "module": "CRM", "description": "Execute emergency CRM override with mandatory override_reason and audit flag"},
    {"code": "analytics:campaign:read", "module": "ANALYTICS", "description": "View campaign KPIs, breakdowns, timeline, EDA, and K-Means campaign segmentation"},
    {"code": "analytics:dataset:import", "module": "ANALYTICS", "description": "Import and validate empirical campaign datasets"},
    {"code": "analytics:funnel:read_anonymous", "module": "ANALYTICS", "description": "View aggregate anonymous lead funnel counts with zero PII"},
    {"code": "ml:model:execute", "module": "ML", "description": "Run ML campaign predictions, What-If simulations, and Decision Support evaluations"},
)

ROLE_PERMISSION_MATRIX: dict[str, tuple[str, ...]] = {
    "ADMIN": (
        "iam:user:manage",
        "iam:employee:manage",
        "iam:employee:read",
        "iam:role:read",
        "audit:log:read_all",
        "audit:log:read_crm",
        "privacy:contact:anonymize",
        "crm:account:read_all",
        "crm:lead:read_all",
        "crm:admin:emergency_override",
        "analytics:campaign:read",
        "analytics:dataset:import",
        "analytics:funnel:read_anonymous",
        "ml:model:execute",
    ),
    "SALES_MANAGER": (
        "iam:employee:read",
        "iam:role:read",
        "audit:log:read_crm",
        "crm:account:read_all",
        "crm:account:write",
        "crm:account:assign",
        "crm:lead:read_all",
        "crm:lead:write_all",
        "crm:lead:assign",
        "crm:pipeline:transition_standard",
        "crm:pipeline:transition_fast_track",
        "crm:pipeline:reopen_terminal",
        "crm:activity:manage_all",
        "analytics:campaign:read",
        "analytics:funnel:read_anonymous",
        "ml:model:execute",
    ),
    "SALES_STAFF": (
        "crm:account:read_owned",
        "crm:account:read_shared_masked",
        "crm:account:write",
        "crm:lead:read_owned",
        "crm:lead:write_owned",
        "crm:pipeline:transition_standard",
        "crm:activity:manage_owned",
    ),
    "MARKETING_ANALYST": (
        "analytics:campaign:read",
        "analytics:dataset:import",
        "analytics:funnel:read_anonymous",
        "ml:model:execute",
    ),
}

# 3. Twelve Canonical Lead Sources (Section 5.1)
CANONICAL_LEAD_SOURCE_CATALOG: tuple[dict[str, Any], ...] = (
    {"code": "WEBSITE", "display_name": "Website", "category": "Digital Inbound", "display_order": 1, "is_active": True},
    {"code": "FACEBOOK", "display_name": "Facebook", "category": "Social & Paid Ads", "display_order": 2, "is_active": True},
    {"code": "ZALO", "display_name": "Zalo", "category": "Messaging Inbound", "display_order": 3, "is_active": True},
    {"code": "WHATSAPP", "display_name": "WhatsApp", "category": "Messaging Inbound", "display_order": 4, "is_active": True},
    {"code": "PHONE", "display_name": "Phone", "category": "Direct Inbound", "display_order": 5, "is_active": True},
    {"code": "EMAIL", "display_name": "Email", "category": "Direct Inbound", "display_order": 6, "is_active": True},
    {"code": "REFERRAL", "display_name": "Referral", "category": "Relationship", "display_order": 7, "is_active": True},
    {"code": "PARTNER", "display_name": "Partner", "category": "Relationship", "display_order": 8, "is_active": True},
    {"code": "EVENT", "display_name": "Event", "category": "Offline & Field", "display_order": 9, "is_active": True},
    {"code": "OUTBOUND", "display_name": "Outbound", "category": "Proactive Sales", "display_order": 10, "is_active": True},
    {"code": "DIRECT", "display_name": "Direct", "category": "Direct Inbound", "display_order": 11, "is_active": True},
    {"code": "OTHER", "display_name": "Other", "category": "Unclassified", "display_order": 12, "is_active": True},
)

# 4. Nine Canonical Marketing Services (Section 2 & 7)
CANONICAL_SERVICE_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "code": "PAID_ADS",
        "name": "Quảng cáo trả phí (Paid Ads)",
        "category": "Digital Marketing",
        "description": "Tối ưu chiến dịch quảng cáo đa kênh dựa trên dữ liệu thực nghiệm 36 cấu hình × 52 tuần.",
        "has_empirical_ml_dataset": True,
        "is_active": True,
        "display_order": 1,
    },
    {
        "code": "MARKETING_ANALYTICS",
        "name": "Marketing Analytics (Phân tích dữ liệu Marketing)",
        "category": "Marketing Intelligence",
        "description": "Hệ thống đo lường KPI, phân tích Funnel, Audience, Retargeting, Creative và mô phỏng What-If.",
        "has_empirical_ml_dataset": True,
        "is_active": True,
        "display_order": 2,
    },
    {
        "code": "DIGITAL_MARKETING",
        "name": "Chiến lược Digital Marketing tổng thể",
        "category": "Digital Marketing",
        "description": "Tư vấn chiến lược tiếp thị số tích hợp đa điểm chạm cho doanh nghiệp bán lẻ và F&B.",
        "has_empirical_ml_dataset": False,
        "is_active": True,
        "display_order": 3,
    },
    {
        "code": "DIGITAL_TRANSFORMATION",
        "name": "Giải pháp Chuyển đổi số (Digital Transformation)",
        "category": "Website & Digital Solutions",
        "description": "Tích hợp quy trình vận hành CRM, dữ liệu khách hàng và tự động hóa quy trình kinh doanh.",
        "has_empirical_ml_dataset": False,
        "is_active": True,
        "display_order": 4,
    },
    {
        "code": "WEB_DESIGN",
        "name": "Thiết kế Website chuẩn chuyển đổi",
        "category": "Website & Digital Solutions",
        "description": "Thiết kế và phát triển nền tảng web thương mại tối ưu trải nghiệm người dùng (UI/UX).",
        "has_empirical_ml_dataset": False,
        "is_active": True,
        "display_order": 5,
    },
    {
        "code": "LOCAL_SEO_MAPS",
        "name": "Quản trị & Tối ưu Google Maps (Local SEO)",
        "category": "Digital Marketing",
        "description": "Tối ưu hiện diện thương hiệu địa phương cho chuỗi cửa hàng và điểm bán lẻ.",
        "has_empirical_ml_dataset": False,
        "is_active": True,
        "display_order": 6,
    },
    {
        "code": "CONTENT_SOCIAL",
        "name": "Content & Social Media Marketing",
        "category": "Digital Marketing",
        "description": "Xây dựng nội dung sáng tạo và cá nhân hóa thông điệp truyền thông mạng xã hội.",
        "has_empirical_ml_dataset": False,
        "is_active": True,
        "display_order": 7,
    },
    {
        "code": "INFLUENCER_KOL",
        "name": "Influencer / KOL / KOC Marketing",
        "category": "Digital Marketing",
        "description": "Kết nối và triển khai chiến dịch quảng bá cùng người có sức ảnh hưởng phù hợp tệp khách hàng.",
        "has_empirical_ml_dataset": False,
        "is_active": True,
        "display_order": 8,
    },
    {
        "code": "EMAIL_AUTOMATION",
        "name": "Email Marketing & Automation",
        "category": "Digital Marketing",
        "description": "Kịch bản chăm sóc tự động và giữ chân khách hàng theo hành trình mua sắm.",
        "has_empirical_ml_dataset": False,
        "is_active": True,
        "display_order": 9,
    },
)

# 5. Eight Canonical Pipeline Stages (Section 6.1)
CANONICAL_PIPELINE_STAGE_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "code": "NEW_LEAD",
        "display_name": "New Lead (Mới tiếp nhận)",
        "stage_order": 1,
        "is_terminal": False,
        "win_probability": Decimal("0.05"),
    },
    {
        "code": "CONTACTED",
        "display_name": "Contacted (Đã liên hệ)",
        "stage_order": 2,
        "is_terminal": False,
        "win_probability": Decimal("0.15"),
    },
    {
        "code": "QUALIFIED",
        "display_name": "Qualified (Đủ điều kiện)",
        "stage_order": 3,
        "is_terminal": False,
        "win_probability": Decimal("0.30"),
    },
    {
        "code": "CONSULTATION",
        "display_name": "Consultation (Đang tư vấn)",
        "stage_order": 4,
        "is_terminal": False,
        "win_probability": Decimal("0.50"),
    },
    {
        "code": "PROPOSAL",
        "display_name": "Proposal (Đã gửi đề xuất)",
        "stage_order": 5,
        "is_terminal": False,
        "win_probability": Decimal("0.70"),
    },
    {
        "code": "NEGOTIATION",
        "display_name": "Negotiation (Đang đàm phán)",
        "stage_order": 6,
        "is_terminal": False,
        "win_probability": Decimal("0.85"),
    },
    {
        "code": "WON",
        "display_name": "Won (Thành công)",
        "stage_order": 7,
        "is_terminal": True,
        "win_probability": Decimal("1.00"),
    },
    {
        "code": "LOST",
        "display_name": "Lost (Thất bại)",
        "stage_order": 8,
        "is_terminal": True,
        "win_probability": Decimal("0.00"),
    },
)


def seed_canonical_catalogs(db: Session) -> dict[str, int]:
    """Idempotently seed all 5 canonical reference catalogs in a single transaction."""
    assert_owned_database(db, operational=True)
    stats = {
        "roles_inserted": 0,
        "roles_total": 0,
        "permissions_inserted": 0,
        "permissions_total": 0,
        "role_permissions_inserted": 0,
        "role_permissions_total": 0,
        "lead_sources_inserted": 0,
        "lead_sources_total": 0,
        "services_inserted": 0,
        "services_total": 0,
        "pipeline_stages_inserted": 0,
        "pipeline_stages_total": 0,
    }

    # 1. Roles
    existing_roles = {r.code: r for r in db.scalars(select(Role)).all()}
    for item in CANONICAL_ROLE_CATALOG:
        code = item["code"]
        if code not in existing_roles:
            role_obj = Role(**item)
            db.add(role_obj)
            db.flush()
            existing_roles[code] = role_obj
            stats["roles_inserted"] += 1

    # 2. Permissions
    existing_perms = {p.code: p for p in db.scalars(select(Permission)).all()}
    for item in CANONICAL_PERMISSION_CATALOG:
        code = item["code"]
        if code not in existing_perms:
            perm_obj = Permission(**item)
            db.add(perm_obj)
            db.flush()
            existing_perms[code] = perm_obj
            stats["permissions_inserted"] += 1

    # 3. RolePermissions
    existing_pairs = {
        (rp.role_id, rp.permission_id)
        for rp in db.scalars(select(RolePermission)).all()
    }
    for role_code, perm_codes in ROLE_PERMISSION_MATRIX.items():
        role_obj = existing_roles[role_code]
        for perm_code in perm_codes:
            perm_obj = existing_perms[perm_code]
            pair = (role_obj.id, perm_obj.id)
            if pair not in existing_pairs:
                db.add(RolePermission(role_id=role_obj.id, permission_id=perm_obj.id))
                existing_pairs.add(pair)
                stats["role_permissions_inserted"] += 1

    # 4. LeadSources (12 canonical sources)
    existing_sources = {s.code: s for s in db.scalars(select(LeadSource)).all()}
    for item in CANONICAL_LEAD_SOURCE_CATALOG:
        code = item["code"]
        if code not in existing_sources:
            src_obj = LeadSource(**item)
            db.add(src_obj)
            db.flush()
            existing_sources[code] = src_obj
            stats["lead_sources_inserted"] += 1

    # 5. Services (9 canonical marketing services)
    existing_services = {s.code: s for s in db.scalars(select(ServiceCatalog)).all()}
    for item in CANONICAL_SERVICE_CATALOG:
        code = item["code"]
        if code not in existing_services:
            svc_obj = ServiceCatalog(**item)
            db.add(svc_obj)
            db.flush()
            existing_services[code] = svc_obj
            stats["services_inserted"] += 1

    # 6. PipelineStages (8 canonical stages)
    existing_stages = {ps.code: ps for ps in db.scalars(select(PipelineStage)).all()}
    for item in CANONICAL_PIPELINE_STAGE_CATALOG:
        code = item["code"]
        if code not in existing_stages:
            stg_obj = PipelineStage(**item)
            db.add(stg_obj)
            db.flush()
            existing_stages[code] = stg_obj
            stats["pipeline_stages_inserted"] += 1

    db.commit()

    stats["roles_total"] = len(existing_roles)
    stats["permissions_total"] = len(existing_perms)
    stats["role_permissions_total"] = len(existing_pairs)
    stats["lead_sources_total"] = len(existing_sources)
    stats["services_total"] = len(existing_services)
    stats["pipeline_stages_total"] = len(existing_stages)
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url",
        default=None,
        help="Target SQLAlchemy database URL (defaults to configured DATABASE_URL).",
    )
    args = parser.parse_args(argv)

    cfg = Settings()
    target_url = args.database_url or cfg.normalized_database_url
    if is_protected_sqlite_url(target_url):
        check_primary_db_migration_safety(target_url)

    eng = build_engine(target_url)
    assert_owned_database(eng, operational=True)
    session_factory = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    try:
        with session_factory() as session:
            result = seed_canonical_catalogs(session)
        print("Canonical catalogs seeded successfully:")
        for k, v in result.items():
            print(f"  {k}: {v}")
        return 0
    finally:
        eng.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
