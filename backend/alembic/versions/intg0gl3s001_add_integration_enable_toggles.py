"""add_integration_enable_toggles

Revision ID: intg0gl3s001
Revises: aud17m0d3f01
Create Date: 2026-03-01

Adds explicit enable/disable flags for:
- Per-connection integration toggles (`nango_connections.enabled`)
- Per-business integration master toggle (`business_settings.integrations_enabled`)
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "intg0gl3s001"
down_revision = "aud17m0d3f01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "nango_connections",
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "business_settings",
        sa.Column("integrations_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.alter_column("nango_connections", "enabled", server_default=None)
    op.alter_column("business_settings", "integrations_enabled", server_default=None)


def downgrade() -> None:
    op.drop_column("business_settings", "integrations_enabled")
    op.drop_column("nango_connections", "enabled")
