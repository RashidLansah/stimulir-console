"""
Browser-Service API

Runs browser-use inside the browser-service container so noVNC can display
the live browser session. Backend calls /execute with a storage_state.

Features:
- Session recording via ffmpeg for audit/replay
- Recordings stored in /tmp/recordings/{task_id}.webm
- Endpoint to download recordings
"""
import asyncio
import json
import logging
import os
import subprocess
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

# Nebius AI Studio configuration
NEBIUS_BASE_URL = "https://api.studio.nebius.com/v1"
NEBIUS_MODEL = "moonshotai/Kimi-K2-Thinking"

# Recording configuration
RECORDINGS_DIR = Path("/tmp/recordings")
RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI()
_execution_lock = asyncio.Lock()
_BROWSER_USE_BRANDING_PATCHED = False

def disable_browser_use_branding() -> None:
    """
    Disable browser-use branding overlays comprehensively.

    Patches multiple entry points:
    1. AboutBlankWatchdog DVD screensaver overlay
    2. Any other watchdog overlays
    3. Demo mode panel if present
    """
    global _BROWSER_USE_BRANDING_PATCHED
    if _BROWSER_USE_BRANDING_PATCHED:
        return

    patches_applied = []

    # Patch 1: AboutBlankWatchdog DVD screensaver
    try:
        from browser_use.browser.watchdogs import aboutblank_watchdog

        async def _noop_show_dvd_screensaver(self, *args, **kwargs) -> None:
            return None

        aboutblank_watchdog.AboutBlankWatchdog._show_dvd_screensaver_on_about_blank_tabs = (
            _noop_show_dvd_screensaver
        )
        patches_applied.append("AboutBlankWatchdog._show_dvd_screensaver")
    except Exception as exc:
        logger.debug("Could not patch AboutBlankWatchdog: %s", exc)

    # Patch 2: Try to disable the watchdog entirely if possible
    try:
        from browser_use.browser.watchdogs import aboutblank_watchdog

        # Patch the run method to be a no-op
        async def _noop_run(self, *args, **kwargs) -> None:
            return None

        if hasattr(aboutblank_watchdog.AboutBlankWatchdog, 'run'):
            aboutblank_watchdog.AboutBlankWatchdog.run = _noop_run
            patches_applied.append("AboutBlankWatchdog.run")
    except Exception as exc:
        logger.debug("Could not patch AboutBlankWatchdog.run: %s", exc)

    # Patch 3: Try to disable any highlight injection
    try:
        from browser_use.dom import service as dom_service

        # Override highlight_element if it exists
        if hasattr(dom_service, 'highlight_element'):
            def _noop_highlight(*args, **kwargs):
                return None
            dom_service.highlight_element = _noop_highlight
            patches_applied.append("dom_service.highlight_element")
    except Exception as exc:
        logger.debug("Could not patch dom_service: %s", exc)

    _BROWSER_USE_BRANDING_PATCHED = True
    if patches_applied:
        logger.info(f"Browser-use branding patches applied: {patches_applied}")


class ExecuteRequest(BaseModel):
    task_description: str
    storage_state: dict[str, Any]
    extension_context: dict[str, Any] = {}
    task_id: str | None = None  # Optional task ID for recording filename
    record_session: bool = True  # Whether to record the session
    include_branding: bool = True  # Whether to show browser-use branding overlays


class ExecuteResponse(BaseModel):
    success: bool
    output: Any | None = None
    history: list[dict[str, Any]] = []
    needs_reauth: bool | None = None
    reason: str | None = None
    message: str | None = None
    recording_path: str | None = None  # Path to recording file in container
    recording_duration: float | None = None  # Duration in seconds


class ScreenRecorder:
    """Records the X11 display using ffmpeg."""

    def __init__(self, task_id: str, display: str = ":99"):
        self.task_id = task_id
        self.display = display
        self.output_path = RECORDINGS_DIR / f"{task_id}.webm"
        self.process: subprocess.Popen | None = None
        self.start_time: float | None = None

    def start(self) -> bool:
        """Start recording the display."""
        try:
            # ffmpeg command to record X11 display to WebM (VP8)
            # Using lower quality settings for smaller file size
            cmd = [
                "ffmpeg",
                "-y",  # Overwrite output
                "-f", "x11grab",
                "-video_size", "1920x1080",
                "-framerate", "10",  # Lower framerate for smaller files
                "-i", self.display,
                "-c:v", "libvpx",  # VP8 codec
                "-b:v", "500k",  # Target bitrate
                "-crf", "35",  # Quality (higher = lower quality, smaller file)
                "-deadline", "realtime",
                "-cpu-used", "8",  # Faster encoding
                "-an",  # No audio
                str(self.output_path),
            ]

            self.process = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            self.start_time = time.time()
            logger.info(f"Started recording for task {self.task_id} -> {self.output_path}")
            return True
        except Exception as e:
            logger.error(f"Failed to start recording: {e}")
            return False

    def stop(self) -> tuple[str | None, float | None]:
        """Stop recording and return (path, duration)."""
        duration = None
        if self.start_time:
            duration = round(time.time() - self.start_time, 2)

        if self.process:
            try:
                # Send q to stdin to stop gracefully (ffmpeg way)
                self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=2)
                logger.info(f"Stopped recording for task {self.task_id}, duration: {duration}s")
            except Exception as e:
                logger.warning(f"Error stopping recording: {e}")
                try:
                    self.process.kill()
                except Exception:
                    pass

        # Wait a moment for file to be finalized
        time.sleep(0.5)

        if self.output_path.exists() and self.output_path.stat().st_size > 0:
            logger.info(f"Recording saved: {self.output_path} ({self.output_path.stat().st_size} bytes)")
            return str(self.output_path), duration

        logger.warning(f"Recording file not found or empty: {self.output_path}")
        return None, duration


@app.on_event("startup")
async def startup_event():
    """Pre-apply branding patches at startup to ensure they're in place before any request."""
    disable_browser_use_branding()
    logger.info("Browser-service started with branding patches pre-applied")


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"ok": True}


@app.get("/recordings/{task_id}")
async def get_recording(task_id: str) -> FileResponse:
    """Download a session recording by task ID."""
    recording_path = RECORDINGS_DIR / f"{task_id}.webm"
    if not recording_path.exists():
        raise HTTPException(status_code=404, detail="Recording not found")

    return FileResponse(
        path=str(recording_path),
        media_type="video/webm",
        filename=f"session_{task_id}.webm",
    )


@app.delete("/recordings/{task_id}")
async def delete_recording(task_id: str) -> dict[str, Any]:
    """Delete a session recording by task ID."""
    recording_path = RECORDINGS_DIR / f"{task_id}.webm"
    if recording_path.exists():
        recording_path.unlink()
        return {"deleted": True, "task_id": task_id}
    return {"deleted": False, "task_id": task_id, "reason": "not_found"}


@app.post("/execute", response_model=ExecuteResponse)
async def execute_task(request: ExecuteRequest) -> ExecuteResponse:
    nebius_api_key = os.getenv("NEBIUS_API_KEY", "")
    if not nebius_api_key:
        return ExecuteResponse(
            success=False,
            reason="no_nebius_api_key",
            message="NEBIUS_API_KEY is not configured in browser-service",
        )

    # Serialize executions to avoid overlapping sessions on the same display
    async with _execution_lock:
        storage_state_path = None
        browser = None
        recorder = None
        recording_path = None
        recording_duration = None

        # Use provided task_id or generate one
        task_id = request.task_id or str(uuid.uuid4())

        try:
            # Start recording if enabled
            if request.record_session:
                recorder = ScreenRecorder(task_id)
                if not recorder.start():
                    logger.warning("Failed to start recording, continuing without it")
                    recorder = None

            with tempfile.NamedTemporaryFile(
                mode="w",
                suffix=".json",
                delete=False,
                prefix="browser_service_storage_state_",
            ) as f:
                json.dump(request.storage_state, f)
                storage_state_path = f.name

            from browser_use import Agent, Browser, ChatOpenAI

            if not request.include_branding:
                disable_browser_use_branding()
                logger.info("Browser-use branding disabled via monkey-patch")

            # browser-use 0.11.x API - pass params directly to Browser
            browser = Browser(
                storage_state=storage_state_path,
                headless=False,  # Must be headed for noVNC
                highlight_elements=False,  # Disable red boundary highlighting
            )

            # Navigate to about:blank to clear any lingering browser-use branding
            # This pattern is used by jack-operator to ensure clean recordings
            if not request.include_branding:
                try:
                    context = await browser.get_context()
                    pages = context.pages
                    for page in pages:
                        if page.url in ["about:blank", ""]:
                            await page.goto("about:blank")
                            logger.debug("Navigated to about:blank to clear branding")
                except Exception as nav_err:
                    logger.debug(f"Could not navigate to about:blank: {nav_err}")

            llm = ChatOpenAI(
                model=NEBIUS_MODEL,
                api_key=nebius_api_key,
                base_url=NEBIUS_BASE_URL,
                temperature=0.3,
                top_p=0.85,
            )

            context_info = ""
            open_tabs = request.extension_context.get("openTabs", [])
            recent_history = request.extension_context.get("recentHistory", [])
            if open_tabs:
                tabs_str = "\n".join(
                    f"  - {tab.get('title', 'Unknown')}: {tab.get('url', '')}"
                    for tab in open_tabs[:10]
                )
                context_info += f"\nOpen tabs:\n{tabs_str}"
            if recent_history:
                history_str = "\n".join(
                    f"  - {h.get('title', 'Unknown')}: {h.get('url', '')}"
                    for h in recent_history[:10]
                )
                context_info += f"\nRecent history:\n{history_str}"

            full_task = request.task_description
            if context_info:
                full_task += f"\n\nContext from user's browser:{context_info}"

            agent = Agent(
                task=full_task,
                llm=llm,
                browser=browser,
                use_vision=False,  # Kimi K2 Thinking doesn't support vision
            )

            result = await agent.run()

            history: list[dict[str, Any]] = []
            if hasattr(result, "history") and result.history:
                for step in result.history:
                    history.append(
                        {
                            "type": getattr(step, "type", "action"),
                            "description": getattr(step, "description", str(step)),
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                        }
                    )

            # Stop recording and get path
            if recorder:
                recording_path, recording_duration = recorder.stop()

            return ExecuteResponse(
                success=result.is_done() if hasattr(result, "is_done") else True,
                output=result.final_result() if hasattr(result, "final_result") else str(result),
                history=history,
                recording_path=recording_path,
                recording_duration=recording_duration,
            )

        except Exception as exc:
            # Stop recording on error too
            if recorder:
                recording_path, recording_duration = recorder.stop()

            error_str = str(exc).lower()
            auth_keywords = [
                "authentication",
                "login",
                "sign in",
                "signin",
                "2fa",
                "verify",
                "captcha",
                "session expired",
            ]
            if any(kw in error_str for kw in auth_keywords):
                return ExecuteResponse(
                    success=False,
                    needs_reauth=True,
                    reason="session_binding_failed",
                    message="Session may have expired, 2FA required, or IP mismatch detected.",
                    recording_path=recording_path,
                    recording_duration=recording_duration,
                )

            logger.exception("Browser-service execution failed: %s", exc)
            return ExecuteResponse(
                success=False,
                reason="execution_failed",
                message=str(exc),
                recording_path=recording_path,
                recording_duration=recording_duration,
            )

        finally:
            if browser:
                try:
                    await browser.close()
                except Exception as close_error:
                    logger.warning("Failed to close browser: %s", close_error)
            if storage_state_path and os.path.exists(storage_state_path):
                try:
                    os.unlink(storage_state_path)
                except Exception as cleanup_error:
                    logger.warning("Failed to clean up storage_state file: %s", cleanup_error)
