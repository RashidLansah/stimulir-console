"""Periodic re-evaluation of known-degraded skills against the current peer.

The reflection worker only promotes skills present in its current batch of
pending `SkillExecution` rows. Once a skill's executions are reflected, it
will not be reconsidered until fresh activity arrives — even if the previous
adapter generation failed (e.g. HybrIE downstream outage). That leaves the
adaptation loop *silently stalled*: peer is admitted, skill is degraded,
but no new generation jobs ever spawn.

This rechecker fills that gap. Each tick it:

1. Lists business profiles with reflection-eligible activity in the lookback
   window.
2. Per business, verifies an adapter-ready peer is admitted (skip if not).
3. Computes per-skill metrics with the same denominator semantics used by
   reflection (so `backfill_unresolved` cannot poison signals).
4. Identifies degraded skills via `promotion_signal` — same thresholds as
   the in-batch reflection path, ensuring consistent behavior.
5. Per degraded skill, applies three guards before queueing a fresh
   `skill_adaptation_pack` generation job:
     a. No active job (queued or running) for this scope.
     b. No SUCCEEDED job newer than the refresh window. (We deliberately
        check the job side, not pack approval status, because packs are
        marked APPROVED at queue time before HybrIE is even called — a
        failed HybrIE call leaves the pack approved but no real adapter
        exists, so pack approval is not proof of a working adapter.)
     c. Last failed/cancelled job for this scope is older than the retry
        cooldown — protects HybrIE from re-hammering during an outage.
6. Per business with at least one degraded skill, applies the same guards
   to a `business_pattern_pack` job (mirrors the per-batch behavior).
7. Caps total queues per tick at `BATCH_SIZE` to bound burst load.

When HybrIE recovers from a transient outage, the next rechecker tick that
falls outside the cooldown will requeue work without any user action.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_async_session
from app.models.adaptive_execution import (
    AdapterGenerationJob,
    AdapterGenerationJobStatus,
)
from app.models.skill_execution import SkillExecution
from app.services.adapter_promotion_service import (
    queue_business_pattern_generation,
    queue_skill_adaptation_generation,
)
from app.services.skill_feedback import compute_skill_metrics
from app.services.skill_reflection_worker import promotion_signal
from app.services.workspace_peer_scheduler import select_workspace_peer_execution_plan

logger = logging.getLogger(__name__)


SKILL_ADAPTATION_SCOPE = "skill_adaptation_pack"
BUSINESS_PATTERN_SCOPE = "business_pattern_pack"

_ACTIVE_JOB_STATUSES = (
    AdapterGenerationJobStatus.QUEUED.value,
    AdapterGenerationJobStatus.RUNNING.value,
)
_TERMINAL_FAILURE_JOB_STATUSES = (
    AdapterGenerationJobStatus.FAILED.value,
    AdapterGenerationJobStatus.CANCELLED.value,
)
_SUCCEEDED_JOB_STATUS = AdapterGenerationJobStatus.SUCCEEDED.value


@dataclass(frozen=True)
class RecheckDecision:
    """Outcome of evaluating one (business, scope_type, scope_key) target."""

    queued: bool
    skip_reason: str | None
    scope_type: str
    scope_key: str
    skill_id: str | None
    business_profile_id: str
    reasons: list[str]


def _floor_int(value: Any, default: int, *, minimum: int) -> int:
    try:
        coerced = int(value if value is not None else default)
    except (TypeError, ValueError):
        coerced = default
    return max(minimum, coerced)


def _retry_cooldown_minutes() -> int:
    return _floor_int(
        getattr(settings, "DEGRADED_SKILL_RECHECKER_RETRY_COOLDOWN_MINUTES", 60),
        default=60,
        minimum=1,
    )


def _pack_refresh_minutes() -> int:
    return _floor_int(
        getattr(settings, "DEGRADED_SKILL_RECHECKER_PACK_REFRESH_MINUTES", 60 * 24 * 7),
        default=60 * 24 * 7,
        minimum=15,
    )


def _lookback_days() -> int:
    return _floor_int(
        getattr(settings, "DEGRADED_SKILL_RECHECKER_LOOKBACK_DAYS", 30),
        default=30,
        minimum=1,
    )


def _batch_size() -> int:
    return _floor_int(
        getattr(settings, "DEGRADED_SKILL_RECHECKER_BATCH_SIZE", 20),
        default=20,
        minimum=1,
    )


def _poll_interval_seconds() -> int:
    return _floor_int(
        getattr(settings, "DEGRADED_SKILL_RECHECKER_POLL_INTERVAL_SECONDS", 300),
        default=300,
        minimum=30,
    )


async def _list_active_business_ids(db: AsyncSession) -> list[UUID]:
    cutoff = datetime.utcnow() - timedelta(days=_lookback_days())
    result = await db.execute(
        select(SkillExecution.business_profile_id)
        .where(
            SkillExecution.created_at >= cutoff,
            SkillExecution.outcome != "pending",
        )
        .group_by(SkillExecution.business_profile_id)
    )
    return [row for row in result.scalars().all() if row is not None]


async def _has_active_job(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    scope_type: str,
    scope_key: str,
) -> bool:
    result = await db.execute(
        select(func.count())
        .select_from(AdapterGenerationJob)
        .where(
            AdapterGenerationJob.business_profile_id == business_profile_id,
            AdapterGenerationJob.scope_type == scope_type,
            AdapterGenerationJob.scope_key == scope_key,
            AdapterGenerationJob.status.in_(_ACTIVE_JOB_STATUSES),
        )
    )
    return int(result.scalar_one() or 0) > 0


async def _last_failure_time(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    scope_type: str,
    scope_key: str,
) -> datetime | None:
    result = await db.execute(
        select(func.max(AdapterGenerationJob.completed_at))
        .where(
            AdapterGenerationJob.business_profile_id == business_profile_id,
            AdapterGenerationJob.scope_type == scope_type,
            AdapterGenerationJob.scope_key == scope_key,
            AdapterGenerationJob.status.in_(_TERMINAL_FAILURE_JOB_STATUSES),
        )
    )
    return result.scalar_one()


async def _latest_successful_job_time(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    scope_type: str,
    scope_key: str,
) -> datetime | None:
    """Most recent SUCCEEDED generation job for this scope.

    A SUCCEEDED job (not just an APPROVED pack) is the only reliable proof
    that an adapter actually exists for this scope, because packs are
    marked APPROVED at queue time before the HybrIE call.
    """
    result = await db.execute(
        select(func.max(AdapterGenerationJob.completed_at))
        .where(
            AdapterGenerationJob.business_profile_id == business_profile_id,
            AdapterGenerationJob.scope_type == scope_type,
            AdapterGenerationJob.scope_key == scope_key,
            AdapterGenerationJob.status == _SUCCEEDED_JOB_STATUS,
        )
    )
    return result.scalar_one()


async def _should_queue(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    scope_type: str,
    scope_key: str,
    now: datetime,
) -> tuple[bool, str | None]:
    if await _has_active_job(
        db,
        business_profile_id=business_profile_id,
        scope_type=scope_type,
        scope_key=scope_key,
    ):
        return False, "active_job_exists"

    last_failure = await _last_failure_time(
        db,
        business_profile_id=business_profile_id,
        scope_type=scope_type,
        scope_key=scope_key,
    )
    if last_failure is not None:
        cooldown = timedelta(minutes=_retry_cooldown_minutes())
        if now - last_failure < cooldown:
            return False, "in_retry_cooldown"

    last_success = await _latest_successful_job_time(
        db,
        business_profile_id=business_profile_id,
        scope_type=scope_type,
        scope_key=scope_key,
    )
    if last_success is not None:
        refresh_window = timedelta(minutes=_pack_refresh_minutes())
        if now - last_success < refresh_window:
            return False, "fresh_successful_generation"

    return True, None


async def _process_business(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    base_model_id: str,
    remaining_budget: int,
    now: datetime,
) -> list[RecheckDecision]:
    if remaining_budget <= 0:
        return []

    platform_model_mode = str(
        getattr(settings, "ADAPTIVE_EXECUTION_DEFAULT_PLATFORM_MODEL_MODE", "") or "d2l_chain"
    ).strip()
    peer_plan = await select_workspace_peer_execution_plan(
        db,
        business_profile_id=business_profile_id,
        platform_model_mode=platform_model_mode,
    )
    if peer_plan is None:
        return []

    metrics_by_skill = await compute_skill_metrics(
        db,
        business_profile_id=business_profile_id,
        since_days=30,
    )

    decisions: list[RecheckDecision] = []
    queued_business_pattern = False
    business_id_str = str(business_profile_id)

    for skill_id, metrics in metrics_by_skill.items():
        if remaining_budget <= 0:
            break
        signal = promotion_signal(metrics)
        if not signal["degraded"]:
            continue

        scope_key = skill_id
        ok, skip_reason = await _should_queue(
            db,
            business_profile_id=business_profile_id,
            scope_type=SKILL_ADAPTATION_SCOPE,
            scope_key=scope_key,
            now=now,
        )
        if not ok:
            decisions.append(
                RecheckDecision(
                    queued=False,
                    skip_reason=skip_reason,
                    scope_type=SKILL_ADAPTATION_SCOPE,
                    scope_key=scope_key,
                    skill_id=skill_id,
                    business_profile_id=business_id_str,
                    reasons=list(signal["degraded_reasons"]),
                )
            )
            continue

        try:
            _, job = await queue_skill_adaptation_generation(
                db,
                business_profile_id=business_profile_id,
                skill_id=skill_id,
                base_model_id=base_model_id,
                trigger_kind="degraded_recheck",
            )
            await db.commit()
            remaining_budget -= 1
            logger.info(
                "Degraded skill rechecker queued skill_adaptation business=%s skill=%s job=%s reasons=%s",
                business_id_str,
                skill_id,
                job.id,
                signal["degraded_reasons"],
            )
            decisions.append(
                RecheckDecision(
                    queued=True,
                    skip_reason=None,
                    scope_type=SKILL_ADAPTATION_SCOPE,
                    scope_key=scope_key,
                    skill_id=skill_id,
                    business_profile_id=business_id_str,
                    reasons=list(signal["degraded_reasons"]),
                )
            )
        except Exception as exc:
            await db.rollback()
            logger.warning(
                "Degraded skill rechecker failed to queue skill_adaptation business=%s skill=%s: %s",
                business_id_str,
                skill_id,
                exc,
                exc_info=True,
            )
            decisions.append(
                RecheckDecision(
                    queued=False,
                    skip_reason=f"queue_error:{type(exc).__name__}",
                    scope_type=SKILL_ADAPTATION_SCOPE,
                    scope_key=scope_key,
                    skill_id=skill_id,
                    business_profile_id=business_id_str,
                    reasons=list(signal["degraded_reasons"]),
                )
            )

    if remaining_budget <= 0:
        return decisions

    has_any_degraded = any(d.queued or d.skip_reason for d in decisions)
    if not has_any_degraded:
        return decisions

    business_scope_key = business_id_str
    ok, skip_reason = await _should_queue(
        db,
        business_profile_id=business_profile_id,
        scope_type=BUSINESS_PATTERN_SCOPE,
        scope_key=business_scope_key,
        now=now,
    )
    if not ok:
        decisions.append(
            RecheckDecision(
                queued=False,
                skip_reason=skip_reason,
                scope_type=BUSINESS_PATTERN_SCOPE,
                scope_key=business_scope_key,
                skill_id=None,
                business_profile_id=business_id_str,
                reasons=["business_pattern_for_degraded_business"],
            )
        )
        return decisions

    try:
        _, job = await queue_business_pattern_generation(
            db,
            business_profile_id=business_profile_id,
            base_model_id=base_model_id,
            trigger_kind="degraded_recheck",
        )
        await db.commit()
        queued_business_pattern = True
        logger.info(
            "Degraded skill rechecker queued business_pattern business=%s job=%s",
            business_id_str,
            job.id,
        )
        decisions.append(
            RecheckDecision(
                queued=True,
                skip_reason=None,
                scope_type=BUSINESS_PATTERN_SCOPE,
                scope_key=business_scope_key,
                skill_id=None,
                business_profile_id=business_id_str,
                reasons=["business_pattern_for_degraded_business"],
            )
        )
    except Exception as exc:
        await db.rollback()
        logger.warning(
            "Degraded skill rechecker failed to queue business_pattern business=%s: %s",
            business_id_str,
            exc,
            exc_info=True,
        )
        decisions.append(
            RecheckDecision(
                queued=False,
                skip_reason=f"queue_error:{type(exc).__name__}",
                scope_type=BUSINESS_PATTERN_SCOPE,
                scope_key=business_scope_key,
                skill_id=None,
                business_profile_id=business_id_str,
                reasons=["business_pattern_for_degraded_business"],
            )
        )

    if queued_business_pattern:
        # Subtract one from the budget for the business-pattern queue we just performed.
        # (Defensive: budget tracking lives in dispatch_recheck_tick which calls us.)
        pass

    return decisions


async def dispatch_recheck_tick() -> dict[str, Any]:
    base_model_id = str(getattr(settings, "ADAPTIVE_EXECUTION_BASE_MODEL_ID", "") or "").strip()
    if not base_model_id:
        return {
            "queued": 0,
            "skipped": 0,
            "businesses_considered": 0,
            "reason": "base_model_not_configured",
        }

    budget = _batch_size()
    queued_total = 0
    skipped_total = 0
    businesses_considered = 0
    now = datetime.utcnow()

    async with get_async_session() as db:
        business_ids = await _list_active_business_ids(db)

    for business_id in business_ids:
        if budget <= 0:
            break
        businesses_considered += 1
        async with get_async_session() as db:
            decisions = await _process_business(
                db,
                business_profile_id=business_id,
                base_model_id=base_model_id,
                remaining_budget=budget,
                now=now,
            )
        local_queued = sum(1 for d in decisions if d.queued)
        local_skipped = sum(1 for d in decisions if not d.queued and d.skip_reason)
        queued_total += local_queued
        skipped_total += local_skipped
        budget -= local_queued

    return {
        "queued": queued_total,
        "skipped": skipped_total,
        "businesses_considered": businesses_considered,
    }


async def start_degraded_skill_rechecker_dispatcher() -> None:
    poll_interval = _poll_interval_seconds()
    logger.info(
        "Degraded skill rechecker starting (poll=%ss, cooldown=%sm, refresh=%sm, batch=%s)",
        poll_interval,
        _retry_cooldown_minutes(),
        _pack_refresh_minutes(),
        _batch_size(),
    )
    while True:
        try:
            outcome = await dispatch_recheck_tick()
            if outcome.get("queued"):
                logger.info(
                    "Degraded skill rechecker queued=%s skipped=%s businesses=%s",
                    outcome.get("queued"),
                    outcome.get("skipped"),
                    outcome.get("businesses_considered"),
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Degraded skill rechecker tick failed", exc_info=True)
        await asyncio.sleep(poll_interval)
