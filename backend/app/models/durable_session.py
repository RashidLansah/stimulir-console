import uuid
from datetime import datetime

from sqlalchemy import Column, String, DateTime, ForeignKey, BigInteger
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship

from app.core.database import Base


class DurableSessionFork(Base):
    """
    Durable session fork (attempt / branch) for a task session.

    Session model (B):
    - One durable session per root task (e.g. bank_transaction task)
    - Multiple forks per session for retries / alternative approaches
    """

    __tablename__ = "durable_session_forks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # Root session identifier (we use root task_id in stimulir-console)
    session_id = Column(UUID(as_uuid=True), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True)

    # Fork graph
    parent_fork_id = Column(UUID(as_uuid=True), ForeignKey("durable_session_forks.id", ondelete="SET NULL"), nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    created_by = Column(String, nullable=True)  # worker_id / user id / agent name
    reason = Column(String, nullable=True)

    # Freeform metadata (attempt_count, mode, etc)
    # NOTE: `metadata` is reserved by SQLAlchemy Declarative API, so we use `metadata_`
    metadata_ = Column("metadata", JSONB, default=dict)

    # Monotonic event sequence per fork (used for ordering + resumability)
    last_seq = Column(BigInteger, default=0, nullable=False)

    # Relationships
    parent = relationship("DurableSessionFork", remote_side=[id], foreign_keys=[parent_fork_id])
    events = relationship("DurableSessionEvent", back_populates="fork", cascade="all, delete-orphan")


class DurableSessionEvent(Base):
    """Append-only durable session events."""

    __tablename__ = "durable_session_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    session_id = Column(UUID(as_uuid=True), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    fork_id = Column(UUID(as_uuid=True), ForeignKey("durable_session_forks.id", ondelete="CASCADE"), nullable=False, index=True)

    # Total ordering within a fork
    seq = Column(BigInteger, nullable=False)

    event_type = Column(String, nullable=False, index=True)

    actor_type = Column(String, nullable=True)  # system | user | agent | worker
    actor_id = Column(String, nullable=True)

    # Optional idempotency keys for dedupe across retries
    idempotency_key = Column(String, nullable=True)
    txid = Column(String, nullable=True)

    payload = Column(JSONB, default=dict)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)

    fork = relationship("DurableSessionFork", back_populates="events")

