"""
LightpandaBrowserAgent - Lightweight browser-use framework for Lightpanda

Custom browser automation agent that:
- Connects to Lightpanda via CDP (fast, headless)
- Uses LLM to drive browser actions
- Credentials-based auth (no cookies)
- Emits timeline events to durable_sessions
- No screenshots (Lightpanda doesn't support them)

For bookkeeper worker ONLY - research worker keeps using browser_use_service.
"""

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.core.config import settings
from app.core.database import get_async_session
from app.services import durable_sessions as ds

logger = logging.getLogger(__name__)

# Nebius AI Studio configuration (OpenAI-compatible API)
NEBIUS_BASE_URL = "https://api.studio.nebius.ai/v1/"
NEBIUS_MODEL = "MiniMaxAI/MiniMax-M2.1"

# Limits based on intuition
MAX_STEPS_DEFAULT = 30  # Reasonable for most Xero tasks
ACTION_TIMEOUT_MS = 15000  # 15 seconds per action
TOTAL_TIMEOUT_SECONDS = 300  # 5 minutes total


SYSTEM_PROMPT = """You are a browser automation agent controlling a headless browser via CDP.

CONTEXT:
- You are controlling a headless Lightpanda browser (no visual interface)
- You can only interact via CDP actions listed below
- NO SCREENSHOTS are available - you must navigate using URLs and DOM text
- Use `get_dom()` to understand page content when needed

AVAILABLE ACTIONS:
1. navigate(url) - Navigate to a URL
   Example: {"action": "navigate", "url": "https://login.xero.com/"}

2. click(selector) - Click element by CSS selector
   Example: {"action": "click", "selector": "#login-button"}

3. fill(selector, value) - Fill input field
   Example: {"action": "fill", "selector": "input[type='email']", "value": "user@example.com"}

4. wait(selector) - Wait for element to be visible
   Example: {"action": "wait", "selector": ".dashboard"}

5. wait_seconds(seconds) - Wait for specified seconds
   Example: {"action": "wait_seconds", "seconds": 3}

6. get_dom() - Get simplified page DOM as text
   Example: {"action": "get_dom"}

7. get_url() - Get current page URL
   Example: {"action": "get_url"}

8. done(result) - Complete task with JSON result
   Example: {"action": "done", "result": {"success": true, "logged_in": true, "notes": "Successfully logged in"}}

OUTPUT FORMAT:
You MUST output ONE JSON action at a time. Wait for the result before sending the next action.

Example conversation:
YOU: {"action": "navigate", "url": "https://login.xero.com/"}
SYSTEM: {"success": true, "url": "https://login.xero.com/identity/login"}
YOU: {"action": "fill", "selector": "input[type='email']", "value": "user@example.com"}
SYSTEM: {"success": true}
YOU: {"action": "click", "selector": "button[type='submit']"}
SYSTEM: {"success": true, "url": "https://go.xero.com/Dashboard"}
YOU: {"action": "done", "result": {"success": true, "logged_in": true, "method": "credentials"}}

IMPORTANT:
- Output ONLY valid JSON, no additional text
- Wait for action result before continuing
- If an action fails, try alternative approaches
- When task is complete, ALWAYS use the done action with a result
"""


@dataclass
class ActionResult:
    """Result from executing a browser action"""
    success: bool
    data: Dict[str, Any]
    error: Optional[str] = None
    duration_ms: int = 0


class LightpandaBrowserAgent:
    """
    Lightweight browser-use framework for Lightpanda.
    
    For bookkeeper worker ONLY - research worker keeps using browser_use_service.
    """
    
    def __init__(self, cdp_url: str = None):
        self.cdp_url = cdp_url or settings.LIGHTPANDA_URL
        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None
        self.step_count = 0
        self.history: List[Dict[str, Any]] = []
        
    async def connect(self):
        """Connect to Lightpanda via CDP."""
        from playwright.async_api import async_playwright
        
        logger.info(f"Connecting to Lightpanda at {self.cdp_url}")
        
        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.connect_over_cdp(self.cdp_url)
        self.context = await self.browser.new_context()
        self.page = await self.context.new_page()
        
        logger.info("Connected to Lightpanda successfully")
        
    async def close(self):
        """Close browser connection."""
        try:
            if self.page:
                await self.page.close()
            if self.context:
                await self.context.close()
            if self.browser:
                await self.browser.close()
            if self.playwright:
                await self.playwright.stop()
            logger.info("Browser connection closed")
        except Exception as e:
            logger.warning(f"Error closing browser: {e}")
    
    async def execute(
        self,
        task: str,
        credentials: Dict[str, str],
        task_id: Optional[str] = None,
        max_steps: int = MAX_STEPS_DEFAULT,
    ) -> Dict[str, Any]:
        """
        Execute task with LLM-driven browser automation.
        
        Args:
            task: Task prompt (from bookkeeper_prompts.py)
            credentials: {"email": ..., "password": ...}
            task_id: Task ID for timeline events
            max_steps: Maximum LLM iterations
        
        Returns:
            {
                "success": bool,
                "result": {...},  # Task-specific result
                "history": [...],  # Timeline events
                "total_duration_ms": int,
            }
        """
        start_time = datetime.now()
        self.step_count = 0
        self.history = []
        
        try:
            await self.connect()
            
            # Emit task started event
            if task_id:
                await self._emit_timeline_event(
                    task_id,
                    ds.DurableSessionEventTypes.BROWSER_EXECUTION_STARTED,
                    {
                        "executor_type": "lightpanda",
                        "max_steps": max_steps,
                    }
                )
            
            # Build initial prompt with credentials
            augmented_task = f"{task}\n\nCREDENTIALS (use when needed):\n- Email: {credentials.get('email', 'N/A')}\n- Password: {credentials.get('password', 'N/A')}"
            
            # Execute LLM loop
            result = await self._execute_llm_loop(
                augmented_task,
                task_id,
                max_steps,
            )
            
            duration_ms = int((datetime.now() - start_time).total_seconds() * 1000)
            
            # Emit task completed event
            if task_id:
                await self._emit_timeline_event(
                    task_id,
                    ds.DurableSessionEventTypes.BROWSER_EXECUTION_COMPLETED,
                    {
                        "executor_type": "lightpanda",
                        "success": result.get("success", False),
                        "duration_ms": duration_ms,
                        "steps_executed": self.step_count,
                    }
                )
            
            return {
                "success": result.get("success", False),
                "result": result.get("result", {}),
                "history": self.history,
                "total_duration_ms": duration_ms,
            }
            
        except Exception as e:
            logger.error(f"LightpandaAgent execution failed: {e}", exc_info=True)
            
            duration_ms = int((datetime.now() - start_time).total_seconds() * 1000)
            
            if task_id:
                await self._emit_timeline_event(
                    task_id,
                    ds.DurableSessionEventTypes.STEP_FAILED,
                    {
                        "error": str(e)[:500],
                        "duration_ms": duration_ms,
                    }
                )
            
            return {
                "success": False,
                "error": str(e),
                "history": self.history,
                "total_duration_ms": duration_ms,
            }
        finally:
            await self.close()
    
    async def _execute_llm_loop(
        self,
        task: str,
        task_id: Optional[str],
        max_steps: int,
    ) -> Dict[str, Any]:
        """Execute LLM-driven action loop."""
        from openai import AsyncOpenAI
        
        # Initialize LLM client
        client = AsyncOpenAI(
            api_key=settings.NEBIUS_API_KEY,
            base_url=NEBIUS_BASE_URL,
        )
        
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": task},
        ]
        
        while self.step_count < max_steps:
            self.step_count += 1
            
            # Call LLM
            try:
                response = await client.chat.completions.create(
                    model=NEBIUS_MODEL,
                    messages=messages,
                    temperature=0.3,
                    max_tokens=2048,
                )
                
                llm_output = response.choices[0].message.content.strip()
                logger.info(f"Step {self.step_count} LLM output: {llm_output[:200]}")
                
                # Parse action - extract JSON from markdown if needed
                action = self._extract_json_from_llm_output(llm_output)
                if not action:
                    logger.error(f"Failed to parse LLM output as JSON: {llm_output}")
                    return {
                        "success": False,
                        "error": f"LLM output not valid JSON: {llm_output[:200]}",
                    }
                
                # Check if done
                if action.get("action") == "done":
                    result = action.get("result", {})
                    logger.info(f"Task completed: {result}")
                    return {"success": True, "result": result}
                
                # Execute action
                action_result = await self._execute_action(action)
                
                # Record in history (format for frontend timeline compatibility)
                history_event = {
                    "type": action.get("action", "unknown"),
                    "description": self._format_action_description(action, action_result),
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "url": action_result.data.get("url", self.page.url if self.page else ""),
                    "success": action_result.success,
                    "duration_ms": action_result.duration_ms,
                }
                if not action_result.success and action_result.error:
                    history_event["error"] = action_result.error[:200]
                
                self.history.append(history_event)
                
                # Emit step event
                if task_id:
                    await self._emit_timeline_event(
                        task_id,
                        ds.DurableSessionEventTypes.STEP_COMPLETED if action_result.success else ds.DurableSessionEventTypes.STEP_FAILED,
                        {
                            "step": self.step_count,
                            "action": action.get("action"),
                            "success": action_result.success,
                            "error": action_result.error,
                        }
                    )
                
                # Add result to conversation
                messages.append({"role": "assistant", "content": llm_output})
                messages.append({
                    "role": "user",
                    "content": json.dumps(action_result.data if action_result.success else {"error": action_result.error})
                })
                
            except Exception as e:
                logger.error(f"Step {self.step_count} failed: {e}")
                return {
                    "success": False,
                    "error": f"Step {self.step_count} failed: {str(e)}",
                }
        
        # Max steps reached
        logger.warning(f"Max steps ({max_steps}) reached without completion")
        return {
            "success": False,
            "error": f"Max steps ({max_steps}) reached without task completion",
        }
    
    async def _execute_action(self, action: Dict[str, Any]) -> ActionResult:
        """Execute a single browser action."""
        action_type = action.get("action")
        start_time = datetime.now()
        
        try:
            if action_type == "navigate":
                url = action.get("url")
                await self.page.goto(url, timeout=ACTION_TIMEOUT_MS)
                duration_ms = int((datetime.now() - start_time).total_seconds() * 1000)
                return ActionResult(
                    success=True,
                    data={"url": self.page.url},
                    duration_ms=duration_ms,
                )
            
            elif action_type == "click":
                selector = action.get("selector")
                await self.page.locator(selector).first.click(timeout=ACTION_TIMEOUT_MS)
                duration_ms = int((datetime.now() - start_time).total_seconds() * 1000)
                return ActionResult(
                    success=True,
                    data={"clicked": True},
                    duration_ms=duration_ms,
                )
            
            elif action_type == "fill":
                selector = action.get("selector")
                value = action.get("value", "")
                await self.page.locator(selector).first.fill(str(value), timeout=ACTION_TIMEOUT_MS)
                duration_ms = int((datetime.now() - start_time).total_seconds() * 1000)
                return ActionResult(
                    success=True,
                    data={"filled": True},
                    duration_ms=duration_ms,
                )
            
            elif action_type == "wait":
                selector = action.get("selector")
                await self.page.locator(selector).first.wait_for(
                    state="visible",
                    timeout=ACTION_TIMEOUT_MS,
                )
                duration_ms = int((datetime.now() - start_time).total_seconds() * 1000)
                return ActionResult(
                    success=True,
                    data={"visible": True},
                    duration_ms=duration_ms,
                )
            
            elif action_type == "wait_seconds":
                seconds = action.get("seconds", 1)
                await asyncio.sleep(seconds)
                duration_ms = int((datetime.now() - start_time).total_seconds() * 1000)
                return ActionResult(
                    success=True,
                    data={"waited": seconds},
                    duration_ms=duration_ms,
                )
            
            elif action_type == "get_dom":
                # Get simplified DOM text
                dom_text = await self.page.evaluate("""
                    () => {
                        // Get visible text content
                        const text = document.body.innerText;
                        // Truncate to 5000 chars to avoid token limits
                        return text.substring(0, 5000);
                    }
                """)
                duration_ms = int((datetime.now() - start_time).total_seconds() * 1000)
                return ActionResult(
                    success=True,
                    data={"dom_text": dom_text},
                    duration_ms=duration_ms,
                )
            
            elif action_type == "get_url":
                duration_ms = int((datetime.now() - start_time).total_seconds() * 1000)
                return ActionResult(
                    success=True,
                    data={"url": self.page.url},
                    duration_ms=duration_ms,
                )
            
            else:
                return ActionResult(
                    success=False,
                    data={},
                    error=f"Unknown action type: {action_type}",
                )
        
        except Exception as e:
            duration_ms = int((datetime.now() - start_time).total_seconds() * 1000)
            logger.error(f"Action {action_type} failed: {e}")
            return ActionResult(
                success=False,
                data={},
                error=str(e),
                duration_ms=duration_ms,
            )
    
    async def _emit_timeline_event(
        self,
        task_id: str,
        event_type: str,
        payload: Dict[str, Any],
    ):
        """Emit timeline event to durable_sessions."""
        try:
            from uuid import UUID
            
            async with get_async_session() as db:
                session_id = UUID(task_id)
                fork = await ds.get_latest_fork(db, session_id=session_id)
                
                if not fork:
                    fork = await ds.create_fork(
                        db,
                        session_id=session_id,
                        created_by="lightpanda-agent",
                        reason="bookkeeper_orchestration",
                    )
                    await db.commit()
                
                await ds.append_event(
                    db,
                    session_id=session_id,
                    fork_id=fork.id,
                    event_type=event_type,
                    actor_type="agent",
                    actor_id="lightpanda-agent",
                    idempotency_key=f"lightpanda:{task_id}:{event_type}:{self.step_count}:{datetime.utcnow().isoformat()}",
                    payload=payload,
                )
                await db.commit()
        except Exception as e:
            logger.warning(f"Failed to emit timeline event: {e}")
    
    def _extract_json_from_llm_output(self, output: str) -> Optional[Dict[str, Any]]:
        """Extract JSON from LLM output, handling markdown code blocks."""
        import re
        
        # Try direct JSON parse first
        try:
            return json.loads(output)
        except json.JSONDecodeError:
            pass
        
        # Extract from markdown code block: ```json {...} ```
        markdown_match = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', output, re.DOTALL)
        if markdown_match:
            try:
                return json.loads(markdown_match.group(1))
            except json.JSONDecodeError:
                pass
        
        # Extract any JSON object from text
        json_match = re.search(r'\{.*\}', output, re.DOTALL)
        if json_match:
            try:
                return json.loads(json_match.group())
            except json.JSONDecodeError:
                pass
        
        return None
    
    def _format_action_description(self, action: Dict[str, Any], result: ActionResult) -> str:
        """Format action as human-readable description for timeline."""
        action_type = action.get("action", "unknown")
        
        if action_type == "navigate":
            url = action.get("url", "")
            return f"Navigate to {url}"
        elif action_type == "click":
            selector = action.get("selector", "")
            return f"Click element: {selector}"
        elif action_type == "fill":
            selector = action.get("selector", "")
            value_preview = str(action.get("value", ""))[:20]
            return f"Fill {selector} with '{value_preview}...'"
        elif action_type == "wait":
            selector = action.get("selector", "")
            return f"Wait for element: {selector}"
        elif action_type == "wait_seconds":
            seconds = action.get("seconds", 0)
            return f"Wait {seconds} seconds"
        elif action_type == "get_dom":
            return "Get page content"
        elif action_type == "get_url":
            return f"Get current URL: {result.data.get('url', '')}"
        elif action_type == "done":
            return "Task completed"
        else:
            return f"Action: {action_type}"


# Singleton instance
lightpanda_agent = LightpandaBrowserAgent()
