"""add engineering oauth states

Revision ID: e1ng0psmcp003
Revises: e1ng0psmcp002_add_ops_outbox_and_link_metadata
Create Date: 2026-02-14
"""

from alembic import op
import sqlalchemy as sa

from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "e1ng0psmcp003"
down_revision = "e1ng0psmcp002_add_ops_outbox_and_link_metadata"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "engineering_oauth_states",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("state", sa.String(length=128), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_engineering_oauth_states_state", "engineering_oauth_states", ["state"], unique=True)
    op.create_index(
        "ix_engineering_oauth_states_provider_business_expires",
        "engineering_oauth_states",
        ["provider", "business_profile_id", "expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_engineering_oauth_states_provider_business_expires", table_name="engineering_oauth_states")
    op.drop_index("ix_engineering_oauth_states_state", table_name="engineering_oauth_states")
    op.drop_table("engineering_oauth_states")

