"""add_platform_provider_preview_flag

Revision ID: intg0gl3s003
Revises: intg0gl3s002
Create Date: 2026-03-01

Adds:
- platform_integration_settings.is_preview
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "intg0gl3s003"
down_revision = "intg0gl3s002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "platform_integration_settings",
        sa.Column("is_preview", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.alter_column("platform_integration_settings", "is_preview", server_default=None)


def downgrade() -> None:
    op.drop_column("platform_integration_settings", "is_preview")
