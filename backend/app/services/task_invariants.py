"""
Task invariants

This module enforces storage-level invariants that multiple code paths rely on.
It is intentionally small and dependency-light so it can be imported on startup.

Choreo queue semantics for low-confidence bank transactions:
  - queued-for-agent: status='leased' AND lease_id IS NULL
  - executing:        status='leased' AND lease_id IS NOT NULL

The UI Kanban lanes map directly from `tasks.status`. If a low-confidence
bank_transaction ever lands in `pending`, it will appear in the wrong lane and
may not be picked up by the Choreo worker (which leases from queued leased rows).
"""

from __future__ import annotations

import logging

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.task import Task, TaskStatus, TaskType

logger = logging.getLogger(__name__)

# Confidence is stored on a 0-100 scale across the app.
# Keep this aligned with `backend/app/services/choreo_worker.py`.
LOW_CONFIDENCE_THRESHOLD = 50


def _is_terminal_status(status: str | None) -> bool:
    return status in {
        TaskStatus.COMPLETED.value,
        TaskStatus.APPROVED.value,
        TaskStatus.REJECTED.value,
        TaskStatus.NEEDS_CONTEXT.value,
        TaskStatus.FAILED.value,
        TaskStatus.BOOKED.value,
    }


def _is_truthy_flag(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes"}
    return False


@event.listens_for(Session, "before_flush")
def enforce_choreo_queue_invariants(
    session: Session,
    flush_context,  # noqa: ANN001 - SQLAlchemy callback signature
    instances,  # noqa: ANN001 - SQLAlchemy callback signature
) -> None:
    """
    Ensure low-confidence bank_transaction tasks are persisted in the queued leased state.

    This is a safety net for "unknown writers" (scripts, older endpoints, admin tools)
    that might create/update tasks without setting the Choreo queue semantics.
    """
    if not getattr(settings, "CHOREO_ENABLED", False):
        return

    # We only need to inspect objects that will be written.
    candidates = set(session.new).union(session.dirty)
    for obj in candidates:
        if not isinstance(obj, Task):
            continue

        if obj.task_type != TaskType.BANK_TRANSACTION.value:
            continue

        if obj.deleted_at is not None:
            continue

        if _is_terminal_status(obj.status):
            continue

        extracted = obj.extracted_data if isinstance(obj.extracted_data, dict) else {}
        if _is_truthy_flag(extracted.get("ingestion_skip_research")):
            continue

        score = obj.confidence_score
        if score is None or score >= LOW_CONFIDENCE_THRESHOLD:
            continue

        # If attempts are exhausted, let the worker mark FAILED/NEEDS_CONTEXT.
        if (obj.max_attempts or 0) and (obj.attempt_count or 0) >= (obj.max_attempts or 0):
            continue

        # Critical invariant: low-confidence bank_transaction must not sit in PENDING
        # while Choreo is enabled. PENDING is the legacy queue.
        if obj.status == TaskStatus.PENDING.value:
            obj.status = TaskStatus.LEASED.value
            obj.lease_id = None
            obj.leased_by = None
            obj.leased_at = None
            obj.lease_expires_at = None

            source = extracted.get("source")

            logger.info(
                "Coerced low-confidence bank_transaction to queued leased (pending->leased). task_id=%s source=%s",
                getattr(obj, "id", None),
                source,
            )
