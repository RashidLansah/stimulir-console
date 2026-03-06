"""add business admin toggleable flag to platform ai access

Revision ID: wrkspctgl001
Revises: grwthmtnt001
Create Date: 2026-03-06 22:10:00.000000
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "wrkspctgl001"
down_revision = "grwthmtnt001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "platform_ai_access_settings",
        sa.Column(
            "business_admin_toggleable",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.alter_column("platform_ai_access_settings", "business_admin_toggleable", server_default=None)


def downgrade() -> None:
    op.drop_column("platform_ai_access_settings", "business_admin_toggleable")
