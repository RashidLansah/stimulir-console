from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.adaptive_execution import AdapterGenerationJob, AdapterGenerationJobStatus
from app.models.skill_execution import SkillExecution
from app.services.hybrie_d2l_client import resolve_peer_hybrie_base_url
from app.services.skill_feedback import compute_skill_metrics
from app.services.workspace_peer_scheduler import select_workspace_peer_execution_plan


DEGRADATION_THRESHOLD = 0.3


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _rate(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _job_payload(job: AdapterGenerationJob | None) -> dict[str, Any] | None:
    if not job:
        return None
    return {
        "id": str(job.id),
        "scope_type": job.scope_type,
        "scope_key": job.scope_key,
        "base_skill_id": job.base_skill_id,
        "status": job.status,
        "trigger_kind": job.trigger_kind,
        "created_at": _iso(job.created_at),
        "started_at": _iso(job.started_at),
        "completed_at": _iso(job.completed_at),
        "error_message": job.error_message,
    }


def _running_job_reference_time(job: AdapterGenerationJob) -> datetime | None:
    return job.started_at or job.created_at


def _is_running_job_stale(
    job: AdapterGenerationJob | None,
    *,
    now: datetime | None = None,
    timeout_seconds: int | None = None,
) -> bool:
    if job is None:
        return False
    reference_time = _running_job_reference_time(job)
    if reference_time is None:
        return False
    effective_timeout = max(
        60,
        int(timeout_seconds or getattr(settings, "ADAPTIVE_EXECUTION_GENERATION_TIMEOUT_SECONDS", 1200) or 1200),
    )
    return reference_time <= (now or datetime.utcnow()) - timedelta(seconds=effective_timeout)


def _failed_job_retry_payload(
    *,
    latest_failed_job: AdapterGenerationJob | None,
    failed_retryable_count: int,
    failed_expired_count: int,
    now: datetime | None = None,
) -> dict[str, Any]:
    ttl_hours = max(1, int(getattr(settings, "ADAPTIVE_EXECUTION_FAILED_RETRY_TTL_HOURS", 24) or 24))
    latest_failed = _job_payload(latest_failed_job)
    retry_expires_at: datetime | None = None
    retry_expired = False
    hours_remaining = 0.0

    if latest_failed_job is not None and latest_failed_job.created_at is not None:
        current_time = now or datetime.utcnow()
        retry_expires_at = latest_failed_job.created_at + timedelta(hours=ttl_hours)
        remaining_seconds = (retry_expires_at - current_time).total_seconds()
        hours_remaining = max(0.0, remaining_seconds / 3600.0)
        retry_expired = remaining_seconds <= 0

    return {
        "ttl_hours": ttl_hours,
        "retryable_count": int(failed_retryable_count or 0),
        "expired_count": int(failed_expired_count or 0),
        "latest_failed": latest_failed,
        "retry_expires_at": _iso(retry_expires_at),
        "retry_expired": retry_expired,
        "hours_remaining": hours_remaining,
    }


def _degradation_reasons(metrics: dict[str, Any]) -> list[str]:
    reasons: list[str] = []
    correction_rate = _rate(metrics.get("correction_rate"))
    failure_rate = _rate(metrics.get("failure_rate"))
    no_intent_rate = _rate(metrics.get("no_intent_rate"))
    if correction_rate > DEGRADATION_THRESHOLD:
        reasons.append(f"corrections {correction_rate:.0%}")
    if failure_rate > DEGRADATION_THRESHOLD:
        reasons.append(f"failures {failure_rate:.0%}")
    if no_intent_rate > DEGRADATION_THRESHOLD:
        reasons.append(f"no tool intent {no_intent_rate:.0%}")
    return reasons


def _hard_failure_blocker(
    job: AdapterGenerationJob | None,
    *,
    active_job_present: bool = False,
) -> str | None:
    if active_job_present:
        return None
    if job is None:
        return None
    message = str(job.error_message or "").strip().lower()
    if "native adapter checkpoint is not configured" in message:
        return "Adaptive Compute peer is admitted, but its native adapter checkpoint is not configured."
    return None


def _peer_connectivity_blocker(
    *,
    peer_selected: bool,
    direct_peer_reachable: bool,
    active_job_present: bool = False,
) -> str | None:
    if active_job_present:
        return None
    if peer_selected and not direct_peer_reachable:
        return "Adaptive Compute peer is admitted, but its HybrIE inference API is unreachable."
    return None


def _status_and_blocker(
    *,
    dispatcher_enabled: bool,
    adaptive_compute_ready: bool,
    base_model_id: str,
    pending_reflections: int,
    pending_skill_executions: int,
    degraded_count: int,
    queued_jobs: int,
    running_jobs: int,
    total_signals: int,
) -> tuple[str, str | None]:
    if not dispatcher_enabled:
        return "blocked", "Skill feedback dispatcher is disabled."
    if not base_model_id:
        return "blocked", "Adaptive base model is not configured."
    if not adaptive_compute_ready:
        return "blocked", "No adapter-ready Adaptive Compute peer is currently admitted."
    if running_jobs > 0:
        return "running", "Adapter generation is currently running."
    if queued_jobs > 0:
        return "queued", "Adapter generation jobs are queued."
    if pending_reflections > 0:
        return "reflecting", f"{pending_reflections} skill execution(s) are waiting for reflection."
    if pending_skill_executions > 0:
        return "observing", f"{pending_skill_executions} matched skill execution(s) are still pending terminal outcome resolution."
    if degraded_count > 0:
        return "ready", "Degraded skills are detected; automatic retry is waiting for the next adapter sweep."
    if total_signals == 0:
        return "observing", "No skill feedback signals have been recorded yet."
    return "observing", None


async def build_adaptive_reflection_status(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
) -> dict[str, Any]:
    """Build the status contract for the adaptive reflection loop."""
    base_model_id = str(getattr(settings, "ADAPTIVE_EXECUTION_BASE_MODEL_ID", "") or "").strip()
    platform_model_mode = str(
        getattr(settings, "ADAPTIVE_EXECUTION_DEFAULT_PLATFORM_MODEL_MODE", "") or "d2l_chain"
    ).strip()
    dispatcher_enabled = bool(getattr(settings, "SKILL_FEEDBACK_DISPATCHER_ENABLED", True))

    peer_plan = await select_workspace_peer_execution_plan(
        db,
        business_profile_id=business_profile_id,
        platform_model_mode=platform_model_mode,
    )
    total_signals = int(
        (
            await db.execute(
                select(func.count(SkillExecution.id)).where(
                    SkillExecution.business_profile_id == business_profile_id
                )
            )
        ).scalar()
        or 0
    )
    pending_skill_executions = int(
        (
            await db.execute(
                select(func.count(SkillExecution.id)).where(
                    SkillExecution.business_profile_id == business_profile_id,
                    SkillExecution.outcome == "pending",
                )
            )
        ).scalar()
        or 0
    )
    pending_reflections = int(
        (
            await db.execute(
                select(func.count(SkillExecution.id)).where(
                    SkillExecution.business_profile_id == business_profile_id,
                    SkillExecution.reflection_status == "pending",
                    SkillExecution.outcome != "pending",
                )
            )
        ).scalar()
        or 0
    )

    recent_result = await db.execute(
        select(SkillExecution)
        .where(SkillExecution.business_profile_id == business_profile_id)
        .order_by(SkillExecution.created_at.desc())
        .limit(5)
    )
    recent_signals = [
        {
            "id": str(row.id),
            "skill_id": row.skill_id,
            "outcome": row.outcome,
            "reflection_status": row.reflection_status,
            "ops_domain": row.ops_domain,
            "created_at": _iso(row.created_at),
            "reflected_at": _iso(row.reflected_at),
        }
        for row in recent_result.scalars().all()
    ]

    metrics_by_skill = await compute_skill_metrics(
        db,
        business_profile_id=business_profile_id,
        since_days=30,
    )
    degraded_skills = []
    for skill_id, metrics in metrics_by_skill.items():
        reasons = _degradation_reasons(metrics)
        if not reasons:
            continue
        degradation_score = max(
            _rate(metrics.get("correction_rate")),
            _rate(metrics.get("failure_rate")),
            _rate(metrics.get("no_intent_rate")),
        )
        degraded_skills.append(
            {
                "skill_id": skill_id,
                "total": int(metrics.get("total") or 0),
                "score": degradation_score,
                "success_rate": _rate(metrics.get("success_rate")),
                "correction_rate": _rate(metrics.get("correction_rate")),
                "failure_rate": _rate(metrics.get("failure_rate")),
                "no_intent_rate": _rate(metrics.get("no_intent_rate")),
                "reasons": reasons,
            }
        )
    degraded_skills.sort(key=lambda item: item["score"], reverse=True)

    job_count_rows = await db.execute(
        select(AdapterGenerationJob.status, func.count(AdapterGenerationJob.id))
        .where(AdapterGenerationJob.business_profile_id == business_profile_id)
        .group_by(AdapterGenerationJob.status)
    )
    job_counts = {status.value: 0 for status in AdapterGenerationJobStatus}
    for status, count in job_count_rows.all():
        job_counts[str(status)] = int(count or 0)

    latest_job_result = await db.execute(
        select(AdapterGenerationJob)
        .where(AdapterGenerationJob.business_profile_id == business_profile_id)
        .order_by(AdapterGenerationJob.created_at.desc())
        .limit(1)
    )
    latest_job = latest_job_result.scalar_one_or_none()
    latest_failed_job_result = await db.execute(
        select(AdapterGenerationJob)
        .where(
            AdapterGenerationJob.business_profile_id == business_profile_id,
            AdapterGenerationJob.status == AdapterGenerationJobStatus.FAILED.value,
        )
        .order_by(AdapterGenerationJob.created_at.desc())
        .limit(1)
    )
    latest_failed_job = latest_failed_job_result.scalar_one_or_none()
    running_timeout_seconds = max(
        60,
        int(getattr(settings, "ADAPTIVE_EXECUTION_GENERATION_TIMEOUT_SECONDS", 1200) or 1200),
    )
    running_cutoff = datetime.utcnow() - timedelta(seconds=running_timeout_seconds)
    active_running_count = int(
        (
            await db.execute(
                select(func.count(AdapterGenerationJob.id)).where(
                    AdapterGenerationJob.business_profile_id == business_profile_id,
                    AdapterGenerationJob.status == AdapterGenerationJobStatus.RUNNING.value,
                    or_(
                        and_(
                            AdapterGenerationJob.started_at.is_not(None),
                            AdapterGenerationJob.started_at > running_cutoff,
                        ),
                        and_(
                            AdapterGenerationJob.started_at.is_(None),
                            AdapterGenerationJob.created_at > running_cutoff,
                        ),
                    ),
                )
            )
        ).scalar()
        or 0
    )
    stalled_running_count = int(
        (
            await db.execute(
                select(func.count(AdapterGenerationJob.id)).where(
                    AdapterGenerationJob.business_profile_id == business_profile_id,
                    AdapterGenerationJob.status == AdapterGenerationJobStatus.RUNNING.value,
                    or_(
                        and_(
                            AdapterGenerationJob.started_at.is_not(None),
                            AdapterGenerationJob.started_at <= running_cutoff,
                        ),
                        and_(
                            AdapterGenerationJob.started_at.is_(None),
                            AdapterGenerationJob.created_at <= running_cutoff,
                        ),
                    ),
                )
            )
        ).scalar()
        or 0
    )
    active_job_result = await db.execute(
        select(AdapterGenerationJob)
        .where(
            AdapterGenerationJob.business_profile_id == business_profile_id,
            or_(
                AdapterGenerationJob.status == AdapterGenerationJobStatus.QUEUED.value,
                and_(
                    AdapterGenerationJob.status == AdapterGenerationJobStatus.RUNNING.value,
                    or_(
                        and_(
                            AdapterGenerationJob.started_at.is_not(None),
                            AdapterGenerationJob.started_at > running_cutoff,
                        ),
                        and_(
                            AdapterGenerationJob.started_at.is_(None),
                            AdapterGenerationJob.created_at > running_cutoff,
                        ),
                    ),
                ),
            ),
        )
        .order_by(AdapterGenerationJob.created_at.desc())
        .limit(1)
    )
    active_job = active_job_result.scalar_one_or_none()
    failed_retry_ttl_hours = max(
        1,
        int(getattr(settings, "ADAPTIVE_EXECUTION_FAILED_RETRY_TTL_HOURS", 24) or 24),
    )
    failed_retry_cutoff = datetime.utcnow() - timedelta(hours=failed_retry_ttl_hours)
    failed_retryable_count = int(
        (
            await db.execute(
                select(func.count(AdapterGenerationJob.id)).where(
                    AdapterGenerationJob.business_profile_id == business_profile_id,
                    AdapterGenerationJob.status == AdapterGenerationJobStatus.FAILED.value,
                    AdapterGenerationJob.created_at > failed_retry_cutoff,
                )
            )
        ).scalar()
        or 0
    )
    failed_expired_count = int(
        (
            await db.execute(
                select(func.count(AdapterGenerationJob.id)).where(
                    AdapterGenerationJob.business_profile_id == business_profile_id,
                    AdapterGenerationJob.status == AdapterGenerationJobStatus.FAILED.value,
                    AdapterGenerationJob.created_at <= failed_retry_cutoff,
                )
            )
        ).scalar()
        or 0
    )

    queued_jobs = int(job_counts.get(AdapterGenerationJobStatus.QUEUED.value, 0))
    running_jobs = active_running_count
    active_job_present = active_job is not None
    direct_peer_base_url = None
    if peer_plan is not None:
        direct_peer_base_url = await resolve_peer_hybrie_base_url(
            peer_id=peer_plan.peer_id,
            timeout_seconds=1.5,
        )
    direct_peer_reachable = direct_peer_base_url is not None
    adaptive_compute_ready = peer_plan is not None and (direct_peer_reachable or active_job_present)
    status, blocker = _status_and_blocker(
        dispatcher_enabled=dispatcher_enabled,
        adaptive_compute_ready=adaptive_compute_ready,
        base_model_id=base_model_id,
        pending_reflections=pending_reflections,
        pending_skill_executions=pending_skill_executions,
        degraded_count=len(degraded_skills),
        queued_jobs=queued_jobs,
        running_jobs=running_jobs,
        total_signals=total_signals,
    )
    peer_connectivity_blocker = _peer_connectivity_blocker(
        peer_selected=peer_plan is not None,
        direct_peer_reachable=direct_peer_reachable,
        active_job_present=active_job_present,
    )
    if peer_connectivity_blocker:
        status = "blocked"
        blocker = peer_connectivity_blocker
    if not peer_connectivity_blocker and queued_jobs == 0 and running_jobs == 0:
        hard_failure_blocker = _hard_failure_blocker(
            latest_failed_job,
            active_job_present=active_job_present,
        )
        if hard_failure_blocker:
            status = "blocked"
            blocker = hard_failure_blocker
    if stalled_running_count > 0 and running_jobs == 0:
        stale_suffix = f"{stalled_running_count} adapter generation job(s) appear stalled."
        blocker = f"{blocker} {stale_suffix}".strip() if blocker else stale_suffix

    return {
        "status": status,
        "blocker": blocker,
        "dispatcher_enabled": dispatcher_enabled,
        "adaptive_execution_flag": bool(getattr(settings, "ADAPTIVE_EXECUTION_ENABLED", False)),
        "adaptive_compute_ready": adaptive_compute_ready,
        "platform_model_mode": platform_model_mode,
        "base_model_id": base_model_id or None,
        "peer": peer_plan.as_metadata() if peer_plan else None,
        "pending_reflections": pending_reflections,
        "pending_skill_executions": pending_skill_executions,
        "total_signals": total_signals,
        "degraded_skills": degraded_skills[:5],
        "adapter_jobs": {
            **job_counts,
            "running": running_jobs,
            "stalled_running": stalled_running_count,
            "active": _job_payload(active_job),
            "latest": _job_payload(latest_job),
            "latest_failed": _job_payload(latest_failed_job),
            "failure_retry": _failed_job_retry_payload(
                latest_failed_job=latest_failed_job,
                failed_retryable_count=failed_retryable_count,
                failed_expired_count=failed_expired_count,
            ),
        },
        "recent_signals": recent_signals,
    }
