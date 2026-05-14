"""SQLAlchemy models for the choreo_orchestrate persistence layer.

Mirrors the alembic migration `choreoorch001`. Models are deliberately
thin — the rich shape lives in the Pydantic Plan / Handoff classes in
`app.services.choreo_orchestrate`. The repository layer is responsible
for the conversion.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ChoreoPlanRow(Base):
    """One published Plan. Immutable after insert except for state_json
    and updated_at; the planner emits a *new* Plan to replan.
    """

    __tablename__ = "choreo_plans"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    session_id = Column(String(120), nullable=False, index=True)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    root_slug = Column(String(80), nullable=False)
    goal = Column(Text, nullable=False)
    summary = Column(Text, nullable=False, default="")

    plan_json = Column(JSONB, nullable=False)
    state_json = Column(JSONB, nullable=False, default=dict)

    andon = Column(Boolean, nullable=False, default=False)

    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class ChoreoHandoffRow(Base):
    """One handoff attempt. Cardinality: many per (plan, task) — one per
    attempt — capped by Task.max_attempts in the plan_json.

    A unique constraint on (plan_id, task_name, attempt) makes
    persistence idempotent: a Choreo step replay rewrites the same row
    rather than duplicating.
    """

    __tablename__ = "choreo_handoffs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    plan_id = Column(
        UUID(as_uuid=True),
        ForeignKey("choreo_plans.id", ondelete="CASCADE"),
        nullable=False,
    )
    task_name = Column(String(80), nullable=False)
    attempt = Column(Integer, nullable=False)

    status = Column(String(20), nullable=False)
    summary = Column(Text, nullable=False, default="")
    artifacts = Column(JSONB, nullable=False, default=list)
    notes = Column(JSONB, nullable=False, default=list)
    follow_ups = Column(JSONB, nullable=False, default=list)

    verdict = Column(String(40), nullable=True)
    evidence = Column(JSONB, nullable=False, default=dict)

    failure_mode = Column(String(20), nullable=True)
    error_text = Column(Text, nullable=True)

    started_at = Column(DateTime(timezone=True), nullable=False)
    finished_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)

    __table_args__ = (
        UniqueConstraint(
            "plan_id",
            "task_name",
            "attempt",
            name="uq_choreo_handoffs_plan_task_attempt",
        ),
    )
