"""
Growth Worker Executor Service

Modeled after the research worker (worker_executor.py), this implements
a reliable task queue pattern for Growth Engine operations:

- Lease-based task acquisition (SELECT FOR UPDATE SKIP LOCKED)
- Automatic retry on failure
- Lease expiry for crash recovery
- Heartbeat monitoring
- Multiple worker support for horizontal scaling
- Full trace logging integration (ChatTraceLogger)
- Durable session support for resumable operations

Task Types:
- RADAR_SCAN: Search a platform for demand signals
- ADHOC_RADAR_SEARCH: Run a rich ad hoc market search brief
- COMPANY_RESEARCH: Research target companies and create Research artifacts
- LEAD_ENRICHMENT: Enrich a lead with browser research
- SIGNAL_ANALYSIS: Analyze a signal with LLM
- ARTIFACT_GENERATION: Generate GTM artifacts
- EXPERIMENT_RUN: Run OASIS simulation
"""
import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List, Set
from uuid import UUID
import uuid
import httpx

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_, or_, update

from app.core.database import get_async_session
from app.core.config import settings
from app.models.growth import (
    GrowthWorkerTask,
    GrowthTaskType,
    GrowthTaskStatus,
    GrowthTopic,
    GrowthExperiment,
    GrowthLead,
    GrowthArtifact,
)
from app.services.trace_logger import ChatTraceLogger
from app.services import durable_sessions as ds

logger = logging.getLogger(__name__)

# =============================================================================
# GLOBAL STATE (for worker status endpoint)
# =============================================================================

GROWTH_WORKER_RUNNING = False
GROWTH_WORKER_HEARTBEAT: Optional[datetime] = None
GROWTH_WORKER_LAST_ERROR: Optional[str] = None
GROWTH_WORKER_TASKS_PROCESSED = 0
GROWTH_WORKER_TASKS_FAILED = 0

# Track which browser worker is executing which task (for multi-worker mode)
# Maps task_id -> {"worker_id": str, "started_at": datetime}
GROWTH_ACTIVE_TASK_WORKERS: Dict[str, Dict[str, Any]] = {}

# Guard singleton start/stop transitions against concurrent API calls.
_growth_worker_state_lock: Optional[asyncio.Lock] = None

# =============================================================================
# CONFIGURATION
# =============================================================================

# Growth workload requirement: lease/process in 10-task parallel batches.
GROWTH_REQUIRED_LEASE_BATCH = 10

# Override via env as needed; we enforce a minimum batch/parallel of 10.
_growth_choreo_mode = bool(getattr(settings, "GROWTH_CHOREO_ENABLED", False))
POLL_INTERVAL_SECONDS = int(
    getattr(
        settings,
        "GROWTH_CHOREO_POLL_INTERVAL_SECONDS" if _growth_choreo_mode else "GROWTH_WORKER_POLL_INTERVAL_SECONDS",
        5 if _growth_choreo_mode else 15,
    )
)
LEASE_DURATION_SECONDS = int(getattr(settings, "GROWTH_CHOREO_LEASE_TTL_SECONDS", 600))  # browser tasks can take a while
RUNNING_TIMEOUT_SECONDS = 600  # 10 minutes - max time a task can be in RUNNING state
CONTENT_CHAIN_RUNNING_TIMEOUT_SECONDS = max(
    RUNNING_TIMEOUT_SECONDS,
    int(getattr(settings, "GROWTH_CONTENT_CHAIN_TIMEOUT_SECONDS", 1800) or 1800),
)
COMPANY_RESEARCH_RUNNING_TIMEOUT_SECONDS = max(
    RUNNING_TIMEOUT_SECONDS,
    int(getattr(settings, "GROWTH_RESEARCH_TIMEOUT_SECONDS", 900) or 900),
)
LEASED_START_TIMEOUT_SECONDS = 90  # If task never transitions to RUNNING, requeue quickly
MAX_CONSECUTIVE_ERRORS = 5  # Stop worker after this many consecutive errors
LEASE_BATCH_SIZE = max(
    int(getattr(settings, "GROWTH_CHOREO_MAX_LEASES", GROWTH_REQUIRED_LEASE_BATCH)),
    GROWTH_REQUIRED_LEASE_BATCH,
)
MAX_PARALLEL_TASKS = max(
    int(getattr(settings, "GROWTH_WORKER_MAX_PARALLEL_TASKS", LEASE_BATCH_SIZE)),
    LEASE_BATCH_SIZE,
)

# Context types for trace logging
GROWTH_RADAR_CONTEXT = "growth_radar"
GROWTH_LEAD_CONTEXT = "growth_lead"
GROWTH_SIGNAL_CONTEXT = "growth_signal"
GROWTH_ARTIFACT_CONTEXT = "growth_artifact"
GROWTH_EXPERIMENT_CONTEXT = "growth_experiment"
GROWTH_RESEARCH_CONTEXT = "growth_company_research"

_ACCESS_BLOCK_INDICATORS = (
    "blocked by network security",
    "you've been blocked",
    "access denied",
    "request blocked",
    "too many requests",
    "security check",
    "verify you are human",
    "captcha",
    "cloudflare",
    "rate limit",
)


def _is_content_chain_worker_task(task: GrowthWorkerTask) -> bool:
    from app.services.growth_content_skill_graph import CONTENT_CHAIN_SKILL_ID

    config = dict(task.config or {})
    skill_id = str(config.get("skill_id") or config.get("worker_skill") or "").strip()
    return (
        task.task_type == GrowthTaskType.ARTIFACT_GENERATION.value
        and skill_id == CONTENT_CHAIN_SKILL_ID
    )


def _is_company_research_worker_task(task: GrowthWorkerTask) -> bool:
    return task.task_type == GrowthTaskType.COMPANY_RESEARCH.value


def _looks_like_signal_row(row: Any) -> bool:
    """Heuristic guard to distinguish extracted signals from browser step logs."""
    if not isinstance(row, dict):
        return False

    # Canonical growth signal fields.
    if any(key in row for key in ("source_id", "source_url", "title", "content")):
        return True

    # Browser-use step/action payloads are not signal records.
    if ("step" in row or "action" in row) and "description" in row:
        return False

    # Secondary schema occasionally returned by search prompts.
    if "url" in row and any(key in row for key in ("snippet", "summary", "name")):
        return True

    # Sparse but still signal-like metadata.
    signal_hint_keys = (
        "posted_ago",
        "pain_points",
        "buying_triggers",
        "author",
        "author_title",
        "num_comments",
        "score",
    )
    hint_hits = sum(1 for key in signal_hint_keys if key in row)
    return hint_hits >= 2


def _signal_candidate_count(data: Any) -> int:
    """Best-effort count of signal-like entries in parsed browser output."""
    if isinstance(data, list):
        return sum(1 for row in data if _looks_like_signal_row(row))
    if isinstance(data, dict):
        for key in ("signals", "results", "posts", "items"):
            rows = data.get(key)
            if isinstance(rows, list):
                return sum(1 for row in rows if _looks_like_signal_row(row))
        if _looks_like_signal_row(data):
            return 1
    return 0


def _result_indicates_access_block(payload: Any, *, max_strings: int = 300) -> bool:
    """
    Detect platform blocks/captcha/login walls in browser outputs/history.

    This prevents treating blocked scans as successful zero-signal runs.
    """
    stack: List[Any] = [payload]
    strings_scanned = 0

    while stack and strings_scanned < max_strings:
        current = stack.pop()
        if current is None:
            continue

        if isinstance(current, str):
            strings_scanned += 1
            lowered = current.lower()
            if any(marker in lowered for marker in _ACCESS_BLOCK_INDICATORS):
                return True
            continue

        if isinstance(current, dict):
            for key, value in current.items():
                key_name = str(key).lower()
                if key_name in {"screenshot", "image", "image_base64", "data_url"}:
                    continue
                stack.append(value)
            continue

        if isinstance(current, list):
            stack.extend(current[:100])

    return False


# =============================================================================
# GROWTH WORKER EXECUTOR CLASS
# =============================================================================

class GrowthWorkerExecutor:
    """
    Backend worker that processes growth engine tasks.

    This worker polls the growth_worker_tasks table for pending tasks,
    acquires a lease, executes the task, and updates the result.

    Uses the same patterns as WorkerExecutor for reliability:
    - SELECT FOR UPDATE SKIP LOCKED for safe concurrent access
    - Lease-based execution with automatic expiry
    - Retry logic with exponential backoff potential
    - Heartbeat tracking for monitoring

    Supports parallel task execution to utilize multiple browser workers.
    """

    def __init__(
        self,
        worker_id: Optional[str] = None,
        max_parallel: int = MAX_PARALLEL_TASKS,
    ):
        self.worker_id = worker_id or f"growth-worker-{uuid.uuid4().hex[:8]}"
        self.running = False
        # Track active task IDs only. Avoid retaining detached ORM instances across
        # sessions, which can raise DetachedInstanceError when attributes are accessed.
        self._current_task_ids: Set[UUID] = set()
        self._consecutive_errors = 0
        self._max_parallel = max_parallel
        self._running_tasks: set = set()  # Set of asyncio.Task objects

    async def run_loop(self):
        """Main worker loop that continuously processes tasks in parallel."""
        global GROWTH_WORKER_RUNNING, GROWTH_WORKER_HEARTBEAT

        try:
            self.running = True
            GROWTH_WORKER_RUNNING = True
            GROWTH_WORKER_HEARTBEAT = datetime.utcnow()

            logger.info(
                "Growth Worker %s starting (max_parallel=%s, lease_batch_size=%s)",
                self.worker_id,
                self._max_parallel,
                LEASE_BATCH_SIZE,
            )

            # Check browser service availability at startup
            browser_ok = await self._check_browser_service()
            if not browser_ok:
                logger.warning(
                    "Growth browser service not available! "
                    "Set GROWTH_BROWSER_SERVICE_URL or start the growth-browser-service container."
                )

            while self.running:
                sleep_seconds = POLL_INTERVAL_SECONDS
                try:
                    # Clean up completed tasks
                    done_tasks = {t for t in self._running_tasks if t.done()}
                    for t in done_tasks:
                        self._running_tasks.discard(t)
                        # Check for exceptions
                        try:
                            t.result()
                        except Exception as e:
                            logger.error(f"Task raised exception: {e}")

                    # Always reconcile stale DB task state, even when at max local concurrency.
                    # Without this, a saturated worker can leave stale RUNNING tasks forever.
                    async with get_async_session() as stale_db:
                        await self._reconcile_stale_tasks(stale_db)

                    # Calculate available slots
                    available_slots = self._max_parallel - len(self._running_tasks)

                    if available_slots > 0:
                        # Try to lease and start multiple tasks
                        await self._process_parallel_tasks(available_slots)
                        self._consecutive_errors = 0  # Reset on success

                except Exception as e:
                    global GROWTH_WORKER_LAST_ERROR
                    GROWTH_WORKER_LAST_ERROR = str(e)
                    self._consecutive_errors += 1
                    logger.exception(f"Error in growth worker loop: {e}")

                    # Backoff on DB pooler saturation to avoid a tight retry loop.
                    # This materially improves overall backend stability when Supabase limits are hit.
                    msg = str(e).lower()
                    sleep_seconds = min(60, max(POLL_INTERVAL_SECONDS, POLL_INTERVAL_SECONDS * (2 ** min(self._consecutive_errors, 5))))
                    if "max client connections reached" in msg:
                        sleep_seconds = max(sleep_seconds, 30)

                    if self._consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                        logger.error(f"Too many consecutive errors ({self._consecutive_errors}), stopping worker")
                        break

                GROWTH_WORKER_HEARTBEAT = datetime.utcnow()
                await asyncio.sleep(sleep_seconds)
        finally:
            self.running = False
            GROWTH_WORKER_RUNNING = False
            logger.info(f"Growth Worker {self.worker_id} loop exited")

    async def _process_parallel_tasks(self, max_tasks: int):
        """Lease and start multiple tasks in parallel."""
        async with get_async_session() as db:
            # Lease multiple tasks at once
            lease_limit = min(max_tasks, LEASE_BATCH_SIZE)
            tasks = await self._lease_multiple_tasks(db, lease_limit)

            if not tasks:
                logger.debug("No growth tasks available")
                return

            logger.info(f"Leased {len(tasks)} growth tasks for parallel execution")

            # Start each task as a background asyncio task
            for task in tasks:
                self._current_task_ids.add(task.id)
                asyncio_task = asyncio.create_task(
                    self._process_single_task(task.id),
                    name=f"growth-task-{task.id}"
                )
                self._running_tasks.add(asyncio_task)

    async def _reconcile_stale_tasks(self, db: AsyncSession) -> None:
        """Requeue/expire stale leased or running tasks."""
        now = datetime.utcnow()

        # Requeue leased tasks that never actually started running.
        leased_start_timeout = now - timedelta(seconds=LEASED_START_TIMEOUT_SECONDS)
        stalled_leased = await db.execute(
            update(GrowthWorkerTask)
            .where(
                and_(
                    GrowthWorkerTask.status == GrowthTaskStatus.LEASED,
                    GrowthWorkerTask.started_at.is_(None),
                    GrowthWorkerTask.leased_at < leased_start_timeout,
                )
            )
            .values(
                status=GrowthTaskStatus.PENDING,
                lease_id=None,
                leased_by=None,
                leased_at=None,
                lease_expires_at=None,
                updated_at=now,
            )
        )
        if stalled_leased.rowcount > 0:
            logger.warning(
                "Requeued %s LEASED tasks that never started",
                stalled_leased.rowcount,
            )

        # Release expired leases (LEASED tasks that timed out).
        expired_leases = await db.execute(
            update(GrowthWorkerTask)
            .where(
                and_(
                    GrowthWorkerTask.status == GrowthTaskStatus.LEASED,
                    GrowthWorkerTask.lease_expires_at < now,
                )
            )
            .values(
                status=GrowthTaskStatus.PENDING,
                lease_id=None,
                leased_by=None,
                leased_at=None,
                lease_expires_at=None,
                updated_at=now,
            )
        )
        if expired_leases.rowcount > 0:
            logger.warning(
                "Requeued %s expired LEASED tasks",
                expired_leases.rowcount,
            )

        # Fail stuck RUNNING tasks that exceeded timeout.
        # Do not mark tasks that are actively running in this process as stale;
        # their owning coroutine enforces the timeout and can release for retry.
        active_task_ids = set(self._current_task_ids)
        candidate_timeout = now - timedelta(seconds=min(RUNNING_TIMEOUT_SECONDS, CONTENT_CHAIN_RUNNING_TIMEOUT_SECONDS))
        stuck_candidates = await db.execute(
            select(GrowthWorkerTask)
            .where(
                and_(
                    GrowthWorkerTask.status == GrowthTaskStatus.RUNNING,
                    or_(
                        GrowthWorkerTask.started_at.is_(None),
                        GrowthWorkerTask.started_at < candidate_timeout,
                    )
                )
            )
        )
        stuck_count = 0
        for running_task in stuck_candidates.scalars().all():
            if running_task.id in active_task_ids:
                continue
            timeout_seconds = self._task_running_timeout_seconds(running_task)
            if running_task.started_at and running_task.started_at >= now - timedelta(seconds=timeout_seconds):
                continue
            running_task.status = GrowthTaskStatus.FAILED.value
            running_task.last_error = f"Task timed out after {timeout_seconds}s in RUNNING state"
            running_task.completed_at = now
            running_task.lease_id = None
            running_task.leased_by = None
            running_task.lease_expires_at = None
            running_task.updated_at = now
            stuck_count += 1
        if stuck_count > 0:
            logger.warning(
                "Marked %s stuck RUNNING tasks as FAILED (timeout)",
                stuck_count,
            )

        await db.commit()

    @staticmethod
    def _task_running_timeout_seconds(task: GrowthWorkerTask) -> int:
        if _is_content_chain_worker_task(task):
            return CONTENT_CHAIN_RUNNING_TIMEOUT_SECONDS
        if _is_company_research_worker_task(task):
            return COMPANY_RESEARCH_RUNNING_TIMEOUT_SECONDS
        return RUNNING_TIMEOUT_SECONDS

    async def _lease_multiple_tasks(self, db: AsyncSession, max_tasks: int) -> List[GrowthWorkerTask]:
        """Lease multiple pending tasks atomically."""
        await self._reconcile_stale_tasks(db)

        # Select and lock multiple pending tasks
        result = await db.execute(
            select(GrowthWorkerTask)
            .where(
                and_(
                    GrowthWorkerTask.status == GrowthTaskStatus.PENDING,
                    GrowthWorkerTask.attempt_count < GrowthWorkerTask.max_attempts,
                )
            )
            .order_by(GrowthWorkerTask.priority.desc(), GrowthWorkerTask.created_at.asc())
            .limit(max_tasks)
            .with_for_update(skip_locked=True)
        )
        tasks = list(result.scalars().all())

        if not tasks:
            await db.rollback()
            return []

        # Lease all tasks
        lease_id = uuid.uuid4()
        lease_expires = datetime.utcnow() + timedelta(seconds=LEASE_DURATION_SECONDS)

        for task in tasks:
            task.status = GrowthTaskStatus.LEASED
            task.lease_id = lease_id
            task.leased_by = self.worker_id
            task.leased_at = datetime.utcnow()
            task.lease_expires_at = lease_expires
            task.attempt_count += 1
            task.last_attempt_at = datetime.utcnow()
            task.updated_at = datetime.utcnow()

            # Best-effort sync to Ops Task feed (requires business_profile_id in config).
            try:
                from app.services.growth_ops_task_sync import ensure_growth_ops_task

                raw_bp = (task.config or {}).get("business_profile_id")
                bp_id = UUID(str(raw_bp)) if raw_bp else None
                ops_task_id = await ensure_growth_ops_task(
                    db,
                    business_profile_id=bp_id,
                    growth_worker_task_id=task.id,
                    growth_task_type=task.task_type,
                    growth_status=task.status,
                    platform=task.platform,
                    prompt_name=task.prompt_name,
                    topic_id=task.topic_id,
                    lead_id=task.lead_id,
                    signal_id=task.signal_id,
                    experiment_id=task.experiment_id,
                    config=task.config or {},
                )
                if ops_task_id:
                    task.config = {**(task.config or {}), "ops_task_id": str(ops_task_id)}
            except Exception:
                pass

        await db.commit()
        return tasks

    async def _process_single_task(self, task_id: UUID):
        """Process a single task (runs as background asyncio task)."""
        global GROWTH_WORKER_TASKS_PROCESSED, GROWTH_WORKER_TASKS_FAILED
        task: Optional[GrowthWorkerTask] = None
        try:
            async with get_async_session() as db:
                # Re-fetch task to ensure we have fresh state
                result = await db.execute(
                    select(GrowthWorkerTask).where(GrowthWorkerTask.id == task_id)
                )
                task = result.scalar_one_or_none()
                if not task:
                    logger.warning(f"Task {task_id} not found during processing")
                    return

                # Mark task as RUNNING as soon as processing starts so tasks do not
                # appear stuck in LEASED if trace setup/external calls delay execution.
                if task.status != GrowthTaskStatus.RUNNING.value:
                    task.status = GrowthTaskStatus.RUNNING.value
                    task.started_at = datetime.utcnow()
                    task.updated_at = datetime.utcnow()
                    await db.commit()

                context_type = self._get_context_type(task.task_type)
                raw_cfg = task.config or {}
                raw_bp = raw_cfg.get("business_profile_id")
                trace_bp_id = UUID(str(raw_bp)) if raw_bp else None
                # Link growth traces to the Ops Task ID so Overlord task-detail trace fetch
                # can resolve them consistently.
                raw_ops_task_id = raw_cfg.get("ops_task_id")
                # Only set trace.task_id when we have a valid Ops Task ID. In some
                # environments agent_chats.task_id has an FK to tasks.id, and growth
                # worker task IDs are not valid for that relation.
                trace_task_id: Optional[UUID] = None
                if raw_ops_task_id:
                    try:
                        trace_task_id = UUID(str(raw_ops_task_id))
                    except Exception:
                        logger.warning(
                            "Ignoring invalid ops_task_id for growth trace linkage",
                            extra={"growth_task_id": str(task.id), "ops_task_id": str(raw_ops_task_id)},
                        )
                trace = ChatTraceLogger(
                    db,
                    task_id=trace_task_id,
                    business_profile_id=trace_bp_id,
                    context_type=context_type,
                    prompt_key=f"{task.prompt_name or task.task_type}:{task.id}",
                )

                try:
                    await trace.start()
                    # Persist reverse link for task-detail lookups.
                    if trace.chat and trace.chat.id:
                        task.trace_id = trace.chat.id
                        await db.flush()
                    trace.set_title(f"Growth: {task.task_type} - {task.platform or 'general'}")

                    await trace.log_info(
                        f"Starting {task.task_type} task",
                        {
                            "task_id": str(task.id),
                            "platform": task.platform,
                            "attempt": task.attempt_count,
                            "topic_id": str(task.topic_id) if task.topic_id else None,
                        }
                    )

                    # Execute based on task type
                    timeout_seconds = self._task_running_timeout_seconds(task)
                    try:
                        result = await asyncio.wait_for(
                            self._execute_task(db, task, trace, fork=None),
                            timeout=timeout_seconds,
                        )
                    except asyncio.TimeoutError:
                        timeout_error = (
                            f"Task timed out after {timeout_seconds}s in RUNNING state"
                        )
                        await self._release_task(
                            db,
                            task,
                            error=timeout_error,
                            recoverable=True,
                        )
                        await trace.log_error(timeout_error)
                        await trace.complete(success=False, error=timeout_error)

                        GROWTH_WORKER_TASKS_FAILED += 1
                        logger.warning("Growth task %s timed out", task.id)
                        return

                    if result.get("success"):
                        await self._complete_task(db, task, result)
                        await trace.log_info("Task completed successfully", result)
                        await trace.complete(success=True)

                        GROWTH_WORKER_TASKS_PROCESSED += 1
                        logger.info(f"Growth task {task.id} completed successfully")
                    else:
                        error = result.get("error", "Unknown error")
                        recoverable = result.get("recoverable", True)
                        await self._release_task(db, task, error=error, recoverable=recoverable)
                        await trace.log_error(f"Task failed: {error}", result)
                        await trace.complete(success=False, error=error)

                        GROWTH_WORKER_TASKS_FAILED += 1
                        logger.warning(f"Growth task {task.id} failed: {error}")

                except Exception as e:
                    logger.exception(f"Error executing growth task {task_id}: {e}")
                    if task:
                        await self._release_task(db, task, error=str(e), recoverable=True)
                    GROWTH_WORKER_TASKS_FAILED += 1
                    try:
                        await trace.complete(success=False, error=str(e))
                    except Exception:
                        pass

        finally:
            # Clean up tracking
            self._current_task_ids.discard(task_id)

    async def stop(self):
        """Stop the worker loop gracefully."""
        global GROWTH_WORKER_RUNNING
        logger.info(f"Stopping Growth Worker {self.worker_id}")
        self.running = False

        # Cancel all running tasks
        for asyncio_task in self._running_tasks:
            asyncio_task.cancel()

        # Release all current task leases
        if self._current_task_ids:
            async with get_async_session() as db:
                for task_id in list(self._current_task_ids):
                    row = await db.execute(
                        select(GrowthWorkerTask).where(GrowthWorkerTask.id == task_id)
                    )
                    task = row.scalar_one_or_none()
                    if not task:
                        continue
                    if task.status not in (
                        GrowthTaskStatus.LEASED.value,
                        GrowthTaskStatus.RUNNING.value,
                    ):
                        continue
                    await self._release_task(
                        db,
                        task,
                        error="worker_shutdown",
                        recoverable=True
                    )
            self._current_task_ids.clear()

        GROWTH_WORKER_RUNNING = False
        logger.info(f"Growth Worker {self.worker_id} stopped")

    async def _check_browser_service(self) -> bool:
        """Check if the growth browser service is available."""
        browser_url = settings.GROWTH_BROWSER_SERVICE_URL
        if not browser_url:
            return False

        health_url = f"{browser_url.rstrip('/')}/health"
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(health_url)
                if response.status_code == 200:
                    logger.info(f"Growth browser service healthy at {browser_url}")
                    return True
        except httpx.RequestError as e:
            logger.warning(f"Cannot connect to growth browser service: {e}")

        return False

    def _get_context_type(self, task_type: str) -> str:
        """Map task type to trace context type."""
        mapping = {
            GrowthTaskType.RADAR_SCAN.value: GROWTH_RADAR_CONTEXT,
            GrowthTaskType.ADHOC_RADAR_SEARCH.value: GROWTH_RADAR_CONTEXT,
            GrowthTaskType.COMPANY_RESEARCH.value: GROWTH_RESEARCH_CONTEXT,
            GrowthTaskType.LEAD_ENRICHMENT.value: GROWTH_LEAD_CONTEXT,
            GrowthTaskType.SIGNAL_ANALYSIS.value: GROWTH_SIGNAL_CONTEXT,
            GrowthTaskType.ARTIFACT_GENERATION.value: GROWTH_ARTIFACT_CONTEXT,
            GrowthTaskType.EXPERIMENT_RUN.value: GROWTH_EXPERIMENT_CONTEXT,
        }
        return mapping.get(task_type, GROWTH_RADAR_CONTEXT)

    async def _log_browser_history_to_trace(
        self,
        trace: ChatTraceLogger,
        browser_result: Dict[str, Any],
        *,
        max_steps: int = 10,
    ) -> None:
        """Persist browser step/action history into trace messages + debug logs.

        Growth traces previously showed 0 messages because we only emitted debug events.
        This projects browser-use step history into assistant messages so the UI can show
        a readable action timeline.
        """
        history = browser_result.get("history") if isinstance(browser_result, dict) else None
        if not isinstance(history, list) or not history:
            await trace.log_info("No browser step history returned", {
                "history_present": bool(history),
            })
            return

        await trace.log_info("Browser history captured", {"steps": len(history)})

        for i, step in enumerate(history[:max_steps], start=1):
            if isinstance(step, dict):
                description = str(
                    step.get("description")
                    or step.get("action")
                    or step.get("type")
                    or f"Step {i}"
                )
                url = step.get("url")
            else:
                description = str(step)
                url = None

            action_label = description[:140]
            details = {"url": url} if url else None
            await trace.log_browser_step(i, action_label, details)
            await trace.log_assistant_message(content=f"[Browser step {i}] {description}")

        if len(history) > max_steps:
            await trace.log_assistant_message(
                content=f"... {len(history) - max_steps} additional browser steps omitted"
            )

    async def _execute_task(
        self,
        db: AsyncSession,
        task: GrowthWorkerTask,
        trace: ChatTraceLogger,
        fork: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Execute a task based on its type."""

        # Ensure status is RUNNING before execution.
        if task.status != GrowthTaskStatus.RUNNING.value:
            task.status = GrowthTaskStatus.RUNNING.value
        if not task.started_at:
            task.started_at = datetime.utcnow()
        await db.commit()

        # Best-effort sync RUNNING -> leased in Ops (we keep Task.status=leased while executing).
        try:
            from app.services.growth_ops_task_sync import ensure_growth_ops_task

            raw_bp = (task.config or {}).get("business_profile_id")
            bp_id = UUID(str(raw_bp)) if raw_bp else None
            ops_task_id = await ensure_growth_ops_task(
                db,
                business_profile_id=bp_id,
                growth_worker_task_id=task.id,
                growth_task_type=task.task_type,
                growth_status=task.status,
                platform=task.platform,
                prompt_name=task.prompt_name,
                topic_id=task.topic_id,
                lead_id=task.lead_id,
                signal_id=task.signal_id,
                experiment_id=task.experiment_id,
                config=task.config or {},
            )
            if ops_task_id:
                task.config = {**(task.config or {}), "ops_task_id": str(ops_task_id)}
            await db.commit()
        except Exception:
            pass

        # Log mode selection to durable session
        if fork:
            await ds.append_event(
                db,
                session_id=task.id,
                fork_id=fork.id,
                event_type=ds.DurableSessionEventTypes.MODE_SELECTED,
                actor_type="worker",
                actor_id=self.worker_id,
                idempotency_key=f"mode:{task.id}:{task.attempt_count}",
                payload={
                    "task_type": task.task_type,
                    "platform": task.platform,
                    "execution_mode": "browser",
                },
            )
            await db.commit()

        if task.task_type == GrowthTaskType.RADAR_SCAN.value:
            return await self._execute_radar_scan(db, task, trace, fork)

        elif task.task_type == GrowthTaskType.ADHOC_RADAR_SEARCH.value:
            return await self._execute_adhoc_radar_search(db, task, trace, fork)

        elif task.task_type == GrowthTaskType.COMPANY_RESEARCH.value:
            return await self._execute_company_research(db, task, trace, fork)

        elif task.task_type == GrowthTaskType.LEAD_ENRICHMENT.value:
            return await self._execute_lead_enrichment(db, task, trace, fork)

        elif task.task_type == GrowthTaskType.SIGNAL_ANALYSIS.value:
            return await self._execute_signal_analysis(db, task, trace, fork)

        elif task.task_type == GrowthTaskType.ARTIFACT_GENERATION.value:
            return await self._execute_artifact_generation(db, task, trace, fork)

        elif task.task_type == GrowthTaskType.EXPERIMENT_RUN.value:
            return await self._execute_experiment(db, task, trace, fork)

        else:
            return {"success": False, "error": f"Unknown task type: {task.task_type}"}

    async def _execute_radar_scan(
        self,
        db: AsyncSession,
        task: GrowthWorkerTask,
        trace: ChatTraceLogger,
        fork: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Execute a radar scan task - search a platform for signals."""
        from app.services.growth_worker import (
            execute_growth_browser_task,
            parse_browser_result,
            parse_and_store_signals,
        )
        from app.services.exa_search import exa_results_to_signal_payloads, search_exa
        from app.services.growth_prompt_loader import (
            GrowthPromptTemplateError,
            get_prompt_loader,
        )

        # Get the topic
        if not task.topic_id:
            return {"success": False, "error": "No topic_id specified"}

        result = await db.execute(
            select(GrowthTopic).where(GrowthTopic.id == task.topic_id)
        )
        topic = result.scalar_one_or_none()

        if not topic:
            return {"success": False, "error": f"Topic {task.topic_id} not found"}

        await trace.log_info(f"Found topic: {topic.name}", {
            "topic_id": str(topic.id),
            "keywords": topic.keywords,
            "subreddits": topic.subreddits,
        })

        # Get the prompt from config or generate one
        task_config = task.config or {}
        platform = task.platform or task_config.get("platform", "reddit")
        prompt_text = task_config.get("prompt")

        # Exa-backed web search flow (people/company search), still stored as DemandSignal records.
        if task_config.get("search_provider") == "exa":
            keyword = str(task_config.get("keyword") or "").strip()
            if not keyword:
                return {"success": False, "error": "No keyword specified for Exa radar task"}

            signal_source = str(task_config.get("signal_source") or platform)
            exa_category = task_config.get("exa_category")
            include_domains = task_config.get("include_domains")
            exclude_domains = task_config.get("exclude_domains")
            max_results = int(task_config.get("max_results") or 10)
            search_type = str(task_config.get("search_type") or "auto")

            await trace.log_info("Running web search task", {
                "provider": "exa",
                "platform": platform,
                "signal_source": signal_source,
                "keyword": keyword,
                "category": exa_category,
                "include_domains": include_domains,
            })

            try:
                exa_rows = await search_exa(
                    query=keyword,
                    category=exa_category,
                    include_domains=include_domains,
                    exclude_domains=exclude_domains,
                    num_results=max_results,
                    search_type=search_type,
                )
            except ValueError as e:
                await trace.log_error("Exa task configuration error", {"error": str(e)})
                return {
                    "success": False,
                    "error": str(e),
                    "recoverable": False,
                }
            except Exception as e:
                await trace.log_error("Exa request failed", {"error": str(e)})
                return {
                    "success": False,
                    "error": f"exa_search_failed: {e}",
                    "recoverable": True,
                }

            signal_payloads = exa_results_to_signal_payloads(
                exa_rows,
                source=signal_source,
                query=keyword,
            )

            signals = await parse_and_store_signals(
                db,
                topic,
                signal_source,
                {"signals": signal_payloads},
                lookback_window=task_config.get("lookback_window") or getattr(topic, "lookback_window", None),
            )

            topic.last_run_at = datetime.utcnow()
            await db.commit()

            await trace.log_info("Web search task stored signals", {
                "signal_count": len(signals),
                "result_count": len(exa_rows),
                "platform": platform,
                "signal_source": signal_source,
            })

            return {
                "success": True,
                "signals_captured": len(signals),
                "platform": platform,
                "topic_name": topic.name,
                "provider": "exa",
                "result_count": len(exa_rows),
            }

        if not prompt_text:
            # Try JSON API first for Reddit before falling back to browser-use
            if platform == "reddit":
                subreddit = task.config.get("subreddit", topic.subreddits[0] if topic.subreddits else "all")
                keyword = task.config.get("keyword", topic.keywords[0] if topic.keywords else "")
                try:
                    from app.services.reddit_json_search import reddit_multi_source_search
                    json_signals = await reddit_multi_source_search(
                        subreddit, keyword, sort="new", time_filter="week",
                    )
                    # Also try Exa for semantic Reddit results
                    try:
                        from app.services.exa_search import search_exa, exa_results_to_signal_payloads
                        from app.services.reddit_json_search import extract_reddit_source_id_from_url
                        exa_rows = await search_exa(
                            query=keyword, include_domains=["reddit.com"],
                            num_results=10, search_type="auto",
                        )
                        exa_payloads = exa_results_to_signal_payloads(exa_rows, source="reddit", query=keyword)
                        for p in exa_payloads:
                            extracted_id = extract_reddit_source_id_from_url(p.get("source_url") or "")
                            if extracted_id:
                                p["source_id"] = extracted_id
                        json_ids = {s.get("source_id") for s in json_signals if s.get("source_id")}
                        for p in exa_payloads:
                            if p.get("source_id") and p["source_id"] not in json_ids:
                                json_signals.append(p)
                    except Exception:
                        pass  # Exa is best-effort

                    if json_signals:
                        # Store signals directly — skip browser-use entirely
                        from app.services.growth_worker import parse_and_store_signals
                        stored = await parse_and_store_signals(
                            db, topic, "reddit", {"signals": json_signals},
                            lookback_window=topic.lookback_window,
                        )
                        return {
                            "success": True,
                            "provider": "reddit_json",
                            "signal_count": len(stored),
                            "signals_stored": len(stored),
                        }
                except Exception as exc:
                    logger.warning("Reddit JSON API path failed for r/%s, falling back to browser: %s", subreddit, exc)

            # Generate prompt using the prompt loader
            loader = get_prompt_loader()
            try:
                # Get prompt based on platform
                if platform == "reddit":
                    subreddit = task.config.get("subreddit", topic.subreddits[0] if topic.subreddits else "all")
                    keyword = task.config.get("keyword", topic.keywords[0] if topic.keywords else "")
                    prompt_obj = loader.get_prompt('reddit', 'signal_search', subreddit=subreddit, keyword=keyword)
                    prompt_text = prompt_obj.prompt
                elif platform == "hackernews":
                    keyword = task.config.get("keyword", topic.keywords[0] if topic.keywords else "")
                    prompt_obj = loader.get_prompt('hackernews', 'signal_search', keyword=keyword)
                    prompt_text = prompt_obj.prompt
                elif platform == "linkedin":
                    keyword = task.config.get("keyword")
                    if not keyword:
                        return {
                            "success": False,
                            "error": "Missing required LinkedIn keyword for radar scan task.",
                            "error_code": "missing_linkedin_keywords",
                        }
                    group = task.config.get("group")
                    if group:
                        prompt_obj = loader.get_prompt('linkedin', 'signal_search', group_name=group.get('name', ''), keyword=keyword)
                    else:
                        prompt_obj = loader.get_prompt('linkedin', 'signal_search', keyword=keyword)
                    prompt_text = prompt_obj.prompt
                else:
                    return {"success": False, "error": f"Unsupported platform: {platform}"}
            except GrowthPromptTemplateError as exc:
                return {
                    "success": False,
                    "error": f"Prompt template failure ({exc.code}): {exc}",
                    "error_code": exc.code or "missing_prompt_template",
                }

        if not prompt_text:
            return {
                "success": False,
                "error": "Prompt template failure: generated prompt was empty.",
                "error_code": "missing_prompt_template",
            }

        await trace.log_info(f"Generated prompt for {platform}", {
            "platform": platform,
            "prompt_preview": prompt_text[:200] + "..." if len(prompt_text) > 200 else prompt_text,
        })

        # Log browser execution start to durable session
        if fork:
            await ds.append_event(
                db,
                session_id=task.id,
                fork_id=fork.id,
                event_type=ds.DurableSessionEventTypes.BROWSER_EXECUTION_STARTED,
                actor_type="worker",
                actor_id=self.worker_id,
                idempotency_key=f"browser_start:{task.id}:{task.attempt_count}",
                payload={
                    "platform": platform,
                    "topic_name": topic.name,
                    "prompt_preview": prompt_text[:200],
                },
            )
            await db.commit()

        # Execute browser task
        logger.info(f"Executing radar scan for topic '{topic.name}' on {platform}")
        await trace.log_browser_started(prompt_text[:500])

        # Use task.id as the task_name for unique recording IDs
        task_name = str(task.id)
        raw_bp = (task.config or {}).get("business_profile_id")
        business_profile_id = UUID(str(raw_bp)) if raw_bp else None

        # Track active task
        GROWTH_ACTIVE_TASK_WORKERS[task_name] = {
            "task_id": str(task.id),
            "started_at": datetime.utcnow(),
            "platform": platform,
            "topic_name": topic.name,
        }
        recording_urls: list[str] = []
        browser_history: list[Any] = []
        worker_id: Optional[str] = None

        try:
            use_auth = bool(task.config.get("use_auth", False))
            if platform in ("reddit", "linkedin"):
                # These platforms require auth context to avoid blocks/login walls.
                use_auth = True

            browser_result = await execute_growth_browser_task(
                prompt=prompt_text,
                task_name=task_name,
                platform=platform,
                use_auth=use_auth,
                business_profile_id=business_profile_id,
                record_session=True,  # Always record
            )
            await self._log_browser_history_to_trace(trace, browser_result)

            # Track which worker executed the task
            worker_id = browser_result.get("worker_id")
            if worker_id:
                GROWTH_ACTIVE_TASK_WORKERS[task_name]["worker_id"] = worker_id
                await trace.log_info(f"Task executed by worker {worker_id}", {"worker_id": worker_id})

            # Store recording URLs if available
            raw_recordings = browser_result.get("recording_urls")
            if isinstance(raw_recordings, list):
                recording_urls = [str(url) for url in raw_recordings if url]
            raw_history = browser_result.get("history")
            if isinstance(raw_history, list):
                browser_history = raw_history
            if recording_urls or browser_history:
                task.result = {
                    **(task.result or {}),
                    "recording_urls": recording_urls,
                    "history": browser_history,
                    "worker_id": worker_id,
                }
                await db.commit()
        finally:
            # Clean up active task tracking
            GROWTH_ACTIVE_TASK_WORKERS.pop(task_name, None)

        parsed = parse_browser_result(browser_result)

        # Log browser execution completion
        if fork:
            await ds.append_event(
                db,
                session_id=task.id,
                fork_id=fork.id,
                event_type=ds.DurableSessionEventTypes.BROWSER_EXECUTION_COMPLETED,
                actor_type="worker",
                actor_id=self.worker_id,
                idempotency_key=f"browser_complete:{task.id}:{task.attempt_count}",
                payload={
                    "success": "error" not in parsed,
                    "error": parsed.get("error") if "error" in parsed else None,
                },
            )
            await db.commit()

        if "error" in parsed:
            await trace.log_error(f"Browser execution failed: {parsed.get('error')}")
            await trace.log_browser_completed(success=False, history_count=0)
            return {
                "success": False,
                "error": parsed.get("error"),
                "recoverable": True,
            }

        # If browser output is not structured JSON, treat as a task failure so it is
        # visible/retryable instead of silently completing with 0 signals.
        if isinstance(parsed, dict) and "raw_output" in parsed and len(parsed.keys()) == 1:
            raw_output = str(parsed.get("raw_output", ""))
            preview = raw_output[:300]
            await trace.log_error("Browser output was not valid JSON", {"output_preview": preview})
            await trace.log_browser_completed(success=False, history_count=0)
            return {
                "success": False,
                "error": "unstructured_browser_output",
                "recoverable": True,
                "output_preview": preview,
            }

        candidate_count = _signal_candidate_count(parsed)
        block_payload = {
            "platform": platform,
            "output": browser_result.get("output") if isinstance(browser_result, dict) else None,
            "history": browser_history,
            "detail": browser_result.get("detail") if isinstance(browser_result, dict) else None,
        }
        if candidate_count == 0 and _result_indicates_access_block(block_payload):
            await trace.log_error(
                "Platform access blocked during radar scan",
                {
                    "platform": platform,
                    "candidate_count": candidate_count,
                    "error_code": "platform_access_blocked",
                },
            )
            await trace.log_browser_completed(success=False, history_count=len(browser_history))
            return {
                "success": False,
                "error": "platform_access_blocked",
                "error_code": "platform_access_blocked",
                "platform": platform,
                "recoverable": True,
            }

        await trace.log_browser_completed(success=True, history_count=len(parsed) if isinstance(parsed, list) else 1)

        # Store signals
        signals = await parse_and_store_signals(
            db,
            topic,
            platform,
            parsed,
            lookback_window=(task.config or {}).get("lookback_window") or getattr(topic, "lookback_window", None),
        )

        await trace.log_info(f"Stored {len(signals)} signals", {
            "signal_count": len(signals),
            "platform": platform,
        })

        # Log extraction event to durable session
        if fork:
            await ds.append_event(
                db,
                session_id=task.id,
                fork_id=fork.id,
                event_type=ds.DurableSessionEventTypes.EXTRACTION_COMPUTED,
                actor_type="worker",
                actor_id=self.worker_id,
                idempotency_key=f"extraction:{task.id}:{task.attempt_count}",
                payload={
                    "signal_count": len(signals),
                    "platform": platform,
                    "topic_name": topic.name,
                },
            )
            await db.commit()

        # Update topic last_run_at
        topic.last_run_at = datetime.utcnow()
        await db.commit()

        return {
            "success": True,
            "signals_captured": len(signals),
            "platform": platform,
            "topic_name": topic.name,
            "recording_urls": recording_urls,
            "history": browser_history,
            "worker_id": worker_id,
        }

    async def _execute_adhoc_radar_search(
        self,
        db: AsyncSession,
        task: GrowthWorkerTask,
        trace: ChatTraceLogger,
        fork: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Execute a durable queued ad hoc radar search using the shared growth search helper."""
        from app.api.v1 import growth as growth_api

        task_config = dict(task.config or {})
        platform = str(task.platform or task_config.get("platform") or "").strip().lower()
        keywords = [str(item).strip() for item in (task_config.get("keywords") or []) if str(item).strip()]

        if not platform:
            return {"success": False, "error": "Missing platform for ad hoc radar search task"}
        if not keywords:
            return {"success": False, "error": "Missing keywords for ad hoc radar search task"}

        business_profile_id = task.business_profile_id
        if not business_profile_id:
            raw_bp = task_config.get("business_profile_id")
            if raw_bp:
                try:
                    business_profile_id = UUID(str(raw_bp))
                except Exception:
                    business_profile_id = None

        if not business_profile_id:
            return {"success": False, "error": "Missing business profile for ad hoc radar search task"}

        await trace.log_info(
            "Running ad hoc radar search task",
            {
                "task_id": str(task.id),
                "platform": platform,
                "keywords": keywords,
                "lookback_window": task_config.get("lookback_window"),
                "use_auth": bool(task_config.get("use_auth")),
            },
        )

        async def _progress_update(payload: dict[str, Any]) -> None:
            phase = str(payload.get("phase") or "").strip().lower()
            status_text = str(payload.get("status_text") or "").strip()
            detail_payload = {
                "task_id": str(task.id),
                "phase": phase,
                "platform": str(payload.get("platform") or platform).strip(),
                "keyword": str(payload.get("keyword") or "").strip() or None,
                "subreddit": str(payload.get("subreddit") or "").strip() or None,
                "result_count": int(payload.get("result_count") or 0),
                "stored_count": int(payload.get("stored_count") or 0),
            }
            progress_state = {
                "phase": phase or "running",
                "status_text": status_text,
                "platform": detail_payload["platform"],
                "keyword": detail_payload["keyword"],
                "subreddit": detail_payload["subreddit"],
                "result_count": detail_payload["result_count"],
                "stored_count": detail_payload["stored_count"],
                "updated_at": datetime.utcnow().isoformat(),
            }
            task.result = {
                **(dict(task.result or {})),
                "progress": progress_state,
            }
            task.updated_at = datetime.utcnow()
            await db.commit()
            if phase == "running":
                await trace.log_info(status_text or "Executing growth search step", detail_payload)
                return
            if phase == "partial_result":
                await trace.log_info(status_text or "Collected partial search results", detail_payload)
                return
            if phase == "synthesizing":
                await trace.log_info(status_text or "Synthesizing the growth search results", detail_payload)

        search_result = await growth_api.execute_platform_search_request(
            request=growth_api.PlatformSearchRequest(
                platform=platform,
                keywords=keywords,
                subreddits=[str(item).strip() for item in (task_config.get("subreddits") or []) if str(item).strip()] or None,
                hashtags=[str(item).strip() for item in (task_config.get("hashtags") or []) if str(item).strip()] or None,
                publications=[str(item).strip() for item in (task_config.get("publications") or []) if str(item).strip()] or None,
                substack_publications=[
                    str(item).strip() for item in (task_config.get("substack_publications") or []) if str(item).strip()
                ]
                or None,
                linkedin_keywords=[
                    str(item).strip() for item in (task_config.get("linkedin_keywords") or []) if str(item).strip()
                ]
                or None,
                lookback_window=str(task_config.get("lookback_window") or "").strip() or None,
                use_auth=bool(task_config.get("use_auth")),
                max_results=int(task_config.get("max_results") or 10),
                exa_max_results=int(task_config.get("exa_max_results") or 0) or None,
            ),
            business_profile_id=business_profile_id,
            db=db,
            progress_callback=_progress_update,
        )

        signal_models = list(search_result.pop("signal_models", []) or [])
        stored_count = int(search_result.get("stored_count") or len(signal_models))
        await trace.log_info(
            "Ad hoc radar search stored signals",
            {
                "task_id": str(task.id),
                "platform": platform,
                "stored_count": stored_count,
                "keyword_count": len(keywords),
            },
        )

        return {
            "success": True,
            "platform": platform,
            "keywords": search_result.get("keywords") or keywords,
            "stored_count": stored_count,
            "signals_captured": stored_count,
            "signal_ids": [str(signal.id) for signal in signal_models[:25]],
            "result": search_result,
        }

    async def _execute_company_research(
        self,
        db: AsyncSession,
        task: GrowthWorkerTask,
        trace: ChatTraceLogger,
        fork: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Execute a Growth Research task and persist grid + HTML artifacts."""
        from app.services.growth_company_research import (
            COMPANY_RESEARCH_ARTIFACT_TYPE,
            COMPANY_RESEARCH_SKILL_ID,
            build_company_research_html_artifact,
            generate_company_research_artifact,
        )
        from app.services.growth_grid_artifacts import build_growth_company_research_grid_artifact

        config = dict(task.config or {})
        query = str(config.get("query") or "").strip()
        companies = config.get("companies") or []
        target_urls = config.get("target_urls") or config.get("targetUrls") or []
        icp_context = str(config.get("icp_context") or config.get("icpContext") or "").strip()
        max_results = int(config.get("max_results") or config.get("maxResults") or 50)
        artifact_name = str(config.get("artifact_name") or config.get("artifactName") or "").strip()
        use_browser = bool(config.get("use_browser", config.get("useBrowser", True)))

        def _bounded_number(
            snake_key: str,
            camel_key: str,
            default: float,
            lower: float,
            upper: float,
        ) -> float:
            raw_value = config.get(snake_key) if snake_key in config else config.get(camel_key)
            try:
                return max(lower, min(float(raw_value if raw_value is not None else default), upper))
            except (TypeError, ValueError):
                return default

        browser_enrichment_limit = int(_bounded_number("browser_enrichment_limit", "browserEnrichmentLimit", 5, 0, 10))
        browser_timeout_seconds = _bounded_number("browser_timeout_seconds", "browserTimeoutSeconds", 90, 15, 300)

        if not query and not companies and not target_urls:
            return {"success": False, "error": "Research query, companies, or target URLs are required"}

        async def _set_progress(phase: str, status_text: str, **extra: Any) -> None:
            task.result = {
                **(dict(task.result or {})),
                "progress": {
                    "phase": phase,
                    "status_text": status_text,
                    "updated_at": datetime.utcnow().isoformat(),
                    **extra,
                },
            }
            task.updated_at = datetime.utcnow()
            await trace.log_info(status_text, {"phase": phase, **extra})
            await db.commit()

        async def _research_progress_update(payload: dict[str, Any]) -> None:
            await _set_progress(
                str(payload.get("phase") or "researching").strip() or "researching",
                str(payload.get("status_text") or "Researching target companies").strip(),
                query=query,
                result_count=int(payload.get("result_count") or 0),
                total_count=int(payload.get("total_count") or max_results),
                current_company=str(payload.get("current_company") or "").strip() or None,
            )

        await _set_progress("loading_skill", "Loading Growth Research skill", query=query, max_results=max_results)
        try:
            content = await generate_company_research_artifact(
                query=query,
                companies=companies,
                target_urls=target_urls,
                icp_context=icp_context,
                max_results=max_results,
                artifact_name=artifact_name or None,
                business_profile_id=task.business_profile_id,
                use_browser=use_browser,
                browser_enrichment_limit=browser_enrichment_limit,
                browser_timeout_seconds=browser_timeout_seconds,
                progress_callback=_research_progress_update,
            )
        except ValueError as exc:
            return {"success": False, "error": str(exc), "recoverable": False}

        await _set_progress(
            "storing_artifact",
            "Storing Growth Research artifacts",
            query=query,
            result_count=int(content.get("row_count") or 0),
        )
        artifact_title = artifact_name or f"{query or 'Company Research'} - Research"
        artifact = GrowthArtifact(
            business_profile_id=task.business_profile_id,
            name=artifact_title,
            artifact_type=COMPANY_RESEARCH_ARTIFACT_TYPE,
            description=str(content.get("summary") or "").strip() or "Company research generated by Growth Research",
            content=content,
            created_by=str(config.get("created_by") or "").strip() or None,
        )
        db.add(artifact)
        await db.flush()
        task.artifact_id = artifact.id
        html_artifact = build_company_research_html_artifact(
            content,
            title=artifact_title,
            identifier=f"growth-company-research-html-{task.id}",
        )
        grid_artifact = build_growth_company_research_grid_artifact(
            [row for row in (content.get("companies") or []) if isinstance(row, dict)],
            title=f"{artifact_title} - Grid",
            identifier=f"growth-company-research-grid-{task.id}",
        )
        content = {
            **content,
            **({"grid_artifact": grid_artifact} if isinstance(grid_artifact, dict) else {}),
            "artifact_payload": html_artifact,
            "html_artifact": html_artifact,
        }
        artifact.content = content

        return {
            "success": True,
            "message": f"Researched {int(content.get('row_count') or 0)} companies",
            "skill_id": COMPANY_RESEARCH_SKILL_ID,
            "artifact_id": str(artifact.id),
            "artifact_name": artifact.name,
            "artifact_type": COMPANY_RESEARCH_ARTIFACT_TYPE,
            "query": query,
            "row_count": int(content.get("row_count") or 0),
            "summary": str(content.get("summary") or "").strip(),
            "grid_artifact": {
                "identifier": grid_artifact.get("identifier"),
                "title": grid_artifact.get("title"),
                "type": grid_artifact.get("type"),
            } if isinstance(grid_artifact, dict) else None,
            "artifact_payload": {
                "identifier": html_artifact["identifier"],
                "title": html_artifact["title"],
                "type": html_artifact["type"],
            },
        }

    async def _execute_lead_enrichment(
        self,
        db: AsyncSession,
        task: GrowthWorkerTask,
        trace: ChatTraceLogger,
        fork: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Execute lead enrichment task."""
        from app.services.growth_worker import (
            execute_growth_browser_task,
            parse_browser_result,
        )
        from app.services.growth_enrichment_prompts import generate_enrichment_prompts_for_lead

        if not task.lead_id:
            return {"success": False, "error": "No lead_id specified"}

        result = await db.execute(
            select(GrowthLead).where(GrowthLead.id == task.lead_id)
        )
        lead = result.scalar_one_or_none()

        if not lead:
            return {"success": False, "error": f"Lead {task.lead_id} not found"}

        await trace.log_info(f"Enriching lead: {lead.name or lead.email}", {
            "lead_id": str(lead.id),
            "company": lead.company_name,
        })

        # Generate enrichment prompts
        lead_data = {
            "name": lead.name,
            "email": lead.email,
            "company_name": lead.company_name,
            "company_domain": lead.company_domain,
            "linkedin_url": lead.linkedin_url,
            "twitter_handle": lead.twitter_handle,
        }

        prompts = generate_enrichment_prompts_for_lead(lead_data)

        await trace.log_info(f"Generated {len(prompts)} enrichment prompts", {
            "sources": [p.source for p in prompts],
        })

        enrichment_data = lead.enrichment_data or {}
        sources_enriched = []

        for i, prompt in enumerate(prompts):
            try:
                await trace.log_info(f"Enriching from {prompt.source} ({i+1}/{len(prompts)})")

                # Log to durable session
                if fork:
                    await ds.append_event(
                        db,
                        session_id=task.id,
                        fork_id=fork.id,
                        event_type=ds.DurableSessionEventTypes.SUBSTEP_STARTED,
                        actor_type="worker",
                        actor_id=self.worker_id,
                        idempotency_key=f"enrich_start:{task.id}:{prompt.source}",
                        payload={"source": prompt.source, "step": i+1, "total": len(prompts)},
                    )
                    await db.commit()

                browser_result = await execute_growth_browser_task(
                    prompt=prompt.prompt,
                    task_name=prompt.name,
                    platform=prompt.source,
                    use_auth=prompt.requires_auth,
                    business_profile_id=(
                        UUID(str((task.config or {}).get("business_profile_id")))
                        if (task.config or {}).get("business_profile_id")
                        else None
                    ),
                )
                await self._log_browser_history_to_trace(trace, browser_result, max_steps=6)
                parsed = parse_browser_result(browser_result)

                if "error" not in parsed:
                    enrichment_data[prompt.source] = parsed
                    sources_enriched.append(prompt.source)
                    await trace.log_info(f"Enrichment from {prompt.source} successful")
                else:
                    await trace.log_warning(f"Enrichment from {prompt.source} failed: {parsed.get('error')}")

                # Log to durable session
                if fork:
                    await ds.append_event(
                        db,
                        session_id=task.id,
                        fork_id=fork.id,
                        event_type=ds.DurableSessionEventTypes.SUBSTEP_COMPLETED if "error" not in parsed else ds.DurableSessionEventTypes.SUBSTEP_FAILED,
                        actor_type="worker",
                        actor_id=self.worker_id,
                        idempotency_key=f"enrich_done:{task.id}:{prompt.source}",
                        payload={"source": prompt.source, "success": "error" not in parsed},
                    )
                    await db.commit()

                # Rate limiting
                await asyncio.sleep(2)

            except Exception as e:
                logger.warning(f"Enrichment from {prompt.source} failed: {e}")
                await trace.log_error(f"Enrichment from {prompt.source} exception: {e}")
                continue

        # Update lead
        lead.enrichment_data = enrichment_data
        lead.enrichment_status = "completed" if sources_enriched else "failed"
        lead.enriched_at = datetime.utcnow()
        await db.commit()

        await trace.log_info("Lead enrichment complete", {
            "sources_enriched": sources_enriched,
            "total_sources": len(prompts),
        })

        return {
            "success": len(sources_enriched) > 0,
            "sources_enriched": sources_enriched,
            "lead_id": str(lead.id),
        }

    async def _execute_signal_analysis(
        self,
        db: AsyncSession,
        task: GrowthWorkerTask,
        trace: ChatTraceLogger,
        fork: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Execute signal analysis with LLM."""
        await trace.log_info("Signal analysis task started (not yet implemented)")
        # TODO: Implement LLM-based signal analysis
        return {"success": True, "message": "Signal analysis not yet implemented"}

    async def _execute_artifact_generation(
        self,
        db: AsyncSession,
        task: GrowthWorkerTask,
        trace: ChatTraceLogger,
        fork: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Execute artifact generation."""
        from app.services.growth_content_skill_graph import (
            CONTENT_CHAIN_ARTIFACT_TYPE,
            CONTENT_CHAIN_SKILL_ID,
            build_content_chain_markdown_artifact,
            generate_content_chain_artifact,
            normalize_content_platforms,
        )

        config = dict(task.config or {})
        skill_id = str(config.get("skill_id") or config.get("worker_skill") or "").strip()
        if skill_id != CONTENT_CHAIN_SKILL_ID:
            await trace.log_info("Artifact generation task started (not yet implemented)")
            return {"success": True, "message": "Artifact generation not yet implemented"}

        async def _set_progress(phase: str, status_text: str, **extra: Any) -> None:
            existing_result = dict(task.result or {})
            existing_result["progress"] = {
                "phase": phase,
                "status_text": status_text,
                "updated_at": datetime.utcnow().isoformat(),
                **extra,
            }
            task.result = existing_result
            task.updated_at = datetime.utcnow()
            await trace.log_info(status_text, {"phase": phase, **extra})
            await db.commit()

        async def _content_progress_update(payload: dict[str, Any]) -> None:
            completed_platforms = [
                str(item).strip()
                for item in (payload.get("completed_platforms") or [])
                if str(item).strip()
            ]
            failed_platforms = [
                str(item).strip()
                for item in (payload.get("failed_platforms") or [])
                if str(item).strip()
            ]
            await _set_progress(
                str(payload.get("phase") or "generating_content").strip() or "generating_content",
                str(payload.get("status_text") or "Generating platform-native content chain").strip(),
                topic=topic,
                platform_count=int(payload.get("platform_count") or len(platforms)),
                current_platform=str(payload.get("current_platform") or "").strip() or None,
                completed_platforms=completed_platforms,
                completed_platform_count=len(completed_platforms),
                failed_platforms=failed_platforms,
            )

        topic = str(config.get("topic") or "").strip()
        if not topic:
            return {"success": False, "error": "Content chain topic is required"}

        platforms = normalize_content_platforms(config.get("platforms"))
        await _set_progress(
            "loading_skill_graph",
            "Loading Content Skill Graph",
            topic=topic,
            platforms=platforms,
        )

        await _set_progress(
            "generating_content",
            "Generating platform-native content chain",
            topic=topic,
            platform_count=len(platforms),
        )
        content = await generate_content_chain_artifact(
            topic=topic,
            platforms=platforms,
            angle=str(config.get("angle") or "").strip() or None,
            audience=str(config.get("audience") or "").strip() or None,
            anchor=str(config.get("anchor") or "").strip() or None,
            source_title=str(config.get("source_title") or "").strip() or None,
            source_url=str(config.get("source_url") or "").strip() or None,
            source_material=str(config.get("source_material") or "").strip() or None,
            additional_context=str(config.get("additional_context") or "").strip() or None,
            simulate=bool(config.get("simulate", True)),
            progress_callback=_content_progress_update,
        )

        await _set_progress(
            "storing_artifact",
            "Storing content chain artifact",
            topic=topic,
            platform_count=len(platforms),
        )
        artifact_name = str(config.get("artifact_name") or "").strip() or f"{topic} - Content Chain"
        markdown_artifact = build_content_chain_markdown_artifact(
            content,
            title=artifact_name,
        )
        content = {
            **content,
            "markdown": markdown_artifact["content"],
            "markdown_artifact": markdown_artifact,
        }
        description = str(content.get("summary") or "").strip() or (
            f"Multi-platform content chain generated by {CONTENT_CHAIN_SKILL_ID}"
        )
        artifact = GrowthArtifact(
            business_profile_id=task.business_profile_id,
            name=artifact_name,
            artifact_type=CONTENT_CHAIN_ARTIFACT_TYPE,
            description=description,
            content=content,
            created_by=str(config.get("created_by") or "").strip() or None,
        )
        db.add(artifact)
        await db.flush()
        task.artifact_id = artifact.id
        markdown_artifact = build_content_chain_markdown_artifact(
            content,
            title=artifact_name,
            identifier=f"growth-content-chain-{artifact.id}",
        )
        content = {
            **content,
            "markdown": markdown_artifact["content"],
            "markdown_artifact": markdown_artifact,
        }
        artifact.content = content

        platform_outputs = [
            output
            for output in (content.get("platform_outputs") or [])
            if isinstance(output, dict)
        ]
        return {
            "success": True,
            "message": f"Generated content chain for {len(platforms)} platform(s)",
            "skill_id": CONTENT_CHAIN_SKILL_ID,
            "artifact_id": str(artifact.id),
            "artifact_name": artifact.name,
            "artifact_type": CONTENT_CHAIN_ARTIFACT_TYPE,
            "topic": topic,
            "platforms": platforms,
            "platform_count": len(platforms),
            "summary": str(content.get("summary") or "").strip(),
            "markdown_artifact": {
                "identifier": markdown_artifact["identifier"],
                "title": markdown_artifact["title"],
                "type": markdown_artifact["type"],
            },
            "platform_outputs": [
                {
                    "platform": str(output.get("platform") or "").strip(),
                    "title": str(output.get("title") or "").strip(),
                    "format": str(output.get("format") or "").strip(),
                }
                for output in platform_outputs
            ],
        }

    async def _execute_experiment(
        self,
        db: AsyncSession,
        task: GrowthWorkerTask,
        trace: ChatTraceLogger,
        fork: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Execute OASIS experiment."""
        from app.services.oasis_integration import run_oasis_experiment

        if not task.experiment_id:
            return {"success": False, "error": "No experiment_id specified"}

        experiment_id = str(task.experiment_id)

        await trace.log_info("Starting OASIS experiment", {
            "experiment_id": experiment_id,
        })

        # Log to durable session
        if fork:
            await ds.append_event(
                db,
                session_id=task.id,
                fork_id=fork.id,
                event_type=ds.DurableSessionEventTypes.STEP_STARTED,
                actor_type="worker",
                actor_id=self.worker_id,
                idempotency_key=f"experiment_start:{task.id}",
                payload={"experiment_id": experiment_id},
            )
            await db.commit()

        service_url = settings.OASIS_SIMULATION_SERVICE_URL
        if service_url:
            try:
                async with httpx.AsyncClient(timeout=900.0) as client:
                    response = await client.post(
                        f"{service_url}/simulate",
                        json={
                            "experiment_id": experiment_id,
                            "trigger_source": "growth_worker",
                        },
                    )
                    response.raise_for_status()
                    payload = response.json()
                result = payload.get("result", {})
            except Exception as exc:
                await trace.log_warning("Simulation service failed, falling back", {
                    "error": str(exc),
                })
                result = await run_oasis_experiment(task.experiment_id)
        else:
            result = await run_oasis_experiment(task.experiment_id)

        await trace.log_info("Experiment completed", {
            "success": "error" not in result,
        })

        error_message = result.get("error") if isinstance(result, dict) else None

        return {
            "success": not bool(error_message),
            "error": error_message,
            "result": result,
        }

    async def _complete_task(self, db: AsyncSession, task: GrowthWorkerTask, result: Dict[str, Any]):
        """Mark a task as completed."""
        # Respect external cancellation/failure decisions.
        await db.refresh(task)
        if task.status in {GrowthTaskStatus.CANCELLED.value, GrowthTaskStatus.FAILED.value}:
            logger.warning(
                "Skipping completion for task %s because status is already %s",
                task.id,
                task.status,
            )
            return

        task.status = GrowthTaskStatus.COMPLETED.value
        task.completed_at = datetime.utcnow()
        task.last_error = None
        raw_artifact_id = result.get("artifact_id") if isinstance(result, dict) else None
        if raw_artifact_id:
            try:
                task.artifact_id = UUID(str(raw_artifact_id))
            except Exception:
                logger.warning(
                    "Ignoring invalid artifact_id in growth task result",
                    extra={"task_id": str(task.id), "artifact_id": raw_artifact_id},
                )
        existing_result = dict(task.result or {})
        merged_result = dict(existing_result)
        incoming = dict(result or {})

        for key, value in incoming.items():
            if key in {"recording_urls", "history"}:
                if isinstance(value, list) and value:
                    merged_result[key] = value
                elif key not in merged_result:
                    merged_result[key] = value
                continue
            merged_result[key] = value

        merged_result.pop("progress", None)
        task.result = merged_result
        task.signals_captured = result.get("signals_captured", 0)
        task.lease_id = None
        task.leased_by = None
        task.lease_expires_at = None

        await db.commit()

        # Best-effort sync COMPLETED -> approved in Ops feed.
        try:
            from app.services.growth_ops_task_sync import ensure_growth_ops_task

            raw_bp = (task.config or {}).get("business_profile_id")
            bp_id = UUID(str(raw_bp)) if raw_bp else None
            ops_task_id = await ensure_growth_ops_task(
                db,
                business_profile_id=bp_id,
                growth_worker_task_id=task.id,
                growth_task_type=task.task_type,
                growth_status=task.status,
                platform=task.platform,
                prompt_name=task.prompt_name,
                topic_id=task.topic_id,
                lead_id=task.lead_id,
                signal_id=task.signal_id,
                experiment_id=task.experiment_id,
                config=task.config or {},
            )
            if ops_task_id:
                task.config = {**(task.config or {}), "ops_task_id": str(ops_task_id)}
            await db.commit()
        except Exception:
            pass

    async def _release_task(
        self,
        db: AsyncSession,
        task: GrowthWorkerTask,
        error: str,
        recoverable: bool = True
    ):
        """Release a task back to pending or mark as failed."""
        task.last_error = error
        task.lease_id = None
        task.leased_by = None
        task.lease_expires_at = None

        if not recoverable or task.attempt_count >= task.max_attempts:
            task.status = GrowthTaskStatus.FAILED.value
            task.completed_at = datetime.utcnow()
            logger.warning(f"Task {task.id} permanently failed after {task.attempt_count} attempts: {error}")
        else:
            task.status = GrowthTaskStatus.PENDING.value
            logger.info(f"Task {task.id} released for retry (attempt {task.attempt_count}/{task.max_attempts})")

        await db.commit()

        # Best-effort sync PENDING/FAILED in Ops feed.
        try:
            from app.services.growth_ops_task_sync import ensure_growth_ops_task

            raw_bp = (task.config or {}).get("business_profile_id")
            bp_id = UUID(str(raw_bp)) if raw_bp else None
            ops_task_id = await ensure_growth_ops_task(
                db,
                business_profile_id=bp_id,
                growth_worker_task_id=task.id,
                growth_task_type=task.task_type,
                growth_status=task.status,
                platform=task.platform,
                prompt_name=task.prompt_name,
                topic_id=task.topic_id,
                lead_id=task.lead_id,
                signal_id=task.signal_id,
                experiment_id=task.experiment_id,
                config=task.config or {},
            )
            if ops_task_id:
                task.config = {**(task.config or {}), "ops_task_id": str(ops_task_id)}
            await db.commit()
        except Exception:
            pass


# =============================================================================
# TASK CREATION HELPERS
# =============================================================================

async def create_radar_scan_tasks(
    topic_ids: Optional[List[UUID]] = None,
    platforms: Optional[List[str]] = None,
    business_profile_id: Optional[UUID] = None,
) -> List[UUID]:
    """
    Create radar scan tasks for topics.

    This replaces direct execution with task queue creation.
    Returns list of created task IDs.
    """
    from app.services.growth_prompt_loader import GrowthPromptTemplateError, get_prompt_loader

    def _normalize_platform(value: Optional[str]) -> Optional[str]:
        if not value:
            return None
        normalized = str(value).strip().lower()
        return normalized or None

    def _normalize_string_list(values: Any) -> List[str]:
        if not values:
            return []
        if isinstance(values, str):
            raw_items: List[Any] = [values]
        elif isinstance(values, list):
            raw_items = values
        else:
            return []

        normalized: List[str] = []
        for item in raw_items:
            if not isinstance(item, str):
                continue
            cleaned = item.strip()
            if cleaned:
                normalized.append(cleaned)
        return normalized

    def _is_sane_keyword(value: str) -> bool:
        keyword = value.strip()
        lowered = keyword.lower()
        return (
            bool(keyword)
            and len(keyword) <= 120
            and any(ch.isalnum() for ch in keyword)
            and not lowered.startswith(("http://", "https://"))
        )

    def _normalize_linkedin_groups(values: Any) -> List[Dict[str, Any]]:
        if not isinstance(values, list):
            return []

        groups: List[Dict[str, Any]] = []
        for raw in values:
            if isinstance(raw, dict):
                group_name = str(raw.get("name", "")).strip()
                group_url = str(raw.get("url", "")).strip() if raw.get("url") else ""
                if not group_name:
                    continue
                group_obj: Dict[str, Any] = {"name": group_name}
                if group_url:
                    group_obj["url"] = group_url
                groups.append(group_obj)
            elif isinstance(raw, str):
                group_name = raw.strip()
                if group_name:
                    groups.append({"name": group_name})
        return groups

    def _normalize_lookback_window(value: Optional[str]) -> str:
        raw = str(value or "").strip().lower()
        if raw in {"24h", "3d", "7d", "30d"}:
            return raw
        return "30d"

    def _normalize_people_filters(values: Any) -> List[str]:
        allowed = {"all", "web_search", "linkedin", "other"}
        normalized: List[str] = []
        for raw in _normalize_string_list(values):
            value = raw.strip().lower().replace(" ", "_")
            if value in allowed and value not in normalized:
                normalized.append(value)
        if not normalized:
            return ["all"]
        if "all" in normalized:
            return ["all"]
        return normalized

    def _normalize_exa_max_results(value: Any) -> int:
        try:
            parsed = int(value)
        except Exception:
            return 10
        return max(1, min(parsed, 25))

    def _normalize_substack_publication(value: str) -> str:
        cleaned = str(value or "").strip().lower()
        if not cleaned:
            return ""
        if cleaned.startswith("http://"):
            cleaned = cleaned[len("http://"):]
        elif cleaned.startswith("https://"):
            cleaned = cleaned[len("https://"):]
        cleaned = cleaned.split("/")[0].strip()
        if cleaned.endswith(".substack.com"):
            cleaned = cleaned[:-len(".substack.com")]
        return cleaned.strip(".")

    def _lookback_days(lookback_window: str) -> int:
        if lookback_window == "24h":
            return 1
        if lookback_window == "3d":
            return 3
        if lookback_window == "7d":
            return 7
        return 30

    def _lookback_label(lookback_window: str) -> str:
        if lookback_window == "24h":
            return "last 24 hours"
        if lookback_window == "3d":
            return "last 3 days"
        if lookback_window == "7d":
            return "last 7 days"
        return "last 30 days"

    def _reddit_time_param(lookback_window: str) -> str:
        if lookback_window == "24h":
            return "day"
        if lookback_window in {"3d", "7d"}:
            return "week"
        return "month"

    def _log_task_skip(topic: GrowthTopic, platform: Optional[str], reason: str, **details: Any) -> None:
        payload: Dict[str, Any] = {
            "topic_id": str(topic.id),
            "topic_name": topic.name,
            "topic_platform": _normalize_platform(topic.platform),
            "platform": platform,
            "reason": reason,
        }
        if details:
            payload["details"] = details
        logger.warning("Skipping radar task creation: %s", payload)

    async with get_async_session() as db:
        query = select(GrowthTopic).where(GrowthTopic.is_active.is_(True))
        if business_profile_id:
            query = query.where(GrowthTopic.business_profile_id == business_profile_id)
        if topic_ids:
            query = query.where(GrowthTopic.id.in_(topic_ids))

        result = await db.execute(query)
        topics = result.scalars().all()

        if not topics:
            logger.warning("No active topics found for radar scan")
            return []

        requested_platforms = {
            p for p in (_normalize_platform(p) for p in (platforms or [])) if p
        }

        created_task_ids: List[UUID] = []
        loader = get_prompt_loader()

        async def _create_task(
            topic: GrowthTopic,
            platform: str,
            prompt_name: str,
            config: Dict[str, Any],
        ) -> None:
            task = GrowthWorkerTask(
                business_profile_id=business_profile_id or topic.business_profile_id,
                task_type=GrowthTaskType.RADAR_SCAN.value,
                topic_id=topic.id,
                platform=platform,
                prompt_name=prompt_name,
                config={
                    **config,
                    "business_profile_id": str(business_profile_id) if business_profile_id else None,
                },
                priority=1,
                max_attempts=3,
            )
            db.add(task)
            await db.flush()

            if business_profile_id:
                from app.services.growth_ops_task_sync import ensure_growth_ops_task

                ops_task_id = await ensure_growth_ops_task(
                    db,
                    business_profile_id=business_profile_id,
                    growth_worker_task_id=task.id,
                    growth_task_type=task.task_type,
                    growth_status=task.status,
                    platform=task.platform,
                    prompt_name=task.prompt_name,
                    topic_id=task.topic_id,
                    config=task.config or {},
                )
                if ops_task_id:
                    task.config = {**(task.config or {}), "ops_task_id": str(ops_task_id)}

            created_task_ids.append(task.id)

        for topic in topics:
            topic_platform = _normalize_platform(topic.platform)
            lookback_window = _normalize_lookback_window(getattr(topic, "lookback_window", None))
            lookback_days = _lookback_days(lookback_window)
            lookback_label = _lookback_label(lookback_window)
            reddit_time = _reddit_time_param(lookback_window)
            if not topic_platform:
                _log_task_skip(topic, None, "missing_topic_platform")
                continue

            topic_platforms = {topic_platform}
            selected_platforms = (
                sorted(topic_platforms & requested_platforms)
                if requested_platforms
                else sorted(topic_platforms)
            )

            if not selected_platforms:
                _log_task_skip(
                    topic,
                    topic_platform,
                    "platform_not_selected_for_topic",
                    requested_platforms=sorted(requested_platforms),
                )
                continue

            for platform in selected_platforms:
                if platform == "reddit":
                    subreddits = _normalize_string_list(topic.subreddits)
                    keywords = [k for k in _normalize_string_list(topic.keywords) if _is_sane_keyword(k)]

                    if not subreddits:
                        _log_task_skip(topic, platform, "missing_subreddits")
                        continue
                    if not keywords:
                        _log_task_skip(topic, platform, "missing_keywords")
                        continue

                    # Auto-expand subreddits via reddit_graph
                    if len(subreddits) < 5:
                        try:
                            from app.services.reddit_graph import get_reddit_graph
                            graph = await get_reddit_graph()
                            suggestions = graph.suggest_for_topic(
                                keywords, existing_subreddits=subreddits, max_results=5,
                            )
                            existing_lower = {s.lower() for s in subreddits}
                            for suggestion in suggestions:
                                name = str(suggestion.get("name", "")).strip()
                                if name and name.lower() not in existing_lower:
                                    subreddits.append(name)
                                    existing_lower.add(name.lower())
                        except Exception:
                            pass

                    for subreddit in subreddits[:10]:
                        for keyword in keywords:
                            prompt_obj = loader.get_prompt(
                                "reddit",
                                "signal_search",
                                subreddit=subreddit,
                                keyword=keyword,
                                lookback_reddit=reddit_time,
                                lookback_label=lookback_label,
                            )

                            await _create_task(
                                topic=topic,
                                platform=platform,
                                prompt_name=f"radar_reddit_{subreddit}_{keyword[:15]}",
                                config={
                                    "prompt": prompt_obj.prompt,
                                    # Reddit frequently blocks anonymous automation; prefer
                                    # authenticated context when available.
                                    "use_auth": True,
                                    "subreddit": subreddit,
                                    "keyword": keyword,
                                    "lookback_window": lookback_window,
                                    "lookback_days": lookback_days,
                                },
                            )

                elif platform == "hackernews":
                    keywords = [k for k in _normalize_string_list(topic.keywords) if _is_sane_keyword(k)]
                    if not keywords:
                        _log_task_skip(topic, platform, "missing_keywords")
                        continue

                    for keyword in keywords:
                        prompt_obj = loader.get_prompt("hackernews", "signal_search", keyword=keyword)

                        await _create_task(
                            topic=topic,
                            platform=platform,
                            prompt_name=f"radar_hn_{keyword[:20]}",
                            config={
                                "prompt": prompt_obj.prompt,
                                "use_auth": prompt_obj.requires_auth,
                                "keyword": keyword,
                                "lookback_window": lookback_window,
                                "lookback_days": lookback_days,
                            },
                        )

                elif platform == "linkedin":
                    linkedin_keywords = [
                        k for k in _normalize_string_list(topic.linkedin_keywords) if _is_sane_keyword(k)
                    ]
                    keyword_source = "linkedin_keywords"
                    if not linkedin_keywords:
                        raise GrowthPromptTemplateError(
                            "missing_linkedin_keywords",
                            (
                                f"Missing linkedin_keywords for topic '{topic.name}' "
                                f"({topic.id}) while creating LinkedIn radar tasks."
                            ),
                        )

                    linkedin_groups = _normalize_linkedin_groups(topic.linkedin_groups)

                    if linkedin_groups:
                        for group in linkedin_groups:
                            group_name = group.get("name", "")
                            for keyword in linkedin_keywords:
                                prompt_obj = loader.get_prompt(
                                    "linkedin",
                                    "signal_search",
                                    group_name=group_name,
                                    keyword=keyword,
                                    lookback_label=lookback_label,
                                )

                                await _create_task(
                                    topic=topic,
                                    platform=platform,
                                    prompt_name=f"radar_li_{group_name[:15]}_{keyword[:10]}",
                                    config={
                                        "prompt": prompt_obj.prompt,
                                        "use_auth": True,
                                        "group": group,
                                        "keyword": keyword,
                                        "keyword_source": keyword_source,
                                        "lookback_window": lookback_window,
                                        "lookback_days": lookback_days,
                                    },
                                )
                    else:
                        for keyword in linkedin_keywords:
                            prompt_obj = loader.get_prompt(
                                "linkedin",
                                "signal_search",
                                keyword=keyword,
                                lookback_label=lookback_label,
                            )

                            await _create_task(
                                topic=topic,
                                platform=platform,
                                prompt_name=f"radar_li_{keyword[:20]}",
                                config={
                                    "prompt": prompt_obj.prompt,
                                    "use_auth": True,
                                    "keyword": keyword,
                                    "keyword_source": keyword_source,
                                    "lookback_window": lookback_window,
                                    "lookback_days": lookback_days,
                                },
                            )
                elif platform == "twitter":
                    keywords = [k for k in _normalize_string_list(topic.keywords) if _is_sane_keyword(k)]
                    hashtags = [
                        tag.lstrip("#")
                        for tag in _normalize_string_list(topic.twitter_hashtags)
                        if tag.lstrip("#")
                    ]
                    if not keywords and not hashtags:
                        _log_task_skip(topic, platform, "missing_keywords_and_hashtags")
                        continue

                    hashtags_param = " ".join(f"#{tag}" for tag in hashtags)
                    for keyword in keywords:
                        prompt_obj = loader.get_prompt(
                            "twitter",
                            "signal_search",
                            keyword=keyword,
                            hashtags=hashtags_param,
                        )

                        await _create_task(
                            topic=topic,
                            platform=platform,
                            prompt_name=f"radar_twitter_{keyword[:20]}",
                            config={
                                "prompt": prompt_obj.prompt,
                                "use_auth": True,
                                "keyword": keyword,
                                "hashtags": hashtags,
                                "lookback_window": lookback_window,
                                "lookback_days": lookback_days,
                            },
                        )

                    if not keywords:
                        for hashtag in hashtags:
                            prompt_obj = loader.get_prompt(
                                "twitter",
                                "hashtag_search",
                                hashtag=hashtag,
                            )

                            await _create_task(
                                topic=topic,
                                platform=platform,
                                prompt_name=f"radar_twitter_tag_{hashtag[:20]}",
                                config={
                                    "prompt": prompt_obj.prompt,
                                    "use_auth": True,
                                    "keyword": hashtag,
                                    "hashtags": [hashtag],
                                    "lookback_window": lookback_window,
                                    "lookback_days": lookback_days,
                                },
                            )
                elif platform == "instagram":
                    hashtags = [
                        tag.lstrip("#")
                        for tag in _normalize_string_list(topic.twitter_hashtags)
                        if tag.lstrip("#")
                    ]
                    if not hashtags:
                        hashtags = [
                            keyword.replace(" ", "")
                            for keyword in _normalize_string_list(topic.keywords)
                            if _is_sane_keyword(keyword)
                        ]
                    if not hashtags:
                        _log_task_skip(topic, platform, "missing_hashtags_or_keywords")
                        continue

                    for hashtag in hashtags:
                        prompt_obj = loader.get_prompt(
                            "instagram",
                            "hashtag_search",
                            hashtag=hashtag,
                        )

                        await _create_task(
                            topic=topic,
                            platform=platform,
                            prompt_name=f"radar_instagram_{hashtag[:20]}",
                            config={
                                "prompt": prompt_obj.prompt,
                                "use_auth": True,
                                "keyword": hashtag,
                                "hashtags": [hashtag],
                                "lookback_window": lookback_window,
                                "lookback_days": lookback_days,
                            },
                        )
                elif platform == "producthunt":
                    keywords = [k for k in _normalize_string_list(topic.keywords) if _is_sane_keyword(k)]
                    if not keywords:
                        _log_task_skip(topic, platform, "missing_keywords")
                        continue

                    for keyword in keywords:
                        prompt_obj = loader.get_prompt(
                            "producthunt",
                            "signal_search",
                            keyword=keyword,
                            category="saas",
                        )

                        await _create_task(
                            topic=topic,
                            platform=platform,
                            prompt_name=f"radar_producthunt_{keyword[:20]}",
                            config={
                                "prompt": prompt_obj.prompt,
                                "use_auth": False,
                                "keyword": keyword,
                                "lookback_window": lookback_window,
                                "lookback_days": lookback_days,
                            },
                        )
                elif platform == "substack":
                    keywords = [k for k in _normalize_string_list(topic.keywords) if _is_sane_keyword(k)]
                    if not keywords:
                        _log_task_skip(topic, platform, "missing_keywords")
                        continue

                    raw_publications = _normalize_string_list(getattr(topic, "substack_publications", None))
                    if not raw_publications:
                        # Backward-compatible fallback: older UI stores "communities" in subreddits.
                        raw_publications = _normalize_string_list(topic.subreddits)
                    publications = [
                        pub for pub in (_normalize_substack_publication(item) for item in raw_publications) if pub
                    ]

                    if publications:
                        for publication in publications:
                            for keyword in keywords:
                                prompt_obj = loader.get_prompt(
                                    "substack",
                                    "publication_search",
                                    publication=publication,
                                    keyword=keyword,
                                )

                                await _create_task(
                                    topic=topic,
                                    platform=platform,
                                    prompt_name=f"radar_substack_{publication[:12]}_{keyword[:12]}",
                                    config={
                                        "prompt": prompt_obj.prompt,
                                        "use_auth": False,
                                        "keyword": keyword,
                                        "publication": publication,
                                        "lookback_window": lookback_window,
                                        "lookback_days": lookback_days,
                                    },
                                )
                    else:
                        for keyword in keywords:
                            prompt_obj = loader.get_prompt(
                                "substack",
                                "signal_search",
                                keyword=keyword,
                            )

                            await _create_task(
                                topic=topic,
                                platform=platform,
                                prompt_name=f"radar_substack_{keyword[:20]}",
                                config={
                                    "prompt": prompt_obj.prompt,
                                    "use_auth": False,
                                    "keyword": keyword,
                                    "lookback_window": lookback_window,
                                    "lookback_days": lookback_days,
                                },
                            )
                elif platform == "web_search":
                    keywords = [k for k in _normalize_string_list(topic.keywords) if _is_sane_keyword(k)]
                    if not keywords:
                        _log_task_skip(topic, platform, "missing_keywords")
                        continue

                    people_filters = _normalize_people_filters(getattr(topic, "people_filters", None))
                    selected_filters = ["web_search", "linkedin", "other"] if "all" in people_filters else people_filters
                    exa_max_results = _normalize_exa_max_results(getattr(topic, "exa_max_results", 10))

                    for keyword in keywords:
                        if "web_search" in selected_filters:
                            await _create_task(
                                topic=topic,
                                platform="web_search",
                                prompt_name=f"radar_web_people_{keyword[:20]}",
                                config={
                                    "search_provider": "exa",
                                    "exa_category": "people",
                                    "signal_source": "web_search",
                                    "keyword": keyword,
                                    "people_filter": "web_search",
                                    "search_type": "auto",
                                    "max_results": exa_max_results,
                                    "lookback_window": lookback_window,
                                    "lookback_days": lookback_days,
                                },
                            )

                        if "linkedin" in selected_filters:
                            await _create_task(
                                topic=topic,
                                platform="linkedin",
                                prompt_name=f"radar_web_li_{keyword[:20]}",
                                config={
                                    "search_provider": "exa",
                                    "exa_category": "people",
                                    "signal_source": "linkedin",
                                    "keyword": keyword,
                                    "people_filter": "linkedin",
                                    "search_type": "auto",
                                    "include_domains": ["linkedin.com", "www.linkedin.com"],
                                    "max_results": exa_max_results,
                                    "lookback_window": lookback_window,
                                    "lookback_days": lookback_days,
                                },
                            )

                        if "other" in selected_filters:
                            await _create_task(
                                topic=topic,
                                platform="company",
                                prompt_name=f"radar_web_company_{keyword[:20]}",
                                config={
                                    "search_provider": "exa",
                                    "exa_category": "company",
                                    "signal_source": "company",
                                    "keyword": keyword,
                                    "people_filter": "other",
                                    "search_type": "auto",
                                    "max_results": exa_max_results,
                                    "lookback_window": lookback_window,
                                    "lookback_days": lookback_days,
                                },
                            )
                else:
                    _log_task_skip(topic, platform, "unsupported_platform")

        await db.commit()
        logger.info(
            "Created %s radar scan tasks for %s topics",
            len(created_task_ids),
            len(topics),
        )

        return created_task_ids


async def create_adhoc_radar_search_task(
    *,
    request: Any,
    business_profile_id: UUID,
) -> Dict[str, Any]:
    """Create a durable queued ad hoc radar search task from a shared PlatformSearchRequest-style payload."""
    async with get_async_session() as db:
        platform = str(getattr(request, "platform", "") or "").strip().lower()
        keywords = [str(item).strip() for item in (getattr(request, "keywords", None) or []) if str(item).strip()]
        task = GrowthWorkerTask(
            business_profile_id=business_profile_id,
            task_type=GrowthTaskType.ADHOC_RADAR_SEARCH.value,
            platform=platform or None,
            prompt_name="adhoc_radar_search",
            config={
                "business_profile_id": str(business_profile_id),
                "platform": platform,
                "keywords": keywords,
                "subreddits": [str(item).strip() for item in (getattr(request, "subreddits", None) or []) if str(item).strip()],
                "hashtags": [str(item).strip() for item in (getattr(request, "hashtags", None) or []) if str(item).strip()],
                "publications": [str(item).strip() for item in (getattr(request, "publications", None) or []) if str(item).strip()],
                "substack_publications": [
                    str(item).strip() for item in (getattr(request, "substack_publications", None) or []) if str(item).strip()
                ],
                "linkedin_keywords": [
                    str(item).strip() for item in (getattr(request, "linkedin_keywords", None) or []) if str(item).strip()
                ],
                "lookback_window": str(getattr(request, "lookback_window", "") or "").strip() or None,
                "use_auth": bool(getattr(request, "use_auth", False)),
                "max_results": int(getattr(request, "max_results", 10) or 10),
                "exa_max_results": int(getattr(request, "exa_max_results", 0) or 0) or None,
            },
            priority=1,
            max_attempts=3,
        )
        db.add(task)
        await db.flush()

        try:
            from app.services.growth_ops_task_sync import ensure_growth_ops_task

            ops_task_id = await ensure_growth_ops_task(
                db,
                business_profile_id=business_profile_id,
                growth_worker_task_id=task.id,
                growth_task_type=task.task_type,
                growth_status=task.status,
                platform=task.platform,
                prompt_name=task.prompt_name,
                config=task.config or {},
            )
            if ops_task_id:
                task.config = {**(task.config or {}), "ops_task_id": str(ops_task_id)}
        except Exception:
            pass

        await db.commit()

        return {
            "task_id": task.id,
            "platform": platform,
            "keywords": keywords,
        }


async def create_content_chain_task(
    *,
    request: Any,
    business_profile_id: UUID,
    created_by: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a durable queued Content Skill Graph task."""
    from app.services.growth_content_skill_graph import (
        CONTENT_CHAIN_SKILL_ID,
        normalize_content_platforms,
    )

    topic = str(getattr(request, "topic", "") or "").strip()
    if not topic:
        raise ValueError("topic is required")

    platforms = normalize_content_platforms(getattr(request, "platforms", None))
    async with get_async_session() as db:
        config = {
            "business_profile_id": str(business_profile_id),
            "skill_id": CONTENT_CHAIN_SKILL_ID,
            "topic": topic,
            "angle": str(getattr(request, "angle", "") or "").strip() or None,
            "audience": str(getattr(request, "audience", "") or "").strip() or None,
            "anchor": str(getattr(request, "anchor", "") or "").strip() or None,
            "platforms": platforms,
            "source_title": str(getattr(request, "source_title", "") or "").strip() or None,
            "source_url": str(getattr(request, "source_url", "") or "").strip() or None,
            "source_material": str(getattr(request, "source_material", "") or "").strip() or None,
            "additional_context": str(getattr(request, "additional_context", "") or "").strip() or None,
            "artifact_name": str(getattr(request, "artifact_name", "") or "").strip() or None,
            "simulate": bool(getattr(request, "simulate", True)),
            "created_by": str(created_by or "").strip() or None,
        }
        task = GrowthWorkerTask(
            business_profile_id=business_profile_id,
            task_type=GrowthTaskType.ARTIFACT_GENERATION.value,
            platform="multi_platform",
            prompt_name="content_skill_graph_chain",
            config=config,
            priority=1,
            max_attempts=2,
        )
        db.add(task)
        await db.flush()

        try:
            from app.services.growth_ops_task_sync import ensure_growth_ops_task

            ops_task_id = await ensure_growth_ops_task(
                db,
                business_profile_id=business_profile_id,
                growth_worker_task_id=task.id,
                growth_task_type=task.task_type,
                growth_status=task.status,
                platform=task.platform,
                prompt_name=task.prompt_name,
                config=task.config or {},
            )
            if ops_task_id:
                task.config = {**(task.config or {}), "ops_task_id": str(ops_task_id)}
        except Exception:
            pass

        await db.commit()

        return {
            "task_id": task.id,
            "task_ids": [task.id],
            "topic": topic,
            "platforms": platforms,
            "platform_count": len(platforms),
            "skill_id": CONTENT_CHAIN_SKILL_ID,
        }


async def create_company_research_task(
    *,
    request: Any,
    business_profile_id: UUID,
    created_by: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a durable queued Growth Research task."""
    from app.services.growth_company_research import COMPANY_RESEARCH_SKILL_ID

    query = str(getattr(request, "query", "") or "").strip()
    companies = [str(item).strip() for item in (getattr(request, "companies", None) or []) if str(item).strip()]
    target_urls = [
        str(item).strip()
        for item in (
            getattr(request, "target_urls", None)
            or getattr(request, "targetUrls", None)
            or []
        )
        if str(item).strip()
    ]
    if not query and not companies and not target_urls:
        raise ValueError("Research query, companies, or target URLs are required")

    max_results = max(1, min(int(getattr(request, "max_results", None) or getattr(request, "maxResults", None) or 50), 50))
    async with get_async_session() as db:
        config = {
            "business_profile_id": str(business_profile_id),
            "skill_id": COMPANY_RESEARCH_SKILL_ID,
            "query": query,
            "companies": companies,
            "target_urls": target_urls,
            "icp_context": str(
                getattr(request, "icp_context", None)
                or getattr(request, "icpContext", None)
                or ""
            ).strip() or None,
            "max_results": max_results,
            "artifact_name": str(
                getattr(request, "artifact_name", None)
                or getattr(request, "artifactName", None)
                or ""
            ).strip() or None,
            "use_browser": bool(getattr(request, "use_browser", getattr(request, "useBrowser", True))),
            "browser_enrichment_limit": max(
                0,
                min(
                    int(
                        getattr(request, "browser_enrichment_limit", None)
                        or getattr(request, "browserEnrichmentLimit", None)
                        or 5
                    ),
                    10,
                ),
            ),
            "browser_timeout_seconds": max(
                15,
                min(
                    int(
                        getattr(request, "browser_timeout_seconds", None)
                        or getattr(request, "browserTimeoutSeconds", None)
                        or 90
                    ),
                    300,
                ),
            ),
            "created_by": str(created_by or "").strip() or None,
        }
        task = GrowthWorkerTask(
            business_profile_id=business_profile_id,
            task_type=GrowthTaskType.COMPANY_RESEARCH.value,
            platform="signal",
            prompt_name="growth_research",
            config=config,
            priority=1,
            max_attempts=2,
        )
        db.add(task)
        await db.flush()

        try:
            from app.services.growth_ops_task_sync import ensure_growth_ops_task

            ops_task_id = await ensure_growth_ops_task(
                db,
                business_profile_id=business_profile_id,
                growth_worker_task_id=task.id,
                growth_task_type=task.task_type,
                growth_status=task.status,
                platform=task.platform,
                prompt_name=task.prompt_name,
                config=task.config or {},
            )
            if ops_task_id:
                task.config = {**(task.config or {}), "ops_task_id": str(ops_task_id)}
        except Exception:
            pass

        await db.commit()

        return {
            "task_id": task.id,
            "task_ids": [task.id],
            "query": query,
            "companies": companies,
            "target_urls": target_urls,
            "max_results": max_results,
            "skill_id": COMPANY_RESEARCH_SKILL_ID,
        }


async def create_lead_enrichment_task(lead_id: UUID, priority: int = 0, business_profile_id: Optional[UUID] = None) -> UUID:
    """Create a lead enrichment task."""
    async with get_async_session() as db:
        resolved_business_profile_id = business_profile_id
        if resolved_business_profile_id is None:
            lead_result = await db.execute(
                select(GrowthLead.business_profile_id).where(GrowthLead.id == lead_id)
            )
            resolved_business_profile_id = lead_result.scalar_one_or_none()

        task = GrowthWorkerTask(
            business_profile_id=resolved_business_profile_id,
            task_type=GrowthTaskType.LEAD_ENRICHMENT.value,
            lead_id=lead_id,
            priority=priority,
            max_attempts=3,
            config={"business_profile_id": str(resolved_business_profile_id)} if resolved_business_profile_id else {},
        )
        db.add(task)
        await db.flush()
        if resolved_business_profile_id:
            from app.services.growth_ops_task_sync import ensure_growth_ops_task
            ops_task_id = await ensure_growth_ops_task(
                db,
                business_profile_id=resolved_business_profile_id,
                growth_worker_task_id=task.id,
                growth_task_type=task.task_type,
                growth_status=task.status,
                lead_id=task.lead_id,
                config=task.config or {},
            )
            if ops_task_id:
                task.config = {**(task.config or {}), "ops_task_id": str(ops_task_id)}
        await db.commit()

        logger.info(f"Created lead enrichment task {task.id} for lead {lead_id}")
        return task.id


async def create_experiment_task(experiment_id: UUID, priority: int = 0, business_profile_id: Optional[UUID] = None) -> UUID:
    """Create an experiment run task."""
    async with get_async_session() as db:
        resolved_business_profile_id = business_profile_id
        if resolved_business_profile_id is None:
            experiment_result = await db.execute(
                select(GrowthExperiment.business_profile_id).where(GrowthExperiment.id == experiment_id)
            )
            resolved_business_profile_id = experiment_result.scalar_one_or_none()

        task = GrowthWorkerTask(
            business_profile_id=resolved_business_profile_id,
            task_type=GrowthTaskType.EXPERIMENT_RUN.value,
            experiment_id=experiment_id,
            priority=priority,
            max_attempts=2,  # Experiments are expensive, fewer retries
            config={"business_profile_id": str(resolved_business_profile_id)} if resolved_business_profile_id else {},
        )
        db.add(task)
        await db.flush()
        if resolved_business_profile_id:
            from app.services.growth_ops_task_sync import ensure_growth_ops_task
            ops_task_id = await ensure_growth_ops_task(
                db,
                business_profile_id=resolved_business_profile_id,
                growth_worker_task_id=task.id,
                growth_task_type=task.task_type,
                growth_status=task.status,
                experiment_id=task.experiment_id,
                config=task.config or {},
            )
            if ops_task_id:
                task.config = {**(task.config or {}), "ops_task_id": str(ops_task_id)}
        await db.commit()

        logger.info(f"Created experiment task {task.id} for experiment {experiment_id}")
        return task.id


# =============================================================================
# WORKER STATUS HELPERS
# =============================================================================

def get_worker_status() -> Dict[str, Any]:
    """Get current growth worker status."""
    return {
        "orchestrator": "growth_worker_executor",
        "running": GROWTH_WORKER_RUNNING,
        "heartbeat": GROWTH_WORKER_HEARTBEAT.isoformat() if GROWTH_WORKER_HEARTBEAT else None,
        "last_error": GROWTH_WORKER_LAST_ERROR,
        "tasks_processed": GROWTH_WORKER_TASKS_PROCESSED,
        "tasks_failed": GROWTH_WORKER_TASKS_FAILED,
        "max_parallel": MAX_PARALLEL_TASKS,
        "lease_batch_size": LEASE_BATCH_SIZE,
        "lease_duration_seconds": LEASE_DURATION_SECONDS,
    }


async def get_task_queue_stats(business_profile_id: UUID | None = None) -> Dict[str, Any]:
    """Get growth task queue statistics."""
    async with get_async_session() as db:
        # Count by status
        from sqlalchemy import func

        base_status_query = select(
            GrowthWorkerTask.status,
            func.count(GrowthWorkerTask.id)
        )
        if business_profile_id is not None:
            base_status_query = base_status_query.where(
                GrowthWorkerTask.business_profile_id == business_profile_id
            )

        result = await db.execute(
            base_status_query.group_by(GrowthWorkerTask.status)
        )
        status_counts = dict(result.fetchall())

        # Count by type
        pending_query = select(
            GrowthWorkerTask.task_type,
            func.count(GrowthWorkerTask.id)
        ).where(GrowthWorkerTask.status == GrowthTaskStatus.PENDING.value)
        if business_profile_id is not None:
            pending_query = pending_query.where(
                GrowthWorkerTask.business_profile_id == business_profile_id
            )

        result = await db.execute(
            pending_query.group_by(GrowthWorkerTask.task_type)
        )
        pending_by_type = dict(result.fetchall())

        return {
            "by_status": status_counts,
            "pending_by_type": pending_by_type,
            "total_pending": status_counts.get(GrowthTaskStatus.PENDING.value, 0),
            "total_running": status_counts.get(GrowthTaskStatus.LEASED.value, 0) +
                           status_counts.get(GrowthTaskStatus.RUNNING.value, 0),
        }


# =============================================================================
# SINGLETON WORKER INSTANCE
# =============================================================================

_growth_worker_instance: Optional[GrowthWorkerExecutor] = None
_growth_worker_task: Optional[asyncio.Task] = None


def _get_growth_worker_state_lock() -> asyncio.Lock:
    global _growth_worker_state_lock
    if _growth_worker_state_lock is None:
        _growth_worker_state_lock = asyncio.Lock()
    return _growth_worker_state_lock


def _is_growth_worker_task_alive() -> bool:
    return _growth_worker_task is not None and not _growth_worker_task.done()


async def start_growth_worker() -> GrowthWorkerExecutor:
    """Start the growth worker if not already running."""
    global _growth_worker_instance, _growth_worker_task
    async with _get_growth_worker_state_lock():
        # If the worker loop task is alive, treat worker as already running
        # even if .running has not flipped to True yet.
        if _is_growth_worker_task_alive():
            logger.info("Growth worker already running")
            if _growth_worker_instance is None:
                _growth_worker_instance = GrowthWorkerExecutor()
            return _growth_worker_instance

        # Clean up completed loop task from a prior run.
        if _growth_worker_task and _growth_worker_task.done():
            try:
                _growth_worker_task.result()
            except asyncio.CancelledError:
                pass
            except Exception as e:
                logger.warning(f"Previous growth worker task exited with error: {e}")
            finally:
                _growth_worker_task = None
                _growth_worker_instance = None

        _growth_worker_instance = GrowthWorkerExecutor()
        _growth_worker_task = asyncio.create_task(
            _growth_worker_instance.run_loop(),
            name="growth-worker-run-loop",
        )

        logger.info("Growth worker started")
        return _growth_worker_instance


async def stop_growth_worker():
    """Stop the growth worker."""
    global _growth_worker_instance, _growth_worker_task
    async with _get_growth_worker_state_lock():
        if _growth_worker_instance:
            await _growth_worker_instance.stop()

        if _growth_worker_task:
            _growth_worker_task.cancel()
            try:
                await _growth_worker_task
            except asyncio.CancelledError:
                pass

        _growth_worker_instance = None
        _growth_worker_task = None

        global GROWTH_WORKER_RUNNING
        GROWTH_WORKER_RUNNING = False

        logger.info("Growth worker stopped")
