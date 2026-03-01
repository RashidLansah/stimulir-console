"""add_provider_level_integration_toggles

Revision ID: intg0gl3s002
Revises: intg0gl3s001
Create Date: 2026-03-01

Adds:
- business_settings.integration_provider_overrides (JSON map provider->enabled)
- platform_integration_settings table for global provider toggles
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "intg0gl3s002"
down_revision = "intg0gl3s001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "business_settings",
        sa.Column(
            "integration_provider_overrides",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json"),
        ),
    )
    op.alter_column("business_settings", "integration_provider_overrides", server_default=None)

    op.create_table(
        "platform_integration_settings",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("provider"),
    )
    op.create_index(
        "ix_platform_integration_settings_provider",
        "platform_integration_settings",
        ["provider"],
        unique=True,
    )
    op.alter_column("platform_integration_settings", "enabled", server_default=None)


def downgrade() -> None:
    op.drop_index("ix_platform_integration_settings_provider", table_name="platform_integration_settings")
    op.drop_table("platform_integration_settings")
    op.drop_column("business_settings", "integration_provider_overrides")
