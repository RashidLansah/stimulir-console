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
import logging
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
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


@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "service": config.service_name,
        "version": "2.1.0",
        "model": config.llm_model,
        "headless": config.headless,
    }


@app.post("/execute", response_model=ExecuteResponse)
async def execute_task(request: ExecuteRequest):
    task_id = request.task_id or str(uuid.uuid4())
    browser = None
    storage_state_path = None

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
        await runtime.open_page_for_capture(browser)

        llm = runtime.build_llm(request.model)
        agent = runtime.build_agent(
            task=request.task_description,
            llm=llm,
            browser=browser,
        )
        result = await agent.run(max_steps=30)

        return ExecuteResponse(
            success=result.is_done() if hasattr(result, "is_done") else True,
            output=result.final_result() if hasattr(result, "final_result") else str(result),
            history=_normalize_history(result),
            task_id=task_id,
        )
    except Exception as e:
        logger.exception("Task %s failed: %s", task_id, e)
        return ExecuteResponse(success=False, message=str(e), task_id=task_id)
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

