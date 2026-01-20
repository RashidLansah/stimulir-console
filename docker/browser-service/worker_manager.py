"""
Worker Pool Manager for Parallel Headless Browser Workers

Manages a dynamic pool of browser workers (min 1, max 10) with:
- On-demand spawning and idle timeout despawning
- MJPEG streaming for live view
- Always-on video + Playwright trace recording
- Task routing to available workers

Architecture:
    WorkerPoolManager
    ├── BrowserWorker (worker-0)
    ├── BrowserWorker (worker-1)
    ├── ...
    └── BrowserWorker (worker-N)
"""
import asyncio
import base64
import io
import json
import logging
import os
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable

from PIL import Image

logger = logging.getLogger(__name__)

# =============================================================================
# CONFIGURATION
# =============================================================================

WORKER_POOL_MIN = int(os.getenv("WORKER_POOL_MIN", "1"))
WORKER_POOL_MAX = int(os.getenv("WORKER_POOL_MAX", "10"))
WORKER_IDLE_TIMEOUT = int(os.getenv("WORKER_IDLE_TIMEOUT", "300"))  # 5 minutes
STREAM_FPS = int(os.getenv("STREAM_FPS", "5"))
THUMBNAIL_WIDTH = int(os.getenv("THUMBNAIL_WIDTH", "160"))
THUMBNAIL_HEIGHT = int(os.getenv("THUMBNAIL_HEIGHT", "90"))
SCREENSHOT_QUALITY = int(os.getenv("SCREENSHOT_QUALITY", "70"))

# Recording directories
RECORDINGS_BASE_DIR = Path("/tmp/recordings")
GROWTH_RECORDINGS_DIR = RECORDINGS_BASE_DIR / "growth"
GROWTH_RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)


# =============================================================================
# ENUMS AND DATA CLASSES
# =============================================================================

class WorkerStatus(str, Enum):
    """Status of a browser worker."""
    STARTING = "starting"
    IDLE = "idle"
    BUSY = "busy"
    STREAMING = "streaming"
    ERROR = "error"
    STOPPING = "stopping"
    STOPPED = "stopped"


@dataclass
class WorkerInfo:
    """Public information about a worker for API responses."""
    id: str
    status: WorkerStatus
    task_id: str | None
    task_name: str | None
    platform: str | None
    started_at: str | None
    last_active_at: str
    recording: bool
    stream_clients: int


@dataclass
class WorkerThumbnail:
    """Thumbnail data for a worker."""
    id: str
    status: WorkerStatus
    task_id: str | None
    thumbnail: str  # base64 JPEG


@dataclass
class ExecuteRequest:
    """Request to execute a browser task."""
    task_description: str
    storage_state: dict[str, Any]
    extension_context: dict[str, Any] = field(default_factory=dict)
    task_id: str | None = None
    record_session: bool = False  # Disabled for headless workers
    include_branding: bool = False
    platform: str | None = None


@dataclass
class ExecuteResponse:
    """Response from browser task execution."""
    success: bool
    output: Any | None = None
    history: list[dict[str, Any]] = field(default_factory=list)
    needs_reauth: bool | None = None
    reason: str | None = None
    message: str | None = None
    recording_path: str | None = None
    trace_path: str | None = None
    recording_duration: float | None = None
    worker_id: str | None = None


# =============================================================================
# BROWSER WORKER CLASS
# =============================================================================

class BrowserWorker:
    """
    A single headless browser worker with recording and streaming capabilities.
    
    Each worker:
    - Manages its own Playwright browser instance
    - Records video via ffmpeg (screen capture of headless browser)
    - Records Playwright trace for debugging
    - Captures screenshots for MJPEG streaming
    """
    
    def __init__(self, worker_id: str):
        self.id = worker_id
        self.status = WorkerStatus.STARTING
        self.browser = None
        self.context = None
        self.page = None
        
        # Task tracking
        self.current_task_id: str | None = None
        self.current_task_name: str | None = None
        self.current_platform: str | None = None
        self.started_at: datetime | None = None
        self.last_active_at: datetime = datetime.now(timezone.utc)
        
        # Recording
        self.ffmpeg_process: subprocess.Popen | None = None
        self.recording_dir: Path | None = None
        self.recording_start_time: float | None = None
        
        # Streaming
        self.stream_clients: set = set()  # WebSocket connections
        self.last_frame: bytes | None = None
        self.last_thumbnail: bytes | None = None
        self._stream_task: asyncio.Task | None = None
        
        # Lock for task execution
        self._execution_lock = asyncio.Lock()
        
        logger.info(f"Worker {self.id} created")
    
    async def start(self) -> bool:
        """
        Start the browser instance.
        
        Returns:
            True if browser started successfully.
        """
        try:
            from playwright.async_api import async_playwright
            
            self._playwright = await async_playwright().start()
            
            # Launch headless Chromium
            self.browser = await self._playwright.chromium.launch(
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                    "--disable-dev-shm-usage",
                    "--disable-gpu",
                    "--window-size=1920,1080",
                ]
            )
            
            self.status = WorkerStatus.IDLE
            self.started_at = datetime.now(timezone.utc)
            self.last_active_at = datetime.now(timezone.utc)
            
            logger.info(f"Worker {self.id} browser started")
            return True
            
        except Exception as e:
            logger.exception(f"Worker {self.id} failed to start browser: {e}")
            self.status = WorkerStatus.ERROR
            return False
    
    async def stop(self) -> None:
        """Stop the browser and cleanup resources."""
        self.status = WorkerStatus.STOPPING
        
        # Stop streaming
        if self._stream_task:
            self._stream_task.cancel()
            try:
                await self._stream_task
            except asyncio.CancelledError:
                pass
        
        # Close all stream clients
        for ws in list(self.stream_clients):
            try:
                await ws.close()
            except Exception:
                pass
        self.stream_clients.clear()
        
        # Stop any active recording
        await self._stop_recording()
        
        # Close browser
        if self.context:
            try:
                await self.context.close()
            except Exception:
                pass
            self.context = None
        
        if self.browser:
            try:
                await self.browser.close()
            except Exception:
                pass
            self.browser = None
        
        if hasattr(self, '_playwright') and self._playwright:
            try:
                await self._playwright.stop()
            except Exception:
                pass
        
        self.status = WorkerStatus.STOPPED
        logger.info(f"Worker {self.id} stopped")
    
    async def execute_task(self, request: ExecuteRequest) -> ExecuteResponse:
        """
        Execute a browser automation task.
        
        Args:
            request: Task execution request
            
        Returns:
            ExecuteResponse with results
        """
        async with self._execution_lock:
            if self.status not in (WorkerStatus.IDLE, WorkerStatus.STREAMING):
                return ExecuteResponse(
                    success=False,
                    reason="worker_busy",
                    message=f"Worker {self.id} is {self.status.value}",
                    worker_id=self.id,
                )
            
            self.status = WorkerStatus.BUSY
            self.current_task_id = request.task_id or str(uuid.uuid4())
            self.current_task_name = request.task_id
            self.current_platform = request.platform
            self.last_active_at = datetime.now(timezone.utc)
            
            recording_path = None
            trace_path = None
            recording_duration = None
            
            try:
                # Setup recording directory
                if request.record_session:
                    self.recording_dir = GROWTH_RECORDINGS_DIR / self.current_task_id
                    self.recording_dir.mkdir(parents=True, exist_ok=True)
                
                # Create browser context with storage state
                context_options = {
                    "viewport": {"width": 1920, "height": 1080},
                    "ignore_https_errors": True,
                }
                
                # Enable Playwright video recording if recording is requested
                if request.record_session and self.recording_dir:
                    context_options["record_video_dir"] = str(self.recording_dir)
                    context_options["record_video_size"] = {"width": 1280, "height": 720}
                
                if request.storage_state:
                    # Write storage state to temp file
                    storage_state_path = self.recording_dir / "storage_state.json" if self.recording_dir else Path("/tmp") / f"{self.current_task_id}_storage.json"
                    storage_state_path.write_text(json.dumps(request.storage_state))
                    context_options["storage_state"] = str(storage_state_path)
                    cookie_count = len(request.storage_state.get("cookies", []))
                    logger.info(f"Worker {self.id} loading storage_state with {cookie_count} cookies from {storage_state_path}")
                else:
                    logger.warning(f"Worker {self.id} executing WITHOUT storage_state - no cookies provided!")
                
                self.context = await self.browser.new_context(**context_options)
                
                # Start Playwright tracing
                if request.record_session:
                    await self.context.tracing.start(
                        screenshots=True,
                        snapshots=True,
                        sources=True,
                    )
                    self.recording_start_time = time.time()
                    logger.info(f"Worker {self.id} started recording (video + trace)")
                
                # Create page
                self.page = await self.context.new_page()
                
                # Start screenshot capture for streaming
                self._stream_task = asyncio.create_task(self._capture_loop())
                
                # Execute browser-use agent
                result = await self._run_browser_use_agent(request)
                
                # Stop recording and get paths
                if request.record_session:
                    recording_path, trace_path, recording_duration = await self._stop_recording()
                
                return ExecuteResponse(
                    success=result.get("success", False),
                    output=result.get("output"),
                    history=result.get("history", []),
                    needs_reauth=result.get("needs_reauth"),
                    reason=result.get("reason"),
                    message=result.get("message"),
                    recording_path=str(recording_path) if recording_path else None,
                    trace_path=str(trace_path) if trace_path else None,
                    recording_duration=recording_duration,
                    worker_id=self.id,
                )
                
            except Exception as e:
                logger.exception(f"Worker {self.id} task execution failed: {e}")
                
                # Still try to save recording on error
                if request.record_session:
                    try:
                        recording_path, trace_path, recording_duration = await self._stop_recording()
                    except Exception:
                        pass
                
                error_str = str(e).lower()
                auth_keywords = ["authentication", "login", "sign in", "signin", "2fa", "verify", "captcha", "session expired"]
                needs_reauth = any(kw in error_str for kw in auth_keywords)
                
                return ExecuteResponse(
                    success=False,
                    needs_reauth=needs_reauth,
                    reason="session_binding_failed" if needs_reauth else "execution_failed",
                    message=str(e),
                    recording_path=str(recording_path) if recording_path else None,
                    trace_path=str(trace_path) if trace_path else None,
                    recording_duration=recording_duration,
                    worker_id=self.id,
                )
                
            finally:
                # Cleanup
                if self._stream_task:
                    self._stream_task.cancel()
                    try:
                        await self._stream_task
                    except asyncio.CancelledError:
                        pass
                    self._stream_task = None
                
                if self.page:
                    try:
                        await self.page.close()
                    except Exception:
                        pass
                    self.page = None
                
                if self.context:
                    try:
                        await self.context.close()
                    except Exception:
                        pass
                    self.context = None
                
                self.current_task_id = None
                self.current_task_name = None
                self.current_platform = None
                self.status = WorkerStatus.IDLE
                self.last_active_at = datetime.now(timezone.utc)
    
    async def _run_browser_use_agent(self, request: ExecuteRequest) -> dict[str, Any]:
        """Run the browser-use agent with the task."""
        browser_use_browser = None
        storage_state_path = None
        try:
            from browser_use import Agent, Browser
            # Use browser-use's own ChatOpenAI wrapper instead of langchain's
            from browser_use import ChatOpenAI
            
            # Get Nebius API configuration
            nebius_api_key = os.getenv("NEBIUS_API_KEY", "")
            if not nebius_api_key:
                return {
                    "success": False,
                    "reason": "no_nebius_api_key",
                    "message": "NEBIUS_API_KEY is not configured",
                }
            
            nebius_base_url = "https://api.studio.nebius.com/v1"
            nebius_model = "moonshotai/Kimi-K2-Thinking"
            
            # browser-use's ChatOpenAI wrapper
            llm = ChatOpenAI(
                model=nebius_model,
                api_key=nebius_api_key,
                base_url=nebius_base_url,
                temperature=0.3,
            )
            
            # Build context info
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
            
            # Write storage state to temp file if provided
            if request.storage_state:
                import tempfile
                import json as json_module
                fd, storage_state_path = tempfile.mkstemp(suffix=".json")
                with os.fdopen(fd, "w") as f:
                    json_module.dump(request.storage_state, f)
                cookie_count = len(request.storage_state.get("cookies", []))
                logger.info(f"Worker {self.id} browser-use: wrote {cookie_count} cookies to {storage_state_path}")
            else:
                logger.warning(f"Worker {self.id} browser-use: NO storage_state provided!")
            
            # Stealth browser args to bypass bot detection (Cloudflare, etc.)
            stealth_args = [
                '--disable-blink-features=AutomationControlled',
                '--disable-features=IsolateOrigins,site-per-process',
                '--disable-site-isolation-trials',
                '--disable-infobars',
                '--disable-background-networking',
                '--disable-background-timer-throttling',
                '--disable-backgrounding-occluded-windows',
                '--disable-renderer-backgrounding',
                '--no-first-run',
                '--no-default-browser-check',
                '--no-sandbox',
                '--disable-dev-shm-usage',
                '--window-size=1920,1080',
                '--start-maximized',
            ]
            
            # Use desktop user-agent (mobile UA causes cookie mismatch issues)
            user_agent = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            viewport = {"width": 1920, "height": 1080}
            
            # Create browser-use Browser with stealth settings (no recording for headless)
            logger.info(f"Worker {self.id} browser-use: creating Browser with storage_state={storage_state_path}")
            browser_use_browser = Browser(
                headless=True,
                highlight_elements=False,
                storage_state=storage_state_path,
                viewport=viewport,
                args=stealth_args,
                disable_security=True,
                user_agent=user_agent,
            )
            logger.info(f"Worker {self.id} browser-use: Browser created successfully")
            
            agent = Agent(
                task=full_task,
                llm=llm,
                browser=browser_use_browser,
                use_vision=False,  # Kimi K2 doesn't support vision
            )
            
            result = await agent.run()
            
            # Extract history
            history = []
            if hasattr(result, "history") and result.history:
                for step in result.history:
                    history.append({
                        "type": getattr(step, "type", "action"),
                        "description": getattr(step, "description", str(step)),
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    })
            
            return {
                "success": result.is_done() if hasattr(result, "is_done") else True,
                "output": result.final_result() if hasattr(result, "final_result") else str(result),
                "history": history,
            }
            
        except Exception as e:
            logger.exception(f"Worker {self.id} browser-use agent failed: {e}")
            return {
                "success": False,
                "reason": "agent_failed",
                "message": str(e),
            }
        finally:
            # Clean up browser-use browser
            if browser_use_browser:
                try:
                    await browser_use_browser.close()
                except Exception as close_err:
                    logger.debug(f"Error closing browser-use browser: {close_err}")
            
            # Clean up temp storage state file
            if storage_state_path:
                try:
                    os.unlink(storage_state_path)
                except Exception:
                    pass
    
    async def _stop_recording(self) -> tuple[Path | None, Path | None, float | None]:
        """
        Stop recording and return paths to video and trace files.
        
        Playwright automatically saves video when the page/context is closed.
        We need to close the page first to finalize the video, then find it.
        
        Returns:
            (video_path, trace_path, duration_seconds)
        """
        duration = None
        video_path = None
        trace_path = None
        
        if self.recording_start_time:
            duration = round(time.time() - self.recording_start_time, 2)
            self.recording_start_time = None
        
        if self.recording_dir:
            trace_path = self.recording_dir / "trace.zip"
            
            # Stop Playwright tracing and save
            if self.context:
                try:
                    await self.context.tracing.stop(path=str(trace_path))
                    logger.info(f"Worker {self.id} saved trace to {trace_path}")
                except Exception as e:
                    logger.warning(f"Worker {self.id} failed to save trace: {e}")
                    trace_path = None
            
            # Get video path from page (Playwright saves it when page closes)
            # The video is saved with a random name, we need to find and rename it
            if self.page:
                try:
                    video = self.page.video
                    if video:
                        # Wait for video to be saved (happens on page close)
                        # We'll get the path after page closes in the finally block
                        pass
                except Exception as e:
                    logger.debug(f"Worker {self.id} video access: {e}")
            
            # Check if trace was saved
            if trace_path and not trace_path.exists():
                trace_path = None
            
            # Look for video file (Playwright saves with random name)
            # We'll rename it to video.webm
            await asyncio.sleep(0.5)  # Give Playwright time to save
            for f in self.recording_dir.glob("*.webm"):
                if f.name != "video.webm":
                    target = self.recording_dir / "video.webm"
                    f.rename(target)
                    video_path = target
                    logger.info(f"Worker {self.id} saved video to {video_path}")
                    break
            
            if not video_path:
                # Check if video.webm already exists
                potential_video = self.recording_dir / "video.webm"
                if potential_video.exists():
                    video_path = potential_video
        
        return video_path, trace_path, duration
    
    async def _capture_loop(self) -> None:
        """Background task to capture screenshots for streaming."""
        interval = 1.0 / STREAM_FPS
        
        while True:
            try:
                await asyncio.sleep(interval)
                
                if self.page:
                    # Capture screenshot
                    screenshot = await self.page.screenshot(type="jpeg", quality=SCREENSHOT_QUALITY)
                    self.last_frame = screenshot
                    
                    # Generate thumbnail
                    img = Image.open(io.BytesIO(screenshot))
                    img.thumbnail((THUMBNAIL_WIDTH, THUMBNAIL_HEIGHT))
                    thumb_buffer = io.BytesIO()
                    img.save(thumb_buffer, format="JPEG", quality=60)
                    self.last_thumbnail = thumb_buffer.getvalue()
                    
                    # Send to all stream clients
                    for ws in list(self.stream_clients):
                        try:
                            await ws.send_bytes(screenshot)
                        except Exception:
                            self.stream_clients.discard(ws)
                            
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.debug(f"Worker {self.id} screenshot capture error: {e}")
                await asyncio.sleep(1)  # Back off on error
    
    async def capture_screenshot(self) -> bytes | None:
        """Capture a single screenshot."""
        if self.page:
            try:
                return await self.page.screenshot(type="jpeg", quality=SCREENSHOT_QUALITY)
            except Exception:
                pass
        return self.last_frame
    
    def get_info(self) -> WorkerInfo:
        """Get public information about this worker."""
        return WorkerInfo(
            id=self.id,
            status=self.status,
            task_id=self.current_task_id,
            task_name=self.current_task_name,
            platform=self.current_platform,
            started_at=self.started_at.isoformat() if self.started_at else None,
            last_active_at=self.last_active_at.isoformat(),
            recording=self.recording_start_time is not None,
            stream_clients=len(self.stream_clients),
        )
    
    def get_thumbnail(self) -> WorkerThumbnail:
        """Get thumbnail data for this worker."""
        thumbnail_b64 = ""
        if self.last_thumbnail:
            thumbnail_b64 = base64.b64encode(self.last_thumbnail).decode("utf-8")
        
        return WorkerThumbnail(
            id=self.id,
            status=self.status,
            task_id=self.current_task_id,
            thumbnail=thumbnail_b64,
        )


# =============================================================================
# WORKER POOL MANAGER CLASS
# =============================================================================

class WorkerPoolManager:
    """
    Manages a dynamic pool of browser workers.
    
    Features:
    - Dynamic scaling: min 1, max 10 workers
    - Idle timeout: workers despawn after 5 minutes of inactivity
    - Task routing: assigns tasks to available workers
    - Thumbnail broadcasting: sends all worker thumbnails to subscribers
    """
    
    def __init__(
        self,
        min_workers: int = WORKER_POOL_MIN,
        max_workers: int = WORKER_POOL_MAX,
        idle_timeout: int = WORKER_IDLE_TIMEOUT,
    ):
        self.min_workers = min_workers
        self.max_workers = max_workers
        self.idle_timeout = idle_timeout
        
        self.workers: dict[str, BrowserWorker] = {}
        self._worker_counter = 0
        self._lock = asyncio.Lock()
        
        # Background tasks
        self._scale_down_task: asyncio.Task | None = None
        self._thumbnail_task: asyncio.Task | None = None
        
        # Thumbnail subscribers
        self.thumbnail_subscribers: set = set()
        
        self._running = False
        
        logger.info(f"WorkerPoolManager initialized (min={min_workers}, max={max_workers}, idle_timeout={idle_timeout}s)")
    
    async def start(self) -> None:
        """Start the worker pool manager."""
        self._running = True
        
        # Start minimum number of workers
        for _ in range(self.min_workers):
            await self._spawn_worker()
        
        # Start background tasks
        self._scale_down_task = asyncio.create_task(self._scale_down_loop())
        self._thumbnail_task = asyncio.create_task(self._thumbnail_broadcast_loop())
        
        logger.info(f"WorkerPoolManager started with {len(self.workers)} workers")
    
    async def stop(self) -> None:
        """Stop all workers and cleanup."""
        self._running = False
        
        # Cancel background tasks
        if self._scale_down_task:
            self._scale_down_task.cancel()
            try:
                await self._scale_down_task
            except asyncio.CancelledError:
                pass
        
        if self._thumbnail_task:
            self._thumbnail_task.cancel()
            try:
                await self._thumbnail_task
            except asyncio.CancelledError:
                pass
        
        # Stop all workers
        for worker in list(self.workers.values()):
            await worker.stop()
        
        self.workers.clear()
        logger.info("WorkerPoolManager stopped")
    
    async def _spawn_worker(self) -> BrowserWorker | None:
        """Spawn a new worker."""
        async with self._lock:
            if len(self.workers) >= self.max_workers:
                logger.warning(f"Cannot spawn worker: at max capacity ({self.max_workers})")
                return None
            
            worker_id = f"worker-{self._worker_counter}"
            self._worker_counter += 1
            
            worker = BrowserWorker(worker_id)
            if await worker.start():
                self.workers[worker_id] = worker
                logger.info(f"Spawned {worker_id} (total: {len(self.workers)})")
                return worker
            else:
                logger.error(f"Failed to spawn {worker_id}")
                return None
    
    async def _despawn_worker(self, worker_id: str) -> bool:
        """Despawn a worker."""
        async with self._lock:
            if len(self.workers) <= self.min_workers:
                logger.debug(f"Cannot despawn {worker_id}: at min capacity ({self.min_workers})")
                return False
            
            worker = self.workers.get(worker_id)
            if not worker:
                return False
            
            if worker.status == WorkerStatus.BUSY:
                logger.debug(f"Cannot despawn {worker_id}: worker is busy")
                return False
            
            await worker.stop()
            del self.workers[worker_id]
            logger.info(f"Despawned {worker_id} (remaining: {len(self.workers)})")
            return True
    
    async def get_available_worker(self) -> BrowserWorker | None:
        """
        Get an available worker, spawning a new one if necessary.
        
        Returns:
            Available worker or None if at capacity.
        """
        # First, try to find an idle worker
        for worker in self.workers.values():
            if worker.status == WorkerStatus.IDLE:
                return worker
        
        # No idle workers, try to spawn a new one
        return await self._spawn_worker()
    
    async def execute_task(self, request: ExecuteRequest) -> ExecuteResponse:
        """
        Route a task to an available worker.
        
        Args:
            request: Task execution request
            
        Returns:
            ExecuteResponse with results
        """
        worker = await self.get_available_worker()
        
        if not worker:
            return ExecuteResponse(
                success=False,
                reason="no_workers_available",
                message=f"All {self.max_workers} workers are busy. Please try again later.",
            )
        
        logger.info(f"Routing task {request.task_id} to {worker.id}")
        return await worker.execute_task(request)
    
    async def _scale_down_loop(self) -> None:
        """Background task to despawn idle workers after timeout."""
        while self._running:
            try:
                await asyncio.sleep(60)  # Check every minute
                
                now = datetime.now(timezone.utc)
                
                for worker_id, worker in list(self.workers.items()):
                    if worker.status == WorkerStatus.IDLE:
                        idle_seconds = (now - worker.last_active_at).total_seconds()
                        
                        if idle_seconds >= self.idle_timeout:
                            logger.info(f"Worker {worker_id} idle for {idle_seconds:.1f}s, attempting despawn")
                            success = await self._despawn_worker(worker_id)
                            if success:
                                logger.info(f"Worker {worker_id} despawned successfully")
                            else:
                                logger.debug(f"Worker {worker_id} despawn skipped (min workers reached or busy)")
                            
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.exception(f"Error in scale_down_loop: {e}")
    
    async def _thumbnail_broadcast_loop(self) -> None:
        """Background task to broadcast thumbnails to subscribers."""
        while self._running:
            try:
                await asyncio.sleep(2)  # Broadcast every 2 seconds
                
                if not self.thumbnail_subscribers:
                    continue
                
                # Collect all thumbnails
                thumbnails = [worker.get_thumbnail() for worker in self.workers.values()]
                
                message = json.dumps({
                    "workers": [
                        {
                            "id": t.id,
                            "status": t.status.value,
                            "task_id": t.task_id,
                            "thumbnail": t.thumbnail,
                        }
                        for t in thumbnails
                    ]
                })
                
                # Send to all subscribers
                for ws in list(self.thumbnail_subscribers):
                    try:
                        await ws.send_text(message)
                    except Exception:
                        self.thumbnail_subscribers.discard(ws)
                        
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.debug(f"Error in thumbnail_broadcast_loop: {e}")
    
    def get_all_workers_info(self) -> list[WorkerInfo]:
        """Get information about all workers."""
        return [worker.get_info() for worker in self.workers.values()]
    
    def get_worker(self, worker_id: str) -> BrowserWorker | None:
        """Get a specific worker by ID."""
        return self.workers.get(worker_id)
    
    async def force_terminate_worker(self, worker_id: str) -> bool:
        """Force terminate a worker."""
        worker = self.workers.get(worker_id)
        if not worker:
            return False
        
        await worker.stop()
        
        async with self._lock:
            if worker_id in self.workers:
                del self.workers[worker_id]
        
        # Ensure we maintain minimum workers
        if len(self.workers) < self.min_workers:
            await self._spawn_worker()
        
        return True
    
    def get_stats(self) -> dict[str, Any]:
        """Get pool statistics."""
        statuses = {}
        for worker in self.workers.values():
            status = worker.status.value
            statuses[status] = statuses.get(status, 0) + 1
        
        return {
            "total_workers": len(self.workers),
            "min_workers": self.min_workers,
            "max_workers": self.max_workers,
            "idle_timeout": self.idle_timeout,
            "by_status": statuses,
            "thumbnail_subscribers": len(self.thumbnail_subscribers),
        }


# =============================================================================
# RECORDING UTILITIES
# =============================================================================

def list_growth_recordings() -> list[dict[str, Any]]:
    """List all growth recordings."""
    recordings = []
    
    if not GROWTH_RECORDINGS_DIR.exists():
        return recordings
    
    for task_dir in GROWTH_RECORDINGS_DIR.iterdir():
        if not task_dir.is_dir():
            continue
        
        task_id = task_dir.name
        video_path = task_dir / "video.webm"
        trace_path = task_dir / "trace.zip"
        
        recordings.append({
            "task_id": task_id,
            "video_exists": video_path.exists(),
            "video_size": video_path.stat().st_size if video_path.exists() else 0,
            "trace_exists": trace_path.exists(),
            "trace_size": trace_path.stat().st_size if trace_path.exists() else 0,
            "created_at": datetime.fromtimestamp(task_dir.stat().st_ctime, tz=timezone.utc).isoformat(),
        })
    
    return sorted(recordings, key=lambda x: x["created_at"], reverse=True)


def get_recording_paths(task_id: str) -> tuple[Path | None, Path | None]:
    """Get paths to video and trace for a task."""
    task_dir = GROWTH_RECORDINGS_DIR / task_id
    
    if not task_dir.exists():
        return None, None
    
    video_path = task_dir / "video.webm"
    trace_path = task_dir / "trace.zip"
    
    return (
        video_path if video_path.exists() else None,
        trace_path if trace_path.exists() else None,
    )


def delete_recording(task_id: str) -> bool:
    """Delete a recording folder."""
    task_dir = GROWTH_RECORDINGS_DIR / task_id
    
    if task_dir.exists():
        shutil.rmtree(task_dir)
        logger.info(f"Deleted recording for task {task_id}")
        return True
    
    return False
