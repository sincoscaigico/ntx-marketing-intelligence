"""M6.1C Database & Production Hardening Migration (DB-03, DB-05, DB-06).

Revision ID: 0005_m6_1c_database_hardening
Revises: 0004_m6_1b_api_completion
Create Date: 2026-11-25

Scope (strictly additive/hardening; preserves migrations 0001/0002/0003/0004 untouched):
1. DB-03 (Timezone Normalization):
   Converts the 5 remaining naive `timestamp without time zone` columns (`campaigns.created_at`,
   `campaign_weekly_metrics.created_at`, `roles.created_at`, `users.created_at`, `employees.created_at`)
   to `TIMESTAMP WITH TIME ZONE` using explicit `AT TIME ZONE 'Asia/Bangkok'` (proven via microsecond
   cross-table instant equivalence against sibling `timestamptz` columns on PostgreSQL 16.16).
   Precondition check verifies zero NULL values before altering.
2. DB-05 (FK ON DELETE & Server Default Consistency):
   - `employees.user_id -> users.id`: changes `ON DELETE CASCADE` to `ON DELETE RESTRICT` so deleting a
     user never cascades deletion of an employee owning CRM accounts/leads/assignments.
   - `users.role_id -> roles.id`: aligns `ON DELETE NO ACTION` to explicit `ON DELETE RESTRICT`.
   - Adds missing PostgreSQL server defaults matching canonical ORM declarations on:
     `employees.is_available` (`true`), `employees.max_active_leads` (`20`),
     `services.has_empirical_ml_dataset` (`false`), `services.is_active` (`true`),
     `users.is_active` (`true`).
   - Drops obsolete empty-string backfill defaults on `employees.full_name` and `employees.job_title`.
3. DB-06 (Multi-Worker Concurrency Hardening):
   - Creates `public_rate_limit_events` (keyed HMAC bucket_key, ZERO raw IP).
   - Creates `public_intake_idempotency` (keyed HMAC dedup_key_hash, UNIQUE `(scope, dedup_key_hash)`).
   - Creates 4 atomic PostgreSQL sequences (`seq_crm_account_code`, `seq_crm_lead_code`,
     `seq_consultation_request_code`, `seq_contact_inquiry_code`) initialized safely above existing codes.
   - Grants least-privilege DML/sequence permissions to `mip_app_user` when that role exists.

Downgrade caveat:
- Reversing DB-03 converts the 5 `timestamptz` columns back to `timestamp without time zone` at
  `Asia/Bangkok` wall clock; any rows written from non-Asia/Bangkok offsets lose explicit offset metadata.
- Production rollback should rely on custom-format `pg_dump` restore (see M6.1C Runtime Migration Runbook).
"""

from __future__ import annotations

from alembic import context, op
import sqlalchemy as sa

revision = "0005_m6_1c_database_hardening"
down_revision = "0004_m6_1b_api_completion"
branch_labels = None
depends_on = None

_DB03_TABLES: tuple[str, ...] = (
    "campaigns",
    "campaign_weekly_metrics",
    "roles",
    "users",
    "employees",
)

_DB06_SEQUENCES: tuple[tuple[str, str, str, int], ...] = (
    ("seq_crm_account_code", "crm_accounts", "account_code", 1),
    ("seq_crm_lead_code", "leads", "lead_code", 1001),
    ("seq_consultation_request_code", "consultation_requests", "request_code", 1001),
    ("seq_contact_inquiry_code", "contact_inquiries", "inquiry_code", 1001),
)


def _bigint_pk_type() -> sa.TypeEngine:
    return sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    offline = context.is_offline_mode()
    bind = op.get_bind()
    dialect = bind.dialect.name
    inspector = None if offline else sa.inspect(bind)
    existing_tables = set() if offline else set(inspector.get_table_names())

    # -------------------------------------------------------------------------
    # 1. DB-03: Normalize 5 naive `created_at` columns to TIMESTAMPTZ (PostgreSQL)
    # -------------------------------------------------------------------------
    if dialect == "postgresql":
        if not offline:
            # Precondition: verify zero NULL timestamps before NOT NULL + TZ conversion
            for tbl in _DB03_TABLES:
                null_cnt = int(
                    bind.execute(sa.text(f"SELECT COUNT(*) FROM {tbl} WHERE created_at IS NULL")).scalar() or 0
                )
                if null_cnt > 0:
                    raise RuntimeError(
                        f"Migration 0005 precondition failed: {tbl}.created_at contains {null_cnt} NULL rows."
                    )

        for tbl in _DB03_TABLES:
            if not offline:
                col_type = bind.execute(
                    sa.text(
                        "SELECT data_type FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = :t AND column_name = 'created_at'"
                    ),
                    {"t": tbl},
                ).scalar()
                if col_type == "timestamp with time zone":
                    continue
            op.execute(
                f"ALTER TABLE {tbl} "
                "ALTER COLUMN created_at TYPE TIMESTAMP WITH TIME ZONE "
                "USING created_at AT TIME ZONE 'Asia/Bangkok', "
                "ALTER COLUMN created_at SET DEFAULT CURRENT_TIMESTAMP, "
                "ALTER COLUMN created_at SET NOT NULL"
            )

        # ---------------------------------------------------------------------
        # 2. DB-05: Canonical FK ON DELETE RESTRICT & Server Defaults (PostgreSQL)
        # ---------------------------------------------------------------------
        op.execute("ALTER TABLE employees DROP CONSTRAINT IF EXISTS employees_user_id_fkey")
        op.execute(
            "ALTER TABLE employees ADD CONSTRAINT employees_user_id_fkey "
            "FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE RESTRICT"
        )

        op.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_id_fkey")
        op.execute(
            "ALTER TABLE users ADD CONSTRAINT users_role_id_fkey "
            "FOREIGN KEY (role_id) REFERENCES roles (id) ON DELETE RESTRICT"
        )

        op.execute("ALTER TABLE employees ALTER COLUMN is_available SET DEFAULT true")
        op.execute("ALTER TABLE employees ALTER COLUMN max_active_leads SET DEFAULT 20")
        op.execute("ALTER TABLE services ALTER COLUMN has_empirical_ml_dataset SET DEFAULT false")
        op.execute("ALTER TABLE services ALTER COLUMN is_active SET DEFAULT true")
        op.execute("ALTER TABLE users ALTER COLUMN is_active SET DEFAULT true")

        # Drop obsolete 0002->0003 backfill empty-string defaults
        op.execute("ALTER TABLE employees ALTER COLUMN full_name DROP DEFAULT")
        op.execute("ALTER TABLE employees ALTER COLUMN job_title DROP DEFAULT")

    # -------------------------------------------------------------------------
    # 3. DB-06: Multi-Worker PostgreSQL Rate Limiting & Atomic Idempotency Tables
    # -------------------------------------------------------------------------
    if offline or "public_rate_limit_events" not in existing_tables:
        op.create_table(
            "public_rate_limit_events",
            sa.Column("id", _bigint_pk_type(), primary_key=True, autoincrement=True),
            sa.Column("bucket_key", sa.String(length=64), nullable=False),
            sa.Column(
                "endpoint_scope",
                sa.String(length=40),
                server_default=sa.text("'public_intake'"),
                nullable=False,
            ),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.current_timestamp(),
                nullable=False,
            ),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index(
            "ix_public_rate_limit_bucket_created",
            "public_rate_limit_events",
            ["bucket_key", "created_at"],
            unique=False,
        )
        op.create_index(
            "ix_public_rate_limit_expires_at",
            "public_rate_limit_events",
            ["expires_at"],
            unique=False,
        )

    if offline or "public_intake_idempotency" not in existing_tables:
        op.create_table(
            "public_intake_idempotency",
            sa.Column("id", _bigint_pk_type(), primary_key=True, autoincrement=True),
            sa.Column("scope", sa.String(length=30), nullable=False),
            sa.Column("key_type", sa.String(length=20), nullable=False),
            sa.Column("dedup_key_hash", sa.String(length=64), nullable=False),
            sa.Column(
                "status",
                sa.String(length=20),
                server_default=sa.text("'COMPLETED'"),
                nullable=False,
            ),
            sa.Column("resource_code", sa.String(length=40), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.current_timestamp(),
                nullable=False,
            ),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint(
                "scope", "dedup_key_hash", name="uq_public_intake_idempotency_scope_hash"
            ),
            sa.CheckConstraint(
                "key_type IN ('explicit_key', 'auto_fingerprint')",
                name="ck_public_intake_idempotency_key_type",
            ),
            sa.CheckConstraint(
                "status IN ('CLAIMED', 'COMPLETED')",
                name="ck_public_intake_idempotency_status",
            ),
        )
        op.create_index(
            "ix_public_intake_idempotency_expires_at",
            "public_intake_idempotency",
            ["expires_at"],
            unique=False,
        )

    # -------------------------------------------------------------------------
    # 4. DB-06: Atomic Business Code Sequences & Least-Privilege Runtime Grants
    # -------------------------------------------------------------------------
    if dialect == "postgresql":
        for seq_name, tbl_name, col_name, start_val in _DB06_SEQUENCES:
            op.execute(f"CREATE SEQUENCE IF NOT EXISTS {seq_name} START WITH {start_val} INCREMENT BY 1")
            if not offline:
                # Synchronize sequence strictly above any existing numeric suffix AND row count
                max_existing = bind.execute(
                    sa.text(
                        f"SELECT GREATEST("
                        f"  COALESCE(MAX(CASE WHEN {col_name} ~ '^[A-Z]+-[0-9]+$' "
                        f"    THEN CAST(substring({col_name} FROM '([0-9]+)$') AS BIGINT) ELSE 0 END), 0), "
                        f"  COALESCE(MAX(id), 0) + :offset_base"
                        f") FROM {tbl_name}"
                    ),
                    {"offset_base": start_val - 1},
                ).scalar()
                max_existing_int = int(max_existing or 0)
                if max_existing_int >= start_val:
                    bind.execute(
                        sa.text("SELECT setval(:seq_name, :val, true)"),
                        {"seq_name": seq_name, "val": max_existing_int},
                    )
                else:
                    bind.execute(
                        sa.text("SELECT setval(:seq_name, :val, false)"),
                        {"seq_name": seq_name, "val": start_val},
                    )

        # Grant least-privilege DML & sequence access to `mip_app_user` if present
        op.execute(
            """
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mip_app_user') THEN
                    GRANT SELECT, INSERT, UPDATE, DELETE ON
                        public.refresh_sessions,
                        public.contact_inquiries,
                        public.public_rate_limit_events,
                        public.public_intake_idempotency
                    TO mip_app_user;
                    GRANT USAGE, SELECT ON SEQUENCE
                        public.refresh_sessions_id_seq,
                        public.contact_inquiries_id_seq,
                        public.public_rate_limit_events_id_seq,
                        public.public_intake_idempotency_id_seq,
                        public.seq_crm_account_code,
                        public.seq_crm_lead_code,
                        public.seq_consultation_request_code,
                        public.seq_contact_inquiry_code
                    TO mip_app_user;
                END IF;
            END
            $$;
            """
        )


def downgrade() -> None:
    offline = context.is_offline_mode()
    bind = op.get_bind()
    dialect = bind.dialect.name
    inspector = None if offline else sa.inspect(bind)
    existing_tables = (
        {"public_intake_idempotency", "public_rate_limit_events"}
        if offline
        else set(inspector.get_table_names())
    )

    # 1. Drop DB-06 sequences and tables
    if dialect == "postgresql":
        for seq_name, _tbl, _col, _start in _DB06_SEQUENCES:
            op.execute(f"DROP SEQUENCE IF EXISTS {seq_name}")

    if "public_intake_idempotency" in existing_tables:
        op.drop_table("public_intake_idempotency")

    if "public_rate_limit_events" in existing_tables:
        op.drop_table("public_rate_limit_events")

    # 2. Revert DB-05 FK & defaults to pre-0005 state
    if dialect == "postgresql":
        op.execute("ALTER TABLE employees ALTER COLUMN full_name SET DEFAULT ''::character varying")
        op.execute("ALTER TABLE employees ALTER COLUMN job_title SET DEFAULT ''::character varying")

        op.execute("ALTER TABLE users ALTER COLUMN is_active DROP DEFAULT")
        op.execute("ALTER TABLE services ALTER COLUMN is_active DROP DEFAULT")
        op.execute("ALTER TABLE services ALTER COLUMN has_empirical_ml_dataset DROP DEFAULT")
        op.execute("ALTER TABLE employees ALTER COLUMN max_active_leads DROP DEFAULT")
        op.execute("ALTER TABLE employees ALTER COLUMN is_available DROP DEFAULT")

        op.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_id_fkey")
        op.execute(
            "ALTER TABLE users ADD CONSTRAINT users_role_id_fkey "
            "FOREIGN KEY (role_id) REFERENCES roles (id) ON DELETE NO ACTION"
        )

        op.execute("ALTER TABLE employees DROP CONSTRAINT IF EXISTS employees_user_id_fkey")
        op.execute(
            "ALTER TABLE employees ADD CONSTRAINT employees_user_id_fkey "
            "FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE"
        )

        # 3. Revert DB-03 back to naive `timestamp without time zone` at Asia/Bangkok wall clock
        for tbl in reversed(_DB03_TABLES):
            op.execute(
                f"ALTER TABLE {tbl} "
                "ALTER COLUMN created_at TYPE TIMESTAMP WITHOUT TIME ZONE "
                "USING created_at AT TIME ZONE 'Asia/Bangkok', "
                "ALTER COLUMN created_at SET DEFAULT CURRENT_TIMESTAMP, "
                "ALTER COLUMN created_at SET NOT NULL"
            )
