from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.core.database import Base


class DailyNoteFreshness(str, enum.Enum):
    FRESH = "fresh"
    STALE = "stale"
    REBUILDING = "rebuilding"


class DailyNoteSeverity(str, enum.Enum):
    INFO = "info"
    WARN = "warn"
    ACTION_NEEDED = "action_needed"


class DailyNote(Base):
    __tablename__ = "daily_notes"
    __table_args__ = (
        UniqueConstraint("business_profile_id", "ops_domain", "note_date", name="uq_daily_note_profile_domain_date"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    ops_domain = Column(String(32), nullable=False, default="finance", index=True)
    note_date = Column(Date, nullable=False, index=True)
    title = Column(String(255), nullable=False, default="Finance daily note")
    summary = Column(Text, nullable=False, default="")
    freshness_status = Column(String(32), nullable=False, default=DailyNoteFreshness.FRESH.value)
    source_counts = Column(JSONB, nullable=False, default=dict)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class DailyNoteEntry(Base):
    __tablename__ = "daily_note_entries"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    daily_note_id = Column(UUID(as_uuid=True), ForeignKey("daily_notes.id", ondelete="CASCADE"), nullable=False, index=True)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    entry_type = Column(String(64), nullable=False, index=True)
    severity = Column(String(32), nullable=False, default=DailyNoteSeverity.INFO.value)
    title = Column(String(255), nullable=False)
    body = Column(Text, nullable=False, default="")
    source_kind = Column(String(64), nullable=True)
    source_id = Column(String(255), nullable=True)
    recommended_action = Column(String(255), nullable=True)
    payload = Column(JSONB, nullable=False, default=dict)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)


class BusinessPattern(Base):
    __tablename__ = "business_patterns"
    __table_args__ = (
        UniqueConstraint("business_profile_id", "pattern_type", "pattern_key", name="uq_business_pattern_profile_type_key"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    pattern_type = Column(String(64), nullable=False, index=True)
    pattern_key = Column(String(255), nullable=False)
    confidence = Column(Float, nullable=False, default=0.0)
    summary = Column(Text, nullable=False, default="")
    active = Column(Boolean, nullable=False, default=True)
    evidence_count = Column(Integer, nullable=False, default=0)
    last_observed_at = Column(DateTime, nullable=True)
    payload = Column(JSONB, nullable=False, default=dict)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class PatternObservation(Base):
    __tablename__ = "pattern_observations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    pattern_id = Column(UUID(as_uuid=True), ForeignKey("business_patterns.id", ondelete="CASCADE"), nullable=False, index=True)
    source_kind = Column(String(64), nullable=False)
    source_id = Column(String(255), nullable=False, index=True)
    weight = Column(Float, nullable=True)
    observed_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
    payload = Column(JSONB, nullable=False, default=dict)
