"""add user scoping to communication_channel_states

Revision ID: c0mmch003
Revises: ed3507617d2a
Create Date: 2026-03-31 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

revision = "c0mmch004"
down_revision = "ed3507617d2a"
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
    # 1. Add new columns
    op.add_column(
        "communication_channel_states",
        sa.Column("business_profile_id", sa.UUID(), nullable=True),
    )
    op.add_column(
        "communication_channel_states",
        sa.Column("user_id", sa.UUID(), nullable=True),
    )
    op.add_column(
        "communication_channel_states",
        sa.Column("ownership_scope", sa.String(16), nullable=False, server_default="workspace"),
    )

    # 2. Add foreign keys
    op.create_foreign_key(
        "fk_channel_states_business_profile",
        "communication_channel_states",
        "business_profiles",
        ["business_profile_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_channel_states_user",
        "communication_channel_states",
        "users",
        ["user_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # 3. Backfill business_profile_id from linked route links
    op.execute("""
        UPDATE communication_channel_states cs
        SET business_profile_id = rl.business_profile_id
        FROM communication_route_links rl
        WHERE rl.provider = cs.provider
          AND rl.account_id = cs.account_key
          AND rl.enabled = true
          AND cs.business_profile_id IS NULL
    """)

    # 4. Drop old unique index
    op.drop_index(
        "uq_communication_channel_states_provider_account",
        table_name="communication_channel_states",
    )

    # 5. Create new partial unique indexes
    op.create_index(
        "uq_communication_channel_states_provider_account_workspace",
        "communication_channel_states",
        ["provider", "account_key"],
        unique=True,
        postgresql_where=sa.text("user_id IS NULL"),
    )
    op.create_index(
        "uq_communication_channel_states_provider_account_user",
        "communication_channel_states",
        ["provider", "account_key", "user_id"],
        unique=True,
        postgresql_where=sa.text("user_id IS NOT NULL"),
    )

    # 6. Create composite index for business+user lookups
    op.create_index(
        "ix_communication_channel_states_business_user",
        "communication_channel_states",
        ["business_profile_id", "user_id"],
    )
    op.create_index(
        "ix_communication_channel_states_business_profile_id",
        "communication_channel_states",
        ["business_profile_id"],
    )
    op.create_index(
        "ix_communication_channel_states_user_id",
        "communication_channel_states",
        ["user_id"],
    )

    # 7. Remove server_default (Python model handles the default)
    op.alter_column(
        "communication_channel_states",
        "ownership_scope",
        server_default=None,
    )

    # 8. Ensure RLS is enabled (idempotent)
    _create_policy_if_missing("communication_channel_states", "service_role_bypass", "service_role")
    _create_policy_if_missing("communication_channel_states", "postgres_bypass", "postgres")


def downgrade() -> None:
    # Drop new indexes
    op.drop_index("ix_communication_channel_states_user_id", table_name="communication_channel_states")
    op.drop_index("ix_communication_channel_states_business_profile_id", table_name="communication_channel_states")
    op.drop_index("ix_communication_channel_states_business_user", table_name="communication_channel_states")
    op.drop_index("uq_communication_channel_states_provider_account_user", table_name="communication_channel_states")
    op.drop_index("uq_communication_channel_states_provider_account_workspace", table_name="communication_channel_states")

    # Restore original unique index
    op.create_index(
        "uq_communication_channel_states_provider_account",
        "communication_channel_states",
        ["provider", "account_key"],
        unique=True,
    )

    # Drop foreign keys
    op.drop_constraint("fk_channel_states_user", "communication_channel_states", type_="foreignkey")
    op.drop_constraint("fk_channel_states_business_profile", "communication_channel_states", type_="foreignkey")

    # Drop columns
    op.drop_column("communication_channel_states", "ownership_scope")
    op.drop_column("communication_channel_states", "user_id")
    op.drop_column("communication_channel_states", "business_profile_id")
