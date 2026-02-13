"""add_completed_at_to_tasks

Revision ID: c3f7a9b2d1e4
Revises: 0f88307b4337
Create Date: 2026-01-31

Adds completed_at timestamp to tasks table for terminal completion tracking.
"""
from alembic import op
import sqlalchemy as sa


revision = "c3f7a9b2d1e4"
down_revision = "0f88307b4337"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("completed_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("tasks", "completed_at")
