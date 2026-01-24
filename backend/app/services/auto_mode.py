"""
Auto Mode Orchestrator

The main orchestration service for Auto mode that:
1. Receives messages with attachments
2. Routes to LLM intent classifier
3. Generates responses or action proposals
4. Handles action execution with containers
5. Returns results to chat

This is the brain of the intelligent agent switching.
"""
import logging
import json
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime
from uuid import UUID
from dataclasses import dataclass, asdict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.intent_router import classify_intent, IntentClassification, get_action_category
from app.services.agent_session import AgentSessionManager, get_session_manager
from app.services.growth_llm import get_growth_llm
from app.models.agent_session import (
    AgentSession,
    AgentActionLog,
    ContainerType,
    ActionLogStatus,
    IntentType,
)

logger = logging.getLogger(__name__)


# =============================================================================
# AUTO MODE RESPONSE TYPES
# =============================================================================

@dataclass
class ActionProposal:
    """A proposed action to be confirmed by user."""
    id: str  # Action log ID
    action_type: str
    title: str
    description: str
    target_type: Optional[str]
    target_id: Optional[str]
    target_name: Optional[str]
    payload: Dict[str, Any]
    confidence: float
    reasoning: str
    requires_confirmation: bool
    auto_execute_eligible: bool  # Can this be auto-executed?


@dataclass
class BrowserExecutionStep:
    """A single step in browser execution."""
    action: str  # navigate, click, type, extract, etc.
    description: str  # Human-readable description
    url: Optional[str] = None
    element: Optional[str] = None
    duration_ms: Optional[int] = None
    screenshot: Optional[str] = None  # base64 if captured
    success: bool = True
    error: Optional[str] = None


@dataclass
class AutoModeResponse:
    """Response from Auto mode processing."""
    success: bool
    intent_type: str  # question, browser_action, code_action, data_action

    # For questions - the answer
    content: Optional[str] = None

    # For actions - the proposal (only for data_action now)
    action_proposal: Optional[ActionProposal] = None

    # Session info
    session_id: Optional[str] = None
    auto_execute_enabled: bool = False

    # Error handling
    error: Optional[str] = None

    # Metadata
    model: Optional[str] = None
    intent_confidence: float = 0.0

    # Direct execution results (for browser_action, code_action)
    execution_id: Optional[str] = None
    thinking: Optional[str] = None  # LLM reasoning (collapsible)
    thinking_duration_ms: Optional[int] = None  # How long thinking took
    steps: Optional[List[BrowserExecutionStep]] = None  # Execution steps (collapsible)
    trace_id: Optional[str] = None  # Link to full trace
    extracted_data: Optional[Dict[str, Any]] = None  # Data extracted from execution


# =============================================================================
# AUTO MODE ORCHESTRATOR
# =============================================================================

class AutoModeOrchestrator:
    """
    Main orchestrator for Auto mode.
    
    Handles the full flow from message to response/action.
    """
    
    def __init__(self, db: AsyncSession):
        self.db = db
        self.session_manager = AgentSessionManager(db)
        self.llm = get_growth_llm()
    
    async def process_message(
        self,
        chat_session_id: str,
        message: str,
        attachments: Optional[List[Dict[str, Any]]] = None,
        conversation_history: Optional[List[Dict[str, str]]] = None,
        user_id: Optional[str] = None,
    ) -> AutoModeResponse:
        """
        Process a message in Auto mode.
        
        This is the main entry point for Auto mode processing.
        
        Args:
            chat_session_id: The chat session ID
            message: User's message
            attachments: Attached entities (leads, signals, etc.)
            conversation_history: Previous messages for context
            user_id: User ID for session tracking
            
        Returns:
            AutoModeResponse with either content or action proposal
        """
        try:
            # Get or create agent session
            session = await self.session_manager.get_or_create_session(
                chat_session_id=chat_session_id,
                user_id=user_id,
                mode="auto",
            )
            
            # Update session context with attachments
            await self.session_manager.update_session_context(
                session=session,
                attachments=attachments,
            )
            
            # Classify intent
            classification = await classify_intent(
                message=message,
                attachments=attachments,
                conversation_history=conversation_history,
                session_context=session.context_snapshot,
                db_session=self.db,
            )
            
            logger.info(f"Intent: {classification.intent_type} (confidence: {classification.confidence})")
            
            # Route based on intent
            if classification.intent_type == IntentType.QUESTION.value:
                return await self._handle_question(
                    session=session,
                    message=message,
                    attachments=attachments,
                    conversation_history=conversation_history,
                    classification=classification,
                )
            elif classification.intent_type in ["browser_action", "code_action"]:
                # Direct execution for browser/code actions (like Browser mode)
                return await self._handle_direct_execution(
                    session=session,
                    message=message,
                    attachments=attachments,
                    classification=classification,
                )
            else:
                # data_action goes through proposal flow
                return await self._handle_action(
                    session=session,
                    message=message,
                    attachments=attachments,
                    classification=classification,
                )
                
        except Exception as e:
            logger.exception(f"Auto mode processing error: {e}")
            return AutoModeResponse(
                success=False,
                intent_type="question",
                error=str(e),
            )
    
    async def _handle_question(
        self,
        session: AgentSession,
        message: str,
        attachments: Optional[List[Dict[str, Any]]],
        conversation_history: Optional[List[Dict[str, str]]],
        classification: IntentClassification,
    ) -> AutoModeResponse:
        """Handle a question intent - generate a response."""
        
        # Build context-aware prompt
        system_prompt = self._build_question_system_prompt(session, attachments)
        
        # Add attachment context to the message
        enhanced_message = self._enhance_message_with_attachments(message, attachments)
        
        # Generate response
        result = await self.llm.generate(
            prompt=enhanced_message,
            system_prompt=system_prompt,
            temperature=0.7,
            max_tokens=1500,
        )
        
        if result.get("success"):
            return AutoModeResponse(
                success=True,
                intent_type="question",
                content=result.get("content"),
                session_id=str(session.id),
                auto_execute_enabled=session.auto_execute,
                model=result.get("model"),
                intent_confidence=classification.confidence,
            )
        else:
            return AutoModeResponse(
                success=False,
                intent_type="question",
                error=result.get("error", "Failed to generate response"),
            )
    
    async def _handle_action(
        self,
        session: AgentSession,
        message: str,
        attachments: Optional[List[Dict[str, Any]]],
        classification: IntentClassification,
    ) -> AutoModeResponse:
        """Handle an action intent - create action proposal."""
        
        # Generate action details using LLM
        action_details = await self._generate_action_details(
            classification=classification,
            attachments=attachments,
            message=message,
        )
        
        # Log the action
        action_log = await self.session_manager.log_action(
            session=session,
            classification=classification,
            user_message=message,
            attachments=attachments,
        )
        
        # Update action log with generated details
        action_log.action_title = action_details.get("title", classification.action_type)
        action_log.action_description = action_details.get("description", "")
        action_log.action_payload = {
            **classification.parameters,
            **action_details.get("payload", {}),
        }
        
        # Create proposal
        proposal = ActionProposal(
            id=str(action_log.id),
            action_type=classification.action_type or "unknown",
            title=action_details.get("title", classification.action_type or "Action"),
            description=action_details.get("description", classification.reasoning),
            target_type=action_log.target_type,
            target_id=action_log.target_id,
            target_name=action_log.target_name,
            payload=action_log.action_payload,
            confidence=classification.confidence,
            reasoning=classification.reasoning,
            requires_confirmation=classification.requires_confirmation,
            auto_execute_eligible=self._is_auto_execute_eligible(classification),
        )
        
        return AutoModeResponse(
            success=True,
            intent_type=classification.intent_type,
            content=action_details.get("explanation"),  # Brief explanation of proposed action
            action_proposal=proposal,
            session_id=str(session.id),
            auto_execute_enabled=session.auto_execute,
            intent_confidence=classification.confidence,
        )

    async def _handle_direct_execution(
        self,
        session: AgentSession,
        message: str,
        attachments: Optional[List[Dict[str, Any]]],
        classification: IntentClassification,
    ) -> AutoModeResponse:
        """
        Handle browser/code actions with direct execution (no proposal needed).

        This mimics Browser mode's direct execution pattern:
        1. Execute immediately
        2. Return results with thinking, steps, extracted_data
        """
        import time
        import uuid

        execution_id = str(uuid.uuid4())[:8]
        start_time = time.time()

        # Log the action for tracking
        action_log = await self.session_manager.log_action(
            session=session,
            classification=classification,
            user_message=message,
            attachments=attachments,
        )

        try:
            if classification.intent_type == "browser_action":
                result = await self._execute_browser_direct(
                    session=session,
                    action_log=action_log,
                    message=message,
                    classification=classification,
                )
            else:  # code_action
                result = await self._execute_code_direct(
                    session=session,
                    action_log=action_log,
                    message=message,
                    classification=classification,
                )

            thinking_duration_ms = int((time.time() - start_time) * 1000)

            # Parse steps from result if available
            steps = None
            if result.get("steps"):
                steps = [
                    BrowserExecutionStep(
                        action=step.get("action", "step"),
                        description=step.get("description", ""),
                        url=step.get("url"),
                        element=step.get("element"),
                        duration_ms=step.get("duration_ms"),
                        success=step.get("success", True),
                        error=step.get("error"),
                    )
                    for step in result.get("steps", [])
                ]

            return AutoModeResponse(
                success=result.get("success", False),
                intent_type=classification.intent_type,
                content=result.get("content") or result.get("summary"),
                session_id=str(session.id),
                auto_execute_enabled=session.auto_execute,
                model=result.get("model"),
                intent_confidence=classification.confidence,
                execution_id=execution_id,
                thinking=result.get("thinking") or classification.reasoning,
                thinking_duration_ms=thinking_duration_ms,
                steps=steps,
                trace_id=result.get("trace_id"),
                extracted_data=result.get("extracted_data"),
                error=result.get("error"),
            )

        except Exception as e:
            logger.exception(f"Direct execution error: {e}")
            return AutoModeResponse(
                success=False,
                intent_type=classification.intent_type,
                error=str(e),
                session_id=str(session.id),
                execution_id=execution_id,
            )

    async def _execute_browser_direct(
        self,
        session: AgentSession,
        action_log: AgentActionLog,
        message: str,
        classification: IntentClassification,
    ) -> Dict[str, Any]:
        """Execute browser action directly and return results."""
        from app.core.config import settings
        from app.services.growth_worker import execute_growth_browser_task, parse_browser_result

        # Get or create browser container
        container = await self.session_manager.get_or_create_container(
            session=session,
            container_type=ContainerType.BROWSER,
        )

        # Start execution tracking
        await self.session_manager.start_action_execution(action_log, container)

        logger.info(f"Direct browser execution for: {message[:100]}")

        # Build task description
        prompt = self._build_browser_task_prompt(message, classification)

        # Execute browser task
        result = await execute_growth_browser_task(
            prompt=prompt,
            task_name=f"auto-browser-{action_log.id}",
            platform=classification.parameters.get("platform"),
            use_auth=bool(classification.parameters.get("use_auth")),
            record_session=True,
            service_url=settings.AGENT_BROWSER_SERVICE_URL or settings.BROWSER_SERVICE_URL,
        )

        parsed = parse_browser_result(result)

        # Complete action
        success = "error" not in parsed
        await self.session_manager.complete_action(
            action_log=action_log,
            result=result,
            success=success,
            error_message=parsed.get("error") if not success else None,
        )

        # Build response
        steps = []
        if result.get("history"):
            for idx, step in enumerate(result.get("history", [])):
                steps.append({
                    "action": step.get("action", "step"),
                    "description": step.get("description", f"Step {idx + 1}"),
                    "url": step.get("url"),
                    "success": step.get("success", True),
                    "error": step.get("error"),
                })

        return {
            "success": success,
            "content": parsed.get("summary") or f"Browser task completed: {message[:50]}...",
            "thinking": classification.reasoning,
            "steps": steps,
            "extracted_data": parsed.get("extracted_data") or result.get("output"),
            "trace_id": str(action_log.id),
            "error": parsed.get("error"),
        }

    async def _execute_code_direct(
        self,
        session: AgentSession,
        action_log: AgentActionLog,
        message: str,
        classification: IntentClassification,
    ) -> Dict[str, Any]:
        """Execute code action directly via browser-service code endpoint."""
        import httpx
        from app.core.config import settings

        # Get or create code container
        container = await self.session_manager.get_or_create_container(
            session=session,
            container_type=ContainerType.CODE,
        )

        # Start execution tracking
        await self.session_manager.start_action_execution(action_log, container)

        logger.info(f"Direct code execution for: {message[:100]}")

        # Call browser-service code/generate endpoint
        service_url = settings.AGENT_BROWSER_SERVICE_URL or settings.BROWSER_SERVICE_URL
        if not service_url:
            return {
                "success": False,
                "error": "Browser service URL not configured",
            }

        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(
                    f"{service_url}/code/generate",
                    json={
                        "prompt": message,
                        "language": classification.parameters.get("language", "python"),
                        "execute": True,
                        "show_in_terminal": True,
                    }
                )
                response.raise_for_status()
                result = response.json()

            success = result.get("success", False)

            # Complete action
            await self.session_manager.complete_action(
                action_log=action_log,
                result=result,
                success=success,
                error_message=result.get("error") if not success else None,
            )

            # Build content
            content_parts = []
            if result.get("generated_code"):
                lang = result.get("language", "python")
                content_parts.append(f"**Generated Code:**\n```{lang}\n{result['generated_code']}\n```")
            if result.get("output"):
                content_parts.append(f"**Output:**\n```\n{result['output']}\n```")
            if result.get("error"):
                content_parts.append(f"**Error:**\n```\n{result['error']}\n```")

            return {
                "success": success,
                "content": "\n\n".join(content_parts) if content_parts else "Code executed successfully",
                "thinking": classification.reasoning,
                "steps": [
                    {
                        "action": "generate",
                        "description": "Generated code from prompt",
                        "success": bool(result.get("generated_code")),
                    },
                    {
                        "action": "execute",
                        "description": "Executed code in terminal",
                        "duration_ms": result.get("duration_ms"),
                        "success": success,
                        "error": result.get("error"),
                    },
                ],
                "extracted_data": {
                    "generated_code": result.get("generated_code"),
                    "output": result.get("output"),
                    "language": result.get("language"),
                },
                "trace_id": str(action_log.id),
                "error": result.get("error"),
            }

        except Exception as e:
            logger.exception(f"Code execution error: {e}")
            await self.session_manager.complete_action(
                action_log=action_log,
                result={},
                success=False,
                error_message=str(e),
            )
            return {
                "success": False,
                "error": str(e),
            }

    def _build_browser_task_prompt(
        self,
        message: str,
        classification: IntentClassification,
    ) -> str:
        """Build browser-use task prompt from user message."""
        params = classification.parameters or {}
        lines = [
            "You are a web automation agent. Execute the user's request.",
            f"",
            f"USER REQUEST: {message}",
        ]

        if params.get("target_url"):
            lines.append(f"TARGET URL: {params['target_url']}")
        if params.get("platform"):
            lines.append(f"PLATFORM: {params['platform']}")

        lines.append("")
        lines.append("Execute the task and return results. Extract any relevant data.")

        return "\n".join(lines)

    async def _generate_action_details(
        self,
        classification: IntentClassification,
        attachments: Optional[List[Dict[str, Any]]],
        message: str,
    ) -> Dict[str, Any]:
        """Generate detailed action parameters using LLM."""
        
        # Build prompt for action generation
        prompt = f"""Based on the user's request, generate the details for this action.

USER REQUEST: {message}

DETECTED ACTION TYPE: {classification.action_type}
DETECTED PARAMETERS: {json.dumps(classification.parameters, indent=2)}

"""
        
        # Add attachment context
        if attachments:
            prompt += "ATTACHMENTS:\n"
            for att in attachments:
                prompt += f"- {att.get('type')}: {att.get('name')}\n"
                if att.get("content"):
                    try:
                        content = json.loads(att["content"]) if isinstance(att["content"], str) else att["content"]
                        if att.get("type") == "lead":
                            prompt += f"  Email: {content.get('email', 'N/A')}\n"
                            prompt += f"  LinkedIn: {content.get('linkedin_url', 'N/A')}\n"
                            prompt += f"  Company: {content.get('company_name', 'N/A')}\n"
                    except:
                        pass
        
        prompt += """
Generate the action details as JSON:
{
  "title": "Short action title",
  "description": "What this action will do",
  "explanation": "Brief explanation to show the user",
  "payload": {
    // Action-specific parameters
    // For send_linkedin_message: to, message, profile_url
    // For send_email: to, subject, body
    // For code actions: code, description
    // etc.
  }
}"""
        
        system_prompt = """You are an action generator for a Growth Engine assistant.
Generate specific, actionable details for the requested action.
Be concise but complete. Include all necessary parameters.
For messages/emails, write professional, personalized content based on the context.
Return valid JSON only."""
        
        result = await self.llm.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            temperature=0.6,
            max_tokens=1500,
            response_format="json",
        )
        
        if result.get("success"):
            content = result.get("content", {})
            if isinstance(content, str):
                try:
                    content = json.loads(content)
                except:
                    content = {"title": classification.action_type, "description": ""}
            return content
        
        return {
            "title": classification.action_type,
            "description": classification.reasoning,
            "payload": classification.parameters,
        }
    
    def _is_auto_execute_eligible(self, classification: IntentClassification) -> bool:
        """Determine if an action is safe for auto-execution."""
        # High confidence required
        if classification.confidence < 0.8:
            return False
        
        # Some actions are never auto-executed
        dangerous_actions = [
            "send_email",  # Could spam
            "delete_lead",
            "delete_signal",
            "post_linkedin",  # Public posting
            "post_twitter",
        ]
        
        if classification.action_type in dangerous_actions:
            return False
        
        return True
    
    def _build_question_system_prompt(
        self,
        session: AgentSession,
        attachments: Optional[List[Dict[str, Any]]],
    ) -> str:
        """Build system prompt for question answering."""

        prompt = """You are a helpful Growth Engine assistant.

You can help users with:
- Analyzing data and documents they provide
- Answering questions about B2B sales and marketing
- Providing GTM strategy advice
- Explaining concepts and insights

IMPORTANT: If the user's question requires:
- Web searching → Say "Let me search the web for that" and provide what you know
- Email access → Say "I'll check that for you" and provide general guidance
- Real-time data → Provide your best knowledge and note it may not be current

Be helpful, concise, and practical. Keep responses under 400 words.
If attachments are provided, analyze them thoroughly.
"""

        # Add session context
        context = session.context_snapshot or {}
        if context.get("attached_leads"):
            prompt += f"\n\nSession has {len(context['attached_leads'])} lead(s) attached."
        if context.get("code_variables"):
            prompt += f"\n\nCode session has variables: {list(context['code_variables'].keys())}"

        return prompt
    
    def _enhance_message_with_attachments(
        self,
        message: str,
        attachments: Optional[List[Dict[str, Any]]],
    ) -> str:
        """Add attachment context to user message."""
        
        if not attachments:
            return message
        
        enhanced = message + "\n\n---\nATTACHED DATA:\n"
        
        for att in attachments:
            att_type = att.get("type", "unknown")
            att_name = att.get("name", "unnamed")
            enhanced += f"\n[{att_type.upper()}: {att_name}]\n"
            
            if att.get("content"):
                try:
                    content = json.loads(att["content"]) if isinstance(att["content"], str) else att["content"]
                    # Include relevant fields based on type
                    if att_type == "lead":
                        for key in ["email", "company_name", "job_title", "linkedin_url", "stage", "notes"]:
                            if content.get(key):
                                enhanced += f"  {key}: {content[key]}\n"
                    elif att_type == "signal":
                        for key in ["platform", "content", "author_name", "intent_score"]:
                            if content.get(key):
                                value = content[key]
                                if key == "content" and len(str(value)) > 300:
                                    value = str(value)[:300] + "..."
                                enhanced += f"  {key}: {value}\n"
                    elif att_type == "playbook":
                        for key in ["name", "description", "icp", "trigger_source"]:
                            if content.get(key):
                                enhanced += f"  {key}: {content[key]}\n"
                    elif att_type == "artifact":
                        enhanced += f"  type: {content.get('artifact_type', 'N/A')}\n"
                        if content.get("content"):
                            preview = str(content["content"])[:200]
                            enhanced += f"  content_preview: {preview}...\n"
                except:
                    pass
        
        return enhanced
    
    # =========================================================================
    # ACTION EXECUTION
    # =========================================================================
    
    async def execute_action(
        self,
        action_log_id: str,
        auto_executed: bool = False,
    ) -> Dict[str, Any]:
        """
        Execute an approved action.
        
        Args:
            action_log_id: ID of the action to execute
            auto_executed: Whether this was auto-executed
            
        Returns:
            Execution result
        """
        # Get action log
        action_log = await self.db.get(AgentActionLog, UUID(action_log_id))
        if not action_log:
            return {"success": False, "error": "Action not found"}
        
        # Get session
        session = await self.db.get(AgentSession, action_log.agent_session_id)
        if not session:
            return {"success": False, "error": "Session not found"}
        
        # Approve the action
        await self.session_manager.approve_action(action_log, auto_approved=auto_executed)
        
        # Determine container type needed
        action_category = get_action_category(action_log.action_type or "")
        
        try:
            if action_category == "browser_action":
                return await self._execute_browser_action(session, action_log)
            elif action_category == "code_action":
                return await self._execute_code_action(session, action_log)
            elif action_category == "data_action":
                return await self._execute_data_action(action_log)
            else:
                return {"success": False, "error": f"Unknown action category: {action_category}"}
                
        except Exception as e:
            logger.exception(f"Action execution error: {e}")
            await self.session_manager.complete_action(
                action_log=action_log,
                result={},
                success=False,
                error_message=str(e),
            )
            return {"success": False, "error": str(e)}
    
    async def _execute_browser_action(
        self,
        session: AgentSession,
        action_log: AgentActionLog,
    ) -> Dict[str, Any]:
        """Execute a browser action using browser worker container."""

        # Get or create browser container
        container = await self.session_manager.get_or_create_container(
            session=session,
            container_type=ContainerType.BROWSER,
        )

        # Start execution
        await self.session_manager.start_action_execution(action_log, container)

        from app.core.config import settings
        from app.services.growth_worker import execute_growth_browser_task, parse_browser_result

        logger.info(f"Executing browser action: {action_log.action_type}")

        prompt = self._build_browser_action_prompt(action_log)
        result = await execute_growth_browser_task(
            prompt=prompt,
            task_name=f"auto-mode-{action_log.id}",
            platform=action_log.action_payload.get("platform"),
            use_auth=bool(action_log.action_payload.get("use_auth")),
            record_session=True,
            service_url=settings.AGENT_BROWSER_SERVICE_URL or settings.BROWSER_SERVICE_URL,
        )

        parsed = parse_browser_result(result)
        if "error" in parsed:
            await self.session_manager.complete_action(
                action_log=action_log,
                result=result,
                success=False,
                error_message=parsed.get("message") or parsed.get("error"),
            )
            return {
                "success": False,
                "error": parsed.get("message") or parsed.get("error"),
            }

        result = {
            "success": True,
            "summary": f"Browser action '{action_log.action_type}' completed",
            "details": parsed,
        }

        # Complete action
        await self.session_manager.complete_action(
            action_log=action_log,
            result=result,
            success=True,
        )

        # Update browser state
        await self.session_manager.update_browser_state(
            session=session,
            action_log=action_log,
        )

        return result

    
    async def _execute_code_action(
        self,
        session: AgentSession,
        action_log: AgentActionLog,
    ) -> Dict[str, Any]:
        """Execute a code action using code sandbox container."""
        
        # Get or create code container
        container = await self.session_manager.get_or_create_container(
            session=session,
            container_type=ContainerType.CODE,
        )
        
        # Start execution
        await self.session_manager.start_action_execution(action_log, container)
        
        # TODO: Actually execute code in sandbox
        # For now, simulate execution
        logger.info(f"Executing code action: {action_log.action_type}")
        
        # Simulate result
        result = {
            "success": True,
            "summary": f"Code action '{action_log.action_type}' completed",
            "output": "Simulated output",
            "variables": {},
        }
        
        # Complete action
        await self.session_manager.complete_action(
            action_log=action_log,
            result=result,
            success=True,
        )
        
        # Update code session variables
        await self.session_manager.update_code_variables(
            session=session,
            variables=result.get("variables", {}),
            action_log=action_log,
        )
        
        return result
    
    def _build_browser_action_prompt(self, action_log: AgentActionLog) -> str:
        """Build a browser-use prompt for the requested action."""
        payload = action_log.action_payload or {}
        target_name = payload.get("target_name") or action_log.target_name or ""
        target_company = payload.get("target_company") or payload.get("company") or ""
        target_website = payload.get("target_website") or payload.get("website") or ""
        research_scope = payload.get("research_scope") or []

        lines = [
            "You are a web research agent. Follow the user's request precisely.",
            f"Action type: {action_log.action_type}",
        ]
        if target_name:
            lines.append(f"Target person: {target_name}")
        if target_company:
            lines.append(f"Target company: {target_company}")
        if target_website:
            lines.append(f"Target website: {target_website}")
        if research_scope:
            lines.append(f"Research scope: {', '.join(research_scope)}")

        lines.append("Return findings as JSON with keys: summary, highlights, sources.")
        return "\n".join(lines)

    async def _execute_data_action(
        self,
        action_log: AgentActionLog,
    ) -> Dict[str, Any]:
        """Execute a data action against the database."""
        
        # Start execution
        await self.session_manager.start_action_execution(action_log)
        
        # TODO: Actually execute data modification
        # This would call the existing agent_collaboration service
        logger.info(f"Executing data action: {action_log.action_type}")
        
        # Simulate result
        result = {
            "success": True,
            "summary": f"Data action '{action_log.action_type}' completed",
        }
        
        # Complete action
        await self.session_manager.complete_action(
            action_log=action_log,
            result=result,
            success=True,
        )
        
        return result
    
    async def cancel_action(self, action_log_id: str) -> Dict[str, Any]:
        """Cancel a proposed action."""
        action_log = await self.db.get(AgentActionLog, UUID(action_log_id))
        if not action_log:
            return {"success": False, "error": "Action not found"}
        
        await self.session_manager.cancel_action(action_log)
        return {"success": True, "message": "Action cancelled"}
    
    async def toggle_auto_execute(
        self,
        chat_session_id: str,
        enabled: bool,
    ) -> Dict[str, Any]:
        """Toggle auto-execute for a session."""
        result = await self.db.execute(
            select(AgentSession)
            .where(AgentSession.chat_session_id == chat_session_id)
            .where(AgentSession.status == "active")
        )
        session = result.scalar_one_or_none()
        
        if not session:
            return {"success": False, "error": "Session not found"}
        
        await self.session_manager.toggle_auto_execute(session, enabled)
        return {"success": True, "auto_execute": enabled}


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

async def process_auto_mode_message(
    db: AsyncSession,
    chat_session_id: str,
    message: str,
    attachments: Optional[List[Dict[str, Any]]] = None,
    conversation_history: Optional[List[Dict[str, str]]] = None,
    user_id: Optional[str] = None,
) -> AutoModeResponse:
    """
    Convenience function to process a message in Auto mode.
    
    Args:
        db: Database session
        chat_session_id: Chat session ID
        message: User message
        attachments: Attached entities
        conversation_history: Previous messages
        user_id: User ID
        
    Returns:
        AutoModeResponse
    """
    orchestrator = AutoModeOrchestrator(db)
    return await orchestrator.process_message(
        chat_session_id=chat_session_id,
        message=message,
        attachments=attachments,
        conversation_history=conversation_history,
        user_id=user_id,
    )
