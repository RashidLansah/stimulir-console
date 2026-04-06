"""
Choreo-based Research Worker

Replaces the monolithic WorkerExecutor with Choreo's durable workflow orchestration.
Each research task becomes a durable function with checkpointed steps.

Flow:
1. bank_transaction.created event → triggers research function
2. Research function executes durable steps:
   - step.run("ingestion", ...) - Mail/accounting/document context pass
   - step.run("browser-research", ...) - Browser automation
   - step.run("aggregate-results", ...) - Aggregate research
   - step.run("compute-confidence", ...) - Calculate confidence
3. On completion → step.send_event("reconciliation.created", ...)
"""
import asyncio
import logging
import traceback
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from uuid import UUID
import uuid

import httpx

from app.services.choreo_runtime import choreo

from app.core.config import settings
from app.core.database import get_async_session
from app.models.task import Task, TaskStatus, TaskType
from app.models.finance_documents import IngestionRun
from app.services.research_prompts import aggregate_research_results
from app.services.graduation import graduate_to_reconciliation
from app.services.finance_ingestion import run_ingestion_for_task
from app.services.storage_state import normalize_cookies_for_playwright
from app.services import durable_sessions as ds
from app.services.worker_runtime import CleanupStats, DomainLease, DurableQueueRuntime, RunOutcome
# Outbox removed - using direct Choreo event sending

logger = logging.getLogger(__name__)

CHOREO_WORKER_ID = f"choreo-{(getattr(settings, 'APP_ROLE', 'all') or 'all').strip().lower()}"

# Choreo configuration
CHOREO_SERVER_URL = settings.CHOREO_SERVER_URL if hasattr(settings, "CHOREO_SERVER_URL") else "http://localhost:8080"
LEASE_DURATION_SECONDS = 600  # 10 minutes for long-running browser research
LEASE_HEARTBEAT_SECONDS = 30
# Confidence is stored on a 0–100 scale across the app (see tasks.py, seed data, UI).
# Tasks below this threshold are queued for research.
LOW_CONFIDENCE_THRESHOLD = 50
RESEARCH_QUEUE_REENQUEUE_COOLDOWN_SECONDS = max(
    60,
    int(getattr(settings, "CHOREO_RESEARCH_REENQUEUE_COOLDOWN_SECONDS", 120)),
)
AUTH_WALL_BLOCK_REASONS = {"waf_block", "login_wall", "policy_login_blocked", "mfa_required"}
try:
    _ingestion_retry_budget_raw = int(
        getattr(settings, "INGESTION_MAX_RUN_ATTEMPTS_BEFORE_RESEARCH", 3) or 3
    )
except (TypeError, ValueError):
    _ingestion_retry_budget_raw = 3
INGESTION_MAX_RUN_ATTEMPTS_BEFORE_RESEARCH = max(1, _ingestion_retry_budget_raw)
try:
    _ingestion_backoff_base_raw = float(
        getattr(settings, "INGESTION_RETRY_BACKOFF_BASE_SECONDS", 2.0) or 2.0
    )
except (TypeError, ValueError):
    _ingestion_backoff_base_raw = 2.0
INGESTION_RETRY_BACKOFF_BASE_SECONDS = max(0.0, _ingestion_backoff_base_raw)
try:
    _local_ingestion_rescue_min_enqueue_seq_raw = int(
        getattr(settings, "INGESTION_LOCAL_RESCUE_MIN_ENQUEUE_SEQ", 2) or 2
    )
except (TypeError, ValueError):
    _local_ingestion_rescue_min_enqueue_seq_raw = 2
INGESTION_LOCAL_RESCUE_MIN_ENQUEUE_SEQ = max(2, _local_ingestion_rescue_min_enqueue_seq_raw)
try:
    _local_ingestion_rescue_grace_seconds_raw = int(
        getattr(settings, "INGESTION_LOCAL_RESCUE_GRACE_SECONDS", 45) or 45
    )
except (TypeError, ValueError):
    _local_ingestion_rescue_grace_seconds_raw = 45
INGESTION_LOCAL_RESCUE_GRACE_SECONDS = max(15, _local_ingestion_rescue_grace_seconds_raw)

STEP_TIMEOUTS = {
    "load-task": 30,
    "ingestion": 120,
    "browser-research": 480,  # 8 minutes
    "validate-and-retry": 480,  # Same as browser-research - it's doing a full browser run
    "capture-recording": 30,
    "aggregate-results": 30,
    "compute-confidence": 10,
    "store-artifacts": 30,
    "finish-research": 30,
}
# Treat very old "running" ingestion rows as stale so they do not block queue progress forever.
INGESTION_RUNNING_STALE_SECONDS = max(300, STEP_TIMEOUTS["ingestion"] * 5)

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
_LOCAL_INGESTION_RESCUE_TASKS: dict[str, asyncio.Task[Any]] = {}


def _ensure_shared_choreo_functions_loaded() -> None:
    """Load all function modules served by the shared Choreo worker.

    The shared worker loop is hosted out of the backend process. It must import
    every module that registers a ``@choreo.function`` on the shared instance
    before calling ``_register_functions()``. Missing an import silently drops
    the trigger from the registry, which looks like a queued task that never
    gets claimed.
    """
    # Engineering choreo worker is always loaded when EngineeringOps is enabled.
    if getattr(settings, "ENGINEERING_OPS_ENABLED", False):
        try:
            from app.services import engineering_choreo_worker  # noqa: F401
            from app.services import engineering_memory_scheduler  # noqa: F401
        except Exception as e:
            logger.warning("Failed to import engineering choreo function modules: %s", e)

    # Schedule choreo worker — always loaded (domain-agnostic)
    try:
        from app.services import schedule_choreo_worker  # noqa: F401
    except Exception as e:
        logger.warning("Failed to import schedule choreo worker: %s", e)

    # Skill self-improvement workers — always loaded
    try:
        from app.services import skill_reflection_worker  # noqa: F401
        from app.services import skill_evolution_worker  # noqa: F401
        from app.services import adaptive_execution_generation_worker  # noqa: F401
    except Exception as e:
        logger.warning("Failed to import skill feedback workers: %s", e)

    if not getattr(settings, "BOOKKEEPER_ENABLED", False):
        return
    try:
        from app.services import finance_memory_scheduler  # noqa: F401
        from app.services import memory_projection_dispatcher  # noqa: F401
        from app.services import accounting_publish_worker  # noqa: F401
        from app.services import bookkeeper_worker  # noqa: F401
    except Exception as e:
        logger.warning("Failed to import shared choreo function modules: %s", e)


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


def _now_iso() -> str:
    return datetime.utcnow().isoformat()


def _ingestion_active_cutoff(now: Optional[datetime] = None) -> datetime:
    reference = now or datetime.utcnow()
    return reference - timedelta(seconds=INGESTION_RUNNING_STALE_SECONDS)


def _active_ingestion_run_exists_clause(now: Optional[datetime] = None):
    """SQL clause: true when the task currently has an active ingestion run."""
    from sqlalchemy import and_, exists, or_, select

    cutoff = _ingestion_active_cutoff(now)
    return exists(
        select(IngestionRun.id).where(
            and_(
                IngestionRun.task_id == Task.id,
                IngestionRun.status == "running",
                or_(
                    IngestionRun.started_at.is_(None),
                    IngestionRun.started_at >= cutoff,
                ),
            )
        )
    )


def _any_ingestion_run_exists_clause():
    """SQL clause: true when the task has any ingestion run row at all."""
    from sqlalchemy import exists, select

    return exists(
        select(IngestionRun.id).where(IngestionRun.task_id == Task.id)
    )


def _task_not_marked_skip_research_clause():
    from sqlalchemy import String, cast, func

    raw_text = cast(Task.extracted_data["ingestion_skip_research"], String)
    normalized = func.lower(func.replace(func.coalesce(raw_text, "false"), '"', ""))
    return normalized != "true"


def _is_truthy_flag(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes"}
    return False


async def _task_has_active_ingestion_run(db, task_id: UUID) -> bool:
    from sqlalchemy import and_, or_, select

    cutoff = _ingestion_active_cutoff()
    result = await db.execute(
        select(IngestionRun.id).where(
            and_(
                IngestionRun.task_id == task_id,
                IngestionRun.status == "running",
                or_(
                    IngestionRun.started_at.is_(None),
                    IngestionRun.started_at >= cutoff,
                ),
            )
        ).limit(1)
    )
    return result.scalar_one_or_none() is not None


async def _task_has_any_ingestion_run(db, task_id: UUID) -> bool:
    from sqlalchemy import select

    result = await db.execute(
        select(IngestionRun.id).where(IngestionRun.task_id == task_id).limit(1)
    )
    return result.scalar_one_or_none() is not None


async def _task_marked_skip_research(db, task_id: UUID) -> bool:
    from sqlalchemy import select

    result = await db.execute(
        select(Task.extracted_data).where(Task.id == task_id).limit(1)
    )
    extracted = result.scalar_one_or_none()
    if not isinstance(extracted, dict):
        return False

    return _is_truthy_flag(extracted.get("ingestion_skip_research"))


def _get_auth_mode() -> str:
    mode = str(getattr(settings, "BOOKKEEPER_AUTH_MODE", "session_only") or "session_only").strip().lower()
    if mode not in {"session_only", "controlled_login"}:
        return "session_only"
    return mode


def _classify_auth_failure_reason(text: Optional[str]) -> Optional[str]:
    lowered = str(text or "").strip().lower()
    if not lowered:
        return None

    if "policy_login_blocked" in lowered:
        return "policy_login_blocked"

    if any(token in lowered for token in ("captcha", "akamai", "access denied", "waf", "challenge")):
        return "waf_block"

    if any(token in lowered for token in ("mfa", "2fa", "two-factor", "two factor", "verification code")):
        return "mfa_required"

    if any(
        token in lowered
        for token in (
            "authentication required",
            "not authenticated",
            "unauthenticated",
            "session expired",
            "sign in",
            "signin",
            "log in",
            "login required",
            "login wall",
            "auth failure",
            "auth_failure",
            "invalid credentials",
            "unauthorized",
            "forbidden",
            "reauth",
            "re-auth",
            "cookie refresh",
            "manual takeover",
        )
    ):
        return "login_wall"

    return None


def _infer_managed_auth_provider(
    *,
    task_type: Optional[str],
    existing_data: Optional[Dict[str, Any]],
    blocked_reason: Optional[str],
    reason: Optional[str],
    probe_final_url: Optional[str] = None,
) -> str:
    data = existing_data if isinstance(existing_data, dict) else {}
    task_type_lower = str(task_type or "").strip().lower()

    explicit = str(data.get("managed_auth_provider") or "").strip().lower()
    if explicit in {"xero", "google"}:
        # Research worker (bank_transaction) should use Gmail managed-auth flow.
        # Ignore stale persisted "xero" values from older runs.
        if not (task_type_lower == TaskType.BANK_TRANSACTION.value and explicit == "xero"):
            return explicit

    # Research tasks are Gmail-first by design.
    # Do this early to avoid xero_transaction_id/accounting hints hijacking auth provider.
    if task_type_lower == TaskType.BANK_TRANSACTION.value:
        return "google"

    if explicit in {"xero", "google"}:
        return explicit

    signal_chunks = [
        str(blocked_reason or ""),
        str(reason or ""),
        str(probe_final_url or ""),
        str(data.get("needs_context_reason") or ""),
        str(data.get("auth_probe_final_url") or ""),
        str(data.get("reauth_reason") or ""),
    ]
    signal_text = " ".join(chunk for chunk in signal_chunks if chunk).lower()
    if any(token in signal_text for token in ("xero.com", "login.xero.com", "go.xero.com", "xero")):
        return "xero"
    if any(
        token in signal_text
        for token in ("accounts.google.com", "mail.google.com", "calendar.google.com", "gmail", "google")
    ):
        return "google"

    provider_hint = str(data.get("provider") or "").strip().lower()
    if provider_hint == "xero":
        return "xero"
    if provider_hint in {"gmail", "google"}:
        return "google"

    source_hint = str(data.get("source") or "").strip().lower()
    if "xero" in source_hint:
        return "xero"
    if "gmail" in source_hint or "google" in source_hint:
        return "google"

    ingestion_meta = data.get("ingestion_result_meta")
    if isinstance(ingestion_meta, dict):
        accounting_meta = ingestion_meta.get("accounting")
        if isinstance(accounting_meta, dict):
            accounting_provider = str(accounting_meta.get("provider") or "").strip().lower()
            if accounting_provider == "xero":
                return "xero"
        mail_meta = ingestion_meta.get("mail")
        if isinstance(mail_meta, dict):
            providers = mail_meta.get("providers")
            if isinstance(providers, dict) and "gmail" in providers:
                return "google"

    if task_type_lower in {TaskType.BOOKKEEPING.value, TaskType.RECONCILIATION.value}:
        return "xero"
    return "xero"


def _default_domains_for_managed_auth(provider: str) -> list[str]:
    if provider == "xero":
        return [".xero.com", "login.xero.com", "go.xero.com"]
    return [".google.com", "mail.google.com", "calendar.google.com", "accounts.google.com"]


def _needs_context_reason_for_provider(provider: str, blocked_reason: Optional[str]) -> str:
    normalized = str(blocked_reason or "").strip().lower()
    if provider == "xero":
        if normalized:
            return (
                f"Session refresh required to access Xero (blocked: {normalized}). "
                "Start takeover to refresh your session."
            )
        return "Session refresh required to access Xero. Start takeover to refresh your session."

    if normalized:
        return (
            "Session refresh required to access Google Gmail/Calendar context "
            f"(blocked: {normalized}). Start takeover to refresh your session."
        )
    return "Session refresh required to access Google Gmail/Calendar context. Start takeover to refresh your session."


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


def _is_definitive_google_login_url(final_url: Optional[str]) -> bool:
    final = str(final_url or "").strip().lower()
    if not final:
        return False
    return (
        "accounts.google.com" in final
        or "mail.google.com/mail/u/" in final and "authuser" in final and "login" in final
        or "/signin" in final
        or "/servicelogin" in final
    )


def _classify_research_probe_result(
    *,
    probe_authenticated: bool,
    probe_blocked_reason: Optional[str],
    probe_final_url: Optional[str],
    probe_message: Optional[str],
    auth_mode: str,
    managed_auth_provider: str,
) -> tuple[str, bool, Optional[str]]:
    """
    Classify research auth probe result.

    Returns:
      (auth_state, requires_handoff, classified_blocked_reason)
    """
    provider = str(managed_auth_provider or "").strip().lower()
    mode = str(auth_mode or "").strip().lower()

    if probe_authenticated:
        return "authenticated", False, None

    blocked = str(probe_blocked_reason or "").strip().lower()
    if blocked in AUTH_WALL_BLOCK_REASONS:
        return "unauthenticated", True, blocked

    if _is_definitive_google_login_url(probe_final_url):
        return "unauthenticated", True, "login_wall"

    msg = str(probe_message or "").strip().lower()
    if msg:
        if any(token in msg for token in ("captcha", "akamai", "waf", "challenge", "access denied")):
            return "unauthenticated", True, "waf_block"
        if any(token in msg for token in ("mfa", "2fa", "two-factor", "two factor")):
            return "unauthenticated", True, "mfa_required"
        if any(
            token in msg
            for token in (
                "authentication required",
                "not authenticated",
                "unauthenticated",
                "session expired",
                "sign in",
                "login required",
            )
        ):
            return "unauthenticated", True, "login_wall"
        # Session-only Gmail policy is fail-closed:
        # even if probe returns a non-classified error message, require managed-auth handoff.
        if mode == "session_only" and provider == "google":
            return "unauthenticated", True, "login_wall"
        return "unknown", False, None

    # Session-only Gmail policy is fail-closed:
    # if probe can't prove authenticated, require managed-auth takeover.
    # This prevents the LLM from attempting interactive Google login flows.
    if mode == "session_only" and provider == "google":
        return "unauthenticated", True, "login_wall"

    return "unauthenticated", False, None


def _resolve_reauth_requested_at(existing_data: Dict[str, Any]) -> str:
    cooldown_seconds = int(getattr(settings, "BOOKKEEPER_REAUTH_COOLDOWN_SECONDS", 600))
    existing_value = existing_data.get("reauth_requested_at")
    if isinstance(existing_value, str):
        try:
            existing_dt = datetime.fromisoformat(existing_value)
            if (datetime.utcnow() - existing_dt).total_seconds() < cooldown_seconds:
                return existing_value
        except ValueError:
            pass
    return _now_iso()


async def _run_step(step, step_id: str, func, *, timeout: Optional[float] = None) -> Any:
    """Run a Choreo step and sanitize the output before persistence."""
    async def _wrapped():
        result = func()
        if asyncio.iscoroutine(result):
            result = await result
        return sanitize_for_json(result)

    return await step.run(step_id, _wrapped, timeout=timeout)


async def _run_ingestion_step(task_id: str, business_profile_id: Optional[str]) -> Dict[str, Any]:
    profile_id = str(business_profile_id or "").strip()
    if not profile_id:
        return {
            "status": "skipped",
            "skip_research": False,
            "confidence_score": 0.0,
            "invoice_found": False,
            "invoice_extracted": False,
            "aggregated_result": None,
            "result_meta": {},
        }

    async with get_async_session() as db:
        result = await run_ingestion_for_task(
            db,
            task_id=task_id,
            business_profile_id=profile_id,
            min_no_match_attempts_before_cache_reuse=INGESTION_MAX_RUN_ATTEMPTS_BEFORE_RESEARCH,
        )
    if isinstance(result, dict):
        result.setdefault(
            "ingestion_required_attempts_before_research",
            INGESTION_MAX_RUN_ATTEMPTS_BEFORE_RESEARCH,
        )
        return result
    return {"status": "invalid_response", "skip_research": False}


def _extract_ingestion_auth_handoff_signal(
    ingestion_result: Dict[str, Any],
) -> tuple[bool, Optional[str], Optional[str]]:
    if not isinstance(ingestion_result, dict):
        return False, None, None

    if ingestion_result.get("needs_reauth"):
        reason = str(ingestion_result.get("error") or ingestion_result.get("reason") or "ingestion_auth_required")
        blocked = _classify_auth_failure_reason(reason) or "login_wall"
        return True, blocked, reason

    result_meta = ingestion_result.get("result_meta")
    if not isinstance(result_meta, dict):
        return False, None, None
    mail_meta = result_meta.get("mail")
    if not isinstance(mail_meta, dict):
        return False, None, None
    providers = mail_meta.get("providers")
    if not isinstance(providers, dict):
        return False, None, None

    gmail_meta = providers.get("gmail")
    if not isinstance(gmail_meta, dict):
        return False, None, None

    status = str(gmail_meta.get("status") or "").strip().lower()
    if status in AUTH_WALL_BLOCK_REASONS:
        return True, status, f"ingestion_gmail_status:{status}"
    if status in {"needs_reauth", "reauth_required", "unauthorized", "auth_required", "forbidden", "expired"}:
        return True, "login_wall", f"ingestion_gmail_status:{status}"

    query_attempts = gmail_meta.get("query_attempts")
    if not isinstance(query_attempts, list):
        return False, None, None

    for attempt in query_attempts:
        if not isinstance(attempt, dict):
            continue
        blocked_reason = str(attempt.get("blocked_reason") or "").strip().lower()
        if blocked_reason in AUTH_WALL_BLOCK_REASONS:
            reason = str(attempt.get("error") or "") or f"ingestion_gmail_status:{blocked_reason}"
            return True, blocked_reason, reason
        attempt_status = str(attempt.get("status") or "").strip().lower()
        if attempt_status in {"needs_reauth", "reauth_required", "unauthorized", "auth_required", "forbidden", "expired"}:
            reason = str(attempt.get("error") or "") or f"ingestion_gmail_status:{attempt_status}"
            return True, "login_wall", reason
        attempt_error = str(attempt.get("error") or "").strip()
        inferred = _classify_auth_failure_reason(attempt_error)
        if inferred in AUTH_WALL_BLOCK_REASONS:
            return True, inferred, attempt_error

    return False, None, None


def _is_ingestion_retryable_infra_error(ingestion_result: Dict[str, Any]) -> bool:
    if not isinstance(ingestion_result, dict):
        return False

    status = str(ingestion_result.get("status") or "").strip().lower()
    if status in {"infra_error", "transient_error"}:
        return True

    result_meta = ingestion_result.get("result_meta")
    if not isinstance(result_meta, dict):
        return False
    decision_meta = result_meta.get("decision")
    if isinstance(decision_meta, dict) and "mail_infra_hard_error" in decision_meta:
        hard_flag = decision_meta.get("mail_infra_hard_error")
        if isinstance(hard_flag, bool):
            return hard_flag
        if isinstance(hard_flag, (int, float)):
            return bool(hard_flag)
        if isinstance(hard_flag, str):
            normalized = hard_flag.strip().lower()
            if normalized in {"1", "true", "yes", "y"}:
                return True
            if normalized in {"0", "false", "no", "n", ""}:
                return False
    mail_meta = result_meta.get("mail")
    if not isinstance(mail_meta, dict):
        return False
    providers = mail_meta.get("providers")
    if not isinstance(providers, dict):
        return False

    for provider_meta in providers.values():
        if not isinstance(provider_meta, dict):
            continue
        provider_status = str(provider_meta.get("status") or "").strip().lower()
        if provider_status in {"infra_error", "transient_error"}:
            return True
        query_attempts = provider_meta.get("query_attempts")
        if not isinstance(query_attempts, list):
            continue
        for attempt in query_attempts:
            if not isinstance(attempt, dict):
                continue
            attempt_status = str(attempt.get("status") or "").strip().lower()
            if attempt_status in {"infra_error", "transient_error"}:
                return True
            error_text = str(attempt.get("error") or "").strip().lower()
            if any(
                token in error_text
                for token in (
                    "502 bad gateway",
                    "503 service unavailable",
                    "504 gateway timeout",
                    "timed out",
                    "timeout",
                    "connection refused",
                    "temporarily unavailable",
                )
            ):
                return True
    return False


def _should_retry_ingestion_before_research(
    *,
    ingestion_status: str,
    ingestion_attempt: int,
    required_ingestion_attempts: int,
    skip_research: bool,
    invoice_found: bool,
    retryable_infra_error: bool,
) -> bool:
    if skip_research or invoice_found:
        return False
    if ingestion_attempt >= required_ingestion_attempts:
        return False
    return retryable_infra_error or ingestion_status in {
        "no_match",
        "infra_error",
        "transient_error",
        "failed",
        "invalid_response",
    }


def _extract_research_auth_handoff_signal(
    research_result: Dict[str, Any],
) -> tuple[bool, Optional[str], Optional[str]]:
    """Detect definitive auth-wall failures from browser research result payloads."""
    if not isinstance(research_result, dict):
        return False, None, None

    if research_result.get("needs_reauth"):
        blocked = (
            str(research_result.get("blocked_reason") or "").strip().lower()
            if isinstance(research_result.get("blocked_reason"), str)
            else None
        )
        if blocked not in AUTH_WALL_BLOCK_REASONS:
            blocked = _classify_auth_failure_reason(
                str(research_result.get("reason") or research_result.get("error") or "")
            ) or "login_wall"
        reason = str(
            research_result.get("error")
            or research_result.get("reason")
            or research_result.get("message")
            or "auth_failure_detected"
        )
        return True, blocked, reason

    reason_text = str(
        research_result.get("error")
        or research_result.get("reason")
        or research_result.get("message")
        or ""
    ).strip()
    output_text = str(research_result.get("output") or "").strip()
    history_steps = research_result.get("history")
    history_text = ""
    if isinstance(history_steps, list):
        history_text = " ".join(
            str(step.get("description") or "")
            for step in history_steps
            if isinstance(step, dict)
        ).strip()

    joined_signal = " ".join(part for part in (reason_text, output_text, history_text) if part).strip()
    inferred = _classify_auth_failure_reason(joined_signal)
    if inferred not in AUTH_WALL_BLOCK_REASONS:
        return False, None, None

    # For success=True runs, only escalate when the output explicitly indicates failure.
    if research_result.get("success") is not False:
        lowered = joined_signal.lower()
        hard_failure_markers = (
            "failed - authentication",
            "authentication blocked",
            "unable to access gmail",
            "cannot access gmail",
            "couldn't sign you in",
            "could not sign you in",
            "this browser or app may not be secure",
            "wrong password",
            "security challenge",
            "no invoice search could be performed",
            "blocked by google",
        )
        if not any(marker in lowered for marker in hard_failure_markers):
            return False, None, None

    reason = reason_text or output_text or history_text or "auth_failure_detected"
    return True, inferred, reason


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
                            created_by=CHOREO_WORKER_ID,
                            reason="choreo_orchestration",
                        )
                    await ds.append_event(
                        db,
                        session_id=session_id,
                        fork_id=fork.id,
                        event_type=event_type,
                        actor_type="worker",
                        actor_id=CHOREO_WORKER_ID,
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


def _merge_ingestion_aggregation(
    aggregated: Dict[str, Any],
    ingestion_aggregated: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    if not isinstance(aggregated, dict):
        aggregated = {}
    if not isinstance(ingestion_aggregated, dict):
        return aggregated

    merged = dict(aggregated)
    merged["invoice_found"] = bool(aggregated.get("invoice_found") or ingestion_aggregated.get("invoice_found"))
    merged["context_found"] = bool(aggregated.get("context_found") or ingestion_aggregated.get("context_found"))
    merged["calendar_event_found"] = bool(aggregated.get("calendar_event_found") or ingestion_aggregated.get("calendar_event_found"))

    if not merged.get("invoice_details") and ingestion_aggregated.get("invoice_details"):
        merged["invoice_details"] = ingestion_aggregated.get("invoice_details")
    if not merged.get("context_details") and ingestion_aggregated.get("context_details"):
        merged["context_details"] = ingestion_aggregated.get("context_details")

    merged_tags = set()
    for tag in aggregated.get("suggested_tags") or []:
        if isinstance(tag, str):
            merged_tags.add(tag)
    for tag in ingestion_aggregated.get("suggested_tags") or []:
        if isinstance(tag, str):
            merged_tags.add(tag)
    if merged_tags:
        merged["suggested_tags"] = sorted(merged_tags)

    try:
        research_conf = float(aggregated.get("overall_confidence") or aggregated.get("confidence") or 0.0)
    except Exception:
        research_conf = 0.0
    try:
        ingestion_conf = float(
            ingestion_aggregated.get("overall_confidence")
            or ingestion_aggregated.get("confidence")
            or 0.0
        )
    except Exception:
        ingestion_conf = 0.0

    boosted = max(research_conf, ingestion_conf)
    if research_conf > 0 and ingestion_conf > 0:
        boosted = max(boosted, min(0.98, research_conf + 0.05))
    merged["overall_confidence"] = round(max(0.0, min(1.0, boosted)), 2)

    if not merged.get("match_quality") and ingestion_aggregated.get("match_quality"):
        merged["match_quality"] = ingestion_aggregated.get("match_quality")
    if not merged.get("match_reason") and ingestion_aggregated.get("match_reason"):
        merged["match_reason"] = ingestion_aggregated.get("match_reason")
    if not merged.get("candidate_amounts") and ingestion_aggregated.get("candidate_amounts"):
        merged["candidate_amounts"] = ingestion_aggregated.get("candidate_amounts")

    merged["source"] = "research_plus_ingestion"
    return merged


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


async def _run_bank_transaction_pipeline(ctx, step, *, trigger_kind: str):
    """
    Durable function for bank-transaction ingestion/research.

    Each step is checkpointed - if the worker crashes, it resumes from
    the last successful step.
    """
    task_id = ctx.data.get("task_id")
    business_profile_id = ctx.data.get("business_profile_id")
    requested_task_id = task_id
    leased_task_id: Optional[str] = None
    current_step: Optional[str] = None

    logger.info("Starting %s pipeline for bank transaction task %s", trigger_kind, task_id)

    heartbeat_task: Optional[asyncio.Task] = None
    try:
        # Step 1: Load task from database (marks as LEASED)
        current_step = "load-task"
        async def _load_and_capture():
            nonlocal leased_task_id
            # Keep retries bound to the same task_id. Cross-task fallback can
            # burn attempts on unrelated tasks when multiple runs are active.
            loaded = await _load_task(task_id, allow_fallback=not bool(task_id))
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

        # Start lease heartbeat while executing
        heartbeat_task = _start_task_lease_heartbeat(task_id, CHOREO_WORKER_ID)

        # Trace: task leased
        await _emit_trace(task_id, ds.DurableSessionEventTypes.TASK_LEASED, {
            "worker_id": CHOREO_WORKER_ID,
            "attempt": task_data.get("attempt_count", 1),
        })

        # Step 2: Ingestion agent lane (mailcli/accountingcli/doccli context)
        current_step = "ingestion"
        await _emit_trace(task_id, ds.DurableSessionEventTypes.STEP_STARTED, {
            "step_name": "ingestion",
            "description": "Ingestion started",
        })
        ingestion_result = await _run_step(
            step,
            current_step,
            lambda: _run_ingestion_step(task_id, business_profile_id),
            timeout=STEP_TIMEOUTS["ingestion"],
        )
        if not isinstance(ingestion_result, dict):
            ingestion_result = {}
        ingestion_meta = ingestion_result.get("result_meta") if isinstance(ingestion_result.get("result_meta"), dict) else {}
        ingestion_aggregated = ingestion_result.get("aggregated_result") if isinstance(ingestion_result.get("aggregated_result"), dict) else None
        ingestion_confidence = float(ingestion_result.get("confidence_score") or 0.0)
        ingestion_status = str(ingestion_result.get("status") or "").strip().lower()
        try:
            ingestion_attempt = int(ingestion_result.get("ingestion_attempt") or 1)
        except (TypeError, ValueError):
            ingestion_attempt = 1
        ingestion_attempt = max(1, ingestion_attempt)
        try:
            required_ingestion_attempts = int(
                ingestion_result.get("ingestion_required_attempts_before_research")
                or INGESTION_MAX_RUN_ATTEMPTS_BEFORE_RESEARCH
            )
        except (TypeError, ValueError):
            required_ingestion_attempts = INGESTION_MAX_RUN_ATTEMPTS_BEFORE_RESEARCH
        required_ingestion_attempts = max(1, required_ingestion_attempts)
        ingestion_invoice_found = bool(ingestion_result.get("invoice_found"))
        ingestion_invoice_extracted = bool(ingestion_result.get("invoice_extracted"))
        skip_research = bool(ingestion_result.get("skip_research"))
        mail_providers = ingestion_meta.get("mail", {}).get("providers", {}) if isinstance(ingestion_meta.get("mail"), dict) else {}
        mail_matches = 0
        mail_attachments = 0
        if isinstance(mail_providers, dict):
            for provider_meta in mail_providers.values():
                if not isinstance(provider_meta, dict):
                    continue
                try:
                    mail_matches += int(provider_meta.get("matches") or 0)
                except (TypeError, ValueError):
                    pass
                try:
                    mail_attachments += int(provider_meta.get("attachments") or 0)
                except (TypeError, ValueError):
                    pass
        accounting_meta = ingestion_meta.get("accounting") if isinstance(ingestion_meta.get("accounting"), dict) else {}
        decision_meta = ingestion_meta.get("decision") if isinstance(ingestion_meta.get("decision"), dict) else {}
        if isinstance(ingestion_result.get("task_extracted_data"), dict):
            task_data["extracted_data"] = ingestion_result["task_extracted_data"]
            task_data["amount"] = (task_data["extracted_data"] or {}).get("amount", task_data.get("amount"))
            task_data["category"] = (task_data["extracted_data"] or {}).get("category", task_data.get("category"))

        ingestion_retryable_infra = _is_ingestion_retryable_infra_error(ingestion_result)
        ingestion_retry_pending = _should_retry_ingestion_before_research(
            ingestion_status=ingestion_status,
            ingestion_attempt=ingestion_attempt,
            required_ingestion_attempts=required_ingestion_attempts,
            skip_research=skip_research,
            invoice_found=ingestion_invoice_found,
            retryable_infra_error=ingestion_retryable_infra,
        )
        if ingestion_retry_pending:
            backoff_seconds = round(
                INGESTION_RETRY_BACKOFF_BASE_SECONDS * (2 ** max(0, ingestion_attempt - 1)),
                2,
            )
            retry_reason = str(
                decision_meta.get("decision_reason")
                or ingestion_result.get("error")
                or ingestion_status
                or "ingestion_retry_pending"
            ).strip()
            await _emit_trace(task_id, ds.DurableSessionEventTypes.STEP_SKIPPED, {
                "step_name": "browser-research",
                "reason": "ingestion_retry_pending",
                "ingestion_status": ingestion_status or "unknown",
                "ingestion_attempt": ingestion_attempt,
                "ingestion_required_attempts": required_ingestion_attempts,
                "backoff_seconds": backoff_seconds,
            })
            logger.warning(
                "Task %s: ingestion attempt %s/%s incomplete (status=%s, reason=%s) — retrying before browser research",
                task_id,
                ingestion_attempt,
                required_ingestion_attempts,
                ingestion_status or "unknown",
                retry_reason,
            )
            raise RuntimeError(
                f"Task {task_id}: ingestion retry pending {ingestion_attempt}/{required_ingestion_attempts} "
                f"(status={ingestion_status or 'unknown'}, backoff={backoff_seconds}s, reason={retry_reason[:140]})"
            )

        await _emit_trace(task_id, ds.DurableSessionEventTypes.STEP_COMPLETED, {
            "step_name": "ingestion",
            "description": "Ingestion completed",
            "skipped": False,
            "result": {
                "status": ingestion_result.get("status"),
                "ingestion_attempt": ingestion_attempt,
                "required_ingestion_attempts": required_ingestion_attempts,
                "invoice_found": ingestion_invoice_found,
                "invoice_extracted": ingestion_invoice_extracted,
                "skip_research": skip_research,
                "confidence": ingestion_confidence,
                "decision_reason": decision_meta.get("decision_reason"),
                "accounting_provider": accounting_meta.get("provider"),
                "accounting_matched": bool(accounting_meta.get("matched")),
                "mail_matches": mail_matches,
                "mail_attachments": mail_attachments,
            },
        })
        await _emit_trace(task_id, ds.DurableSessionEventTypes.CONFIDENCE_COMPUTED, {
            "confidence": ingestion_confidence,
            "invoice_found": ingestion_invoice_found,
            "source": "ingestion_agent",
        })

        ingestion_requires_handoff, ingestion_blocked_reason, ingestion_handoff_reason = _extract_ingestion_auth_handoff_signal(
            ingestion_result
        )
        if ingestion_requires_handoff:
            handoff_reason = ingestion_handoff_reason or "ingestion_auth_required"
            terminalized = await _handle_auth_wall_retry_policy(
                task_id=task_id,
                reason=handoff_reason,
                blocked_reason=ingestion_blocked_reason,
                attempt_count=task_data.get("attempt_count"),
                run_id=getattr(ctx, "run_id", None),
            )
            await _emit_trace(task_id, ds.DurableSessionEventTypes.CONTEXT_NEEDS_REAUTH, {
                "reason": handoff_reason,
                "task_id": task_id,
                "attempt_count": task_data.get("attempt_count"),
                "retry_exhausted": terminalized,
                "source": "ingestion_worker",
            })
            if terminalized:
                logger.warning(
                    "Task %s: ingestion auth wall terminalized to needs_context (blocked_reason=%s)",
                    task_id,
                    ingestion_blocked_reason or "login_wall",
                )
                return {
                    "task_id": task_id,
                    "outcome": "needs_reauth",
                    "retry_exhausted": True,
                    "source": "ingestion_worker",
                }

            logger.warning(
                "Task %s: ingestion auth wall detected — raising for choreo retry with refreshed context",
                task_id,
            )
            raise RuntimeError(f"Task {task_id}: ingestion auth failure detected — retry after context refresh")

        # If ingestion found + extracted a strong invoice signal, bypass browser research.
        if skip_research:
            aggregated_from_ingestion = ingestion_aggregated
            if not isinstance(aggregated_from_ingestion, dict):
                aggregated_from_ingestion = {
                    "overall_confidence": ingestion_confidence,
                    "invoice_found": ingestion_invoice_found,
                    "context_found": bool((ingestion_meta.get("accounting") or {}).get("matched")) if isinstance(ingestion_meta.get("accounting"), dict) else False,
                    "calendar_event_found": False,
                    "invoice_details": (task_data.get("extracted_data") or {}).get("invoice_details") if isinstance(task_data.get("extracted_data"), dict) else None,
                    "context_details": None,
                    "event_details": None,
                    "suggested_tags": ["invoice_found", "auto_matched"],
                    "all_results": [],
                    "match_quality": "exact",
                    "match_reason": "ingestion_skip_research",
                    "candidate_amounts": [],
                    "source": "ingestion_agent",
                }
            current_step = "finish-research"
            await _run_step(
                step,
                current_step,
                lambda: _finish_and_graduate(
                    task_id,
                    aggregated_from_ingestion,
                    ingestion_confidence,
                    {},
                    business_profile_id,
                ),
                timeout=STEP_TIMEOUTS["finish-research"],
            )
            await _emit_trace(task_id, ds.DurableSessionEventTypes.GRADUATION_COMPLETED, {
                "confidence": ingestion_confidence,
                "outcome": "graduated",
                "source": "ingestion_agent",
                "skip_research": True,
            })
            logger.info(
                "Task %s graduated directly from ingestion (confidence=%.2f, invoice_extracted=%s)",
                task_id,
                ingestion_confidence,
                ingestion_invoice_extracted,
            )
            return {
                "task_id": task_id,
                "outcome": "graduated",
                "source": "ingestion_agent",
                "confidence": ingestion_confidence,
                "skipped_research": True,
                "steps_completed": step.get_completed_steps(),
            }

        # Step 3: Execute browser research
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
            reauth_blocked_reason = (
                str(research_result.get("blocked_reason") or "").strip().lower()
                if isinstance(research_result.get("blocked_reason"), str)
                else None
            )
            terminalized = await _handle_auth_wall_retry_policy(
                task_id=task_id,
                reason=reauth_reason,
                blocked_reason=reauth_blocked_reason,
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

        # Step 4: Capture recording URL (if available)
        current_step = "capture-recording"
        recording_data = await _run_step(
            step,
            current_step,
            lambda: _capture_recording(research_result),
            timeout=STEP_TIMEOUTS["capture-recording"],
        )

        # Step 5: Aggregate research results
        current_step = "aggregate-results"
        aggregated = await _run_step(
            step,
            current_step,
            lambda: _aggregate_results(task_data, research_result),
            timeout=STEP_TIMEOUTS["aggregate-results"],
        )
        if ingestion_aggregated:
            aggregated = _merge_ingestion_aggregation(aggregated, ingestion_aggregated)

        # Trace: EXTRACTION_COMPUTED (matches legacy _finish_research)
        await _emit_trace(task_id, ds.DurableSessionEventTypes.EXTRACTION_COMPUTED, {
            "research_results": aggregated,
        })

        # Trace: per-step STEP_COMPLETED / STEP_SKIPPED (derived from aggregated evidence)
        # STEP_FAILED is never emitted here — only on total execution failure (line 321)
        await _emit_per_step_traces(task_id, research_result, aggregated)

        # Step 6: Compute confidence score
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

        # Step 7: Store browserExecution artifacts for timeline (like legacy worker)
        current_step = "store-artifacts"
        await _run_step(
            step,
            current_step,
            lambda: _store_browser_execution_artifacts(
                task_id, research_result, recording_data, confidence
            ),
            timeout=STEP_TIMEOUTS["store-artifacts"],
        )

        # Step 8: Graduate or return to pending based on output quality.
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
        if heartbeat_task:
            heartbeat_task.cancel()
            try:
                await heartbeat_task
            except asyncio.CancelledError:
                pass


@choreo.function(
    "ingest-bank-transaction",
    trigger="bank_transaction.ingestion_needed",
    retries=settings.CHOREO_RESEARCH_RETRIES,
    timeout=600,
    concurrency=settings.CHOREO_RESEARCH_CONCURRENCY,
)
async def ingest_bank_transaction(ctx, step):
    """Durable entrypoint for ingestion-first bank-transaction runs."""
    return await _run_bank_transaction_pipeline(ctx, step, trigger_kind="ingestion")


@choreo.function(
    "research-bank-transaction",
    trigger="bank_transaction.research_needed",
    retries=settings.CHOREO_RESEARCH_RETRIES,
    timeout=600,  # 10 minutes for browser research
    concurrency=settings.CHOREO_RESEARCH_CONCURRENCY,
)
async def research_bank_transaction(ctx, step):
    """Durable entrypoint for bank-transaction research/resume runs."""
    return await _run_bank_transaction_pipeline(ctx, step, trigger_kind="research")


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
    reconciliation_id = await _run_step(
        step,
        "create-reconciliation",
        lambda: _create_reconciliation_task(
            source_task_id,
            ctx.data.get("business_profile_id"),
            research_results,
            ctx.data.get("confidence_score"),
            ctx.data.get("recording_url"),
        ),
    )

    # Step 2: Notify relevant parties
    await _run_step(
        step,
        "notify",
        lambda: _notify_reconciliation_ready(reconciliation_id),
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
                        _task_not_marked_skip_research_clause(),
                        ~_active_ingestion_run_exists_clause(now),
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
                        _task_not_marked_skip_research_clause(),
                        ~_active_ingestion_run_exists_clause(now),
                    )
                )
            )

            requested_task_uuid: UUID | None = None
            if task_id:
                try:
                    requested_task_uuid = UUID(str(task_id))
                except Exception:
                    logger.warning("Invalid requested task_id for lease claim: %s", task_id)
                    if not allow_fallback:
                        await db.commit()
                        return None

            task = None
            if requested_task_uuid is not None:
                requested_result = await db.execute(
                    base_query
                    .where(Task.id == requested_task_uuid)
                    .with_for_update(skip_locked=True)
                    .limit(1)
                )
                task = requested_result.scalar_one_or_none()
                if task is None and not allow_fallback:
                    # Strict mode keeps retries/task-runs isolated so one
                    # failing run cannot consume attempts on other tasks.
                    logger.debug("Requested task %s not eligible for strict lease claim", task_id)
                    await db.commit()
                    return None

            if task is None:
                # Queue fallback mode is only used for generic wake-up runs
                # where no specific task_id is provided.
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
            extracted = task.extracted_data if isinstance(task.extracted_data, dict) else {}
            skip_research_flag = _is_truthy_flag(extracted.get("ingestion_skip_research"))

            # Keep task-level retry budget aligned with ingestion retry policy.
            # Without this, queue cleanup can terminalize tasks at max_attempts=3
            # while ingestion still expects retries up to INGESTION_MAX_RUN_ATTEMPTS_BEFORE_RESEARCH.
            if not skip_research_flag:
                required_budget = max(1, int(INGESTION_MAX_RUN_ATTEMPTS_BEFORE_RESEARCH or 1))
                current_budget = max(0, int(task.max_attempts or 0))
                if current_budget < required_budget:
                    task.max_attempts = required_budget
                    logger.info(
                        "Task %s retry budget raised for ingestion policy: %s -> %s",
                        task.id,
                        current_budget,
                        required_budget,
                    )

            task.status = TaskStatus.LEASED.value
            task.execution_mode = "browser"
            task.lease_id = new_lease_id
            task.leased_by = CHOREO_WORKER_ID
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
                        normalized_cookies = normalize_cookies_for_playwright(
                            stored.cookies if isinstance(stored.cookies, list) else []
                        )
                        task_result["_browser_ctx"] = {
                            "cookies": normalized_cookies,
                            "local_storage": [],
                            "extension_context": {},
                        }
                        logger.info(
                            f"Task {task.id}: pre-fetched browser context "
                            f"({len(normalized_cookies)} cookies, {age_seconds:.0f}s old)"
                        )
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
                normalized_cookies = normalize_cookies_for_playwright(
                    stored.cookies if isinstance(stored.cookies, list) else []
                )
                return {
                    "cookies": normalized_cookies,
                    "local_storage": [],
                    "extension_context": {},
                    "stored_context_id": str(stored.id),
                    "context_age_seconds": int(age_seconds),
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
                    cookies = normalize_cookies_for_playwright(
                        decrypted if isinstance(decrypted, list) else []
                    )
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
                                cookies = normalize_cookies_for_playwright(
                                    parsed if isinstance(parsed, list) else []
                                )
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


def _extract_local_storage_from_origins(origins: Any) -> list[dict[str, Any]]:
    """Convert Playwright storage_state origins into browser_use local_storage format."""
    out: list[dict[str, Any]] = []
    if not isinstance(origins, list):
        return out

    for origin_entry in origins:
        if not isinstance(origin_entry, dict):
            continue
        origin = str(origin_entry.get("origin") or "").strip()
        if not origin:
            continue
        kv: dict[str, Any] = {}
        for item in origin_entry.get("localStorage") or []:
            if not isinstance(item, dict):
                continue
            key = item.get("name")
            if key is None:
                continue
            kv[str(key)] = str(item.get("value") or "")
        out.append({"origin": origin, "data": kv})
    return out


def _build_origins_from_local_storage(local_storage: Any) -> list[dict[str, Any]]:
    """Convert browser_use local_storage format into Playwright storage_state origins."""
    origins: list[dict[str, Any]] = []
    if not isinstance(local_storage, list):
        return origins

    for entry in local_storage:
        if not isinstance(entry, dict):
            continue
        origin = str(entry.get("origin") or "").strip()
        if not origin:
            continue
        data = entry.get("data") or {}
        if not isinstance(data, dict):
            continue
        ls_items: list[dict[str, str]] = []
        for k, v in data.items():
            key = str(k).strip()
            if not key:
                continue
            ls_items.append({"name": key, "value": str(v or "")})
        origins.append({"origin": origin, "localStorage": ls_items})
    return origins


async def _probe_research_auth_state(
    *,
    task_id: Optional[str],
    storage_state: Dict[str, Any],
    provider: str,
) -> Dict[str, Any]:
    """LLM-free auth probe against research-browser-service /probe-auth."""
    service_url = str(getattr(settings, "RESEARCH_BROWSER_SERVICE_URL", "") or "").strip()
    if not service_url:
        return {
            "authenticated": False,
            "blocked_reason": None,
            "final_url": None,
            "message": "research_browser_service_unconfigured",
        }

    timeout_s = float(getattr(settings, "BOOKKEEPER_AUTH_PROBE_TIMEOUT_SECONDS", 20.0) or 20.0)
    provider_key = str(provider or "google").strip().lower()
    if provider_key not in {"xero", "google"}:
        provider_key = "google"
    try:
        async with httpx.AsyncClient(timeout=timeout_s) as client:
            resp = await client.post(
                f"{service_url.rstrip('/')}/probe-auth",
                json={
                    "provider": provider_key,
                    "task_id": task_id,
                    "storage_state": storage_state,
                },
            )
            resp.raise_for_status()
            payload = resp.json() if resp.content else {}
            if not isinstance(payload, dict):
                payload = {}
            return {
                "authenticated": bool(payload.get("authenticated")),
                "blocked_reason": payload.get("blocked_reason"),
                "final_url": payload.get("final_url"),
                "message": payload.get("message"),
            }
    except Exception as exc:
        logger.warning("Task %s: research auth probe failed: %s", task_id, exc)
        return {
            "authenticated": False,
            "blocked_reason": None,
            "final_url": None,
            "message": str(exc),
        }


async def _persist_task_auth_diagnostics(
    task_id: str,
    diagnostics: Dict[str, Any],
) -> None:
    """Persist additive auth diagnostics for execution detail surfaces."""
    from sqlalchemy import select

    async with get_async_session() as db:
        res = await db.execute(select(Task).where(Task.id == UUID(task_id)))
        task = res.scalar_one_or_none()
        if not task:
            return
        existing = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
        existing.update(diagnostics)
        task.extracted_data = existing
        await db.commit()


async def _execute_browser_research(task_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Execute browser-based research for the task using dedicated research-browser-service.

    Builds research prompt from database prompts and uses browser auth context
    from StoredBrowserContext (fast) or BrowserContextRequest (encrypted polling).
    """
    from app.services.browser_use import browser_use_service
    from app.services.research_prompts import get_research_prompts_async

    task_id = task_data.get("id")
    task_type = str(task_data.get("task_type") or "").strip().lower()
    extracted_data = task_data.get("extracted_data", {})
    business_profile_id = task_data.get("business_profile_id")
    auth_mode = _get_auth_mode()
    auth_handoff_source = "cookies_only"
    takeover_storage_state_used = False
    takeover_origins: list[dict[str, Any]] = []
    context_freshness_seconds: Optional[int] = None
    managed_auth_provider = _infer_managed_auth_provider(
        task_type=task_type,
        existing_data=extracted_data if isinstance(extracted_data, dict) else {},
        blocked_reason=None,
        reason=None,
        probe_final_url=None,
    )

    # Prefer one-shot takeover storage_state when available/fresh.
    takeover_storage_state = extracted_data.get("research_takeover_storage_state") if isinstance(extracted_data, dict) else None
    takeover_storage_state_at = extracted_data.get("research_takeover_storage_state_at") if isinstance(extracted_data, dict) else None

    browser_ctx = task_data.get("_browser_ctx")
    cookies: list[dict[str, Any]] = []
    local_storage: list[dict[str, Any]] = []
    extension_context: dict[str, Any] = {}

    if isinstance(takeover_storage_state, dict):
        takeover_fresh = True
        if isinstance(takeover_storage_state_at, str) and takeover_storage_state_at:
            try:
                takeover_age_s = (datetime.utcnow() - datetime.fromisoformat(takeover_storage_state_at)).total_seconds()
                takeover_ttl_s = int(getattr(settings, "BOOKKEEPER_AUTH_PROBE_TTL_SECONDS", 300) or 300)
                takeover_fresh = takeover_age_s <= max(30, takeover_ttl_s)
            except (TypeError, ValueError):
                takeover_fresh = True
        if takeover_fresh:
            raw_cookies = takeover_storage_state.get("cookies")
            raw_origins = takeover_storage_state.get("origins")
            if isinstance(raw_cookies, list):
                cookies = normalize_cookies_for_playwright(raw_cookies)
            local_storage = _extract_local_storage_from_origins(raw_origins)
            if isinstance(raw_origins, list):
                takeover_origins = [dict(o) for o in raw_origins if isinstance(o, dict)]
            if cookies:
                auth_handoff_source = "storage_state"
                takeover_storage_state_used = True
                logger.info(
                    "Task %s: using one-shot research takeover storage_state (%s cookies, %s origins)",
                    task_id,
                    len(cookies),
                    len(raw_origins) if isinstance(raw_origins, list) else 0,
                )

    if not cookies:
        # Use pre-fetched browser context from _load_task (saves DB session)
        if not browser_ctx:
            # Fallback: fetch from DB (shouldn't happen normally)
            browser_ctx = await _get_browser_context(task_data)
        cookies = normalize_cookies_for_playwright(browser_ctx.get("cookies", []))
        local_storage = browser_ctx.get("local_storage", [])
        extension_context = browser_ctx.get("extension_context", {})
        freshness_raw = browser_ctx.get("context_age_seconds")
        if isinstance(freshness_raw, (int, float)):
            context_freshness_seconds = int(freshness_raw)

    if not cookies:
        logger.warning(f"Task {task_id}: no auth cookies available — browser research may fail")

    reauth_requested_at = _resolve_reauth_requested_at(extracted_data if isinstance(extracted_data, dict) else {})
    auth_probe_at: Optional[str] = None
    auth_probe_final_url: Optional[str] = None
    auth_probe_blocked_reason: Optional[str] = None
    auth_probe_message: Optional[str] = None
    auth_state = "unknown"
    auth_profile_state = "unknown"
    requires_handoff = False

    # Session-only Gmail policy is fail-closed even before probe:
    # if we have no cookies, do not let the browser agent attempt login.
    if auth_mode == "session_only" and managed_auth_provider == "google" and not cookies:
        auth_state = "unauthenticated"
        auth_profile_state = "blocked"
        auth_probe_blocked_reason = "login_wall"
        auth_probe_message = "missing_auth_cookies"
        auth_probe_at = _now_iso()
        requires_handoff = True

    # Mirror bookkeeper auth lifecycle: deterministic auth probe before browser-use execution.
    probe_origins = takeover_origins or _build_origins_from_local_storage(local_storage)
    storage_state_for_probe = {
        "cookies": cookies if isinstance(cookies, list) else [],
        "origins": probe_origins if isinstance(probe_origins, list) else [],
    }
    if cookies:
        skip_probe = False
        pt_takeover_at = (
            extracted_data.get("takeover_completed_at")
            if isinstance(extracted_data, dict)
            else None
        )
        if isinstance(pt_takeover_at, str) and pt_takeover_at and auth_handoff_source == "storage_state":
            try:
                grace_s = int(getattr(settings, "BOOKKEEPER_POST_TAKEOVER_GRACE_SECONDS", 90) or 90)
                since_takeover = (datetime.utcnow() - datetime.fromisoformat(pt_takeover_at)).total_seconds()
                if since_takeover <= grace_s:
                    skip_probe = True
                    auth_state = "authenticated"
                    auth_profile_state = "unknown"
                    await _emit_trace(
                        task_id,
                        ds.DurableSessionEventTypes.AUTH_PREFLIGHT_OK,
                        {
                            "auth_state": auth_state,
                            "auth_mode": auth_mode,
                            "probe_final_url": None,
                            "post_takeover_skip": True,
                            "seconds_since_takeover": round(since_takeover, 1),
                        },
                    )
            except (TypeError, ValueError):
                pass

        if not skip_probe:
            probe = await _probe_research_auth_state(
                task_id=str(task_id) if task_id else None,
                storage_state=storage_state_for_probe,
                provider=managed_auth_provider,
            )
            auth_probe_at = _now_iso()
            auth_probe_final_url = str(probe.get("final_url") or "").strip() or None
            auth_probe_blocked_reason = str(probe.get("blocked_reason") or "").strip() or None
            auth_probe_message = str(probe.get("message") or "").strip() or None
            probe_authenticated = bool(probe.get("authenticated"))
            auth_profile_state = _compute_auth_profile_state(
                probe_authenticated=probe_authenticated,
                probe_blocked_reason=auth_probe_blocked_reason,
                probe_error=auth_probe_message if not probe_authenticated else None,
            )

            (
                auth_state,
                requires_handoff,
                classified_blocked_reason,
            ) = _classify_research_probe_result(
                probe_authenticated=probe_authenticated,
                probe_blocked_reason=auth_probe_blocked_reason,
                probe_final_url=auth_probe_final_url,
                probe_message=auth_probe_message,
                auth_mode=auth_mode,
                managed_auth_provider=managed_auth_provider,
            )
            if classified_blocked_reason:
                auth_probe_blocked_reason = classified_blocked_reason
            managed_auth_provider = _infer_managed_auth_provider(
                task_type=task_type,
                existing_data=extracted_data if isinstance(extracted_data, dict) else {},
                blocked_reason=auth_probe_blocked_reason,
                reason=auth_probe_message,
                probe_final_url=auth_probe_final_url,
            )

            if auth_state == "authenticated":
                await _emit_trace(
                    task_id,
                    ds.DurableSessionEventTypes.AUTH_PREFLIGHT_OK,
                    {
                        "auth_state": auth_state,
                        "auth_mode": auth_mode,
                        "probe_final_url": auth_probe_final_url,
                        "auth_profile_state": auth_profile_state,
                    },
                )
            elif requires_handoff:
                await _emit_trace(
                    task_id,
                    ds.DurableSessionEventTypes.AUTH_PROBE_UNAUTHENTICATED,
                    {
                        "auth_state": auth_state,
                        "auth_mode": auth_mode,
                        "blocked_reason": auth_probe_blocked_reason,
                        "probe_final_url": auth_probe_final_url,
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
                        "probe_message": auth_probe_message,
                        "probe_final_url": auth_probe_final_url,
                        "auth_profile_state": auth_profile_state,
                    },
                )

    diagnostics: Dict[str, Any] = {
        "auth_state": auth_state,
        "auth_policy": auth_mode,
        "auth_profile_state": auth_profile_state,
        "research_auth_handoff_source": auth_handoff_source,
        "managed_auth_provider": managed_auth_provider,
    }
    if isinstance(context_freshness_seconds, int):
        diagnostics["context_freshness_seconds"] = context_freshness_seconds
    if isinstance(auth_probe_final_url, str) and auth_probe_final_url:
        diagnostics["auth_probe_final_url"] = auth_probe_final_url
    if isinstance(auth_probe_at, str) and auth_probe_at:
        diagnostics["auth_probe_at"] = auth_probe_at
    if auth_probe_at:
        diagnostics["auth_state_probe"] = {
            "authenticated": auth_state == "authenticated",
            "final_url": auth_probe_final_url,
            "blocked_reason": auth_probe_blocked_reason,
            "message": auth_probe_message,
            "ts": auth_probe_at,
        }
    if isinstance(browser_ctx, dict) and browser_ctx.get("context_request_id"):
        diagnostics["browser_context_request_id"] = str(browser_ctx.get("context_request_id"))
    if requires_handoff:
        diagnostics["reauth_requested_at"] = reauth_requested_at
        diagnostics["reauth_handoff_required"] = True
        diagnostics["blocked_reason"] = auth_probe_blocked_reason or "login_wall"
    elif auth_state == "authenticated":
        diagnostics["reauth_handoff_required"] = False
        diagnostics["blocked_reason"] = None
    if task_id:
        await _persist_task_auth_diagnostics(str(task_id), diagnostics)
    if isinstance(extracted_data, dict):
        extracted_data.update(diagnostics)
        task_data["extracted_data"] = extracted_data

    if requires_handoff:
        provider_label = "Xero" if managed_auth_provider == "xero" else "Google Gmail/Calendar"
        if business_profile_id:
            await _mark_stored_context_needs_refresh(
                business_profile_id,
                reason=f"auth_preflight: {(auth_probe_blocked_reason or 'login_wall')[:200]}",
            )
        return {
            "success": False,
            "needs_reauth": True,
            "reason": "auth_preflight_blocked",
            "error": f"Authentication required for {provider_label} context. Manual takeover is required.",
            "blocked_reason": auth_probe_blocked_reason or "login_wall",
            "auth_state": "unauthenticated",
            "context_freshness_seconds": context_freshness_seconds,
            "reauth_handoff_required": True,
            "auth_policy": auth_mode,
            "auth_probe_final_url": auth_probe_final_url,
            "auth_probe_at": auth_probe_at or reauth_requested_at,
            "auth_profile_state": auth_profile_state,
            "reauth_requested_at": reauth_requested_at,
            "research_auth_handoff_source": auth_handoff_source,
            "managed_auth_provider": managed_auth_provider,
        }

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

    auth_guardrails = ""
    if auth_mode == "session_only" and managed_auth_provider == "google":
        auth_guardrails = (
            "AUTHENTICATION GUARDRAILS (MANDATORY):\n"
            "- This is a session-only Google Gmail/Calendar run.\n"
            "- NEVER attempt to sign in, choose account, type email/password, type MFA/OTP, or submit auth forms.\n"
            "- NEVER request credentials or OTP via needs_input.\n"
            "- If any auth wall/challenge page appears (accounts.google.com, account chooser, verify it's you, 2FA), stop immediately and return EXACTLY this JSON (and nothing else):\n"
            "{\n"
            '  "needs_reauth": true,\n'
            '  "blocked_reason": "login_wall",\n'
            '  "reason": "auth_wall_detected",\n'
            '  "message": "Authentication required for Google Gmail/Calendar context. Manual takeover is required."\n'
            "}\n"
        )

    task_description = (
        f"{auth_guardrails}\n"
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
        if isinstance(result, dict):
            result.setdefault("auth_state", auth_state)
            result.setdefault("auth_policy", auth_mode)
            result.setdefault("auth_profile_state", auth_profile_state)
            if auth_probe_final_url:
                result.setdefault("auth_probe_final_url", auth_probe_final_url)
            if auth_probe_at:
                result.setdefault("auth_probe_at", auth_probe_at)
            if isinstance(context_freshness_seconds, int):
                result.setdefault("context_freshness_seconds", context_freshness_seconds)
            result.setdefault("research_auth_handoff_source", auth_handoff_source)
            result.setdefault("managed_auth_provider", managed_auth_provider)
            if result.get("needs_reauth"):
                needs_handoff, inferred_blocked_reason, inferred_reason = _extract_research_auth_handoff_signal(result)
                if needs_handoff:
                    result["blocked_reason"] = (
                        inferred_blocked_reason
                        or str(result.get("blocked_reason") or "").strip().lower()
                        or auth_probe_blocked_reason
                        or "login_wall"
                    )
                    reason_text = str(inferred_reason or result.get("reason") or "").strip()
                    if not reason_text or reason_text == "auth_failure_detected":
                        reason_text = str(result.get("message") or result.get("error") or "auth_failure_detected")
                    result["reason"] = reason_text[:500]
                result.setdefault("blocked_reason", auth_probe_blocked_reason or "login_wall")
                result.setdefault("reauth_handoff_required", True)
                result.setdefault("reauth_requested_at", reauth_requested_at)
                resolved_provider = _infer_managed_auth_provider(
                    task_type=task_type,
                    existing_data=extracted_data if isinstance(extracted_data, dict) else {},
                    blocked_reason=str(result.get("blocked_reason") or "").strip().lower() or None,
                    reason=str(result.get("reason") or result.get("error") or result.get("message") or ""),
                    probe_final_url=auth_probe_final_url,
                )
                result["managed_auth_provider"] = resolved_provider
            else:
                needs_handoff, blocked_reason, handoff_reason = _extract_research_auth_handoff_signal(result)
                if needs_handoff:
                    result["needs_reauth"] = True
                    result["blocked_reason"] = blocked_reason or auth_probe_blocked_reason or "login_wall"
                    result["reason"] = handoff_reason or result.get("reason") or "auth_failure_detected"
                    result.setdefault(
                        "message",
                        "Authentication required for Google Gmail/Calendar context. Manual takeover is required.",
                    )
                    result["reauth_handoff_required"] = True
                    result.setdefault("reauth_requested_at", reauth_requested_at)
                    logger.warning(
                        "Task %s: auth wall inferred from browser output (blocked_reason=%s)",
                        task_id,
                        result.get("blocked_reason"),
                    )
        # Check for auth failure in result (detect_auth_failure_in_result sets needs_reauth
        # in _execute_remote, but we also need to mark stored context for refresh here)
        if result and result.get("needs_reauth") and business_profile_id:
            logger.warning(f"Task {task_id}: auth failure in result — marking stored context for refresh")
            await _mark_stored_context_needs_refresh(
                business_profile_id,
                reason=f"auth_failure_in_result: {result.get('reason', 'unknown')[:200]}",
            )
        # If the browser agent failed (success: False), raise so the step is NOT persisted by
        # choreo. This prevents the "instant-retry loop" where a cached failure is replayed on
        # every retry attempt instead of re-running the browser agent fresh.
        # Exemptions:
        #   needs_input  — human-in-the-loop signal, not a terminal failure
        #   needs_reauth — handled downstream by _handle_auth_wall_retry_policy (which raises)
        if not result or (
            result.get("success") is False
            and not result.get("needs_input")
            and not result.get("needs_reauth")
        ):
            # If the agent produced structured JSON output, allow downstream validation to run.
            # Some browser-use versions stop without setting `is_done`, even when a final_result
            # is present.
            raw_output = (result or {}).get("output")
            if isinstance(raw_output, str) and _validate_output(raw_output):
                result["success"] = True
                result.setdefault("reason", "agent_not_done")
                result.setdefault("message", "Agent stopped early; output validated as structured JSON")
                return result

            reason = (result or {}).get("reason") or (result or {}).get("message") or "agent stopped"
            raise RuntimeError(f"Browser research failed for task {task_id}: {reason}")
        if (
            isinstance(result, dict)
            and result.get("success")
            and takeover_storage_state_used
            and isinstance(extracted_data, dict)
        ):
            try:
                from sqlalchemy import select

                async with get_async_session() as db:
                    task_res = await db.execute(select(Task).where(Task.id == UUID(str(task_id))))
                    task = task_res.scalar_one_or_none()
                    if task and isinstance(task.extracted_data, dict):
                        updated = dict(task.extracted_data)
                        updated.pop("research_takeover_storage_state", None)
                        updated.pop("research_takeover_storage_state_at", None)
                        updated["research_auth_handoff_source"] = "storage_state"
                        task.extracted_data = updated
                        await db.commit()
            except Exception:
                logger.exception("Task %s: failed to clear one-shot research takeover storage_state", task_id)
        return result
    except RuntimeError:
        raise
    except Exception as e:
        error_str = str(e).lower()
        blocked_reason = _classify_auth_failure_reason(error_str)
        if blocked_reason in AUTH_WALL_BLOCK_REASONS:
            provider_label = "Xero" if managed_auth_provider == "xero" else "Google Gmail/Calendar"
            logger.warning(
                "Task %s: auth failure detected via exception path (provider=%s blocked_reason=%s)",
                task_id,
                managed_auth_provider,
                blocked_reason,
            )
            if business_profile_id:
                await _mark_stored_context_needs_refresh(
                    business_profile_id,
                    reason=f"auth_exception:{blocked_reason}:{str(e)[:200]}",
                )
            return {
                "success": False,
                "needs_reauth": True,
                "reason": "auth_exception",
                "error": str(e),
                "message": f"Authentication required for {provider_label} context. Manual takeover is required.",
                "blocked_reason": blocked_reason,
                "auth_state": "unauthenticated",
                "context_freshness_seconds": context_freshness_seconds,
                "reauth_handoff_required": True,
                "auth_policy": auth_mode,
                "auth_probe_final_url": auth_probe_final_url,
                "auth_probe_at": auth_probe_at or reauth_requested_at,
                "auth_profile_state": auth_profile_state if auth_profile_state != "unknown" else "blocked",
                "reauth_requested_at": reauth_requested_at,
                "research_auth_handoff_source": auth_handoff_source,
                "managed_auth_provider": managed_auth_provider,
            }

        # Non-auth failures should still raise and follow normal retry/failure path.
        if business_profile_id and "auth" in error_str:
            await _mark_stored_context_needs_refresh(
                business_profile_id,
                reason=f"session_expired: {str(e)[:200]}",
            )
        logger.error(f"Browser research failed for task {task_id}: {e}")
        raise RuntimeError(f"Browser research failed for task {task_id}: {e}") from e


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
    needs_handoff, blocked_reason, handoff_reason = _extract_research_auth_handoff_signal(
        research_result if isinstance(research_result, dict) else {}
    )
    if needs_handoff and isinstance(research_result, dict):
        enriched = dict(research_result)
        enriched["needs_reauth"] = True
        enriched["blocked_reason"] = blocked_reason or "login_wall"
        enriched["reason"] = handoff_reason or enriched.get("reason") or "auth_failure_detected"
        enriched.setdefault(
            "message",
            "Authentication required for Google Gmail/Calendar context. Manual takeover is required.",
        )
        enriched["reauth_handoff_required"] = True
        return enriched

    raw_output = research_result.get("output") if research_result else None

    if _validate_output(raw_output):
        logger.info("Output validation passed — structured JSON with step keys")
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
        "AUTHENTICATION GUARDRAILS (MANDATORY):\n"
        "- This is a session-only Google Gmail/Calendar run.\n"
        "- NEVER attempt to sign in, choose account, type email/password, type MFA/OTP, or submit auth forms.\n"
        "- NEVER request credentials or OTP via needs_input.\n"
        "- If any auth wall/challenge page appears, stop immediately and return EXACTLY:\n"
        "{\n"
        '  "needs_reauth": true,\n'
        '  "blocked_reason": "login_wall",\n'
        '  "reason": "auth_wall_detected",\n'
        '  "message": "Authentication required for Google Gmail/Calendar context. Manual takeover is required."\n'
        "}\n\n"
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
            cookies=normalize_cookies_for_playwright(browser_ctx.get("cookies", [])),
            local_storage=browser_ctx.get("local_storage", []),
            extension_context=browser_ctx.get("extension_context", {}),
            task_id=task_id,
            record_session=True,
            attempt_count=(task_data.get("attempt_count", 1)),
            browser_service_url=settings.RESEARCH_BROWSER_SERVICE_URL or None,
        )

        retry_needs_handoff, retry_blocked_reason, retry_handoff_reason = _extract_research_auth_handoff_signal(
            retry_result if isinstance(retry_result, dict) else {}
        )
        if retry_needs_handoff and isinstance(retry_result, dict):
            retry_result["needs_reauth"] = True
            retry_result["blocked_reason"] = retry_blocked_reason or "login_wall"
            retry_result["reason"] = retry_handoff_reason or retry_result.get("reason") or "auth_failure_detected"
            retry_result.setdefault(
                "message",
                "Authentication required for Google Gmail/Calendar context. Manual takeover is required.",
            )
            retry_result["reauth_handoff_required"] = True
            logger.warning("Retry detected auth wall — returning needs_reauth without further validation")
            return retry_result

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
            "worker_id": CHOREO_WORKER_ID,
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
            "worker_id": CHOREO_WORKER_ID,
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
            "blocked_reason",
            "needs_context_reason",
        ):
            existing_data.pop(key, None)
        existing_data["research_results"] = aggregated
        existing_data["research_completed_at"] = datetime.utcnow().isoformat()
        existing_data["auth_state"] = "authenticated"
        existing_data["auth_profile_state"] = "healthy"
        existing_data["reauth_handoff_required"] = False
        task.extracted_data = existing_data
        task.confidence_score = round(max(0.0, min(1.0, float(confidence))) * 100, 2)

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
            existing_data["auth_state"] = "authenticated"
            existing_data["auth_profile_state"] = "healthy"
            existing_data["reauth_handoff_required"] = False
            task.extracted_data = existing_data
            task.confidence_score = round(max(0.0, min(1.0, float(confidence))) * 100, 2)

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
            if (task.attempt_count or 0) >= (task.max_attempts or 6):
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
        now = datetime.utcnow()
        result = await db.execute(
            select(Task).where(
                and_(
                    Task.id == UUID(task_id),
                    or_(
                        Task.status == TaskStatus.PENDING.value,
                        Task.status == TaskStatus.LEASED.value,
                    ),
                    Task.attempt_count >= Task.max_attempts,
                    ~_active_ingestion_run_exists_clause(now),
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
    blocked_reason: Optional[str],
    attempt_count: Optional[int],
    run_id: Optional[Any],
) -> bool:
    """Retry transient auth issues once, then mark task as explicit reauth-needed."""
    async with get_async_session() as db:
        from sqlalchemy import select, and_
        from app.models.browser_context import BrowserContextRequest, BrowserContextRequestStatus
        from app.services.browser_context_rules import get_required_storage_types
        from app.services.crypto import ContextCrypto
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
        managed_auth_provider = _infer_managed_auth_provider(
            task_type=str(task.task_type or "").strip().lower(),
            existing_data=existing_data,
            blocked_reason=blocked_reason,
            reason=reason,
            probe_final_url=str(existing_data.get("auth_probe_final_url") or "").strip() or None,
        )

        inferred_blocked_reason = _classify_auth_failure_reason(reason)
        normalized_blocked_reason = str(blocked_reason or inferred_blocked_reason or "").strip().lower()
        definitive_auth_wall = normalized_blocked_reason in AUTH_WALL_BLOCK_REASONS
        retry_exhausted = definitive_auth_wall or retry_count >= 2
        if normalized_blocked_reason in AUTH_WALL_BLOCK_REASONS:
            existing_data["blocked_reason"] = normalized_blocked_reason
        existing_data["managed_auth_provider"] = managed_auth_provider
        if retry_exhausted:
            classified_blocked_reason = "login_wall"
            if definitive_auth_wall:
                classified_blocked_reason = normalized_blocked_reason
            elif inferred_blocked_reason in AUTH_WALL_BLOCK_REASONS:
                classified_blocked_reason = inferred_blocked_reason  # type: ignore[assignment]
            existing_data["auth_blocked"] = True
            existing_data["reauth_required"] = True
            existing_data["auth_reauth_retry_exhausted"] = True
            existing_data["reauth_handoff_required"] = True
            existing_data["auth_state"] = "unauthenticated"
            existing_data["auth_profile_state"] = "blocked"
            existing_data["blocked_reason"] = classified_blocked_reason
            existing_data["managed_auth_provider"] = managed_auth_provider
            existing_data["auth_policy"] = _get_auth_mode()
            existing_data["reauth_requested_at"] = _resolve_reauth_requested_at(existing_data)
            existing_data["needs_context_reason"] = _needs_context_reason_for_provider(
                managed_auth_provider,
                classified_blocked_reason,
            )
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

            # Ensure a BrowserContextRequest anchor exists so takeover CTA is actionable.
            browser_context_request_id = None
            try:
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
                    req.status = BrowserContextRequestStatus.NEEDS_REAUTH.value
                    req.expires_at = expires_at
                    req.domains = _default_domains_for_managed_auth(managed_auth_provider)
                    meta = dict(req.context_metadata or {})
                    meta["blocked_reason"] = classified_blocked_reason
                    meta["reauth_requested_at"] = now.isoformat()
                    meta["managed_auth_provider"] = managed_auth_provider
                    req.context_metadata = meta
                    browser_context_request_id = req.id
                else:
                    crypto = ContextCrypto()
                    domains = _default_domains_for_managed_auth(managed_auth_provider)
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
                            "blocked_reason": classified_blocked_reason,
                            "reauth_requested_at": now.isoformat(),
                            "created_by": CHOREO_WORKER_ID,
                            "managed_auth_provider": managed_auth_provider,
                        },
                    )
                    db.add(req)
                    await db.flush()
                    browser_context_request_id = req.id
            except Exception:
                logger.exception("Task %s: failed to ensure BrowserContextRequest for research takeover", task_id)

            if browser_context_request_id:
                existing_data["browser_context_request_id"] = str(browser_context_request_id)

        task.extracted_data = existing_data
        await db.commit()

        logger.warning(
            "auth_wall_policy task_id=%s attempt_count=%s auth_retry_count=%s retry_exhausted=%s blocked_reason=%s provider=%s",
            task_id,
            attempt_count,
            retry_count,
            retry_exhausted,
            normalized_blocked_reason or None,
            managed_auth_provider,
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
            task.confidence_score = round(max(0.0, min(1.0, float(confidence))) * 100, 2)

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
            task.confidence_score = round(max(0.0, min(1.0, float(confidence))) * 100, 2)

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
                message="Bank transaction research complete. Ready for review.",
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

    events_to_emit: list[tuple[str, str, str]] = []
    local_rescue_tasks: list[tuple[str, str]] = []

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
                    _task_not_marked_skip_research_clause(),
                    ~_active_ingestion_run_exists_clause(now),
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

        # Step 3: Find queued tasks that need a fresh enqueue.
        # Preserve the intended lane so ingestion-first tasks do not get
        # silently downgraded into research during queue recovery.
        result = await db.execute(
            select(Task).where(
                and_(
                    Task.task_type == TaskType.BANK_TRANSACTION.value,
                    Task.status == TaskStatus.LEASED.value,
                    Task.lease_id.is_(None),
                    Task.confidence_score < LOW_CONFIDENCE_THRESHOLD,
                    Task.attempt_count < Task.max_attempts,
                    Task.deleted_at.is_(None),
                    _task_not_marked_skip_research_clause(),
                    ~_active_ingestion_run_exists_clause(now),
                )
            )
        )
        tasks = result.scalars().all()

        if tasks:
            for task in tasks:
                queue_kind = _queued_task_queue_kind(task.extracted_data)
                has_any_run = await _task_has_any_ingestion_run(db, task.id)
                if not has_any_run and _queued_ingestion_task_needs_local_rescue(task.extracted_data, now):
                    local_rescue_tasks.append((str(task.id), str(task.business_profile_id)))
                    continue
                if _queued_task_needs_reenqueue(task.extracted_data, now, queue_kind=queue_kind):
                    events_to_emit.append((str(task.id), str(task.business_profile_id), queue_kind))
            logger.info(
                "Startup backfill: queued candidates=%s events_to_emit=%s local_rescues=%s cooldown_seconds=%s",
                len(tasks),
                len(events_to_emit),
                len(local_rescue_tasks),
                RESEARCH_QUEUE_REENQUEUE_COOLDOWN_SECONDS,
            )
        else:
            logger.info("No pending low-confidence tasks to backfill")

    for task_id, business_profile_id in local_rescue_tasks:
        scheduled = _schedule_local_ingestion_rescue(task_id, business_profile_id)
        if scheduled:
            logger.warning(
                "Startup backfill: started backend-local ingestion rescue for task %s",
                task_id,
            )

    for task_id, business_profile_id, queue_kind in events_to_emit:
        try:
            if queue_kind == "research":
                await _emit_research_event_with_seq(
                    task_id=task_id,
                    business_profile_id=business_profile_id,
                )
            else:
                await emit_ingestion_event(
                    task_id=task_id,
                    business_profile_id=business_profile_id,
                )
        except Exception as e:
            logger.warning("Startup backfill: failed to enqueue task %s: %s", task_id, e)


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
    from sqlalchemy import update, and_, or_, func, select

    promoted_events: list[tuple[str, str, str]] = []
    reenqueue_events: list[tuple[str, str, str]] = []
    local_rescue_tasks: list[tuple[str, str]] = []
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
                        ~_active_ingestion_run_exists_clause(now),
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
                        _task_not_marked_skip_research_clause(),
                        ~_active_ingestion_run_exists_clause(now),
                    )
                )
                .values(
                    status=TaskStatus.LEASED.value,
                    lease_id=None,
                    leased_by=None,
                    leased_at=None,
                    lease_expires_at=None,
                )
                .returning(Task.id, Task.business_profile_id)
            )
            promoted_rows = promoted.all()
            if promoted_rows:
                promoted_events = [
                    (str(tid), str(bpid), "ingestion")
                    for (tid, bpid) in promoted_rows
                ]
                logger.info(
                    "Lease cleanup: promoted %s pending bank_transaction task(s) -> queued leased",
                    len(promoted_events),
                )
            await db.commit()

            # Recovery guardrail: queued LEASED tasks can be stranded if their last
            # enqueue key was deduped before a worker claimed them. Periodically
            # re-emit events using sequence-based idempotency.
            queued_result = await db.execute(
                select(Task.id, Task.business_profile_id, Task.extracted_data)
                .where(
                    and_(
                        Task.task_type == TaskType.BANK_TRANSACTION.value,
                        Task.status == TaskStatus.LEASED.value,
                        Task.lease_id.is_(None),
                        Task.confidence_score < LOW_CONFIDENCE_THRESHOLD,
                        Task.attempt_count < Task.max_attempts,
                        Task.deleted_at.is_(None),
                        _task_not_marked_skip_research_clause(),
                        ~_active_ingestion_run_exists_clause(now),
                    )
                )
                .order_by(Task.attempt_count.asc(), Task.created_at.asc())
                .limit(max(1, int(getattr(settings, "CHOREO_BATCH_SIZE", 10) or 10)))
            )
            queued_rows = queued_result.all()
            for task_id, business_profile_id, extracted_data in queued_rows:
                queue_kind = _queued_task_queue_kind(extracted_data)
                has_any_run = await _task_has_any_ingestion_run(db, task_id)
                if not has_any_run and _queued_ingestion_task_needs_local_rescue(extracted_data, now):
                    local_rescue_tasks.append((str(task_id), str(business_profile_id)))
                    continue
                if _queued_task_needs_reenqueue(extracted_data, now, queue_kind=queue_kind):
                    reenqueue_events.append((str(task_id), str(business_profile_id), queue_kind))
            if local_rescue_tasks:
                logger.warning(
                    "Lease cleanup: scheduling backend-local ingestion rescue for %s queued task(s)",
                    len(local_rescue_tasks),
                )
            if reenqueue_events:
                logger.info(
                    "Lease cleanup: queued_reenqueue candidates=%s due=%s cooldown_seconds=%s",
                    len(queued_rows),
                    len(reenqueue_events),
                    RESEARCH_QUEUE_REENQUEUE_COOLDOWN_SECONDS,
                )
    except Exception as e:
        logger.warning(f"Lease cleanup tick failed: {e}")
        return CleanupStats(leases_reset=leases_reset)

    # Send Choreo events outside the DB session so we don't hold a connection
    # while doing network I/O.
    for task_id, business_profile_id in local_rescue_tasks:
        scheduled = _schedule_local_ingestion_rescue(task_id, business_profile_id)
        if scheduled:
            logger.warning(
                "Lease cleanup: started backend-local ingestion rescue for task %s",
                task_id,
            )

    seen_pairs: set[tuple[str, str, str]] = set()
    events_to_emit = promoted_events + reenqueue_events
    for task_id, business_profile_id, queue_kind in events_to_emit:
        if (task_id, business_profile_id, queue_kind) in seen_pairs:
            continue
        seen_pairs.add((task_id, business_profile_id, queue_kind))
        try:
            if queue_kind == "research":
                await _emit_research_event_with_seq(
                    task_id=task_id,
                    business_profile_id=business_profile_id,
                )
            else:
                await emit_ingestion_event(
                    task_id=task_id,
                    business_profile_id=business_profile_id,
                )
            events_emitted += 1
        except Exception as e:
            logger.warning(f"Lease cleanup: failed to enqueue queued task {task_id}: {e}")

    return CleanupStats(
        leases_reset=leases_reset,
        tasks_promoted=len(promoted_events),
        events_emitted=events_emitted,
    )


class _ResearchDurableAdapter:
    name = "research-durable-adapter"

    async def startup(self) -> None:
        _ensure_shared_choreo_functions_loaded()
        await choreo._register_functions()
        logger.info(
            "Functions registered with Choreo server (count=%s)",
            len(choreo.registry.all_definitions()),
        )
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

    # Ensure all shared functions are registered on the shared Choreo instance.
    _ensure_shared_choreo_functions_loaded()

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
            logger.info(
                "Functions registered with Choreo server (count=%s)",
                len(choreo.registry.all_definitions()),
            )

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


async def emit_research_event(
    task_id: str,
    business_profile_id: str,
    db=None,
    *,
    enqueue_seq: Optional[int] = None,
) -> None:
    """
    Send research event directly to Choreo (no outbox).

    Call this when a low-confidence bank transaction is created/updated.
    """
    await _emit_research_event_with_seq(
        task_id=task_id,
        business_profile_id=business_profile_id,
        db=db,
        enqueue_seq=enqueue_seq,
    )


async def emit_ingestion_event(
    task_id: str,
    business_profile_id: str,
    db=None,
    *,
    enqueue_seq: Optional[int] = None,
) -> None:
    """
    Send ingestion event directly to Choreo (no outbox).

    Call this when a bank transaction should enter the ingestion lane first.
    """
    await _emit_bank_transaction_event_with_seq(
        task_id=task_id,
        business_profile_id=business_profile_id,
        event_name="bank_transaction.ingestion_needed",
        queue_kind="ingestion",
        db=db,
        enqueue_seq=enqueue_seq,
        respect_skip_research=False,
    )


def _coerce_enqueue_seq(raw: Any) -> int:
    if isinstance(raw, int):
        return max(0, raw)
    if isinstance(raw, str) and raw.isdigit():
        return max(0, int(raw))
    return 0


def _parse_iso_datetime(raw: Any) -> Optional[datetime]:
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        normalized = text.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
    except Exception:
        return None
    # Normalize to naive UTC for arithmetic with datetime.utcnow()
    if parsed.tzinfo is not None:
        try:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        except Exception:
            parsed = parsed.replace(tzinfo=None)
    return parsed


def _queued_task_needs_reenqueue(
    extracted_data: Any,
    now: datetime,
    *,
    queue_kind: Optional[str] = None,
    cooldown_seconds: int = RESEARCH_QUEUE_REENQUEUE_COOLDOWN_SECONDS,
) -> bool:
    if not isinstance(extracted_data, dict):
        return True
    effective_queue_kind = queue_kind or _queued_task_queue_kind(extracted_data)
    last_enqueued_at = _parse_iso_datetime(extracted_data.get(f"{effective_queue_kind}_last_enqueued_at"))
    if not last_enqueued_at:
        return True
    return (now - last_enqueued_at).total_seconds() >= max(0, int(cooldown_seconds))


def _queued_task_queue_kind(extracted_data: Any) -> str:
    """Infer which queue a stranded bank_transaction task should re-enter.

    Default to ingestion for fresh/source tasks. Preserve research for tasks
    that already show browser/auth-resume state so we do not regress context
    handoff flows back into the ingestion lane.
    """
    if not isinstance(extracted_data, dict):
        return "ingestion"

    research_markers = (
        extracted_data.get("research_results"),
        extracted_data.get("browserExecution"),
        extracted_data.get("resume_context_request_id"),
        extracted_data.get("resume_input_request_id"),
    )
    if any(marker for marker in research_markers):
        return "research"

    if any(
        _is_truthy_flag(extracted_data.get(key))
        for key in ("reauth_handoff_required", "auth_blocked", "reauth_required")
    ):
        return "research"

    reason_text = str(extracted_data.get("needs_context_reason") or "").strip()
    if reason_text:
        return "research"

    return "ingestion"


def _queued_ingestion_task_needs_local_rescue(
    extracted_data: Any,
    now: datetime,
    *,
    min_enqueue_seq: int = INGESTION_LOCAL_RESCUE_MIN_ENQUEUE_SEQ,
    grace_seconds: int = INGESTION_LOCAL_RESCUE_GRACE_SECONDS,
) -> bool:
    """Detect tasks stranded before any ingestion run is ever created.

    This targets the specific failure mode where ingestion events are accepted,
    queue metadata advances, but Choreo never materializes a runnable durable
    run. Those tasks remain queued as:
      status='leased' AND lease_id IS NULL AND attempt_count=0
    and can be safely rescued through the backend-local pipeline.
    """
    if _queued_task_queue_kind(extracted_data) != "ingestion":
        return False
    seq = _coerce_enqueue_seq(
        extracted_data.get("ingestion_enqueue_seq") if isinstance(extracted_data, dict) else None
    )
    if seq < max(1, int(min_enqueue_seq or 1)):
        return False
    last_enqueued_at = _parse_iso_datetime(
        extracted_data.get("ingestion_last_enqueued_at") if isinstance(extracted_data, dict) else None
    )
    if not last_enqueued_at:
        return False
    return (now - last_enqueued_at).total_seconds() >= max(0, int(grace_seconds))


class _LocalPipelineCtx:
    def __init__(self, task_id: str, business_profile_id: str):
        self.data = {
            "task_id": str(task_id),
            "business_profile_id": str(business_profile_id),
            "triggered_at": datetime.utcnow().isoformat(),
            "source": "backend_local_rescue",
        }
        self.run_id = f"local-rescue:{task_id}:{uuid.uuid4()}"


class _LocalPipelineStep:
    def __init__(self) -> None:
        self._completed_steps: list[str] = []

    async def run(self, step_id: str, func, timeout: Optional[float] = None):
        async def _call():
            result = func()
            if asyncio.iscoroutine(result):
                result = await result
            return result

        result = await asyncio.wait_for(_call(), timeout=timeout) if timeout else await _call()
        self._completed_steps.append(step_id)
        return result

    def get_completed_steps(self) -> list[str]:
        return list(self._completed_steps)


async def _run_local_ingestion_rescue(task_id: str, business_profile_id: str) -> None:
    logger.warning(
        "Starting backend-local ingestion rescue for stranded task %s (business_profile_id=%s)",
        task_id,
        business_profile_id,
    )
    ctx = _LocalPipelineCtx(task_id, business_profile_id)
    step = _LocalPipelineStep()
    try:
        result = await _run_bank_transaction_pipeline(ctx, step, trigger_kind="ingestion")
        logger.info(
            "Backend-local ingestion rescue completed for task %s outcome=%s steps=%s",
            task_id,
            (result or {}).get("outcome"),
            step.get_completed_steps(),
        )
    except Exception as exc:
        logger.warning(
            "Backend-local ingestion rescue failed for task %s: %s",
            task_id,
            exc,
        )


def _schedule_local_ingestion_rescue(task_id: str, business_profile_id: str) -> bool:
    existing = _LOCAL_INGESTION_RESCUE_TASKS.get(task_id)
    if existing and not existing.done():
        return False

    async def _runner() -> None:
        try:
            await _run_local_ingestion_rescue(task_id, business_profile_id)
        finally:
            _LOCAL_INGESTION_RESCUE_TASKS.pop(task_id, None)

    task = asyncio.create_task(_runner(), name=f"ingestion-rescue:{task_id}")
    _LOCAL_INGESTION_RESCUE_TASKS[task_id] = task
    return True


async def _next_enqueue_seq(*, db, task_uuid: UUID, queue_kind: str) -> int:
    task = await db.get(Task, task_uuid)
    if not task:
        return 0

    extracted = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
    seq_field = f"{queue_kind}_enqueue_seq"
    ts_field = f"{queue_kind}_last_enqueued_at"
    seq = _coerce_enqueue_seq(extracted.get(seq_field)) + 1
    extracted[seq_field] = seq
    extracted[ts_field] = datetime.utcnow().isoformat()
    task.extracted_data = extracted
    await db.flush()
    return seq


async def _emit_bank_transaction_event_with_seq(
    *,
    task_id: str,
    business_profile_id: str,
    event_name: str,
    queue_kind: str,
    db=None,
    enqueue_seq: Optional[int] = None,
    respect_skip_research: bool = False,
) -> None:
    """
    Emit bank-transaction event with monotonic enqueue sequence.

    Using `{queue_kind}:{task_id}:{enqueue_seq}` prevents post-takeover resumes from
    being dropped by Choreo idempotency dedupe.
    """
    task_uuid: UUID | None = None
    try:
        task_uuid = UUID(str(task_id))
    except Exception:
        logger.warning("emit_%s_event received non-UUID task_id=%s", queue_kind, task_id)

    if db is None:
        async with get_async_session() as session:
            await _emit_bank_transaction_event_with_seq(
                task_id=task_id,
                business_profile_id=business_profile_id,
                event_name=event_name,
                queue_kind=queue_kind,
                db=session,
                enqueue_seq=enqueue_seq,
                respect_skip_research=respect_skip_research,
            )
            await session.commit()
        return

    if task_uuid is not None:
        if respect_skip_research and await _task_marked_skip_research(db, task_uuid):
            logger.info(
                "Skip %s enqueue for task %s: ingestion_skip_research=true",
                queue_kind,
                task_id,
            )
            return
        if await _task_has_active_ingestion_run(db, task_uuid):
            logger.info(
                "Skip %s enqueue for task %s: ingestion run still active",
                queue_kind,
                task_id,
            )
            return
        if enqueue_seq is None:
            try:
                enqueue_seq = await _next_enqueue_seq(db=db, task_uuid=task_uuid, queue_kind=queue_kind)
            except Exception:
                # Some call sites/tests pass lightweight db stubs that do not
                # implement ORM accessors. Fall back to sequence=0 instead of failing enqueue.
                enqueue_seq = 0
    else:
        enqueue_seq = _coerce_enqueue_seq(enqueue_seq)

    await choreo.send(
        event_name,
        {
            "task_id": str(task_id),
            "business_profile_id": str(business_profile_id),
            "triggered_at": datetime.utcnow().isoformat(),
            "enqueue_seq": int(enqueue_seq or 0),
            "enqueue_kind": queue_kind,
        },
        idempotency_key=f"{queue_kind}:{task_id}:{int(enqueue_seq or 0)}",
    )


async def _emit_research_event_with_seq(
    *,
    task_id: str,
    business_profile_id: str,
    db=None,
    enqueue_seq: Optional[int] = None,
) -> None:
    await _emit_bank_transaction_event_with_seq(
        task_id=task_id,
        business_profile_id=business_profile_id,
        event_name="bank_transaction.research_needed",
        queue_kind="research",
        db=db,
        enqueue_seq=enqueue_seq,
        respect_skip_research=True,
    )
