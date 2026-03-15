"""add capability invocation audit table

Revision ID: cpbltinv001
Revises: intgconn001
Create Date: 2026-03-15 12:00:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "cpbltinv001"
down_revision = "intgconn001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "capability_invocations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("capability_key", sa.String(), nullable=False),
        sa.Column("scope", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("args", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("status", sa.String(), nullable=False, server_default="pending"),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("resume_token", sa.String(), nullable=True),
        sa.Column("ui_state", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_capability_invocations_capability_key"), "capability_invocations", ["capability_key"], unique=False)
    op.create_index(op.f("ix_capability_invocations_created_by"), "capability_invocations", ["created_by"], unique=False)
    op.create_index(op.f("ix_capability_invocations_resume_token"), "capability_invocations", ["resume_token"], unique=True)
    op.alter_column("capability_invocations", "scope", server_default=None)
    op.alter_column("capability_invocations", "args", server_default=None)
    op.alter_column("capability_invocations", "status", server_default=None)
    op.alter_column("capability_invocations", "result", server_default=None)
    op.alter_column("capability_invocations", "ui_state", server_default=None)


def downgrade() -> None:
    op.drop_index(op.f("ix_capability_invocations_resume_token"), table_name="capability_invocations")
    op.drop_index(op.f("ix_capability_invocations_created_by"), table_name="capability_invocations")
    op.drop_index(op.f("ix_capability_invocations_capability_key"), table_name="capability_invocations")
    op.drop_table("capability_invocations")
