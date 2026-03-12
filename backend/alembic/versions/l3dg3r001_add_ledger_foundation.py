"""add ledger foundation

Revision ID: l3dg3r001
Revises: grwthexa001
Create Date: 2026-03-12
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "l3dg3r001"
down_revision = "grwthexa001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("origin_kind", sa.String(), nullable=True))
    op.add_column("tasks", sa.Column("origin_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("business_settings", sa.Column("ledger_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("business_settings", sa.Column("ledger_connected_at", sa.DateTime(), nullable=True))
    op.add_column("business_settings", sa.Column("ledger_disconnected_at", sa.DateTime(), nullable=True))
    op.alter_column("business_settings", "ledger_enabled", server_default=None)

    op.create_table(
        "ledger_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("provider_account_id", sa.String(), nullable=True),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("subject", sa.String(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),
        sa.Column("raw_headers", sa.JSON(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("signature_verified", sa.Boolean(), nullable=False),
        sa.Column("idempotency_key", sa.String(), nullable=False),
        sa.Column("sha256", sa.String(), nullable=False),
        sa.Column("ingested_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_profile_id", "idempotency_key", name="uq_ledger_event_bp_idempotency"),
    )
    op.create_index("ix_ledger_events_bp_provider", "ledger_events", ["business_profile_id", "provider"], unique=False)
    op.create_index("ix_ledger_events_ingested_at", "ledger_events", ["ingested_at"], unique=False)

    op.create_table(
        "source_streams",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("external_stream_id", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("historical_import_after", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "business_profile_id",
            "provider",
            "external_stream_id",
            "kind",
            name="uq_source_stream_bp_provider_stream_kind",
        ),
    )

    op.create_table(
        "source_objects",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_stream_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("object_type", sa.String(), nullable=False),
        sa.Column("external_id", sa.String(), nullable=False),
        sa.Column("provider_updated_at", sa.DateTime(), nullable=True),
        sa.Column("observed_at", sa.DateTime(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("currency", sa.String(), nullable=True),
        sa.Column("amount", sa.Float(), nullable=True),
        sa.Column("tax_amount", sa.Float(), nullable=True),
        sa.Column("tax_code_hint", sa.String(), nullable=True),
        sa.Column("payload_hash", sa.String(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.ForeignKeyConstraint(["source_stream_id"], ["source_streams.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "business_profile_id",
            "provider",
            "object_type",
            "external_id",
            name="uq_source_object_bp_provider_type_external",
        ),
    )
    op.create_index("ix_source_objects_bp_provider_type", "source_objects", ["business_profile_id", "provider", "object_type"], unique=False)

    op.create_table(
        "economic_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_key", sa.String(), nullable=False),
        sa.Column("summary", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "economic_event_members",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("economic_event_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_object_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("role", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["economic_event_id"], ["economic_events.id"]),
        sa.ForeignKeyConstraint(["source_object_id"], ["source_objects.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("economic_event_id", "source_object_id", name="uq_economic_event_member"),
    )

    op.create_table(
        "accounts",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("account_type", sa.String(), nullable=False),
        sa.Column("currency", sa.String(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_profile_id", "code", name="uq_ledger_account_bp_code"),
    )

    op.create_table(
        "external_account_mappings",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("account_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("external_account_id", sa.String(), nullable=False),
        sa.Column("external_code", sa.String(), nullable=True),
        sa.Column("external_name", sa.String(), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"]),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_profile_id", "provider", "external_account_id", name="uq_external_account_mapping_provider_external"),
        sa.UniqueConstraint("business_profile_id", "provider", "account_id", name="uq_external_account_mapping_provider_account"),
    )

    op.create_table(
        "fx_rates",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("rate_date", sa.Date(), nullable=False),
        sa.Column("base_currency", sa.String(), nullable=False),
        sa.Column("quote_currency", sa.String(), nullable=False),
        sa.Column("rate", sa.Float(), nullable=False),
        sa.Column("source", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_profile_id", "rate_date", "base_currency", "quote_currency", name="uq_fx_rate_bp_date_pair"),
    )

    op.create_table(
        "match_proposals",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("left_source_object_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("right_source_object_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("method", sa.String(), nullable=False),
        sa.Column("explanation", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.ForeignKeyConstraint(["left_source_object_id"], ["source_objects.id"]),
        sa.ForeignKeyConstraint(["right_source_object_id"], ["source_objects.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "journal_proposals",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_object_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("provider", sa.String(), nullable=True),
        sa.Column("summary", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("confidence_score", sa.Float(), nullable=False),
        sa.Column("currency", sa.String(), nullable=True),
        sa.Column("gross_amount", sa.Float(), nullable=True),
        sa.Column("net_amount", sa.Float(), nullable=True),
        sa.Column("tax_amount", sa.Float(), nullable=True),
        sa.Column("explanation", sa.JSON(), nullable=False),
        sa.Column("proposed_entry", sa.JSON(), nullable=False),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("approved_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(), nullable=True),
        sa.Column("rejected_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("rejected_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.ForeignKeyConstraint(["source_object_id"], ["source_objects.id"]),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_journal_proposals_bp_status_created", "journal_proposals", ["business_profile_id", "status", "created_at"], unique=False)

    op.create_table(
        "posting_batches",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "journal_entries",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("posting_batch_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("source_event_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("proposal_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reversal_of_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("entry_date", sa.Date(), nullable=False),
        sa.Column("memo", sa.Text(), nullable=True),
        sa.Column("currency", sa.String(), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("posted_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.ForeignKeyConstraint(["posting_batch_id"], ["posting_batches.id"]),
        sa.ForeignKeyConstraint(["proposal_id"], ["journal_proposals.id"]),
        sa.ForeignKeyConstraint(["reversal_of_id"], ["journal_entries.id"]),
        sa.ForeignKeyConstraint(["source_event_id"], ["ledger_events.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_journal_entries_bp_entry_date", "journal_entries", ["business_profile_id", "entry_date"], unique=False)

    op.create_table(
        "tax_registrations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("regime", sa.String(), nullable=False),
        sa.Column("registration_number", sa.String(), nullable=True),
        sa.Column("filing_cadence", sa.String(), nullable=False),
        sa.Column("jurisdiction", sa.String(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=True),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_profile_id", "regime", name="uq_tax_registration_bp_regime"),
    )

    op.create_table(
        "tax_codes",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("regime", sa.String(), nullable=False),
        sa.Column("direction", sa.String(), nullable=False),
        sa.Column("rate", sa.Float(), nullable=False),
        sa.Column("treatment_kind", sa.String(), nullable=False),
        sa.Column("box_mapping", sa.JSON(), nullable=False),
        sa.Column("recoverability", sa.Float(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_profile_id", "code", name="uq_tax_code_bp_code"),
    )

    op.create_table(
        "tax_rate_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tax_code_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("rate", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["tax_code_id"], ["tax_codes.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "external_tax_mappings",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("tax_code_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("external_tax_id", sa.String(), nullable=False),
        sa.Column("external_code", sa.String(), nullable=True),
        sa.Column("external_name", sa.String(), nullable=True),
        sa.Column("external_rate", sa.Float(), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.ForeignKeyConstraint(["tax_code_id"], ["tax_codes.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_profile_id", "provider", "external_tax_id", name="uq_external_tax_mapping_provider_external"),
        sa.UniqueConstraint("business_profile_id", "provider", "tax_code_id", name="uq_external_tax_mapping_provider_tax_code"),
    )

    op.create_table(
        "tax_periods",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("regime", sa.String(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_profile_id", "regime", "start_date", "end_date", name="uq_tax_period_bp_regime_range"),
    )

    op.create_table(
        "tax_returns",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tax_period_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column("variance", sa.JSON(), nullable=False),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("approved_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"]),
        sa.ForeignKeyConstraint(["tax_period_id"], ["tax_periods.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_profile_id", "tax_period_id", name="uq_tax_return_bp_period"),
    )

    op.create_table(
        "tax_return_lines",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tax_return_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("box_code", sa.String(), nullable=False),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("breakdown", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["tax_return_id"], ["tax_returns.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "journal_lines",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("journal_entry_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("account_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("debit", sa.Float(), nullable=False),
        sa.Column("credit", sa.Float(), nullable=False),
        sa.Column("currency", sa.String(), nullable=True),
        sa.Column("tax_code_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("tax_rate_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("taxable_amount", sa.Float(), nullable=True),
        sa.Column("tax_amount", sa.Float(), nullable=True),
        sa.Column("is_tax_inclusive", sa.Boolean(), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"]),
        sa.ForeignKeyConstraint(["journal_entry_id"], ["journal_entries.id"]),
        sa.ForeignKeyConstraint(["tax_code_id"], ["tax_codes.id"]),
        sa.ForeignKeyConstraint(["tax_rate_version_id"], ["tax_rate_versions.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "external_sync_ops",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("direction", sa.String(), nullable=False),
        sa.Column("operation", sa.String(), nullable=False),
        sa.Column("request_idempotency_key", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("request_payload", sa.JSON(), nullable=False),
        sa.Column("response_payload", sa.JSON(), nullable=False),
        sa.Column("retry_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_profile_id", "provider", "request_idempotency_key", name="uq_external_sync_op_bp_provider_idempotency"),
    )

    op.create_table(
        "ledger_drift_checks",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "ledger_drift_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("drift_check_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("external_reference", sa.String(), nullable=True),
        sa.Column("summary", sa.String(), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.Column("resolved_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.ForeignKeyConstraint(["drift_check_id"], ["ledger_drift_checks.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "audit_chain",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("journal_entry_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("prev_hash", sa.String(), nullable=True),
        sa.Column("hash", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.ForeignKeyConstraint(["event_id"], ["ledger_events.id"]),
        sa.ForeignKeyConstraint(["journal_entry_id"], ["journal_entries.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "ledger_projection_cursors",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("consumer", sa.String(), nullable=False),
        sa.Column("cursor", sa.String(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_profile_id", "consumer", name="uq_ledger_projection_cursor_bp_consumer"),
    )


def downgrade() -> None:
    op.drop_column("business_settings", "ledger_disconnected_at")
    op.drop_column("business_settings", "ledger_connected_at")
    op.drop_column("business_settings", "ledger_enabled")
    op.drop_table("ledger_projection_cursors")
    op.drop_table("audit_chain")
    op.drop_table("ledger_drift_items")
    op.drop_table("ledger_drift_checks")
    op.drop_table("external_sync_ops")
    op.drop_table("journal_lines")
    op.drop_table("tax_return_lines")
    op.drop_table("tax_returns")
    op.drop_table("tax_periods")
    op.drop_table("external_tax_mappings")
    op.drop_table("tax_rate_versions")
    op.drop_table("tax_codes")
    op.drop_table("tax_registrations")
    op.drop_index("ix_journal_entries_bp_entry_date", table_name="journal_entries")
    op.drop_table("journal_entries")
    op.drop_table("posting_batches")
    op.drop_index("ix_journal_proposals_bp_status_created", table_name="journal_proposals")
    op.drop_table("journal_proposals")
    op.drop_table("match_proposals")
    op.drop_table("fx_rates")
    op.drop_table("external_account_mappings")
    op.drop_table("accounts")
    op.drop_table("economic_event_members")
    op.drop_table("economic_events")
    op.drop_index("ix_source_objects_bp_provider_type", table_name="source_objects")
    op.drop_table("source_objects")
    op.drop_table("source_streams")
    op.drop_index("ix_ledger_events_ingested_at", table_name="ledger_events")
    op.drop_index("ix_ledger_events_bp_provider", table_name="ledger_events")
    op.drop_table("ledger_events")
    op.drop_column("tasks", "origin_id")
    op.drop_column("tasks", "origin_kind")
