"""engineering compute platform tables (api_keys, byok_credentials, usage_events)

Revision ID: engcmpt001
Revises: choreoorch003
Create Date: 2026-05-21

P0 of the engineering compute platform (see docs/ENGINEERING_COMPUTE_PLATFORM_PLAN.md).
Three workspace-scoped tables:

- api_keys
    Stimulir-issued bearer tokens for an authenticated workspace. `prefix` is
    the public, redacted view (first 8 chars after the `sk_*_` envelope) used
    in tables / UIs. `api_key_hash` is the blake3 hash of the full key via
    backend/app/services/api_key_factory.py — keys are revealed ONCE at create
    time and never recovered.

- byok_credentials
    Customer-provided vendor credentials for BYOK mode (OpenAI, Anthropic,
    Gemini, Mistral in P0; Bedrock/Azure/Together/Nebius in P1). Secret
    material is AES-GCM-encrypted at rest via
    backend/app/services/integration_crypto.encrypt_secret, matching the
    engineering_oauth pattern.

- usage_events
    High-volume telemetry sink. Either populated by the SDK callback
    (POST /api/v1/usage/events for BYOK direct-routing) or written
    server-side for MI requests. Composite index on (business_profile_id, ts)
    drives the time-series chart queries; secondary indexes on api_key_id and
    provider/model support drill-down.

RLS is enabled + forced on all three tables per the canonical pattern in
c0mmch001 / c0mmch003 (CLAUDE.md project rule). service_role + postgres get
bypass policies; everything else routes through the API layer.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "engcmpt001"
down_revision = "choreoorch003"
branch_labels = None
depends_on = None


def _create_policy_if_missing(table_name: str, policy_name: str, role_name: str) -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_policies
                WHERE schemaname = 'public'
                  AND tablename = '{table_name}'
                  AND policyname = '{policy_name}'
            ) THEN
                EXECUTE 'CREATE POLICY {policy_name} ON {table_name} FOR ALL TO {role_name} USING (true) WITH CHECK (true)';
            END IF;
        END
        $$;
        """
    )


def _enable_rls(table_name: str) -> None:
    op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY")
    _create_policy_if_missing(table_name, "service_role_bypass", "service_role")
    _create_policy_if_missing(table_name, "postgres_bypass", "postgres")


def _disable_rls(table_name: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS service_role_bypass ON {table_name}")
    op.execute(f"DROP POLICY IF EXISTS postgres_bypass ON {table_name}")
    op.execute(f"ALTER TABLE {table_name} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table_name} DISABLE ROW LEVEL SECURITY")


def upgrade() -> None:
    # ── api_keys ──────────────────────────────────────────────────────────
    op.create_table(
        "api_keys",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("env", sa.String(length=16), nullable=False, server_default="prod"),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("prefix", sa.String(length=24), nullable=False),
        sa.Column("api_key_hash", sa.Text(), nullable=False),
        sa.Column("hash_algorithm", sa.String(length=32), nullable=False, server_default="blake3"),
        sa.Column("ip_allowlist", postgresql.ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["revoked_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("env IN ('prod', 'staging', 'dev')", name="api_keys_env_check"),
    )
    op.create_index(
        "ix_api_keys_business_profile_revoked",
        "api_keys",
        ["business_profile_id", "revoked_at"],
        unique=False,
    )
    op.create_index(
        "uq_api_keys_business_profile_name_env_active",
        "api_keys",
        ["business_profile_id", "name", "env"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    # Lookup-by-hash for bearer-token verification (server-side, no scan).
    op.create_index(
        "uq_api_keys_api_key_hash",
        "api_keys",
        ["api_key_hash"],
        unique=True,
    )

    # ── byok_credentials ──────────────────────────────────────────────────
    op.create_table(
        "byok_credentials",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=False),
        sa.Column("encrypted_secret", sa.Text(), nullable=False),
        sa.Column("scopes", postgresql.ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="active"),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("status IN ('active', 'disabled', 'invalid')", name="byok_credentials_status_check"),
    )
    op.create_index(
        "uq_byok_credentials_business_provider_label",
        "byok_credentials",
        ["business_profile_id", "provider", "label"],
        unique=True,
    )
    op.create_index(
        "ix_byok_credentials_business_status",
        "byok_credentials",
        ["business_profile_id", "status"],
        unique=False,
    )

    # ── usage_events ──────────────────────────────────────────────────────
    op.create_table(
        "usage_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("api_key_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cached_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("minutes_voice", sa.Numeric(10, 3), nullable=False, server_default="0"),
        sa.Column("cost_gbp", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="success"),
        sa.Column("route_decision", sa.String(length=64), nullable=True),
        sa.Column("adapter_id", sa.String(length=255), nullable=True),
        sa.Column("adapter_coverage_pct", sa.Numeric(5, 2), nullable=True),
        sa.Column("request_id", sa.String(length=255), nullable=True),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["api_key_id"], ["api_keys.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("mode IN ('mi', 'byok', 'byoc')", name="usage_events_mode_check"),
    )
    # Primary time-series scan: per workspace, descending by ts.
    op.create_index(
        "ix_usage_events_business_ts",
        "usage_events",
        ["business_profile_id", sa.text("ts DESC")],
        unique=False,
    )
    op.create_index(
        "ix_usage_events_api_key_ts",
        "usage_events",
        ["api_key_id", sa.text("ts DESC")],
        unique=False,
    )
    op.create_index(
        "ix_usage_events_business_provider_model",
        "usage_events",
        ["business_profile_id", "provider", "model"],
        unique=False,
    )
    # Idempotency for the SDK callback path — same request_id never double-bills.
    op.create_index(
        "uq_usage_events_business_request_id",
        "usage_events",
        ["business_profile_id", "request_id"],
        unique=True,
        postgresql_where=sa.text("request_id IS NOT NULL"),
    )

    # ── RLS ───────────────────────────────────────────────────────────────
    _enable_rls("api_keys")
    _enable_rls("byok_credentials")
    _enable_rls("usage_events")

    # Drop server_defaults that were only there to bootstrap the migration.
    # (App layer fills these explicitly on insert.)
    op.alter_column("api_keys", "env", server_default=None)
    op.alter_column("api_keys", "hash_algorithm", server_default=None)
    op.alter_column("api_keys", "ip_allowlist", server_default=None)
    op.alter_column("api_keys", "created_at", server_default=None)
    op.alter_column("byok_credentials", "scopes", server_default=None)
    op.alter_column("byok_credentials", "status", server_default=None)
    op.alter_column("byok_credentials", "metadata", server_default=None)
    op.alter_column("byok_credentials", "created_at", server_default=None)
    op.alter_column("byok_credentials", "updated_at", server_default=None)
    op.alter_column("usage_events", "ts", server_default=None)
    op.alter_column("usage_events", "input_tokens", server_default=None)
    op.alter_column("usage_events", "output_tokens", server_default=None)
    op.alter_column("usage_events", "cached_tokens", server_default=None)
    op.alter_column("usage_events", "minutes_voice", server_default=None)
    op.alter_column("usage_events", "cost_gbp", server_default=None)
    op.alter_column("usage_events", "status", server_default=None)
    op.alter_column("usage_events", "metadata", server_default=None)


def downgrade() -> None:
    _disable_rls("usage_events")
    _disable_rls("byok_credentials")
    _disable_rls("api_keys")

    op.drop_index("uq_usage_events_business_request_id", table_name="usage_events")
    op.drop_index("ix_usage_events_business_provider_model", table_name="usage_events")
    op.drop_index("ix_usage_events_api_key_ts", table_name="usage_events")
    op.drop_index("ix_usage_events_business_ts", table_name="usage_events")
    op.drop_table("usage_events")

    op.drop_index("ix_byok_credentials_business_status", table_name="byok_credentials")
    op.drop_index("uq_byok_credentials_business_provider_label", table_name="byok_credentials")
    op.drop_table("byok_credentials")

    op.drop_index("uq_api_keys_api_key_hash", table_name="api_keys")
    op.drop_index("uq_api_keys_business_profile_name_env_active", table_name="api_keys")
    op.drop_index("ix_api_keys_business_profile_revoked", table_name="api_keys")
    op.drop_table("api_keys")
