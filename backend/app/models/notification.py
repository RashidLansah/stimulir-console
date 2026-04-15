"""
Notification models for human review and context flows.

Notifications are created when:
- A task needs human review (graduated to reconciliation)
- Context is requested (by user or agent)
- Context is provided (by team member or extension)
- Task status changes (approved, rejected, needs_context)
"""
import uuid
from datetime import datetime
from sqlalchemy import Column, String, DateTime, ForeignKey, Boolean, Text
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from app.core.database import Base
import enum


class NotificationType(str, enum.Enum):
    """Types of notifications"""
    # Human review notifications
    TASK_NEEDS_REVIEW = "task_needs_review"  # Task ready for human review
    TASK_HIGH_VALUE = "task_high_value"  # High-value transaction needs attention

    # Context flow notifications
    CONTEXT_REQUESTED = "context_requested"  # Context was requested (by user or agent)
    CONTEXT_PROVIDED = "context_provided"  # Context was provided
    AGENT_NEEDS_INPUT = "agent_needs_input"  # Agent is waiting for user input

    # Task status notifications
    TASK_APPROVED = "task_approved"  # Task was approved
    TASK_REJECTED = "task_rejected"  # Task was rejected

    # Research notifications
    RESEARCH_COMPLETED = "research_completed"  # Research worker finished
    RESEARCH_FAILED = "research_failed"  # Research worker failed

    # Signup/onboarding notifications
    USER_SIGNUP_APPROVAL_REQUESTED = "user_signup_approval_requested"
    ADMIN_SIGNUP_REVIEW_REMINDER = "admin_signup_review_reminder"
    USER_SIGNUP_DETAILS_REMINDER = "user_signup_details_reminder"
    USER_SIGNUP_APPROVED = "user_signup_approved"
    USER_SIGNUP_REJECTED = "user_signup_rejected"

    # Adaptive compute / peer admission notifications
    PEER_ADMISSION_REQUESTED = "peer_admission_requested"

    # System notifications
    INTEGRATION_CONNECTED = "integration_connected"
    INTEGRATION_DISCONNECTED = "integration_disconnected"
    INTEGRATION_CONSENT_EXPIRING = "integration_consent_expiring"
    INTEGRATION_CONSENT_EXPIRED = "integration_consent_expired"


class NotificationPriority(str, enum.Enum):
    """Priority levels for notifications"""
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


class Notification(Base):
    """
    User notifications for human review and context flows.
    """
    __tablename__ = "notifications"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=True)

    # Notification content
    type = Column(String, nullable=False)
    title = Column(String, nullable=False)
    message = Column(Text, nullable=True)
    priority = Column(String, default=NotificationPriority.NORMAL.value)

    # Related entities
    task_id = Column(UUID(as_uuid=True), ForeignKey("tasks.id"), nullable=True)
    context_request_id = Column(UUID(as_uuid=True), ForeignKey("context_requests.id"), nullable=True)

    # Additional data (action URLs, metadata, etc.)
    data = Column(JSONB, default={})

    # Read/interaction status
    is_read = Column(Boolean, default=False)
    read_at = Column(DateTime, nullable=True)

    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=True)  # Optional expiration

    # Relationships
    user = relationship("User")
    business_profile = relationship("BusinessProfile")
    task = relationship("Task")
