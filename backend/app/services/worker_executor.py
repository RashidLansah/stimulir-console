"""
Backend Worker Executor Service

This worker does RESEARCH and CONTEXT GATHERING, NOT task approval.

DOES:
- Poll /lease-task to acquire low-confidence tasks
- Gather context via browser-use or API
- Update confidence_score based on research
- Return task to PENDING for human review

DOES NOT:
- Approve or complete tasks (humans do that)
- Run in the extension
- Make final decisions on task categorization
"""
import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional, Dict, Any
from uuid import UUID
import uuid
import httpx

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_, or_, update, func

from app.core.database import get_async_session
from app.core.config import settings
from app.models.task import Task, TaskStatus, TaskType, SourceStatus
from app.models.browser_context import BrowserContextRequest, BrowserContextRequestStatus
from app.models.notification import NotificationType, NotificationPriority
from app.models.context import ContextRequest, ContextType, ContextRequestStatus
from app.services.research_prompts import (
    get_research_prompts,
    get_research_prompts_async,
    aggregate_research_results,
    get_all_required_domains,
)
from app.services.graduation import graduate_to_reconciliation
from app.services.confidence_scale import normalize_confidence_to_percent
from app.api.v1.notifications import notify_profile_members
from app.services import durable_sessions as ds

logger = logging.getLogger(__name__)

WORKER_RUNNING = False
WORKER_HEARTBEAT: Optional[datetime] = None
WORKER_LAST_ERROR: Optional[str] = None

# Configuration
POLL_INTERVAL_SECONDS = 5  # Poll frequently; tasks are long-running so this is low overhead
CONTEXT_WAIT_TIMEOUT_SECONDS = 300  # 5 minutes
LEASE_DURATION_SECONDS = 600  # 10 minutes - browser tasks can take a while
# Max tasks to run concurrently in legacy mode (ignored when CHOREO_ENABLED=True)
LEGACY_MAX_CONCURRENT = 3

# Leader election lock ID (PostgreSQL advisory lock)
# This ensures only ONE WorkerExecutor instance runs across all uvicorn workers
WORKER_LEADER_LOCK_ID = 123456789  # Arbitrary unique ID for research worker

# Domain mapping by task type - these domains are needed for browser mode execution
TASK_DOMAIN_MAP = {
    'email': ['.google.com', '.outlook.com'],
    'calendar': ['.google.com', '.outlook.com'],
    'slack_message': ['.slack.com'],
    'teams_message': ['.microsoft.com'],
    'bank_transaction': ['.xero.com', '.quickbooks.com', '.google.com'],  # Need browser for categorization research
    'invoice': ['.xero.com', '.quickbooks.com', '.google.com'],
    'expense': ['.xero.com', '.quickbooks.com', '.google.com'],
    'reconciliation': ['.xero.com', '.quickbooks.com'],
}

# Confidence threshold below which we use browser mode for additional research
# Confidence is stored on a 0–100 scale across the app (see tasks.py, seed data, UI).
# Tasks below this threshold are queued for research.
LOW_CONFIDENCE_THRESHOLD = 50


class WorkerExecutor:
    """
    Backend worker that leases and executes tasks.

    This is the sole executor of tasks. The extension only provides context
    when requested - it does not execute tasks.
    """

    def __init__(self, worker_id: Optional[str] = None, business_profile_id: Optional[UUID] = None):
        self.worker_id = worker_id or f"backend-worker-{uuid.uuid4().hex[:8]}"
        self.business_profile_id = business_profile_id
        self.running = False
        self._current_task: Optional[Task] = None
        self._last_cleanup_at: Optional[datetime] = None
        self._active_tasks: set[asyncio.Task] = set()
        self._semaphore: asyncio.Semaphore = asyncio.Semaphore(LEGACY_MAX_CONCURRENT)

    async def run_loop(self):
        """Main worker loop that continuously processes tasks."""
        global WORKER_RUNNING, WORKER_HEARTBEAT

        # Leader election: acquire and HOLD advisory lock for entire worker lifecycle
        # pg_advisory_lock is session-level - released when connection closes
        # So we keep one connection open for the lock while using separate sessions for work
        from app.core.database import engine
        from sqlalchemy.ext.asyncio import AsyncSession
        from sqlalchemy.orm import sessionmaker

        async_session_factory = sessionmaker(
            engine, class_=AsyncSession, expire_on_commit=False
        )

        # Create a dedicated session for holding the advisory lock
        lock_session = async_session_factory()
        try:
            # Try to acquire the advisory lock (non-blocking)
            result = await lock_session.execute(
                select(func.pg_try_advisory_lock(WORKER_LEADER_LOCK_ID))
            )
            acquired = result.scalar()

            if not acquired:
                logger.info(f"Worker {self.worker_id} not elected as leader, another instance is running. Exiting.")
                await lock_session.close()
                return

            logger.info(f"Worker {self.worker_id} elected as leader, acquired advisory lock")

            # Main worker loop - runs while holding the advisory lock
            self.running = True
            WORKER_RUNNING = True
            WORKER_HEARTBEAT = datetime.utcnow()
            logger.info(f"Worker {self.worker_id} starting for profile {self.business_profile_id}")

            # Check browser service availability at startup
            browser_ok = await self._check_browser_service()
            if not browser_ok:
                logger.error(
                    "Browser service not available! Research Worker requires the browser-service container.\n"
                    "Start it with: docker-compose up browser-service\n"
                    "Or set BROWSER_SERVICE_URL to a running browser-use instance."
                )
                # Continue anyway - will retry on each task and create proper notifications
                logger.warning("Worker will continue but browser mode tasks will fail until service is available.")

            while self.running:
                try:
                    await self._cleanup_stale_leases_if_due()

                    # Fan out: spawn up to LEGACY_MAX_CONCURRENT concurrent task slots.
                    # Each slot acquires the semaphore, leases one task, and runs it
                    # as a background asyncio.Task so the poll loop stays unblocked.
                    slots_available = LEGACY_MAX_CONCURRENT - len(self._active_tasks)
                    for _ in range(max(0, slots_available)):
                        t = asyncio.create_task(self._run_one_task_slot())
                        self._active_tasks.add(t)
                        t.add_done_callback(self._active_tasks.discard)

                except Exception as e:
                    global WORKER_LAST_ERROR
                    WORKER_LAST_ERROR = str(e)
                    logger.exception(f"Error in worker loop: {e}")

                WORKER_HEARTBEAT = datetime.utcnow()
                await asyncio.sleep(POLL_INTERVAL_SECONDS)

            WORKER_RUNNING = False
            logger.info(f"Worker {self.worker_id} stopped")

        finally:
            # Release the advisory lock by closing the dedicated session
            logger.info(f"Worker {self.worker_id} releasing advisory lock")
            await lock_session.close()

    async def _cleanup_stale_leases_if_due(self):
        now = datetime.utcnow()
        if self._last_cleanup_at and (now - self._last_cleanup_at).total_seconds() < 300:
            return
        self._last_cleanup_at = now

        async with get_async_session() as db:
            cutoff = now - timedelta(seconds=LEASE_DURATION_SECONDS * 2)
            # In Choreo mode, the worker queue is:
            #   status='leased' AND lease_id IS NULL
            # so stale leases should be cleared back to queued leased, not pending.
            new_status = TaskStatus.LEASED.value if settings.CHOREO_ENABLED else TaskStatus.PENDING.value
            result = await db.execute(
                update(Task)
                .where(Task.status == TaskStatus.LEASED.value)
                # Only reset tasks that were actively leased by a worker.
                # Queued-for-agent tasks use: status='leased' AND lease_id IS NULL
                # and must not be reset back to pending.
                .where(Task.lease_id != None)
                .where(
                    or_(
                        Task.lease_expires_at == None,
                        Task.lease_expires_at < now,
                        Task.leased_at < cutoff,
                    )
                )
                .values(
                    status=new_status,
                    lease_id=None,
                    leased_by=None,
                    leased_at=None,
                    lease_expires_at=None,
                )
            )
            if result.rowcount:
                await db.commit()
                logger.warning(f"Reset {result.rowcount} stale leased tasks")

    async def _check_browser_service(self) -> bool:
        """Check if browser service is available (LEGACY - not used when CHOREO_ENABLED=true).
        
        This method is part of the legacy WorkerExecutor and is only active when
        CHOREO_ENABLED=false. When choreo is enabled, research uses choreo_worker.py
        which has its own browser service configuration via RESEARCH_BROWSER_SERVICE_URL.
        """
        # Legacy: BROWSER_SERVICE_URL is no longer used
        # Research now uses RESEARCH_BROWSER_SERVICE_URL via choreo_worker
        return True  # Skip service check - choreo handles browser service selection

    async def _run_one_task_slot(self):
        """Acquire the concurrency semaphore, lease one task, execute it, then release."""
        async with self._semaphore:
            try:
                await self._process_next_task()
            except Exception as e:
                global WORKER_LAST_ERROR
                WORKER_LAST_ERROR = str(e)
                logger.exception(f"Error in task slot: {e}")

    async def stop(self):
        """Stop the worker loop gracefully."""
        self.running = False
        if self._current_task:
            # Release the current lease
            await self._fail_task(
                self._current_task,
                reason="worker_shutdown",
                recoverable=True
            )

    async def _process_next_task(self):
        """Attempt to lease and process the next available task."""
        async with get_async_session() as db:
            # Try to lease a task
            task = await self._lease_task(db)
            if not task:
                logger.debug(f"No tasks available for profile {self.business_profile_id}")
                return

            self._current_task = task

            # Determine effective execution mode:
            # - Use browser mode if explicitly set OR if confidence is low and domains are available
            effective_mode = task.execution_mode
            confidence_score = task.confidence_score if task.confidence_score is not None else 0.0
            if confidence_score < LOW_CONFIDENCE_THRESHOLD:
                # Low confidence - check if browser mode could help
                domains = await self._get_required_domains(db, task)
                if domains:
                    effective_mode = "browser"
                    # Update the task's execution_mode in DB for visibility
                    task.execution_mode = "browser"
                    await db.commit()
                    logger.info(
                        f"Switched task {task.id} to browser mode due to low confidence ({confidence_score:.2f})"
                    )

            logger.info(
                f"Leased task {task.id} (type: {task.task_type}, mode: {effective_mode}, confidence: {confidence_score:.2f})"
            )

            # Durable session: create/reuse a fork for this attempt and emit initial events.
            try:
                session_id = task.source_task_id or task.id
                extracted = task.extracted_data or {}
                ds_meta = extracted.get("durable_session", {}) if isinstance(extracted, dict) else {}
                parent_fork_id = None
                if isinstance(ds_meta, dict) and ds_meta.get("last_fork_id"):
                    try:
                        parent_fork_id = UUID(str(ds_meta["last_fork_id"]))
                    except Exception:
                        parent_fork_id = None

                fork = await ds.ensure_active_fork(
                    db,
                    session_id=session_id,
                    parent_fork_id=parent_fork_id,
                    created_by=self.worker_id,
                    reason="lease",
                    metadata={
                        "task_id": str(task.id),
                        "task_type": task.task_type,
                        "attempt_count": task.attempt_count,
                        "lease_id": str(task.lease_id) if task.lease_id else None,
                        "effective_mode": effective_mode,
                    },
                    idempotency_key=f"attempt:{task.attempt_count}",
                )

                extracted.setdefault("durable_session", {})
                extracted["durable_session"] = {
                    **(extracted.get("durable_session") or {}),
                    "session_id": str(session_id),
                    "active_fork_id": str(fork.id),
                    "last_fork_id": str(fork.id),
                    "attempt_count": task.attempt_count,
                }
                task.extracted_data = extracted
                await db.commit()

                await ds.append_event(
                    db,
                    session_id=session_id,
                    fork_id=fork.id,
                    event_type=ds.DurableSessionEventTypes.TASK_LEASED,
                    actor_type="worker",
                    actor_id=self.worker_id,
                    idempotency_key=f"lease:{task.lease_id}",
                    payload={
                        "task_id": str(task.id),
                        "task_type": task.task_type,
                        "attempt_count": task.attempt_count,
                        "lease_id": str(task.lease_id) if task.lease_id else None,
                        "confidence_score": task.confidence_score,
                        "execution_mode": effective_mode,
                    },
                )
                await ds.append_event(
                    db,
                    session_id=session_id,
                    fork_id=fork.id,
                    event_type=ds.DurableSessionEventTypes.MODE_SELECTED,
                    actor_type="worker",
                    actor_id=self.worker_id,
                    idempotency_key=f"mode:{task.lease_id}",
                    payload={
                        "effective_mode": effective_mode,
                        "domains": await self._get_required_domains(db, task),
                        "storage_types": self._get_required_storage_types(task),
                    },
                )

                # Durable session: emit a plan for bank_transaction research (browser mode).
                if task.task_type == TaskType.BANK_TRANSACTION.value and effective_mode == "browser":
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
                        actor_id=self.worker_id,
                        idempotency_key=f"plan:{task.lease_id}",
                        payload={
                            "plan_version": 1,
                            "task_type": task.task_type,
                            "effective_mode": effective_mode,
                            "steps": steps,
                        },
                    )
                await db.commit()
            except Exception as e:
                logger.warning(f"Failed to initialize durable session for task {task.id}: {e}")

            try:
                # Execute based on effective mode
                if effective_mode == "browser":
                    result = await self._execute_browser_mode(db, task)
                else:
                    result = await self._execute_api_mode(db, task)

                # Check if execution needs human intervention
                # Check if agent requested user input via Agent GUI Protocol
                if result.get("needs_input"):
                    logger.info(f"Task {task.id}: Agent requested user input via Agent GUI Protocol")
                    await self._create_agent_input_request(
                        db=db,
                        task=task,
                        input_schema=result.get("input_schema", {}),
                        agent_context=result.get("agent_context", {}),
                    )
                    return  # Wait for user input

                if result.get("needs_human") or result.get("needs_reauth"):
                    # Legacy agents may still emit needs_human; unify it to a context request.
                    reason = result.get("reason", "needs_context_input")
                    # This is a final failure needing human - not recoverable by retry
                    await self._fail_task(db, task, reason=reason, recoverable=False)
                    logger.info(f"Task {task.id} needs context/human intervention: {reason}")
                elif result.get("success") is False:
                    # Generic failure that might be recoverable
                    reason = result.get("reason", "execution_failed")
                    await self._fail_task(db, task, reason=reason, recoverable=True)
                    logger.info(f"Task {task.id} failed: {reason}")
                else:
                    # Finish research and return to pending for human review
                    await self._finish_research(db, task, result)
                    logger.info(f"Research complete for task {task.id}, returned to pending for human review")

            except Exception as e:
                logger.exception(f"Error executing task {task.id}: {e}")
                await self._fail_task(db, task, reason=str(e), recoverable=True)

            finally:
                self._current_task = None

    async def _lease_task(self, db: AsyncSession) -> Optional[Task]:
        """
        Acquire a lease on the next runnable task.

        Uses SELECT FOR UPDATE with SKIP LOCKED to prevent race conditions.
        """
        now = datetime.utcnow()

        # First, reset any expired leases back to pending
        # In Choreo mode, reset back to queued leased instead.
        new_status = TaskStatus.LEASED.value if settings.CHOREO_ENABLED else TaskStatus.PENDING.value
        await db.execute(
            Task.__table__.update()
            .where(
                and_(
                    Task.status == TaskStatus.LEASED.value,
                    # Only reset active leases. Queued-for-agent tasks use:
                    #   status='leased' AND lease_id IS NULL
                    # and must not be touched by cleanup.
                    Task.lease_id != None,
                    or_(
                        Task.lease_expires_at == None,
                        Task.lease_expires_at < now,
                        Task.leased_by == None,
                    ),
                )
            )
            .values(
                status=new_status,
                lease_id=None,
                leased_by=None,
                leased_at=None,
                lease_expires_at=None
            )
        )

        # Find the oldest runnable task
        # Only lease low-confidence tasks - high confidence tasks should go to human review
        query = (
            select(Task)
            .where(
                and_(
                    Task.task_type == TaskType.BANK_TRANSACTION.value,  # MVP: only bank transactions
                    Task.status == TaskStatus.PENDING.value,
                    Task.confidence_score < LOW_CONFIDENCE_THRESHOLD,  # Only research low-confidence tasks
                    Task.attempt_count < Task.max_attempts,
                    Task.deleted_at.is_(None),
                    or_(
                        Task.source_status == SourceStatus.ACTIVE.value,
                        Task.source_status.is_(None)
                    ),
                )
            )
        )

        # Filter by business profile if specified
        if self.business_profile_id:
            query = query.where(Task.business_profile_id == self.business_profile_id)

        query = query.order_by(Task.created_at.asc()).limit(1).with_for_update(skip_locked=True)

        result = await db.execute(query)
        task = result.scalar_one_or_none()

        if not task:
            return None

        # Acquire lease
        new_lease_id = uuid.uuid4()
        lease_expires = now + timedelta(seconds=LEASE_DURATION_SECONDS)

        task.status = TaskStatus.LEASED.value
        task.lease_id = new_lease_id
        task.leased_by = self.worker_id
        task.leased_at = now
        task.lease_expires_at = lease_expires
        task.attempt_count += 1
        task.last_attempt_at = now

        await db.commit()
        await db.refresh(task)

        return task

    async def _execute_api_mode(self, db: AsyncSession, task: Task) -> Dict[str, Any]:
        """
        Execute a task in API mode using Nango connectors.

        For API mode, we don't need browser context from the extension.
        """
        logger.info(f"Executing task {task.id} in API mode")

        # Import Nango service
        from app.services.nango import NangoService

        try:
            nango = NangoService()

            # Execute based on task type
            if task.task_type == TaskType.BANK_TRANSACTION.value:
                # For bank transactions, we typically categorize or reconcile
                result = await self._execute_bank_transaction_api(nango, task)
            else:
                # Generic API execution
                result = {"success": True, "message": "API mode execution completed"}

            return {
                "success": True,
                "output": result,
                "confidence": 0.8,
            }

        except Exception as e:
            logger.exception(f"API mode execution failed for task {task.id}")
            return {
                "success": False,
                "error": str(e),
                "confidence": 0.0,
            }

    async def _execute_bank_transaction_api(self, nango, task: Task) -> Dict[str, Any]:
        """Execute bank transaction categorization via API."""
        # Extract transaction data
        extracted_data = task.extracted_data or {}

        # For now, just return success
        # In production, this would call Nango to fetch accounting context
        return {
            "categorized": True,
            "category": extracted_data.get("suggested_category"),
            "confidence": 0.75,
        }

    async def _execute_browser_mode(self, db: AsyncSession, task: Task) -> Dict[str, Any]:
        """
        Execute a task in browser mode using browser-use with storage_state.

        Flow:
        1. Create a BrowserContextRequest
        2. Wait for extension to provide context
        3. Execute with browser-use
        """
        logger.info(f"Executing task {task.id} in browser mode")

        # Determine required domains and storage types
        domains = await self._get_required_domains(db, task)
        storage_types = self._get_required_storage_types(task)

        # Create context request
        context_request = await self._create_context_request(db, task, domains, storage_types)
        logger.info(f"Created context request {context_request.id} for domains {domains}")

        # Durable session: context requested
        try:
            extracted = task.extracted_data or {}
            ds_meta = extracted.get("durable_session", {}) if isinstance(extracted, dict) else {}
            session_id = UUID(str(ds_meta.get("session_id"))) if ds_meta.get("session_id") else (task.source_task_id or task.id)
            fork_id = UUID(str(ds_meta.get("active_fork_id"))) if ds_meta.get("active_fork_id") else None
            if fork_id:
                await ds.append_event(
                    db,
                    session_id=session_id,
                    fork_id=fork_id,
                    event_type=ds.DurableSessionEventTypes.CONTEXT_REQUESTED,
                    actor_type="worker",
                    actor_id=self.worker_id,
                    idempotency_key=f"context_req:{context_request.id}",
                    payload={
                        "context_request_id": str(context_request.id),
                        "domains": domains,
                        "storage_types": storage_types,
                        "expires_at": context_request.expires_at.isoformat() if context_request.expires_at else None,
                    },
                )
                await db.commit()
        except Exception as e:
            logger.debug(f"Durable session context requested event failed: {e}")

        # Wait for context to be provided
        context = await self._wait_for_context(db, context_request)

        if context is None:
            logger.warning(f"Context not provided for task {task.id} (attempt {task.attempt_count}/{task.max_attempts})")
            # Durable session: context expired/timeout
            try:
                extracted = task.extracted_data or {}
                ds_meta = extracted.get("durable_session", {}) if isinstance(extracted, dict) else {}
                session_id = UUID(str(ds_meta.get("session_id"))) if ds_meta.get("session_id") else (task.source_task_id or task.id)
                fork_id = UUID(str(ds_meta.get("active_fork_id"))) if ds_meta.get("active_fork_id") else None
                if fork_id:
                    await ds.append_event(
                        db,
                        session_id=session_id,
                        fork_id=fork_id,
                        event_type=ds.DurableSessionEventTypes.CONTEXT_EXPIRED,
                        actor_type="worker",
                        actor_id=self.worker_id,
                        idempotency_key=f"context_expired:{context_request.id}",
                        payload={
                            "context_request_id": str(context_request.id),
                            "reason": "timeout",
                        },
                    )
                    await db.commit()
            except Exception:
                pass
            # Context timeout is recoverable - worker can retry and user can provide context next time
            # Only goes to NEEDS_CONTEXT after max_attempts exceeded (handled by _fail_task)
            return {
                "success": False,
                "reason": "context_timeout",
                "confidence": 0.0,
            }

        if context.status == BrowserContextRequestStatus.DECLINED.value:
            logger.warning(f"Context declined for task {task.id}: {context.decline_reason}")
            # Durable session: context declined
            try:
                extracted = task.extracted_data or {}
                ds_meta = extracted.get("durable_session", {}) if isinstance(extracted, dict) else {}
                session_id = UUID(str(ds_meta.get("session_id"))) if ds_meta.get("session_id") else (task.source_task_id or task.id)
                fork_id = UUID(str(ds_meta.get("active_fork_id"))) if ds_meta.get("active_fork_id") else None
                if fork_id:
                    await ds.append_event(
                        db,
                        session_id=session_id,
                        fork_id=fork_id,
                        event_type=ds.DurableSessionEventTypes.CONTEXT_DECLINED,
                        actor_type="user",
                        actor_id=str(task.business_profile_id) if task.business_profile_id else None,
                        idempotency_key=f"context_declined:{context_request.id}",
                        payload={
                            "context_request_id": str(context_request.id),
                            "decline_reason": context.decline_reason,
                        },
                    )
                    await db.commit()
            except Exception:
                pass
            # Context declined is recoverable - user may change their mind on retry
            return {
                "success": False,
                "reason": f"context_declined: {context.decline_reason}",
                "confidence": 0.0,
            }

        # Durable session: context provided (counts only; never log sensitive values)
        try:
            extracted = task.extracted_data or {}
            ds_meta = extracted.get("durable_session", {}) if isinstance(extracted, dict) else {}
            session_id = UUID(str(ds_meta.get("session_id"))) if ds_meta.get("session_id") else (task.source_task_id or task.id)
            fork_id = UUID(str(ds_meta.get("active_fork_id"))) if ds_meta.get("active_fork_id") else None
            if fork_id:
                enc = context.encrypted_context or {}
                await ds.append_event(
                    db,
                    session_id=session_id,
                    fork_id=fork_id,
                    event_type=ds.DurableSessionEventTypes.CONTEXT_PROVIDED,
                    actor_type="worker",
                    actor_id=self.worker_id,
                    idempotency_key=f"context_provided:{context_request.id}",
                    payload={
                        "context_request_id": str(context_request.id),
                        "has_cookies": bool(enc.get("cookies")),
                        "has_local_storage": bool(enc.get("localStorage")),
                        "metadata_keys": list((context.context_metadata or {}).keys()),
                    },
                )
                await db.commit()
        except Exception:
            pass

        # Execute with browser-use
        try:
            # Durable session: emit browser execution started
            try:
                extracted = task.extracted_data or {}
                ds_meta = extracted.get("durable_session", {}) if isinstance(extracted, dict) else {}
                session_id = UUID(str(ds_meta.get("session_id"))) if ds_meta.get("session_id") else (task.source_task_id or task.id)
                fork_id = UUID(str(ds_meta.get("active_fork_id"))) if ds_meta.get("active_fork_id") else None
                if fork_id:
                    await ds.append_event(
                        db,
                        session_id=session_id,
                        fork_id=fork_id,
                        event_type=ds.DurableSessionEventTypes.BROWSER_EXECUTION_STARTED,
                        actor_type="worker",
                        actor_id=self.worker_id,
                        idempotency_key=f"browser_start:{task.lease_id}",
                        payload={
                            "task_id": str(task.id),
                            "attempt_count": task.attempt_count,
                            "record_session": True,
                        },
                    )
                    await db.commit()
            except Exception as e:
                logger.debug(f"Durable session browser start event failed: {e}")

            result = await self._execute_with_browser_use(db, task, context)

            # Durable session: emit browser execution completed
            try:
                extracted = task.extracted_data or {}
                ds_meta = extracted.get("durable_session", {}) if isinstance(extracted, dict) else {}
                session_id = UUID(str(ds_meta.get("session_id"))) if ds_meta.get("session_id") else (task.source_task_id or task.id)
                fork_id = UUID(str(ds_meta.get("active_fork_id"))) if ds_meta.get("active_fork_id") else None
                if fork_id:
                    await ds.append_event(
                        db,
                        session_id=session_id,
                        fork_id=fork_id,
                        event_type=ds.DurableSessionEventTypes.BROWSER_EXECUTION_COMPLETED,
                        actor_type="worker",
                        actor_id=self.worker_id,
                        idempotency_key=f"browser_done:{task.lease_id}",
                        payload={
                            "success": bool(result.get("success", False)),
                            "needs_reauth": bool(result.get("needs_reauth", False)),
                            "reason": result.get("reason"),
                            "history_count": len(result.get("history") or []),
                            "recording_url_set": bool(result.get("recording_url")),
                        },
                    )
                    await db.commit()
            except Exception as e:
                logger.debug(f"Durable session browser completed event failed: {e}")

            return result
        except Exception as e:
            # Check if it's an auth failure
            error_str = str(e).lower()
            if any(kw in error_str for kw in ['authentication', 'login', 'sign in', '2fa', 'verify', 'captcha']):
                # Mark for reauth
                await self._mark_needs_reauth(db, context_request, str(e))
                # Durable session: needs reauth
                try:
                    extracted = task.extracted_data or {}
                    ds_meta = extracted.get("durable_session", {}) if isinstance(extracted, dict) else {}
                    session_id = UUID(str(ds_meta.get("session_id"))) if ds_meta.get("session_id") else (task.source_task_id or task.id)
                    fork_id = UUID(str(ds_meta.get("active_fork_id"))) if ds_meta.get("active_fork_id") else None
                    if fork_id:
                        await ds.append_event(
                            db,
                            session_id=session_id,
                            fork_id=fork_id,
                            event_type=ds.DurableSessionEventTypes.CONTEXT_NEEDS_REAUTH,
                            actor_type="worker",
                            actor_id=self.worker_id,
                            idempotency_key=f"reauth:{context_request.id}",
                            payload={
                                "context_request_id": str(context_request.id),
                                "reason": "session_binding_failed",
                                "message": str(e),
                            },
                        )
                        await db.commit()
                except Exception:
                    pass
                return {
                    "success": False,
                    "needs_reauth": True,
                    "reason": "session_binding_failed",
                    "message": str(e),
                    "confidence": 0.0,
                }
            raise

    async def _get_required_domains(self, db: AsyncSession, task: Task) -> list:
        """Determine which domains are needed for this task."""
        # Check task metadata first
        extracted_data = task.extracted_data or {}
        if extracted_data.get("requires_domains"):
            return extracted_data["requires_domains"]

        # For bank_transaction research, derive domains from research prompts.
        # This prevents over-requesting unrelated domains and makes context requests easier to fulfill.
        if task.task_type == TaskType.BANK_TRANSACTION.value:
            try:
                prompts = await get_research_prompts_async(db, extracted_data)
                domains = get_all_required_domains(prompts)
                if domains:
                    return domains
            except Exception as e:
                logger.warning(f"Failed to compute required domains from research prompts: {e}")

        # Fall back to task type mapping
        return TASK_DOMAIN_MAP.get(task.task_type, [])

    async def _build_bank_transaction_research_task_description(self, db: AsyncSession, task: Task) -> str:
        """
        Build a single browser-use task description that runs the bank-transaction
        research prompts and returns a structured JSON result.

        Graduation relies on `aggregate_research_results()` signals
        (found_invoice/context_found/event_found/confidence). If the agent returns
        unstructured prose, graduation will default to ~se  confidence.
        """
        extracted_data = task.extracted_data or {}
        prompts = await get_research_prompts_async(db, extracted_data)

        prompt_sections: list[str] = []
        for p in prompts:
            prompt_sections.append(f"## Research Task: {p.name}\n{p.prompt.strip()}")

        sections_blob = "\n\n---\n\n".join(prompt_sections) if prompt_sections else ""

        return (
            "You are a research agent helping a human reviewer classify a bank transaction.\n\n"
            "Execute EACH of the research tasks below. Follow their instructions carefully.\n"
            "IMPORTANT: After completing all tasks, return ONE JSON object ONLY (no prose, no markdown).\n\n"
            "Your final JSON MUST have this shape:\n"
            "{\n"
            '  "gmail_invoice_search": { ... },\n'
            '  "gmail_context_search": { ... } | null,\n'
            '  "calendar_event_search": { ... } | null,\n'
            '  "overall_confidence": 0.0-1.0,\n'
            '  "notes": "optional short notes"\n'
            "}\n\n"
            "Set missing optional tasks to null. Set overall_confidence to the average of the included task confidences.\n\n"
            f"{sections_blob}"
            )

    def _get_required_storage_types(self, task: Task) -> list:
        """
        Determine which storage types are needed for this task.

        Always includes cookies and localStorage for reliable session authentication.
        Optionally adds tabs and history if task benefits from browser context.
        """
        # Base storage types - always needed for authentication
        storage_types = ["cookies", "localStorage"]

        # Check if task benefits from additional browser context
        extracted_data = task.extracted_data or {}

        # Add tabs/history if explicitly requested or task type benefits from it
        use_browser_context = extracted_data.get("use_browser_context", False)

        # Task types that benefit from browser context (tabs/history)
        BROWSER_CONTEXT_TASK_TYPES = [
            "email",           # Seeing open email tabs helps
            "calendar",        # Open calendar views useful
            "slack_message",   # Open Slack channels relevant
            "vendor_research", # Research history useful
        ]

        if use_browser_context or task.task_type in BROWSER_CONTEXT_TASK_TYPES:
            storage_types.extend(["tabs", "history"])

        return storage_types

    async def _create_context_request(
        self,
        db: AsyncSession,
        task: Task,
        domains: list,
        storage_types: list
    ) -> BrowserContextRequest:
        """Create a browser context request for the extension to fulfill."""
        from app.services.crypto import ContextCrypto

        now = datetime.utcnow()
        expires_at = now + timedelta(seconds=CONTEXT_WAIT_TIMEOUT_SECONDS)

        # Generate RSA keypair for this context request
        crypto = ContextCrypto()
        logger.info(f"Generated RSA keypair for context request (task {task.id})")

        context_request = BrowserContextRequest(
            task_id=task.id,
            business_profile_id=task.business_profile_id,
            domains=domains,
            storage_types=storage_types,
            public_key=crypto.public_key,
            private_key_encrypted=crypto.encrypted_private_key,
            status=BrowserContextRequestStatus.PENDING.value,
            expires_at=expires_at,
        )
        db.add(context_request)
        await db.commit()
        await db.refresh(context_request)

        return context_request

    async def _wait_for_context(
        self,
        db: AsyncSession,
        context_request: BrowserContextRequest,
        poll_interval: int = 5
    ) -> Optional[BrowserContextRequest]:
        """Wait for the extension to provide context."""
        timeout = CONTEXT_WAIT_TIMEOUT_SECONDS
        elapsed = 0

        while elapsed < timeout:
            # Refresh the request
            await db.refresh(context_request)

            if context_request.status in [
                BrowserContextRequestStatus.PROVIDED.value,
                BrowserContextRequestStatus.DECLINED.value,
                BrowserContextRequestStatus.EXPIRED.value,
            ]:
                return context_request

            # Commit to ensure we get a fresh snapshot on next refresh
            await db.commit()
            await asyncio.sleep(poll_interval)
            elapsed += poll_interval

        # Timeout - mark as expired
        context_request.status = BrowserContextRequestStatus.EXPIRED.value
        await db.commit()

        return None

    async def _execute_with_browser_use(
        self,
        db: AsyncSession,
        task: Task,
        context_request: BrowserContextRequest
    ) -> Dict[str, Any]:
        """Execute the task using browser-use with the provided context."""
        from app.services.browser_use import browser_use_service
        from app.services.crypto import ContextCrypto
        import json

        logger.info(f"Executing task {task.id} with browser-use")

        # Get the encrypted context and metadata
        encrypted_context = context_request.encrypted_context or {}
        context_metadata = context_request.context_metadata or {}

        cookies = []
        local_storage = []

        # Decrypt the context using the stored private key
        if context_request.private_key_encrypted and encrypted_context:
            try:
                # Restore crypto from stored encrypted private key
                crypto = ContextCrypto.from_stored_key(context_request.private_key_encrypted)

                # Decrypt each encrypted field
                if encrypted_context.get('cookies'):
                    decrypted_cookies = crypto.decrypt(encrypted_context['cookies'])
                    cookies = decrypted_cookies if isinstance(decrypted_cookies, list) else []
                    logger.info(f"Decrypted {len(cookies)} cookies for task {task.id}")

                if encrypted_context.get('localStorage'):
                    decrypted_storage = crypto.decrypt(encrypted_context['localStorage'])
                    local_storage = decrypted_storage if isinstance(decrypted_storage, list) else []
                    logger.info(f"Decrypted {len(local_storage)} localStorage items for task {task.id}")

            except Exception as e:
                logger.error(f"Failed to decrypt context for task {task.id}: {e}")
                # Fall back to treating as unencrypted (legacy support)
                if encrypted_context.get('cookies'):
                    try:
                        cookies = json.loads(encrypted_context['cookies']) if isinstance(encrypted_context['cookies'], str) else encrypted_context.get('cookies', [])
                    except (json.JSONDecodeError, TypeError):
                        cookies = []

                if encrypted_context.get('localStorage'):
                    try:
                        local_storage = json.loads(encrypted_context['localStorage']) if isinstance(encrypted_context['localStorage'], str) else encrypted_context.get('localStorage', [])
                    except (json.JSONDecodeError, TypeError):
                        local_storage = []
        else:
            # Legacy: treat as unencrypted JSON
            logger.warning(f"No encrypted private key found for context request - using legacy format")
            if encrypted_context.get('cookies'):
                try:
                    cookies = json.loads(encrypted_context['cookies']) if isinstance(encrypted_context['cookies'], str) else encrypted_context.get('cookies', [])
                except (json.JSONDecodeError, TypeError):
                    cookies = []

            if encrypted_context.get('localStorage'):
                try:
                    local_storage = json.loads(encrypted_context['localStorage']) if isinstance(encrypted_context['localStorage'], str) else encrypted_context.get('localStorage', [])
                except (json.JSONDecodeError, TypeError):
                    local_storage = []

        # Build task description
        extracted_data = task.extracted_data or {}
        if task.task_type == TaskType.BANK_TRANSACTION.value:
            task_description = await self._build_bank_transaction_research_task_description(db, task)
        else:
            task_description = extracted_data.get('description', task.summary or f"Execute {task.task_type} task")

        extension_context_payload = {
            'openTabs': context_metadata.get('openTabs', []),
            'recentHistory': context_metadata.get('recentHistory', []),
        }

        # For bank transactions we do NOT skip/redefine tasks:
        # - Execute each research prompt step sequentially (gmail_invoice_search, gmail_context_search, calendar_event_search)
        # - Require each step to return valid JSON for its step key
        # - If any step fails to produce valid output, treat the run as failed (do not silently "skip" or fill nulls)
        #
        # NOTE: This is a "real" executor in the sense that it deterministically runs steps and validates outputs.
        # It does not yet reuse a single browser session across steps (browser-use abstraction does not support
        # that here), so it may still be slower than ideal.

        output = None
        success = False
        result: dict[str, Any] = {}

        research_results = None
        derived_confidence = None

        if task.task_type == TaskType.BANK_TRANSACTION.value:
            prompts = await get_research_prompts_async(db, task.extracted_data or {})
            if not prompts:
                return {
                    "success": False,
                    "reason": "no_research_prompts",
                    "confidence": 0.0,
                }

            step_names = [p.name for p in prompts]
            step_prompt_by_name = {p.name: p.prompt for p in prompts}

            def _try_parse_output(val: Any) -> Any:
                # Use robust parser from research_prompts for trailing commas, prose, etc.
                from app.services.research_prompts import _try_parse_json
                return _try_parse_json(val)

            # Durable session context
            ds_meta = (task.extracted_data or {}).get("durable_session", {}) if isinstance(task.extracted_data, dict) else {}
            session_id = UUID(str(ds_meta.get("session_id"))) if ds_meta.get("session_id") else (task.source_task_id or task.id)
            fork_id = UUID(str(ds_meta.get("active_fork_id"))) if ds_meta.get("active_fork_id") else None

            # -----------------------------------------------------------------
            # Persisted executor plan (so we can resume + make graduation/traces coherent)
            # -----------------------------------------------------------------
            now_iso = datetime.utcnow().isoformat()
            extracted_for_plan = task.extracted_data or {}
            existing_plan = extracted_for_plan.get("executor_plan") if isinstance(extracted_for_plan, dict) else None
            existing_plan_fork = existing_plan.get("fork_id") if isinstance(existing_plan, dict) else None

            if (not isinstance(existing_plan, dict)) or (fork_id and existing_plan_fork != str(fork_id)):
                extracted_for_plan["executor_plan"] = {
                    "version": 1,
                    "session_id": str(session_id),
                    "fork_id": str(fork_id) if fork_id else None,
                    "task_id": str(task.id),
                    "task_type": task.task_type,
                    "created_at": now_iso,
                    "updated_at": now_iso,
                    "status": "running",  # running | completed | failed
                    "current_step_index": 0,
                    "steps": [
                        {
                            "name": name,
                            "status": "pending",  # pending | running | completed | failed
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
                task.extracted_data = extracted_for_plan
                await db.commit()

            def _update_plan_substep(step_index: int, substep_name: str, patch: dict[str, Any]) -> None:
                data = task.extracted_data or {}
                plan = data.get("executor_plan") if isinstance(data, dict) else None
                if not isinstance(plan, dict):
                    return
                steps = plan.get("steps")
                if not isinstance(steps, list) or not (0 <= step_index < len(steps)):
                    return
                step_obj = steps[step_index]
                if not isinstance(step_obj, dict):
                    return
                substeps = step_obj.get("substeps")
                if not isinstance(substeps, list):
                    return
                target = None
                for ss in substeps:
                    if isinstance(ss, dict) and ss.get("name") == substep_name:
                        target = ss
                        break
                if target is None:
                    return
                target.update(patch)
                plan["updated_at"] = datetime.utcnow().isoformat()
                plan["current_step_index"] = step_index
                data["executor_plan"] = plan
                task.extracted_data = data

            def _update_plan_step(step_index: int, patch: dict[str, Any]) -> None:
                data = task.extracted_data or {}
                plan = data.get("executor_plan") if isinstance(data, dict) else None
                if not isinstance(plan, dict):
                    return
                steps = plan.get("steps")
                if not isinstance(steps, list) or not (0 <= step_index < len(steps)):
                    return
                step_obj = steps[step_index]
                if not isinstance(step_obj, dict):
                    return
                step_obj.update(patch)
                plan["updated_at"] = datetime.utcnow().isoformat()
                plan["current_step_index"] = step_index
                data["executor_plan"] = plan
                task.extracted_data = data

            # Resume semantics: if prior steps in this same fork were completed, resume from the first
            # non-completed step (without redefining any steps).
            start_index = 0
            existing_plan = (task.extracted_data or {}).get("executor_plan") if isinstance(task.extracted_data, dict) else None
            if isinstance(existing_plan, dict) and existing_plan.get("status") == "running":
                plan_steps = existing_plan.get("steps")
                if isinstance(plan_steps, list) and len(plan_steps) == len(step_names):
                    for i, s in enumerate(plan_steps):
                        if isinstance(s, dict) and s.get("status") == "completed" and isinstance(s.get("output"), dict):
                            continue
                        start_index = i
                        break
                    else:
                        start_index = len(step_names)

            merged_step_outputs: dict[str, Any] = {}
            combined_history: list[Any] = []
            recording_url = None
            recording_duration = None

            # Seed outputs from already-completed steps (if resuming).
            if start_index > 0 and isinstance(existing_plan, dict):
                plan_steps = existing_plan.get("steps")
                if isinstance(plan_steps, list):
                    for i in range(min(start_index, len(step_names))):
                        s = plan_steps[i]
                        if isinstance(s, dict) and isinstance(s.get("output"), dict):
                            merged_step_outputs[step_names[i]] = s["output"]

            for idx, step_name in enumerate(step_names[start_index:], start=start_index):
                step_prompt = step_prompt_by_name[step_name]

                # -----------------------------------------------------------------
                # Substep: clarify (local preflight; no tool calls)
                # -----------------------------------------------------------------
                _update_plan_substep(idx, "clarify", {"status": "running", "started_at": datetime.utcnow().isoformat(), "error": None})
                try:
                    if fork_id:
                        await ds.append_event(
                            db,
                            session_id=session_id,
                            fork_id=fork_id,
                            event_type=ds.DurableSessionEventTypes.SUBSTEP_STARTED,
                            actor_type="worker",
                            actor_id=self.worker_id,
                            idempotency_key=f"substep_start:{task.lease_id}:{step_name}:clarify",
                            payload={"step_name": step_name, "substep": "clarify"},
                        )
                        await db.commit()
                except Exception:
                    pass

                task_data = task.extracted_data or {}
                clarify = {
                    "has_amount": bool(task_data.get("amount") or task_data.get("extracted_data", {}).get("amount")),
                    "has_currency": bool(task_data.get("currency") or task_data.get("extracted_data", {}).get("currency")),
                    "has_vendor_or_contact": bool(
                        task_data.get("vendor_name")
                        or task_data.get("vendor")
                        or task_data.get("contact_name")
                        or task_data.get("contactName")
                        or task_data.get("merchant_name")
                        or task_data.get("merchantName")
                        or task_data.get("payee")
                        or task_data.get("description")
                    ),
                }
                _update_plan_substep(idx, "clarify", {"status": "completed", "completed_at": datetime.utcnow().isoformat(), "output": clarify})
                try:
                    if fork_id:
                        await ds.append_event(
                            db,
                            session_id=session_id,
                            fork_id=fork_id,
                            event_type=ds.DurableSessionEventTypes.SUBSTEP_COMPLETED,
                            actor_type="worker",
                            actor_id=self.worker_id,
                            idempotency_key=f"substep_done:{task.lease_id}:{step_name}:clarify",
                            payload={"step_name": step_name, "substep": "clarify", "output": clarify},
                        )
                        await db.commit()
                except Exception:
                    pass
                await db.commit()

                # Persist plan: step started
                _update_plan_step(
                    idx,
                    {
                        "status": "running",
                        "started_at": datetime.utcnow().isoformat(),
                        "error": None,
                    },
                )
                await db.commit()

                try:
                    if fork_id:
                        await ds.append_event(
                            db,
                            session_id=session_id,
                            fork_id=fork_id,
                            event_type=ds.DurableSessionEventTypes.STEP_STARTED,
                            actor_type="worker",
                            actor_id=self.worker_id,
                            idempotency_key=f"step_start:{task.lease_id}:{step_name}",
                            payload={"step_name": step_name},
                        )
                except Exception:
                    pass

                # IMPORTANT: do not redefine the task beyond a minimal "JSON-only" wrapper.
                step_task_description = (
                    "You are a research agent helping a human reviewer classify a bank transaction.\n\n"
                    f"Execute the research task named: {step_name}\n\n"
                    "Return ONE JSON object ONLY (no prose, no markdown).\n"
                    "The JSON MUST have exactly this shape:\n"
                    "{\n"
                    f'  "{step_name}": {{ ... }}\n'
                    "}\n\n"
                    f"{step_prompt.strip()}\n"
                )

                # -----------------------------------------------------------------
                # Substep: execute (browser_use)
                # -----------------------------------------------------------------
                _update_plan_substep(idx, "execute", {"status": "running", "started_at": datetime.utcnow().isoformat(), "error": None})
                try:
                    if fork_id:
                        await ds.append_event(
                            db,
                            session_id=session_id,
                            fork_id=fork_id,
                            event_type=ds.DurableSessionEventTypes.SUBSTEP_STARTED,
                            actor_type="worker",
                            actor_id=self.worker_id,
                            idempotency_key=f"substep_start:{task.lease_id}:{step_name}:execute",
                            payload={"step_name": step_name, "substep": "execute"},
                        )
                        await db.commit()
                except Exception:
                    pass

                # Run step (no skipping). If the agent returns invalid output, retry once with stricter instruction.
                step_result = await browser_use_service.execute_task(
                    task_description=step_task_description,
                    cookies=cookies,
                    local_storage=local_storage,
                    extension_context=extension_context_payload,
                    task_id=str(task.id),
                    record_session=True,
                    attempt_count=task.attempt_count,
                )

                parsed = _try_parse_output(step_result.get("output"))
                if not (isinstance(parsed, dict) and step_name in parsed and isinstance(parsed.get(step_name), dict)):
                    retry_description = (
                        "Return JSON ONLY.\n\n"
                        f"Your entire response MUST be valid JSON with a single top-level key '{step_name}'.\n"
                        "No markdown, no backticks, no extra keys.\n\n"
                        f"{step_prompt.strip()}\n"
                    )
                    step_result = await browser_use_service.execute_task(
                        task_description=retry_description,
                        cookies=cookies,
                        local_storage=local_storage,
                        extension_context=extension_context_payload,
                        task_id=str(task.id),
                        record_session=True,
                        attempt_count=task.attempt_count,
                    )
                    parsed = _try_parse_output(step_result.get("output"))

                # Execute substep complete (we still may fail verify below)
                exec_meta = {
                    "history_count": len(step_result.get("history", []) or []),
                    "recording_url_set": bool(step_result.get("recording_url")),
                }
                _update_plan_substep(idx, "execute", {"status": "completed", "completed_at": datetime.utcnow().isoformat(), "output": exec_meta})
                try:
                    if fork_id:
                        await ds.append_event(
                            db,
                            session_id=session_id,
                            fork_id=fork_id,
                            event_type=ds.DurableSessionEventTypes.SUBSTEP_COMPLETED,
                            actor_type="worker",
                            actor_id=self.worker_id,
                            idempotency_key=f"substep_done:{task.lease_id}:{step_name}:execute",
                            payload={"step_name": step_name, "substep": "execute", "output": exec_meta},
                        )
                        await db.commit()
                except Exception:
                    pass

                # -----------------------------------------------------------------
                # Substep: verify (schema validation)
                # -----------------------------------------------------------------
                _update_plan_substep(idx, "verify", {"status": "running", "started_at": datetime.utcnow().isoformat(), "error": None})
                try:
                    if fork_id:
                        await ds.append_event(
                            db,
                            session_id=session_id,
                            fork_id=fork_id,
                            event_type=ds.DurableSessionEventTypes.SUBSTEP_STARTED,
                            actor_type="worker",
                            actor_id=self.worker_id,
                            idempotency_key=f"substep_start:{task.lease_id}:{step_name}:verify",
                            payload={"step_name": step_name, "substep": "verify"},
                        )
                        await db.commit()
                except Exception:
                    pass

                if not (isinstance(parsed, dict) and step_name in parsed and isinstance(parsed.get(step_name), dict)):
                    # Persist plan: step failed
                    raw_out = step_result.get("output")
                    raw_preview = raw_out if isinstance(raw_out, str) else json.dumps(raw_out) if raw_out is not None else None
                    if isinstance(raw_preview, str) and len(raw_preview) > 2000:
                        raw_preview = raw_preview[:2000] + "…(truncated)"
                    _update_plan_step(
                        idx,
                        {
                            "status": "failed",
                            "completed_at": datetime.utcnow().isoformat(),
                            "output": None,
                            "raw_output_preview": raw_preview,
                            "error": "invalid_step_output",
                        },
                    )
                    _update_plan_substep(idx, "verify", {"status": "failed", "completed_at": datetime.utcnow().isoformat(), "error": "invalid_step_output"})
                    # Mark plan failed
                    data = task.extracted_data or {}
                    plan = data.get("executor_plan") if isinstance(data, dict) else None
                    if isinstance(plan, dict):
                        plan["status"] = "failed"
                        plan["updated_at"] = datetime.utcnow().isoformat()
                        data["executor_plan"] = plan
                        task.extracted_data = data
                    await db.commit()

                    # Hard fail: do not pretend success if the step cannot be produced.
                    try:
                        if fork_id:
                            await ds.append_event(
                                db,
                                session_id=session_id,
                                fork_id=fork_id,
                                event_type=ds.DurableSessionEventTypes.STEP_FAILED,
                                actor_type="worker",
                                actor_id=self.worker_id,
                                idempotency_key=f"step_fail:{task.lease_id}:{step_name}",
                                payload={
                                    "step_name": step_name,
                                    "reason": "invalid_step_output",
                                    "raw_output": step_result.get("output"),
                                },
                            )
                            await ds.append_event(
                                db,
                                session_id=session_id,
                                fork_id=fork_id,
                                event_type=ds.DurableSessionEventTypes.SUBSTEP_FAILED,
                                actor_type="worker",
                                actor_id=self.worker_id,
                                idempotency_key=f"substep_fail:{task.lease_id}:{step_name}:verify",
                                payload={"step_name": step_name, "substep": "verify", "reason": "invalid_step_output"},
                            )
                            await db.commit()
                    except Exception:
                        pass

                    return {
                        "success": False,
                        "reason": f"invalid_agent_output:{step_name}",
                        "output": step_result.get("output"),
                        "history": step_result.get("history", []),
                        "confidence": 0.0,
                    }

                merged_step_outputs[step_name] = parsed.get(step_name)

                _update_plan_substep(idx, "verify", {"status": "completed", "completed_at": datetime.utcnow().isoformat(), "output": {"valid_json": True}})
                try:
                    if fork_id:
                        await ds.append_event(
                            db,
                            session_id=session_id,
                            fork_id=fork_id,
                            event_type=ds.DurableSessionEventTypes.SUBSTEP_COMPLETED,
                            actor_type="worker",
                            actor_id=self.worker_id,
                            idempotency_key=f"substep_done:{task.lease_id}:{step_name}:verify",
                            payload={"step_name": step_name, "substep": "verify", "output": {"valid_json": True}},
                        )
                        await db.commit()
                except Exception:
                    pass

                # Persist plan: step completed
                raw_out = step_result.get("output")
                raw_preview = raw_out if isinstance(raw_out, str) else json.dumps(raw_out) if raw_out is not None else None
                if isinstance(raw_preview, str) and len(raw_preview) > 2000:
                    raw_preview = raw_preview[:2000] + "…(truncated)"
                _update_plan_step(
                    idx,
                    {
                        "status": "completed",
                        "completed_at": datetime.utcnow().isoformat(),
                        "output": merged_step_outputs[step_name],
                        "raw_output_preview": raw_preview,
                        "error": None,
                    },
                )
                await db.commit()

                try:
                    if fork_id:
                        await ds.append_event(
                            db,
                            session_id=session_id,
                            fork_id=fork_id,
                            event_type=ds.DurableSessionEventTypes.STEP_COMPLETED,
                            actor_type="worker",
                            actor_id=self.worker_id,
                            idempotency_key=f"step_done:{task.lease_id}:{step_name}",
                            payload={"step_name": step_name, "result": merged_step_outputs[step_name]},
                        )
                        await db.commit()
                except Exception:
                    pass

                combined_history.extend(step_result.get("history", []) or [])
                if step_result.get("recording_url"):
                    recording_url = step_result.get("recording_url")
                    recording_duration = step_result.get("recording_duration")

            # If we got here, all steps produced outputs.
            # Extract amount and category for context-aware confidence calculation
            task_data = task.extracted_data or {}
            txn_amount = task_data.get("amount")
            if txn_amount is not None:
                try:
                    txn_amount = float(txn_amount)
                except (ValueError, TypeError):
                    txn_amount = None
            txn_category = task_data.get("category") or task_data.get("suggested_category")

            research_results = aggregate_research_results(
                [merged_step_outputs],
                amount=txn_amount,
                category=txn_category,
            )
            overall = research_results.get("overall_confidence") if isinstance(research_results, dict) else None
            if isinstance(overall, (int, float)):
                derived_confidence = float(overall)

            # Persist plan: completed + store aggregation for graduation/debugging
            data = task.extracted_data or {}
            plan = data.get("executor_plan") if isinstance(data, dict) else None
            if isinstance(plan, dict):
                plan["status"] = "completed"
                plan["updated_at"] = datetime.utcnow().isoformat()
                plan["research_results"] = research_results
                plan["overall_confidence"] = derived_confidence
                data["executor_plan"] = plan
                task.extracted_data = data
                await db.commit()

            output = merged_step_outputs
            result = {
                "success": True,
                "output": output,
                "history": combined_history,
                "recording_url": recording_url,
                "recording_duration": recording_duration,
            }
            success = True
        else:
            # Execute with browser-use service (single-shot for non-bank-transaction tasks).
            result = await browser_use_service.execute_task(
                task_description=task_description,
                cookies=cookies,
                local_storage=local_storage,
                extension_context=extension_context_payload,
                task_id=str(task.id),
                record_session=True,
                attempt_count=task.attempt_count,
            )
            success = bool(result.get("success", False))
            output = result.get("output")

        # Confidence is driven by the agent's JSON output (aggregated overall_confidence).
        # If we can't derive a confidence value, we return 0.0 (unknown/none) rather than a hardcoded fallback.
        confidence = derived_confidence if derived_confidence is not None else 0.0

        return {
            "success": success,
            "output": output,
            "history": result.get("history", []),
            "confidence": confidence,
            "research_results": research_results,
            "needs_reauth": result.get("needs_reauth", False),
            "reason": result.get("reason"),
            "recording_url": result.get("recording_url"),
            "recording_duration": result.get("recording_duration"),
        }

    async def _mark_needs_reauth(
        self,
        db: AsyncSession,
        context_request: BrowserContextRequest,
        message: str
    ):
        """Mark a context request as needing re-authentication."""
        context_request.status = BrowserContextRequestStatus.NEEDS_REAUTH.value
        context_request.decline_reason = message
        context_request.expires_at = datetime.utcnow() + timedelta(seconds=CONTEXT_WAIT_TIMEOUT_SECONDS)
        context_request.encrypted_context = None
        await db.commit()

    async def _finish_research(
        self,
        db: AsyncSession,
        task: Task,
        result: Dict[str, Any]
    ):
        """
        Finish research and process task based on type.

        For bank_transaction tasks: Graduate to reconciliation task
        For other tasks: Return to PENDING for human review
        """
        now = datetime.utcnow()

        # Save recording URL to task (for audit/replay)
        recording_url = result.get("recording_url")
        recording_duration = result.get("recording_duration")
        if recording_url:
            task.session_recording_url = recording_url
            task.session_recording_duration = recording_duration
            logger.info(f"Saved recording URL for task {task.id}: {recording_url}")

        # Store research artifacts
        existing_data = task.extracted_data or {}
        browser_execution = existing_data.get("browserExecution", {})
        attempts = browser_execution.get("attempts", [])

        new_confidence = result.get("confidence", task.confidence_score)

        # Durable session: persist raw output, extraction, and confidence.
        try:
            extracted = task.extracted_data or {}
            ds_meta = extracted.get("durable_session", {}) if isinstance(extracted, dict) else {}
            session_id = UUID(str(ds_meta.get("session_id"))) if ds_meta.get("session_id") else (task.source_task_id or task.id)
            fork_id = UUID(str(ds_meta.get("active_fork_id"))) if ds_meta.get("active_fork_id") else None
            if fork_id:
                await ds.append_event(
                    db,
                    session_id=session_id,
                    fork_id=fork_id,
                    event_type=ds.DurableSessionEventTypes.RAW_OUTPUT_CAPTURED,
                    actor_type="worker",
                    actor_id=self.worker_id,
                    idempotency_key=f"raw:{task.lease_id}",
                    payload={
                        "output": result.get("output"),
                        "output_type": type(result.get("output")).__name__ if result.get("output") is not None else None,
                    },
                )
                await ds.append_event(
                    db,
                    session_id=session_id,
                    fork_id=fork_id,
                    event_type=ds.DurableSessionEventTypes.EXTRACTION_COMPUTED,
                    actor_type="worker",
                    actor_id=self.worker_id,
                    idempotency_key=f"extract:{task.lease_id}",
                    payload={
                        "research_results": result.get("research_results"),
                    },
                )

                # Best-effort: emit per-step completion events based on the agent's structured JSON output.
                if task.task_type == TaskType.BANK_TRANSACTION.value:
                    import json as _json

                    parsed_output: Any = result.get("output")
                    if isinstance(parsed_output, str):
                        try:
                            parsed_output = _json.loads(parsed_output)
                        except Exception:
                            parsed_output = None

                    if isinstance(parsed_output, dict):
                        # Get the actual planned steps (not hardcoded list)
                        # Steps are determined by get_research_prompts based on amount/category
                        planned_steps = []
                        executor_plan = (task.extracted_data or {}).get("executor_plan", {})
                        if isinstance(executor_plan, dict):
                            plan_steps = executor_plan.get("steps", [])
                            if isinstance(plan_steps, list):
                                planned_steps = [s.get("name") for s in plan_steps if isinstance(s, dict)]

                        # Fallback to hardcoded list if no plan found
                        if not planned_steps:
                            planned_steps = ["gmail_invoice_search", "gmail_context_search", "calendar_event_search"]

                        for step in planned_steps:
                            if step in parsed_output:
                                entry = parsed_output.get(step)
                                # Null means "skipped" for optional steps (per prompt contract)
                                await ds.append_event(
                                    db,
                                    session_id=session_id,
                                    fork_id=fork_id,
                                    event_type=ds.DurableSessionEventTypes.STEP_COMPLETED,
                                    actor_type="worker",
                                    actor_id=self.worker_id,
                                    idempotency_key=f"step_done:{task.lease_id}:{step}",
                                    payload={
                                        "step_name": step,
                                        "skipped": entry is None,
                                        "result": entry,
                                    },
                                )
                            else:
                                # Only log as failed if this step was actually planned
                                await ds.append_event(
                                    db,
                                    session_id=session_id,
                                    fork_id=fork_id,
                                    event_type=ds.DurableSessionEventTypes.STEP_FAILED,
                                    actor_type="worker",
                                    actor_id=self.worker_id,
                                    idempotency_key=f"step_fail:{task.lease_id}:{step}",
                                    payload={
                                        "step_name": step,
                                        "reason": "missing_in_output",
                                    },
                                )

                # Checkpoint: persist artifact pointers (recording + history size) without losing references.
                await ds.append_event(
                    db,
                    session_id=session_id,
                    fork_id=fork_id,
                    event_type=ds.DurableSessionEventTypes.CHECKPOINT_CREATED,
                    actor_type="worker",
                    actor_id=self.worker_id,
                    idempotency_key=f"checkpoint:{task.lease_id}",
                    payload={
                        "recording_url": recording_url,
                        "recording_duration": recording_duration,
                        "history_count": len(result.get("history") or []),
                    },
                )

                await ds.append_event(
                    db,
                    session_id=session_id,
                    fork_id=fork_id,
                    event_type=ds.DurableSessionEventTypes.CONFIDENCE_COMPUTED,
                    actor_type="worker",
                    actor_id=self.worker_id,
                    idempotency_key=f"conf:{task.lease_id}",
                    payload={
                        "confidence": new_confidence,
                    },
                )
                await db.commit()
        except Exception as e:
            logger.debug(f"Durable session finish events failed: {e}")

        attempts.append({
            "attempt_number": task.attempt_count,
            "worker_id": self.worker_id,
            "started_at": task.leased_at.isoformat() if task.leased_at else None,
            "research_completed_at": now.isoformat(),
            "result": "research_complete",
            "output": result.get("output"),
            "history": result.get("history"),
            "suggested_category": result.get("output", {}).get("category") if isinstance(result.get("output"), dict) else None,
            "research_confidence": new_confidence,
        })

        browser_execution["attempts"] = attempts
        browser_execution["last_research_at"] = now.isoformat()
        browser_execution["research_count"] = len(attempts)
        existing_data["browserExecution"] = browser_execution
        task.extracted_data = existing_data

        # Clear lease fields
        task.lease_id = None
        task.leased_by = None
        task.lease_expires_at = None

        # CRITICAL: Commit all task changes (including recording URL) before graduation
        # This ensures the recording URL is persisted and inherited by the reconciliation task
        await db.commit()
        await db.refresh(task)

        # GRADUATION: bank_transaction -> reconciliation
        if task.task_type == 'bank_transaction':
            try:
                # Durable session: graduation attempted + preexist check
                preexisting_reconciliation_id = None
                try:
                    existing_result = await db.execute(
                        select(Task).where(
                            Task.source_task_id == task.id,
                            Task.task_type == 'reconciliation'
                        ).limit(1)
                    )
                    existing = existing_result.scalar_one_or_none()
                    if existing:
                        preexisting_reconciliation_id = str(existing.id)
                except Exception:
                    preexisting_reconciliation_id = None

                try:
                    extracted = task.extracted_data or {}
                    ds_meta = extracted.get("durable_session", {}) if isinstance(extracted, dict) else {}
                    session_id = UUID(str(ds_meta.get("session_id"))) if ds_meta.get("session_id") else (task.source_task_id or task.id)
                    fork_id = UUID(str(ds_meta.get("active_fork_id"))) if ds_meta.get("active_fork_id") else None
                    if fork_id:
                        await ds.append_event(
                            db,
                            session_id=session_id,
                            fork_id=fork_id,
                            event_type=ds.DurableSessionEventTypes.GRADUATION_ATTEMPTED,
                            actor_type="worker",
                            actor_id=self.worker_id,
                            idempotency_key=f"grad_attempt:{task.lease_id}",
                            payload={
                                "from_task_id": str(task.id),
                                "to_task_type": "reconciliation",
                                "preexisting_reconciliation_id": preexisting_reconciliation_id,
                            },
                        )
                        await db.commit()
                except Exception:
                    pass

                # Aggregate research results for graduation
                research_results = result.get("research_results", {})
                if not research_results:
                    # Build research results from browser output with context-aware confidence
                    task_data = task.extracted_data or {}
                    txn_amount = task_data.get("amount")
                    if txn_amount is not None:
                        try:
                            txn_amount = float(txn_amount)
                        except (ValueError, TypeError):
                            txn_amount = None
                    txn_category = task_data.get("category") or task_data.get("suggested_category")

                    research_results = aggregate_research_results(
                        [result.get("output", {})],
                        amount=txn_amount,
                        category=txn_category,
                    )

                # Graduate to reconciliation task
                reconciliation_task = await graduate_to_reconciliation(
                    db=db,
                    bank_transaction_task=task,
                    research_results=research_results,
                )
                if reconciliation_task.task_type != TaskType.RECONCILIATION.value:
                    logger.warning(
                        "Graduation skipped for task %s (guarded task_type=%s)",
                        task.id,
                        reconciliation_task.task_type,
                    )
                    return

                # Durable session: propagate session metadata to reconciliation extracted_data (easy lookup)
                try:
                    extracted = task.extracted_data or {}
                    ds_meta = extracted.get("durable_session", {}) if isinstance(extracted, dict) else {}
                    if isinstance(reconciliation_task.extracted_data, dict):
                        reconciliation_task.extracted_data.setdefault("durable_session", {})
                        reconciliation_task.extracted_data["durable_session"] = {
                            **(reconciliation_task.extracted_data.get("durable_session") or {}),
                            "session_id": ds_meta.get("session_id") or str(task.id),
                            "active_fork_id": ds_meta.get("active_fork_id"),
                            "last_fork_id": ds_meta.get("last_fork_id"),
                        }
                        # Carry forward executor plan snapshot for continuity in UI/debugging
                        if isinstance(extracted, dict) and extracted.get("executor_plan"):
                            reconciliation_task.extracted_data["executor_plan"] = extracted.get("executor_plan")
                        await db.commit()
                except Exception:
                    pass

                # Durable session: graduation completed
                try:
                    extracted = task.extracted_data or {}
                    ds_meta = extracted.get("durable_session", {}) if isinstance(extracted, dict) else {}
                    session_id = UUID(str(ds_meta.get("session_id"))) if ds_meta.get("session_id") else (task.source_task_id or task.id)
                    fork_id = UUID(str(ds_meta.get("active_fork_id"))) if ds_meta.get("active_fork_id") else None
                    if fork_id:
                        await ds.append_event(
                            db,
                            session_id=session_id,
                            fork_id=fork_id,
                            event_type=ds.DurableSessionEventTypes.GRADUATION_COMPLETED,
                            actor_type="worker",
                            actor_id=self.worker_id,
                            idempotency_key=f"grad_done:{task.lease_id}",
                            payload={
                                "reconciliation_task_id": str(reconciliation_task.id),
                                "updated_existing": bool(preexisting_reconciliation_id),
                                "confidence_score": reconciliation_task.confidence_score,
                                "tags": reconciliation_task.tags or [],
                                "summary": reconciliation_task.summary,
                            },
                        )
                        await db.commit()
                except Exception:
                    pass

                logger.info(
                    f"Graduated bank_transaction {task.id} -> reconciliation {reconciliation_task.id}"
                )
                return  # Don't continue with normal flow

            except Exception as e:
                logger.exception(f"Failed to graduate task {task.id}: {e}")
                # Fall through to normal pending flow on graduation failure

        # Normal flow: Return to PENDING for human review
        task.status = TaskStatus.PENDING.value
        task.confidence_score = normalize_confidence_to_percent(new_confidence)

        await db.commit()

    async def _fail_task(
        self,
        db: AsyncSession,
        task: Task,
        reason: str,
        recoverable: bool = True
    ):
        """Mark a task as failed."""
        now = datetime.utcnow()

        # CRITICAL: Refresh task from DB to get latest state (avoid race conditions)
        await db.refresh(task)

        # Guard: If task has already graduated (verified_at is set), do NOT overwrite status
        # This prevents late-arriving failures from overwriting COMPLETED status
        if task.verified_at is not None:
            logger.warning(
                f"Task {task.id} already graduated (verified_at={task.verified_at}). "
                f"Ignoring late failure: {reason}"
            )
            return

        # Guard: If task is already COMPLETED, do NOT overwrite
        if task.status == TaskStatus.COMPLETED.value:
            logger.warning(
                f"Task {task.id} already COMPLETED. Ignoring late failure: {reason}"
            )
            return

        will_retry = recoverable and task.attempt_count < task.max_attempts

        if will_retry:
            # In Choreo mode, retries should remain in the queued-for-agent lane:
            #   status='leased' AND lease_id IS NULL
            # Legacy mode uses PENDING as the worker queue.
            task.status = TaskStatus.LEASED.value if settings.CHOREO_ENABLED else TaskStatus.PENDING.value
        else:
            task.status = TaskStatus.FAILED.value

        # Clear lease fields
        task.lease_id = None
        task.leased_by = None
        task.lease_expires_at = None

        # Store failure info
        existing_data = task.extracted_data or {}
        browser_execution = existing_data.get("browserExecution", {})
        attempts = browser_execution.get("attempts", [])

        attempts.append({
            "attempt_number": task.attempt_count,
            "worker_id": self.worker_id,
            "started_at": task.leased_at.isoformat() if task.leased_at else None,
            "failed_at": now.isoformat(),
            "result": "failed",
            "error": {
                "reason": reason,
                "recoverable": recoverable,
            },
        })

        browser_execution["attempts"] = attempts
        existing_data["browserExecution"] = browser_execution
        task.extracted_data = existing_data

        await db.commit()

        # Create context request and notification when task fails
        if not will_retry and task.business_profile_id:
            try:
                # Build input_schema for Agent GUI Protocol based on failure reason
                input_schema = self._build_agent_input_schema(reason, task)

                # Determine message based on reason
                if "auth" in reason.lower() or "login" in reason.lower() or "reauth" in reason.lower():
                    title = "Research Worker needs login help"
                    message = f"Task '{task.summary}' requires authentication. Please provide browser context."
                elif "context" in reason.lower():
                    title = "Research Worker needs context"
                    message = f"Task '{task.summary}' requires additional context to proceed."
                elif "browser_service" in reason.lower():
                    title = "Browser service unavailable"
                    message = f"Research Worker couldn't connect to browser service for '{task.summary}'."
                else:
                    title = "Task needs human attention"
                    message = f"Research Worker couldn't complete '{task.summary}'. Reason: {reason}"

                # Create a context request for Agent GUI Protocol
                context_request = ContextRequest(
                    task_id=task.id,
                    request_type=ContextType.AGENT_INPUT.value,
                    message=message,
                    status=ContextRequestStatus.PENDING.value,
                    input_schema=input_schema,
                    requested_by_agent=True,
                    agent_context={
                        "reason": reason,
                        "step": "research_failed",
                        "attempts": task.attempt_count,
                        "worker_id": self.worker_id,
                        "task_summary": task.summary,
                    },
                )
                db.add(context_request)
                await db.commit()
                await db.refresh(context_request)

                logger.info(f"Created context request {context_request.id} for task {task.id}")

                # Create notifications with context_request_id so UI can open the form
                priority = NotificationPriority.HIGH.value
                await notify_profile_members(
                    db=db,
                    business_profile_id=task.business_profile_id,
                    notification_type=NotificationType.AGENT_NEEDS_INPUT.value,
                    title=title,
                    message=message,
                    priority=priority,
                    task_id=task.id,
                    context_request_id=context_request.id,
                    data={
                        "reason": reason,
                        "attempt_count": task.attempt_count,
                        "max_attempts": task.max_attempts,
                        "worker_id": self.worker_id,
                        "context_request_id": str(context_request.id),
                    },
                )
                logger.info(f"Notification created for task {task.id} with context request {context_request.id}")
            except Exception as e:
                logger.error(f"Failed to create context request/notification for task {task.id}: {e}")

    async def _create_agent_input_request(
        self,
        db: AsyncSession,
        task: Task,
        input_schema: dict,
        agent_context: dict,
    ):
        """
        Create a context request with agent-provided schema (Agent GUI Protocol).

        This is called when the browser-use agent requests user input dynamically.
        The agent itself defines what input it needs via JSON Schema.
        """
        # Mark task as waiting for input (but keep lease so it doesn't get picked up)
        task.status = TaskStatus.NEEDS_CONTEXT.value

        # Create context request with agent-provided schema
        title = input_schema.get("title", "Agent needs input")
        description = input_schema.get("description", "The agent needs additional information to continue.")

        context_request = ContextRequest(
            task_id=task.id,
            request_type=ContextType.AGENT_INPUT.value,
            message=description,
            status=ContextRequestStatus.PENDING.value,
            input_schema=input_schema,
            requested_by_agent=True,
            agent_context={
                **agent_context,
                "worker_id": self.worker_id,
                "task_summary": task.summary,
                "attempt_count": task.attempt_count,
            },
        )
        db.add(context_request)
        await db.commit()
        await db.refresh(context_request)

        logger.info(f"Created agent input request {context_request.id} for task {task.id}: {title}")

        # Clear lease so task isn't processed again until input is provided
        task.lease_id = None
        task.leased_by = None
        task.lease_expires_at = None
        await db.commit()

        # Create notification with context_request_id
        if task.business_profile_id:
            try:
                await notify_profile_members(
                    db=db,
                    business_profile_id=task.business_profile_id,
                    notification_type=NotificationType.AGENT_NEEDS_INPUT.value,
                    title=title,
                    message=description,
                    priority=NotificationPriority.HIGH.value,
                    task_id=task.id,
                    context_request_id=context_request.id,
                    data={
                        "input_schema_title": title,
                        "agent_context": agent_context,
                        "worker_id": self.worker_id,
                    },
                )
                logger.info(f"Notification sent for agent input request {context_request.id}")
            except Exception as e:
                logger.error(f"Failed to send notification for agent input request: {e}")

    def _build_agent_input_schema(self, reason: str, task: Task) -> dict:
        """Build JSON Schema for Agent GUI Protocol based on failure reason."""
        reason_lower = reason.lower()

        # Auth/login failure schema
        if any(kw in reason_lower for kw in ['auth', 'login', 'reauth', 'session', '2fa']):
            return {
                "type": "object",
                "title": "Authentication Required",
                "description": "The research agent needs help accessing a service. Please choose how to proceed.",
                "properties": {
                    "action": {
                        "type": "string",
                        "title": "What should we do?",
                        "enum": ["provide_context", "retry_later", "skip_research", "provide_manual"],
                        "enumNames": [
                            "I'll provide browser context (extension)",
                            "Retry later (I'll log in first)",
                            "Skip this research step",
                            "I'll provide the information manually"
                        ]
                    },
                    "manual_info": {
                        "type": "string",
                        "title": "Manual Information (if applicable)",
                        "format": "textarea",
                        "description": "If you chose to provide information manually, enter it here"
                    }
                },
                "required": ["action"]
            }

        # Context timeout/declined schema
        if any(kw in reason_lower for kw in ['context_timeout', 'context_declined', 'timeout']):
            return {
                "type": "object",
                "title": "Browser Context Needed",
                "description": "The research agent needs browser context to proceed. This typically means cookies/session from your browser.",
                "properties": {
                    "action": {
                        "type": "string",
                        "title": "What should we do?",
                        "enum": ["provide_context", "skip_research", "provide_manual"],
                        "enumNames": [
                            "I'll provide browser context now",
                            "Skip this research step",
                            "I'll provide the information manually"
                        ]
                    },
                    "manual_info": {
                        "type": "string",
                        "title": "Manual Information",
                        "format": "textarea",
                        "description": "Provide any relevant information about this transaction"
                    }
                },
                "required": ["action"]
            }

        # Browser service unavailable
        if "browser_service" in reason_lower:
            return {
                "type": "object",
                "title": "Service Unavailable",
                "description": "The browser research service is currently unavailable.",
                "properties": {
                    "action": {
                        "type": "string",
                        "title": "What should we do?",
                        "enum": ["retry_later", "skip_research", "provide_manual"],
                        "enumNames": [
                            "Retry later",
                            "Skip research and review manually",
                            "I'll provide the information manually"
                        ]
                    },
                    "manual_info": {
                        "type": "string",
                        "title": "Manual Information",
                        "format": "textarea",
                        "description": "Provide any relevant information about this transaction"
                    }
                },
                "required": ["action"]
            }

        # Generic fallback schema
        return {
            "type": "object",
            "title": "Research Worker Needs Help",
            "description": f"The research agent encountered an issue: {reason}",
            "properties": {
                "action": {
                    "type": "string",
                    "title": "How would you like to proceed?",
                    "enum": ["retry", "skip", "provide_manual"],
                    "enumNames": [
                        "Retry the research",
                        "Skip and review manually",
                        "Provide information manually"
                    ]
                },
                "additional_context": {
                    "type": "string",
                    "title": "Additional Context",
                    "format": "textarea",
                    "description": "Any additional information that might help"
                }
            },
            "required": ["action"]
        }


async def run_worker(business_profile_id: Optional[UUID] = None):
    """
    Run a worker for a specific business profile.

    This can be called from a CLI command or background task.
    """
    worker = WorkerExecutor(business_profile_id=business_profile_id)
    await worker.run_loop()


# CLI entry point
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Run the backend worker executor")
    parser.add_argument("--profile", type=str, help="Business profile ID to process tasks for")
    args = parser.parse_args()

    profile_id = UUID(args.profile) if args.profile else None
    asyncio.run(run_worker(profile_id))
