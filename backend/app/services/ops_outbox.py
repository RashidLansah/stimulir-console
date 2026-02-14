from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ops_outbox import OpsOutboxEvent, OpsOutboxStatus


async def enqueue_ops_outbox_event(
    db: AsyncSession,
    *,
    provider: str,
    event_type: str,
    dedupe_key: str,
    payload: Dict[str, Any],
    business_profile_id: Optional[UUID] = None,
) -> OpsOutboxEvent:
    """
    Insert a durable outbox item if it doesn't already exist.
    """
    existing = await db.execute(select(OpsOutboxEvent).where(OpsOutboxEvent.dedupe_key == dedupe_key))
    row = existing.scalar_one_or_none()
    if row:
        return row

    row = OpsOutboxEvent(
        business_profile_id=business_profile_id,
        provider=provider,
        event_type=event_type,
        payload=payload or {},
        dedupe_key=dedupe_key,
        status=OpsOutboxStatus.PENDING.value,
        attempt_count=0,
        last_error=None,
        last_attempt_at=None,
        next_attempt_at=datetime.utcnow(),
    )
    db.add(row)
    await db.flush()
    return row

