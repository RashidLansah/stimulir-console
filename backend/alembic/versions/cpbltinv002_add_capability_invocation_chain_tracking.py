"""add capability invocation chain tracking

Revision ID: cpbltinv002
Revises: f1n4nc30auth003
Create Date: 2026-03-19 12:00:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "cpbltinv002"
down_revision = "f1n4nc30auth003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "capability_invocations",
        sa.Column(
            "parent_invocation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("capability_invocations.id"),
            nullable=True,
        ),
    )
    op.add_column(
        "capability_invocations",
        sa.Column("chain_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "capability_invocations",
        sa.Column("step_number", sa.Integer(), nullable=False, server_default="0"),
    )
    op.alter_column("capability_invocations", "step_number", server_default=None)

    op.create_index(
        op.f("ix_capability_invocations_parent_invocation_id"),
        "capability_invocations",
        ["parent_invocation_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_capability_invocations_chain_id"),
        "capability_invocations",
        ["chain_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_capability_invocations_chain_id"),
        table_name="capability_invocations",
    )
    op.drop_index(
        op.f("ix_capability_invocations_parent_invocation_id"),
        table_name="capability_invocations",
    )
    op.drop_column("capability_invocations", "step_number")
    op.drop_column("capability_invocations", "chain_id")
    op.drop_column("capability_invocations", "parent_invocation_id")
