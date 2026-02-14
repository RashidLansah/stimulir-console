"""Bookkeeper Worker — Durable workflow for Xero reconciliation.

Follows the same patterns as choreo_worker.py:
- Checkpointed durable steps via Choreo
- Advisory lock for single-flight execution (separate key from research worker)
- Browser automation via bookkeeper-browser-service (headless Chrome via HTTP)
- Durable session traces for observability
- Automatic retries via Choreo

Flow:
1. Task approved with 50%+ confidence → status becomes 'bookkeeping'
2. Choreo event emitted → triggers bookkeep_reconciliation function
3. Worker leases task → executes Xero automation via HTTP API → marks as 'approved' or 'failed'
"""
import asyncio
import logging
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy import select

from app.core.config import settings
from app.core.database import get_async_session
from app.models.task import Task, TaskStatus, TaskType
from app.services import durable_sessions as ds
from app.services.choreo_runtime import choreo
from app.services.worker_runtime import CleanupStats, DomainLease, DurableQueueRuntime, RunOutcome
# Outbox removed - using direct Choreo event sending

logger = logging.getLogger(__name__)

# Configuration from settings
LEASE_DURATION_SECONDS = getattr(settings, "BOOKKEEPER_LEASE_DURATION_SECONDS", 600)
BOOKKEEPER_LEASE_LOCK_KEY = getattr(settings, "BOOKKEEPER_LEASE_LOCK_KEY", 438722)
LEASE_HEARTBEAT_SECONDS = 30

# Worker state tracking (mirrors choreo_worker.py pattern)
BOOKKEEPER_WORKER_RUNNING = False
BOOKKEEPER_WORKER_HEARTBEAT: Optional[datetime] = None
BOOKKEEPER_WORKER_LAST_ERROR: Optional[str] = None
AUTH_WALL_BLOCK_REASONS = {"waf_block", "login_wall", "policy_login_blocked"}

# Cache Xero credentials at module load time to avoid reload issues
_XERO_CREDENTIALS_CACHED = False
_XERO_LOGIN_EMAIL: str = ""
_XERO_LOGIN_PASSWORD: str = ""


def _extract_last_url(history: List[Dict[str, Any]], output: Any) -> Optional[str]:
    """Best-effort URL anchor for resume determinism."""
    # Prefer output.final_url (added by browser-service).
    if isinstance(output, dict):
        final_url = output.get("final_url")
        if isinstance(final_url, str) and final_url.strip():
            return final_url.strip()

    # Fall back to last non-empty history.url.
    for step in reversed(history or []):
        if not isinstance(step, dict):
            continue
        url = step.get("url")
        if isinstance(url, str) and url.strip():
            return url.strip()
    return None


def _infer_resume_milestone(history: List[Dict[str, Any]]) -> str:
    """Coarse milestone mapping from history descriptions for resume cursor."""
    text = " ".join(
        str(step.get("description", "") or "")
        for step in (history or [])
        if isinstance(step, dict)
    ).lower()
    if "view all reconciled" in text or "reconciled transactions" in text:
        return "verify_reconciled_list"
    if "clicked a \"ok\"" in text or "clicked ok" in text:
        return "clicked_ok"
    if "typed \"database subscription" in text or "description" in text:
        return "filled_description"
    if "selected '463" in text or "it software" in text or "account dropdown" in text:
        return "selected_account"
    if "typed \"supabase\"" in text:
        return "entered_vendor"
    if "found the supabase transaction" in text or "statement line" in text:
        return "found_statement_line"
    if "bank rec page" in text or "reconcile" in text:
        return "opened_bank_rec"
    if "dashboard" in text:
        return "on_dashboard"
    return "unknown"


async def _store_bookkeeper_resume_cursor(
    task_id: str,
    *,
    task_data: Dict[str, Any],
    history: List[Dict[str, Any]],
    output: Any,
) -> None:
    """Persist a minimal resume cursor into extracted_data for deterministic continuation."""
    from sqlalchemy import select

    extracted = task_data.get("extracted_data") if isinstance(task_data, dict) else {}
    if not isinstance(extracted, dict):
        extracted = {}

    resume = {
        "last_url": _extract_last_url(history or [], output),
        "milestone": _infer_resume_milestone(history or []),
        "last_step_number": (history[-1].get("step_number") if history and isinstance(history[-1], dict) else None),
        "updated_at": datetime.utcnow().isoformat(),
        # Include stable identifiers for resume verification.
        "vendor": extracted.get("vendor_name") or extracted.get("contact_name") or extracted.get("description"),
        "amount": extracted.get("amount"),
        "currency": extracted.get("currency", "GBP"),
        "transaction_date": extracted.get("transaction_date") or extracted.get("date"),
    }

    async with get_async_session() as db:
        res = await db.execute(select(Task).where(Task.id == UUID(task_id)))
        task = res.scalar_one_or_none()
        if not task:
            return
        existing = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
        existing["bookkeeper_resume"] = resume
        task.extracted_data = existing
        await db.commit()

def _ensure_xero_credentials():
    """Ensure Xero credentials are cached. Handles pydantic-settings reload edge cases."""
    global _XERO_CREDENTIALS_CACHED, _XERO_LOGIN_EMAIL, _XERO_LOGIN_PASSWORD
    if not _XERO_CREDENTIALS_CACHED:
        try:
            _XERO_LOGIN_EMAIL = getattr(settings, "XERO_LOGIN_EMAIL", "") or ""
            _XERO_LOGIN_PASSWORD = getattr(settings, "XERO_LOGIN_PASSWORD", "") or ""
            _XERO_CREDENTIALS_CACHED = True
            logger.debug("Xero credentials cached successfully")
        except Exception as e:
            logger.error(f"Failed to cache Xero credentials: {e}")

# Shared Choreo client is initialized in choreo_runtime.py


def _sanitize_cookies(cookies: list) -> list:
    """Sanitize cookies to be compatible with Playwright's storageState format.
    
    Playwright expects:
    - sameSite: "Strict" | "Lax" | "None" (capitalized, or omitted)
    - All required fields present
    """
    sanitized = []
    for cookie in cookies:
        if not isinstance(cookie, dict):
            continue
            
        # Fix sameSite value
        same_site = cookie.get("sameSite", "").lower()
        if same_site in ("strict", "lax", "none"):
            cookie["sameSite"] = same_site.capitalize()
        elif not same_site or same_site not in ("Strict", "Lax", "None"):
            # Remove invalid sameSite field
            cookie.pop("sameSite", None)
        
        # Ensure required fields exist
        if "name" in cookie and "value" in cookie and "domain" in cookie:
            sanitized.append(cookie)
    
    return sanitized


def _classify_blocked_reason(text: str) -> str:
    lowered = (text or "").lower()
    if "timeout" in lowered or "timed out" in lowered:
        return "timeout"
    if "credentials not configured" in lowered or "missing_credentials" in lowered:
        return "missing_credentials"
    if (
        "access denied" in lowered
        or "edgesuite" in lowered
        or "akamai" in lowered
        or "captcha" in lowered
        or "challenge" in lowered
        or "bot detection" in lowered
    ):
        return "waf_block"
    if "policy_login_blocked" in lowered:
        return "policy_login_blocked"
    if (
        "login.xero.com" in lowered
        or "requires authentication" in lowered
        or "task blocked" in lowered
        or "stuck at login page" in lowered
    ):
        return "login_wall"
    if "invalid model output format" in lowered or "actionmodelunion" in lowered:
        return "model_action_schema_error"
    return "unknown"


def _compute_context_quality(
    cookies: list[dict[str, Any]],
    *,
    context_age_seconds: Optional[float],
    required_domains: list[str],
) -> tuple[int, str]:
    """Compute a coarse 0-100 quality score for session context."""
    if not cookies:
        return 0, "no_cookies"

    min_cookie_count = int(getattr(settings, "BOOKKEEPER_CONTEXT_MIN_COOKIE_COUNT", 40))
    max_age_seconds = int(getattr(settings, "BOOKKEEPER_CONTEXT_MAX_AGE_SECONDS", 1800))

    domains_present = {str(cookie.get("domain", "")).lower() for cookie in cookies if isinstance(cookie, dict)}
    domain_hits = 0
    for required in required_domains:
        required_norm = required.lower().lstrip(".")
        if any(required_norm in domain for domain in domains_present):
            domain_hits += 1

    cookie_score = min(60, int((len(cookies) / max(min_cookie_count, 1)) * 60))
    domain_score = int((domain_hits / max(len(required_domains), 1)) * 30)
    freshness_score = 10
    freshness_reason = "fresh"
    if context_age_seconds is None:
        freshness_score = 5
        freshness_reason = "age_unknown"
    elif context_age_seconds > max_age_seconds:
        freshness_score = 0
        freshness_reason = "stale"

    score = max(0, min(100, cookie_score + domain_score + freshness_score))
    reason = "ok" if score >= 70 and freshness_reason == "fresh" else freshness_reason
    if domain_hits == 0:
        reason = "missing_domains"
    elif len(cookies) < min_cookie_count:
        reason = "low_cookie_count"
    return score, reason


def _get_auth_mode() -> str:
    mode = str(getattr(settings, "BOOKKEEPER_AUTH_MODE", "session_only") or "session_only").strip().lower()
    if mode not in {"session_only", "controlled_login"}:
        return "session_only"
    return mode


def _get_required_auth_domains() -> list[str]:
    raw = str(
        getattr(
            settings,
            "BOOKKEEPER_AUTH_REQUIRED_DOMAINS",
            ".xero.com,login.xero.com,go.xero.com",
        )
        or ".xero.com,login.xero.com,go.xero.com"
    )
    domains = [item.strip() for item in raw.split(",") if item.strip()]
    return domains or [".xero.com", "login.xero.com", "go.xero.com"]


def _compute_auth_profile_state(
    *,
    probe_authenticated: bool,
    probe_blocked_reason: Optional[str],
    probe_error: Optional[str],
) -> str:
    if probe_authenticated:
        return "healthy"
    if probe_blocked_reason in {"waf_block", "policy_login_blocked"}:
        return "blocked"
    if probe_error:
        return "unknown"
    return "stale"


def _resolve_reauth_requested_at(existing_data: Dict[str, Any]) -> str:
    """Preserve existing reauth timestamp during cooldown to avoid churn."""
    cooldown_seconds = int(getattr(settings, "BOOKKEEPER_REAUTH_COOLDOWN_SECONDS", 600))
    existing_value = existing_data.get("reauth_requested_at")
    if isinstance(existing_value, str):
        try:
            existing_dt = datetime.fromisoformat(existing_value)
            if (datetime.utcnow() - existing_dt).total_seconds() < cooldown_seconds:
                return existing_value
        except ValueError:
            pass
    return datetime.utcnow().isoformat()


def decide_xero_login_policy(
    *,
    auth_mode: str,
    probe_authenticated: bool,
    probe_blocked_reason: Optional[str],
    login_attempted: bool,
    probe_error: Optional[str] = None,
) -> tuple[str, bool, bool, Optional[str]]:
    """Return (auth_state, allow_login, requires_handoff, blocked_reason).

    Policy:
    - If probe indicates WAF/challenge -> immediate handoff (compliance-safe)
    - If probe indicates authenticated -> disallow any login navigation
    - If probe indicates unauthenticated -> allow exactly one controlled login attempt
    - If that one attempt has already been consumed -> handoff
    """
    if probe_blocked_reason in {"waf_block"}:
        return "unauthenticated", False, True, "waf_block"
    if probe_authenticated:
        return "authenticated", False, False, None
    # Probe infrastructure/runtime errors are unknown-state, not auth-wall.
    # Keep session-only safety (no login automation) but avoid false takeover.
    if probe_error and not probe_blocked_reason:
        return "unknown", False, False, None
    if auth_mode == "session_only":
        # In session-only mode we never automate login.
        # For unknown/ambiguous probe states, let one automation attempt run and let
        # runtime output drive explicit handoff, avoiding false positives that loop.
        if probe_blocked_reason == "waf_block":
            return "unauthenticated", False, True, "waf_block"
        if probe_blocked_reason == "policy_login_blocked":
            return "unauthenticated", False, True, "policy_login_blocked"
        if probe_blocked_reason:
            return "unauthenticated", False, True, probe_blocked_reason
        return "unauthenticated", False, False, None
    if login_attempted:
        return "unauthenticated", False, True, "login_wall"
    return "unauthenticated", True, False, None


@choreo.function(
    "bookkeep-reconciliation",
    trigger="reconciliation.bookkeeping_needed",
    retries=3,
    timeout=600,  # 10 minutes
    # Single-flight for bookkeeping to avoid conflicting Xero actions.
    concurrency=1,
)
async def bookkeep_reconciliation(ctx, step):
    """
    Durable function for Xero bookkeeping tasks.
    
    Each step is checkpointed — if worker crashes, resumes from last successful step.
    
    Steps:
    1. Load and lease task from database
    2. Navigate to Xero and verify login
    3. Perform bank reconciliation match
    4. Verify the reconciliation was successful
    5. Capture browser recording
    6. Mark task as APPROVED (success) or FAILED (max attempts exceeded)
    """
    task_id = ctx.data.get("task_id")
    business_profile_id = ctx.data.get("business_profile_id")
    
    logger.info(f"Starting bookkeeper processing for task {task_id}")
    
    heartbeat_task: Optional[asyncio.Task] = None
    try:
        # Step 1: Load and lease task (atomically with advisory lock)
        task_data = await step.run(
            "load-task",
            lambda: _load_bookkeeper_task(task_id),
            timeout=float(getattr(settings, "BOOKKEEPER_VERIFY_TIMEOUT_SECONDS", 20) or 20),
        )
        if not task_data:
            logger.info(f"Task {task_id} not loadable — skipping")
            return {"outcome": "skipped", "reason": "task_not_loadable"}

        # Start lease heartbeat while task is executing
        heartbeat_task = _start_task_lease_heartbeat(task_id, "bookkeeper-worker")
        
        # Emit trace: task leased
        await _emit_trace(task_id, ds.DurableSessionEventTypes.TASK_LEASED, {
            "worker_id": "bookkeeper-worker",
            "task_type": "bookkeeping",
        })
        
        # Step 2: Xero Login via browser-use AI agent
        await _emit_trace(task_id, ds.DurableSessionEventTypes.STEP_STARTED, {
            "step_name": "bank-reconciliation",
        })
        reconciliation_result = await step.run(
            "bank-reconciliation",
            lambda: _execute_browser_step(task_data, "bank_reconciliation"),
            timeout=float(getattr(settings, "BOOKKEEPER_BROWSER_EXEC_TIMEOUT_SECONDS", 600) or 600),
        )
        
        # Store execution history in extracted_data for frontend timeline
        if reconciliation_result.get("history"):
            await _store_execution_timeline(task_id, reconciliation_result["history"])
            # Also store a resume cursor so follow-up runs can start from an anchored URL/milestone.
            await _store_bookkeeper_resume_cursor(
                task_id,
                task_data=task_data,
                history=reconciliation_result.get("history") or [],
                output=reconciliation_result.get("output"),
            )
        
        await _emit_trace(task_id, ds.DurableSessionEventTypes.STEP_COMPLETED, {
            "step_name": "bank-reconciliation",
            "matched": reconciliation_result.get("reconciled", reconciliation_result.get("matched", False)),
        })

        blocked_reason = str(reconciliation_result.get("blocked_reason") or "")
        if blocked_reason in AUTH_WALL_BLOCK_REASONS:
            # Persist resume cursor even on auth-wall exits (useful after takeover).
            await _store_bookkeeper_resume_cursor(
                task_id,
                task_data=task_data,
                history=reconciliation_result.get("history") or [],
                output=reconciliation_result.get("output"),
            )
            await _emit_trace(task_id, ds.DurableSessionEventTypes.TAKEOVER_REQUIRED, {
                "reason": blocked_reason,
                "auth_state": reconciliation_result.get("auth_state", "unauthenticated"),
                "probe_final_url": reconciliation_result.get("auth_probe_final_url"),
            })
            await _emit_trace(task_id, ds.DurableSessionEventTypes.CONTEXT_REQUESTED, {
                "reason": blocked_reason,
                "reauth_handoff_required": True,
            })
            await _mark_task_needs_context_takeover(
                task_id,
                blocked_reason=blocked_reason,
                error=str(reconciliation_result.get("error") or "Authentication wall detected"),
            )
            return {
                "task_id": task_id,
                "outcome": "needs_context",
                "blocked_reason": blocked_reason,
                "steps_completed": step.get_completed_steps(),
            }

        if reconciliation_result.get("error"):
            raise RuntimeError(f"Bank reconciliation failed: {reconciliation_result['error']}")
        
        # Step 4: Verify reconciliation entry (primary JSON contract gate)
        verification = await step.run(
            "verify-reconciliation",
            lambda: _verify_reconciliation(task_data, reconciliation_result),
            timeout=float(getattr(settings, "BOOKKEEPER_VERIFY_TIMEOUT_SECONDS", 20) or 20),
        )

        completion_gate = "none"
        completion_gate_reason = None

        if verification.get("verified"):
            completion_gate = "json"
            completion_gate_reason = "json_contract_verified"
            await _emit_trace(
                task_id,
                ds.DurableSessionEventTypes.RECONCILIATION_GATE_PASSED,
                {
                    "gate": "json",
                    "amount_ok": True,
                    "vendor_ok": bool(reconciliation_result.get("vendor_entered") or reconciliation_result.get("account_code_entered")),
                    "final_url": (reconciliation_result.get("evidence") or {}).get("final_url") if isinstance(reconciliation_result.get("evidence"), dict) else None,
                },
            )
        else:
            # Step 4b: Evidence-based approval fallback (deterministic, no LLM)
            evidence_verification = await step.run(
                "verify-reconciliation-evidence",
                lambda: _verify_reconciliation_evidence(task_data, reconciliation_result),
                timeout=float(getattr(settings, "BOOKKEEPER_VERIFY_TIMEOUT_SECONDS", 20) or 20),
            )
            if evidence_verification.get("verified"):
                completion_gate = "evidence"
                completion_gate_reason = evidence_verification.get("reason") or "evidence_verified"
                # Stamp canonical fields so _complete_task and downstream audit behave consistently.
                reconciliation_result.setdefault("reconciled", True)
                reconciliation_result.setdefault("success", True)
                reconciliation_result["method"] = "inferred_success_missing_output"
                await _emit_trace(
                    task_id,
                    ds.DurableSessionEventTypes.RECONCILIATION_GATE_PASSED,
                    {
                        "gate": "evidence",
                        "amount_ok": bool(evidence_verification.get("amount_ok", True)),
                        "vendor_ok": bool(evidence_verification.get("vendor_ok", True)),
                        "final_url": evidence_verification.get("final_url"),
                    },
                )
            else:
                await _emit_trace(
                    task_id,
                    ds.DurableSessionEventTypes.RECONCILIATION_GATE_FAILED,
                    {
                        "reason": evidence_verification.get("reason") or "missing_json",
                        "amount_ok": bool(evidence_verification.get("amount_ok", False)),
                        "vendor_ok": bool(evidence_verification.get("vendor_ok", False)),
                        "final_url": evidence_verification.get("final_url"),
                    },
                )

        # Step 5: Capture recording
        recording_data = await step.run(
            "capture-recording",
            lambda: _capture_recording(reconciliation_result),
            timeout=float(getattr(settings, "BOOKKEEPER_VERIFY_TIMEOUT_SECONDS", 20) or 20),
        )

        # Step 6: Complete or fail task
        if completion_gate in {"json", "evidence"}:
            reconciliation_result["completion_gate"] = completion_gate
            reconciliation_result["completion_gate_reason"] = completion_gate_reason
            await step.run(
                "finish-bookkeeping",
                lambda: _complete_task(task_id, reconciliation_result, recording_data),
                timeout=float(getattr(settings, "BOOKKEEPER_VERIFY_TIMEOUT_SECONDS", 20) or 20),
            )
            await _emit_trace(task_id, ds.DurableSessionEventTypes.GRADUATION_COMPLETED, {
                "outcome": "approved",
                "task_id": task_id,
                "completion_gate": completion_gate,
            })
            logger.info(f"Task {task_id} completed successfully — marked as APPROVED")
            return {
                "task_id": task_id,
                "outcome": "approved",
                "steps_completed": step.get_completed_steps(),
            }
        else:
            # Verification failed — will trigger Choreo retry
            raise RuntimeError(
                f"Reconciliation verification failed: {verification.get('error', 'Unknown error')}"
            )
    
    except Exception as e:
        logger.error(f"Bookkeeper processing failed for task {task_id}: {e}")
        error_text = str(e)
        blocked_reason = _classify_blocked_reason(error_text)
        
        # Track repeated failures and escalate after 3 attempts
        attempt_count = task_data.get("attempt_count", 1)
        if attempt_count >= 3:
            await _emit_trace(task_id, ds.DurableSessionEventTypes.GRADUATION_FAILED, {
                "outcome": "escalated",
                "reason": "repeated_agent_completion_failure",
                "attempt_count": attempt_count,
                "suggested_action": "manual_review_required",
                "error": error_text[:500],
                "blocked_reason": blocked_reason,
            })
            logger.error(f"Task {task_id}: Failed {attempt_count} times - escalating to manual review")
        
        await _emit_trace(task_id, ds.DurableSessionEventTypes.STEP_FAILED, {
            "error": error_text[:500],
            "blocked_reason": blocked_reason,
            "attempt_count": attempt_count,
            "retryable": attempt_count < 3,
        })
        await _fail_task(task_id, error_text)
        raise
    finally:
        if heartbeat_task:
            heartbeat_task.cancel()
            try:
                await heartbeat_task
            except asyncio.CancelledError:
                pass


# =============================================================================
# Helper functions (called within durable steps)
# =============================================================================

async def _load_bookkeeper_task(task_id: str) -> Optional[Dict[str, Any]]:
    """Atomically lease a bookkeeping task with parallel execution support.

    Uses SELECT FOR UPDATE SKIP LOCKED for atomic row-level locking, allowing
    multiple tasks to be leased concurrently (up to concurrency limit).
    Choreo handles distributed coordination via run leasing.
    """
    from sqlalchemy import select, and_, update, or_

    async with get_async_session() as db:
        now = datetime.utcnow()

        try:
            # Health/diagnostics: bookkeeping tasks are executed on the shared choreo worker.
            # Update the shared heartbeat here so the UI doesn't show the worker as "Stopped"
            # when only bookkeeper tasks are running (research heartbeat updates happen in
            # choreo_worker._load_task).
            try:
                from app.services import choreo_worker as _choreo_worker
                _choreo_worker.CHOREO_WORKER_HEARTBEAT = now
            except Exception:
                pass

            # Cleanup expired leases (return to bookkeeping status)
            await db.execute(
                update(Task)
                .where(
                    and_(
                        Task.task_type == TaskType.BOOKKEEPING.value,
                        Task.status == TaskStatus.LEASED.value,
                        # Only reset active leases. Queued-for-agent semantics use:
                        #   status='leased' AND lease_id IS NULL
                        # and must not be touched by cleanup.
                        Task.lease_id.is_not(None),
                        or_(
                            Task.lease_expires_at.is_(None),
                            Task.lease_expires_at < now,
                        ),
                    )
                )
                .values(
                    status=TaskStatus.BOOKKEEPING.value,
                    lease_id=None,
                    leased_by=None,
                    leased_at=None,
                    lease_expires_at=None,
                )
            )
            # Cleanup orphaned leases (leased_by cleared but status still LEASED)
            await db.execute(
                update(Task)
                .where(
                    and_(
                        Task.task_type == TaskType.BOOKKEEPING.value,
                        Task.status == TaskStatus.LEASED.value,
                        Task.lease_id.is_not(None),
                        Task.leased_by.is_(None),
                    )
                )
                .values(
                    status=TaskStatus.BOOKKEEPING.value,
                    lease_id=None,
                    leased_at=None,
                    lease_expires_at=None,
                )
            )
            await db.commit()

            # Lease the task atomically
            result = await db.execute(
                select(Task)
                .where(
                    and_(
                        Task.id == UUID(task_id),
                        Task.task_type == TaskType.BOOKKEEPING.value,
                        or_(
                            Task.status == TaskStatus.BOOKKEEPING.value,
                            Task.status == TaskStatus.LEASED.value,
                        ),
                        Task.attempt_count < Task.max_attempts,
                        Task.deleted_at.is_(None),
                    )
                )
                .with_for_update(skip_locked=True)
            )
            task = result.scalar_one_or_none()
            if not task:
                logger.debug(f"Task {task_id} not found or not eligible for leasing")
                return None
            
            # Create new lease
            new_lease_id = uuid.uuid4()
            lease_expires = now + timedelta(seconds=LEASE_DURATION_SECONDS)
            
            task.status = TaskStatus.LEASED.value
            task.lease_id = new_lease_id
            task.leased_by = "bookkeeper-worker"
            task.leased_at = now
            task.lease_expires_at = lease_expires
            task.attempt_count += 1
            task.last_attempt_at = now
            await db.commit()
            
            logger.info(f"Task {task_id} leased by bookkeeper-worker (attempt {task.attempt_count})")

            return {
                "id": str(task.id),
                "business_profile_id": str(task.business_profile_id),
                "extracted_data": task.extracted_data or {},
                "attempt_count": task.attempt_count,
            }
        except Exception as e:
            logger.error(f"Error in _load_bookkeeper_task for {task_id}: {e}")
            await db.rollback()
            return None


def _start_task_lease_heartbeat(task_id: str, leased_by: str) -> asyncio.Task:
    """Extend lease_expires_at while bookkeeper task is executing."""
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
                    if result.rowcount == 0:
                        return
        except asyncio.CancelledError:
            return

    return asyncio.create_task(_heartbeat())


async def _get_browser_context(task_data: Dict[str, Any]) -> Dict[str, Any]:
    """Get browser auth context (cookies) for Xero access.

    Two-tier approach (mirrors choreo_worker.py):
    1. Fast path: StoredBrowserContext if available and fresh
    2. Slow path: BrowserContextRequest polling for extension to provide cookies
    """
    from app.models.browser_context import (
        BrowserContextRequest,
        BrowserContextRequestStatus,
        StoredBrowserContext,
    )
    from sqlalchemy import select

    task_id = task_data.get("id")
    business_profile_id = task_data.get("business_profile_id")

    if not business_profile_id:
        logger.warning(f"Task {task_id} has no business_profile_id — skipping context")
        return {"cookies": [], "local_storage": [], "extension_context": {}}

    bp_id = UUID(business_profile_id)
    XERO_DOMAINS = [".xero.com"]

    # Fresh-context policy:
    # - When enabled, always request fresh context from extension first.
    # - Keep a short-lived stored-cookie fallback to avoid total hard-fail on timeout.
    REQUIRE_FRESH_CONTEXT = bool(getattr(settings, "BOOKKEEPER_REQUIRE_FRESH_CONTEXT", True))
    CONTEXT_WAIT_TIMEOUT_SECONDS = int(getattr(settings, "BOOKKEEPER_CONTEXT_WAIT_TIMEOUT_SECONDS", 60))
    COOKIE_MAX_AGE_SECONDS = 3600        # 1 hour — ideal freshness
    COOKIE_GRACE_PERIOD_SECONDS = 14400  # 4 hours — stale but still potentially usable as fallback
    fallback_context: Optional[Dict[str, Any]] = None

    # === Fast path: StoredBrowserContext (or fallback capture) ===
    async with get_async_session() as db:
        result = await db.execute(
            select(StoredBrowserContext).where(
                StoredBrowserContext.business_profile_id == bp_id
            )
        )
        stored = result.scalar_one_or_none()

        if stored and stored.cookies:
            age_seconds = (datetime.utcnow() - (stored.updated_at or stored.created_at)).total_seconds()
            fallback_context = {
                "cookies": stored.cookies or [],
                "local_storage": [],
                "extension_context": {},
                "stored_context_id": str(stored.id),
                "stale": age_seconds > COOKIE_MAX_AGE_SECONDS,
                "context_age_seconds": age_seconds,
            }

            # Session-first behavior:
            # - Always try stored cookies first (then probe deterministically).
            # - Fresh-context policy is enforced by probing go.xero.com and escalating to takeover,
            #   not by waiting on extension polling.
            if age_seconds <= COOKIE_MAX_AGE_SECONDS and not stored.refresh_requested:
                logger.info(
                    f"Task {task_id}: using stored browser context ({len(stored.cookies)} cookies, {age_seconds:.0f}s old)"
                )
                return {
                    "cookies": stored.cookies or [],
                    "local_storage": [],
                    "extension_context": {},
                    "stored_context_id": str(stored.id),
                    "context_age_seconds": age_seconds,
                }

            if age_seconds <= COOKIE_GRACE_PERIOD_SECONDS:
                logger.warning(
                    f"Task {task_id}: using stale cookies ({age_seconds:.0f}s old) — may still work; will probe auth"
                )
                if REQUIRE_FRESH_CONTEXT and not stored.refresh_requested:
                    stored.refresh_requested = True
                    stored.refresh_requested_at = datetime.utcnow()
                    stored.refresh_reason = f"stale_cookies: {age_seconds:.0f}s old"
                    await db.commit()
                return {
                    "cookies": stored.cookies or [],
                    "local_storage": [],
                    "extension_context": {},
                    "stored_context_id": str(stored.id),
                    "stale": True,
                    "context_age_seconds": age_seconds,
                }

            # Ancient cookies: still return them for a probe attempt, but mark refresh needed.
            logger.warning(
                f"Task {task_id}: cookies too old ({age_seconds:.0f}s) — will probe auth and likely require takeover"
            )
            if REQUIRE_FRESH_CONTEXT and not stored.refresh_requested:
                stored.refresh_requested = True
                stored.refresh_requested_at = datetime.utcnow()
                stored.refresh_reason = f"ancient_cookies: {age_seconds:.0f}s old"
                await db.commit()
            return {
                "cookies": stored.cookies or [],
                "local_storage": [],
                "extension_context": {},
                "stored_context_id": str(stored.id),
                "stale": True,
                "context_age_seconds": age_seconds,
            }

    if REQUIRE_FRESH_CONTEXT and not fallback_context:
        logger.warning(
            f"Task {task_id}: fresh-context policy enabled but no stored context exists — waiting for extension provision"
        )

    # === Slow path: BrowserContextRequest (encrypted flow) ===
    # Create request and wait up to configured timeout.
    # This path is now preferred when REQUIRE_FRESH_CONTEXT=True.
    #
    # NOTE: Keep request status as PENDING so extension auto-provide flow can fulfill it.
    # NEEDS_REAUTH status is still used by explicit reauth endpoint when auth-wall is detected.

    async with get_async_session() as db:
        from app.services.crypto import ContextCrypto

        now = datetime.utcnow()
        expires_at = now + timedelta(seconds=CONTEXT_WAIT_TIMEOUT_SECONDS)

        crypto = ContextCrypto()
        logger.info(f"Task {task_id}: created BrowserContextRequest (domains={XERO_DOMAINS})")

        context_request = BrowserContextRequest(
            task_id=UUID(task_id),
            business_profile_id=bp_id,
            domains=XERO_DOMAINS,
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
            if fallback_context and fallback_context.get("cookies"):
                if REQUIRE_FRESH_CONTEXT:
                    logger.warning(
                        "Task %s: fresh-context policy active; refusing stale-cookie fallback after %s",
                        task_id,
                        reason,
                    )
                else:
                    logger.warning(
                        "Task %s: falling back to stored cookies after fresh-context request %s",
                        task_id,
                        reason,
                    )
                    return {
                        **fallback_context,
                        "context_status": f"fallback_after_{reason}",
                    }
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
            except Exception as e:
                logger.error(f"Task {task_id}: failed to decrypt context: {e}")
                import json
                for key in ["cookies", "localStorage"]:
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

        return {
            "cookies": cookies,
            "local_storage": local_storage,
            "extension_context": {
                "openTabs": context_metadata.get("openTabs", []),
                "recentHistory": context_metadata.get("recentHistory", []),
            },
            "context_request_id": str(request_id),
            "context_age_seconds": 0.0,
        }


async def _execute_browser_step(task_data: Dict[str, Any], step_name: str) -> Dict[str, Any]:
    """Execute browser automation step using bookkeeper_browser_agent.

    Args:
        task_data: Task data including id, business_profile_id, extracted_data
        step_name: The step to execute (e.g., "xero_login", "bank_reconciliation")

    Returns:
        Result dict from browser automation
    """
    from app.services.bookkeeper_browser_agent import bookkeeper_browser_agent
    from app.services.bookkeeper_prompts import get_bookkeeper_prompt_async

    task_id = task_data.get("id")

    base_extracted_data = task_data.get("extracted_data") or {}

    def _extract_existing_flag(name: str) -> bool:
        extracted = base_extracted_data
        if not isinstance(extracted, dict):
            return False
        return bool(extracted.get(name))

    def _now_iso() -> str:
        return datetime.utcnow().isoformat()


    try:
        _ensure_xero_credentials()
        auth_mode = _get_auth_mode()
        required_domains = _get_required_auth_domains()
        reauth_requested_at = _resolve_reauth_requested_at(base_extracted_data if isinstance(base_extracted_data, dict) else {})

        # Get stored browser context (cookies) for Xero - this bypasses bot detection
        browser_ctx = await _get_browser_context(task_data)
        storage_state = {}
        has_stored_cookies = False
        auth_state = "unknown"
        allow_login = True
        context_quality_score = 0
        context_quality_reason = "unknown"
        context_age_seconds: Optional[float] = None
        probe_authenticated: Optional[bool] = None
        probe_final_url: Optional[str] = None
        probe_message: Optional[str] = None
        probe_blocked_reason: Optional[str] = None
        auth_profile_state = "unknown"

        xero_login_attempted = _extract_existing_flag("xero_login_attempted")
        xero_login_attempted_set_this_run = False
        cookies = browser_ctx.get("cookies", []) if isinstance(browser_ctx, dict) else []
        if isinstance(cookies, list) and cookies:
            # Fix cookie format: add url field for proper Playwright injection
            for cookie in cookies:
                if "url" not in cookie and "domain" in cookie:
                    domain = cookie.get("domain", "")
                    # Clean domain (remove leading dot)
                    if domain.startswith("."):
                        domain = domain[1:]
                    cookie["url"] = f"https://{domain}/"
            has_stored_cookies = True
            context_age_seconds = browser_ctx.get("context_age_seconds")
            context_quality_score, context_quality_reason = _compute_context_quality(
                cookies,
                context_age_seconds=context_age_seconds,
                required_domains=required_domains,
            )
            logger.info(
                "Task %s: using %s stored cookies for Xero (auth_mode=%s)",
                task_id,
                len(cookies),
                auth_mode,
            )
        else:
            logger.warning("Task %s: no stored Xero cookies found (auth_mode=%s)", task_id, auth_mode)

        storage_state = {
            "cookies": cookies if isinstance(cookies, list) else [],
            "origins": [],
        }

        # Deterministic auth probe (LLM-free), always run (session-first policy).
        probe_timeout_s = float(getattr(settings, "BOOKKEEPER_AUTH_PROBE_TIMEOUT_SECONDS", 20) or 20)
        probe = await asyncio.wait_for(
            bookkeeper_browser_agent.probe_auth(task_id=task_id, storage_state=storage_state),
            timeout=probe_timeout_s,
        )
        probe_authenticated = bool(probe.get("authenticated"))
        probe_final_url = probe.get("final_url")
        probe_blocked_reason = probe.get("blocked_reason")
        probe_message = probe.get("message") or probe.get("error")
        auth_profile_state = _compute_auth_profile_state(
            probe_authenticated=probe_authenticated,
            probe_blocked_reason=probe_blocked_reason,
            probe_error=probe_message if not probe_authenticated else None,
        )

        auth_state, allow_login, requires_handoff, terminal_blocked_reason = decide_xero_login_policy(
            auth_mode=auth_mode,
            probe_authenticated=probe_authenticated,
            probe_blocked_reason=probe_blocked_reason,
            login_attempted=xero_login_attempted,
            probe_error=probe_message if not probe_authenticated else None,
        )

        if probe_authenticated:
            await _emit_trace(
                task_id,
                ds.DurableSessionEventTypes.AUTH_PREFLIGHT_OK,
                {
                    "auth_state": auth_state,
                    "auth_mode": auth_mode,
                    "probe_final_url": probe_final_url,
                    "context_quality_score": context_quality_score,
                    "auth_profile_state": auth_profile_state,
                },
            )
        elif probe_blocked_reason:
            await _emit_trace(
                task_id,
                ds.DurableSessionEventTypes.AUTH_PROBE_UNAUTHENTICATED,
                {
                    "auth_state": auth_state,
                    "auth_mode": auth_mode,
                    "blocked_reason": probe_blocked_reason,
                    "probe_final_url": probe_final_url,
                    "auth_profile_state": auth_profile_state,
                },
            )
        else:
            await _emit_trace(
                task_id,
                ds.DurableSessionEventTypes.AUTH_PREFLIGHT_FAILED,
                {
                    "auth_state": auth_state,
                    "auth_mode": auth_mode,
                    "probe_message": probe_message,
                    "probe_final_url": probe_final_url,
                    "auth_profile_state": auth_profile_state,
                },
            )

        if requires_handoff:
            logger.warning(
                "bookkeeper_auth_handoff task_id=%s auth_state=%s blocked_reason=%s probe_final_url=%s retry_owner=choreo",
                task_id,
                auth_state,
                terminal_blocked_reason or probe_blocked_reason or "login_wall",
                probe_final_url,
            )
            await _emit_trace(
                task_id,
                ds.DurableSessionEventTypes.TAKEOVER_REQUIRED,
                {
                    "auth_state": auth_state,
                    "auth_mode": auth_mode,
                    "blocked_reason": terminal_blocked_reason or probe_blocked_reason or "login_wall",
                    "probe_final_url": probe_final_url,
                },
            )
            return {
                "error": probe_message or "Xero authentication required. Manual takeover is required.",
                "matched": False,
                "history": [],
                "blocked_reason": terminal_blocked_reason or probe_blocked_reason or "login_wall",
                "auth_state": auth_state,
                "context_quality_score": context_quality_score,
                "context_freshness_seconds": int(context_age_seconds) if context_age_seconds is not None else None,
                "reauth_handoff_required": True,
                "auth_policy": auth_mode,
                "auth_probe_final_url": probe_final_url,
                "auth_probe_at": reauth_requested_at,
                "auth_profile_state": auth_profile_state,
                "reauth_requested_at": reauth_requested_at,
            }

        if auth_mode != "session_only" and allow_login and (not _XERO_LOGIN_EMAIL or not _XERO_LOGIN_PASSWORD):
            return {
                "error": "Xero credentials are required for controlled login mode.",
                "matched": False,
                "history": [],
                "blocked_reason": "missing_credentials",
                "auth_state": auth_state,
                "context_quality_score": context_quality_score,
                "context_freshness_seconds": int(context_age_seconds) if context_age_seconds is not None else None,
                "reauth_handoff_required": True,
                "auth_policy": auth_mode,
                "auth_probe_final_url": probe_final_url,
                "auth_probe_at": reauth_requested_at,
                "auth_profile_state": auth_profile_state,
                "reauth_requested_at": reauth_requested_at,
            }

        # Add has_stored_cookies to task_data for prompt template
        task_data = dict(task_data)  # Make a copy
        if "extracted_data" not in task_data:
            task_data["extracted_data"] = {}
        task_data["extracted_data"]["has_stored_cookies"] = "true" if has_stored_cookies else ""
        task_data["extracted_data"]["auth_state"] = auth_state
        task_data["extracted_data"]["allow_login"] = "true" if allow_login else "false"
        task_data["extracted_data"]["auth_policy"] = auth_mode
        task_data["extracted_data"]["auth_profile_state"] = auth_profile_state
        task_data["extracted_data"]["context_quality_score"] = context_quality_score
        task_data["extracted_data"]["context_quality_reason"] = context_quality_reason
        if context_age_seconds is not None:
            task_data["extracted_data"]["context_freshness_seconds"] = int(context_age_seconds)
        if browser_ctx and browser_ctx.get("context_request_id"):
            task_data["extracted_data"]["browser_context_request_id"] = str(browser_ctx.get("context_request_id"))

        if has_stored_cookies:
            task_data["extracted_data"]["auth_state_probe"] = {
                "authenticated": bool(probe_authenticated),
                "final_url": probe_final_url,
                "blocked_reason": probe_blocked_reason,
                "message": probe_message,
                "ts": _now_iso(),
            }
            task_data["extracted_data"]["auth_probe_final_url"] = probe_final_url
            task_data["extracted_data"]["auth_probe_at"] = _now_iso()

        if requires_handoff:
            task_data["extracted_data"]["reauth_requested_at"] = reauth_requested_at

        # Persist auth diagnostics before running the agent.
        if (
            auth_mode != "session_only"
            and has_stored_cookies
            and not probe_authenticated
            and allow_login
            and not xero_login_attempted
        ):
            task_data["extracted_data"]["xero_login_attempted"] = True
            xero_login_attempted_set_this_run = True

        async with get_async_session() as db:
            result = await db.execute(select(Task).where(Task.id == UUID(task_id)))
            task = result.scalar_one_or_none()
            if task:
                existing = task.extracted_data or {}
                if isinstance(existing, dict):
                    merged = dict(existing)
                    merged.update(task_data["extracted_data"])
                    task.extracted_data = merged
                    await db.commit()

        prompt = await get_bookkeeper_prompt_async(step_name, task_data)

        logger.info(f"Task {task_id}: executing step '{step_name}' with bookkeeper_browser_agent")

        extracted_for_expected = task_data.get("extracted_data") if isinstance(task_data.get("extracted_data"), dict) else {}
        expected = {
            "vendor": (
                extracted_for_expected.get("contact_name")
                or extracted_for_expected.get("vendor_name")
                or extracted_for_expected.get("vendor")
                or extracted_for_expected.get("payee")
            ),
            "amount": extracted_for_expected.get("amount"),
            "currency": extracted_for_expected.get("currency"),
        }

        exec_timeout_s = float(getattr(settings, "BOOKKEEPER_BROWSER_EXEC_TIMEOUT_SECONDS", 600) or 600)
        result = await asyncio.wait_for(
            bookkeeper_browser_agent.execute(
                task=prompt,
                credentials={
                    "email": _XERO_LOGIN_EMAIL,
                    "password": _XERO_LOGIN_PASSWORD,
                },
                task_id=task_id,
                storage_state=storage_state,  # Pass stored cookies to bypass bot detection
                auth_state=auth_state,
                allow_login=allow_login,
                expected=expected,
                record_session=True,
            ),
            timeout=exec_timeout_s,
        )

        if result.get("success"):
            # Normalize shape: canonical output fields live at top-level.
            # Never compute/override blocked_reason on a successful browser run.
            task_result = result.get("result") or {}
            if not isinstance(task_result, dict):
                task_result = {"output": task_result}

            raw_output = result.get("output")
            if isinstance(raw_output, dict):
                for k, v in raw_output.items():
                    task_result.setdefault(k, v)
            elif raw_output is not None:
                task_result.setdefault("output", raw_output)

            task_result["success"] = True
            task_result["history"] = result.get("history", [])
            if isinstance(result.get("evidence"), dict):
                task_result["evidence"] = result.get("evidence")
            task_result["auth_state"] = auth_state
            task_result["context_quality_score"] = context_quality_score
            task_result["context_freshness_seconds"] = int(context_age_seconds) if context_age_seconds is not None else None
            task_result["reauth_handoff_required"] = False
            task_result["auth_policy"] = auth_mode
            task_result["auth_probe_final_url"] = probe_final_url
            task_result["auth_probe_at"] = task_data["extracted_data"].get("auth_probe_at")
            task_result["auth_profile_state"] = auth_profile_state
            logger.info(f"Task {task_id}: browser completed, history has {len(task_result.get('history', []))} steps")
            return task_result
        else:
            error_message = str(
                result.get("message")
                or result.get("error")
                or (
                    result.get("result", {}).get("error")
                    if isinstance(result.get("result"), dict)
                    else ""
                )
                or (
                    result.get("result", {}).get("notes")
                    if isinstance(result.get("result"), dict)
                    else ""
                )
                or ""
            ).strip()
            blocked_reason = str(result.get("blocked_reason") or "").strip() or "unknown"
            if blocked_reason == "unknown":
                lowered = error_message.lower()
                history_text = " ".join(
                    str(step.get("description", ""))
                    for step in (result.get("history") or [])
                    if isinstance(step, dict)
                ).lower()
                if "login.xero.com" in lowered or "login.xero.com" in history_text or "stuck at login page" in lowered:
                    blocked_reason = "login_wall"
                elif "waf" in lowered or "akamai" in lowered or "access denied" in lowered or "captcha" in lowered:
                    blocked_reason = "waf_block"
                elif isinstance(result.get("result"), dict) and bool(result["result"].get("reauth_required")):
                    blocked_reason = "login_wall"

            # If we pre-marked "xero_login_attempted" but the run failed due to model action
            # schema issues, roll back the attempt marker so a subsequent retry can still
            # perform the single allowed login attempt.
            if xero_login_attempted_set_this_run and blocked_reason == "model_action_schema_error":
                try:
                    async with get_async_session() as db:
                        dbres = await db.execute(select(Task).where(Task.id == UUID(task_id)))
                        task = dbres.scalar_one_or_none()
                        if task and isinstance(task.extracted_data, dict) and task.extracted_data.get("xero_login_attempted"):
                            extracted = dict(task.extracted_data)
                            extracted.pop("xero_login_attempted", None)
                            task.extracted_data = extracted
                            await db.commit()
                except Exception:
                    logger.exception("Task %s: failed to roll back xero_login_attempted after schema error", task_id)

            logger.warning(
                "Task %s: browser failed blocked_reason=%s auth_state=%s probe_final_url=%s retry_owner=choreo error=%s",
                task_id,
                blocked_reason,
                auth_state,
                probe_final_url,
                error_message or "Unknown",
            )
            return {
                "error": error_message or "Unknown error",
                "matched": False,
                "history": result.get("history", []),
                "evidence": result.get("evidence") if isinstance(result.get("evidence"), dict) else None,
                "blocked_reason": blocked_reason,
                "auth_state": auth_state,
                "context_quality_score": context_quality_score,
                "context_freshness_seconds": int(context_age_seconds) if context_age_seconds is not None else None,
                "reauth_handoff_required": blocked_reason in AUTH_WALL_BLOCK_REASONS,
                "auth_policy": auth_mode,
                "auth_probe_final_url": probe_final_url,
                "auth_probe_at": task_data["extracted_data"].get("auth_probe_at"),
                "auth_profile_state": auth_profile_state,
                "reauth_requested_at": reauth_requested_at if blocked_reason in AUTH_WALL_BLOCK_REASONS else None,
            }

    except asyncio.TimeoutError:
        # Ensure the outer choreo function records STEP_FAILED + clears lease.
        logger.error("Task %s: browser step %s timed out", task_id, step_name)
        return {"error": f"timeout: step={step_name}", "matched": False, "blocked_reason": "timeout"}
    except Exception as e:
        logger.error(f"Browser step {step_name} failed for task {task_id}: {e}")
        return {"error": str(e), "matched": False}


async def _verify_reconciliation(task_data: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
    """Verify reconciliation by checking the agent's reported output against expected data.

    Checks:
    1. Agent reported reconciled: true
    2. Reconciled amount matches expected amount (within 0.01 tolerance)
    3. For "create" method: vendor or account code must be non-blank
       For "match"/"already_reconciled"/"find_and_match": these fields are optional
    """
    reconciled = result.get("reconciled", result.get("matched", False))
    if not reconciled:
        return {
            "verified": False,
            "error": result.get("notes", "Agent reported reconciliation failed"),
        }

    expected_amount = str(task_data.get("extracted_data", {}).get("amount", ""))
    reported_amount = str(result.get("amount_reconciled", ""))

    # Amount sanity check — reported amount should match expected
    if expected_amount and reported_amount:
        try:
            if abs(float(expected_amount) - float(reported_amount)) > 0.01:
                return {
                    "verified": False,
                    "error": f"Amount mismatch: expected {expected_amount}, got {reported_amount}",
                }
        except (ValueError, TypeError):
            pass  # Non-numeric amounts, skip check

    # For create/split methods, the agent must have entered vendor or account code.
    # For match/find_and_match/already_reconciled, these fields are optional since
    # the agent selects a pre-existing match rather than filling a form.
    method = str(result.get("method", "")).strip().lower()
    methods_without_manual_entry = {"match", "find_and_match", "already_reconciled", "inferred_success_missing_output"}
    if method not in methods_without_manual_entry:
        if not result.get("vendor_entered") and not result.get("account_code_entered"):
            return {
                "verified": False,
                "error": "No vendor or account code reported by agent",
            }

    return {"verified": True, "method": result.get("method", "unknown")}


def _summarize_evidence(evidence: Dict[str, Any]) -> Dict[str, Any]:
    """Keep evidence small + non-PII. This is stored in extracted_data for audit/debug."""
    return {
        "final_url": evidence.get("final_url"),
        "reconcile_count_before": evidence.get("reconcile_count_before"),
        "reconcile_count_after": evidence.get("reconcile_count_after"),
        "reconciled_list_url": evidence.get("reconciled_list_url"),
        "verified_in_reconciled_list": evidence.get("verified_in_reconciled_list"),
        "verified_amount": evidence.get("verified_amount"),
        "verified_vendor": evidence.get("verified_vendor"),
        "policy_login_xero_observed": evidence.get("policy_login_xero_observed"),
        "policy_urls": (evidence.get("policy_urls") or [])[:3] if isinstance(evidence.get("policy_urls"), list) else None,
    }


async def _verify_reconciliation_evidence(task_data: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
    """Evidence-based approval fallback (deterministic, no LLM).

    Accept if:
    - evidence.verified_in_reconciled_list == true
    - evidence.verified_amount matches expected amount (±0.01)
    - evidence.final_url is go.xero.com OR evidence.reconciled_list_url is present
    """
    evidence = result.get("evidence")
    if not isinstance(evidence, dict):
        return {"verified": False, "reason": "missing_evidence", "amount_ok": False, "vendor_ok": False, "final_url": None}

    expected_amount_raw = (task_data.get("extracted_data") or {}).get("amount")
    expected_amount = None
    try:
        expected_amount = float(expected_amount_raw) if expected_amount_raw is not None else None
    except (TypeError, ValueError):
        expected_amount = None

    verified_amount_raw = evidence.get("verified_amount")
    verified_amount = None
    try:
        verified_amount = float(verified_amount_raw) if verified_amount_raw is not None else None
    except (TypeError, ValueError):
        verified_amount = None

    amount_ok = True
    if expected_amount is not None and verified_amount is not None:
        amount_ok = abs(expected_amount - verified_amount) <= 0.01
    elif expected_amount is not None and verified_amount is None:
        amount_ok = False

    vendor_ok = bool(evidence.get("verified_vendor"))
    in_reconciled = bool(evidence.get("verified_in_reconciled_list"))

    final_url = str(evidence.get("final_url") or "") or None
    reconciled_list_url = str(evidence.get("reconciled_list_url") or "") or None
    url_ok = bool((final_url and "go.xero.com" in final_url) or reconciled_list_url)

    if in_reconciled and amount_ok and url_ok:
        return {
            "verified": True,
            "reason": "reconciled_list_verified",
            "amount_ok": amount_ok,
            "vendor_ok": vendor_ok,
            "final_url": final_url,
        }

    # Enumerate a deterministic failure reason for durable traces.
    if not in_reconciled:
        reason = "not_in_reconciled_list"
    elif not amount_ok:
        reason = "amount_mismatch"
    elif not url_ok:
        reason = "missing_final_url"
    else:
        reason = "unknown"

    return {
        "verified": False,
        "reason": reason,
        "amount_ok": amount_ok,
        "vendor_ok": vendor_ok,
        "final_url": final_url,
    }


def _capture_recording(result: Dict[str, Any]) -> Dict[str, Any]:
    """Extract recording information from browser result."""
    return {
        "url": result.get("recording_url"),
        "duration": result.get("recording_duration"),
    }


async def _complete_task(task_id: str, result: Dict[str, Any], recording: Dict[str, Any]) -> None:
    """Mark task as APPROVED and restore reconciliation task type on success."""
    from sqlalchemy import select
    
    async with get_async_session() as db:
        task_result = await db.execute(select(Task).where(Task.id == UUID(task_id)))
        task = task_result.scalar_one_or_none()
        if not task:
            logger.warning(f"Task {task_id} not found when completing")
            return
        
        existing_data = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
        original_task_type = existing_data.get("original_task_type")
        restored_task_type = (
            str(original_task_type)
            if isinstance(original_task_type, str)
            and original_task_type
            and original_task_type != TaskType.BOOKKEEPING.value
            else TaskType.RECONCILIATION.value
        )

        task.status = TaskStatus.APPROVED.value
        task.task_type = restored_task_type
        task.lease_id = None
        task.leased_by = None
        task.leased_at = None
        task.lease_expires_at = None
        task.completed_at = datetime.utcnow()

        # Store reconciliation details
        existing_data["bookkeeper_result"] = result
        existing_data["recording_url"] = recording.get("url")
        existing_data["recording_duration"] = recording.get("duration")
        existing_data["bookkeeper_processed_at"] = datetime.utcnow().isoformat()
        existing_data["bookkeeper_success"] = True
        existing_data["bookkeeper_terminal_state"] = "approved_reconciliation"
        # Deterministic completion gate diagnostics (json vs evidence).
        completion_gate = str(result.get("completion_gate") or "").strip().lower() or "json"
        if completion_gate not in {"json", "evidence"}:
            completion_gate = "json"
        existing_data["bookkeeper_completion_gate"] = completion_gate
        if result.get("completion_gate_reason"):
            existing_data["bookkeeper_completion_gate_reason"] = str(result.get("completion_gate_reason"))[:200]
        if isinstance(result.get("evidence"), dict):
            existing_data["bookkeeper_evidence_summary"] = _summarize_evidence(result["evidence"])
        existing_data["auth_policy"] = _get_auth_mode()
        existing_data["auth_profile_state"] = "healthy"
        existing_data["reauth_handoff_required"] = False
        task.extracted_data = existing_data
        
        await db.commit()
        logger.info(
            "Task %s marked APPROVED after bookkeeper completion (task_type=%s)",
            task_id,
            restored_task_type,
        )


async def _fail_task(task_id: str, error: str) -> None:
    """Handle task failure — clear lease, mark FAILED if max attempts exceeded.
    
    Mirrors choreo_worker.py _fail_task pattern.
    """
    from sqlalchemy import select
    
    async with get_async_session() as db:
        result = await db.execute(select(Task).where(Task.id == UUID(task_id)))
        task = result.scalar_one_or_none()
        if not task:
            logger.warning(f"Task {task_id} not found when failing")
            return
        
        blocked_reason = _classify_blocked_reason(error)

        # Auth-wall style failures should hand off to human immediately.
        if blocked_reason in AUTH_WALL_BLOCK_REASONS:
            task.status = TaskStatus.NEEDS_CONTEXT.value
            logger.warning("Task %s marked NEEDS_CONTEXT due to blocked_reason=%s", task_id, blocked_reason)
            status_transition = "leased->needs_context"
        # Check if max attempts exceeded
        elif task.attempt_count >= task.max_attempts:
            task.status = TaskStatus.FAILED.value
            logger.warning(f"Task {task_id} marked as FAILED (max attempts exceeded)")
            status_transition = "leased->failed"
        else:
            task.status = TaskStatus.BOOKKEEPING.value
            logger.info(f"Task {task_id} returned to BOOKKEEPING for retry (attempt {task.attempt_count}/{task.max_attempts})")
            status_transition = "leased->bookkeeping"
        
        # Clear lease fields
        task.lease_id = None
        task.leased_by = None
        task.leased_at = None
        task.lease_expires_at = None
        
        # Store error info
        existing_data = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
        existing_data["bookkeeper_error"] = error[:500]  # Truncate
        existing_data["bookkeeper_error_meta"] = {
            "blocked_reason": blocked_reason,
            "attempt_count": task.attempt_count,
            "retryable": task.status != TaskStatus.FAILED.value,
            "captured_at": datetime.utcnow().isoformat(),
        }
        existing_data["auth_policy"] = _get_auth_mode()
        if blocked_reason in AUTH_WALL_BLOCK_REASONS:
            existing_data["auth_profile_state"] = "blocked"
            existing_data["reauth_requested_at"] = _resolve_reauth_requested_at(existing_data)
            # Ensure UI "needs context" messaging matches the actual trigger.
            existing_data["needs_context_reason"] = (
                f"Session refresh required to access Xero (blocked: {blocked_reason}). "
                "Start takeover to refresh your session."
            )
        existing_data["auth_state"] = "unauthenticated" if blocked_reason in AUTH_WALL_BLOCK_REASONS else existing_data.get("auth_state", "unknown")
        existing_data["reauth_handoff_required"] = blocked_reason in AUTH_WALL_BLOCK_REASONS
        existing_data["failed_at"] = datetime.utcnow().isoformat()
        task.extracted_data = existing_data
        
        await db.commit()
        logger.warning(
            "bookkeeper_failure_summary task_id=%s blocked_reason=%s attempt_count=%s status_transition=%s",
            task_id,
            blocked_reason,
            task.attempt_count,
            status_transition,
        )


async def _mark_task_needs_context_takeover(task_id: str, *, blocked_reason: str, error: str) -> None:
    """Transition task to explicit human handoff when auth wall is detected."""
    from app.models.browser_context import BrowserContextRequest, BrowserContextRequestStatus
    from app.services.browser_context_rules import get_required_domains, get_required_storage_types
    from app.services.crypto import ContextCrypto
    from sqlalchemy import select, and_

    async with get_async_session() as db:
        result = await db.execute(select(Task).where(Task.id == UUID(task_id)))
        task = result.scalar_one_or_none()
        if not task:
            logger.warning("Task %s not found for needs_context transition", task_id)
            return

        # Ensure we have a BrowserContextRequest id so the UI can initiate takeover.
        # This is the anchor for managed auth sessions and is required for clickable CTAs.
        browser_context_request_id = None
        try:
            now = datetime.utcnow()
            ttl_seconds = int(getattr(settings, "BOOKKEEPER_REAUTH_COOLDOWN_SECONDS", 600) or 600)
            expires_at = now + timedelta(seconds=max(300, ttl_seconds))

            req_res = await db.execute(
                select(BrowserContextRequest)
                .where(
                    and_(
                        BrowserContextRequest.task_id == task.id,
                        BrowserContextRequest.business_profile_id == task.business_profile_id,
                    )
                )
                .order_by(BrowserContextRequest.created_at.desc())
                .limit(1)
            )
            req = req_res.scalar_one_or_none()
            if req:
                # Reactivate/repurpose the latest request for takeover.
                req.status = BrowserContextRequestStatus.NEEDS_REAUTH.value
                req.expires_at = expires_at
                meta = req.context_metadata or {}
                meta["blocked_reason"] = blocked_reason
                meta["reauth_requested_at"] = now.isoformat()
                req.context_metadata = meta
                browser_context_request_id = req.id
            else:
                crypto = ContextCrypto()
                domains = get_required_domains(task) or [".xero.com", "login.xero.com", "go.xero.com"]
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
                        "blocked_reason": blocked_reason,
                        "reauth_requested_at": now.isoformat(),
                        "created_by": "bookkeeper_worker",
                    },
                )
                db.add(req)
                await db.flush()
                browser_context_request_id = req.id
        except Exception:
            logger.exception("Task %s: failed to ensure BrowserContextRequest for takeover", task_id)

        task.status = TaskStatus.NEEDS_CONTEXT.value
        task.lease_id = None
        task.leased_by = None
        task.leased_at = None
        task.lease_expires_at = None

        existing_data = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
        if browser_context_request_id:
            existing_data["browser_context_request_id"] = str(browser_context_request_id)
        existing_data["bookkeeper_error"] = error[:500]
        existing_data["bookkeeper_error_meta"] = {
            "blocked_reason": blocked_reason,
            "attempt_count": task.attempt_count,
            "retryable": False,
            "captured_at": datetime.utcnow().isoformat(),
        }
        existing_data["needs_context_reason"] = (
            f"Session refresh required to access Xero (blocked: {blocked_reason}). "
            "Start takeover to refresh your session."
        )
        existing_data["reauth_handoff_required"] = True
        existing_data["auth_state"] = "unauthenticated"
        existing_data["auth_policy"] = _get_auth_mode()
        existing_data["auth_profile_state"] = "blocked"
        existing_data["reauth_requested_at"] = _resolve_reauth_requested_at(existing_data)
        existing_data["failed_at"] = datetime.utcnow().isoformat()
        task.extracted_data = existing_data
        await db.commit()

        logger.warning(
            "bookkeeper_handoff_required task_id=%s blocked_reason=%s status_transition=leased->needs_context",
            task_id,
            blocked_reason,
        )


async def _store_execution_timeline(task_id: str, history: List[Dict[str, Any]]) -> None:
    """Store execution timeline in task.extracted_data for frontend display."""
    logger.info(f"_store_execution_timeline called for task {task_id} with {len(history)} history items")
    try:
        async with get_async_session() as db:
            result = await db.execute(select(Task).where(Task.id == UUID(task_id)))
            task = result.scalar_one_or_none()
            if not task:
                logger.warning(f"Task {task_id} not found for timeline storage")
                return
            
            # Initialize extracted_data if needed
            if not task.extracted_data:
                task.extracted_data = {}
            
            # Store in browserExecution.attempts[].history format (for frontend compatibility)
            if "browserExecution" not in task.extracted_data:
                task.extracted_data["browserExecution"] = {"attempts": []}
            
            attempt_entry = {
                "attempt": task.attempt_count,
                "timestamp": datetime.utcnow().isoformat(),
                "history": history,
            }
            task.extracted_data["browserExecution"]["attempts"].append(attempt_entry)
            
            # Trigger JSONB update
            from sqlalchemy.orm.attributes import flag_modified
            flag_modified(task, "extracted_data")
            
            await db.commit()
            logger.info(f"✓ Stored {len(history)} timeline events for task {task_id}")
    except Exception as e:
        logger.error(f"Failed to store timeline for task {task_id}: {e}")


async def _emit_trace(task_id: str, event_type: str, payload: Optional[Dict[str, Any]] = None) -> None:
    """Emit durable session trace event for observability.
    
    Mirrors choreo_worker.py _emit_trace pattern.
    """
    try:
        async with get_async_session() as db:
            session_id = UUID(task_id)
            fork = await ds.get_latest_fork(db, session_id=session_id)
            
            if not fork:
                fork = await ds.create_fork(
                    db,
                    session_id=session_id,
                    created_by="bookkeeper-worker",
                    reason="bookkeeper_orchestration",
                )
                await db.commit()
            
            await ds.append_event(
                db,
                session_id=session_id,
                fork_id=fork.id,
                event_type=event_type,
                actor_type="worker",
                actor_id="bookkeeper-worker",
                idempotency_key=f"bookkeeper:{task_id}:{event_type}:{datetime.utcnow().isoformat()}",
                payload=payload or {},
            )
            await db.commit()
    except Exception as e:
        logger.warning(f"Failed to emit trace {event_type} for task {task_id}: {e}")


async def _reset_stale_leases() -> int:
    """Reset stale bookkeeping leases back to BOOKKEEPING."""
    from sqlalchemy import update, and_, or_

    async with get_async_session() as db:
        now = datetime.utcnow()
        result = await db.execute(
            update(Task)
            .where(
                and_(
                    Task.task_type == TaskType.BOOKKEEPING.value,
                    Task.status == TaskStatus.LEASED.value,
                    or_(
                        Task.lease_expires_at.is_(None),
                        Task.lease_expires_at < now,
                        Task.leased_by.is_(None),
                    ),
                )
            )
            .values(
                status=TaskStatus.BOOKKEEPING.value,
                lease_id=None,
                leased_by=None,
                leased_at=None,
                lease_expires_at=None,
            )
        )
        await db.commit()
        return result.rowcount


# =============================================================================
# Lease Watchdog (Stuck-Run Immunity)
# =============================================================================

def _coerce_int(value: Any, default: int = 0) -> int:
    try:
        if value is None:
            return default
        if isinstance(value, bool):
            return default
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.strip().isdigit():
            return int(value.strip())
    except Exception:
        return default
    return default


async def _get_last_durable_event_at(db, *, session_id: UUID) -> Optional[datetime]:
    """Best-effort: latest durable session event timestamp for a task."""
    from sqlalchemy import select, func
    from app.models.durable_session import DurableSessionEvent

    res = await db.execute(
        select(func.max(DurableSessionEvent.created_at)).where(
            DurableSessionEvent.session_id == session_id
        )
    )
    return res.scalar_one_or_none()


async def _watchdog_promote_pending_bookkeeping(db) -> int:
    """Fix bookkeeping tasks accidentally left in legacy PENDING state."""
    from sqlalchemy import update, and_

    res = await db.execute(
        update(Task)
        .where(
            and_(
                Task.task_type == TaskType.BOOKKEEPING.value,
                Task.status == TaskStatus.PENDING.value,
                Task.deleted_at.is_(None),
            )
        )
        .values(status=TaskStatus.BOOKKEEPING.value)
    )
    return int(res.rowcount or 0)


async def _bookkeeper_watchdog_tick_once() -> None:
    """Reclaim expired/stalled bookkeeper leases and re-enqueue safely."""
    from sqlalchemy import select, and_

    now = datetime.utcnow()
    stall_seconds = int(getattr(settings, "BOOKKEEPER_STALL_SECONDS", 300) or 300)
    stall_max_resets = int(getattr(settings, "BOOKKEEPER_STALL_MAX_RESETS", 2) or 2)

    to_requeue: list[tuple[str, Optional[str], int]] = []
    trace_events: list[tuple[str, str, dict]] = []

    async with get_async_session() as db:
        # 0) Promote bookkeeping tasks that are stuck as PENDING (should be BOOKKEEPING).
        promoted = await _watchdog_promote_pending_bookkeeping(db)
        if promoted:
            logger.warning("Bookkeeper watchdog: promoted %s bookkeeping task(s) pending->bookkeeping", promoted)

        # 1) Scan leased bookkeeping tasks (bounded) and detect expired/stalled.
        res = await db.execute(
            select(Task)
            .where(
                and_(
                    Task.task_type == TaskType.BOOKKEEPING.value,
                    Task.status == TaskStatus.LEASED.value,
                    Task.lease_id.is_not(None),
                    Task.deleted_at.is_(None),
                )
            )
            .order_by(Task.leased_at.asc().nullsfirst())
            .limit(50)
        )
        leased_tasks = list(res.scalars().all())

        for task in leased_tasks:
            task_id = str(task.id)
            lease_expires_at = task.lease_expires_at
            leased_at = task.leased_at
            lease_age_seconds = int((now - leased_at).total_seconds()) if leased_at else None

            expired = bool(lease_expires_at and lease_expires_at < now)
            if not expired:
                # Stall detection requires "no durable events recently".
                last_event_at = await _get_last_durable_event_at(db, session_id=task.id)
                last_progress_at = last_event_at or leased_at
                stalled = bool(last_progress_at and (now - last_progress_at).total_seconds() > stall_seconds)
            else:
                stalled = False
                last_event_at = await _get_last_durable_event_at(db, session_id=task.id)

            if not expired and not stalled:
                continue

            # If attempts exhausted, terminalize as FAILED to avoid infinite leased blocks.
            if (task.attempt_count or 0) >= (task.max_attempts or 3):
                task.status = TaskStatus.FAILED.value
                task.lease_id = None
                task.leased_by = None
                task.leased_at = None
                task.lease_expires_at = None
                extracted = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
                extracted["bookkeeper_error"] = "max_attempts_exhausted: watchdog terminalized stalled lease"
                extracted["bookkeeper_error_meta"] = {
                    "blocked_reason": "timeout" if stalled else "unknown",
                    "attempt_count": task.attempt_count,
                    "retryable": False,
                    "captured_at": now.isoformat(),
                }
                task.extracted_data = extracted
                trace_events.append(
                    (
                        task_id,
                        ds.DurableSessionEventTypes.STEP_FAILED,
                        {
                            "error": "watchdog_terminalized: attempts exhausted",
                            "blocked_reason": "timeout" if stalled else "unknown",
                            "attempt_count": task.attempt_count,
                            "retryable": False,
                        },
                    )
                )
                continue

            extracted = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
            seq = _coerce_int(extracted.get("bookkeeping_enqueue_seq"), 0) + 1
            extracted["bookkeeping_enqueue_seq"] = seq

            if stalled:
                stall_count = _coerce_int(extracted.get("bookkeeper_stall_count"), 0) + 1
                extracted["bookkeeper_stall_count"] = stall_count
                extracted["bookkeeper_stall_detected_at"] = now.isoformat()

                if stall_count > stall_max_resets:
                    # Stop burning retries; require manual attention.
                    prev_lease_id = str(task.lease_id) if task.lease_id else None
                    prev_leased_by = task.leased_by
                    task.status = TaskStatus.NEEDS_CONTEXT.value
                    extracted["needs_context_reason"] = (
                        "Bookkeeper execution stalled repeatedly. "
                        "Start takeover or release the lease and retry."
                    )
                    extracted["reauth_handoff_required"] = False
                    # Clear lease fields
                    task.lease_id = None
                    task.leased_by = None
                    task.leased_at = None
                    task.lease_expires_at = None
                    task.extracted_data = extracted
                    trace_events.append(
                        (
                            task_id,
                            ds.DurableSessionEventTypes.LEASE_STALLED_RESET,
                            {
                                "previous_lease_id": prev_lease_id,
                                "previous_leased_by": prev_leased_by,
                                "lease_age_seconds": lease_age_seconds,
                                "last_event_at": last_event_at.isoformat() if last_event_at else None,
                                "stall_count": stall_count,
                                "action": "needs_context",
                            },
                        )
                    )
                    continue

                reset_event_type = ds.DurableSessionEventTypes.LEASE_STALLED_RESET
            else:
                reset_event_type = ds.DurableSessionEventTypes.LEASE_EXPIRED_RESET

            # Reclaim lease back to BOOKKEEPING and re-enqueue.
            prev_lease_id = str(task.lease_id) if task.lease_id else None
            prev_leased_by = task.leased_by

            task.status = TaskStatus.BOOKKEEPING.value
            task.lease_id = None
            task.leased_by = None
            task.leased_at = None
            task.lease_expires_at = None
            task.extracted_data = extracted

            to_requeue.append(
                (task_id, str(task.business_profile_id) if task.business_profile_id else None, seq)
            )
            trace_events.append(
                (
                    task_id,
                    reset_event_type,
                    {
                        "previous_lease_id": prev_lease_id,
                        "previous_leased_by": prev_leased_by,
                        "lease_age_seconds": lease_age_seconds,
                        "last_event_at": last_event_at.isoformat() if last_event_at else None,
                        "enqueue_seq": seq,
                        "action": "requeue",
                    },
                )
            )

        await db.commit()

    # Emit durable events (best-effort) + re-enqueue after DB commit.
    for task_id, event_type, payload in trace_events:
        await _emit_trace(task_id, event_type, payload)

    for task_id, business_profile_id, seq in to_requeue:
        try:
            await emit_bookkeeping_event(task_id=task_id, business_profile_id=business_profile_id, enqueue_seq=seq)
        except Exception as e:
            logger.warning("Bookkeeper watchdog: failed to re-enqueue task %s: %s", task_id, e)


async def start_bookkeeper_lease_watchdog() -> None:
    """Background loop: reclaim expired/stalled bookkeeper leases and requeue."""
    interval_s = int(getattr(settings, "BOOKKEEPER_LEASE_WATCHDOG_INTERVAL_SECONDS", 30) or 30)
    logger.info("Starting bookkeeper lease watchdog (interval=%ss)", interval_s)
    while True:
        try:
            await _bookkeeper_watchdog_tick_once()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("Bookkeeper lease watchdog tick failed: %s", e)
        await asyncio.sleep(interval_s)


# =============================================================================
# Public API functions
# =============================================================================

async def emit_bookkeeping_event(
    task_id: str,
    business_profile_id: Optional[str],
    *,
    enqueue_seq: Optional[int] = None,
    db=None,
) -> None:
    """Send bookkeeping event directly to Choreo (no outbox).

    IMPORTANT: idempotency must be per-enqueue attempt, not per-task forever.
    Otherwise, re-approving/re-queuing a task after a prior run will be deduped
    by Choreo and the task will appear "stuck" in BOOKKEEPING.
    """
    try:
        if enqueue_seq is None and db is not None:
            try:
                from uuid import UUID

                task = await db.get(Task, UUID(str(task_id)))
                extracted = (task.extracted_data or {}) if task else {}
                if isinstance(extracted, dict):
                    raw = extracted.get("bookkeeping_enqueue_seq")
                    if isinstance(raw, int):
                        enqueue_seq = raw
                    elif isinstance(raw, str) and raw.isdigit():
                        enqueue_seq = int(raw)
            except Exception:
                enqueue_seq = None

        if enqueue_seq is None:
            enqueue_seq = 0

        await choreo.send(
            "reconciliation.bookkeeping_needed",
            {
                "task_id": task_id,
                "business_profile_id": business_profile_id,
                "triggered_at": datetime.utcnow().isoformat(),
                "enqueue_seq": int(enqueue_seq),
            },
            idempotency_key=f"bookkeeping:{task_id}:{int(enqueue_seq)}",
        )
        logger.info(f"Sent bookkeeping event for task {task_id}")
    except Exception as e:
        logger.error(f"Failed to send bookkeeping event for task {task_id}: {e}")
        raise


async def _bookkeeper_cleanup_tick_once() -> CleanupStats:
    """Run one bookkeeping lease cleanup tick."""
    from sqlalchemy import update, and_, or_

    try:
        async with get_async_session() as db:
            now = datetime.utcnow()
            result = await db.execute(
                update(Task)
                .where(
                    and_(
                        Task.task_type == TaskType.BOOKKEEPING.value,
                        Task.status == TaskStatus.LEASED.value,
                        or_(
                            Task.lease_expires_at.is_(None),
                            Task.lease_expires_at < now,
                            Task.leased_by.is_(None),
                        ),
                    )
                )
                .values(
                    status=TaskStatus.BOOKKEEPING.value,
                    lease_id=None,
                    leased_by=None,
                    leased_at=None,
                    lease_expires_at=None,
                )
            )
            if result.rowcount > 0:
                logger.info("Bookkeeper cleanup: reset %s expired leases", result.rowcount)
            await db.commit()
            return CleanupStats(leases_reset=int(result.rowcount or 0))
    except Exception as e:
        logger.warning(f"Bookkeeper lease cleanup failed: {e}")
        return CleanupStats()


class _BookkeeperDurableAdapter:
    name = "bookkeeper-durable-adapter"

    async def startup(self) -> None:
        try:
            reset_count = await _reset_stale_leases()
            if reset_count:
                logger.info("Reset %s stale bookkeeper leases on startup", reset_count)
        except Exception as e:
            logger.warning(f"Failed to reset stale bookkeeper leases: {e}")

        await choreo._register_functions()
        logger.info("Bookkeeper Choreo functions registered")
        await _backfill_pending_tasks()

    async def claim(self, requested_task_id: str | None, run_ctx: dict) -> DomainLease | None:
        # Current integration uses choreo.start_worker() for run claiming.
        return None

    async def execute(self, lease: DomainLease, ctx: Dict[str, Any], step: Dict[str, Any]) -> Dict[str, Any]:
        return {}

    async def heartbeat(self, lease: DomainLease) -> bool:
        global BOOKKEEPER_WORKER_HEARTBEAT
        now = datetime.utcnow()
        BOOKKEEPER_WORKER_HEARTBEAT = now
        try:
            from app.services import choreo_worker as _choreo_worker
            _choreo_worker.CHOREO_WORKER_HEARTBEAT = now
        except Exception:
            pass
        return True

    async def finalize(self, lease: DomainLease, outcome: RunOutcome) -> None:
        return None

    async def cleanup_tick(self) -> CleanupStats:
        return await _bookkeeper_cleanup_tick_once()


async def start_bookkeeper_worker():
    """Start the bookkeeper worker.
    
    Called from main.py lifespan.
    """
    global BOOKKEEPER_WORKER_RUNNING, BOOKKEEPER_WORKER_HEARTBEAT, BOOKKEEPER_WORKER_LAST_ERROR
    
    logger.info("Starting bookkeeper worker...")
    BOOKKEEPER_WORKER_RUNNING = True
    BOOKKEEPER_WORKER_HEARTBEAT = datetime.utcnow()

    BOOKKEEPER_WORKER_LAST_ERROR = None

    try:
        if getattr(settings, "WORKER_RUNTIME_DURABLE_ENABLED", False):
            runtime = DurableQueueRuntime(
                _BookkeeperDurableAdapter(),
                heartbeat_interval_s=LEASE_HEARTBEAT_SECONDS,
                cleanup_interval_s=60,
            )
            logger.info("Starting bookkeeper worker loop via DurableQueueRuntime")
            await runtime.run_with_worker_loop(choreo.start_worker)
        else:
            # Reset stale leases from previous crashes
            try:
                reset_count = await _reset_stale_leases()
                if reset_count:
                    logger.info(f"Reset {reset_count} stale bookkeeper leases on startup")
            except Exception as e:
                logger.warning(f"Failed to reset stale bookkeeper leases: {e}")

            async def _heartbeat_loop():
                global BOOKKEEPER_WORKER_HEARTBEAT
                while True:
                    BOOKKEEPER_WORKER_HEARTBEAT = datetime.utcnow()
                    await asyncio.sleep(30)

            async def _cleanup_loop():
                while True:
                    await _bookkeeper_cleanup_tick_once()
                    await asyncio.sleep(60)

            # Register Choreo functions
            await choreo._register_functions()
            logger.info("Bookkeeper Choreo functions registered")

            # Backfill any pending bookkeeping tasks
            await _backfill_pending_tasks()

            # Start heartbeat and cleanup loops
            heartbeat_task = asyncio.create_task(_heartbeat_loop())
            cleanup_task = asyncio.create_task(_cleanup_loop())

            # Start worker loop (blocks until stopped)
            await choreo.start_worker()

            heartbeat_task.cancel()
            cleanup_task.cancel()
            try:
                await heartbeat_task
            except asyncio.CancelledError:
                pass
            try:
                await cleanup_task
            except asyncio.CancelledError:
                pass
    except Exception as e:
        BOOKKEEPER_WORKER_LAST_ERROR = str(e)
        logger.error(f"Bookkeeper worker crashed: {e}", exc_info=True)
        raise
    finally:
        BOOKKEEPER_WORKER_RUNNING = False


async def _backfill_pending_tasks() -> None:
    """Emit events for any pending bookkeeping tasks on startup.
    
    Ensures tasks that were queued while worker was down get processed.
    """
    from sqlalchemy import select, and_, or_

    try:
        async with get_async_session() as db:
            result = await db.execute(
                select(Task).where(
                    and_(
                        Task.task_type == TaskType.BOOKKEEPING.value,
                        or_(
                            Task.status == TaskStatus.BOOKKEEPING.value,
                            and_(
                                Task.status == TaskStatus.LEASED.value,
                                Task.leased_by.is_(None),
                            ),
                        ),
                        Task.deleted_at.is_(None),
                    )
                )
            )
            tasks = result.scalars().all()
            
            for task in tasks:
                await emit_bookkeeping_event(
                    task_id=str(task.id),
                    business_profile_id=str(task.business_profile_id) if task.business_profile_id else None,
                    db=db,
                )
                logger.info(f"Backfilled bookkeeping event for task {task.id}")
            # Commit outbox rows so the dispatcher can deliver them.
            await db.commit()
                
    except Exception as e:
        logger.warning(f"Error backfilling bookkeeping tasks: {e}")
