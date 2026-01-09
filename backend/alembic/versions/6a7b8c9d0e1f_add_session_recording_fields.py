"""add_session_recording_fields

Revision ID: 6a7b8c9d0e1f
Revises: 5389e5730e58
Create Date: 2026-01-07 14:30:00.000000

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '6a7b8c9d0e1f'
down_revision = '5389e5730e58'
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add session recording fields to tasks table."""
    # Add session_recording_url column
    op.add_column('tasks', sa.Column('session_recording_url', sa.String(), nullable=True))

    # Add session_recording_duration column
    op.add_column('tasks', sa.Column('session_recording_duration', sa.Float(), nullable=True))


def downgrade() -> None:
    """Remove session recording fields from tasks table."""
    op.drop_column('tasks', 'session_recording_duration')
    op.drop_column('tasks', 'session_recording_url')
