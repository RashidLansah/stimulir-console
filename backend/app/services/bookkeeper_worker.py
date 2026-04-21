"""Bookkeeper Worker — Durable workflow for Xero bank reconciliation.

Simplified paid-match flow:
1. Task lands in BOOKKEEPING status
2. Choreo event fires → bookkeep_reconciliation
3. Worker leases task → loads cookies → auth probe (20s + 1 retry)
4. Browser agent navigates Xero bank reconcile → finds matching statement line → clicks OK → stops
5. API verification polls Xero for IsReconciled=true (3 attempts, 5s apart)
6. Task marked APPROVED (or FAILED / NEEDS_CONTEXT on auth wall)

Auth wall → NEEDS_CONTEXT → human logs into Xero → cookies stored → task resumes.
Infrastructure failures do not consume attempts.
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
from app.services.bookkeeper_constants import BookkeeperTerminalState

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
LEASE_DURATION_SECONDS = getattr(settings, "BOOKKEEPER_LEASE_DURATION_SECONDS", 600)
BOOKKEEPER_LEASE_LOCK_KEY = getattr(settings, "BOOKKEEPER_LEASE_LOCK_KEY", 438722)
LEASE_HEARTBEAT_SECONDS = 30

AUTH_PROBE_TIMEOUT_S = float(getattr(settings, "BOOKKEEPER_AUTH_PROBE_TIMEOUT_SECONDS", 20.0) or 20.0)
AUTH_PROBE_RETRIES = int(getattr(settings, "BOOKKEEPER_AUTH_PROBE_RETRIES", 1) or 1)
EXECUTE_TIMEOUT_S = float(getattr(settings, "BOOKKEEPER_BROWSER_EXECUTE_TIMEOUT_SECONDS", 1800) or 1800)
API_VERIFY_ATTEMPTS = 3
API_VERIFY_DELAY_S = 5.0

AUTH_WALL_BLOCK_REASONS = {"waf_block", "login_wall", "policy_login_blocked"}

BOOKKEEPING_LOCAL_RESCUE_MIN_ENQUEUE_SEQ = max(
    1,
    int(getattr(settings, "BOOKKEEPING_LOCAL_RESCUE_MIN_ENQUEUE_SEQ", 2) or 2),
)
BOOKKEEPING_LOCAL_RESCUE_GRACE_SECONDS = max(
    0,
    int(getattr(settings, "BOOKKEEPING_LOCAL_RESCUE_GRACE_SECONDS", 45) or 45),
)

# Worker state tracking
BOOKKEEPER_WORKER_RUNNING = False
BOOKKEEPER_WORKER_HEARTBEAT: Optional[datetime] = None
BOOKKEEPER_WORKER_LAST_ERROR: Optional[str] = None

# Trace queue — non-blocking batched writes
_bk_trace_queue: asyncio.Queue = asyncio.Queue(maxsize=200)
_bk_trace_worker_started = False
_bk_fork_ids: Dict[str, UUID] = {}
_LOCAL_BOOKKEEPING_RESCUE_TASKS: Dict[str, asyncio.Task[Any]] = {}


# ═══════════════════════════════════════════════════════════════════════════
# Text / type helpers
# ═══════════════════════════════════════════════════════════════════════════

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


def _normalize_match_text(value: Any) -> str:
    return "".join(ch for ch in _to_text(value).lower() if ch.isalnum())


def _bookkeeping_mode(extracted: Any) -> str:
    if not isinstance(extracted, dict):
        return "browser"
    raw = str(extracted.get("bookkeeping_mode") or "").strip().lower()
    if raw in {"api_publish", "api", "publish"}:
        return "api_publish"
    return "browser"


# ═══════════════════════════════════════════════════════════════════════════
# Auth helpers
# ═══════════════════════════════════════════════════════════════════════════

def _sanitize_cookies(cookies: list) -> list:
    return normalize_cookies_for_playwright(cookies if isinstance(cookies, list) else [])


def _get_required_auth_domains() -> list[str]:
    raw = str(
        getattr(settings, "BOOKKEEPER_AUTH_REQUIRED_DOMAINS", ".xero.com,login.xero.com,go.xero.com")
        or ".xero.com,login.xero.com,go.xero.com"
    )
    domains = [item.strip() for item in raw.split(",") if item.strip()]
    return domains or [".xero.com", "login.xero.com", "go.xero.com"]


def _compute_context_quality(
    cookies: list[dict[str, Any]],
    *,
    context_age_seconds: Optional[float],
    required_domains: list[str],
) -> tuple[int, str]:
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


def _classify_blocked_reason(text: str) -> str:
    lowered = (text or "").lower()
    if "credentials not configured" in lowered or "missing_credentials" in lowered:
        return "missing_credentials"
    if (
        "auth probe exceeded" in lowered
        or "auth probe timeout" in lowered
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
    return "unknown"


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
    return datetime.utcnow().isoformat()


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
        extracted.get("bookkeeper_terminal_state") == BookkeeperTerminalState.PUBLISHED_API_PENDING_BROWSER_RECONCILIATION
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
    fallback_primary = "MiniMaxAI/MiniMax-M2.5-fast"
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
        "bookkeeper_retry_model phase=%s attempt=%s model=%s",
        phase, attempt_count, selected,
    )
    return selected


# Kept for backward compat with tests that import it — always False for paid-match.
def _should_run_browser_verification(
    task_data: Dict[str, Any],
    reconciliation_step_name: str,
) -> bool:
    return False


def decide_xero_login_policy(
    *,
    auth_mode: str,
    probe_authenticated: bool,
    probe_blocked_reason: Optional[str],
    login_attempted: bool,
    probe_error: Optional[str] = None,
) -> tuple[str, bool, bool, Optional[str]]:
    if probe_blocked_reason in {"waf_block"}:
        return "unauthenticated", False, True, "waf_block"
    if probe_authenticated:
        return "authenticated", False, False, None
    if probe_error and not probe_blocked_reason:
        return "unknown", False, False, None
    if auth_mode == "session_only":
        if probe_blocked_reason:
            return "unauthenticated", False, True, probe_blocked_reason
        return "unauthenticated", False, False, None
    if login_attempted:
        return "unauthenticated", False, True, "login_wall"
    return "unauthenticated", True, False, None


# ═══════════════════════════════════════════════════════════════════════════
# Xero API verification helpers — invoice / payment / bank transaction
# ═══════════════════════════════════════════════════════════════════════════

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
        "provider_transaction_id", "xero_transaction_id", "bank_transaction_id",
        "transaction_id", "id", "bankTransactionId", "BankTransactionID",
    ):
        _push(row.get(key))

    raw = row.get("raw")
    if isinstance(raw, dict):
        for key in (
            "provider_transaction_id", "xero_transaction_id", "bank_transaction_id",
            "transaction_id", "id", "Id", "bankTransactionId", "BankTransactionID",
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
        return {"verified": False, "matched": False, "reconciled": None, "reason": "missing_transaction_id", "matched_transaction_id": None}

    matched_row: Optional[Dict[str, Any]] = None
    matched_id: Optional[str] = None
    for row in rows:
        row_ids = _extract_row_transaction_ids(row)
        if target in row_ids:
            matched_row = row
            matched_id = row_ids[0] if row_ids else target
            break

    if not matched_row:
        return {"verified": False, "matched": False, "reconciled": None, "reason": "transaction_not_found", "matched_transaction_id": None}

    reconciled = _extract_row_reconciled_flag(matched_row)
    if reconciled is True:
        return {"verified": True, "matched": True, "reconciled": True, "reason": "api_is_reconciled", "matched_transaction_id": matched_id}
    if reconciled is False:
        return {"verified": False, "matched": True, "reconciled": False, "reason": "api_not_reconciled", "matched_transaction_id": matched_id}
    return {"verified": False, "matched": True, "reconciled": None, "reason": "api_reconcile_flag_missing", "matched_transaction_id": matched_id}


# --- Invoice helpers ---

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
    return _normalize_tx_id(value)


def _extract_invoice_number(row: Dict[str, Any]) -> Optional[str]:
    candidates = (row.get("InvoiceNumber"), row.get("invoice_number"), row.get("invoiceNumber"))
    raw = row.get("raw")
    if isinstance(raw, dict):
        candidates = (*candidates, raw.get("InvoiceNumber"), raw.get("invoice_number"))
    for candidate in candidates:
        text = _to_text(candidate)
        if text:
            return text
    return None


def _extract_invoice_reference(row: Dict[str, Any]) -> Optional[str]:
    candidates = (row.get("Reference"), row.get("reference"))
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


# --- Payment helpers ---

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
        row.get("PaymentID"), row.get("payment_id"), row.get("paymentId"),
        row.get("provider_record_id"), row.get("id"),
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

    candidates = (row.get("UpdatedDateUTC"), row.get("updated_at"), row.get("Date"), row.get("date"))
    raw = row.get("raw")
    if isinstance(raw, dict):
        candidates = (*candidates, raw.get("UpdatedDateUTC"), raw.get("Date"))
    for candidate in candidates:
        parsed = _parse(candidate)
        if parsed is not None:
            return parsed
    return None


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
        return {"verified": False, "matched": False, "reconciled": None, "reason": "live_payment_not_found", "matched_payment_id": None}

    filtered.sort(key=lambda row: _extract_payment_date_value(row) or datetime.min, reverse=True)
    latest = filtered[0]
    reconciled = _extract_payment_reconciled_flag(latest)
    matched_payment_id = _extract_payment_id(latest)
    payment_status = _extract_payment_status(latest) or None

    if reconciled is True:
        return {"verified": True, "matched": True, "reconciled": True, "reason": "live_payment_is_reconciled", "matched_payment_id": matched_payment_id, "payment_status": payment_status}
    if reconciled is False:
        return {"verified": False, "matched": True, "reconciled": False, "reason": "live_payment_not_reconciled", "matched_payment_id": matched_payment_id, "payment_status": payment_status}
    return {"verified": False, "matched": True, "reconciled": None, "reason": "live_payment_reconcile_flag_missing", "matched_payment_id": matched_payment_id, "payment_status": payment_status}


# --- Live invoice context + fetch ---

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
        ) or None,
        "invoice_number": _to_text(
            extracted.get("invoice_number")
            or extracted.get("invoice_id")
            or accounting_publish.get("invoice_number")
        ) or None,
        "reference": _to_text(extracted.get("reference") or accounting_publish.get("reference")) or None,
        "vendor": _to_text(
            extracted.get("contact_name")
            or extracted.get("vendor_name")
            or extracted.get("vendor")
            or extracted.get("payee")
        ) or None,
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
    """Fetch invoice data via AccountingCLI (handles token refresh automatically)."""
    from app.services.tool_runtime.accounting_adapter import AccountingToolAdapter
    from app.services.tool_runtime.base import ToolIntent

    adapter = AccountingToolAdapter()
    response = await adapter.execute(
        ToolIntent(tool="accounting", operation="list_invoices", args={
            "business_profile_id": business_profile_id,
            "provider": "xero",
        }),
        actor_user_id=owner_user_id,
    )
    rows = _coerce_invoice_rows(response.get("result"))
    if not rows:
        return {"available": True, "applicable": True, "verified": False, "reason": "no_invoices_returned", "rows": []}
    return {"available": True, "applicable": True, "verified": False, "reason": "live_invoice_fetched", "rows": rows}


async def _verify_reconciliation_via_api(
    task_data: Dict[str, Any],
    reconciliation_result: Dict[str, Any],
) -> Dict[str, Any]:
    """Check Xero API for IsReconciled=true on the payment (live API call)."""
    provider = _to_text(task_data.get("provider")).lower() or "xero"
    owner_user_id = _to_text(task_data.get("owner_user_id"))
    business_profile_id = _to_text(task_data.get("business_profile_id"))
    target_transaction_id = _extract_task_transaction_id(task_data, reconciliation_result)

    if provider != "xero":
        return {"available": False, "applicable": False, "verified": False, "reason": "provider_not_supported"}
    if not business_profile_id or not owner_user_id:
        return {"available": False, "applicable": False, "verified": False, "reason": "missing_connection_context"}

    live_invoice_context = _extract_live_invoice_context(task_data, reconciliation_result)
    stored_payment_id = _to_text(live_invoice_context.get("stored_payment_id")) or None

    # ── Primary path: GET /internal/data/bank-transaction/{id} (live Xero API) ──
    # Uses the bank statement line ID from the task itself — stable regardless of whether
    # the API-created payment/invoice was later voided or deleted in Xero.
    if target_transaction_id:
        try:
            from app.services.tool_runtime.accounting_adapter import AccountingToolAdapter
            from app.services.tool_runtime.base import ToolIntent

            adapter = AccountingToolAdapter()
            response = await adapter.execute(
                ToolIntent(tool="accounting", operation="get_bank_transaction", args={
                    "business_profile_id": business_profile_id,
                    "provider": "xero",
                    "bank_transaction_id": target_transaction_id,
                }),
                actor_user_id=owner_user_id,
            )
            result = response.get("result") or {}
            is_reconciled = bool(result.get("is_reconciled"))
            bt_status = _to_text(result.get("status")) or None

            logger.info(
                "Live bank transaction verification for %s: is_reconciled=%s, status=%s",
                target_transaction_id, is_reconciled, bt_status,
            )

            if is_reconciled:
                return {
                    "available": True, "applicable": True, "verified": True,
                    "provider": "xero",
                    "target_transaction_id": target_transaction_id,
                    "matched_transaction_id": target_transaction_id,
                    "bank_transaction_status": bt_status,
                    "reason": "live_bank_transaction_is_reconciled",
                }
            return {
                "available": True, "applicable": True, "verified": False,
                "provider": "xero",
                "target_transaction_id": target_transaction_id,
                "bank_transaction_status": bt_status,
                "reason": "live_bank_transaction_not_reconciled",
            }
        except Exception as exc:
            logger.error(
                "Live bank transaction verification failed for %s: %s",
                target_transaction_id, exc, exc_info=True,
            )
            # Fall through to payment/invoice paths below

    # ── Secondary path: GET /internal/data/payments/{payment_id} (live Xero API) ──
    if stored_payment_id:
        try:
            from app.services.tool_runtime.accounting_adapter import AccountingToolAdapter
            from app.services.tool_runtime.base import ToolIntent

            adapter = AccountingToolAdapter()
            response = await adapter.execute(
                ToolIntent(tool="accounting", operation="get_payment", args={
                    "business_profile_id": business_profile_id,
                    "provider": "xero",
                    "payment_id": stored_payment_id,
                }),
                actor_user_id=owner_user_id,
            )
            result = response.get("result") or {}
            is_reconciled = bool(result.get("is_reconciled"))
            payment_status = _to_text(result.get("status")) or None

            logger.info(
                "Live payment verification for %s: is_reconciled=%s, status=%s",
                stored_payment_id, is_reconciled, payment_status,
            )

            if is_reconciled:
                return {
                    "available": True, "applicable": True, "verified": True,
                    "provider": "xero",
                    "target_transaction_id": target_transaction_id,
                    "matched_transaction_id": stored_payment_id,
                    "payment_id": stored_payment_id,
                    "payment_status": payment_status,
                    "reason": "live_payment_is_reconciled",
                }
            return {
                "available": True, "applicable": True, "verified": False,
                "provider": "xero",
                "target_transaction_id": target_transaction_id,
                "payment_id": stored_payment_id,
                "payment_status": payment_status,
                "reason": "live_payment_not_reconciled",
            }
        except Exception as exc:
            logger.error("Live payment verification failed for payment %s: %s", stored_payment_id, exc, exc_info=True)
            # Fall through to legacy paths below

    # ── Fallback path 1: live invoice fetch → check payment rows for IsReconciled ──
    live_invoice_id = _to_text(live_invoice_context.get("invoice_id")) or None
    live_invoice_verification: Optional[Dict[str, Any]] = None

    if live_invoice_id:
        try:
            from app.services.tool_runtime.accounting_adapter import AccountingToolAdapter
            from app.services.tool_runtime.base import ToolIntent

            adapter = AccountingToolAdapter()
            inv_response = await adapter.execute(
                ToolIntent(tool="accounting", operation="get_invoice", args={
                    "business_profile_id": business_profile_id,
                    "provider": "xero",
                    "invoice_id": live_invoice_id,
                }),
                actor_user_id=owner_user_id,
            )
            inv_result = inv_response.get("result") or {}
            payments = _coerce_payment_rows(inv_result.get("payments"))
            invoice_status = _to_text(inv_result.get("status")) or None
            logger.info(
                "Live invoice fetch for %s: status=%s, payments=%d",
                live_invoice_id, invoice_status, len(payments),
            )
            # Payments from GET /Invoices/{id} lack the nested Invoice sub-object so
            # _payment_matches_invoice_context can't filter by invoice_id.
            # All payments here are already scoped to this invoice — evaluate directly.
            active_payments = [
                p for p in payments if _extract_payment_status(p) != "DELETED"
            ]
            active_payments.sort(
                key=lambda p: _extract_payment_date_value(p) or datetime.min, reverse=True
            )
            latest_payment = active_payments[0] if active_payments else None
            if latest_payment is not None:
                reconciled = _extract_payment_reconciled_flag(latest_payment)
                matched_pid = _extract_payment_id(latest_payment)
                pay_status = _extract_payment_status(latest_payment) or None
                if reconciled is True:
                    return {
                        "available": True, "applicable": True, "verified": True,
                        "provider": "xero", "invoice_id": live_invoice_id,
                        "invoice_status": invoice_status,
                        "target_transaction_id": target_transaction_id,
                        "matched_payment_id": matched_pid,
                        "payment_status": pay_status,
                        "payments_scanned": len(payments),
                        "reason": "live_payment_is_reconciled",
                    }
                live_invoice_verification = {
                    "available": True, "applicable": True, "verified": False,
                    "provider": "xero", "invoice_id": live_invoice_id,
                    "invoice_status": invoice_status,
                    "target_transaction_id": target_transaction_id,
                    "matched_payment_id": matched_pid,
                    "payment_status": pay_status,
                    "payments_scanned": len(payments),
                    "reason": "live_payment_not_reconciled" if reconciled is False else "live_payment_reconcile_flag_missing",
                }
            else:
                live_invoice_verification = {
                    "available": True, "applicable": True, "verified": False,
                    "provider": "xero", "invoice_id": live_invoice_id,
                    "invoice_status": invoice_status,
                    "target_transaction_id": target_transaction_id,
                    "payments_scanned": len(payments),
                    "reason": "live_invoice_no_active_payments",
                }
        except Exception as exc:
            logger.error("Live invoice verification failed for invoice %s: %s", live_invoice_id, exc, exc_info=True)
            live_invoice_verification = {
                "available": False, "applicable": True, "verified": False,
                "provider": "xero", "invoice_id": live_invoice_id,
                "reason": "live_invoice_verification_unavailable", "error": str(exc)[:500],
            }

    if live_invoice_verification is not None:
        return live_invoice_verification

    # ── Fallback path 2 (legacy): local DB invoice rows ──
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
                    row_invoice_id = _extract_invoice_id(row.get("InvoiceID") or row.get("invoice_id") or row.get("id"))
                    if target_invoice_id and row_invoice_id == target_invoice_id:
                        matched_invoice = row
                        break
                if matched_invoice is None and invoice_rows:
                    matched_invoice = invoice_rows[0]

                if matched_invoice is not None:
                    payment_rows = _coerce_payment_rows(matched_invoice.get("Payments"))
                    live_invoice_verification = {
                        "available": True, "applicable": True, "provider": "xero",
                        "invoice_id": live_invoice_id,
                        "invoice_number": _extract_invoice_number(matched_invoice),
                        "invoice_reference": _extract_invoice_reference(matched_invoice),
                        "invoice_contact_name": _extract_invoice_contact_name(matched_invoice),
                        "payments_scanned": len(payment_rows),
                        **_evaluate_live_xero_payment_rows(live_invoice_context, payment_rows),
                    }
                else:
                    live_invoice_verification = {
                        "available": True, "applicable": True, "verified": False,
                        "provider": "xero", "invoice_id": live_invoice_id,
                        "reason": "live_invoice_not_found",
                    }
            else:
                live_invoice_verification = {
                    "provider": "xero", "invoice_id": live_invoice_id,
                    **{k: v for k, v in live_invoice_response.items() if k != "rows"},
                }
        except Exception as exc:
            logger.error("Live invoice verification failed for invoice %s: %s", live_invoice_id, exc, exc_info=True)
            live_invoice_verification = {
                "available": False, "applicable": True, "verified": False,
                "provider": "xero", "invoice_id": live_invoice_id,
                "reason": "live_invoice_verification_unavailable", "error": str(exc)[:500],
            }

        if live_invoice_verification and live_invoice_verification.get("verified"):
            return {"target_transaction_id": target_transaction_id, **live_invoice_verification}

    # ── Fallback path 3: local DB bank transactions → check IsReconciled flag ──
    bank_tx_verification: Optional[Dict[str, Any]] = None
    if target_transaction_id:
        try:
            from app.services.tool_runtime.accounting_adapter import AccountingToolAdapter
            from app.services.tool_runtime.base import ToolIntent

            adapter = AccountingToolAdapter()
            args: Dict[str, Any] = {"business_profile_id": business_profile_id, "provider": "xero"}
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
                "available": True, "applicable": True,
                "target_transaction_id": target_transaction_id,
                "provider": "xero", "rows_scanned": len(rows), "since": since,
                **verdict,
            }
        except Exception as exc:
            bank_tx_verification = {
                "available": False, "applicable": True, "verified": False,
                "reason": "api_verification_unavailable",
                "target_transaction_id": target_transaction_id,
                "provider": "xero", "error": str(exc)[:500],
            }
        if bank_tx_verification and bank_tx_verification.get("verified"):
            return bank_tx_verification

    if live_invoice_verification is not None:
        return {"target_transaction_id": target_transaction_id, **live_invoice_verification}
    if bank_tx_verification is not None:
        return bank_tx_verification
    return {
        "available": False, "applicable": False, "verified": False,
        "provider": "xero", "target_transaction_id": target_transaction_id,
        "reason": "missing_payment_id" if not stored_payment_id else "missing_invoice_context",
    }


# ═══════════════════════════════════════════════════════════════════════════
# Storage state loading (takeover → stored cookies)
# ═══════════════════════════════════════════════════════════════════════════

async def _load_storage_state(task_data: Dict[str, Any]) -> Dict[str, Any]:
    from app.models.browser_context import StoredBrowserContext

    extracted = task_data.get("extracted_data") if isinstance(task_data.get("extracted_data"), dict) else {}

    # Priority 1: one-shot takeover storage state
    takeover_ss = extracted.get("bookkeeper_takeover_storage_state") if isinstance(extracted, dict) else None
    if isinstance(takeover_ss, dict):
        ttl = int(getattr(settings, "BOOKKEEPER_AUTH_PROBE_TTL_SECONDS", 300) or 300)
        fresh = True
        ts = extracted.get("bookkeeper_takeover_storage_state_at")
        if isinstance(ts, str) and ts:
            try:
                age = (datetime.utcnow() - datetime.fromisoformat(ts)).total_seconds()
                fresh = age <= max(30, ttl)
            except Exception:
                fresh = True
        if fresh:
            cookies = _sanitize_cookies(takeover_ss.get("cookies") if isinstance(takeover_ss.get("cookies"), list) else [])
            origins = [dict(o) for o in takeover_ss.get("origins", []) if isinstance(o, dict)]
            if cookies:
                return {"storage_state": {"cookies": cookies, "origins": origins}, "age": 0.0, "source": "takeover"}

    # Priority 2: stored browser context for business profile
    bp_id = task_data.get("business_profile_id")
    if not bp_id:
        return {"storage_state": {"cookies": [], "origins": []}, "age": None, "source": "none"}

    async with get_async_session() as db:
        result = await db.execute(
            select(StoredBrowserContext).where(StoredBrowserContext.business_profile_id == UUID(str(bp_id)))
        )
        stored = result.scalar_one_or_none()
        if not stored:
            return {"storage_state": {"cookies": [], "origins": []}, "age": None, "source": "none"}

        cookies = _sanitize_cookies(stored.cookies or [])
        age = None
        if hasattr(stored, "updated_at") and stored.updated_at:
            try:
                age = max(0.0, (datetime.utcnow() - stored.updated_at).total_seconds())
            except Exception:
                pass
        return {"storage_state": {"cookies": cookies, "origins": []}, "age": age, "source": "cookies"}


# ═══════════════════════════════════════════════════════════════════════════
# Browser execution step — auth probe + browser agent
# ═══════════════════════════════════════════════════════════════════════════

def _build_expected(task_data: Dict[str, Any]) -> Dict[str, Any]:
    extracted = task_data.get("extracted_data") if isinstance(task_data.get("extracted_data"), dict) else {}
    publish = extracted.get("accounting_publish", {}) if isinstance(extracted.get("accounting_publish"), dict) else {}
    payment = publish.get("payment", {}) if isinstance(publish.get("payment"), dict) else {}
    payment_raw = payment.get("raw", {}) if isinstance(payment.get("raw"), dict) else {}

    # Extract bank account ID from the payment response for direct BankRec URL
    bank_account_id = None
    account_info = payment_raw.get("Account") if isinstance(payment_raw.get("Account"), dict) else {}
    if account_info:
        bank_account_id = account_info.get("AccountID")

    return {
        "vendor": extracted.get("contact_name") or extracted.get("vendor_name") or extracted.get("vendor") or extracted.get("payee"),
        "amount": extracted.get("amount"),
        "currency": extracted.get("currency"),
        "reference": extracted.get("reference") or extracted.get("invoice_number"),
        "description": extracted.get("description") or extracted.get("statement_description") or extracted.get("merchant_name"),
        "published_paid_match_ready": True,
        "reconciliation_mode": "paid_match_ok",
        "bank_account_id": bank_account_id,
        "bank_account_name": account_info.get("Name"),
    }


async def _execute_browser_step(task_data: Dict[str, Any]) -> Dict[str, Any]:
    """Auth probe (20s + 1 retry) then browser agent execution for paid-match."""
    from app.services.bookkeeper_browser_agent import bookkeeper_browser_agent
    from app.services.bookkeeper_prompts import get_bookkeeper_prompt_async

    task_id = str(task_data.get("id") or "")
    if not task_id:
        return {"error": "Missing task id", "blocked_reason": "unknown", "history": []}

    required_domains = _get_required_auth_domains()

    # Load cookies
    ctx = await _load_storage_state(task_data)
    storage_state = ctx.get("storage_state", {"cookies": [], "origins": []})
    cookies = storage_state.get("cookies", [])
    age = ctx.get("age")
    source = ctx.get("source", "none")
    quality_score, quality_reason = _compute_context_quality(
        cookies, context_age_seconds=age, required_domains=required_domains,
    )

    # No cookies → immediate auth wall
    if not cookies:
        await _emit_trace(task_id, ds.DurableSessionEventTypes.AUTH_PREFLIGHT_FAILED, {
            "auth_state": "unauthenticated", "probe_message": "no_browser_context",
        })
        return {
            "error": "No authenticated browser context available.",
            "history": [], "blocked_reason": "login_wall",
            "auth_state": "unauthenticated", "reauth_handoff_required": True,
            "context_quality_score": quality_score, "source": source,
        }

    # Auth probe with retry (20s timeout, 1 retry)
    probe = None
    probe_error = None
    for attempt in range(1 + AUTH_PROBE_RETRIES):
        try:
            probe = await asyncio.wait_for(
                bookkeeper_browser_agent.probe_auth(task_id=task_id, storage_state=storage_state),
                timeout=AUTH_PROBE_TIMEOUT_S,
            )
            break
        except asyncio.TimeoutError:
            probe_error = f"auth probe timeout ({AUTH_PROBE_TIMEOUT_S}s), attempt {attempt + 1}"
            if attempt < AUTH_PROBE_RETRIES:
                await asyncio.sleep(2)

    if probe is None:
        return {
            "error": f"infra_unavailable: {probe_error}",
            "history": [], "blocked_reason": "infra_unavailable",
            "auth_state": "unknown", "context_quality_score": quality_score, "source": source,
        }

    authenticated = bool(probe.get("authenticated"))
    probe_url = probe.get("final_url")
    probe_blocked = probe.get("blocked_reason")
    probe_msg = probe.get("message") or probe.get("error")

    auth_profile = _compute_auth_profile_state(
        probe_authenticated=authenticated,
        probe_blocked_reason=probe_blocked,
        probe_error=probe_msg if not authenticated else None,
    )

    if authenticated:
        await _emit_trace(task_id, ds.DurableSessionEventTypes.AUTH_PREFLIGHT_OK, {
            "auth_state": "authenticated", "probe_final_url": probe_url,
            "context_quality_score": quality_score,
        })
    else:
        await _emit_trace(task_id, ds.DurableSessionEventTypes.AUTH_PROBE_UNAUTHENTICATED, {
            "auth_state": "unauthenticated", "blocked_reason": probe_blocked or "login_wall",
            "probe_final_url": probe_url,
        })
        return {
            "error": probe_msg or "Xero authentication required.",
            "history": [], "blocked_reason": probe_blocked or "login_wall",
            "auth_state": "unauthenticated", "reauth_handoff_required": True,
            "auth_probe_final_url": probe_url, "auth_profile_state": auth_profile,
            "context_quality_score": quality_score, "source": source,
        }

    # Build prompt and execute browser agent
    task_data_copy = dict(task_data)
    ext = dict(task_data.get("extracted_data") or {}) if isinstance(task_data.get("extracted_data"), dict) else {}
    ext["auth_state"] = "authenticated"
    ext["context_quality_score"] = quality_score
    task_data_copy["extracted_data"] = ext

    prompt = await get_bookkeeper_prompt_async("bank_reconciliation_paid_match", task_data_copy)
    expected = _build_expected(task_data_copy)
    model = _select_bookkeeper_retry_model(task_data, phase="execute")

    try:
        response = await asyncio.wait_for(
            bookkeeper_browser_agent.execute(
                task=prompt,
                credentials={"email": "", "password": ""},
                task_id=task_id,
                storage_state=storage_state,
                auth_state="authenticated",
                allow_login=False,
                expected=expected,
                model=model,
                record_session=True,
            ),
            timeout=EXECUTE_TIMEOUT_S,
        )
    except asyncio.TimeoutError:
        return {
            "error": f"timeout: browser execute exceeded {EXECUTE_TIMEOUT_S}s",
            "history": [], "blocked_reason": "timeout",
            "auth_state": "authenticated", "model_used": model,
        }

    # Unpack response
    if response.get("success"):
        result = response.get("result")
        if result is None:
            result = {}
        elif isinstance(result, str):
            result = {"output": result}
        elif not isinstance(result, dict):
            result = {"output": str(result)}

        output = response.get("output")
        if isinstance(output, dict):
            for k, v in output.items():
                result.setdefault(k, v)
        elif output is not None:
            result.setdefault("output", output)

        result["success"] = True
        result["history"] = response.get("history", [])
        if isinstance(response.get("evidence"), dict):
            result["evidence"] = response["evidence"]
        result["auth_state"] = "authenticated"
        result["model_used"] = model
        return result

    # Failure
    error_msg = str(response.get("message") or response.get("error") or "Unknown error").strip()
    history = response.get("history", [])
    evidence = response.get("evidence") if isinstance(response.get("evidence"), dict) else {}
    blocked = str(response.get("blocked_reason") or "unknown").strip()
    if blocked in {"", "unknown", "timeout"} and not history and not evidence:
        blocked = "infra_unavailable"

    return {
        "error": error_msg, "history": history, "evidence": evidence,
        "blocked_reason": blocked, "auth_state": "authenticated",
        "reauth_handoff_required": blocked in AUTH_WALL_BLOCK_REASONS,
        "auth_probe_final_url": probe_url, "model_used": model,
    }


# ═══════════════════════════════════════════════════════════════════════════
# API verification with retry polling
# ═══════════════════════════════════════════════════════════════════════════

async def _verify_reconciliation_api_with_polling(
    task_data: Dict[str, Any],
    reconciliation_result: Dict[str, Any],
) -> Dict[str, Any]:
    """Poll Xero API up to API_VERIFY_ATTEMPTS times for IsReconciled=true."""
    last_result: Dict[str, Any] = {"verified": False, "reason": "not_attempted"}
    for attempt in range(API_VERIFY_ATTEMPTS):
        if attempt > 0:
            await asyncio.sleep(API_VERIFY_DELAY_S)

        try:
            result = await _verify_reconciliation_via_api(task_data, reconciliation_result)
        except Exception as exc:
            last_result = {"verified": False, "reason": "api_error", "error": str(exc)[:500], "attempt": attempt + 1}
            logger.warning("API verify attempt %d/%d failed: %s", attempt + 1, API_VERIFY_ATTEMPTS, exc)
            continue

        last_result = result
        last_result["attempt"] = attempt + 1
        if result.get("verified"):
            logger.info("API verify confirmed IsReconciled=true on attempt %d/%d", attempt + 1, API_VERIFY_ATTEMPTS)
            return last_result

        logger.info("API verify attempt %d/%d: not yet reconciled (reason=%s)", attempt + 1, API_VERIFY_ATTEMPTS, result.get("reason"))

    return last_result


# ═══════════════════════════════════════════════════════════════════════════
# Choreo durable function — the main reconciliation workflow
# ═══════════════════════════════════════════════════════════════════════════

@choreo.function(
    "bookkeep-reconciliation",
    trigger="reconciliation.bookkeeping_needed",
    retries=3,
    timeout=settings.BOOKKEEPER_CHOREO_TIMEOUT_SECONDS,
    concurrency=1,
)
async def bookkeep_reconciliation(ctx, step):
    """
    3-step paid-match reconciliation:
      1. bank-reconciliation-paid-match — auth probe + browser agent clicks OK
      2. verify-reconciliation-api       — poll Xero API for IsReconciled=true
      3. finish-bookkeeping              — mark task APPROVED
    """
    task_id = ctx.data.get("task_id")

    logger.info(f"Starting bookkeeper processing for task {task_id}")

    heartbeat_task: Optional[asyncio.Task] = None
    task_data: Optional[Dict[str, Any]] = None
    try:
        # Step 1: Load and lease task
        task_data = await step.run("load-task", lambda: _load_bookkeeper_task(task_id))
        if not task_data:
            logger.info(f"Task {task_id} not loadable — skipping")
            return {"outcome": "skipped", "reason": "task_not_loadable"}

        heartbeat_task = _start_task_lease_heartbeat(task_id, "bookkeeper-worker")

        # Create a dedicated bookkeeper fork for tracing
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

        await _emit_trace(task_id, ds.DurableSessionEventTypes.TASK_LEASED, {
            "worker_id": "bookkeeper-worker", "task_type": "bookkeeping",
        })

        # ── Step 1: Browser execute ────────────────────────────────────
        await _emit_trace(task_id, ds.DurableSessionEventTypes.BROWSER_EXECUTION_STARTED, {
            "step": "bank-reconciliation-paid-match", "agent": "bookkeeper-agent-1",
        })

        reconciliation_result = await step.run(
            "bank-reconciliation-paid-match",
            lambda: _execute_browser_step(task_data),
        )

        history = reconciliation_result.get("history") or []
        evidence = reconciliation_result.get("evidence") or {}

        if history:
            await _store_execution_timeline(task_id, history)

        await _emit_trace(task_id, ds.DurableSessionEventTypes.BROWSER_EXECUTION_COMPLETED, {
            "step": "bank-reconciliation-paid-match", "agent": "bookkeeper-agent-1",
            "success": bool(reconciliation_result.get("success")),
            "history_count": len(history),
        })
        await _emit_bookkeeper_step_traces(task_id, history, evidence if isinstance(evidence, dict) else {})

        # Auth wall → hand off to human
        blocked_reason = str(reconciliation_result.get("blocked_reason") or "")
        if blocked_reason in AUTH_WALL_BLOCK_REASONS:
            await _emit_trace(task_id, ds.DurableSessionEventTypes.TAKEOVER_REQUIRED, {
                "reason": blocked_reason,
                "auth_state": reconciliation_result.get("auth_state", "unauthenticated"),
            })
            await _mark_task_needs_context_takeover(
                task_id,
                blocked_reason=blocked_reason,
                error=str(reconciliation_result.get("error") or "Authentication wall detected"),
                probe_final_url=reconciliation_result.get("auth_probe_final_url"),
                probe_blocked_reason=blocked_reason,
                probe_authenticated=False,
                probe_message=str(reconciliation_result.get("error") or "")[:500] or None,
            )
            return {"task_id": task_id, "outcome": "needs_context", "blocked_reason": blocked_reason}

        # Infra failure → let Choreo retry (don't consume attempt)
        if blocked_reason == "infra_unavailable":
            raise RuntimeError(f"infra_unavailable: {reconciliation_result.get('error')}")

        # ── Step 2: API verification with retry polling ────────────────
        await _emit_trace(task_id, ds.DurableSessionEventTypes.STEP_STARTED, {
            "step": "verify-reconciliation-api",
        })

        api_result = await step.run(
            "verify-reconciliation-api",
            lambda: _verify_reconciliation_api_with_polling(task_data, reconciliation_result),
        )

        await _emit_trace(task_id, ds.DurableSessionEventTypes.STEP_COMPLETED, {
            "step": "verify-reconciliation-api",
            "verified": bool(api_result.get("verified")),
            "reason": api_result.get("reason"),
            "attempt": api_result.get("attempt"),
        })

        if api_result.get("verified"):
            await _emit_trace(task_id, ds.DurableSessionEventTypes.RECONCILIATION_GATE_PASSED, {
                "gate": "api", "reason": api_result.get("reason"),
                "target_transaction_id": api_result.get("target_transaction_id"),
            })
        else:
            await _emit_trace(task_id, ds.DurableSessionEventTypes.RECONCILIATION_GATE_FAILED, {
                "gate": "api", "reason": api_result.get("reason"),
            })
            browser_err = str(reconciliation_result.get("error") or "").strip()
            api_err = str(api_result.get("reason") or "verification_failed")
            raise RuntimeError(
                f"Paid-match verification failed: API says not reconciled after {API_VERIFY_ATTEMPTS} attempts "
                f"(api_reason={api_err}, browser_error={browser_err})"
            )

        # ── Step 3: Finish ─────────────────────────────────────────────
        completion_payload = dict(reconciliation_result) if isinstance(reconciliation_result, dict) else {}
        completion_payload.pop("_storage_state", None)
        completion_payload["completion_gate"] = "api"
        completion_payload["completion_gate_reason"] = str(api_result.get("reason") or "api_is_reconciled")
        completion_payload["reconciled"] = True
        completion_payload["success"] = True
        completion_payload["api_verification"] = {
            "provider": api_result.get("provider"),
            "target_transaction_id": api_result.get("target_transaction_id"),
            "matched_transaction_id": api_result.get("matched_transaction_id"),
            "rows_scanned": api_result.get("rows_scanned"),
            "reason": api_result.get("reason"),
            "attempts": api_result.get("attempt"),
        }

        recording = {"url": reconciliation_result.get("recording_url"), "duration": reconciliation_result.get("recording_duration")}
        await step.run(
            "finish-bookkeeping",
            lambda: _complete_task(task_id, completion_payload, recording),
        )

        await _emit_trace(task_id, ds.DurableSessionEventTypes.GRADUATION_COMPLETED, {
            "outcome": "approved", "task_id": task_id, "completion_gate": "api",
        })

        return {"task_id": task_id, "outcome": "approved", "steps_completed": step.get_completed_steps()}

    except Exception as e:
        logger.error(f"Bookkeeper processing failed for task {task_id}: {e}")
        error_text = str(e)
        blocked_reason = _classify_blocked_reason(error_text)
        infra_failure = blocked_reason == "infra_unavailable"

        attempt_count = (task_data or {}).get("attempt_count", 1)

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


# ═══════════════════════════════════════════════════════════════════════════
# Task state transitions
# ═══════════════════════════════════════════════════════════════════════════

async def _load_bookkeeper_task(task_id: str) -> Optional[Dict[str, Any]]:
    """Atomically lease a bookkeeping task with SELECT FOR UPDATE SKIP LOCKED."""
    from sqlalchemy import select, and_, update, or_

    async with get_async_session() as db:
        now = datetime.utcnow()

        try:
            # Update shared heartbeat for UI
            try:
                from app.services import choreo_worker as _choreo_worker
                _choreo_worker.CHOREO_WORKER_HEARTBEAT = now
            except Exception:
                pass

            # Cleanup expired leases
            await db.execute(
                update(Task)
                .where(
                    and_(
                        Task.task_type == TaskType.BOOKKEEPING.value,
                        Task.status == TaskStatus.LEASED.value,
                        Task.lease_id.is_not(None),
                        or_(
                            Task.lease_expires_at.is_(None),
                            Task.lease_expires_at < now,
                        ),
                    )
                )
                .values(
                    status=TaskStatus.BOOKKEEPING.value,
                    lease_id=None, leased_by=None, leased_at=None, lease_expires_at=None,
                )
            )
            # Cleanup orphaned leases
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
                    lease_id=None, leased_at=None, lease_expires_at=None,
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
                        .values(lease_expires_at=now + timedelta(seconds=LEASE_DURATION_SECONDS))
                    )
                    await db.commit()
                    if result.rowcount == 0:
                        return
        except asyncio.CancelledError:
            return

    return asyncio.create_task(_heartbeat())


async def _complete_task(task_id: str, result: Dict[str, Any], recording: Dict[str, Any]) -> None:
    """Mark task as APPROVED and restore reconciliation task type."""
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

        existing_data["bookkeeper_result"] = result
        existing_data["recording_url"] = recording.get("url")
        existing_data["recording_duration"] = recording.get("duration")
        existing_data["bookkeeper_processed_at"] = datetime.utcnow().isoformat()
        existing_data["bookkeeper_success"] = True
        existing_data["bookkeeper_terminal_state"] = BookkeeperTerminalState.APPROVED_RECONCILIATION

        # Clear previous error/manual-review state on success
        for k in (
            "bookkeeper_manual_review_required", "bookkeeper_manual_review_reason",
            "bookkeeper_manual_review_details", "needs_context_reason",
            "bookkeeper_takeover_storage_state", "bookkeeper_takeover_storage_state_at",
            "bookkeeper_error", "bookkeeper_error_meta",
        ):
            existing_data.pop(k, None)

        completion_gate = str(result.get("completion_gate") or "api").strip().lower()
        existing_data["bookkeeper_completion_gate"] = completion_gate
        if result.get("completion_gate_reason"):
            existing_data["bookkeeper_completion_gate_reason"] = str(result.get("completion_gate_reason"))[:200]
        existing_data["auth_profile_state"] = "healthy"
        existing_data["reauth_handoff_required"] = False
        task.extracted_data = existing_data

        await db.commit()
        logger.info("Task %s marked APPROVED after bookkeeper completion (task_type=%s)", task_id, restored_task_type)


async def _fail_task(task_id: str, error: str) -> None:
    """Handle task failure — clear lease, infra errors don't consume attempts."""
    from sqlalchemy import select

    async with get_async_session() as db:
        result = await db.execute(select(Task).where(Task.id == UUID(task_id)))
        task = result.scalar_one_or_none()
        if not task:
            logger.warning(f"Task {task_id} not found when failing")
            return

        blocked_reason = _classify_blocked_reason(error)

        lowered_error = (error or "").lower()
        infra_error = any(
            s in lowered_error
            for s in (
                "infra_unavailable", "auth probe exceeded", "browserstartevent",
                "interrupted any processing of 1 child events",
                "cannot connect to browser service", "browser service unhealthy",
                "name or service not known", "connection refused",
                "temporary failure in name resolution", "dns", "network is unreachable",
            )
        )
        if infra_error:
            if isinstance(task.attempt_count, int) and task.attempt_count > 0:
                task.attempt_count -= 1
            task.status = TaskStatus.BOOKKEEPING.value
            blocked_reason = "infra_unavailable"
            logger.warning(
                "Task %s: infra error; retrying without consuming attempt (attempt_count=%s)",
                task_id, task.attempt_count,
            )
        elif blocked_reason in AUTH_WALL_BLOCK_REASONS:
            task.status = TaskStatus.NEEDS_CONTEXT.value
            logger.warning("Task %s marked NEEDS_CONTEXT due to blocked_reason=%s", task_id, blocked_reason)
        elif task.attempt_count >= task.max_attempts:
            task.status = TaskStatus.FAILED.value
            logger.warning(f"Task {task_id} marked as FAILED (max attempts exceeded)")
        else:
            task.status = TaskStatus.BOOKKEEPING.value
            logger.info(f"Task {task_id} returned to BOOKKEEPING for retry (attempt {task.attempt_count}/{task.max_attempts})")

        task.lease_id = None
        task.leased_by = None
        task.leased_at = None
        task.lease_expires_at = None

        existing_data = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
        existing_data["bookkeeper_error"] = error[:500]
        existing_data["bookkeeper_error_meta"] = {
            "blocked_reason": blocked_reason,
            "attempt_count": task.attempt_count,
            "retryable": task.status != TaskStatus.FAILED.value,
            "captured_at": datetime.utcnow().isoformat(),
        }
        if blocked_reason in AUTH_WALL_BLOCK_REASONS:
            existing_data["auth_profile_state"] = "blocked"
            existing_data["reauth_requested_at"] = _resolve_reauth_requested_at(existing_data)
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
            "bookkeeper_failure_summary task_id=%s blocked_reason=%s attempt_count=%s",
            task_id, blocked_reason, task.attempt_count,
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
    """Transition task to NEEDS_CONTEXT for human managed-auth takeover."""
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
        existing_data["auth_profile_state"] = "blocked"
        existing_data["reauth_requested_at"] = _resolve_reauth_requested_at(existing_data)
        existing_data["failed_at"] = datetime.utcnow().isoformat()
        task.extracted_data = existing_data
        await db.commit()

        logger.warning(
            "bookkeeper_handoff_required task_id=%s blocked_reason=%s status_transition=leased->needs_context",
            task_id, blocked_reason,
        )


# ═══════════════════════════════════════════════════════════════════════════
# Tracing infrastructure
# ═══════════════════════════════════════════════════════════════════════════

async def _emit_trace(task_id: str, event_type: str, payload: Optional[Dict[str, Any]] = None) -> None:
    global _bk_trace_worker_started
    if not _bk_trace_worker_started:
        _bk_trace_worker_started = True
        asyncio.create_task(_bk_trace_flush_worker())
    fork_id = _bk_fork_ids.get(task_id)
    try:
        _bk_trace_queue.put_nowait((task_id, fork_id, event_type, payload))
    except asyncio.QueueFull:
        logger.warning(f"Bookkeeper trace queue full, dropping {event_type} for task {task_id}")


async def _bk_trace_flush_worker() -> None:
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
                    if fork_id is None:
                        fork = await ds.get_latest_fork(db, session_id=session_id)
                        if not fork or fork.created_by != "bookkeeper-worker":
                            fork = await ds.create_fork(
                                db, session_id=session_id,
                                created_by="bookkeeper-worker",
                                reason="bookkeeper_orchestration",
                            )
                        fork_id = fork.id
                    await ds.append_event(
                        db, session_id=session_id, fork_id=fork_id,
                        event_type=event_type, actor_type="worker",
                        actor_id="bookkeeper-worker",
                        idempotency_key=f"bookkeeper:{task_id}:{event_type}:{datetime.utcnow().isoformat()}",
                        payload=payload or {},
                    )
                await db.commit()
        except Exception as e:
            logger.warning(f"Failed to flush {len(batch)} bookkeeper trace events: {e}")


async def _emit_bookkeeper_step_traces(
    task_id: str,
    history: List[Dict[str, Any]],
    evidence: Dict[str, Any],
) -> None:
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

    counter_decreased = bool(before_i is not None and after_i is not None and before_i > after_i)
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
        "clicked_ok": bool(clicked_ok_by_evidence or clicked_ok_by_text),
        "verify_reconciled_list": bool(
            evidence.get("verified_in_reconciled_list")
            or evidence.get("inline_reconcile_confirmed")
        ),
    }

    for step_name, completed in steps.items():
        if completed:
            await _emit_trace(task_id, ds.DurableSessionEventTypes.STEP_COMPLETED, {
                "step_name": step_name, "skipped": False,
            })
        else:
            await _emit_trace(task_id, ds.DurableSessionEventTypes.STEP_SKIPPED, {
                "step_name": step_name, "reason": "not_observed_in_history",
            })


async def _store_execution_timeline(task_id: str, history: List[Dict[str, Any]]) -> None:
    try:
        async with get_async_session() as db:
            result = await db.execute(select(Task).where(Task.id == UUID(task_id)))
            task = result.scalar_one_or_none()
            if not task:
                return

            if not task.extracted_data:
                task.extracted_data = {}

            if "browserExecution" not in task.extracted_data:
                task.extracted_data["browserExecution"] = {"attempts": []}

            attempt_entry = {
                "attempt": task.attempt_count,
                "timestamp": datetime.utcnow().isoformat(),
                "history": history,
            }
            task.extracted_data["browserExecution"]["attempts"].append(attempt_entry)

            from sqlalchemy.orm.attributes import flag_modified
            flag_modified(task, "extracted_data")
            await db.commit()
    except Exception as e:
        logger.error(f"Failed to store timeline for task {task_id}: {e}")


# ═══════════════════════════════════════════════════════════════════════════
# Local rescue infrastructure
# ═══════════════════════════════════════════════════════════════════════════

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
    if terminal_state != BookkeeperTerminalState.PUBLISHED_API_PENDING_BROWSER_RECONCILIATION:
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


def _bookkeeping_local_rescue_kind(
    task: Any,
    now: datetime,
    *,
    min_enqueue_seq: Optional[int] = None,
    grace_seconds: Optional[int] = None,
) -> Optional[str]:
    if _queued_bookkeeping_task_needs_local_rescue(task, now, min_enqueue_seq=min_enqueue_seq, grace_seconds=grace_seconds):
        return "api_publish"
    if _queued_browser_bookkeeping_task_needs_local_rescue(task, now, min_enqueue_seq=min_enqueue_seq, grace_seconds=grace_seconds):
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
        "Starting backend-local bookkeeping rescue for task %s kind=%s",
        task_id, rescue_kind,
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
            "Backend-local bookkeeping rescue completed for task %s kind=%s outcome=%s",
            task_id, rescue_kind, (result or {}).get("outcome"),
        )
    except Exception as exc:
        logger.warning("Backend-local bookkeeping rescue failed for task %s kind=%s: %s", task_id, rescue_kind, exc)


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


# ═══════════════════════════════════════════════════════════════════════════
# Watchdog & backfill
# ═══════════════════════════════════════════════════════════════════════════

async def _reset_stale_leases() -> int:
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
                lease_id=None, leased_by=None, leased_at=None, lease_expires_at=None,
            )
        )
        await db.commit()
        return result.rowcount


async def start_bookkeeper_lease_watchdog() -> None:
    interval_s = int(getattr(settings, "BOOKKEEPER_LEASE_WATCHDOG_INTERVAL_SECONDS", 30) or 30)
    logger.info("Starting bookkeeper lease watchdog (interval=%ss)", interval_s)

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
    try:
        from app.services import durable_sessions as _ds
        from sqlalchemy import select
        from uuid import UUID

        async with get_async_session() as db:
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
            attempts_exhausted = int(getattr(task, "attempt_count", 0) or 0) >= int(getattr(task, "max_attempts", 0) or 0)
            if attempts_exhausted:
                task.status = TaskStatus.FAILED.value
                extracted = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
                extracted.setdefault("bookkeeper_error", "max_attempts_exhausted: bookkeeping watchdog terminalized task")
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
                    pass

            last_attempt_at = getattr(task, "last_attempt_at", None)
            recently_attempted = bool(last_attempt_at and cooldown_seconds > 0 and (now - last_attempt_at).total_seconds() < cooldown_seconds)
            recently_enqueued = bool(last_enqueued_at and cooldown_seconds > 0 and (now - last_enqueued_at).total_seconds() < cooldown_seconds)
            if recently_attempted or recently_enqueued:
                continue

            rescue_kind = _bookkeeping_local_rescue_kind(task, now)
            if rescue_kind:
                local_rescue_tasks.append((str(task.id), str(task.business_profile_id) if task.business_profile_id else None, rescue_kind))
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

            pending_events.append((str(task.id), str(task.business_profile_id) if task.business_profile_id else None, seq))
            promoted_count += 1

        await db.commit()

    for task_id, business_profile_id, seq in pending_events:
        try:
            await emit_bookkeeping_event(task_id=task_id, business_profile_id=business_profile_id, enqueue_seq=seq)
        except Exception as exc:
            logger.warning("Bookkeeper watchdog promote: failed to enqueue task %s: %s", task_id, exc)

    for task_id, business_profile_id, rescue_kind in local_rescue_tasks:
        scheduled = _schedule_local_bookkeeping_rescue(task_id, business_profile_id, rescue_kind)
        if scheduled:
            logger.warning("Bookkeeper watchdog: started local rescue for task %s kind=%s", task_id, rescue_kind)

    if promoted_count or exhausted_count or local_rescue_count:
        logger.info("Bookkeeper watchdog promote summary promoted=%s exhausted=%s local_rescues=%s", promoted_count, exhausted_count, local_rescue_count)
    return promoted_count + exhausted_count + local_rescue_count


async def _bookkeeper_watchdog_tick_once() -> int:
    from sqlalchemy import select

    stall_seconds = int(getattr(settings, "BOOKKEEPER_STALL_SECONDS", 900) or 900)
    now = datetime.utcnow()
    reset_count = 0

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
                enqueue_seq = int(extracted.get("bookkeeping_enqueue_seq") or 0) + 1
                extracted["bookkeeping_enqueue_seq"] = enqueue_seq
                extracted["bookkeeper_last_enqueued_at"] = now.isoformat()

                if expired:
                    await _emit_trace(str(task.id), "LEASE_EXPIRED_RESET", {"enqueue_seq": enqueue_seq})
                else:
                    stall_count = int(extracted.get("bookkeeper_stall_count") or 0) + 1
                    extracted["bookkeeper_stall_count"] = stall_count
                    await _emit_trace(str(task.id), "LEASE_STALLED_RESET", {"stall_count": stall_count})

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


# ═══════════════════════════════════════════════════════════════════════════
# Public API
# ═══════════════════════════════════════════════════════════════════════════

async def emit_bookkeeping_event(
    task_id: str,
    business_profile_id: Optional[str],
    *,
    enqueue_seq: Optional[int] = None,
    db=None,
) -> None:
    """Send bookkeeping event to Choreo. Idempotency is per-enqueue attempt."""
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


async def _backfill_pending_tasks() -> None:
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

                if int(getattr(task, "attempt_count", 0) or 0) >= int(getattr(task, "max_attempts", 0) or 0):
                    task.status = TaskStatus.FAILED.value
                    extracted = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
                    extracted.setdefault("bookkeeper_error", "max_attempts_exhausted: startup backfill terminalized task")
                    task.extracted_data = extracted
                    continue

                rescue_kind = _bookkeeping_local_rescue_kind(task, now)
                if rescue_kind:
                    local_rescue_tasks.append((str(task.id), str(task.business_profile_id) if task.business_profile_id else None, rescue_kind))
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

                pending_events.append((str(task.id), str(task.business_profile_id) if task.business_profile_id else None, seq))

            await db.commit()

        for task_id, business_profile_id, seq in pending_events:
            await emit_bookkeeping_event(task_id=task_id, business_profile_id=business_profile_id, enqueue_seq=seq)
            logger.info("Backfilled bookkeeping event for task %s (enqueue_seq=%s)", task_id, seq)

        for task_id, business_profile_id, rescue_kind in local_rescue_tasks:
            scheduled = _schedule_local_bookkeeping_rescue(task_id, business_profile_id, rescue_kind)
            if scheduled:
                logger.warning("Startup backfill: local rescue for task %s kind=%s", task_id, rescue_kind)

    except Exception as e:
        logger.warning(f"Error backfilling bookkeeping tasks: {e}")


async def _bookkeeper_cleanup_tick_once() -> CleanupStats:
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
                    lease_id=None, leased_by=None, leased_at=None, lease_expires_at=None,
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


# ═══════════════════════════════════════════════════════════════════════════
# Worker entrypoint
# ═══════════════════════════════════════════════════════════════════════════

async def start_bookkeeper_worker():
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

            await choreo._register_functions()
            logger.info("Bookkeeper Choreo functions registered")

            await _backfill_pending_tasks()

            heartbeat_task = asyncio.create_task(_heartbeat_loop())
            cleanup_task = asyncio.create_task(_cleanup_loop())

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
