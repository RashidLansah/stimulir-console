"""Skill feedback service — records skill activations and outcomes for the learning loop."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.skill_execution import SkillExecution

logger = logging.getLogger(__name__)


async def record_skill_execution(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    skill_id: str,
    skill_version: Optional[str] = None,
    match_tier: Optional[str] = None,
    match_score: Optional[float] = None,
    user_message: Optional[str] = None,
    ops_domain: Optional[str] = None,
    chat_session_id: Optional[str] = None,
) -> SkillExecution:
    """Record a skill activation at match time. Outcome is set later."""
    row = SkillExecution(
        business_profile_id=business_profile_id,
        skill_id=skill_id,
        skill_version=skill_version,
        match_tier=match_tier,
        match_score=match_score,
        user_message=(user_message or "")[:2000],
        ops_domain=ops_domain,
        chat_session_id=chat_session_id,
        capability_keys=[],
        outcome="pending",
    )
    db.add(row)
    await db.flush()
    logger.debug("Recorded skill execution %s for skill=%s", row.id, skill_id)
    return row


async def update_skill_execution_outcome(
    db: AsyncSession,
    *,
    execution_id: UUID,
    outcome: str,
    capability_keys: Optional[list[str]] = None,
    invocation_id: Optional[UUID] = None,
    execution_time_ms: Optional[int] = None,
    commit: bool = False,
) -> None:
    """Update the outcome after capability execution completes."""
    result = await db.execute(
        select(SkillExecution).where(SkillExecution.id == execution_id)
    )
    row = result.scalar_one_or_none()
    if not row:
        return
    normalized_capability_keys = [str(key).strip() for key in (capability_keys or []) if str(key).strip()]
    if row.user_corrected and outcome == "completed":
        row.outcome = "corrected"
    else:
        row.outcome = outcome
    if normalized_capability_keys:
        row.capability_keys = normalized_capability_keys
    if invocation_id:
        row.invocation_id = invocation_id
    if execution_time_ms is not None:
        row.execution_time_ms = execution_time_ms
    await db.flush()
    if commit:
        await db.commit()


async def bind_skill_execution_invocation(
    db: AsyncSession,
    *,
    execution_id: UUID,
    invocation_id: UUID,
    capability_keys: Optional[list[str]] = None,
    commit: bool = False,
) -> None:
    """Attach a pending capability invocation to a skill execution.

    This is required for confirmation-gated capabilities where the actual
    terminal outcome is written later via the invocation id.
    """
    result = await db.execute(
        select(SkillExecution).where(SkillExecution.id == execution_id)
    )
    row = result.scalar_one_or_none()
    if not row:
        return
    row.invocation_id = invocation_id
    normalized_capability_keys = [str(key).strip() for key in (capability_keys or []) if str(key).strip()]
    if normalized_capability_keys:
        row.capability_keys = normalized_capability_keys
    await db.flush()
    if commit:
        await db.commit()


async def record_skill_correction(
    db: AsyncSession,
    *,
    invocation_id: UUID,
    correction_diff: dict[str, Any],
    commit: bool = False,
) -> None:
    """Record that the user edited ext-app card fields before confirming.

    Called when a capability with requires_confirmation is confirmed with
    draftValues that differ from the original args.
    """
    result = await db.execute(
        select(SkillExecution).where(SkillExecution.invocation_id == invocation_id)
    )
    row = result.scalar_one_or_none()
    if not row:
        return
    row.user_corrected = True
    row.correction_diff = correction_diff
    if row.outcome == "pending":
        row.outcome = "corrected"
    await db.flush()
    if commit:
        await db.commit()
    logger.info("Recorded correction for skill execution %s (invocation=%s)", row.id, invocation_id)


async def update_skill_execution_outcome_for_invocation(
    db: AsyncSession,
    *,
    invocation_id: UUID,
    outcome: str,
    capability_keys: Optional[list[str]] = None,
    execution_time_ms: Optional[int] = None,
    commit: bool = False,
) -> None:
    """Resolve a skill execution through the linked capability invocation."""
    result = await db.execute(
        select(SkillExecution).where(SkillExecution.invocation_id == invocation_id)
    )
    row = result.scalar_one_or_none()
    if not row:
        return
    await update_skill_execution_outcome(
        db,
        execution_id=row.id,
        outcome=outcome,
        capability_keys=capability_keys,
        invocation_id=invocation_id,
        execution_time_ms=execution_time_ms,
        commit=commit,
    )


async def compute_skill_metrics(
    db: AsyncSession,
    *,
    skill_id: Optional[str] = None,
    business_profile_id: Optional[UUID] = None,
    since_days: int = 30,
) -> dict[str, Any]:
    """Compute aggregate metrics for a skill or all skills.

    Returns per-skill aggregate rates used by the reflection loop.

    `superseded` outcomes are treated as neutral context shifts and excluded
    from the learning denominator so follow-on requests do not artificially
    depress a skill's success rate. `abandoned` is kept in the denominator as
    a weak friction signal. `backfill_unresolved` covers historical rows the
    pending-skill-execution resolver could not classify with confidence and
    is also excluded from the denominator to avoid poisoning the rolling
    window with backdated phantom signals.
    """
    cutoff = datetime.utcnow()
    if since_days:
        from datetime import timedelta
        cutoff = datetime.utcnow() - timedelta(days=since_days)

    base = select(
        SkillExecution.skill_id,
        func.count().label("total"),
        func.count().filter(SkillExecution.outcome == "completed").label("completed"),
        func.count().filter(SkillExecution.outcome == "corrected").label("corrected"),
        func.count().filter(SkillExecution.outcome == "failed").label("failed"),
        func.count().filter(SkillExecution.outcome == "no_tool_intent").label("no_tool_intent"),
        func.count().filter(SkillExecution.outcome == "dismissed").label("dismissed"),
        func.count().filter(SkillExecution.outcome == "abandoned").label("abandoned"),
        func.count().filter(SkillExecution.outcome == "superseded").label("superseded"),
        func.count().filter(SkillExecution.outcome == "backfill_unresolved").label("backfill_unresolved"),
        func.count().filter(SkillExecution.user_corrected.is_(True)).label("user_corrections"),
        func.avg(SkillExecution.execution_time_ms).label("avg_execution_ms"),
    ).where(SkillExecution.created_at >= cutoff)

    if skill_id:
        base = base.where(SkillExecution.skill_id == skill_id)
    if business_profile_id:
        base = base.where(SkillExecution.business_profile_id == business_profile_id)

    base = base.group_by(SkillExecution.skill_id)
    result = await db.execute(base)
    rows = result.all()

    metrics: dict[str, Any] = {}
    for row in rows:
        effective_total = (
            (row.completed or 0)
            + (row.corrected or 0)
            + (row.failed or 0)
            + (row.no_tool_intent or 0)
            + (row.dismissed or 0)
            + (row.abandoned or 0)
        )
        total = effective_total or 1
        metrics[row.skill_id] = {
            "total": effective_total,
            "raw_total": row.total,
            "completed": row.completed,
            "corrected": row.corrected,
            "failed": row.failed,
            "no_tool_intent": row.no_tool_intent,
            "dismissed": row.dismissed,
            "abandoned": row.abandoned,
            "superseded": row.superseded,
            "backfill_unresolved": row.backfill_unresolved,
            "success_rate": (row.completed + row.corrected) / total,
            "correction_rate": row.user_corrections / total,
            "no_intent_rate": row.no_tool_intent / total,
            "failure_rate": row.failed / total,
            "abandoned_rate": row.abandoned / total,
            "avg_execution_ms": int(row.avg_execution_ms or 0),
        }
    return metrics


async def get_pending_reflections(
    db: AsyncSession,
    *,
    limit: int = 50,
) -> list[SkillExecution]:
    """Get skill executions pending reflection."""
    result = await db.execute(
        select(SkillExecution)
        .where(
            SkillExecution.reflection_status == "pending",
            SkillExecution.outcome != "pending",  # Only reflect on completed executions
        )
        .order_by(SkillExecution.created_at.asc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def mark_reflected(
    db: AsyncSession,
    *,
    execution_id: UUID,
    reflection_result: dict[str, Any],
) -> None:
    """Mark a skill execution as reflected."""
    result = await db.execute(
        select(SkillExecution).where(SkillExecution.id == execution_id)
    )
    row = result.scalar_one_or_none()
    if not row:
        return
    row.reflection_status = "reflected"
    row.reflection_result = reflection_result
    row.reflected_at = datetime.utcnow()
    await db.flush()


async def mark_evolved(
    db: AsyncSession,
    *,
    skill_id: str,
) -> int:
    """Mark all reflected executions for a skill as evolved. Returns count."""
    from sqlalchemy import update
    result = await db.execute(
        update(SkillExecution)
        .where(
            SkillExecution.skill_id == skill_id,
            SkillExecution.reflection_status == "reflected",
        )
        .values(reflection_status="evolved")
    )
    await db.flush()
    return result.rowcount
