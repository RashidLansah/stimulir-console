"""add_signup_onboarding_tokens_and_reminders

Revision ID: sgn0nbd001
Revises: intg0gl3s004
Create Date: 2026-03-01 00:00:00.000000

Add reminder tracking on users and token table for one-click signup approval actions.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "sgn0nbd001"
down_revision = "intg0gl3s004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("details_reminder_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column("users", sa.Column("details_last_reminder_at", sa.DateTime(), nullable=True))
    op.add_column(
        "users",
        sa.Column("admin_nudge_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column("users", sa.Column("admin_last_nudged_at", sa.DateTime(), nullable=True))

    op.create_table(
        "signup_action_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("token_hash", sa.String(), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column(
            "signup_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "admin_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.Column(
            "used_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
    )

    op.create_index(
        "ix_signup_action_tokens_token_hash",
        "signup_action_tokens",
        ["token_hash"],
        unique=True,
    )
    op.create_index(
        "ix_signup_action_tokens_signup_user_id",
        "signup_action_tokens",
        ["signup_user_id"],
        unique=False,
    )
    op.create_index(
        "ix_signup_action_tokens_admin_user_id",
        "signup_action_tokens",
        ["admin_user_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_signup_action_tokens_admin_user_id", table_name="signup_action_tokens")
    op.drop_index("ix_signup_action_tokens_signup_user_id", table_name="signup_action_tokens")
    op.drop_index("ix_signup_action_tokens_token_hash", table_name="signup_action_tokens")
    op.drop_table("signup_action_tokens")

    op.drop_column("users", "admin_last_nudged_at")
    op.drop_column("users", "admin_nudge_count")
    op.drop_column("users", "details_last_reminder_at")
    op.drop_column("users", "details_reminder_count")
