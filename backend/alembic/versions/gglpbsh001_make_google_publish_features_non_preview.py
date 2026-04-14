"""make google artifact publish features non-preview

Revision ID: gglpbsh001
Revises: tutor001
Create Date: 2026-04-14
"""

from alembic import op


revision = "gglpbsh001"
down_revision = "tutor001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE platform_ai_access_settings
        SET is_preview = FALSE
        WHERE scope = 'feature'
          AND key IN ('artifact_publish_google_docs', 'artifact_publish_google_sheets')
          AND is_preview = TRUE
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE platform_ai_access_settings
        SET is_preview = TRUE
        WHERE scope = 'feature'
          AND key IN ('artifact_publish_google_docs', 'artifact_publish_google_sheets')
          AND enabled = TRUE
        """
    )
