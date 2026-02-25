"""
Worker API endpoints for lease-based task execution.

Provides endpoints for browser extension workers to:
- Acquire leases on runnable tasks
- Send heartbeats to extend leases
- Report task completion or failure
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_, or_, func
from app.core.database import get_db, get_async_session
from app.core.config import settings
from app.api import deps, rbac
from app.models.task import Task, TaskStatus, TaskType, SourceStatus
from app.models.durable_session import DurableSessionEvent, DurableSessionFork
from app.models.browser_context import BrowserContextRequest, BrowserContextRequestStatus
from app.models.finance_documents import IngestionRun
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

router = APIRouter()
logger = logging.getLogger(__name__)

# Configuration
LEASE_DURATION_SECONDS = 90  # 90 seconds lease duration
# Confidence is stored on a 0–100 scale across the app (see tasks.py, seed data, UI).
# Tasks below this threshold are queued for research.
LOW_CONFIDENCE_THRESHOLD = 50


def _role_includes(app_role: str, role: str) -> bool:
    normalized = (app_role or "all").strip().lower()
    return normalized == "all" or normalized == role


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

    # Verify user is member of the business profile
    role = await rbac.get_user_role_in_profile(request.business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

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
                Task.business_profile_id == request.business_profile_id,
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
    task.confidence_score = request.new_confidence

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
    business_profile_id: UUID,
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
    # Verify user is member of the business profile
    role = await rbac.get_user_role_in_profile(business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    # Count queued tasks (low-confidence bank_transaction pending tasks)
    queued_result = await db.execute(
        select(func.count(Task.id)).where(
            and_(
                Task.business_profile_id == business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.PENDING.value,
                Task.confidence_score < LOW_CONFIDENCE_THRESHOLD,
                Task.attempt_count < Task.max_attempts,
                Task.source_status == SourceStatus.ACTIVE.value,
                Task.deleted_at.is_(None)
            )
        )
    )
    tasks_queued = queued_result.scalar() or 0

    # Count executing tasks (leased)
    executing_result = await db.execute(
        select(func.count(Task.id)).where(
            and_(
                Task.business_profile_id == business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.LEASED.value,
                Task.deleted_at.is_(None)
            )
        )
    )
    tasks_executing = executing_result.scalar() or 0

    # Count runnable tasks (pending bank_transaction tasks worker can lease)
    runnable_result = await db.execute(
        select(func.count(Task.id)).where(
            and_(
                Task.business_profile_id == business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.PENDING.value,
                Task.attempt_count < Task.max_attempts,
                Task.source_status == SourceStatus.ACTIVE.value,
                Task.deleted_at.is_(None)
            )
        )
    )
    tasks_runnable = runnable_result.scalar() or 0

    # Count successfully researched tasks (attempt_count > 0, NOT failed AND NOT currently executing)
    researched_result = await db.execute(
        select(func.count(Task.id)).where(
            and_(
                Task.business_profile_id == business_profile_id,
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
                Task.business_profile_id == business_profile_id,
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
                Task.business_profile_id == business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.LEASED.value,
                Task.deleted_at.is_(None)
            )
        ).limit(1)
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
                Task.business_profile_id == business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.PENDING.value,
                Task.confidence_score < LOW_CONFIDENCE_THRESHOLD,
                Task.attempt_count < Task.max_attempts,
                Task.source_status == SourceStatus.ACTIVE.value,
                Task.deleted_at.is_(None)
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
                Task.business_profile_id == business_profile_id,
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
                Task.business_profile_id == business_profile_id,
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
                Task.business_profile_id == business_profile_id,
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


class ExecutionDetailResponse(BaseModel):
    """Detailed execution info for a task including timeline."""
    task_id: str
    task_type: str
    summary: str
    status: str
    execution_mode: Optional[str] = None
    confidence_score: float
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

    if task.source_task_id:
        source_result = await db.execute(select(Task).where(Task.id == task.source_task_id))
        source_task = source_result.scalar_one_or_none()
        if source_task and source_task.business_profile_id == task.business_profile_id:
            timeline_source_task_id = str(source_task.id)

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

    def _compact_desc(description: str) -> str:
        text = (description or "").strip()
        if not text:
            return "Action"
        return text if len(text) <= 120 else f"{text[:117]}..."

    for attempt in attempts:
        # Add attempt start
        if attempt.get("started_at"):
            timeline.append({
                "type": "start",
                "timestamp": attempt["started_at"],
                "description": f"Research attempt #{attempt.get('attempt_number', 1)} started",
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

            description = (
                payload.get("description")
                or payload.get("step")
                or payload.get("reason")
                or payload.get("error")
                or event_type.replace("_", " ").title()
            )

            timeline.append(
                {
                    "type": mapped_type,
                    "timestamp": event.created_at.isoformat() if event.created_at else None,
                    "description": str(description),
                    "result": payload.get("result"),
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
            flow_steps.append(
                {
                    "step_number": flow_index,
                    "task": "research",
                    "label": f"Attempt {attempt_no} started",
                    "outcome": "start",
                    "source": "browser_execution",
                    "timestamp": attempt.get("started_at"),
                    "details": {"worker_id": attempt.get("worker_id")},
                }
            )
            flow_index += 1
            for event in attempt.get("history", []):
                if isinstance(event, dict):
                    description = _compact_desc(str(event.get("description", event.get("type", "action"))))
                    flow_steps.append(
                        {
                            "step_number": flow_index,
                            "task": _classify_research_task(description),
                            "label": description,
                            "outcome": "error" if event.get("type") == "error" else "success",
                            "source": "browser_execution",
                            "timestamp": event.get("timestamp"),
                            "details": {"url": event.get("url")},
                        }
                    )
                    flow_index += 1
                elif isinstance(event, str):
                    description = _compact_desc(event)
                    flow_steps.append(
                        {
                            "step_number": flow_index,
                            "task": _classify_research_task(description),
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
                        "task": "research",
                        "label": "Attempt completed",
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
                        "task": "research",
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

    # Milestone 1: Research started
    started_ts = task.leased_at.isoformat() if task.leased_at else first_event_ts
    if started_ts or is_executing or timeline or flow_steps:
        _push_customer_step("Research started", outcome="complete", timestamp=started_ts)

    # Shared signal extraction from normalized flow/timeline.
    timeline_desc = " ".join(str(event.get("description", "")) for event in timeline).lower()
    flow_desc = " ".join(str(step.get("label", "")) for step in flow_steps).lower()
    all_desc = f"{timeline_desc} {flow_desc}"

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

    customer_flow_source: Literal["browser_execution", "execution_timeline", "durable_events", "none"] = timeline_source

    bookkeeper_error_meta = extracted_data.get("bookkeeper_error_meta", {}) if isinstance(extracted_data, dict) else {}
    blocked_reason = None
    if isinstance(bookkeeper_error_meta, dict):
        blocked_reason = bookkeeper_error_meta.get("blocked_reason")
    if not blocked_reason and isinstance(research_results_meta, dict):
        blocked_reason = research_results_meta.get("blocked_reason")
    if not blocked_reason and isinstance(extracted_data, dict):
        blocked_reason = extracted_data.get("blocked_reason")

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
            elif probe_blocked_reason in {"waf_block", "policy_login_blocked"}:
                auth_profile_state_raw = "blocked"
            elif auth_state == "unauthenticated":
                auth_profile_state_raw = "stale"
    auth_profile_state = str(auth_profile_state_raw or "").lower()
    if auth_profile_state not in {"healthy", "stale", "blocked", "unknown"}:
        if blocked_reason in {"waf_block", "policy_login_blocked", "login_wall"}:
            auth_profile_state = "blocked"
        elif auth_state == "authenticated":
            auth_profile_state = "healthy"
        elif auth_state == "unauthenticated":
            auth_profile_state = "stale"
        else:
            auth_profile_state = "unknown"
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

            req = BrowserContextRequest(
                task_id=task.id,
                business_profile_id=task.business_profile_id,
                domains=domains,
                storage_types=storage_types,
                public_key=crypto.public_key,
                private_key_encrypted=crypto.encrypted_private_key,
                status=BrowserContextRequestStatus.NEEDS_REAUTH.value,
                expires_at=expires_at,
                context_metadata={
                    "blocked_reason": blocked_reason or "login_wall",
                    "reauth_requested_at": now.isoformat(),
                    "created_by": "execution_detail_fallback",
                },
            )
            db.add(req)
            await db.flush()
            browser_context_request_id = req.id

            # Persist onto the task so future calls don't need to recreate.
            if isinstance(extracted_data, dict):
                extracted_data = dict(extracted_data)
                extracted_data["browser_context_request_id"] = str(browser_context_request_id)
                task.extracted_data = extracted_data
                await db.commit()
        except Exception:
            logger.exception("execution_detail: failed to create BrowserContextRequest fallback for task %s", task.id)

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
                Task.deleted_at.is_(None)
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
                Task.deleted_at.is_(None)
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
                Task.deleted_at.is_(None)
            )
        ).limit(1)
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
    business_profile_id: UUID,
    token: str,  # Token via query param since EventSource doesn't support headers
    db: AsyncSession = Depends(get_db),
):
    """
    SSE endpoint for real-time worker status updates.
    Streams status changes every 2 seconds.

    Note: Uses token query param because EventSource API doesn't support custom headers.
    """
    # Manually verify token using AuthService
    from app.core.auth import AuthService
    auth_service = AuthService()
    if not auth_service.is_configured:
        raise HTTPException(status_code=503, detail=auth_service.init_error or "Auth service not configured")

    try:
        user = await auth_service.verify_token(token)
        if not user:
            raise HTTPException(status_code=401, detail="Invalid token")
        current_user = user
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid token")

    # Verify user is member of business profile
    role = await rbac.get_user_role_in_profile(business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    async def event_generator() -> AsyncGenerator[str, None]:
        last_data = None
        while True:
            # Check if client disconnected
            if await request.is_disconnected():
                break

            try:
                # Get fresh db session for each iteration
                from app.core.database import async_session_maker
                async with async_session_maker() as session:
                    data = await get_status_data(session, business_profile_id)

                    # Only send if data changed
                    if data != last_data:
                        last_data = data
                        yield f"data: {json.dumps(data)}\n\n"
                    else:
                        # Send keepalive
                        yield ": keepalive\n\n"

            except Exception as e:
                yield f"data: {json.dumps({'error': str(e)})}\n\n"

            await asyncio.sleep(2)  # Update every 2 seconds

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


@router.get("/ingestion/status", response_model=IngestionStatusResponse)
async def get_ingestion_status(
    business_profile_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Get ingestion worker status for a business profile."""
    role = await rbac.get_user_role_in_profile(business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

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
                Task.business_profile_id == business_profile_id,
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
                IngestionRun.business_profile_id == business_profile_id,
                IngestionRun.status == "running",
            )
        )
    )
    tasks_executing = executing_result.scalar() or 0

    ingested_result = await db.execute(
        select(func.count(IngestionRun.id)).where(
            and_(
                IngestionRun.business_profile_id == business_profile_id,
                IngestionRun.status == "completed",
            )
        )
    )
    tasks_ingested = ingested_result.scalar() or 0

    failed_result = await db.execute(
        select(func.count(IngestionRun.id)).where(
            and_(
                IngestionRun.business_profile_id == business_profile_id,
                IngestionRun.status.in_(["failed", "no_match"]),
            )
        )
    )
    tasks_failed = failed_result.scalar() or 0

    current_result = await db.execute(
        select(IngestionRun).where(
            and_(
                IngestionRun.business_profile_id == business_profile_id,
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
    )


@router.get("/bookkeeper/status", response_model=BookkeeperStatusResponse)
async def get_bookkeeper_status(
    business_profile_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Get bookkeeper worker status for a business profile.

    Returns counts of tasks in various states and current worker health.
    """
    # Verify user has access to this business profile
    role = await rbac.get_user_role_in_profile(business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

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
                Task.business_profile_id == business_profile_id,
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
                Task.business_profile_id == business_profile_id,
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
                Task.business_profile_id == business_profile_id,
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
                Task.business_profile_id == business_profile_id,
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
                Task.business_profile_id == business_profile_id,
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
                Task.business_profile_id == business_profile_id,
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
                Task.business_profile_id == business_profile_id,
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
    business_profile_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """SSE stream for real-time bookkeeper status updates.

    Streams counts of pending and executing tasks every 2 seconds.
    """
    # Verify access
    role = await rbac.get_user_role_in_profile(business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    async def event_generator():
        while True:
            try:
                async with get_async_session() as db_session:
                    # Get current counts
                    pending = await db_session.execute(
                        select(func.count(Task.id)).where(
                            and_(
                                Task.business_profile_id == business_profile_id,
                                Task.task_type == TaskType.BOOKKEEPING.value,
                                Task.status == TaskStatus.BOOKKEEPING.value,
                                Task.deleted_at.is_(None),
                            )
                        )
                    )
                    executing = await db_session.execute(
                        select(func.count(Task.id)).where(
                            and_(
                                Task.business_profile_id == business_profile_id,
                                Task.task_type == TaskType.BOOKKEEPING.value,
                                Task.status == TaskStatus.LEASED.value,
                                Task.deleted_at.is_(None),
                            )
                        )
                    )
                    booked = await db_session.execute(
                        select(func.count(Task.id)).where(
                            and_(
                                Task.business_profile_id == business_profile_id,
                                Task.task_type == TaskType.BOOKKEEPING.value,
                                Task.status == TaskStatus.BOOKED.value,
                                Task.deleted_at.is_(None),
                            )
                        )
                    )
                    failed = await db_session.execute(
                        select(func.count(Task.id)).where(
                            and_(
                                Task.business_profile_id == business_profile_id,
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

            await asyncio.sleep(2)  # Poll every 2 seconds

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
