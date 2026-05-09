from __future__ import annotations

from typing import Any, Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.task import Task
from app.services.audit_mode import resolve_audit_mode_for_new_task


def growth_worker_type_to_task_type(growth_task_type: str) -> str:
    """Map GrowthWorkerTask.task_type into Task.task_type (string field)."""
    tt = (growth_task_type or "").strip().lower()
    mapping = {
        "radar_scan": "growth_radar_scan",
        "adhoc_radar_search": "growth_radar_scan",
        "research_company": "growth_signal_research",
        "company_research": "growth_signal_research",  # back-compat alias
        "lead_enrichment": "growth_lead_enrichment",
        "experiment_run": "growth_experiment_run",
        # Keep generic names for now; Context Studio is the artifact system of record.
        "artifact_generation": "growth_artifact_generation",
        "signal_analysis": "growth_signal_analysis",
    }
    if tt in mapping:
        return mapping[tt]
    if not tt:
        return "growth_task"
    return f"growth_{tt}"


def growth_worker_status_to_task_status(growth_status: str) -> str:
    """Map GrowthTaskStatus into Task.status."""
    s = (growth_status or "").strip().lower()
    if s in ("pending",):
        return "pending"
    if s in ("leased", "running", "processing", "in_progress"):
        return "leased"
    if s in ("completed", "done", "success"):
        return "approved"
    if s in ("failed", "error"):
        return "failed"
    if s in ("cancelled", "canceled"):
        return "rejected"
    return "pending"


async def _get_task(db: AsyncSession, task_id: UUID) -> Optional[Task]:
    result = await db.execute(select(Task).where(Task.id == task_id))
    return result.scalar_one_or_none()


async def ensure_growth_ops_task(
    db: AsyncSession,
    *,
    business_profile_id: Optional[UUID],
    growth_worker_task_id: UUID,
    growth_task_type: str,
    growth_status: str,
    platform: Optional[str] = None,
    prompt_name: Optional[str] = None,
    topic_id: Optional[UUID] = None,
    lead_id: Optional[UUID] = None,
    signal_id: Optional[UUID] = None,
    experiment_id: Optional[UUID] = None,
    config: Optional[dict[str, Any]] = None,
) -> Optional[UUID]:
    """
    Create or update a Task row representing this GrowthWorkerTask.

    Returns the Task.id when created/updated, otherwise None (when business_profile_id is missing).
    """
    if not business_profile_id:
        return None

    cfg = dict(config or {})
    existing_task_id: Optional[UUID] = None
    raw_existing = cfg.get("ops_task_id")
    if isinstance(raw_existing, str):
        try:
            existing_task_id = UUID(raw_existing)
        except Exception:
            existing_task_id = None

    mapped_status = growth_worker_status_to_task_status(growth_status)
    mapped_type = growth_worker_type_to_task_type(growth_task_type)
    summary_bits = [mapped_type.replace("_", " ").title()]
    if platform:
        summary_bits.append(platform)
    if prompt_name:
        summary_bits.append(prompt_name)
    summary = " · ".join(summary_bits)

    extracted_data: dict[str, Any] = {
        "domain": "growth_ops",
        "growth_worker_task_id": str(growth_worker_task_id),
        "growth_task_type": growth_task_type,
        "platform": platform,
        "prompt_name": prompt_name,
        "topic_id": str(topic_id) if topic_id else None,
        "lead_id": str(lead_id) if lead_id else None,
        "signal_id": str(signal_id) if signal_id else None,
        "experiment_id": str(experiment_id) if experiment_id else None,
    }
    extracted_data = {k: v for k, v in extracted_data.items() if v is not None}

    if existing_task_id:
        task = await _get_task(db, existing_task_id)
        if task:
            task.status = mapped_status
            task.summary = summary
            task.task_type = mapped_type
            task.business_profile_id = business_profile_id
            existing = dict(task.extracted_data or {})
            existing.update(extracted_data)
            task.extracted_data = existing
            tags = list(task.tags or [])
            if "growth_ops" not in tags:
                tags.append("growth_ops")
            task.tags = tags
            await db.flush()
            return task.id

    task = Task(
        audit_mode_preference=await resolve_audit_mode_for_new_task(
            db,
            business_profile_id,
            "growth",
        ),
        task_type=mapped_type,
        summary=summary,
        status=mapped_status,
        confidence_score=None,
        extracted_data=extracted_data,
        business_profile_id=business_profile_id,
        tags=["growth_ops"],
    )
    db.add(task)
    await db.flush()
    return task.id
