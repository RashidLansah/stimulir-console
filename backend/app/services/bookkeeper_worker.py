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
import json
import logging
import os
import re
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from uuid import UUID

import httpx
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select

from app.core.config import settings
from app.core.database import get_async_session
from app.models.integration import IntegrationConnection
from app.models.task import Task, TaskStatus, TaskType
from app.models.tool_connections import AccountingToolConnection
from app.services import durable_sessions as ds
from app.services.choreo_runtime import choreo
from app.services.storage_state import normalize_cookies_for_playwright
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
BOOKKEEPING_LOCAL_RESCUE_MIN_ENQUEUE_SEQ = max(
    1,
    int(getattr(settings, "BOOKKEEPING_LOCAL_RESCUE_MIN_ENQUEUE_SEQ", 2) or 2),
)
BOOKKEEPING_LOCAL_RESCUE_GRACE_SECONDS = max(
    0,
    int(getattr(settings, "BOOKKEEPING_LOCAL_RESCUE_GRACE_SECONDS", 45) or 45),
)

# Cache Xero credentials at module load time to avoid reload issues
_XERO_CREDENTIALS_CACHED = False
_XERO_LOGIN_EMAIL: str = ""
_XERO_LOGIN_PASSWORD: str = ""

# Trace queue — mirrors choreo_worker.py non-blocking pattern.
# Queue items: (task_id, fork_id, event_type, payload)
_bk_trace_queue: asyncio.Queue = asyncio.Queue(maxsize=200)
_bk_trace_worker_started = False
# Per-task bookkeeper fork IDs — avoids inheriting the research fork.
_bk_fork_ids: Dict[str, UUID] = {}
_LOCAL_BOOKKEEPING_RESCUE_TASKS: Dict[str, asyncio.Task[Any]] = {}


def _bookkeeping_mode(extracted: Any) -> str:
    if not isinstance(extracted, dict):
        return "browser"
    raw = str(extracted.get("bookkeeping_mode") or "").strip().lower()
    if raw in {"api_publish", "api", "publish"}:
        return "api_publish"
    return "browser"


def _to_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _coerce_enqueue_seq(value: Any) -> int:
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return 0


def _parse_iso_datetime(raw: Any) -> Optional[datetime]:
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except Exception:
        return None
    if parsed.tzinfo is not None:
        try:
            parsed = parsed.astimezone().replace(tzinfo=None)
        except Exception:
            parsed = parsed.replace(tzinfo=None)
    return parsed


def _queued_bookkeeping_task_needs_local_rescue(
    task: Any,
    now: datetime,
    *,
    min_enqueue_seq: Optional[int] = None,
    grace_seconds: Optional[int] = None,
) -> bool:
    extracted = dict(getattr(task, "extracted_data", {}) or {})
    if _bookkeeping_mode(extracted) != "api_publish":
        return False
    if getattr(task, "lease_id", None) is not None or getattr(task, "leased_by", None):
        return False

    publish_meta = extracted.get("accounting_publish")
    publish_meta = publish_meta if isinstance(publish_meta, dict) else {}
    publish_status = _to_text(publish_meta.get("status")).lower()
    if publish_status not in {"queued", "retrying"}:
        return False

    required_seq = max(1, int(min_enqueue_seq or BOOKKEEPING_LOCAL_RESCUE_MIN_ENQUEUE_SEQ))
    seq = _coerce_enqueue_seq(extracted.get("bookkeeping_enqueue_seq"))
    if seq < required_seq:
        return False

    last_enqueued_at = _parse_iso_datetime(extracted.get("bookkeeper_last_enqueued_at"))
    if not last_enqueued_at:
        return False

    required_age = max(0, int(grace_seconds or BOOKKEEPING_LOCAL_RESCUE_GRACE_SECONDS))
    return (now - last_enqueued_at).total_seconds() >= required_age


def _queued_browser_bookkeeping_task_needs_local_rescue(
    task: Any,
    now: datetime,
    *,
    min_enqueue_seq: Optional[int] = None,
    grace_seconds: Optional[int] = None,
) -> bool:
    extracted = dict(getattr(task, "extracted_data", {}) or {})
    if _bookkeeping_mode(extracted) != "browser":
        return False
    if getattr(task, "lease_id", None) is not None or getattr(task, "leased_by", None):
        return False

    terminal_state = _to_text(extracted.get("bookkeeper_terminal_state")).lower()
    if terminal_state != "published_api_pending_browser_reconciliation":
        return False

    publish_meta = extracted.get("accounting_publish")
    publish_meta = publish_meta if isinstance(publish_meta, dict) else {}
    payment_meta = publish_meta.get("payment")
    payment_meta = payment_meta if isinstance(payment_meta, dict) else {}

    publish_status = _to_text(publish_meta.get("status")).lower()
    payment_status = _to_text(payment_meta.get("status")).lower()
    auth_state = _to_text(extracted.get("auth_state")).lower()
    if publish_status != "published" or payment_status != "paid" or auth_state != "authenticated":
        return False

    required_seq = max(1, int(min_enqueue_seq or BOOKKEEPING_LOCAL_RESCUE_MIN_ENQUEUE_SEQ))
    seq = _coerce_enqueue_seq(extracted.get("bookkeeping_enqueue_seq"))
    if seq < required_seq:
        return False

    last_enqueued_at = _parse_iso_datetime(extracted.get("bookkeeper_last_enqueued_at"))
    if not last_enqueued_at:
        return False

    required_age = max(0, int(grace_seconds or BOOKKEEPING_LOCAL_RESCUE_GRACE_SECONDS))
    return (now - last_enqueued_at).total_seconds() >= required_age


def _bookkeeping_local_rescue_kind(
    task: Any,
    now: datetime,
    *,
    min_enqueue_seq: Optional[int] = None,
    grace_seconds: Optional[int] = None,
) -> Optional[str]:
    if _queued_bookkeeping_task_needs_local_rescue(
        task,
        now,
        min_enqueue_seq=min_enqueue_seq,
        grace_seconds=grace_seconds,
    ):
        return "api_publish"
    if _queued_browser_bookkeeping_task_needs_local_rescue(
        task,
        now,
        min_enqueue_seq=min_enqueue_seq,
        grace_seconds=grace_seconds,
    ):
        return "browser_paid_match"
    return None


class _LocalBookkeepingCtx:
    def __init__(self, task_id: str, business_profile_id: str | None):
        self.data = {
            "task_id": str(task_id),
            "business_profile_id": str(business_profile_id) if business_profile_id else None,
            "triggered_at": datetime.utcnow().isoformat(),
            "source": "backend_local_bookkeeping_rescue",
        }
        self.run_id = f"local-bookkeeping-rescue:{task_id}:{uuid.uuid4()}"


class _LocalBookkeepingStep:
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


async def _run_local_bookkeeping_rescue(
    task_id: str,
    business_profile_id: str | None,
    rescue_kind: str,
) -> None:
    logger.warning(
        "Starting backend-local bookkeeping rescue for stranded task %s kind=%s (business_profile_id=%s)",
        task_id,
        rescue_kind,
        business_profile_id,
    )
    ctx = _LocalBookkeepingCtx(task_id, business_profile_id)
    step = _LocalBookkeepingStep()
    try:
        if rescue_kind == "api_publish":
            from app.services.accounting_publish_worker import publish_reconciliation_to_accounting

            result = await publish_reconciliation_to_accounting(ctx, step)
        else:
            result = await bookkeep_reconciliation(ctx, step)
        logger.info(
            "Backend-local bookkeeping rescue completed for task %s kind=%s outcome=%s steps=%s",
            task_id,
            rescue_kind,
            (result or {}).get("outcome"),
            step.get_completed_steps(),
        )
    except Exception as exc:
        logger.warning(
            "Backend-local bookkeeping rescue failed for task %s kind=%s: %s",
            task_id,
            rescue_kind,
            exc,
        )


def _schedule_local_bookkeeping_rescue(
    task_id: str,
    business_profile_id: str | None,
    rescue_kind: str,
) -> bool:
    existing = _LOCAL_BOOKKEEPING_RESCUE_TASKS.get(task_id)
    if existing and not existing.done():
        return False

    async def _runner() -> None:
        try:
            await _run_local_bookkeeping_rescue(task_id, business_profile_id, rescue_kind)
        finally:
            _LOCAL_BOOKKEEPING_RESCUE_TASKS.pop(task_id, None)

    task = asyncio.create_task(_runner(), name=f"bookkeeping-rescue:{task_id}")
    _LOCAL_BOOKKEEPING_RESCUE_TASKS[task_id] = task
    return True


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


def _should_run_browser_verification(
    task_data: Dict[str, Any],
    reconciliation_step_name: str,
) -> bool:
    if reconciliation_step_name == "bank_reconciliation_paid_match":
        return False
    extracted = task_data.get("extracted_data")
    extracted = extracted if isinstance(extracted, dict) else {}
    terminal_state = _to_text(extracted.get("bookkeeper_terminal_state")).lower()
    if terminal_state == "published_api_pending_browser_reconciliation":
        return False
    return True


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

    Uses shared normalization logic so auth probe and execution always receive
    Playwright-safe cookies.
    """
    return normalize_cookies_for_playwright(cookies if isinstance(cookies, list) else [])


def _classify_blocked_reason(text: str) -> str:
    lowered = (text or "").lower()
    if "credentials not configured" in lowered or "missing_credentials" in lowered:
        return "missing_credentials"
    if (
        "auth probe exceeded" in lowered
        or "browserstartevent" in lowered
        or "interrupted any processing of 1 child events" in lowered
        or "cannot connect to browser service" in lowered
        or "browser service unhealthy" in lowered
        or "infra_unavailable" in lowered
        or "probe_http_" in lowered
    ):
        return "infra_unavailable"
    if (
        "failed to parse structured output from model response" in lowered
        or "validation errors for actionmodelunion" in lowered
        or "invalid model output format" in lowered
        or "unbalanced parenthesis at position" in lowered
    ):
        return "model_action_schema_error"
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
        ("login.xero.com" in lowered and "identity/user/login" in lowered)
        or "requires authentication" in lowered
        or "task blocked" in lowered
        or "stuck at login page" in lowered
    ):
        return "login_wall"
    if "invalid model output format" in lowered or "actionmodelunion" in lowered:
        return "model_action_schema_error"
    return "unknown"


def _is_non_fatal_browser_verification_error(error: Optional[str]) -> bool:
    """Identify verification-agent failures we should treat as a soft skip.

    The primary reconciliation worker already has deterministic JSON/evidence gates.
    If the secondary verification endpoint is unavailable (service mismatch / endpoint
    missing), we should continue to those gates instead of failing the entire run.
    """
    lowered = str(error or "").strip().lower()
    if not lowered:
        return False
    return (
        "verify-reconciliation is only available on the bookkeeper-browser-service" in lowered
        or "verify-reconciliation is only available on" in lowered
        or ("verify-reconciliation" in lowered and "returned 404" in lowered)
        or ("verify-reconciliation" in lowered and "returned 405" in lowered)
        or ("verify-reconciliation" in lowered and "not found" in lowered)
    )


def _is_explicit_xero_login_url(url: Optional[str]) -> bool:
    lowered = (url or "").strip().lower()
    if not lowered:
        return False
    return "login.xero.com" in lowered and "identity/user/login" in lowered


def _normalize_bool(value: Any) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    if isinstance(value, (int, float)):
        if value == 1:
            return True
        if value == 0:
            return False
        return None
    text = str(value).strip().lower()
    if text in {"true", "t", "yes", "y", "1"}:
        return True
    if text in {"false", "f", "no", "n", "0"}:
        return False
    return None


def _normalize_tx_id(value: Any) -> Optional[str]:
    text = _to_text(value)
    if not text:
        return None
    return text.upper()


def _is_synthetic_admin_transaction_id(value: Any, extracted: Dict[str, Any]) -> bool:
    source = _to_text(extracted.get("source")).lower()
    is_admin_simulated = bool(
        extracted.get("is_test_data")
        or extracted.get("is_manual_test")
        or source in {"admin_test_injection", "admin_manual_injection"}
    )
    if not is_admin_simulated:
        return False
    normalized = _normalize_tx_id(value)
    if not normalized:
        return False
    return normalized.startswith("TEST-") or normalized.startswith("CUSTOM-")


def _extract_task_transaction_id(
    task_data: Dict[str, Any],
    reconciliation_result: Dict[str, Any],
) -> Optional[str]:
    extracted = task_data.get("extracted_data")
    extracted = extracted if isinstance(extracted, dict) else {}

    candidates = (
        extracted.get("provider_transaction_id"),
        extracted.get("xero_transaction_id"),
        extracted.get("bank_transaction_id"),
        extracted.get("transaction_id"),
        extracted.get("id"),
        reconciliation_result.get("provider_transaction_id"),
        reconciliation_result.get("xero_transaction_id"),
        reconciliation_result.get("bank_transaction_id"),
        reconciliation_result.get("transaction_id"),
    )
    for candidate in candidates:
        if _is_synthetic_admin_transaction_id(candidate, extracted):
            continue
        normalized = _normalize_tx_id(candidate)
        if normalized:
            return normalized
    return None


def _extract_row_transaction_ids(row: Dict[str, Any]) -> list[str]:
    ids: list[str] = []

    def _push(value: Any) -> None:
        normalized = _normalize_tx_id(value)
        if normalized and normalized not in ids:
            ids.append(normalized)

    for key in (
        "provider_transaction_id",
        "xero_transaction_id",
        "bank_transaction_id",
        "transaction_id",
        "id",
        "bankTransactionId",
        "BankTransactionID",
    ):
        _push(row.get(key))

    raw = row.get("raw")
    if isinstance(raw, dict):
        for key in (
            "provider_transaction_id",
            "xero_transaction_id",
            "bank_transaction_id",
            "transaction_id",
            "id",
            "Id",
            "bankTransactionId",
            "BankTransactionID",
        ):
            _push(raw.get(key))

    return ids


def _extract_row_reconciled_flag(row: Dict[str, Any]) -> Optional[bool]:
    for key in ("is_reconciled", "isReconciled", "IsReconciled", "reconciled"):
        parsed = _normalize_bool(row.get(key))
        if parsed is not None:
            return parsed

    raw = row.get("raw")
    if isinstance(raw, dict):
        for key in ("is_reconciled", "isReconciled", "IsReconciled", "reconciled"):
            parsed = _normalize_bool(raw.get(key))
            if parsed is not None:
                return parsed

    status = _to_text(row.get("status")).lower()
    if status == "reconciled":
        return True
    raw = row.get("raw")
    if isinstance(raw, dict):
        raw_status = _to_text(raw.get("Status") or raw.get("status")).lower()
        if raw_status == "reconciled":
            return True
    return None


def _coerce_bank_transaction_rows(payload: Any) -> list[Dict[str, Any]]:
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]

    if isinstance(payload, dict):
        for key in ("transactions", "bank_transactions", "bankTransactions", "items", "data", "results"):
            candidate = payload.get(key)
            if isinstance(candidate, list):
                return [row for row in candidate if isinstance(row, dict)]
            if isinstance(candidate, dict):
                for nested_key in ("transactions", "items", "data", "results"):
                    nested = candidate.get(nested_key)
                    if isinstance(nested, list):
                        return [row for row in nested if isinstance(row, dict)]

    return []


def _derive_bank_tx_since(task_data: Dict[str, Any]) -> Optional[str]:
    extracted = task_data.get("extracted_data")
    extracted = extracted if isinstance(extracted, dict) else {}
    raw_date = _to_text(extracted.get("transaction_date") or extracted.get("date"))
    if not raw_date:
        return None
    # Accept full ISO timestamps; we only need a YYYY-MM-DD lower bound.
    candidate = raw_date.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(candidate)
    except ValueError:
        try:
            dt = datetime.fromisoformat(candidate[:10])
        except ValueError:
            return None
    return (dt - timedelta(days=7)).date().isoformat()


def _evaluate_api_reconciliation_rows(
    target_transaction_id: str,
    rows: list[Dict[str, Any]],
) -> Dict[str, Any]:
    target = _normalize_tx_id(target_transaction_id)
    if not target:
        return {
            "verified": False,
            "matched": False,
            "reconciled": None,
            "reason": "missing_transaction_id",
            "matched_transaction_id": None,
        }

    matched_row: Optional[Dict[str, Any]] = None
    matched_id: Optional[str] = None
    for row in rows:
        row_ids = _extract_row_transaction_ids(row)
        if target in row_ids:
            matched_row = row
            matched_id = row_ids[0] if row_ids else target
            break

    if not matched_row:
        return {
            "verified": False,
            "matched": False,
            "reconciled": None,
            "reason": "transaction_not_found",
            "matched_transaction_id": None,
        }

    reconciled = _extract_row_reconciled_flag(matched_row)
    if reconciled is True:
        return {
            "verified": True,
            "matched": True,
            "reconciled": True,
            "reason": "api_is_reconciled",
            "matched_transaction_id": matched_id,
        }
    if reconciled is False:
        return {
            "verified": False,
            "matched": True,
            "reconciled": False,
            "reason": "api_not_reconciled",
            "matched_transaction_id": matched_id,
        }
    return {
        "verified": False,
        "matched": True,
        "reconciled": None,
        "reason": "api_reconcile_flag_missing",
        "matched_transaction_id": matched_id,
    }


def _coerce_invoice_rows(payload: Any) -> list[Dict[str, Any]]:
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]

    if isinstance(payload, dict):
        for key in ("Invoices", "invoices", "items", "data", "results"):
            candidate = payload.get(key)
            if isinstance(candidate, list):
                return [row for row in candidate if isinstance(row, dict)]
            if isinstance(candidate, dict):
                for nested_key in ("Invoices", "invoices", "items", "data", "results"):
                    nested = candidate.get(nested_key)
                    if isinstance(nested, list):
                        return [row for row in nested if isinstance(row, dict)]

    return []


def _extract_invoice_id(value: Any) -> Optional[str]:
    normalized = _normalize_tx_id(value)
    return normalized


def _extract_invoice_number(row: Dict[str, Any]) -> Optional[str]:
    candidates = (
        row.get("InvoiceNumber"),
        row.get("invoice_number"),
        row.get("invoiceNumber"),
    )
    raw = row.get("raw")
    if isinstance(raw, dict):
        candidates = (*candidates, raw.get("InvoiceNumber"), raw.get("invoice_number"))
    for candidate in candidates:
        text = _to_text(candidate)
        if text:
            return text
    return None


def _extract_invoice_reference(row: Dict[str, Any]) -> Optional[str]:
    candidates = (
        row.get("Reference"),
        row.get("reference"),
    )
    raw = row.get("raw")
    if isinstance(raw, dict):
        candidates = (*candidates, raw.get("Reference"), raw.get("reference"))
    for candidate in candidates:
        text = _to_text(candidate)
        if text:
            return text
    return None


def _extract_invoice_contact_name(row: Dict[str, Any]) -> Optional[str]:
    contact = row.get("Contact")
    if isinstance(contact, dict):
        name = _to_text(contact.get("Name") or contact.get("name"))
        if name:
            return name
    raw = row.get("raw")
    if isinstance(raw, dict):
        raw_contact = raw.get("Contact")
        if isinstance(raw_contact, dict):
            name = _to_text(raw_contact.get("Name") or raw_contact.get("name"))
            if name:
                return name
    return None


def _coerce_payment_rows(payload: Any) -> list[Dict[str, Any]]:
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if isinstance(payload, dict):
        for key in ("Payments", "payments", "items", "data", "results"):
            candidate = payload.get(key)
            if isinstance(candidate, list):
                return [row for row in candidate if isinstance(row, dict)]
            if isinstance(candidate, dict):
                for nested_key in ("Payments", "payments", "items", "data", "results"):
                    nested = candidate.get(nested_key)
                    if isinstance(nested, list):
                        return [row for row in nested if isinstance(row, dict)]
    return []


def _extract_payment_id(row: Dict[str, Any]) -> Optional[str]:
    candidates = (
        row.get("PaymentID"),
        row.get("payment_id"),
        row.get("paymentId"),
        row.get("provider_record_id"),
        row.get("id"),
    )
    raw = row.get("raw")
    if isinstance(raw, dict):
        candidates = (*candidates, raw.get("PaymentID"), raw.get("payment_id"), raw.get("id"))
    for candidate in candidates:
        normalized = _normalize_tx_id(candidate)
        if normalized:
            return normalized
    return None


def _extract_payment_status(row: Dict[str, Any]) -> str:
    status = _to_text(row.get("Status") or row.get("status"))
    if status:
        return status.upper()
    raw = row.get("raw")
    if isinstance(raw, dict):
        status = _to_text(raw.get("Status") or raw.get("status"))
        if status:
            return status.upper()
    return ""


def _extract_payment_reconciled_flag(row: Dict[str, Any]) -> Optional[bool]:
    for key in ("IsReconciled", "is_reconciled", "isReconciled", "reconciled"):
        parsed = _normalize_bool(row.get(key))
        if parsed is not None:
            return parsed
    raw = row.get("raw")
    if isinstance(raw, dict):
        for key in ("IsReconciled", "is_reconciled", "isReconciled", "reconciled"):
            parsed = _normalize_bool(raw.get(key))
            if parsed is not None:
                return parsed
    return None


def _extract_payment_amount(row: Dict[str, Any]) -> Optional[float]:
    candidates = (row.get("Amount"), row.get("amount"))
    raw = row.get("raw")
    if isinstance(raw, dict):
        candidates = (*candidates, raw.get("Amount"), raw.get("amount"))
    for candidate in candidates:
        try:
            if candidate is None:
                continue
            return float(candidate)
        except (TypeError, ValueError):
            continue
    return None


def _extract_payment_date_value(row: Dict[str, Any]) -> Optional[datetime]:
    def _parse(value: Any) -> Optional[datetime]:
        if isinstance(value, datetime):
            return value
        text = _to_text(value)
        if not text:
            return None
        match = re.search(r"/Date\((\d+)", text)
        if match:
            try:
                return datetime.utcfromtimestamp(int(match.group(1)) / 1000.0)
            except Exception:
                return None
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
        except Exception:
            return None

    candidates = (
        row.get("UpdatedDateUTC"),
        row.get("updated_at"),
        row.get("Date"),
        row.get("date"),
    )
    raw = row.get("raw")
    if isinstance(raw, dict):
        candidates = (*candidates, raw.get("UpdatedDateUTC"), raw.get("Date"))
    for candidate in candidates:
        parsed = _parse(candidate)
        if parsed is not None:
            return parsed
    return None


def _normalize_match_text(value: Any) -> str:
    return "".join(ch for ch in _to_text(value).lower() if ch.isalnum())


def _payment_matches_invoice_context(row: Dict[str, Any], context: Dict[str, Any]) -> bool:
    invoice_id = _extract_invoice_id(context.get("invoice_id"))
    invoice_number = _to_text(context.get("invoice_number"))
    reference = _to_text(context.get("reference"))
    vendor = _to_text(context.get("vendor"))
    expected_amount = context.get("amount")

    row_amount = _extract_payment_amount(row)
    if expected_amount is not None and row_amount is not None:
        if abs(float(expected_amount) - float(row_amount)) > 0.01:
            return False

    if invoice_id:
        nested_invoice = row.get("Invoice")
        nested_invoice_id = None
        if isinstance(nested_invoice, dict):
            nested_invoice_id = _extract_invoice_id(nested_invoice.get("InvoiceID") or nested_invoice.get("invoice_id"))
        raw = row.get("raw")
        if nested_invoice_id is None and isinstance(raw, dict):
            raw_invoice = raw.get("Invoice")
            if isinstance(raw_invoice, dict):
                nested_invoice_id = _extract_invoice_id(raw_invoice.get("InvoiceID") or raw_invoice.get("invoice_id"))
        if nested_invoice_id:
            return nested_invoice_id == invoice_id

    nested_invoice = row.get("Invoice")
    row_invoice_number = None
    row_reference = None
    row_vendor = None
    if isinstance(nested_invoice, dict):
        row_invoice_number = _to_text(nested_invoice.get("InvoiceNumber") or nested_invoice.get("invoice_number"))
        row_reference = _to_text(nested_invoice.get("Reference") or nested_invoice.get("reference"))
        contact = nested_invoice.get("Contact")
        if isinstance(contact, dict):
            row_vendor = _to_text(contact.get("Name") or contact.get("name"))
    raw = row.get("raw")
    if isinstance(raw, dict):
        raw_invoice = raw.get("Invoice")
        if isinstance(raw_invoice, dict):
            row_invoice_number = row_invoice_number or _to_text(raw_invoice.get("InvoiceNumber") or raw_invoice.get("invoice_number"))
            row_reference = row_reference or _to_text(raw_invoice.get("Reference") or raw_invoice.get("reference"))
            contact = raw_invoice.get("Contact")
            if isinstance(contact, dict):
                row_vendor = row_vendor or _to_text(contact.get("Name") or contact.get("name"))

    if invoice_number and row_invoice_number and row_invoice_number == invoice_number:
        return True
    if reference and row_reference and _normalize_match_text(row_reference) == _normalize_match_text(reference):
        return True
    if vendor and row_vendor and _normalize_match_text(row_vendor) == _normalize_match_text(vendor):
        return True
    return not any((invoice_number, reference, vendor))


def _evaluate_live_xero_payment_rows(
    context: Dict[str, Any],
    rows: list[Dict[str, Any]],
) -> Dict[str, Any]:
    filtered: list[Dict[str, Any]] = []
    for row in rows:
        if _extract_payment_status(row) == "DELETED":
            continue
        if _payment_matches_invoice_context(row, context):
            filtered.append(row)

    if not filtered:
        return {
            "verified": False,
            "matched": False,
            "reconciled": None,
            "reason": "live_payment_not_found",
            "matched_payment_id": None,
        }

    filtered.sort(key=lambda row: _extract_payment_date_value(row) or datetime.min, reverse=True)
    latest = filtered[0]
    reconciled = _extract_payment_reconciled_flag(latest)
    matched_payment_id = _extract_payment_id(latest)
    payment_status = _extract_payment_status(latest) or None

    if reconciled is True:
        return {
            "verified": True,
            "matched": True,
            "reconciled": True,
            "reason": "live_payment_is_reconciled",
            "matched_payment_id": matched_payment_id,
            "payment_status": payment_status,
        }
    if reconciled is False:
        return {
            "verified": False,
            "matched": True,
            "reconciled": False,
            "reason": "live_payment_not_reconciled",
            "matched_payment_id": matched_payment_id,
            "payment_status": payment_status,
        }
    return {
        "verified": False,
        "matched": True,
        "reconciled": None,
        "reason": "live_payment_reconcile_flag_missing",
        "matched_payment_id": matched_payment_id,
        "payment_status": payment_status,
    }


def _extract_live_invoice_context(
    task_data: Dict[str, Any],
    reconciliation_result: Dict[str, Any],
) -> Dict[str, Any]:
    extracted = task_data.get("extracted_data")
    extracted = extracted if isinstance(extracted, dict) else {}
    accounting_publish = extracted.get("accounting_publish")
    accounting_publish = accounting_publish if isinstance(accounting_publish, dict) else {}
    payment_meta = accounting_publish.get("payment")
    payment_meta = payment_meta if isinstance(payment_meta, dict) else {}

    amount = extracted.get("amount")
    try:
        amount = float(amount) if amount is not None else None
    except (TypeError, ValueError):
        amount = None

    return {
        "invoice_id": _to_text(
            accounting_publish.get("provider_record_id")
            or reconciliation_result.get("provider_record_id")
            or reconciliation_result.get("invoice_id")
        )
        or None,
        "invoice_number": _to_text(
            extracted.get("invoice_number")
            or extracted.get("invoice_id")
            or accounting_publish.get("invoice_number")
        )
        or None,
        "reference": _to_text(extracted.get("reference") or accounting_publish.get("reference")) or None,
        "vendor": _to_text(
            extracted.get("contact_name")
            or extracted.get("vendor_name")
            or extracted.get("vendor")
            or extracted.get("payee")
        )
        or None,
        "amount": amount,
        "stored_payment_id": _to_text(payment_meta.get("provider_record_id")) or None,
    }


def _load_accountingcli_token_key() -> str:
    return _to_text(
        getattr(settings, "ACCOUNTINGCLI_TOKEN_ENCRYPTION_KEY", "")
        or os.getenv("ACCOUNTINGCLI_TOKEN_ENCRYPTION_KEY", "")
    )


def _decrypt_accounting_tool_token(encrypted_token: str) -> Dict[str, Any]:
    key = _load_accountingcli_token_key()
    if not key:
        raise RuntimeError("ACCOUNTINGCLI_TOKEN_ENCRYPTION_KEY is not configured")
    if not encrypted_token:
        raise RuntimeError("missing encrypted accounting tool token")
    try:
        plaintext = Fernet(key.encode()).decrypt(encrypted_token.encode()).decode()
    except InvalidToken as exc:
        raise RuntimeError("failed to decrypt accounting tool token") from exc
    payload = json.loads(plaintext)
    if not isinstance(payload, dict):
        raise RuntimeError("accounting tool token payload is invalid")
    return payload


async def _load_xero_tool_connection(
    *,
    business_profile_id: str,
    owner_user_id: str,
) -> Optional[AccountingToolConnection]:
    async with get_async_session() as db:
        result = await db.execute(
            select(AccountingToolConnection)
            .where(
                AccountingToolConnection.business_profile_id == business_profile_id,
                AccountingToolConnection.user_id == owner_user_id,
                AccountingToolConnection.provider == "xero",
            )
            .order_by(AccountingToolConnection.updated_at.desc())
        )
        return result.scalars().first()


async def _fetch_live_xero_invoice(
    *,
    business_profile_id: str,
    owner_user_id: str,
    invoice_id: str,
) -> Dict[str, Any]:
    connection = await _load_xero_tool_connection(
        business_profile_id=business_profile_id,
        owner_user_id=owner_user_id,
    )
    if not connection:
        return {
            "available": False,
            "applicable": True,
            "verified": False,
            "reason": "missing_tool_connection",
        }

    token_payload = _decrypt_accounting_tool_token(str(connection.token_encrypted or ""))
    access_token = _to_text(
        token_payload.get("access_token")
        or token_payload.get("accessToken")
        or token_payload.get("token")
    )
    tenant_id = _to_text(connection.tenant_id or token_payload.get("tenant_id") or token_payload.get("tenantId"))
    if not access_token:
        return {
            "available": False,
            "applicable": True,
            "verified": False,
            "reason": "missing_access_token",
        }
    if not tenant_id:
        return {
            "available": False,
            "applicable": True,
            "verified": False,
            "reason": "missing_tenant_id",
        }

    url = f"https://api.xero.com/api.xro/2.0/Invoices/{invoice_id}"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Xero-tenant-id": tenant_id,
        "Accept": "application/json",
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(url, headers=headers)
        if response.is_error:
            detail = (response.text or "").strip()
            return {
                "available": False,
                "applicable": True,
                "verified": False,
                "reason": "live_invoice_fetch_failed",
                "http_status": response.status_code,
                "error": detail[:500],
            }
        payload = response.json()
        rows = _coerce_invoice_rows(payload)
        return {
            "available": True,
            "applicable": True,
            "verified": False,
            "reason": "live_invoice_fetched",
            "rows": rows,
        }


async def _verify_reconciliation_via_api(
    task_data: Dict[str, Any],
    reconciliation_result: Dict[str, Any],
) -> Dict[str, Any]:
    provider = _to_text(task_data.get("provider")).lower() or "xero"
    owner_user_id = _to_text(task_data.get("owner_user_id"))
    business_profile_id = _to_text(task_data.get("business_profile_id"))
    target_transaction_id = _extract_task_transaction_id(task_data, reconciliation_result)

    if provider != "xero":
        return {"available": False, "applicable": False, "verified": False, "reason": "provider_not_supported"}
    if not business_profile_id or not owner_user_id:
        return {"available": False, "applicable": False, "verified": False, "reason": "missing_connection_context"}

    live_invoice_context = _extract_live_invoice_context(task_data, reconciliation_result)
    live_invoice_id = _to_text(live_invoice_context.get("invoice_id")) or None
    live_invoice_verification: Optional[Dict[str, Any]] = None

    if live_invoice_id:
        try:
            live_invoice_response = await _fetch_live_xero_invoice(
                business_profile_id=business_profile_id,
                owner_user_id=owner_user_id,
                invoice_id=live_invoice_id,
            )
            if bool(live_invoice_response.get("available")):
                invoice_rows = _coerce_invoice_rows(live_invoice_response.get("rows"))
                matched_invoice = None
                target_invoice_id = _extract_invoice_id(live_invoice_id)
                for row in invoice_rows:
                    row_invoice_id = _extract_invoice_id(
                        row.get("InvoiceID")
                        or row.get("invoice_id")
                        or row.get("id")
                    )
                    if target_invoice_id and row_invoice_id == target_invoice_id:
                        matched_invoice = row
                        break
                if matched_invoice is None and invoice_rows:
                    matched_invoice = invoice_rows[0]

                if matched_invoice is not None:
                    payment_rows = _coerce_payment_rows(matched_invoice.get("Payments"))
                    live_invoice_verification = {
                        "available": True,
                        "applicable": True,
                        "provider": "xero",
                        "invoice_id": live_invoice_id,
                        "invoice_number": _extract_invoice_number(matched_invoice),
                        "invoice_reference": _extract_invoice_reference(matched_invoice),
                        "invoice_contact_name": _extract_invoice_contact_name(matched_invoice),
                        "payments_scanned": len(payment_rows),
                        **_evaluate_live_xero_payment_rows(live_invoice_context, payment_rows),
                    }
                else:
                    live_invoice_verification = {
                        "available": True,
                        "applicable": True,
                        "verified": False,
                        "provider": "xero",
                        "invoice_id": live_invoice_id,
                        "reason": "live_invoice_not_found",
                    }
            else:
                live_invoice_verification = {
                    "provider": "xero",
                    "invoice_id": live_invoice_id,
                    **{k: v for k, v in live_invoice_response.items() if k != "rows"},
                }
        except Exception as exc:
            live_invoice_verification = {
                "available": False,
                "applicable": True,
                "verified": False,
                "provider": "xero",
                "invoice_id": live_invoice_id,
                "reason": "live_invoice_verification_unavailable",
                "error": str(exc)[:500],
            }

        if live_invoice_verification and live_invoice_verification.get("verified"):
            return {
                "target_transaction_id": target_transaction_id,
                **live_invoice_verification,
            }

    bank_tx_verification: Optional[Dict[str, Any]] = None
    if target_transaction_id:
        try:
            from app.services.tool_runtime.accounting_adapter import AccountingToolAdapter
            from app.services.tool_runtime.base import ToolIntent

            adapter = AccountingToolAdapter()
            args: Dict[str, Any] = {
                "business_profile_id": business_profile_id,
                "provider": "xero",
            }
            since = _derive_bank_tx_since(task_data)
            if since:
                args["since"] = since

            response = await adapter.execute(
                ToolIntent(tool="accounting", operation="list_bank_transactions", args=args),
                actor_user_id=owner_user_id,
            )
            rows = _coerce_bank_transaction_rows(response.get("result"))
            verdict = _evaluate_api_reconciliation_rows(target_transaction_id, rows)
            bank_tx_verification = {
                "available": True,
                "applicable": True,
                "target_transaction_id": target_transaction_id,
                "provider": "xero",
                "rows_scanned": len(rows),
                "since": since,
                **verdict,
            }
        except Exception as exc:
            bank_tx_verification = {
                "available": False,
                "applicable": True,
                "verified": False,
                "reason": "api_verification_unavailable",
                "target_transaction_id": target_transaction_id,
                "provider": "xero",
                "error": str(exc)[:500],
            }
        if bank_tx_verification.get("verified"):
            return bank_tx_verification

    if live_invoice_verification is not None:
        return {
            "target_transaction_id": target_transaction_id,
            **live_invoice_verification,
        }
    if bank_tx_verification is not None:
        return bank_tx_verification
    return {
        "available": False,
        "applicable": False,
        "verified": False,
        "provider": "xero",
        "target_transaction_id": target_transaction_id,
        "reason": "missing_transaction_id" if not target_transaction_id else "missing_invoice_context",
    }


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
        # In session-only mode we never automate login. If the probe can classify a
        # deterministic block reason (login wall, WAF, policy), we require takeover.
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
    timeout=settings.BOOKKEEPER_CHOREO_TIMEOUT_SECONDS,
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
    ctx.data.get("business_profile_id")

    logger.info(f"Starting bookkeeper processing for task {task_id}")

    heartbeat_task: Optional[asyncio.Task] = None
    try:
        # Step 1: Load and lease task (atomically with advisory lock)
        task_data = await step.run("load-task", lambda: _load_bookkeeper_task(task_id))
        if not task_data:
            logger.info(f"Task {task_id} not loadable — skipping")
            return {"outcome": "skipped", "reason": "task_not_loadable"}

        # Start lease heartbeat while task is executing
        heartbeat_task = _start_task_lease_heartbeat(task_id, "bookkeeper-worker")

        # Create a dedicated bookkeeper fork so events don't append to the research fork.
        try:
            async with get_async_session() as db:
                bk_fork = await ds.create_fork(
                    db,
                    session_id=UUID(task_id),
                    created_by="bookkeeper-worker",
                    reason="bookkeeper_orchestration",
                )
                await db.commit()
                _bk_fork_ids[task_id] = bk_fork.id
        except Exception as _fork_err:
            logger.warning(f"Failed to create bookkeeper fork for task {task_id}: {_fork_err}")

        # Emit trace: task leased
        await _emit_trace(task_id, ds.DurableSessionEventTypes.TASK_LEASED, {
            "worker_id": "bookkeeper-worker",
            "task_type": "bookkeeping",
        })

        reconciliation_step_name = _resolve_reconciliation_step_name(task_data)
        if reconciliation_step_name == "bank_reconciliation_paid_match":
            from app.services.bookkeeper_paid_match_v2 import (
                run_paid_match_v2,
                should_use_paid_match_v2,
            )

            if should_use_paid_match_v2(task_data, reconciliation_step_name):
                logger.info("Task %s: routing into paid-match v2 worker path", task_id)
                return await run_paid_match_v2(ctx, step, task_data)

        # Step 2: Execute reconciliation — Agent 1
        await _emit_trace(task_id, ds.DurableSessionEventTypes.BROWSER_EXECUTION_STARTED, {
            "step": reconciliation_step_name.replace("_", "-"),
            "agent": "bookkeeper-agent-1",
        })
        reconciliation_result = await step.run(
            reconciliation_step_name.replace("_", "-"),
            lambda: _execute_browser_step(task_data, reconciliation_step_name)
        )

        # Store execution history in extracted_data for frontend timeline
        history = reconciliation_result.get("history") or []
        if history:
            await _store_execution_timeline(task_id, history)
            # Also store a resume cursor so follow-up runs can start from an anchored URL/milestone.
            await _store_bookkeeper_resume_cursor(
                task_id,
                task_data=task_data,
                history=history,
                output=reconciliation_result.get("output"),
            )

        await _emit_trace(task_id, ds.DurableSessionEventTypes.BROWSER_EXECUTION_COMPLETED, {
            "step": reconciliation_step_name.replace("_", "-"),
            "agent": "bookkeeper-agent-1",
            "success": bool(reconciliation_result.get("success")),
            "matched": bool(reconciliation_result.get("reconciled", reconciliation_result.get("matched", False))),
            "history_count": len(history),
        })
        await _emit_trace(task_id, ds.DurableSessionEventTypes.RAW_OUTPUT_CAPTURED, {
            "output_type": "reconciliation_result",
            "has_evidence": bool(reconciliation_result.get("evidence")),
        })
        evidence = reconciliation_result.get("evidence") or {}
        await _emit_trace(task_id, ds.DurableSessionEventTypes.EXTRACTION_COMPUTED, {
            "evidence": evidence if isinstance(evidence, dict) else {},
            "milestone": _infer_resume_milestone(history),
        })
        await _emit_bookkeeper_step_traces(task_id, history, evidence)

        # Grace-retry path: _execute_browser_step detected login_wall within the post-takeover
        # grace window and returned post_takeover_grace_active=True instead of escalating.
        # Persist the incremented retry counter and re-run the reconciliation step once.
        if reconciliation_result.get("post_takeover_grace_active"):
            grace_retries_used = int(reconciliation_result.get("post_takeover_grace_retries_used") or 1)
            # Persist counter into extracted_data so the next _execute_browser_step call sees it.
            try:
                async with get_async_session() as _db:
                    _grace_task_res = await _db.execute(
                        select(Task).where(Task.id == UUID(task_id))
                    )
                    _grace_task = _grace_task_res.scalar_one_or_none()
                    if _grace_task:
                        _grace_data = dict(_grace_task.extracted_data) if isinstance(_grace_task.extracted_data, dict) else {}
                        _grace_data["post_takeover_grace_retries_used"] = grace_retries_used
                        _grace_data["auth_probe_final_url"] = reconciliation_result.get("auth_probe_final_url")
                        _grace_task.extracted_data = _grace_data
                        await _db.commit()
                        # Propagate into task_data so the lambda below sees fresh extracted_data.
                        task_data = dict(task_data)
                        task_data["extracted_data"] = _grace_data
            except Exception as _grace_err:
                logger.warning("Task %s: failed to persist grace retry counter: %s", task_id, _grace_err)

            await asyncio.sleep(5)  # brief pause — give Xero SSO session time to propagate
            reconciliation_result = await step.run(
                f"{reconciliation_step_name.replace('_', '-')}-grace-retry-{grace_retries_used}",
                lambda: _execute_browser_step(task_data, reconciliation_step_name),
            )
            # Re-collect history from grace retry result for timeline/cursor persistence below.
            history = reconciliation_result.get("history") or history
            evidence = reconciliation_result.get("evidence") or evidence

        blocked_reason = str(reconciliation_result.get("blocked_reason") or "")
        auth_state = str(reconciliation_result.get("auth_state") or "")
        probe_final_url = str(reconciliation_result.get("auth_probe_final_url") or "")
        evidence_final_url = ""
        if isinstance(evidence, dict):
            evidence_final_url = str(evidence.get("final_url") or "")
        explicit_login_observed = (
            _is_explicit_xero_login_url(probe_final_url)
            or _is_explicit_xero_login_url(evidence_final_url)
        )

        # Guardrail: do not short-circuit to takeover when auth probe is healthy and
        # there is no explicit login page URL. Continue to deterministic completion gates.
        if (
            blocked_reason in AUTH_WALL_BLOCK_REASONS
            and auth_state == "authenticated"
            and not explicit_login_observed
        ):
            await _emit_trace(task_id, ds.DurableSessionEventTypes.RECONCILIATION_GATE_FAILED, {
                "reason": "auth_wall_ignored_authenticated_probe",
                "blocked_reason": blocked_reason,
                "auth_state": auth_state,
                "probe_final_url": probe_final_url or None,
                "final_url": evidence_final_url or None,
            })
            logger.warning(
                "Task %s: ignoring blocked_reason=%s due to authenticated probe and no explicit login URL",
                task_id,
                blocked_reason,
            )
            blocked_reason = ""
            reconciliation_result["blocked_reason"] = ""
            reconciliation_result["reauth_handoff_required"] = False

        no_browser_trajectory = not bool(history) and not bool(evidence)
        if (
            blocked_reason in {"", "unknown", "timeout"}
            and auth_state == "authenticated"
            and not explicit_login_observed
            and no_browser_trajectory
        ):
            blocked_reason = "infra_unavailable"
            reconciliation_result["blocked_reason"] = blocked_reason
            original_error = str(reconciliation_result.get("error") or "browser produced no usable trajectory")
            if not original_error.lower().startswith("infra_unavailable:"):
                reconciliation_result["error"] = f"infra_unavailable: {original_error}"
            await _emit_trace(task_id, ds.DurableSessionEventTypes.RECONCILIATION_GATE_FAILED, {
                "reason": "infra_zero_trajectory",
                "blocked_reason": blocked_reason,
                "auth_state": auth_state,
                "probe_final_url": probe_final_url or None,
                "final_url": evidence_final_url or None,
            })

        if blocked_reason in AUTH_WALL_BLOCK_REASONS:
            # Persist resume cursor even on auth-wall exits (useful after takeover).
            await _store_bookkeeper_resume_cursor(
                task_id,
                task_data=task_data,
                history=history,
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
                probe_final_url=reconciliation_result.get("auth_probe_final_url"),
                probe_blocked_reason=reconciliation_result.get("blocked_reason"),
                probe_authenticated=reconciliation_result.get("probe_authenticated"),
                probe_message=str(reconciliation_result.get("error") or "") or None,
            )
            return {
                "task_id": task_id,
                "outcome": "needs_context",
                "blocked_reason": blocked_reason,
                "steps_completed": step.get_completed_steps(),
            }

        # NOTE: Do not fail immediately on a non-empty `error`.
        # The browser-service may still return deterministic evidence showing reconciliation
        # succeeded even if the LLM output contract was violated or the UI was flaky.
        # We run both completion gates first (JSON contract, then evidence) to avoid
        # "reconciled in Xero" but "pending in Console" retries.

        # Step 3: Deterministic API verification (fast-path) when Xero transaction id is available.
        # If API verification cannot confirm, we fall back to browser/json/evidence gates.
        completion_gate = "none"
        completion_gate_reason = None
        api_verify_enabled = bool(getattr(settings, "BOOKKEEPER_API_RECONCILIATION_VERIFY_ENABLED", True))
        api_verification: Dict[str, Any] = {"verified": False, "reason": "disabled"}
        if api_verify_enabled:
            await _emit_trace(task_id, ds.DurableSessionEventTypes.STEP_STARTED, {
                "step": "verify-reconciliation-api",
            })
            api_verification = await step.run(
                "verify-reconciliation-api",
                lambda: _verify_reconciliation_via_api(task_data, reconciliation_result),
            )
            await _emit_trace(task_id, ds.DurableSessionEventTypes.STEP_COMPLETED, {
                "step": "verify-reconciliation-api",
                "verified": bool(api_verification.get("verified")),
                "reason": api_verification.get("reason"),
                "available": bool(api_verification.get("available")),
                "applicable": bool(api_verification.get("applicable")),
                "target_transaction_id": api_verification.get("target_transaction_id"),
                "matched_transaction_id": api_verification.get("matched_transaction_id"),
            })
            if api_verification.get("verified"):
                completion_gate = "api"
                completion_gate_reason = str(api_verification.get("reason") or "api_is_reconciled")
                reconciliation_result.setdefault("reconciled", True)
                reconciliation_result.setdefault("success", True)
                reconciliation_result["api_verification"] = {
                    "provider": api_verification.get("provider"),
                    "target_transaction_id": api_verification.get("target_transaction_id"),
                    "matched_transaction_id": api_verification.get("matched_transaction_id"),
                    "rows_scanned": api_verification.get("rows_scanned"),
                    "reason": api_verification.get("reason"),
                }
                await _emit_trace(task_id, ds.DurableSessionEventTypes.RECONCILIATION_GATE_PASSED, {
                    "gate": "api_reconciliation_status",
                    "reason": api_verification.get("reason"),
                    "target_transaction_id": api_verification.get("target_transaction_id"),
                    "matched_transaction_id": api_verification.get("matched_transaction_id"),
                })

        # Step 3b: Browser verification — Agent 2 (read-only, independent confirmation).
        # Only needed when API verification did not already pass.
        should_run_browser_verification = _should_run_browser_verification(
            task_data,
            reconciliation_step_name,
        )
        if completion_gate not in {"api"} and should_run_browser_verification:
            await _emit_trace(task_id, ds.DurableSessionEventTypes.BROWSER_EXECUTION_STARTED, {
                "step": "verify-reconciliation-browser",
                "agent": "bookkeeper-agent-2",
            })
            browser_verification = await step.run(
                "verify-reconciliation-browser",
                lambda: _execute_verification_step(task_data, reconciliation_result),
            )
            await _emit_trace(task_id, ds.DurableSessionEventTypes.BROWSER_EXECUTION_COMPLETED, {
                "step": "verify-reconciliation-browser",
                "agent": "bookkeeper-agent-2",
                "verified": bool(browser_verification.get("verified")),
                "found_transaction": bool(browser_verification.get("found_transaction")),
            })
            if browser_verification.get("verified"):
                completion_gate = "browser_verification"
                completion_gate_reason = "browser_agent_confirmed_reconciled"
                reconciliation_result.setdefault("reconciled", True)
                reconciliation_result.setdefault("success", True)
                await _emit_trace(task_id, ds.DurableSessionEventTypes.RECONCILIATION_GATE_PASSED, {
                    "gate": "browser_verification",
                    "found_transaction": browser_verification.get("found_transaction"),
                })
        elif completion_gate not in {"api"}:
            await _emit_trace(task_id, ds.DurableSessionEventTypes.STEP_SKIPPED, {
                "step_name": "verify_reconciliation_browser_fallback",
                "reason": "paid_match_uses_api_and_evidence_only",
            })

        # Step 4: Verify reconciliation entry (primary JSON contract gate — runs if Agent 2 did not confirm)
        if completion_gate not in {"browser_verification", "api"}:
            verification = await step.run(
                "verify-reconciliation",
                lambda: _verify_reconciliation(task_data, reconciliation_result),
            )
        else:
            verification = {"verified": True}  # browser_verification already passed

        # Explicit constraint violation: stop automation and require manual review.
        if not verification.get("verified") and verification.get("manual_review_required"):
            details = dict(reconciliation_result) if isinstance(reconciliation_result, dict) else {}
            details.pop("_storage_state", None)
            details.update({k: verification.get(k) for k in ("expected_account_code", "reported_account_code")})
            await step.run(
                "manual-review-required",
                lambda: _mark_task_manual_review_required(
                    task_id,
                    reason=str(verification.get("error") or "Manual review required"),
                    details=details,
                ),
            )
            await _emit_trace(
                task_id,
                ds.DurableSessionEventTypes.GRADUATION_FAILED,
                {
                    "outcome": "manual_review_required",
                    "reason": "account_code_mismatch",
                    "expected_account_code": verification.get("expected_account_code"),
                    "reported_account_code": verification.get("reported_account_code"),
                },
            )
            return {
                "task_id": task_id,
                "outcome": "manual_review_required",
                "steps_completed": step.get_completed_steps(),
            }

        if completion_gate not in {"browser_verification", "api"}:
            # Step 4b: Evidence-based approval fallback (deterministic, no LLM)
            evidence_verification = await step.run(
                "verify-reconciliation-evidence",
                lambda: _verify_reconciliation_evidence(task_data, reconciliation_result),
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

        # If both gates failed and we have an error, propagate it now so Choreo retries
        # (or we escalate after max attempts).
        if completion_gate not in {"api", "browser_verification", "evidence"} and reconciliation_result.get("error"):
            raise RuntimeError(f"Bank reconciliation failed: {reconciliation_result['error']}")

        # Step 5: Capture recording
        recording_data = await step.run(
            "capture-recording",
            lambda: _capture_recording(reconciliation_result),
        )

        # Step 6: Complete or fail task
        if completion_gate in {"api", "browser_verification", "evidence"}:
            completion_payload = dict(reconciliation_result) if isinstance(reconciliation_result, dict) else {}
            completion_payload.pop("_storage_state", None)
            completion_payload["completion_gate"] = completion_gate
            completion_payload["completion_gate_reason"] = completion_gate_reason
            await step.run(
                "finish-bookkeeping",
                lambda: _complete_task(task_id, completion_payload, recording_data)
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
            # Verification failed.
            # If we've exhausted attempts, stop automation and require manual review rather than
            # leaving the task as a generic FAILED with unclear next action.
            attempt_count = int(task_data.get("attempt_count") or 1)
            max_attempts = int(task_data.get("max_attempts") or 3)
            verification_error = str(verification.get("error") or "Unknown error")

            if attempt_count >= max_attempts:
                reason = f"Verification failed after {attempt_count}/{max_attempts} attempts: {verification_error}"
                details = dict(reconciliation_result) if isinstance(reconciliation_result, dict) else {}
                details.pop("_storage_state", None)
                # Add a small snapshot of what we expected.
                extracted = task_data.get("extracted_data") if isinstance(task_data.get("extracted_data"), dict) else {}
                if isinstance(extracted, dict):
                    details.setdefault("expected_vendor", extracted.get("contact_name") or extracted.get("vendor"))
                    details.setdefault("expected_amount", extracted.get("amount"))
                    details.setdefault("expected_currency", extracted.get("currency"))
                    # Commonly-used account code hint.
                    try:
                        li0 = (extracted.get("line_items") or [None])[0] if isinstance(extracted.get("line_items"), list) else None
                        if isinstance(li0, dict):
                            details.setdefault("expected_account_code", li0.get("account_code") or li0.get("accountCode"))
                    except Exception:
                        pass

                await step.run(
                    "manual-review-required",
                    lambda: _mark_task_manual_review_required(task_id, reason=reason, details=details),
                )
                await _emit_trace(
                    task_id,
                    ds.DurableSessionEventTypes.GRADUATION_FAILED,
                    {
                        "outcome": "manual_review_required",
                        "reason": "verification_failed_max_attempts",
                        "attempt_count": attempt_count,
                        "max_attempts": max_attempts,
                        "error": verification_error[:500],
                    },
                )
                return {
                    "task_id": task_id,
                    "outcome": "manual_review_required",
                    "steps_completed": step.get_completed_steps(),
                }

            # Otherwise, trigger Choreo retry.
            raise RuntimeError(f"Reconciliation verification failed: {verification_error}")

    except Exception as e:
        logger.error(f"Bookkeeper processing failed for task {task_id}: {e}")
        error_text = str(e)
        blocked_reason = _classify_blocked_reason(error_text)
        infra_failure = blocked_reason == "infra_unavailable"

        # Track repeated failures and escalate after 3 attempts
        attempt_count = task_data.get("attempt_count", 1)
        if attempt_count >= 3 and not infra_failure:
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
            "retryable": True if infra_failure else attempt_count < 3,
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

            extracted_for_mode = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
            if _bookkeeping_mode(extracted_for_mode) == "api_publish":
                logger.info("Task %s is in api_publish mode; skipping browser bookkeeping worker", task_id)
                return None

            provider = _to_text(extracted_for_mode.get("provider")).lower() or None
            owner_user_id = (
                _to_text(extracted_for_mode.get("source_connection_user_id"))
                or _to_text(extracted_for_mode.get("source_connection_owner_user_id"))
                or None
            )
            if task.source_connection_id:
                try:
                    source_conn = await db.get(IntegrationConnection, task.source_connection_id)
                    if source_conn:
                        provider = _to_text(source_conn.provider).lower() or provider
                        if source_conn.connected_by:
                            owner_user_id = str(source_conn.connected_by)
                except Exception as exc:
                    logger.debug("Task %s: failed to resolve source connection context: %s", task_id, exc)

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
                "source_connection_id": str(task.source_connection_id) if task.source_connection_id else None,
                "provider": provider,
                "owner_user_id": owner_user_id,
                "extracted_data": task.extracted_data or {},
                "attempt_count": task.attempt_count,
                "max_attempts": task.max_attempts,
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
                "cookies": _sanitize_cookies(stored.cookies or []),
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
                    "cookies": _sanitize_cookies(stored.cookies or []),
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
                    "cookies": _sanitize_cookies(stored.cookies or []),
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
                "cookies": _sanitize_cookies(stored.cookies or []),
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
                    cookies = _sanitize_cookies(decrypted if isinstance(decrypted, list) else [])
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
                                cookies = _sanitize_cookies(parsed if isinstance(parsed, list) else [])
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

        # Prefer one-shot takeover storage_state (cookies + origins) when freshly available.
        # Fallback order:
        # 1) managed-auth takeover storage_state
        # 2) BrowserContextRequest-provided context
        # 3) StoredBrowserContext cookies
        browser_ctx: Dict[str, Any] = {}
        auth_handoff_source = "cookies_only"
        takeover_storage_state_used = False
        takeover_storage_state = (
            base_extracted_data.get("bookkeeper_takeover_storage_state")
            if isinstance(base_extracted_data, dict)
            else None
        )
        takeover_storage_state_at = (
            base_extracted_data.get("bookkeeper_takeover_storage_state_at")
            if isinstance(base_extracted_data, dict)
            else None
        )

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
        cookies: list[dict[str, Any]] = []
        origins: list[dict[str, Any]] = []
        if isinstance(takeover_storage_state, dict):
            takeover_fresh = True
            if isinstance(takeover_storage_state_at, str) and takeover_storage_state_at:
                try:
                    takeover_age_s = (
                        datetime.utcnow() - datetime.fromisoformat(takeover_storage_state_at)
                    ).total_seconds()
                    takeover_ttl_s = int(getattr(settings, "BOOKKEEPER_AUTH_PROBE_TTL_SECONDS", 300) or 300)
                    takeover_fresh = takeover_age_s <= max(30, takeover_ttl_s)
                except (TypeError, ValueError):
                    takeover_fresh = True
            if takeover_fresh:
                raw_cookies = takeover_storage_state.get("cookies")
                raw_origins = takeover_storage_state.get("origins")
                if isinstance(raw_cookies, list):
                    cookies = _sanitize_cookies(raw_cookies)
                if isinstance(raw_origins, list):
                    origins = [dict(o) for o in raw_origins if isinstance(o, dict)]
                if cookies:
                    auth_handoff_source = "storage_state"
                    takeover_storage_state_used = True
                    logger.info(
                        "Task %s: using one-shot takeover storage_state (%s cookies, %s origins)",
                        task_id,
                        len(cookies),
                        len(origins),
                    )

        if not cookies:
            browser_ctx = await _get_browser_context(task_data)
            cookies = _sanitize_cookies(browser_ctx.get("cookies", [])) if isinstance(browser_ctx, dict) else []
            origins = []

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
            "origins": origins if isinstance(origins, list) else [],
        }

        # Post-takeover probe-skip: if a takeover completed very recently, skip the upfront
        # deterministic probe entirely.  The probe spins up a new Playwright context and injects
        # the stored cookies; Xero's SSO backend invalidates server-side session tokens within
        # seconds of the agent-auth-service closing its browser, so the probe will always land
        # on login.xero.com even for a freshly-authenticated session.  Instead, assume
        # authenticated and let the browser-use execution step self-report any auth failure.
        _skip_probe = False
        _pt_takeover_at_str = (
            base_extracted_data.get("takeover_completed_at")
            if isinstance(base_extracted_data, dict)
            else None
        )
        if _pt_takeover_at_str and auth_handoff_source == "storage_state":
            try:
                _pt_grace_s = int(getattr(settings, "BOOKKEEPER_POST_TAKEOVER_GRACE_SECONDS", 90))
                _pt_since = (datetime.utcnow() - datetime.fromisoformat(_pt_takeover_at_str)).total_seconds()
                if _pt_since <= _pt_grace_s:
                    _skip_probe = True
                    logger.info(
                        "bookkeeper_skip_probe_post_takeover task_id=%s seconds_since_takeover=%.1f",
                        task_id,
                        _pt_since,
                    )
            except (ValueError, TypeError):
                pass  # Malformed timestamp — fall through to normal probe
        elif _pt_takeover_at_str and auth_handoff_source != "storage_state":
            logger.info(
                "bookkeeper_post_takeover_no_skip task_id=%s handoff_source=%s",
                task_id,
                auth_handoff_source,
            )

        if not _skip_probe:
            # Deterministic auth probe (LLM-free).
            # Must be bounded: if the browser-service hangs, treat as a timeout so the task can
            # be retried or handed off.
            probe_timeout_s = float(getattr(settings, "BOOKKEEPER_AUTH_PROBE_TIMEOUT_SECONDS", 8.0) or 8.0)
            try:
                probe = await asyncio.wait_for(
                    bookkeeper_browser_agent.probe_auth(task_id=task_id, storage_state=storage_state),
                    timeout=probe_timeout_s,
                )
            except asyncio.TimeoutError:
                return {
                    "success": False,
                    "blocked_reason": "infra_unavailable",
                    "error": f"infra_unavailable: auth probe exceeded {probe_timeout_s}s",
                }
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
                _effective_blocked_reason = terminal_blocked_reason or probe_blocked_reason or "login_wall"

                # Post-takeover grace: if a takeover completed very recently and we haven't yet
                # exhausted grace retries, return a retryable signal instead of escalating to
                # needs_context. The choreo function will sleep briefly and re-run this step.
                _grace_seconds = int(getattr(settings, "BOOKKEEPER_POST_TAKEOVER_GRACE_SECONDS", 90))
                _grace_max_retries = int(getattr(settings, "BOOKKEEPER_POST_TAKEOVER_RETRY_COUNT", 1))
                _takeover_completed_at_str = (
                    base_extracted_data.get("takeover_completed_at")
                    if isinstance(base_extracted_data, dict)
                    else None
                )
                _grace_retries_used = int(
                    base_extracted_data.get("post_takeover_grace_retries_used", 0)
                    if isinstance(base_extracted_data, dict)
                    else 0
                )
                if (
                    _effective_blocked_reason in AUTH_WALL_BLOCK_REASONS
                    and _takeover_completed_at_str
                    and _grace_retries_used < _grace_max_retries
                ):
                    try:
                        _takeover_ts = datetime.fromisoformat(_takeover_completed_at_str)
                        _seconds_since = (datetime.utcnow() - _takeover_ts).total_seconds()
                        if _seconds_since <= _grace_seconds:
                            logger.warning(
                                "bookkeeper_post_takeover_grace task_id=%s seconds_since_takeover=%.1f "
                                "probe_final_url=%s blocked_reason=%s grace_retry=%d/%d",
                                task_id,
                                _seconds_since,
                                probe_final_url,
                                _effective_blocked_reason,
                                _grace_retries_used + 1,
                                _grace_max_retries,
                            )
                            await _emit_trace(
                                task_id,
                                ds.DurableSessionEventTypes.AUTH_PROBE_UNAUTHENTICATED,
                                {
                                    "grace_active": True,
                                    "seconds_since_takeover": round(_seconds_since, 1),
                                    "grace_retry": _grace_retries_used + 1,
                                    "probe_final_url": probe_final_url,
                                    "blocked_reason": _effective_blocked_reason,
                                    "auth_mode": auth_mode,
                                },
                            )
                            return {
                                "error": "Post-takeover grace retry: session may still be propagating.",
                                "matched": False,
                                "history": [],
                                "blocked_reason": None,  # not an auth-wall escalation
                                "auth_state": "unknown",
                                "post_takeover_grace_active": True,
                                "post_takeover_grace_retries_used": _grace_retries_used + 1,
                                "auth_probe_final_url": probe_final_url,
                                "auth_probe_at": reauth_requested_at,
                                "auth_profile_state": auth_profile_state,
                                "bookkeeper_auth_handoff_source": auth_handoff_source,
                            }
                    except (ValueError, TypeError):
                        pass  # Malformed timestamp — fall through to normal handoff

                logger.warning(
                    "bookkeeper_auth_handoff task_id=%s auth_state=%s blocked_reason=%s "
                    "probe_final_url=%s seconds_since_takeover=%.1f retry_owner=choreo",
                    task_id,
                    auth_state,
                    _effective_blocked_reason,
                    probe_final_url,
                    (datetime.utcnow() - datetime.fromisoformat(_takeover_completed_at_str)).total_seconds()
                    if _takeover_completed_at_str
                    else -1.0,
                )
                await _emit_trace(
                    task_id,
                    ds.DurableSessionEventTypes.TAKEOVER_REQUIRED,
                    {
                        "auth_state": auth_state,
                        "auth_mode": auth_mode,
                        "blocked_reason": _effective_blocked_reason,
                        "probe_final_url": probe_final_url,
                    },
                )
                return {
                    "error": probe_message or "Xero authentication required. Manual takeover is required.",
                    "matched": False,
                    "history": [],
                    "blocked_reason": _effective_blocked_reason,
                    "auth_state": auth_state,
                    "context_quality_score": context_quality_score,
                    "context_freshness_seconds": int(context_age_seconds) if context_age_seconds is not None else None,
                    "reauth_handoff_required": True,
                    "auth_policy": auth_mode,
                    "auth_probe_final_url": probe_final_url,
                    "auth_probe_at": reauth_requested_at,
                    "auth_profile_state": auth_profile_state,
                    "reauth_requested_at": reauth_requested_at,
                    "bookkeeper_auth_handoff_source": auth_handoff_source,
                }

        else:
            # Post-takeover skip: assume authenticated and proceed directly to execution.
            # The browser-use agent will encounter any auth failure naturally during navigation
            # and report it in its history — no worse than the current outcome, but gives the
            # live session a real chance to work before deciding it needs another takeover.
            probe_authenticated = True
            auth_state = "authenticated"
            allow_login = False
            requires_handoff = False
            terminal_blocked_reason = None
            auth_profile_state = "unknown"
            await _emit_trace(
                task_id,
                ds.DurableSessionEventTypes.AUTH_PREFLIGHT_OK,
                {
                    "auth_state": "authenticated",
                    "auth_mode": auth_mode,
                    "probe_final_url": None,
                    "post_takeover_skip": True,
                    "seconds_since_takeover": round(_pt_since, 1),
                },
            )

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
                "bookkeeper_auth_handoff_source": auth_handoff_source,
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
        task_data["extracted_data"]["bookkeeper_auth_handoff_source"] = auth_handoff_source
        if context_age_seconds is not None:
            task_data["extracted_data"]["context_freshness_seconds"] = int(context_age_seconds)
        if isinstance(browser_ctx, dict) and browser_ctx.get("context_request_id"):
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

        try:
            prompt = await get_bookkeeper_prompt_async(step_name, task_data)
        except Exception as prompt_exc:
            logger.warning(
                "Task %s: failed to load prompt from PromptManager, using minimal fallback prompt: %s",
                task_id,
                prompt_exc,
            )
            extracted = task_data.get("extracted_data") if isinstance(task_data.get("extracted_data"), dict) else {}
            prompt = (
                "Reconcile this bank transaction in Xero and return structured JSON output.\n"
                f"Vendor: {extracted.get('vendor_name') or extracted.get('contact_name') or ''}\n"
                f"Amount: {extracted.get('amount') or ''} {extracted.get('currency') or ''}\n"
                f"Description: {extracted.get('description') or extracted.get('reference') or ''}"
            )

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
            "reference": (
                extracted_for_expected.get("reference")
                or extracted_for_expected.get("invoice_number")
            ),
            "description": (
                extracted_for_expected.get("description")
                or extracted_for_expected.get("statement_description")
                or extracted_for_expected.get("merchant_name")
            ),
        }
        accounting_publish = (
            extracted_for_expected.get("accounting_publish", {})
            if isinstance(extracted_for_expected.get("accounting_publish"), dict)
            else {}
        )
        payment_meta = accounting_publish.get("payment", {}) if isinstance(accounting_publish.get("payment"), dict) else {}
        expected["published_paid_match_ready"] = bool(
            extracted_for_expected.get("bookkeeper_terminal_state") == "published_api_pending_browser_reconciliation"
            and _to_text(accounting_publish.get("status")).lower() == "published"
            and _to_text(payment_meta.get("status")).lower() == "paid"
        )
        expected["reconciliation_mode"] = (
            "paid_match_ok"
            if step_name == "bank_reconciliation_paid_match"
            else "standard"
        )
        selected_model = _select_bookkeeper_retry_model(task_data, phase="execute")

        execute_timeout_s = float(
            getattr(settings, "BOOKKEEPER_BROWSER_EXECUTE_TIMEOUT_SECONDS", 1800) or 1800
        )
        try:
            result = await asyncio.wait_for(
                bookkeeper_browser_agent.execute(
                    task=prompt,
                    credentials={
                        "email": _XERO_LOGIN_EMAIL,
                        "password": _XERO_LOGIN_PASSWORD,
                    },
                    task_id=task_id,
                    storage_state=storage_state,  # Pass stored cookies/state to bypass bot detection
                    auth_state=auth_state,
                    allow_login=allow_login,
                    expected=expected,
                    model=selected_model,
                    record_session=True,
                ),
                timeout=execute_timeout_s,
            )
        except asyncio.TimeoutError:
            return {
                "error": f"timeout: browser execute exceeded {execute_timeout_s}s",
                "matched": False,
                "history": [],
                "blocked_reason": "timeout",
                "auth_state": auth_state,
                "context_quality_score": context_quality_score,
                "context_freshness_seconds": int(context_age_seconds) if context_age_seconds is not None else None,
                "reauth_handoff_required": False,
                "auth_policy": auth_mode,
                "auth_probe_final_url": probe_final_url,
                "auth_probe_at": task_data["extracted_data"].get("auth_probe_at"),
                "auth_profile_state": auth_profile_state,
                "bookkeeper_auth_handoff_source": auth_handoff_source,
            }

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
            task_result["bookkeeper_auth_handoff_source"] = auth_handoff_source
            task_result["model_used"] = selected_model
            task_result["_storage_state"] = storage_state

            # One-shot takeover storage_state should be consumed on first successful run
            # so stale state is not reused on later retries/resumes.
            if takeover_storage_state_used:
                try:
                    async with get_async_session() as db:
                        state_res = await db.execute(select(Task).where(Task.id == UUID(task_id)))
                        task = state_res.scalar_one_or_none()
                        if task and isinstance(task.extracted_data, dict):
                            existing = dict(task.extracted_data)
                            existing.pop("bookkeeper_takeover_storage_state", None)
                            existing.pop("bookkeeper_takeover_storage_state_at", None)
                            existing["bookkeeper_auth_handoff_source"] = "storage_state"
                            task.extracted_data = existing
                            await db.commit()
                except Exception:
                    logger.exception("Task %s: failed to clear one-shot takeover storage_state", task_id)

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
            raw_result_payload = result.get("result") if isinstance(result.get("result"), dict) else {}
            result_evidence = result.get("evidence") if isinstance(result.get("evidence"), dict) else {}
            result_final_url = str(
                raw_result_payload.get("final_url")
                or raw_result_payload.get("xero_transaction_url")
                or ""
            ).strip()
            evidence_final_url = str(result_evidence.get("final_url") or "").strip()
            explicit_login_observed = (
                _is_explicit_xero_login_url(probe_final_url)
                or _is_explicit_xero_login_url(result_final_url)
                or _is_explicit_xero_login_url(evidence_final_url)
            )
            history_text = " ".join(
                str(step.get("description", ""))
                for step in (result.get("history") or [])
                if isinstance(step, dict)
            ).lower()

            blocked_reason = str(result.get("blocked_reason") or "").strip() or "unknown"
            if blocked_reason == "unknown":
                lowered = error_message.lower()
                login_signal = (
                    "stuck at login page" in lowered
                    or "requires authentication" in lowered
                    or "task blocked" in lowered
                    or _is_explicit_xero_login_url(result_final_url)
                    or _is_explicit_xero_login_url(evidence_final_url)
                    or ("login.xero.com" in history_text and "identity/user/login" in history_text)
                )
                if login_signal and (explicit_login_observed or auth_state != "authenticated"):
                    blocked_reason = "login_wall"
                elif "waf" in lowered or "akamai" in lowered or "access denied" in lowered or "captcha" in lowered:
                    blocked_reason = "waf_block"
                elif bool(raw_result_payload.get("reauth_required")) and (explicit_login_observed or auth_state != "authenticated"):
                    blocked_reason = "login_wall"

            # Guardrail: do not misclassify generic HTTP failures as auth walls.
            # We've observed runs that are authenticated (probe OK) but the browser-service
            # returns an "Error code: 404" in the action history. That should be treated as
            # an execution/infra failure (retry/manual review), not an auth takeover loop.
            if blocked_reason == "login_wall":
                lowered = error_message.lower()
                if ("error code: 404" in lowered or "error code: 404" in history_text) and auth_state == "authenticated":
                    blocked_reason = "unknown"

            # Strong guardrail: if probe says we're authenticated and no explicit login URL was
            # observed, never escalate to takeover for auth-wall reasons.
            if blocked_reason in {"login_wall", "policy_login_blocked"} and auth_state == "authenticated" and not explicit_login_observed:
                logger.warning(
                    "Task %s: downgrading auth wall classification to unknown (authenticated probe, no explicit login URL)",
                    task_id,
                )
                blocked_reason = "unknown"

            # If we pre-marked "xero_login_attempted" but the run failed for a non-auth
            # infrastructure reason (LLM unavailable, schema error, timeout), roll back the
            # attempt marker so a subsequent retry can still perform the single allowed login.
            # Without this rollback, a transient LLM 401 would permanently consume the login
            # attempt and trap the task in needs_context on the very next choreo retry.
            _non_auth_block_reasons = {"model_action_schema_error", "unknown", "timeout"}
            if xero_login_attempted_set_this_run and blocked_reason in _non_auth_block_reasons:
                try:
                    async with get_async_session() as db:
                        dbres = await db.execute(select(Task).where(Task.id == UUID(task_id)))
                        task = dbres.scalar_one_or_none()
                        if task and isinstance(task.extracted_data, dict) and task.extracted_data.get("xero_login_attempted"):
                            extracted = dict(task.extracted_data)
                            extracted.pop("xero_login_attempted", None)
                            task.extracted_data = extracted
                            await db.commit()
                            logger.info("Task %s: rolled back xero_login_attempted (blocked_reason=%s, non-auth failure)", task_id, blocked_reason)
                except Exception:
                    logger.exception("Task %s: failed to roll back xero_login_attempted after non-auth error", task_id)

            logger.warning(
                "Task %s: browser failed blocked_reason=%s auth_state=%s probe_final_url=%s retry_owner=choreo error=%s",
                task_id,
                blocked_reason,
                auth_state,
                probe_final_url,
                error_message or "Unknown",
            )

            # Even when the browser-service run is marked unsuccessful (e.g. judge override),
            # it may still contain a structured JSON payload describing what happened.
            # Preserve that payload so verification/manual-review logic can prevent unsafe retries.
            structured_fields: Dict[str, Any] = {}
            for k in (
                "reconciled",
                "method",
                "vendor_entered",
                "account_code_entered",
                "amount_reconciled",
                "description_entered",
                "xero_transaction_url",
                "items_remaining",
                "notes",
            ):
                if k in raw_result_payload:
                    structured_fields[k] = raw_result_payload.get(k)

            return {
                "error": error_message or "Unknown error",
                "matched": False,
                "history": result.get("history", []),
                "evidence": result.get("evidence") if isinstance(result.get("evidence"), dict) else None,
                **structured_fields,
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
                "bookkeeper_auth_handoff_source": auth_handoff_source,
                "model_used": selected_model,
            }

    except Exception as e:
        logger.error(f"Browser step {step_name} failed for task {task_id}: {e}")
        return {"error": str(e), "matched": False}


def _resolve_reconciliation_step_name(task_data: Dict[str, Any]) -> str:
    extracted = task_data.get("extracted_data") if isinstance(task_data.get("extracted_data"), dict) else {}
    accounting_publish = (
        extracted.get("accounting_publish", {})
        if isinstance(extracted.get("accounting_publish"), dict)
        else {}
    )
    payment_meta = (
        accounting_publish.get("payment", {})
        if isinstance(accounting_publish.get("payment"), dict)
        else {}
    )

    if (
        extracted.get("bookkeeper_terminal_state") == "published_api_pending_browser_reconciliation"
        and _to_text(accounting_publish.get("status")).lower() == "published"
        and _to_text(payment_meta.get("status")).lower() == "paid"
    ):
        return "bank_reconciliation_paid_match"
    return "bank_reconciliation"


def _select_bookkeeper_retry_model(
    task_data: Dict[str, Any],
    *,
    phase: str = "execute",
) -> str:
    """Choose the browser model from task attempt count.

    Policy:
    - attempts 1..N-1: primary model for repeatability
    - attempts N..max: secondary model for tail-retry diversity
    """
    fallback_primary = "MiniMaxAI/MiniMax-M2.1"
    primary = (_to_text(getattr(settings, "BOOKKEEPER_RETRY_PRIMARY_MODEL", "")) or fallback_primary).strip()
    secondary = (_to_text(getattr(settings, "BOOKKEEPER_RETRY_SECONDARY_MODEL", "")) or primary).strip()

    try:
        switch_attempt = int(getattr(settings, "BOOKKEEPER_RETRY_SECONDARY_START_ATTEMPT", 5) or 5)
    except (TypeError, ValueError):
        switch_attempt = 5
    switch_attempt = max(1, switch_attempt)

    try:
        attempt_count = int(task_data.get("attempt_count") or 1)
    except (TypeError, ValueError):
        attempt_count = 1
    attempt_count = max(1, attempt_count)

    selected = secondary if attempt_count >= switch_attempt else primary
    logger.info(
        "bookkeeper_retry_model phase=%s attempt=%s switch_attempt=%s model=%s primary=%s secondary=%s",
        phase,
        attempt_count,
        switch_attempt,
        selected,
        primary,
        secondary,
    )
    return selected


async def _verify_reconciliation(task_data: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
    """Verify reconciliation by checking the agent's reported output against expected data.

    Checks:
    1. Agent reported reconciled: true
    2. Reconciled amount matches expected amount (within 0.01 tolerance)
    3. For "create" method: vendor or account code must be non-blank
       For "match"/"already_reconciled"/"find_and_match": these fields are optional
    """
    def _expected_account_code() -> Optional[str]:
        extracted = task_data.get("extracted_data")
        if not isinstance(extracted, dict):
            return None
        # Prefer line-item account code when present.
        line_items = extracted.get("line_items")
        if isinstance(line_items, list) and line_items:
            li0 = line_items[0] if isinstance(line_items[0], dict) else {}
            code = li0.get("account_code") or li0.get("accountCode")
            if code is not None:
                return str(code).strip() or None
        # Fallback keys.
        for k in ("suggested_account", "suggested_account_code", "account_code", "gl_code"):
            v = extracted.get(k)
            if v is not None and str(v).strip():
                return str(v).strip()
        return None

    def _enforce_account_code() -> bool:
        extracted = task_data.get("extracted_data")
        if not isinstance(extracted, dict):
            return False
        # IMPORTANT: account codes are chart-of-accounts specific. Many tasks only
        # provide a suggested/default code (often from test injection) which should
        # not be treated as a hard constraint.
        return bool(extracted.get("enforce_account_code") or extracted.get("account_code_required"))

    def _coerce_code(value: Any) -> Optional[str]:
        if value is None:
            return None
        s = str(value).strip()
        if not s:
            return None
        # Extract leading digits from strings like "463 - IT Software".
        out = ""
        for ch in s:
            if ch.isdigit():
                out += ch
            else:
                break
        return out or s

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
    methods_without_manual_entry = {"match", "find_and_match", "already_reconciled"}
    if method not in methods_without_manual_entry:
        if not result.get("vendor_entered") and not result.get("account_code_entered"):
            return {
                "verified": False,
                "error": "No vendor or account code reported by agent",
            }

    # Optionally enforce expected account code when the task explicitly requires it.
    expected_code = _expected_account_code()
    reported_code = _coerce_code(result.get("account_code_entered"))
    if _enforce_account_code() and expected_code and reported_code and method in {"create", "split"}:
        exp_norm = _coerce_code(expected_code)
        if exp_norm and reported_code != exp_norm:
            return {
                "verified": False,
                "error": f"Account code mismatch: expected {exp_norm}, got {reported_code}",
                "manual_review_required": True,
                "expected_account_code": exp_norm,
                "reported_account_code": reported_code,
            }

    return {"verified": True, "method": result.get("method", "unknown")}


async def _mark_task_manual_review_required(task_id: str, *, reason: str, details: Dict[str, Any]) -> None:
    """Terminalize task for manual review (prevents unsafe retry loops).

    Used when the automation may have performed an external side-effect (e.g. reconciled in Xero)
    but we cannot deterministically verify success inside the Console (or a constraint was violated).
    """
    from sqlalchemy import select

    async with get_async_session() as db:
        res = await db.execute(select(Task).where(Task.id == UUID(task_id)))
        task = res.scalar_one_or_none()
        if not task:
            return

        # Stop further automation.
        task.status = TaskStatus.FAILED.value
        task.lease_id = None
        task.leased_by = None
        task.leased_at = None
        task.lease_expires_at = None

        existing = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
        existing["bookkeeper_manual_review_required"] = True
        existing["bookkeeper_manual_review_reason"] = reason[:300]
        # Keep a small snapshot of what the agent reported.
        existing["bookkeeper_manual_review_details"] = {
            k: details.get(k)
            for k in (
                "expected_account_code",
                "reported_account_code",
                "vendor_entered",
                "amount_reconciled",
                "xero_transaction_url",
                "items_remaining",
            )
            if k in details
        }
        existing["bookkeeper_error"] = reason[:500]
        reason_lower = str(reason or "").lower()
        blocked_reason = (
            "account_code_mismatch"
            if "account code mismatch" in reason_lower
            else "verification_unconfirmed"
        )
        existing["bookkeeper_error_meta"] = {
            "blocked_reason": blocked_reason,
            "attempt_count": task.attempt_count,
            "retryable": False,
            "captured_at": datetime.utcnow().isoformat(),
        }
        existing["needs_context_reason"] = (
            "Manual review required: the Console could not deterministically verify the reconciliation outcome. "
            f"Reason: {reason[:200]}. "
            "Please confirm the transaction status/coding in Xero and then mark the task resolved (or remove & redo if needed)."
        )
        task.extracted_data = existing
        await db.commit()


def _summarize_evidence(evidence: Dict[str, Any]) -> Dict[str, Any]:
    """Keep evidence small + non-PII. This is stored in extracted_data for audit/debug."""
    return {
        "final_url": evidence.get("final_url"),
        "reconcile_count_before": evidence.get("reconcile_count_before"),
        "reconcile_count_after": evidence.get("reconcile_count_after"),
        "statement_line_disappeared": evidence.get("statement_line_disappeared"),
        "clicked_ok_confirmed": evidence.get("clicked_ok_confirmed"),
        "inline_reconcile_confirmed": evidence.get("inline_reconcile_confirmed"),
        "published_paid_match_ready": evidence.get("published_paid_match_ready"),
        "reconciliation_mode": evidence.get("reconciliation_mode"),
        "reconciled_list_url": evidence.get("reconciled_list_url"),
        "verified_in_reconciled_list": evidence.get("verified_in_reconciled_list"),
        "verified_amount": evidence.get("verified_amount"),
        "verified_vendor": evidence.get("verified_vendor"),
        "verified_reference": evidence.get("verified_reference"),
        "policy_login_xero_observed": evidence.get("policy_login_xero_observed"),
        "policy_urls": (evidence.get("policy_urls") or [])[:3] if isinstance(evidence.get("policy_urls"), list) else None,
    }


async def _verify_reconciliation_evidence(task_data: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
    """Evidence-based approval fallback (deterministic, no LLM).

    Accept if either:
    - evidence.verified_in_reconciled_list == true AND amount matches expected (±0.01) AND we have a go.xero.com URL
    - OR evidence.inline_reconcile_confirmed == true AND amount matches expected (±0.01) AND we have a go.xero.com URL
    - OR the reconcile counter decreases (best-effort) while staying within go.xero.com

    Note: Xero's primary bank reconciliation flow often confirms success inline (the statement
    line disappears / reconcile counter decreases) without navigating to a reconciled list.
    """
    evidence = result.get("evidence")
    if not isinstance(evidence, dict) or not evidence:
        final_url = _extract_last_url(
            result.get("history") if isinstance(result.get("history"), list) else [],
            evidence,
        )
        return {
            "verified": False,
            "reason": "missing_evidence",
            "amount_ok": False,
            "vendor_ok": False,
            "final_url": final_url,
        }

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
    inline_confirmed = bool(evidence.get("inline_reconcile_confirmed"))

    final_url = str(evidence.get("final_url") or "") or None
    reconciled_list_url = str(evidence.get("reconciled_list_url") or "") or None
    url_ok = bool((final_url and "go.xero.com" in final_url) or reconciled_list_url)

    # Inline success signal: reconcile counter decreased during this run.
    before = evidence.get("reconcile_count_before")
    after = evidence.get("reconcile_count_after")
    try:
        before_i = int(before) if before is not None else None
    except Exception:
        before_i = None
    try:
        after_i = int(after) if after is not None else None
    except Exception:
        after_i = None

    # Require a plausible, small decrement. We primarily expect -1.
    if (
        before_i is not None
        and after_i is not None
        and before_i > 0
        and after_i >= 0
        and after_i < before_i
        and (before_i - after_i) <= 2
        and final_url
        and "go.xero.com" in final_url
    ):
        return {
            "verified": True,
            "reason": "reconcile_count_decreased",
            "amount_ok": amount_ok,
            "vendor_ok": vendor_ok,
            "final_url": final_url,
            "reconcile_count_before": before_i,
            "reconcile_count_after": after_i,
        }

    if inline_confirmed and amount_ok and vendor_ok and url_ok:
        return {
            "verified": True,
            "reason": "inline_reconcile_confirmed",
            "amount_ok": amount_ok,
            "vendor_ok": vendor_ok,
            "final_url": final_url,
        }

    if in_reconciled and amount_ok and url_ok:
        return {
            "verified": True,
            "reason": "reconciled_list_verified",
            "amount_ok": amount_ok,
            "vendor_ok": vendor_ok,
            "final_url": final_url,
        }

    # Enumerate a deterministic failure reason for durable traces.
    if inline_confirmed and not amount_ok:
        reason = "amount_mismatch"
    elif inline_confirmed and not url_ok:
        reason = "missing_final_url"
    elif not in_reconciled:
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

        # If a previous run marked the task for manual review, clear that state on success.
        for k in (
            "bookkeeper_manual_review_required",
            "bookkeeper_manual_review_reason",
            "bookkeeper_manual_review_details",
            "needs_context_reason",
            "bookkeeper_takeover_storage_state",
            "bookkeeper_takeover_storage_state_at",
            "bookkeeper_error",
            "bookkeeper_error_meta",
        ):
            existing_data.pop(k, None)
        # Deterministic completion gate diagnostics (api, browser verification, evidence).
        completion_gate = str(result.get("completion_gate") or "").strip().lower() or "evidence"
        if completion_gate not in {"api", "browser_verification", "evidence"}:
            completion_gate = "evidence"
        existing_data["bookkeeper_completion_gate"] = completion_gate
        if result.get("completion_gate_reason"):
            existing_data["bookkeeper_completion_gate_reason"] = str(result.get("completion_gate_reason"))[:200]
        if isinstance(result.get("evidence"), dict):
            existing_data["bookkeeper_evidence_summary"] = _summarize_evidence(result["evidence"])
        handoff_source = str(result.get("bookkeeper_auth_handoff_source") or "").strip().lower()
        if handoff_source in {"cookies_only", "storage_state"}:
            existing_data["bookkeeper_auth_handoff_source"] = handoff_source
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

        # Infrastructure/transient runtime errors should not consume attempts.
        # If we restarted a browser service or had a brief DNS/network flap, we want the task
        # to retry without being terminalized, otherwise we can end up with:
        #   - reconciliation completed in Xero
        #   - task marked FAILED in Console
        #   - follow-up runs blocked
        lowered_error = (error or "").lower()
        infra_error = any(
            s in lowered_error
            for s in (
                "infra_unavailable",
                "auth probe exceeded",
                "browserstartevent",
                "interrupted any processing of 1 child events",
                "cannot connect to browser service",
                "browser service unhealthy",
                "name or service not known",
                "connection refused",
                "temporary failure in name resolution",
                "dns",
                "network is unreachable",
            )
        )
        if infra_error:
            # Undo the attempt consumption from the lease; this was not a meaningful execution attempt.
            if isinstance(task.attempt_count, int) and task.attempt_count > 0:
                task.attempt_count -= 1
            task.status = TaskStatus.BOOKKEEPING.value
            blocked_reason = "infra_unavailable"
            logger.warning(
                "Task %s: infra error during execution; retrying without consuming attempt (attempt_count=%s)",
                task_id,
                task.attempt_count,
            )
            status_transition = "leased->bookkeeping"
        # Auth-wall style failures should hand off to human immediately.
        elif blocked_reason in AUTH_WALL_BLOCK_REASONS:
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
            logger.info(
                f"Task {task_id} returned to BOOKKEEPING for retry (attempt {task.attempt_count}/{task.max_attempts})"
            )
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


async def _mark_task_needs_context_takeover(
    task_id: str,
    *,
    blocked_reason: str,
    error: str,
    probe_final_url: Optional[str] = None,
    probe_blocked_reason: Optional[str] = None,
    probe_authenticated: Optional[bool] = None,
    probe_message: Optional[str] = None,
) -> None:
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
            "probe_details": {
                "probe_final_url": probe_final_url,
                "probe_blocked_reason": probe_blocked_reason,
                "probe_authenticated": probe_authenticated,
                "probe_message": (probe_message or "")[:500] if probe_message else None,
            },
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


async def _emit_bookkeeper_step_traces(
    task_id: str,
    history: List[Dict[str, Any]],
    evidence: Dict[str, Any],
) -> None:
    """Emit per-step bookkeeper traces derived from history + evidence.

    Mirrors _emit_per_step_traces() in choreo_worker.py but for reconciliation sub-steps.
    """
    history_text = " ".join(
        str(step.get("description", "") or "")
        for step in (history or [])
        if isinstance(step, dict)
    ).lower()

    before = evidence.get("reconcile_count_before")
    after = evidence.get("reconcile_count_after")
    try:
        before_i = int(before) if before is not None else None
    except Exception:
        before_i = None
    try:
        after_i = int(after) if after is not None else None
    except Exception:
        after_i = None

    counter_decreased = bool(
        before_i is not None
        and after_i is not None
        and before_i > after_i
    )
    clicked_ok_by_text = (
        'clicked a "ok"' in history_text
        or 'clicked a role=button "ok"' in history_text
        or 'clicked a "reconcile"' in history_text
        or 'clicked a role=button "reconcile"' in history_text
    )
    clicked_ok_by_evidence = bool(
        counter_decreased
        or evidence.get("statement_line_disappeared")
        or evidence.get("verified_in_reconciled_list")
        or evidence.get("inline_reconcile_confirmed")
    )
    is_paid_match = bool(
        evidence.get("published_paid_match_ready")
        or str(evidence.get("reconciliation_mode") or "").strip().lower() == "paid_match_ok"
    )

    steps = {
        "navigate_bank_rec": (
            evidence.get("reconcile_count_before") is not None
            or "bank rec" in history_text
            or "reconcile" in history_text
        ),
        "found_statement_line": (
            "statement line" in history_text
            or ("found" in history_text and "transaction" in history_text)
        ),
        "filled_account_code": False if is_paid_match else (
            "selected" in history_text and (
                "account" in history_text or "463" in history_text or "software" in history_text
            )
        ),
        "filled_description": False if is_paid_match else ("description" in history_text and "typed" in history_text),
        "clicked_ok": bool(clicked_ok_by_evidence or clicked_ok_by_text),
        "verify_reconciled_list": bool(
            evidence.get("verified_in_reconciled_list")
            or evidence.get("inline_reconcile_confirmed")
        ),
    }

    heuristic_steps = {
        "clicked_ok": bool(clicked_ok_by_text and not clicked_ok_by_evidence),
    }

    for step_name, completed in steps.items():
        if completed:
            await _emit_trace(task_id, ds.DurableSessionEventTypes.STEP_COMPLETED, {
                "step_name": step_name,
                "skipped": False,
                "heuristic": bool(heuristic_steps.get(step_name, False)),
            })
        else:
            await _emit_trace(task_id, ds.DurableSessionEventTypes.STEP_SKIPPED, {
                "step_name": step_name,
                "reason": "not_observed_in_history",
            })


async def _execute_verification_step(
    task_data: Dict[str, Any],
    execution_result: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Agent 2: Read-only browser agent that independently confirms the reconciliation
    is visible in Xero's reconciled transactions list.

    Uses the same storage_state (auth cookies) as Agent 1 but gets a fresh browser
    instance — no shared browser state.

    Returns:
        {"verified": bool, "found_transaction": dict | None, "error": str | None}

    Raises RuntimeError on network/browser failure so Choreo does not cache the step
    and will retry on the next attempt.
    """
    from app.services.bookkeeper_browser_agent import bookkeeper_browser_agent
    from app.services.bookkeeper_prompts import get_verification_prompt

    task_id = task_data.get("id")
    extracted = task_data.get("extracted_data") or {}
    if not isinstance(extracted, dict):
        extracted = {}

    vendor = (
        extracted.get("contact_name")
        or extracted.get("vendor_name")
        or extracted.get("vendor")
        or extracted.get("payee")
        or ""
    )
    amount = str(extracted.get("amount") or "")
    currency = str(extracted.get("currency") or "GBP")

    if not vendor or not amount:
        # Can't verify without vendor/amount — skip gracefully (fall through to JSON gate).
        logger.info(f"Task {task_id}: skipping browser verification (missing vendor/amount)")
        return {"verified": False, "found_transaction": None, "skipped": True}

    # Re-use the browser context from execution_result (storage_state was set on Agent 1).
    storage_state = execution_result.get("_storage_state") or {}
    # Fall back to fetching it fresh if not embedded in the result.
    if not storage_state:
        try:
            browser_ctx = await _get_browser_context(task_data)
            storage_state = browser_ctx if isinstance(browser_ctx, dict) else {}
        except Exception as _ctx_err:
            logger.warning(f"Task {task_id}: could not load browser context for verification: {_ctx_err}")

    prompt = get_verification_prompt(vendor=vendor, amount=amount, currency=currency)
    verify_timeout_s = float(getattr(settings, "BOOKKEEPER_VERIFY_TIMEOUT_SECONDS", 120) or 120)
    selected_model = _select_bookkeeper_retry_model(task_data, phase="verify")

    try:
        result = await asyncio.wait_for(
            bookkeeper_browser_agent.verify_reconciliation(
                vendor=vendor,
                amount=amount,
                currency=currency,
                task_id=str(task_id),
                storage_state=storage_state,
                prompt=prompt,
                model=selected_model,
            ),
            timeout=verify_timeout_s,
        )
    except asyncio.TimeoutError as exc:
        raise RuntimeError(
            f"Verification agent timeout for task {task_id} after {verify_timeout_s}s"
        ) from exc
    except Exception as exc:
        # Network/service failure — raise so Choreo retries without caching.
        raise RuntimeError(f"Verification agent failed for task {task_id}: {exc}") from exc

    if result.get("error") and not result.get("verified"):
        error = str(result.get("error") or "")
        if _is_non_fatal_browser_verification_error(error):
            logger.warning(
                "Task %s: browser verification unavailable (%s); falling back to JSON/evidence gates",
                task_id,
                error[:300],
            )
            return {
                "verified": False,
                "found_transaction": None,
                "skipped": True,
                "non_fatal_error": True,
                "error": error,
            }
        raise RuntimeError(f"Verification agent error for task {task_id}: {error}")

    if isinstance(result, dict):
        result.setdefault("model_used", selected_model)
    return result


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


async def _bk_trace_flush_worker() -> None:
    """Background worker that batches bookkeeper trace events and writes them in one DB session."""
    while True:
        batch = []
        try:
            item = await asyncio.wait_for(_bk_trace_queue.get(), timeout=5.0)
            batch.append(item)
        except asyncio.TimeoutError:
            continue
        while len(batch) < 20:
            try:
                batch.append(_bk_trace_queue.get_nowait())
            except asyncio.QueueEmpty:
                break

        try:
            async with get_async_session() as db:
                for task_id, fork_id, event_type, payload in batch:
                    session_id = UUID(task_id)
                    # Use the bookkeeper-specific fork if we have it; otherwise fall back to
                    # creating a new one so orphaned events don't get lost.
                    if fork_id is None:
                        fork = await ds.get_latest_fork(db, session_id=session_id)
                        if not fork or fork.created_by != "bookkeeper-worker":
                            fork = await ds.create_fork(
                                db,
                                session_id=session_id,
                                created_by="bookkeeper-worker",
                                reason="bookkeeper_orchestration",
                            )
                        fork_id = fork.id
                    await ds.append_event(
                        db,
                        session_id=session_id,
                        fork_id=fork_id,
                        event_type=event_type,
                        actor_type="worker",
                        actor_id="bookkeeper-worker",
                        idempotency_key=f"bookkeeper:{task_id}:{event_type}:{datetime.utcnow().isoformat()}",
                        payload=payload or {},
                    )
                await db.commit()
        except Exception as e:
            logger.warning(f"Failed to flush {len(batch)} bookkeeper trace events: {e}")


async def _emit_trace(task_id: str, event_type: str, payload: Optional[Dict[str, Any]] = None) -> None:
    """Queue a bookkeeper trace event for batched writing (non-blocking).

    Uses the dedicated bookkeeper fork stored in _bk_fork_ids[task_id] to prevent
    events from being appended to the research fork that precedes bookkeeping.
    """
    global _bk_trace_worker_started
    if not _bk_trace_worker_started:
        _bk_trace_worker_started = True
        asyncio.create_task(_bk_trace_flush_worker())
    fork_id = _bk_fork_ids.get(task_id)
    try:
        _bk_trace_queue.put_nowait((task_id, fork_id, event_type, payload))
    except asyncio.QueueFull:
        logger.warning(f"Bookkeeper trace queue full, dropping {event_type} for task {task_id}")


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


async def start_bookkeeper_lease_watchdog() -> None:
    """Background loop: reclaim expired/stale bookkeeper leases.

    In CHOREO mode the bookkeeper functions are executed by the shared choreo worker.
    If a worker wedges or a container restarts mid-run, bookkeeping tasks can remain
    in LEASED. This watchdog periodically resets obviously-stale leases back to
    BOOKKEEPING so they can be retried or handed off.
    """

    interval_s = int(getattr(settings, "BOOKKEEPER_LEASE_WATCHDOG_INTERVAL_SECONDS", 30) or 30)
    logger.info("Starting bookkeeper lease watchdog (interval=%ss)", interval_s)

    # One-time backfill: if the service restarted while tasks were in BOOKKEEPING,
    # ensure they are enqueued to Choreo so the shared worker can pick them up.
    try:
        await _backfill_pending_tasks()
    except Exception as exc:
        logger.warning("Bookkeeper watchdog backfill failed: %s", exc)

    while True:
        try:
            reset_count = await _bookkeeper_watchdog_tick_once()
            if reset_count:
                logger.warning("Bookkeeper watchdog: reset %s stale lease(s)", reset_count)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Bookkeeper lease watchdog tick failed: %s", exc)
        await asyncio.sleep(interval_s)


async def _get_last_durable_event_at(task_id: str) -> Optional[datetime]:
    """Get last durable progress timestamp for watchdog.

    Kept as a separate function so tests can monkeypatch it.
    """
    try:
        from app.services import durable_sessions as _ds
        from sqlalchemy import select
        from uuid import UUID

        async with get_async_session() as db:
            # DurableSessionEvent is stored under the same UUID id.
            # This is a best-effort query; if it fails, treat as no progress.
            session_id = UUID(str(task_id))
            res = await db.execute(
                select(_ds.DurableSessionEvent.created_at)
                .where(_ds.DurableSessionEvent.session_id == session_id)
                .order_by(_ds.DurableSessionEvent.created_at.desc())
                .limit(1)
            )
            row = res.first()
            return row[0] if row else None
    except Exception:
        return None


async def _watchdog_promote_pending_bookkeeping() -> int:
    """Promote runnable BOOKKEEPING rows by emitting fresh Choreo events.

    This prevents tasks from getting stranded in BOOKKEEPING/PENDING when no
    active run exists (e.g. after retries exhausted at the Choreo run layer,
    process restarts, or idempotency-key reuse).
    """
    from sqlalchemy import and_, select

    now = datetime.utcnow()
    cooldown_seconds = int(getattr(settings, "BOOKKEEPER_REENQUEUE_COOLDOWN_SECONDS", 90) or 90)
    promoted_count = 0
    exhausted_count = 0
    local_rescue_count = 0
    pending_events: list[tuple[str, str | None, int]] = []
    local_rescue_tasks: list[tuple[str, str | None, str]] = []

    async with get_async_session() as db:
        res = await db.execute(
            select(Task).where(
                and_(
                    Task.task_type == TaskType.BOOKKEEPING.value,
                    Task.status == TaskStatus.BOOKKEEPING.value,
                    Task.deleted_at.is_(None),
                )
            )
        )
        tasks = res.scalars().all()

        for task in tasks:
            attempts_exhausted = int(getattr(task, "attempt_count", 0) or 0) >= int(
                getattr(task, "max_attempts", 0) or 0
            )
            if attempts_exhausted:
                task.status = TaskStatus.FAILED.value
                extracted = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
                extracted.setdefault(
                    "bookkeeper_error",
                    "max_attempts_exhausted: bookkeeping watchdog terminalized task",
                )
                extracted["bookkeeper_error_meta"] = {
                    "blocked_reason": extracted.get("bookkeeper_error_meta", {}).get("blocked_reason", "attempts_exhausted")
                    if isinstance(extracted.get("bookkeeper_error_meta"), dict)
                    else "attempts_exhausted",
                    "attempt_count": task.attempt_count,
                    "retryable": False,
                    "captured_at": now.isoformat(),
                }
                task.extracted_data = extracted
                exhausted_count += 1
                continue

            extracted = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
            raw_last_enqueued_at = extracted.get("bookkeeper_last_enqueued_at")
            last_enqueued_at: Optional[datetime] = None
            if isinstance(raw_last_enqueued_at, str):
                try:
                    last_enqueued_at = datetime.fromisoformat(raw_last_enqueued_at)
                except ValueError:
                    last_enqueued_at = None

            last_attempt_at = getattr(task, "last_attempt_at", None)
            recently_attempted = bool(
                last_attempt_at
                and cooldown_seconds > 0
                and (now - last_attempt_at).total_seconds() < cooldown_seconds
            )
            recently_enqueued = bool(
                last_enqueued_at
                and cooldown_seconds > 0
                and (now - last_enqueued_at).total_seconds() < cooldown_seconds
            )
            if recently_attempted or recently_enqueued:
                continue

            rescue_kind = _bookkeeping_local_rescue_kind(task, now)
            if rescue_kind:
                local_rescue_tasks.append(
                    (
                        str(task.id),
                        str(task.business_profile_id) if task.business_profile_id else None,
                        rescue_kind,
                    )
                )
                local_rescue_count += 1
                continue

            raw_seq = extracted.get("bookkeeping_enqueue_seq")
            seq = 0
            if isinstance(raw_seq, int):
                seq = raw_seq
            elif isinstance(raw_seq, str) and raw_seq.isdigit():
                seq = int(raw_seq)
            seq += 1
            extracted["bookkeeping_enqueue_seq"] = seq
            extracted["bookkeeper_last_enqueued_at"] = now.isoformat()
            task.extracted_data = extracted

            pending_events.append(
                (
                    str(task.id),
                    str(task.business_profile_id) if task.business_profile_id else None,
                    seq,
                )
            )
            promoted_count += 1

        await db.commit()

    for task_id, business_profile_id, seq in pending_events:
        try:
            await emit_bookkeeping_event(
                task_id=task_id,
                business_profile_id=business_profile_id,
                enqueue_seq=seq,
            )
        except Exception as exc:
            logger.warning("Bookkeeper watchdog promote: failed to enqueue task %s: %s", task_id, exc)

    for task_id, business_profile_id, rescue_kind in local_rescue_tasks:
        scheduled = _schedule_local_bookkeeping_rescue(task_id, business_profile_id, rescue_kind)
        if scheduled:
            logger.warning(
                "Bookkeeper watchdog promote: started backend-local bookkeeping rescue for task %s kind=%s",
                task_id,
                rescue_kind,
            )

    if promoted_count or exhausted_count or local_rescue_count:
        logger.info(
            "Bookkeeper watchdog promote summary promoted=%s exhausted=%s local_rescues=%s",
            promoted_count,
            exhausted_count,
            local_rescue_count,
        )
    return promoted_count + exhausted_count + local_rescue_count


async def _bookkeeper_watchdog_tick_once() -> int:
    """One watchdog tick.

    This is more surgical than _reset_stale_leases():
    - resets expired leases
    - resets stalled leases (no durable progress for BOOKKEEPER_STALL_SECONDS)
    - marks tasks failed when attempts are exhausted

    Tests rely on this function existing and mutating task objects in-memory.
    """
    from sqlalchemy import select

    stall_seconds = int(getattr(settings, "BOOKKEEPER_STALL_SECONDS", 900) or 900)
    now = datetime.utcnow()

    reset_count = 0

    # Allow background backfill to run (tests monkeypatch this).
    await _watchdog_promote_pending_bookkeeping()

    async with get_async_session() as db:
        res = await db.execute(
            select(Task)
            .where(Task.task_type == TaskType.BOOKKEEPING.value)
            .where(Task.status == TaskStatus.LEASED.value)
            .where(Task.deleted_at.is_(None))
        )
        leased = res.scalars().all()

        for task in leased:
            expired = bool(task.lease_expires_at and task.lease_expires_at < now)

            stalled = False
            if not expired and stall_seconds > 0:
                last_event_at = await _get_last_durable_event_at(str(task.id))
                if last_event_at is not None:
                    stalled = (now - last_event_at).total_seconds() > stall_seconds

            attempts_exhausted = int(getattr(task, "attempt_count", 0) or 0) >= int(getattr(task, "max_attempts", 0) or 0)
            if attempts_exhausted:
                task.status = TaskStatus.FAILED.value
                task.lease_id = None
                task.leased_by = None
                task.leased_at = None
                task.lease_expires_at = None
                await _emit_trace(str(task.id), "STEP_FAILED", {"reason": "attempts_exhausted"})
                reset_count += 1
                continue

            if expired or stalled:
                extracted = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}

                if expired:
                    enqueue_seq = int(extracted.get("bookkeeping_enqueue_seq") or 0) + 1
                    extracted["bookkeeping_enqueue_seq"] = enqueue_seq
                    extracted["bookkeeper_last_enqueued_at"] = now.isoformat()
                    await _emit_trace(str(task.id), "LEASE_EXPIRED_RESET", {"enqueue_seq": enqueue_seq})
                    await emit_bookkeeping_event(
                        task_id=str(task.id),
                        business_profile_id=str(task.business_profile_id),
                        enqueue_seq=enqueue_seq,
                    )
                else:
                    stall_count = int(extracted.get("bookkeeper_stall_count") or 0) + 1
                    extracted["bookkeeper_stall_count"] = stall_count
                    await _emit_trace(str(task.id), "LEASE_STALLED_RESET", {"stall_count": stall_count})
                    enqueue_seq = int(extracted.get("bookkeeping_enqueue_seq") or 0) + 1
                    extracted["bookkeeping_enqueue_seq"] = enqueue_seq
                    extracted["bookkeeper_last_enqueued_at"] = now.isoformat()
                    await emit_bookkeeping_event(
                        task_id=str(task.id),
                        business_profile_id=str(task.business_profile_id),
                        enqueue_seq=enqueue_seq,
                    )

                task.extracted_data = extracted
                task.status = TaskStatus.BOOKKEEPING.value
                task.lease_id = None
                task.leased_by = None
                task.leased_at = None
                task.lease_expires_at = None
                reset_count += 1

        await db.commit()

    return reset_count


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
        mode_extracted: dict[str, Any] = {}
        if db is not None:
            try:
                task = await db.get(Task, UUID(str(task_id)))
                if task and isinstance(task.extracted_data, dict):
                    mode_extracted = dict(task.extracted_data)
            except Exception:
                mode_extracted = {}
        else:
            try:
                async with get_async_session() as _db:
                    task = await _db.get(Task, UUID(str(task_id)))
                    if task and isinstance(task.extracted_data, dict):
                        mode_extracted = dict(task.extracted_data)
            except Exception:
                mode_extracted = {}

        if _bookkeeping_mode(mode_extracted) == "api_publish":
            from app.services.accounting_publish_worker import emit_accounting_publish_event

            if enqueue_seq is None:
                raw_publish_seq = mode_extracted.get("accounting_publish_enqueue_seq")
                if isinstance(raw_publish_seq, int):
                    enqueue_seq = raw_publish_seq
                elif isinstance(raw_publish_seq, str) and raw_publish_seq.isdigit():
                    enqueue_seq = int(raw_publish_seq)
            await emit_accounting_publish_event(
                task_id=task_id,
                business_profile_id=business_profile_id,
                enqueue_seq=int(enqueue_seq or 0),
                db=db,
            )
            logger.info("Routed bookkeeping event to accounting publish task %s", task_id)
            return

        if enqueue_seq is None and db is not None:
            try:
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
    from sqlalchemy import and_, or_, select

    try:
        pending_events: list[tuple[str, str | None, int]] = []
        local_rescue_tasks: list[tuple[str, str | None, str]] = []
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

            now_iso = datetime.utcnow().isoformat()
            now = datetime.utcnow()
            for task in tasks:
                if task.status == TaskStatus.LEASED.value and not task.leased_by:
                    task.status = TaskStatus.BOOKKEEPING.value
                    task.lease_id = None
                    task.leased_by = None
                    task.leased_at = None
                    task.lease_expires_at = None

                # Skip exhausted tasks and terminalize them defensively.
                if int(getattr(task, "attempt_count", 0) or 0) >= int(getattr(task, "max_attempts", 0) or 0):
                    task.status = TaskStatus.FAILED.value
                    extracted = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
                    extracted.setdefault(
                        "bookkeeper_error",
                        "max_attempts_exhausted: startup backfill terminalized task",
                    )
                    task.extracted_data = extracted
                    continue

                rescue_kind = _bookkeeping_local_rescue_kind(task, now)
                if rescue_kind:
                    local_rescue_tasks.append(
                        (
                            str(task.id),
                            str(task.business_profile_id) if task.business_profile_id else None,
                            rescue_kind,
                        )
                    )
                    continue

                extracted = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
                raw_seq = extracted.get("bookkeeping_enqueue_seq")
                seq = 0
                if isinstance(raw_seq, int):
                    seq = raw_seq
                elif isinstance(raw_seq, str) and raw_seq.isdigit():
                    seq = int(raw_seq)
                seq += 1
                extracted["bookkeeping_enqueue_seq"] = seq
                extracted["bookkeeper_last_enqueued_at"] = now_iso
                task.extracted_data = extracted

                pending_events.append(
                    (
                        str(task.id),
                        str(task.business_profile_id) if task.business_profile_id else None,
                        seq,
                    )
                )

            await db.commit()

        for task_id, business_profile_id, seq in pending_events:
            await emit_bookkeeping_event(
                task_id=task_id,
                business_profile_id=business_profile_id,
                enqueue_seq=seq,
            )
            logger.info("Backfilled bookkeeping event for task %s (enqueue_seq=%s)", task_id, seq)

        for task_id, business_profile_id, rescue_kind in local_rescue_tasks:
            scheduled = _schedule_local_bookkeeping_rescue(task_id, business_profile_id, rescue_kind)
            if scheduled:
                logger.warning(
                    "Startup backfill: started backend-local bookkeeping rescue for task %s kind=%s",
                    task_id,
                    rescue_kind,
                )

    except Exception as e:
        logger.warning(f"Error backfilling bookkeeping tasks: {e}")
