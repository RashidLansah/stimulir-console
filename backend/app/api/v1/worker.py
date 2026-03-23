"""
Worker API endpoints for lease-based task execution.

Provides endpoints for browser extension workers to:
- Acquire leases on runnable tasks
- Send heartbeats to extend leases
- Report task completion or failure
"""
from fastapi import APIRouter, Depends, HTTPException, Header, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_, or_, func, cast, String
from app.core.database import get_db, get_async_session
from app.core.config import settings
from app.api import deps, rbac
from app.api.business_scope import resolve_authorized_business_scope
from app.models.task import Task, TaskStatus, TaskType, SourceStatus
from app.models.growth import GrowthWorkerTask
from app.models.durable_session import DurableSessionEvent, DurableSessionFork
from app.models.browser_context import BrowserContextRequest, BrowserContextRequestStatus
from app.models.finance_documents import IngestionRun
from app.models.daily_memory import DailyNote, MemoryProjectionOutbox, MemoryProjectionStatus
from app.models.autonomy import HeartbeatRun, HeartbeatRunStatus
from pydantic import BaseModel
from typing import Optional, Literal, AsyncGenerator
from datetime import datetime, timedelta
from uuid import UUID
import uuid
import httpx
import asyncio
import json
import logging

from app.services import durable_sessions as ds
from app.services.research_prompts import get_research_prompts_async, aggregate_research_results
from app.services.graduation import graduate_to_reconciliation
from app.services.confidence_scale import normalize_confidence_to_percent
from app.services.audit_mode import (
    infer_task_audit_domain,
    normalize_audit_mode,
    resolve_effective_audit_mode,
)

router = APIRouter()
logger = logging.getLogger(__name__)

# Configuration
LEASE_DURATION_SECONDS = 90  # 90 seconds lease duration
# Confidence is stored on a 0–100 scale across the app (see tasks.py, seed data, UI).
# Tasks below this threshold are queued for research.
LOW_CONFIDENCE_THRESHOLD = 50
INGESTION_RUNNING_STALE_SECONDS = 600


def _role_includes(app_role: str, role: str) -> bool:
    normalized = (app_role or "all").strip().lower()
    return normalized == "all" or normalized == role


def _active_ingestion_task_ids_subquery(business_profile_id: UUID, now: Optional[datetime] = None):
    cutoff = (now or datetime.utcnow()) - timedelta(seconds=INGESTION_RUNNING_STALE_SECONDS)
    return select(IngestionRun.task_id).where(
        and_(
            IngestionRun.business_profile_id == business_profile_id,
            IngestionRun.status == "running",
            or_(
                IngestionRun.started_at.is_(None),
                IngestionRun.started_at >= cutoff,
            ),
        )
    )


def _task_not_marked_skip_research_clause():
    raw_text = cast(Task.extracted_data["ingestion_skip_research"], String)
    normalized = func.lower(func.replace(func.coalesce(raw_text, "false"), '"', ""))
    return normalized != "true"


async def _load_finance_memory_diagnostics(db: AsyncSession, business_profile_id: UUID) -> dict:
    latest_note = (
        await db.execute(
            select(DailyNote)
            .where(
                DailyNote.business_profile_id == business_profile_id,
                DailyNote.ops_domain == "finance",
            )
            .order_by(DailyNote.note_date.desc(), DailyNote.updated_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    latest_pulse = (
        await db.execute(
            select(HeartbeatRun)
            .where(
                HeartbeatRun.business_profile_id == business_profile_id,
                HeartbeatRun.ops_domain == "finance",
            )
            .order_by(HeartbeatRun.started_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    pending_result = await db.execute(
        select(func.count(MemoryProjectionOutbox.id)).where(
            MemoryProjectionOutbox.business_profile_id == business_profile_id,
            MemoryProjectionOutbox.status.in_([
                MemoryProjectionStatus.PENDING.value,
                MemoryProjectionStatus.FAILED.value,
            ]),
        )
    )
    sent_result = await db.execute(
        select(func.count(MemoryProjectionOutbox.id)).where(
            MemoryProjectionOutbox.business_profile_id == business_profile_id,
            MemoryProjectionOutbox.status == MemoryProjectionStatus.SENT.value,
        )
    )
    dead_result = await db.execute(
        select(func.count(MemoryProjectionOutbox.id)).where(
            MemoryProjectionOutbox.business_profile_id == business_profile_id,
            MemoryProjectionOutbox.status == MemoryProjectionStatus.DEAD.value,
        )
    )
    pending_count = int(pending_result.scalar() or 0)
    sent_count = int(sent_result.scalar() or 0)
    dead_count = int(dead_result.scalar() or 0)

    from app.services import choreo_worker

    daily_brief_worker = {
        "name": "Daily Brief",
        "worker_running": bool(getattr(settings, "FINANCE_MEMORY_SCHEDULER_ENABLED", False)),
        "last_heartbeat": latest_note.updated_at.isoformat() if latest_note and latest_note.updated_at else None,
        "status": str(latest_note.freshness_status) if latest_note else "missing",
        "summary": str(latest_note.summary) if latest_note else None,
    }
    finance_pulse_worker = {
        "name": "Finance Pulse",
        "worker_running": bool(getattr(settings, "FINANCE_MEMORY_SCHEDULER_ENABLED", False)),
        "last_heartbeat": latest_pulse.completed_at.isoformat() if latest_pulse and latest_pulse.completed_at else None,
        "status": str(latest_pulse.status) if latest_pulse else HeartbeatRunStatus.SKIPPED.value,
        "summary": str(latest_pulse.summary) if latest_pulse and latest_pulse.summary else None,
    }
    memory_projection_worker = {
        "name": "Memory Projection",
        "worker_running": bool(getattr(settings, "MEMORY_PROJECTION_DISPATCHER_ENABLED", False)) or bool(settings.CHOREO_ENABLED),
        "last_heartbeat": choreo_worker.CHOREO_WORKER_HEARTBEAT.isoformat() if settings.CHOREO_ENABLED and choreo_worker.CHOREO_WORKER_HEARTBEAT else None,
        "status": "backlog" if pending_count > 0 else "clear",
        "summary": f"{pending_count} pending, {sent_count} sent, {dead_count} dead",
    }

    return {
        "daily_brief": {
            "id": str(latest_note.id) if latest_note else None,
            "title": str(latest_note.title) if latest_note else "Finance Daily Brief",
            "summary": str(latest_note.summary) if latest_note else None,
            "freshness_status": str(latest_note.freshness_status) if latest_note else "missing",
            "updated_at": latest_note.updated_at.isoformat() if latest_note and latest_note.updated_at else None,
        },
        "finance_pulse": {
            "id": str(latest_pulse.id) if latest_pulse else None,
            "status": str(latest_pulse.status) if latest_pulse else HeartbeatRunStatus.SKIPPED.value,
            "summary": str(latest_pulse.summary) if latest_pulse and latest_pulse.summary else None,
            "started_at": latest_pulse.started_at.isoformat() if latest_pulse and latest_pulse.started_at else None,
            "completed_at": latest_pulse.completed_at.isoformat() if latest_pulse and latest_pulse.completed_at else None,
        },
        "projection_queue": {
            "pending": pending_count,
            "sent": sent_count,
            "dead": dead_count,
        },
        "choreo": {
            "enabled": bool(settings.CHOREO_ENABLED),
            "worker_running": bool(choreo_worker.CHOREO_WORKER_RUNNING) if settings.CHOREO_ENABLED else False,
            "last_heartbeat": choreo_worker.CHOREO_WORKER_HEARTBEAT.isoformat() if settings.CHOREO_ENABLED and choreo_worker.CHOREO_WORKER_HEARTBEAT else None,
            "last_error": choreo_worker.CHOREO_WORKER_LAST_ERROR if settings.CHOREO_ENABLED else None,
        },
        "daily_brief_worker": daily_brief_worker,
        "finance_pulse_worker": finance_pulse_worker,
        "memory_projection_worker": memory_projection_worker,
    }


async def _probe_http_health(base_url: str, *, timeout_seconds: float = 2.0) -> tuple[bool, Optional[str]]:
    url = (base_url or "").strip().rstrip("/")
    if not url:
        return False, "Missing service URL"

    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            response = await client.get(f"{url}/health")
        if response.status_code >= 400:
            return False, f"Health check returned {response.status_code}"
        return True, None
    except httpx.HTTPError as exc:
        return False, str(exc)


class LeaseTaskRequest(BaseModel):
    """Request to acquire a lease on the next runnable task."""
    business_profile_id: UUID
    worker_id: str


class LeaseTaskResponse(BaseModel):
    """Response containing the leased task or null if none available."""
    task: Optional[dict] = None
    lease_id: Optional[UUID] = None
    lease_expires_at: Optional[datetime] = None


class HeartbeatRequest(BaseModel):
    """Request to extend a lease."""
    lease_id: UUID
    worker_id: str


class HeartbeatResponse(BaseModel):
    """Response from heartbeat."""
    extended: bool
    new_expires_at: Optional[datetime] = None


class CompleteTaskRequest(BaseModel):
    """Request to mark a task as completed."""
    lease_id: UUID
    worker_id: str
    result: Literal["success", "partial"]  # Both map to completed
    new_confidence: float
    artifacts: dict  # { context_gathered, execution_log, duration_ms, steps_executed, research_results? }


class CompleteTaskResponse(BaseModel):
    """Response from completing a task."""
    success: bool
    task_status: str
    next_poll_delay_ms: int = 60000  # Suggest 60s poll interval


class FailTaskRequest(BaseModel):
    """Request to mark a task as failed."""
    lease_id: UUID
    worker_id: str
    reason: str
    recoverable: bool
    error_details: Optional[dict] = None


class FailTaskResponse(BaseModel):
    """Response from failing a task."""
    success: bool
    task_status: str
    will_retry: bool = False
    warning: Optional[str] = None


def task_to_dict(task: Task) -> dict:
    """Convert a Task model to a dictionary for API response."""
    return {
        "id": str(task.id),
        "task_type": task.task_type,
        "summary": task.summary,
        "status": task.status,
        "confidence_score": task.confidence_score,
        "extracted_data": task.extracted_data,
        "business_profile_id": str(task.business_profile_id) if task.business_profile_id else None,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "source_connection_id": str(task.source_connection_id) if task.source_connection_id else None,
        "source_status": task.source_status or "active",
        "attempt_count": task.attempt_count,
        "max_attempts": task.max_attempts,
    }


async def verify_lease_ownership(
    db: AsyncSession,
    task: Task,
    lease_id: UUID,
    worker_id: str,
    current_user: dict
) -> bool:
    """
    Verify that the current user/worker owns the lease on the task.

    Checks:
    1. Task exists and is leased
    2. Lease ID matches
    3. Worker ID matches
    4. User is member of business profile
    """
    # 1. Task exists and is leased
    if task.status != TaskStatus.LEASED.value:
        raise HTTPException(status_code=400, detail="Task is not leased")

    # 2. Lease ID matches
    if task.lease_id != lease_id:
        raise HTTPException(status_code=403, detail="Invalid lease_id")

    # 3. Worker ID matches
    if task.leased_by != worker_id:
        raise HTTPException(status_code=403, detail="Worker does not own this lease")

    # 4. User is member of business profile
    if task.business_profile_id:
        role = await rbac.get_user_role_in_profile(task.business_profile_id, current_user, db)
        if not role:
            raise HTTPException(status_code=403, detail="Not a member of this business profile")

    return True


@router.post("/lease-task", response_model=LeaseTaskResponse)
async def lease_task(
    request: LeaseTaskRequest,
    http_request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    if settings.CHOREO_ENABLED:
        raise HTTPException(status_code=409, detail="Choreo enabled: legacy lease API disabled")
    """
    Acquire a lease on the next runnable task.

    Finds the oldest pending bank_transaction task for the given business profile
    and atomically leases it to the requesting worker.

    Returns null if no tasks are available.
    """
    now = datetime.utcnow()

    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=http_request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=request.business_profile_id,
        required=True,
        context="worker lease task",
    )
    if scope is None:
        raise HTTPException(status_code=500, detail="Missing business scope")
    business_profile_id = scope.business_profile_id

    # First, reset any expired/broken *active* leases back to pending (cleanup on read).
    # Only touches rows with a real lease_id. Queued-for-agent semantics use:
    #   status='leased' AND lease_id IS NULL
    # and must not be touched.
    await db.execute(
        Task.__table__.update()
        .where(
            and_(
                Task.status == TaskStatus.LEASED.value,
                Task.lease_id.is_not(None),
                or_(
                    Task.lease_expires_at.is_(None),
                    Task.lease_expires_at < now,
                    Task.leased_by.is_(None),
                ),
            )
        )
        .values(
            status=TaskStatus.PENDING.value,
            lease_id=None,
            leased_by=None,
            leased_at=None,
            lease_expires_at=None
        )
    )

    # Find the oldest runnable task with FOR UPDATE SKIP LOCKED
    # This prevents race conditions when multiple workers try to lease simultaneously
    # Only lease tasks with low confidence - high confidence tasks should go to human review
    query = (
        select(Task)
        .where(
            and_(
                Task.task_type == TaskType.BANK_TRANSACTION.value,  # MVP: only bank transactions
                Task.status == TaskStatus.PENDING.value,
                Task.confidence_score < LOW_CONFIDENCE_THRESHOLD,  # Only research low-confidence tasks
                Task.attempt_count < Task.max_attempts,
                Task.business_profile_id == business_profile_id,
                Task.deleted_at.is_(None),
                or_(
                    Task.source_status == SourceStatus.ACTIVE.value,
                    Task.source_status.is_(None)
                ),
            )
        )
        .order_by(Task.created_at.asc())
        .limit(1)
        .with_for_update(skip_locked=True)
    )

    result = await db.execute(query)
    task = result.scalar_one_or_none()

    if not task:
        return LeaseTaskResponse(task=None, lease_id=None, lease_expires_at=None)

    # Acquire lease atomically
    new_lease_id = uuid.uuid4()
    lease_expires = now + timedelta(seconds=LEASE_DURATION_SECONDS)

    task.status = TaskStatus.LEASED.value
    task.lease_id = new_lease_id
    task.leased_by = request.worker_id
    task.leased_at = now
    task.lease_expires_at = lease_expires
    task.attempt_count += 1
    task.last_attempt_at = now

    await db.commit()
    await db.refresh(task)

    # Durable session: ensure an active fork exists and record lease + plan (best-effort).
    try:
        session_id = task.source_task_id or task.id
        fork = await ds.ensure_active_fork(
            db,
            session_id=session_id,
            created_by=request.worker_id,
            reason="lease",
            metadata={
                "task_id": str(task.id),
                "lease_id": str(new_lease_id),
                "worker_id": request.worker_id,
                "execution_mode": task.execution_mode,
                "attempt_count": task.attempt_count,
            },
            idempotency_key=f"lease:{new_lease_id}",
        )

        extracted = task.extracted_data or {}
        extracted.setdefault("durable_session", {})
        extracted["durable_session"] = {
            **(extracted.get("durable_session") or {}),
            "session_id": str(session_id),
            "active_fork_id": str(fork.id),
            "last_fork_id": str(fork.id),
        }

        # Persist an executor plan skeleton on the task for visibility/resume.
        # (Execution fills in statuses/outputs as it runs.)
        if task.task_type == TaskType.BANK_TRANSACTION.value and task.execution_mode == "browser":
            prompts = await get_research_prompts_async(db, task.extracted_data or {})
            step_names = [p.name for p in prompts] if prompts else []
            extracted["executor_plan"] = {
                "version": 1,
                "session_id": str(session_id),
                "fork_id": str(fork.id),
                "task_id": str(task.id),
                "task_type": task.task_type,
                "created_at": datetime.utcnow().isoformat(),
                "updated_at": datetime.utcnow().isoformat(),
                "status": "running",
                "current_step_index": 0,
                "steps": [
                    {
                        "name": name,
                        "status": "pending",
                        "started_at": None,
                        "completed_at": None,
                        "substeps": [
                            {"name": "clarify", "status": "pending", "started_at": None, "completed_at": None, "output": None, "error": None},
                            {"name": "execute", "status": "pending", "started_at": None, "completed_at": None, "output": None, "error": None},
                            {"name": "verify", "status": "pending", "started_at": None, "completed_at": None, "output": None, "error": None},
                        ],
                        "output": None,
                        "raw_output_preview": None,
                        "error": None,
                    }
                    for name in step_names
                ],
            }
        task.extracted_data = extracted

        await ds.append_event(
            db,
            session_id=session_id,
            fork_id=fork.id,
            event_type=ds.DurableSessionEventTypes.TASK_LEASED,
            actor_type="worker",
            actor_id=request.worker_id,
            idempotency_key=f"task_leased:{new_lease_id}",
            payload={
                "task_id": str(task.id),
                "lease_id": str(new_lease_id),
                "attempt_count": task.attempt_count,
                "task_type": task.task_type,
                "execution_mode": task.execution_mode,
            },
        )

        # Emit a plan for bank_transaction research (browser mode).
        if task.task_type == TaskType.BANK_TRANSACTION.value and task.execution_mode == "browser":
            prompts = await get_research_prompts_async(db, task.extracted_data or {})
            steps = [
                {
                    "step_name": p.name,
                    "priority": p.priority,
                    "required_domains": p.required_domains,
                    "substeps": ["clarify", "execute", "verify"],
                }
                for p in prompts
            ]
            await ds.append_event(
                db,
                session_id=session_id,
                fork_id=fork.id,
                event_type=ds.DurableSessionEventTypes.PLAN_CREATED,
                actor_type="worker",
                actor_id=request.worker_id,
                idempotency_key=f"plan:{new_lease_id}",
                payload={
                    "plan_version": 1,
                    "task_type": task.task_type,
                    "execution_mode": task.execution_mode,
                    "steps": steps,
                },
            )

        await db.commit()
    except Exception:
        # Do not fail leasing due to tracing
        pass

    return LeaseTaskResponse(
        task=task_to_dict(task),
        lease_id=new_lease_id,
        lease_expires_at=lease_expires
    )


@router.post("/heartbeat", response_model=HeartbeatResponse)
async def heartbeat(
    request: HeartbeatRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    if settings.CHOREO_ENABLED:
        raise HTTPException(status_code=409, detail="Choreo enabled: legacy lease API disabled")
    """
    Extend the lease on a task.

    Called periodically by the worker to indicate it's still working on the task.
    Extends the lease by LEASE_DURATION_SECONDS.
    """
    now = datetime.utcnow()

    # Find the task with this lease
    result = await db.execute(
        select(Task).where(Task.lease_id == request.lease_id)
    )
    task = result.scalar_one_or_none()

    if not task:
        return HeartbeatResponse(extended=False, new_expires_at=None)

    # Verify ownership
    await verify_lease_ownership(db, task, request.lease_id, request.worker_id, current_user)

    # Check if lease is still valid (not expired)
    if task.lease_expires_at and task.lease_expires_at < now:
        return HeartbeatResponse(extended=False, new_expires_at=None)

    # Extend lease
    new_expires = now + timedelta(seconds=LEASE_DURATION_SECONDS)
    task.lease_expires_at = new_expires

    await db.commit()

    return HeartbeatResponse(extended=True, new_expires_at=new_expires)


@router.post("/complete-task", response_model=CompleteTaskResponse)
async def complete_task(
    request: CompleteTaskRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    if settings.CHOREO_ENABLED:
        raise HTTPException(status_code=409, detail="Choreo enabled: legacy lease API disabled")
    """
    Complete research on a task.

    IMPORTANT: This does NOT approve/complete the task. It only:
    - Updates confidence score based on research
    - Stores research artifacts
    - Returns task to PENDING for human review

    Human approval is required to mark tasks as completed.
    """
    now = datetime.utcnow()

    # Find the task with this lease
    result = await db.execute(
        select(Task).where(Task.lease_id == request.lease_id)
    )
    task = result.scalar_one_or_none()

    if not task:
        raise HTTPException(status_code=404, detail="Task not found for this lease")

    # Verify ownership
    await verify_lease_ownership(db, task, request.lease_id, request.worker_id, current_user)

    # Store research artifacts in extracted_data
    existing_data = task.extracted_data or {}
    browser_execution = existing_data.get("browserExecution", {})
    attempts = browser_execution.get("attempts", [])

    attempts.append({
        "attempt_number": task.attempt_count,
        "worker_id": request.worker_id,
        "started_at": task.leased_at.isoformat() if task.leased_at else None,
        "research_completed_at": now.isoformat(),
        "result": "research_complete",  # Not "success" - research done, not task approved
        "context_gathered": request.artifacts.get("context_gathered"),
        "execution_log": request.artifacts.get("execution_log"),
        "duration_ms": request.artifacts.get("duration_ms"),
        "steps_executed": request.artifacts.get("steps_executed"),
        "research_confidence": request.new_confidence,
    })

    browser_execution["attempts"] = attempts
    browser_execution["last_research_at"] = now.isoformat()
    existing_data["browserExecution"] = browser_execution

    # Attempt to persist structured research results if provided.
    research_results = request.artifacts.get("research_results")
    if not isinstance(research_results, dict):
        # Try to derive research_results from a structured output in artifacts.
        candidate = (
            request.artifacts.get("output")
            or request.artifacts.get("extraction")
            or request.artifacts.get("llm_output")
        )
        if isinstance(candidate, dict):
            research_results = aggregate_research_results([candidate])
        else:
            research_results = None

    if isinstance(research_results, dict):
        existing_data["research_results"] = research_results

    task.extracted_data = existing_data

    # Return to PENDING for human review - NOT completed (unless we graduate below).
    task.status = TaskStatus.PENDING.value
    task.confidence_score = normalize_confidence_to_percent(request.new_confidence)

    # Clear lease fields
    task.lease_id = None
    task.leased_by = None
    task.lease_expires_at = None

    # Durable session: append checkpoint + confidence + status change (best-effort)
    try:
        extracted = task.extracted_data or {}
        ds_meta = extracted.get("durable_session", {}) if isinstance(extracted, dict) else {}
        session_id = UUID(str(ds_meta.get("session_id"))) if ds_meta.get("session_id") else (task.source_task_id or task.id)
        fork_id_str = ds_meta.get("active_fork_id")
        fork = None
        if fork_id_str:
            fork = await ds.get_fork(db, fork_id=UUID(str(fork_id_str)))
        if fork is None:
            fork = await ds.get_latest_fork(db, session_id=session_id)

        if fork:
            await ds.append_event(
                db,
                session_id=session_id,
                fork_id=fork.id,
                event_type=ds.DurableSessionEventTypes.CHECKPOINT_CREATED,
                actor_type="worker",
                actor_id=request.worker_id,
                idempotency_key=f"checkpoint_complete:{request.lease_id}",
                payload={
                    "artifacts": request.artifacts,
                },
            )
            await ds.append_event(
                db,
                session_id=session_id,
                fork_id=fork.id,
                event_type=ds.DurableSessionEventTypes.CONFIDENCE_COMPUTED,
                actor_type="worker",
                actor_id=request.worker_id,
                idempotency_key=f"conf_complete:{request.lease_id}",
                payload={
                    "confidence_score": request.new_confidence,
                },
            )
            await ds.append_event(
                db,
                session_id=session_id,
                fork_id=fork.id,
                event_type=ds.DurableSessionEventTypes.TASK_STATUS_CHANGED,
                actor_type="worker",
                actor_id=request.worker_id,
                idempotency_key=f"status_complete:{request.lease_id}",
                payload={
                    "task_id": str(task.id),
                    "to_status": TaskStatus.PENDING.value,
                },
            )
    except Exception:
        pass

    await db.commit()

    # If this is a bank_transaction, graduate to reconciliation (to close the loop).
    if task.task_type == TaskType.BANK_TRANSACTION.value:
        try:
            research_results = (task.extracted_data or {}).get("research_results") if isinstance(task.extracted_data, dict) else None
            if not isinstance(research_results, dict):
                research_results = aggregate_research_results([request.artifacts.get("output", {})])

            # Durable session: graduation attempted (best-effort)
            try:
                extracted = task.extracted_data or {}
                ds_meta = extracted.get("durable_session", {}) if isinstance(extracted, dict) else {}
                session_id = UUID(str(ds_meta.get("session_id"))) if ds_meta.get("session_id") else (task.source_task_id or task.id)
                fork_id_str = ds_meta.get("active_fork_id")
                fork = None
                if fork_id_str:
                    fork = await ds.get_fork(db, fork_id=UUID(str(fork_id_str)))
                if fork is None:
                    fork = await ds.get_latest_fork(db, session_id=session_id)
                if fork:
                    await ds.append_event(
                        db,
                        session_id=session_id,
                        fork_id=fork.id,
                        event_type=ds.DurableSessionEventTypes.GRADUATION_ATTEMPTED,
                        actor_type="worker",
                        actor_id=request.worker_id,
                        idempotency_key=f"grad_attempt:{request.lease_id}",
                        payload={
                            "from_task_id": str(task.id),
                            "to_task_type": "reconciliation",
                        },
                    )
                    await db.commit()
            except Exception:
                pass

            reconciliation_task = await graduate_to_reconciliation(
                db=db,
                bank_transaction_task=task,
                research_results=research_results or {},
            )
            if reconciliation_task.task_type != TaskType.RECONCILIATION.value:
                logger.warning(
                    "Graduation skipped for task %s (guarded task_type=%s)",
                    task.id,
                    reconciliation_task.task_type,
                )
                return CompleteTaskResponse(
                    success=True,
                    task_status=task.status,
                    next_poll_delay_ms=60000
                )

            # Durable session: graduation completed (best-effort)
            try:
                extracted = task.extracted_data or {}
                ds_meta = extracted.get("durable_session", {}) if isinstance(extracted, dict) else {}
                session_id = UUID(str(ds_meta.get("session_id"))) if ds_meta.get("session_id") else (task.source_task_id or task.id)
                fork_id_str = ds_meta.get("active_fork_id")
                fork = None
                if fork_id_str:
                    fork = await ds.get_fork(db, fork_id=UUID(str(fork_id_str)))
                if fork is None:
                    fork = await ds.get_latest_fork(db, session_id=session_id)
                if fork:
                    await ds.append_event(
                        db,
                        session_id=session_id,
                        fork_id=fork.id,
                        event_type=ds.DurableSessionEventTypes.GRADUATION_COMPLETED,
                        actor_type="worker",
                        actor_id=request.worker_id,
                        idempotency_key=f"grad_done:{request.lease_id}",
                        payload={
                            "reconciliation_task_id": str(reconciliation_task.id),
                            "confidence_score": reconciliation_task.confidence_score,
                            "tags": reconciliation_task.tags or [],
                            "summary": reconciliation_task.summary,
                        },
                    )
                    await db.commit()
            except Exception:
                pass

            return CompleteTaskResponse(
                success=True,
                task_status=task.status,
                next_poll_delay_ms=60000
            )
        except Exception as e:
            # Fall through to normal pending flow on graduation failure
            logger.exception(f"Failed to graduate task {task.id} from worker completion: {e}")

    return CompleteTaskResponse(
        success=True,
        task_status=task.status,
        next_poll_delay_ms=60000
    )


@router.post("/fail-task", response_model=FailTaskResponse)
async def fail_task(
    request: FailTaskRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    if settings.CHOREO_ENABLED:
        raise HTTPException(status_code=409, detail="Choreo enabled: legacy lease API disabled")
    """
    Mark a task as failed.

    Called when the worker fails to execute a task.
    If recoverable and attempts < max, task returns to pending for retry.
    Otherwise, task is marked as failed.
    """
    now = datetime.utcnow()

    # Find the task with this lease
    result = await db.execute(
        select(Task).where(Task.lease_id == request.lease_id)
    )
    task = result.scalar_one_or_none()

    if not task:
        raise HTTPException(status_code=404, detail="Task not found for this lease")

    # Verify ownership
    await verify_lease_ownership(db, task, request.lease_id, request.worker_id, current_user)

    # Guard: If task has already graduated (verified_at is set), do NOT overwrite status
    # This prevents late-arriving failures from overwriting COMPLETED status
    if task.verified_at is not None:
        logger.warning(
            f"Task {task.id} already graduated (verified_at={task.verified_at}). "
            f"Ignoring late failure from worker {request.worker_id}: {request.reason}"
        )
        return FailTaskResponse(
            success=True,
            task_status=task.status,
            will_retry=False,
            warning="Task already graduated, failure ignored"
        )

    # Guard: If task is already COMPLETED, do NOT overwrite
    if task.status == TaskStatus.COMPLETED.value:
        logger.warning(
            f"Task {task.id} already COMPLETED. Ignoring late failure from worker {request.worker_id}: {request.reason}"
        )
        return FailTaskResponse(
            success=True,
            task_status=task.status,
            will_retry=False,
            warning="Task already completed, failure ignored"
        )

    # Determine next status
    will_retry = request.recoverable and task.attempt_count < task.max_attempts

    if will_retry:
        # Return to pending for retry
        task.status = TaskStatus.PENDING.value
    else:
        # Exceeded max attempts or not recoverable
        task.status = TaskStatus.FAILED.value

    # Clear lease fields
    task.lease_id = None
    task.leased_by = None
    task.lease_expires_at = None

    # Store failure info in extracted_data
    existing_data = task.extracted_data or {}
    browser_execution = existing_data.get("browserExecution", {})
    attempts = browser_execution.get("attempts", [])

    attempts.append({
        "attempt_number": task.attempt_count,
        "worker_id": request.worker_id,
        "started_at": task.leased_at.isoformat() if task.leased_at else None,
        "failed_at": now.isoformat(),
        "result": "failed",
        "error": {
            "reason": request.reason,
            "recoverable": request.recoverable,
            "details": request.error_details,
        },
    })

    browser_execution["attempts"] = attempts
    existing_data["browserExecution"] = browser_execution
    task.extracted_data = existing_data

    # Durable session: record failure + status change (best-effort)
    try:
        extracted = task.extracted_data or {}
        ds_meta = extracted.get("durable_session", {}) if isinstance(extracted, dict) else {}
        session_id = UUID(str(ds_meta.get("session_id"))) if ds_meta.get("session_id") else (task.source_task_id or task.id)
        fork_id_str = ds_meta.get("active_fork_id")
        fork = None
        if fork_id_str:
            fork = await ds.get_fork(db, fork_id=UUID(str(fork_id_str)))
        if fork is None:
            fork = await ds.get_latest_fork(db, session_id=session_id)

        if fork:
            await ds.append_event(
                db,
                session_id=session_id,
                fork_id=fork.id,
                event_type=ds.DurableSessionEventTypes.STEP_FAILED,
                actor_type="worker",
                actor_id=request.worker_id,
                idempotency_key=f"fail:{request.lease_id}",
                payload={
                    "task_id": str(task.id),
                    "reason": request.reason,
                    "recoverable": request.recoverable,
                    "details": request.error_details,
                },
            )
            await ds.append_event(
                db,
                session_id=session_id,
                fork_id=fork.id,
                event_type=ds.DurableSessionEventTypes.TASK_STATUS_CHANGED,
                actor_type="worker",
                actor_id=request.worker_id,
                idempotency_key=f"status_fail:{request.lease_id}",
                payload={
                    "task_id": str(task.id),
                    "to_status": task.status,
                    "will_retry": will_retry,
                },
            )
    except Exception:
        pass

    await db.commit()

    return FailTaskResponse(
        success=True,
        task_status=task.status,
        will_retry=will_retry
    )


class ResearchedTaskDetail(BaseModel):
    """Detailed info about a researched task."""
    id: str
    task_type: str
    summary: str
    confidence_score: float
    previous_confidence: Optional[float] = None
    researched_at: Optional[str] = None
    status: str
    execution_mode: Optional[str] = None
    context_gathered: Optional[dict] = None  # { cookies_count, localStorage_count, tabs_count, history_count }
    timeline: list = []


class WorkerStatusResponse(BaseModel):
    """Response containing worker and task execution status."""
    tasks_queued: int  # Low-confidence bank_transaction tasks waiting for research
    tasks_executing: int  # Currently leased tasks
    tasks_researched: int  # Total tasks that have been researched (attempt_count > 0)
    tasks_failed: int  # Failed tasks
    tasks_runnable: int  # Pending bank_transaction tasks the worker can lease
    orchestrator: Literal["choreo", "legacy"]
    worker_running: bool
    worker_last_tick: Optional[str] = None
    worker_last_error: Optional[str] = None
    currently_executing: Optional[dict] = None
    queued_tasks: list = []  # Next tasks in queue for research
    recent_research: list = []  # Recently researched tasks (top 5)
    all_researched: list = []  # All researched tasks with details
    failed_tasks: list = []  # Failed tasks with details
    browser_service_url: Optional[str] = None
    browser_service_ok: Optional[bool] = None
    live_view_enabled: bool = False
    novnc_url: Optional[str] = None


@router.get("/status", response_model=WorkerStatusResponse)
async def get_worker_status(
    request: Request,
    business_profile_id: UUID = Query(...),
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get the current worker status and task execution summary.

    Shows:
    - Queued tasks: low-confidence bank_transaction tasks waiting for research
    - Executing tasks: currently leased and being processed
    - Recent research: tasks that had research done recently
    """
    from sqlalchemy import func
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        required=True,
        context="worker status",
    )
    if scope is None:
        raise HTTPException(status_code=500, detail="Missing business scope")
    resolved_business_profile_id = scope.business_profile_id

    active_ingestion_ids = _active_ingestion_task_ids_subquery(resolved_business_profile_id)

    # Count queued tasks (low-confidence bank_transaction pending tasks)
    queued_result = await db.execute(
        select(func.count(Task.id)).where(
            and_(
                Task.business_profile_id == resolved_business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.PENDING.value,
                Task.confidence_score < LOW_CONFIDENCE_THRESHOLD,
                Task.attempt_count < Task.max_attempts,
                Task.source_status == SourceStatus.ACTIVE.value,
                Task.deleted_at.is_(None),
                _task_not_marked_skip_research_clause(),
                Task.id.not_in(active_ingestion_ids),
            )
        )
    )
    tasks_queued = queued_result.scalar() or 0

    # Count executing tasks (leased)
    executing_result = await db.execute(
        select(func.count(Task.id)).where(
            and_(
                Task.business_profile_id == resolved_business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.LEASED.value,
                Task.deleted_at.is_(None),
                _task_not_marked_skip_research_clause(),
                Task.id.not_in(active_ingestion_ids),
            )
        )
    )
    tasks_executing = executing_result.scalar() or 0

    # Count runnable tasks (pending bank_transaction tasks worker can lease)
    runnable_result = await db.execute(
        select(func.count(Task.id)).where(
            and_(
                Task.business_profile_id == resolved_business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.PENDING.value,
                Task.attempt_count < Task.max_attempts,
                Task.source_status == SourceStatus.ACTIVE.value,
                Task.deleted_at.is_(None),
                _task_not_marked_skip_research_clause(),
                Task.id.not_in(active_ingestion_ids),
            )
        )
    )
    tasks_runnable = runnable_result.scalar() or 0

    # Count successfully researched tasks (attempt_count > 0, NOT failed AND NOT currently executing)
    researched_result = await db.execute(
        select(func.count(Task.id)).where(
            and_(
                Task.business_profile_id == resolved_business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.attempt_count > 0,
                Task.status.notin_([TaskStatus.FAILED.value, TaskStatus.LEASED.value]),  # Exclude failed and executing
                Task.deleted_at.is_(None)
            )
        )
    )
    tasks_researched = researched_result.scalar() or 0

    # Count failed tasks (failed status)
    failed_result = await db.execute(
        select(func.count(Task.id)).where(
            and_(
                Task.business_profile_id == resolved_business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.FAILED.value,
                Task.deleted_at.is_(None)
            )
        )
    )
    tasks_failed = failed_result.scalar() or 0

    browser_service_url = settings.RESEARCH_BROWSER_SERVICE_URL.strip() if settings.RESEARCH_BROWSER_SERVICE_URL else None
    browser_service_ok = None
    if browser_service_url:
        health_url = f"{browser_service_url.rstrip('/')}/health"
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                response = await client.get(health_url)
            browser_service_ok = response.status_code == 200
        except httpx.RequestError:
            browser_service_ok = False

    live_view_enabled = bool(settings.LIVE_VIEW_ENABLED)
    # Only surface a noVNC URL when there's an active executing task.
    # This prevents stale/idle worker popovers from trying to load a dead iframe.
    novnc_url = None

    if settings.CHOREO_ENABLED:
        from app.services import choreo_worker
        orchestrator: Literal["choreo", "legacy"] = "choreo"
        worker_running = choreo_worker.CHOREO_WORKER_RUNNING
        worker_last_tick = choreo_worker.CHOREO_WORKER_HEARTBEAT.isoformat() if choreo_worker.CHOREO_WORKER_HEARTBEAT else None
        worker_last_error = choreo_worker.CHOREO_WORKER_LAST_ERROR

        # In split-role deployments APP_ROLE=api does not host the worker loop.
        # Probe the Choreo service directly so status doesn't falsely show "stopped".
        if not _role_includes(settings.APP_ROLE, "worker-research"):
            choreo_ok, choreo_error = await _probe_http_health(settings.CHOREO_SERVER_URL)
            worker_running = choreo_ok
            if choreo_ok and worker_last_tick is None:
                worker_last_tick = datetime.utcnow().isoformat()
            if choreo_ok:
                # Clear stale startup/connection errors once health probe is green.
                worker_last_error = None
            if not choreo_ok and not worker_last_error:
                worker_last_error = choreo_error
    else:
        from app.services import worker_executor
        orchestrator = "legacy"
        worker_running = worker_executor.WORKER_RUNNING
        worker_last_tick = worker_executor.WORKER_HEARTBEAT.isoformat() if worker_executor.WORKER_HEARTBEAT else None
        worker_last_error = worker_executor.WORKER_LAST_ERROR

    # Get currently executing task (leased)
    currently_executing = None
    leased_task_result = await db.execute(
        select(Task).where(
            and_(
                Task.business_profile_id == resolved_business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.LEASED.value,
                Task.deleted_at.is_(None),
                _task_not_marked_skip_research_clause(),
                Task.id.not_in(active_ingestion_ids),
            )
        ).order_by(Task.leased_at.desc()).limit(1)
    )
    leased_task = leased_task_result.scalar_one_or_none()
    if leased_task:
        currently_executing = {
            "id": str(leased_task.id),
            "task_type": leased_task.task_type,
            "summary": leased_task.summary,
            "execution_mode": leased_task.execution_mode or "browser",
            "confidence_score": leased_task.confidence_score,
            "leased_at": leased_task.leased_at.isoformat() if leased_task.leased_at else None,
            "lease_expires_at": leased_task.lease_expires_at.isoformat() if leased_task.lease_expires_at else None,
            "leased_by": leased_task.leased_by,
            "attempt_count": leased_task.attempt_count,
        }
        novnc_url = settings.NOVNC_URL or None

    # Get queued tasks (next 5 in queue for research)
    queued_tasks_result = await db.execute(
        select(Task).where(
            and_(
                Task.business_profile_id == resolved_business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.PENDING.value,
                Task.confidence_score < LOW_CONFIDENCE_THRESHOLD,
                Task.attempt_count < Task.max_attempts,
                Task.source_status == SourceStatus.ACTIVE.value,
                Task.deleted_at.is_(None),
                _task_not_marked_skip_research_clause(),
                Task.id.not_in(active_ingestion_ids),
            )
        ).order_by(Task.created_at.asc()).limit(5)
    )
    queued_tasks_list = queued_tasks_result.scalars().all()
    queued_tasks = [
        {
            "id": str(t.id),
            "task_type": t.task_type,
            "summary": t.summary,
            "confidence_score": t.confidence_score,
            "created_at": t.created_at.isoformat() if t.created_at else None,
        }
        for t in queued_tasks_list
    ]

    # Helper function to extract research details from a task
    def extract_research_details(task: Task) -> dict:
        extracted_data = task.extracted_data or {}
        browser_execution = extracted_data.get("browserExecution", {})
        attempts = browser_execution.get("attempts", [])

        # Get context gathered stats from the latest attempt
        context_gathered = None
        timeline = []
        previous_confidence = None

        if attempts:
            latest_attempt = attempts[-1] if attempts else {}
            context = latest_attempt.get("context_gathered", {})
            if context:
                context_gathered = {
                    "cookies_count": len(context.get("cookies", [])) if isinstance(context.get("cookies"), list) else context.get("cookies_count"),
                    "localStorage_count": len(context.get("localStorage", [])) if isinstance(context.get("localStorage"), list) else context.get("localStorage_count"),
                    "tabs_count": context.get("tabs_count"),
                    "history_count": context.get("history_count"),
                }

            # Extract timeline
            history = latest_attempt.get("history", [])
            for event in history:
                if isinstance(event, dict):
                    timeline.append({
                        "type": event.get("type", "action"),
                        "timestamp": event.get("timestamp"),
                        "description": event.get("description", str(event)),
                    })

            previous_confidence = latest_attempt.get("previous_confidence")

        return {
            "id": str(task.id),
            "task_type": task.task_type,
            "summary": task.summary,
            "confidence_score": task.confidence_score,
            "previous_confidence": previous_confidence,
            "researched_at": task.last_attempt_at.isoformat() if task.last_attempt_at else None,
            "status": task.status,
            "execution_mode": task.execution_mode or "browser",
            "context_gathered": context_gathered,
            "timeline": timeline,
        }

    # Get recent research (tasks with research done recently, now back in pending)
    recent_research_result = await db.execute(
        select(Task).where(
            and_(
                Task.business_profile_id == resolved_business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.attempt_count > 0,  # Has been researched
                Task.confidence_score >= LOW_CONFIDENCE_THRESHOLD,  # Confidence improved
                Task.deleted_at.is_(None)
            )
        ).order_by(Task.last_attempt_at.desc()).limit(5)
    )
    recent_tasks = recent_research_result.scalars().all()
    recent_research = [extract_research_details(t) for t in recent_tasks]

    # Get all researched tasks (with full details)
    all_researched_result = await db.execute(
        select(Task).where(
            and_(
                Task.business_profile_id == resolved_business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.attempt_count > 0,
                Task.deleted_at.is_(None)
            )
        ).order_by(Task.last_attempt_at.desc()).limit(100)  # Limit to 100 for performance
    )
    all_researched_tasks = all_researched_result.scalars().all()
    all_researched_list = [extract_research_details(t) for t in all_researched_tasks]

    # Get failed tasks (failed status)
    failed_result_list = await db.execute(
        select(Task).where(
            and_(
                Task.business_profile_id == resolved_business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.FAILED.value,
                Task.deleted_at.is_(None)
            )
        ).order_by(Task.last_attempt_at.desc()).limit(50)
    )
    failed_tasks_list = failed_result_list.scalars().all()
    failed_tasks_details = [extract_research_details(t) for t in failed_tasks_list]

    return WorkerStatusResponse(
        tasks_queued=tasks_queued,
        tasks_executing=tasks_executing,
        tasks_researched=tasks_researched,
        tasks_failed=tasks_failed,
        tasks_runnable=tasks_runnable,
        orchestrator=orchestrator,
        worker_running=worker_running,
        worker_last_tick=worker_last_tick,
        worker_last_error=worker_last_error,
        currently_executing=currently_executing,
        queued_tasks=queued_tasks,
        recent_research=recent_research,
        all_researched=all_researched_list,
        failed_tasks=failed_tasks_details,
        browser_service_url=browser_service_url,
        browser_service_ok=browser_service_ok,
        live_view_enabled=live_view_enabled,
        novnc_url=novnc_url,
    )


class ResetTaskRequest(BaseModel):
    """Request to reset a stuck or researched task."""
    reset_attempts: bool = False  # If true, also reset attempt_count to 0
    reset_confidence: bool = False  # If true, reset confidence to trigger re-research


class ResetTaskResponse(BaseModel):
    """Response from resetting a task."""
    success: bool
    task_id: str
    new_status: str
    message: str


class AuditVideoEntry(BaseModel):
    worker: str
    stage: str
    url: Optional[str] = None
    duration_seconds: Optional[float] = None
    available: bool = False


class WorkerFlowSection(BaseModel):
    worker: str
    worker_label: str
    source: str = "none"
    flow_steps: list = []
    videos: list[AuditVideoEntry] = []


class ExecutionDetailResponse(BaseModel):
    """Detailed execution info for a task including timeline."""
    task_id: str
    task_type: str
    summary: str
    status: str
    execution_mode: Optional[str] = None
    confidence_score: Optional[float] = None
    is_executing: bool
    leased_at: Optional[str] = None
    leased_by: Optional[str] = None
    attempt_count: int
    timeline: list = []  # Timeline events from browser execution
    execution_timeline: Optional[list] = None  # Bookkeeper step timeline
    executor_type: Optional[str] = None  # lightpanda, chrome_headless, browser_use
    last_research_at: Optional[str] = None
    vnc_url: Optional[str] = None  # For live browser view (future)
    browserExecution: Optional[dict] = None  # Full browser execution with history and screenshots
    graduation_confidence: Optional[float] = None  # Canonical final confidence (0-1)
    graduation_threshold: Optional[float] = None  # Active threshold used by policy (0-1)
    graduation_reason: Optional[str] = None  # threshold_met | below_threshold | invoice_found
    timeline_state: str = "completed"  # waiting_for_first_step | has_attempt_data | completed
    timeline_source: Literal["browser_execution", "execution_timeline", "durable_events", "none"] = "none"
    timeline_event_count: int = 0
    timeline_missing_reason: Optional[str] = None
    flow_steps: list = []  # Concise normalized steps for UI-first rendering
    customer_flow_steps: list = []  # Customer-facing business milestones
    customer_flow_source: Literal["browser_execution", "execution_timeline", "durable_events", "none"] = "none"
    auth_state: Literal["authenticated", "unauthenticated", "unknown"] = "unknown"
    reauth_handoff_required: bool = False
    blocked_reason: Optional[str] = None
    context_freshness_seconds: Optional[int] = None
    context_quality_score: Optional[int] = None
    auth_policy: str = "session_only"
    auth_probe_final_url: Optional[str] = None
    auth_probe_at: Optional[str] = None
    auth_profile_state: Literal["healthy", "stale", "blocked", "unknown"] = "unknown"
    reauth_requested_at: Optional[str] = None
    managed_auth_provider: Literal["xero", "google", "unknown"] = "unknown"
    browser_context_request_id: Optional[str] = None
    # Bookkeeper completion diagnostics (admin/debug surfaces)
    bookkeeper_evidence: Optional[dict] = None
    completion_gate: Literal["browser_verification", "json", "evidence", "none"] = "none"
    completion_gate_reason: Optional[str] = None
    bookkeeper_auth_handoff_source: Optional[Literal["cookies_only", "storage_state"]] = None
    research_auth_handoff_source: Optional[Literal["cookies_only", "storage_state"]] = None
    lease_age_seconds: Optional[int] = None
    last_durable_event_at: Optional[str] = None
    stalled: bool = False
    fork_created_by: Optional[str] = None  # created_by on latest durable fork ("bookkeeper-worker", "choreo-worker", etc.)
    audit_mode_preference: Literal["timeline", "retro_video"] = "timeline"
    audit_mode_effective: Literal["timeline", "retro_video"] = "timeline"
    audit_fallback_applied: bool = False
    audit_fallback_reason: Optional[str] = None
    audit_videos: list[AuditVideoEntry] = []
    worker_flows: list[WorkerFlowSection] = []
    audit_domain: Literal["finance", "growth", "engineering", "unknown"] = "finance"


@router.get("/execution/{task_id}", response_model=ExecutionDetailResponse)
async def get_execution_detail(
    task_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get detailed execution info for a specific task.

    Returns timeline of actions taken during research, current status,
    and live view URL if available.
    """
    # Find the task
    result = await db.execute(
        select(Task).where(Task.id == task_id)
    )
    task = result.scalar_one_or_none()

    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    # Verify user is member of the business profile
    if task.business_profile_id:
        role = await rbac.get_user_role_in_profile(task.business_profile_id, current_user, db)
        if not role:
            raise HTTPException(status_code=403, detail="Not a member of this business profile")

    timeline: list[dict] = []
    execution_timeline = task.execution_timeline
    extracted_data = task.extracted_data or {}
    browser_execution = extracted_data.get("browserExecution", {})
    attempts = browser_execution.get("attempts", []) if isinstance(browser_execution, dict) else []
    timeline_source_task_id: Optional[str] = None
    timeline_source: Literal["browser_execution", "execution_timeline", "durable_events", "none"] = "none"
    timeline_missing_reason: Optional[str] = None
    source_task: Optional[Task] = None
    fork_created_by: Optional[str] = None
    audit_domain = infer_task_audit_domain(task.task_type, extracted_data)
    audit_mode_preference = normalize_audit_mode(task.audit_mode_preference)
    audit_videos: list[AuditVideoEntry] = []
    growth_worker_task: Optional[GrowthWorkerTask] = None

    def _append_audit_video(
        *,
        worker: str,
        stage: str,
        url: Optional[str],
        duration_seconds: Optional[float] = None,
    ) -> None:
        audit_videos.append(
            AuditVideoEntry(
                worker=worker,
                stage=stage,
                url=url,
                duration_seconds=duration_seconds,
                available=bool(url),
            )
        )

    def _finance_worker_label(candidate_task: Task) -> str:
        task_type = str(candidate_task.task_type or "").lower()
        leased_by = str(candidate_task.leased_by or "").lower()
        if "bookkeep" in task_type or "bookkeep" in leased_by:
            return "bookkeeper"
        if task_type == "reconciliation":
            return "reconciliation"
        return "research"

    if task.source_task_id:
        source_result = await db.execute(select(Task).where(Task.id == task.source_task_id))
        source_task = source_result.scalar_one_or_none()
        if source_task and source_task.business_profile_id == task.business_profile_id:
            timeline_source_task_id = str(source_task.id)
            if source_task.session_recording_url:
                _append_audit_video(
                    worker=_finance_worker_label(source_task),
                    stage="source_task",
                    url=source_task.session_recording_url,
                    duration_seconds=source_task.session_recording_duration,
                )

    if task.session_recording_url:
        _append_audit_video(
            worker=_finance_worker_label(task),
            stage="task",
            url=task.session_recording_url,
            duration_seconds=task.session_recording_duration,
        )

    if audit_domain == "growth":
        raw_growth_worker_task_id = extracted_data.get("growth_worker_task_id")
        try:
            growth_worker_task_id = UUID(str(raw_growth_worker_task_id)) if raw_growth_worker_task_id else None
        except Exception:
            growth_worker_task_id = None
        if growth_worker_task_id:
            growth_result = await db.execute(
                select(GrowthWorkerTask).where(GrowthWorkerTask.id == growth_worker_task_id)
            )
            growth_worker_task = growth_result.scalar_one_or_none()

    # Deterministic resolution order:
    # 1) current task browserExecution, 2) source task browserExecution, 3) execution_timeline, 4) durable events.
    if not attempts and source_task:
        source_extracted_data = source_task.extracted_data or {}
        source_browser_execution = source_extracted_data.get("browserExecution", {})
        source_attempts = source_browser_execution.get("attempts", []) if isinstance(source_browser_execution, dict) else []
        if source_attempts:
            browser_execution = source_browser_execution
            attempts = source_attempts

    if attempts:
        timeline_source = "browser_execution"
    elif not execution_timeline and source_task and source_task.execution_timeline:
        execution_timeline = source_task.execution_timeline
        timeline_source = "execution_timeline"
    elif execution_timeline:
        timeline_source = "execution_timeline"

    def _normalize_confidence(value: object) -> Optional[float]:
        if value is None or isinstance(value, bool):
            return None
        try:
            score = float(value)
        except (TypeError, ValueError):
            return None
        if score > 1.0 and score <= 100.0:
            score = score / 100.0
        return max(0.0, min(1.0, score))

    def _classify_research_task(description: str) -> str:
        text = (description or "").lower()
        if "invoice" in text:
            return "gmail_invoice_search"
        if "calendar" in text or "event" in text:
            return "calendar_event_search"
        if "context" in text or "thread" in text or "email" in text:
            return "gmail_context_search"
        return "research"

    def _classify_growth_task(description: str, task_type_value: str) -> str:
        text = (description or "").lower()
        if "radar" in text or "signal" in text or task_type_value == "radar_scan":
            return "radar_action"
        if "lead" in text or "enrich" in text or task_type_value == "lead_enrichment":
            return "lead_action"
        if "experiment" in text or task_type_value == "experiment_run":
            return "experiment_action"
        if "artifact" in text or task_type_value == "artifact_generation":
            return "artifact_action"
        return "growth_action"

    def _compact_desc(description: str) -> str:
        text = (description or "").strip()
        if not text:
            return "Action"
        return text if len(text) <= 120 else f"{text[:117]}..."

    bookkeeper_context = (
        str(task.task_type or "").strip().lower() in {"bookkeeping", "reconciliation"}
        or "bookkeep" in str(task.leased_by or "").lower()
        or any(
            key in extracted_data
            for key in [
                "bookkeeper_result",
                "bookkeeper_success",
                "bookkeeper_completion_gate",
                "bookkeeper_error_meta",
            ]
        )
    )

    def _clean_bookkeeper_label(description: str, event_type: str = "") -> Optional[str]:
        text = (description or "").strip()
        if not text:
            return None
        lowered = text.lower()
        event_type_lower = (event_type or "").strip().lower()

        # Suppress verbose LLM chatter that is not an operator-visible action.
        if lowered.startswith("model_output=") or "agentoutput(thinking=" in lowered:
            return None

        if "auth preflight failed" in lowered:
            return "Auth preflight failed"
        if "load-task" in lowered or "load task" in lowered:
            return "Loaded reconciliation task"
        if "go.xero.com" in lowered or "bank rec" in lowered or "bankrec" in lowered:
            return "Opened bank reconciliation workspace"
        if "statement line" in lowered or ("found" in lowered and "transaction" in lowered):
            return "Located statement line"
        if "selected" in lowered and ("transaction" in lowered or "account" in lowered or "software" in lowered):
            return "Selected reconciliation match"
        if "typed" in lowered and "description" in lowered:
            return "Filled reconciliation description"
        if "clicked" in lowered and (
            "reconcile" in lowered
            or '"ok"' in lowered
            or "role=button \"ok\"" in lowered
            or "role=button \"reconcile\"" in lowered
        ):
            return "Confirmed reconciliation"
        if "verify" in lowered and "recon" in lowered:
            return "Verified reconciliation result"
        if "error code: 404" in lowered:
            return "Xero transient error handled"
        if event_type_lower == "navigate" and "xero" in lowered:
            return "Navigated in Xero"

        return _compact_desc(text)

    def _build_ingestion_flow_steps() -> list[dict]:
        if audit_domain != "finance" or not isinstance(extracted_data, dict):
            return []

        ingestion_status = str(extracted_data.get("ingestion_status") or "").strip().lower()
        ingestion_meta = (
            extracted_data.get("ingestion_result_meta")
            if isinstance(extracted_data.get("ingestion_result_meta"), dict)
            else {}
        )
        if not ingestion_status and not ingestion_meta:
            return []

        steps: list[dict] = []
        started_ts = task.leased_at.isoformat() if task.leased_at else None

        def _push(
            label: str,
            *,
            outcome: str = "success",
            timestamp: Optional[str] = None,
            details: Optional[dict] = None,
        ) -> None:
            steps.append(
                {
                    "step_number": 0,
                    "task": "ingestion",
                    "label": _compact_desc(label),
                    "outcome": outcome,
                    "source": "ingestion",
                    "timestamp": timestamp,
                    "details": details or {},
                }
            )

        _push("Ingestion started", outcome="start", timestamp=started_ts)

        doc_meta = ingestion_meta.get("doccli") if isinstance(ingestion_meta.get("doccli"), dict) else {}
        if doc_meta:
            doc_found = bool(doc_meta.get("found"))
            _push(
                "Document evidence resolved" if doc_found else "No document evidence",
                outcome="success" if doc_found else "start",
                details={"doccli_job_id": doc_meta.get("job_id"), "found": doc_found},
            )

        accounting_meta = ingestion_meta.get("accounting") if isinstance(ingestion_meta.get("accounting"), dict) else {}
        if accounting_meta:
            provider = str(accounting_meta.get("provider") or "").strip()
            matched = bool(accounting_meta.get("matched"))
            label = "Accounting context matched"
            if provider:
                label = f"{label} ({provider})" if matched else f"No accounting match ({provider})"
            elif not matched:
                label = "No accounting context match"
            _push(
                label,
                outcome="success" if matched else "start",
                details={"provider": provider or None, "matched": matched},
            )

        mail_meta = ingestion_meta.get("mail") if isinstance(ingestion_meta.get("mail"), dict) else {}
        providers_meta = mail_meta.get("providers") if isinstance(mail_meta.get("providers"), dict) else {}
        if providers_meta:
            mail_matches = 0
            mail_attachments = 0
            mail_fx_instances = 0
            for provider_payload in providers_meta.values():
                if not isinstance(provider_payload, dict):
                    continue
                try:
                    mail_matches += int(provider_payload.get("matches") or 0)
                except (TypeError, ValueError):
                    pass
                try:
                    mail_attachments += int(provider_payload.get("attachments") or 0)
                except (TypeError, ValueError):
                    pass
                fx_instances = provider_payload.get("fx_instances")
                if isinstance(fx_instances, list):
                    mail_fx_instances += len(fx_instances)
            mail_label = f"Mail search completed ({mail_matches} matches, {mail_attachments} attachments)"
            if mail_fx_instances > 0:
                mail_label = f"{mail_label}, {mail_fx_instances} FX candidates"
            _push(
                mail_label,
                outcome="success" if (mail_matches > 0 or mail_attachments > 0) else "start",
                details={"providers": providers_meta, "query": mail_meta.get("query"), "fx_instances": mail_fx_instances},
            )

        decision_meta = ingestion_meta.get("decision") if isinstance(ingestion_meta.get("decision"), dict) else {}
        decision_reason = str(
            decision_meta.get("decision_reason")
            or extracted_data.get("ingestion_decision_reason")
            or ingestion_status
            or "computed"
        )
        skip_research = bool(
            decision_meta.get("skip_research")
            if "skip_research" in decision_meta
            else extracted_data.get("ingestion_skip_research")
        )
        confidence = _normalize_confidence(
            decision_meta.get("confidence_score")
            if "confidence_score" in decision_meta
            else extracted_data.get("ingestion_confidence_score")
        )
        confidence_label = f"{confidence * 100:.0f}%" if confidence is not None else "n/a"
        _push(
            f"Ingestion decision computed ({decision_reason}, confidence {confidence_label})",
            outcome="error" if ingestion_status == "failed" else "success",
            details={
                "status": ingestion_status or None,
                "decision_reason": decision_reason,
                "skip_research": skip_research,
                "confidence_score": confidence,
            },
        )

        if ingestion_status == "failed":
            _push("Ingestion failed", outcome="error")
        elif skip_research:
            _push("Ingestion skipped browser research", outcome="success")
        else:
            _push("Ingestion handed off to browser research", outcome="success")

        return steps

    for attempt in attempts:
        started_at = attempt.get("started_at") or attempt.get("timestamp")
        # Add attempt start
        if started_at:
            timeline.append({
                "type": "start",
                "timestamp": started_at,
                "description": (
                    f"Bookkeeper attempt #{attempt.get('attempt_number', attempt.get('attempt', 1))} started"
                    if bookkeeper_context
                    else f"Research attempt #{attempt.get('attempt_number', 1)} started"
                ),
                "worker_id": attempt.get("worker_id"),
            })

        # Add history events from browser-use
        history = attempt.get("history", [])
        for event in history:
            if isinstance(event, dict):
                timeline.append({
                    "type": event.get("type", "action"),
                    "timestamp": event.get("timestamp"),
                    "description": event.get("description", str(event)),
                    "url": event.get("url"),
                    "element": event.get("element"),
                })
            elif isinstance(event, str):
                timeline.append({
                    "type": "action",
                    "description": event,
                })

        # Add result
        if attempt.get("research_completed_at"):
            attempt_score = _normalize_confidence(
                attempt.get("attempt_confidence", attempt.get("research_confidence"))
            ) or 0.0
            timeline.append({
                "type": "complete",
                "timestamp": attempt["research_completed_at"],
                "description": f"Research complete - Attempt score: {attempt_score * 100:.0f}%",
                "result": attempt.get("result"),
            })
        elif attempt.get("failed_at"):
            timeline.append({
                "type": "error",
                "timestamp": attempt["failed_at"],
                "description": f"Research failed: {attempt.get('error', {}).get('reason', 'Unknown error')}",
            })

    if not timeline and not execution_timeline:
        session_ids: list[UUID] = [task.id]
        if task.source_task_id and task.source_task_id not in session_ids:
            session_ids.append(task.source_task_id)

        durable_events: list[DurableSessionEvent] = []
        for session_id in session_ids:
            fork_result = await db.execute(
                select(DurableSessionFork)
                .where(DurableSessionFork.session_id == session_id)
                .order_by(DurableSessionFork.created_at.desc())
                .limit(1)
            )
            latest_fork = fork_result.scalar_one_or_none()
            if not latest_fork:
                continue
            if fork_created_by is None:
                fork_created_by = latest_fork.created_by
            event_result = await db.execute(
                select(DurableSessionEvent)
                .where(
                    DurableSessionEvent.session_id == session_id,
                    DurableSessionEvent.fork_id == latest_fork.id,
                )
                .order_by(DurableSessionEvent.seq.asc())
            )
            durable_events.extend(event_result.scalars().all())

        def _describe_durable_event(event_type: str, payload: dict) -> str:
            step_name = str(payload.get("step_name") or payload.get("step") or "").strip().lower()
            result_payload = payload.get("result") if isinstance(payload.get("result"), dict) else {}

            if step_name == "ingestion":
                if event_type == ds.DurableSessionEventTypes.STEP_STARTED:
                    return "Ingestion started"
                if event_type == ds.DurableSessionEventTypes.STEP_COMPLETED:
                    status = str(result_payload.get("status") or payload.get("status") or "").strip().lower()
                    invoice_found = bool(result_payload.get("invoice_found"))
                    skip_research = bool(result_payload.get("skip_research") or payload.get("skip_research"))
                    confidence = _normalize_confidence(result_payload.get("confidence") or payload.get("confidence"))
                    parts: list[str] = []
                    if status:
                        parts.append(status)
                    parts.append("invoice found" if invoice_found else "invoice not found")
                    if skip_research:
                        parts.append("skip research")
                    if confidence is not None:
                        parts.append(f"{confidence * 100:.0f}%")
                    return f"Ingestion completed ({', '.join(parts)})" if parts else "Ingestion completed"
                if event_type == ds.DurableSessionEventTypes.STEP_FAILED:
                    error = payload.get("error")
                    return f"Ingestion failed: {error}" if error else "Ingestion failed"

            source = str(payload.get("source") or result_payload.get("source") or "").strip().lower()
            if event_type == ds.DurableSessionEventTypes.CONFIDENCE_COMPUTED and source == "ingestion_agent":
                confidence = _normalize_confidence(payload.get("confidence"))
                return (
                    f"Ingestion confidence computed ({confidence * 100:.0f}%)"
                    if confidence is not None
                    else "Ingestion confidence computed"
                )

            if event_type == ds.DurableSessionEventTypes.GRADUATION_COMPLETED and source == "ingestion_agent":
                return "Graduated from ingestion"

            return str(
                payload.get("description")
                or payload.get("step_name")
                or payload.get("step")
                or payload.get("reason")
                or payload.get("error")
                or event_type.replace("_", " ").title()
            )

        seen_event_keys: set[tuple[str, Optional[str], Optional[str]]] = set()
        for event in sorted(
            durable_events,
            key=lambda e: (
                e.created_at.isoformat() if e.created_at else "",
                e.seq or 0,
            ),
        ):
            payload = event.payload or {}
            event_type = event.event_type or "EVENT"
            dedupe_key = (
                event_type,
                event.created_at.isoformat() if event.created_at else None,
                event.idempotency_key,
            )
            if dedupe_key in seen_event_keys:
                continue
            seen_event_keys.add(dedupe_key)

            if event_type.endswith("_FAILED"):
                mapped_type = "error"
            elif event_type.endswith("_COMPLETED"):
                mapped_type = "complete"
            elif event_type.endswith("_STARTED") or event_type == ds.DurableSessionEventTypes.TASK_LEASED:
                mapped_type = "start"
            else:
                mapped_type = "action"

            description = _describe_durable_event(event_type, payload)

            timeline.append(
                {
                    "type": mapped_type,
                    "timestamp": event.created_at.isoformat() if event.created_at else None,
                    "description": str(description),
                    "result": payload.get("result"),
                    "step_name": payload.get("step_name") if isinstance(payload, dict) else None,
                }
            )

        if timeline:
            timeline_source = "durable_events"
        else:
            timeline_source = "none"
            timeline_missing_reason = "no_browser_artifacts_and_no_durable_events"

    # Sort timeline by timestamp
    timeline.sort(key=lambda x: x.get("timestamp") or "")

    is_executing = task.status == TaskStatus.LEASED.value
    timeline_state = "completed"
    if is_executing and not attempts:
        timeline_state = "waiting_for_first_step"
        _worker_label = "Bookkeeper" if (task.leased_by or "").lower().find("bookkeeper") >= 0 else "Research"
        timeline.append({
            "type": "start",
            "timestamp": task.leased_at.isoformat() if task.leased_at else None,
            "description": f"{_worker_label} attempt #{task.attempt_count or 1} started",
            "worker_id": task.leased_by,
        })
    elif attempts:
        timeline_state = "has_attempt_data"

    if timeline_source == "none" and execution_timeline:
        timeline_source = "execution_timeline"
    elif timeline_source == "none" and timeline:
        timeline_source = "durable_events"

    # Resolve fork_created_by if not yet populated (e.g. when execution_timeline was used and the
    # durable-events block was skipped).  This single-row query is cheap and ensures the UI always
    # knows which worker owns the trace so it can label it correctly (bookkeeper vs research).
    if fork_created_by is None:
        _fork_res = await db.execute(
            select(DurableSessionFork)
            .where(DurableSessionFork.session_id == task.id)
            .order_by(DurableSessionFork.created_at.desc())
            .limit(1)
        )
        _latest = _fork_res.scalar_one_or_none()
        if _latest:
            fork_created_by = _latest.created_by

    timeline_event_count = len(execution_timeline or []) if timeline_source == "execution_timeline" else len(timeline)
    flow_steps: list[dict] = []
    flow_index = 1

    # Prefer explicit execution_timeline when available (bookkeeper/lightpanda style).
    if execution_timeline:
        for step in execution_timeline:
            if not isinstance(step, dict):
                continue
            flow_steps.append(
                {
                    "step_number": step.get("step_number") or flow_index,
                    "task": "bookkeeping",
                    "label": _compact_desc(str(step.get("action", "step"))),
                    "outcome": "success" if step.get("success") else "error",
                    "source": "execution_timeline",
                    "timestamp": None,
                    "details": {
                        "url": step.get("url"),
                        "error": step.get("error"),
                        "duration_ms": step.get("duration_ms"),
                    },
                }
            )
            flow_index += 1
    # Build concise research/browser steps from browser attempts.
    elif attempts:
        for attempt in attempts:
            attempt_no = attempt.get("attempt_number") or attempt.get("attempt") or 1
            attempt_started_at = attempt.get("started_at") or attempt.get("timestamp")
            attempt_task = "bookkeeping" if bookkeeper_context else "research"
            flow_steps.append(
                {
                    "step_number": flow_index,
                    "task": attempt_task,
                    "label": (
                        f"Bookkeeper attempt {attempt_no} started"
                        if bookkeeper_context
                        else f"Attempt {attempt_no} started"
                    ),
                    "outcome": "start",
                    "source": "browser_execution",
                    "timestamp": attempt_started_at,
                    "details": {"worker_id": attempt.get("worker_id")},
                }
            )
            flow_index += 1
            for event in attempt.get("history", []):
                if isinstance(event, dict):
                    raw_description = str(event.get("description", event.get("type", "action")))
                    event_type = str(event.get("type", "action"))
                    if bookkeeper_context:
                        cleaned = _clean_bookkeeper_label(raw_description, event_type)
                        if not cleaned:
                            continue
                        description = cleaned
                        flow_task = "bookkeeping"
                        lower_desc = description.lower()
                        outcome = (
                            "error"
                            if event_type == "error" or "error" in lower_desc or "failed" in lower_desc
                            else "success"
                        )
                    else:
                        description = _compact_desc(raw_description)
                        flow_task = _classify_research_task(description)
                        outcome = "error" if event.get("type") == "error" else "success"
                    flow_steps.append(
                        {
                            "step_number": flow_index,
                            "task": flow_task,
                            "label": description,
                            "outcome": outcome,
                            "source": "browser_execution",
                            "timestamp": event.get("timestamp"),
                            "details": {"url": event.get("url")},
                        }
                    )
                    flow_index += 1
                elif isinstance(event, str):
                    if bookkeeper_context:
                        cleaned = _clean_bookkeeper_label(event)
                        if not cleaned:
                            continue
                        description = cleaned
                        flow_task = "bookkeeping"
                    else:
                        description = _compact_desc(event)
                        flow_task = _classify_research_task(description)
                    flow_steps.append(
                        {
                            "step_number": flow_index,
                            "task": flow_task,
                            "label": description,
                            "outcome": "success",
                            "source": "browser_execution",
                            "timestamp": None,
                            "details": {},
                        }
                    )
                    flow_index += 1
            if attempt.get("research_completed_at"):
                flow_steps.append(
                    {
                        "step_number": flow_index,
                        "task": attempt_task,
                        "label": "Bookkeeper attempt completed" if bookkeeper_context else "Attempt completed",
                        "outcome": "success",
                        "source": "browser_execution",
                        "timestamp": attempt.get("research_completed_at"),
                        "details": {"result": attempt.get("result")},
                    }
                )
                flow_index += 1
            elif attempt.get("failed_at"):
                flow_steps.append(
                    {
                        "step_number": flow_index,
                        "task": attempt_task,
                        "label": _compact_desc(str(attempt.get("error", {}).get("reason", "Attempt failed"))),
                        "outcome": "error",
                        "source": "browser_execution",
                        "timestamp": attempt.get("failed_at"),
                        "details": {},
                    }
                )
                flow_index += 1
    # Fall back to durable event timeline if that's all we have.
    elif timeline:
        for event in timeline:
            description = _compact_desc(str(event.get("description", "event")))
            flow_steps.append(
                {
                    "step_number": flow_index,
                    "task": "durable_trace",
                    "label": description,
                    "outcome": event.get("type") or "action",
                    "source": "durable_events",
                    "timestamp": event.get("timestamp"),
                    "details": {"result": event.get("result")},
                }
            )
            flow_index += 1

    if audit_domain == "finance":
        ingestion_flow_steps = _build_ingestion_flow_steps()
        has_ingestion_labels = any("ingestion" in str(step.get("label", "")).lower() for step in flow_steps)
        if ingestion_flow_steps and not has_ingestion_labels:
            combined_steps = ingestion_flow_steps + flow_steps
            flow_steps = []
            for idx, step in enumerate(combined_steps, start=1):
                next_step = dict(step)
                next_step["step_number"] = idx
                flow_steps.append(next_step)

    growth_result_payload = (
        growth_worker_task.result
        if growth_worker_task and isinstance(growth_worker_task.result, dict)
        else {}
    )
    growth_task_type = (
        str(growth_worker_task.task_type or "").strip().lower()
        if growth_worker_task
        else ""
    )
    growth_history = (
        growth_result_payload.get("history")
        if isinstance(growth_result_payload, dict)
        else None
    )
    if audit_domain == "growth":
        if isinstance(growth_history, list) and growth_history:
            timeline = []
            for item in growth_history:
                if isinstance(item, dict):
                    description = _compact_desc(
                        str(
                            item.get("description")
                            or item.get("action")
                            or item.get("type")
                            or "Growth action"
                        )
                    )
                    event_type = str(item.get("type") or "action")
                    timestamp = item.get("timestamp")
                    timeline.append(
                        {
                            "type": event_type,
                            "timestamp": timestamp,
                            "description": description,
                            "url": item.get("url"),
                        }
                    )
                elif isinstance(item, str):
                    timeline.append(
                        {
                            "type": "action",
                            "description": _compact_desc(item),
                        }
                    )
            timeline.sort(key=lambda x: x.get("timestamp") or "")
            timeline_source = "browser_execution"
            timeline_missing_reason = None
            timeline_state = "has_attempt_data" if timeline else timeline_state
            timeline_event_count = len(timeline)

            flow_steps = []
            flow_index = 1
            for event in timeline:
                flow_steps.append(
                    {
                        "step_number": flow_index,
                        "task": _classify_growth_task(str(event.get("description", "")), growth_task_type),
                        "label": _compact_desc(str(event.get("description", "Growth action"))),
                        "outcome": "error" if str(event.get("type", "")).lower() == "error" else "success",
                        "source": "browser_execution",
                        "timestamp": event.get("timestamp"),
                        "details": {"url": event.get("url")},
                    }
                )
                flow_index += 1

        raw_recordings = (
            growth_result_payload.get("recording_urls")
            if isinstance(growth_result_payload, dict)
            else None
        )
        if isinstance(raw_recordings, list):
            for index, recording_url in enumerate(raw_recordings, start=1):
                _append_audit_video(
                    worker="growth_worker",
                    stage=f"{growth_task_type or 'growth_task'}_{index}",
                    url=str(recording_url) if recording_url else None,
                    duration_seconds=None,
                )

    def _growth_worker_key_from_task_type(task_type_value: str) -> str:
        value = str(task_type_value or "").strip().lower()
        if value == "radar_scan":
            return "growth_signal_worker"
        if value == "experiment_run":
            return "growth_market_sim_worker"
        if value == "lead_enrichment":
            return "growth_leads_worker"
        if value == "artifact_generation":
            return "growth_playbook_worker"
        if value == "signal_analysis":
            return "growth_signal_worker"
        return "growth_worker"

    def _worker_label_for_key(worker_key: str) -> str:
        labels = {
            "ingestion_worker": "Ingestion Worker",
            "research_worker": "Research Worker",
            "bookkeeper_worker": "Bookkeeper Worker",
            "growth_signal_worker": "Signal Worker",
            "growth_market_sim_worker": "Market Sim Worker",
            "growth_leads_worker": "Leads Worker",
            "growth_playbook_worker": "Playbook Worker",
            "growth_worker": "Growth Worker",
        }
        return labels.get(worker_key, "Worker")

    def _worker_key_for_flow_step(step: dict) -> str:
        task_name = str(step.get("task") or "").strip().lower()
        label = str(step.get("label") or "").strip().lower()
        if audit_domain == "growth":
            growth_default = _growth_worker_key_from_task_type(growth_task_type)
            if "experiment" in task_name or "market sim" in label:
                return "growth_market_sim_worker"
            if "lead" in task_name or "lead" in label:
                return "growth_leads_worker"
            if "artifact" in task_name or "playbook" in label:
                return "growth_playbook_worker"
            if "radar" in task_name or "signal" in task_name or "radar" in label or "signal" in label:
                return "growth_signal_worker"
            return growth_default

        # Finance/other domains
        if "ingestion" in task_name or "ingestion" in label:
            return "ingestion_worker"
        if (
            "bookkeep" in task_name
            or "bookkeep" in label
            or "reconciliation" in task_name
            or "reconcile" in label
        ):
            return "bookkeeper_worker"
        return "research_worker"

    def _worker_key_for_video(video: AuditVideoEntry) -> str:
        worker_name = str(video.worker or "").strip().lower()
        stage = str(video.stage or "").strip().lower()
        merged = f"{worker_name} {stage}"
        if audit_domain == "growth":
            growth_default = _growth_worker_key_from_task_type(growth_task_type)
            if "experiment" in merged or "market_sim" in merged or "market sim" in merged:
                return "growth_market_sim_worker"
            if "lead" in merged:
                return "growth_leads_worker"
            if "artifact" in merged or "playbook" in merged:
                return "growth_playbook_worker"
            if "radar" in merged or "signal" in merged:
                return "growth_signal_worker"
            return growth_default

        if "ingestion" in merged:
            return "ingestion_worker"
        if "bookkeep" in merged or "reconciliation" in merged:
            return "bookkeeper_worker"
        return "research_worker"

    worker_flow_map: dict[str, dict] = {}
    worker_flow_order: list[str] = []

    def _ensure_worker_section(worker_key: str, source_hint: Optional[str] = None) -> dict:
        if worker_key not in worker_flow_map:
            worker_flow_map[worker_key] = {
                "worker": worker_key,
                "worker_label": _worker_label_for_key(worker_key),
                "source": source_hint or "none",
                "flow_steps": [],
                "videos": [],
            }
            worker_flow_order.append(worker_key)
        section = worker_flow_map[worker_key]
        if source_hint and str(section.get("source") or "none") == "none":
            section["source"] = source_hint
        return section

    for step in flow_steps:
        if not isinstance(step, dict):
            continue
        worker_key = _worker_key_for_flow_step(step)
        source_hint = str(step.get("source") or timeline_source or "none")
        section = _ensure_worker_section(worker_key, source_hint)
        next_step = dict(step)
        next_step["step_number"] = len(section["flow_steps"]) + 1
        section["flow_steps"].append(next_step)

    for video in audit_videos:
        worker_key = _worker_key_for_video(video)
        section = _ensure_worker_section(worker_key, timeline_source or "none")
        section["videos"].append(video)

    preferred_worker_order = (
        [
            "growth_signal_worker",
            "growth_market_sim_worker",
            "growth_leads_worker",
            "growth_playbook_worker",
            "growth_worker",
        ]
        if audit_domain == "growth"
        else ["ingestion_worker", "research_worker", "bookkeeper_worker"]
    )
    ordered_worker_keys = [key for key in preferred_worker_order if key in worker_flow_map]
    ordered_worker_keys.extend([key for key in worker_flow_order if key not in ordered_worker_keys])
    worker_flows = [
        WorkerFlowSection(
            worker=worker_flow_map[key]["worker"],
            worker_label=worker_flow_map[key]["worker_label"],
            source=str(worker_flow_map[key]["source"] or "none"),
            flow_steps=worker_flow_map[key]["flow_steps"],
            videos=worker_flow_map[key]["videos"],
        )
        for key in ordered_worker_keys
    ]

    # Graduation metadata for UI clarity (backward-compatible additive fields)
    research_results = extracted_data.get("research_results", {}) if isinstance(extracted_data, dict) else {}
    research_results_meta = extracted_data.get("research_results_meta", {}) if isinstance(extracted_data, dict) else {}
    graduation_confidence = _normalize_confidence(
        research_results_meta.get("graduation_confidence")
    )
    if graduation_confidence is None:
        graduation_confidence = _normalize_confidence(research_results.get("overall_confidence"))
    if graduation_confidence is None:
        graduation_confidence = _normalize_confidence(task.confidence_score)

    graduation_threshold = _normalize_confidence(
        research_results_meta.get("graduation_threshold")
    ) or max(0.0, min(1.0, float(settings.GRADUATION_CONFIDENCE_THRESHOLD)))

    graduation_reason = research_results_meta.get("graduation_reason")
    if not graduation_reason and graduation_confidence is not None:
        if bool(research_results.get("invoice_found")):
            graduation_reason = "invoice_found"
        elif graduation_confidence >= graduation_threshold:
            graduation_reason = "threshold_met"
        else:
            graduation_reason = "below_threshold"

    def _contains_any(value: str, needles: list[str]) -> bool:
        text = (value or "").lower()
        return any(needle in text for needle in needles)

    def _to_bool(value: object) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in {"true", "1", "yes"}
        return bool(value)

    def _candidate_timestamps() -> list[str]:
        values: list[str] = []
        for item in timeline:
            timestamp = item.get("timestamp")
            if timestamp:
                values.append(str(timestamp))
        for item in flow_steps:
            timestamp = item.get("timestamp")
            if timestamp:
                values.append(str(timestamp))
        return values

    candidate_timestamps = sorted(_candidate_timestamps())
    first_event_ts = candidate_timestamps[0] if candidate_timestamps else None

    # Build customer-facing milestone timeline (6 business labels max).
    customer_flow_steps: list[dict] = []
    next_customer_step = 1

    def _push_customer_step(
        label: str,
        outcome: str = "complete",
        timestamp: Optional[str] = None,
        details: Optional[dict] = None,
    ) -> None:
        nonlocal next_customer_step
        customer_flow_steps.append(
            {
                "step_number": next_customer_step,
                "label": label,
                "outcome": outcome,
                "timestamp": timestamp,
                "details": details or {},
            }
        )
        next_customer_step += 1

    timeline_desc = " ".join(str(event.get("description", "")) for event in timeline).lower()
    flow_desc = " ".join(str(step.get("label", "")) for step in flow_steps).lower()
    all_desc = f"{timeline_desc} {flow_desc}"

    if audit_domain == "finance" and bookkeeper_context:
        started_ts = task.leased_at.isoformat() if task.leased_at else first_event_ts
        _push_customer_step("Bookkeeper started", outcome="complete", timestamp=started_ts)

        if _contains_any(
            all_desc,
            [
                "xero",
                "bank rec",
                "bank reconciliation",
                "open reconciliation",
                "reconcile",
            ],
        ):
            _push_customer_step("Opened reconciliation workspace", outcome="complete", timestamp=first_event_ts)

        if _contains_any(
            all_desc,
            [
                "statement line",
                "selected reconciliation match",
                "match",
                "transaction",
                "located statement line",
            ],
        ):
            _push_customer_step("Matched statement line", outcome="complete", timestamp=first_event_ts)

        if _contains_any(
            all_desc,
            [
                "confirmed reconciliation",
                "submitted reconciliation",
                "clicked a \"reconcile\"",
                "clicked a role=button \"reconcile\"",
                "reconcile button",
            ],
        ) or _to_bool(extracted_data.get("bookkeeper_success")):
            _push_customer_step(
                "Submitted reconciliation",
                outcome="complete",
                timestamp=candidate_timestamps[-1] if candidate_timestamps else None,
            )

        completion_gate_value = str(extracted_data.get("bookkeeper_completion_gate") or "").strip().lower()
        if completion_gate_value in {"browser_verification", "json", "evidence"}:
            _push_customer_step(
                "Completion evidence verified",
                outcome="complete",
                timestamp=candidate_timestamps[-1] if candidate_timestamps else None,
                details={
                    "summary": completion_gate_value.replace("_", " "),
                    "gate_reason": extracted_data.get("bookkeeper_completion_gate_reason"),
                },
            )

        manual_review_required = _to_bool(extracted_data.get("bookkeeper_manual_review_required"))
        bookkeeper_error_meta = (
            extracted_data.get("bookkeeper_error_meta")
            if isinstance(extracted_data.get("bookkeeper_error_meta"), dict)
            else {}
        )
        blocked_reason_local = (
            str(bookkeeper_error_meta.get("blocked_reason") or extracted_data.get("blocked_reason") or "").strip().lower()
            if isinstance(extracted_data, dict)
            else ""
        )
        if manual_review_required or blocked_reason_local or task.status in {
            TaskStatus.FAILED.value,
            TaskStatus.REJECTED.value,
            TaskStatus.NEEDS_CONTEXT.value,
        }:
            _push_customer_step(
                "Result: requires intervention",
                outcome="error",
                timestamp=candidate_timestamps[-1] if candidate_timestamps else None,
                details={"blocked_reason": blocked_reason_local or None},
            )
        elif _to_bool(extracted_data.get("bookkeeper_success")) or task.status in {
            TaskStatus.APPROVED.value,
            TaskStatus.BOOKED.value,
            TaskStatus.COMPLETED.value,
        }:
            _push_customer_step(
                "Result: reconciled",
                outcome="complete",
                timestamp=candidate_timestamps[-1] if candidate_timestamps else None,
            )
        elif task.status in {TaskStatus.LEASED.value, TaskStatus.PENDING.value}:
            _push_customer_step(
                "Result: in progress",
                outcome="start",
                timestamp=candidate_timestamps[-1] if candidate_timestamps else None,
            )
        else:
            _push_customer_step(
                "Result: ready for review",
                outcome="complete",
                timestamp=candidate_timestamps[-1] if candidate_timestamps else None,
            )
    else:
        # Milestone 1: Research started
        started_ts = task.leased_at.isoformat() if task.leased_at else first_event_ts
        if started_ts or is_executing or timeline or flow_steps:
            _push_customer_step("Research started", outcome="complete", timestamp=started_ts)

        opened_gmail_or_calendar = _contains_any(
            all_desc,
            ["mail.google.com", "calendar.google.com", "opened gmail", "opened calendar", "gmail", "calendar"],
        ) or any(
            _contains_any(str(event.get("url", "")), ["mail.google.com", "calendar.google.com"])
            for event in timeline
        )
        if opened_gmail_or_calendar:
            _push_customer_step("Opened Gmail/Calendar", outcome="complete", timestamp=first_event_ts)

        searched_invoice = _contains_any(
            all_desc,
            [
                "searched for matching invoice",
                "invoice search",
                "gmail_invoice_search",
                "find invoice",
                "invoice found",
                "open the email",
                "extract invoice details",
            ],
        )
        if searched_invoice:
            _push_customer_step("Searched for matching invoice", outcome="complete", timestamp=first_event_ts)

        has_comparison_signal = _contains_any(
            all_desc,
            [
                "verify payment amount",
                "match_quality",
                "candidate_amount",
                "compared amount",
                "compared date",
                "fx",
                "currency",
                "usd",
                "gbp",
            ],
        ) or any(
            key in (research_results or {})
            for key in ["match_quality", "candidate_amounts", "candidate_matches", "currency_analysis"]
        )
        if has_comparison_signal:
            fx_note = None
            if _contains_any(all_desc, ["fx", "currency", "usd", "gbp"]) or "currency_analysis" in (research_results or {}):
                fx_note = "FX/currency signal detected"
            _push_customer_step(
                "Compared amount/date (FX note if needed)",
                outcome="complete",
                timestamp=first_event_ts,
                details={"fx_note": fx_note} if fx_note else {},
            )

        # Milestone 5: result summary
        result_label: Optional[str] = None
        if _to_bool(research_results.get("invoice_found")):
            result_label = "Result: matched"
        else:
            needs_context_flag = _to_bool(extracted_data.get("needs_context"))
            tags = extracted_data.get("tags") if isinstance(extracted_data.get("tags"), list) else []
            has_needs_context_tag = any(str(tag).lower() == "needs_context" for tag in tags)
            if needs_context_flag or has_needs_context_tag or graduation_reason == "below_threshold":
                result_label = "Result: needs context"
            elif graduation_reason in {"threshold_met", "invoice_found"}:
                result_label = "Result: matched"
            elif timeline or flow_steps:
                result_label = "Result: no match"

        if result_label:
            _push_customer_step(result_label, outcome="complete", timestamp=candidate_timestamps[-1] if candidate_timestamps else None)

        # Milestone 6: confidence + reason
        if graduation_confidence is not None:
            reason_value = graduation_reason or "computed"
            threshold_value = graduation_threshold if graduation_threshold is not None else settings.GRADUATION_CONFIDENCE_THRESHOLD
            _push_customer_step(
                "Confidence + reason",
                outcome="complete",
                timestamp=candidate_timestamps[-1] if candidate_timestamps else None,
                details={
                    "graduation_confidence": graduation_confidence,
                    "graduation_threshold": threshold_value,
                    "graduation_reason": reason_value,
                    "summary": f"{graduation_confidence * 100:.0f}% ({reason_value})",
                },
            )

    if audit_domain == "growth":
        customer_flow_steps = []
        next_customer_step = 1
        growth_stage_label = {
            "radar_scan": "Radar",
            "lead_enrichment": "Lead Enrichment",
            "artifact_generation": "Artifact",
            "signal_analysis": "Signal Analysis",
            "experiment_run": "Experiment",
        }.get(growth_task_type or "", "Growth")
        started_ts = task.leased_at.isoformat() if task.leased_at else first_event_ts
        _push_customer_step(
            f"{growth_stage_label} worker started",
            outcome="complete",
            timestamp=started_ts,
        )
        if flow_steps:
            _push_customer_step(
                "Worker action steps captured",
                outcome="complete",
                timestamp=first_event_ts,
                details={"step_count": len(flow_steps)},
            )
        signals_captured = 0
        if growth_worker_task and growth_worker_task.signals_captured:
            signals_captured = int(growth_worker_task.signals_captured)
        elif isinstance(growth_result_payload, dict):
            raw_signals_captured = growth_result_payload.get("signals_captured")
            if isinstance(raw_signals_captured, (int, float)):
                signals_captured = int(raw_signals_captured)
        if signals_captured > 0:
            _push_customer_step(
                "Signals captured",
                outcome="complete",
                timestamp=candidate_timestamps[-1] if candidate_timestamps else None,
                details={"signals_captured": signals_captured},
            )
        final_outcome = "complete"
        final_label = "Result: ready for audit"
        if task.status in {TaskStatus.FAILED.value, TaskStatus.REJECTED.value}:
            final_outcome = "error"
            final_label = "Result: worker failed"
        elif task.status in {TaskStatus.LEASED.value, TaskStatus.PENDING.value}:
            final_outcome = "start"
            final_label = "Result: worker in progress"
        _push_customer_step(
            final_label,
            outcome=final_outcome,
            timestamp=candidate_timestamps[-1] if candidate_timestamps else None,
        )

    customer_flow_source: Literal["browser_execution", "execution_timeline", "durable_events", "none"] = timeline_source

    bookkeeper_error_meta = extracted_data.get("bookkeeper_error_meta", {}) if isinstance(extracted_data, dict) else {}
    blocked_reason = None
    if isinstance(bookkeeper_error_meta, dict):
        blocked_reason = bookkeeper_error_meta.get("blocked_reason")
    if not blocked_reason and isinstance(research_results_meta, dict):
        blocked_reason = research_results_meta.get("blocked_reason")
    if not blocked_reason and isinstance(extracted_data, dict):
        blocked_reason = extracted_data.get("blocked_reason")
    blocked_reason = str(blocked_reason or "").strip().lower() or None
    AUTH_BLOCK_REASONS = {"waf_block", "policy_login_blocked", "login_wall", "mfa_required", "invalid_credentials"}

    auth_state_raw = extracted_data.get("auth_state", "unknown") if isinstance(extracted_data, dict) else "unknown"
    auth_state = str(auth_state_raw).lower()
    if auth_state not in {"authenticated", "unauthenticated", "unknown"}:
        auth_state = "unknown"
    reauth_handoff_required = bool(extracted_data.get("reauth_handoff_required", False)) if isinstance(extracted_data, dict) else False
    context_freshness_seconds = extracted_data.get("context_freshness_seconds") if isinstance(extracted_data, dict) else None
    context_quality_score = extracted_data.get("context_quality_score") if isinstance(extracted_data, dict) else None
    auth_policy = str(extracted_data.get("auth_policy", getattr(settings, "BOOKKEEPER_AUTH_MODE", "session_only"))) if isinstance(extracted_data, dict) else str(getattr(settings, "BOOKKEEPER_AUTH_MODE", "session_only"))
    if not auth_policy:
        auth_policy = "session_only"
    auth_probe_final_url = extracted_data.get("auth_probe_final_url") if isinstance(extracted_data, dict) else None
    auth_probe_at = extracted_data.get("auth_probe_at") if isinstance(extracted_data, dict) else None
    reauth_requested_at = extracted_data.get("reauth_requested_at") if isinstance(extracted_data, dict) else None
    auth_profile_state_raw = extracted_data.get("auth_profile_state") if isinstance(extracted_data, dict) else None
    if not auth_profile_state_raw and isinstance(extracted_data, dict):
            probe_meta = extracted_data.get("auth_state_probe")
            if isinstance(probe_meta, dict):
                auth_probe_final_url = auth_probe_final_url or probe_meta.get("final_url")
                auth_probe_at = auth_probe_at or probe_meta.get("ts")
                probe_blocked_reason = probe_meta.get("blocked_reason")
                if auth_state == "authenticated":
                    auth_profile_state_raw = "healthy"
                elif probe_blocked_reason in AUTH_BLOCK_REASONS:
                    auth_profile_state_raw = "blocked"
                elif auth_state == "unauthenticated":
                    auth_profile_state_raw = "stale"
    auth_profile_state = str(auth_profile_state_raw or "").lower()
    if auth_profile_state not in {"healthy", "stale", "blocked", "unknown"}:
        if blocked_reason in AUTH_BLOCK_REASONS:
            auth_profile_state = "blocked"
        elif auth_state == "authenticated":
            auth_profile_state = "healthy"
        elif auth_state == "unauthenticated":
            auth_profile_state = "stale"
        else:
            auth_profile_state = "unknown"

    # Suppress stale auth-wall signals once a task is explicitly healthy/authenticated.
    if (
        blocked_reason in AUTH_BLOCK_REASONS
        and auth_state == "authenticated"
        and not reauth_handoff_required
        and not reauth_requested_at
    ):
        blocked_reason = None
        if auth_profile_state == "blocked":
            auth_profile_state = "healthy"

    auth_probe_meta = extracted_data.get("auth_state_probe") if isinstance(extracted_data, dict) else None
    has_auth_probe_evidence = bool(auth_probe_final_url or auth_probe_at or isinstance(auth_probe_meta, dict))
    has_auth_handoff_signal = bool(
        reauth_handoff_required
        or auth_state == "unauthenticated"
        or auth_profile_state in {"blocked", "stale"}
        or blocked_reason in AUTH_BLOCK_REASONS
        or reauth_requested_at
    )
    # Avoid claiming authenticated unless this task actually carries auth-probe evidence.
    if auth_state == "authenticated" and not has_auth_probe_evidence and not has_auth_handoff_signal:
        auth_state = "unknown"
        if auth_profile_state == "healthy":
            auth_profile_state = "unknown"
    managed_auth_provider_raw = extracted_data.get("managed_auth_provider") if isinstance(extracted_data, dict) else None
    managed_auth_provider = str(managed_auth_provider_raw or "").strip().lower()
    if managed_auth_provider not in {"xero", "google"}:
        managed_auth_provider = "unknown"
    task_type_value = str(task.task_type or "").strip().lower()
    # Research tasks are Gmail-first by design; ignore stale xero markers.
    if task_type_value == TaskType.BANK_TRANSACTION.value and managed_auth_provider == "xero":
        managed_auth_provider = "unknown"
    if managed_auth_provider == "unknown":
        probe_url = str(auth_probe_final_url or "").strip().lower()
        if "accounts.google.com" in probe_url or "mail.google.com" in probe_url or "calendar.google.com" in probe_url:
            managed_auth_provider = "google"
        elif "xero.com" in probe_url:
            managed_auth_provider = "xero"
    if managed_auth_provider == "unknown":
        reason_text = str(extracted_data.get("needs_context_reason") or "").strip().lower() if isinstance(extracted_data, dict) else ""
        if any(token in reason_text for token in ("gmail", "calendar", "google")):
            managed_auth_provider = "google"
        elif "xero" in reason_text:
            managed_auth_provider = "xero"
    browser_context_request_id = None
    if isinstance(extracted_data, dict):
        browser_context_request_id = (
            extracted_data.get("browser_context_request_id")
            or extracted_data.get("context_request_id")
            or extracted_data.get("resume_context_request_id")
        )
    # If the task needs reauth but didn't persist a request id into extracted_data, resolve it
    # from the canonical BrowserContextRequest table so UI CTAs remain clickable.
    if not browser_context_request_id and task.business_profile_id:
        now = datetime.utcnow()
        req_result = await db.execute(
            select(BrowserContextRequest.id).where(
                and_(
                    BrowserContextRequest.task_id == task.id,
                    BrowserContextRequest.business_profile_id == task.business_profile_id,
                    BrowserContextRequest.status.in_(
                        [
                            BrowserContextRequestStatus.NEEDS_REAUTH.value,
                            BrowserContextRequestStatus.PENDING.value,
                        ]
                    ),
                    or_(
                        BrowserContextRequest.expires_at.is_(None),
                        BrowserContextRequest.expires_at >= now,
                    ),
                )
            ).order_by(BrowserContextRequest.created_at.desc()).limit(1)
        )
        browser_context_request_id = req_result.scalar_one_or_none()

    # Fallback: if the task is in an auth-blocked state, return the latest request id even if
    # it is already PROVIDED/EXPIRED. The takeover start endpoint can re-activate it.
    if (
        not browser_context_request_id
        and task.business_profile_id
        and (reauth_handoff_required or auth_state == "unauthenticated")
    ):
        req_result = await db.execute(
            select(BrowserContextRequest.id)
            .where(
                and_(
                    BrowserContextRequest.task_id == task.id,
                    BrowserContextRequest.business_profile_id == task.business_profile_id,
                )
            )
            .order_by(BrowserContextRequest.created_at.desc())
            .limit(1)
        )
        browser_context_request_id = req_result.scalar_one_or_none()

    if managed_auth_provider == "unknown" and browser_context_request_id:
        try:
            req_uuid = UUID(str(browser_context_request_id))
            req_obj = await db.get(BrowserContextRequest, req_uuid)
            req_meta = dict(req_obj.context_metadata or {}) if req_obj and isinstance(req_obj.context_metadata, dict) else {}
            req_provider = str(req_meta.get("managed_auth_provider") or "").strip().lower()
            if req_provider in {"xero", "google"}:
                managed_auth_provider = req_provider
            elif req_obj:
                req_domains = [str(domain or "").strip().lower() for domain in (req_obj.domains or [])]
                if any("google.com" in domain or "gmail.com" in domain for domain in req_domains):
                    managed_auth_provider = "google"
                elif any("xero.com" in domain for domain in req_domains):
                    managed_auth_provider = "xero"
        except Exception:
            logger.debug("execution_detail: failed to resolve managed auth provider from context request", exc_info=True)

    # Last resort: if we still don't have a request id but the task is auth-blocked, create one.
    # This avoids a UX dead-end where the UI cannot start takeover because no request row exists.
    if (
        not browser_context_request_id
        and task.business_profile_id
        and (reauth_handoff_required or auth_state == "unauthenticated")
        and (task.task_type in {"bookkeeping", "reconciliation", "bank_transaction"})
    ):
        try:
            from app.services.crypto import ContextCrypto
            from app.services.browser_context_rules import get_required_domains, get_required_storage_types

            now = datetime.utcnow()
            ttl_seconds = int(getattr(settings, "BOOKKEEPER_REAUTH_COOLDOWN_SECONDS", 600) or 600)
            expires_at = now + timedelta(seconds=max(300, ttl_seconds))
            crypto = ContextCrypto()
            domains = get_required_domains(task) or [".google.com", "mail.google.com", "calendar.google.com"]
            storage_types = get_required_storage_types(task) or ["cookies", "localStorage"]

            context_metadata = {
                "blocked_reason": blocked_reason or "login_wall",
                "reauth_requested_at": now.isoformat(),
                "created_by": "execution_detail_fallback",
            }
            if managed_auth_provider in {"xero", "google"}:
                context_metadata["managed_auth_provider"] = managed_auth_provider

            req = BrowserContextRequest(
                task_id=task.id,
                business_profile_id=task.business_profile_id,
                domains=domains,
                storage_types=storage_types,
                public_key=crypto.public_key,
                private_key_encrypted=crypto.encrypted_private_key,
                status=BrowserContextRequestStatus.NEEDS_REAUTH.value,
                expires_at=expires_at,
                context_metadata=context_metadata,
            )
            db.add(req)
            await db.flush()
            browser_context_request_id = req.id

            # Persist onto the task so future calls don't need to recreate.
            if isinstance(extracted_data, dict):
                extracted_data = dict(extracted_data)
                extracted_data["browser_context_request_id"] = str(browser_context_request_id)
                if managed_auth_provider in {"xero", "google"}:
                    extracted_data["managed_auth_provider"] = managed_auth_provider
                task.extracted_data = extracted_data
                await db.commit()
        except Exception:
            logger.exception("execution_detail: failed to create BrowserContextRequest fallback for task %s", task.id)

    auth_context_active = bool(
        reauth_handoff_required
        or auth_state == "unauthenticated"
        or auth_profile_state in {"blocked", "stale"}
        or blocked_reason in AUTH_BLOCK_REASONS
        or reauth_requested_at
        or browser_context_request_id
    )
    if managed_auth_provider == "unknown" and auth_context_active:
        if task_type_value in {TaskType.BOOKKEEPING.value, TaskType.RECONCILIATION.value}:
            managed_auth_provider = "xero"
        elif task_type_value == TaskType.BANK_TRANSACTION.value:
            managed_auth_provider = "google"

    # Determine VNC URL for live view
    # Timeline-first task types (research/bookkeeping) should not auto-route to VNC.
    vnc_url = None
    if (
        is_executing
        and task.execution_mode == "browser"
        and settings.LIVE_VIEW_ENABLED
    ):
        task_type = task.task_type or ""
        leased_by = (task.leased_by or "").lower()
        # These are "timeline-first" in the app. They should not auto-route to VNC.
        # Bookkeeper worker runs headless, so VNC is misleading even if globally enabled.
        timeline_first_types = {"bank_transaction", "bookkeeping", "reconciliation"}

        if task_type not in timeline_first_types:
            if "agent" in leased_by:
                vnc_url = settings.AGENT_NOVNC_URL or settings.NOVNC_URL or None
            elif "growth" in leased_by:
                vnc_url = settings.GROWTH_NOVNC_URL or None
            else:
                vnc_url = settings.NOVNC_URL or None

    logger.info(
        "execution_detail_live_view task_id=%s task_type=%s status=%s leased_by=%s is_executing=%s attempt_count=%s has_browser_execution=%s timeline_state=%s timeline_source=%s timeline_event_count=%s flow_steps=%s customer_flow_steps=%s timeline_source_task_id=%s graduation_reason=%s vnc_url_set=%s",
        task.id,
        task.task_type,
        task.status,
        task.leased_by,
        is_executing,
        task.attempt_count,
        bool(attempts),
        timeline_state,
        timeline_source,
        timeline_event_count,
        len(flow_steps),
        len(customer_flow_steps),
        timeline_source_task_id,
        graduation_reason,
        bool(vnc_url),
    )

    bookkeeper_evidence = None
    completion_gate: Literal["browser_verification", "json", "evidence", "none"] = "none"
    completion_gate_reason = None
    bookkeeper_auth_handoff_source: Optional[Literal["cookies_only", "storage_state"]] = None
    research_auth_handoff_source: Optional[Literal["cookies_only", "storage_state"]] = None
    if isinstance(extracted_data, dict):
        if isinstance(extracted_data.get("bookkeeper_evidence_summary"), dict):
            bookkeeper_evidence = extracted_data.get("bookkeeper_evidence_summary")
        gate_raw = str(extracted_data.get("bookkeeper_completion_gate") or "").lower().strip()
        if gate_raw in {"browser_verification", "json", "evidence"}:
            completion_gate = gate_raw  # type: ignore[assignment]
        completion_gate_reason = extracted_data.get("bookkeeper_completion_gate_reason")
        handoff_raw = str(extracted_data.get("bookkeeper_auth_handoff_source") or "").strip().lower()
        if handoff_raw in {"cookies_only", "storage_state"}:
            bookkeeper_auth_handoff_source = handoff_raw  # type: ignore[assignment]
        research_handoff_raw = str(extracted_data.get("research_auth_handoff_source") or "").strip().lower()
        if research_handoff_raw in {"cookies_only", "storage_state"}:
            research_auth_handoff_source = research_handoff_raw  # type: ignore[assignment]

    # Lease/stall diagnostics (additive, safe for non-bookkeeper tasks).
    now = datetime.utcnow()
    lease_age_seconds: Optional[int] = None
    if task.leased_at:
        lease_age_seconds = int((now - task.leased_at).total_seconds())

    # "Last durable event" is computed across this task + its source task (if any).
    async def _get_last_event_at(session_id: UUID) -> Optional[datetime]:
        res = await db.execute(
            select(DurableSessionEvent.created_at)
            .where(DurableSessionEvent.session_id == session_id)
            .order_by(DurableSessionEvent.created_at.desc(), DurableSessionEvent.seq.desc())
            .limit(1)
        )
        return res.scalar_one_or_none()

    last_event_at: Optional[datetime] = await _get_last_event_at(task.id)
    if task.source_task_id:
        src_last = await _get_last_event_at(task.source_task_id)
        if src_last and (not last_event_at or src_last > last_event_at):
            last_event_at = src_last

    stalled = False
    try:
        stall_seconds = int(getattr(settings, "BOOKKEEPER_STALL_SECONDS", 300) or 300)
    except Exception:
        stall_seconds = 300
    if task.status == "leased":
        progress_at = last_event_at or task.leased_at
        if progress_at and (now - progress_at).total_seconds() > stall_seconds:
            stalled = True

    has_retro_video = any(video.available for video in audit_videos)
    audit_mode_effective, audit_fallback_applied, audit_fallback_reason = resolve_effective_audit_mode(
        task.audit_mode_preference,
        has_retro_video=has_retro_video,
    )
    if audit_fallback_applied and audit_fallback_reason == "retro_video_unavailable":
        if audit_domain == "growth":
            audit_fallback_reason = "Retro video unavailable for growth worker result"
        else:
            audit_fallback_reason = "Retro video unavailable for this task"

    return ExecutionDetailResponse(
        task_id=str(task.id),
        task_type=task.task_type,
        summary=task.summary,
        status=task.status,
        execution_mode=task.execution_mode,
        confidence_score=task.confidence_score,
        is_executing=is_executing,
        leased_at=task.leased_at.isoformat() if task.leased_at else None,
        leased_by=task.leased_by,
        attempt_count=task.attempt_count,
        timeline=timeline,
        execution_timeline=execution_timeline,
        executor_type=task.executor_type,
        last_research_at=browser_execution.get("last_research_at"),
        vnc_url=vnc_url,
        browserExecution=browser_execution if browser_execution else None,
        graduation_confidence=graduation_confidence,
        graduation_threshold=graduation_threshold,
        graduation_reason=graduation_reason,
        timeline_state=timeline_state,
        timeline_source=timeline_source,
        timeline_event_count=timeline_event_count,
        timeline_missing_reason=timeline_missing_reason,
        flow_steps=flow_steps,
        customer_flow_steps=customer_flow_steps,
        customer_flow_source=customer_flow_source,
        auth_state=auth_state,  # type: ignore[arg-type]
        reauth_handoff_required=reauth_handoff_required,
        blocked_reason=blocked_reason,
        context_freshness_seconds=context_freshness_seconds,
        context_quality_score=context_quality_score,
        auth_policy=auth_policy,
        auth_probe_final_url=str(auth_probe_final_url) if auth_probe_final_url else None,
        auth_probe_at=str(auth_probe_at) if auth_probe_at else None,
        auth_profile_state=auth_profile_state,  # type: ignore[arg-type]
        reauth_requested_at=str(reauth_requested_at) if reauth_requested_at else None,
        managed_auth_provider=managed_auth_provider,  # type: ignore[arg-type]
        browser_context_request_id=str(browser_context_request_id) if browser_context_request_id else None,
        bookkeeper_evidence=bookkeeper_evidence,
        completion_gate=completion_gate,
        completion_gate_reason=str(completion_gate_reason) if completion_gate_reason else None,
        bookkeeper_auth_handoff_source=bookkeeper_auth_handoff_source,
        research_auth_handoff_source=research_auth_handoff_source,
        lease_age_seconds=lease_age_seconds,
        last_durable_event_at=last_event_at.isoformat() if last_event_at else None,
        stalled=stalled,
        fork_created_by=fork_created_by,
        audit_mode_preference=audit_mode_preference,
        audit_mode_effective=audit_mode_effective,
        audit_fallback_applied=audit_fallback_applied,
        audit_fallback_reason=audit_fallback_reason,
        audit_videos=audit_videos,
        worker_flows=worker_flows,
        audit_domain=audit_domain,
    )


@router.post("/reset-task/{task_id}", response_model=ResetTaskResponse)
async def reset_task(
    task_id: UUID,
    request: ResetTaskRequest = ResetTaskRequest(),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Reset a stuck or researched task for retry.

    Clears lease fields and returns task to PENDING status.
    Any business profile member can reset tasks for their profile.

    Use cases:
    - Task stuck in LEASED state (worker crashed)
    - Task in FAILED but want to retry research
    - Task researched but want to retry with fresh context
    """
    # Find the task
    result = await db.execute(
        select(Task).where(Task.id == task_id)
    )
    task = result.scalar_one_or_none()

    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    # Verify user is member of the business profile
    if task.business_profile_id:
        role = await rbac.get_user_role_in_profile(task.business_profile_id, current_user, db)
        if not role:
            raise HTTPException(status_code=403, detail="Not a member of this business profile")

    # Can reset from these statuses
    resettable_statuses = [
        TaskStatus.LEASED.value,
        TaskStatus.FAILED.value,
        TaskStatus.PENDING.value,  # Re-research even if already pending
    ]

    if task.status not in resettable_statuses:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot reset task in '{task.status}' status. Can only reset: {resettable_statuses}"
        )

    # Store previous state for message
    previous_status = task.status
    previous_attempts = task.attempt_count
    previous_confidence = task.confidence_score

    # Clear lease fields
    task.status = TaskStatus.PENDING.value
    task.lease_id = None
    task.leased_by = None
    task.leased_at = None
    task.lease_expires_at = None

    # Optionally reset attempt count to allow fresh retries
    if request.reset_attempts:
        task.attempt_count = 0

    # Optionally reset confidence to trigger re-research
    # Sets to 0.0 which is below LOW_CONFIDENCE_THRESHOLD (0.5) but avoids hardcoded "30%" semantics.
    if request.reset_confidence:
        task.confidence_score = 0.0

    # Log the reset in extracted_data
    existing_data = task.extracted_data or {}
    browser_execution = existing_data.get("browserExecution", {})
    resets = browser_execution.get("resets", [])
    resets.append({
        "reset_at": datetime.utcnow().isoformat(),
        "reset_by": current_user.get("email") or current_user.get("id"),
        "previous_status": previous_status,
        "previous_attempts": previous_attempts,
        "previous_confidence": previous_confidence,
        "reset_attempts": request.reset_attempts,
        "reset_confidence": request.reset_confidence,
    })
    browser_execution["resets"] = resets
    existing_data["browserExecution"] = browser_execution
    task.extracted_data = existing_data

    # Durable session: start a new fork for this reset and append human/admin events.
    try:
        session_id = task.source_task_id or task.id

        ds_meta = existing_data.get("durable_session", {}) if isinstance(existing_data, dict) else {}
        active_fork_id = ds_meta.get("active_fork_id")
        parent_fork = None
        if active_fork_id:
            try:
                parent_fork = await ds.get_fork(db, fork_id=UUID(str(active_fork_id)))
            except Exception:
                parent_fork = None
        if parent_fork is None:
            parent_fork = await ds.get_latest_fork(db, session_id=session_id)

        reset_at = resets[-1].get("reset_at")
        fork = await ds.ensure_active_fork(
            db,
            session_id=session_id,
            parent_fork_id=parent_fork.id if parent_fork else None,
            created_by=current_user.get("email") or current_user.get("id"),
            reason="task_reset",
            metadata={
                "task_id": str(task.id),
                "previous_status": previous_status,
                "previous_attempts": previous_attempts,
                "reset_confidence": bool(request.reset_confidence),
                "reset_attempts": bool(request.reset_attempts),
            },
            idempotency_key=f"reset:{task.id}:{reset_at}",
        )

        # Store fork metadata on task for easy UI lookup
        existing_data.setdefault("durable_session", {})
        existing_data["durable_session"] = {
            **(existing_data.get("durable_session") or {}),
            "session_id": str(session_id),
            "active_fork_id": str(fork.id),
            "last_fork_id": str(fork.id),
        }
        task.extracted_data = existing_data

        await ds.append_event(
            db,
            session_id=session_id,
            fork_id=fork.id,
            event_type=ds.DurableSessionEventTypes.HUMAN_ACTION,
            actor_type="user",
            actor_id=current_user.get("email") or current_user.get("id"),
            idempotency_key=f"human_reset:{task.id}:{reset_at}",
            payload={
                "action": "reset_task",
                "task_id": str(task.id),
                "previous_status": previous_status,
                "new_status": TaskStatus.PENDING.value,
                "previous_attempts": previous_attempts,
                "previous_confidence": previous_confidence,
                "reset_attempts": bool(request.reset_attempts),
                "reset_confidence": bool(request.reset_confidence),
            },
        )
        await ds.append_event(
            db,
            session_id=session_id,
            fork_id=fork.id,
            event_type=ds.DurableSessionEventTypes.TASK_STATUS_CHANGED,
            actor_type="user",
            actor_id=current_user.get("email") or current_user.get("id"),
            idempotency_key=f"status_reset:{task.id}:{reset_at}",
            payload={
                "task_id": str(task.id),
                "from_status": previous_status,
                "to_status": TaskStatus.PENDING.value,
            },
        )
    except Exception:
        # Never fail the reset endpoint due to tracing
        pass

    await db.commit()

    message = f"Task reset from '{previous_status}' to 'pending'"
    if request.reset_attempts:
        message += f", attempt count reset from {previous_attempts} to 0"
    if request.reset_confidence:
        message += f", confidence reset from {previous_confidence:.0%} to 0% (will re-queue for research)"

    return ResetTaskResponse(
        success=True,
        task_id=str(task.id),
        new_status=task.status,
        message=message,
    )


async def get_status_data(db: AsyncSession, business_profile_id: UUID) -> dict:
    """Helper function to get current worker status data."""
    active_ingestion_ids = _active_ingestion_task_ids_subquery(business_profile_id)

    # Count queued tasks
    queued_result = await db.execute(
        select(func.count(Task.id)).where(
            and_(
                Task.business_profile_id == business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.PENDING.value,
                Task.confidence_score < LOW_CONFIDENCE_THRESHOLD,
                Task.attempt_count < Task.max_attempts,
                Task.source_status == SourceStatus.ACTIVE.value,
                Task.deleted_at.is_(None),
                _task_not_marked_skip_research_clause(),
                Task.id.not_in(active_ingestion_ids),
            )
        )
    )
    tasks_queued = queued_result.scalar() or 0

    # Count executing tasks
    executing_result = await db.execute(
        select(func.count(Task.id)).where(
            and_(
                Task.business_profile_id == business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.LEASED.value,
                Task.deleted_at.is_(None),
                _task_not_marked_skip_research_clause(),
                Task.id.not_in(active_ingestion_ids),
            )
        )
    )
    tasks_executing = executing_result.scalar() or 0

    # Count researched (excluding failed AND executing)
    researched_result = await db.execute(
        select(func.count(Task.id)).where(
            and_(
                Task.business_profile_id == business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.attempt_count > 0,
                Task.status.notin_([TaskStatus.FAILED.value, TaskStatus.LEASED.value]),
                Task.deleted_at.is_(None)
            )
        )
    )
    tasks_researched = researched_result.scalar() or 0

    # Count failed
    failed_result = await db.execute(
        select(func.count(Task.id)).where(
            and_(
                Task.business_profile_id == business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.FAILED.value,
                Task.deleted_at.is_(None)
            )
        )
    )
    tasks_failed = failed_result.scalar() or 0

    # Get currently executing task
    currently_executing = None
    leased_task_result = await db.execute(
        select(Task).where(
            and_(
                Task.business_profile_id == business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.LEASED.value,
                Task.deleted_at.is_(None),
                _task_not_marked_skip_research_clause(),
                Task.id.not_in(active_ingestion_ids),
            )
        ).order_by(Task.leased_at.desc()).limit(1)
    )
    leased_task = leased_task_result.scalar_one_or_none()
    if leased_task:
        currently_executing = {
            "id": str(leased_task.id),
            "task_type": leased_task.task_type,
            "summary": leased_task.summary,
            "execution_mode": leased_task.execution_mode or "browser",
            "confidence_score": leased_task.confidence_score,
            "leased_at": leased_task.leased_at.isoformat() if leased_task.leased_at else None,
        }

    return {
        "tasks_queued": tasks_queued,
        "tasks_executing": tasks_executing,
        "tasks_researched": tasks_researched,
        "tasks_failed": tasks_failed,
        "currently_executing": currently_executing,
    }


@router.get("/status/stream")
async def stream_worker_status(
    request: Request,
    token: str,  # Token via query param since EventSource doesn't support headers
    business_profile_id: UUID = Query(...),
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    current_user: dict = Depends(deps.get_current_user_from_token),
):
    """
    SSE endpoint for real-time worker status updates.
    Streams status changes every 2 seconds.

    Note: Uses token query param because EventSource API doesn't support custom headers.
    """
    async with get_async_session() as auth_db:
        scope = await resolve_authorized_business_scope(
            db=auth_db,
            current_user=current_user,
            request=request,
            x_business_profile_id=x_business_profile_id,
            required=True,
            context="worker status stream",
        )
        if scope is None:
            raise HTTPException(status_code=500, detail="Missing business scope")
        resolved_business_profile_id = scope.business_profile_id

    async def event_generator() -> AsyncGenerator[str, None]:
        last_data = None
        while True:
            # Check if client disconnected
            if await request.is_disconnected():
                break

            try:
                # Get fresh db session for each iteration and release it immediately.
                async with get_async_session() as session:
                    data = await get_status_data(session, resolved_business_profile_id)

                    # Only send if data changed
                    if data != last_data:
                        last_data = data
                        yield f"data: {json.dumps(data)}\n\n"
                    else:
                        # Send keepalive
                        yield ": keepalive\n\n"

            except Exception as e:
                yield f"data: {json.dumps({'error': str(e)})}\n\n"

            await asyncio.sleep(5)  # Update every 5 seconds

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # Disable nginx buffering
        }
    )


# =============================================================================
# Bookkeeper Worker Endpoints
# =============================================================================

class BookkeeperStatusResponse(BaseModel):
    """Response model for bookkeeper worker status."""
    orchestrator: Literal["choreo", "legacy"]
    tasks_pending: int
    tasks_executing: int
    tasks_booked: int
    tasks_failed: int
    currently_executing: Optional[dict]
    queued_tasks: list
    recent_bookings: list
    worker_running: bool
    worker_last_heartbeat: Optional[str]
    worker_last_error: Optional[str]


class IngestionStatusResponse(BaseModel):
    """Response model for ingestion worker status."""
    orchestrator: Literal["choreo", "legacy"]
    tasks_queued: int
    tasks_executing: int
    tasks_ingested: int
    tasks_failed: int
    currently_executing: Optional[dict]
    worker_running: bool
    worker_last_heartbeat: Optional[str]
    worker_last_error: Optional[str]
    finance_memory: Optional[dict] = None


class FinanceWorkerDiagnosticsResponse(BaseModel):
    daily_brief: dict
    finance_pulse: dict
    projection_queue: dict
    choreo: dict
    daily_brief_worker: dict
    finance_pulse_worker: dict
    memory_projection_worker: dict


class NamedWorkerStatusResponse(BaseModel):
    success: bool
    worker: dict


@router.get("/ingestion/status", response_model=IngestionStatusResponse)
async def get_ingestion_status(
    request: Request,
    business_profile_id: UUID = Query(...),
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Get ingestion worker status for a business profile."""
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        required=True,
        context="worker ingestion status",
    )
    if scope is None:
        raise HTTPException(status_code=500, detail="Missing business scope")
    resolved_business_profile_id = scope.business_profile_id

    orchestrator: Literal["choreo", "legacy"] = "legacy"
    worker_running = False
    worker_last_heartbeat: Optional[str] = None
    worker_last_error: Optional[str] = None

    if settings.CHOREO_ENABLED:
        orchestrator = "choreo"
        from app.services import choreo_worker
        worker_running = bool(choreo_worker.CHOREO_WORKER_RUNNING)
        worker_last_heartbeat = choreo_worker.CHOREO_WORKER_HEARTBEAT.isoformat() if choreo_worker.CHOREO_WORKER_HEARTBEAT else None
        worker_last_error = choreo_worker.CHOREO_WORKER_LAST_ERROR

        if not _role_includes(settings.APP_ROLE, "worker-research"):
            choreo_ok, choreo_error = await _probe_http_health(settings.CHOREO_SERVER_URL)
            worker_running = choreo_ok
            if choreo_ok and worker_last_heartbeat is None:
                worker_last_heartbeat = datetime.utcnow().isoformat()
            if choreo_ok:
                worker_last_error = None
            if not choreo_ok and not worker_last_error:
                worker_last_error = choreo_error
    else:
        orchestrator = "legacy"
        # Finance ingestion currently executes on the shared worker stack.
        # Keep legacy mode visible without introducing a separate worker loop.
        worker_running = False

    # Queued ingestion work mirrors queued finance lane tasks in Choreo:
    # bank_transaction rows staged as LEASED with no active lease.
    queued_result = await db.execute(
        select(func.count(Task.id)).where(
            and_(
                Task.business_profile_id == resolved_business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.LEASED.value,
                Task.lease_id.is_(None),
                Task.confidence_score < LOW_CONFIDENCE_THRESHOLD,
                Task.deleted_at.is_(None),
            )
        )
    )
    tasks_queued = queued_result.scalar() or 0

    executing_result = await db.execute(
        select(func.count(IngestionRun.id)).where(
            and_(
                IngestionRun.business_profile_id == resolved_business_profile_id,
                IngestionRun.status == "running",
            )
        )
    )
    tasks_executing = executing_result.scalar() or 0

    ingested_result = await db.execute(
        select(func.count(IngestionRun.id)).where(
            and_(
                IngestionRun.business_profile_id == resolved_business_profile_id,
                IngestionRun.status == "completed",
            )
        )
    )
    tasks_ingested = ingested_result.scalar() or 0

    failed_result = await db.execute(
        select(func.count(IngestionRun.id)).where(
            and_(
                IngestionRun.business_profile_id == resolved_business_profile_id,
                IngestionRun.status.in_(["failed", "no_match"]),
            )
        )
    )
    tasks_failed = failed_result.scalar() or 0

    current_result = await db.execute(
        select(IngestionRun).where(
            and_(
                IngestionRun.business_profile_id == resolved_business_profile_id,
                IngestionRun.status == "running",
            )
        ).order_by(IngestionRun.started_at.desc()).limit(1)
    )
    current_run = current_result.scalar_one_or_none()

    return IngestionStatusResponse(
        orchestrator=orchestrator,
        tasks_queued=tasks_queued,
        tasks_executing=tasks_executing,
        tasks_ingested=tasks_ingested,
        tasks_failed=tasks_failed,
        currently_executing={
            "id": str(current_run.id),
            "task_id": str(current_run.task_id),
            "started_at": current_run.started_at.isoformat() if current_run.started_at else None,
            "attempt": int(current_run.attempt or 0),
        } if current_run else None,
        worker_running=worker_running,
        worker_last_heartbeat=worker_last_heartbeat,
        worker_last_error=worker_last_error,
        finance_memory=await _load_finance_memory_diagnostics(db, resolved_business_profile_id),
    )


@router.get("/finance/diagnostics", response_model=FinanceWorkerDiagnosticsResponse)
async def get_finance_worker_diagnostics(
    request: Request,
    business_profile_id: UUID = Query(...),
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        required=True,
        context="worker finance diagnostics",
    )
    if scope is None:
        raise HTTPException(status_code=500, detail="Missing business scope")
    diagnostics = await _load_finance_memory_diagnostics(db, scope.business_profile_id)
    return FinanceWorkerDiagnosticsResponse(**diagnostics)


@router.get("/finance/daily-brief/status", response_model=NamedWorkerStatusResponse)
async def get_daily_brief_worker_status(
    request: Request,
    business_profile_id: UUID = Query(...),
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        required=True,
        context="worker daily brief status",
    )
    if scope is None:
        raise HTTPException(status_code=500, detail="Missing business scope")
    diagnostics = await _load_finance_memory_diagnostics(db, scope.business_profile_id)
    return NamedWorkerStatusResponse(success=True, worker=diagnostics["daily_brief_worker"])


@router.get("/finance/pulse/status", response_model=NamedWorkerStatusResponse)
async def get_finance_pulse_worker_status(
    request: Request,
    business_profile_id: UUID = Query(...),
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        required=True,
        context="worker finance pulse status",
    )
    if scope is None:
        raise HTTPException(status_code=500, detail="Missing business scope")
    diagnostics = await _load_finance_memory_diagnostics(db, scope.business_profile_id)
    return NamedWorkerStatusResponse(success=True, worker=diagnostics["finance_pulse_worker"])


@router.get("/finance/memory-projection/status", response_model=NamedWorkerStatusResponse)
async def get_memory_projection_worker_status(
    request: Request,
    business_profile_id: UUID = Query(...),
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        required=True,
        context="worker memory projection status",
    )
    if scope is None:
        raise HTTPException(status_code=500, detail="Missing business scope")
    diagnostics = await _load_finance_memory_diagnostics(db, scope.business_profile_id)
    return NamedWorkerStatusResponse(success=True, worker=diagnostics["memory_projection_worker"])


@router.get("/bookkeeper/status", response_model=BookkeeperStatusResponse)
async def get_bookkeeper_status(
    request: Request,
    business_profile_id: UUID = Query(...),
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Get bookkeeper worker status for a business profile.

    Returns counts of tasks in various states and current worker health.
    """
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        required=True,
        context="worker bookkeeper status",
    )
    if scope is None:
        raise HTTPException(status_code=500, detail="Missing business scope")
    resolved_business_profile_id = scope.business_profile_id

    orchestrator: Literal["choreo", "legacy"] = "legacy"
    worker_running = False
    worker_last_heartbeat: Optional[str] = None
    worker_last_error: Optional[str] = None

    # Worker health: in CHOREO mode bookkeeping runs inside the shared choreo worker.
    if settings.CHOREO_ENABLED:
        orchestrator = "choreo"
        from app.services import choreo_worker
        # Only report "running" for bookkeeper if the feature is enabled.
        worker_running = bool(getattr(settings, "BOOKKEEPER_ENABLED", False)) and bool(choreo_worker.CHOREO_WORKER_RUNNING)
        worker_last_heartbeat = choreo_worker.CHOREO_WORKER_HEARTBEAT.isoformat() if choreo_worker.CHOREO_WORKER_HEARTBEAT else None
        worker_last_error = choreo_worker.CHOREO_WORKER_LAST_ERROR

        # In split-role deployments APP_ROLE=api doesn't host bookkeeper workers.
        # If feature is enabled, use Choreo service health as an operational signal.
        hosts_bookkeeper = _role_includes(settings.APP_ROLE, "worker-bookkeeper") or _role_includes(settings.APP_ROLE, "worker-research")
        if bool(getattr(settings, "BOOKKEEPER_ENABLED", False)) and not hosts_bookkeeper:
            choreo_ok, choreo_error = await _probe_http_health(settings.CHOREO_SERVER_URL)
            worker_running = choreo_ok
            if choreo_ok and worker_last_heartbeat is None:
                worker_last_heartbeat = datetime.utcnow().isoformat()
            if choreo_ok:
                # Clear stale startup/connection errors once health probe is green.
                worker_last_error = None
            if not choreo_ok and not worker_last_error:
                worker_last_error = choreo_error
    else:
        orchestrator = "legacy"
        from app.services import bookkeeper_worker
        worker_running = bool(bookkeeper_worker.BOOKKEEPER_WORKER_RUNNING)
        worker_last_heartbeat = bookkeeper_worker.BOOKKEEPER_WORKER_HEARTBEAT.isoformat() if bookkeeper_worker.BOOKKEEPER_WORKER_HEARTBEAT else None
        worker_last_error = bookkeeper_worker.BOOKKEEPER_WORKER_LAST_ERROR

    # Count tasks by status
    pending_result = await db.execute(
        select(func.count(Task.id)).where(
            and_(
                Task.business_profile_id == resolved_business_profile_id,
                Task.task_type == TaskType.BOOKKEEPING.value,
                Task.status == TaskStatus.BOOKKEEPING.value,
                Task.deleted_at.is_(None),
            )
        )
    )
    tasks_pending = pending_result.scalar() or 0

    executing_result = await db.execute(
        select(func.count(Task.id)).where(
            and_(
                Task.business_profile_id == resolved_business_profile_id,
                Task.task_type == TaskType.BOOKKEEPING.value,
                Task.status == TaskStatus.LEASED.value,
                Task.deleted_at.is_(None),
            )
        )
    )
    tasks_executing = executing_result.scalar() or 0

    booked_result = await db.execute(
        select(func.count(Task.id)).where(
            and_(
                Task.business_profile_id == resolved_business_profile_id,
                Task.deleted_at.is_(None),
                or_(
                    # Legacy terminal state.
                    and_(
                        Task.task_type == TaskType.BOOKKEEPING.value,
                        Task.status == TaskStatus.BOOKED.value,
                    ),
                    # New terminal state: restored reconciliation task + approved.
                    and_(
                        Task.status == TaskStatus.APPROVED.value,
                        Task.task_type == TaskType.RECONCILIATION.value,
                        Task.extracted_data.op("->>")("bookkeeper_success") == "true",
                    ),
                ),
            ),
        )
    )
    tasks_booked = booked_result.scalar() or 0

    failed_result = await db.execute(
        select(func.count(Task.id)).where(
            and_(
                Task.business_profile_id == resolved_business_profile_id,
                Task.task_type == TaskType.BOOKKEEPING.value,
                Task.status == TaskStatus.FAILED.value,
                Task.deleted_at.is_(None),
            )
        )
    )
    tasks_failed = failed_result.scalar() or 0

    # Get currently executing task
    executing_task = await db.execute(
        select(Task).where(
            and_(
                Task.business_profile_id == resolved_business_profile_id,
                Task.task_type == TaskType.BOOKKEEPING.value,
                Task.status == TaskStatus.LEASED.value,
                Task.deleted_at.is_(None),
            )
        ).order_by(Task.leased_at.desc()).limit(1)
    )
    current_task = executing_task.scalar_one_or_none()

    # Get queued tasks (pending, ordered by created)
    queued_result = await db.execute(
        select(Task).where(
            and_(
                Task.business_profile_id == resolved_business_profile_id,
                Task.task_type == TaskType.BOOKKEEPING.value,
                Task.status == TaskStatus.BOOKKEEPING.value,
                Task.deleted_at.is_(None),
            )
        ).order_by(Task.created_at.asc()).limit(10)
    )
    queued = [
        {
            "id": str(t.id),
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "extracted_data": t.extracted_data
        }
        for t in queued_result.scalars()
    ]

    # Get recent bookings from both legacy and new terminal states.
    recent_result = await db.execute(
        select(Task).where(
            and_(
                Task.business_profile_id == resolved_business_profile_id,
                Task.deleted_at.is_(None),
                or_(
                    and_(
                        Task.task_type == TaskType.BOOKKEEPING.value,
                        Task.status == TaskStatus.BOOKED.value,
                    ),
                    and_(
                        Task.status == TaskStatus.APPROVED.value,
                        Task.task_type == TaskType.RECONCILIATION.value,
                        Task.extracted_data.op("->>")("bookkeeper_success") == "true",
                    ),
                ),
            ),
        ).order_by(Task.completed_at.desc().nulls_last()).limit(10)
    )
    recent = [
        {
            "id": str(t.id),
            "completed_at": t.completed_at.isoformat() if t.completed_at else None
        }
        for t in recent_result.scalars()
    ]

    return BookkeeperStatusResponse(
        orchestrator=orchestrator,
        tasks_pending=tasks_pending,
        tasks_executing=tasks_executing,
        tasks_booked=tasks_booked,
        tasks_failed=tasks_failed,
        currently_executing={
            "id": str(current_task.id),
            "leased_at": current_task.leased_at.isoformat() if current_task and current_task.leased_at else None,
            "attempt_count": current_task.attempt_count if current_task else 0,
        } if current_task else None,
        queued_tasks=queued,
        recent_bookings=recent,
        worker_running=worker_running,
        worker_last_heartbeat=worker_last_heartbeat,
        worker_last_error=worker_last_error,
    )


@router.get("/bookkeeper/status/stream")
async def bookkeeper_status_stream(
    request: Request,
    business_profile_id: UUID = Query(...),
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    current_user: dict = Depends(deps.get_current_user)
):
    """SSE stream for real-time bookkeeper status updates.

    Streams counts of pending and executing tasks every 2 seconds.
    """
    async with get_async_session() as auth_db:
        scope = await resolve_authorized_business_scope(
            db=auth_db,
            current_user=current_user,
            request=request,
            x_business_profile_id=x_business_profile_id,
            required=True,
            context="worker bookkeeper status stream",
        )
        if scope is None:
            raise HTTPException(status_code=500, detail="Missing business scope")
        resolved_business_profile_id = scope.business_profile_id

    async def event_generator():
        while True:
            try:
                async with get_async_session() as db_session:
                    # Get current counts
                    pending = await db_session.execute(
                        select(func.count(Task.id)).where(
                            and_(
                                Task.business_profile_id == resolved_business_profile_id,
                                Task.task_type == TaskType.BOOKKEEPING.value,
                                Task.status == TaskStatus.BOOKKEEPING.value,
                                Task.deleted_at.is_(None),
                            )
                        )
                    )
                    executing = await db_session.execute(
                        select(func.count(Task.id)).where(
                            and_(
                                Task.business_profile_id == resolved_business_profile_id,
                                Task.task_type == TaskType.BOOKKEEPING.value,
                                Task.status == TaskStatus.LEASED.value,
                                Task.deleted_at.is_(None),
                            )
                        )
                    )
                    booked = await db_session.execute(
                        select(func.count(Task.id)).where(
                            and_(
                                Task.business_profile_id == resolved_business_profile_id,
                                Task.task_type == TaskType.BOOKKEEPING.value,
                                Task.status == TaskStatus.BOOKED.value,
                                Task.deleted_at.is_(None),
                            )
                        )
                    )
                    failed = await db_session.execute(
                        select(func.count(Task.id)).where(
                            and_(
                                Task.business_profile_id == resolved_business_profile_id,
                                Task.task_type == TaskType.BOOKKEEPING.value,
                                Task.status == TaskStatus.FAILED.value,
                                Task.deleted_at.is_(None),
                            )
                        )
                    )

                    data = {
                        "tasks_pending": pending.scalar() or 0,
                        "tasks_executing": executing.scalar() or 0,
                        "tasks_booked": booked.scalar() or 0,
                        "tasks_failed": failed.scalar() or 0,
                        "timestamp": datetime.utcnow().isoformat(),
                    }

                    yield f"data: {json.dumps(data)}\n\n"

            except Exception as e:
                yield f"data: {json.dumps({'error': str(e)})}\n\n"

            await asyncio.sleep(5)  # Poll every 5 seconds

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        }
    )


@router.post("/bookkeeper/reset-task/{task_id}")
async def reset_bookkeeper_task(
    task_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Reset a stuck bookkeeping task to pending.

    Useful when a task is stuck in LEASED state due to worker crash.
    """
    task = await db.get(Task, task_id)
    if not task or task.deleted_at:
        raise HTTPException(status_code=404, detail="Task not found")

    # Verify access
    role = await rbac.get_user_role_in_profile(task.business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    if task.task_type != TaskType.BOOKKEEPING.value:
        raise HTTPException(status_code=400, detail="Not a bookkeeping task")

    # Reset to bookkeeping status
    task.status = TaskStatus.BOOKKEEPING.value
    task.lease_id = None
    task.leased_by = None
    task.leased_at = None
    task.lease_expires_at = None
    task.attempt_count = 0
    await db.commit()

    # Emit event to reprocess
    from app.services.bookkeeper_worker import emit_bookkeeping_event
    await emit_bookkeeping_event(
        str(task.id),
        str(task.business_profile_id) if task.business_profile_id else None,
        db=db,
    )
    # Commit outbox row so the dispatcher can deliver the event.
    await db.commit()

    return {"success": True, "task_id": str(task_id), "status": "reset"}
