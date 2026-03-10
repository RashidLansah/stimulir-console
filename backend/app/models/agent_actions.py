"""
Agent Actions Model

Tracks proposed actions from AI agents that require human approval.
Enables human-in-the-loop workflow for growth engine operations.
"""
from sqlalchemy import Column, String, Float, DateTime, ForeignKey, Integer, Boolean, Text
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from app.core.database import Base
import uuid
from datetime import datetime
import enum


class ActionType(str, enum.Enum):
    """Types of agent-proposed actions."""
    # Lead actions
    SEND_EMAIL = "send_email"
    SEND_LINKEDIN_MESSAGE = "send_linkedin_message"
    SEND_TWITTER_DM = "send_twitter_dm"
    SCHEDULE_CALL = "schedule_call"
    
    # Content actions
    POST_LINKEDIN = "post_linkedin"
    POST_TWITTER = "post_twitter"
    POST_REDDIT = "post_reddit"
    REPLY_TO_THREAD = "reply_to_thread"
    
    # Lead management
    UPDATE_LEAD_STAGE = "update_lead_stage"
    ASSIGN_LEAD = "assign_lead"
    CREATE_LEAD = "create_lead"
    ENRICH_LEAD = "enrich_lead"
    
    # Signal actions
    QUALIFY_SIGNAL = "qualify_signal"
    DISMISS_SIGNAL = "dismiss_signal"
    
    # Playbook actions
    GENERATE_ARTIFACT = "generate_artifact"
    UPDATE_PLAYBOOK = "update_playbook"

    # Finance / CRM actions
    ATTIO_CREATE_TASK = "attio_create_task"


class ActionStatus(str, enum.Enum):
    """Status of an agent-proposed action."""
    PENDING = "pending"  # Awaiting human review
    APPROVED = "approved"  # Human approved, ready to execute
    REJECTED = "rejected"  # Human rejected
    EXECUTED = "executed"  # Successfully executed
    FAILED = "failed"  # Execution failed
    EXPIRED = "expired"  # Action timed out without review


class AgentAction(Base):
    """
    An action proposed by an AI agent that requires human approval.
    
    Flow:
    1. Agent proposes action (creates record with status=PENDING)
    2. Human reviews and approves/rejects
    3. If approved, system executes the action
    4. Status updated to EXECUTED or FAILED
    """
    __tablename__ = "agent_actions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Action details
    action_type = Column(String, nullable=False)  # ActionType enum value
    title = Column(String, nullable=False)  # Human-readable title
    description = Column(Text, nullable=True)  # Detailed description of what will happen
    
    # Target entity
    target_type = Column(String, nullable=True)  # lead, signal, playbook, artifact
    target_id = Column(UUID(as_uuid=True), nullable=True)
    
    # Action payload (what to execute)
    payload = Column(JSONB, default={})
    # Example for SEND_EMAIL:
    # {
    #   "to": "john@example.com",
    #   "subject": "Quick question about month-end close",
    #   "body": "Hi John, I noticed your post about...",
    #   "template_id": "cold_outreach_v1"
    # }
    
    # Agent reasoning
    reasoning = Column(Text, nullable=True)  # Why the agent proposed this action
    confidence = Column(Float, default=0.0)  # Agent's confidence (0-1)
    
    # Context that informed the decision
    context = Column(JSONB, default={})
    # Example:
    # {
    #   "signal_id": "...",
    #   "signal_content": "...",
    #   "icp_match_score": 85,
    #   "urgency_indicators": ["mentioned budget", "asked for demo"]
    # }
    
    # Status tracking
    status = Column(String, default=ActionStatus.PENDING.value)
    
    # Human review
    reviewed_by = Column(String, nullable=True)  # User email/ID who reviewed
    reviewed_at = Column(DateTime, nullable=True)
    review_notes = Column(Text, nullable=True)  # Human's notes on approval/rejection
    
    # Execution tracking
    executed_at = Column(DateTime, nullable=True)
    execution_result = Column(JSONB, default={})  # Result of execution
    error_message = Column(Text, nullable=True)
    
    # Priority and urgency
    priority = Column(String, default="medium")  # low, medium, high, urgent
    expires_at = Column(DateTime, nullable=True)  # When action becomes stale
    
    # Grouping for batch review
    batch_id = Column(UUID(as_uuid=True), nullable=True)  # Group related actions
    sequence = Column(Integer, default=0)  # Order within a batch
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ActionBatch(Base):
    """
    A batch of related agent actions for grouped review.
    
    Example: When an agent wants to send outreach to 5 leads,
    it creates a batch with 5 actions that can be approved/rejected together.
    """
    __tablename__ = "agent_action_batches"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    name = Column(String, nullable=False)  # "Outreach to 5 High-Intent Leads"
    description = Column(Text, nullable=True)
    
    # Batch metadata
    action_count = Column(Integer, default=0)
    pending_count = Column(Integer, default=0)
    approved_count = Column(Integer, default=0)
    rejected_count = Column(Integer, default=0)
    
    # Status
    status = Column(String, default="pending")  # pending, partial, approved, rejected, executed
    
    # Review tracking
    reviewed_by = Column(String, nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
