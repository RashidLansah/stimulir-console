"""
Agent Trace Models - Comprehensive tracing for agent executions.

Tracks:
- Agent chat sessions (AgentChat)
- Individual messages (AgentMessage)
- Tool calls with timing (AgentToolCall)
- Debug/event logs (AgentDebugLog)
"""
import uuid
from datetime import datetime
from typing import Dict, Any
from enum import Enum

from sqlalchemy import (
    Column, String, Text, Integer, DateTime,
    ForeignKey, JSON, Enum as SQLEnum
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.core.database import Base


class MessageRole(str, Enum):
    """Message roles in agent conversation."""
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"
    TOOL = "tool"


class ToolCallStatus(str, Enum):
    """Status of a tool call execution."""
    PENDING = "pending"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"


class DebugSeverity(str, Enum):
    """Severity levels for debug logs."""
    INFO = "info"
    WARN = "warn"
    ERROR = "error"


class AgentChat(Base):
    """
    Agent chat session - tracks a complete agent execution.

    Each task execution creates one AgentChat with multiple messages.
    """
    __tablename__ = "agent_chats"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # Context
    task_id = Column(UUID(as_uuid=True), ForeignKey("tasks.id"), nullable=True, index=True)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=True, index=True)
    business_operation_id = Column(UUID(as_uuid=True), ForeignKey("business_operations.id", ondelete="SET NULL"), nullable=True, index=True)

    # Model info
    model_name = Column(String(255), nullable=True)  # e.g., "gpt-4o", "kimi-k2-thinking"
    model_provider = Column(String(100), nullable=True)  # e.g., "openai", "hybrie"

    # Chat metadata
    title = Column(String(500), nullable=True)  # Auto-generated summary
    context_type = Column(String(100), nullable=True)  # e.g., "browser_research", "api_research"

    # Execution info
    prompt_key = Column(String(255), nullable=True)  # Which prompt was used
    prompt_version = Column(Integer, nullable=True)

    # Status
    status = Column(String(50), default="running")  # running, completed, failed
    error_message = Column(Text, nullable=True)

    # Timing
    started_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    completed_at = Column(DateTime, nullable=True)
    duration_ms = Column(Integer, nullable=True)

    # Token usage (if available)
    input_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    total_tokens = Column(Integer, nullable=True)

    # Communication adapter session linkage
    communication_session_key = Column(String(512), nullable=True, index=True)
    communication_provider = Column(String(32), nullable=True)  # slack, whatsapp, telegram
    active_branch_id = Column(UUID(as_uuid=True), ForeignKey("agent_chat_branches.id", ondelete="SET NULL"), nullable=True, index=True)

    # Audit
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    messages = relationship("AgentMessage", back_populates="chat", cascade="all, delete-orphan")
    branches = relationship(
        "AgentChatBranch",
        back_populates="chat",
        cascade="all, delete-orphan",
        foreign_keys="AgentChatBranch.chat_id",
    )
    active_branch = relationship("AgentChatBranch", foreign_keys=[active_branch_id], post_update=True)
    debug_logs = relationship("AgentDebugLog", back_populates="chat", cascade="all, delete-orphan")
    business_operation = relationship("BusinessOperation", back_populates="agent_chats")

    def __repr__(self):
        return f"<AgentChat id={self.id} task={self.task_id} status={self.status}>"

    def complete(self, success: bool = True, error: str = None):
        """Mark chat as completed."""
        self.completed_at = datetime.utcnow()
        self.status = "completed" if success else "failed"
        self.error_message = error
        if self.started_at:
            self.duration_ms = int((self.completed_at - self.started_at).total_seconds() * 1000)


class AgentChatBranch(Base):
    """
    Immutable transcript branch for edited/regenerated chat turns.

    Branches select a materialized path through AgentMessage.parent_message_id.
    Old messages remain immutable; edits and regenerations create siblings.
    """
    __tablename__ = "agent_chat_branches"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    chat_id = Column(UUID(as_uuid=True), ForeignKey("agent_chats.id", ondelete="CASCADE"), nullable=False, index=True)
    parent_branch_id = Column(UUID(as_uuid=True), ForeignKey("agent_chat_branches.id", ondelete="SET NULL"), nullable=True, index=True)
    forked_from_message_id = Column(UUID(as_uuid=True), ForeignKey("agent_messages.id", ondelete="SET NULL"), nullable=True, index=True)
    active_leaf_message_id = Column(UUID(as_uuid=True), ForeignKey("agent_messages.id", ondelete="SET NULL"), nullable=True, index=True)
    title = Column(String(500), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    chat = relationship("AgentChat", back_populates="branches", foreign_keys=[chat_id])
    parent_branch = relationship("AgentChatBranch", remote_side=[id])
    forked_from_message = relationship("AgentMessage", foreign_keys=[forked_from_message_id])
    active_leaf_message = relationship("AgentMessage", foreign_keys=[active_leaf_message_id], post_update=True)

    def __repr__(self):
        return f"<AgentChatBranch id={self.id} chat={self.chat_id}>"


class AgentMessage(Base):
    """
    Individual message in an agent conversation.
    """
    __tablename__ = "agent_messages"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # Parent chat
    chat_id = Column(UUID(as_uuid=True), ForeignKey("agent_chats.id"), nullable=False, index=True)
    chat = relationship("AgentChat", back_populates="messages")
    branch_id = Column(UUID(as_uuid=True), ForeignKey("agent_chat_branches.id", ondelete="SET NULL"), nullable=True, index=True)
    parent_message_id = Column(UUID(as_uuid=True), ForeignKey("agent_messages.id", ondelete="SET NULL"), nullable=True, index=True)
    source_message_id = Column(UUID(as_uuid=True), ForeignKey("agent_messages.id", ondelete="SET NULL"), nullable=True, index=True)

    # Message content
    role = Column(
        SQLEnum(
            MessageRole,
            values_callable=lambda obj: [e.value for e in obj]
        ),
        nullable=False
    )
    content = Column(Text, nullable=True)  # May be empty for tool calls

    # Structured response (if JSON output requested)
    json_response = Column(JSON, nullable=True)

    # Tool linking (for tool responses)
    tool_call_id = Column(String(255), nullable=True)  # OpenAI tool_call_id

    # Sequence
    sequence_number = Column(Integer, nullable=False, default=0)
    version_index = Column(Integer, nullable=True)
    turn_index = Column(Integer, nullable=True)

    # Timing
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    tool_calls = relationship("AgentToolCall", back_populates="message", cascade="all, delete-orphan")
    branch = relationship("AgentChatBranch", foreign_keys=[branch_id])
    parent_message = relationship("AgentMessage", remote_side=[id], foreign_keys=[parent_message_id])
    source_message = relationship("AgentMessage", remote_side=[id], foreign_keys=[source_message_id])

    def __repr__(self):
        return f"<AgentMessage role={self.role} seq={self.sequence_number}>"


class AgentToolCall(Base):
    """
    Tool invocation by the agent.

    Tracks tool name, arguments, result, timing, and status.
    """
    __tablename__ = "agent_tool_calls"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # Parent message (the assistant message that triggered the call)
    message_id = Column(UUID(as_uuid=True), ForeignKey("agent_messages.id"), nullable=False, index=True)
    message = relationship("AgentMessage", back_populates="tool_calls")

    # Tool identification
    tool_call_id = Column(String(255), nullable=True)  # OpenAI tool_call_id for API correlation
    name = Column(String(255), nullable=False)  # Tool name

    # Input/Output
    arguments = Column(JSON, nullable=True)  # Tool input parameters
    input_data = Column(JSON, nullable=True)  # Pre-processed input (if different)
    output_data = Column(JSON, nullable=True)  # Tool execution result

    # Status
    status = Column(
        SQLEnum(
            ToolCallStatus,
            values_callable=lambda obj: [e.value for e in obj]
        ),
        default=ToolCallStatus.PENDING
    )
    error_message = Column(Text, nullable=True)

    # Timing
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    duration_ms = Column(Integer, nullable=True)

    # Audit
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    def __repr__(self):
        return f"<AgentToolCall name={self.name} status={self.status}>"

    def start(self):
        """Mark tool call as started."""
        self.status = ToolCallStatus.EXECUTING
        self.started_at = datetime.utcnow()

    def complete(self, output: Any = None, error: str = None):
        """Mark tool call as completed."""
        self.completed_at = datetime.utcnow()
        if error:
            self.status = ToolCallStatus.FAILED
            self.error_message = error
        else:
            self.status = ToolCallStatus.COMPLETED
            self.output_data = output
        if self.started_at:
            self.duration_ms = int((self.completed_at - self.started_at).total_seconds() * 1000)


class AgentDebugLog(Base):
    """
    Fine-grained debug/event log for agent executions.

    Captures detailed events during agent processing.
    """
    __tablename__ = "agent_debug_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # Parent chat
    chat_id = Column(UUID(as_uuid=True), ForeignKey("agent_chats.id"), nullable=False, index=True)
    chat = relationship("AgentChat", back_populates="debug_logs")

    # Optional message reference
    message_id = Column(UUID(as_uuid=True), ForeignKey("agent_messages.id"), nullable=True)

    # Event info
    event_type = Column(String(100), nullable=False)  # See EVENT_TYPES below
    severity = Column(
        SQLEnum(
            DebugSeverity,
            values_callable=lambda obj: [e.value for e in obj]
        ),
        default=DebugSeverity.INFO
    )

    # Content
    message = Column(Text, nullable=True)  # Human-readable description
    data = Column(JSON, nullable=True)  # Event-specific structured data

    # Timing
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    def __repr__(self):
        return f"<AgentDebugLog type={self.event_type} severity={self.severity}>"

    # Event type constants - Core
    EVENT_TOOL_CALL = "TOOL_CALL"
    EVENT_TOOL_RESULT = "TOOL_RESULT"
    EVENT_ERROR = "ERROR"
    EVENT_WARNING = "WARNING"
    EVENT_INFO = "INFO"
    EVENT_STREAM_START = "STREAM_START"
    EVENT_STREAM_END = "STREAM_END"
    EVENT_SYSTEM_PROMPT = "SYSTEM_PROMPT"
    EVENT_VALIDATION = "VALIDATION"
    EVENT_ROUTING = "ROUTING"
    EVENT_CONTEXT_LOADED = "CONTEXT_LOADED"
    EVENT_RECORDING_START = "RECORDING_START"
    EVENT_RECORDING_END = "RECORDING_END"

    # Event type constants - Worker Pipeline
    EVENT_TASK_LEASED = "TASK_LEASED"          # Worker leased a task
    EVENT_TASK_RELEASED = "TASK_RELEASED"      # Task released back to queue
    EVENT_PROMPT_LOADED = "PROMPT_LOADED"      # Prompt loaded from database
    EVENT_PROMPT_RENDERED = "PROMPT_RENDERED"  # Prompt variables rendered
    EVENT_COOKIES_LOADED = "COOKIES_LOADED"    # Browser cookies loaded from DB
    EVENT_BROWSER_STARTED = "BROWSER_STARTED"  # Browser container started
    EVENT_BROWSER_STEP = "BROWSER_STEP"        # Browser action step
    EVENT_BROWSER_COMPLETED = "BROWSER_COMPLETED"  # Browser execution done
    EVENT_LLM_REQUEST = "LLM_REQUEST"          # LLM API call started
    EVENT_LLM_RESPONSE = "LLM_RESPONSE"        # LLM API response received
    EVENT_RESULT_PROCESSED = "RESULT_PROCESSED"  # Research result processed
    EVENT_CONFIDENCE_UPDATED = "CONFIDENCE_UPDATED"  # Task confidence changed
    EVENT_TASK_COMPLETED = "TASK_COMPLETED"    # Task finished successfully
    EVENT_TASK_FAILED = "TASK_FAILED"          # Task execution failed
    EVENT_REAUTH_NEEDED = "REAUTH_NEEDED"      # Session needs re-authentication

    @classmethod
    async def log_tool_call(
        cls,
        db,
        chat_id: uuid.UUID,
        message_id: uuid.UUID,
        tool_name: str,
        tool_call_id: str,
        arguments: Dict[str, Any]
    ):
        """Log a tool call event."""
        log = cls(
            chat_id=chat_id,
            message_id=message_id,
            event_type=cls.EVENT_TOOL_CALL,
            severity=DebugSeverity.INFO,
            message=f"Calling tool: {tool_name}",
            data={
                "tool_name": tool_name,
                "tool_call_id": tool_call_id,
                "arguments": arguments
            }
        )
        db.add(log)
        return log

    @classmethod
    async def log_tool_result(
        cls,
        db,
        chat_id: uuid.UUID,
        tool_name: str,
        tool_call_id: str,
        result: Any,
        duration_ms: int = None
    ):
        """Log a tool result event."""
        log = cls(
            chat_id=chat_id,
            event_type=cls.EVENT_TOOL_RESULT,
            severity=DebugSeverity.INFO,
            message=f"Tool result: {tool_name}",
            data={
                "tool_name": tool_name,
                "tool_call_id": tool_call_id,
                "result_preview": str(result)[:500] if result else None,
                "duration_ms": duration_ms
            }
        )
        db.add(log)
        return log

    @classmethod
    async def log_error(
        cls,
        db,
        chat_id: uuid.UUID,
        error: str,
        context: Dict[str, Any] = None
    ):
        """Log an error event."""
        log = cls(
            chat_id=chat_id,
            event_type=cls.EVENT_ERROR,
            severity=DebugSeverity.ERROR,
            message=error,
            data=context
        )
        db.add(log)
        return log

    @classmethod
    async def log_info(
        cls,
        db,
        chat_id: uuid.UUID,
        message: str,
        data: Dict[str, Any] = None
    ):
        """Log an info event."""
        log = cls(
            chat_id=chat_id,
            event_type=cls.EVENT_INFO,
            severity=DebugSeverity.INFO,
            message=message,
            data=data
        )
        db.add(log)
        return log
