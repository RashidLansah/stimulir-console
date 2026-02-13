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
import traceback
from datetime import datetime, timedelta
from typing import Any, Dict, Optional
from uuid import UUID
import uuid

from app.services.choreo_runtime import choreo

from app.core.config import settings
from app.core.database import get_async_session, engine, is_sqlite
from app.models.task import Task, TaskStatus, TaskType
from app.services.research_prompts import aggregate_research_results
from app.services.graduation import graduate_to_reconciliation
from app.services import durable_sessions as ds
from app.services.worker_runtime import CleanupStats, DomainLease, DurableQueueRuntime, RunOutcome
# Outbox removed - using direct Choreo event sending

logger = logging.getLogger(__name__)


def _uuid_to_pg_advisory_int32_pair(value: str) -> tuple[int, int]:
    """Map a UUID string to two signed int32 keys for pg_advisory_lock(int4, int4)."""
    u = uuid.UUID(str(value))
    b = u.bytes
    k1 = int.from_bytes(b[0:4], "big", signed=False)
    k2 = int.from_bytes(b[4:8], "big", signed=False)
    # Convert to signed int32 range for Postgres int4
    if k1 >= 2**31:
        k1 -= 2**32
    if k2 >= 2**31:
        k2 -= 2**32
    return k1, k2


async def _try_acquire_business_profile_lock(business_profile_id: str):
    """Single-flight guard per business_profile_id using a dedicated DB connection.

    Returns an open AsyncConnection if acquired, else None.
    """
    if not business_profile_id or is_sqlite:
        return None

    from sqlalchemy import text

    k1, k2 = _uuid_to_pg_advisory_int32_pair(business_profile_id)
    conn = await engine.connect()
    try:
        res = await conn.execute(
            text("SELECT pg_try_advisory_lock(:k1, :k2)"),
            {"k1": k1, "k2": k2},
        )
        acquired = bool(res.scalar())
        if not acquired:
            await conn.close()
            return None
        return conn
    except Exception:
        await conn.close()
        raise


async def _release_business_profile_lock(conn, business_profile_id: str) -> None:
    if not conn:
        return
    if not business_profile_id or is_sqlite:
        await conn.close()
        return

    from sqlalchemy import text

    k1, k2 = _uuid_to_pg_advisory_int32_pair(business_profile_id)
    try:
        await conn.execute(text("SELECT pg_advisory_unlock(:k1, :k2)"), {"k1": k1, "k2": k2})
    finally:
        await conn.close()

# Choreo configuration
CHOREO_SERVER_URL = settings.CHOREO_SERVER_URL if hasattr(settings, "CHOREO_SERVER_URL") else "http://localhost:8080"
LEASE_DURATION_SECONDS = 600  # 10 minutes for long-running browser research
LEASE_HEARTBEAT_SECONDS = 30
# Confidence is stored on a 0–100 scale across the app (see tasks.py, seed data, UI).
# Tasks below this threshold are queued for research.
LOW_CONFIDENCE_THRESHOLD = 50

STEP_TIMEOUTS = {
    "load-task": 30,
    "browser-research": 480,  # 8 minutes
    "validate-and-retry": 480,  # Same as browser-research - it's doing a full browser run
    "capture-recording": 30,
    "aggregate-results": 30,
    "compute-confidence": 10,
    "store-artifacts": 30,
    "finish-research": 30,
}

# Worker recovery configuration
CHOREO_WORKER_MAX_RESTARTS = getattr(settings, "CHOREO_WORKER_MAX_RESTARTS", 5)
CHOREO_WORKER_RESTART_DELAY_SECONDS = getattr(settings, "CHOREO_WORKER_RESTART_DELAY_SECONDS", 5)
CHOREO_WORKER_RECOVERY_ENABLED = getattr(settings, "CHOREO_WORKER_RECOVERY_ENABLED", True)

CHOREO_WORKER_RUNNING = False
CHOREO_WORKER_HEARTBEAT: Optional[datetime] = None
CHOREO_WORKER_LAST_ERROR: Optional[str] = None
CHOREO_WORKER_RESTART_COUNT = 0
CHOREO_WORKER_POLL_COUNT = 0
CHOREO_WORKER_LAST_POLL: Optional[datetime] = None
_DUPLICATE_ENQUEUE_DROPS = 0


def sanitize_for_json(
    value: Any,
    *,
    max_depth: int = 6,
    max_items: int = 1000,
    max_str: int = 10_000,
) -> Any:
    """Best-effort sanitization to keep step outputs JSON-safe and non-recursive."""
    seen: set[int] = set()

    def _sanitize(obj: Any, depth: int) -> Any:
        if depth > max_depth:
            return "<max_depth>"

        if obj is None or isinstance(obj, (bool, int, float)):
            return obj

        if isinstance(obj, str):
            if len(obj) > max_str:
                return obj[:max_str] + "...<truncated>"
            return obj

        if isinstance(obj, (datetime, UUID)):
            return str(obj)

        if isinstance(obj, bytes):
            return obj.decode("utf-8", errors="replace")

        obj_id = id(obj)
        if obj_id in seen:
            return "<circular>"

        seen.add(obj_id)
        try:
            if isinstance(obj, dict):
                sanitized: Dict[str, Any] = {}
                for idx, (k, v) in enumerate(obj.items()):
                    if idx >= max_items:
                        sanitized["...<truncated>"] = f"{len(obj) - max_items} more items"
                        break
                    key = str(k)
                    sanitized[key] = _sanitize(v, depth + 1)
                return sanitized

            if isinstance(obj, (list, tuple, set)):
                out: list[Any] = []
                for idx, item in enumerate(obj):
                    if idx >= max_items:
                        out.append(f"...<truncated {len(obj) - max_items} more items>")
                        break
                    out.append(_sanitize(item, depth + 1))
                return out

            # Fallback: string representation
            return str(obj)
        finally:
            seen.remove(obj_id)

    return _sanitize(value, 0)


async def _run_step(step, step_id: str, func, *, timeout: Optional[float] = None) -> Any:
    """Run a Choreo step and sanitize the output before persistence."""
    async def _wrapped():
        result = func()
        if asyncio.iscoroutine(result):
            result = await result
        return sanitize_for_json(result)

    return await step.run(step_id, _wrapped, timeout=timeout)


_trace_queue: asyncio.Queue = asyncio.Queue(maxsize=200)
_trace_worker_started = False


async def _trace_flush_worker():
    """Background worker that batches trace events and writes them in one DB session."""
    while True:
        batch = []
        # Wait for at least one item
        try:
            item = await asyncio.wait_for(_trace_queue.get(), timeout=5.0)
            batch.append(item)
        except asyncio.TimeoutError:
            continue
        # Drain the rest of the queue (up to 20 per batch)
        while len(batch) < 20:
            try:
                batch.append(_trace_queue.get_nowait())
            except asyncio.QueueEmpty:
                break

        # Write all events in one session
        try:
            async with get_async_session() as db:
                for task_id, event_type, payload in batch:
                    session_id = UUID(task_id)
                    fork = await ds.get_latest_fork(db, session_id=session_id)
                    if not fork:
                        fork = await ds.create_fork(
                            db,
                            session_id=session_id,
                            created_by="choreo-worker",
                            reason="choreo_orchestration",
                        )
                    await ds.append_event(
                        db,
                        session_id=session_id,
                        fork_id=fork.id,
                        event_type=event_type,
                        actor_type="worker",
                        actor_id="choreo-worker",
                        idempotency_key=f"choreo:{task_id}:{event_type}:{datetime.utcnow().isoformat()}",
                        payload=sanitize_for_json(payload or {}),
                    )
                await db.commit()
        except Exception as e:
            logger.warning(f"Failed to flush {len(batch)} trace events: {e}")


async def _emit_trace(task_id: str, event_type: str, payload: Optional[Dict[str, Any]] = None) -> None:
    """Queue a trace event for batched writing (non-blocking, saves DB connections)."""
    global _trace_worker_started
    if not _trace_worker_started:
        _trace_worker_started = True
        asyncio.create_task(_trace_flush_worker())
    try:
        _trace_queue.put_nowait((task_id, event_type, payload))
    except asyncio.QueueFull:
        logger.warning(f"Trace queue full, dropping {event_type} for task {task_id}")


def _is_duplicate_enqueue_error(exc: Exception) -> bool:
    """Best-effort detection for idempotency duplicate enqueue responses."""
    msg = str(exc).lower()
    return (
        "idempot" in msg
        or "duplicate" in msg
        or "already exists" in msg
        or "already queued" in msg
        or "already processed" in msg
    )


def _log_duplicate_enqueue_drop(source: str, task_id: str, idempotency_key: str) -> None:
    """Emit a one-line counter-style log for dropped duplicate enqueue attempts."""
    global _DUPLICATE_ENQUEUE_DROPS
    _DUPLICATE_ENQUEUE_DROPS += 1
    logger.info(
        "enqueue_dedup_drop count=%s source=%s task_id=%s key=%s",
        _DUPLICATE_ENQUEUE_DROPS,
        source,
        task_id,
        idempotency_key,
    )


def _is_step_persistence_error(exc: Exception) -> bool:
    """Classify orchestration step persistence failures (HTTP 500 on /steps/*)."""
    msg = str(exc).lower()
    return "persist step" in msg or (
        "500 internal server error" in msg and "/steps/" in msg
    )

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


# Shared Choreo client is initialized in choreo_runtime.py


@choreo.function(
    "research-bank-transaction",
    trigger="bank_transaction.research_needed",
    retries=settings.CHOREO_RESEARCH_RETRIES,
    timeout=600,  # 10 minutes for browser research
    concurrency=settings.CHOREO_RESEARCH_CONCURRENCY,
)
async def research_bank_transaction(ctx, step):
    """
    Durable function for researching bank transactions.

    Each step is checkpointed - if the worker crashes, it resumes from
    the last successful step.
    """
    task_id = ctx.data.get("task_id")
    business_profile_id = ctx.data.get("business_profile_id")
    requested_task_id = task_id
    leased_task_id: Optional[str] = None
    current_step: Optional[str] = None
    profile_lock_conn = None
    locked_business_profile_id: Optional[str] = None

    logger.info(f"Starting research for bank transaction task {task_id}")

    heartbeat_task: Optional[asyncio.Task] = None
    try:
        # Step 1: Load task from database (marks as LEASED)
        current_step = "load-task"
        async def _load_and_capture():
            nonlocal leased_task_id
            loaded = await _load_task(task_id, allow_fallback=True)
            if isinstance(loaded, dict):
                leased_task_id = loaded.get("id") or leased_task_id
            return loaded

        task_data = await _run_step(
            step,
            current_step,
            _load_and_capture,
            timeout=STEP_TIMEOUTS["load-task"],
        )

        if not task_data:
            # Task not loadable — either doesn't exist, already completed,
            # or attempt_count >= max_attempts. Mark as FAILED if exhausted.
            logger.info(f"Task {task_id} not runnable — checking if attempts exhausted")
            await _mark_exhausted_task_failed(task_id)
            return {"outcome": "skipped"}

        # Queue fallback may claim a different task than requested
        if task_data.get("id") and requested_task_id and task_data.get("id") != requested_task_id:
            logger.warning(
                "Queue fallback: requested_task_id=%s -> actual_task_id=%s",
                requested_task_id,
                task_data.get("id"),
            )
        task_id = task_data.get("id") or task_id
        business_profile_id = task_data.get("business_profile_id") or business_profile_id

        # Enforce single-flight per business profile: parallelize across profiles,
        # but never run concurrent research for the same profile/session context.
        locked_business_profile_id = business_profile_id
        profile_lock_conn = await _try_acquire_business_profile_lock(business_profile_id)
        if not profile_lock_conn:
            # Make lock contention visible in durable trace; otherwise the UI shows
            # "executing" with no steps, which looks like a hang.
            await _emit_trace(task_id, ds.DurableSessionEventTypes.STEP_SKIPPED, {
                "step": "business_profile_lock",
                "reason": "busy",
                "business_profile_id": business_profile_id,
                "retry_owner": "choreo",
            })
            # Don't burn attempts for lock contention; put the task back into the queue.
            await _rollback_load_task_attempt(
                task_id,
                error="profile_lock_contention",
                run_id=getattr(ctx, "run_id", None),
            )
            logger.info(
                "profile_lock_busy task_id=%s business_profile_id=%s retry_owner=choreo",
                task_id,
                business_profile_id,
            )
            raise RuntimeError(f"Task {task_id}: business_profile lock busy; retry later")

        # Start lease heartbeat while executing
        heartbeat_task = _start_task_lease_heartbeat(task_id, "choreo-worker")

        # Trace: task leased
        await _emit_trace(task_id, ds.DurableSessionEventTypes.TASK_LEASED, {
            "worker_id": "choreo-worker",
            "attempt": task_data.get("attempt_count", 1),
        })

        # Step 2: Execute browser research
        await _emit_trace(task_id, ds.DurableSessionEventTypes.BROWSER_EXECUTION_STARTED, {
            "step": "browser-research",
        })
        current_step = "browser-research"
        research_result = await _run_step(
            step,
            current_step,
            lambda: _execute_browser_research(task_data),
            timeout=STEP_TIMEOUTS["browser-research"],
        )
        await _emit_trace(task_id, ds.DurableSessionEventTypes.BROWSER_EXECUTION_COMPLETED, {
            "step": "browser-research",
            "success": bool(research_result and not research_result.get("error")),
            "has_output": bool(research_result and research_result.get("output")),
        })

        # IMMEDIATELY store execution timeline for frontend timeline view
        # This bypasses choreo step persistence which may fail, ensuring timeline is available
        if research_result and research_result.get("history"):
            try:
                await _store_browser_execution_artifacts_immediate(
                    task_id=task_id,
                    research_result=research_result,
                )
                logger.info(f"Task {task_id}: stored execution timeline for frontend timeline view")
            except Exception as e:
                logger.warning(f"Task {task_id}: failed to store execution timeline: {e}")

        # Trace: RAW_OUTPUT_CAPTURED (matches legacy _finish_research)
        raw_output = research_result.get("output") if research_result else None
        await _emit_trace(task_id, ds.DurableSessionEventTypes.RAW_OUTPUT_CAPTURED, {
            "output": raw_output,
            "output_type": type(raw_output).__name__ if raw_output is not None else None,
        })

        # Check for needs_reauth.
        # Policy: retry once with refreshed context, then terminalize as needs_context.
        if isinstance(research_result, dict) and research_result.get("needs_reauth"):
            reauth_reason = str(research_result.get("error") or research_result.get("reason") or "auth_failure")
            terminalized = await _handle_auth_wall_retry_policy(
                task_id=task_id,
                reason=reauth_reason,
                attempt_count=task_data.get("attempt_count"),
                run_id=getattr(ctx, "run_id", None),
            )
            await _emit_trace(task_id, ds.DurableSessionEventTypes.CONTEXT_NEEDS_REAUTH, {
                "reason": reauth_reason,
                "task_id": task_id,
                "attempt_count": task_data.get("attempt_count"),
                "retry_exhausted": terminalized,
            })
            if terminalized:
                logger.warning(
                    "Task %s: auth wall persisted after refresh retry; marked needs_context/needs_reauth",
                    task_id,
                )
                return {
                    "task_id": task_id,
                    "outcome": "needs_reauth",
                    "retry_exhausted": True,
                }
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
        current_step = "validate-and-retry"
        research_result = await _run_step(
            step,
            current_step,
            lambda _r=_res: _validate_and_retry_output(task_data, _r),
            timeout=STEP_TIMEOUTS["validate-and-retry"],
        )

        # Step 3: Capture recording URL (if available)
        current_step = "capture-recording"
        recording_data = await _run_step(
            step,
            current_step,
            lambda: _capture_recording(research_result),
            timeout=STEP_TIMEOUTS["capture-recording"],
        )

        # Step 4: Aggregate research results
        current_step = "aggregate-results"
        aggregated = await _run_step(
            step,
            current_step,
            lambda: _aggregate_results(task_data, research_result),
            timeout=STEP_TIMEOUTS["aggregate-results"],
        )

        # Trace: EXTRACTION_COMPUTED (matches legacy _finish_research)
        await _emit_trace(task_id, ds.DurableSessionEventTypes.EXTRACTION_COMPUTED, {
            "research_results": aggregated,
        })

        # Trace: per-step STEP_COMPLETED / STEP_SKIPPED (derived from aggregated evidence)
        # STEP_FAILED is never emitted here — only on total execution failure (line 321)
        await _emit_per_step_traces(task_id, research_result, aggregated)

        # Step 5: Compute confidence score
        current_step = "compute-confidence"
        confidence = await _run_step(
            step,
            current_step,
            lambda: _compute_confidence(aggregated),
            timeout=STEP_TIMEOUTS["compute-confidence"],
        )
        await _emit_trace(task_id, ds.DurableSessionEventTypes.CONFIDENCE_COMPUTED, {
            "confidence": confidence,
            "invoice_found": aggregated.get("invoice_found"),
            "context_found": aggregated.get("context_found"),
            "calendar_event_found": aggregated.get("calendar_event_found"),
        })

        attempt_confidence, attempt_confidence_source = _extract_attempt_confidence(research_result)
        if abs(attempt_confidence - confidence) > 0.2:
            logger.warning(
                "attempt_final_confidence_divergence task_id=%s attempt=%s attempt_confidence=%s final_confidence=%s source=%s",
                task_id,
                task_data.get("attempt_count"),
                attempt_confidence,
                confidence,
                attempt_confidence_source,
            )

        # Trace: CHECKPOINT_CREATED (matches legacy _finish_research)
        await _emit_trace(task_id, ds.DurableSessionEventTypes.CHECKPOINT_CREATED, {
            "recording_url": recording_data.get("url"),
            "recording_duration": recording_data.get("duration"),
            "history_count": len(research_result.get("history") or []),
        })

        # Step 6: Store browserExecution artifacts for timeline (like legacy worker)
        current_step = "store-artifacts"
        await _run_step(
            step,
            current_step,
            lambda: _store_browser_execution_artifacts(
                task_id, research_result, recording_data, confidence
            ),
            timeout=STEP_TIMEOUTS["store-artifacts"],
        )

        # Step 7: Graduate or return to pending based on output quality.
        #
        # Legacy contract: bank_transaction tasks always graduate IF they produced
        # valid output. But legacy hard-fails tasks that produce invalid output
        # (success=False → _fail_task → retry or needs_context). Those never reach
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
            current_step = "finish-research"
            await _run_step(
                step,
                current_step,
                lambda: _update_task(task_id, aggregated, confidence, recording_data),
                timeout=STEP_TIMEOUTS["finish-research"],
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
        current_step = "finish-research"
        await _run_step(
            step,
            current_step,
            lambda: _finish_and_graduate(
                task_id, aggregated, confidence, recording_data, business_profile_id
            ),
            timeout=STEP_TIMEOUTS["finish-research"],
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
        run_id = getattr(ctx, "run_id", None)
        error_class = type(e).__name__
        persistence_error = _is_step_persistence_error(e)
        failed_task_id = leased_task_id or task_id

        logger.error(
            "research_run_failed task_id=%s run_id=%s step=%s error_class=%s retry_owner=choreo persistence_error=%s error=%s",
            failed_task_id,
            str(run_id) if run_id else None,
            current_step,
            error_class,
            persistence_error,
            str(e)[:500],
        )

        if persistence_error and current_step == "load-task" and leased_task_id:
            rolled_back = await _rollback_load_task_attempt(
                leased_task_id,
                error=str(e),
                run_id=run_id,
            )
            logger.warning(
                "load_task_persistence_rollback task_id=%s run_id=%s rolled_back=%s retry_owner=choreo",
                leased_task_id,
                str(run_id) if run_id else None,
                rolled_back,
            )

        trace = traceback.format_exc()
        if failed_task_id:
            await _emit_trace(failed_task_id, ds.DurableSessionEventTypes.STEP_FAILED, {
                "error": str(e)[:500],
                "step": current_step,
                "run_id": str(run_id) if run_id else None,
            })
            await _fail_task(failed_task_id, str(e), trace=trace, run_id=run_id, step_id=current_step)
        raise
    finally:
        try:
            await _release_business_profile_lock(profile_lock_conn, locked_business_profile_id or "")
        except Exception as e:
            logger.warning(
                "profile_lock_release_failed task_id=%s business_profile_id=%s error=%s",
                task_id,
                locked_business_profile_id,
                e,
            )
        if heartbeat_task:
            heartbeat_task.cancel()
            try:
                await heartbeat_task
            except asyncio.CancelledError:
                pass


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

async def _load_task(task_id: Optional[str], allow_fallback: bool = True) -> Optional[Dict[str, Any]]:
    """Atomically lease a task for Choreo with parallel execution support.

    Uses SELECT FOR UPDATE SKIP LOCKED for atomic row-level locking, allowing
    multiple tasks to be leased concurrently (up to concurrency limit).
    Choreo handles distributed coordination via run leasing.
    """
    # Health/diagnostics: Choreo doesn't expose a "polled" hook, but `_load_task`
    # is invoked as part of the durable run execution path. Use it as a proxy
    # signal that the worker is alive and processing.
    global CHOREO_WORKER_POLL_COUNT, CHOREO_WORKER_LAST_POLL, CHOREO_WORKER_HEARTBEAT
    CHOREO_WORKER_POLL_COUNT += 1
    CHOREO_WORKER_LAST_POLL = datetime.utcnow()
    CHOREO_WORKER_HEARTBEAT = CHOREO_WORKER_LAST_POLL

    async with get_async_session() as db:
        from sqlalchemy import select, and_, update, or_
        now = datetime.utcnow()

        try:
            # Cleanup and promotion are idempotent and safe to run without the
            # advisory lock. Keeping them outside the lock avoids holding the
            # lock during potentially-slow scans, which can cause Step timeouts.

            # Opportunistic cleanup: clear expired lease fields so single-flight
            # check doesn't block. Task stays LEASED (available for re-pickup).
            await db.execute(
                update(Task)
                .where(
                    and_(
                        Task.task_type == TaskType.BANK_TRANSACTION.value,
                        Task.status == TaskStatus.LEASED.value,
                        Task.lease_id.is_not(None),
                        # Only reset active leases. Queued-for-agent tasks use:
                        #   status='leased' AND lease_id IS NULL
                        # and must not be touched by cleanup.
                        or_(
                            Task.lease_expires_at.is_(None),
                            Task.lease_expires_at < now,
                            Task.leased_by.is_(None),
                        ),
                    )
                )
                .values(
                    lease_id=None,
                    leased_by=None,
                    leased_at=None,
                    lease_expires_at=None,
                )
            )

            # Guardrail: if anything created/left bank_transaction tasks in legacy
            # PENDING state, promote them into the Choreo queue.
            #
            # Queue semantics:
            # - queued:  status='leased' AND lease_id IS NULL
            # - active:  status='leased' AND lease_id IS NOT NULL
            promoted = await db.execute(
                update(Task)
                .where(
                    and_(
                        Task.task_type == TaskType.BANK_TRANSACTION.value,
                        Task.status == TaskStatus.PENDING.value,
                        Task.confidence_score < LOW_CONFIDENCE_THRESHOLD,
                        Task.attempt_count < Task.max_attempts,
                        Task.deleted_at.is_(None),
                    )
                )
                .values(
                    status=TaskStatus.LEASED.value,
                    lease_id=None,
                    leased_by=None,
                    leased_at=None,
                    lease_expires_at=None,
                )
            )
            if promoted.rowcount:
                logger.info(
                    "Promoted %s pending bank_transaction task(s) -> queued leased (load_task guardrail)",
                    promoted.rowcount,
                )

            # Cleanup: tasks that have exhausted attempts but are still sitting in the
            # queued-for-agent state (LEASED + lease_id is NULL) will never be picked
            # again due to the attempt_count < max_attempts filter. Mark them FAILED
            # deterministically here so they don't appear "stuck in leased" forever.
            exhausted = await db.execute(
                update(Task)
                .where(
                    and_(
                        Task.task_type == TaskType.BANK_TRANSACTION.value,
                        Task.status == TaskStatus.LEASED.value,
                        Task.lease_id.is_(None),  # queued semantics
                        Task.attempt_count >= Task.max_attempts,
                        Task.deleted_at.is_(None),
                    )
                )
                .values(
                    status=TaskStatus.FAILED.value,
                    leased_by=None,
                    leased_at=None,
                    lease_expires_at=None,
                    completed_at=now,
                    last_error=Task.last_error.op("coalesce")("max_attempts_exhausted: attempts exhausted in queue"),
                    last_error_at=Task.last_error_at.op("coalesce")(now),
                    last_error_step=Task.last_error_step.op("coalesce")("cleanup-exhausted"),
                )
            )
            if exhausted.rowcount:
                logger.warning(
                    "Marked %s exhausted bank_transaction task(s) FAILED (cleanup-exhausted)",
                    exhausted.rowcount,
                )

            # Step 1: Find and claim task
            # Queue semantics:
            # - status='leased' AND lease_id IS NULL means "queued-for-agent".
            # - Active execution is status='leased' AND lease_id IS NOT NULL.
            # This function only pulls from the queued leased rows.
            base_query = (
                select(Task)
                .where(
                    and_(
                        Task.task_type == TaskType.BANK_TRANSACTION.value,
                        Task.status == TaskStatus.LEASED.value,
                        Task.lease_id.is_(None),
                        Task.confidence_score < LOW_CONFIDENCE_THRESHOLD,
                        Task.attempt_count < Task.max_attempts,
                        Task.deleted_at.is_(None),
                    )
                )
            )

            # Queue semantics: the event is a wake-up signal, not a strict "process this ID".
            # This prevents a repeatedly failing task from starving all others.
            result = await db.execute(
                base_query
                .order_by(
                    Task.attempt_count.asc(),  # Prefer fresh/unattempted tasks
                    Task.created_at.asc(),     # FIFO among same attempt_count
                )
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            task = result.scalar_one_or_none()

            if not task:
                # Task not found or not eligible - this is normal for retries
                logger.debug(f"Task {task_id}: not found or not eligible for leasing")
                await db.commit()
                return None

            # Step 4: Atomically claim the task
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

            if task_id and str(task.id) != str(task_id):
                logger.info(
                    "Queue picked a different task than requested: requested_task_id=%s actual_task_id=%s",
                    task_id,
                    task.id,
                )

            logger.info(f"Task {task.id} leased successfully (attempt {task.attempt_count})")

            task_result = {
                "requested_task_id": str(task_id) if task_id else None,
                "id": str(task.id),
                "task_type": task.task_type,
                "business_profile_id": str(task.business_profile_id),
                "extracted_data": task.extracted_data or {},
                "confidence_score": task.confidence_score,
                "attempt_count": task.attempt_count,
                "amount": (task.extracted_data or {}).get("amount"),
                "category": (task.extracted_data or {}).get("category"),
            }

            # Pre-fetch browser context and prompts while we still hold a DB session.
            # This eliminates 4+ separate get_async_session() calls later in the pipeline,
            # preventing "Max client connections reached" under load.
            try:
                from app.services.research_prompts import get_research_prompts_async
                prompts = await get_research_prompts_async(db, task.extracted_data or {})
                # Serialize to dicts for Choreo JSON step checkpointing
                from dataclasses import asdict
                task_result["_prompts"] = [asdict(p) for p in prompts]
            except Exception as e:
                logger.warning(f"Failed to pre-fetch prompts for task {task.id}: {e}")

            try:
                from app.models.browser_context import StoredBrowserContext
                bp_id = task.business_profile_id
                ctx_result = await db.execute(
                    select(StoredBrowserContext).where(
                        StoredBrowserContext.business_profile_id == bp_id
                    )
                )
                stored = ctx_result.scalar_one_or_none()
                if stored and stored.cookies and not stored.refresh_requested:
                    COOKIE_MAX_AGE_SECONDS = 3600
                    age_seconds = (now - (stored.updated_at or stored.created_at)).total_seconds()
                    if age_seconds <= COOKIE_MAX_AGE_SECONDS:
                        task_result["_browser_ctx"] = {
                            "cookies": stored.cookies or [],
                            "local_storage": [],
                            "extension_context": {},
                        }
                        logger.info(f"Task {task.id}: pre-fetched browser context ({len(stored.cookies)} cookies, {age_seconds:.0f}s old)")
                    else:
                        logger.info(f"Task {task.id}: stored cookies stale ({age_seconds:.0f}s), will fetch fresh")
                        stored.refresh_requested = True
                        stored.refresh_requested_at = now
                        stored.refresh_reason = f"stale_cookies: {age_seconds:.0f}s old"
                        await db.commit()
            except Exception as e:
                logger.warning(f"Failed to pre-fetch browser context for task {task.id}: {e}")

            return task_result

        except Exception as e:
            logger.error(f"Error in _load_task for {task_id}: {e}")
            await db.rollback()
            return None


def _start_task_lease_heartbeat(task_id: str, leased_by: str) -> asyncio.Task:
    """Periodically extend lease_expires_at while a task is executing."""
    async def _heartbeat():
        try:
            while True:
                await asyncio.sleep(LEASE_HEARTBEAT_SECONDS)
                async with get_async_session() as db:
                    from sqlalchemy import update, and_
                    now = datetime.utcnow()
                    result = await db.execute(
                        update(Task)
                        .where(
                            and_(
                                Task.id == UUID(task_id),
                                Task.status == TaskStatus.LEASED.value,
                                Task.leased_by == leased_by,
                            )
                        )
                        .values(
                            lease_expires_at=now + timedelta(seconds=LEASE_DURATION_SECONDS)
                        )
                    )
                    await db.commit()
                    # If lease is gone or task is no longer leased, stop heartbeating
                    if result.rowcount == 0:
                        return
        except asyncio.CancelledError:
            return

    return asyncio.create_task(_heartbeat())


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
    Execute browser-based research for the task using dedicated research-browser-service.

    Builds research prompt from database prompts and uses browser auth context
    from StoredBrowserContext (fast) or BrowserContextRequest (encrypted polling).
    """
    from app.services.browser_use import browser_use_service
    from app.services.research_prompts import get_research_prompts_async

    task_id = task_data.get("id")
    extracted_data = task_data.get("extracted_data", {})
    business_profile_id = task_data.get("business_profile_id")

    # Use pre-fetched browser context from _load_task (saves DB session)
    browser_ctx = task_data.get("_browser_ctx")
    if not browser_ctx:
        # Fallback: fetch from DB (shouldn't happen normally)
        browser_ctx = await _get_browser_context(task_data)
    cookies = browser_ctx.get("cookies", [])
    local_storage = browser_ctx.get("local_storage", [])
    extension_context = browser_ctx.get("extension_context", {})

    if not cookies:
        logger.warning(f"Task {task_id}: no auth cookies available — browser research may fail")

    # Use pre-fetched prompts from _load_task (saves DB session)
    prompts = task_data.get("_prompts")
    if not prompts:
        async with get_async_session() as db:
            prompts = await get_research_prompts_async(db, extracted_data)

    if prompts:
        prompt_sections = []
        for p in prompts:
            # Handle both ResearchPrompt objects and dicts (from Choreo serialization)
            p_name = p.name if hasattr(p, 'name') else p.get("name", "research")
            p_prompt = (p.prompt if hasattr(p, 'prompt') else p.get("prompt", "")).strip()
            prompt_sections.append(f"## Research Task: {p_name}\n{p_prompt}")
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
        "Research a bank transaction. Execute each task below, then return ONE JSON object.\n\n"
        "OUTPUT FORMAT (JSON only, no prose):\n"
        "{\n"
        '  "gmail_invoice_search": {\n'
        '    "found_invoice": true/false,\n'
        '    "invoice_details": {\n'
        '      "email_subject": "...",\n'
        '      "email_from": "...",\n'
        '      "email_date": "...",\n'
        '      "invoice_number": "...",\n'
        '      "amount_found": "..."\n'
        "    },\n"
        '    "candidate_matches": [\n'
        '      {"invoice_number": "...", "amount_found": "...", "currency": "...", "email_date": "...", "match_notes": "..."}\n'
        "    ],\n"
        '    "search_queries_tried": ["..."],\n'
        '    "notes": "..."\n'
        "  },\n"
        '  "gmail_context_search": { ... } | null,\n'
        '  "calendar_event_search": { ... } | null,\n'
        '  "overall_confidence": 0.0-1.0\n'
        "}\n\n"
        "For Gmail invoice search, rank candidates by date + amount closeness. "
        "If bank currency and invoice currency differ, include approximate converted equivalence in notes/candidate match notes.\n\n"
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
            browser_service_url=settings.RESEARCH_BROWSER_SERVICE_URL or None,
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

    task_id = task_data.get("id")
    extracted_data = task_data.get("extracted_data", {})

    # Use pre-fetched prompts from _load_task (saves DB session)
    prompts = task_data.get("_prompts")
    if not prompts:
        from app.services.research_prompts import get_research_prompts_async
        async with get_async_session() as db:
            prompts = await get_research_prompts_async(db, extracted_data)

    if prompts:
        prompt_sections = []
        for p in prompts:
            # Handle both ResearchPrompt objects and dicts (from Choreo serialization)
            p_name = p.name if hasattr(p, 'name') else p.get("name", "research")
            p_prompt = (p.prompt if hasattr(p, 'prompt') else p.get("prompt", "")).strip()
            prompt_sections.append(f"## Research Task: {p_name}\n{p_prompt}")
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
        '    "candidate_matches": [{"invoice_number": "...", "amount_found": "...", "currency": "...", "email_date": "...", "match_notes": "..."}],\n'
        '    "search_queries_tried": ["..."],\n'
        '    "notes": "..."\n'
        "  },\n"
        '  "gmail_context_search": { "context_found": true/false, ... } | null,\n'
        '  "calendar_event_search": { "event_found": true/false, ... } | null,\n'
        '  "overall_confidence": 0.0-1.0,\n'
        '  "notes": "..."\n'
        "}\n\n"
        "Set optional tasks to null if not searched. "
        "If you searched but found nothing, set found_invoice: false (do NOT omit the key) and still fill candidate_matches when near candidates exist.\n\n"
        f"{sections_blob}"
    )

    # Use pre-fetched browser context (saves DB session)
    browser_ctx = task_data.get("_browser_ctx")
    if not browser_ctx:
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
            browser_service_url=settings.RESEARCH_BROWSER_SERVICE_URL or None,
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

        def _extract_markdown_invoice_candidates(text: str) -> list[dict]:
            candidates: list[dict] = []
            # Capture markdown rows like:
            # | MZDVRE-00014 | $25.00 | Dec 28, 2025 | Due |
            pattern = re.compile(
                r"\|\s*([A-Za-z0-9\-_]{4,})\s*\|\s*([$£€]?\s*[0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*\|\s*([^|]+?)\s*\|",
                re.IGNORECASE,
            )
            for invoice_number, amount_found, email_date in pattern.findall(text):
                amount_text = amount_found.strip()
                currency = "USD" if "$" in amount_text else ("GBP" if "£" in amount_text else None)
                candidates.append(
                    {
                        "invoice_number": invoice_number.strip(),
                        "amount_found": amount_text,
                        "currency": currency,
                        "email_date": email_date.strip(),
                    }
                )
            return candidates[:5]

        extracted_candidates = _extract_markdown_invoice_candidates(raw_output)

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
                "candidate_matches": extracted_candidates,
            }
            logger.info(f"_aggregate_results: prose extraction found invoice evidence: {prose_output['gmail_invoice_search']}")
        elif has_negative:
            # Explicitly mark as not found — don't leave ambiguous
            amount_match = re.search(r'([$£€]?\s*[0-9][0-9,]*(?:\.[0-9]{1,2})?)', raw_output, re.IGNORECASE)
            prose_output["gmail_invoice_search"] = {
                "found_invoice": False,
                "invoice_details": {
                    "amount_found": amount_match.group(1).strip() if amount_match else None,
                    "source": "prose_extraction",
                },
                "candidate_matches": extracted_candidates,
                "notes": raw_output[:1200],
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


def _coerce_unit_confidence(value: Any) -> Optional[float]:
    """Normalize confidence to 0-1 range (accepts 0-100 inputs)."""
    try:
        if value is None or isinstance(value, bool):
            return None
        score = float(value)
    except (ValueError, TypeError):
        return None

    if score > 1.0 and score <= 100.0:
        score = score / 100.0
    score = max(0.0, min(1.0, score))
    return round(score, 2)


def _extract_attempt_confidence(research_result: Dict[str, Any]) -> tuple[float, str]:
    """Best-effort attempt-local confidence from raw model output."""
    if not isinstance(research_result, dict):
        return 0.0, "agent_output"

    output = research_result.get("output")
    parsed_output: Any = output
    if isinstance(output, str):
        try:
            from app.services.research_prompts import _try_parse_json
            parsed_output = _try_parse_json(output)
        except Exception:
            parsed_output = output

    if isinstance(parsed_output, dict):
        for key in ("overall_confidence", "confidence"):
            parsed_score = _coerce_unit_confidence(parsed_output.get(key))
            if parsed_score is not None:
                return parsed_score, "agent_output"

    fallback_score = _coerce_unit_confidence(research_result.get("confidence"))
    if fallback_score is not None:
        return fallback_score, "agent_output"

    return 0.0, "agent_output"


def _upsert_browser_execution_attempt(
    attempts: list[Dict[str, Any]],
    attempt_payload: Dict[str, Any],
) -> None:
    """Insert or update by attempt_number to avoid duplicate attempt records."""
    attempt_number = attempt_payload.get("attempt_number")
    if attempt_number is None:
        attempts.append(attempt_payload)
        return

    for existing in attempts:
        if existing.get("attempt_number") != attempt_number:
            continue

        for key, value in attempt_payload.items():
            if value is None:
                continue
            if key == "history" and not value:
                continue
            existing[key] = value
        return

    attempts.append(attempt_payload)


async def _store_browser_execution_artifacts_immediate(
    task_id: str,
    research_result: Dict[str, Any],
) -> None:
    """Store browser execution timeline immediately after research completes.

    This bypasses choreo step persistence which may fail, ensuring the frontend
    can display the timeline even if choreo server returns errors.
    """
    from sqlalchemy import select

    async with get_async_session() as db:
        result = await db.execute(
            select(Task).where(Task.id == UUID(task_id))
        )
        task = result.scalar_one_or_none()
        if not task:
            logger.warning(f"Task {task_id}: not found when storing execution timeline")
            return

        now = datetime.utcnow()
        existing_data = task.extracted_data or {}
        browser_execution = existing_data.get("browserExecution", {})
        attempts = browser_execution.get("attempts", [])
        attempt_confidence, attempt_confidence_source = _extract_attempt_confidence(research_result)

        attempt_payload = {
            "attempt_number": task.attempt_count,
            "worker_id": "choreo-worker",
            "started_at": task.leased_at.isoformat() if task.leased_at else None,
            "research_completed_at": now.isoformat(),
            "result": "research_complete",
            "output": sanitize_for_json(research_result.get("output")),
            "history": sanitize_for_json(research_result.get("history")),
            "suggested_category": (
                research_result.get("output", {}).get("category")
                if isinstance(research_result.get("output"), dict)
                else None
            ),
            # Backward compatibility for existing UIs that read research_confidence.
            "research_confidence": attempt_confidence,
            "attempt_confidence": attempt_confidence,
            "attempt_confidence_source": attempt_confidence_source,
        }

        _upsert_browser_execution_attempt(attempts, attempt_payload)

        browser_execution["attempts"] = attempts
        browser_execution["last_research_at"] = now.isoformat()
        browser_execution["research_count"] = len(attempts)
        existing_data["browserExecution"] = browser_execution
        task.extracted_data = existing_data

        await db.commit()
        logger.info(f"Task {task_id}: stored execution timeline with {len(research_result.get('history', []))} steps")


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
        attempt_confidence, attempt_confidence_source = _extract_attempt_confidence(research_result)
        if attempt_confidence_source != "agent_output":
            attempt_confidence = confidence
            attempt_confidence_source = "aggregated"

        attempt_payload = {
            "attempt_number": task.attempt_count,
            "worker_id": "choreo-worker",
            "started_at": task.leased_at.isoformat() if task.leased_at else None,
            "research_completed_at": now.isoformat(),
            "result": "research_complete",
            "output": sanitize_for_json(research_result.get("output")),
            "history": sanitize_for_json(research_result.get("history")),
            "suggested_category": (
                research_result.get("output", {}).get("category")
                if isinstance(research_result.get("output"), dict)
                else None
            ),
            # Backward compatibility for existing UIs that read research_confidence.
            "research_confidence": attempt_confidence,
            "attempt_confidence": attempt_confidence,
            "attempt_confidence_source": attempt_confidence_source,
            "aggregated_confidence": confidence,
        }

        _upsert_browser_execution_attempt(attempts, attempt_payload)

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
        # Clear auth-wall markers after successful research completion.
        for key in (
            "auth_blocked",
            "reauth_required",
            "auth_reauth_retry_exhausted",
            "auth_reauth_retry_count",
            "reauth_reason",
            "reauth_detected_at",
            "last_reauth_attempt_count",
        ):
            existing_data.pop(key, None)
        existing_data["research_results"] = aggregated
        existing_data["research_completed_at"] = datetime.utcnow().isoformat()
        task.extracted_data = existing_data
        task.confidence_score = confidence

        # Clear error state on successful completion
        task.last_error = None
        task.last_error_trace = None
        task.last_error_at = None
        task.last_error_run_id = None
        task.last_error_step = None

        # Save recording URL
        if recording_data.get("url"):
            task.session_recording_url = recording_data["url"]
            task.session_recording_duration = recording_data.get("duration")

        # Clear lease fields — research done
        task.lease_id = None
        task.leased_by = None
        task.leased_at = None
        task.lease_expires_at = None

        # GRADUATION: bank_transaction → reconciliation (matches main branch pattern)
        # graduation.py sets bank_transaction to COMPLETED and creates reconciliation
        # as PENDING or NEEDS_CONTEXT. Task never goes to PENDING on happy path.
        research_results = aggregated
        reconciliation_task = await graduate_to_reconciliation(
            db=db,
            bank_transaction_task=task,
            research_results=research_results,
        )
        if reconciliation_task.task_type != TaskType.RECONCILIATION.value:
            logger.warning(
                "Task %s graduation skipped by guard (task_type=%s)",
                task_id,
                reconciliation_task.task_type,
            )
            return
        logger.info(
            f"Graduated bank_transaction {task_id} -> reconciliation {reconciliation_task.id}"
        )
        return  # graduation sets COMPLETED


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

            # Clear error state on successful completion
            task.last_error = None
            task.last_error_trace = None
            task.last_error_at = None
            task.last_error_run_id = None
            task.last_error_step = None

            # Save recording URL
            if recording_data.get("url"):
                task.session_recording_url = recording_data["url"]
                task.session_recording_duration = recording_data.get("duration")

            # Research done — clear lease fields, keep LEASED status.
            # Graduation or next step will set the final status.
            task.lease_id = None
            task.leased_by = None
            task.leased_at = None
            task.lease_expires_at = None

            await db.commit()


async def _record_task_error(
    task_id: str,
    error: str,
    trace: Optional[str],
    run_id: Optional[Any],
    step_id: Optional[str],
) -> None:
    async with get_async_session() as db:
        from sqlalchemy import select
        result = await db.execute(
            select(Task).where(Task.id == UUID(task_id))
        )
        task = result.scalar_one_or_none()
        if not task:
            return

        task.last_error = (error or "")[:1000]
        task.last_error_trace = (trace or "")[:12_000] if trace else None
        task.last_error_at = datetime.utcnow()
        task.last_error_run_id = str(run_id) if run_id else None
        task.last_error_step = step_id
        await db.commit()


async def _rollback_load_task_attempt(
    task_id: str,
    *,
    error: str,
    run_id: Optional[Any],
) -> bool:
    """Undo lease/attempt changes when load-task step persistence fails pre-execution."""
    async with get_async_session() as db:
        from sqlalchemy import select
        try:
            result = await db.execute(select(Task).where(Task.id == UUID(task_id)))
            task = result.scalar_one_or_none()
            if not task:
                return False

            if task.status != TaskStatus.LEASED.value:
                return False

            if (task.attempt_count or 0) > 0:
                task.attempt_count -= 1

            # Keep queued semantics (LEASED + no active lease fields)
            task.lease_id = None
            task.leased_by = None
            task.leased_at = None
            task.lease_expires_at = None
            await db.commit()
            logger.warning(
                "load_task_attempt_rolled_back task_id=%s run_id=%s retry_owner=choreo reason=%s new_attempt_count=%s",
                task_id,
                str(run_id) if run_id else None,
                error[:200],
                task.attempt_count,
            )
            return True
        except Exception as rollback_error:
            await db.rollback()
            logger.warning(
                "load_task_attempt_rollback_failed task_id=%s run_id=%s error=%s",
                task_id,
                str(run_id) if run_id else None,
                rollback_error,
            )
            return False


async def _fail_task(
    task_id: str,
    error: str,
    *,
    trace: Optional[str] = None,
    run_id: Optional[Any] = None,
    step_id: Optional[str] = None,
) -> None:
    """Record task failure and clear lease. Choreo server owns retry scheduling.

    The choreo server's executor handles retry logic (exponential backoff,
    attempt < max_attempts check, re-queuing). This function:
    1. Clears the lease so the task isn't stuck in LEASED state
    2. Sets FAILED only when max_attempts is exhausted (terminal)
    3. Returns to PENDING when retries remain so other tasks can proceed

    The `raise` after this call propagates to the SDK worker, which calls
    `fail_run(should_retry=attempt < max_attempts)` on the choreo server.
    The server re-queues the run with backoff. Event delivery uses idempotency
    keys to avoid duplicate runs on backfill.
    """
    if task_id:
        await _record_task_error(task_id, error, trace, run_id, step_id)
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
                # Stay LEASED — Choreo owns retry scheduling and will re-lease.
                # Task stays in Leased column for visibility during retries.
                logger.info(f"Task {task_id} attempt {task.attempt_count} failed, choreo will retry: {error}")
            # Clear lease fields so single-flight check doesn't block other tasks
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


async def _handle_auth_wall_retry_policy(
    task_id: str,
    *,
    reason: str,
    attempt_count: Optional[int],
    run_id: Optional[Any],
) -> bool:
    """Retry once on auth-wall, then mark task as explicit reauth-needed."""
    async with get_async_session() as db:
        from sqlalchemy import select
        result = await db.execute(select(Task).where(Task.id == UUID(task_id)))
        task = result.scalar_one_or_none()
        if not task:
            return False

        now = datetime.utcnow()
        existing_data = task.extracted_data if isinstance(task.extracted_data, dict) else {}
        previous_count_raw = existing_data.get("auth_reauth_retry_count", 0)
        try:
            previous_count = int(previous_count_raw)
        except (TypeError, ValueError):
            previous_count = 0
        retry_count = previous_count + 1

        existing_data["auth_reauth_retry_count"] = retry_count
        existing_data["reauth_reason"] = reason
        existing_data["reauth_detected_at"] = now.isoformat()
        existing_data["last_reauth_attempt_count"] = attempt_count

        retry_exhausted = retry_count >= 2
        if retry_exhausted:
            existing_data["auth_blocked"] = True
            existing_data["reauth_required"] = True
            existing_data["auth_reauth_retry_exhausted"] = True
            task.status = TaskStatus.NEEDS_CONTEXT.value
            task.lease_id = None
            task.leased_by = None
            task.leased_at = None
            task.lease_expires_at = None
            task.last_error = reason[:1000]
            task.last_error_at = now
            task.last_error_run_id = str(run_id) if run_id else None
            task.last_error_step = "browser-research"

            tags = list(task.tags or [])
            if "needs_reauth" not in tags:
                tags.append("needs_reauth")
            task.tags = tags

        task.extracted_data = existing_data
        await db.commit()

        logger.warning(
            "auth_wall_policy task_id=%s attempt_count=%s auth_retry_count=%s retry_exhausted=%s",
            task_id,
            attempt_count,
            retry_count,
            retry_exhausted,
        )
        return retry_exhausted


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
            if reconciliation_task.task_type != TaskType.RECONCILIATION.value:
                logger.warning(
                    "Skipping reconciliation event source_task=%s reason=auth_blocked_or_guarded",
                    source_task_id,
                )
                return ""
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
                notification_type=NotificationType.TASK_NEEDS_REVIEW.value,
                priority=NotificationPriority.NORMAL.value,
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
    from sqlalchemy import select, update, and_, or_

    LOW_CONFIDENCE_THRESHOLD = 50

    async with get_async_session() as db:
        now = datetime.utcnow()
        # Step 1: Clear expired lease fields (task stays LEASED for re-pickup)
        reset_result = await db.execute(
            update(Task)
            .where(
                and_(
                    Task.task_type == TaskType.BANK_TRANSACTION.value,
                    Task.status == TaskStatus.LEASED.value,
                    Task.confidence_score < LOW_CONFIDENCE_THRESHOLD,
                    Task.lease_id.is_not(None),
                    or_(
                        Task.lease_expires_at.is_(None),
                        Task.lease_expires_at < now,
                        Task.leased_by.is_(None),
                    ),
                )
            )
            .values(
                lease_id=None,
                leased_by=None,
                leased_at=None,
                lease_expires_at=None,
            )
        )
        await db.commit()
        reset_count = reset_result.rowcount
        if reset_count:
            logger.info(f"Cleared {reset_count} expired leases (tasks stay LEASED for re-pickup)")

        # Step 2: Promote eligible legacy PENDING rows into the Choreo queue.
        # Choreo queue semantics:
        # - queued:  status='leased' AND lease_id IS NULL
        # - active:  status='leased' AND lease_id IS NOT NULL
        promoted = await db.execute(
            update(Task)
            .where(
                and_(
                    Task.task_type == TaskType.BANK_TRANSACTION.value,
                    Task.status == TaskStatus.PENDING.value,
                    Task.confidence_score < LOW_CONFIDENCE_THRESHOLD,
                    Task.attempt_count < Task.max_attempts,
                    Task.deleted_at.is_(None),
                )
            )
            .values(
                status=TaskStatus.LEASED.value,
                lease_id=None,
                leased_by=None,
                leased_at=None,
                lease_expires_at=None,
            )
        )
        await db.commit()
        if promoted.rowcount:
            logger.info(f"Promoted {promoted.rowcount} legacy pending bank_transaction task(s) -> queued leased")

        # Step 3: Emit Choreo events for queued tasks with deterministic idempotency.
        # Key is scoped by task + attempt_count so restarts don't fan out duplicates.
        result = await db.execute(
            select(Task).where(
                and_(
                    Task.task_type == TaskType.BANK_TRANSACTION.value,
                    Task.status == TaskStatus.LEASED.value,
                    Task.lease_id.is_(None),
                    Task.confidence_score < LOW_CONFIDENCE_THRESHOLD,
                    Task.attempt_count < Task.max_attempts,
                    Task.deleted_at.is_(None),
                )
            )
        )
        tasks = result.scalars().all()

        if tasks:
            logger.info(f"Backfilling {len(tasks)} eligible tasks into Choreo")
            for task in tasks:
                idempotency_key = f"startup:{task.id}:{task.attempt_count}"
                try:
                    await choreo.send(
                        "bank_transaction.research_needed",
                        {
                            "task_id": str(task.id),
                            "business_profile_id": str(task.business_profile_id),
                            "triggered_at": datetime.utcnow().isoformat(),
                            "backfill": True,
                            "attempt_count": task.attempt_count,
                        },
                        idempotency_key=idempotency_key,
                    )
                except Exception as e:
                    if _is_duplicate_enqueue_error(e):
                        _log_duplicate_enqueue_drop(
                            source="startup_backfill",
                            task_id=str(task.id),
                            idempotency_key=idempotency_key,
                        )
                    else:
                        logger.warning(f"Failed to send backfill event for task {task.id}: {e}")
            logger.info(f"Backfill complete: emitted events for {len(tasks)} tasks")
        else:
            logger.info("No pending low-confidence tasks to backfill")


async def _reset_stale_leases() -> int:
    """
    Clear stale/broken lease fields on worker startup.

    Only touches tasks that were actively leased (have lease_id). Tasks created
    as queued-for-agent are:
      status='leased' AND lease_id IS NULL
    and must not be touched.

    Returns the number of leases cleared.
    """
    from sqlalchemy import update, and_, or_

    async with get_async_session() as db:
        now = datetime.utcnow()
        result = await db.execute(
            update(Task)
            .where(
                and_(
                    Task.task_type == TaskType.BANK_TRANSACTION.value,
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
                lease_id=None,
                leased_by=None,
                leased_at=None,
                lease_expires_at=None,
            )
        )
        await db.commit()
        return result.rowcount


async def _cleanup_tick_once() -> CleanupStats:
    """Run one cleanup tick for research queue lease hygiene + promotion."""
    from sqlalchemy import update, and_, or_, func

    promoted_events: list[tuple[str, str, int]] = []
    leases_reset = 0
    exhausted_failed = 0
    events_emitted = 0
    try:
        async with get_async_session() as db:
            now = datetime.utcnow()
            # Only reset tasks that were actually leased by a worker (have lease_id).
            # Queued-for-agent tasks are:
            #   status='leased' AND lease_id IS NULL
            # and must not be touched by cleanup.
            result = await db.execute(
                update(Task)
                .where(
                    and_(
                        Task.task_type == TaskType.BANK_TRANSACTION.value,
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
                    lease_id=None,
                    leased_by=None,
                    leased_at=None,
                    lease_expires_at=None,
                )
            )
            leases_reset = int(result.rowcount or 0)
            if leases_reset > 0:
                logger.info("Lease cleanup: cleared %s broken/expired leases", leases_reset)
            await db.commit()

            # Guardrail: terminalize tasks that have exhausted max attempts but are
            # stuck in the queued leased state (status='leased' AND lease_id IS NULL).
            #
            # Without this, exhausted tasks remain visible in the Leased lane forever,
            # but will never be picked up again because _load_task filters them out via
            # Task.attempt_count < Task.max_attempts.
            result = await db.execute(
                update(Task)
                .where(
                    and_(
                        Task.task_type == TaskType.BANK_TRANSACTION.value,
                        Task.deleted_at.is_(None),
                        Task.status.in_([TaskStatus.PENDING.value, TaskStatus.LEASED.value]),
                        Task.lease_id.is_(None),
                        Task.attempt_count >= Task.max_attempts,
                    )
                )
                .values(
                    status=TaskStatus.FAILED.value,
                    completed_at=now,
                    last_error=func.coalesce(
                        Task.last_error,
                        "max_attempts_exhausted: attempts exhausted in queue",
                    ),
                    last_error_at=func.coalesce(Task.last_error_at, now),
                    last_error_step=func.coalesce(Task.last_error_step, "cleanup-exhausted"),
                    # Ensure no lease residue remains.
                    leased_by=None,
                    leased_at=None,
                    lease_expires_at=None,
                )
            )
            exhausted_failed = int(result.rowcount or 0)
            if exhausted_failed > 0:
                logger.warning(
                    "Lease cleanup: marked %s exhausted bank_transaction task(s) as FAILED",
                    exhausted_failed,
                )
            await db.commit()

            # Guardrail: ensure low-confidence bank_transaction tasks never get
            # stranded in legacy PENDING. In Choreo mode the worker queue is:
            #   status='leased' AND lease_id IS NULL
            promoted = await db.execute(
                update(Task)
                .where(
                    and_(
                        Task.task_type == TaskType.BANK_TRANSACTION.value,
                        Task.status == TaskStatus.PENDING.value,
                        Task.confidence_score < LOW_CONFIDENCE_THRESHOLD,
                        Task.attempt_count < Task.max_attempts,
                        Task.deleted_at.is_(None),
                    )
                )
                .values(
                    status=TaskStatus.LEASED.value,
                    lease_id=None,
                    leased_by=None,
                    leased_at=None,
                    lease_expires_at=None,
                )
                .returning(Task.id, Task.business_profile_id, Task.attempt_count)
            )
            promoted_rows = promoted.all()
            if promoted_rows:
                promoted_events = [
                    (str(tid), str(bpid), int(attempt or 0))
                    for (tid, bpid, attempt) in promoted_rows
                ]
                logger.info(
                    "Lease cleanup: promoted %s pending bank_transaction task(s) -> queued leased",
                    len(promoted_events),
                )
            await db.commit()
    except Exception as e:
        logger.warning(f"Lease cleanup tick failed: {e}")
        return CleanupStats(leases_reset=leases_reset)

    # Send Choreo events outside the DB session so we don't hold a connection
    # while doing network I/O.
    for task_id, business_profile_id, attempt_count in promoted_events:
        idempotency_key = f"cleanup:{task_id}:{attempt_count}"
        try:
            await choreo.send(
                "bank_transaction.research_needed",
                {
                    "task_id": task_id,
                    "business_profile_id": business_profile_id,
                    "triggered_at": datetime.utcnow().isoformat(),
                    "promotion": True,
                    "attempt_count": attempt_count,
                },
                idempotency_key=idempotency_key,
            )
            events_emitted += 1
        except Exception as e:
            if _is_duplicate_enqueue_error(e):
                _log_duplicate_enqueue_drop(
                    source="lease_cleanup",
                    task_id=task_id,
                    idempotency_key=idempotency_key,
                )
            else:
                logger.warning(f"Lease cleanup: failed to enqueue promoted task {task_id}: {e}")

    return CleanupStats(
        leases_reset=leases_reset,
        tasks_promoted=len(promoted_events),
        events_emitted=events_emitted,
    )


class _ResearchDurableAdapter:
    name = "research-durable-adapter"

    async def startup(self) -> None:
        await choreo._register_functions()
        logger.info("Functions registered with Choreo server")
        try:
            await _backfill_pending_tasks()
        except Exception as e:
            logger.warning(f"Startup backfill failed: {e}")

    async def claim(self, requested_task_id: str | None, run_ctx: dict) -> DomainLease | None:
        # Current integration uses choreo.start_worker() for run claiming.
        return None

    async def execute(self, lease: DomainLease, ctx: Dict[str, Any], step: Dict[str, Any]) -> Dict[str, Any]:
        return {}

    async def heartbeat(self, lease: DomainLease) -> bool:
        global CHOREO_WORKER_HEARTBEAT
        CHOREO_WORKER_HEARTBEAT = datetime.utcnow()
        return True

    async def finalize(self, lease: DomainLease, outcome: RunOutcome) -> None:
        return None

    async def cleanup_tick(self) -> CleanupStats:
        return await _cleanup_tick_once()


async def start_choreo_worker():
    """Start Choreo research worker - simple startup like growth worker."""
    global CHOREO_WORKER_RUNNING, CHOREO_WORKER_HEARTBEAT, CHOREO_WORKER_LAST_ERROR

    # Ensure bookkeeper functions are registered on the shared Choreo instance
    if getattr(settings, "BOOKKEEPER_ENABLED", False):
        try:
            from app.services import bookkeeper_worker  # noqa: F401
        except Exception as e:
            logger.warning(f"Failed to import bookkeeper_worker for function registration: {e}")

    logger.info(f"Starting Choreo research worker, connecting to {CHOREO_SERVER_URL}")

    # Mark worker as running and set heartbeat for UI diagnostics
    CHOREO_WORKER_RUNNING = True
    CHOREO_WORKER_HEARTBEAT = datetime.utcnow()
    CHOREO_WORKER_LAST_ERROR = None

    try:
        if getattr(settings, "WORKER_RUNTIME_DURABLE_ENABLED", False):
            runtime = DurableQueueRuntime(
                _ResearchDurableAdapter(),
                heartbeat_interval_s=LEASE_HEARTBEAT_SECONDS,
                cleanup_interval_s=30,
            )
            logger.info("Starting Choreo worker loop via DurableQueueRuntime")
            await runtime.run_with_worker_loop(choreo.start_worker)
        else:
            # Register functions FIRST
            await choreo._register_functions()
            logger.info("Functions registered with Choreo server")

            # Promote legacy pending rows -> queued leased and kick the queue.
            # This is intentionally best-effort; failures here should not prevent startup.
            try:
                await _backfill_pending_tasks()
            except Exception as e:
                logger.warning(f"Startup backfill failed: {e}")

            # Start worker loop (blocks until stopped)
            logger.info("Starting Choreo worker loop...")
            await choreo.start_worker()
    except Exception as e:
        CHOREO_WORKER_LAST_ERROR = str(e)
        raise
    finally:
        CHOREO_WORKER_RUNNING = False


async def start_lease_cleanup_worker() -> None:
    """
    Independent lease cleanup loop that runs as a separate task.

    This survives worker crashes because it runs at module scope, not
    inside start_choreo_worker(). It periodically resets expired leases
    so tasks stuck in LEASED state get another chance to be processed.
    """
    logger.info("Starting independent lease cleanup worker")
    while True:
        await _cleanup_tick_once()
        await asyncio.sleep(30)  # Run every 30 seconds


async def emit_research_event(task_id: str, business_profile_id: str, db=None) -> None:
    """
    Send research event directly to Choreo (no outbox).

    Call this when a low-confidence bank transaction is created/updated.
    """
    await choreo.send(
        "bank_transaction.research_needed",
        {
            "task_id": str(task_id),
            "business_profile_id": str(business_profile_id),
            "triggered_at": datetime.utcnow().isoformat(),
        },
        idempotency_key=f"research:{task_id}",  # Choreo SDK handles deduplication
    )
