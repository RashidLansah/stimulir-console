"""add business contacts and contact identities

Revision ID: c0mmch003
Revises: c0mmch002
Create Date: 2026-03-24
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "c0mmch003"
down_revision = "c0mmch002"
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


def upgrade() -> None:
    # -- business_contacts --
    op.create_table(
        "business_contacts",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=False),
        sa.Column("normalized_name", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("tags", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("preferred_channel", sa.String(length=32), nullable=True),
        sa.Column("linked_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("merged_into_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("first_seen_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["linked_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["merged_into_id"], ["business_contacts.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_business_contacts_business_profile_id", "business_contacts", ["business_profile_id"])
    op.create_index("ix_business_contacts_business_normalized_name", "business_contacts", ["business_profile_id", "normalized_name"])
    op.create_index("ix_business_contacts_linked_user", "business_contacts", ["linked_user_id"], postgresql_where=sa.text("linked_user_id IS NOT NULL"))

    # Clean up server defaults
    op.alter_column("business_contacts", "tags", server_default=None)
    op.alter_column("business_contacts", "is_active", server_default=None)
    op.alter_column("business_contacts", "metadata", server_default=None)

    # RLS
    op.execute("ALTER TABLE business_contacts ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE business_contacts FORCE ROW LEVEL SECURITY")
    _create_policy_if_missing("business_contacts", "service_role_bypass", "service_role")
    _create_policy_if_missing("business_contacts", "postgres_bypass", "postgres")

    # -- business_contact_identities --
    op.create_table(
        "business_contact_identities",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("contact_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("account_id", sa.String(length=255), nullable=True),
        sa.Column("peer_id", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=True),
        sa.Column("route_link_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("last_seen_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["contact_id"], ["business_contacts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["route_link_id"], ["communication_route_links.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_bci_contact_id", "business_contact_identities", ["contact_id"])
    op.create_index(
        "uq_bci_provider_peer_business",
        "business_contact_identities",
        ["business_profile_id", "provider", "account_id", "peer_id"],
        unique=True,
    )
    op.create_index("ix_bci_provider_peer_lookup", "business_contact_identities", ["provider", "peer_id"])
    op.create_index("ix_bci_business_profile_provider", "business_contact_identities", ["business_profile_id", "provider"])

    # Clean up server defaults
    op.alter_column("business_contact_identities", "is_primary", server_default=None)
    op.alter_column("business_contact_identities", "verified", server_default=None)
    op.alter_column("business_contact_identities", "metadata", server_default=None)

    # RLS
    op.execute("ALTER TABLE business_contact_identities ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE business_contact_identities FORCE ROW LEVEL SECURITY")
    _create_policy_if_missing("business_contact_identities", "service_role_bypass", "service_role")
    _create_policy_if_missing("business_contact_identities", "postgres_bypass", "postgres")

    # -- Add contact_id FK to communication_route_links --
    op.add_column(
        "communication_route_links",
        sa.Column("contact_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_communication_route_links_contact_id",
        "communication_route_links",
        "business_contacts",
        ["contact_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_communication_route_links_contact_id", "communication_route_links", ["contact_id"])


def downgrade() -> None:
    op.drop_index("ix_communication_route_links_contact_id", table_name="communication_route_links")
    op.drop_constraint("fk_communication_route_links_contact_id", "communication_route_links", type_="foreignkey")
    op.drop_column("communication_route_links", "contact_id")

    op.drop_table("business_contact_identities")
    op.drop_table("business_contacts")
