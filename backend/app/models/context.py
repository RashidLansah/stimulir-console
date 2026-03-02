"""
Context Request and Response models for manual context provision workflow.

Flow:
1. User marks task as "needs_context" and specifies what's missing
2. Context request is created and optionally sent to team/browser extension
3. Team member or browser extension provides the context
4. Context response is attached to the task
5. Task can be approved/rejected with full context
"""
import uuid
from datetime import datetime
from sqlalchemy import Column, String, DateTime, ForeignKey, Text, JSON, Boolean
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from app.core.database import Base
import enum


class ContextType(str, enum.Enum):
    """Types of context that can be requested or provided"""
    EMAIL = "email"           # Email correspondence
    CALENDAR = "calendar"     # Calendar events
    DOCUMENT = "document"     # Documents, receipts, invoices
    SCREENSHOT = "screenshot" # Screenshots from browser
    NOTE = "note"            # Manual text notes
    LINK = "link"            # URLs/links to resources
    FILE = "file"            # Uploaded files
    BROWSER_SESSION = "browser_session"  # Reference to browser session
    AGENT_INPUT = "agent_input"  # Structured input requested by agent (for Agent GUI Protocol)


class ContextRequestStatus(str, enum.Enum):
    """Status of a context request"""
    PENDING = "pending"       # Awaiting response
    FULFILLED = "fulfilled"   # Context has been provided
    CANCELLED = "cancelled"   # Request was cancelled
    EXPIRED = "expired"       # Request timed out without response


class ContextRequest(Base):
    """
    A request for additional context on a task.
    Created when user marks a task as 'needs_context'.
    """
    __tablename__ = "context_requests"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_id = Column(UUID(as_uuid=True), ForeignKey("tasks.id"), nullable=True)
    requested_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    chat_session_id = Column(String, nullable=True)
    workspace_domain = Column(String, nullable=True)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=True)
    sandbox_session_id = Column(String, nullable=True)

    # What context is being requested
    request_type = Column(String, default=ContextType.NOTE.value)  # Type of context needed
    message = Column(Text, nullable=False)  # Description of what's needed

    # Optional: specific data being requested
    # e.g., "vendor_email", "receipt_image", "calendar_event"
    requested_fields = Column(JSON, default=[])

    status = Column(String, default=ContextRequestStatus.PENDING.value)

    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    fulfilled_at = Column(DateTime, nullable=True)
    expires_at = Column(DateTime, nullable=True)  # Auto-timeout for pending requests

    # Agent GUI Protocol: for dynamic form rendering when agent needs user input
    # JSON Schema defining form fields (string, enum/select, boolean, password, etc.)
    input_schema = Column(JSONB, nullable=True)

    # Whether this request was created by an agent (vs manually by user)
    requested_by_agent = Column(Boolean, default=False)

    # Context explaining why the agent needs this input
    # e.g., {"reason": "Gmail session expired", "step": "invoice_search", "attempts": 2}
    agent_context = Column(JSONB, nullable=True)

    # Agent GUI Protocol: store user responses for resume
    input_response = Column(JSONB, nullable=True)
    input_response_at = Column(DateTime, nullable=True)
    browser_context_request_id = Column(UUID(as_uuid=True), nullable=True)

    # Relationships
    task = relationship("Task", back_populates="context_requests")
    responses = relationship("ContextResponse", back_populates="request", cascade="all, delete-orphan")


class ContextResponse(Base):
    """
    A response providing context for a request.
    Can be provided by team member, browser extension, or external integration.
    """
    __tablename__ = "context_responses"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    request_id = Column(UUID(as_uuid=True), ForeignKey("context_requests.id"), nullable=False)
    provided_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)

    # The context being provided
    context_type = Column(String, default=ContextType.NOTE.value)
    title = Column(String, nullable=False)  # Display title
    content = Column(Text, nullable=True)   # Text content or description
    url = Column(String, nullable=True)     # URL if applicable

    # For file/image attachments
    file_url = Column(String, nullable=True)
    file_name = Column(String, nullable=True)
    file_type = Column(String, nullable=True)

    # Metadata from source (e.g., email headers, calendar details)
    metadata_ = Column("metadata", JSON, default={})

    # Source of the context
    source = Column(String, default="manual")  # manual, browser_extension, email, calendar, etc.
    source_id = Column(String, nullable=True)  # External ID if from integration

    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)

    # Relationships
    request = relationship("ContextRequest", back_populates="responses")
