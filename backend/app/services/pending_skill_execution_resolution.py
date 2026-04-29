"""Sweep historical and orphaned SkillExecution rows stuck at outcome='pending'.

The orchestrator best-effort persists terminal outcomes on every streaming
lane, but rows can still be left at `pending` when a process is killed
mid-stream, an exception is swallowed by the durable wrappers, or — most
relevant historically — when the orchestrator simply did not yet know how
to record a terminal outcome (the bug fixed in workspace_tool_runtime_orchestrator).

This dispatcher mirrors `pending_confirmation_resolution`: it polls on a
TTL, classifies each stale row, and writes a terminal outcome.

Classification policy is intentionally conservative:

* Bound `CapabilityInvocation` in a genuinely terminal state
  (`completed`, `failed`, `dismissed`, `superseded`, `abandoned`) → mirror
  the invocation's status to the skill outcome. The shared
  `update_skill_execution_outcome` helper preserves `corrected` when the
  user edited draft values.
* Bound invocation still in `pending_confirmation` → skip; the
  pending-confirmation dispatcher owns this case and will resolve the
  skill outcome via `update_skill_execution_outcome_for_invocation` once
  it acts.
* Anything else (no bound invocation, or invocation stuck in
  `pending`/`running`/unknown) → mark `backfill_unresolved`. This outcome
  is excluded from `compute_skill_metrics` so backdated phantom signals
  cannot push a healthy skill above the degradation threshold the moment
  an adapter-ready peer comes online.

A richer classifier that walks chat transcripts to recover `no_tool_intent`
or `abandoned` semantics is intentionally out of scope: SkillExecution
rows do not carry a reliable `user_id` for the internal-session-key
lookup path, and guessing from raw `chat_session_id` would inject
exactly the kind of unreliable signals this resolver exists to avoid.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select

from app.core.config import settings
from app.core.database import get_async_session
from app.models.capability_invocation import CapabilityInvocation
from app.models.skill_execution import SkillExecution
from app.services.skill_feedback import update_skill_execution_outcome

logger = logging.getLogger(__name__)


_TERMINAL_INVOCATION_STATUSES = frozenset(
    {"completed", "failed", "dismissed", "superseded", "abandoned"}
)
_DEFERRED_INVOCATION_STATUSES = frozenset({"pending_confirmation"})

BACKFILL_UNRESOLVED_OUTCOME = "backfill_unresolved"


@dataclass(frozen=True)
class PendingSkillExecutionResolution:
    skill_outcome: str
    classification: str
    reason: str
    invocation_status: str | None
    invocation_id: str | None
    capability_keys: list[str]
    deferred: bool = False


def _coerce_capability_keys(invocation: CapabilityInvocation | None) -> list[str]:
    if invocation is None:
        return []
    raw = str(invocation.capability_key or "").strip()
    return [raw] if raw else []


def classify_stale_pending_skill_execution(
    *,
    execution: SkillExecution,
    invocation: CapabilityInvocation | None,
) -> PendingSkillExecutionResolution:
    """Classify a stuck pending skill execution into a terminal outcome."""
    if invocation is not None:
        invocation_status = str(invocation.status or "").strip().lower()
        capability_keys = _coerce_capability_keys(invocation)
        invocation_id_str = str(invocation.id) if invocation.id else None

        if invocation_status in _DEFERRED_INVOCATION_STATUSES:
            return PendingSkillExecutionResolution(
                skill_outcome="pending",
                classification="deferred_to_pending_confirmation_resolver",
                reason=(
                    "Linked invocation is still pending_confirmation; "
                    "the pending_confirmation_resolution dispatcher owns this row."
                ),
                invocation_status=invocation_status,
                invocation_id=invocation_id_str,
                capability_keys=capability_keys,
                deferred=True,
            )

        if invocation_status in _TERMINAL_INVOCATION_STATUSES:
            return PendingSkillExecutionResolution(
                skill_outcome=invocation_status,
                classification="mirrored_from_invocation",
                reason=(
                    f"Linked invocation reached terminal status '{invocation_status}'; "
                    "skill execution outcome mirrored from invocation state."
                ),
                invocation_status=invocation_status,
                invocation_id=invocation_id_str,
                capability_keys=capability_keys,
            )

        return PendingSkillExecutionResolution(
            skill_outcome=BACKFILL_UNRESOLVED_OUTCOME,
            classification="invocation_non_terminal",
            reason=(
                f"Linked invocation is in non-terminal status '{invocation_status or 'unknown'}' "
                "past the resolution TTL; marking backfill_unresolved to avoid guessing."
            ),
            invocation_status=invocation_status or None,
            invocation_id=invocation_id_str,
            capability_keys=capability_keys,
        )

    return PendingSkillExecutionResolution(
        skill_outcome=BACKFILL_UNRESOLVED_OUTCOME,
        classification="no_bound_invocation",
        reason=(
            "Skill execution has no bound capability invocation past the resolution TTL; "
            "marking backfill_unresolved (denominator-excluded) to avoid backdated phantom signals."
        ),
        invocation_status=None,
        invocation_id=None,
        capability_keys=[],
    )


def _resolution_payload(resolution: PendingSkillExecutionResolution, *, resolved_at: datetime) -> dict[str, Any]:
    payload = asdict(resolution)
    payload["resolved_at"] = resolved_at.isoformat()
    payload["source"] = "pending_skill_execution_resolver"
    return payload


async def resolve_stale_pending_skill_execution(execution_id: UUID) -> dict[str, Any]:
    """Resolve a single stuck SkillExecution row by id."""
    async with get_async_session() as db:
        execution = (
            await db.execute(
                select(SkillExecution).where(SkillExecution.id == execution_id)
            )
        ).scalar_one_or_none()
        if execution is None:
            return {"processed": False, "reason": "not_found", "execution_id": str(execution_id)}
        if str(execution.outcome or "").strip().lower() != "pending":
            return {
                "processed": False,
                "reason": f"outcome={execution.outcome}",
                "execution_id": str(execution_id),
            }

        invocation: CapabilityInvocation | None = None
        if execution.invocation_id is not None:
            invocation = (
                await db.execute(
                    select(CapabilityInvocation).where(
                        CapabilityInvocation.id == execution.invocation_id
                    )
                )
            ).scalar_one_or_none()

        resolution = classify_stale_pending_skill_execution(
            execution=execution,
            invocation=invocation,
        )

        if resolution.deferred:
            return {
                "processed": False,
                "reason": resolution.classification,
                "execution_id": str(execution_id),
                "resolution": _resolution_payload(resolution, resolved_at=datetime.utcnow()),
            }

        invocation_uuid: UUID | None = None
        if resolution.invocation_id:
            try:
                invocation_uuid = UUID(resolution.invocation_id)
            except Exception:
                invocation_uuid = None

        await update_skill_execution_outcome(
            db,
            execution_id=execution.id,
            outcome=resolution.skill_outcome,
            capability_keys=resolution.capability_keys or None,
            invocation_id=invocation_uuid,
            commit=True,
        )

        return {
            "processed": True,
            "execution_id": str(execution.id),
            "resolution": _resolution_payload(resolution, resolved_at=datetime.utcnow()),
        }


async def count_stale_pending_skill_executions() -> int:
    ttl_hours = max(
        1,
        int(getattr(settings, "PENDING_SKILL_EXECUTION_RESOLUTION_TTL_HOURS", 24) or 24),
    )
    cutoff = datetime.utcnow() - timedelta(hours=ttl_hours)
    async with get_async_session() as db:
        result = await db.execute(
            select(func.count())
            .select_from(SkillExecution)
            .where(
                SkillExecution.outcome == "pending",
                SkillExecution.created_at <= cutoff,
            )
        )
        return int(result.scalar_one() or 0)


async def dispatch_stale_pending_skill_executions(batch_size: int | None = None) -> int:
    ttl_hours = max(
        1,
        int(getattr(settings, "PENDING_SKILL_EXECUTION_RESOLUTION_TTL_HOURS", 24) or 24),
    )
    cutoff = datetime.utcnow() - timedelta(hours=ttl_hours)
    limit = max(
        1,
        int(
            batch_size
            or getattr(settings, "PENDING_SKILL_EXECUTION_RESOLUTION_BATCH_SIZE", 50)
            or 50
        ),
    )
    async with get_async_session() as db:
        result = await db.execute(
            select(SkillExecution.id)
            .where(
                SkillExecution.outcome == "pending",
                SkillExecution.created_at <= cutoff,
            )
            .order_by(SkillExecution.created_at.asc())
            .limit(limit)
        )
        execution_ids = list(result.scalars().all())

    processed = 0
    for execution_id in execution_ids:
        try:
            outcome = await resolve_stale_pending_skill_execution(execution_id)
        except Exception:
            logger.warning(
                "Pending skill execution resolver failed for %s",
                execution_id,
                exc_info=True,
            )
            continue
        if outcome.get("processed"):
            processed += 1
    return processed


async def start_pending_skill_execution_resolution_dispatcher() -> None:
    poll_interval = max(
        10,
        int(
            getattr(settings, "PENDING_SKILL_EXECUTION_RESOLUTION_POLL_INTERVAL_SECONDS", 120)
            or 120
        ),
    )
    logger.info(
        "Pending skill execution resolution dispatcher starting (poll=%ss)",
        poll_interval,
    )
    while True:
        try:
            processed = await dispatch_stale_pending_skill_executions()
            if processed:
                logger.info(
                    "Pending skill execution resolution dispatcher processed %s row(s)",
                    processed,
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning(
                "Pending skill execution resolution dispatcher tick failed",
                exc_info=True,
            )
        await asyncio.sleep(poll_interval)
