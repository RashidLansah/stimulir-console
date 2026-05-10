"""create licenses + license_events tables for hybrie license-mint service

Revision ID: lic3ns3001
Revises: choreoorch002
Create Date: 2026-05-10
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "lic3ns3001"
down_revision = "choreoorch002"
branch_labels = None
depends_on = None


def _create_policy_if_missing(
    table_name: str,
    policy_name: str,
    role_name: str,
    *,
    command: str = "ALL",
    using: str = "true",
    check: str | None = "true",
) -> None:
    using_clause = ""
    if command.upper() != "INSERT":
        using_clause = f" USING ({using})"
    with_check_clause = f" WITH CHECK ({check})" if check is not None else ""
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
                EXECUTE 'CREATE POLICY {policy_name} ON {table_name} FOR {command} TO {role_name}{using_clause}{with_check_clause}';
            END IF;
        END
        $$;
        """
    )


def upgrade() -> None:
    # ------------------------------------------------------------------
    # licenses
    # ------------------------------------------------------------------
    op.create_table(
        "licenses",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "business_profile_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business_profiles.id"),
            nullable=False,
        ),
        sa.Column(
            "customer_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=False,
        ),
        sa.Column("jwt", sa.Text(), nullable=False, server_default=""),
        sa.Column("api_key_hash", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("inference_mode", sa.Text(), nullable=False),
        sa.Column(
            "inference_config",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "features",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("ARRAY[]::text[]"),
        ),
        sa.Column("tier", sa.Text(), nullable=False),
        sa.Column("max_qps", sa.Integer(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "grace_period_s",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("3600"),
        ),
        sa.Column("byok_secret_arn", sa.Text(), nullable=True),
        sa.Column("customer_billing_id", sa.Text(), nullable=True),
        sa.Column("monthly_request_quota", sa.BigInteger(), nullable=True),
        sa.Column(
            "byok_overage_pct",
            sa.Float(),
            nullable=False,
            server_default=sa.text("5.0"),
        ),
        sa.Column(
            "free_tier_daily_requests",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("50"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending','active','revoked','expired')",
            name="licenses_status_check",
        ),
        sa.CheckConstraint(
            "tier IN ('starter','pro','enterprise')",
            name="licenses_tier_check",
        ),
        sa.CheckConstraint(
            "inference_mode IN ('byo_keys','byo_cloud','hybrie_cloud')",
            name="licenses_inference_mode_check",
        ),
    )

    op.create_index(
        "licenses_business_profile_idx",
        "licenses",
        ["business_profile_id"],
    )
    op.create_index("licenses_user_idx", "licenses", ["customer_user_id"])
    op.create_index("licenses_status_idx", "licenses", ["status"])
    op.create_index("licenses_api_key_hash_idx", "licenses", ["api_key_hash"])

    op.execute("ALTER TABLE licenses ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE licenses FORCE ROW LEVEL SECURITY")
    _create_policy_if_missing("licenses", "service_role_bypass", "service_role")
    _create_policy_if_missing("licenses", "postgres_bypass", "postgres")

    # ------------------------------------------------------------------
    # license_events
    # ------------------------------------------------------------------
    op.create_table(
        "license_events",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "license_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("licenses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column(
            "actor_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=True,
        ),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "event_type IN ('requested','approved','revoked','rotated','heartbeat','denied','byok_stored','byok_deleted')",
            name="license_events_event_type_check",
        ),
    )
    op.create_index("license_events_license_idx", "license_events", ["license_id"])
    op.create_index(
        "license_events_event_type_idx", "license_events", ["event_type"]
    )

    op.execute("ALTER TABLE license_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE license_events FORCE ROW LEVEL SECURITY")
    _create_policy_if_missing("license_events", "service_role_bypass", "service_role")
    _create_policy_if_missing("license_events", "postgres_bypass", "postgres")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS postgres_bypass ON license_events")
    op.execute("DROP POLICY IF EXISTS service_role_bypass ON license_events")
    op.drop_index("license_events_event_type_idx", table_name="license_events")
    op.drop_index("license_events_license_idx", table_name="license_events")
    op.drop_table("license_events")

    op.execute("DROP POLICY IF EXISTS postgres_bypass ON licenses")
    op.execute("DROP POLICY IF EXISTS service_role_bypass ON licenses")
    op.drop_index("licenses_api_key_hash_idx", table_name="licenses")
    op.drop_index("licenses_status_idx", table_name="licenses")
    op.drop_index("licenses_user_idx", table_name="licenses")
    op.drop_index("licenses_business_profile_idx", table_name="licenses")
    op.drop_table("licenses")
