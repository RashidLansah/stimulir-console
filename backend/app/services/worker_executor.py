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
from sqlalchemy import and_, or_

from app.core.database import get_async_session
from app.core.config import settings
from app.models.task import Task, TaskStatus, TaskType, SourceStatus
from app.models.browser_context import BrowserContextRequest, BrowserContextRequestStatus
from app.models.notification import NotificationType, NotificationPriority
from app.models.context import ContextRequest, ContextType, ContextRequestStatus
from app.services.research_prompts import (
    get_research_prompts,
    aggregate_research_results,
    get_all_required_domains,
)
from app.services.graduation import graduate_to_reconciliation
from app.api.v1.notifications import notify_profile_members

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
                domains = self._get_required_domains(task)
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
                    reason = result.get("reason", "needs_human_input")
                    # This is a final failure needing human - not recoverable by retry
                    await self._fail_task(db, task, reason=reason, recoverable=False)
                    logger.info(f"Task {task.id} needs human intervention: {reason}")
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
        domains = self._get_required_domains(task)
        storage_types = self._get_required_storage_types(task)

        # Create context request
        context_request = await self._create_context_request(db, task, domains, storage_types)
        logger.info(f"Created context request {context_request.id} for domains {domains}")

        # Wait for context to be provided
        context = await self._wait_for_context(db, context_request)

        if context is None:
            logger.warning(f"Context not provided for task {task.id} (attempt {task.attempt_count}/{task.max_attempts})")
            # Context timeout is recoverable - worker can retry and user can provide context next time
            # Only goes to NEEDS_HUMAN after max_attempts exceeded (handled by _fail_task)
            return {
                "success": False,
                "reason": "context_timeout",
                "confidence": 0.3,
            }

        if context.status == BrowserContextRequestStatus.DECLINED.value:
            logger.warning(f"Context declined for task {task.id}: {context.decline_reason}")
            # Context declined is recoverable - user may change their mind on retry
            return {
                "success": False,
                "reason": f"context_declined: {context.decline_reason}",
                "confidence": 0.3,
            }

        # Execute with browser-use
        try:
            result = await self._execute_with_browser_use(task, context)
            return result
        except Exception as e:
            # Check if it's an auth failure
            error_str = str(e).lower()
            if any(kw in error_str for kw in ['authentication', 'login', 'sign in', '2fa', 'verify', 'captcha']):
                # Mark for reauth
                await self._mark_needs_reauth(db, context_request, str(e))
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

        # For bank_transaction research, derive domains from research prompts.
        # This prevents over-requesting unrelated domains and makes context requests easier to fulfill.
        if task.task_type == TaskType.BANK_TRANSACTION.value:
            try:
                prompts = get_research_prompts(extracted_data)
                domains = get_all_required_domains(prompts)
                if domains:
                    return domains
            except Exception as e:
                logger.warning(f"Failed to compute required domains from research prompts: {e}")

        # Fall back to task type mapping
        return TASK_DOMAIN_MAP.get(task.task_type, [])

    def _build_bank_transaction_research_task_description(self, task: Task) -> str:
        """
        Build a single browser-use task description that runs the bank-transaction
        research prompts and returns a structured JSON result.

        Graduation relies on `aggregate_research_results()` signals
        (found_invoice/context_found/event_found/confidence). If the agent returns
        unstructured prose, graduation will default to ~30% confidence.
        """
        extracted_data = task.extracted_data or {}
        prompts = get_research_prompts(extracted_data)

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
        source_data = task.source_data or {}
        extracted_data = task.extracted_data or {}

        # Add tabs/history if explicitly requested or task type benefits from it
        use_browser_context = (
            source_data.get("use_browser_context", False)
            or extracted_data.get("use_browser_context", False)
        )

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
        if task.task_type == TaskType.BANK_TRANSACTION.value:
            task_description = self._build_bank_transaction_research_task_description(task)
        else:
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
            task_id=str(task.id),
            record_session=True,
            attempt_count=task.attempt_count,
        )

        # Map result to expected format (including recording info).
        # For bank transactions, derive structured research_results so graduation can compute confidence/tags.
        success = bool(result.get("success", False))
        output = result.get("output")

        research_results = None
        derived_confidence = None

        if task.task_type == TaskType.BANK_TRANSACTION.value and output is not None:
            try:
                parsed_output: Any = output
                if isinstance(output, str):
                    try:
                        parsed_output = json.loads(output)
                    except Exception:
                        parsed_output = output  # aggregation will try JSON extraction

                research_results = aggregate_research_results([parsed_output])
                overall = research_results.get("overall_confidence") if isinstance(research_results, dict) else None
                if isinstance(overall, (int, float)) and overall > 0:
                    derived_confidence = float(overall)
            except Exception as e:
                logger.warning(f"Failed to aggregate research results for task {task.id}: {e}")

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
