"""
Schedule Choreo Worker

Durable workflow for executing scheduled chat prompts at cron intervals.

Flow:
1. scheduler.tick event → check-scheduled-chats function scans for due schedules
2. For each due schedule → emits scheduled_chat.due event
3. scheduled_chat.due → execute-scheduled-chat function replays the prompt
4. On completion → updates schedule state and computes next_run_at
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from croniter import croniter
from sqlalchemy import and_, func, select

from app.core.config import settings
from app.core.database import get_async_session
from app.models.scheduled_chat import ScheduledChat
from app.services.choreo_runtime import choreo

logger = logging.getLogger(__name__)

SCHEDULE_FEATURE_KEY = "scheduled_chat"
SCHEDULE_EXECUTION_TIMEOUT = int(getattr(settings, "SCHEDULE_EXECUTION_TIMEOUT", 300))
SCHEDULE_MAX_CONCURRENCY = int(getattr(settings, "SCHEDULE_MAX_CONCURRENCY", 4))


async def is_scheduled_chat_enabled(db, business_profile_id: Optional[uuid.UUID] = None) -> bool:
    """Check if the scheduled_chat feature is enabled at platform + business level."""
    from app.models.platform_access import PlatformAIAccessSetting
    from app.models.business_settings import BusinessSettings

    # Platform-level check
    platform_row = (
        await db.execute(
            select(PlatformAIAccessSetting.enabled).where(
                PlatformAIAccessSetting.scope == "feature",
                PlatformAIAccessSetting.key == SCHEDULE_FEATURE_KEY,
            )
        )
    ).first()
    platform_enabled = True if platform_row is None else bool(platform_row[0])
    if not platform_enabled:
        return False

    # Business-level check (if scoped to a business)
    if business_profile_id:
        settings_row = (
            await db.execute(
                select(BusinessSettings.ai_feature_overrides).where(
                    BusinessSettings.business_profile_id == business_profile_id,
                )
            )
        ).first()
        if settings_row and isinstance(settings_row[0], dict):
            overrides = settings_row[0]
            if SCHEDULE_FEATURE_KEY in overrides:
                return bool(overrides[SCHEDULE_FEATURE_KEY])

    return True


def _compute_next_run(cron_expression: str, tz: str = "UTC", after: Optional[datetime] = None) -> Optional[datetime]:
    """Compute the next run time from a cron expression."""
    try:
        base = after or datetime.now(timezone.utc)
        if base.tzinfo is None:
            base = base.replace(tzinfo=timezone.utc)
        cron = croniter(cron_expression, base)
        return cron.get_next(datetime).replace(tzinfo=None)
    except Exception as exc:
        logger.warning("Invalid cron expression %r: %s", cron_expression, exc)
        return None


# ── Choreo functions ─────────────────────────────────────────────────────────


@choreo.function(
    "check-scheduled-chats",
    trigger="scheduler.tick",
    retries=0,
    timeout=60,
    concurrency=1,
)
async def check_scheduled_chats(ctx, step):
    """Scan for due schedules and emit execution events."""

    async def _find_due():
        now = datetime.utcnow()
        async with get_async_session() as db:
            result = await db.execute(
                select(ScheduledChat).where(
                    and_(
                        ScheduledChat.enabled.is_(True),
                        ScheduledChat.next_run_at <= now,
                    )
                ).limit(50)
            )
            schedules = result.scalars().all()
            return [
                {
                    "schedule_id": str(s.id),
                    "business_profile_id": str(s.business_profile_id),
                    "prompt": s.prompt,
                }
                for s in schedules
            ]

    due_schedules = await step.run("find-due-schedules", _find_due)

    emitted = 0
    for schedule in due_schedules:
        try:
            await choreo.send(
                "scheduled_chat.due",
                {
                    "schedule_id": schedule["schedule_id"],
                    "business_profile_id": schedule["business_profile_id"],
                },
                idempotency_key=f"sched-due:{schedule['schedule_id']}:{uuid.uuid4().hex[:8]}",
            )
            emitted += 1
        except Exception as exc:
            logger.warning("Failed to emit scheduled_chat.due for %s: %s", schedule["schedule_id"], exc)

    return {"outcome": "completed", "due_count": len(due_schedules), "emitted": emitted}


@choreo.function(
    "execute-scheduled-chat",
    trigger="scheduled_chat.due",
    retries=2,
    timeout=SCHEDULE_EXECUTION_TIMEOUT,
    concurrency=SCHEDULE_MAX_CONCURRENCY,
)
async def execute_scheduled_chat(ctx, step):
    """Execute a single scheduled chat prompt replay."""
    schedule_id = ctx.data.get("schedule_id")
    if not schedule_id:
        return {"outcome": "skipped", "reason": "missing_schedule_id"}

    # Step 1: Load schedule from DB and check feature flag
    async def _load():
        async with get_async_session() as db:
            result = await db.execute(
                select(ScheduledChat).where(ScheduledChat.id == uuid.UUID(schedule_id))
            )
            s = result.scalar_one_or_none()
            if not s:
                return None
            if not s.enabled:
                return {"status": "disabled"}
            # Check feature flag for this business
            if not await is_scheduled_chat_enabled(db, s.business_profile_id):
                return {"status": "feature_disabled"}
            return {
                "id": str(s.id),
                "business_profile_id": str(s.business_profile_id),
                "created_by": str(s.created_by),
                "prompt": s.prompt,
                "skill_hint": s.skill_hint,
                "domain": s.domain or "finance_ops",
                "cron_expression": s.cron_expression,
                "timezone": s.timezone or "UTC",
                "capability_chain": s.capability_chain or [],
                "run_count": s.run_count or 0,
            }

    schedule = await step.run("load-schedule", _load)
    if not schedule:
        return {"outcome": "skipped", "reason": "schedule_not_found"}
    if isinstance(schedule, dict) and schedule.get("status") == "disabled":
        return {"outcome": "skipped", "reason": "schedule_disabled"}
    if isinstance(schedule, dict) and schedule.get("status") == "feature_disabled":
        return {"outcome": "skipped", "reason": "scheduled_chat_feature_disabled"}

    # Step 2: Replay the prompt through the chat pipeline
    async def _replay():
        from app.services.growth_llm import GrowthLLMClient
        from app.services.skill_loader import match_and_format_skill, get_skill_context_block, _load_all_skills

        prompt_text = schedule["prompt"]

        # If skill_hint is set, load that skill directly instead of re-matching
        skill_block = ""
        if schedule.get("skill_hint"):
            skills = _load_all_skills()
            skill = skills.get(schedule["skill_hint"])
            if skill:
                skill_block = get_skill_context_block(skill)
        if not skill_block:
            matched_block, _ = await match_and_format_skill(
                user_message=prompt_text,
                domain=schedule.get("domain", ""),
            )
            skill_block = matched_block or ""

        system_prompt = (
            "You are Stimulir's finance assistant executing a scheduled task. "
            "This prompt is being replayed automatically on a recurring schedule. "
            "Execute the requested action and report the results.\n\n"
        )
        if skill_block:
            system_prompt += skill_block

        llm = GrowthLLMClient()
        response = await llm.generate(prompt=prompt_text, system_prompt=system_prompt)

        return {
            "success": response.get("success", False),
            "content": response.get("content", ""),
            "tool_intents_found": "tool_intents" in (response.get("content") or ""),
        }

    replay_result = await step.run("replay-prompt", _replay)

    # Step 3: If the LLM produced tool_intents, execute them
    tool_results: list[dict[str, Any]] = []
    content = replay_result.get("content") or ""
    if replay_result.get("tool_intents_found") and content:
        async def _execute_tools():
            import json
            import re
            results = []
            json_match = re.search(r'\{[^{}]*"tool_intents"\s*:\s*\[.*?\]\s*\}', content, re.DOTALL)
            if not json_match:
                return results
            try:
                parsed = json.loads(json_match.group())
                intents = parsed.get("tool_intents") or []
            except (json.JSONDecodeError, ValueError):
                return results

            from app.services.capabilities_gateway import execute_capability, get_capability_definition, BusinessScope

            async with get_async_session() as db:
                bp_id = uuid.UUID(schedule["business_profile_id"])
                scope = {"businessProfileId": str(bp_id)}
                authorized = BusinessScope(business_profile_id=bp_id)
                fake_user = {"id": schedule["created_by"], "email": "scheduler@stimulir.com"}

                for intent in intents:
                    tool_name = str(intent.get("tool", "")).strip()
                    tool_args = intent.get("args") or {}
                    if not tool_name:
                        continue
                    try:
                        get_capability_definition(tool_name)
                    except Exception:
                        results.append({"tool": tool_name, "error": "unknown_capability"})
                        continue
                    try:
                        # For scheduled execution, auto-confirm actions and
                        # call the gateway directly with confirmed=True.
                        _, result = await execute_capability(
                            db=db,
                            request=None,  # type: ignore[arg-type]
                            current_user=fake_user,
                            key=tool_name,
                            scope=scope,
                            args=tool_args,
                            authorized_scope=authorized,
                            confirmed=True,
                        )
                        results.append({"tool": tool_name, "success": result.get("success", False)})
                    except Exception as exc:
                        results.append({"tool": tool_name, "error": str(exc)[:200]})
                await db.commit()
            return results

        tool_results = await step.run("execute-tool-intents", _execute_tools)

    # Step 4: Update schedule state
    async def _advance():
        async with get_async_session() as db:
            result = await db.execute(
                select(ScheduledChat).where(ScheduledChat.id == uuid.UUID(schedule_id))
            )
            s = result.scalar_one_or_none()
            if not s:
                return {"advanced": False}

            now = datetime.utcnow()
            s.last_run_at = now
            s.run_count = (s.run_count or 0) + 1
            s.last_run_status = "completed" if replay_result.get("success") else "failed"
            s.last_run_result = {
                "content_preview": (content or "")[:500],
                "tool_results": tool_results,
                "ran_at": now.isoformat(),
            }
            s.next_run_at = _compute_next_run(s.cron_expression, s.timezone or "UTC", after=now)
            await db.commit()
            return {
                "advanced": True,
                "run_count": s.run_count,
                "next_run_at": s.next_run_at.isoformat() if s.next_run_at else None,
            }

    advance_result = await step.run("advance-schedule", _advance)

    return {
        "outcome": "completed",
        "schedule_id": schedule_id,
        "replay_success": replay_result.get("success", False),
        "tool_results_count": len(tool_results),
        "next_run_at": advance_result.get("next_run_at"),
    }


# ── Helper for emitting schedule events ──────────────────────────────────────


async def emit_schedule_created_event(*, schedule_id: str, business_profile_id: str) -> None:
    """Emit a Choreo event when a new schedule is created."""
    if not getattr(settings, "CHOREO_ENABLED", False):
        return
    await choreo.send(
        "scheduled_chat.created",
        {
            "schedule_id": schedule_id,
            "business_profile_id": business_profile_id,
            "triggered_at": datetime.utcnow().isoformat(),
        },
        idempotency_key=f"sched-created:{schedule_id}",
    )


async def _count_due_schedules() -> int:
    """Cheap SELECT COUNT(*) over schedules that are due right now."""
    async with get_async_session() as db:
        result = await db.execute(
            select(func.count(ScheduledChat.id)).where(
                and_(
                    ScheduledChat.enabled.is_(True),
                    ScheduledChat.next_run_at <= datetime.utcnow(),
                )
            )
        )
        return int(result.scalar() or 0)


async def emit_scheduler_tick(*, skip_if_no_due: bool = True) -> None:
    """Emit the scheduler.tick event — called from the heartbeat service.

    With `skip_if_no_due=True` (the default), the function does a cheap
    DB count before emitting and skips the tick when nothing is due. This
    eliminates the per-minute choreo step-persistence 500 noise observed in
    prod, where the `find-due-schedules` step returned no rows and the
    step-save endpoint surfaced a 500 from the downstream choreo Rust
    service. Pass `skip_if_no_due=False` to force a tick (e.g. for tests).
    """
    if not getattr(settings, "CHOREO_ENABLED", False):
        return
    if skip_if_no_due:
        try:
            due_count = await _count_due_schedules()
        except Exception as exc:
            # If the count probe fails, fall through and emit — the choreo
            # function will do its own SELECT and behave the same as before.
            logger.warning("scheduler.tick due-count probe failed: %s", exc)
            due_count = -1
        if due_count == 0:
            return
    await choreo.send(
        "scheduler.tick",
        {"triggered_at": datetime.utcnow().isoformat()},
        idempotency_key=f"sched-tick:{uuid.uuid4().hex[:8]}",
    )


# ── Polling loop (runs in backend process) ───────────────────────────────────


async def _direct_check_and_execute_due_schedules() -> int:
    """Fallback for non-Choreo environments: directly execute due schedules."""
    now = datetime.utcnow()
    executed = 0

    async with get_async_session() as db:
        result = await db.execute(
            select(ScheduledChat).where(
                and_(
                    ScheduledChat.enabled.is_(True),
                    ScheduledChat.next_run_at <= now,
                )
            ).limit(10)
        )
        schedules = result.scalars().all()

        for schedule in schedules:
            try:
                # Check feature flag for this business
                if not await is_scheduled_chat_enabled(db, schedule.business_profile_id):
                    logger.debug("Schedule %s skipped: feature disabled for business %s", schedule.id, schedule.business_profile_id)
                    continue

                from app.services.growth_llm import GrowthLLMClient
                from app.services.skill_loader import match_and_format_skill, get_skill_context_block, _load_all_skills

                # Load skill context
                skill_block = ""
                if schedule.skill_hint:
                    skills = _load_all_skills()
                    skill = skills.get(schedule.skill_hint)
                    if skill:
                        skill_block = get_skill_context_block(skill)
                if not skill_block:
                    matched_block, _ = await match_and_format_skill(
                        user_message=schedule.prompt,
                        domain=schedule.domain or "",
                    )
                    skill_block = matched_block or ""

                system_prompt = (
                    "You are Stimulir's finance assistant executing a scheduled task. "
                    "Execute the requested action and report the results.\n\n"
                )
                if skill_block:
                    system_prompt += skill_block

                llm = GrowthLLMClient()
                response = await llm.generate(prompt=schedule.prompt, system_prompt=system_prompt)
                content = response.get("content", "") if response.get("success") else ""

                schedule.last_run_at = now
                schedule.run_count = (schedule.run_count or 0) + 1
                schedule.last_run_status = "completed" if response.get("success") else "failed"
                schedule.last_run_result = {"content_preview": (content or "")[:500], "ran_at": now.isoformat()}
                schedule.next_run_at = _compute_next_run(schedule.cron_expression, schedule.timezone or "UTC", after=now)
                executed += 1
            except Exception as exc:
                logger.error("Schedule %s execution failed: %s", schedule.id, exc, exc_info=True)
                schedule.last_run_at = now
                schedule.last_run_status = "failed"
                schedule.last_run_result = {"error": str(exc)[:500], "ran_at": now.isoformat()}
                schedule.next_run_at = _compute_next_run(schedule.cron_expression, schedule.timezone or "UTC", after=now)

        if schedules:
            await db.commit()

    return executed


async def start_schedule_ticker() -> None:
    """Polling loop that checks for due schedules.

    If Choreo is enabled, emits scheduler.tick events for the Choreo worker.
    Otherwise, executes due schedules directly.
    """
    import asyncio

    poll_interval = max(30, int(getattr(settings, "SCHEDULE_TICKER_POLL_INTERVAL_SECONDS", 60) or 60))
    choreo_enabled = getattr(settings, "CHOREO_ENABLED", False)
    logger.info("Schedule ticker starting (poll=%ss, choreo=%s)", poll_interval, choreo_enabled)

    while True:
        try:
            if choreo_enabled:
                await emit_scheduler_tick()
            else:
                executed = await _direct_check_and_execute_due_schedules()
                if executed:
                    logger.info("Schedule ticker executed %d due schedule(s)", executed)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("Schedule ticker pass failed: %s", exc, exc_info=True)
        await asyncio.sleep(poll_interval)
