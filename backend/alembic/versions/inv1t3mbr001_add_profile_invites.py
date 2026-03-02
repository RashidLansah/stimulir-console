"""add_profile_invites

Revision ID: inv1t3mbr001
Revises: ctxh1tl001
Create Date: 2026-03-02 00:00:00.000000

Adds pending profile invites so business owners can invite emails that have not
signed into Stimulir yet.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "inv1t3mbr001"
down_revision = "ctxh1tl001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "profile_invites",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "profile_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("email", sa.String(), nullable=False),
        sa.Column("role", sa.String(), nullable=False, server_default=sa.text("'staff'")),
        sa.Column("status", sa.String(), nullable=False, server_default=sa.text("'pending'")),
        sa.Column(
            "invited_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("invited_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.Column("accepted_at", sa.DateTime(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_profile_invites_profile_id", "profile_invites", ["profile_id"], unique=False)
    op.create_index("ix_profile_invites_email", "profile_invites", ["email"], unique=False)
    op.create_index(
        "ix_profile_invites_profile_status",
        "profile_invites",
        ["profile_id", "status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_profile_invites_profile_status", table_name="profile_invites")
    op.drop_index("ix_profile_invites_email", table_name="profile_invites")
    op.drop_index("ix_profile_invites_profile_id", table_name="profile_invites")
    op.drop_table("profile_invites")
