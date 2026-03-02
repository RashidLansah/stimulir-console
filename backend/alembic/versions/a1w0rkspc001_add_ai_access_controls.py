"""add_ai_access_controls

Revision ID: a1w0rkspc001
Revises: inv1t3mbr001
Create Date: 2026-03-02

Adds:
- platform_integration_settings.superadmin_only
- business_settings ai override maps for workspace/worker/feature
- platform_ai_access_settings table for workspace/worker/feature platform toggles
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "a1w0rkspc001"
down_revision = "inv1t3mbr001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "platform_integration_settings",
        sa.Column("superadmin_only", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.alter_column("platform_integration_settings", "superadmin_only", server_default=None)

    op.add_column(
        "business_settings",
        sa.Column(
            "ai_workspace_overrides",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json"),
        ),
    )
    op.add_column(
        "business_settings",
        sa.Column(
            "ai_worker_overrides",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json"),
        ),
    )
    op.add_column(
        "business_settings",
        sa.Column(
            "ai_feature_overrides",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json"),
        ),
    )
    op.alter_column("business_settings", "ai_workspace_overrides", server_default=None)
    op.alter_column("business_settings", "ai_worker_overrides", server_default=None)
    op.alter_column("business_settings", "ai_feature_overrides", server_default=None)

    op.create_table(
        "platform_ai_access_settings",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("scope", sa.String(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_preview", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("superadmin_only", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scope", "key", name="uq_platform_ai_access_scope_key"),
    )
    op.create_index(
        "ix_platform_ai_access_settings_scope",
        "platform_ai_access_settings",
        ["scope"],
        unique=False,
    )
    op.create_index(
        "ix_platform_ai_access_settings_key",
        "platform_ai_access_settings",
        ["key"],
        unique=False,
    )
    op.alter_column("platform_ai_access_settings", "enabled", server_default=None)
    op.alter_column("platform_ai_access_settings", "is_preview", server_default=None)
    op.alter_column("platform_ai_access_settings", "superadmin_only", server_default=None)


def downgrade() -> None:
    op.drop_index("ix_platform_ai_access_settings_key", table_name="platform_ai_access_settings")
    op.drop_index("ix_platform_ai_access_settings_scope", table_name="platform_ai_access_settings")
    op.drop_table("platform_ai_access_settings")

    op.drop_column("business_settings", "ai_feature_overrides")
    op.drop_column("business_settings", "ai_worker_overrides")
    op.drop_column("business_settings", "ai_workspace_overrides")

    op.drop_column("platform_integration_settings", "superadmin_only")
