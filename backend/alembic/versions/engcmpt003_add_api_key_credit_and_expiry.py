"""add credit_limit_pence, credit_limit_reset_period, credit_period_start, expires_at to api_keys

Revision ID: engcmpt003
Revises: engcmpt002
Create Date: 2026-05-21

OpenRouter-style per-key controls for the engineering compute platform:

- credit_limit_pence
    Per-key spend cap in pence (1/100 GBP). NULL means unlimited (the
    workspace-level quota in `quota_guard` is still authoritative).

- credit_limit_reset_period
    One of {'daily', 'weekly', 'monthly'} -- the rolling window for spend
    counting. NULL means no auto-reset (lifetime budget) -- the SUM is
    computed from `credit_period_start` forward forever.

- credit_period_start
    Anchors the rolling window for spend counting. Defaults to NULL until
    a credit_limit is set; then it tracks the most recent period boundary
    crossing. The on-the-fly SUM(usage_events.cost_gbp WHERE ts >= start)
    in `quota_guard.check_api_key_credit_limit` is the source of truth;
    this column is advanced by `app/services/api_key_credit_rollover.py`
    so the UI can render "next reset" accurately.

- expires_at
    Absolute expiration timestamp. NULL means never expires. The
    inference proxy's `_authenticate_api_key` rejects with 401 once
    `now() >= expires_at`.

RLS: no policy changes -- the existing `service_role_bypass` and
`postgres_bypass` policies on `api_keys` (from engcmpt001) apply at the
row level, not the column level, so they cover the new columns
automatically (CLAUDE.md database security rule satisfied).
"""

from alembic import op
import sqlalchemy as sa


revision = "engcmpt003"
down_revision = "engcmpt002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "api_keys",
        sa.Column("credit_limit_pence", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "api_keys",
        sa.Column("credit_limit_reset_period", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "api_keys",
        sa.Column("credit_period_start", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "api_keys",
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_check_constraint(
        "api_keys_reset_period_check",
        "api_keys",
        "credit_limit_reset_period IN ('daily', 'weekly', 'monthly') "
        "OR credit_limit_reset_period IS NULL",
    )

    # Index used by the nightly rollover scanner + the future "expiring soon"
    # dashboard query. Partial: only non-revoked rows with a deadline.
    op.create_index(
        "ix_api_keys_expires_at",
        "api_keys",
        ["expires_at"],
        unique=False,
        postgresql_where=sa.text("expires_at IS NOT NULL AND revoked_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_api_keys_expires_at", table_name="api_keys")
    op.drop_constraint("api_keys_reset_period_check", "api_keys", type_="check")
    op.drop_column("api_keys", "expires_at")
    op.drop_column("api_keys", "credit_period_start")
    op.drop_column("api_keys", "credit_limit_reset_period")
    op.drop_column("api_keys", "credit_limit_pence")
