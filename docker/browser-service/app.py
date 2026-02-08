"""
Browser-Service API

Runs browser-use inside the browser-service container.
Supports two modes:
1. Single-worker mode (legacy): Uses noVNC for live view, single execution lock
2. Multi-worker mode (growth): Dynamic pool of headless workers with MJPEG streaming

Features:
- Session recording via ffmpeg/Playwright tracing
- Recordings stored in /tmp/recordings/{task_id}.webm (single) or /tmp/recordings/growth/{task_id}/ (multi)
- WebSocket streaming for live view (multi-worker mode)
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

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

# =============================================================================
# NEBIUS AI STUDIO CONFIGURATION (Multi-Model Support)
# =============================================================================

NEBIUS_BASE_URL = "https://api.studio.nebius.com/v1"

# Available models via Nebius AI Studio API (api.studio.nebius.com)
NEBIUS_MODELS = {
    "minimax-m2.1": "MiniMaxAI/MiniMax-M2.1",            # Primary: Fast, efficient
    "kimi-k2": "moonshotai/Kimi-K2-Thinking",            # Deep reasoning
    "glm-4.7": "zai-org/GLM-4.7-FP8",                    # Alternative
}

# Default model for agent tasks
DEFAULT_MODEL_KEY = "minimax-m2.1"

def get_model_id(model_key: str = None) -> str:
    """Get full model ID from model key. Returns default if key not found."""
    if model_key is None:
        return NEBIUS_MODELS[DEFAULT_MODEL_KEY]
    return NEBIUS_MODELS.get(model_key, NEBIUS_MODELS[DEFAULT_MODEL_KEY])

# Recording configuration (single-worker mode)
RECORDINGS_DIR = Path("/tmp/recordings")
RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)

# Mode detection
HEADLESS_MODE = os.getenv("HEADLESS", "false").lower() == "true"
ENABLE_WORKER_POOL = os.getenv("ENABLE_WORKER_POOL", "true").lower() == "true"

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Browser-Use Service", version="2.0.0")

# Add CORS middleware to allow frontend WebSocket connections
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allow all origins for dev
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Single-worker mode globals (legacy)
_execution_lock = asyncio.Lock()
_BROWSER_USE_BRANDING_PATCHED = False

# Multi-worker mode globals
_pool_manager = None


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


# =============================================================================
# PYDANTIC MODELS
# =============================================================================

class ExecuteRequest(BaseModel):
    task_description: str
    storage_state: dict[str, Any]
    extension_context: dict[str, Any] = {}
    task_id: str | None = None  # Optional task ID for recording filename
    record_session: bool = True  # Whether to record the session
    include_branding: bool = True  # Whether to show browser-use branding overlays
    platform: str | None = None  # Platform hint (reddit, hackernews, etc.)
    model: str | None = None  # Model key: minimax-m2.1 (default), kimi-k2, glm-4.7


class ExecuteResponse(BaseModel):
    success: bool
    output: Any | None = None
    history: list[dict[str, Any]] = []
    needs_reauth: bool | None = None
    reason: str | None = None
    message: str | None = None
    recording_path: str | None = None  # Path to recording file in container
    trace_path: str | None = None  # Path to Playwright trace (multi-worker mode)
    recording_duration: float | None = None  # Duration in seconds
    worker_id: str | None = None  # Worker that executed the task (multi-worker mode)


class WorkerInfoResponse(BaseModel):
    id: str
    status: str
    task_id: str | None
    task_name: str | None
    platform: str | None
    started_at: str | None
    last_active_at: str
    recording: bool
    stream_clients: int


class WorkerListResponse(BaseModel):
    workers: list[WorkerInfoResponse]
    pool_stats: dict[str, Any]


class RecordingInfo(BaseModel):
    task_id: str
    video_exists: bool
    video_size: int
    trace_exists: bool
    trace_size: int
    created_at: str


# =============================================================================
# CODE EXECUTION MODELS
# =============================================================================

class CodeExecuteRequest(BaseModel):
    code: str
    language: str = "python"  # python, javascript, shell
    show_in_terminal: bool = True  # Display in terminal window
    timeout: float = 60.0  # Timeout in seconds
    model: str | None = None  # Model for code generation (if generating)


class CodeGenerateRequest(BaseModel):
    prompt: str  # Natural language prompt
    language: str = "python"  # Target language
    execute: bool = True  # Execute after generation
    show_in_terminal: bool = True
    timeout: float = 60.0
    model: str | None = None  # Model key: minimax-m2.1, kimi-k2, glm-4.7
    # File content for analysis (from attachments)
    file_content: str | None = None
    file_name: str | None = None


class CodeExecuteResponse(BaseModel):
    success: bool
    output: str | None = None
    error: str | None = None
    exit_code: int = 0
    language: str = "python"
    duration_ms: int | None = None
    execution_id: str | None = None
    generated_code: str | None = None  # If code was generated
    model_used: str | None = None  # Model used for generation


# =============================================================================
# SINGLE-WORKER MODE (LEGACY) - Screen Recording
# =============================================================================

class ScreenRecorder:
    """Records the X11 display using ffmpeg (for single-worker mode with noVNC)."""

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


# =============================================================================
# STARTUP / SHUTDOWN
# =============================================================================

@app.on_event("startup")
async def startup_event():
    """Initialize the service based on mode."""
    global _pool_manager
    
    # Pre-apply branding patches
    disable_browser_use_branding()
    
    if ENABLE_WORKER_POOL:
        # Multi-worker mode: Initialize worker pool
        from worker_manager import WorkerPoolManager
        
        _pool_manager = WorkerPoolManager()
        await _pool_manager.start()
        logger.info("Browser-service started in MULTI-WORKER mode with worker pool")
    else:
        # Single-worker mode: Legacy behavior
        logger.info("Browser-service started in SINGLE-WORKER mode (legacy)")


@app.on_event("shutdown")
async def shutdown_event():
    """Cleanup on shutdown."""
    global _pool_manager
    
    if _pool_manager:
        await _pool_manager.stop()
        _pool_manager = None


# =============================================================================
# HEALTH & STATUS ENDPOINTS
# =============================================================================

@app.get("/health")
async def health() -> dict[str, Any]:
    """Health check endpoint."""
    return {
        "ok": True,
        "mode": "multi-worker" if _pool_manager else "single-worker",
        "headless": HEADLESS_MODE,
    }


@app.get("/status")
async def status() -> dict[str, Any]:
    """Get service status."""
    if _pool_manager:
        return {
            "mode": "multi-worker",
            "pool_stats": _pool_manager.get_stats(),
            "workers": [w.get_info().__dict__ for w in _pool_manager.workers.values()],
        }
    else:
        return {
            "mode": "single-worker",
            "locked": _execution_lock.locked(),
        }


# =============================================================================
# WORKER POOL ENDPOINTS (Multi-worker mode)
# =============================================================================

@app.get("/workers", response_model=WorkerListResponse)
async def list_workers() -> WorkerListResponse:
    """List all workers and their status."""
    if not _pool_manager:
        raise HTTPException(status_code=400, detail="Worker pool not enabled")
    
    workers = []
    for w in _pool_manager.workers.values():
        info = w.get_info()
        workers.append(WorkerInfoResponse(
            id=info.id,
            status=info.status.value,
            task_id=info.task_id,
            task_name=info.task_name,
            platform=info.platform,
            started_at=info.started_at,
            last_active_at=info.last_active_at,
            recording=info.recording,
            stream_clients=info.stream_clients,
        ))
    
    return WorkerListResponse(
        workers=workers,
        pool_stats=_pool_manager.get_stats(),
    )


@app.get("/workers/{worker_id}")
async def get_worker(worker_id: str) -> WorkerInfoResponse:
    """Get details of a specific worker."""
    if not _pool_manager:
        raise HTTPException(status_code=400, detail="Worker pool not enabled")
    
    worker = _pool_manager.get_worker(worker_id)
    if not worker:
        raise HTTPException(status_code=404, detail=f"Worker {worker_id} not found")
    
    info = worker.get_info()
    return WorkerInfoResponse(
        id=info.id,
        status=info.status.value,
        task_id=info.task_id,
        task_name=info.task_name,
        platform=info.platform,
        started_at=info.started_at,
        last_active_at=info.last_active_at,
        recording=info.recording,
        stream_clients=info.stream_clients,
    )


@app.delete("/workers/{worker_id}")
async def terminate_worker(worker_id: str) -> dict[str, Any]:
    """Force terminate a worker."""
    if not _pool_manager:
        raise HTTPException(status_code=400, detail="Worker pool not enabled")
    
    success = await _pool_manager.force_terminate_worker(worker_id)
    if not success:
        raise HTTPException(status_code=404, detail=f"Worker {worker_id} not found")
    
    return {"terminated": True, "worker_id": worker_id}


# =============================================================================
# WEBSOCKET STREAMING ENDPOINTS (Multi-worker mode)
# =============================================================================

@app.websocket("/ws/workers/{worker_id}/stream")
async def worker_stream(websocket: WebSocket, worker_id: str):
    """WebSocket endpoint for MJPEG streaming from a specific worker."""
    if not _pool_manager:
        await websocket.close(code=4000, reason="Worker pool not enabled")
        return
    
    worker = _pool_manager.get_worker(worker_id)
    if not worker:
        await websocket.close(code=4004, reason=f"Worker {worker_id} not found")
        return
    
    await websocket.accept()
    worker.stream_clients.add(websocket)
    logger.info(f"Client connected to {worker_id} stream (total: {len(worker.stream_clients)})")
    
    try:
        # Send last frame immediately if available
        if worker.last_frame:
            await websocket.send_bytes(worker.last_frame)
        
        # Keep connection alive
        while True:
            # Wait for client messages (ping/pong or close)
            try:
                await asyncio.wait_for(websocket.receive_text(), timeout=30)
            except asyncio.TimeoutError:
                # Send ping
                await websocket.send_text("ping")
                
    except WebSocketDisconnect:
        pass
    finally:
        worker.stream_clients.discard(websocket)
        logger.info(f"Client disconnected from {worker_id} stream (remaining: {len(worker.stream_clients)})")


@app.websocket("/ws/workers/thumbnails")
async def thumbnails_stream(websocket: WebSocket):
    """WebSocket endpoint for thumbnail stream of all workers."""
    if not _pool_manager:
        await websocket.close(code=4000, reason="Worker pool not enabled")
        return
    
    await websocket.accept()
    _pool_manager.thumbnail_subscribers.add(websocket)
    logger.info(f"Thumbnail subscriber connected (total: {len(_pool_manager.thumbnail_subscribers)})")
    
    try:
        # Keep connection alive
        while True:
            try:
                await asyncio.wait_for(websocket.receive_text(), timeout=30)
            except asyncio.TimeoutError:
                await websocket.send_text("ping")
                
    except WebSocketDisconnect:
        pass
    finally:
        _pool_manager.thumbnail_subscribers.discard(websocket)
        logger.info(f"Thumbnail subscriber disconnected (remaining: {len(_pool_manager.thumbnail_subscribers)})")


# =============================================================================
# RECORDING ENDPOINTS
# =============================================================================

@app.get("/recordings/{task_id}")
async def get_recording(task_id: str) -> FileResponse:
    """Download a session recording by task ID (single-worker mode)."""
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
    # Try single-worker path first
    recording_path = RECORDINGS_DIR / f"{task_id}.webm"
    if recording_path.exists():
        recording_path.unlink()
        return {"deleted": True, "task_id": task_id, "mode": "single-worker"}
    
    # Try multi-worker path
    if _pool_manager:
        from worker_manager import delete_recording
        if delete_recording(task_id):
            return {"deleted": True, "task_id": task_id, "mode": "multi-worker"}
    
    return {"deleted": False, "task_id": task_id, "reason": "not_found"}


@app.get("/recordings/growth")
async def list_growth_recordings() -> list[RecordingInfo]:
    """List all growth recordings (multi-worker mode)."""
    if not _pool_manager:
        return []
    
    from worker_manager import list_growth_recordings as list_recordings
    recordings = list_recordings()
    
    return [
        RecordingInfo(
            task_id=r["task_id"],
            video_exists=r["video_exists"],
            video_size=r["video_size"],
            trace_exists=r["trace_exists"],
            trace_size=r["trace_size"],
            created_at=r["created_at"],
        )
        for r in recordings
    ]


@app.get("/recordings/growth/{task_id}/video")
async def get_growth_video(task_id: str) -> FileResponse:
    """Download video recording for a growth task."""
    from worker_manager import get_recording_paths
    
    video_path, _ = get_recording_paths(task_id)
    if not video_path:
        raise HTTPException(status_code=404, detail="Video not found")
    
    return FileResponse(
        path=str(video_path),
        media_type="video/webm",
        filename=f"growth_{task_id}_video.webm",
    )


@app.get("/recordings/growth/{task_id}/trace")
async def get_growth_trace(task_id: str) -> FileResponse:
    """Download Playwright trace for a growth task."""
    from worker_manager import get_recording_paths
    
    _, trace_path = get_recording_paths(task_id)
    if not trace_path:
        raise HTTPException(status_code=404, detail="Trace not found")
    
    return FileResponse(
        path=str(trace_path),
        media_type="application/zip",
        filename=f"growth_{task_id}_trace.zip",
    )


@app.delete("/recordings/growth/{task_id}")
async def delete_growth_recording(task_id: str) -> dict[str, Any]:
    """Delete a growth recording (video + trace)."""
    from worker_manager import delete_recording

    success = delete_recording(task_id)
    return {"deleted": success, "task_id": task_id}


# =============================================================================
# CODE EXECUTION ENDPOINTS
# =============================================================================

@app.post("/code/execute", response_model=CodeExecuteResponse)
async def execute_code_endpoint(request: CodeExecuteRequest) -> CodeExecuteResponse:
    """
    Execute code and display in terminal.

    Supports Python, JavaScript, and shell commands.
    Output is captured and returned, also displayed in terminal if show_in_terminal=True.
    """
    from code_executor import execute_code

    logger.info(f"Code execute request: language={request.language}, show_terminal={request.show_in_terminal}")

    result = await execute_code(
        code=request.code,
        language=request.language,
        show_in_terminal=request.show_in_terminal,
        timeout=request.timeout,
    )

    return CodeExecuteResponse(
        success=result.success,
        output=result.output,
        error=result.error,
        exit_code=result.exit_code,
        language=result.language,
        duration_ms=result.duration_ms,
        execution_id=result.execution_id,
    )


@app.post("/code/generate", response_model=CodeExecuteResponse)
async def generate_code_endpoint(request: CodeGenerateRequest) -> CodeExecuteResponse:
    """
    Generate code from natural language prompt and optionally execute it.

    Uses LangChain ChatOpenAI with Nebius AI Studio API directly.
    """
    from code_executor import execute_code
    from langchain_openai import ChatOpenAI
    import time

    nebius_api_key = os.getenv("NEBIUS_API_KEY", "")
    if not nebius_api_key:
        return CodeExecuteResponse(
            success=False,
            error="NEBIUS_API_KEY not configured",
        )

    # Get model - use Nebius Studio API model IDs
    model_key = request.model or "minimax-m2.1"
    model_id = get_model_id(model_key)
    has_file = request.file_content is not None
    logger.info(f"Code generation with model: {model_id}, has_file={has_file}")

    start_time = time.time()

    try:
        # Use LangChain with Nebius Studio API
        llm = ChatOpenAI(
            model=model_id,
            base_url=NEBIUS_BASE_URL,
            api_key=nebius_api_key,
            temperature=0.1,
            max_tokens=4096,
        )

        # Build prompt
        language = request.language or "python"
        file_context = ""
        if request.file_content:
            file_label = f"File: {request.file_name}" if request.file_name else "Attached File"
            content = request.file_content[:50000]
            if len(request.file_content) > 50000:
                content += f"\n... [TRUNCATED]"
            file_context = f"\nDATA TO ANALYZE:\n{file_label}\n```\n{content}\n```\n"

        system_prompt = f"""You are a {language} code generator. Output ONLY executable {language} code.

RULES:
1. Output ONLY valid {language} code - NO explanations
2. NO markdown code fences
3. Include print() to show results
4. Include necessary imports"""

        user_prompt = f"{file_context}\nREQUEST: {request.prompt}\n\nOUTPUT {language.upper()} CODE:"

        response = await llm.ainvoke([
            ("system", system_prompt),
            ("human", user_prompt),
        ])
        generated_code = response.content.strip()

        # Clean markdown if present
        if generated_code.startswith("```"):
            lines = generated_code.split("\n")
            start = 1
            end = len(lines)
            for i, line in enumerate(lines):
                if line.strip() == "```" and i > 0:
                    end = i
                    break
            generated_code = "\n".join(lines[start:end])

        # Wrap explanations in print
        first_line = generated_code.split('\n')[0].strip().lower() if generated_code else ""
        if any(first_line.startswith(s) for s in ['the ', 'this ', 'i ', 'here ', 'based ']):
            generated_code = f'print("""{generated_code}""")'

        duration_ms = int((time.time() - start_time) * 1000)

    except Exception as e:
        logger.exception(f"Code generation failed: {e}")
        return CodeExecuteResponse(success=False, error=str(e), model_used=model_id)

    if not request.execute:
        return CodeExecuteResponse(
            success=True, output="", generated_code=generated_code,
            model_used=model_id, duration_ms=duration_ms,
        )

    # Execute
    exec_result = await execute_code(
        code=generated_code,
        language=language,
        show_in_terminal=request.show_in_terminal,
        timeout=request.timeout,
    )

    return CodeExecuteResponse(
        success=exec_result.success,
        output=exec_result.output,
        error=exec_result.error,
        exit_code=exec_result.exit_code,
        language=exec_result.language,
        duration_ms=exec_result.duration_ms,
        execution_id=exec_result.execution_id,
        generated_code=generated_code,
        model_used=model_id,
    )


@app.get("/code/models")
async def list_code_models() -> dict[str, Any]:
    """List available models for code generation via OpenCode."""
    from agent_chat_opencode_adapter import list_available_models as opencode_models
    return opencode_models()


# =============================================================================
# TASK EXECUTION ENDPOINT
# =============================================================================

@app.post("/execute", response_model=ExecuteResponse)
async def execute_task(request: ExecuteRequest) -> ExecuteResponse:
    """
    Execute a browser automation task.
    
    In multi-worker mode, routes to an available worker.
    In single-worker mode, uses the legacy execution lock.
    """
    # Log incoming request storage_state info
    if request.storage_state:
        cookie_count = len(request.storage_state.get("cookies", []))
        logger.info(f"Execute request received with storage_state: {cookie_count} cookies, platform={request.platform}")
    else:
        logger.warning(f"Execute request received WITHOUT storage_state, platform={request.platform}")
    
    # Multi-worker mode
    if _pool_manager:
        from worker_manager import ExecuteRequest as WMExecuteRequest
        
        wm_request = WMExecuteRequest(
            task_description=request.task_description,
            storage_state=request.storage_state,
            extension_context=request.extension_context,
            task_id=request.task_id,
            record_session=request.record_session,
            include_branding=request.include_branding,
            platform=request.platform,
        )
        
        result = await _pool_manager.execute_task(wm_request)
        
        return ExecuteResponse(
            success=result.success,
            output=result.output,
            history=result.history,
            needs_reauth=result.needs_reauth,
            reason=result.reason,
            message=result.message,
            recording_path=result.recording_path,
            trace_path=result.trace_path,
            recording_duration=result.recording_duration,
            worker_id=result.worker_id,
        )
    
    # Single-worker mode (legacy)
    return await _execute_single_worker(request)


async def _execute_single_worker(request: ExecuteRequest) -> ExecuteResponse:
    """Legacy single-worker execution with noVNC display."""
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

            # browser-use API - create headed browser for noVNC visibility
            # The DISPLAY env var must be set to :99 (Xvfb) for noVNC visibility
            display = os.environ.get("DISPLAY", ":99")
            logger.info(f"Creating headed browser on DISPLAY={display}")

            # Pass parameters directly to Browser() - same as working main branch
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

            # Select model based on request (default to primary model)
            selected_model = get_model_id(request.model)
            logger.info(f"Using model: {selected_model} (requested: {request.model})")

            llm = ChatOpenAI(
                model=selected_model,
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

            # Auth-wall early abort: detect login loops and stop after 3 consecutive steps
            _auth_wall_state = {"consecutive": 0, "aborted": False}
            _AUTH_KEYWORDS = [
                'authentication', 'login', 'sign in', 'signin', 'log in',
                '2fa', 'verify', 'captcha', 'session expired', 'credentials',
                'account chooser', 'choose an account', 'google account',
            ]
            _AUTH_URL_PATTERNS = [
                'accounts.google.com', 'login.microsoftonline.com', 'login.live.com',
                'signin', 'sign-in', 'auth/', '/login', '/oauth',
            ]
            # Domains that indicate successful authentication — reset auth-wall counter
            _AUTH_SAFE_DOMAINS = [
                'go.xero.com', 'app.xero.com', 'reporting.xero.com',
                'projects.xero.com', 'payroll.xero.com', 'contacts.xero.com',
                'bank-feeds.xero.com',
            ]

            async def _auth_wall_on_step_end(ag: Any) -> None:
                current_url = ""
                try:
                    if hasattr(ag, 'browser') and ag.browser:
                        try:
                            page = await ag.browser.get_current_page()
                            if page:
                                current_url = page.url.lower()
                        except Exception:
                            pass
                except Exception:
                    pass

                # If on a known post-auth domain, reset counter and skip
                if any(domain in current_url for domain in _AUTH_SAFE_DOMAINS):
                    _auth_wall_state["consecutive"] = 0
                    return

                memory_text = current_url + " "
                try:
                    if hasattr(ag, 'history') and hasattr(ag.history, 'history') and ag.history.history:
                        h = ag.history.history[-1]
                        if hasattr(h, 'model_output') and h.model_output:
                            mo = h.model_output
                            for attr in ('current_state', 'evaluation_previous_goal'):
                                val = getattr(mo, attr, None)
                                if val:
                                    memory_text += str(val).lower() + " "
                except Exception:
                    pass
                is_auth = (
                    any(kw in memory_text for kw in _AUTH_KEYWORDS)
                    or any(pat in memory_text for pat in _AUTH_URL_PATTERNS)
                )
                if is_auth:
                    _auth_wall_state["consecutive"] += 1
                    if _auth_wall_state["consecutive"] >= 3:
                        logger.warning("Auth-wall loop detected (%d steps) — aborting agent", _auth_wall_state["consecutive"])
                        _auth_wall_state["aborted"] = True
                        ag.state.stopped = True
                else:
                    _auth_wall_state["consecutive"] = 0

            result = await agent.run(max_steps=30, on_step_end=_auth_wall_on_step_end)

            history: list[dict[str, Any]] = []
            if hasattr(result, "history") and result.history:
                for idx, step in enumerate(result.history):
                    # Extract meaningful data from browser-use history items
                    step_data = {
                        "type": "action",
                        "description": "",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "step_number": idx + 1,
                    }

                    # Handle AgentHistory or similar objects
                    if hasattr(step, "model_output") and step.model_output:
                        model_out = step.model_output
                        # Extract action from model output
                        if hasattr(model_out, "current_state"):
                            state = model_out.current_state
                            if hasattr(state, "url"):
                                step_data["url"] = state.url
                            if hasattr(state, "title"):
                                step_data["description"] = f"On page: {state.title}"
                        if hasattr(model_out, "action"):
                            action = model_out.action
                            if action:
                                action_name = type(action).__name__ if hasattr(action, "__class__") else str(action)
                                step_data["action"] = action_name.lower().replace("action", "")
                                # Try to get action details
                                if hasattr(action, "url"):
                                    step_data["url"] = action.url
                                    step_data["description"] = f"Navigate to {action.url}"
                                elif hasattr(action, "text"):
                                    step_data["description"] = f"Type: {action.text[:50]}..."
                                elif hasattr(action, "index"):
                                    step_data["description"] = f"Click element #{action.index}"

                    # Handle result data
                    if hasattr(step, "result") and step.result:
                        results = step.result if isinstance(step.result, list) else [step.result]
                        for res in results:
                            if hasattr(res, "extracted_content") and res.extracted_content:
                                step_data["extracted_content"] = str(res.extracted_content)[:500]
                            if hasattr(res, "is_done"):
                                step_data["is_done"] = res.is_done
                            if hasattr(res, "error") and res.error:
                                step_data["error"] = str(res.error)
                                step_data["success"] = False

                    # Fallback description
                    if not step_data["description"]:
                        step_data["description"] = f"Step {idx + 1}"

                    history.append(step_data)

            # Stop recording and get path
            if recorder:
                recording_path, recording_duration = recorder.stop()

            # If auth-wall detector aborted, flag needs_reauth
            if _auth_wall_state["aborted"]:
                return ExecuteResponse(
                    success=False,
                    needs_reauth=True,
                    reason="auth_wall_loop_detected",
                    message="Agent stuck at login page for multiple steps. Session cookies may be expired.",
                    output=result.final_result() if hasattr(result, "final_result") else str(result),
                    history=history,
                    recording_path=recording_path,
                    recording_duration=recording_duration,
                )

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
