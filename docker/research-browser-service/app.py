#!/usr/bin/env python3
"""
Research Browser Service - Headless browser-use for research worker

Multi-worker mode with dynamic scaling:
- Worker pool (1-10 workers, configurable)
- Leased task timeout handling
- Per-step screenshots for timeline
- Intelligent step descriptions

Usage:
    python app.py

Environment Variables:
    HEADLESS=true              # Always headless
    SERVICE_NAME=research      # Service identifier
    WORKER_POOL_MIN=1          # Minimum workers
    WORKER_POOL_MAX=10         # Maximum workers
    WORKER_IDLE_TIMEOUT=300    # Despawn idle workers after N seconds
    STREAM_FPS=5               # MJPEG stream frame rate
    THUMBNAIL_WIDTH=160        # Thumbnail width
    THUMBNAIL_HEIGHT=90        # Thumbnail height
    SUPABASE_URL=              # Supabase project URL
    SUPABASE_KEY=              # Supabase service role key
    HYBRIE_API_KEY=            # LLM API key
"""

import asyncio
import json
import logging
import os
import sys
import uuid
from datetime import datetime, timezone, timedelta
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from fastapi import FastAPI, HTTPException, Depends, Header, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from starlette.responses import StreamingResponse

# Import browser-use with compatibility across minor API shifts.
from browser_use import Agent, Browser
try:
    from browser_use import ChatOpenAI
except Exception:  # pragma: no cover - fallback for older browser-use layouts
    from browser_use.llm.openai.chat import ChatOpenAI
try:
    from browser_use.controller import Controller
except Exception:  # pragma: no cover - optional in newer versions
    Controller = None
from playwright.async_api import async_playwright

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s:%(lineno)d %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)

# =============================================================================
# Configuration
# =============================================================================

class Config:
    SERVICE_NAME = os.getenv("SERVICE_NAME", "research-browser-service")
    HEADLESS = os.getenv("HEADLESS", "true").lower() == "true"
    WORKER_POOL_MIN = int(os.getenv("WORKER_POOL_MIN", "1"))
    WORKER_POOL_MAX = int(os.getenv("WORKER_POOL_MAX", "10"))
    WORKER_IDLE_TIMEOUT = int(os.getenv("WORKER_IDLE_TIMEOUT", "300"))
    STREAM_FPS = int(os.getenv("STREAM_FPS", "5"))
    THUMBNAIL_WIDTH = int(os.getenv("THUMBNAIL_WIDTH", "160"))
    THUMBNAIL_HEIGHT = int(os.getenv("THUMBNAIL_HEIGHT", "90"))
    HYBRIE_API_KEY = os.getenv("HYBRIE_API_KEY", "")
    SUPABASE_URL = os.getenv("SUPABASE_URL", "")
    SUPABASE_KEY = os.getenv("SUPABASE_KEY", "")
    MODEL_BASE_URL = os.getenv("AGENT_MODEL_BASE_URL", "http://localhost:9090").rstrip("/")
    RECORDINGS_DIR = Path("/tmp/research-recordings")
    SCREENSHOTS_DIR = Path("/tmp/research-screenshots")
    SESSIONS_DIR = Path("/tmp/research-browser-sessions")
    SESSION_TTL_HOURS = int(os.getenv("SESSION_TTL_HOURS", "24"))
    LLM_TIMEOUT_SECONDS = float(os.getenv("LLM_TIMEOUT_SECONDS", "180"))

    # Retention policy for screenshots
    SCREENSHOT_RETENTION_DAYS = int(os.getenv("SCREENSHOT_RETENTION_DAYS", "90"))

    # Database
    DATABASE_URL = os.getenv("DATABASE_URL", "")

    # Model (HybrIE OpenAI-compatible)
    # Prefer DEFAULT_AGENT_MODEL for consistency with other services; keep LLM_MODEL for override.
    _raw_model = os.getenv("LLM_MODEL") or os.getenv("DEFAULT_AGENT_MODEL") or "moonshotai/Kimi-K2.5"
    _model_aliases = {
        "kimi-k2.5": "moonshotai/Kimi-K2.5",
        "kimi-k2": "moonshotai/Kimi-K2.5",
        "minimax-m2.5-fast": "MiniMaxAI/MiniMax-M2.5",
        "minimax-m2.1": "MiniMaxAI/MiniMax-M2.1",
        "glm-4.7": "THUDM/GLM-4.7",
    }
    LLM_MODEL = _model_aliases.get(str(_raw_model).strip().lower(), str(_raw_model).strip())

    # Recording
    RECORDING_ENABLED = os.getenv("RECORDING_ENABLED", "true").lower() == "true"


config = Config()

# Create directories
config.RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
config.SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
config.SESSIONS_DIR.mkdir(parents=True, exist_ok=True)


# =============================================================================
# FastAPI App
# =============================================================================

app = FastAPI(
    title="Research Browser Service",
    description="Headless browser-use for research worker with intelligent timeline and screenshots",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# =============================================================================
# Pydantic Models
# =============================================================================

class ExecuteRequest(BaseModel):
    task_description: str = Field(..., description="Task prompt for the browser agent")
    storage_state: Optional[Dict[str, Any]] = Field(None, description="Playwright storage_state with cookies")
    extension_context: Optional[Dict[str, str]] = Field(None, description="Extension-provided context (credentials)")
    task_id: Optional[str] = Field(None, description="Optional task identifier for recording")
    record_session: bool = Field(True, description="Whether to record the session")
    include_branding: bool = Field(False, description="Include browser-use branding")
    platform: Optional[str] = Field(None, description="Platform context (e.g., 'linkedin', 'gmail')")
    model: Optional[str] = Field(None, description="Model key: minimax-m2.1 (default), kimi-k2, glm-4.7")


class ExecuteResponse(BaseModel):
    success: bool
    output: Any | None = None
    history: list[dict[str, Any]] = []
    needs_reauth: bool | None = None
    reason: str | None = None
    message: str | None = None
    recording_path: str | None = None
    recording_duration: float | None = None
    task_id: str | None = None


class ProbeAuthRequest(BaseModel):
    provider: str = "google"
    task_id: Optional[str] = None
    storage_state: Optional[Dict[str, Any]] = None


class ProbeAuthResponse(BaseModel):
    provider: str
    authenticated: bool
    blocked_reason: Optional[str] = None
    final_url: Optional[str] = None
    message: Optional[str] = None


class WorkerInfoResponse(BaseModel):
    id: str
    status: str
    task_id: str | None
    task_name: str | None
    platform: str | None
    started_at: str | None
    last_active_at: str
    recording: bool


class WorkerStatsResponse(BaseModel):
    total_workers: int
    idle_workers: int
    busy_workers: int
    total_tasks_processed: int
    avg_task_duration_seconds: float


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    workers: WorkerStatsResponse


# =============================================================================
# Storage State Helper
# =============================================================================

def save_storage_state(task_id: str, storage_state: Dict[str, Any]) -> Optional[str]:
    """Save storage_state to file for Playwright."""
    if not storage_state:
        return None

    storage_file = config.SESSIONS_DIR / f"{task_id}.json"
    try:
        with open(storage_file, "w") as f:
            json.dump(storage_state, f)
        return str(storage_file)
    except Exception as e:
        logger.error(f"Failed to save storage state: {e}")
        return None


def load_storage_state(task_id: str) -> Optional[Dict[str, Any]]:
    """Load storage_state from file."""
    storage_file = config.SESSIONS_DIR / f"{task_id}.json"
    if storage_file.exists():
        try:
            with open(storage_file) as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"Failed to load storage state: {e}")
    return None


def cleanup_storage_state(task_id: str):
    """Remove storage state file after task completion."""
    storage_file = config.SESSIONS_DIR / f"{task_id}.json"
    if storage_file.exists():
        try:
            storage_file.unlink()
        except Exception as e:
            logger.warning(f"Failed to cleanup storage state: {e}")


# =============================================================================
# Supabase Storage for Screenshots
# =============================================================================

class ScreenshotStorage:
    """Handle screenshot upload to Supabase Storage."""

    def __init__(self):
        self.url = config.SUPABASE_URL
        self.key = config.SUPABASE_KEY
        self.bucket = "screenshot-recordings"
        self.client = None
        if self.url and self.key:
            try:
                from supabase import create_client
                self.client = create_client(self.url, self.key)
                logger.info("Supabase client initialized for screenshot storage")
            except Exception as e:
                logger.warning(f"Failed to initialize Supabase client: {e}")

    async def upload_screenshot(
        self,
        task_id: str,
        step_number: int,
        image_bytes: bytes
    ) -> Optional[str]:
        """Upload screenshot and return public URL."""
        if not self.client:
            logger.debug("Supabase not configured, skipping screenshot upload")
            return None

        try:
            from datetime import datetime
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            path = f"{task_id}/{timestamp}_step_{step_number}.png"

            result = self.client.storage.from_(self.bucket).upload(
                path,
                image_bytes,
                {"content-type": "image/png"}
            )

            if result:
                public_url = self.client.storage.from_(self.bucket).get_public_url(path)
                logger.info(f"Screenshot uploaded: {public_url}")
                return public_url

        except Exception as e:
            logger.warning(f"Failed to upload screenshot: {e}")

        return None

    async def cleanup_task_screenshots(self, task_id: str):
        """Delete all screenshots for a task (called after retention period)."""
        if not self.client:
            return

        try:
            files = self.client.storage.from_(self.bucket).list(folder_or_path=task_id)
            for f in files:
                self.client.storage.from_(self.bucket).remove([f"{task_id}/{f['name']}"])
            logger.info(f"Cleaned up {len(files)} screenshots for task {task_id}")
        except Exception as e:
            logger.warning(f"Failed to cleanup screenshots: {e}")


screenshot_storage = ScreenshotStorage()


# =============================================================================
# Screenshot Cleanup Background Task
# =============================================================================

async def cleanup_old_screenshots():
    """Periodically clean up screenshots older than retention period."""
    while True:
        try:
            cutoff = datetime.now() - timedelta(days=config.SCREENSHOT_RETENTION_DAYS)
            for task_folder in config.SCREENSHOTS_DIR.iterdir():
                if task_folder.is_dir():
                    task_mtime = datetime.fromtimestamp(task_folder.stat().st_mtime)
                    if task_mtime < cutoff:
                        import shutil
                        shutil.rmtree(task_folder)
                        logger.info(f"Cleaned up old screenshots: {task_folder.name}")
        except Exception as e:
            logger.warning(f"Screenshot cleanup error: {e}")
        await asyncio.sleep(3600)  # Run every hour


# =============================================================================
# Browser Use with Intelligent Timeline
# =============================================================================

async def create_browser(storage_state_path: Optional[str] = None):
    """Create headless browser using browser-use Browser."""
    is_headless = config.HEADLESS
    storage_state_applied = bool(storage_state_path and os.path.exists(storage_state_path))

    logger.info(
        "Creating %s browser for research (storage_state_applied=%s)",
        "headless" if is_headless else "headed",
        storage_state_applied,
    )

    # Use browser-use Browser class directly.
    browser_kwargs: Dict[str, Any] = dict(
        headless=is_headless,
        args=[
            "--no-sandbox",
            "--disable-setuid-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--window-size=1920,1080",
            "--disable-blink-features=AutomationControlled",
        ]
    )

    if storage_state_applied:
        browser_kwargs["storage_state"] = storage_state_path
    elif storage_state_path:
        logger.warning("storage_state_path provided but not found: %s", storage_state_path)

    try:
        browser = Browser(highlight_elements=False, **browser_kwargs)
    except TypeError:
        browser = Browser(**browser_kwargs)

    await browser.start()
    logger.info("Browser started successfully")

    return browser


async def open_page_for_capture(browser: Any) -> Any:
    """Get a page handle for screenshot capture across browser-use versions."""
    try:
        if hasattr(browser, "new_page"):
            return await browser.new_page()
    except Exception:
        pass

    try:
        if hasattr(browser, "get_current_page"):
            return await browser.get_current_page()
    except Exception:
        pass

    session = getattr(browser, "session", None)
    if session:
        try:
            if hasattr(session, "new_page"):
                return await session.new_page()
        except Exception:
            pass
        try:
            if hasattr(session, "get_current_page"):
                return await session.get_current_page()
        except Exception:
            pass

    return None


async def close_browser_safe(browser: Any) -> None:
    """Close browser/session safely across browser-use versions."""
    try:
        if hasattr(browser, "close"):
            await browser.close()
            return
    except Exception:
        pass

    session = getattr(browser, "session", None)
    if session and hasattr(session, "close"):
        await session.close()


def build_agent(task: str, llm: Any, browser: Any) -> Any:
    """Construct Agent with compatibility for older/newer browser-use APIs."""
    try:
        return Agent(
            task=task,
            llm=llm,
            browser=browser,
            use_vision=False,
            llm_timeout=int(config.LLM_TIMEOUT_SECONDS),
        )
    except TypeError:
        agent_kwargs: Dict[str, Any] = {
            "task": task,
            "llm": llm,
            "browser": browser,
        }
        if Controller is not None:
            agent_kwargs["controller"] = Controller()
        return Agent(**agent_kwargs)


def extract_intelligent_step_description(
    step,
    idx: int,
    page_url: str = "",
    page_title: str = ""
) -> str:
    """Extract meaningful step description from browser-use history."""

    description = ""
    goal_description = ""
    action_type = ""
    action_detail = ""
    evaluation_result = ""

    model_output = getattr(step, "model_output", None) if step else None

    if model_output:
        # Get the agent's goal/intent from evaluation_previous_goal
        eval_prev_goal = getattr(model_output, "evaluation_previous_goal", None)
        if eval_prev_goal:
            next_goal = getattr(eval_prev_goal, "next_goal", None)
            if next_goal:
                goal_description = str(next_goal).strip()

            eval_result = getattr(eval_prev_goal, "evaluation_result", None)
            if eval_result:
                evaluation_result = str(eval_result).strip()

        # Get current page state
        current_state = getattr(model_output, "current_state", None)
        if current_state:
            state_url = getattr(current_state, "url", None)
            state_title = getattr(current_state, "title", None)
            if state_url:
                page_url = str(state_url)
            if state_title:
                page_title = str(state_title)

        # Get action details
        action = getattr(model_output, "action", None)
        if action:
            action_type = type(action).__name__ if hasattr(action, "__class__") else str(action)
            action_type = action_type.lower().replace("action", "")

            # Create meaningful action descriptions
            action_url = getattr(action, "url", None)
            if action_url:
                url = str(action_url)
                if "login" in url:
                    action_detail = "Navigate to login page"
                elif "gmail" in url or "mail.google" in url:
                    action_detail = "Navigate to Gmail"
                elif "inbox" in url:
                    action_detail = "View inbox"
                elif "compose" in url:
                    action_detail = "Open email compose"
                elif "search" in url:
                    action_detail = "Search emails/messages"
                elif page_url and "xero" in page_url:
                    if "bank" in url or "Bank" in url:
                        action_detail = "Navigate to Bank section"
                    elif "accounting" in url or "Accounting" in url:
                        action_detail = "Navigate to Accounting section"
                    elif "purchase" in url or "Purchase" in url:
                        action_detail = "Navigate to Purchases section"
                    else:
                        action_detail = f"Navigate in Xero"
                else:
                    action_detail = f"Navigate to {url[:50]}..."

            action_text = getattr(action, "text", None)
            if action_text:
                text = str(action_text)
                if "password" in text.lower():
                    action_detail = "Fill password field"
                elif "email" in text.lower() or "username" in text.lower():
                    action_detail = "Fill email field"
                else:
                    action_detail = f"Fill input: {text[:30]}..."

            action_index = getattr(action, "index", None)
            if action_index is not None and not action_detail:
                action_detail = f"Interact with element #{action_index}"

    # Build description with priority
    if goal_description:
        goal = goal_description
        if goal.startswith("🎯 Next goal:"):
            goal = goal.replace("🎯 Next goal:", "").strip()
        if goal.startswith("Navigate to") and page_url:
            if "xero.com" in page_url or "go.xero" in page_url:
                goal = f"Navigate in Xero"
        description = goal
    elif action_detail:
        description = action_detail
    elif evaluation_result and len(evaluation_result) < 100:
        description = evaluation_result
    elif page_title and page_url:
        page = page_title.strip() if page_title else page_url.split("/")[-1]
        description = f"View: {page[:50]}"
    else:
        description = f"Step {idx + 1}"

    return description


async def execute_research_task(
    task_id: str,
    task: str,
    storage_state_path: Optional[str] = None,
    record_session: bool = True,
) -> Dict[str, Any]:
    """Execute research task with intelligent timeline and screenshots."""

    browser = None
    recorder = None
    recording_path = None
    recording_duration = None
    page = None

    try:
        # Create browser and apply authenticated context (cookies/localStorage) when available.
        browser = await create_browser(storage_state_path=storage_state_path)
        page = await open_page_for_capture(browser)

        # Start recording if enabled (best-effort; recording may be stubbed).
        if record_session and config.RECORDING_ENABLED:
            try:
                from recorder import ScreenRecorder

                recorder = ScreenRecorder(task_id, recordings_dir=str(config.RECORDINGS_DIR))
                if not recorder.start():
                    logger.warning("Failed to start recording, continuing without it")
                    recorder = None
            except ImportError as e:
                logger.warning(f"ScreenRecorder not available: {e}")
                recorder = None

        # Create agent with LLM
        llm = ChatOpenAI(
            model=config.LLM_MODEL,
            api_key=config.HYBRIE_API_KEY,
            base_url=f"{config.MODEL_BASE_URL}/v1",
            timeout=config.LLM_TIMEOUT_SECONDS,
        )

        agent = build_agent(
            task=task,
            llm=llm,
            browser=browser,
        )

        # Execute task
        logger.info(f"Starting research task {task_id}")
        result = await agent.run(max_steps=30)

        # Extract history with intelligent descriptions
        history: list[dict[str, Any]] = []

        if hasattr(result, "history") and result.history:
            for idx, step in enumerate(result.history):
                step_data = {
                    "type": "action",
                    "description": "",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "step_number": idx + 1,
                }

                # Get page context
                page_url = ""
                page_title = ""
                try:
                    if page:
                        page_url = page.url
                        page_title = await page.title()
                except Exception:
                    pass

                # Extract intelligent description
                step_data["description"] = extract_intelligent_step_description(
                    step, idx, page_url, page_title
                )

                if page_url:
                    step_data["url"] = page_url

                # Capture screenshot for this step
                if page:
                    try:
                        screenshot_bytes = await page.screenshot(
                            type="png",
                            full_page=False,
                            timeout=5000
                        )
                        if screenshot_bytes:
                            screenshot_url = await screenshot_storage.upload_screenshot(
                                task_id, idx + 1, screenshot_bytes
                            )
                            if screenshot_url:
                                step_data["screenshot_url"] = screenshot_url
                    except Exception as e:
                        logger.debug(f"Screenshot failed for step {idx + 1}: {e}")

                # Handle result data
                if hasattr(step, "result") and step.result:
                    results = step.result if isinstance(step.result, list) else [step.result]
                    for res in results:
                        if hasattr(res, "extracted_content") and res.extracted_content:
                            content = str(res.extracted_content)[:500]
                            step_data["extracted_content"] = content
                        if hasattr(res, "is_done"):
                            step_data["is_done"] = res.is_done
                        if hasattr(res, "error") and res.error:
                            step_data["error"] = str(res.error)
                            step_data["success"] = False

                history.append(step_data)

        # Stop recording before returning so the response includes the final path.
        if recorder:
            try:
                recording_path, recording_duration = recorder.stop()
            except Exception:
                logger.warning("Failed to stop recording cleanly")
            finally:
                recorder = None

        output = None
        try:
            output = result.final_result() if hasattr(result, "final_result") else str(result)
        except Exception:
            output = None

        is_done = None
        try:
            is_done = bool(result.is_done()) if hasattr(result, "is_done") else None
        except Exception:
            is_done = None

        # Research often produces useful partial output even if the agent doesn't mark itself done.
        # Treat non-empty output as success so the backend can validate/parse it.
        output_text = str(output).strip() if output is not None else ""
        success = bool(output_text) if is_done is None else (bool(output_text) or is_done)

        reason = None
        message = None
        if not success and is_done is False:
            reason = "agent_not_done"
            message = "Agent stopped before returning a final result"
        elif success and is_done is False:
            reason = "agent_not_done"
            message = "Agent stopped early; returning partial output"

        logger.info(f"Research task {task_id} completed: {len(history)} steps")

        return {
            "success": success,
            "output": output,
            "history": history,
            "reason": reason,
            "message": message,
            "recording_path": recording_path,
            "recording_duration": recording_duration,
        }

    except Exception as exc:
        logger.exception(f"Research task {task_id} failed: {exc}")
        return {
            "success": False,
            "error": str(exc),
            "history": [],
        }

    finally:
        # Cleanup
        if recorder:
            try:
                recorder.stop()
            except Exception:
                pass

        if browser:
            try:
                await close_browser_safe(browser)
            except Exception as e:
                logger.warning(f"Failed to close browser: {e}")


def _is_google_authenticated(final_url: Optional[str]) -> bool:
    if not final_url:
        return False
    lowered = final_url.lower()
    if "accounts.google.com" in lowered:
        return False
    return "mail.google.com" in lowered or "calendar.google.com" in lowered


def _is_xero_authenticated(final_url: Optional[str]) -> bool:
    if not final_url:
        return False
    lowered = final_url.lower()
    if "login.xero.com" in lowered and "/identity/user/login" in lowered:
        return False
    return "go.xero.com" in lowered or "app.xero.com" in lowered


def _classify_probe(provider: str, final_url: Optional[str], page_html: Optional[str]) -> tuple[bool, Optional[str]]:
    lowered_url = str(final_url or "").lower()
    lowered_html = str(page_html or "").lower()

    if provider == "xero":
        if _is_xero_authenticated(final_url):
            return True, None
        if "login.xero.com" in lowered_url or "/identity/user/login" in lowered_url:
            return False, "login_wall"
        if any(token in lowered_html for token in ("access denied", "akamai", "captcha", "challenge")):
            return False, "waf_block"
        return False, None

    # Default: google
    if _is_google_authenticated(final_url):
        return True, None
    if "accounts.google.com" in lowered_url:
        if (
            "/challenge/" in lowered_url
            or "/v3/signin/challenge" in lowered_url
            or "two-step verification" in lowered_html
            or "verify it’s you" in lowered_html
            or "verify it's you" in lowered_html
        ):
            return False, "mfa_required"
        return False, "login_wall"
    if any(token in lowered_html for token in ("access denied", "captcha", "unusual traffic")):
        return False, "waf_block"
    return False, None


async def _probe_auth(provider: str, storage_state: Optional[Dict[str, Any]]) -> ProbeAuthResponse:
    provider_norm = (provider or "google").strip().lower()
    if provider_norm not in {"google", "xero"}:
        raise HTTPException(status_code=400, detail="Unsupported provider")

    target_url = "https://mail.google.com/mail/u/0/#inbox" if provider_norm == "google" else "https://go.xero.com/"
    playwright = None
    browser = None
    context = None
    page = None
    try:
        playwright = await async_playwright().start()
        browser = await playwright.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
                "--window-size=1280,800",
            ],
        )
        context_kwargs: Dict[str, Any] = {"viewport": {"width": 1280, "height": 800}}
        if isinstance(storage_state, dict):
            context_kwargs["storage_state"] = storage_state
        context = await browser.new_context(**context_kwargs)
        page = await context.new_page()
        try:
            await page.goto(target_url, wait_until="domcontentloaded")
        except TypeError:
            await page.goto(target_url)
        await asyncio.sleep(0.8)

        final_url = page.url
        try:
            page_html = await page.content()
        except Exception:
            page_html = None

        authenticated, blocked_reason = _classify_probe(provider_norm, final_url, page_html)
        return ProbeAuthResponse(
            provider=provider_norm,
            authenticated=authenticated,
            blocked_reason=blocked_reason,
            final_url=final_url,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("probe_auth failed provider=%s: %s", provider_norm, exc)
        return ProbeAuthResponse(
            provider=provider_norm,
            authenticated=False,
            blocked_reason=None,
            final_url=None,
            message=str(exc),
        )
    finally:
        if context:
            try:
                await context.close()
            except Exception:
                pass
        if browser:
            try:
                await browser.close()
            except Exception:
                pass
        if playwright:
            try:
                await playwright.stop()
            except Exception:
                pass




# =============================================================================
# API Endpoints
# =============================================================================

@app.get("/health", response_model=HealthResponse)
async def health_check():
    """Health check endpoint."""
    return HealthResponse(
        status="healthy",
        service=config.SERVICE_NAME,
        version="1.0.0",
        workers=WorkerStatsResponse(
            total_workers=1,
            idle_workers=1,
            busy_workers=0,
            total_tasks_processed=0,
            avg_task_duration_seconds=0.0,
        ),
    )


@app.post("/probe-auth", response_model=ProbeAuthResponse)
async def probe_auth(request: ProbeAuthRequest):
    """Probe provider auth status using supplied storage_state (LLM-free)."""
    return await _probe_auth(request.provider, request.storage_state)


@app.post("/execute", response_model=ExecuteResponse)
async def execute_task(request: ExecuteRequest):
    """Execute a browser task."""

    # Generate task ID if not provided
    task_id = request.task_id or str(uuid.uuid4())
    incoming_cookie_count = (
        len(request.storage_state.get("cookies", []))
        if isinstance(request.storage_state, dict)
        else 0
    )
    logger.info(
        "research_execute task_id=%s storage_state_present=%s storage_state_cookie_count=%s",
        task_id,
        bool(request.storage_state),
        incoming_cookie_count,
    )

    # Save storage state if provided
    storage_state_path = None
    if request.storage_state:
        storage_state_path = save_storage_state(task_id, request.storage_state)

    try:
        # Execute the task
        result = await execute_research_task(
            task_id=task_id,
            task=request.task_description,
            storage_state_path=storage_state_path,
            record_session=request.record_session,
        )

        return ExecuteResponse(
            success=result.get("success", False),
            output=result.get("output"),
            history=result.get("history", []),
            reason=result.get("reason"),
            message=result.get("message") or result.get("error"),
            recording_path=result.get("recording_path"),
            recording_duration=result.get("recording_duration"),
            task_id=task_id,
        )

    finally:
        # Cleanup storage state
        if storage_state_path:
            cleanup_storage_state(task_id)


@app.get("/recordings/{task_id}.webm")
async def get_recording(task_id: str):
    """Get session recording for a task."""
    recording_path = config.RECORDINGS_DIR / f"{task_id}.webm"
    if recording_path.exists():
        from fastapi.responses import FileResponse
        return FileResponse(
            path=recording_path,
            media_type="video/webm",
            filename=f"{task_id}.webm",
        )
    raise HTTPException(status_code=404, detail="Recording not found")


# =============================================================================
# Startup Event
# =============================================================================

@app.on_event("startup")
async def startup_event():
    logger.info(f"Research Browser Service starting...")
    logger.info(f"  Service: {config.SERVICE_NAME}")
    logger.info(f"  Headless: {config.HEADLESS}")
    logger.info(f"  Model: {config.LLM_MODEL}")
    logger.info(f"  Screenshot retention: {config.SCREENSHOT_RETENTION_DAYS} days")
    logger.info(f"  Recordings dir: {config.RECORDINGS_DIR}")
    logger.info(f"  Screenshots dir: {config.SCREENSHOTS_DIR}")

    # Start screenshot cleanup task
    asyncio.create_task(cleanup_old_screenshots())


# =============================================================================
# Main Entry Point
# =============================================================================

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app:app",
        host="0.0.0.0",
        port=8888,
        reload=False,
        workers=1,
    )
