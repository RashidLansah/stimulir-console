"""backfill govern mode disabled for existing business profiles

Revision ID: g0vrndflt001
Revises: b9f6c4e2d1a0
Create Date: 2026-04-12 08:45:00.000000
"""

from alembic import op


# revision identifiers, used by Alembic.
revision = "g0vrndflt001"
down_revision = "b9f6c4e2d1a0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE business_profiles
        SET approval_workflows = jsonb_set(
            COALESCE(approval_workflows::jsonb, '{}'::jsonb),
            '{govern_mode_enabled}',
            'false'::jsonb,
            true
        )::json
        WHERE COALESCE(approval_workflows::jsonb ->> 'govern_mode_enabled', 'true') <> 'false'
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE business_profiles
        SET approval_workflows = (
            COALESCE(approval_workflows::jsonb, '{}'::jsonb) - 'govern_mode_enabled'
        )::json
        WHERE COALESCE(approval_workflows::jsonb ? 'govern_mode_enabled', false)
        """
    )
