"""
Choreo-based Research Worker

Replaces the monolithic WorkerExecutor with Choreo's durable workflow orchestration.
Each research task becomes a durable function with checkpointed steps.

Flow:
1. bank_transaction.created event → triggers research function
2. Research function executes durable steps:
   - step.run("browser-research", ...) - Browser automation
   - step.run("aggregate-results", ...) - Aggregate research
   - step.run("compute-confidence", ...) - Calculate confidence
3. On completion → step.send_event("reconciliation.created", ...)
"""
import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, Optional
from uuid import UUID
import uuid

from choreo import Choreo, ChoreoConfig

from app.core.config import settings
from app.core.database import get_async_session
from app.models.task import Task, TaskStatus, TaskType
from app.services.research_prompts import aggregate_research_results
from app.services.graduation import graduate_to_reconciliation
from app.services import durable_sessions as ds

logger = logging.getLogger(__name__)

# Choreo configuration
CHOREO_SERVER_URL = settings.CHOREO_SERVER_URL if hasattr(settings, "CHOREO_SERVER_URL") else "http://localhost:8080"
LEASE_DURATION_SECONDS = 600  # Match legacy worker lease duration
LOW_CONFIDENCE_THRESHOLD = 0.5
CHOREO_DEFER_DELAY_SECONDS = 15
CHOREO_DEFER_MAX = 20

CHOREO_WORKER_RUNNING = False
CHOREO_WORKER_HEARTBEAT: Optional[datetime] = None
CHOREO_WORKER_LAST_ERROR: Optional[str] = None


async def _emit_trace(task_id: str, event_type: str, payload: Optional[Dict[str, Any]] = None) -> None:
    """Emit a durable session trace event for the task."""
    try:
        async with get_async_session() as db:
            session_id = UUID(task_id)
            fork = await ds.get_latest_fork(db, session_id=session_id)
            if not fork:
                fork = await ds.create_fork(
                    db,
                    session_id=session_id,
                    created_by="choreo-worker",
                    reason="choreo_orchestration",
                )
                await db.commit()

            await ds.append_event(
                db,
                session_id=session_id,
                fork_id=fork.id,
                event_type=event_type,
                actor_type="worker",
                actor_id="choreo-worker",
                idempotency_key=f"choreo:{task_id}:{event_type}:{datetime.utcnow().isoformat()}",
                payload=payload or {},
            )
            await db.commit()
    except Exception as e:
        logger.warning(f"Failed to emit trace {event_type} for task {task_id}: {e}")

PLANNED_RESEARCH_STEPS = ["gmail_invoice_search", "gmail_context_search", "calendar_event_search"]


async def _emit_per_step_traces(
    task_id: str,
    research_result: Dict[str, Any],
    aggregated: Optional[Dict[str, Any]] = None,
) -> None:
    """Emit per-step traces derived from aggregated evidence — matching legacy semantics.

    Legacy contract:
    - STEP_COMPLETED: step was executed and produced valid, schema-verified output.
      In legacy, this means the step ran individually and passed JSON validation.
      In choreo, the agent runs all steps as one prompt, so STEP_COMPLETED means
      the aggregated evidence confirms the agent produced findings for this step.
    - STEP_SKIPPED: step was not required for this transaction type (e.g. calendar
      search skipped for non-travel, context search skipped for low-value).
      The agent intentionally returned null or the step was absent from output.
    - STEP_FAILED: only emitted when the entire research execution failed.
      In legacy, a step failure hard-fails the task (confidence=0, no graduation).
      In choreo, if the agent produced output and graduated, no step truly "failed"
      in the legacy sense — it either found evidence or correctly skipped the search.

    This function uses the aggregated dict (the source of truth after parsing +
    confidence computation) rather than re-parsing raw output independently,
    which avoids the parse-strategy mismatch that caused STEP_FAILED on graduated tasks.
    """
    from app.services.research_prompts import _try_parse_json

    # Parse output for structured step entries (used for result payloads)
    raw_output = research_result.get("output") if research_result else None
    parsed = raw_output
    if isinstance(parsed, str):
        parsed = _try_parse_json(parsed)
    if not isinstance(parsed, dict):
        parsed = {}

    # Evidence flags from aggregation — this is the source of truth
    evidence_flags = {
        "gmail_invoice_search": aggregated.get("invoice_found", False) if aggregated else False,
        "gmail_context_search": aggregated.get("context_found", False) if aggregated else False,
        "calendar_event_search": aggregated.get("calendar_event_found", False) if aggregated else False,
    }

    # Build result payloads from parsed output or aggregated details
    result_payloads = {}
    if aggregated:
        if aggregated.get("invoice_found"):
            result_payloads["gmail_invoice_search"] = (
                parsed.get("gmail_invoice_search")
                or {"found_invoice": True, "invoice_details": aggregated.get("invoice_details")}
            )
        if aggregated.get("context_found"):
            result_payloads["gmail_context_search"] = (
                parsed.get("gmail_context_search")
                or {"context_found": True, "context_details": aggregated.get("context_details")}
            )
        if aggregated.get("calendar_event_found"):
            result_payloads["calendar_event_search"] = (
                parsed.get("calendar_event_search")
                or {"event_found": True, "event_details": aggregated.get("event_details")}
            )

    for step_name in PLANNED_RESEARCH_STEPS:
        if evidence_flags.get(step_name):
            # Agent found evidence for this step — STEP_COMPLETED (matches legacy)
            await _emit_trace(task_id, ds.DurableSessionEventTypes.STEP_COMPLETED, {
                "step_name": step_name,
                "skipped": False,
                "result": result_payloads.get(step_name, {"found": True}),
            })
        else:
            # Agent did not find evidence — step was skipped or not needed.
            # In choreo's single-prompt model, the agent decides which steps
            # to pursue based on the transaction. No evidence ≠ failure;
            # it means the agent correctly determined this step wasn't productive.
            # This matches legacy where a step that isn't in the plan never
            # emits STEP_FAILED — it simply doesn't appear in the trace.
            await _emit_trace(task_id, ds.DurableSessionEventTypes.STEP_SKIPPED, {
                "step_name": step_name,
                "reason": "no_evidence_found",
            })


# Initialize Choreo client
choreo = Choreo(
    config=ChoreoConfig(
        server_url=CHOREO_SERVER_URL,
        worker_id=f"research-worker-{uuid.uuid4().hex[:8]}",
        poll_interval=60.0,
        batch_size=1,  # Sequential processing - one task at a time
    )
)


@choreo.function(
    "research-bank-transaction",
    trigger="bank_transaction.research_needed",
    retries=3,
    timeout=600,  # 10 minutes for browser research
    concurrency=1,  # Only one research at a time
)
async def research_bank_transaction(ctx, step):
    """
    Durable function for researching bank transactions.

    Each step is checkpointed - if the worker crashes, it resumes from
    the last successful step.
    """
    task_id = ctx.data.get("task_id")
    business_profile_id = ctx.data.get("business_profile_id")
    defer_count = int(ctx.data.get("defer_count") or 0)

    logger.info(f"Starting research for bank transaction task {task_id}")

    try:
        # Step 1: Load task from database (marks as LEASED)
        task_data = await step.run("load-task", lambda: _load_task(task_id))
        if isinstance(task_data, dict) and task_data.get("deferred"):
            next_defer = defer_count + 1
            if next_defer <= CHOREO_DEFER_MAX:
                asyncio.create_task(_requeue_task(task_id, business_profile_id, next_defer))
                logger.info(f"Task {task_id} deferred (count={next_defer})")
            else:
                logger.warning(f"Task {task_id} exceeded defer max ({CHOREO_DEFER_MAX})")
            return {"outcome": "deferred", "defer_count": next_defer}

        if not task_data:
            # Task not loadable — either doesn't exist, already completed,
            # or attempt_count >= max_attempts. Mark as FAILED if exhausted.
            logger.info(f"Task {task_id} not runnable — checking if attempts exhausted")
            await _mark_exhausted_task_failed(task_id)
            return {"outcome": "skipped"}

        # Trace: task leased
        await _emit_trace(task_id, ds.DurableSessionEventTypes.TASK_LEASED, {
            "worker_id": "choreo-worker",
            "attempt": task_data.get("attempt_count", 1),
        })

        # Step 2: Execute browser research
        await _emit_trace(task_id, ds.DurableSessionEventTypes.BROWSER_EXECUTION_STARTED, {
            "step": "browser-research",
        })
        research_result = await step.run(
            "browser-research",
            lambda: _execute_browser_research(task_data)
        )
        await _emit_trace(task_id, ds.DurableSessionEventTypes.BROWSER_EXECUTION_COMPLETED, {
            "step": "browser-research",
            "success": bool(research_result and not research_result.get("error")),
            "has_output": bool(research_result and research_result.get("output")),
        })

        # Trace: RAW_OUTPUT_CAPTURED (matches legacy _finish_research)
        raw_output = research_result.get("output") if research_result else None
        await _emit_trace(task_id, ds.DurableSessionEventTypes.RAW_OUTPUT_CAPTURED, {
            "output": raw_output,
            "output_type": type(raw_output).__name__ if raw_output is not None else None,
        })

        # Check for needs_reauth — raise to trigger choreo retry.
        # Stored context was already marked for refresh in _execute_browser_research,
        # so the next attempt will get fresh cookies from the extension (slow path).
        # Legacy marked the task as needs_human (non-recoverable), but with choreo
        # retry + cookie refresh, the next attempt can succeed automatically.
        if isinstance(research_result, dict) and research_result.get("needs_reauth"):
            await _emit_trace(task_id, ds.DurableSessionEventTypes.CONTEXT_NEEDS_REAUTH, {
                "reason": research_result.get("error", "auth_failure"),
            })
            logger.warning(f"Task {task_id}: needs re-auth — raising for choreo retry with fresh cookies")
            raise RuntimeError(
                f"Task {task_id}: auth failure detected — retry after cookie refresh"
            )

        # =====================================================================
        # OUTPUT VALIDATION + RETRY (mirrors legacy per-step validation)
        #
        # Legacy runs each step individually and validates:
        #   parsed.get(step_name) must be a dict
        # If invalid → retries with stricter "Return JSON ONLY" prompt
        # If retry fails → hard-fails the task (success=False, confidence=0)
        #
        # Choreo runs all steps in one prompt, so we validate the combined
        # output and retry once with a strict JSON-only prompt if it fails.
        # =====================================================================
        # Bind research_result by value (default arg) to avoid closure capturing
        # the variable after reassignment, which can cause recursion.
        _res = research_result
        research_result = await step.run(
            "validate-and-retry",
            lambda _r=_res: _validate_and_retry_output(task_data, _r)
        )

        # Step 3: Capture recording URL (if available)
        recording_data = await step.run(
            "capture-recording",
            lambda: _capture_recording(research_result)
        )

        # Step 4: Aggregate research results
        aggregated = await step.run(
            "aggregate-results",
            lambda: _aggregate_results(task_data, research_result)
        )

        # Trace: EXTRACTION_COMPUTED (matches legacy _finish_research)
        await _emit_trace(task_id, ds.DurableSessionEventTypes.EXTRACTION_COMPUTED, {
            "research_results": aggregated,
        })

        # Trace: per-step STEP_COMPLETED / STEP_SKIPPED (derived from aggregated evidence)
        # STEP_FAILED is never emitted here — only on total execution failure (line 321)
        await _emit_per_step_traces(task_id, research_result, aggregated)

        # Step 5: Compute confidence score
        confidence = await step.run(
            "compute-confidence",
            lambda: _compute_confidence(aggregated)
        )
        await _emit_trace(task_id, ds.DurableSessionEventTypes.CONFIDENCE_COMPUTED, {
            "confidence": confidence,
            "invoice_found": aggregated.get("invoice_found"),
            "context_found": aggregated.get("context_found"),
            "calendar_event_found": aggregated.get("calendar_event_found"),
        })

        # Trace: CHECKPOINT_CREATED (matches legacy _finish_research)
        await _emit_trace(task_id, ds.DurableSessionEventTypes.CHECKPOINT_CREATED, {
            "recording_url": recording_data.get("url"),
            "recording_duration": recording_data.get("duration"),
            "history_count": len(research_result.get("history") or []),
        })

        # Step 6: Store browserExecution artifacts for timeline (like legacy worker)
        await step.run(
            "store-artifacts",
            lambda: _store_browser_execution_artifacts(
                task_id, research_result, recording_data, confidence
            )
        )

        # Step 7: Graduate or return to pending based on output quality.
        #
        # Legacy contract: bank_transaction tasks always graduate IF they produced
        # valid output. But legacy hard-fails tasks that produce invalid output
        # (success=False → _fail_task → retry or needs_human). Those never reach
        # _finish_research/graduation.
        #
        # In choreo: after validation+retry, if confidence is still 0 and no
        # evidence was found, the output was empty/invalid. Return to pending
        # for retry rather than graduating an empty result. This matches legacy's
        # hard-fail → retry path.
        has_any_evidence = (
            aggregated.get("invoice_found")
            or aggregated.get("context_found")
            or aggregated.get("calendar_event_found")
        )

        if confidence == 0.0 and not has_any_evidence:
            # No evidence found — equivalent to legacy's invalid_agent_output hard-fail.
            # Raise to trigger choreo's retry (with backoff). Returning a success dict
            # would call complete_run and the task would never be retried.
            logger.warning(
                f"Task {task_id}: 0%% confidence with no evidence — "
                f"raising to trigger choreo retry (mirrors legacy hard-fail)"
            )
            await step.run(
                "finish-research",
                lambda: _update_task(task_id, aggregated, confidence, recording_data)
            )
            await _emit_trace(task_id, ds.DurableSessionEventTypes.GRADUATION_COMPLETED, {
                "confidence": confidence,
                "outcome": "returned_to_pending",
                "reason": "no_evidence_found",
            })
            raise RuntimeError(
                f"Task {task_id}: no evidence found (0% confidence) — retry needed"
            )

        # Evidence found — graduate to reconciliation (matches legacy _finish_research)
        await step.run(
            "finish-research",
            lambda: _finish_and_graduate(
                task_id, aggregated, confidence, recording_data, business_profile_id
            )
        )
        await _emit_trace(task_id, ds.DurableSessionEventTypes.GRADUATION_COMPLETED, {
            "confidence": confidence,
            "outcome": "graduated",
        })

        logger.info(f"Task {task_id} research complete, graduated to reconciliation (confidence={confidence:.0%})")

        return {
            "task_id": task_id,
            "outcome": "graduated",
            "confidence": confidence,
            "steps_completed": step.get_completed_steps(),
        }

    except Exception as e:
        logger.error(f"Research failed for task {task_id}: {e}")
        if task_id:
            await _emit_trace(task_id, ds.DurableSessionEventTypes.STEP_FAILED, {
                "error": str(e)[:500],
            })
            await _fail_task(task_id, str(e))
        raise


@choreo.function(
    "handle-reconciliation",
    trigger="reconciliation.created",
    retries=2,
    timeout=300,
)
async def handle_reconciliation(ctx, step):
    """
    Handle reconciliation task creation from graduated bank transactions.
    """
    source_task_id = ctx.data.get("source_task_id")
    research_results = ctx.data.get("research_results", {})

    logger.info(f"Creating reconciliation task from {source_task_id}")

    # Step 1: Create reconciliation task in database
    reconciliation_id = await step.run(
        "create-reconciliation",
        lambda: _create_reconciliation_task(
            source_task_id,
            ctx.data.get("business_profile_id"),
            research_results,
            ctx.data.get("confidence_score"),
            ctx.data.get("recording_url"),
        )
    )

    # Step 2: Notify relevant parties
    await step.run(
        "notify",
        lambda: _notify_reconciliation_ready(reconciliation_id)
    )

    return {"reconciliation_id": reconciliation_id}


# =============================================================================
# Helper functions (called within durable steps)
# =============================================================================

async def _load_task(task_id: str) -> Optional[Dict[str, Any]]:
    """Atomically lease a task for Choreo (single-flight)."""
    async with get_async_session() as db:
        from sqlalchemy import select, and_, update, func
        now = datetime.utcnow()

        # Cleanup expired leases (only if lease_expires_at is set)
        await db.execute(
            update(Task)
            .where(
                and_(
                    Task.task_type == TaskType.BANK_TRANSACTION.value,
                    Task.status == TaskStatus.LEASED.value,
                    Task.lease_expires_at < now,
                )
            )
            .values(
                status=TaskStatus.PENDING.value,
                lease_id=None,
                leased_by=None,
                leased_at=None,
                lease_expires_at=None,
            )
        )
        await db.commit()

        lock_key = getattr(settings, "WORKER_LEASE_LOCK_KEY", 438721)
        lock_result = await db.execute(select(func.pg_try_advisory_lock(lock_key)))
        acquired = lock_result.scalar()
        if not acquired:
            return None

        try:
            # Enforce single-flight execution: if any task is leased, do not lease another
            leased_result = await db.execute(
                select(Task.id).where(
                    and_(
                        Task.task_type == TaskType.BANK_TRANSACTION.value,
                        Task.status == TaskStatus.LEASED.value,
                        Task.deleted_at.is_(None),
                    )
                ).limit(1)
            )
            if leased_result.scalar_one_or_none():
                return {"deferred": True}

            # Match PENDING (first attempt) or LEASED (choreo retry — _fail_task
            # clears lease fields but keeps LEASED status to avoid backfill duplicates)
            from sqlalchemy import or_
            result = await db.execute(
                select(Task)
                .where(
                    and_(
                        Task.id == UUID(task_id),
                        Task.task_type == TaskType.BANK_TRANSACTION.value,
                        or_(
                            Task.status == TaskStatus.PENDING.value,
                            Task.status == TaskStatus.LEASED.value,
                        ),
                        Task.confidence_score < LOW_CONFIDENCE_THRESHOLD,
                        Task.attempt_count < Task.max_attempts,
                        Task.deleted_at.is_(None),
                    )
                )
                .with_for_update(skip_locked=True)
            )
            task = result.scalar_one_or_none()
            if not task:
                return None

            new_lease_id = uuid.uuid4()
            lease_expires = now + timedelta(seconds=LEASE_DURATION_SECONDS)

            task.status = TaskStatus.LEASED.value
            task.execution_mode = "browser"
            task.lease_id = new_lease_id
            task.leased_by = "choreo-worker"
            task.leased_at = now
            task.lease_expires_at = lease_expires
            task.attempt_count += 1
            task.last_attempt_at = now
            await db.commit()

            return {
                "id": str(task.id),
                "task_type": task.task_type,
                "business_profile_id": str(task.business_profile_id),
                "extracted_data": task.extracted_data or {},
                "confidence_score": task.confidence_score,
                "amount": (task.extracted_data or {}).get("amount"),
                "category": (task.extracted_data or {}).get("category"),
            }
        finally:
            await db.execute(select(func.pg_advisory_unlock(lock_key)))
            await db.commit()


async def _requeue_task(task_id: str, business_profile_id: Optional[str], defer_count: int) -> None:
    await asyncio.sleep(CHOREO_DEFER_DELAY_SECONDS)
    payload = {
        "task_id": str(task_id),
        "business_profile_id": str(business_profile_id) if business_profile_id else None,
        "triggered_at": datetime.utcnow().isoformat(),
        "defer_count": defer_count,
    }
    try:
        await choreo.send(
            "bank_transaction.research_needed",
            payload,
            idempotency_key=f"defer:{task_id}:{defer_count}",
        )
    except Exception as e:
        logger.warning(f"Failed to requeue task {task_id} (defer_count={defer_count}): {e}")


async def _get_browser_context(task_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Retrieve browser auth context for a task.

    Two-tier approach (matches main branch worker_executor.py):
    1. Fast path: Use StoredBrowserContext (extension push flow) if available
    2. Slow path: Create BrowserContextRequest, wait for extension to provide encrypted cookies

    Returns dict with 'cookies', 'local_storage', 'extension_context' keys.
    """
    from app.models.browser_context import (
        BrowserContextRequest,
        BrowserContextRequestStatus,
        StoredBrowserContext,
    )
    from app.services.research_prompts import get_research_prompts_async, get_all_required_domains
    from sqlalchemy import select

    task_id = task_data.get("id")
    business_profile_id = task_data.get("business_profile_id")
    extracted_data = task_data.get("extracted_data", {})

    if not business_profile_id:
        logger.warning(f"Task {task_id} has no business_profile_id — skipping context")
        return {"cookies": [], "local_storage": [], "extension_context": {}}

    bp_id = UUID(business_profile_id)

    # === Fast path: StoredBrowserContext ===
    async with get_async_session() as db:
        result = await db.execute(
            select(StoredBrowserContext).where(
                StoredBrowserContext.business_profile_id == bp_id
            )
        )
        stored = result.scalar_one_or_none()

        if stored and stored.cookies and not stored.refresh_requested:
            # Cookie freshness check — Google sessions can expire within ~1 hour.
            # Legacy used per-task BrowserContextRequest (always fresh). StoredBrowserContext
            # can be stale. Reject cookies older than COOKIE_MAX_AGE_SECONDS and fall through
            # to the slow path (BrowserContextRequest) which gets fresh cookies from extension.
            COOKIE_MAX_AGE_SECONDS = 3600  # 1 hour
            age_seconds = (datetime.utcnow() - (stored.updated_at or stored.created_at)).total_seconds()
            if age_seconds > COOKIE_MAX_AGE_SECONDS:
                logger.warning(
                    f"Task {task_id}: stored cookies are stale ({age_seconds:.0f}s old, "
                    f"max {COOKIE_MAX_AGE_SECONDS}s) — requesting fresh context from extension"
                )
                stored.refresh_requested = True
                stored.refresh_requested_at = datetime.utcnow()
                stored.refresh_reason = f"stale_cookies: {age_seconds:.0f}s old"
                await db.commit()
                # Fall through to slow path (BrowserContextRequest)
            else:
                logger.info(f"Task {task_id}: using stored browser context ({len(stored.cookies)} cookies, {age_seconds:.0f}s old)")
                return {
                    "cookies": stored.cookies or [],
                    "local_storage": [],
                    "extension_context": {},
                    "stored_context_id": str(stored.id),
                }
        if stored and stored.refresh_requested:
            logger.info(f"Task {task_id}: stored context needs refresh ({stored.refresh_reason})")

    # === Slow path: BrowserContextRequest (encrypted flow) ===
    CONTEXT_WAIT_TIMEOUT_SECONDS = 300  # 5 minutes

    # Determine required domains from research prompts
    async with get_async_session() as db:
        prompts = await get_research_prompts_async(db, extracted_data)
        domains = get_all_required_domains(prompts) if prompts else []

    async with get_async_session() as db:
        from app.services.crypto import ContextCrypto

        now = datetime.utcnow()
        expires_at = now + timedelta(seconds=CONTEXT_WAIT_TIMEOUT_SECONDS)

        # Generate RSA keypair for this request
        crypto = ContextCrypto()
        logger.info(f"Task {task_id}: created BrowserContextRequest (domains={domains})")

        context_request = BrowserContextRequest(
            task_id=UUID(task_id),
            business_profile_id=bp_id,
            domains=domains,
            storage_types=["cookies", "localStorage"],
            public_key=crypto.public_key,
            private_key_encrypted=crypto.encrypted_private_key,
            status=BrowserContextRequestStatus.PENDING.value,
            expires_at=expires_at,
        )
        db.add(context_request)
        await db.commit()
        await db.refresh(context_request)
        request_id = context_request.id

    # Poll for extension to provide context
    elapsed = 0
    poll_interval = 5
    while elapsed < CONTEXT_WAIT_TIMEOUT_SECONDS:
        async with get_async_session() as db:
            result = await db.execute(
                select(BrowserContextRequest).where(BrowserContextRequest.id == request_id)
            )
            ctx_req = result.scalar_one_or_none()

            if ctx_req and ctx_req.status in [
                BrowserContextRequestStatus.PROVIDED.value,
                BrowserContextRequestStatus.DECLINED.value,
                BrowserContextRequestStatus.EXPIRED.value,
            ]:
                break

        await asyncio.sleep(poll_interval)
        elapsed += poll_interval

    # Process result
    async with get_async_session() as db:
        result = await db.execute(
            select(BrowserContextRequest).where(BrowserContextRequest.id == request_id)
        )
        ctx_req = result.scalar_one_or_none()

        if not ctx_req or ctx_req.status != BrowserContextRequestStatus.PROVIDED.value:
            reason = ctx_req.status if ctx_req else "not_found"
            if ctx_req and ctx_req.status == BrowserContextRequestStatus.PENDING.value:
                ctx_req.status = BrowserContextRequestStatus.EXPIRED.value
                await db.commit()
                reason = "timeout"
            logger.warning(f"Task {task_id}: context request {reason}")
            return {"cookies": [], "local_storage": [], "extension_context": {}, "context_status": reason}

        # Decrypt the provided context
        encrypted_context = ctx_req.encrypted_context or {}
        context_metadata = ctx_req.context_metadata or {}
        cookies = []
        local_storage = []

        if ctx_req.private_key_encrypted and encrypted_context:
            try:
                from app.services.crypto import ContextCrypto
                crypto = ContextCrypto.from_stored_key(ctx_req.private_key_encrypted)

                if encrypted_context.get("cookies"):
                    decrypted = crypto.decrypt(encrypted_context["cookies"])
                    cookies = decrypted if isinstance(decrypted, list) else []
                    logger.info(f"Task {task_id}: decrypted {len(cookies)} cookies")

                if encrypted_context.get("localStorage"):
                    decrypted = crypto.decrypt(encrypted_context["localStorage"])
                    local_storage = decrypted if isinstance(decrypted, list) else []
                    logger.info(f"Task {task_id}: decrypted {len(local_storage)} localStorage items")
            except Exception as e:
                logger.error(f"Task {task_id}: failed to decrypt context: {e}")
                # Legacy fallback: try as plain JSON
                import json
                for key, target in [("cookies", "cookies"), ("localStorage", "local_storage")]:
                    raw = encrypted_context.get(key)
                    if raw:
                        try:
                            parsed = json.loads(raw) if isinstance(raw, str) else raw
                            if key == "cookies":
                                cookies = parsed if isinstance(parsed, list) else []
                            else:
                                local_storage = parsed if isinstance(parsed, list) else []
                        except (json.JSONDecodeError, TypeError):
                            pass

        extension_context = {
            "openTabs": context_metadata.get("openTabs", []),
            "recentHistory": context_metadata.get("recentHistory", []),
        }

        return {
            "cookies": cookies,
            "local_storage": local_storage,
            "extension_context": extension_context,
            "context_request_id": str(request_id),
        }


async def _mark_stored_context_needs_refresh(
    business_profile_id: str,
    reason: str,
    domains: Optional[list] = None,
) -> None:
    """Mark stored browser context as needing refresh (re-auth flow)."""
    from app.models.browser_context import StoredBrowserContext
    from sqlalchemy import select

    async with get_async_session() as db:
        result = await db.execute(
            select(StoredBrowserContext).where(
                StoredBrowserContext.business_profile_id == UUID(business_profile_id)
            )
        )
        stored = result.scalar_one_or_none()
        if stored:
            stored.refresh_requested = True
            stored.refresh_requested_at = datetime.utcnow()
            stored.refresh_reason = reason
            if domains:
                stored.refresh_domains = domains
            await db.commit()
            logger.info(f"Marked stored context for {business_profile_id} as needing refresh: {reason}")


async def _execute_browser_research(task_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Execute browser-based research for the task.

    Uses BrowserUseService with verification browser service (noVNC) for live view.
    Builds research prompt from database prompts and uses browser auth context
    from StoredBrowserContext (fast) or BrowserContextRequest (encrypted polling).
    """
    from app.services.browser_use import browser_use_service
    from app.services.research_prompts import get_research_prompts_async

    task_id = task_data.get("id")
    extracted_data = task_data.get("extracted_data", {})
    business_profile_id = task_data.get("business_profile_id")

    # Get browser auth context (stored cookies or request from extension)
    browser_ctx = await _get_browser_context(task_data)
    cookies = browser_ctx.get("cookies", [])
    local_storage = browser_ctx.get("local_storage", [])
    extension_context = browser_ctx.get("extension_context", {})

    if not cookies:
        logger.warning(f"Task {task_id}: no auth cookies available — browser research may fail")

    # Build research task description from database prompts (like main branch)
    async with get_async_session() as db:
        prompts = await get_research_prompts_async(db, extracted_data)

    if prompts:
        prompt_sections = []
        for p in prompts:
            prompt_sections.append(f"## Research Task: {p.name}\n{p.prompt.strip()}")
        sections_blob = "\n\n---\n\n".join(prompt_sections)
    else:
        # Fallback to basic prompt if no DB prompts
        vendor_name = extracted_data.get("vendor_name") or extracted_data.get("description", "Unknown")
        amount = extracted_data.get("amount")
        currency = extracted_data.get("currency", "GBP")
        sections_blob = f"""## Research Task: vendor_search
Search for "{vendor_name}" to identify the company and what they provide.
Look for pricing pages or invoices that match {currency} {amount}."""

    task_description = (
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
        "Set missing optional tasks to null. Set overall_confidence based on evidence found.\n\n"
        f"{sections_blob}"
    )

    try:
        result = await browser_use_service.execute_task(
            task_description=task_description,
            cookies=cookies,
            local_storage=local_storage,
            extension_context=extension_context,
            task_id=task_id,
            record_session=True,
            attempt_count=task_data.get("attempt_count", 1),
        )
        # Check for auth failure in result (detect_auth_failure_in_result sets needs_reauth
        # in _execute_remote, but we also need to mark stored context for refresh here)
        if result and result.get("needs_reauth") and business_profile_id:
            logger.warning(f"Task {task_id}: auth failure in result — marking stored context for refresh")
            await _mark_stored_context_needs_refresh(
                business_profile_id,
                reason=f"auth_failure_in_result: {result.get('reason', 'unknown')[:200]}",
            )
        return result or {}
    except Exception as e:
        error_str = str(e).lower()
        # Detect auth failures and trigger re-auth flow
        auth_keywords = ['authentication', 'login', 'sign in', '2fa', 'verify', 'captcha', 'session expired']
        if business_profile_id and any(kw in error_str for kw in auth_keywords):
            logger.warning(f"Task {task_id}: auth failure detected, requesting cookie refresh")
            await _mark_stored_context_needs_refresh(
                business_profile_id,
                reason=f"session_expired: {str(e)[:200]}",
            )
        logger.error(f"Browser research failed for task {task_id}: {e}")
        return {"error": str(e), "needs_reauth": any(kw in error_str for kw in auth_keywords)}


def _validate_output(raw_output: Any) -> bool:
    """Validate that browser agent output contains structured JSON with step keys.

    Mirrors legacy per-step validation:
        parsed.get(step_name) must be a dict

    For choreo's combined output, we require at least one recognized step key
    present as a dict (the agent may set others to null for skipped steps).
    """
    if not raw_output or not isinstance(raw_output, str):
        return False

    from app.services.research_prompts import _try_parse_json

    parsed = _try_parse_json(raw_output)
    if not isinstance(parsed, dict):
        return False

    # Must have at least gmail_invoice_search as a dict (required step)
    has_structured_step = False
    for step_key in PLANNED_RESEARCH_STEPS:
        val = parsed.get(step_key)
        if isinstance(val, dict):
            has_structured_step = True
            break

    if not has_structured_step:
        return False

    # Semantic validation: detect garbage values leaked from markdown table parsing.
    # Values like "|", "tice", single chars are table artifacts, not real data.
    invoice_step = parsed.get("gmail_invoice_search")
    if isinstance(invoice_step, dict):
        details = invoice_step.get("invoice_details") or {}
        if isinstance(details, dict):
            for field in ("email_subject", "email_from", "invoice_number"):
                val = details.get(field, "")
                if isinstance(val, str) and val.strip():
                    cleaned = val.strip().strip("|").strip()
                    # Garbage: empty after stripping pipes, or <= 2 chars (artifacts)
                    if not cleaned or len(cleaned) <= 2:
                        logger.warning(
                            f"Output validation FAILED — garbage value for {field}: {val!r}"
                        )
                        return False

    return True


async def _validate_and_retry_output(
    task_data: Dict[str, Any],
    research_result: Dict[str, Any],
) -> Dict[str, Any]:
    """Validate output structure, retry with strict JSON prompt if invalid.

    Mirrors legacy safeguards:
    1. Schema validation: output must contain structured step keys
    2. Retry: on invalid output, re-execute with strict "Return JSON ONLY" prompt
    3. The retry result replaces the original (legacy overwrites step_result)

    Returns the original or retried research_result.
    """
    raw_output = research_result.get("output") if research_result else None

    if _validate_output(raw_output):
        logger.info(f"Output validation passed — structured JSON with step keys")
        return research_result

    logger.warning(
        f"Output validation FAILED — no structured step keys found. "
        f"Output type={type(raw_output).__name__}, "
        f"length={len(raw_output) if isinstance(raw_output, str) else 0}. "
        f"Retrying with strict JSON-only prompt (mirrors legacy retry)."
    )

    # Build strict retry prompt (mirrors legacy retry_description)
    from app.services.browser_use import browser_use_service
    from app.services.research_prompts import get_research_prompts_async

    task_id = task_data.get("id")
    extracted_data = task_data.get("extracted_data", {})

    async with get_async_session() as db:
        prompts = await get_research_prompts_async(db, extracted_data)

    if prompts:
        prompt_sections = []
        for p in prompts:
            prompt_sections.append(f"## Research Task: {p.name}\n{p.prompt.strip()}")
        sections_blob = "\n\n---\n\n".join(prompt_sections)
    else:
        sections_blob = ""

    retry_description = (
        "Return JSON ONLY. No prose, no markdown, no backticks, no explanations.\n\n"
        "Your ENTIRE response must be a single valid JSON object with this exact shape:\n"
        "{\n"
        '  "gmail_invoice_search": {\n'
        '    "found_invoice": true/false,\n'
        '    "confidence": 0.0-1.0,\n'
        '    "invoice_details": { "email_subject": "...", "invoice_number": "...", "amount_found": "..." },\n'
        '    "search_queries_tried": ["..."],\n'
        '    "notes": "..."\n'
        "  },\n"
        '  "gmail_context_search": { "context_found": true/false, ... } | null,\n'
        '  "calendar_event_search": { "event_found": true/false, ... } | null,\n'
        '  "overall_confidence": 0.0-1.0,\n'
        '  "notes": "..."\n'
        "}\n\n"
        "Set optional tasks to null if not searched. "
        "If you searched but found nothing, set found_invoice: false (do NOT omit the key).\n\n"
        f"{sections_blob}"
    )

    # Get browser context for retry
    browser_ctx = await _get_browser_context(task_data)

    try:
        retry_result = await browser_use_service.execute_task(
            task_description=retry_description,
            cookies=browser_ctx.get("cookies", []),
            local_storage=browser_ctx.get("local_storage", []),
            extension_context=browser_ctx.get("extension_context", {}),
            task_id=task_id,
            record_session=True,
            attempt_count=(task_data.get("attempt_count", 1)),
        )

        retry_output = retry_result.get("output") if retry_result else None
        if _validate_output(retry_output):
            logger.info("Retry produced valid structured JSON — using retry result")
            return retry_result
        else:
            logger.warning("Retry also failed validation — using original result")
            return research_result
    except Exception as e:
        logger.error(f"Retry execution failed: {e} — using original result")
        return research_result


def _capture_recording(research_result: Dict[str, Any]) -> Dict[str, Any]:
    """Extract recording information from research result."""
    return {
        "url": research_result.get("recording_url"),
        "duration": research_result.get("recording_duration"),
    }


def _aggregate_results(task_data: Dict[str, Any], research_result: Dict[str, Any]) -> Dict[str, Any]:
    """Aggregate research results with context-aware scoring."""
    from app.services.research_prompts import (
        _try_parse_json,
        compute_context_aware_confidence,
    )

    output = research_result.get("output")
    raw_output = output  # Keep original for prose extraction

    # Parse string output (agent may return raw JSON text)
    if isinstance(output, str):
        output = _try_parse_json(output)
    if not isinstance(output, dict):
        output = {}

    # -------------------------------------------------------------------------
    # PROSE FALLBACK: When JSON parsing returns empty dict but raw output is
    # non-trivial prose (agent ignored JSON instruction), extract evidence
    # signals from the text to build a synthetic structured output.
    # -------------------------------------------------------------------------
    if not output and isinstance(raw_output, str) and len(raw_output) > 100:
        logger.info("_aggregate_results: JSON parse returned empty — attempting prose evidence extraction")
        prose_lower = raw_output.lower()
        prose_output: Dict[str, Any] = {}

        # Detect invoice evidence in prose — guard against negative phrasing.
        # Legacy never hits this because it validates JSON per-step. Choreo
        # falls back to prose extraction only when JSON parsing fails entirely.
        # We must distinguish "Found invoice #123" from "No invoices found".
        import re

        negative_invoice_patterns = [
            r'no\s+(?:matching\s+)?invoices?\s+(?:found|located|discovered)',
            r'no\s+results?\s+(?:found|returned)',
            r'could\s+not\s+find',
            r'nothing\s+found',
            r'no\s+matching',
            r'returned\s+no\s+results',
        ]
        has_negative = any(re.search(pat, prose_lower) for pat in negative_invoice_patterns)

        positive_invoice_signals = [
            'invoice found', 'found invoice', 'found matching invoice',
            'receipt found', 'invoice number', 'invoice details',
            'invoice #', 'invoice no',
        ]
        has_positive = any(sig in prose_lower for sig in positive_invoice_signals)

        if has_positive and not has_negative:
            # Standard prose patterns
            inv_match = re.search(r'invoice\s*(?:number|#|no\.?)\s*[:\-]?\s*([A-Za-z0-9\-_]+)', raw_output, re.IGNORECASE)
            amount_match = re.search(r'(?:amount|total|price)\s*(?:found)?[:\s]*[\$£€]?\s*([\d,]+\.?\d*)', raw_output, re.IGNORECASE)
            subject_match = re.search(r'(?:subject|email subject)[:\s]*["\']?(.+?)(?:["\']?\s*$|\n)', raw_output, re.IGNORECASE | re.MULTILINE)

            # Markdown table patterns (agent returns | Key | Value | format)
            # e.g. "| Invoice Number | in_1SoRH9... |" or "| Amount | £21.60 GBP |"
            if not inv_match:
                inv_match = re.search(r'\|\s*Invoice\s*(?:Number|#|No\.?)\s*\|\s*(.+?)\s*\|', raw_output, re.IGNORECASE)
            if not amount_match:
                md_amount = re.search(r'\|\s*Amount\s*\|\s*(.+?)\s*\|', raw_output, re.IGNORECASE)
                if md_amount:
                    # Extract numeric value from "£21.60 GBP" or "$25.00"
                    num = re.search(r'[\$£€]?\s*([\d,]+\.?\d*)', md_amount.group(1))
                    if num:
                        amount_match = num
            if not subject_match:
                subject_match = re.search(r'\|\s*Email\s*Subject\s*\|\s*(.+?)\s*\|', raw_output, re.IGNORECASE)

            # Extract email_from from markdown tables
            from_match = re.search(r'\|\s*Email\s*From\s*\|\s*(.+?)\s*\|', raw_output, re.IGNORECASE)

            prose_output["gmail_invoice_search"] = {
                "found_invoice": True,
                "invoice_details": {
                    "invoice_number": inv_match.group(1).strip() if inv_match else None,
                    "amount_found": amount_match.group(1).strip() if amount_match else None,
                    "email_subject": subject_match.group(1).strip() if subject_match else None,
                    "email_from": from_match.group(1).strip() if from_match else None,
                    "source": "prose_extraction",
                },
            }
            logger.info(f"_aggregate_results: prose extraction found invoice evidence: {prose_output['gmail_invoice_search']}")
        elif has_negative:
            # Explicitly mark as not found — don't leave ambiguous
            prose_output["gmail_invoice_search"] = {
                "found_invoice": False,
                "source": "prose_extraction",
            }
            logger.info(f"_aggregate_results: prose extraction — negative match, no invoice: {prose_output['gmail_invoice_search']}")

        # Detect context evidence (avoid matching JSON key names like "context_found": false)
        context_signals = ['related email found', 'thread found', 'conversation found', 'context email found']
        if any(sig in prose_lower for sig in context_signals):
            prose_output["gmail_context_search"] = {"context_found": True, "source": "prose_extraction"}

        # Detect calendar evidence (avoid matching JSON key names like "calendar_event_search": null)
        calendar_signals = ['calendar event found', 'meeting found', 'event matched on calendar']
        if any(sig in prose_lower for sig in calendar_signals):
            prose_output["calendar_event_search"] = {"event_found": True, "source": "prose_extraction"}

        if prose_output:
            output = prose_output
            logger.info(f"_aggregate_results: prose extraction produced keys: {list(output.keys())}")

    # Convert amount to float (may be string from extracted_data)
    txn_amount = task_data.get("amount")
    if txn_amount is not None:
        try:
            txn_amount = float(txn_amount)
        except (ValueError, TypeError):
            txn_amount = None
    txn_category = task_data.get("category") or task_data.get("suggested_category")

    logger.info(
        f"_aggregate_results: output type={type(output).__name__}, "
        f"keys={list(output.keys()) if isinstance(output, dict) else 'N/A'}, "
        f"amount={txn_amount}, category={txn_category}"
    )

    # Pass [output] even if output is empty dict — empty dict {} is falsy in Python
    # but aggregate_research_results handles empty dicts gracefully.
    results_list = [output] if isinstance(output, dict) else []

    aggregated = aggregate_research_results(
        results_list,
        amount=txn_amount,
        category=txn_category,
    )

    # -------------------------------------------------------------------------
    # FIX: When agent returns prose instead of structured JSON, aggregate finds
    # invoice_found=True (via flat key extraction) but confidence stays 0.0
    # because step_outputs has no step keys (gmail_invoice_search, etc.).
    #
    # Reconstruct synthetic step_outputs from the aggregated evidence so
    # compute_context_aware_confidence gets the structured input it needs.
    # This mirrors what the legacy worker achieves by running each step
    # separately and merging into merged_step_outputs.
    # -------------------------------------------------------------------------
    if aggregated.get("overall_confidence", 0.0) == 0.0 and (
        aggregated.get("invoice_found")
        or aggregated.get("context_found")
        or aggregated.get("calendar_event_found")
    ):
        logger.info("_aggregate_results: confidence=0 but evidence found — reconstructing step_outputs from aggregated evidence")
        synthetic_steps: Dict[str, Any] = {}

        if aggregated.get("invoice_found"):
            synthetic_steps["gmail_invoice_search"] = {
                "found_invoice": True,
                "invoice_details": aggregated.get("invoice_details") or {},
            }
        else:
            # Search was completed but nothing found — still counts as completed
            synthetic_steps["gmail_invoice_search"] = {"found_invoice": False}

        if aggregated.get("context_found"):
            synthetic_steps["gmail_context_search"] = {
                "context_found": True,
                "context_details": aggregated.get("context_details") or {},
            }

        if aggregated.get("calendar_event_found"):
            synthetic_steps["calendar_event_search"] = {
                "event_found": True,
                "event_details": aggregated.get("event_details") or {},
            }

        recomputed = compute_context_aware_confidence(
            synthetic_steps, amount=txn_amount, category=txn_category
        )
        logger.info(f"_aggregate_results: recomputed confidence={recomputed} from synthetic step_outputs={list(synthetic_steps.keys())}")
        aggregated["overall_confidence"] = recomputed

    logger.info(
        f"_aggregate_results: overall_confidence={aggregated.get('overall_confidence')}, "
        f"invoice_found={aggregated.get('invoice_found')}, "
        f"context_found={aggregated.get('context_found')}, "
        f"calendar_event_found={aggregated.get('calendar_event_found')}"
    )

    return aggregated


def _compute_confidence(aggregated: Dict[str, Any]) -> float:
    """Compute confidence score from aggregated results.

    Uses overall_confidence from aggregate_research_results() directly.
    That function already factors in invoice/calendar/email signals via
    compute_context_aware_confidence() — no extra boosts needed (matches legacy).
    """
    confidence = aggregated.get("overall_confidence") or aggregated.get("confidence", 0.0)
    return round(float(confidence), 2)


async def _store_browser_execution_artifacts(
    task_id: str,
    research_result: Dict[str, Any],
    recording_data: Dict[str, Any],
    confidence: float,
) -> None:
    """
    Store browserExecution artifacts in extracted_data for LiveSessionModal timeline.
    Matches legacy worker_executor._finish_research format.
    """
    async with get_async_session() as db:
        from sqlalchemy import select
        result = await db.execute(
            select(Task).where(Task.id == UUID(task_id))
        )
        task = result.scalar_one_or_none()
        if not task:
            return

        now = datetime.utcnow()
        existing_data = task.extracted_data or {}
        browser_execution = existing_data.get("browserExecution", {})
        attempts = browser_execution.get("attempts", [])

        attempts.append({
            "attempt_number": task.attempt_count,
            "worker_id": "choreo-worker",
            "started_at": task.leased_at.isoformat() if task.leased_at else None,
            "research_completed_at": now.isoformat(),
            "result": "research_complete",
            "output": research_result.get("output"),
            "history": research_result.get("history"),
            "suggested_category": (
                research_result.get("output", {}).get("category")
                if isinstance(research_result.get("output"), dict)
                else None
            ),
            "research_confidence": confidence,
        })

        browser_execution["attempts"] = attempts
        browser_execution["last_research_at"] = now.isoformat()
        browser_execution["research_count"] = len(attempts)
        existing_data["browserExecution"] = browser_execution
        task.extracted_data = existing_data

        # Save recording URL
        if recording_data.get("url"):
            task.session_recording_url = recording_data["url"]
            task.session_recording_duration = recording_data.get("duration")

        await db.commit()


async def _finish_and_graduate(
    task_id: str,
    aggregated: Dict[str, Any],
    confidence: float,
    recording_data: Dict[str, Any],
    business_profile_id: Optional[str],
) -> None:
    """
    Finish research and always graduate bank_transaction → reconciliation.
    Matches legacy worker_executor._finish_research behavior.
    """
    async with get_async_session() as db:
        from sqlalchemy import select
        result = await db.execute(
            select(Task).where(Task.id == UUID(task_id))
        )
        task = result.scalar_one_or_none()
        if not task:
            return

        # Update task with research results
        existing_data = task.extracted_data or {}
        existing_data["research_results"] = aggregated
        existing_data["research_completed_at"] = datetime.utcnow().isoformat()
        task.extracted_data = existing_data
        task.confidence_score = confidence

        # Save recording URL
        if recording_data.get("url"):
            task.session_recording_url = recording_data["url"]
            task.session_recording_duration = recording_data.get("duration")

        # Clear lease fields — research done
        task.lease_id = None
        task.leased_by = None
        task.leased_at = None
        task.lease_expires_at = None

        # Commit before graduation so reconciliation task inherits recording URL
        await db.commit()
        await db.refresh(task)

        # GRADUATION: always graduate bank_transaction → reconciliation (like legacy worker)
        try:
            research_results = aggregated
            reconciliation_task = await graduate_to_reconciliation(
                db=db,
                bank_transaction_task=task,
                research_results=research_results,
            )
            logger.info(
                f"Graduated bank_transaction {task_id} -> reconciliation {reconciliation_task.id}"
            )
        except Exception as e:
            logger.exception(f"Failed to graduate task {task_id}: {e}")
            # Fall through to pending on graduation failure
            task.status = TaskStatus.PENDING.value
            await db.commit()


async def _update_task(
    task_id: str,
    aggregated: Dict[str, Any],
    confidence: float,
    recording_data: Dict[str, Any],
) -> None:
    """Update task with research results."""
    async with get_async_session() as db:
        from sqlalchemy import select
        result = await db.execute(
            select(Task).where(Task.id == UUID(task_id))
        )
        task = result.scalar_one_or_none()
        if task:
            # Update task with research results
            existing_data = task.extracted_data or {}
            existing_data["research_results"] = aggregated
            existing_data["research_completed_at"] = datetime.utcnow().isoformat()
            task.extracted_data = existing_data
            task.confidence_score = confidence

            # Save recording URL
            if recording_data.get("url"):
                task.session_recording_url = recording_data["url"]
                task.session_recording_duration = recording_data.get("duration")

            # Research done — release lease, ready for human review
            task.status = TaskStatus.PENDING.value
            task.lease_id = None
            task.leased_by = None
            task.leased_at = None
            task.lease_expires_at = None

            await db.commit()


async def _fail_task(task_id: str, error: str) -> None:
    """Record task failure and clear lease. Choreo server owns retry scheduling.

    The choreo server's executor handles retry logic (exponential backoff,
    attempt < max_attempts check, re-queuing). This function only:
    1. Increments attempt_count in the DB for tracking
    2. Clears the lease so the task isn't stuck in LEASED state
    3. Sets FAILED only when max_attempts is exhausted (terminal)

    The `raise` after this call propagates to the SDK worker, which calls
    `fail_run(should_retry=attempt < max_attempts)` on the choreo server.
    The server then re-queues the run with backoff — no DB-level pending
    reset needed (that would cause duplicate runs via backfill).
    """
    async with get_async_session() as db:
        from sqlalchemy import select
        result = await db.execute(
            select(Task).where(Task.id == UUID(task_id))
        )
        task = result.scalar_one_or_none()
        if task:
            # Don't increment attempt_count here — _load_task already increments
            # it when leasing. This avoids double-counting.
            if (task.attempt_count or 0) >= (task.max_attempts or 3):
                task.status = TaskStatus.FAILED.value
                logger.warning(f"Task {task_id} failed permanently after {task.attempt_count} attempts: {error}")
            else:
                # Keep status as LEASED — choreo server will re-queue the run
                # and the worker will re-lease and re-execute. Setting PENDING
                # here would let _backfill_pending_tasks emit a duplicate event.
                logger.info(f"Task {task_id} attempt {task.attempt_count} failed, choreo will retry: {error}")
            task.lease_id = None
            task.leased_by = None
            task.leased_at = None
            task.lease_expires_at = None
            await db.commit()


async def _mark_exhausted_task_failed(task_id: str) -> None:
    """Mark task as FAILED if attempt_count >= max_attempts but status is still pending/leased.

    This catches the limbo state where _load_task can't find the task (filtered out by
    attempt_count < max_attempts) but the task was never marked FAILED because the
    exception propagated before _fail_task could run.
    """
    async with get_async_session() as db:
        from sqlalchemy import select, and_, or_
        result = await db.execute(
            select(Task).where(
                and_(
                    Task.id == UUID(task_id),
                    or_(
                        Task.status == TaskStatus.PENDING.value,
                        Task.status == TaskStatus.LEASED.value,
                    ),
                    Task.attempt_count >= Task.max_attempts,
                )
            )
        )
        task = result.scalar_one_or_none()
        if task:
            task.status = TaskStatus.FAILED.value
            task.lease_id = None
            task.leased_by = None
            task.leased_at = None
            task.lease_expires_at = None
            await db.commit()
            logger.warning(
                f"Task {task_id} marked FAILED — attempts exhausted "
                f"({task.attempt_count}/{task.max_attempts}) but was stuck in {task.status}"
            )


async def _set_needs_context(
    task_id: str,
    aggregated: Dict[str, Any],
    confidence: float,
    recording_data: Dict[str, Any],
) -> None:
    """Mark task as needing human context — some evidence but not enough."""
    async with get_async_session() as db:
        from sqlalchemy import select
        result = await db.execute(
            select(Task).where(Task.id == UUID(task_id))
        )
        task = result.scalar_one_or_none()
        if task:
            existing_data = task.extracted_data or {}
            existing_data["research_results"] = aggregated
            existing_data["research_completed_at"] = datetime.utcnow().isoformat()
            existing_data["needs_context_reason"] = "Research found partial evidence but confidence too low for auto-graduation"
            task.extracted_data = existing_data
            task.confidence_score = confidence

            if recording_data.get("url"):
                task.session_recording_url = recording_data["url"]
                task.session_recording_duration = recording_data.get("duration")

            task.status = TaskStatus.NEEDS_CONTEXT.value
            task.lease_id = None
            task.leased_by = None
            task.leased_at = None
            task.lease_expires_at = None
            await db.commit()


async def _fail_research(
    task_id: str,
    aggregated: Dict[str, Any],
    confidence: float,
    recording_data: Dict[str, Any],
) -> None:
    """Mark task as failed — research found nothing useful."""
    async with get_async_session() as db:
        from sqlalchemy import select
        result = await db.execute(
            select(Task).where(Task.id == UUID(task_id))
        )
        task = result.scalar_one_or_none()
        if task:
            existing_data = task.extracted_data or {}
            existing_data["research_results"] = aggregated
            existing_data["research_completed_at"] = datetime.utcnow().isoformat()
            task.extracted_data = existing_data
            task.confidence_score = confidence

            if recording_data.get("url"):
                task.session_recording_url = recording_data["url"]
                task.session_recording_duration = recording_data.get("duration")

            task.status = TaskStatus.FAILED.value
            task.lease_id = None
            task.leased_by = None
            task.leased_at = None
            task.lease_expires_at = None
            await db.commit()


async def _create_reconciliation_task(
    source_task_id: str,
    business_profile_id: str,
    research_results: Dict[str, Any],
    confidence_score: float,
    recording_url: Optional[str],
) -> str:
    """Create reconciliation task from graduated bank transaction."""
    async with get_async_session() as db:
        # Load source task
        from sqlalchemy import select
        result = await db.execute(
            select(Task).where(Task.id == UUID(source_task_id))
        )
        source_task = result.scalar_one_or_none()

        if source_task:
            reconciliation_task = await graduate_to_reconciliation(
                db=db,
                bank_transaction_task=source_task,
                research_results=research_results,
            )
            return str(reconciliation_task.id)

        return ""


async def _notify_reconciliation_ready(reconciliation_id: str) -> None:
    """Notify that reconciliation task is ready for review."""
    if not reconciliation_id:
        return

    from app.api.v1.notifications import notify_profile_members
    from app.models.notification import NotificationType, NotificationPriority

    async with get_async_session() as db:
        from sqlalchemy import select
        result = await db.execute(
            select(Task).where(Task.id == UUID(reconciliation_id))
        )
        task = result.scalar_one_or_none()

        if task:
            await notify_profile_members(
                db=db,
                business_profile_id=task.business_profile_id,
                notification_type=NotificationType.TASK_READY,
                priority=NotificationPriority.NORMAL,
                title="Reconciliation Ready",
                message=f"Bank transaction research complete. Ready for review.",
                data={"task_id": str(task.id)},
            )


# =============================================================================
# Worker startup
# =============================================================================

async def _backfill_pending_tasks():
    """
    On startup, reset stale leases and emit Choreo events for existing
    low-confidence pending bank transactions that predate Choreo.
    """
    from sqlalchemy import select, update, and_

    LOW_CONFIDENCE_THRESHOLD = 0.5

    async with get_async_session() as db:
        # Step 1: Reset stale leased tasks back to pending
        # These were leased by the legacy WorkerExecutor but never completed
        reset_result = await db.execute(
            update(Task)
            .where(
                and_(
                    Task.task_type == TaskType.BANK_TRANSACTION.value,
                    Task.status == TaskStatus.LEASED.value,
                    Task.confidence_score < LOW_CONFIDENCE_THRESHOLD,
                )
            )
            .values(
                status=TaskStatus.PENDING.value,
                lease_id=None,
                leased_by=None,
                leased_at=None,
                lease_expires_at=None,
            )
        )
        await db.commit()
        reset_count = reset_result.rowcount
        if reset_count:
            logger.info(f"Reset {reset_count} stale leased tasks back to pending")

        # Step 2: Find all pending low-confidence tasks and emit Choreo events
        result = await db.execute(
            select(Task).where(
                and_(
                    Task.task_type == TaskType.BANK_TRANSACTION.value,
                    Task.status == TaskStatus.PENDING.value,
                    Task.confidence_score < LOW_CONFIDENCE_THRESHOLD,
                    Task.attempt_count < Task.max_attempts,
                    Task.deleted_at.is_(None),
                )
            )
        )
        tasks = result.scalars().all()

        if tasks:
            logger.info(f"Backfilling {len(tasks)} pending tasks into Choreo")
            for task in tasks:
                try:
                    await choreo.send(
                        "bank_transaction.research_needed",
                        {
                            "task_id": str(task.id),
                            "business_profile_id": str(task.business_profile_id),
                            "triggered_at": datetime.utcnow().isoformat(),
                            "backfill": True,
                        },
                        idempotency_key=f"backfill-{task.id}",
                    )
                except Exception as e:
                    logger.warning(f"Failed to emit backfill event for task {task.id}: {e}")
            logger.info(f"Backfill complete: emitted events for {len(tasks)} tasks")
        else:
            logger.info("No pending low-confidence tasks to backfill")


async def start_choreo_worker():
    """Start the Choreo worker to process research tasks."""
    global CHOREO_WORKER_RUNNING, CHOREO_WORKER_HEARTBEAT, CHOREO_WORKER_LAST_ERROR
    logger.info(f"Starting Choreo research worker, connecting to {CHOREO_SERVER_URL}")
    CHOREO_WORKER_RUNNING = True
    CHOREO_WORKER_HEARTBEAT = datetime.utcnow()
    CHOREO_WORKER_LAST_ERROR = None

    async def _heartbeat_loop():
        global CHOREO_WORKER_HEARTBEAT
        while CHOREO_WORKER_RUNNING:
            CHOREO_WORKER_HEARTBEAT = datetime.utcnow()
            await asyncio.sleep(30)

    heartbeat_task = asyncio.create_task(_heartbeat_loop())

    # Register functions FIRST so Choreo creates runs for backfill events
    try:
        await choreo._register_functions()
        logger.info("Functions registered with Choreo server")
    except Exception as e:
        logger.error(f"Failed to register functions: {e}")
        raise

    # Backfill existing pending tasks that predate Choreo
    logger.info("Starting backfill...")
    try:
        await _backfill_pending_tasks()
        logger.info("Backfill complete")
    except Exception as e:
        logger.error(f"Backfill failed (non-fatal): {e}")

    logger.info("Starting Choreo worker loop...")
    try:
        await choreo.start_worker()
    except Exception as e:
        CHOREO_WORKER_LAST_ERROR = str(e)
        logger.error(f"Choreo worker stopped unexpectedly: {e}")
        raise
    finally:
        CHOREO_WORKER_RUNNING = False
        heartbeat_task.cancel()
        try:
            await heartbeat_task
        except asyncio.CancelledError:
            pass


def emit_research_event(task_id: str, business_profile_id: str) -> None:
    """
    Emit event to trigger research for a bank transaction.

    Call this when a low-confidence bank transaction is created/updated.
    """
    import asyncio

    async def _emit():
        await choreo.send(
            "bank_transaction.research_needed",
            {
                "task_id": str(task_id),
                "business_profile_id": str(business_profile_id),
                "triggered_at": datetime.utcnow().isoformat(),
            }
        )

    # Run in event loop if available, otherwise create one
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            asyncio.create_task(_emit())
        else:
            loop.run_until_complete(_emit())
    except RuntimeError:
        asyncio.run(_emit())
