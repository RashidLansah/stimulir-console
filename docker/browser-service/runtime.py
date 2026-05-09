import asyncio
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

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
    # Kimi (HybrIE). Keep older aliases for compatibility, but do not use them as defaults.
    "kimi-k2.5": "moonshotai/Kimi-K2.5",
    "kimi-k2": "moonshotai/Kimi-K2.5",
    "moonshotai/kimi-k2.5": "moonshotai/Kimi-K2.5",
    "glm-5": "zai-org/GLM-5",
    "zai-org/glm-5": "zai-org/GLM-5",
    "glm-4.7": "THUDM/GLM-4.7",
    "thudm/glm-4.7": "THUDM/GLM-4.7",
}

DEFAULT_FALLBACK_MODEL = "MiniMaxAI/MiniMax-M2.5"
BOOKKEEPER_AGENT_1 = "bookkeeper-agent-1"
BOOKKEEPER_AGENT_2 = "bookkeeper-agent-2"


def _is_bookkeeper_agent(agent_name: Optional[str]) -> bool:
    return agent_name in {BOOKKEEPER_AGENT_1, BOOKKEEPER_AGENT_2}


# JS payload for the deterministic /extract endpoint. Wrapped in JSON.stringify
# because page.evaluate() returns a JSON-encoded string for non-string return
# values; controlling the encoding both ways gives a clean contract.
_EXTRACT_JS = r"""
() => {
  const meta = (sel) => {
    const el = document.querySelector(sel);
    if (!el) return '';
    return (el.getAttribute('content') || '').trim();
  };
  return JSON.stringify({
    title: (document.title || '').trim(),
    meta_description: meta('meta[name="description"]'),
    og_title: meta('meta[property="og:title"]'),
    og_description: meta('meta[property="og:description"]'),
    headings: Array.from(document.querySelectorAll('h1,h2,h3'))
      .slice(0, 10)
      .map(h => (h.textContent || '').replace(/\s+/g, ' ').trim())
      .filter(Boolean),
    body: ((document.body && document.body.innerText) || '')
      .replace(/\s+/g, ' ')
      .trim()
  });
}
"""

_READY_JS = "() => document.readyState"


def _empty_extract(url: str) -> Dict[str, Any]:
    return {
        "url": url,
        "fetch_ok": False,
        "title": "",
        "meta_description": "",
        "og_title": "",
        "og_description": "",
        "headings": [],
        "body_chars": 0,
        "body": "",
    }


class WorkerRuntimeConfig:
    def __init__(self) -> None:
        self.service_name = os.getenv("SERVICE_NAME", "browser-service")
        self.headless = os.getenv("HEADLESS", "false").lower() == "true"
        self.sessions_dir = Path("/tmp/browser-sessions")
        self.recordings_dir = Path("/tmp/recordings")
        self.hybrie_api_key = os.getenv("HYBRIE_API_KEY", "")
        raw_base_url = os.getenv("AGENT_MODEL_BASE_URL", "http://localhost:9090/v1").rstrip("/")
        # HybrIE relay uses OpenAI-compatible routes under /v1.
        self.model_base_url = raw_base_url if raw_base_url.endswith("/v1") else f"{raw_base_url}/v1"
        # Some HybrIE models can be slower under load; keep this configurable.
        self.llm_timeout_seconds = float(os.getenv("LLM_TIMEOUT_SECONDS", "180"))
        self.fallback_llm_model = self._resolve_model(os.getenv("FALLBACK_LLM_MODEL", DEFAULT_FALLBACK_MODEL))

        requested_model = (
            os.getenv("LLM_MODEL")
            or os.getenv("DEFAULT_AGENT_MODEL")
            or "MiniMaxAI/MiniMax-M2.5"
        )
        self.llm_model = self._resolve_model(requested_model)
        self.bookkeeper_agent_1_model = self._resolve_model(
            os.getenv("BOOKKEEPER_AGENT_1_MODEL", self.llm_model)
        )
        self.bookkeeper_agent_2_model = self._resolve_model(
            os.getenv("BOOKKEEPER_AGENT_2_MODEL", self.llm_model)
        )

        # Bookkeeper execute/verify profiles (agent-1 and agent-2).
        self.bookkeeper_agent_1_max_steps = self._read_int_env(
            "BOOKKEEPER_AGENT_1_MAX_STEPS", 30, minimum=1
        )
        self.bookkeeper_agent_2_max_steps = self._read_int_env(
            "BOOKKEEPER_AGENT_2_MAX_STEPS", 20, minimum=1
        )
        self.bookkeeper_agent_1_max_actions_per_step = self._read_int_env(
            "BOOKKEEPER_AGENT_1_MAX_ACTIONS_PER_STEP", 6, minimum=1
        )
        self.bookkeeper_agent_2_max_actions_per_step = self._read_int_env(
            "BOOKKEEPER_AGENT_2_MAX_ACTIONS_PER_STEP", 4, minimum=1
        )
        self.bookkeeper_agent_1_llm_timeout_seconds = self._read_float_env(
            "BOOKKEEPER_AGENT_1_LLM_TIMEOUT_SECONDS",
            self.llm_timeout_seconds,
            minimum=30.0,
        )
        self.bookkeeper_agent_2_llm_timeout_seconds = self._read_float_env(
            "BOOKKEEPER_AGENT_2_LLM_TIMEOUT_SECONDS",
            self.llm_timeout_seconds,
            minimum=30.0,
        )

        self.sessions_dir.mkdir(parents=True, exist_ok=True)
        self.recordings_dir.mkdir(parents=True, exist_ok=True)

    def _read_int_env(self, name: str, default: int, *, minimum: int = 1) -> int:
        raw = os.getenv(name)
        if raw is None or str(raw).strip() == "":
            return default
        try:
            value = int(raw)
        except (TypeError, ValueError):
            logger.warning("Invalid %s=%r; using default=%s", name, raw, default)
            return default
        if value < minimum:
            logger.warning("%s=%s below minimum=%s; clamping", name, value, minimum)
            return minimum
        return value

    def _read_float_env(self, name: str, default: float, *, minimum: float = 0.0) -> float:
        raw = os.getenv(name)
        if raw is None or str(raw).strip() == "":
            return default
        try:
            value = float(raw)
        except (TypeError, ValueError):
            logger.warning("Invalid %s=%r; using default=%s", name, raw, default)
            return default
        if value < minimum:
            logger.warning("%s=%s below minimum=%s; clamping", name, value, minimum)
            return minimum
        return value

    def _resolve_model(self, value: str) -> str:
        key = (value or "").strip()
        if not key:
            return "MiniMaxAI/MiniMax-M2.5"
        return MODEL_ALIASES.get(key.lower(), key)

    def resolve_model(self, override: Optional[str], *, agent_name: Optional[str] = None) -> str:
        if not override:
            if _is_bookkeeper_agent(agent_name):
                if agent_name == BOOKKEEPER_AGENT_2:
                    return self.bookkeeper_agent_2_model
                return self.bookkeeper_agent_1_model
            return self.llm_model
        return self._resolve_model(override)

    def get_agent_max_steps(self, agent_name: Optional[str]) -> int:
        if _is_bookkeeper_agent(agent_name):
            if agent_name == BOOKKEEPER_AGENT_2:
                return self.bookkeeper_agent_2_max_steps
            return self.bookkeeper_agent_1_max_steps
        return 20

    def get_agent_max_actions_per_step(self, agent_name: Optional[str]) -> Optional[int]:
        if _is_bookkeeper_agent(agent_name):
            if agent_name == BOOKKEEPER_AGENT_2:
                return self.bookkeeper_agent_2_max_actions_per_step
            return self.bookkeeper_agent_1_max_actions_per_step
        return None

    def get_agent_llm_timeout_seconds(self, agent_name: Optional[str]) -> float:
        if _is_bookkeeper_agent(agent_name):
            if agent_name == BOOKKEEPER_AGENT_2:
                return self.bookkeeper_agent_2_llm_timeout_seconds
            return self.bookkeeper_agent_1_llm_timeout_seconds
        return self.llm_timeout_seconds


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

    def build_agent(self, task: str, llm: Any, browser: Any, *, agent_name: Optional[str] = None) -> Any:
        # Prefer supplying a controller when available (more consistent action parsing).
        llm_timeout_seconds = self.config.get_agent_llm_timeout_seconds(agent_name)
        max_actions_per_step = self.config.get_agent_max_actions_per_step(agent_name)

        kwargs: Dict[str, Any] = {
            "task": task,
            "llm": llm,
            "browser": browser,
            "use_vision": False,
            # Let browser-use control its own retry loop; avoid premature 75s timeouts.
            "llm_timeout": int(llm_timeout_seconds),
        }
        if max_actions_per_step:
            kwargs["max_actions_per_step"] = int(max_actions_per_step)
        # MiniMax fallback (or any configured fallback) for transient provider errors/timeouts.
        if self.config.fallback_llm_model and self.config.fallback_llm_model != self.config.llm_model:
            kwargs["fallback_llm"] = ChatOpenAI(
                model=self.config.fallback_llm_model,
                api_key=self.config.hybrie_api_key,
                base_url=self.config.model_base_url,
                timeout=llm_timeout_seconds,
            )
        if Controller is not None:
            kwargs["controller"] = Controller()

        # Try progressively simpler payloads for browser-use compatibility.
        attempts = [dict(kwargs)]

        if "controller" in kwargs:
            no_controller = dict(kwargs)
            no_controller.pop("controller", None)
            attempts.append(no_controller)

        compat = dict(kwargs)
        for key in ("controller", "use_vision", "llm_timeout", "max_actions_per_step", "fallback_llm"):
            compat.pop(key, None)
        attempts.append(compat)
        attempts.append({"task": task, "llm": llm, "browser": browser})

        last_error: Optional[Exception] = None
        for attempt_kwargs in attempts:
            try:
                return Agent(**attempt_kwargs)
            except TypeError as exc:
                last_error = exc
                continue

        if last_error is not None:
            raise last_error
        return Agent(task=task, llm=llm, browser=browser)

    async def _wait_for_dom_ready(self, page: Any, timeout_seconds: float) -> None:
        """Poll document.readyState until 'interactive' or 'complete', or timeout.
        browser-use 0.11.x does not expose a wait_for_load helper at this layer."""
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            try:
                state = await page.evaluate(_READY_JS)
            except Exception:
                return
            normalised = (state or "").strip().strip('"').lower()
            if normalised in ("complete", "interactive"):
                return
            await asyncio.sleep(0.2)

    async def extract_page(
        self,
        url: str,
        *,
        max_chars: int = 3000,
        timeout_seconds: float = 30.0,
    ) -> Dict[str, Any]:
        """Deterministic page extraction. NO LLM, NO Agent. One Chromium
        render → DOM extract → structured payload. Mirrors the upstream
        research-company `extract_page_browser_use.py` adapter so the same
        contract is available to the backend without burning Agent tokens.

        Returns:
            { url, fetch_ok, title, meta_description, og_title, og_description,
              headings: [...], body_chars, body }
        """
        browser = None
        try:
            browser = await self.create_browser()
            page = await self.open_page_for_capture(browser)
            if page is None:
                return _empty_extract(url)

            try:
                if hasattr(page, "goto"):
                    await asyncio.wait_for(page.goto(url), timeout=timeout_seconds)
                elif hasattr(page, "navigate"):
                    await asyncio.wait_for(page.navigate(url), timeout=timeout_seconds)
                else:
                    return _empty_extract(url)
            except asyncio.TimeoutError:
                logger.warning("extract_page: navigation timeout for %s", url)
                return _empty_extract(url)

            await self._wait_for_dom_ready(page, timeout_seconds)

            try:
                raw = await asyncio.wait_for(page.evaluate(_EXTRACT_JS), timeout=timeout_seconds)
            except asyncio.TimeoutError:
                logger.warning("extract_page: evaluate timeout for %s", url)
                return _empty_extract(url)

            if isinstance(raw, str):
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    data = {}
            elif isinstance(raw, dict):
                data = raw
            else:
                data = {}

            body = (data.get("body") or "")[:max_chars]
            return {
                "url": url,
                "fetch_ok": True,
                "title": data.get("title") or "",
                "meta_description": data.get("meta_description") or "",
                "og_title": data.get("og_title") or "",
                "og_description": data.get("og_description") or "",
                "headings": data.get("headings") or [],
                "body_chars": len(body),
                "body": body,
            }
        except Exception as exc:
            logger.warning("extract_page failed for %s: %s", url, exc)
            return _empty_extract(url)
        finally:
            if browser is not None:
                await self.close_browser_safe(browser)

    def build_llm(self, requested_model: Optional[str], *, agent_name: Optional[str] = None) -> Any:
        model = self.config.resolve_model(requested_model, agent_name=agent_name)
        llm_timeout_seconds = self.config.get_agent_llm_timeout_seconds(agent_name)
        logger.info(
            "worker_runtime_llm service=%s agent=%s model=%s base_url=%s timeout=%ss",
            self.config.service_name,
            agent_name or "default",
            model,
            self.config.model_base_url,
            int(llm_timeout_seconds),
        )
        return ChatOpenAI(
            model=model,
            api_key=self.config.hybrie_api_key,
            base_url=self.config.model_base_url,
            timeout=llm_timeout_seconds,
        )
