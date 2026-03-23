from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select

from app.core.config import settings
from app.core.database import get_async_session
from app.models.autonomy import HeartbeatRun
from app.models.daily_memory import DailyNote
from app.models.task import BusinessProfile
from app.services.autonomy_heartbeat_service import AutonomyHeartbeatService
from app.services.choreo_runtime import choreo
from app.services.daily_notes_service import DailyNotesService
from app.services.pattern_learning_service import sync_business_patterns_to_memory
from app.services.memory_projection_dispatcher import emit_memory_projection_dispatch_event
from app.services.finance_semantic_projection import sync_finance_semantic_memory

logger = logging.getLogger(__name__)


def _daily_brief_due(last_updated_at: datetime | None) -> bool:
    interval = max(60, int(getattr(settings, "FINANCE_DAILY_BRIEF_INTERVAL_SECONDS", 900) or 900))
    if last_updated_at is None:
        return True
    return last_updated_at <= datetime.utcnow() - timedelta(seconds=interval)


def _finance_pulse_due(last_started_at: datetime | None) -> bool:
    interval = max(60, int(getattr(settings, "FINANCE_PULSE_INTERVAL_SECONDS", 1800) or 1800))
    if last_started_at is None:
        return True
    return last_started_at <= datetime.utcnow() - timedelta(seconds=interval)


@choreo.function(
    "refresh-finance-daily-brief",
    trigger="finance.daily_brief.refresh",
    retries=0,
    timeout=120,
    concurrency=8,
)
async def refresh_finance_daily_brief(ctx, step):
    business_profile_id = str(ctx.data.get("business_profile_id") or "").strip()
    if not business_profile_id:
        return {"outcome": "skipped", "reason": "missing_business_profile_id"}

    async def _run():
        async with get_async_session() as db:
            note = await DailyNotesService(db).refresh_finance_daily_note(
                business_profile_id=uuid.UUID(business_profile_id)
            )
            return {
                "id": str(note.id),
                "summary": str(note.summary),
                "freshness_status": str(note.freshness_status),
            }

    note = await step.run("refresh-finance-daily-brief", _run)
    return {"outcome": "completed", "daily_brief": note}


@choreo.function(
    "run-finance-pulse",
    trigger="finance.pulse.run",
    retries=0,
    timeout=180,
    concurrency=4,
)
async def run_finance_pulse(ctx, step):
    business_profile_id = str(ctx.data.get("business_profile_id") or "").strip()
    if not business_profile_id:
        return {"outcome": "skipped", "reason": "missing_business_profile_id"}

    async def _run():
        async with get_async_session() as db:
            heartbeat = await AutonomyHeartbeatService(db).run_finance_heartbeat(
                business_profile_id=uuid.UUID(business_profile_id),
                reason="scheduled",
            )
            await db.commit()
            return {
                "id": str(heartbeat.id),
                "status": str(heartbeat.status),
                "summary": str(heartbeat.summary or ""),
            }

    pulse = await step.run("run-finance-pulse", _run)
    return {"outcome": "completed", "finance_pulse": pulse}


async def emit_daily_brief_refresh_event(*, business_profile_id: str) -> None:
    await choreo.send(
        "finance.daily_brief.refresh",
        {
            "business_profile_id": business_profile_id,
            "triggered_at": datetime.utcnow().isoformat(),
        },
        idempotency_key=f"finance-daily-brief:{business_profile_id}:{uuid.uuid4().hex}",
    )


async def emit_finance_pulse_event(*, business_profile_id: str) -> None:
    await choreo.send(
        "finance.pulse.run",
        {
            "business_profile_id": business_profile_id,
            "triggered_at": datetime.utcnow().isoformat(),
        },
        idempotency_key=f"finance-pulse:{business_profile_id}:{uuid.uuid4().hex}",
    )


async def schedule_due_finance_memory_jobs() -> dict[str, int]:
    async with get_async_session() as db:
        profiles = list((await db.execute(select(BusinessProfile.id))).scalars().all())
        scheduled_daily_briefs = 0
        scheduled_finance_pulses = 0

        for profile_id in profiles:
            pattern_sync = await sync_business_patterns_to_memory(db, business_profile_id=profile_id)
            semantic_sync = await sync_finance_semantic_memory(db, business_profile_id=profile_id)
            if settings.CHOREO_ENABLED and (pattern_sync["patterns"] or pattern_sync["observations"]):
                await emit_memory_projection_dispatch_event(batch_size=25)
            elif settings.CHOREO_ENABLED and any(semantic_sync.values()):
                await emit_memory_projection_dispatch_event(batch_size=25)

            latest_note = (
                await db.execute(
                    select(DailyNote)
                    .where(
                        DailyNote.business_profile_id == profile_id,
                        DailyNote.ops_domain == "finance",
                    )
                    .order_by(DailyNote.updated_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if _daily_brief_due(getattr(latest_note, "updated_at", None)):
                if settings.CHOREO_ENABLED:
                    await emit_daily_brief_refresh_event(business_profile_id=str(profile_id))
                else:
                    await DailyNotesService(db).refresh_finance_daily_note(business_profile_id=profile_id)
                    await db.commit()
                scheduled_daily_briefs += 1

            latest_pulse = (
                await db.execute(
                    select(HeartbeatRun)
                    .where(
                        HeartbeatRun.business_profile_id == profile_id,
                        HeartbeatRun.ops_domain == "finance",
                    )
                    .order_by(HeartbeatRun.started_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if _finance_pulse_due(getattr(latest_pulse, "started_at", None)):
                if settings.CHOREO_ENABLED:
                    await emit_finance_pulse_event(business_profile_id=str(profile_id))
                else:
                    await AutonomyHeartbeatService(db).run_finance_heartbeat(
                        business_profile_id=profile_id,
                        reason="scheduled",
                    )
                    await db.commit()
                scheduled_finance_pulses += 1

        return {
            "daily_briefs": scheduled_daily_briefs,
            "finance_pulses": scheduled_finance_pulses,
        }


async def start_finance_memory_scheduler() -> None:
    poll_interval = max(30, int(getattr(settings, "FINANCE_MEMORY_SCHEDULER_POLL_INTERVAL_SECONDS", 300) or 300))
    logger.info("Finance memory scheduler starting (poll=%ss)", poll_interval)
    while True:
        try:
            scheduled = await schedule_due_finance_memory_jobs()
            if scheduled["daily_briefs"] or scheduled["finance_pulses"]:
                logger.info(
                    "Finance memory scheduler queued %s Daily Brief(s) and %s Finance Pulse run(s)",
                    scheduled["daily_briefs"],
                    scheduled["finance_pulses"],
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("Finance memory scheduler pass failed: %s", exc, exc_info=True)
        await asyncio.sleep(poll_interval)
