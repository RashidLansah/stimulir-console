"""add metered_at + metered_error_at to usage_events for Autumn billing idempotency

Revision ID: engcmpt002
Revises: engcmpt001
Create Date: 2026-05-21

P0.6 of the engineering compute platform — wires usage_events through to
Autumn (the Stripe-of-record) so HybrIE inference usage gets billed
alongside the existing Console subscription.

Idempotency: Autumn's POST /track is not natively idempotent; if the
ingest path retries (or the backfill runs twice), we'd double-bill.
`metered_at` is the timestamp the row was successfully reported to
Autumn. The meter helper only emits for rows where it's NULL, and sets
it on success in the same transaction.

`metered_error_at` records the timestamp of the last failed Autumn call,
so the backfill can decide whether to retry — fire-and-forget at ingest
time logs a WARNING but never blocks the request; backfill is the
retry path.

The new partial index `(business_profile_id, ts) WHERE metered_at IS
NULL` keeps backfill scans cheap as the un-metered backlog grows.
"""

from alembic import op
import sqlalchemy as sa


revision = "engcmpt002"
down_revision = "engcmpt001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "usage_events",
        sa.Column("metered_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "usage_events",
        sa.Column("metered_error_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_usage_events_unmetered_business_ts",
        "usage_events",
        ["business_profile_id", sa.text("ts DESC")],
        unique=False,
        postgresql_where=sa.text("metered_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_usage_events_unmetered_business_ts", table_name="usage_events")
    op.drop_column("usage_events", "metered_error_at")
    op.drop_column("usage_events", "metered_at")
