"""add business operations

Revision ID: f1n4nc30ps001
Revises: merge_heads_screenshot_timeline
Create Date: 2026-02-10
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "f1n4nc30ps001"
down_revision = "merge_heads_screenshot_timeline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "business_operations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("domain", sa.String(length=64), nullable=False, server_default="finance_accounting"),
        sa.Column("operation_type", sa.String(length=64), nullable=False, server_default="month_end_close"),
        sa.Column("thread_type", sa.String(length=64), nullable=False, server_default="task_thread"),
        sa.Column("month_key", sa.String(length=7), nullable=False),
        sa.Column("mode_context", sa.String(length=32), nullable=False, server_default="swipe"),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index("ix_business_operations_business_profile_id", "business_operations", ["business_profile_id"])
    op.create_index("ix_business_operations_task_id", "business_operations", ["task_id"])
    op.create_index("ix_business_operations_month_key", "business_operations", ["month_key"])
    op.create_index("ix_business_operations_created_by", "business_operations", ["created_by"])
    op.create_index(
        "ix_business_operations_scope",
        "business_operations",
        ["business_profile_id", "month_key", "operation_type"],
    )

    op.add_column("agent_chats", sa.Column("business_operation_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_index("ix_agent_chats_business_operation_id", "agent_chats", ["business_operation_id"])
    op.create_foreign_key(
        "fk_agent_chats_business_operation_id",
        "agent_chats",
        "business_operations",
        ["business_operation_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_agent_chats_business_operation_id", "agent_chats", type_="foreignkey")
    op.drop_index("ix_agent_chats_business_operation_id", table_name="agent_chats")
    op.drop_column("agent_chats", "business_operation_id")

    op.drop_index("ix_business_operations_scope", table_name="business_operations")
    op.drop_index("ix_business_operations_created_by", table_name="business_operations")
    op.drop_index("ix_business_operations_month_key", table_name="business_operations")
    op.drop_index("ix_business_operations_task_id", table_name="business_operations")
    op.drop_index("ix_business_operations_business_profile_id", table_name="business_operations")
    op.drop_table("business_operations")
