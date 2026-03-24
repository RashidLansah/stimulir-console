"""
Engineering Memory Scheduler

Periodic Choreo functions for the engineering domain:
- Daily brief: summarises backlog health, stale tasks, PR activity
- Pulse: heartbeat checks for engineering workspace health

Mirrors finance_memory_scheduler.py but scoped to ops_domain="engineering".
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, select

from app.core.config import settings
from app.core.database import get_async_session
from app.models.autonomy import (
    HeartbeatCheck,
    HeartbeatCheckStatus,
    HeartbeatRun,
    HeartbeatRunStatus,
    HeartbeatSeverity,
)
from app.models.daily_memory import (
    DailyNote,
    DailyNoteFreshness,
    DailyNoteSeverity,
)
from app.models.task import BusinessProfile, Task, TaskStatus
from app.services.choreo_runtime import choreo

logger = logging.getLogger(__name__)

OPS_DOMAIN = "engineering"


# ---------------------------------------------------------------------------
# Snapshot builders
# ---------------------------------------------------------------------------

async def _build_engineering_brief_snapshot(db, business_profile_id: uuid.UUID) -> dict:
    """Gather metrics for the engineering daily brief."""
    today = datetime.utcnow().date()

    backlog = (await db.execute(
        select(func.count()).select_from(Task).where(
            Task.business_profile_id == business_profile_id,
            Task.task_type == "engineering_linear_issue",
            Task.status == TaskStatus.PENDING.value,
        )
    )).scalar() or 0

    executing = (await db.execute(
        select(func.count()).select_from(Task).where(
            Task.business_profile_id == business_profile_id,
            Task.task_type == "engineering_linear_issue",
            Task.status == TaskStatus.LEASED.value,
        )
    )).scalar() or 0

    blocked = (await db.execute(
        select(func.count()).select_from(Task).where(
            Task.business_profile_id == business_profile_id,
            Task.task_type == "engineering_linear_issue",
            Task.status == TaskStatus.NEEDS_CONTEXT.value,
        )
    )).scalar() or 0

    completed_today = (await db.execute(
        select(func.count()).select_from(Task).where(
            Task.business_profile_id == business_profile_id,
            Task.task_type == "engineering_linear_issue",
            Task.status == TaskStatus.APPROVED.value,
            Task.updated_at >= datetime.combine(today, datetime.min.time()),
        )
    )).scalar() or 0

    failed = (await db.execute(
        select(func.count()).select_from(Task).where(
            Task.business_profile_id == business_profile_id,
            Task.task_type == "engineering_linear_issue",
            Task.status == TaskStatus.FAILED.value,
        )
    )).scalar() or 0

    # Stale executing: leased more than 30 minutes ago
    stale_cutoff = datetime.utcnow() - timedelta(minutes=30)
    stale_executing = (await db.execute(
        select(func.count()).select_from(Task).where(
            Task.business_profile_id == business_profile_id,
            Task.task_type == "engineering_linear_issue",
            Task.status == TaskStatus.LEASED.value,
            Task.leased_at < stale_cutoff,
        )
    )).scalar() or 0

    return {
        "backlog": backlog,
        "executing": executing,
        "blocked": blocked,
        "completed_today": completed_today,
        "failed": failed,
        "stale_executing": stale_executing,
    }


async def _refresh_engineering_daily_note(db, business_profile_id: uuid.UUID) -> DailyNote:
    """Create or update the engineering daily note for today."""
    from datetime import date as date_type

    today = date_type.today()
    snapshot = await _build_engineering_brief_snapshot(db, business_profile_id)

    # Find or create note
    result = await db.execute(
        select(DailyNote).where(
            DailyNote.business_profile_id == business_profile_id,
            DailyNote.ops_domain == OPS_DOMAIN,
            DailyNote.note_date == today,
        )
    )
    note = result.scalar_one_or_none()

    parts = []
    if snapshot["backlog"]:
        parts.append(f"{snapshot['backlog']} tasks in backlog")
    if snapshot["executing"]:
        parts.append(f"{snapshot['executing']} executing")
    if snapshot["blocked"]:
        parts.append(f"{snapshot['blocked']} blocked/review")
    if snapshot["completed_today"]:
        parts.append(f"{snapshot['completed_today']} completed today")
    if snapshot["failed"]:
        parts.append(f"{snapshot['failed']} failed")
    if snapshot["stale_executing"]:
        parts.append(f"{snapshot['stale_executing']} stale (>30m)")

    summary = "; ".join(parts) if parts else "Engineering workspace quiet."
    severity = DailyNoteSeverity.WARN.value if (snapshot["stale_executing"] or snapshot["failed"]) else DailyNoteSeverity.INFO.value
    freshness = DailyNoteFreshness.FRESH.value

    if not note:
        note = DailyNote(
            business_profile_id=business_profile_id,
            ops_domain=OPS_DOMAIN,
            note_date=today,
            title="Engineering daily brief",
            summary=summary,
            severity_status=severity,
            freshness_status=freshness,
        )
        db.add(note)
    else:
        note.summary = summary
        note.severity_status = severity
        note.freshness_status = freshness
        note.updated_at = datetime.utcnow()

    await db.flush()
    return note


async def _run_engineering_pulse(db, business_profile_id: uuid.UUID) -> HeartbeatRun:
    """Run engineering workspace heartbeat checks."""
    snapshot = await _build_engineering_brief_snapshot(db, business_profile_id)

    run = HeartbeatRun(
        business_profile_id=business_profile_id,
        ops_domain=OPS_DOMAIN,
        status=HeartbeatRunStatus.COMPLETED.value,
        reason="scheduled",
        started_at=datetime.utcnow(),
        completed_at=datetime.utcnow(),
        summary=f"backlog={snapshot['backlog']} executing={snapshot['executing']} blocked={snapshot['blocked']} failed={snapshot['failed']}",
    )
    db.add(run)
    await db.flush()

    # Individual checks
    checks = []
    checks.append(HeartbeatCheck(
        heartbeat_run_id=run.id,
        check_type="backlog_size",
        status=HeartbeatCheckStatus.ACTION_NEEDED.value if snapshot["backlog"] > 20 else HeartbeatCheckStatus.OK.value,
        severity=HeartbeatSeverity.WARN.value if snapshot["backlog"] > 20 else HeartbeatSeverity.INFO.value,
        detail=f"{snapshot['backlog']} tasks in engineering backlog.",
        recommended_action="review and prioritise backlog" if snapshot["backlog"] > 20 else None,
    ))
    checks.append(HeartbeatCheck(
        heartbeat_run_id=run.id,
        check_type="stale_executing",
        status=HeartbeatCheckStatus.WARN.value if snapshot["stale_executing"] else HeartbeatCheckStatus.OK.value,
        severity=HeartbeatSeverity.WARN.value if snapshot["stale_executing"] else HeartbeatSeverity.INFO.value,
        detail=f"{snapshot['stale_executing']} tasks executing for >30 minutes." if snapshot["stale_executing"] else "No stale tasks.",
        recommended_action="inspect stale tasks — worker may be stuck" if snapshot["stale_executing"] else None,
    ))
    checks.append(HeartbeatCheck(
        heartbeat_run_id=run.id,
        check_type="failed_tasks",
        status=HeartbeatCheckStatus.ACTION_NEEDED.value if snapshot["failed"] else HeartbeatCheckStatus.OK.value,
        severity=HeartbeatSeverity.ERROR.value if snapshot["failed"] else HeartbeatSeverity.INFO.value,
        detail=f"{snapshot['failed']} engineering tasks in failed state." if snapshot["failed"] else "No failed tasks.",
        recommended_action="review failed tasks and retry or dismiss" if snapshot["failed"] else None,
    ))
    for check in checks:
        db.add(check)
    await db.flush()

    return run


# ---------------------------------------------------------------------------
# Choreo functions
# ---------------------------------------------------------------------------

@choreo.function(
    "refresh-engineering-daily-brief",
    trigger="engineering.daily_brief.refresh",
    retries=0,
    timeout=120,
    concurrency=8,
)
async def refresh_engineering_daily_brief(ctx, step):
    business_profile_id = str(ctx.data.get("business_profile_id") or "").strip()
    if not business_profile_id:
        return {"outcome": "skipped", "reason": "missing_business_profile_id"}

    async def _run():
        async with get_async_session() as db:
            note = await _refresh_engineering_daily_note(db, uuid.UUID(business_profile_id))
            await db.commit()
            return {
                "id": str(note.id),
                "summary": str(note.summary),
                "freshness_status": str(note.freshness_status),
            }

    note = await step.run("refresh-engineering-daily-brief", _run)
    return {"outcome": "completed", "daily_brief": note}


@choreo.function(
    "run-engineering-pulse",
    trigger="engineering.pulse.run",
    retries=0,
    timeout=180,
    concurrency=4,
)
async def run_engineering_pulse(ctx, step):
    business_profile_id = str(ctx.data.get("business_profile_id") or "").strip()
    if not business_profile_id:
        return {"outcome": "skipped", "reason": "missing_business_profile_id"}

    async def _run():
        async with get_async_session() as db:
            pulse = await _run_engineering_pulse(db, uuid.UUID(business_profile_id))
            await db.commit()
            return {
                "id": str(pulse.id),
                "status": str(pulse.status),
                "summary": str(pulse.summary or ""),
            }

    pulse = await step.run("run-engineering-pulse", _run)
    return {"outcome": "completed", "engineering_pulse": pulse}


# ---------------------------------------------------------------------------
# Event emitters + scheduler
# ---------------------------------------------------------------------------

async def emit_engineering_daily_brief_event(*, business_profile_id: str) -> None:
    await choreo.send(
        "engineering.daily_brief.refresh",
        {
            "business_profile_id": business_profile_id,
            "triggered_at": datetime.utcnow().isoformat(),
        },
        idempotency_key=f"engineering-daily-brief:{business_profile_id}:{uuid.uuid4().hex}",
    )


async def emit_engineering_pulse_event(*, business_profile_id: str) -> None:
    await choreo.send(
        "engineering.pulse.run",
        {
            "business_profile_id": business_profile_id,
            "triggered_at": datetime.utcnow().isoformat(),
        },
        idempotency_key=f"engineering-pulse:{business_profile_id}:{uuid.uuid4().hex}",
    )


def _engineering_brief_due(last_updated_at: datetime | None) -> bool:
    interval = max(60, int(getattr(settings, "ENGINEERING_DAILY_BRIEF_INTERVAL_SECONDS", 900) or 900))
    if last_updated_at is None:
        return True
    return last_updated_at <= datetime.utcnow() - timedelta(seconds=interval)


def _engineering_pulse_due(last_started_at: datetime | None) -> bool:
    interval = max(60, int(getattr(settings, "ENGINEERING_PULSE_INTERVAL_SECONDS", 1800) or 1800))
    if last_started_at is None:
        return True
    return last_started_at <= datetime.utcnow() - timedelta(seconds=interval)


async def schedule_due_engineering_memory_jobs() -> dict[str, int]:
    """Check all businesses with engineering enabled and emit brief/pulse events."""
    async with get_async_session() as db:
        profiles = list((await db.execute(select(BusinessProfile.id))).scalars().all())
        scheduled_briefs = 0
        scheduled_pulses = 0

        for profile_id in profiles:
            # Daily brief
            latest_note = (await db.execute(
                select(DailyNote)
                .where(
                    DailyNote.business_profile_id == profile_id,
                    DailyNote.ops_domain == OPS_DOMAIN,
                )
                .order_by(DailyNote.updated_at.desc())
                .limit(1)
            )).scalar_one_or_none()

            if _engineering_brief_due(getattr(latest_note, "updated_at", None)):
                if settings.CHOREO_ENABLED:
                    await emit_engineering_daily_brief_event(business_profile_id=str(profile_id))
                else:
                    await _refresh_engineering_daily_note(db, profile_id)
                    await db.commit()
                scheduled_briefs += 1

            # Pulse
            latest_pulse = (await db.execute(
                select(HeartbeatRun)
                .where(
                    HeartbeatRun.business_profile_id == profile_id,
                    HeartbeatRun.ops_domain == OPS_DOMAIN,
                )
                .order_by(HeartbeatRun.started_at.desc())
                .limit(1)
            )).scalar_one_or_none()

            if _engineering_pulse_due(getattr(latest_pulse, "started_at", None)):
                if settings.CHOREO_ENABLED:
                    await emit_engineering_pulse_event(business_profile_id=str(profile_id))
                else:
                    await _run_engineering_pulse(db, profile_id)
                    await db.commit()
                scheduled_pulses += 1

        return {
            "engineering_briefs": scheduled_briefs,
            "engineering_pulses": scheduled_pulses,
        }


async def start_engineering_memory_scheduler() -> None:
    """Background loop that periodically schedules engineering brief/pulse jobs."""
    poll_interval = max(30, int(getattr(settings, "ENGINEERING_MEMORY_SCHEDULER_POLL_INTERVAL_SECONDS", 300) or 300))
    logger.info("Engineering memory scheduler started (poll_interval=%ds)", poll_interval)

    while True:
        try:
            result = await schedule_due_engineering_memory_jobs()
            if result["engineering_briefs"] or result["engineering_pulses"]:
                logger.info(
                    "Engineering memory scheduler: briefs=%d pulses=%d",
                    result["engineering_briefs"],
                    result["engineering_pulses"],
                )
        except Exception as exc:
            logger.warning("Engineering memory scheduler error: %s", exc)
        await asyncio.sleep(poll_interval)
