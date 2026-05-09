"""
Unified Browser Service API

Used by:
- growth-browser-service
- bookkeeper-browser-service
- agent-browser-service

Shared runtime is centralized in runtime.py to keep model/browser behavior
consistent across worker contexts.
"""
import asyncio
import json
import logging
import re
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi import Query
from pydantic import BaseModel

from runtime import (
    BOOKKEEPER_AGENT_1,
    BOOKKEEPER_AGENT_2,
    WorkerRuntime,
    WorkerRuntimeConfig,
    _is_bookkeeper_agent,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


app = FastAPI(title="Browser Service", version="2.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

config = WorkerRuntimeConfig()
runtime = WorkerRuntime(config)

# Keep legacy recording path behavior.
RECORDINGS_DIR = Path("/tmp/recordings")
RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)


class ExecuteRequest(BaseModel):
    task_description: str
    task_id: str | None = None
    storage_state: dict | None = None
    extension_context: dict | None = None
    user_provided_input: dict | None = None
    record_session: bool = True
    include_branding: bool = False
    platform: str | None = None
    model: str | None = None
    agent_name: str | None = None


class ExecuteResponse(BaseModel):
    success: bool
    output: Any | None = None
    history: list = []
    evidence: dict | None = None
    task_id: str | None = None
    message: str | None = None


class ExtractRequest(BaseModel):
    """Request payload for the deterministic /extract endpoint.

    Mirrors the contract of `extract_page_browser_use.py` from the upstream
    `research-company` skill so callers can swap freely between the standalone
    CLI script and this in-cluster endpoint."""
    url: str
    max_chars: int = 3000
    timeout_seconds: float = 30.0


class ExtractResponse(BaseModel):
    url: str
    fetch_ok: bool
    title: str
    meta_description: str
    og_title: str
    og_description: str
    headings: list[str]
    body_chars: int
    body: str


class ProbeAuthRequest(BaseModel):
    provider: str = "xero"
    task_id: str | None = None
    storage_state: dict | None = None


class ProbeAuthResponse(BaseModel):
    provider: str
    authenticated: bool
    final_url: str | None = None
    blocked_reason: str | None = None
    message: str | None = None


class VerifyReconciliationRequest(BaseModel):
    vendor: str
    amount: str
    currency: str = "GBP"
    task_id: str | None = None
    storage_state: dict | None = None
    task_description: str | None = None  # Pre-rendered prompt from bookkeeper_prompts
    model: str | None = None


class VerifyReconciliationResponse(BaseModel):
    verified: bool
    found_transaction: dict | None = None
    error: str | None = None


def _normalize_history(result: Any) -> list[dict[str, Any]]:
    history: list[dict[str, Any]] = []
    steps = getattr(result, "history", None)
    if not steps:
        return history

    def _extract_url(text: str) -> str | None:
        """Extract the first URL-like token from text without regex (robust across junk)."""
        if not text:
            return None
        for token in text.split():
            if token.startswith("http://") or token.startswith("https://"):
                # Strip trailing punctuation/brackets commonly included in logs.
                return token.rstrip(".,;:)]}\"'>")
        return None

    for idx, step in enumerate(steps):
        desc = str(step) if step else f"Step {idx + 1}"
        history.append(
            {
                "type": "action",
                "description": desc,
                "step_number": idx + 1,
                "url": _extract_url(desc),
            }
        )
    return history


def _history_contains_login_xero(history: list[dict[str, Any]]) -> bool:
    for step in history:
        desc = str(step.get("description") or "").lower()
        url = str(step.get("url") or "").lower()
        text = f"{desc} {url}"

        if "login.xero.com" not in text:
            continue

        # Xero can hit login.xero.com for silent refresh / OIDC callbacks even while authenticated.
        # Only treat explicit "user/login" navigations as policy violations.
        candidate_url = url or text
        if _is_xero_auth_success_callback(candidate_url):
            continue

        is_login_page = "/identity/user/login" in candidate_url or "identity/user/login" in text
        if not is_login_page:
            continue

        # Only treat explicit navigation attempts as policy violations.
        if url or ("navigate" in desc or "goto" in desc or "nav" in desc):
            return True
    return False


def _is_xero_auth_success_callback(final_url: str | None) -> bool:
    """Treat explicit OIDC callback URLs as authenticated progress indicators."""
    if not final_url:
        return False

    lower = final_url.lower()
    if "login.xero.com" not in lower and "go.xero.com" not in lower and "app.xero.com" not in lower:
        return False

    parsed = urlparse(final_url)
    query = parse_qs((parsed.query or "").lower())
    callback_path = (parsed.path or "").lower()

    has_callback_path = (
        "/identity/connect/authorize/callback" in lower
        or "/signin-oidc" in lower
        or callback_path.endswith("/callback")
    )
    if not has_callback_path:
        return False

    has_auth_code = bool(query.get("code")) or bool(query.get("id_token")) or bool(query.get("access_token"))
    if has_auth_code:
        return True

    # Some providers only provide state+nonce before final token exchange.
    if "state" in query and "nonce" in query and "client_id" in query:
        return True

    return False


def _is_xero_authenticated(final_url: str | None) -> bool:
    if not final_url:
        return False
    url = final_url.lower()
    if "login.xero.com" in url:
        return False
    if "/identity/user/login" in url:
        return False
    if _is_xero_auth_success_callback(final_url):
        return True
    # go.xero.com (and app.xero.com) are acceptable authenticated landing pages.
    if "go.xero.com" in url or "app.xero.com" in url:
        return True
    return False


def _coerce_json(value: Any) -> Any:
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return value
        try:
            return json.loads(text)
        except Exception:
            return value
    return value


async def _detect_waf_from_page(page: Any) -> bool:
    try:
        content = await page.content()
    except Exception:
        return False
    lowered = (content or "").lower()
    return (
        "access denied" in lowered
        or "akamai" in lowered
        or "edgesuite" in lowered
        or "captcha" in lowered
        or "bot detection" in lowered
        or "challenge" in lowered
    )


def _infer_success_from_output(output: Any) -> bool:
    """Infer success for shared browser-service responses.

    browser-use's "done" can mean completion even when the task failed. For our
    worker callers, success implies a non-empty final output.
    """
    if output is None:
        return False
    if isinstance(output, str) and not output.strip():
        return False

    coerced = _coerce_json(output)
    if isinstance(coerced, dict):
        if coerced.get("success") is False:
            return False
        if coerced.get("reauth_required") or coerced.get("blocked_reason"):
            return False
        return True

    return True


def _looks_like_bookkeeper_contract(task_description: str) -> bool:
    lowered = (task_description or "").lower()
    return (
        "xero" in lowered
        and "reconcil" in lowered
        and '"reconciled"' in lowered
        and "return json" in lowered
    )


def _infer_bookkeeper_reconciled_from_history(history: list[dict[str, Any]]) -> bool:
    text = " ".join(str(step.get("description", "") or "") for step in (history or []))
    lowered = text.lower()
    if "clicked ok" in lowered and ("reconciled" in lowered or "reconcile" in lowered):
        return True
    if "reconcile count" in lowered and "decreas" in lowered:
        return True
    if "successfully reconciled" in lowered:
        return True
    return False


async def _infer_bookkeeper_reconciled_from_page(page: Any) -> bool:
    try:
        content = await page.content()
    except Exception:
        return False
    lowered = (content or "").lower()
    return (
        "statement line reconciled" in lowered
        or "reconciled transactions" in lowered
        or "view all reconciled" in lowered
    )


def _extract_reconcile_counts_from_history(history: list[dict[str, Any]]) -> tuple[int | None, int | None]:
    """Best-effort extraction of reconcile count before/after from agent trajectory text."""
    if not history:
        return None, None

    text = " ".join(str(step.get("description", "") or "") for step in history)
    lowered = text.lower()

    # Pattern 1: "reconcile count decreased from 14 to 13"
    m = re.search(r"reconcile\s+count\s+decreas\w*\s+from\s+(\d+)\s+to\s+(\d+)", lowered)
    if m:
        try:
            return int(m.group(1)), int(m.group(2))
        except Exception:
            pass

    # Pattern 2: "Reconcile (14)" and later "Reconcile (13)"
    counts: list[int] = []
    for m2 in re.finditer(r"reconcile\s*\((\d+)\)", lowered):
        try:
            counts.append(int(m2.group(1)))
        except Exception:
            continue
    if len(counts) >= 1:
        return counts[0], counts[-1]

    return None, None


def _format_amount_token(value: Any) -> str | None:
    if value is None:
        return None
    try:
        amt = float(value)
        return f"{amt:.2f}"
    except Exception:
        s = str(value).strip()
        return s or None


def _extract_reconcile_count_from_page_content(lowered_content: str) -> int | None:
    match = re.search(r"reconcile\s*\((\d+)\)", lowered_content or "")
    if not match:
        return None
    try:
        return int(match.group(1))
    except Exception:
        return None


async def _get_active_page(browser: Any | None, fallback_page: Any | None = None) -> Any | None:
    if browser is not None:
        try:
            if hasattr(browser, "get_current_page"):
                current = await browser.get_current_page()
                if current is not None:
                    return current
        except Exception:
            pass

        session = getattr(browser, "session", None)
        if session is not None:
            try:
                if hasattr(session, "get_current_page"):
                    current = await session.get_current_page()
                    if current is not None:
                        return current
            except Exception:
                pass

    return fallback_page


def _derive_search_token(description: str | None) -> str | None:
    text = str(description or "").strip().lower()
    if not text:
        return None

    generic = {
        "subscription",
        "invoice",
        "payment",
        "purchase",
        "card",
        "charge",
        "san",
        "francisco",
        "usa",
        "max",
        "plan",
    }
    parts = [part for part in re.split(r"[^a-z0-9.]+", text) if part]
    for part in parts:
        if part in generic or part.isdigit():
            continue
        if part.endswith("ai") and part != "ai":
            return part[:-2]
        return part
    return parts[0] if parts else None


def _page_contains_expected_statement(page_content_lower: str, description: str | None) -> bool:
    description_text = str(description or "").strip().lower()
    if not description_text:
        return False
    if description_text in page_content_lower:
        return True
    token = _derive_search_token(description_text)
    return bool(token and token in page_content_lower)


def _text_indicates_paid_match_terminal_click(text: str | None) -> bool:
    lowered = str(text or "").strip().lower()
    if not lowered:
        return False
    if not ("click" in lowered or "clicked" in lowered or "click_element" in lowered):
        return False
    # Match the blue "OK" button — the primary paid-match completion action.
    if (
        re.search(r'\bok\b', lowered) is not None
        or 'role=button "ok"' in lowered
        or "role=button 'ok'" in lowered
    ):
        return True
    # Match "reconcile" only when it refers to the actual reconciliation action,
    # NOT a navigation button like "Reconcile 14 items" or the "Reconcile (14)"
    # tab header on the BankRec page.
    if re.search(r'\breconcile\b', lowered) is not None:
        # Exclude navigation buttons: "Reconcile 14 items/transactions"
        if re.search(r'\breconcile\s+\d+\s*(item|transaction|entr)', lowered):
            return False
        # Exclude BankRec tab header: "Reconcile (14)" or "Reconcile\xa0(\n14\n)"
        if re.search(r'reconcile\s*\(?\s*\d+\s*\)?', lowered):
            return False
        return True
    return False


def _extract_paid_match_step_signal(agent_instance: Any) -> dict[str, Any]:
    history_obj = getattr(agent_instance, "history", None)
    if history_obj is None:
        return {"clicked_ok_confirmed": False}

    # Safety: require at least 5 completed steps before the signal can fire.
    # The agent physically cannot navigate to dashboard, click into BankRec,
    # search, identify the match, and click OK in fewer steps.
    step_count = 0
    try:
        steps = getattr(history_obj, "history", None) or []
        step_count = len(steps)
    except Exception:
        step_count = 0
    if step_count < 5:
        return {"clicked_ok_confirmed": False}

    # Extract only action RESULT text, not model thinking/planning/next_goal.
    # The raw step str() includes AgentOutput(thinking=..., plan_update=[...]) which
    # can contain future-tense plan text like "Click OK on green matched payment row"
    # that falsely triggers the terminal-click detector.
    result_texts: list[str] = []
    try:
        steps = getattr(history_obj, "history", None) or []
        if steps:
            latest_step = steps[-1]
            # browser-use ActionResult objects live in step.result
            results = getattr(latest_step, "result", None) or []
            if not isinstance(results, (list, tuple)):
                results = [results]
            for r in results:
                for attr in ("extracted_content", "long_term_memory"):
                    val = getattr(r, attr, None)
                    if val and isinstance(val, str):
                        result_texts.append(val.lower())
    except Exception:
        pass

    # Also check action_history for the latest action description (post-execution).
    try:
        action_history_fn = getattr(history_obj, "action_history", None)
        if callable(action_history_fn):
            action_steps = action_history_fn() or []
            if action_steps:
                latest = action_steps[-1]
                # Only include action result fields, not the full model output.
                if isinstance(latest, dict):
                    for key in ("extracted_content", "long_term_memory", "description"):
                        val = latest.get(key)
                        if val and isinstance(val, str):
                            result_texts.append(val.lower())
                elif hasattr(latest, "extracted_content"):
                    val = getattr(latest, "extracted_content", None)
                    if val and isinstance(val, str):
                        result_texts.append(val.lower())
    except Exception:
        pass

    combined = " ".join(result_texts).strip()
    return {
        "clicked_ok_confirmed": _text_indicates_paid_match_terminal_click(combined),
    }


async def _inspect_paid_match_stop_state(
    *,
    page: Any | None,
    extension_context: dict | None,
    baseline_count: int | None,
    step_signal: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if page is None:
        return {
            "inline_success": False,
            "reconcile_count": None,
            "statement_visible": None,
            "final_url": None,
            "count_decreased": False,
            "clicked_ok_confirmed": bool((step_signal or {}).get("clicked_ok_confirmed")),
        }

    final_url = None
    try:
        final_url = str(getattr(page, "url", None) or "") or None
    except Exception:
        final_url = None

    try:
        content = (await page.content()) or ""
    except Exception:
        content = ""
    lowered = content.lower()

    reconcile_count = _extract_reconcile_count_from_page_content(lowered)
    expected_description = None
    if isinstance(extension_context, dict):
        expected_description = extension_context.get("expected_description")
    statement_visible = _page_contains_expected_statement(lowered, expected_description)
    count_decreased = bool(
        baseline_count is not None and reconcile_count is not None and reconcile_count < baseline_count
    )
    clicked_ok_confirmed = bool((step_signal or {}).get("clicked_ok_confirmed"))

    # "Statement disappeared" heuristic: only valid when the agent is actually on
    # the BankRec page. If the agent is on the dashboard or elsewhere, the target
    # statement line is naturally absent and this would be a false positive.
    on_bankrec_page = bool(final_url and "bankrec" in final_url.lower())
    statement_disappeared = bool(
        on_bankrec_page and baseline_count is not None and statement_visible is False
    )
    inline_success = bool(
        clicked_ok_confirmed
        or count_decreased
        or statement_disappeared
    )

    return {
        "inline_success": inline_success,
        "reconcile_count": reconcile_count,
        "statement_visible": statement_visible,
        "count_decreased": count_decreased,
        "final_url": final_url,
        "clicked_ok_confirmed": clicked_ok_confirmed,
    }


async def _build_bookkeeper_evidence(
    *,
    history: list[dict[str, Any]],
    page: Any | None,
    output: Any,
    extension_context: dict | None,
    policy_login_blocked: dict[str, Any],
) -> dict:
    evidence: dict[str, Any] = {}
    page_content = ""
    page_content_lower = ""

    final_url = None
    try:
        if page is not None:
            final_url = str(getattr(page, "url", None) or "") or None
    except Exception:
        final_url = None
    evidence["final_url"] = final_url

    if page is not None:
        try:
            page_content = (await page.content()) or ""
            page_content_lower = page_content.lower()
        except Exception:
            page_content = ""
            page_content_lower = ""

    before, after = _extract_reconcile_counts_from_history(history or [])
    if after is None and page_content_lower:
        after = _extract_reconcile_count_from_page_content(page_content_lower)
    evidence["reconcile_count_before"] = before
    evidence["reconcile_count_after"] = after
    evidence["statement_line_disappeared"] = bool(
        before is not None and after is not None and after < before
    )

    reconciled_list_url = None
    if isinstance(final_url, str) and "reconciled-transactions" in final_url:
        reconciled_list_url = final_url
    evidence["reconciled_list_url"] = reconciled_list_url

    # Expected values can be provided by caller (backend) or inferred from output.
    expected_vendor = None
    expected_amount = None
    expected_reference = None
    if isinstance(extension_context, dict):
        expected_vendor = extension_context.get("expected_vendor")
        expected_amount = extension_context.get("expected_amount")
        expected_reference = extension_context.get("expected_reference")
    if expected_vendor is None and isinstance(output, dict):
        expected_vendor = output.get("vendor_entered") or output.get("contact_name")
    if expected_amount is None and isinstance(output, dict):
        expected_amount = output.get("amount_reconciled") or output.get("amount")
    if expected_reference is None and isinstance(output, dict):
        expected_reference = output.get("reference") or output.get("invoice_number")

    vendor_token = str(expected_vendor).strip() if expected_vendor else None
    amount_token = _format_amount_token(expected_amount)
    reference_token = str(expected_reference).strip() if expected_reference else None

    verified_in_reconciled_list = False
    if page_content_lower and reconciled_list_url and (vendor_token or amount_token):
        try:
            vendor_ok = True
            amount_ok = True
            if vendor_token:
                vendor_ok = vendor_token.lower() in page_content_lower
            if amount_token:
                amount_ok = amount_token.lower() in page_content_lower
            verified_in_reconciled_list = bool(vendor_ok and amount_ok)
        except Exception:
            verified_in_reconciled_list = False

    history_text = " ".join(str(step.get("description", "") or "") for step in (history or [])).lower()
    evidence["clicked_ok_confirmed"] = _text_indicates_paid_match_terminal_click(history_text)
    if isinstance(extension_context, dict):
        evidence["published_paid_match_ready"] = bool(extension_context.get("published_paid_match_ready"))
        evidence["reconciliation_mode"] = str(extension_context.get("reconciliation_mode") or "").strip().lower() or None

    evidence["verified_in_reconciled_list"] = verified_in_reconciled_list
    evidence["verified_amount"] = amount_token
    evidence["verified_vendor"] = vendor_token
    evidence["verified_reference"] = reference_token
    evidence["inline_reconcile_confirmed"] = bool(
        evidence["clicked_ok_confirmed"] and evidence["statement_line_disappeared"]
    )

    # Policy debug (never required for success).
    evidence["policy_login_xero_observed"] = bool(policy_login_blocked.get("hit"))
    urls = policy_login_blocked.get("urls") if isinstance(policy_login_blocked.get("urls"), list) else []
    evidence["policy_urls"] = urls[:5]

    return evidence


async def _synthesize_bookkeeper_missing_output(
    *,
    task_description: str,
    history: list[dict[str, Any]],
    page: Any | None,
) -> dict[str, Any] | None:
    """If the model returned empty output, try to synthesize the required JSON contract.

    This is a deterministic reliability guardrail for the bookkeeper worker: the UI action
    may have succeeded, but the model can still call `done` with empty text.
    """
    if not _looks_like_bookkeeper_contract(task_description):
        return None

    reconciled = _infer_bookkeeper_reconciled_from_history(history)
    if not reconciled and page is not None:
        reconciled = await _infer_bookkeeper_reconciled_from_page(page)
    if not reconciled:
        return None

    final_url = None
    try:
        if page is not None:
            final_url = str(getattr(page, "url", None) or "") or None
    except Exception:
        final_url = None

    return {
        "reconciled": True,
        "method": "inferred_success_missing_output",
        "vendor_entered": None,
        "account_code_entered": None,
        "amount_reconciled": None,
        "description_entered": None,
        "xero_transaction_url": final_url,
        "items_remaining": None,
        "notes": "Reconciliation inferred from trajectory/page, but model returned empty JSON output.",
    }


async def _classify_xero_probe_page(page: Any) -> tuple[bool, str | None, str | None]:
    """Return (authenticated, blocked_reason, final_url).

    This is intentionally deterministic + LLM-free:
    - Use final URL + minimal DOM/content heuristics
    - Detect WAF/challenge pages to fast-fail to takeover
    """
    def _coerce_url(value: Any) -> str | None:
        if value is None:
            return None
        if isinstance(value, str):
            return value
        try:
            return str(value)
        except Exception:
            return None

    async def _get_page_url(p: Any) -> str | None:
        """Best-effort URL extraction across Playwright + browser-use wrappers."""
        # Playwright Page: `page.url` is a string property.
        try:
            url_attr = getattr(p, "url", None)
            if isinstance(url_attr, str) and url_attr:
                return url_attr
            # Some wrappers expose a callable `url()`.
            if callable(url_attr):
                try:
                    return _coerce_url(url_attr())
                except Exception:
                    pass
        except Exception:
            pass

        # Nested wrappers sometimes expose the underlying Playwright page as `.page`.
        try:
            inner = getattr(p, "page", None)
            if inner is not None:
                inner_url = getattr(inner, "url", None)
                if isinstance(inner_url, str) and inner_url:
                    return inner_url
        except Exception:
            pass

        # Last resort: evaluate location.href if supported.
        try:
            if hasattr(p, "evaluate"):
                href = await p.evaluate("() => window.location.href")
                return _coerce_url(href)
        except Exception:
            pass

        return None

    final_url = await _get_page_url(page)

    # First: URL-based decision.
    if _is_xero_authenticated(final_url):
        # Guard against false positives where the URL hasn't redirected yet.
        # If a password field exists, treat as unauthenticated.
        try:
            pwd = await page.query_selector('input[type="password"], input[name*="pass" i], #password')
            if pwd is not None:
                return False, "login_wall", str(final_url) if final_url else None
        except Exception:
            pass
        return True, None, str(final_url) if final_url else None

    # If we're on login pages, it's unauthenticated.
    if final_url and ("login.xero.com" in final_url.lower() or "/identity/user/login" in final_url.lower()):
        return False, "login_wall", str(final_url)

    # Content-based WAF detection (fallback).
    try:
        content = await page.content()
        lowered = (content or "").lower()
        if (
            "access denied" in lowered
            or "akamai" in lowered
            or "edgesuite" in lowered
            or "captcha" in lowered
            or "bot detection" in lowered
            or "challenge" in lowered
        ):
            return False, "waf_block", str(final_url) if final_url else None
    except Exception:
        pass

    return False, None, str(final_url) if final_url else None


async def _probe_goto_xero(page: Any) -> None:
    """Navigate to Xero probe URL with compatibility fallback for page wrappers."""
    try:
        await page.goto("https://go.xero.com/", wait_until="domcontentloaded")
        return
    except TypeError as exc:
        # Some page wrappers in browser-use do not accept wait_until.
        if "wait_until" not in str(exc):
            raise
        logger.info("probe_auth: page.goto does not support wait_until, retrying without it")

    await page.goto("https://go.xero.com/")


@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "service": config.service_name,
        "version": "2.1.0",
        "model": config.llm_model,
        "headless": config.headless,
    }


@app.get("/probe-auth", response_model=ProbeAuthResponse)
async def probe_auth(
    provider: str = Query("xero"),
    task_id: str | None = Query(None),
):
    """Probe auth status for a provider using a previously-saved storage state.

    This endpoint is intentionally LLM-free. If you need to supply a storage_state
    directly, use POST /probe-auth instead.
    """
    if (provider or "").lower() != "xero":
        raise HTTPException(status_code=400, detail="Unsupported provider")
    if not task_id:
        raise HTTPException(status_code=400, detail="task_id is required for GET probe")

    storage_state_path = str(runtime.config.sessions_dir / f"{task_id}.json")
    if not Path(storage_state_path).exists():
        raise HTTPException(status_code=404, detail="storage_state not found for task_id")

    browser = None
    try:
        browser = await runtime.create_browser(storage_state_path=storage_state_path)
        page = await runtime.open_page_for_capture(browser)
        if page and hasattr(page, "goto"):
            await _probe_goto_xero(page)
            # Give redirects a chance to complete. Some Xero sessions redirect after initial paint.
            try:
                if hasattr(page, "wait_for_load_state"):
                    await page.wait_for_load_state("networkidle", timeout=10_000)
            except Exception:
                pass
            await asyncio.sleep(2.0)

            authenticated, blocked_reason, final_url = await _classify_xero_probe_page(page)
            return ProbeAuthResponse(
                provider="xero",
                authenticated=authenticated,
                blocked_reason=blocked_reason,
                final_url=final_url,
            )

        return ProbeAuthResponse(provider="xero", authenticated=False, blocked_reason=None, final_url=None)
    except Exception as e:
        logger.exception("probe_auth failed: %s", e)
        return ProbeAuthResponse(provider="xero", authenticated=False, blocked_reason=None, final_url=None, message=str(e))
    finally:
        if browser is not None:
            try:
                await runtime.close_browser_safe(browser)
            except Exception:
                pass


@app.post("/probe-auth", response_model=ProbeAuthResponse)
async def probe_auth_post(request: ProbeAuthRequest):
    """Probe auth status for a provider, accepting storage_state directly (LLM-free)."""
    provider = (request.provider or "").lower()
    if provider != "xero":
        raise HTTPException(status_code=400, detail="Unsupported provider")

    task_id = request.task_id or str(uuid.uuid4())
    browser = None
    storage_state_path = None
    try:
        storage_state_path = runtime.save_storage_state(task_id, request.storage_state)
        browser = await runtime.create_browser(storage_state_path=storage_state_path)
        page = await runtime.open_page_for_capture(browser)
        if page and hasattr(page, "goto"):
            await _probe_goto_xero(page)
            try:
                if hasattr(page, "wait_for_load_state"):
                    await page.wait_for_load_state("networkidle", timeout=10_000)
            except Exception:
                pass
            await asyncio.sleep(2.0)

            authenticated, blocked_reason, final_url = await _classify_xero_probe_page(page)
            return ProbeAuthResponse(
                provider="xero",
                authenticated=authenticated,
                blocked_reason=blocked_reason,
                final_url=final_url,
            )

        return ProbeAuthResponse(provider="xero", authenticated=False, blocked_reason=None, final_url=None)
    except Exception as e:
        logger.exception("probe_auth_post failed: %s", e)
        return ProbeAuthResponse(provider="xero", authenticated=False, blocked_reason=None, final_url=None, message=str(e))
    finally:
        if browser is not None:
            try:
                await runtime.close_browser_safe(browser)
            except Exception:
                pass
        if storage_state_path:
            runtime.cleanup_storage_state(task_id)


@app.post("/extract", response_model=ExtractResponse)
async def extract_page(request: ExtractRequest):
    """Deterministic page extraction. Renders the URL in Chromium and returns
    structured TITLE / META / OG / HEADINGS / BODY. NO LLM call, NO Agent loop —
    one round-trip. Use this for cheap, reliable homepage scraping. Use
    /execute when you actually need autonomous navigation.

    Mirrors the `extract_page_browser_use.py` contract from the upstream
    `research-company` skill: same field names, same JSON shape, same
    fallback behavior on failure (FETCH_OK false + empty fields)."""
    logger.info(
        "browser_extract service=%s url=%s timeout=%ss",
        config.service_name,
        request.url,
        request.timeout_seconds,
    )
    try:
        result = await runtime.extract_page(
            request.url,
            max_chars=request.max_chars,
            timeout_seconds=request.timeout_seconds,
        )
    except Exception as exc:
        logger.exception("extract_page endpoint failed for %s: %s", request.url, exc)
        return ExtractResponse(
            url=request.url,
            fetch_ok=False,
            title="",
            meta_description="",
            og_title="",
            og_description="",
            headings=[],
            body_chars=0,
            body="",
        )

    return ExtractResponse(
        url=result["url"],
        fetch_ok=result["fetch_ok"],
        title=result["title"],
        meta_description=result["meta_description"],
        og_title=result["og_title"],
        og_description=result["og_description"],
        headings=result["headings"],
        body_chars=result["body_chars"],
        body=result["body"],
    )


@app.post("/execute", response_model=ExecuteResponse)
async def execute_task(request: ExecuteRequest):
    task_id = request.task_id or str(uuid.uuid4())
    browser = None
    storage_state_path = None
    page = None
    # Track Xero login traffic that would indicate a genuine auth redirect.
    # IMPORTANT: Xero may load assets/iframes from login.xero.com even while authenticated.
    # We only want to treat *navigation/document* requests as an auth wall.
    policy_login_blocked = {"hit": False, "hit_navigation": False, "urls": []}
    paid_match_completion = {
        "enabled": False,
        "triggered": False,
        "baseline_count": None,
        "snapshot": None,
    }

    cookie_count = (
        len(request.storage_state.get("cookies", []))
        if isinstance(request.storage_state, dict)
        else 0
    )
    logger.info(
        "browser_execute service=%s task_id=%s model=%s storage_state_present=%s storage_state_cookie_count=%s",
        config.service_name,
        task_id,
        request.model or config.llm_model,
        bool(request.storage_state),
        cookie_count,
    )

    try:
        storage_state_path = runtime.save_storage_state(task_id, request.storage_state)
        browser = await runtime.create_browser(storage_state_path=storage_state_path)
        page = await runtime.open_page_for_capture(browser)

        agent_name = request.agent_name or "browser-agent"
        llm = runtime.build_llm(request.model, agent_name=agent_name)
        task_description = request.task_description
        policy_block_login_xero = bool((request.extension_context or {}).get("policy_block_login_xero"))
        paid_match_completion["enabled"] = bool(
            _is_bookkeeper_agent(agent_name)
            and isinstance(request.extension_context, dict)
            and bool(request.extension_context.get("published_paid_match_ready"))
            and str(request.extension_context.get("reconciliation_mode") or "").strip().lower() == "paid_match_ok"
        )

        # Deterministic runtime policy: block navigation/requests to Xero login if told to.
        # This avoids relying on the model to respect prompt-only constraints.
        if policy_block_login_xero and page is not None and hasattr(page, "route"):
            try:
                async def _route_guard(route, req):  # type: ignore[no-redef]
                    try:
                        url = str(getattr(req, "url", "") or "")
                        if "login.xero.com" in url.lower():
                            policy_login_blocked["hit"] = True
                            policy_login_blocked["urls"].append(url)
                            # Only abort TOP-LEVEL navigation requests.
                            # Xero often performs silent auth refresh in iframes under login.xero.com
                            # even while authenticated; aborting those causes false positives.
                            is_nav = False
                            try:
                                is_nav_fn = getattr(req, "is_navigation_request", None)
                                if callable(is_nav_fn):
                                    is_nav = bool(is_nav_fn())
                            except Exception:
                                is_nav = False

                            is_main_frame = False
                            try:
                                frame = getattr(req, "frame", None)
                                main_frame_fn = getattr(page, "main_frame", None)
                                if callable(main_frame_fn) and frame is not None:
                                    is_main_frame = frame == main_frame_fn()
                            except Exception:
                                is_main_frame = False

                            if is_nav and is_main_frame:
                                policy_login_blocked["hit_navigation"] = True
                                await route.abort()
                                return
                    except Exception:
                        # If anything goes wrong, fall back to allow the request.
                        pass
                    await route.continue_()

                # Broad match with explicit check in handler (safer across Playwright versions).
                await page.route("**/*", _route_guard)
            except Exception:
                logger.exception("Failed to install login.xero.com route guard (policy_block_login_xero)")

        if policy_block_login_xero:
            task_description = (
                "RUNTIME POLICY: Navigate directly to https://go.xero.com/ (or deep links under go.xero.com) using stored cookies. "
                "Do not navigate to login.xero.com or attempt any credential entry. "
                "If login is required, finish immediately with reauth_required=true.\n\n"
                + task_description
            )

        agent = runtime.build_agent(
            task=task_description,
            llm=llm,
            browser=browser,
            agent_name=agent_name,
        )
        max_steps = config.get_agent_max_steps(agent_name)
        logger.info(
            "agent_run_profile service=%s agent=%s max_steps=%s max_actions_per_step=%s",
            config.service_name,
            agent_name,
            max_steps,
            config.get_agent_max_actions_per_step(agent_name),
        )
        async def _on_step_end(agent_instance: Any) -> None:
            if not paid_match_completion["enabled"] or paid_match_completion["triggered"]:
                return
            step_signal = _extract_paid_match_step_signal(agent_instance)
            current_page = await _get_active_page(browser, page)
            snapshot = await _inspect_paid_match_stop_state(
                page=current_page,
                extension_context=request.extension_context if isinstance(request.extension_context, dict) else None,
                baseline_count=paid_match_completion["baseline_count"],
                step_signal=step_signal,
            )
            if paid_match_completion["baseline_count"] is None and snapshot.get("reconcile_count") is not None:
                paid_match_completion["baseline_count"] = snapshot.get("reconcile_count")
            if snapshot.get("inline_success"):
                paid_match_completion["triggered"] = True
                paid_match_completion["snapshot"] = snapshot
                agent_instance.stop()

        result = await agent.run(max_steps=max_steps, on_step_end=_on_step_end)
        history = _normalize_history(result)

        # Enforce policy even if history doesn't contain URLs (route guard is preferred).
        if policy_block_login_xero and policy_login_blocked["hit_navigation"]:
            return ExecuteResponse(
                success=False,
                output={
                    "reauth_required": True,
                    "blocked_reason": "policy_login_blocked",
                    "policy_urls": policy_login_blocked["urls"][:5],
                },
                history=history,
                task_id=task_id,
                message="policy_login_blocked",
            )

        output = result.final_result() if hasattr(result, "final_result") else str(result)
        current_page = await _get_active_page(browser, page)

        if paid_match_completion["triggered"]:
            snapshot = paid_match_completion.get("snapshot") or {}
            output = {
                "reconciled": True,
                "method": "match",
                "verification_method": (
                    "ok_clicked"
                    if snapshot.get("clicked_ok_confirmed")
                    else "line_disappeared"
                    if snapshot.get("count_decreased")
                    else "ui_reconciled_badge"
                ),
                "xero_transaction_url": snapshot.get("final_url"),
                "final_url": snapshot.get("final_url"),
                "notes": "Paid-match run stopped immediately after the first inline reconciliation confirmation.",
            }

        # Bookkeeper reliability guardrail: synthesize missing JSON output.
        if _is_bookkeeper_agent(agent_name) and isinstance(output, str) and not output.strip():
            synthesized = await _synthesize_bookkeeper_missing_output(
                task_description=task_description,
                history=history,
                page=current_page,
            )
            if synthesized is not None:
                output = synthesized
            else:
                output = {
                    "blocked_reason": "missing_output",
                    "error": "Model returned empty output; required JSON contract missing.",
                }

        # Prefer explicit result.success when present; otherwise infer from output shape.
        success_attr = getattr(result, "success", None)
        success = bool(success_attr) if isinstance(success_attr, bool) else _infer_success_from_output(output)
        if paid_match_completion["triggered"]:
            success = True

        # If the run doesn't produce usable output but the current page is clearly a WAF/challenge,
        # surface it as an auth-block so callers trigger takeover rather than treating it as a
        # generic model/schema failure.
        if not success and current_page is not None and await _detect_waf_from_page(current_page):
            output = {"reauth_required": True, "blocked_reason": "waf_block"}

        # If we saw *non-navigation* login.xero.com requests, attach them for debugging, but do not
        # override the agent result or force takeover.
        coerced = _coerce_json(output)
        # Attach final URL for temporal awareness/resume determinism (additive).
        if isinstance(coerced, dict) and current_page is not None:
            try:
                coerced.setdefault("final_url", str(getattr(current_page, "url", None) or "") or None)
            except Exception:
                pass
        if (
            policy_block_login_xero
            and policy_login_blocked["hit"]
            and not policy_login_blocked["hit_navigation"]
            and isinstance(coerced, dict)
        ):
            coerced.setdefault("policy_urls", policy_login_blocked["urls"][:3])

        # If the model navigated to the Xero login page, treat it as auth-blocked.
        #
        # Important: we only terminalize if we (a) have no clear success signal or (b) the final URL
        # is also the login page. Xero may transiently touch login.xero.com for silent refresh even
        # during an authenticated run, and we do not want to throw away a successful reconciliation.
        if policy_block_login_xero and _history_contains_login_xero(history):
            final_url_hint = ""
            if isinstance(coerced, dict):
                final_url_hint = str(
                    coerced.get("final_url")
                    or coerced.get("xero_transaction_url")
                    or coerced.get("finalUrl")
                    or ""
                )
            final_url_lower = final_url_hint.lower()

            landed_on_login = (
                "login.xero.com" in final_url_lower
                and ("/identity/user/login" in final_url_lower or "identity/user/login" in final_url_lower)
            )

            # If we succeeded and didn't land on login, keep success and attach debug metadata.
            if success and not landed_on_login and isinstance(coerced, dict):
                coerced.setdefault("policy_urls", policy_login_blocked["urls"][:3])
                coerced.setdefault("policy_login_xero_observed", True)
            else:
                return ExecuteResponse(
                    success=False,
                    output={
                        "reauth_required": True,
                        "blocked_reason": "policy_login_blocked",
                        "final_url": final_url_hint or None,
                    },
                    history=history,
                    task_id=task_id,
                    message="policy_login_blocked",
                )

        evidence = None
        if _is_bookkeeper_agent(agent_name):
            try:
                evidence = await _build_bookkeeper_evidence(
                    history=history,
                    page=current_page,
                    output=coerced,
                    extension_context=request.extension_context if isinstance(request.extension_context, dict) else None,
                    policy_login_blocked=policy_login_blocked,
                )
            except Exception:
                evidence = None

        return ExecuteResponse(
            success=success,
            output=coerced,
            history=history,
            evidence=evidence,
            task_id=task_id,
        )
    except Exception as e:
        # Agent tool/action parsing can sometimes throw validation errors. When that happens,
        # try to deterministically classify WAF/login walls so the caller can trigger takeover
        # instead of burning retries on non-actionable failures.
        err_text = str(e)
        logger.exception("Task %s failed: %s", task_id, err_text)

        try:
            if page is not None and await _detect_waf_from_page(page):
                return ExecuteResponse(
                    success=False,
                    output={"reauth_required": True, "blocked_reason": "waf_block"},
                    history=[],
                    task_id=task_id,
                    message="waf_block",
                )
        except Exception:
            # If classification fails, fall through to generic error.
            pass

        lowered = err_text.lower()
        if "actionmodelunion" in lowered or "validation errors" in lowered:
            return ExecuteResponse(
                success=False,
                output={"blocked_reason": "model_action_schema_error"},
                history=[],
                task_id=task_id,
                message="model_action_schema_error",
            )

        return ExecuteResponse(success=False, message=err_text, task_id=task_id)
    finally:
        if browser is not None:
            try:
                await runtime.close_browser_safe(browser)
            except Exception:
                pass
        if storage_state_path:
            runtime.cleanup_storage_state(task_id)


@app.post("/verify-reconciliation", response_model=VerifyReconciliationResponse)
async def verify_reconciliation(request: VerifyReconciliationRequest):
    """
    Agent 2 — read-only browser verification endpoint.

    Launches a fresh browser session using the provided storage_state (auth cookies),
    navigates to Xero's reconciled transactions list, and checks whether the specified
    transaction (vendor + amount) appears there.

    No data modifications are made. Returns {verified, found_transaction}.
    """
    task_id = request.task_id or str(uuid.uuid4())

    task_description = request.task_description or (
        f"Navigate to Xero → Accounting → Bank Accounts → Reconciled transactions. "
        f"Find transaction: Vendor '{request.vendor}', Amount {request.currency} {request.amount}. "
        f"Return JSON only: {{\"verified\": true or false, \"found_transaction\": {{...details or null}}}}. "
        f"Do NOT modify any data. Read-only verification only."
    )

    storage_state_path = None
    browser = None
    try:
        storage_state_path = runtime.save_storage_state(task_id, request.storage_state or {})
        browser = await runtime.create_browser(storage_state_path=storage_state_path)

        agent_name = BOOKKEEPER_AGENT_2
        llm = runtime.build_llm(request.model, agent_name=agent_name)
        agent = runtime.build_agent(
            task=task_description,
            llm=llm,
            browser=browser,
            agent_name=agent_name,
        )
        max_steps = config.get_agent_max_steps(agent_name)
        logger.info(
            "agent_run_profile service=%s agent=%s max_steps=%s max_actions_per_step=%s",
            config.service_name,
            agent_name,
            max_steps,
            config.get_agent_max_actions_per_step(agent_name),
        )
        result = await agent.run(max_steps=max_steps)

        output = result.final_result() if hasattr(result, "final_result") else str(result)

        # Parse the JSON output from the agent
        verified = False
        found_transaction = None
        if isinstance(output, dict):
            verified = bool(output.get("verified"))
            found_transaction = output.get("found_transaction")
        elif isinstance(output, str):
            try:
                parsed = json.loads(output.strip())
                if isinstance(parsed, dict):
                    verified = bool(parsed.get("verified"))
                    found_transaction = parsed.get("found_transaction")
            except Exception:
                # Heuristic: look for positive keywords in agent output
                lower = output.lower()
                if any(kw in lower for kw in ["verified: true", "\"verified\": true", "found", "appears"]):
                    verified = True

        logger.info(
            "verify-reconciliation task_id=%s vendor=%s amount=%s verified=%s",
            task_id, request.vendor, request.amount, verified,
        )
        return VerifyReconciliationResponse(verified=verified, found_transaction=found_transaction)

    except Exception as exc:
        logger.error("verify-reconciliation failed task_id=%s: %s", task_id, exc)
        return VerifyReconciliationResponse(verified=False, found_transaction=None, error=str(exc))
    finally:
        if browser is not None:
            try:
                await runtime.close_browser_safe(browser)
            except Exception:
                pass
        if storage_state_path:
            runtime.cleanup_storage_state(task_id)


@app.get("/recordings/{task_id}.webm")
async def get_recording(task_id: str):
    recording_path = RECORDINGS_DIR / f"{task_id}.webm"
    if recording_path.exists():
        return FileResponse(
            path=recording_path,
            media_type="video/webm",
            filename=f"{task_id}.webm",
        )
    raise HTTPException(status_code=404, detail="Recording not found")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8888)
