from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.daily_memory import BusinessPattern, PatternObservation
from app.services.memory_projector import enqueue_memory_projection


async def sync_business_patterns_to_memory(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
) -> dict[str, int]:
    patterns = list(
        (
            await db.execute(
                select(BusinessPattern).where(
                    BusinessPattern.business_profile_id == business_profile_id,
                    BusinessPattern.active.is_(True),
                )
            )
        ).scalars().all()
    )

    observations = list(
        (
            await db.execute(
                select(PatternObservation, BusinessPattern)
                .join(BusinessPattern, PatternObservation.pattern_id == BusinessPattern.id)
                .where(BusinessPattern.business_profile_id == business_profile_id)
            )
        ).all()
    )

    pattern_count = 0
    observation_count = 0

    for pattern in patterns:
        updated_at = _dt(pattern.updated_at) or _dt(pattern.created_at) or datetime.utcnow()
        await enqueue_memory_projection(
            db,
            entity_type="business_pattern",
            entity_id=str(pattern.id),
            event_type="upsert",
            idempotency_key=f"business_pattern:{pattern.id}:{int(updated_at.timestamp())}",
            payload={
                "id": str(pattern.id),
                "business_profile_id": str(business_profile_id),
                "pattern_type": _text(pattern.pattern_type),
                "pattern_key": _text(pattern.pattern_key),
                "confidence": float(pattern.confidence or 0.0),
                "summary": _text(pattern.summary),
                "active": bool(pattern.active),
                "evidence_count": int(pattern.evidence_count or 0),
                "last_observed_at": _iso(pattern.last_observed_at),
                "payload": _dict(pattern.payload),
            },
            business_profile_id=business_profile_id,
        )
        pattern_count += 1

    for observation, pattern in observations:
        observed_at = _dt(observation.observed_at) or datetime.utcnow()
        await enqueue_memory_projection(
            db,
            entity_type="pattern_observation",
            entity_id=str(observation.id),
            event_type="upsert",
            idempotency_key=f"pattern_observation:{observation.id}:{int(observed_at.timestamp())}",
            payload={
                "id": str(observation.id),
                "business_profile_id": str(business_profile_id),
                "pattern_id": str(pattern.id),
                "pattern_type": _text(pattern.pattern_type),
                "source_kind": _text(observation.source_kind),
                "source_id": _text(observation.source_id),
                "weight": float(observation.weight) if observation.weight is not None else None,
                "observed_at": _iso(observation.observed_at),
                "payload": _dict(observation.payload),
            },
            business_profile_id=business_profile_id,
        )
        observation_count += 1

    return {
        "patterns": pattern_count,
        "observations": observation_count,
    }


def _text(value: Any) -> str:
    return str(value or "")


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _dt(value: Any) -> datetime | None:
    return value if isinstance(value, datetime) else None


def _iso(value: Any) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else None
