from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.core.database import Base


class HeartbeatRunStatus(str, enum.Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class HeartbeatCheckStatus(str, enum.Enum):
    OK = "ok"
    WARN = "warn"
    ACTION_NEEDED = "action_needed"
    FAILED = "failed"


class HeartbeatSeverity(str, enum.Enum):
    INFO = "info"
    WARN = "warn"
    CRITICAL = "critical"


class AutonomyIntentStatus(str, enum.Enum):
    OPEN = "open"
    ACCEPTED = "accepted"
    DISMISSED = "dismissed"
    EXECUTED = "executed"
    FAILED = "failed"


class AutonomyActionStatus(str, enum.Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class HeartbeatRun(Base):
    __tablename__ = "heartbeat_runs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    ops_domain = Column(String(32), nullable=False, default="finance", index=True)
    run_reason = Column(String(32), nullable=False, default="interval")
    status = Column(String(32), nullable=False, default=HeartbeatRunStatus.RUNNING.value, index=True)
    summary = Column(Text, nullable=True)
    started_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)
    duration_ms = Column(Integer, nullable=True)


class HeartbeatCheck(Base):
    __tablename__ = "heartbeat_checks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    heartbeat_run_id = Column(UUID(as_uuid=True), ForeignKey("heartbeat_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    check_type = Column(String(64), nullable=False, index=True)
    status = Column(String(32), nullable=False, default=HeartbeatCheckStatus.OK.value, index=True)
    severity = Column(String(32), nullable=False, default=HeartbeatSeverity.INFO.value)
    entity_kind = Column(String(64), nullable=True)
    entity_id = Column(String(255), nullable=True)
    detail = Column(Text, nullable=False, default="")
    recommended_action = Column(String(255), nullable=True)
    payload = Column(JSONB, nullable=False, default=dict)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)


class AutonomyIntent(Base):
    __tablename__ = "autonomy_intents"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    source_check_id = Column(UUID(as_uuid=True), ForeignKey("heartbeat_checks.id", ondelete="SET NULL"), nullable=True, index=True)
    intent_type = Column(String(64), nullable=False, index=True)
    status = Column(String(32), nullable=False, default=AutonomyIntentStatus.OPEN.value, index=True)
    summary = Column(Text, nullable=False, default="")
    payload = Column(JSONB, nullable=False, default=dict)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    resolved_at = Column(DateTime, nullable=True)


class AutonomyAction(Base):
    __tablename__ = "autonomy_actions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    intent_id = Column(UUID(as_uuid=True), ForeignKey("autonomy_intents.id", ondelete="CASCADE"), nullable=False, index=True)
    action_type = Column(String(64), nullable=False)
    status = Column(String(32), nullable=False, default=AutonomyActionStatus.QUEUED.value, index=True)
    result = Column(JSONB, nullable=True)
    error_message = Column(Text, nullable=True)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
