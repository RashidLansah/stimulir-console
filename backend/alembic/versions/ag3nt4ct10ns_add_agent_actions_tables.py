"""add agent actions tables

Revision ID: ag3nt4ct10ns
Revises: gr01wth3ng1ne
Create Date: 2026-01-17 00:00:00.000000

Agent Actions tables for human-in-the-loop workflow:
- agent_actions: Proposed actions requiring human approval
- agent_action_batches: Grouped actions for batch review
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "ag3nt4ct10ns"
down_revision = "gr01wth3ng1ne"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # =========================================================================
    # AGENT ACTION BATCHES TABLE
    # =========================================================================
    
    op.create_table(
        "agent_action_batches",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        # Batch metadata
        sa.Column("action_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("pending_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("approved_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rejected_count", sa.Integer(), nullable=False, server_default="0"),
        # Status: pending, partial, approved, rejected, executed
        sa.Column("status", sa.String(), nullable=False, server_default="'pending'"),
        # Review tracking
        sa.Column("reviewed_by", sa.String(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        # Timestamps
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_agent_action_batches_status", "agent_action_batches", ["status"])
    op.create_index("ix_agent_action_batches_created_at", "agent_action_batches", ["created_at"])
    
    # =========================================================================
    # AGENT ACTIONS TABLE
    # =========================================================================
    
    op.create_table(
        "agent_actions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        # Action details
        # Action types: send_email, send_linkedin_message, send_twitter_dm, schedule_call,
        #               post_linkedin, post_twitter, post_reddit, reply_to_thread,
        #               update_lead_stage, assign_lead, create_lead, enrich_lead,
        #               qualify_signal, dismiss_signal, generate_artifact, update_playbook
        sa.Column("action_type", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        # Target entity
        sa.Column("target_type", sa.String(), nullable=True),  # lead, signal, playbook, artifact
        sa.Column("target_id", postgresql.UUID(as_uuid=True), nullable=True),
        # Action payload (what to execute)
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="{}"),
        # Agent reasoning
        sa.Column("reasoning", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True, server_default="0.0"),
        # Context that informed the decision
        sa.Column("context", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="{}"),
        # Status: pending, approved, rejected, executed, failed, expired
        sa.Column("status", sa.String(), nullable=False, server_default="'pending'"),
        # Human review
        sa.Column("reviewed_by", sa.String(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("review_notes", sa.Text(), nullable=True),
        # Execution tracking
        sa.Column("executed_at", sa.DateTime(), nullable=True),
        sa.Column("execution_result", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="{}"),
        sa.Column("error_message", sa.Text(), nullable=True),
        # Priority: low, medium, high, urgent
        sa.Column("priority", sa.String(), nullable=False, server_default="'medium'"),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        # Grouping for batch review
        sa.Column("batch_id", postgresql.UUID(as_uuid=True), 
                  sa.ForeignKey("agent_action_batches.id", ondelete="SET NULL"), nullable=True),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="0"),
        # Timestamps
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_agent_actions_status", "agent_actions", ["status"])
    op.create_index("ix_agent_actions_action_type", "agent_actions", ["action_type"])
    op.create_index("ix_agent_actions_priority", "agent_actions", ["priority"])
    op.create_index("ix_agent_actions_batch_id", "agent_actions", ["batch_id"])
    op.create_index("ix_agent_actions_target_type_target_id", "agent_actions", ["target_type", "target_id"])
    op.create_index("ix_agent_actions_created_at", "agent_actions", ["created_at"])
    op.create_index("ix_agent_actions_expires_at", "agent_actions", ["expires_at"])


def downgrade() -> None:
    # Drop tables in reverse order (respecting foreign keys)
    op.drop_table("agent_actions")
    op.drop_table("agent_action_batches")
