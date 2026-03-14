from sqlalchemy import Column, String, Float, DateTime, ForeignKey, JSON, Enum as SQLEnum, Integer, Text, Boolean, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from app.core.database import Base
import uuid
from datetime import datetime
import enum

class TaskStatus(str, enum.Enum):
    PENDING = "pending"
    LEASED = "leased"  # Worker has acquired lease and is executing
    COMPLETED = "completed"  # Task completed successfully
    APPROVED = "approved"
    REJECTED = "rejected"
    NEEDS_CONTEXT = "needs_context"
    FAILED = "failed"  # Terminal failure state
    BOOKKEEPING = "bookkeeping"  # Being processed by bookkeeper worker
    BOOKED = "booked"  # Bookkeeping completed successfully (terminal state)


class SourceStatus(str, enum.Enum):
    """Status of the integration source that created this task"""
    ACTIVE = "active"
    DISCONNECTED = "disconnected"
    EXPIRED = "expired"


class TaskType(str, enum.Enum):
    INVOICE = "invoice"
    EXPENSE = "expense"
    RECONCILIATION = "reconciliation"
    BANK_TRANSACTION = "bank_transaction"
    BOOKKEEPING = "bookkeeping"  # Xero automation tasks
    TAX_REVIEW = "tax_review"

class BusinessProfile(Base):
    __tablename__ = "business_profiles"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String, nullable=False)
    industry = Column(String)
    metadata_ = Column("metadata", JSON, default={})
    vendor_patterns = Column(JSON, default={})
    approval_workflows = Column(JSON, default={})
    entity_mappings = Column(JSON, default={})
    context_patterns = Column(JSON, default={})

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    version = Column(Float, default=1.0)

    tasks = relationship("Task", back_populates="business_profile")
    members = relationship("app.models.user.ProfileMember", back_populates="profile")
    integration_connections = relationship("app.models.integration.IntegrationConnection", back_populates="business_profile", cascade="all, delete-orphan")

class Task(Base):
    __tablename__ = "tasks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_type = Column(String, nullable=False)  # Using String for flexibility, validated by Pydantic
    summary = Column(String)
    status = Column(String, default=TaskStatus.PENDING.value)
    confidence_score = Column(Float)

    # External References
    browser_session_id = Column(UUID(as_uuid=True), nullable=True)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=True)

    # Source Tracking (for integration-created tasks)
    source_connection_id = Column(UUID(as_uuid=True), ForeignKey("integration_connections.id"), nullable=True)
    source_status = Column(String, default=SourceStatus.ACTIVE.value)

    # Execution mode (determines how task is executed)
    execution_mode = Column(String, default="api")  # api | browser

    # Data
    extracted_data = Column(JSON, default={})

    # Leasing fields for worker-based execution
    lease_id = Column(UUID(as_uuid=True), nullable=True)
    leased_by = Column(String, nullable=True)  # worker_id (extension install ID)
    leased_at = Column(DateTime, nullable=True)
    lease_expires_at = Column(DateTime, nullable=True)
    attempt_count = Column(Integer, default=0)
    last_attempt_at = Column(DateTime, nullable=True)
    max_attempts = Column(Integer, default=3)

    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow)
    verified_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)  # Terminal completion timestamp (booked/failed/etc.)
    verified_by = Column(UUID(as_uuid=True), nullable=True)  # User ID from Auth
    deleted_at = Column(DateTime, nullable=True)  # Soft delete timestamp

    # Error tracking (worker failures)
    last_error = Column(Text, nullable=True)
    last_error_trace = Column(Text, nullable=True)
    last_error_at = Column(DateTime, nullable=True)
    last_error_run_id = Column(String, nullable=True)
    last_error_step = Column(String, nullable=True)

    # Task lineage - for linking reconciliation tasks to source bank_transactions
    source_task_id = Column(UUID(as_uuid=True), ForeignKey("tasks.id"), nullable=True)
    origin_kind = Column(String, nullable=True)
    origin_id = Column(UUID(as_uuid=True), nullable=True)

    # Tags for task classification (e.g., "needs_context", "high_value", "auto_matched")
    tags = Column(JSONB, default=[])

    # Session recording for audit/replay
    session_recording_url = Column(String, nullable=True)  # Supabase storage URL
    session_recording_duration = Column(Float, nullable=True)  # Duration in seconds
    audit_mode_preference = Column(String, nullable=True)  # timeline | retro_video snapshot at task creation

    # Lightpanda/Chrome executor: Screenshots and timeline (no video)
    screenshot_urls = Column(JSONB, default=list)  # Array of Supabase screenshot URLs
    execution_timeline = Column(JSONB, nullable=True)  # JSON timeline of execution steps
    executor_type = Column(String, default="browser_use", nullable=True)  # lightpanda, chrome_headless, browser_use

    # Relationships
    business_profile = relationship("BusinessProfile", back_populates="tasks")
    source_connection = relationship("IntegrationConnection", back_populates="tasks")
    context_requests = relationship("ContextRequest", back_populates="task", cascade="all, delete-orphan")
    browser_context_requests = relationship("BrowserContextRequest", back_populates="task", cascade="all, delete-orphan")

    # Self-referential relationship for task lineage
    source_task = relationship("Task", remote_side=[id], foreign_keys=[source_task_id])


class StepDefinition(Base):
    """
    Step definitions for executor flows.

    Database-driven step definitions allow updating automation flows
    without code changes. Used by StepExecutor for Lightpanda/Chrome.
    """
    __tablename__ = "step_definitions"

    id = Column(Integer, primary_key=True)
    flow_name = Column(String, nullable=False, index=True)
    step_number = Column(Integer, nullable=False)
    action = Column(String, nullable=False)  # navigate, click, fill, wait_for_selector, etc.
    selector = Column(Text, nullable=True)  # CSS selector for target element
    value = Column(Text, nullable=True)  # Value to fill or URL to navigate
    milestone = Column(Boolean, default=False, nullable=False)  # Capture screenshot after this step
    timeout = Column(Integer, default=10000, nullable=False)  # Timeout in milliseconds
    retry_count = Column(Integer, default=0, nullable=False)  # Number of retries on failure
    condition = Column(Text, nullable=True)  # Conditional logic (e.g., "skip if already logged in")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint('flow_name', 'step_number', name='uq_step_definition_flow_step'),
    )
