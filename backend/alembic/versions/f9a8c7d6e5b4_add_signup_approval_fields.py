"""add_signup_approval_fields

Revision ID: f9a8c7d6e5b4
Revises: e1ng0psmcp001
Create Date: 2026-02-14 00:00:00.000000

Add onboarding/superadmin-approval metadata fields to users.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "f9a8c7d6e5b4"
down_revision = "e1ng0psmcp001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "signup_status",
            sa.String(),
            nullable=False,
            server_default=sa.text("'pending_approval'"),
        ),
    )
    op.add_column("users", sa.Column("signup_business_name", sa.String(), nullable=True))
    op.add_column("users", sa.Column("signup_industry", sa.String(), nullable=True))
    op.add_column("users", sa.Column("signup_job_role", sa.String(), nullable=True))
    op.add_column("users", sa.Column("signup_requested_at", sa.DateTime(), nullable=True))
    op.add_column("users", sa.Column("approval_requested_at", sa.DateTime(), nullable=True))
    op.add_column(
        "users",
        sa.Column(
            "approved_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column("users", sa.Column("approved_at", sa.DateTime(), nullable=True))
    op.add_column("users", sa.Column("approval_notes", sa.Text(), nullable=True))

    op.execute("UPDATE users SET signup_status = 'approved' WHERE is_superadmin IS TRUE OR signup_status IS NULL")


def downgrade() -> None:
    op.drop_column("users", "approval_notes")
    op.drop_column("users", "approved_at")
    op.drop_column("users", "approved_by")
    op.drop_column("users", "approval_requested_at")
    op.drop_column("users", "signup_requested_at")
    op.drop_column("users", "signup_job_role")
    op.drop_column("users", "signup_industry")
    op.drop_column("users", "signup_business_name")
    op.drop_column("users", "signup_status")
