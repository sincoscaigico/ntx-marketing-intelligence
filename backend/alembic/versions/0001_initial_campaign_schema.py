"""Initial campaign and campaign_weekly_metrics schema

Revision ID: 0001_initial_campaign
Revises: None
Create Date: 2026-11-17 09:20:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial_campaign"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "campaigns",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("campaign_id", sa.String(length=50), nullable=False),
        sa.Column("funnel", sa.String(length=20), nullable=False),
        sa.Column("retargeting", sa.String(length=30), nullable=False),
        sa.Column("audience", sa.String(length=50), nullable=False),
        sa.Column("creative", sa.String(length=20), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_campaigns_campaign_id"), "campaigns", ["campaign_id"], unique=True)

    op.create_table(
        "campaign_weekly_metrics",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("campaign_id_ref", sa.Integer(), nullable=False),
        sa.Column("record_date", sa.Date(), nullable=False),
        sa.Column("audience_size", sa.Integer(), nullable=False),
        sa.Column("ctr", sa.Float(), nullable=False),
        sa.Column("conversions", sa.Integer(), nullable=False),
        sa.Column("roas", sa.Float(), nullable=False),
        sa.Column("spend", sa.Float(), nullable=False),
        sa.Column("derived_revenue", sa.Float(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["campaign_id_ref"], ["campaigns.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("campaign_id_ref", "record_date", name="uq_campaign_week_date"),
    )
    op.create_index(
        op.f("ix_campaign_weekly_metrics_campaign_id_ref"),
        "campaign_weekly_metrics",
        ["campaign_id_ref"],
        unique=False,
    )
    op.create_index(
        op.f("ix_campaign_weekly_metrics_record_date"),
        "campaign_weekly_metrics",
        ["record_date"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_campaign_weekly_metrics_record_date"), table_name="campaign_weekly_metrics")
    op.drop_index(op.f("ix_campaign_weekly_metrics_campaign_id_ref"), table_name="campaign_weekly_metrics")
    op.drop_table("campaign_weekly_metrics")
    op.drop_index(op.f("ix_campaigns_campaign_id"), table_name="campaigns")
    op.drop_table("campaigns")
