"""reconcile_provider_toggle_defaults

Revision ID: intg0gl3s004
Revises: intg0gl3s003
Create Date: 2026-03-01

Reconciles legacy provider toggle state after introducing platform/business provider gates:
- Removes deprecated provider rows (meta/sage) from platform settings.
- Strips deprecated provider keys from per-business override JSON.
- Corrects legacy Outlook enabled=true rows that were created without an explicit
  platform enable action (preview toggle path used to create enabled=true rows).
- Corrects legacy per-business Outlook enabled=true overrides that were created
  without an explicit business-provider enable action.
"""

from alembic import op


# revision identifiers, used by Alembic.
revision = "intg0gl3s004"
down_revision = "intg0gl3s003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Remove deprecated providers from platform-level settings.
    op.execute(
        """
        DELETE FROM platform_integration_settings
        WHERE provider IN ('meta', 'sage')
        """
    )

    # Remove deprecated providers from business override JSON maps.
    op.execute(
        """
        UPDATE business_settings
        SET integration_provider_overrides = (
              (COALESCE(integration_provider_overrides::jsonb, '{}'::jsonb) - 'meta' - 'sage')::json
            ),
            updated_at = NOW()
        WHERE integration_provider_overrides IS NOT NULL
          AND (
            COALESCE(integration_provider_overrides::jsonb, '{}'::jsonb) ? 'meta'
            OR COALESCE(integration_provider_overrides::jsonb, '{}'::jsonb) ? 'sage'
          )
        """
    )

    # Legacy platform correction:
    # If Outlook is enabled but there has never been an explicit platform enable action,
    # treat it as accidental state and reset to default disabled.
    op.execute(
        """
        UPDATE platform_integration_settings AS pis
        SET enabled = FALSE,
            updated_at = NOW()
        WHERE pis.provider = 'outlook'
          AND pis.enabled = TRUE
          AND NOT EXISTS (
            SELECT 1
            FROM integration_audit_logs AS ial
            WHERE ial.provider = 'outlook'
              AND ial.action = 'admin_platform_provider_toggled'
              AND COALESCE((ial.details::jsonb ->> 'enabled'), 'false') = 'true'
          )
        """
    )

    # Legacy business correction:
    # If a business has outlook=true override but there is no explicit business enable action,
    # drop the key so it falls back to default disabled.
    op.execute(
        """
        UPDATE business_settings AS bs
        SET integration_provider_overrides = (
              (COALESCE(bs.integration_provider_overrides::jsonb, '{}'::jsonb) - 'outlook')::json
            ),
            updated_at = NOW()
        WHERE COALESCE((bs.integration_provider_overrides::jsonb ->> 'outlook'), 'false') = 'true'
          AND NOT EXISTS (
            SELECT 1
            FROM integration_audit_logs AS ial
            WHERE ial.business_profile_id = bs.business_profile_id
              AND ial.provider = 'outlook'
              AND ial.action = 'admin_business_provider_toggled'
              AND COALESCE((ial.details::jsonb ->> 'enabled'), 'false') = 'true'
          )
        """
    )


def downgrade() -> None:
    # Data reconciliation migration; downgrade is intentionally a no-op.
    pass
