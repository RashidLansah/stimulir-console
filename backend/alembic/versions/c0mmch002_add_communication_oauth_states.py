"""add communication oauth states

Revision ID: c0mmch002
Revises: c0mmch001
Create Date: 2026-03-22 18:30:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "c0mmch002"
down_revision = "c0mmch001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "communication_oauth_states",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("state", sa.String(length=128), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("return_to", sa.String(length=1024), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_communication_oauth_states_provider_business_expires",
        "communication_oauth_states",
        ["provider", "business_profile_id", "expires_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_communication_oauth_states_provider"),
        "communication_oauth_states",
        ["provider"],
        unique=False,
    )
    op.create_index(
        op.f("ix_communication_oauth_states_business_profile_id"),
        "communication_oauth_states",
        ["business_profile_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_communication_oauth_states_created_by"),
        "communication_oauth_states",
        ["created_by"],
        unique=False,
    )
    op.create_index(
        op.f("ix_communication_oauth_states_state"),
        "communication_oauth_states",
        ["state"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_communication_oauth_states_state"), table_name="communication_oauth_states")
    op.drop_index(op.f("ix_communication_oauth_states_created_by"), table_name="communication_oauth_states")
    op.drop_index(op.f("ix_communication_oauth_states_business_profile_id"), table_name="communication_oauth_states")
    op.drop_index(op.f("ix_communication_oauth_states_provider"), table_name="communication_oauth_states")
    op.drop_index("ix_communication_oauth_states_provider_business_expires", table_name="communication_oauth_states")
    op.drop_table("communication_oauth_states")
