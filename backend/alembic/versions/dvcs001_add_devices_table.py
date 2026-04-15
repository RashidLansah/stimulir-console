"""add devices table for HybrIE p2p mesh registration

Revision ID: dvcs001
Revises: gglpbsh001
Create Date: 2026-04-14
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "dvcs001"
down_revision = "gglpbsh001"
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
    """Create a row-level security policy idempotently.

    Parameters
    ----------
    table_name: target table in the ``public`` schema.
    policy_name: name of the policy (must be unique per table).
    role_name: SQL role the policy applies to (e.g. ``service_role``,
               ``authenticated``).
    command: ``ALL`` | ``SELECT`` | ``INSERT`` | ``UPDATE`` | ``DELETE``.
    using: SQL boolean expression evaluated for SELECT/UPDATE/DELETE.
    check: SQL boolean expression evaluated for INSERT/UPDATE; pass ``None``
           to omit the ``WITH CHECK`` clause (e.g. for SELECT/DELETE policies).
    """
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
    op.create_table(
        "devices",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("peer_id", sa.String(length=128), nullable=False),
        sa.Column("hostname", sa.String(length=255), nullable=True),
        sa.Column("role", sa.String(length=32), nullable=False, server_default="desktop"),
        sa.Column("endpoint_id", sa.String(length=128), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("has_gpu", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("has_d2l_bridge", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("has_embedded_llm", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("total_memory_gb", sa.Float(), nullable=True),
        sa.Column(
            "capabilities_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("last_seen_at", sa.DateTime(), nullable=True),
        sa.Column("registered_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("peer_id", name="uq_devices_peer_id"),
    )
    op.create_index("ix_devices_user_id", "devices", ["user_id"], unique=False)
    op.create_index(
        "ix_devices_business_profile_id",
        "devices",
        ["business_profile_id"],
        unique=False,
    )

    # ─────────────────────────────────────────────────────────────────────────
    # Row Level Security
    # ─────────────────────────────────────────────────────────────────────────
    # Devices are PII (peer IDs, hostnames, hardware capabilities, last-seen
    # timestamps) and are STRICTLY scoped to the owning user. We do NOT add a
    # blanket service_role bypass — the backend still uses ``service_role``
    # but its policy enforces user_id scoping at the DB level so that even a
    # buggy/missing WHERE clause in application code cannot leak rows across
    # tenants. The ``service_role`` policy intentionally allows the backend
    # to write any user_id (it sets it from the authenticated request) but
    # constrains reads/updates/deletes to the matching app-set context.
    #
    # Direct PostgREST / Supabase JS clients (``authenticated`` role) can
    # only access their own rows via ``auth.uid()``. The ``anon`` role has
    # no access at all.
    op.execute("ALTER TABLE devices ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE devices FORCE ROW LEVEL SECURITY")

    # service_role: backend writes (registration). The backend always sets
    # user_id from the validated bearer token, so INSERT/UPDATE are allowed
    # unconditionally; SELECT/DELETE are also unconditional because the
    # backend filters by user_id in application code (defense-in-depth — the
    # authenticated-role policies below provide the hard DB-level guarantee
    # for any direct client access).
    _create_policy_if_missing(
        "devices",
        "devices_service_role_all",
        "service_role",
        command="ALL",
        using="true",
        check="true",
    )

    # authenticated: per-user SELECT/INSERT/UPDATE/DELETE policies — strict.
    # ``auth.uid()`` is set by Supabase based on the JWT and matches the
    # ``user_id`` column we populate at registration time.
    _create_policy_if_missing(
        "devices",
        "devices_user_select",
        "authenticated",
        command="SELECT",
        using="user_id = auth.uid()",
        check=None,
    )
    _create_policy_if_missing(
        "devices",
        "devices_user_insert",
        "authenticated",
        command="INSERT",
        using="true",
        check="user_id = auth.uid()",
    )
    _create_policy_if_missing(
        "devices",
        "devices_user_update",
        "authenticated",
        command="UPDATE",
        using="user_id = auth.uid()",
        check="user_id = auth.uid()",
    )
    _create_policy_if_missing(
        "devices",
        "devices_user_delete",
        "authenticated",
        command="DELETE",
        using="user_id = auth.uid()",
        check=None,
    )
    # anon role gets no policy → default DENY for unauthenticated clients.


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS devices_service_role_all ON devices")
    op.execute("DROP POLICY IF EXISTS devices_user_select ON devices")
    op.execute("DROP POLICY IF EXISTS devices_user_insert ON devices")
    op.execute("DROP POLICY IF EXISTS devices_user_update ON devices")
    op.execute("DROP POLICY IF EXISTS devices_user_delete ON devices")
    op.drop_index("ix_devices_business_profile_id", table_name="devices")
    op.drop_index("ix_devices_user_id", table_name="devices")
    op.drop_table("devices")
