"""add peer admissions table

Revision ID: pradm001
Revises: dvcs001
Create Date: 2026-04-15
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "pradm001"
down_revision = "dvcs001"
branch_labels = None
depends_on = None


def _create_policy_if_missing(
    table_name: str,
    policy_name: str,
    role_name: str,
    *,
    command: str = "ALL",
    using: str = "true",
    check: str | None = "true",
) -> None:
    using_clause = ""
    if command.upper() != "INSERT":
        using_clause = f" USING ({using})"
    with_check_clause = f" WITH CHECK ({check})" if check is not None else ""
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_policies
                WHERE schemaname = 'public'
                  AND tablename = '{table_name}'
                  AND policyname = '{policy_name}'
            ) THEN
                EXECUTE 'CREATE POLICY {policy_name} ON {table_name} FOR {command} TO {role_name}{using_clause}{with_check_clause}';
            END IF;
        END
        $$;
        """
    )


def upgrade() -> None:
    op.create_table(
        "peer_admissions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("device_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("requested_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("approved_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("peer_id", sa.String(length=128), nullable=False),
        sa.Column("peer_label", sa.String(length=255), nullable=False),
        sa.Column("peer_role", sa.String(length=32), nullable=False, server_default="desktop"),
        sa.Column(
            "compute_profile",
            sa.String(length=64),
            nullable=False,
            server_default="overflow_inference",
        ),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="requested"),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("deep_link_path", sa.String(length=512), nullable=True),
        sa.Column("requested_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["approved_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"]),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_profile_id", "peer_id", name="uq_peer_admissions_profile_peer"),
    )
    op.create_index(
        "ix_peer_admissions_business_profile_status",
        "peer_admissions",
        ["business_profile_id", "status"],
        unique=False,
    )
    op.create_index("ix_peer_admissions_device_id", "peer_admissions", ["device_id"], unique=False)
    op.create_index("ix_peer_admissions_peer_id", "peer_admissions", ["peer_id"], unique=False)

    op.execute("ALTER TABLE peer_admissions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE peer_admissions FORCE ROW LEVEL SECURITY")
    _create_policy_if_missing("peer_admissions", "service_role_bypass", "service_role")
    _create_policy_if_missing("peer_admissions", "postgres_bypass", "postgres")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS postgres_bypass ON peer_admissions")
    op.execute("DROP POLICY IF EXISTS service_role_bypass ON peer_admissions")
    op.drop_index("ix_peer_admissions_peer_id", table_name="peer_admissions")
    op.drop_index("ix_peer_admissions_device_id", table_name="peer_admissions")
    op.drop_index("ix_peer_admissions_business_profile_status", table_name="peer_admissions")
    op.drop_table("peer_admissions")
