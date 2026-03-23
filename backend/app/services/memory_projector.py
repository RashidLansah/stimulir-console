from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.daily_memory import MemoryProjectionOutbox, MemoryProjectionStatus


async def enqueue_memory_projection(
    db: AsyncSession,
    *,
    entity_type: str,
    entity_id: str,
    event_type: str,
    idempotency_key: str,
    payload: dict[str, Any],
    business_profile_id: UUID | None = None,
) -> MemoryProjectionOutbox:
    existing = (
        await db.execute(
            select(MemoryProjectionOutbox).where(
                MemoryProjectionOutbox.idempotency_key == idempotency_key,
            )
        )
    ).scalar_one_or_none()

    if existing is not None:
        if existing.status == MemoryProjectionStatus.SENT.value:
            return existing
        existing.business_profile_id = business_profile_id
        existing.entity_type = entity_type
        existing.entity_id = entity_id
        existing.event_type = event_type
        existing.payload = payload
        existing.status = MemoryProjectionStatus.PENDING.value
        existing.last_error = None
        existing.next_attempt_at = None
        existing.updated_at = datetime.utcnow()
        await db.flush()
        return existing

    event = MemoryProjectionOutbox(
        business_profile_id=business_profile_id,
        entity_type=entity_type,
        entity_id=entity_id,
        event_type=event_type,
        idempotency_key=idempotency_key,
        payload=payload,
        status=MemoryProjectionStatus.PENDING.value,
    )
    db.add(event)
    await db.flush()
    return event
