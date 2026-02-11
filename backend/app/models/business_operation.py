import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import Column, String, DateTime, ForeignKey, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.core.database import Base


class BusinessOperationDomain(str, Enum):
    FINANCE_ACCOUNTING = "finance_accounting"
    ENGINEERING_OPS = "engineering_ops"


class BusinessOperationType(str, Enum):
    MONTH_END_CLOSE = "month_end_close"
    REPORTING = "reporting"
    FORECASTING = "forecasting"
    BOARD_UPDATES = "board_updates"


class BusinessOperationThreadType(str, Enum):
    TASK_THREAD = "task_thread"
    MONTH_WORKSPACE = "month_workspace"


class BusinessOperation(Base):
    """Canonical business operation context used to isolate domain workflows."""

    __tablename__ = "business_operations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    task_id = Column(UUID(as_uuid=True), ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True, index=True)

    domain = Column(String(64), nullable=False, default=BusinessOperationDomain.FINANCE_ACCOUNTING.value)
    operation_type = Column(String(64), nullable=False, default=BusinessOperationType.MONTH_END_CLOSE.value)
    thread_type = Column(String(64), nullable=False, default=BusinessOperationThreadType.TASK_THREAD.value)

    month_key = Column(String(7), nullable=False, index=True)  # YYYY-MM
    mode_context = Column(String(32), nullable=False, default="swipe")

    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    agent_chats = relationship("AgentChat", back_populates="business_operation")

    __table_args__ = (
        Index("ix_business_operations_scope", "business_profile_id", "month_key", "operation_type"),
    )
