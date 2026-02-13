"""add task error fields

Revision ID: d2f4b6c8e0a1
Revises: c9a1b2c3d4e5
Create Date: 2026-02-04
"""
from alembic import op
import sqlalchemy as sa


revision = "d2f4b6c8e0a1"
down_revision = "c9a1b2c3d4e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("last_error", sa.Text(), nullable=True))
    op.add_column("tasks", sa.Column("last_error_trace", sa.Text(), nullable=True))
    op.add_column("tasks", sa.Column("last_error_at", sa.DateTime(), nullable=True))
    op.add_column("tasks", sa.Column("last_error_run_id", sa.String(), nullable=True))
    op.add_column("tasks", sa.Column("last_error_step", sa.String(), nullable=True))
    op.create_index("ix_tasks_last_error_at", "tasks", ["last_error_at"])


def downgrade() -> None:
    op.drop_index("ix_tasks_last_error_at", table_name="tasks")
    op.drop_column("tasks", "last_error_step")
    op.drop_column("tasks", "last_error_run_id")
    op.drop_column("tasks", "last_error_at")
    op.drop_column("tasks", "last_error_trace")
    op.drop_column("tasks", "last_error")
