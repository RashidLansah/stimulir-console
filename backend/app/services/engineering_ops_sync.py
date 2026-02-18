from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.engineering_ops import EngineeringOpsLink
from app.models.task import Task
from app.services.ops_outbox import enqueue_ops_outbox_event


def _is_engineering_linear_task(task: Task) -> bool:
    tt = str(getattr(task, "task_type", "") or "").strip().lower()
    if tt == "engineering_linear_issue":
        return True
    # Conservative fallback: anything explicitly tagged as engineering ops.
    tags = getattr(task, "tags", None) or []
    tag_set = {str(x).strip().lower() for x in tags if str(x).strip()}
    return "engineering_ops" in tag_set and "linear" in str((task.extracted_data or {}).get("domain") or "").lower()


async def enqueue_linear_sync_for_task_status_change(
    db: AsyncSession,
    *,
    task: Task,
    previous_status: str,
) -> None:
    """
    Enqueue a Linear sync-back outbox event for a status change.

    Linear is source-of-truth for fields; Console writes workflow metadata only:
    - state transitions
    - labels
    - comments
    """
    if not task or not _is_engineering_linear_task(task):
        return
    if not task.business_profile_id:
        return

    result = await db.execute(
        select(EngineeringOpsLink).where(
            EngineeringOpsLink.task_id == task.id,
            EngineeringOpsLink.provider == "linear",
        )
    )
    link = result.scalar_one_or_none()
    if not link or not link.external_id:
        return

    new_status = str(task.status or "").strip().lower()
    prev = str(previous_status or "").strip().lower()
    if not new_status or new_status == prev:
        return

    label_keys: list[str] = []
    if new_status == "needs_context":
        label_keys.append("needs_context")

    extracted = task.extracted_data if isinstance(task.extracted_data, dict) else {}
    seq = extracted.get("ops_sync_seq")
    dedupe_key = f"linear:task_status:{task.id}:{prev}:{new_status}:{seq}"

    _COMMENT_TEMPLATES = {
        ("pending", "leased"): "🤖 Stimulir: Developer worker (sandbox agent) has started working on this issue.",
        ("leased", "needs_context"): "👀 Stimulir: Work complete — moved to Human Review. Please review the PR and approve or request changes.",
        ("needs_context", "approved"): "✅ Stimulir: Approved in Stimulir Console. Marking as done.",
        ("leased", "approved"): "✅ Stimulir: Approved in Stimulir Console.",
        ("leased", "failed"): "❌ Stimulir: Developer worker failed after max attempts. Manual intervention required.",
    }
    comment = _COMMENT_TEMPLATES.get((prev, new_status)) or f"Stimulir Console: task status changed from '{prev}' to '{new_status}'."

    await enqueue_ops_outbox_event(
        db,
        provider="linear",
        event_type="task_status_sync",
        dedupe_key=dedupe_key,
        business_profile_id=UUID(str(task.business_profile_id)),
        payload={
            "business_profile_id": str(task.business_profile_id),
            "task_id": str(task.id),
            "linear_issue_id": str(link.external_id),
            "previous_status": prev,
            "new_status": new_status,
            "label_keys": label_keys,
            "comment": comment,
        },
    )
