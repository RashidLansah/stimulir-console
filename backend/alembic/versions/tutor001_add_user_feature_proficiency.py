"""add user feature proficiency table for tutor system

Revision ID: tutor001
Revises: g0vrndflt001
Create Date: 2026-04-11
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "tutor001"
down_revision = "g0vrndflt001"
branch_labels = None
depends_on = None


def _create_policy_if_missing(table_name: str, policy_name: str, role_name: str) -> None:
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
                EXECUTE 'CREATE POLICY {policy_name} ON {table_name} FOR ALL TO {role_name} USING (true) WITH CHECK (true)';
            END IF;
        END
        $$;
        """
    )


def upgrade() -> None:
    op.create_table(
        "user_feature_proficiency",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("feature_key", sa.String(length=100), nullable=False),
        sa.Column("completions", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tutor_shown_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tutor_followed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tutor_dismissed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_tutor_shown_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("registry_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "business_profile_id", "feature_key", name="uq_user_profile_feature"),
    )
    op.create_index(
        "ix_user_feature_proficiency_user_profile",
        "user_feature_proficiency",
        ["user_id", "business_profile_id"],
        unique=False,
    )

    op.execute("ALTER TABLE user_feature_proficiency ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE user_feature_proficiency FORCE ROW LEVEL SECURITY")
    _create_policy_if_missing("user_feature_proficiency", "service_role_bypass", "service_role")
    _create_policy_if_missing("user_feature_proficiency", "postgres_bypass", "postgres")

    # Clear server defaults that were only needed for NOT NULL during creation
    op.alter_column("user_feature_proficiency", "completions", server_default=None)
    op.alter_column("user_feature_proficiency", "tutor_shown_count", server_default=None)
    op.alter_column("user_feature_proficiency", "tutor_followed_count", server_default=None)
    op.alter_column("user_feature_proficiency", "tutor_dismissed_count", server_default=None)
    op.alter_column("user_feature_proficiency", "registry_version", server_default=None)


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS service_role_bypass ON user_feature_proficiency")
    op.execute("DROP POLICY IF EXISTS postgres_bypass ON user_feature_proficiency")
    op.execute("ALTER TABLE user_feature_proficiency NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE user_feature_proficiency DISABLE ROW LEVEL SECURITY")

    op.drop_index("ix_user_feature_proficiency_user_profile", table_name="user_feature_proficiency")
    op.drop_table("user_feature_proficiency")
