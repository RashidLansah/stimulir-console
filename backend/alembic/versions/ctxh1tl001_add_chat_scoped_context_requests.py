"""add chat-scoped context request metadata

Revision ID: ctxh1tl001
Revises: sgn0nbd001
Create Date: 2026-03-01
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "ctxh1tl001"
down_revision = "sgn0nbd001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("context_requests", "task_id", existing_type=postgresql.UUID(as_uuid=True), nullable=True)
    op.add_column("context_requests", sa.Column("chat_session_id", sa.String(), nullable=True))
    op.add_column("context_requests", sa.Column("workspace_domain", sa.String(), nullable=True))
    op.add_column("context_requests", sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("context_requests", sa.Column("sandbox_session_id", sa.String(), nullable=True))
    op.create_foreign_key(
        "fk_context_requests_business_profile_id",
        "context_requests",
        "business_profiles",
        ["business_profile_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "ck_context_requests_task_or_chat_scope",
        "context_requests",
        "(task_id IS NOT NULL) OR (chat_session_id IS NOT NULL AND length(trim(chat_session_id)) > 0)",
    )
    op.create_index(
        "ix_context_requests_chat_status_created",
        "context_requests",
        ["chat_session_id", "status", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_context_requests_chat_status_created", table_name="context_requests")
    op.drop_constraint("ck_context_requests_task_or_chat_scope", "context_requests", type_="check")
    op.drop_constraint("fk_context_requests_business_profile_id", "context_requests", type_="foreignkey")
    op.drop_column("context_requests", "sandbox_session_id")
    op.drop_column("context_requests", "business_profile_id")
    op.drop_column("context_requests", "workspace_domain")
    op.drop_column("context_requests", "chat_session_id")
    op.alter_column("context_requests", "task_id", existing_type=postgresql.UUID(as_uuid=True), nullable=False)
