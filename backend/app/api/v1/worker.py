"""
Worker API endpoints for lease-based task execution.

Provides endpoints for browser extension workers to:
- Acquire leases on runnable tasks
- Send heartbeats to extend leases
- Report task completion or failure
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_, or_
from sqlalchemy.dialects.postgresql import insert
from app.core.database import get_db
from app.api import deps, rbac
from app.models.task import Task, TaskStatus, TaskType, SourceStatus, BusinessProfile
from app.models.user import ProfileMember, User
from pydantic import BaseModel
from typing import Optional, Literal
from datetime import datetime, timedelta
from uuid import UUID
import uuid

router = APIRouter()

# Configuration
LEASE_DURATION_SECONDS = 90  # 90 seconds lease duration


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
    artifacts: dict  # { context_gathered, execution_log, duration_ms, steps_executed }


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
    will_retry: bool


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
    """
    Acquire a lease on the next runnable task.

    Finds the oldest pending bank_transaction task for the given business profile
    and atomically leases it to the requesting worker.

    Returns null if no tasks are available.
    """
    user_id = UUID(current_user["id"])
    now = datetime.utcnow()

    # Verify user is member of the business profile
    role = await rbac.get_user_role_in_profile(request.business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    # First, reset any expired leases back to pending (cleanup on read)
    await db.execute(
        Task.__table__.update()
        .where(
            and_(
                Task.status == TaskStatus.LEASED.value,
                Task.lease_expires_at < now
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
    query = (
        select(Task)
        .where(
            and_(
                Task.task_type == TaskType.BANK_TRANSACTION.value,  # MVP: only bank transactions
                Task.status == TaskStatus.PENDING.value,
                Task.attempt_count < Task.max_attempts,
                Task.business_profile_id == request.business_profile_id,
                Task.deleted_at.is_(None),
                Task.source_status == SourceStatus.ACTIVE.value,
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

    # Return to PENDING for human review - NOT completed!
    task.status = TaskStatus.PENDING.value
    task.confidence_score = request.new_confidence

    # Clear lease fields
    task.lease_id = None
    task.leased_by = None
    task.lease_expires_at = None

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
    })

    browser_execution["attempts"] = attempts
    browser_execution["last_research_at"] = now.isoformat()
    existing_data["browserExecution"] = browser_execution
    task.extracted_data = existing_data

    await db.commit()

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
    """
    Mark a task as failed.

    Called when the worker fails to execute a task.
    If recoverable and attempts < max, task returns to pending for retry.
    Otherwise, task is marked as needs_human.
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

    # Determine next status
    will_retry = request.recoverable and task.attempt_count < task.max_attempts

    if will_retry:
        # Return to pending for retry
        task.status = TaskStatus.PENDING.value
    else:
        # Exceeded max attempts or not recoverable
        task.status = TaskStatus.NEEDS_HUMAN.value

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
    tasks_researched_today: int  # Tasks that had research completed today
    tasks_failed_today: int
    currently_executing: Optional[dict] = None
    queued_tasks: list = []  # Next tasks in queue for research
    recent_research: list = []  # Recently researched tasks (top 5)
    all_researched_today: list = []  # All tasks researched today with details
    failed_tasks_today: list = []  # Failed tasks today with details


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
    from datetime import date

    # Verify user is member of the business profile
    role = await rbac.get_user_role_in_profile(business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    today = date.today()

    # LOW_CONFIDENCE_THRESHOLD - tasks below this are queued for research
    LOW_CONFIDENCE_THRESHOLD = 0.5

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
                Task.status == TaskStatus.LEASED.value,
                Task.deleted_at.is_(None)
            )
        )
    )
    tasks_executing = executing_result.scalar() or 0

    # Count researched today (tasks with browserExecution attempts today)
    # Since we return to PENDING after research, check extracted_data for research
    researched_result = await db.execute(
        select(func.count(Task.id)).where(
            and_(
                Task.business_profile_id == business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                func.date(Task.last_attempt_at) == today,
                Task.attempt_count > 0,
                Task.deleted_at.is_(None)
            )
        )
    )
    tasks_researched_today = researched_result.scalar() or 0

    # Count failed today (needs_human status set today)
    failed_result = await db.execute(
        select(func.count(Task.id)).where(
            and_(
                Task.business_profile_id == business_profile_id,
                Task.status == TaskStatus.NEEDS_HUMAN.value,
                func.date(Task.last_attempt_at) == today,
                Task.deleted_at.is_(None)
            )
        )
    )
    tasks_failed_today = failed_result.scalar() or 0

    # Get currently executing task (leased)
    currently_executing = None
    leased_task_result = await db.execute(
        select(Task).where(
            and_(
                Task.business_profile_id == business_profile_id,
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

    # Get all researched tasks today (with full details)
    all_researched_result = await db.execute(
        select(Task).where(
            and_(
                Task.business_profile_id == business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                func.date(Task.last_attempt_at) == today,
                Task.attempt_count > 0,
                Task.deleted_at.is_(None)
            )
        ).order_by(Task.last_attempt_at.desc()).limit(50)  # Limit to 50 for performance
    )
    all_researched_tasks = all_researched_result.scalars().all()
    all_researched_today = [extract_research_details(t) for t in all_researched_tasks]

    # Get failed tasks today (needs_human status)
    failed_result_list = await db.execute(
        select(Task).where(
            and_(
                Task.business_profile_id == business_profile_id,
                Task.status == TaskStatus.NEEDS_HUMAN.value,
                func.date(Task.last_attempt_at) == today,
                Task.deleted_at.is_(None)
            )
        ).order_by(Task.last_attempt_at.desc()).limit(20)
    )
    failed_tasks_list = failed_result_list.scalars().all()
    failed_tasks_today_list = [extract_research_details(t) for t in failed_tasks_list]

    return WorkerStatusResponse(
        tasks_queued=tasks_queued,
        tasks_executing=tasks_executing,
        tasks_researched_today=tasks_researched_today,
        tasks_failed_today=tasks_failed_today,
        currently_executing=currently_executing,
        queued_tasks=queued_tasks,
        recent_research=recent_research,
        all_researched_today=all_researched_today,
        failed_tasks_today=failed_tasks_today_list,
    )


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
    last_research_at: Optional[str] = None
    vnc_url: Optional[str] = None  # For live browser view (future)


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

    # Extract timeline from browser execution history
    timeline = []
    extracted_data = task.extracted_data or {}
    browser_execution = extracted_data.get("browserExecution", {})
    attempts = browser_execution.get("attempts", [])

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
            timeline.append({
                "type": "complete",
                "timestamp": attempt["research_completed_at"],
                "description": f"Research complete - confidence: {attempt.get('research_confidence', 0) * 100:.0f}%",
                "result": attempt.get("result"),
            })
        elif attempt.get("failed_at"):
            timeline.append({
                "type": "error",
                "timestamp": attempt["failed_at"],
                "description": f"Research failed: {attempt.get('error', {}).get('reason', 'Unknown error')}",
            })

    # Sort timeline by timestamp
    timeline.sort(key=lambda x: x.get("timestamp") or "")

    is_executing = task.status == TaskStatus.LEASED.value

    # Determine VNC URL for live view
    # Only provide VNC URL when:
    # 1. Task is currently executing (leased)
    # 2. Execution mode is 'browser'
    # 3. Live view is enabled in settings
    from app.core.config import settings
    vnc_url = None
    if (
        is_executing
        and task.execution_mode == "browser"
        and settings.LIVE_VIEW_ENABLED
        and settings.NOVNC_URL
    ):
        vnc_url = settings.NOVNC_URL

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
        last_research_at=browser_execution.get("last_research_at"),
        vnc_url=vnc_url,
    )
