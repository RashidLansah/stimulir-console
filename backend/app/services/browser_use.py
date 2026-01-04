"""
Browser-Use Service

Self-hosted browser-use with storage_state injection for executing browser mode tasks.

Key features:
- Uses browser-use library for browser automation
- Uses Nebius AI Studio with Kimi K2 Thinking model (OpenAI-compatible API)
- Injects storage_state (cookies + localStorage) from extension
- Runs headed browser with Xvfb for noVNC live view
- Disables highlight elements for cleaner UX
- Handles reauth escalation when session binding fails

Reference:
- browser-use docs: https://docs.browser-use.com/customize/browser-settings
- storage_state support: GitHub issue #702 (CLOSED as COMPLETED)
- Nebius AI Studio: https://studio.nebius.ai
"""

# Nebius AI Studio configuration
NEBIUS_BASE_URL = "https://api.studio.nebius.com/v1"
NEBIUS_MODEL = "moonshotai/Kimi-K2-Thinking"

import json
import logging
import os
import tempfile
import httpx
from typing import Any
from datetime import datetime, timezone

from app.services.storage_state import convert_to_storage_state, validate_storage_state
from app.core.config import settings

logger = logging.getLogger(__name__)


class BrowserUseService:
    """
    Self-hosted browser-use with storage_state injection.

    Executes browser mode tasks using the user's authenticated session
    extracted from the Chrome extension.
    """

    def __init__(self):
        self._initialized = False

    async def _ensure_initialized(self):
        """Lazy initialization of browser-use dependencies."""
        if self._initialized:
            return

        # Import browser-use and LangChain dependencies
        # These are imported lazily to avoid startup overhead
        try:
            from browser_use import Agent, Browser, BrowserConfig
            from langchain_openai import ChatOpenAI

            self._Agent = Agent
            self._Browser = Browser
            self._BrowserConfig = BrowserConfig
            self._ChatOpenAI = ChatOpenAI
            self._initialized = True
        except ImportError as e:
            logger.error(f"Failed to import browser-use dependencies: {e}")
            raise RuntimeError(
                "browser-use dependencies not installed. "
                "Run: pip install browser-use playwright langchain-openai"
            ) from e

    async def execute_task(
        self,
        task_description: str,
        cookies: list[dict[str, Any]],
        local_storage: list[dict[str, Any]],
        extension_context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        Execute a browser mode task with storage_state injection.

        Args:
            task_description: Natural language description of the task
            cookies: Decrypted cookies from extension
            local_storage: Decrypted localStorage from extension
            extension_context: Additional context (tabs, history, etc.)

        Returns:
            Execution result dict with:
            - success: bool
            - output: Task result if successful
            - history: List of execution steps for timeline
            - needs_reauth: bool (if auth failure detected)
            - reason: Error reason if failed
        """
        # Convert to Playwright storage_state format
        storage_state = convert_to_storage_state(cookies, local_storage)

        # Validate storage_state
        is_valid, error = validate_storage_state(storage_state)
        if not is_valid:
            logger.error(f"Invalid storage_state: {error}")
            return {
                'success': False,
                'reason': f'invalid_storage_state: {error}',
            }

        # If browser-service URL is configured, execute remotely
        if settings.BROWSER_SERVICE_URL:
            return await self._execute_remote(
                task_description=task_description,
                storage_state=storage_state,
                extension_context=extension_context or {},
            )

        # Local execution (fallback)
        await self._ensure_initialized()

        # Write storage_state to temp file (browser-use accepts file path)
        storage_state_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode='w',
                suffix='.json',
                delete=False,
                prefix='stimulir_storage_state_'
            ) as f:
                json.dump(storage_state, f)
                storage_state_path = f.name

            # Execute with browser-use
            result = await self._execute_with_browser_use(
                task_description=task_description,
                storage_state_path=storage_state_path,
                extension_context=extension_context or {},
            )

            return result

        except Exception as e:
            error_str = str(e).lower()
            logger.exception(f"Browser-use execution failed: {e}")

            # Detect auth failures for reauth escalation
            auth_keywords = [
                'authentication', 'login', 'sign in', 'signin',
                '2fa', 'verify', 'captcha', 'unauthorized',
                'session expired', 'please log in',
            ]
            if any(kw in error_str for kw in auth_keywords):
                return {
                    'success': False,
                    'needs_reauth': True,
                    'reason': 'session_binding_failed',
                    'message': 'Session may have expired, 2FA required, or IP mismatch detected.',
                    'suggested_action': 'reauth',
                }

            return {
                'success': False,
                'reason': str(e),
            }

        finally:
            # Clean up temp file (contains sensitive data)
            if storage_state_path and os.path.exists(storage_state_path):
                try:
                    os.unlink(storage_state_path)
                    logger.debug(f"Cleaned up storage_state file: {storage_state_path}")
                except Exception as cleanup_error:
                    logger.warning(f"Failed to clean up storage_state file: {cleanup_error}")

    async def _execute_with_browser_use(
        self,
        task_description: str,
        storage_state_path: str,
        extension_context: dict[str, Any],
    ) -> dict[str, Any]:
        """
        Internal method to execute task with browser-use.

        Uses Nebius AI Studio with Kimi K2 Thinking model.

        Args:
            task_description: Task to execute
            storage_state_path: Path to storage_state JSON file
            extension_context: Context from extension (tabs, history)

        Returns:
            Execution result dict
        """
        # Get Nebius API key from environment
        nebius_api_key = os.getenv('NEBIUS_API_KEY') or getattr(settings, 'nebius_api_key', None)
        if not nebius_api_key:
            return {
                'success': False,
                'reason': 'no_nebius_api_key',
                'message': 'Nebius API key not configured for browser-use execution. Set NEBIUS_API_KEY env var.',
            }

        # Configure browser:
        # - headless=False: Required for noVNC live view (Xvfb provides virtual display)
        # - disable_security=False: Keep security features
        browser = self._Browser(
            config=self._BrowserConfig(
                storage_state=storage_state_path,
                headless=False,  # CRITICAL: Must be headed for noVNC to see anything
            )
        )

        # Create LLM for agent using Nebius AI Studio (OpenAI-compatible API)
        # Uses Kimi K2 Thinking model
        llm = self._ChatOpenAI(
            model=NEBIUS_MODEL,
            api_key=nebius_api_key,
            base_url=NEBIUS_BASE_URL,
            temperature=0.3,  # Lower temperature for more deterministic browser actions
            top_p=0.85,
        )

        # Build task prompt with extension context
        context_info = ""
        if extension_context:
            open_tabs = extension_context.get('openTabs', [])
            recent_history = extension_context.get('recentHistory', [])

            if open_tabs:
                tabs_str = "\n".join([
                    f"  - {tab.get('title', 'Unknown')}: {tab.get('url', '')}"
                    for tab in open_tabs[:10]  # Limit to 10 tabs
                ])
                context_info += f"\nOpen tabs:\n{tabs_str}"

            if recent_history:
                history_str = "\n".join([
                    f"  - {h.get('title', 'Unknown')}: {h.get('url', '')}"
                    for h in recent_history[:10]  # Limit to 10 history items
                ])
                context_info += f"\nRecent history:\n{history_str}"

        full_task = task_description
        if context_info:
            full_task += f"\n\nContext from user's browser:{context_info}"

        # Create agent with:
        # - highlight_elements=False: Disable red boundary box highlighting
        # - use_vision=True: Enable visual understanding
        agent = self._Agent(
            task=full_task,
            llm=llm,
            browser=browser,
            use_vision=True,
            highlight_elements=False,  # CRITICAL: Disable red boundary boxes for cleaner UX
        )

        # Run agent and collect results
        try:
            result = await agent.run()

            # Build execution history for timeline
            history = []
            if hasattr(result, 'history') and result.history:
                for step in result.history:
                    history.append({
                        'type': getattr(step, 'type', 'action'),
                        'description': getattr(step, 'description', str(step)),
                        'timestamp': datetime.now(timezone.utc).isoformat(),
                    })

            return {
                'success': result.is_done() if hasattr(result, 'is_done') else True,
                'output': result.final_result() if hasattr(result, 'final_result') else str(result),
                'history': history,
            }

        finally:
            # Clean up browser
            try:
                await browser.close()
            except Exception as close_error:
                logger.warning(f"Failed to close browser: {close_error}")

    async def _execute_remote(
        self,
        task_description: str,
        storage_state: dict[str, Any],
        extension_context: dict[str, Any],
    ) -> dict[str, Any]:
        """
        Execute task via remote browser-service container.

        Sends storage_state and task description to browser-service, which runs
        browser-use on a headed browser with Xvfb/noVNC.
        """
        browser_service_url = settings.BROWSER_SERVICE_URL.rstrip("/")
        execute_url = f"{browser_service_url}/execute"

        payload = {
            "task_description": task_description,
            "storage_state": storage_state,
            "extension_context": extension_context,
        }

        timeout = httpx.Timeout(600.0, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            try:
                response = await client.post(execute_url, json=payload)
                response.raise_for_status()
                return response.json()
            except httpx.HTTPStatusError as http_error:
                logger.error(
                    "Browser-service error (%s): %s",
                    http_error.response.status_code,
                    http_error.response.text,
                )
                return {
                    "success": False,
                    "reason": "browser_service_error",
                    "message": http_error.response.text,
                }
            except httpx.RequestError as request_error:
                logger.error("Browser-service request failed: %s", request_error)
                return {
                    "success": False,
                    "reason": "browser_service_unreachable",
                    "message": str(request_error),
                }

    async def health_check(self) -> dict[str, Any]:
        """
        Check if browser-use service is healthy.

        Returns:
            Health status dict with:
            - healthy: bool
            - message: Status message
            - dependencies: Dict of dependency statuses
        """
        dependencies = {}

        # Check browser-use import
        try:
            from browser_use import Agent, Browser, BrowserConfig  # noqa: F401
            dependencies['browser_use'] = True
        except ImportError:
            dependencies['browser_use'] = False

        # Check playwright
        try:
            from playwright.async_api import async_playwright  # noqa: F401
            dependencies['playwright'] = True
        except ImportError:
            dependencies['playwright'] = False

        # Check LangChain OpenAI (used for Nebius OpenAI-compatible API)
        try:
            from langchain_openai import ChatOpenAI  # noqa: F401
            dependencies['langchain_openai'] = True
        except ImportError:
            dependencies['langchain_openai'] = False

        # Check Nebius API key
        nebius_api_key = os.getenv('NEBIUS_API_KEY') or getattr(settings, 'nebius_api_key', None)
        dependencies['nebius_api_key'] = bool(nebius_api_key)

        all_healthy = all(dependencies.values())

        return {
            'healthy': all_healthy,
            'message': 'All dependencies available' if all_healthy else 'Some dependencies missing',
            'dependencies': dependencies,
            'model': NEBIUS_MODEL,
            'base_url': NEBIUS_BASE_URL,
        }


# Singleton instance
browser_use_service = BrowserUseService()
