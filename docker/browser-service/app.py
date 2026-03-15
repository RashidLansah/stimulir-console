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


async def _page_has_visible_ok_button(page: Any) -> bool:
    try:
        locator = page.locator(
            'button:has-text("OK"), input[type="button"][value="OK"], input[type="submit"][value="OK"], a:has-text("OK")'
        )
        return await locator.count() > 0
    except Exception:
        return False


def _published_paid_match_ready(extension_context: dict | None) -> bool:
    if not isinstance(extension_context, dict):
        return False
    raw = extension_context.get("published_paid_match_ready")
    if isinstance(raw, bool):
        return raw
    return str(raw or "").strip().lower() in {"true", "1", "yes", "on"}


def _reconciliation_mode(extension_context: dict | None) -> str:
    if not isinstance(extension_context, dict):
        return "standard"
    return str(extension_context.get("reconciliation_mode") or "standard").strip().lower() or "standard"


async def _attempt_deterministic_inline_ok(
    *,
    page: Any,
    expected_vendor: str | None,
    expected_amount: str | None,
    expected_reference: str | None,
) -> dict[str, Any]:
    """Finish Xero inline reconciliation when the agent stops at the visible OK action."""
    vendor = str(expected_vendor or "").strip()
    amount = str(expected_amount or "").strip()
    reference = str(expected_reference or "").strip()

    try:
        before_url = str(getattr(page, "url", None) or "") or None
    except Exception:
        before_url = None

    try:
        before_html = (await page.content()) or ""
        before_lower = before_html.lower()
    except Exception:
        before_lower = ""

    before_count = _extract_reconcile_count_from_page_content(before_lower)

    click_result = await page.evaluate(
        """
        ({ vendor, amount, reference }) => {
          const norm = (value) => String(value || "").replace(/\\s+/g, " ").trim().toLowerCase();
          const isVisible = (el) => {
            if (!el) return false;
            const style = window.getComputedStyle(el);
            if (!style || style.visibility === "hidden" || style.display === "none") return false;
            const rect = el.getBoundingClientRect();
            return rect.width > 0 && rect.height > 0;
          };

          const vendorToken = norm(vendor);
          const amountToken = norm(amount);
          const referenceToken = norm(reference);

          const buttons = Array.from(
            document.querySelectorAll('button, input[type="button"], input[type="submit"], a')
          ).filter((el) => {
            if (!isVisible(el)) return false;
            const text = norm(el.innerText || el.value || "");
            return text === "ok";
          });

          const candidateContainers = [];
          const elements = Array.from(document.querySelectorAll("body *")).filter((el) => isVisible(el));
          for (const el of elements) {
            const text = norm(el.innerText || "");
            if (!text) continue;

            const referenceMatch = referenceToken && text.includes(referenceToken);
            const vendorAmountMatch =
              vendorToken && amountToken && text.includes(vendorToken) && text.includes(amountToken);
            const vendorOnlyMatch = vendorToken && text.includes(vendorToken);
            if (!(referenceMatch || vendorAmountMatch || vendorOnlyMatch)) continue;

            let node = el;
            for (let depth = 0; node && depth < 6; depth += 1) {
              const nodeText = norm(node.innerText || "");
              const hasVendor = !vendorToken || nodeText.includes(vendorToken);
              const hasAmount = !amountToken || nodeText.includes(amountToken);
              const hasReference = !referenceToken || nodeText.includes(referenceToken);
              if (hasVendor && hasAmount && hasReference) {
                candidateContainers.push(node);
                break;
              }
              node = node.parentElement;
            }
          }

          const uniqueContainers = Array.from(new Set(candidateContainers)).filter(isVisible);
          let best = null;
          for (const container of uniqueContainers) {
            const rect = container.getBoundingClientRect();
            for (const button of buttons) {
              const bRect = button.getBoundingClientRect();
              const verticallyAligned = !(bRect.bottom < rect.top - 40 || bRect.top > rect.bottom + 40);
              const rightOfContainer = bRect.left >= rect.right - 120;
              const score =
                Math.abs(bRect.left - rect.right) +
                Math.abs((bRect.top + bRect.bottom) / 2 - (rect.top + rect.bottom) / 2);
              if (verticallyAligned && rightOfContainer) {
                if (!best || score < best.score) {
                  best = { button, score, matchStrategy: "container" };
                }
              }
            }
          }

          if (!best && buttons.length === 1 && uniqueContainers.length >= 1) {
            best = { button: buttons[0], score: 0, matchStrategy: "single-visible-ok" };
          }

          if (!best) {
            return {
              clicked: false,
              matchStrategy: null,
              okButtonCount: buttons.length,
              candidateCount: uniqueContainers.length,
            };
          }

          best.button.click();
          return {
            clicked: true,
            matchStrategy: best.matchStrategy,
            okButtonCount: buttons.length,
            candidateCount: uniqueContainers.length,
          };
        }
        """,
        {"vendor": vendor, "amount": amount, "reference": reference},
    )

    if not isinstance(click_result, dict) or not click_result.get("clicked"):
        return {
            "clicked": False,
            "confirmed": False,
            "before_url": before_url,
            "after_url": before_url,
            "before_count": before_count,
            "after_count": before_count,
            "statement_line_disappeared": False,
            "match_strategy": click_result.get("matchStrategy") if isinstance(click_result, dict) else None,
        }

    try:
        if hasattr(page, "wait_for_load_state"):
            await page.wait_for_load_state("domcontentloaded", timeout=5_000)
    except Exception:
        pass
    await asyncio.sleep(2.0)

    try:
        after_url = str(getattr(page, "url", None) or "") or before_url
    except Exception:
        after_url = before_url

    try:
        after_html = (await page.content()) or ""
        after_lower = after_html.lower()
    except Exception:
        after_lower = ""

    after_count = _extract_reconcile_count_from_page_content(after_lower)
    still_has_reference = bool(reference and reference.lower() in after_lower)
    still_has_vendor_amount = bool(
        vendor and amount and vendor.lower() in after_lower and amount.lower() in after_lower
    )
    statement_line_disappeared = not still_has_reference and not still_has_vendor_amount
    count_decreased = bool(
        before_count is not None and after_count is not None and after_count < before_count
    )
    moved_to_reconciled = "reconciled-transactions" in str(after_url or "").lower()

    return {
        "clicked": True,
        "confirmed": bool(statement_line_disappeared or count_decreased or moved_to_reconciled),
        "before_url": before_url,
        "after_url": after_url,
        "before_count": before_count,
        "after_count": after_count,
        "statement_line_disappeared": statement_line_disappeared,
        "match_strategy": click_result.get("matchStrategy"),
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
    evidence["clicked_ok_confirmed"] = bool(
        'clicked a "ok"' in history_text
        or 'clicked a role=button "ok"' in history_text
        or 'clicked a "reconcile"' in history_text
        or 'clicked a role=button "reconcile"' in history_text
    )

    evidence["verified_in_reconciled_list"] = verified_in_reconciled_list
    evidence["verified_amount"] = amount_token
    evidence["verified_vendor"] = vendor_token
    evidence["verified_reference"] = reference_token
    evidence["matched_statement_visible"] = bool(
        page_content_lower
        and (vendor_token or amount_token or reference_token)
        and ("payment:" in page_content_lower or "find & match" in page_content_lower)
        and (not vendor_token or vendor_token.lower() in page_content_lower)
        and (not amount_token or amount_token.lower() in page_content_lower)
        and (not reference_token or reference_token.lower() in page_content_lower)
    )
    evidence["ok_button_visible"] = await _page_has_visible_ok_button(page) if page is not None else False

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
        result = await agent.run(max_steps=max_steps)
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

        # Bookkeeper reliability guardrail: synthesize missing JSON output.
        if _is_bookkeeper_agent(agent_name) and isinstance(output, str) and not output.strip():
            synthesized = await _synthesize_bookkeeper_missing_output(
                task_description=task_description,
                history=history,
                page=page,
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

        # If the run doesn't produce usable output but the current page is clearly a WAF/challenge,
        # surface it as an auth-block so callers trigger takeover rather than treating it as a
        # generic model/schema failure.
        if not success and page is not None and await _detect_waf_from_page(page):
            output = {"reauth_required": True, "blocked_reason": "waf_block"}

        # If we saw *non-navigation* login.xero.com requests, attach them for debugging, but do not
        # override the agent result or force takeover.
        coerced = _coerce_json(output)
        # Attach final URL for temporal awareness/resume determinism (additive).
        if isinstance(coerced, dict) and page is not None:
            try:
                coerced.setdefault("final_url", str(getattr(page, "url", None) or "") or None)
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
                    page=page,
                    output=coerced,
                    extension_context=request.extension_context if isinstance(request.extension_context, dict) else None,
                    policy_login_blocked=policy_login_blocked,
                )
            except Exception:
                evidence = None

            extension_context = request.extension_context if isinstance(request.extension_context, dict) else None
            published_paid_match_ready = _published_paid_match_ready(extension_context)
            reconciliation_mode = _reconciliation_mode(extension_context)
            evidence_dict = evidence if isinstance(evidence, dict) else {}

            should_attempt_deterministic_ok = bool(
                page is not None
                and not evidence_dict.get("clicked_ok_confirmed")
                and not evidence_dict.get("verified_in_reconciled_list")
                and (
                    (
                        evidence_dict.get("matched_statement_visible")
                        and evidence_dict.get("ok_button_visible")
                    )
                    or published_paid_match_ready
                    or reconciliation_mode == "paid_match_ok"
                )
            )

            if should_attempt_deterministic_ok:
                try:
                    deterministic_ok = await _attempt_deterministic_inline_ok(
                        page=page,
                        expected_vendor=evidence_dict.get("verified_vendor")
                        or (extension_context or {}).get("expected_vendor"),
                        expected_amount=evidence_dict.get("verified_amount")
                        or (extension_context or {}).get("expected_amount"),
                        expected_reference=evidence_dict.get("verified_reference")
                        or (extension_context or {}).get("expected_reference"),
                    )
                except Exception:
                    deterministic_ok = {"clicked": False, "confirmed": False}

                evidence_dict["deterministic_ok_clicked"] = bool(deterministic_ok.get("clicked"))
                evidence_dict["inline_reconcile_confirmed"] = bool(deterministic_ok.get("confirmed"))
                evidence_dict["deterministic_ok_match_strategy"] = deterministic_ok.get("match_strategy")
                evidence_dict["published_paid_match_ready"] = published_paid_match_ready
                evidence_dict["reconciliation_mode"] = reconciliation_mode

                if deterministic_ok.get("clicked"):
                    try:
                        refreshed = await _build_bookkeeper_evidence(
                            history=history,
                            page=page,
                            output=coerced,
                            extension_context=extension_context,
                            policy_login_blocked=policy_login_blocked,
                        )
                    except Exception:
                        refreshed = evidence_dict

                    if isinstance(refreshed, dict):
                        refreshed["deterministic_ok_clicked"] = True
                        refreshed["inline_reconcile_confirmed"] = bool(deterministic_ok.get("confirmed"))
                        refreshed["deterministic_ok_match_strategy"] = deterministic_ok.get("match_strategy")
                        refreshed["published_paid_match_ready"] = published_paid_match_ready
                        refreshed["reconciliation_mode"] = reconciliation_mode
                        refreshed["clicked_ok_confirmed"] = bool(
                            refreshed.get("clicked_ok_confirmed")
                            or deterministic_ok.get("confirmed")
                        )
                        refreshed["statement_line_disappeared"] = bool(
                            refreshed.get("statement_line_disappeared")
                            or deterministic_ok.get("statement_line_disappeared")
                        )
                        evidence = refreshed

                    if deterministic_ok.get("confirmed"):
                        if not isinstance(coerced, dict):
                            coerced = {}
                        coerced.setdefault("reconciled", True)
                        coerced.setdefault("success", True)
                        coerced.setdefault("method", "inline_ok_deterministic")
                        if isinstance(evidence, dict) and evidence.get("verified_amount"):
                            coerced.setdefault("amount_reconciled", evidence.get("verified_amount"))
                        if isinstance(evidence, dict) and evidence.get("verified_vendor"):
                            coerced.setdefault("vendor_entered", evidence.get("verified_vendor"))
                        success = True
                else:
                    evidence = evidence_dict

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
