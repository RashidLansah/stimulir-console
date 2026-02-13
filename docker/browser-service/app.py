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
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi import Query
from pydantic import BaseModel

from runtime import WorkerRuntime, WorkerRuntimeConfig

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


class ExecuteResponse(BaseModel):
    success: bool
    output: Any | None = None
    history: list = []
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


def _normalize_history(result: Any) -> list[dict[str, Any]]:
    history: list[dict[str, Any]] = []
    steps = getattr(result, "history", None)
    if not steps:
        return history

    for idx, step in enumerate(steps):
        history.append(
            {
                "type": "action",
                "description": str(step) if step else f"Step {idx + 1}",
                "step_number": idx + 1,
            }
        )
    return history


def _history_contains_login_xero(history: list[dict[str, Any]]) -> bool:
    for step in history:
        text = f"{step.get('description', '')} {step.get('url', '')}".lower()
        if "login.xero.com" in text:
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

        llm = runtime.build_llm(request.model)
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
                            # Only abort *navigation/document* requests. Allow subresources so we
                            # don't break the app and we don't incorrectly force takeover.
                            is_nav = False
                            try:
                                is_nav_fn = getattr(req, "is_navigation_request", None)
                                if callable(is_nav_fn):
                                    is_nav = bool(is_nav_fn())
                            except Exception:
                                pass

                            resource_type = ""
                            try:
                                resource_type = str(getattr(req, "resource_type", "") or "")
                            except Exception:
                                resource_type = ""

                            if is_nav or resource_type.lower() == "document":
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
        )
        result = await agent.run(max_steps=30)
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

        # If the model actually navigated to the login page (captured in history), treat it as auth blocked.
        if policy_block_login_xero and _history_contains_login_xero(history):
            return ExecuteResponse(
                success=False,
                output={"reauth_required": True, "blocked_reason": "policy_login_blocked"},
                history=history,
                task_id=task_id,
                message="policy_login_blocked",
            )

        output = result.final_result() if hasattr(result, "final_result") else str(result)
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
        if (
            policy_block_login_xero
            and policy_login_blocked["hit"]
            and not policy_login_blocked["hit_navigation"]
            and isinstance(coerced, dict)
        ):
            coerced.setdefault("policy_urls", policy_login_blocked["urls"][:3])

        return ExecuteResponse(
            success=success,
            output=coerced,
            history=history,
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
