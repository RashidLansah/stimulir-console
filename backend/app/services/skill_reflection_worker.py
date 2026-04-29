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

import asyncio
import logging
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select

from app.core.config import settings
from app.core.database import get_async_session
from app.models.skill_execution import SkillExecution
from app.models.capability_invocation import CapabilityInvocation
from app.models.daily_memory import BusinessPattern, PatternObservation
from app.services.adapter_promotion_service import (
    queue_business_pattern_generation,
    queue_skill_adaptation_generation,
)
from app.services.adaptive_execution_generation_worker import emit_adapter_generation_due
from app.services.choreo_runtime import choreo
from app.services.skill_evolution_worker import emit_skill_evolution_event
from app.services.skill_feedback import (
    compute_skill_metrics,
    get_pending_reflections,
    mark_reflected,
)
from app.services.workspace_peer_scheduler import select_workspace_peer_execution_plan

logger = logging.getLogger(__name__)

DEGRADATION_THRESHOLD = 0.3
ABANDONMENT_THRESHOLD = 0.5
STABLE_SUCCESS_MIN_EXECUTIONS = 3
STABLE_SUCCESS_MIN_SUCCESS_RATE = 0.8
STABLE_SUCCESS_MIN_COMPLETED_RATE = 0.6
STABLE_SUCCESS_MAX_CORRECTION_RATE = 0.2
STABLE_SUCCESS_MAX_FAILURE_RATE = 0.1
STABLE_SUCCESS_MAX_NO_INTENT_RATE = 0.1
STABLE_SUCCESS_MAX_ABANDONMENT_RATE = 0.2


# ── Outcome classification helpers ───────────────────────────────────────────


def _classify_completed(execution: dict[str, Any]) -> dict[str, Any]:
    reason = str(execution.get("resolution_reason") or "").strip() or "Skill outcome resolved successfully"
    return {
        "classification": "success",
        "reason": reason,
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


def _classify_abandoned(execution: dict[str, Any]) -> dict[str, Any]:
    return {
        "classification": "friction",
        "reason": str(execution.get("resolution_reason") or "User never returned to the pending confirmation before TTL expiry."),
    }


def _classify_superseded(execution: dict[str, Any]) -> dict[str, Any]:
    return {
        "classification": "context_shift",
        "reason": str(execution.get("resolution_reason") or "User moved to a different request before confirming the suggestion."),
    }


def _classify_backfill_unresolved(execution: dict[str, Any]) -> dict[str, Any]:
    return {
        "classification": "historical_backfill",
        "reason": str(
            execution.get("resolution_reason")
            or "Historical pending skill execution could not be confidently reconstructed; draining it from the reflection backlog without creating a learning signal."
        ),
    }


OUTCOME_CLASSIFIERS = {
    "completed": _classify_completed,
    "corrected": _classify_corrected,
    "failed": _classify_failed,
    "no_tool_intent": _classify_no_tool_intent,
    "dismissed": _classify_dismissed,
    "abandoned": _classify_abandoned,
    "superseded": _classify_superseded,
    "backfill_unresolved": _classify_backfill_unresolved,
}


def _metrics_float(metrics: dict[str, Any], key: str) -> float:
    try:
        return float(metrics.get(key) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _metrics_int(metrics: dict[str, Any], key: str) -> int:
    try:
        return int(metrics.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def promotion_signal(metrics: dict[str, Any]) -> dict[str, Any]:
    """Public wrapper around the degradation/stable-success classifier.

    Used by the periodic degraded-skill rechecker so it stays consistent with
    the in-batch reflection promotion logic.
    """
    return _promotion_signal(metrics)


def _promotion_signal(metrics: dict[str, Any]) -> dict[str, Any]:
    total = max(_metrics_int(metrics, "total"), 0)
    completed = max(_metrics_int(metrics, "completed"), 0)
    success_rate = _metrics_float(metrics, "success_rate")
    correction_rate = _metrics_float(metrics, "correction_rate")
    failure_rate = _metrics_float(metrics, "failure_rate")
    no_intent_rate = _metrics_float(metrics, "no_intent_rate")
    abandoned_rate = _metrics_float(metrics, "abandoned_rate")
    completed_rate = (completed / total) if total > 0 else 0.0

    degraded_reasons: list[str] = []
    if correction_rate > DEGRADATION_THRESHOLD:
        degraded_reasons.append(f"corrections {correction_rate:.0%}")
    if failure_rate > DEGRADATION_THRESHOLD:
        degraded_reasons.append(f"failures {failure_rate:.0%}")
    if no_intent_rate > DEGRADATION_THRESHOLD:
        degraded_reasons.append(f"no tool intent {no_intent_rate:.0%}")
    if abandoned_rate > ABANDONMENT_THRESHOLD:
        degraded_reasons.append(f"abandoned confirmations {abandoned_rate:.0%}")

    stable_success_reasons: list[str] = []
    stable_success = (
        total >= STABLE_SUCCESS_MIN_EXECUTIONS
        and success_rate >= STABLE_SUCCESS_MIN_SUCCESS_RATE
        and completed_rate >= STABLE_SUCCESS_MIN_COMPLETED_RATE
        and correction_rate <= STABLE_SUCCESS_MAX_CORRECTION_RATE
        and failure_rate <= STABLE_SUCCESS_MAX_FAILURE_RATE
        and no_intent_rate <= STABLE_SUCCESS_MAX_NO_INTENT_RATE
        and abandoned_rate <= STABLE_SUCCESS_MAX_ABANDONMENT_RATE
    )
    if stable_success:
        stable_success_reasons = [
            f"success {success_rate:.0%}",
            f"clean completions {completed_rate:.0%}",
        ]

    return {
        "degraded": bool(degraded_reasons),
        "degraded_reasons": degraded_reasons,
        "stable_success": stable_success,
        "stable_success_reasons": stable_success_reasons,
        "total": total,
        "completed": completed,
        "completed_rate": completed_rate,
        "success_rate": success_rate,
        "correction_rate": correction_rate,
        "failure_rate": failure_rate,
        "no_intent_rate": no_intent_rate,
        "abandoned_rate": abandoned_rate,
    }


async def _queue_adaptive_promotions(
    db,
    *,
    executions: list[dict[str, Any]],
    aggregated: dict[str, Any],
) -> dict[str, Any]:
    base_model_id = str(getattr(settings, "ADAPTIVE_EXECUTION_BASE_MODEL_ID", "") or "").strip()
    if not base_model_id:
        return {"jobs_created": 0, "job_ids": []}

    skill_pairs_to_promote: set[tuple[str, str]] = set()
    affected_businesses: set[str] = set()
    for skill_id, metrics in aggregated.items():
        signal = _promotion_signal(metrics)
        if not signal["degraded"] and not signal["stable_success"]:
            continue
        for execution in executions:
            if execution["skill_id"] != skill_id:
                continue
            business_profile_id = str(execution["business_profile_id"])
            if signal["degraded"]:
                affected_businesses.add(business_profile_id)
                skill_pairs_to_promote.add((business_profile_id, skill_id))
                continue
            if execution.get("outcome") in {"completed", "corrected"}:
                affected_businesses.add(business_profile_id)
                skill_pairs_to_promote.add((business_profile_id, skill_id))

    adapter_ready_businesses: set[str] = set()
    platform_model_mode = str(
        getattr(settings, "ADAPTIVE_EXECUTION_DEFAULT_PLATFORM_MODEL_MODE", "") or "d2l_chain"
    ).strip()
    for business_profile_id in sorted(affected_businesses):
        peer_plan = await select_workspace_peer_execution_plan(
            db,
            business_profile_id=uuid.UUID(business_profile_id),
            platform_model_mode=platform_model_mode,
        )
        if peer_plan is None:
            logger.debug(
                "Adaptive promotion skipped for business=%s: no adapter-ready peer",
                business_profile_id,
            )
            continue
        adapter_ready_businesses.add(business_profile_id)

    job_ids: list[str] = []
    for business_profile_id in sorted(adapter_ready_businesses):
        try:
            _, job = await queue_business_pattern_generation(
                db,
                business_profile_id=uuid.UUID(business_profile_id),
                base_model_id=base_model_id,
                trigger_kind="reflection",
            )
            job_ids.append(str(job.id))
        except ValueError as exc:
            logger.debug(
                "Adaptive business-pattern promotion skipped for %s: %s",
                business_profile_id,
                exc,
            )

    for business_profile_id, skill_id in sorted(skill_pairs_to_promote):
        if business_profile_id not in adapter_ready_businesses:
            continue
        try:
            _, job = await queue_skill_adaptation_generation(
                db,
                business_profile_id=uuid.UUID(business_profile_id),
                skill_id=skill_id,
                base_model_id=base_model_id,
                trigger_kind="reflection",
            )
            job_ids.append(str(job.id))
        except ValueError as exc:
            logger.debug(
                "Adaptive skill promotion skipped for business=%s skill=%s: %s",
                business_profile_id,
                skill_id,
                exc,
            )

    return {
        "jobs_created": len(job_ids),
        "job_ids": job_ids,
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

            if ex.get("invocation_id"):
                async with get_async_session() as db:
                    inv_result = await db.execute(
                        select(CapabilityInvocation).where(
                            CapabilityInvocation.id == uuid.UUID(ex["invocation_id"])
                        )
                    )
                    inv = inv_result.scalar_one_or_none()
                    if inv and inv.error:
                        ex["error_detail"] = str(inv.error)[:500]
                    if inv and isinstance(inv.result, dict):
                        resolution = dict(inv.result.get("resolution") or {})
                        if resolution:
                            ex["resolution_reason"] = str(resolution.get("reason") or "").strip() or None
                            ex["resolution_classification"] = (
                                str(resolution.get("classification") or "").strip() or None
                            )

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
        promotion_summary = {"jobs_created": 0, "job_ids": []}
        now = datetime.utcnow()

        async with get_async_session() as db:
            for skill_id, metrics in aggregated.items():
                signal = _promotion_signal(metrics)
                correction_rate = signal["correction_rate"]
                failure_rate = signal["failure_rate"]
                no_intent_rate = signal["no_intent_rate"]
                abandoned_rate = signal["abandoned_rate"]

                if not signal["degraded"] and not signal["stable_success"]:
                    continue

                # Determine which business profiles this skill belongs to
                # by looking at the executions in the current batch
                profile_ids = []
                for ex in executions:
                    if ex["skill_id"] != skill_id:
                        continue
                    if signal["stable_success"] and ex.get("outcome") not in {"completed", "corrected"}:
                        continue
                    profile_ids.append(ex["business_profile_id"])
                seen: set[str] = set()
                unique_profile_ids = []
                for pid in profile_ids:
                    if pid not in seen:
                        seen.add(pid)
                        unique_profile_ids.append(pid)
                if not unique_profile_ids:
                    continue

                for bp_id in unique_profile_ids:
                    if signal["degraded"]:
                        reasons = list(signal["degraded_reasons"])
                        pattern_key = f"skill_quality:{skill_id}"
                        pattern_type = "skill_quality"
                        summary = (
                            f"Skill '{skill_id}' needs attention: {', '.join(reasons)}"
                        )
                        pattern_payload = {
                            "skill_id": skill_id,
                            "signal": "degraded",
                            "metrics": metrics,
                        }
                        observation_payload = {
                            "skill_id": skill_id,
                            "signal": "degraded",
                            "correction_rate": correction_rate,
                            "failure_rate": failure_rate,
                            "no_intent_rate": no_intent_rate,
                            "abandoned_rate": abandoned_rate,
                            "total_executions": metrics.get("total", 0),
                        }
                    else:
                        reasons = list(signal["stable_success_reasons"])
                        pattern_key = skill_id
                        pattern_type = "successful_workflow"
                        summary = (
                            f"Skill '{skill_id}' is a stable successful workflow for this business: "
                            f"{', '.join(reasons)}"
                        )
                        pattern_payload = {
                            "skill_id": skill_id,
                            "signal": "stable_success",
                            "metrics": metrics,
                        }
                        observation_payload = {
                            "skill_id": skill_id,
                            "signal": "stable_success",
                            "success_rate": signal["success_rate"],
                            "completed_rate": signal["completed_rate"],
                            "correction_rate": correction_rate,
                            "failure_rate": failure_rate,
                            "no_intent_rate": no_intent_rate,
                            "abandoned_rate": abandoned_rate,
                            "total_executions": metrics.get("total", 0),
                        }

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
                        existing.confidence = max(
                                correction_rate,
                                failure_rate,
                                no_intent_rate,
                                abandoned_rate,
                                signal["success_rate"],
                                signal["completed_rate"],
                            )
                        existing.evidence_count = metrics.get("total", 0)
                        existing.last_observed_at = now
                        existing.summary = summary
                        existing.payload = pattern_payload
                        pattern = existing
                    else:
                        pattern = BusinessPattern(
                            business_profile_id=uuid.UUID(bp_id),
                            pattern_type=pattern_type,
                            pattern_key=pattern_key,
                            confidence=max(
                                correction_rate,
                                failure_rate,
                                no_intent_rate,
                                abandoned_rate,
                                signal["success_rate"],
                                signal["completed_rate"],
                            ),
                            summary=summary,
                            active=True,
                            evidence_count=metrics.get("total", 0),
                            last_observed_at=now,
                            payload=pattern_payload,
                        )
                        db.add(pattern)
                        await db.flush()

                    # Create a PatternObservation linked to the pattern
                    observation = PatternObservation(
                        pattern_id=pattern.id,
                        source_kind="skill_reflection",
                        source_id=f"batch:{now.isoformat()}:{skill_id}",
                        weight=max(
                            correction_rate,
                            failure_rate,
                            no_intent_rate,
                            abandoned_rate,
                            signal["success_rate"],
                            signal["completed_rate"],
                        ),
                        observed_at=now,
                        payload=observation_payload,
                    )
                    db.add(observation)
                    observations_written += 1

            promotion_summary = await _queue_adaptive_promotions(
                db,
                executions=executions,
                aggregated=aggregated,
            )
            await db.commit()
        return {
            "observations_written": observations_written,
            "promotion_summary": promotion_summary,
        }

    obs_result = await step.run("write-observations", _write_observations)
    for job_id in (obs_result.get("promotion_summary") or {}).get("job_ids", []):
        try:
            await emit_adapter_generation_due(job_id=uuid.UUID(str(job_id)))
        except Exception:
            logger.warning("Failed to emit adaptive execution generation event for job %s", job_id, exc_info=True)
    if reflected_count > 0:
        try:
            await emit_skill_evolution_event()
        except Exception:
            logger.warning("Failed to emit skill evolution event after reflection batch", exc_info=True)

    return {
        "outcome": "completed",
        "reflected": reflected_count,
        "skills_aggregated": len(aggregated),
        "observations_written": obs_result.get("observations_written", 0),
        "adaptive_generation_jobs": (obs_result.get("promotion_summary") or {}).get("jobs_created", 0),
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


async def count_pending_skill_reflections() -> int:
    async with get_async_session() as db:
        result = await db.execute(
            select(func.count())
            .select_from(SkillExecution)
            .where(
                SkillExecution.reflection_status == "pending",
                SkillExecution.outcome != "pending",
            )
        )
        return int(result.scalar_one() or 0)


async def start_skill_feedback_dispatcher() -> None:
    poll_interval = max(
        10,
        int(getattr(settings, "SKILL_FEEDBACK_DISPATCH_INTERVAL_SECONDS", 30) or 30),
    )
    logger.info("Skill feedback dispatcher starting (poll=%ss)", poll_interval)
    while True:
        try:
            pending = await count_pending_skill_reflections()
            if pending > 0:
                await emit_skill_reflection_event()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Skill feedback dispatcher tick failed", exc_info=True)
        await asyncio.sleep(poll_interval)
