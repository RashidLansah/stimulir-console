from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timedelta

import httpx
from sqlalchemy import or_, select

from app.core.config import settings
from app.core.database import get_async_session
from app.models.daily_memory import MemoryProjectionOutbox, MemoryProjectionStatus
from app.services.choreo_runtime import choreo

logger = logging.getLogger(__name__)

_SUPPORTED_UPSERT_PATHS = {
    "daily_note": "/v1/upsert/daily-note",
    "heartbeat_check": "/v1/upsert/heartbeat-check",
    "autonomy_intent": "/v1/upsert/autonomy-intent",
    "business_pattern": "/v1/upsert/pattern",
    "pattern_observation": "/v1/upsert/pattern-observation",
    "source_object": "/v1/upsert/source-object",
    "journal_proposal": "/v1/upsert/journal-proposal",
    "journal_entry": "/v1/upsert/journal-entry",
    "journal_line": "/v1/upsert/journal-line",
    "evidence_doc": "/v1/upsert/evidence-doc",
    "economic_event": "/v1/upsert/economic-event",
    "match_proposal": "/v1/upsert/match-proposal",
    "ledger_account": "/v1/upsert/ledger-account",
    "tax_code": "/v1/upsert/tax-code",
}


def _projection_url(entity_type: str) -> str | None:
    path = _SUPPORTED_UPSERT_PATHS.get(str(entity_type or "").strip())
    if not path:
        return None
    return f"{settings.HYBRIE_MEMORY_URL.rstrip('/')}{path}"


def _retry_at(attempt_count: int) -> datetime:
    base = max(1, int(getattr(settings, "MEMORY_PROJECTION_RETRY_BASE_SECONDS", 15) or 15))
    exponent = max(0, int(attempt_count) - 1)
    return datetime.utcnow() + timedelta(seconds=base * (2 ** min(exponent, 6)))


async def process_memory_projection_outbox_item(outbox_id) -> bool:
    async with get_async_session() as db:
        result = await db.execute(select(MemoryProjectionOutbox).where(MemoryProjectionOutbox.id == outbox_id))
        outbox = result.scalar_one_or_none()
        if outbox is None:
            return False

        if str(outbox.status or "") not in {
            MemoryProjectionStatus.PENDING.value,
            MemoryProjectionStatus.FAILED.value,
            MemoryProjectionStatus.SENDING.value,
        }:
            return False

        target_url = _projection_url(str(outbox.entity_type or ""))
        if not target_url:
            outbox.status = MemoryProjectionStatus.DEAD.value
            outbox.last_error = f"unsupported_entity_type:{outbox.entity_type}"
            outbox.updated_at = datetime.utcnow()
            await db.commit()
            return False

        outbox.status = MemoryProjectionStatus.SENDING.value
        outbox.last_attempt_at = datetime.utcnow()
        outbox.attempt_count = int(outbox.attempt_count or 0) + 1
        outbox.updated_at = datetime.utcnow()
        await db.commit()

        envelope = {
            "version": "2026-03-22",
            "business_profile_id": str(outbox.business_profile_id) if outbox.business_profile_id else None,
            "entity_type": outbox.entity_type,
            "entity_id": outbox.entity_id,
            "event_type": outbox.event_type,
            "occurred_at": outbox.updated_at.isoformat() if outbox.updated_at else datetime.utcnow().isoformat(),
            "idempotency_key": outbox.idempotency_key,
            "payload": outbox.payload or {},
        }

        try:
            timeout = max(1, int(getattr(settings, "MEMORY_PROJECTION_TIMEOUT_SECONDS", 20) or 20))
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(target_url, json=envelope)
                response.raise_for_status()

            outbox.status = MemoryProjectionStatus.SENT.value
            outbox.last_error = None
            outbox.next_attempt_at = None
            outbox.updated_at = datetime.utcnow()
            await db.commit()
            return True
        except Exception as exc:
            max_attempts = max(1, int(getattr(settings, "MEMORY_PROJECTION_MAX_ATTEMPTS", 6) or 6))
            outbox.last_error = str(exc)
            outbox.updated_at = datetime.utcnow()
            if int(outbox.attempt_count or 0) >= max_attempts:
                outbox.status = MemoryProjectionStatus.DEAD.value
                outbox.next_attempt_at = None
            else:
                outbox.status = MemoryProjectionStatus.FAILED.value
                outbox.next_attempt_at = _retry_at(int(outbox.attempt_count or 0))
            await db.commit()
            logger.warning("Memory projection delivery failed outbox_id=%s error=%s", outbox_id, exc)
            return False


async def dispatch_pending_memory_projections(batch_size: int | None = None) -> int:
    limit = batch_size or int(getattr(settings, "MEMORY_PROJECTION_BATCH_SIZE", 25) or 25)
    now = datetime.utcnow()
    async with get_async_session() as db:
        result = await db.execute(
            select(MemoryProjectionOutbox.id)
            .where(
                MemoryProjectionOutbox.status.in_(
                    [MemoryProjectionStatus.PENDING.value, MemoryProjectionStatus.FAILED.value]
                ),
                or_(MemoryProjectionOutbox.next_attempt_at.is_(None), MemoryProjectionOutbox.next_attempt_at <= now),
            )
            .order_by(MemoryProjectionOutbox.next_attempt_at.asc(), MemoryProjectionOutbox.created_at.asc())
            .limit(limit)
        )
        outbox_ids = list(result.scalars().all())

    processed = 0
    for outbox_id in outbox_ids:
        if await process_memory_projection_outbox_item(outbox_id):
            processed += 1
    if processed:
        logger.info("Memory projection dispatcher delivered %s item(s)", processed)
    return processed


@choreo.function(
    "dispatch-memory-projections",
    trigger="memory.projection.dispatch",
    retries=0,
    timeout=60,
    concurrency=1,
)
async def dispatch_memory_projections(ctx, step):
    batch_size = int(ctx.data.get("batch_size") or settings.MEMORY_PROJECTION_BATCH_SIZE or 25)
    processed = await step.run("dispatch-memory-projections", lambda: dispatch_pending_memory_projections(batch_size))
    return {"processed": int(processed or 0)}


async def emit_memory_projection_dispatch_event(*, batch_size: int | None = None) -> None:
    await choreo.send(
        "memory.projection.dispatch",
        {
            "triggered_at": datetime.utcnow().isoformat(),
            "batch_size": int(batch_size or settings.MEMORY_PROJECTION_BATCH_SIZE or 25),
        },
        idempotency_key=f"memory-projection-dispatch:{uuid.uuid4().hex}",
    )


async def _repair_stale_sending_items() -> int:
    """Reset items stuck in SENDING status (crashed mid-delivery) back to PENDING."""
    stale_threshold = datetime.utcnow() - timedelta(minutes=5)
    async with get_async_session() as db:
        from sqlalchemy import update

        result = await db.execute(
            update(MemoryProjectionOutbox)
            .where(
                MemoryProjectionOutbox.status == MemoryProjectionStatus.SENDING.value,
                MemoryProjectionOutbox.last_attempt_at < stale_threshold,
            )
            .values(status=MemoryProjectionStatus.PENDING.value)
        )
        await db.commit()
        repaired = result.rowcount or 0
        if repaired:
            logger.info("Repaired %s stale SENDING projection items on startup", repaired)
        return repaired


async def start_memory_projection_dispatcher() -> None:
    poll_interval = max(5, int(getattr(settings, "MEMORY_PROJECTION_POLL_INTERVAL_SECONDS", 30) or 30))
    logger.info("Memory projection dispatcher starting (poll=%ss)", poll_interval)
    try:
        await _repair_stale_sending_items()
    except Exception as exc:
        logger.warning("Startup repair failed: %s", exc)
    while True:
        try:
            await dispatch_pending_memory_projections()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("Memory projection dispatcher pass failed: %s", exc, exc_info=True)
        await asyncio.sleep(poll_interval)
