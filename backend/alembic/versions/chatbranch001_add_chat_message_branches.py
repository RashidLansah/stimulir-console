"""add chat message branches

Revision ID: chatbranch001
Revises: chatrun001
Create Date: 2026-05-11
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "chatbranch001"
down_revision = "chatrun001"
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
    op.create_table(
        "agent_chat_branches",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "chat_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_chats.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "parent_branch_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_chat_branches.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "forked_from_message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_messages.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "active_leaf_message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_messages.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("title", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_agent_chat_branches_chat_id", "agent_chat_branches", ["chat_id"])
    op.create_index("ix_agent_chat_branches_parent_branch_id", "agent_chat_branches", ["parent_branch_id"])
    op.create_index("ix_agent_chat_branches_forked_from_message_id", "agent_chat_branches", ["forked_from_message_id"])
    op.create_index("ix_agent_chat_branches_active_leaf_message_id", "agent_chat_branches", ["active_leaf_message_id"])

    op.add_column(
        "agent_chats",
        sa.Column(
            "active_branch_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_chat_branches.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_agent_chats_active_branch_id", "agent_chats", ["active_branch_id"])

    op.add_column(
        "agent_messages",
        sa.Column(
            "branch_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_chat_branches.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "agent_messages",
        sa.Column(
            "parent_message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_messages.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "agent_messages",
        sa.Column(
            "source_message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_messages.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column("agent_messages", sa.Column("version_index", sa.Integer(), nullable=True))
    op.add_column("agent_messages", sa.Column("turn_index", sa.Integer(), nullable=True))
    op.create_index("ix_agent_messages_branch_id", "agent_messages", ["branch_id"])
    op.create_index("ix_agent_messages_parent_message_id", "agent_messages", ["parent_message_id"])
    op.create_index("ix_agent_messages_source_message_id", "agent_messages", ["source_message_id"])
    op.create_index("ix_agent_messages_branch_parent_role", "agent_messages", ["branch_id", "parent_message_id", "role"])

    op.add_column(
        "chat_runs",
        sa.Column(
            "branch_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_chat_branches.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "chat_runs",
        sa.Column(
            "reply_to_message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_messages.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "chat_runs",
        sa.Column(
            "edited_from_message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_messages.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_chat_runs_branch_id", "chat_runs", ["branch_id"])
    op.create_index("ix_chat_runs_reply_to_message_id", "chat_runs", ["reply_to_message_id"])
    op.create_index("ix_chat_runs_edited_from_message_id", "chat_runs", ["edited_from_message_id"])

    op.execute(
        """
        WITH last_messages AS (
            SELECT DISTINCT ON (chat_id)
                chat_id,
                id AS active_leaf_message_id
            FROM agent_messages
            ORDER BY chat_id, sequence_number DESC, created_at DESC, id DESC
        ),
        created AS (
            INSERT INTO agent_chat_branches (id, chat_id, active_leaf_message_id, created_at, updated_at)
            SELECT gen_random_uuid(), c.id, lm.active_leaf_message_id, now(), now()
            FROM agent_chats c
            LEFT JOIN last_messages lm ON lm.chat_id = c.id
            RETURNING id, chat_id
        )
        UPDATE agent_chats c
        SET active_branch_id = created.id
        FROM created
        WHERE c.id = created.chat_id
        """
    )
    op.execute(
        """
        UPDATE agent_messages m
        SET branch_id = c.active_branch_id,
            source_message_id = m.id,
            version_index = 1,
            turn_index = GREATEST(0, FLOOR(COALESCE(m.sequence_number, 0) / 2.0)::int)
        FROM agent_chats c
        WHERE m.chat_id = c.id
          AND c.active_branch_id IS NOT NULL
        """
    )
    op.execute(
        """
        WITH ordered AS (
            SELECT
                id,
                LAG(id) OVER (
                    PARTITION BY chat_id
                    ORDER BY sequence_number ASC, created_at ASC, id ASC
                ) AS previous_id
            FROM agent_messages
        )
        UPDATE agent_messages m
        SET parent_message_id = ordered.previous_id
        FROM ordered
        WHERE m.id = ordered.id
          AND ordered.previous_id IS NOT NULL
        """
    )

    op.execute("ALTER TABLE agent_chat_branches ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE agent_chat_branches FORCE ROW LEVEL SECURITY")
    _create_policy_if_missing("agent_chat_branches", "service_role_bypass", "service_role")
    _create_policy_if_missing("agent_chat_branches", "postgres_bypass", "postgres")


def downgrade() -> None:
    op.drop_index("ix_chat_runs_edited_from_message_id", table_name="chat_runs")
    op.drop_index("ix_chat_runs_reply_to_message_id", table_name="chat_runs")
    op.drop_index("ix_chat_runs_branch_id", table_name="chat_runs")
    op.drop_column("chat_runs", "edited_from_message_id")
    op.drop_column("chat_runs", "reply_to_message_id")
    op.drop_column("chat_runs", "branch_id")

    op.drop_index("ix_agent_messages_branch_parent_role", table_name="agent_messages")
    op.drop_index("ix_agent_messages_source_message_id", table_name="agent_messages")
    op.drop_index("ix_agent_messages_parent_message_id", table_name="agent_messages")
    op.drop_index("ix_agent_messages_branch_id", table_name="agent_messages")
    op.drop_column("agent_messages", "turn_index")
    op.drop_column("agent_messages", "version_index")
    op.drop_column("agent_messages", "source_message_id")
    op.drop_column("agent_messages", "parent_message_id")
    op.drop_column("agent_messages", "branch_id")

    op.drop_index("ix_agent_chats_active_branch_id", table_name="agent_chats")
    op.drop_column("agent_chats", "active_branch_id")

    op.drop_index("ix_agent_chat_branches_active_leaf_message_id", table_name="agent_chat_branches")
    op.drop_index("ix_agent_chat_branches_forked_from_message_id", table_name="agent_chat_branches")
    op.drop_index("ix_agent_chat_branches_parent_branch_id", table_name="agent_chat_branches")
    op.drop_index("ix_agent_chat_branches_chat_id", table_name="agent_chat_branches")
    op.drop_table("agent_chat_branches")
