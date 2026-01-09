"""add_worker_queue_pause

Revision ID: c1d2e3f4a5b6
Revises: 1a9a2a21ae01
Create Date: 2026-01-05 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c1d2e3f4a5b6'
down_revision = '1a9a2a21ae01'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        'business_settings',
        sa.Column('worker_queue_paused', sa.Boolean(), server_default=sa.false(), nullable=False)
    )


def downgrade() -> None:
    op.drop_column('business_settings', 'worker_queue_paused')
