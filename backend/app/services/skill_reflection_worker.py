"""
Skill Reflection Worker

Choreo-based durable worker that reflects on skill execution outcomes.

Flow:
1. skill_reflection.batch_due event triggers the reflect-on-skill-executions function
2. Loads all unprocessed SkillExecution rows (outcome settled, reflection pending)
3. Per execution: classifies the outcome and records a reflection result
4. Aggregates metrics across all skills touched in the batch
5. Creates PatternObservation records for skills with high correction/failure rates
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select

from app.core.database import get_async_session
from app.models.capability_invocation import CapabilityInvocation
from app.models.daily_memory import BusinessPattern, PatternObservation
from app.services.choreo_runtime import choreo
from app.services.skill_feedback import (
    compute_skill_metrics,
    get_pending_reflections,
    mark_reflected,
)

logger = logging.getLogger(__name__)


# ── Outcome classification helpers ───────────────────────────────────────────


def _classify_completed(execution: dict[str, Any]) -> dict[str, Any]:
    return {
        "classification": "success",
        "reason": "Skill produced correct tool_intent, user confirmed",
    }


def _classify_corrected(execution: dict[str, Any]) -> dict[str, Any]:
    correction_diff = execution.get("correction_diff") or {}
    changed_fields = list(correction_diff.keys())
    return {
        "classification": "partial_success",
        "reason": f"User corrected {len(changed_fields)} field(s) before confirming",
        "changed_fields": changed_fields,
        "correction_diff": correction_diff,
    }


def _classify_failed(execution: dict[str, Any]) -> dict[str, Any]:
    return {
        "classification": "failure",
        "reason": execution.get("error_detail") or "Capability execution failed",
    }


def _classify_no_tool_intent(execution: dict[str, Any]) -> dict[str, Any]:
    return {
        "classification": "skill_instruction_gap",
        "reason": "SKILL.md was not clear enough to produce a tool_intent",
    }


def _classify_dismissed(execution: dict[str, Any]) -> dict[str, Any]:
    return {
        "classification": "user_rejected",
        "reason": "User dismissed the suggested action",
    }


OUTCOME_CLASSIFIERS = {
    "completed": _classify_completed,
    "corrected": _classify_corrected,
    "failed": _classify_failed,
    "no_tool_intent": _classify_no_tool_intent,
    "dismissed": _classify_dismissed,
}


# ── Choreo function ──────────────────────────────────────────────────────────


@choreo.function(
    "reflect-on-skill-executions",
    trigger="skill_reflection.batch_due",
    retries=1,
    timeout=120,
    concurrency=2,
)
async def reflect_on_skill_executions(ctx, step):
    """Process a batch of skill executions: classify, reflect, aggregate, observe."""

    # ── Step 1: load-unprocessed ─────────────────────────────────────────

    async def _load_unprocessed():
        async with get_async_session() as db:
            rows = await get_pending_reflections(db, limit=50)
            return [
                {
                    "id": str(row.id),
                    "skill_id": row.skill_id,
                    "business_profile_id": str(row.business_profile_id),
                    "outcome": row.outcome,
                    "correction_diff": row.correction_diff,
                    "invocation_id": str(row.invocation_id) if row.invocation_id else None,
                }
                for row in rows
            ]

    executions = await step.run("load-unprocessed", _load_unprocessed)

    if not executions:
        return {"outcome": "completed", "reflected": 0, "reason": "no_pending_executions"}

    # ── Step 2: per-execution reflection ─────────────────────────────────

    reflected_count = 0
    skill_ids_in_batch: set[str] = set()
    business_profile_ids_in_batch: set[str] = set()

    for execution in executions:
        exec_id = execution["id"]
        skill_ids_in_batch.add(execution["skill_id"])
        business_profile_ids_in_batch.add(execution["business_profile_id"])

        async def _reflect(ex=execution):
            outcome = ex["outcome"]
            classifier = OUTCOME_CLASSIFIERS.get(outcome)
            if not classifier:
                return {
                    "classification": "unknown",
                    "reason": f"Unrecognized outcome: {outcome}",
                }

            # For failures, enrich with error from CapabilityInvocation
            if outcome == "failed" and ex.get("invocation_id"):
                async with get_async_session() as db:
                    inv_result = await db.execute(
                        select(CapabilityInvocation).where(
                            CapabilityInvocation.id == uuid.UUID(ex["invocation_id"])
                        )
                    )
                    inv = inv_result.scalar_one_or_none()
                    if inv and inv.error:
                        ex["error_detail"] = str(inv.error)[:500]

            classification = classifier(ex)

            # Persist the reflection
            async with get_async_session() as db:
                await mark_reflected(
                    db,
                    execution_id=uuid.UUID(ex["id"]),
                    reflection_result=classification,
                )
                await db.commit()

            return classification

        reflection = await step.run(f"reflect-{exec_id}", _reflect)
        if reflection:
            reflected_count += 1
            logger.debug(
                "Reflected execution %s: %s",
                exec_id,
                reflection.get("classification"),
            )

    # ── Step 3: aggregate-metrics ────────────────────────────────────────

    async def _aggregate_metrics():
        all_metrics: dict[str, Any] = {}
        async with get_async_session() as db:
            for skill_id in skill_ids_in_batch:
                metrics = await compute_skill_metrics(db, skill_id=skill_id)
                all_metrics.update(metrics)
        return all_metrics

    aggregated = await step.run("aggregate-metrics", _aggregate_metrics)

    # ── Step 4: write-observations ───────────────────────────────────────

    async def _write_observations():
        observations_written = 0
        now = datetime.utcnow()

        async with get_async_session() as db:
            for skill_id, metrics in aggregated.items():
                correction_rate = metrics.get("correction_rate", 0.0)
                failure_rate = metrics.get("failure_rate", 0.0)

                if correction_rate <= 0.3 and failure_rate <= 0.3:
                    continue

                # Determine which business profiles this skill belongs to
                # by looking at the executions in the current batch
                profile_ids = [
                    ex["business_profile_id"]
                    for ex in executions
                    if ex["skill_id"] == skill_id
                ]
                seen: set[str] = set()
                unique_profile_ids = []
                for pid in profile_ids:
                    if pid not in seen:
                        seen.add(pid)
                        unique_profile_ids.append(pid)

                for bp_id in unique_profile_ids:
                    # Build the observation reason
                    reasons = []
                    if correction_rate > 0.3:
                        reasons.append(
                            f"correction_rate={correction_rate:.0%}"
                        )
                    if failure_rate > 0.3:
                        reasons.append(
                            f"failure_rate={failure_rate:.0%}"
                        )

                    pattern_key = f"skill_quality:{skill_id}"
                    pattern_type = "skill_quality"

                    # Upsert the BusinessPattern
                    existing = (
                        await db.execute(
                            select(BusinessPattern).where(
                                BusinessPattern.business_profile_id == uuid.UUID(bp_id),
                                BusinessPattern.pattern_type == pattern_type,
                                BusinessPattern.pattern_key == pattern_key,
                            )
                        )
                    ).scalar_one_or_none()

                    if existing:
                        existing.confidence = max(correction_rate, failure_rate)
                        existing.evidence_count = metrics.get("total", 0)
                        existing.last_observed_at = now
                        existing.summary = (
                            f"Skill '{skill_id}' needs attention: {', '.join(reasons)}"
                        )
                        existing.payload = {
                            "skill_id": skill_id,
                            "metrics": metrics,
                        }
                        pattern = existing
                    else:
                        pattern = BusinessPattern(
                            business_profile_id=uuid.UUID(bp_id),
                            pattern_type=pattern_type,
                            pattern_key=pattern_key,
                            confidence=max(correction_rate, failure_rate),
                            summary=f"Skill '{skill_id}' needs attention: {', '.join(reasons)}",
                            active=True,
                            evidence_count=metrics.get("total", 0),
                            last_observed_at=now,
                            payload={
                                "skill_id": skill_id,
                                "metrics": metrics,
                            },
                        )
                        db.add(pattern)
                        await db.flush()

                    # Create a PatternObservation linked to the pattern
                    observation = PatternObservation(
                        pattern_id=pattern.id,
                        source_kind="skill_reflection",
                        source_id=f"batch:{now.isoformat()}:{skill_id}",
                        weight=max(correction_rate, failure_rate),
                        observed_at=now,
                        payload={
                            "skill_id": skill_id,
                            "correction_rate": correction_rate,
                            "failure_rate": failure_rate,
                            "total_executions": metrics.get("total", 0),
                        },
                    )
                    db.add(observation)
                    observations_written += 1

            await db.commit()
        return {"observations_written": observations_written}

    obs_result = await step.run("write-observations", _write_observations)

    return {
        "outcome": "completed",
        "reflected": reflected_count,
        "skills_aggregated": len(aggregated),
        "observations_written": obs_result.get("observations_written", 0),
    }


# ── Event emitter ────────────────────────────────────────────────────────────


async def emit_skill_reflection_event() -> None:
    """Emit the skill_reflection.batch_due event via Choreo.

    Call this from a scheduler or after a batch of skill executions settles.
    """
    await choreo.send(
        "skill_reflection.batch_due",
        {
            "triggered_at": datetime.utcnow().isoformat(),
        },
        idempotency_key=f"skill-reflection-batch:{uuid.uuid4().hex}",
    )
