from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

from app.models.task import Task


@dataclass(frozen=True)
class ContinuationContext:
    task_id: str
    business_profile_id: Optional[str]
    ops_domain: str
    latest_status: str
    last_actor: Optional[str]
    next_recommended_action: str
    deep_link_path: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "business_profile_id": self.business_profile_id,
            "ops_domain": self.ops_domain,
            "latest_status": self.latest_status,
            "last_actor": self.last_actor,
            "next_recommended_action": self.next_recommended_action,
            "deep_link_path": self.deep_link_path,
        }


def _infer_ops_domain(task: Task) -> str:
    task_type = (getattr(task, "task_type", "") or "").lower()
    tags = getattr(task, "tags", None) or []
    if isinstance(tags, list) and any("growth" in str(tag).lower() for tag in tags):
        return "growth"
    if "growth" in task_type:
        return "growth"
    if "engineering" in task_type or "dev" in task_type:
        return "engineering"
    if "legal" in task_type or task_type == "companies_house_filing":
        return "legal"
    if isinstance(tags, list) and any("legal" in str(tag).lower() for tag in tags):
        return "legal"
    return "finance"


def _build_deep_link_path(task: Task) -> str:
    # v1: Always deep-link to the task context route for the inferred ops domain.
    # This is the canonical cross-device continuation entrypoint.
    ops_domain = _infer_ops_domain(task)
    return f"/ops/{ops_domain}/context/{task.id}"


def _recommend_action(status: str) -> str:
    s = (status or "").lower().strip()
    if s in {"pending", "needs_context"}:
        return "review"
    if s in {"leased", "bookkeeping"}:
        return "wait"
    if s in {"approved", "rejected", "completed", "failed", "booked"}:
        return "view"
    return "view"


def build_continuation_context(task: Task) -> ContinuationContext:
    ops_domain = _infer_ops_domain(task)
    deep_link_path = _build_deep_link_path(task)
    status = str(getattr(task, "status", "") or "")
    last_actor = None
    verified_by = getattr(task, "verified_by", None)
    if verified_by:
        last_actor = str(verified_by)
    elif getattr(task, "leased_by", None):
        last_actor = str(getattr(task, "leased_by"))

    return ContinuationContext(
        task_id=str(task.id),
        business_profile_id=str(task.business_profile_id) if task.business_profile_id else None,
        ops_domain=ops_domain,
        latest_status=status,
        last_actor=last_actor,
        next_recommended_action=_recommend_action(status),
        deep_link_path=deep_link_path,
    )
