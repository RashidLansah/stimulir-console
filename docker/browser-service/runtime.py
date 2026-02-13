import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional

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


logger = logging.getLogger(__name__)

MODEL_ALIASES: Dict[str, str] = {
    "minimax-m2.1": "MiniMaxAI/MiniMax-M2.1",
    "minimaxai/minimax-m2.1": "MiniMaxAI/MiniMax-M2.1",
    # Kimi (Nebius). Prefer K2.5 as the default; keep older aliases for compatibility.
    "kimi-k2.5": "moonshotai/Kimi-K2.5",
    "kimi-k2": "moonshotai/Kimi-K2.5",
    "moonshotai/kimi-k2.5": "moonshotai/Kimi-K2.5",
    "glm-4.7": "THUDM/GLM-4.7",
    "thudm/glm-4.7": "THUDM/GLM-4.7",
}

DEFAULT_FALLBACK_MODEL = "MiniMaxAI/MiniMax-M2.1"


class WorkerRuntimeConfig:
    def __init__(self) -> None:
        self.service_name = os.getenv("SERVICE_NAME", "browser-service")
        self.headless = os.getenv("HEADLESS", "false").lower() == "true"
        self.sessions_dir = Path("/tmp/browser-sessions")
        self.recordings_dir = Path("/tmp/recordings")
        self.nebius_api_key = os.getenv("NEBIUS_API_KEY", "")
        self.model_base_url = os.getenv("AGENT_MODEL_BASE_URL", "https://api.studio.nebius.com/v1")
        # Some Nebius models can be slower under load; keep this configurable.
        self.llm_timeout_seconds = float(os.getenv("LLM_TIMEOUT_SECONDS", "180"))
        self.fallback_llm_model = self._resolve_model(os.getenv("FALLBACK_LLM_MODEL", DEFAULT_FALLBACK_MODEL))

        # Keep backward-compat defaults, but normalize alias to a Nebius-valid model id.
        requested_model = (
            os.getenv("LLM_MODEL")
            or os.getenv("DEFAULT_AGENT_MODEL")
            or "moonshotai/Kimi-K2.5"
        )
        self.llm_model = self._resolve_model(requested_model)

        self.sessions_dir.mkdir(parents=True, exist_ok=True)
        self.recordings_dir.mkdir(parents=True, exist_ok=True)

    def _resolve_model(self, value: str) -> str:
        key = (value or "").strip()
        if not key:
            return "moonshotai/Kimi-K2.5"
        return MODEL_ALIASES.get(key.lower(), key)

    def resolve_model(self, override: Optional[str]) -> str:
        if not override:
            return self.llm_model
        return self._resolve_model(override)


class WorkerRuntime:
    def __init__(self, config: WorkerRuntimeConfig) -> None:
        self.config = config

    def save_storage_state(self, task_id: str, storage_state: Optional[Dict[str, Any]]) -> Optional[str]:
        if not storage_state:
            return None
        storage_file = self.config.sessions_dir / f"{task_id}.json"
        try:
            with storage_file.open("w", encoding="utf-8") as f:
                json.dump(storage_state, f)
            return str(storage_file)
        except Exception as e:
            logger.warning("Failed to save storage state for task %s: %s", task_id, e)
            return None

    def cleanup_storage_state(self, task_id: str) -> None:
        storage_file = self.config.sessions_dir / f"{task_id}.json"
        if storage_file.exists():
            try:
                storage_file.unlink()
            except Exception as e:
                logger.debug("Failed to cleanup storage state for task %s: %s", task_id, e)

    async def create_browser(self, storage_state_path: Optional[str] = None) -> Any:
        storage_state_applied = bool(storage_state_path and os.path.exists(storage_state_path))
        browser_kwargs: Dict[str, Any] = dict(
            headless=self.config.headless,
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
                "--window-size=1920,1080",
            ],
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
        return browser

    async def open_page_for_capture(self, browser: Any) -> Any:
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

    async def close_browser_safe(self, browser: Any) -> None:
        try:
            if hasattr(browser, "close"):
                await browser.close()
                return
        except Exception:
            pass

        session = getattr(browser, "session", None)
        if session and hasattr(session, "close"):
            await session.close()

    def build_agent(self, task: str, llm: Any, browser: Any) -> Any:
        # Prefer supplying a controller when available (more consistent action parsing).
        kwargs: Dict[str, Any] = {
            "task": task,
            "llm": llm,
            "browser": browser,
            "use_vision": False,
            # Let browser-use control its own retry loop; avoid premature 75s timeouts.
            "llm_timeout": int(self.config.llm_timeout_seconds),
        }
        # MiniMax fallback (or any configured fallback) for transient provider errors/timeouts.
        if self.config.fallback_llm_model and self.config.fallback_llm_model != self.config.llm_model:
            kwargs["fallback_llm"] = ChatOpenAI(
                model=self.config.fallback_llm_model,
                api_key=self.config.nebius_api_key,
                base_url=self.config.model_base_url,
                timeout=self.config.llm_timeout_seconds,
            )
        if Controller is not None:
            kwargs["controller"] = Controller()

        try:
            return Agent(**kwargs)
        except TypeError:
            kwargs.pop("controller", None)
            kwargs.pop("use_vision", None)
            kwargs.pop("llm_timeout", None)
            kwargs.pop("fallback_llm", None)
            return Agent(**kwargs)

    def build_llm(self, requested_model: Optional[str]) -> Any:
        model = self.config.resolve_model(requested_model)
        logger.info(
            "worker_runtime_llm service=%s model=%s base_url=%s",
            self.config.service_name,
            model,
            self.config.model_base_url,
        )
        return ChatOpenAI(
            model=model,
            api_key=self.config.nebius_api_key,
            base_url=self.config.model_base_url,
            timeout=self.config.llm_timeout_seconds,
        )
