"""Upgrade platform schema from 0002_auth_and_crm (14 tables) to frozen 28-table PostgreSQL architecture.

Revision ID: 0003_postgresql_restructured
Revises: 0002_auth_and_crm
Create Date: 2026-11-19 23:45:00

Authoritative Specification:
`docs/TASK_FINAL_ARCHITECTURE_BASELINE.md`
"""

from __future__ import annotations

import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

# NOTE: Revision ID must be <= 32 chars to fit Alembic's default VARCHAR(32) version_num column in PostgreSQL.
revision: str = "0003_postgresql_restructured"
down_revision: Union[str, None] = "0002_auth_and_crm"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSONBType = JSONB().with_variant(sa.JSON(), "sqlite")
BigIntPKType = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def _dialect_name() -> str:
    bind = op.get_bind()
    return bind.dialect.name if bind is not None else "postgresql"


def _is_offline_mode() -> bool:
    return bool(op.get_context().as_sql)


def _scalar_count(table_name: str) -> int:
    if _is_offline_mode():
        return 0
    bind = op.get_bind()
    res = bind.execute(sa.text(f"SELECT COUNT(*) FROM {table_name}"))
    return int(res.scalar() or 0)


def upgrade() -> None:
    dialect = _dialect_name()
    offline = _is_offline_mode()

    # =========================================================================
    # 1. Domain B1 (IAM): roles, permissions, role_permissions, users,
    #    revoked_tokens, employees
    # =========================================================================

    # 1A. roles (MODIFY)
    op.add_column(
        "roles",
        sa.Column("is_system_role", sa.Boolean(), server_default=sa.true(), nullable=False),
    )

    # 1B. permissions (ADD)
    op.create_table(
        "permissions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=80), nullable=False),
        sa.Column("module", sa.String(length=40), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_permissions_code"), "permissions", ["code"], unique=True)
    op.create_index(op.f("ix_permissions_module"), "permissions", ["module"], unique=False)

    # 1C. role_permissions (ADD)
    op.create_table(
        "role_permissions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("role_id", sa.Integer(), nullable=False),
        sa.Column("permission_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["permission_id"], ["permissions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("role_id", "permission_id", name="uq_role_permissions_pair"),
    )
    op.create_index(op.f("ix_role_permissions_permission_id"), "role_permissions", ["permission_id"], unique=False)
    op.create_index(op.f("ix_role_permissions_role_id"), "role_permissions", ["role_id"], unique=False)

    # 1D. users (MODIFY)
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(
            sa.Column("failed_login_attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        )
        batch_op.add_column(sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("(CURRENT_TIMESTAMP)"),
                nullable=False,
            ),
        )

    # 1E. revoked_tokens (ADD)
    op.create_table(
        "revoked_tokens",
        sa.Column("id", BigIntPKType, autoincrement=True, nullable=False),
        sa.Column("jti", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column(
            "revoked_reason",
            sa.String(length=80),
            server_default=sa.text("'USER_LOGOUT'"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "revoked_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_revoked_tokens_expires_at"), "revoked_tokens", ["expires_at"], unique=False)
    op.create_index(op.f("ix_revoked_tokens_jti"), "revoked_tokens", ["jti"], unique=True)
    op.create_index(op.f("ix_revoked_tokens_user_id"), "revoked_tokens", ["user_id"], unique=False)

    # 1F. employees (MODIFY: add full_name, job_title, phone, is_active, updated_at; migrate title -> job_title)
    with op.batch_alter_table("employees") as batch_op:
        batch_op.add_column(
            sa.Column("full_name", sa.String(length=120), server_default=sa.text("''"), nullable=False),
        )
        batch_op.add_column(
            sa.Column("job_title", sa.String(length=80), server_default=sa.text("''"), nullable=False),
        )
        batch_op.add_column(sa.Column("phone", sa.String(length=30), nullable=True))
        batch_op.add_column(
            sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        )
        batch_op.add_column(
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("(CURRENT_TIMESTAMP)"),
                nullable=False,
            ),
        )
    if not offline:
        op.execute(
            sa.text(
                "UPDATE employees SET job_title = title, "
                "full_name = COALESCE((SELECT u.full_name FROM users u WHERE u.id = employees.user_id), employee_code)"
            )
        )
    with op.batch_alter_table("employees") as batch_op:
        batch_op.drop_column("title")

    # =========================================================================
    # 2. Domain B2 & B3 New Catalogs & Core Tables:
    #    lead_sources, services (MODIFY), pipeline_stages, crm_accounts,
    #    contacts, leads, account_assignments, customer_needs,
    #    customer_need_histories, follow_ups
    # =========================================================================

    # 2A. lead_sources (ADD - 12 canonical acquisition sources)
    op.create_table(
        "lead_sources",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=30), nullable=False),
        sa.Column("display_name", sa.String(length=80), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("display_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.CheckConstraint(
            "code IN ('WEBSITE', 'FACEBOOK', 'ZALO', 'WHATSAPP', 'PHONE', 'EMAIL', "
            "'REFERRAL', 'PARTNER', 'EVENT', 'OUTBOUND', 'DIRECT', 'OTHER')",
            name="ck_lead_sources_canonical_code",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_lead_sources_code"), "lead_sources", ["code"], unique=True)

    # 2B. services (KEEP / extend display_order)
    op.add_column(
        "services",
        sa.Column("display_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    if dialect == "postgresql":
        op.create_check_constraint(
            "ck_services_canonical_code",
            "services",
            "code IN ('PAID_ADS', 'MARKETING_ANALYTICS', 'DIGITAL_MARKETING', "
            "'DIGITAL_TRANSFORMATION', 'WEB_DESIGN', 'LOCAL_SEO_MAPS', "
            "'CONTENT_SOCIAL', 'INFLUENCER_KOL', 'EMAIL_AUTOMATION')",
        )

    # 2C. pipeline_stages (ADD - 8 canonical pipeline stages)
    op.create_table(
        "pipeline_stages",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=30), nullable=False),
        sa.Column("display_name", sa.String(length=80), nullable=False),
        sa.Column("stage_order", sa.Integer(), nullable=False),
        sa.Column("is_terminal", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("win_probability", sa.Numeric(precision=4, scale=2), nullable=False),
        sa.CheckConstraint(
            "code IN ('NEW_LEAD', 'CONTACTED', 'QUALIFIED', 'CONSULTATION', "
            "'PROPOSAL', 'NEGOTIATION', 'WON', 'LOST')",
            name="ck_pipeline_stages_canonical_code",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_pipeline_stages_code"), "pipeline_stages", ["code"], unique=True)
    op.create_index(op.f("ix_pipeline_stages_stage_order"), "pipeline_stages", ["stage_order"], unique=True)

    # 2D. crm_accounts (REPLACE customers)
    op.create_table(
        "crm_accounts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_code", sa.String(length=30), nullable=False),
        sa.Column("account_name", sa.String(length=150), nullable=False),
        sa.Column(
            "account_type",
            sa.String(length=20),
            server_default=sa.text("'BUSINESS'"),
            nullable=False,
        ),
        sa.Column("account_owner_employee_id", sa.Integer(), nullable=True),
        sa.Column("industry", sa.String(length=80), nullable=True),
        sa.Column("website_url", sa.String(length=255), nullable=True),
        sa.Column("tax_id", sa.String(length=50), nullable=True),
        sa.Column("company_size_hint", sa.String(length=50), nullable=True),
        sa.Column("monthly_budget_hint", sa.String(length=60), nullable=True),
        sa.Column("normalized_primary_email", sa.String(length=120), nullable=True),
        sa.Column("normalized_primary_phone", sa.String(length=30), nullable=True),
        sa.Column("has_duplicate_warning", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("duplicate_warning_notes", sa.Text(), nullable=True),
        sa.Column("is_anonymized", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("is_archived", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "account_type IN ('INDIVIDUAL', 'BUSINESS', 'PARTNER')",
            name="ck_crm_accounts_account_type",
        ),
        sa.ForeignKeyConstraint(["account_owner_employee_id"], ["employees.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_crm_accounts_account_code"), "crm_accounts", ["account_code"], unique=True)
    op.create_index(
        op.f("ix_crm_accounts_account_owner_employee_id"),
        "crm_accounts",
        ["account_owner_employee_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_crm_accounts_normalized_primary_email"),
        "crm_accounts",
        ["normalized_primary_email"],
        unique=False,
    )
    op.create_index(
        op.f("ix_crm_accounts_normalized_primary_phone"),
        "crm_accounts",
        ["normalized_primary_phone"],
        unique=False,
    )

    # 2E. contacts (ADD)
    op.create_table(
        "contacts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("full_name", sa.String(length=120), nullable=False),
        sa.Column("email", sa.String(length=120), nullable=True),
        sa.Column("normalized_email", sa.String(length=120), nullable=True),
        sa.Column("phone", sa.String(length=30), nullable=True),
        sa.Column("normalized_phone", sa.String(length=30), nullable=True),
        sa.Column("job_title", sa.String(length=80), nullable=True),
        sa.Column("is_primary", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("is_anonymized", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("is_archived", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["account_id"], ["crm_accounts.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_contacts_account_id"), "contacts", ["account_id"], unique=False)
    op.create_index(op.f("ix_contacts_email"), "contacts", ["email"], unique=False)
    op.create_index(op.f("ix_contacts_normalized_email"), "contacts", ["normalized_email"], unique=False)
    op.create_index(op.f("ix_contacts_normalized_phone"), "contacts", ["normalized_phone"], unique=False)
    op.create_index(op.f("ix_contacts_phone"), "contacts", ["phone"], unique=False)
    op.create_index(
        "uq_contacts_one_primary_per_account",
        "contacts",
        ["account_id"],
        unique=True,
        postgresql_where=sa.text("is_primary = TRUE AND is_archived = FALSE"),
        sqlite_where=sa.text("is_primary = 1 AND is_archived = 0"),
    )

    # 2F. leads (ADD)
    op.create_table(
        "leads",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("lead_code", sa.String(length=30), nullable=False),
        sa.Column("title", sa.String(length=180), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("primary_contact_id", sa.Integer(), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column(
            "creation_mode",
            sa.String(length=30),
            server_default=sa.text("'PUBLIC_FORM'"),
            nullable=False,
        ),
        sa.Column("source_detail", sa.String(length=255), nullable=True),
        sa.Column("utm_source", sa.String(length=100), nullable=True),
        sa.Column("utm_medium", sa.String(length=100), nullable=True),
        sa.Column("utm_campaign", sa.String(length=150), nullable=True),
        sa.Column("utm_content", sa.String(length=150), nullable=True),
        sa.Column("utm_term", sa.String(length=150), nullable=True),
        sa.Column("referrer_url", sa.String(length=500), nullable=True),
        sa.Column("current_stage_id", sa.Integer(), nullable=False),
        sa.Column(
            "current_stage_code",
            sa.String(length=30),
            server_default=sa.text("'NEW_LEAD'"),
            nullable=False,
        ),
        sa.Column("lead_owner_employee_id", sa.Integer(), nullable=True),
        sa.Column("estimated_value", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("budget_range_hint", sa.String(length=60), nullable=True),
        sa.Column("lost_reason", sa.Text(), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reopened_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("has_duplicate_warning", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("duplicate_warning_notes", sa.Text(), nullable=True),
        sa.Column("is_archived", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "creation_mode IN ('PUBLIC_FORM', 'SALES_MANUAL', 'SYSTEM_MIGRATION')",
            name="ck_leads_creation_mode",
        ),
        sa.CheckConstraint(
            "current_stage_code IN ('NEW_LEAD', 'CONTACTED', 'QUALIFIED', 'CONSULTATION', "
            "'PROPOSAL', 'NEGOTIATION', 'WON', 'LOST')",
            name="ck_leads_current_stage_code",
        ),
        sa.ForeignKeyConstraint(["account_id"], ["crm_accounts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["current_stage_id"], ["pipeline_stages.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["lead_owner_employee_id"], ["employees.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["primary_contact_id"], ["contacts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["source_id"], ["lead_sources.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_leads_account_id"), "leads", ["account_id"], unique=False)
    op.create_index(op.f("ix_leads_current_stage_code"), "leads", ["current_stage_code"], unique=False)
    op.create_index(op.f("ix_leads_current_stage_id"), "leads", ["current_stage_id"], unique=False)
    op.create_index(op.f("ix_leads_lead_code"), "leads", ["lead_code"], unique=True)
    op.create_index(op.f("ix_leads_lead_owner_employee_id"), "leads", ["lead_owner_employee_id"], unique=False)
    op.create_index(op.f("ix_leads_primary_contact_id"), "leads", ["primary_contact_id"], unique=False)
    op.create_index(op.f("ix_leads_source_id"), "leads", ["source_id"], unique=False)

    # 2G. account_assignments (ADD)
    op.create_table(
        "account_assignments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("previous_owner_employee_id", sa.Integer(), nullable=True),
        sa.Column("new_owner_employee_id", sa.Integer(), nullable=False),
        sa.Column("assigned_by_user_id", sa.Integer(), nullable=False),
        sa.Column("assignment_reason", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["account_id"], ["crm_accounts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["assigned_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["new_owner_employee_id"], ["employees.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["previous_owner_employee_id"], ["employees.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_account_assignments_account_id"), "account_assignments", ["account_id"], unique=False)
    op.create_index(
        op.f("ix_account_assignments_assigned_by_user_id"),
        "account_assignments",
        ["assigned_by_user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_account_assignments_new_owner_employee_id"),
        "account_assignments",
        ["new_owner_employee_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_account_assignments_previous_owner_employee_id"),
        "account_assignments",
        ["previous_owner_employee_id"],
        unique=False,
    )
    op.create_index(
        "uq_account_assignments_one_active",
        "account_assignments",
        ["account_id"],
        unique=True,
        postgresql_where=sa.text("is_active = TRUE"),
        sqlite_where=sa.text("is_active = 1"),
    )

    # 2H. customer_needs (ADD)
    op.create_table(
        "customer_needs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("lead_id", sa.Integer(), nullable=False),
        sa.Column("version_number", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("primary_objective", sa.String(length=180), nullable=False),
        sa.Column("interested_service_codes_json", JSONBType, nullable=False),
        sa.Column("target_channels_json", JSONBType, nullable=False),
        sa.Column("estimated_weekly_budget_min", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("estimated_weekly_budget_max", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("timeline_expectation", sa.String(length=100), nullable=True),
        sa.Column("pain_points", sa.Text(), nullable=True),
        sa.Column("internal_qualification_notes", sa.Text(), nullable=True),
        sa.Column("updated_by_employee_id", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["updated_by_employee_id"], ["employees.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_customer_needs_lead_id"), "customer_needs", ["lead_id"], unique=True)
    op.create_index(
        op.f("ix_customer_needs_updated_by_employee_id"),
        "customer_needs",
        ["updated_by_employee_id"],
        unique=False,
    )

    # 2I. customer_need_histories (ADD)
    op.create_table(
        "customer_need_histories",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("customer_need_id", sa.Integer(), nullable=False),
        sa.Column("lead_id", sa.Integer(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("snapshot_payload", JSONBType, nullable=False),
        sa.Column("change_summary", sa.String(length=255), nullable=False),
        sa.Column("updated_by_employee_id", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["customer_need_id"], ["customer_needs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["updated_by_employee_id"], ["employees.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("customer_need_id", "version_number", name="uq_customer_need_histories_version"),
    )
    op.create_index(
        op.f("ix_customer_need_histories_customer_need_id"),
        "customer_need_histories",
        ["customer_need_id"],
        unique=False,
    )
    op.create_index(op.f("ix_customer_need_histories_lead_id"), "customer_need_histories", ["lead_id"], unique=False)
    op.create_index(
        op.f("ix_customer_need_histories_updated_by_employee_id"),
        "customer_need_histories",
        ["updated_by_employee_id"],
        unique=False,
    )

    # 2J. follow_ups (ADD)
    op.create_table(
        "follow_ups",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("lead_id", sa.Integer(), nullable=False),
        sa.Column("assigned_employee_id", sa.Integer(), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), nullable=False),
        sa.Column("task_title", sa.String(length=180), nullable=False),
        sa.Column("task_notes", sa.Text(), nullable=True),
        sa.Column("priority", sa.String(length=20), server_default=sa.text("'MEDIUM'"), nullable=False),
        sa.Column("status", sa.String(length=20), server_default=sa.text("'PENDING'"), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "priority IN ('LOW', 'MEDIUM', 'HIGH', 'URGENT')",
            name="ck_follow_ups_priority",
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'COMPLETED', 'CANCELLED')",
            name="ck_follow_ups_status",
        ),
        sa.ForeignKeyConstraint(["assigned_employee_id"], ["employees.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_follow_ups_assigned_employee_id"), "follow_ups", ["assigned_employee_id"], unique=False)
    op.create_index(op.f("ix_follow_ups_created_by_user_id"), "follow_ups", ["created_by_user_id"], unique=False)
    op.create_index(op.f("ix_follow_ups_due_at"), "follow_ups", ["due_at"], unique=False)
    op.create_index(op.f("ix_follow_ups_lead_id"), "follow_ups", ["lead_id"], unique=False)
    op.create_index(op.f("ix_follow_ups_status"), "follow_ups", ["status"], unique=False)

    # =========================================================================
    # 3. Restructure 0002 CRM/Sales Ops/Audit tables into final 0003 schema
    #    while preserving any pre-existing 0002 rows (Path B / TG-02 support)
    # =========================================================================

    # Drop old indexes before renaming 0002 tables
    op.drop_index(op.f("ix_audit_logs_actor_user_id"), table_name="audit_logs")
    op.drop_index(op.f("ix_audit_logs_action"), table_name="audit_logs")
    op.drop_index(op.f("ix_appointments_request_id"), table_name="appointments")
    op.drop_index(op.f("ix_appointments_assigned_employee_id"), table_name="appointments")
    op.drop_index(op.f("ix_customer_interactions_request_id"), table_name="customer_interactions")
    op.drop_index(op.f("ix_consultation_histories_request_id"), table_name="consultation_histories")
    op.drop_index(op.f("ix_lead_assignments_request_id"), table_name="lead_assignments")
    op.drop_index(op.f("ix_lead_assignments_assigned_employee_id"), table_name="lead_assignments")
    op.drop_index(op.f("ix_consultation_request_services_service_id"), table_name="consultation_request_services")
    op.drop_index(op.f("ix_consultation_request_services_request_id"), table_name="consultation_request_services")
    with op.batch_alter_table("consultation_request_services") as batch_op:
        batch_op.drop_constraint("uq_request_service_pair", type_="unique")
    op.drop_index(op.f("ix_consultation_requests_status"), table_name="consultation_requests")
    op.drop_index(op.f("ix_consultation_requests_request_code"), table_name="consultation_requests")
    op.drop_index(op.f("ix_consultation_requests_customer_id"), table_name="consultation_requests")
    op.drop_index(op.f("ix_consultation_requests_assigned_employee_id"), table_name="consultation_requests")
    op.drop_index(op.f("ix_customers_user_id"), table_name="customers")
    op.drop_index(op.f("ix_customers_email"), table_name="customers")

    op.rename_table("consultation_requests", "_legacy_0002_consultation_requests")
    op.rename_table("consultation_request_services", "_legacy_0002_crs")
    op.rename_table("lead_assignments", "_legacy_0002_lead_assignments")
    op.rename_table("appointments", "_legacy_0002_appointments")
    op.rename_table("audit_logs", "_legacy_0002_audit_logs")

    # 3A. consultation_requests (MODIFY - linked to account_id, contact_id, lead_id, source_id; NO assigned_employee_id)
    op.create_table(
        "consultation_requests",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("request_code", sa.String(length=30), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("contact_id", sa.Integer(), nullable=False),
        sa.Column("lead_id", sa.Integer(), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("submitted_name", sa.String(length=120), nullable=False),
        sa.Column("submitted_email", sa.String(length=120), nullable=False),
        sa.Column("submitted_phone", sa.String(length=30), nullable=True),
        sa.Column("company_name", sa.String(length=150), nullable=True),
        sa.Column("budget_range", sa.String(length=60), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("utm_source", sa.String(length=100), nullable=True),
        sa.Column("utm_medium", sa.String(length=100), nullable=True),
        sa.Column("utm_campaign", sa.String(length=150), nullable=True),
        sa.Column("utm_content", sa.String(length=150), nullable=True),
        sa.Column("utm_term", sa.String(length=150), nullable=True),
        sa.Column("referrer_url", sa.String(length=500), nullable=True),
        sa.Column("privacy_consent_accepted", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column(
            "privacy_consent_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("client_ip_hash", sa.String(length=64), nullable=True),
        sa.Column("idempotency_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("is_anonymized", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["account_id"], ["crm_accounts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["contact_id"], ["contacts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["source_id"], ["lead_sources.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_consultation_requests_account_id"), "consultation_requests", ["account_id"], unique=False)
    op.create_index(op.f("ix_consultation_requests_contact_id"), "consultation_requests", ["contact_id"], unique=False)
    op.create_index(
        op.f("ix_consultation_requests_idempotency_fingerprint"),
        "consultation_requests",
        ["idempotency_fingerprint"],
        unique=False,
    )
    op.create_index(op.f("ix_consultation_requests_lead_id"), "consultation_requests", ["lead_id"], unique=False)
    op.create_index(
        op.f("ix_consultation_requests_request_code"),
        "consultation_requests",
        ["request_code"],
        unique=True,
    )
    op.create_index(op.f("ix_consultation_requests_source_id"), "consultation_requests", ["source_id"], unique=False)
    op.create_index(
        op.f("ix_consultation_requests_submitted_email"),
        "consultation_requests",
        ["submitted_email"],
        unique=False,
    )

    # 3B. consultation_request_services (KEEP structure, point FK to new consultation_requests)
    op.create_table(
        "consultation_request_services",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.Integer(), nullable=False),
        sa.Column("service_id", sa.Integer(), nullable=False),
        sa.Column("service_code", sa.String(length=50), nullable=False),
        sa.Column("service_name", sa.String(length=120), nullable=False),
        sa.ForeignKeyConstraint(["request_id"], ["consultation_requests.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["service_id"], ["services.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("request_id", "service_id", name="uq_request_service_pair"),
    )
    op.create_index(
        op.f("ix_consultation_request_services_request_id"),
        "consultation_request_services",
        ["request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_consultation_request_services_service_id"),
        "consultation_request_services",
        ["service_id"],
        unique=False,
    )

    # 3C. lead_assignments (MODIFY - links to leads.id with partial unique active index)
    op.create_table(
        "lead_assignments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("lead_id", sa.Integer(), nullable=False),
        sa.Column("previous_owner_employee_id", sa.Integer(), nullable=True),
        sa.Column("new_owner_employee_id", sa.Integer(), nullable=False),
        sa.Column("assigned_by_user_id", sa.Integer(), nullable=False),
        sa.Column("assignment_reason", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["assigned_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["new_owner_employee_id"], ["employees.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["previous_owner_employee_id"], ["employees.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_lead_assignments_assigned_by_user_id"),
        "lead_assignments",
        ["assigned_by_user_id"],
        unique=False,
    )
    op.create_index(op.f("ix_lead_assignments_lead_id"), "lead_assignments", ["lead_id"], unique=False)
    op.create_index(
        op.f("ix_lead_assignments_new_owner_employee_id"),
        "lead_assignments",
        ["new_owner_employee_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_lead_assignments_previous_owner_employee_id"),
        "lead_assignments",
        ["previous_owner_employee_id"],
        unique=False,
    )
    op.create_index(
        "uq_lead_assignments_one_active",
        "lead_assignments",
        ["lead_id"],
        unique=True,
        postgresql_where=sa.text("is_active = TRUE"),
        sqlite_where=sa.text("is_active = 1"),
    )

    # 3D. status_histories (MODIFY from consultation_histories)
    op.create_table(
        "status_histories",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("lead_id", sa.Integer(), nullable=False),
        sa.Column("from_stage_id", sa.Integer(), nullable=True),
        sa.Column("from_stage_code", sa.String(length=30), nullable=True),
        sa.Column("to_stage_id", sa.Integer(), nullable=False),
        sa.Column("to_stage_code", sa.String(length=30), nullable=False),
        sa.Column("changed_by_user_id", sa.Integer(), nullable=True),
        sa.Column("is_reopen_transition", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("change_note", sa.Text(), nullable=True),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "to_stage_code IN ('NEW_LEAD', 'CONTACTED', 'QUALIFIED', 'CONSULTATION', "
            "'PROPOSAL', 'NEGOTIATION', 'WON', 'LOST')",
            name="ck_status_histories_to_stage_code",
        ),
        sa.ForeignKeyConstraint(["changed_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["from_stage_id"], ["pipeline_stages.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["to_stage_id"], ["pipeline_stages.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_status_histories_changed_by_user_id"),
        "status_histories",
        ["changed_by_user_id"],
        unique=False,
    )
    op.create_index(op.f("ix_status_histories_from_stage_id"), "status_histories", ["from_stage_id"], unique=False)
    op.create_index(op.f("ix_status_histories_lead_id"), "status_histories", ["lead_id"], unique=False)
    op.create_index(op.f("ix_status_histories_to_stage_id"), "status_histories", ["to_stage_id"], unique=False)

    # 3E. interactions (MODIFY from customer_interactions)
    op.create_table(
        "interactions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("lead_id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("contact_id", sa.Integer(), nullable=True),
        sa.Column("actor_user_id", sa.Integer(), nullable=False),
        sa.Column("employee_id", sa.Integer(), nullable=True),
        sa.Column("interaction_channel", sa.String(length=40), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("internal_notes", sa.Text(), nullable=True),
        sa.Column(
            "interacted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["account_id"], ["crm_accounts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["contact_id"], ["contacts.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_interactions_account_id"), "interactions", ["account_id"], unique=False)
    op.create_index(op.f("ix_interactions_actor_user_id"), "interactions", ["actor_user_id"], unique=False)
    op.create_index(op.f("ix_interactions_contact_id"), "interactions", ["contact_id"], unique=False)
    op.create_index(op.f("ix_interactions_employee_id"), "interactions", ["employee_id"], unique=False)
    op.create_index(op.f("ix_interactions_lead_id"), "interactions", ["lead_id"], unique=False)

    # 3F. appointments (MODIFY)
    op.create_table(
        "appointments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("lead_id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("contact_id", sa.Integer(), nullable=True),
        sa.Column("host_employee_id", sa.Integer(), nullable=True),
        sa.Column("scheduled_start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scheduled_end_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "meeting_format",
            sa.String(length=40),
            server_default=sa.text("'ONLINE_MEETING'"),
            nullable=False,
        ),
        sa.Column("meeting_link_or_location", sa.String(length=255), nullable=True),
        sa.Column(
            "status",
            sa.String(length=40),
            server_default=sa.text("'SCHEDULED'"),
            nullable=False,
        ),
        sa.Column("agenda_notes", sa.Text(), nullable=True),
        sa.Column("internal_notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('SCHEDULED', 'COMPLETED', 'CANCELLED', 'RESCHEDULED', 'NO_SHOW')",
            name="ck_appointments_status",
        ),
        sa.ForeignKeyConstraint(["account_id"], ["crm_accounts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["contact_id"], ["contacts.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["host_employee_id"], ["employees.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_appointments_account_id"), "appointments", ["account_id"], unique=False)
    op.create_index(op.f("ix_appointments_contact_id"), "appointments", ["contact_id"], unique=False)
    op.create_index(op.f("ix_appointments_host_employee_id"), "appointments", ["host_employee_id"], unique=False)
    op.create_index(op.f("ix_appointments_lead_id"), "appointments", ["lead_id"], unique=False)
    op.create_index(op.f("ix_appointments_scheduled_start_at"), "appointments", ["scheduled_start_at"], unique=False)
    op.create_index(op.f("ix_appointments_status"), "appointments", ["status"], unique=False)

    # 3G. audit_logs (MODIFY - Domain B4: JSONB deltas, override fields, ip_address, user_agent)
    op.create_table(
        "audit_logs",
        sa.Column("id", BigIntPKType, autoincrement=True, nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("actor_role", sa.String(length=40), nullable=False),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("entity_type", sa.String(length=60), nullable=False),
        sa.Column("entity_id", sa.String(length=60), nullable=False),
        sa.Column("previous_value", JSONBType, nullable=True),
        sa.Column("new_value", JSONBType, nullable=True),
        sa.Column("is_admin_override", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("override_reason", sa.Text(), nullable=True),
        sa.Column("ip_address", sa.String(length=45), nullable=True),
        sa.Column("user_agent", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_audit_logs_action"), "audit_logs", ["action"], unique=False)
    op.create_index(op.f("ix_audit_logs_actor_user_id"), "audit_logs", ["actor_user_id"], unique=False)
    op.create_index(op.f("ix_audit_logs_created_at"), "audit_logs", ["created_at"], unique=False)
    op.create_index(op.f("ix_audit_logs_entity_id"), "audit_logs", ["entity_id"], unique=False)
    op.create_index(op.f("ix_audit_logs_entity_type"), "audit_logs", ["entity_type"], unique=False)

    # 3H. If upgrading an existing 0002 database that already has data (Path B / TG-02),
    #     preserve and transform existing rows into the new 0003 schema before dropping legacy tables.
    if not offline:
        legacy_cust_count = _scalar_count("customers")
        legacy_req_count = _scalar_count("_legacy_0002_consultation_requests")
        legacy_audit_count = _scalar_count("_legacy_0002_audit_logs")
        legacy_role_count = _scalar_count("roles")

        if legacy_cust_count > 0 or legacy_req_count > 0:
            # Ensure minimal required lookup entries exist for FK integrity during 0002 -> 0003 row upgrade
            op.execute(
                sa.text(
                    "INSERT INTO lead_sources (code, display_name, category, is_active, display_order) "
                    "SELECT 'WEBSITE', 'Website', 'Digital Inbound', CURRENT_TIMESTAMP IS NOT NULL, 1 "
                    "WHERE NOT EXISTS (SELECT 1 FROM lead_sources WHERE code = 'WEBSITE')"
                )
            )
            op.execute(
                sa.text(
                    "INSERT INTO pipeline_stages (code, display_name, stage_order, is_terminal, win_probability) "
                    "SELECT 'NEW_LEAD', 'New Lead (Mới tiếp nhận)', 1, CURRENT_TIMESTAMP IS NULL, 0.05 "
                    "WHERE NOT EXISTS (SELECT 1 FROM pipeline_stages WHERE code = 'NEW_LEAD')"
                )
            )
            op.execute(
                sa.text(
                    "INSERT INTO pipeline_stages (code, display_name, stage_order, is_terminal, win_probability) "
                    "SELECT 'CONSULTATION', 'Consultation (Đang tư vấn)', 4, CURRENT_TIMESTAMP IS NULL, 0.50 "
                    "WHERE NOT EXISTS (SELECT 1 FROM pipeline_stages WHERE code = 'CONSULTATION')"
                )
            )
            op.execute(
                sa.text(
                    "INSERT INTO crm_accounts ("
                    "id, account_code, account_name, account_type, industry, monthly_budget_hint, "
                    "normalized_primary_email, normalized_primary_phone, created_at, updated_at"
                    ") "
                    "SELECT id, 'ACC-' || CAST(id AS VARCHAR(20)), "
                    "COALESCE(NULLIF(company_name, ''), full_name), "
                    "CASE WHEN company_name IS NOT NULL AND company_name <> '' THEN 'BUSINESS' ELSE 'INDIVIDUAL' END, "
                    'industry, "monthly_budget_Hint", LOWER(email), phone, created_at, created_at '
                    "FROM customers"
                )
            )
            op.execute(
                sa.text(
                    "INSERT INTO contacts ("
                    "id, account_id, full_name, email, normalized_email, phone, normalized_phone, "
                    "is_primary, created_at, updated_at"
                    ") "
                    "SELECT id, id, full_name, email, LOWER(email), phone, phone, "
                    "CURRENT_TIMESTAMP IS NOT NULL, created_at, created_at "
                    "FROM customers"
                )
            )

        if legacy_req_count > 0:
            op.execute(
                sa.text(
                    "INSERT INTO leads ("
                    "id, lead_code, title, account_id, primary_contact_id, source_id, creation_mode, "
                    "current_stage_id, current_stage_code, lead_owner_employee_id, budget_range_hint, "
                    "created_at, updated_at"
                    ") "
                    "SELECT r.id, 'LEAD-' || CAST(r.id AS VARCHAR(20)), "
                    "'Consultation Opportunity ' || r.request_code, "
                    "r.customer_id, r.customer_id, "
                    "(SELECT id FROM lead_sources WHERE code = 'WEBSITE' LIMIT 1), "
                    "'SYSTEM_MIGRATION', "
                    "CASE WHEN r.status = 'IN_PROGRESS' THEN "
                    "  (SELECT id FROM pipeline_stages WHERE code = 'CONSULTATION' LIMIT 1) "
                    "ELSE (SELECT id FROM pipeline_stages WHERE code = 'NEW_LEAD' LIMIT 1) END, "
                    "CASE WHEN r.status = 'IN_PROGRESS' THEN 'CONSULTATION' ELSE 'NEW_LEAD' END, "
                    "r.assigned_employee_id, r.budget_range, r.created_at, r.updated_at "
                    "FROM _legacy_0002_consultation_requests r"
                )
            )
            op.execute(
                sa.text(
                    "INSERT INTO consultation_requests ("
                    "id, request_code, account_id, contact_id, lead_id, source_id, "
                    "submitted_name, submitted_email, submitted_phone, company_name, budget_range, "
                    "message, privacy_consent_accepted, privacy_consent_at, created_at"
                    ") "
                    "SELECT r.id, r.request_code, r.customer_id, r.customer_id, r.id, "
                    "(SELECT id FROM lead_sources WHERE code = 'WEBSITE' LIMIT 1), "
                    "r.contact_name, r.contact_email, r.contact_phone, r.company_name, r.budget_range, "
                    "r.message, CURRENT_TIMESTAMP IS NOT NULL, r.created_at, r.created_at "
                    "FROM _legacy_0002_consultation_requests r"
                )
            )
            op.execute(
                sa.text(
                    "INSERT INTO consultation_request_services (id, request_id, service_id, service_code, service_name) "
                    "SELECT id, request_id, service_id, service_code, service_name FROM _legacy_0002_crs"
                )
            )

        if legacy_audit_count > 0:
            op.execute(
                sa.text(
                    "INSERT INTO audit_logs ("
                    "id, actor_user_id, actor_role, action, entity_type, entity_id, "
                    "is_admin_override, created_at"
                    ") "
                    "SELECT id, "
                    "CASE WHEN actor_role = 'CUSTOMER' THEN NULL ELSE actor_user_id END, "
                    "actor_role, action, entity_type, entity_id, "
                    "CURRENT_TIMESTAMP IS NULL, created_at "
                    "FROM _legacy_0002_audit_logs"
                )
            )

        if legacy_role_count > 0:
            # Clean up retired non-MVP roles (CUSTOMER, MARKETING_MANAGER) if present in a 0002 DB
            op.execute(sa.text("DELETE FROM users WHERE role_code = 'CUSTOMER'"))
            op.execute(
                sa.text(
                    "UPDATE users SET role_code = 'MARKETING_ANALYST', "
                    "role_id = COALESCE((SELECT id FROM roles WHERE code = 'MARKETING_ANALYST' LIMIT 1), role_id) "
                    "WHERE role_code = 'MARKETING_MANAGER'"
                )
            )
            op.execute(
                sa.text(
                    "DELETE FROM roles WHERE code NOT IN ('ADMIN', 'SALES_MANAGER', 'SALES_STAFF', 'MARKETING_ANALYST')"
                )
            )

    if dialect == "postgresql":
        op.create_check_constraint(
            "ck_roles_canonical_mvp_code",
            "roles",
            "code IN ('ADMIN', 'SALES_MANAGER', 'SALES_STAFF', 'MARKETING_ANALYST')",
        )
        op.create_check_constraint(
            "ck_users_valid_mvp_role_code",
            "users",
            "role_code IN ('ADMIN', 'SALES_MANAGER', 'SALES_STAFF', 'MARKETING_ANALYST')",
        )

    # Drop legacy 0002 tables
    op.drop_table("_legacy_0002_audit_logs")
    op.drop_table("_legacy_0002_appointments")
    op.drop_table("customer_interactions")
    op.drop_table("consultation_histories")
    op.drop_table("_legacy_0002_lead_assignments")
    op.drop_table("_legacy_0002_crs")
    op.drop_table("_legacy_0002_consultation_requests")
    op.drop_table("customers")

    # 3I. Install Append-Only Immutability Trigger on audit_logs
    if dialect == "postgresql":
        op.execute(
            sa.text(
                """
                CREATE OR REPLACE FUNCTION prevent_audit_log_mutation()
                RETURNS TRIGGER AS $$
                BEGIN
                    RAISE EXCEPTION 'audit_logs table is strictly append-only; % operations are prohibited.', TG_OP
                        USING ERRCODE = '55000';
                END;
                $$ LANGUAGE plpgsql;
                """
            )
        )
        op.execute(
            sa.text(
                """
                CREATE TRIGGER trg_audit_logs_immutable
                BEFORE UPDATE OR DELETE ON audit_logs
                FOR EACH ROW
                EXECUTE FUNCTION prevent_audit_log_mutation();
                """
            )
        )
    elif dialect == "sqlite":
        op.execute(
            sa.text(
                """
                CREATE TRIGGER trg_audit_logs_immutable_update
                BEFORE UPDATE ON audit_logs
                FOR EACH ROW
                BEGIN
                    SELECT RAISE(ABORT, 'audit_logs table is strictly append-only; UPDATE operations are prohibited.');
                END;
                """
            )
        )
        op.execute(
            sa.text(
                """
                CREATE TRIGGER trg_audit_logs_immutable_delete
                BEFORE DELETE ON audit_logs
                FOR EACH ROW
                BEGIN
                    SELECT RAISE(ABORT, 'audit_logs table is strictly append-only; DELETE operations are prohibited.');
                END;
                """
            )
        )

    # =========================================================================
    # 4. Domain B5 (Marketing Intelligence & ML Registry):
    #    dataset_imports, campaigns (MODIFY), campaign_weekly_metrics (KEEP),
    #    model_runs, model_evaluations
    # =========================================================================

    # 4A. dataset_imports (ADD)
    op.create_table(
        "dataset_imports",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("dataset_version", sa.String(length=40), nullable=False),
        sa.Column("dataset_name", sa.String(length=120), nullable=False),
        sa.Column("source_file_path", sa.String(length=255), nullable=False),
        sa.Column("source_sha256", sa.String(length=64), nullable=False),
        sa.Column("campaign_count", sa.Integer(), nullable=False),
        sa.Column("weekly_row_count", sa.Integer(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("imported_by_user_id", sa.Integer(), nullable=True),
        sa.Column(
            "imported_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["imported_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_dataset_imports_dataset_version"), "dataset_imports", ["dataset_version"], unique=True)
    op.create_index(
        op.f("ix_dataset_imports_imported_by_user_id"),
        "dataset_imports",
        ["imported_by_user_id"],
        unique=False,
    )
    op.create_index(op.f("ix_dataset_imports_source_sha256"), "dataset_imports", ["source_sha256"], unique=False)
    op.create_index(
        "uq_dataset_imports_one_active",
        "dataset_imports",
        ["is_active"],
        unique=True,
        postgresql_where=sa.text("is_active = TRUE"),
        sqlite_where=sa.text("is_active = 1"),
    )

    # 4B. campaigns (MODIFY: add dataset_import_id NOT NULL FK -> dataset_imports.id)
    op.add_column("campaigns", sa.Column("dataset_import_id", sa.Integer(), nullable=True))
    if not offline and _scalar_count("campaigns") > 0:
        op.execute(
            sa.text(
                "INSERT INTO dataset_imports ("
                "id, dataset_version, dataset_name, source_file_path, source_sha256, "
                "campaign_count, weekly_row_count, period_start, period_end, is_active"
                ") VALUES ("
                "1, 'v1.0.0', 'Coffee Shop Personalization Campaign Dataset', "
                "'data/raw/Coffeeshop_Personalization_Campaign_Data.csv', "
                "'9b0bc4b5f074255c51fb71943662c0eca9d42580d3b42c66faaa9effd3b0031f', "
                "(SELECT COUNT(*) FROM campaigns), "
                "(SELECT COUNT(*) FROM campaign_weekly_metrics), "
                "'2024-08-04', '2025-07-27', CURRENT_TIMESTAMP IS NOT NULL"
                ")"
            )
        )
        op.execute(sa.text("UPDATE campaigns SET dataset_import_id = 1 WHERE dataset_import_id IS NULL"))

    with op.batch_alter_table("campaigns") as batch_op:
        batch_op.alter_column("dataset_import_id", existing_type=sa.Integer(), nullable=False)
        batch_op.create_index(op.f("ix_campaigns_dataset_import_id"), ["dataset_import_id"], unique=False)
        batch_op.create_unique_constraint(
            "uq_campaigns_dataset_import_campaign_id",
            ["dataset_import_id", "campaign_id"],
        )
        batch_op.create_foreign_key(
            "fk_campaigns_dataset_import_id",
            "dataset_imports",
            ["dataset_import_id"],
            ["id"],
            ondelete="RESTRICT",
        )

    # 4C. model_runs (ADD)
    op.create_table(
        "model_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("model_version", sa.String(length=40), nullable=False),
        sa.Column("dataset_import_id", sa.Integer(), nullable=False),
        sa.Column("artifact_filename", sa.String(length=120), nullable=False),
        sa.Column("artifact_sha256", sa.String(length=64), nullable=False),
        sa.Column("metadata_filename", sa.String(length=120), nullable=False),
        sa.Column("metadata_sha256", sa.String(length=64), nullable=False),
        sa.Column("training_data_sha256", sa.String(length=64), nullable=False),
        sa.Column("validation_protocol_json", JSONBType, nullable=False),
        sa.Column("feature_schema_json", JSONBType, nullable=False),
        sa.Column("limitations_json", JSONBType, nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("is_active_runtime", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("trained_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "registered_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["dataset_import_id"], ["dataset_imports.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_model_runs_artifact_sha256"), "model_runs", ["artifact_sha256"], unique=False)
    op.create_index(op.f("ix_model_runs_dataset_import_id"), "model_runs", ["dataset_import_id"], unique=False)
    op.create_index(op.f("ix_model_runs_model_version"), "model_runs", ["model_version"], unique=True)
    op.create_index(
        "uq_model_runs_one_active_runtime",
        "model_runs",
        ["is_active_runtime"],
        unique=True,
        postgresql_where=sa.text("is_active_runtime = TRUE"),
        sqlite_where=sa.text("is_active_runtime = 1"),
    )

    # 4D. model_evaluations (ADD)
    op.create_table(
        "model_evaluations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("model_run_id", sa.Integer(), nullable=False),
        sa.Column("task_key", sa.String(length=60), nullable=False),
        sa.Column("algorithm_name", sa.String(length=60), nullable=False),
        sa.Column("evaluation_split", sa.String(length=40), nullable=False),
        sa.Column("mae", sa.Float(), nullable=True),
        sa.Column("rmse", sa.Float(), nullable=True),
        sa.Column("r2", sa.Float(), nullable=True),
        sa.Column("wape_pct", sa.Float(), nullable=True),
        sa.Column("is_selected_winner", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("beats_baseline", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["model_run_id"], ["model_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "model_run_id",
            "task_key",
            "algorithm_name",
            "evaluation_split",
            name="uq_model_evaluations_run_task_algo_split",
        ),
    )
    op.create_index(
        op.f("ix_model_evaluations_model_run_id"),
        "model_evaluations",
        ["model_run_id"],
        unique=False,
    )
    op.create_index(op.f("ix_model_evaluations_task_key"), "model_evaluations", ["task_key"], unique=False)

    # 4E. Configure least-privilege runtime permissions for mip_app_user on PostgreSQL
    #     (SELECT, INSERT only on audit_logs; no UPDATE, DELETE, TRUNCATE, or ownership)
    if dialect == "postgresql":
        op.execute(
            sa.text(
                """
                DO $$
                BEGIN
                    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mip_app_user') THEN
                        GRANT USAGE ON SCHEMA public TO mip_app_user;
                        GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO mip_app_user;
                        GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO mip_app_user;
                        REVOKE UPDATE, DELETE, TRUNCATE ON TABLE audit_logs FROM mip_app_user;
                        GRANT SELECT, INSERT ON TABLE audit_logs TO mip_app_user;
                    END IF;
                END
                $$;
                """
            )
        )


def downgrade() -> None:
    """Deliberate downgrade strategy from 0003_postgresql_restructured to 0002_auth_and_crm.

    NOTE: Multi-entity 0003 records (1:N contacts, multiple leads per account, versioned
    customer_need_histories, account_assignments, follow_ups, model_runs) cannot be losslessly
    collapsed back into the 0002 schema. Downgrade refuses to destroy populated 0003 data
    unless ALLOW_DESTRUCTIVE_0003_DOWNGRADE=1 is explicitly set.
    """
    dialect = _dialect_name()
    offline = _is_offline_mode()

    if not offline and os.environ.get("ALLOW_DESTRUCTIVE_0003_DOWNGRADE") != "1":
        populated_counts = (
            _scalar_count("crm_accounts")
            + _scalar_count("leads")
            + _scalar_count("audit_logs")
            + _scalar_count("model_runs")
        )
        if populated_counts > 0:
            raise RuntimeError(
                "Refusing destructive downgrade from 0003_postgresql_restructured to 0002_auth_and_crm "
                "on a populated database without ALLOW_DESTRUCTIVE_0003_DOWNGRADE=1. "
                "Restore from verified database backup instead."
            )

    # Drop Domain B5 additions
    op.drop_index(op.f("ix_model_evaluations_task_key"), table_name="model_evaluations")
    op.drop_index(op.f("ix_model_evaluations_model_run_id"), table_name="model_evaluations")
    op.drop_table("model_evaluations")

    op.drop_index("uq_model_runs_one_active_runtime", table_name="model_runs")
    op.drop_index(op.f("ix_model_runs_model_version"), table_name="model_runs")
    op.drop_index(op.f("ix_model_runs_dataset_import_id"), table_name="model_runs")
    op.drop_index(op.f("ix_model_runs_artifact_sha256"), table_name="model_runs")
    op.drop_table("model_runs")

    with op.batch_alter_table("campaigns") as batch_op:
        batch_op.drop_constraint("fk_campaigns_dataset_import_id", type_="foreignkey")
        batch_op.drop_constraint("uq_campaigns_dataset_import_campaign_id", type_="unique")
        batch_op.drop_index(op.f("ix_campaigns_dataset_import_id"))
        batch_op.drop_column("dataset_import_id")

    op.drop_index("uq_dataset_imports_one_active", table_name="dataset_imports")
    op.drop_index(op.f("ix_dataset_imports_source_sha256"), table_name="dataset_imports")
    op.drop_index(op.f("ix_dataset_imports_imported_by_user_id"), table_name="dataset_imports")
    op.drop_index(op.f("ix_dataset_imports_dataset_version"), table_name="dataset_imports")
    op.drop_table("dataset_imports")

    # Drop Audit Immutability Triggers & 0003 audit_logs
    if dialect == "postgresql":
        op.execute(sa.text("DROP TRIGGER IF EXISTS trg_audit_logs_immutable ON audit_logs;"))
        op.execute(sa.text("DROP FUNCTION IF EXISTS prevent_audit_log_mutation();"))
    elif dialect == "sqlite":
        op.execute(sa.text("DROP TRIGGER IF EXISTS trg_audit_logs_immutable_update;"))
        op.execute(sa.text("DROP TRIGGER IF EXISTS trg_audit_logs_immutable_delete;"))

    op.drop_table("audit_logs")
    op.drop_table("appointments")
    op.drop_table("follow_ups")
    op.drop_table("interactions")
    op.drop_table("customer_need_histories")
    op.drop_table("customer_needs")
    op.drop_table("status_histories")
    op.drop_table("lead_assignments")
    op.drop_table("account_assignments")
    op.drop_table("consultation_request_services")
    op.drop_table("consultation_requests")
    op.drop_table("leads")
    op.drop_table("contacts")
    op.drop_table("crm_accounts")
    op.drop_table("pipeline_stages")

    if dialect == "postgresql":
        op.drop_constraint("ck_services_canonical_code", "services", type_="check")
    with op.batch_alter_table("services") as batch_op:
        batch_op.drop_column("display_order")

    op.drop_table("lead_sources")

    # Restore 0002 CRM/Audit tables
    op.create_table(
        "customers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("full_name", sa.String(length=120), nullable=False),
        sa.Column("email", sa.String(length=120), nullable=False),
        sa.Column("phone", sa.String(length=30), nullable=True),
        sa.Column("company_name", sa.String(length=150), nullable=True),
        sa.Column("industry", sa.String(length=80), nullable=True),
        sa.Column("monthly_budget_Hint", sa.String(length=60), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_customers_email"), "customers", ["email"], unique=False)
    op.create_index(op.f("ix_customers_user_id"), "customers", ["user_id"], unique=True)

    op.create_table(
        "consultation_requests",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("request_code", sa.String(length=30), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("contact_name", sa.String(length=120), nullable=False),
        sa.Column("contact_email", sa.String(length=120), nullable=False),
        sa.Column("contact_phone", sa.String(length=30), nullable=True),
        sa.Column("company_name", sa.String(length=150), nullable=True),
        sa.Column("budget_range", sa.String(length=60), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("assigned_employee_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["assigned_employee_id"], ["employees.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_consultation_requests_assigned_employee_id"),
        "consultation_requests",
        ["assigned_employee_id"],
        unique=False,
    )
    op.create_index(op.f("ix_consultation_requests_customer_id"), "consultation_requests", ["customer_id"], unique=False)
    op.create_index(op.f("ix_consultation_requests_request_code"), "consultation_requests", ["request_code"], unique=True)
    op.create_index(op.f("ix_consultation_requests_status"), "consultation_requests", ["status"], unique=False)

    op.create_table(
        "consultation_request_services",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.Integer(), nullable=False),
        sa.Column("service_id", sa.Integer(), nullable=False),
        sa.Column("service_code", sa.String(length=50), nullable=False),
        sa.Column("service_name", sa.String(length=120), nullable=False),
        sa.ForeignKeyConstraint(["request_id"], ["consultation_requests.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["service_id"], ["services.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("request_id", "service_id", name="uq_request_service_pair"),
    )
    op.create_index(
        op.f("ix_consultation_request_services_request_id"),
        "consultation_request_services",
        ["request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_consultation_request_services_service_id"),
        "consultation_request_services",
        ["service_id"],
        unique=False,
    )

    op.create_table(
        "lead_assignments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.Integer(), nullable=False),
        sa.Column("previous_employee_id", sa.Integer(), nullable=True),
        sa.Column("assigned_employee_id", sa.Integer(), nullable=False),
        sa.Column("assigned_by_user_id", sa.Integer(), nullable=False),
        sa.Column("assignment_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["assigned_by_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["assigned_employee_id"], ["employees.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["previous_employee_id"], ["employees.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["request_id"], ["consultation_requests.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_lead_assignments_assigned_employee_id"),
        "lead_assignments",
        ["assigned_employee_id"],
        unique=False,
    )
    op.create_index(op.f("ix_lead_assignments_request_id"), "lead_assignments", ["request_id"], unique=False)

    op.create_table(
        "consultation_histories",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.Integer(), nullable=False),
        sa.Column("from_status", sa.String(length=40), nullable=True),
        sa.Column("to_status", sa.String(length=40), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("is_customer_visible", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["request_id"], ["consultation_requests.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_consultation_histories_request_id"), "consultation_histories", ["request_id"], unique=False)

    op.create_table(
        "customer_interactions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.Integer(), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=False),
        sa.Column("actor_name", sa.String(length=120), nullable=False),
        sa.Column("interaction_type", sa.String(length=40), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("is_customer_visible", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["request_id"], ["consultation_requests.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_customer_interactions_request_id"), "customer_interactions", ["request_id"], unique=False)

    op.create_table(
        "appointments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.Integer(), nullable=False),
        sa.Column("assigned_employee_id", sa.Integer(), nullable=True),
        sa.Column("scheduled_at", sa.DateTime(), nullable=False),
        sa.Column("meeting_format", sa.String(length=40), nullable=False),
        sa.Column("meeting_link_or_location", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("internal_notes", sa.Text(), nullable=True),
        sa.Column("is_customer_visible", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["assigned_employee_id"], ["employees.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["request_id"], ["consultation_requests.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_appointments_assigned_employee_id"), "appointments", ["assigned_employee_id"], unique=False)
    op.create_index(op.f("ix_appointments_request_id"), "appointments", ["request_id"], unique=False)

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("actor_role", sa.String(length=40), nullable=False),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("entity_type", sa.String(length=60), nullable=False),
        sa.Column("entity_id", sa.String(length=60), nullable=False),
        sa.Column("details_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_audit_logs_action"), "audit_logs", ["action"], unique=False)
    op.create_index(op.f("ix_audit_logs_actor_user_id"), "audit_logs", ["actor_user_id"], unique=False)

    # Revert Domain B1 modifications
    op.add_column(
        "employees",
        sa.Column("title", sa.String(length=80), server_default=sa.text("''"), nullable=False),
    )
    if not offline:
        op.execute(sa.text("UPDATE employees SET title = job_title"))
    with op.batch_alter_table("employees") as batch_op:
        batch_op.drop_column("updated_at")
        batch_op.drop_column("is_active")
        batch_op.drop_column("phone")
        batch_op.drop_column("job_title")
        batch_op.drop_column("full_name")

    op.drop_index(op.f("ix_revoked_tokens_user_id"), table_name="revoked_tokens")
    op.drop_index(op.f("ix_revoked_tokens_jti"), table_name="revoked_tokens")
    op.drop_index(op.f("ix_revoked_tokens_expires_at"), table_name="revoked_tokens")
    op.drop_table("revoked_tokens")

    if dialect == "postgresql":
        op.drop_constraint("ck_users_valid_mvp_role_code", "users", type_="check")
        op.drop_constraint("ck_roles_canonical_mvp_code", "roles", type_="check")

    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("updated_at")
        batch_op.drop_column("last_login_at")
        batch_op.drop_column("locked_until")
        batch_op.drop_column("failed_login_attempts")

    op.drop_index(op.f("ix_role_permissions_role_id"), table_name="role_permissions")
    op.drop_index(op.f("ix_role_permissions_permission_id"), table_name="role_permissions")
    op.drop_table("role_permissions")

    op.drop_index(op.f("ix_permissions_module"), table_name="permissions")
    op.drop_index(op.f("ix_permissions_code"), table_name="permissions")
    op.drop_table("permissions")

    with op.batch_alter_table("roles") as batch_op:
        batch_op.drop_column("is_system_role")
