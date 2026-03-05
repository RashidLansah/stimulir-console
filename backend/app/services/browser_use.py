"""
Browser-Use Service

Self-hosted browser-use with storage_state injection for executing browser mode tasks.

Key features:
- Uses browser-use library for browser automation
- Uses HybrIE AI Studio with Kimi K2.5 model (default)
- Injects storage_state (cookies + localStorage) from extension
- Runs headed browser with Xvfb for noVNC live view
- Disables highlight elements for cleaner UX
- Handles reauth escalation when session binding fails
- Agent GUI Protocol: Agent can request dynamic user input via JSON Schema

Reference:
- browser-use docs: https://docs.browser-use.com/customize/browser-settings
- storage_state support: GitHub issue #702 (CLOSED as COMPLETED)
- HybrIE AI Studio: https://studio.hybrie.ai
"""

import json
import re
import logging
import os
import tempfile
import httpx
from typing import Any
from datetime import datetime, timezone

from app.services.storage_state import convert_to_storage_state, validate_storage_state
from app.core.config import settings

logger = logging.getLogger(__name__)
_BROWSER_USE_BRANDING_PATCHED = False

# HybrIE inference endpoint (OpenAI-compatible)
HYBRIE_API_URL = settings.HYBRIE_API_URL
HYBRIE_MODEL = "moonshotai/Kimi-K2.5"

# Agent GUI Protocol: System prompt for dynamic input requests
# The agent can request user input by outputting a special JSON structure
AGENT_GUI_SYSTEM_PROMPT = """
## Agent GUI Protocol

When you encounter a situation where you CANNOT proceed without user input, you may request it by outputting a special JSON structure. Use this ONLY when truly blocked.

Examples of when to request input:
- Login page with no stored credentials
- CAPTCHA or 2FA verification needed
- Multiple options where user preference is required
- Confirmation needed for sensitive actions
- Missing information not available on the page

To request input, output EXACTLY this JSON format (and NOTHING else):
```json
{
  "needs_input": true,
  "input_schema": {
    "type": "object",
    "title": "Brief title of what you need",
    "description": "Explain WHY you need this input and what you're trying to accomplish",
    "properties": {
      "field_name": {
        "type": "string",
        "title": "Human-readable label",
        "description": "Help text for the user"
      }
    },
    "required": ["field_name"]
  },
  "agent_context": {
    "current_url": "URL you're currently on",
    "step": "What step of the task you're on",
    "reason": "Detailed reason why you're blocked"
  }
}
```

Field types you can use:
- "string" - text input
- "string" with "format": "password" - password input (hidden)
- "string" with "format": "email" - email input
- "string" with "format": "textarea" - multi-line text
- "string" with "enum": ["opt1", "opt2"] and "enumNames": ["Label 1", "Label 2"] - dropdown/radio
- "boolean" - checkbox
- "number" - numeric input

IMPORTANT:
- Only request input when TRULY blocked - try to find information on the page first
- Be specific about what you need and why
- Use clear, user-friendly labels and descriptions
- After receiving input, continue your task without re-requesting the same information
- If the task instructions explicitly state session-only managed auth / do-not-login, do NOT request credentials.
- In that case, follow the task's auth-failure output contract instead of needs_input.
"""


def disable_browser_use_branding() -> None:
    """Disable browser-use about:blank DVD logo overlay."""
    global _BROWSER_USE_BRANDING_PATCHED
    if _BROWSER_USE_BRANDING_PATCHED:
        return

    try:
        from browser_use.browser.watchdogs import aboutblank_watchdog
    except Exception as exc:
        logger.warning("Failed to disable browser-use branding overlay: %s", exc)
        return

    async def _noop_show_dvd_screensaver(self, *args, **kwargs) -> None:
        return None

    aboutblank_watchdog.AboutBlankWatchdog._show_dvd_screensaver_on_about_blank_tabs = (
        _noop_show_dvd_screensaver
    )
    _BROWSER_USE_BRANDING_PATCHED = True


# Auth failure keywords - shared between exception handler and output detection
AUTH_FAILURE_KEYWORDS = [
    'authentication', 'login', 'sign in', 'signin', 'log in',
    '2fa', 'two-factor', 'verify', 'verification', 'captcha', 'unauthorized',
    'session expired', 'please log in', 'please sign in',
    'password required', 'password needed', 'credentials',
    'access denied', 'permission denied', 'not authenticated',
    'account chooser', 'choose an account', 'google account',
]


AUTH_WALL_URL_PATTERNS = [
    'accounts.google.com', 'login.microsoftonline.com', 'login.live.com',
    'signin', 'sign-in', 'auth/', '/login', '/oauth',
]

# Domains that indicate successful authentication — reset auth-wall counter
AUTH_SAFE_DOMAINS = [
    'go.xero.com', 'app.xero.com', 'reporting.xero.com',
    'projects.xero.com', 'payroll.xero.com', 'contacts.xero.com',
    'bank-feeds.xero.com',
]

AUTH_WALL_ABORT_THRESHOLD = 3  # Abort after N consecutive auth-wall steps


def _make_auth_wall_detector() -> tuple:
    """Create an on_step_end callback that detects auth-wall loops and aborts early.

    Returns (on_step_end_callback, was_aborted_fn).
    """
    state = {"consecutive_auth_steps": 0, "aborted": False}

    async def on_step_end(agent: Any) -> None:
        """Check if agent is stuck at a login page and abort if so."""
        # Get current page URL first for safe-domain check
        current_url = ""
        try:
            if hasattr(agent, 'browser') and agent.browser:
                try:
                    page = await agent.browser.get_current_page()
                    if page:
                        current_url = page.url.lower()
                except Exception:
                    pass
        except Exception:
            pass

        # If on a known post-auth domain, reset counter and skip
        if any(domain in current_url for domain in AUTH_SAFE_DOMAINS):
            state["consecutive_auth_steps"] = 0
            return

        # Inspect the agent's most recent memory/eval for auth keywords
        memory_text = current_url + " "
        try:
            if hasattr(agent, 'state') and hasattr(agent.state, 'last_result'):
                last_results = agent.state.last_result or []
                for r in last_results:
                    if hasattr(r, 'error') and r.error:
                        memory_text += str(r.error).lower() + " "
            # Check agent history for recent eval/memory text
            if hasattr(agent, 'history') and hasattr(agent.history, 'history'):
                recent = agent.history.history[-1:] if agent.history.history else []
                for h in recent:
                    if hasattr(h, 'model_output') and h.model_output:
                        mo = h.model_output
                        for attr in ('current_state', 'evaluation_previous_goal'):
                            val = getattr(mo, attr, None)
                            if val:
                                if isinstance(val, dict):
                                    memory_text += str(val).lower() + " "
                                else:
                                    memory_text += str(val).lower() + " "
        except Exception:
            pass

        # Check for auth-wall indicators
        is_auth_wall = (
            any(kw in memory_text for kw in AUTH_FAILURE_KEYWORDS)
            or any(pat in memory_text for pat in AUTH_WALL_URL_PATTERNS)
        )

        if is_auth_wall:
            state["consecutive_auth_steps"] += 1
            if state["consecutive_auth_steps"] >= AUTH_WALL_ABORT_THRESHOLD:
                logger.warning(
                    f"Auth-wall detected for {state['consecutive_auth_steps']} consecutive steps — aborting agent"
                )
                state["aborted"] = True
                agent.state.stopped = True
        else:
            state["consecutive_auth_steps"] = 0

    def was_aborted() -> bool:
        return state["aborted"]

    return on_step_end, was_aborted


def detect_auth_failure_in_result(result: dict[str, Any]) -> bool:
    """
    Detect if a browser-use result indicates an auth failure.

    Checks both the output text and reason field for auth-related keywords.
    This catches cases where the agent hits a login wall but doesn't raise an exception.

    Args:
        result: The result dict from browser-use execution

    Returns:
        True if auth failure is detected, False otherwise
    """
    # Strong indicators that should trigger even when the run reports success=True.
    # Some providers return "completed" runs with prose explaining auth failure.
    strong_auth_failure_markers = (
        "authentication blocked",
        "failed - authentication",
        "couldn't sign you in",
        "could not sign you in",
        "this browser or app may not be secure",
        "wrong password",
        "security challenge",
        "unable to access gmail",
        "cannot access gmail",
        "no invoice search could be performed",
        "blocked by google",
    )

    # Check the reason field
    reason = str(result.get('reason', '')).lower()
    if any(marker in reason for marker in strong_auth_failure_markers):
        return True
    if any(kw in reason for kw in AUTH_FAILURE_KEYWORDS):
        return True

    # Check the output field (agent's final output may describe the auth wall)
    output = result.get('output')
    if output:
        output_str = str(output).lower()
        if any(marker in output_str for marker in strong_auth_failure_markers):
            return True
        if any(kw in output_str for kw in AUTH_FAILURE_KEYWORDS):
            # For success=True responses, require explicit failure language to avoid
            # false positives from benign mentions (e.g. email subjects with "sign in").
            if not result.get('success'):
                return True
            if any(term in output_str for term in ("failed", "blocked", "unable to", "cannot", "could not", "couldn't")):
                return True

    # Check history for auth-related steps
    history = result.get('history', [])
    for step in history:
        description = str(step.get('description', '')).lower()
        if any(marker in description for marker in strong_auth_failure_markers):
            return True
        if any(kw in description for kw in AUTH_FAILURE_KEYWORDS):
            if not result.get('success'):
                return True
            if any(term in description for term in ("failed", "blocked", "unable to", "cannot", "could not", "couldn't")):
                return True

    return False


def parse_agent_input_request(output: str) -> dict[str, Any] | None:
    """
    Parse agent output to detect if it's requesting user input via Agent GUI Protocol.

    Returns:
        Dict with input_schema and agent_context if input is requested, None otherwise.
    """
    if not output or not isinstance(output, str):
        return None

    # Look for JSON with needs_input: true
    # Try to find JSON in the output (may be wrapped in markdown code blocks)
    json_patterns = [
        r'```json\s*(\{.*?\})\s*```',  # Markdown code block
        r'```\s*(\{.*?\})\s*```',       # Generic code block
        r'(\{[^{}]*"needs_input"\s*:\s*true[^{}]*\})',  # Inline JSON with needs_input
    ]

    for pattern in json_patterns:
        matches = re.findall(pattern, output, re.DOTALL)
        for match in matches:
            try:
                data = json.loads(match)
                if data.get('needs_input') is True and data.get('input_schema'):
                    return {
                        'needs_input': True,
                        'input_schema': data['input_schema'],
                        'agent_context': data.get('agent_context', {}),
                    }
            except json.JSONDecodeError:
                continue

    # Try parsing the entire output as JSON
    try:
        data = json.loads(output.strip())
        if data.get('needs_input') is True and data.get('input_schema'):
            return {
                'needs_input': True,
                'input_schema': data['input_schema'],
                'agent_context': data.get('agent_context', {}),
            }
    except json.JSONDecodeError:
        pass

    return None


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

        # Import browser-use dependencies
        # These are imported lazily to avoid startup overhead
        # Note: browser-use 0.11.x changed API - BrowserConfig removed, use Browser params directly
        try:
            from browser_use import Agent, Browser, ChatOpenAI

            self._Agent = Agent
            self._Browser = Browser
            self._ChatOpenAI = ChatOpenAI
            disable_browser_use_branding()
            self._initialized = True
        except ImportError as e:
            logger.error(f"Failed to import browser-use dependencies: {e}")
            raise RuntimeError(
                "browser-use dependencies not installed. "
                "Run: pip install browser-use playwright"
            ) from e

    async def execute_task(
        self,
        task_description: str,
        cookies: list[dict[str, Any]],
        local_storage: list[dict[str, Any]],
        extension_context: dict[str, Any] | None = None,
        user_provided_input: dict[str, Any] | None = None,
        task_id: str | None = None,
        record_session: bool = True,
        attempt_count: int | None = None,
        browser_service_url: str | None = None,
    ) -> dict[str, Any]:
        """
        Execute a browser mode task with storage_state injection.

        Args:
            task_description: Natural language description of the task
            cookies: Decrypted cookies from extension
            local_storage: Decrypted localStorage from extension
            extension_context: Additional context (tabs, history, etc.)
            user_provided_input: Input provided by user in response to agent's request
                                 (for Agent GUI Protocol continuation)
            task_id: Task ID for recording filename and Supabase storage
            record_session: Whether to record the browser session (default True)
            attempt_count: Task attempt number for unique recording filenames

        Returns:
            Execution result dict with:
            - success: bool
            - output: Task result if successful
            - history: List of execution steps for timeline
            - needs_reauth: bool (if auth failure detected)
            - needs_input: bool (if agent requests user input)
            - input_schema: JSON Schema for requested input (if needs_input)
            - agent_context: Agent's context for the input request
            - reason: Error reason if failed
            - recording_url: Supabase URL of session recording (if recorded)
            - recording_duration: Duration of recording in seconds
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
        service_url = browser_service_url or settings.RESEARCH_BROWSER_SERVICE_URL
        if service_url:
            return await self._execute_remote(
                task_description=task_description,
                storage_state=storage_state,
                extension_context=extension_context or {},
                user_provided_input=user_provided_input,
                task_id=task_id,
                record_session=record_session,
                attempt_count=attempt_count,
                browser_service_url=service_url,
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
                user_provided_input=user_provided_input,
            )

            # Check if agent is requesting user input (Agent GUI Protocol)
            if result.get('success') and result.get('output'):
                input_request = parse_agent_input_request(str(result['output']))
                if input_request:
                    logger.info("Agent requested user input via Agent GUI Protocol")
                    return {
                        'success': False,  # Not complete yet
                        'needs_input': True,
                        'input_schema': input_request['input_schema'],
                        'agent_context': input_request['agent_context'],
                        'history': result.get('history', []),
                    }

            # Check for auth failure in output (catches login walls that don't raise exceptions)
            if detect_auth_failure_in_result(result):
                logger.warning("Auth failure detected in browser-use result (local)")
                result['needs_reauth'] = True
                result['reason'] = result.get('reason', 'auth_failure_detected')
                result['message'] = 'Authentication required - detected login wall or session expiry in output.'
                result['suggested_action'] = 'reauth'

            return result

        except Exception as e:
            error_str = str(e).lower()
            logger.exception(f"Browser-use execution failed: {e}")

            # Detect auth failures for reauth escalation (using shared keywords)
            if any(kw in error_str for kw in AUTH_FAILURE_KEYWORDS):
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
        user_provided_input: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        Internal method to execute task with browser-use.

        Uses HybrIE AI Studio with Kimi K2 Thinking model.
        Supports Agent GUI Protocol for dynamic user input requests.

        Args:
            task_description: Task to execute
            storage_state_path: Path to storage_state JSON file
            extension_context: Context from extension (tabs, history)
            user_provided_input: User's response to a previous input request

        Returns:
            Execution result dict
        """
        # Get HybrIE API key from environment
        hybrie_api_key = settings.HYBRIE_API_KEY
        if not hybrie_api_key:
            return {
                'success': False,
                'reason': 'no_hybrie_api_key',
                'message': 'HybrIE API not configured for browser-use execution. Set HYBRIE_API_KEY env var.',
            }

        # Configure browser:
        # - headless=False: Required for noVNC live view (Xvfb provides virtual display)
        # - browser-use 0.11.x API: pass params directly to Browser (no BrowserConfig)
        browser = self._Browser(
            storage_state=storage_state_path,
            headless=False,  # CRITICAL: Must be headed for noVNC to see anything
            highlight_elements=False,  # Disable red boundary highlighting
        )

        # Create LLM for agent using HybrIE (OpenAI-compatible API)
        # Uses Kimi K2 Thinking model
        llm = self._ChatOpenAI(
            model=HYBRIE_MODEL,
            api_key=hybrie_api_key,
            base_url=HYBRIE_API_URL,
            temperature=0.3,  # Lower temperature for more deterministic browser actions
            top_p=0.85,
            max_tokens=8192,  # Ensure response isn't truncated
        )

        # Build task prompt with extension context and Agent GUI Protocol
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

        # Build full task with Agent GUI Protocol instructions
        full_task = task_description
        if context_info:
            full_task += f"\n\nContext from user's browser:{context_info}"

        # Add user-provided input if this is a continuation
        if user_provided_input:
            input_str = json.dumps(user_provided_input, indent=2)
            full_task += f"\n\n## User Provided Input\nThe user has provided the following information in response to your request:\n```json\n{input_str}\n```\nPlease continue with the task using this information."

        # Add Agent GUI Protocol instructions
        full_task += f"\n\n{AGENT_GUI_SYSTEM_PROMPT}"

        # Auth-wall early abort detector
        auth_wall_on_step_end, auth_wall_was_aborted = _make_auth_wall_detector()

        # Create agent with:
        # - use_vision=False: Kimi K2 Thinking doesn't support vision/multimodal
        # Note: highlight_elements is now set on Browser, not Agent in 0.11.x
        agent = self._Agent(
            task=full_task,
            llm=llm,
            browser=browser,
            use_vision=False,  # Kimi K2 Thinking doesn't support multimodal
        )

        # Run agent with auth-wall detector and reduced max_steps for research
        try:
            result = await agent.run(
                max_steps=30,
                on_step_end=auth_wall_on_step_end,
            )

            # Build execution history for timeline
            history = []
            if hasattr(result, 'history') and result.history:
                for step in result.history:
                    history.append({
                        'type': getattr(step, 'type', 'action'),
                        'description': getattr(step, 'description', str(step)),
                        'timestamp': datetime.now(timezone.utc).isoformat(),
                    })

            output = {
                'success': result.is_done() if hasattr(result, 'is_done') else True,
                'output': result.final_result() if hasattr(result, 'final_result') else str(result),
                'history': history,
            }

            # If auth-wall detector aborted, flag needs_reauth
            if auth_wall_was_aborted():
                logger.warning("Agent aborted due to auth-wall loop — flagging needs_reauth")
                output['needs_reauth'] = True
                output['success'] = False
                output['reason'] = 'auth_wall_loop_detected'
                output['message'] = 'Agent stuck at login page for multiple steps. Session cookies may be expired.'
                output['suggested_action'] = 'reauth'

            return output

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
        user_provided_input: dict[str, Any] | None = None,
        task_id: str | None = None,
        record_session: bool = True,
        attempt_count: int | None = None,
        browser_service_url: str | None = None,
    ) -> dict[str, Any]:
        """
        Execute task via remote browser-service container.

        Sends storage_state and task description to browser-service, which runs
        browser-use on a headed browser with Xvfb/noVNC.
        Supports Agent GUI Protocol for dynamic input requests.
        Handles session recording upload to Supabase.
        """
        from app.services.supabase_storage import supabase_storage_service

        service_url = (browser_service_url or settings.RESEARCH_BROWSER_SERVICE_URL or "").rstrip("/")

        # Quick health check before attempting task (fail fast if service is down)
        try:
            quick_timeout = httpx.Timeout(5.0)  # 5s health check timeout
            async with httpx.AsyncClient(timeout=quick_timeout) as health_client:
                health_response = await health_client.get(f"{service_url}/health")
                if health_response.status_code != 200:
                    logger.error(f"Browser-service health check failed: {health_response.status_code}")
                    return {
                        "success": False,
                        "reason": "browser_service_unhealthy",
                        "message": f"Browser service health check failed with status {health_response.status_code}",
                    }
        except Exception as health_error:
            logger.error(f"Browser-service unreachable during health check: {health_error}")
            return {
                "success": False,
                "reason": "browser_service_unreachable",
                "message": f"Cannot connect to browser service at {browser_service_url}: {health_error}",
            }

        # Add Agent GUI Protocol instructions to task
        full_task = task_description
        if user_provided_input:
            input_str = json.dumps(user_provided_input, indent=2)
            full_task += f"\n\n## User Provided Input\nThe user has provided the following information in response to your request:\n```json\n{input_str}\n```\nPlease continue with the task using this information."
        full_task += f"\n\n{AGENT_GUI_SYSTEM_PROMPT}"

        execute_url = f"{service_url}/execute"

        payload = {
            "task_description": full_task,
            "storage_state": storage_state,
            "extension_context": extension_context,
            "task_id": task_id,
            "record_session": record_session,
            "include_branding": False,
        }

        # Set aggressive timeouts to fail fast:
        # - connect: 10s to establish connection
        # - read: 470s max time to wait for response (10s less than step timeout for clearer errors)
        # - write: 10s to send request
        # - pool: 10s to get connection from pool
        # This ensures HTTP timeout fires BEFORE choreo step timeout (480s), giving clearer error messages
        timeout = httpx.Timeout(
            timeout=470.0,      # Overall timeout (10s less than step timeout)
            connect=10.0,       # Connection timeout
            read=470.0,         # Read timeout (time to receive response)
            write=10.0,         # Write timeout (time to send request)
            pool=10.0,          # Pool timeout (time to get connection)
        )
        # Retry logic for transient failures (network blips, service restarts)
        max_retries = 2
        retry_delay = 5  # seconds
        timeout_seconds = 470.0  # Store timeout value for logging
        import asyncio

        for attempt in range(max_retries + 1):
            if attempt > 0:
                logger.info(f"Retrying browser task (attempt {attempt + 1}/{max_retries + 1}) after {retry_delay}s delay")
                await asyncio.sleep(retry_delay)

            async with httpx.AsyncClient(timeout=timeout) as client:
                try:
                    logger.info(
                        f"Sending browser task to {execute_url} (task_id={task_id}, "
                        f"attempt={attempt + 1}, timeout={timeout_seconds}s)"
                    )
                    response = await client.post(execute_url, json=payload)
                    response.raise_for_status()
                    result = response.json()
                    logger.info(f"Browser task completed (task_id={task_id}, attempt={attempt + 1})")

                    # Handle recording upload to Supabase FIRST (before any early returns)
                    # This ensures recordings are captured even when agent requests user input
                    recording_url = None
                    recording_duration = result.get('recording_duration')

                    # Log at INFO level for easier debugging
                    logger.info(
                        f"Recording status for task {task_id}: "
                        f"path={result.get('recording_path')}, "
                        f"duration={recording_duration}"
                    )

                    if task_id and result.get('recording_path'):
                        logger.info(f"Uploading recording for task {task_id} to Supabase")
                        try:
                            # Download recording from browser-service (has internal retry)
                            recording_data = await supabase_storage_service.download_recording_from_browser_service(
                                task_id=task_id,
                                browser_service_url=browser_service_url,
                            )

                            if recording_data:
                                # Upload to Supabase (has internal retry)
                                recording_url = await supabase_storage_service.upload_recording(
                                    task_id=task_id,
                                    file_data=recording_data,
                                    attempt_count=attempt_count,
                                )

                                if recording_url:
                                    logger.info(f"Recording uploaded to Supabase: {recording_url}")
                                    # Clean up recording from browser-service container
                                    await supabase_storage_service.delete_recording_from_browser_service(
                                        task_id=task_id,
                                        browser_service_url=browser_service_url,
                                    )
                                else:
                                    logger.error(f"CRITICAL: Failed to upload recording for task {task_id} after all retries")
                            else:
                                logger.error(f"CRITICAL: No recording data received for task {task_id} after all retries")

                        except Exception as upload_error:
                            logger.exception(f"CRITICAL: Unhandled error in recording upload for task {task_id}: {upload_error}")
                            # Continue - recording failure shouldn't fail the task
                    else:
                        if task_id:
                            logger.error(
                                f"CRITICAL: No recording_path in browser-service response for task {task_id}. "
                                f"Recording was NOT created by browser-service. "
                                f"Check browser-service logs for ffmpeg errors."
                            )

                    # Log final recording status for debugging
                    logger.info(
                        f"Recording status for task {task_id}: "
                        f"url={'set' if recording_url else 'NOT_SET'}, "
                        f"duration={recording_duration or 'None'}"
                    )

                    # Check if agent is requesting user input (Agent GUI Protocol)
                    if result.get('success') and result.get('output'):
                        input_request = parse_agent_input_request(str(result['output']))
                        if input_request:
                            logger.info("Agent requested user input via Agent GUI Protocol (remote)")
                            return {
                                'success': False,  # Not complete yet
                                'needs_input': True,
                                'input_schema': input_request['input_schema'],
                                'agent_context': input_request['agent_context'],
                                'history': result.get('history', []),
                                'recording_url': recording_url,  # Include recording even for input requests
                                'recording_duration': recording_duration,
                            }

                    # Check for auth failure in output (catches login walls that don't raise exceptions)
                    # This is critical for cases like Figma where agent hits Gmail login and returns
                    # success: False with "authentication credentials" in the output
                    if detect_auth_failure_in_result(result):
                        logger.warning("Auth failure detected in browser-use result (remote)")
                        result['needs_reauth'] = True
                        result['reason'] = result.get('reason', 'auth_failure_detected')
                        result['message'] = 'Authentication required - detected login wall or session expiry in output.'
                        result['suggested_action'] = 'reauth'

                    # Add recording info to result
                    result['recording_url'] = recording_url
                    result['recording_duration'] = recording_duration

                    # Success - return result without retrying
                    return result

                except httpx.TimeoutException as timeout_error:
                    logger.warning(
                        f"Browser-service timeout (attempt {attempt + 1}/{max_retries + 1}): {timeout_error}"
                    )
                    if attempt < max_retries:
                        continue  # Retry
                    # Final attempt failed
                    logger.error(f"Browser-service timeout after {max_retries + 1} attempts")
                    return {
                        "success": False,
                        "reason": "browser_service_timeout",
                        "message": f"Browser task timed out after {timeout_seconds}s and {max_retries + 1} attempts. The browser-service may be overloaded or the task is too complex.",
                    }
                except httpx.HTTPStatusError as http_error:
                    # HTTP errors (4xx, 5xx) - don't retry, fail immediately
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
                    logger.warning(
                        f"Browser-service request failed (attempt {attempt + 1}/{max_retries + 1}): {request_error}"
                    )
                    if attempt < max_retries:
                        continue  # Retry
                    # Final attempt failed
                    logger.error(f"Browser-service unreachable after {max_retries + 1} attempts")
                    return {
                        "success": False,
                        "reason": "browser_service_unreachable",
                        "message": f"Cannot connect to browser service after {max_retries + 1} attempts: {str(request_error)}",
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

        # Check browser-use import (0.11.x API)
        try:
            from browser_use import Agent, Browser, ChatOpenAI  # noqa: F401
            dependencies['browser_use'] = True
        except ImportError:
            dependencies['browser_use'] = False

        # Check playwright
        try:
            from playwright.async_api import async_playwright  # noqa: F401
            dependencies['playwright'] = True
        except ImportError:
            dependencies['playwright'] = False

        # Check HybrIE API key (required for LLM)
        hybrie_api_key = settings.HYBRIE_API_KEY
        dependencies['hybrie_api_key'] = bool(hybrie_api_key)

        # browser-use 0.11.x includes ChatOpenAI, no need for langchain_openai
        all_healthy = all(dependencies.values())

        return {
            'healthy': all_healthy,
            'message': 'All dependencies available' if all_healthy else 'Some dependencies missing',
            'dependencies': dependencies,
            'model': HYBRIE_MODEL,
            'base_url': HYBRIE_API_URL,
        }


# Singleton instance
browser_use_service = BrowserUseService()
