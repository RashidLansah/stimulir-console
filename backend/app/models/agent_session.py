"""
Agent Session Models

Durable session management for Auto mode with:
- Container orchestration (browser workers, code sandboxes)
- Action history logging
- Session context persistence
"""
from sqlalchemy import Column, String, Float, DateTime, ForeignKey, Integer, Boolean, Text, Enum
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from app.core.database import Base
import uuid
from datetime import datetime
import enum


class ContainerType(str, enum.Enum):
    """Types of agent worker containers."""
    BROWSER = "browser"
    CODE = "code"


class ContainerStatus(str, enum.Enum):
    """Status of an agent worker container."""
    PENDING = "pending"      # Requested but not yet created
    STARTING = "starting"    # Container is starting up
    READY = "ready"          # Ready to accept tasks
    BUSY = "busy"            # Currently executing a task
    STOPPED = "stopped"      # Gracefully stopped
    ERROR = "error"          # Container failed


class IntentType(str, enum.Enum):
    """Types of user intents detected by LLM router."""
    QUESTION = "question"           # Information/analysis request
    BROWSER_ACTION = "browser_action"  # Web automation task
    CODE_ACTION = "code_action"        # Code generation/execution
    DATA_ACTION = "data_action"        # Database modification


class ActionLogStatus(str, enum.Enum):
    """Status of an action in the log."""
    PROPOSED = "proposed"      # Action proposed, awaiting approval
    APPROVED = "approved"      # User approved, pending execution
    EXECUTING = "executing"    # Currently being executed
    COMPLETED = "completed"    # Successfully completed
    FAILED = "failed"          # Execution failed
    CANCELLED = "cancelled"    # User cancelled
    AUTO_APPROVED = "auto_approved"  # Auto-approved (auto-execute mode)


class AgentWorkerContainer(Base):
    """
    Tracks Docker containers spawned for agent tasks.
    
    Each Auto mode session can have:
    - One browser container for web automation
    - One code container for script execution
    
    Containers are pooled and reused within a session.
    """
    __tablename__ = "agent_worker_containers"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Container identification
    container_type = Column(String, nullable=False)  # ContainerType enum value
    docker_container_id = Column(String, nullable=True)  # Actual Docker container ID
    container_name = Column(String, nullable=True)  # Human-readable name
    
    # Session linkage
    agent_session_id = Column(UUID(as_uuid=True), ForeignKey("agent_sessions.id", ondelete="CASCADE"), nullable=False)
    
    # Status tracking
    status = Column(String, default=ContainerStatus.PENDING.value)
    status_message = Column(Text, nullable=True)
    
    # Resource tracking
    host = Column(String, nullable=True)  # Host where container runs
    port = Column(Integer, nullable=True)  # Exposed port
    internal_url = Column(String, nullable=True)  # Internal network URL
    
    # Health tracking
    last_heartbeat = Column(DateTime, nullable=True)
    health_check_failures = Column(Integer, default=0)
    
    # Execution stats
    tasks_executed = Column(Integer, default=0)
    total_execution_time_ms = Column(Integer, default=0)
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    started_at = Column(DateTime, nullable=True)
    stopped_at = Column(DateTime, nullable=True)
    
    # Relationship
    agent_session = relationship("AgentSession", back_populates="containers")


class AgentSession(Base):
    """
    Durable session for Auto mode conversations.
    
    Maintains:
    - Container references (browser, code)
    - Action history for context
    - Auto-execute preference
    - Accumulated context snapshot
    """
    __tablename__ = "agent_sessions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Link to chat session
    chat_session_id = Column(String, nullable=False, index=True)  # Local or server session ID
    user_id = Column(String, nullable=True)  # User who owns this session
    
    # Mode configuration
    mode = Column(String, default="auto")  # auto, browser, code
    auto_execute = Column(Boolean, default=False)  # Auto-execute toggle state
    auto_execute_delay_ms = Column(Integer, default=3000)  # Countdown before auto-execute
    
    # Context accumulation (for session awareness)
    context_snapshot = Column(JSONB, default={})
    # Stores:
    # {
    #   "attached_leads": [...],
    #   "attached_signals": [...],
    #   "mentioned_entities": [...],
    #   "code_variables": {...},  # For code session awareness
    #   "browser_state": {...},   # Current page, logged in sites, etc.
    # }
    
    # Session state
    status = Column(String, default="active")  # active, paused, completed, error
    
    # Stats
    total_actions = Column(Integer, default=0)
    successful_actions = Column(Integer, default=0)
    failed_actions = Column(Integer, default=0)
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    last_activity_at = Column(DateTime, default=datetime.utcnow)
    
    # Relationships
    containers = relationship("AgentWorkerContainer", back_populates="agent_session", cascade="all, delete-orphan")
    action_logs = relationship("AgentActionLog", back_populates="agent_session", cascade="all, delete-orphan")


class AgentActionLog(Base):
    """
    Detailed log of every action in an agent session.
    
    Enables:
    - Session replay and debugging
    - Context building for LLM
    - Audit trail
    - Learning from past actions
    """
    __tablename__ = "agent_action_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Session linkage
    agent_session_id = Column(UUID(as_uuid=True), ForeignKey("agent_sessions.id", ondelete="CASCADE"), nullable=False)
    
    # Intent classification (from LLM router)
    intent_type = Column(String, nullable=False)  # IntentType enum value
    intent_confidence = Column(Float, default=0.0)
    intent_reasoning = Column(Text, nullable=True)
    
    # Original user request
    user_message = Column(Text, nullable=False)
    attachments = Column(JSONB, default=[])  # Attached leads, signals, etc.
    
    # Action details
    action_type = Column(String, nullable=True)  # Specific action (send_email, run_code, etc.)
    action_title = Column(String, nullable=True)  # Human-readable title
    action_description = Column(Text, nullable=True)
    action_payload = Column(JSONB, default={})  # Parameters for execution
    
    # Target entity (if applicable)
    target_type = Column(String, nullable=True)  # lead, signal, url, etc.
    target_id = Column(String, nullable=True)
    target_name = Column(String, nullable=True)
    
    # Execution tracking
    status = Column(String, default=ActionLogStatus.PROPOSED.value)
    auto_executed = Column(Boolean, default=False)  # Was this auto-executed?
    
    # Container that executed this action
    container_id = Column(UUID(as_uuid=True), ForeignKey("agent_worker_containers.id", ondelete="SET NULL"), nullable=True)
    
    # Results
    result = Column(JSONB, default={})
    result_summary = Column(Text, nullable=True)  # Human-readable result
    error_message = Column(Text, nullable=True)
    
    # For code actions - preserve output
    code_output = Column(Text, nullable=True)
    code_variables = Column(JSONB, default={})  # Variables created/modified
    
    # For browser actions - preserve screenshots
    screenshots = Column(JSONB, default=[])  # List of screenshot URLs/base64
    
    # Timing
    proposed_at = Column(DateTime, default=datetime.utcnow)
    approved_at = Column(DateTime, nullable=True)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    execution_time_ms = Column(Integer, nullable=True)
    
    # Relationship
    agent_session = relationship("AgentSession", back_populates="action_logs")


class AgentIntentCache(Base):
    """
    Cache of intent classifications to reduce LLM calls.
    
    Uses message fingerprinting to cache similar requests.
    """
    __tablename__ = "agent_intent_cache"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Fingerprint of the message (hash of normalized content + attachment types)
    message_fingerprint = Column(String, nullable=False, index=True, unique=True)
    
    # Cached classification
    intent_type = Column(String, nullable=False)
    action_type = Column(String, nullable=True)
    confidence = Column(Float, default=0.0)
    
    # Usage tracking
    hit_count = Column(Integer, default=0)
    last_hit_at = Column(DateTime, nullable=True)
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=True)  # Cache expiration
