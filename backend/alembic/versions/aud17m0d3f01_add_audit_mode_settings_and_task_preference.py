"""add_audit_mode_settings_and_task_preference

Revision ID: aud17m0d3f01
Revises: f1n4ncd0cs001
Create Date: 2026-02-27

Adds per-domain audit mode settings and task-level audit mode preference snapshot.
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "aud17m0d3f01"
down_revision = "f1n4ncd0cs001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "business_settings",
        sa.Column(
            "audit_mode_finance",
            sa.Text(),
            nullable=False,
            server_default="timeline",
        ),
    )
    op.add_column(
        "business_settings",
        sa.Column(
            "audit_mode_growth",
            sa.Text(),
            nullable=False,
            server_default="timeline",
        ),
    )
    op.create_check_constraint(
        "ck_business_settings_audit_mode_finance",
        "business_settings",
        "audit_mode_finance IN ('timeline', 'retro_video')",
    )
    op.create_check_constraint(
        "ck_business_settings_audit_mode_growth",
        "business_settings",
        "audit_mode_growth IN ('timeline', 'retro_video')",
    )

    op.add_column(
        "tasks",
        sa.Column(
            "audit_mode_preference",
            sa.Text(),
            nullable=True,
        ),
    )
    op.create_check_constraint(
        "ck_tasks_audit_mode_preference",
        "tasks",
        "audit_mode_preference IS NULL OR audit_mode_preference IN ('timeline', 'retro_video')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_tasks_audit_mode_preference", "tasks", type_="check")
    op.drop_column("tasks", "audit_mode_preference")

    op.drop_constraint("ck_business_settings_audit_mode_growth", "business_settings", type_="check")
    op.drop_constraint("ck_business_settings_audit_mode_finance", "business_settings", type_="check")
    op.drop_column("business_settings", "audit_mode_growth")
    op.drop_column("business_settings", "audit_mode_finance")
