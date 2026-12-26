"""M6.1B Additive Schema Migration: Refresh Sessions, User Token Version, Contact Inquiries & DB-04 Fix.

Revision ID: 0004_m6_1b_api_completion
Revises: 0003_postgresql_restructured
Create Date: 2026-11-25

Scope (strictly M6.1B dependencies; preserves 0001/0002/0003 untouched):
1. AUTH-01: Add `users.token_version` (NOT NULL, default 1) for immediate access-token session
   invalidation on password change/security actions, and add `refresh_sessions` table for
   SHA-256 refresh token rotation & replay/reuse detection.
2. PUB-01: Add `contact_inquiries` table to cleanly separate general Public Contact Inquiries
   from service-bound `consultation_requests`.
3. DB-04 (narrow dependency for MI-01 multi-dataset import): Replace global UNIQUE index
   `ix_campaigns_campaign_id` with a non-unique index while preserving composite UNIQUE
   constraint `uq_campaigns_dataset_import_campaign_id (dataset_import_id, campaign_id)`.

Deferred to M6.1C (NOT touched here): DB-03 (5 timestamp columns), DB-05 (FK/default drift),
DB-06 (multi-worker rate limiting/idempotency).
"""

from __future__ import annotations

from alembic import context, op
import sqlalchemy as sa

revision = "0004_m6_1b_api_completion"
down_revision = "0003_postgresql_restructured"
branch_labels = None
depends_on = None


def _bigint_pk_type() -> sa.TypeEngine:
    return sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    offline = context.is_offline_mode()
    bind = op.get_bind()
    dialect = bind.dialect.name
    inspector = None if offline else sa.inspect(bind)

    # 1. AUTH-01: Add `users.token_version` (safe additive column)
    user_cols = set() if offline else {c["name"] for c in inspector.get_columns("users")}
    if offline or "token_version" not in user_cols:
        op.add_column(
            "users",
            sa.Column("token_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        )

    # 2. AUTH-01: Create `refresh_sessions` table
    existing_tables = set() if offline else set(inspector.get_table_names())
    if offline or "refresh_sessions" not in existing_tables:
        op.create_table(
            "refresh_sessions",
            sa.Column("id", _bigint_pk_type(), primary_key=True, autoincrement=True),
            sa.Column("jti", sa.String(length=64), nullable=False),
            sa.Column("token_hash", sa.String(length=64), nullable=False),
            sa.Column("family_id", sa.String(length=64), nullable=False),
            sa.Column(
                "user_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("token_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_reason", sa.String(length=80), nullable=True),
            sa.Column("replaced_by_jti", sa.String(length=64), nullable=True),
            sa.Column("reuse_detected_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.current_timestamp(),
                nullable=False,
            ),
        )
        op.create_index("ix_refresh_sessions_jti", "refresh_sessions", ["jti"], unique=True)
        op.create_index("ix_refresh_sessions_token_hash", "refresh_sessions", ["token_hash"], unique=True)
        op.create_index("ix_refresh_sessions_family_id", "refresh_sessions", ["family_id"], unique=False)
        op.create_index("ix_refresh_sessions_user_id", "refresh_sessions", ["user_id"], unique=False)
        op.create_index("ix_refresh_sessions_expires_at", "refresh_sessions", ["expires_at"], unique=False)

    # 3. PUB-01: Create `contact_inquiries` table
    if offline or "contact_inquiries" not in existing_tables:
        op.create_table(
            "contact_inquiries",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("inquiry_code", sa.String(length=30), nullable=False),
            sa.Column("full_name", sa.String(length=120), nullable=False),
            sa.Column("email", sa.String(length=120), nullable=False),
            sa.Column("normalized_email", sa.String(length=120), nullable=False),
            sa.Column("phone", sa.String(length=30), nullable=True),
            sa.Column("normalized_phone", sa.String(length=30), nullable=True),
            sa.Column("company_name", sa.String(length=150), nullable=True),
            sa.Column("subject", sa.String(length=180), nullable=False),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("source_code", sa.String(length=30), server_default=sa.text("'WEBSITE'"), nullable=False),
            sa.Column("status", sa.String(length=30), server_default=sa.text("'NEW'"), nullable=False),
            sa.Column("internal_notes", sa.Text(), nullable=True),
            sa.Column("privacy_consent_accepted", sa.Boolean(), server_default=sa.true(), nullable=False),
            sa.Column(
                "privacy_consent_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.current_timestamp(),
                nullable=False,
            ),
            sa.Column("client_ip_hash", sa.String(length=64), nullable=True),
            sa.Column("idempotency_fingerprint", sa.String(length=64), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.current_timestamp(),
                nullable=False,
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.current_timestamp(),
                nullable=False,
            ),
            sa.CheckConstraint(
                "status IN ('NEW', 'IN_REVIEW', 'RESPONDED', 'CLOSED', 'SPAM')",
                name="ck_contact_inquiries_status",
            ),
        )
        op.create_index("ix_contact_inquiries_inquiry_code", "contact_inquiries", ["inquiry_code"], unique=True)
        op.create_index("ix_contact_inquiries_email", "contact_inquiries", ["email"], unique=False)
        op.create_index("ix_contact_inquiries_normalized_email", "contact_inquiries", ["normalized_email"], unique=False)
        op.create_index("ix_contact_inquiries_status", "contact_inquiries", ["status"], unique=False)
        op.create_index(
            "ix_contact_inquiries_idempotency_fingerprint",
            "contact_inquiries",
            ["idempotency_fingerprint"],
            unique=False,
        )
        op.create_index("ix_contact_inquiries_created_at", "contact_inquiries", ["created_at"], unique=False)

    # 4. DB-04 narrow fix for MI-01: Drop global UNIQUE `ix_campaigns_campaign_id`, recreate non-unique
    #    Composite UNIQUE `uq_campaigns_dataset_import_campaign_id (dataset_import_id, campaign_id)` stays intact.
    if dialect == "postgresql":
        op.execute("DROP INDEX IF EXISTS ix_campaigns_campaign_id")
        op.create_index("ix_campaigns_campaign_id", "campaigns", ["campaign_id"], unique=False)
    elif offline:
        op.drop_index("ix_campaigns_campaign_id", table_name="campaigns")
        op.create_index("ix_campaigns_campaign_id", "campaigns", ["campaign_id"], unique=False)
    else:
        camp_indexes = {idx["name"]: idx for idx in inspector.get_indexes("campaigns")}
        if "ix_campaigns_campaign_id" in camp_indexes and camp_indexes["ix_campaigns_campaign_id"].get("unique"):
            op.drop_index("ix_campaigns_campaign_id", table_name="campaigns")
            op.create_index("ix_campaigns_campaign_id", "campaigns", ["campaign_id"], unique=False)


def downgrade() -> None:
    offline = context.is_offline_mode()
    bind = op.get_bind()
    dialect = bind.dialect.name
    inspector = None if offline else sa.inspect(bind)
    existing_tables = {"campaigns", "contact_inquiries", "refresh_sessions", "users"} if offline else set(inspector.get_table_names())

    # 1. Restore global `ix_campaigns_campaign_id` only if data has no duplicate campaign_id
    if "campaigns" in existing_tables:
        if offline:
            dup_cnt = 0
        else:
            dup_cnt = bind.execute(
                sa.text(
                    "SELECT COUNT(*) FROM ("
                    "  SELECT campaign_id FROM campaigns GROUP BY campaign_id HAVING COUNT(*) > 1"
                    ") AS dup_camps"
                )
            ).scalar()
        if dialect == "postgresql":
            op.execute("DROP INDEX IF EXISTS ix_campaigns_campaign_id")
        elif offline:
            op.drop_index("ix_campaigns_campaign_id", table_name="campaigns")
        else:
            camp_indexes = {idx["name"] for idx in inspector.get_indexes("campaigns")}
            if "ix_campaigns_campaign_id" in camp_indexes:
                op.drop_index("ix_campaigns_campaign_id", table_name="campaigns")
        op.create_index(
            "ix_campaigns_campaign_id",
            "campaigns",
            ["campaign_id"],
            unique=(int(dup_cnt or 0) == 0),
        )

    # 2. Drop `contact_inquiries`
    if "contact_inquiries" in existing_tables:
        op.drop_table("contact_inquiries")

    # 3. Drop `refresh_sessions`
    if "refresh_sessions" in existing_tables:
        op.drop_table("refresh_sessions")

    # 4. Drop `users.token_version`
    if "users" in existing_tables:
        user_cols = {"token_version"} if offline else {c["name"] for c in inspector.get_columns("users")}
        if "token_version" in user_cols:
            with op.batch_alter_table("users") as batch_op:
                batch_op.drop_column("token_version")
