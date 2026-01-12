"""
Backend Worker Executor Service

This worker does RESEARCH and CONTEXT GATHERING, NOT task approval.

DOES:
- Poll /lease-task to acquire low-confidence tasks
- Gather context via browser-use or API
- Update confidence_score based on research
- Return task to PENDING for human review
- Log all agent activity via chat traces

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
from sqlalchemy import and_
from sqlalchemy import and_, or_

from app.core.database import get_async_session
from app.core.config import settings
from app.models.task import Task, TaskStatus, TaskType, SourceStatus
from app.models.business_settings import BusinessSettings
from app.models.browser_context import BrowserContextRequest, BrowserContextRequestStatus
from app.models.notification import NotificationType, NotificationPriority
from app.models.context import ContextRequest, ContextType, ContextRequestStatus
from app.services.research_prompts import get_research_prompts, aggregate_research_results
from app.services.graduation import graduate_to_reconciliation
from app.api.v1.notifications import notify_profile_members
from app.services.trace_logger import trace_chat
from app.services.prompt_manager import PromptManager

logger = logging.getLogger(__name__)

WORKER_RUNNING = False
WORKER_HEARTBEAT: Optional[datetime] = None
WORKER_LAST_ERROR: Optional[str] = None

# Configuration
POLL_INTERVAL_SECONDS = 60
CONTEXT_WAIT_TIMEOUT_SECONDS = 300  # 5 minutes
LEASE_DURATION_SECONDS = 90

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
LOW_CONFIDENCE_THRESHOLD = 0.5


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

    async def run_loop(self):
        """Main worker loop that continuously processes tasks."""
        global WORKER_RUNNING, WORKER_HEARTBEAT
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
                await self._process_next_task()
            except Exception as e:
                global WORKER_LAST_ERROR
                WORKER_LAST_ERROR = str(e)
                logger.exception(f"Error in worker loop: {e}")

            WORKER_HEARTBEAT = datetime.utcnow()
            # Wait before polling again
            await asyncio.sleep(POLL_INTERVAL_SECONDS)

        WORKER_RUNNING = False
        logger.info(f"Worker {self.worker_id} stopped")

    async def _check_browser_service(self) -> bool:
        """Check if the browser service container is available."""
        if not settings.BROWSER_SERVICE_URL:
            logger.warning("BROWSER_SERVICE_URL not configured - browser mode will use local execution")
            return True  # Local execution fallback

        health_url = f"{settings.BROWSER_SERVICE_URL.rstrip('/')}/health"
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(health_url)
                if response.status_code == 200:
                    logger.info(f"Browser service is healthy at {settings.BROWSER_SERVICE_URL}")
                    return True
                else:
                    logger.warning(f"Browser service returned status {response.status_code}")
                    return False
        except httpx.RequestError as e:
            logger.warning(f"Cannot connect to browser service at {settings.BROWSER_SERVICE_URL}: {e}")
            return False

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
        """
        Attempt to lease and process the next available task.

        IMPORTANT: We don't hold database connections during long browser operations.
        This prevents connection pool exhaustion and timeout issues with Supabase/PgBouncer.
        """
        task_id = None
        effective_mode = None

        # Phase 1: Lease task (quick DB operation)
        async with get_async_session() as db:
            task = await self._lease_task(db)
            if not task:
                logger.debug(f"No tasks available for profile {self.business_profile_id}")
                return

            task_id = task.id
            self._current_task = task

            # Determine effective execution mode
            effective_mode = task.execution_mode
            confidence_score = task.confidence_score if task.confidence_score is not None else 0.0
            if confidence_score < LOW_CONFIDENCE_THRESHOLD:
                domains = self._get_required_domains(task)
                if domains:
                    effective_mode = "browser"
                    task.execution_mode = "browser"
                    await db.commit()
                    logger.info(
                        f"Switched task {task.id} to browser mode due to low confidence ({confidence_score:.2f})"
                    )

            logger.info(
                f"Leased task {task.id} (type: {task.task_type}, mode: {effective_mode}, confidence: {confidence_score:.2f})"
            )
            # Commit and close this session before long-running operations

        # Phase 2: Execute (potentially long-running, NO database connection held)
        try:
            if effective_mode == "browser":
                # Browser mode needs fresh session for context request, but releases it before execution
                result = await self._execute_browser_mode_safe(task_id)
            else:
                # API mode is quick, can use single session
                async with get_async_session() as db:
                    task = await db.get(Task, task_id)
                    if not task:
                        logger.error(f"Task {task_id} not found after lease")
                        return
                    result = await self._execute_api_mode(db, task)
                    await self._process_result(db, task, result)
                    return

            # Phase 3: Process result with fresh connection
            async with get_async_session() as db:
                # Re-fetch task with fresh session
                task = await db.get(Task, task_id)
                if not task:
                    logger.error(f"Task {task_id} not found after browser execution")
                    return
                await self._process_result(db, task, result)

        except Exception as e:
            logger.exception(f"Error executing task {task_id}: {e}")
            # Try to mark failed with fresh connection
            try:
                async with get_async_session() as db:
                    task = await db.get(Task, task_id)
                    if task:
                        await self._fail_task(db, task, reason=str(e), recoverable=True)
            except Exception as fail_err:
                logger.exception(f"Failed to mark task {task_id} as failed: {fail_err}")

        finally:
            self._current_task = None

    async def _execute_browser_mode_safe(self, task_id: UUID) -> Dict[str, Any]:
        """
        Execute browser mode without holding database connections during long operations.

        This method:
        1. Gets task data and creates context request (quick DB)
        2. Releases DB connection
        3. Executes browser task (long-running, no DB)
        4. Returns result for processing with fresh connection
        """
        # Get task data and check for stored cookies
        async with get_async_session() as db:
            task = await db.get(Task, task_id)
            if not task:
                return {"success": False, "reason": "task_not_found"}

            # Check for stored cookies first (simple push approach)
            stored_cookies = await self._get_stored_cookies(db, task.business_profile_id)

        # Execute with stored cookies (no DB connection held)
        if stored_cookies and stored_cookies.get('cookies'):
            async with get_async_session() as db:
                task = await db.get(Task, task_id)
            logger.info(f"Using stored cookies for task {task_id}")
            return await self._execute_with_stored_cookies(task, stored_cookies)

        # Fall back to context request flow
        async with get_async_session() as db:
            task = await db.get(Task, task_id)
            if not task:
                return {"success": False, "reason": "task_not_found"}
            return await self._execute_browser_mode(db, task)

    async def _process_result(self, db: AsyncSession, task: Task, result: Dict[str, Any]):
        """Process execution result and update task status."""
        # Save recording info early - regardless of other outcomes
        # This ensures recordings are captured even when agent requests input
        if result.get('recording_url'):
            task.session_recording_url = result['recording_url']
            logger.info(f"Stored recording URL for task {task.id}: {result['recording_url']}")
        if result.get('recording_duration'):
            task.session_recording_duration = result['recording_duration']

        # Check if agent requested user input via Agent GUI Protocol
        if result.get("needs_input"):
            logger.info(f"Task {task.id}: Agent requested user input via Agent GUI Protocol")
            # Commit recording info before creating input request
            await db.commit()
            await self._create_agent_input_request(
                db=db,
                task=task,
                input_schema=result.get("input_schema", {}),
                agent_context=result.get("agent_context", {}),
            )
            return

        # Hard failures that require human intervention - don't try to graduate
        if result.get("needs_human") or result.get("needs_reauth"):
            reason = result.get("reason", "needs_human_input")

            # If auth failed, request cookie refresh from extension
            if result.get("needs_reauth"):
                await self._request_cookie_refresh(
                    db=db,
                    business_profile_id=task.business_profile_id,
                    reason=reason,
                    domains=self._get_required_domains(task),
                )

            await self._fail_task(db, task, reason=reason, recoverable=False)
            logger.info(f"Task {task.id} needs human intervention: {reason}")
            return

        # For bank_transaction tasks, always try to graduate (even on soft failures)
        # This allows research to be captured and task to move to reconciliation
        # with a "needs_context" tag if browser didn't find much
        if task.task_type == 'bank_transaction':
            await self._finish_research(db, task, result)
            if result.get("success") is False:
                logger.info(f"Task {task.id}: Browser execution returned failure, graduated with limited findings")
            else:
                logger.info(f"Task {task.id}: Research complete, graduated to reconciliation")
            return

        # For other task types: standard success/failure handling
        if result.get("success") is False:
            reason = result.get("reason", "execution_failed")
            await self._fail_task(db, task, reason=reason, recoverable=True)
            logger.info(f"Task {task.id} failed: {reason}")
        else:
            await self._finish_research(db, task, result)
            logger.info(f"Research complete for task {task.id}, returned to pending for human review")

    async def _lease_task(self, db: AsyncSession) -> Optional[Task]:
        """
        Acquire a lease on the next runnable task.

        Uses SELECT FOR UPDATE with SKIP LOCKED to prevent race conditions.
        """
        now = datetime.utcnow()
        paused_business_ids = []
        if self.business_profile_id:
            pause_result = await db.execute(
                select(BusinessSettings.worker_queue_paused).where(
                    BusinessSettings.business_profile_id == self.business_profile_id
                )
            )
            queue_paused = pause_result.scalar_one_or_none()
            if queue_paused:
                logger.info(f"Worker queue paused for business {self.business_profile_id}")
                return None
        else:
            paused_result = await db.execute(
                select(BusinessSettings.business_profile_id).where(
                    BusinessSettings.worker_queue_paused.is_(True)
                )
            )
            paused_business_ids = [row[0] for row in paused_result.all()]

        # First, reset any expired leases back to pending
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

        # Find the oldest runnable task
        query = (
            select(Task)
            .where(
                and_(
                    Task.task_type == TaskType.BANK_TRANSACTION.value,  # MVP: only bank transactions
                    Task.status == TaskStatus.PENDING.value,
                    Task.attempt_count < Task.max_attempts,
                    Task.deleted_at.is_(None),
                    Task.source_status == SourceStatus.ACTIVE.value,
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
        elif paused_business_ids:
            query = query.where(
                Task.business_profile_id.is_(None)
                | Task.business_profile_id.notin_(paused_business_ids)
            )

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
                "confidence": 0.3,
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

    async def _get_stored_cookies(self, db: AsyncSession, business_profile_id) -> dict:
        """Get stored cookies for the business profile (simple direct approach)."""
        from app.models.browser_context import StoredBrowserContext
        result = await db.execute(
            select(StoredBrowserContext).where(
                StoredBrowserContext.business_profile_id == business_profile_id
            )
        )
        stored = result.scalar_one_or_none()
        if stored:
            return {
                'cookies': stored.cookies or [],
                'domains': stored.domains or [],
                'user_agent': stored.user_agent,
            }
        return None

    async def _request_cookie_refresh(
        self,
        db: AsyncSession,
        business_profile_id,
        reason: str,
        domains: list,
    ):
        """
        Request cookie refresh from the extension.

        Sets refresh_requested=True on StoredBrowserContext so the extension
        knows to push fresh cookies. The extension polls /refresh-status endpoint.
        """
        from app.models.browser_context import StoredBrowserContext

        result = await db.execute(
            select(StoredBrowserContext).where(
                StoredBrowserContext.business_profile_id == business_profile_id
            )
        )
        stored = result.scalar_one_or_none()

        if stored:
            stored.refresh_requested = True
            stored.refresh_requested_at = datetime.utcnow()
            stored.refresh_reason = reason
            stored.refresh_domains = domains
            await db.commit()
            logger.info(
                f"Requested cookie refresh for profile {business_profile_id}: {reason} (domains: {domains})"
            )
        else:
            # No stored context exists - create one with refresh request
            new_stored = StoredBrowserContext(
                business_profile_id=business_profile_id,
                cookies=[],
                domains=[],
                refresh_requested=True,
                refresh_requested_at=datetime.utcnow(),
                refresh_reason=reason,
                refresh_domains=domains,
            )
            db.add(new_stored)
            await db.commit()
            logger.info(
                f"Created StoredBrowserContext with refresh request for profile {business_profile_id}"
            )

    async def _get_vendor_context(self, db: AsyncSession, task: Task) -> Dict[str, Any]:
        """
        Get vendor/supplier context from historical data.

        Queries:
        - vendor_patterns from BusinessProfile for category hints
        - Past completed tasks for same vendor to get pricing history

        Returns dict with vendor context to inject into prompts.
        """
        from app.models.task import BusinessProfile
        from sqlalchemy import func

        extracted_data = task.extracted_data or {}
        contact_name = extracted_data.get('contact_name', '')
        contact_id = extracted_data.get('contact_id')

        context = {
            'vendor_known': False,
            'vendor_category': None,
            'vendor_account_code': None,
            'vendor_notes': None,
            'historical_transactions': [],
            'avg_amount': None,
            'total_transactions': 0,
            'last_transaction_date': None,
        }

        if not contact_name:
            return context

        # Get vendor patterns from BusinessProfile
        if task.business_profile_id:
            result = await db.execute(
                select(BusinessProfile).where(
                    BusinessProfile.id == task.business_profile_id
                )
            )
            profile = result.scalar_one_or_none()

            if profile and profile.vendor_patterns:
                # Look for matching vendor pattern
                vendor_patterns = profile.vendor_patterns or {}
                for vendor_key, pattern_data in vendor_patterns.items():
                    # Case-insensitive match on vendor name
                    if vendor_key.lower() in contact_name.lower() or contact_name.lower() in vendor_key.lower():
                        context['vendor_known'] = True
                        if isinstance(pattern_data, dict):
                            context['vendor_category'] = pattern_data.get('category')
                            context['vendor_account_code'] = pattern_data.get('default_account_code')
                            context['vendor_notes'] = pattern_data.get('notes')
                        else:
                            # Legacy format - just category string
                            context['vendor_category'] = pattern_data
                        break

        # Query past transactions for this vendor (by contact_id or contact_name)
        try:
            from sqlalchemy.dialects.postgresql import JSONB
            from sqlalchemy import cast, String

            # Build query for past completed/approved tasks from same vendor
            conditions = [
                Task.business_profile_id == task.business_profile_id,
                Task.status.in_([TaskStatus.COMPLETED.value, TaskStatus.APPROVED.value]),
                Task.id != task.id,  # Exclude current task
            ]

            if contact_id:
                # Prefer matching by contact_id if available
                conditions.append(
                    cast(Task.extracted_data['contact_id'], String) == contact_id
                )
            else:
                # Fall back to contact_name match
                conditions.append(
                    cast(Task.extracted_data['contact_name'], String) == contact_name
                )

            result = await db.execute(
                select(Task)
                .where(and_(*conditions))
                .order_by(Task.created_at.desc())
                .limit(10)  # Last 10 transactions
            )
            past_tasks = result.scalars().all()

            if past_tasks:
                amounts = []
                for past_task in past_tasks:
                    past_data = past_task.extracted_data or {}
                    amount = past_data.get('amount')
                    if amount is not None:
                        try:
                            amounts.append(float(amount))
                        except (ValueError, TypeError):
                            pass

                    context['historical_transactions'].append({
                        'date': past_data.get('date'),
                        'amount': amount,
                        'currency': past_data.get('currency'),
                        'category': past_data.get('category'),
                        'status': past_task.status,
                    })

                context['total_transactions'] = len(past_tasks)
                if amounts:
                    context['avg_amount'] = round(sum(amounts) / len(amounts), 2)
                if past_tasks:
                    last_task = past_tasks[0]
                    last_data = last_task.extracted_data or {}
                    context['last_transaction_date'] = last_data.get('date')

        except Exception as e:
            logger.warning(f"Failed to fetch vendor history: {e}")

        return context

    async def _execute_with_stored_cookies(self, task: Task, stored_cookies: dict) -> Dict[str, Any]:
        """Execute task using stored cookies via browser-use service with comprehensive trace logging."""
        from app.services.browser_use import browser_use_service
        from datetime import datetime

        cookies = stored_cookies.get('cookies', [])
        domains = stored_cookies.get('domains', [])
        logger.info(f"Executing task {task.id} with {len(cookies)} stored cookies via browser-use")

        # Create trace logger for this execution
        async with get_async_session() as trace_db:
            async with trace_chat(
                trace_db,
                task_id=task.id,
                business_profile_id=task.business_profile_id,
                context_type="browser_research",
                prompt_key="gmail_invoice_search" if task.task_type == 'bank_transaction' else None,
            ) as trace:
                trace.set_model("kimi-k2-thinking", "nebius")
                trace.set_title(f"Research: {task.summary[:100]}")

                # Step 1: Log task leased
                await trace.log_task_leased(
                    task_id=str(task.id),
                    task_type=task.task_type,
                    confidence=task.confidence_score
                )

                # Step 2: Log cookies loaded from database
                await trace.log_cookies_loaded(
                    cookie_count=len(cookies),
                    domains=domains
                )

                # Step 3: Build task description with prompt tracing (pass db to avoid nested sessions)
                task_description, prompt_info = await self._build_task_description_with_trace(task, trace, db=trace_db)

                # Step 4: Log the task description as system message
                await trace.log_system_message(task_description[:2000])

                browser_start_time = datetime.utcnow()

                try:
                    # Step 5: Log browser container starting
                    await trace.log_browser_started(task_description_preview=task_description[:200])

                    # Log browser-use tool call
                    tool_call = await trace.log_tool_call(
                        "browser_use_execute",
                        arguments={
                            "task_description_preview": task_description[:500],
                            "cookie_count": len(cookies),
                            "record_session": True,
                        }
                    )
                    await trace.start_tool_call(tool_call)

                    # CHECKPOINT: Commit traces before long-running browser execution
                    # This ensures traces are persisted even if DB connection times out
                    await trace.checkpoint()
                    logger.info(f"Task {task.id}: Checkpoint saved before browser execution")

                    # Call browser-use service with stored cookies
                    result = await browser_use_service.execute_task(
                        task_description=task_description,
                        cookies=cookies,
                        local_storage=[],
                        extension_context=None,
                        task_id=str(task.id),
                        record_session=True,
                    )

                    browser_duration_ms = int((datetime.utcnow() - browser_start_time).total_seconds() * 1000)

                    # Add context source to result first (before any DB operations)
                    result['context_source'] = 'stored_cookies'
                    old_confidence = task.confidence_score or 0.0

                    if result.get('success'):
                        result['confidence'] = result.get('confidence', 0.75)
                        result['research_completed'] = True
                    else:
                        result['confidence'] = 0.3
                        result['research_completed'] = False

                    # Try to log post-execution traces (may fail if DB connection timed out)
                    try:
                        # Complete tool call
                        await trace.complete_tool_call(
                            tool_call,
                            output={
                                "success": result.get("success"),
                                "has_output": bool(result.get("output")),
                                "history_count": len(result.get("history", [])),
                            }
                        )

                        # Step 6: Log browser completion
                        await trace.log_browser_completed(
                            success=result.get("success", False),
                            history_count=len(result.get("history", [])),
                            duration_ms=browser_duration_ms
                        )

                        # Step 7: Process result and log confidence changes
                        if result.get('success'):
                            # Log result processing
                            await trace.log_result_processed("browser_research", {
                                "success": True,
                                "output_length": len(str(result.get("output", "")))
                            })

                            # Log confidence update
                            await trace.log_confidence_updated(
                                old_confidence=old_confidence,
                                new_confidence=result['confidence'],
                                reason="Research completed successfully"
                            )
                        else:
                            # Check for reauth needed
                            if result.get('needs_reauth'):
                                logger.warning(f"Task {task.id} needs re-authentication")
                                await trace.log_reauth_needed(domains=domains, reason="Session expired or invalid")

                            # Log result processing
                            await trace.log_result_processed("browser_research", {
                                "success": False,
                                "needs_reauth": result.get("needs_reauth", False)
                            })

                        # Log assistant response with result summary
                        await trace.log_assistant_message(
                            json_response={
                                "success": result.get("success"),
                                "confidence": result.get("confidence"),
                                "research_completed": result.get("research_completed"),
                            }
                        )

                        # Final checkpoint to persist post-execution traces
                        await trace.checkpoint()
                        logger.info(f"Task {task.id}: Post-execution traces committed")

                    except Exception as trace_error:
                        # DB connection may have timed out during long browser execution
                        # Log the error but still return the result (pre-execution traces were already checkpointed)
                        logger.warning(
                            f"Task {task.id}: Post-execution trace logging failed (connection may have timed out): {trace_error}. "
                            f"Pre-execution traces were checkpointed successfully."
                        )

                    return result

                except Exception as e:
                    logger.error(f"Browser-use execution failed for task {task.id}: {e}")
                    await trace.log_task_failed(
                        task_id=str(task.id),
                        error=str(e),
                        stage="browser_execution"
                    )
                    return {
                        "success": False,
                        "confidence": 0.3,
                        "research_completed": False,
                        "context_source": "stored_cookies",
                        "reason": str(e),
                    }

    async def _build_task_description(self, task: Task) -> str:
        """
        Build composite task description from database prompts.

        For bank_transaction tasks, builds a multi-step research prompt that includes:
        1. gmail_invoice_search (always)
        2. gmail_context_search (if amount > 100)
        3. calendar_event_search (if travel category)

        Prompts must be synced via PromptManager.sync_all_prompts() on startup.
        """
        async with get_async_session() as db:
            composite, _ = await self._build_composite_research_prompt(task, db)
            return composite

    async def _build_composite_research_prompt(
        self,
        task: Task,
        db: AsyncSession,
        trace=None
    ) -> tuple:
        """
        Build a composite multi-step research prompt.

        Determines which prompts to include based on task data:
        - gmail_invoice_search: Always for bank_transaction
        - gmail_context_search: If amount > 100
        - calendar_event_search: If category is travel-related

        Returns tuple of (composite_prompt, prompt_info) where prompt_info contains
        metadata about which prompts were included.

        Args:
            task: The task to build description for
            db: Database session
            trace: Optional trace logger for audit trail
        """
        from app.services.research_prompts import format_date_range

        extracted_data = task.extracted_data or {}
        manager = PromptManager(db)

        # For non-bank_transaction tasks, use single prompt
        if task.task_type != 'bank_transaction':
            prompt_key = f"{task.task_type}_research"
            prompt = await manager.load_prompt(prompt_key)
            if not prompt:
                raise ValueError(
                    f"Required prompt '{prompt_key}' not found in database. "
                    f"Add prompt to backend/prompts/ and run sync_all_prompts()."
                )
            if trace:
                await trace.log_prompt_loaded(prompt_key=prompt.key, version=prompt.version, source="database")
                await trace.log_prompt_rendered(prompt_key=prompt.key, variables=extracted_data)

            rendered = manager.render(prompt, extracted_data)
            return rendered, {"source": "database", "prompt_key": prompt.key, "version": prompt.version, "prompts_used": [prompt.key]}

        # Build variables for bank_transaction
        transaction_date = extracted_data.get('date', '')
        date_range_start, date_range_end = format_date_range(transaction_date)

        # Get vendor context (pricing history, known patterns)
        vendor_context = await self._get_vendor_context(db, task)

        # Use vendor category if known, otherwise fall back to extracted category
        effective_category = vendor_context.get('vendor_category') or extracted_data.get('category', 'General')

        variables = {
            'vendor_name': extracted_data.get('contact_name', 'Unknown'),
            'amount': str(extracted_data.get('amount', 0)),
            'currency': extracted_data.get('currency', 'USD'),
            'transaction_date': transaction_date,
            'reference': extracted_data.get('reference', ''),
            'description': task.summary or '',
            'category': effective_category,
            'date_range_start': date_range_start,
            'date_range_end': date_range_end,
            # Vendor context
            'vendor_known': 'Yes' if vendor_context.get('vendor_known') else 'No',
            'vendor_avg_amount': str(vendor_context.get('avg_amount', 'N/A')),
            'vendor_total_transactions': str(vendor_context.get('total_transactions', 0)),
            'vendor_last_transaction': vendor_context.get('last_transaction_date', 'N/A'),
            'vendor_account_code': vendor_context.get('vendor_account_code', 'N/A'),
            'vendor_notes': vendor_context.get('vendor_notes', ''),
        }

        # Log vendor context if trace available
        if trace and vendor_context.get('vendor_known'):
            await trace.log_context_loaded("vendor_history", {
                "vendor_known": vendor_context.get('vendor_known'),
                "avg_amount": vendor_context.get('avg_amount'),
                "total_transactions": vendor_context.get('total_transactions'),
            })

        # Determine which prompts to include
        prompts_to_run = []

        # 1. ALWAYS: Gmail invoice search (priority 10)
        prompts_to_run.append({
            'key': 'gmail_invoice_search',
            'tab': 'Tab 1: Gmail',
            'reason': 'Find invoice/receipt for transaction',
            'priority': 10,
        })

        # 2. IF amount > 100: Gmail context search (priority 5)
        try:
            amount = float(str(variables['amount']).replace(',', ''))
            if amount > 100:
                prompts_to_run.append({
                    'key': 'gmail_context_search',
                    'tab': 'Tab 1: Gmail (same tab)',
                    'reason': 'High-value transaction - gather additional context',
                    'priority': 5,
                })
        except (ValueError, TypeError):
            pass

        # 3. IF travel category: Calendar event search (priority 3)
        travel_categories = ['travel', 'flight', 'hotel', 'accommodation', 'transport', 'conference', 'airfare']
        category = variables.get('category', '').lower()
        if any(cat in category for cat in travel_categories):
            prompts_to_run.append({
                'key': 'calendar_event_search',
                'tab': 'Tab 2: Google Calendar (new tab)',
                'reason': 'Travel expense - find related calendar events',
                'priority': 3,
            })

        # Sort by priority (highest first)
        prompts_to_run.sort(key=lambda p: p['priority'], reverse=True)

        # Load and render each prompt
        rendered_sections = []
        prompts_used = []

        for i, prompt_info in enumerate(prompts_to_run, 1):
            prompt = await manager.load_prompt(prompt_info['key'])
            if not prompt:
                raise ValueError(
                    f"Required prompt '{prompt_info['key']}' not found in database. "
                    "Run PromptManager.sync_all_prompts() to sync prompts from YAML files."
                )

            if trace:
                await trace.log_prompt_loaded(
                    prompt_key=prompt.key,
                    version=prompt.version,
                    source="database"
                )

            rendered = manager.render(prompt, variables)
            prompts_used.append({
                'key': prompt.key,
                'version': prompt.version,
                'tab': prompt_info['tab'],
                'reason': prompt_info['reason'],
            })

            rendered_sections.append(f"""
## Research Task {i}: {prompt_info['key'].replace('_', ' ').title()}
**Location:** {prompt_info['tab']}
**Purpose:** {prompt_info['reason']}

{rendered}
""")

        # Build included_searches JSON snippet for output format
        included_searches_parts = []
        included_searches_parts.append('"gmail_invoice_search": { "found_invoice": true/false, "confidence": 0.0-1.0, "invoice_details": { ... }, "search_queries_tried": ["..."] }')
        if any(p['key'] == 'gmail_context_search' for p in prompts_used):
            included_searches_parts.append('"gmail_context_search": { "context_found": true/false, "confidence": 0.0-1.0, "context_details": { ... } }')
        if any(p['key'] == 'calendar_event_search' for p in prompts_used):
            included_searches_parts.append('"calendar_event_search": { "event_found": true/false, "confidence": 0.0-1.0, "event_details": { ... } }')
        included_searches = ',\n      '.join(included_searches_parts) + ','

        # Load composite strategy prompt from database
        strategy_prompt = await manager.load_prompt('composite_research_strategy')
        if not strategy_prompt:
            raise ValueError(
                "Required prompt 'composite_research_strategy' not found in database. "
                "Run PromptManager.sync_all_prompts() to sync prompts from YAML files."
            )

        if trace:
            await trace.log_prompt_loaded(
                prompt_key=strategy_prompt.key,
                version=strategy_prompt.version,
                source="database"
            )

        # Render composite strategy with variables (including vendor context)
        strategy_variables = {
            'task_count': str(len(prompts_to_run)),
            'vendor_name': variables['vendor_name'],
            'currency': variables['currency'],
            'amount': variables['amount'],
            'transaction_date': variables['transaction_date'],
            'category': variables['category'],
            'research_tasks': ''.join(rendered_sections),
            'included_searches': included_searches,
            # Vendor context
            'vendor_known': variables['vendor_known'],
            'vendor_avg_amount': variables['vendor_avg_amount'],
            'vendor_total_transactions': variables['vendor_total_transactions'],
            'vendor_last_transaction': variables['vendor_last_transaction'],
            'vendor_account_code': variables['vendor_account_code'],
            'vendor_notes': variables.get('vendor_notes', ''),
        }

        composite = manager.render(strategy_prompt, strategy_variables)

        if trace:
            await trace.log_prompt_rendered(
                prompt_key="composite_research",
                variables={**variables, 'prompts_included': [p['key'] for p in prompts_used]}
            )

        prompt_info = {
            "source": "database",
            "prompt_key": "composite_research",
            "strategy_prompt_key": strategy_prompt.key,
            "strategy_prompt_version": strategy_prompt.version,
            "prompts_used": prompts_used,
            "task_count": len(prompts_to_run),
        }

        return composite, prompt_info

    async def _build_task_description_with_trace(self, task: Task, trace, db: AsyncSession = None) -> tuple:
        """
        Build composite task description with trace logging for audit trail.

        Delegates to _build_composite_research_prompt which handles:
        - Multi-prompt selection based on task data (amount > 100, travel category)
        - Sequential execution strategy
        - Combined JSON output format

        Returns tuple of (task_description, prompt_info) where prompt_info contains
        metadata about which prompts were included.

        Args:
            task: The task to build description for
            trace: The trace logger instance
            db: Optional database session to reuse (avoids nested sessions)

        Raises:
            ValueError: If required prompt not found in database
        """
        if db:
            return await self._build_composite_research_prompt(task, db, trace=trace)
        else:
            async with get_async_session() as new_db:
                return await self._build_composite_research_prompt(task, new_db, trace=trace)

    async def _execute_browser_mode(self, db: AsyncSession, task: Task) -> Dict[str, Any]:
        """
        Execute a task in browser mode using browser-use with storage_state.

        NOTE: This method DOES hold a DB session during context request polling.
        For stored cookies path (most common), use _execute_browser_mode_safe instead.

        Flow:
        1. Try to use stored cookies (pushed directly by extension)
        2. If no stored cookies, fall back to context request polling
        3. Execute with browser-use
        """
        logger.info(f"Executing task {task.id} in browser mode")

        # Determine required domains and storage types
        domains = self._get_required_domains(task)
        storage_types = self._get_required_storage_types(task)

        # SIMPLE APPROACH: Try stored cookies first (Precision-style)
        stored_cookies = await self._get_stored_cookies(db, task.business_profile_id)
        if stored_cookies and len(stored_cookies.get('cookies', [])) > 0:
            logger.info(f"Using {len(stored_cookies['cookies'])} stored cookies for task {task.id}")
            try:
                result = await self._execute_with_stored_cookies(task, stored_cookies)
                return result
            except Exception as e:
                logger.warning(f"Stored cookies execution failed: {e}, falling back to context request")

        # FALLBACK: Use complex context request polling
        # Create context request
        context_request = await self._create_context_request(db, task, domains, storage_types)
        context_request_id = context_request.id
        logger.info(f"Created context request {context_request_id} for domains {domains}")

        # Wait for context to be provided (uses short-lived refreshes)
        context = await self._wait_for_context(db, context_request)

        if context is None:
            logger.warning(f"Context not provided for task {task.id} (attempt {task.attempt_count}/{task.max_attempts})")
            return {
                "success": False,
                "reason": "context_timeout",
                "confidence": 0.3,
            }

        if context.status == BrowserContextRequestStatus.DECLINED.value:
            logger.warning(f"Context declined for task {task.id}: {context.decline_reason}")
            return {
                "success": False,
                "reason": f"context_declined: {context.decline_reason}",
                "confidence": 0.3,
            }

        # Execute with browser-use (long-running - don't hold DB during this!)
        # The DB session will be released and a fresh one obtained by the caller
        try:
            result = await self._execute_with_browser_use(task, context)
            return result
        except Exception as e:
            error_str = str(e).lower()
            if any(kw in error_str for kw in ['authentication', 'login', 'sign in', '2fa', 'verify', 'captcha']):
                # Mark for reauth with fresh connection
                try:
                    async with get_async_session() as fresh_db:
                        fresh_context = await fresh_db.get(BrowserContextRequest, context_request_id)
                        if fresh_context:
                            await self._mark_needs_reauth(fresh_db, fresh_context, str(e))
                except Exception as reauth_err:
                    logger.warning(f"Failed to mark context for reauth: {reauth_err}")
                return {
                    "success": False,
                    "needs_reauth": True,
                    "reason": "session_binding_failed",
                    "message": str(e),
                    "confidence": 0.3,
                }
            raise

    def _get_required_domains(self, task: Task) -> list:
        """Determine which domains are needed for this task."""
        # Check task metadata first
        extracted_data = task.extracted_data or {}
        if extracted_data.get("requires_domains"):
            return extracted_data["requires_domains"]

        # Fall back to task type mapping
        return TASK_DOMAIN_MAP.get(task.task_type, [])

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
        task_description = extracted_data.get('description', task.summary or f"Execute {task.task_type} task")

        # Execute with browser-use service
        result = await browser_use_service.execute_task(
            task_description=task_description,
            cookies=cookies,
            local_storage=local_storage,
            extension_context={
                'openTabs': context_metadata.get('openTabs', []),
                'recentHistory': context_metadata.get('recentHistory', []),
            },
            task_id=str(task.id),  # Pass task ID for recording
            record_session=True,
        )

        # Map result to expected format
        return {
            "success": result.get("success", False),
            "output": result.get("output"),
            "history": result.get("history", []),
            "confidence": 0.75 if result.get("success") else 0.3,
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

        # Note: Recording info is already saved in _process_result() before this call

        # Store research artifacts
        existing_data = task.extracted_data or {}
        browser_execution = existing_data.get("browserExecution", {})
        attempts = browser_execution.get("attempts", [])

        new_confidence = result.get("confidence", task.confidence_score)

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

        # GRADUATION: bank_transaction -> reconciliation
        if task.task_type == 'bank_transaction':
            try:
                # Aggregate research results for graduation
                research_results = result.get("research_results", {})
                if not research_results:
                    # Build research results from browser output
                    research_results = aggregate_research_results([result.get("output", {})])

                # Graduate to reconciliation task
                reconciliation_task = await graduate_to_reconciliation(
                    db=db,
                    bank_transaction_task=task,
                    research_results=research_results,
                )
                logger.info(
                    f"Graduated bank_transaction {task.id} -> reconciliation {reconciliation_task.id}"
                )
                return  # Don't continue with normal flow

            except Exception as e:
                logger.exception(f"Failed to graduate task {task.id}: {e}")
                # Fall through to normal pending flow on graduation failure

        # Normal flow: Return to PENDING for human review
        task.status = TaskStatus.PENDING.value
        task.confidence_score = new_confidence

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

        will_retry = recoverable and task.attempt_count < task.max_attempts

        if will_retry:
            task.status = TaskStatus.PENDING.value
        else:
            task.status = TaskStatus.NEEDS_HUMAN.value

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

        # Create context request and notification when task needs human input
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
        task.status = TaskStatus.NEEDS_HUMAN.value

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
