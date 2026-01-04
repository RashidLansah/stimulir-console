"""
Browser-Service API

Runs browser-use inside the browser-service container so noVNC can display
the live browser session. Backend calls /execute with a storage_state.
"""
import asyncio
import json
import logging
import os
import tempfile
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel

# Nebius AI Studio configuration
NEBIUS_BASE_URL = "https://api.studio.nebius.com/v1"
NEBIUS_MODEL = "moonshotai/Kimi-K2-Thinking"

logger = logging.getLogger(__name__)

app = FastAPI()
_execution_lock = asyncio.Lock()


class ExecuteRequest(BaseModel):
    task_description: str
    storage_state: dict[str, Any]
    extension_context: dict[str, Any] = {}


class ExecuteResponse(BaseModel):
    success: bool
    output: Any | None = None
    history: list[dict[str, Any]] = []
    needs_reauth: bool | None = None
    reason: str | None = None
    message: str | None = None


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"ok": True}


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

        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                suffix=".json",
                delete=False,
                prefix="browser_service_storage_state_",
            ) as f:
                json.dump(request.storage_state, f)
                storage_state_path = f.name

            from browser_use import Agent, Browser, BrowserConfig
            from langchain_openai import ChatOpenAI

            browser = Browser(
                config=BrowserConfig(
                    storage_state=storage_state_path,
                    headless=False,  # Must be headed for noVNC
                )
            )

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
                use_vision=True,
                highlight_elements=False,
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

            return ExecuteResponse(
                success=result.is_done() if hasattr(result, "is_done") else True,
                output=result.final_result() if hasattr(result, "final_result") else str(result),
                history=history,
            )

        except Exception as exc:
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
                )

            logger.exception("Browser-service execution failed: %s", exc)
            return ExecuteResponse(success=False, reason="execution_failed", message=str(exc))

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
