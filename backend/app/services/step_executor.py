"""
Lightpanda/Chrome Step Executor for Bookkeeper Worker

Replaces browser-use with direct Playwright + CDP browser.
Captures timeline + sparse screenshots (no video recording).

Supports:
- Lightpanda (fast, minimal JS)
- Chrome Headless (full JS support)
- Any CDP-compatible browser

Usage:
    executor = StepExecutor("http://lightpanda:9222")
    await executor.start()
    result = await executor.execute_flow("xero_login", variables)
    await executor.close()
"""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Dict, Any, List
from enum import Enum

from app.core.config import settings
from app.core.database import get_async_session
from app.services.supabase_storage import supabase_storage_service

logger = logging.getLogger(__name__)


class ExecutorType(str, Enum):
    """Browser executor types"""
    LIGHTPANDA = "lightpanda"
    CHROME_HEADLESS = "chrome_headless"
    BROWSER_USE = "browser_use"  # Legacy


@dataclass
class StepResult:
    """Result of executing a single step"""
    step_number: int
    action: str
    success: bool
    timestamp: datetime
    url: str
    screenshot_url: Optional[str] = None
    error: Optional[str] = None
    data: Dict[str, Any] = field(default_factory=dict)
    duration_ms: int = 0


@dataclass
class ExecutionResult:
    """Complete execution result with timeline"""
    task_id: str
    flow_name: str
    success: bool
    executor_type: str
    timeline: List[StepResult]
    final_url: str
    duration_ms: int
    screenshot_urls: List[str] = field(default_factory=list)


class StepExecutor:
    """
    Executes predefined step flows using Playwright + CDP browser.
    
    Steps are loaded from database (step_definitions table).
    Captures timeline + screenshots at milestones.
    """
    
    def __init__(
        self,
        browser_url: str,
        executor_type: ExecutorType = ExecutorType.LIGHTPANDA,
        task_id: Optional[str] = None,
    ):
        self.browser_url = browser_url
        self.executor_type = executor_type
        self.task_id = task_id
        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None
        self.timeline: List[StepResult] = []
        self.screenshots: List[Dict[str, Any]] = []  # For batch upload
        
    async def start(self, storage_state: Optional[Dict] = None):
        """Initialize browser connection."""
        from playwright.async_api import async_playwright

        logger.info(f"Starting {self.executor_type.value} executor")

        self.playwright = await async_playwright().start()

        try:
            # Launch browser directly (no CDP needed)
            if self.executor_type == ExecutorType.CHROME_HEADLESS:
                self.browser = await self.playwright.chromium.launch(
                    headless=True,
                    args=[
                        "--no-sandbox",
                        "--disable-gpu",
                        "--disable-dev-shm-usage",
                        "--disable-software-rasterizer",
                    ]
                )
            else:
                # Connect via CDP for Lightpanda or other CDP-compatible browsers
                self.browser = await self.playwright.chromium.connect_over_cdp(
                    self.browser_url
                )

            # Create context with optional storage state
            context_options = {}
            if storage_state:
                context_options["storage_state"] = storage_state

            self.context = await self.browser.new_context(**context_options)
            self.page = await self.context.new_page()

            logger.info("Browser connection established")

        except Exception as e:
            logger.error(f"Failed to connect to browser: {e}")
            await self._cleanup()
            raise
    
    async def execute_flow(
        self,
        flow_name: str,
        variables: Dict[str, Any],
    ) -> ExecutionResult:
        """
        Execute a complete flow with checkpointing.
        
        Args:
            flow_name: Name of the flow (e.g., 'xero_login')
            variables: Variables for substitution (e.g., {'xero_email': '...'})
            
        Returns:
            ExecutionResult with timeline and screenshots
        """
        start_time = datetime.now()
        self.timeline = []
        self.screenshots = []
        
        # Load steps from database
        steps = await self._load_steps_from_db(flow_name)
        
        if not steps:
            logger.error(f"No steps found for flow: {flow_name}")
            return ExecutionResult(
                task_id=variables.get('task_id', 'unknown'),
                flow_name=flow_name,
                success=False,
                executor_type=self.executor_type.value,
                timeline=[],
                final_url="",
                duration_ms=0,
            )
        
        logger.info(f"Executing flow '{flow_name}' with {len(steps)} steps")
        
        for step in steps:
            # Substitute variables
            step = self._substitute_variables(step, variables)
            
            # Execute step
            result = await self._execute_step(step)
            self.timeline.append(result)
            
            # Capture screenshot if milestone
            if step.get('milestone', False) and self.page:
                try:
                    screenshot_data = await self.page.screenshot()
                    self.screenshots.append({
                        'step_number': step['step_number'],
                        'data': screenshot_data,
                    })
                    result.data['screenshot_captured'] = True
                except Exception as e:
                    logger.warning(f"Failed to capture screenshot: {e}")
            
            # Check for failure
            if not result.success:
                logger.error(f"Step {step['step_number']} failed: {result.error}")
                break
        
        duration = int((datetime.now() - start_time).total_seconds() * 1000)
        final_url = self.page.url if self.page else ""
        
        # Upload screenshots to Supabase
        screenshot_urls = await self._upload_screenshots(variables.get('attempt_count', 1))
        
        return ExecutionResult(
            task_id=variables.get('task_id', 'unknown'),
            flow_name=flow_name,
            success=all(s.success for s in self.timeline),
            executor_type=self.executor_type.value,
            timeline=self.timeline,
            final_url=final_url,
            duration_ms=duration,
            screenshot_urls=screenshot_urls,
        )
    
    async def _execute_step(self, step: Dict[str, Any]) -> StepResult:
        """Execute a single step."""
        start_time = datetime.now()
        step_num = step['step_number']
        action = step['action']
        
        try:
            if action == 'navigate':
                await self._action_navigate(step)
                
            elif action == 'click':
                await self._action_click(step)
                
            elif action == 'fill':
                await self._action_fill(step)
                
            elif action == 'wait_for_selector':
                await self._action_wait_for_selector(step)
                
            elif action == 'wait':
                await self._action_wait(step)
                
            elif action == 'check_login_state':
                await self._action_check_login_state(step)
                
            elif action == 'screenshot':
                # Handled at flow level
                pass
                
            else:
                logger.warning(f"Unknown action: {action}")
                
            duration = int((datetime.now() - start_time).total_seconds() * 1000)
            
            return StepResult(
                step_number=step_num,
                action=action,
                success=True,
                timestamp=start_time,
                url=self.page.url if self.page else "",
                duration_ms=duration,
                data={'selector': step.get('selector')},
            )
            
        except Exception as e:
            duration = int((datetime.now() - start_time).total_seconds() * 1000)
            
            return StepResult(
                step_number=step_num,
                action=action,
                success=False,
                timestamp=start_time,
                url=self.page.url if self.page else "",
                error=str(e),
                duration_ms=duration,
            )
    
    async def _action_navigate(self, step: Dict[str, Any]):
        """Navigate to URL."""
        url = step.get('value') or step.get('url')
        timeout = step.get('timeout', 15000)
        
        logger.debug(f"Navigating to: {url}")
        await self.page.goto(url, timeout=timeout)
    
    async def _action_click(self, step: Dict[str, Any]):
        """Click element."""
        selector = step['selector']
        timeout = step.get('timeout', 10000)
        
        logger.debug(f"Clicking: {selector}")
        await self.page.locator(selector).first.click(timeout=timeout)
    
    async def _action_fill(self, step: Dict[str, Any]):
        """Fill input field."""
        selector = step['selector']
        value = step.get('value', '')
        timeout = step.get('timeout', 5000)
        
        logger.debug(f"Filling {selector} with value length: {len(str(value))}")
        await self.page.locator(selector).first.fill(str(value), timeout=timeout)
    
    async def _action_wait_for_selector(self, step: Dict[str, Any]):
        """Wait for element to appear."""
        selector = step['selector']
        timeout = step.get('timeout', 10000)
        
        logger.debug(f"Waiting for selector: {selector}")
        await self.page.locator(selector).first.wait_for(
            state='visible',
            timeout=timeout
        )
    
    async def _action_wait(self, step: Dict[str, Any]):
        """Wait for specified milliseconds."""
        ms = step.get('ms', step.get('wait_time_ms', 1000))
        
        logger.debug(f"Waiting {ms}ms")
        await asyncio.sleep(ms / 1000)
    
    async def _action_check_login_state(self, step: Dict[str, Any]):
        """Check if already logged in."""
        # Try to find dashboard indicator
        dashboard_selectors = [
            '[data-testid="xero-dashboard"]',
            'text=Dashboard',
            '.xero-dashboard',
        ]
        
        is_logged_in = False
        for selector in dashboard_selectors:
            try:
                visible = await self.page.locator(selector).first.is_visible(
                    timeout=2000
                )
                if visible:
                    is_logged_in = True
                    break
            except:
                continue
        
        logger.debug(f"Login state check: logged_in={is_logged_in}")
        
        if is_logged_in and step.get('condition'):
            # Handle "skip to end" condition
            logger.info("Already logged in, skipping remaining steps")
            # Mark remaining steps as skipped
    
    async def _load_steps_from_db(self, flow_name: str) -> List[Dict[str, Any]]:
        """Load step definitions from database."""
        from sqlalchemy import select, asc
        from app.models.task import StepDefinition
        
        async with get_async_session() as db:
            result = await db.execute(
                select(StepDefinition)
                .where(StepDefinition.flow_name == flow_name)
                .order_by(asc(StepDefinition.step_number))
            )
            
            steps = []
            for row in result.scalars():
                steps.append({
                    'step_number': row.step_number,
                    'action': row.action,
                    'selector': row.selector,
                    'value': row.value,
                    'milestone': row.milestone,
                    'timeout': row.timeout,
                    'retry_count': row.retry_count,
                    'condition': row.condition,
                })
            
            return steps
    
    def _substitute_variables(self, step: Dict[str, Any], variables: Dict[str, Any]) -> Dict[str, Any]:
        """Substitute {{variable}} placeholders in step."""
        import re
        
        step = step.copy()
        
        for key in ['selector', 'value']:
            if step.get(key):
                value = str(step[key])
                # Find all {{variable}} patterns
                matches = re.findall(r'\{\{(\w+)\}\}', value)
                for var_name in matches:
                    if var_name in variables:
                        value = value.replace(f'{{{var_name}}}', str(variables[var_name]))
                step[key] = value
        
        return step
    
    async def _upload_screenshots(self, attempt_count: int = 1) -> List[str]:
        """Upload captured screenshots to Supabase."""
        if not self.screenshots or not self.task_id:
            return []
        
        urls = []
        for screenshot in self.screenshots:
            url = await supabase_storage_service.upload_screenshot(
                task_id=self.task_id,
                step_number=screenshot['step_number'],
                screenshot_data=screenshot['data'],
                attempt_count=attempt_count,
                executor_type=self.executor_type.value,
            )
            if url:
                urls.append(url)
        
        return urls
    
    async def _cleanup(self):
        """Cleanup browser resources."""
        try:
            if self.context:
                await self.context.close()
            if self.browser:
                await self.browser.close()
            if self.playwright:
                await self.playwright.stop()
        except Exception as e:
            logger.warning(f"Error during cleanup: {e}")
    
    async def close(self):
        """Close browser connection."""
        await self._cleanup()
        logger.info("Browser connection closed")
