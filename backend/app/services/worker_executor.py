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

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_

from app.core.database import get_async_session
from app.models.task import Task, TaskStatus, TaskType, SourceStatus
from app.models.browser_context import BrowserContextRequest, BrowserContextRequestStatus

logger = logging.getLogger(__name__)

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
        self.running = True
        logger.info(f"Worker {self.worker_id} starting for profile {self.business_profile_id}")

        while self.running:
            try:
                await self._process_next_task()
            except Exception as e:
                logger.exception(f"Error in worker loop: {e}")

            # Wait before polling again
            await asyncio.sleep(POLL_INTERVAL_SECONDS)

        logger.info(f"Worker {self.worker_id} stopped")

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
                    Task.source_status == SourceStatus.ACTIVE.value,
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
            logger.warning(f"Context not provided for task {task.id}")
            return {
                "success": False,
                "needs_human": True,
                "reason": "context_timeout",
                "confidence": 0.3,
            }

        if context.status == BrowserContextRequestStatus.DECLINED.value:
            logger.warning(f"Context declined for task {task.id}: {context.decline_reason}")
            return {
                "success": False,
                "needs_human": True,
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
        )

        # Map result to expected format
        return {
            "success": result.get("success", False),
            "output": result.get("output"),
            "history": result.get("history", []),
            "confidence": 0.75 if result.get("success") else 0.3,
            "needs_reauth": result.get("needs_reauth", False),
            "reason": result.get("reason"),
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
        Finish research and return task to PENDING for human review.

        IMPORTANT: This does NOT approve/complete tasks - only updates confidence
        and stores research results for human review.
        """
        now = datetime.utcnow()

        # Return to PENDING for human review - NOT completed!
        task.status = TaskStatus.PENDING.value

        # Update confidence based on research results
        new_confidence = result.get("confidence", task.confidence_score)
        task.confidence_score = new_confidence

        # Clear lease fields
        task.lease_id = None
        task.leased_by = None
        task.lease_expires_at = None

        # Store research artifacts for human review
        existing_data = task.extracted_data or {}
        browser_execution = existing_data.get("browserExecution", {})
        attempts = browser_execution.get("attempts", [])

        attempts.append({
            "attempt_number": task.attempt_count,
            "worker_id": self.worker_id,
            "started_at": task.leased_at.isoformat() if task.leased_at else None,
            "research_completed_at": now.isoformat(),
            "result": "research_complete",  # Not "success" - research is done, not task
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
