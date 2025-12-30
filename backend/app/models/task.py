from sqlalchemy import Column, String, Float, DateTime, ForeignKey, JSON, Enum as SQLEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from app.core.database import Base
import uuid
from datetime import datetime
import enum

class TaskStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    NEEDS_CONTEXT = "needs_context"

class TaskType(str, enum.Enum):
    INVOICE = "invoice"
    EXPENSE = "expense"
    RECONCILIATION = "reconciliation"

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
    nango_connections = relationship("app.models.integration.NangoConnection", back_populates="business_profile", cascade="all, delete-orphan")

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
    
    # Data
    extracted_data = Column(JSON, default={})
    
    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow)
    verified_at = Column(DateTime, nullable=True)
    verified_by = Column(UUID(as_uuid=True), nullable=True)  # User ID from Auth
    
    # Relationships
    business_profile = relationship("BusinessProfile", back_populates="tasks")
    context_requests = relationship("app.models.context.ContextRequest", back_populates="task", cascade="all, delete-orphan")
