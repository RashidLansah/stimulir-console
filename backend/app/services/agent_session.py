"""
Agent Session Service

Manages durable sessions for Auto mode:
- Container lifecycle (browser workers, code sandboxes)
- Action logging and history
- Session context persistence
- Auto-execute orchestration
"""
import logging
import asyncio
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime, timedelta
from uuid import UUID
import os

# Docker is optional - will simulate containers if not available
try:
    import docker
    DOCKER_AVAILABLE = True
except ImportError:
    docker = None
    DOCKER_AVAILABLE = False

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_, desc

from app.models.agent_session import (
    AgentSession,
    AgentWorkerContainer,
    AgentActionLog,
    ContainerType,
    ContainerStatus,
    ActionLogStatus,
    IntentType,
)
from app.services.intent_router import IntentClassification, classify_intent

logger = logging.getLogger(__name__)

# Docker configuration
DOCKER_NETWORK = os.getenv("AGENT_DOCKER_NETWORK", "stimulir-agents")
BROWSER_IMAGE = os.getenv("BROWSER_WORKER_IMAGE", "stimulir/browser-worker:latest")
CODE_SANDBOX_IMAGE = os.getenv("CODE_SANDBOX_IMAGE", "stimulir/code-sandbox:latest")


# =============================================================================
# AGENT SESSION MANAGER
# =============================================================================

class AgentSessionManager:
    """
    Manages agent sessions with container orchestration.
    
    Handles:
    - Session creation and lifecycle
    - Container spawning and management
    - Action execution routing
    - Context accumulation
    """
    
    def __init__(self, db: AsyncSession):
        self.db = db
        self._docker_client = None
    
    @property
    def docker_client(self):
        """Lazy-load Docker client."""
        if not DOCKER_AVAILABLE:
            return None
        if self._docker_client is None:
            try:
                self._docker_client = docker.from_env()
            except Exception as e:
                logger.warning(f"Docker client initialization failed: {e}")
                self._docker_client = None
        return self._docker_client
    
    # =========================================================================
    # SESSION MANAGEMENT
    # =========================================================================
    
    async def get_or_create_session(
        self,
        chat_session_id: str,
        user_id: Optional[str] = None,
        mode: str = "auto",
        auto_execute: bool = False,
    ) -> AgentSession:
        """
        Get existing session or create a new one.
        
        Args:
            chat_session_id: ID of the chat session
            user_id: User who owns this session
            mode: Session mode (auto, browser, code)
            auto_execute: Whether to auto-execute actions
            
        Returns:
            AgentSession instance
        """
        # Check for existing session
        result = await self.db.execute(
            select(AgentSession)
            .where(AgentSession.chat_session_id == chat_session_id)
            .where(AgentSession.status == "active")
        )
        session = result.scalar_one_or_none()
        
        if session:
            # Update last activity
            session.last_activity_at = datetime.utcnow()
            return session
        
        # Create new session
        session = AgentSession(
            chat_session_id=chat_session_id,
            user_id=user_id,
            mode=mode,
            auto_execute=auto_execute,
            context_snapshot={
                "attached_leads": [],
                "attached_signals": [],
                "attached_playbooks": [],
                "attached_artifacts": [],
                "mentioned_entities": [],
                "code_variables": {},
                "browser_state": {},
            },
        )
        self.db.add(session)
        await self.db.flush()
        
        logger.info(f"Created agent session {session.id} for chat {chat_session_id}")
        return session
    
    async def update_session_context(
        self,
        session: AgentSession,
        attachments: Optional[List[Dict[str, Any]]] = None,
        code_variables: Optional[Dict[str, Any]] = None,
        browser_state: Optional[Dict[str, Any]] = None,
    ):
        """Update the session's accumulated context."""
        context = session.context_snapshot or {}
        
        # Add attachments to context
        if attachments:
            for att in attachments:
                att_type = att.get("type")
                att_data = {
                    "id": att.get("id"),
                    "name": att.get("name"),
                    "added_at": datetime.utcnow().isoformat(),
                }
                
                if att_type == "lead":
                    if att_data not in context.get("attached_leads", []):
                        context.setdefault("attached_leads", []).append(att_data)
                elif att_type == "signal":
                    if att_data not in context.get("attached_signals", []):
                        context.setdefault("attached_signals", []).append(att_data)
                elif att_type == "playbook":
                    if att_data not in context.get("attached_playbooks", []):
                        context.setdefault("attached_playbooks", []).append(att_data)
                elif att_type == "artifact":
                    if att_data not in context.get("attached_artifacts", []):
                        context.setdefault("attached_artifacts", []).append(att_data)
        
        # Update code variables
        if code_variables:
            context.setdefault("code_variables", {}).update(code_variables)
        
        # Update browser state
        if browser_state:
            context.setdefault("browser_state", {}).update(browser_state)
        
        session.context_snapshot = context
        session.last_activity_at = datetime.utcnow()
    
    async def toggle_auto_execute(self, session: AgentSession, enabled: bool) -> bool:
        """Toggle auto-execute mode for a session."""
        session.auto_execute = enabled
        session.updated_at = datetime.utcnow()
        logger.info(f"Session {session.id} auto-execute: {enabled}")
        return enabled
    
    async def close_session(self, session: AgentSession):
        """Close a session and cleanup containers."""
        session.status = "completed"
        session.updated_at = datetime.utcnow()
        
        # Stop all containers
        for container in session.containers:
            await self._stop_container(container)
        
        logger.info(f"Closed agent session {session.id}")
    
    # =========================================================================
    # CONTAINER MANAGEMENT
    # =========================================================================
    
    async def get_or_create_container(
        self,
        session: AgentSession,
        container_type: ContainerType,
    ) -> AgentWorkerContainer:
        """
        Get existing container or spawn a new one.
        
        Args:
            session: The agent session
            container_type: Type of container (browser, code)
            
        Returns:
            AgentWorkerContainer instance
        """
        # Check for existing ready container
        for container in session.containers:
            if (container.container_type == container_type.value and 
                container.status in [ContainerStatus.READY.value, ContainerStatus.BUSY.value]):
                return container
        
        # Create new container record
        container = AgentWorkerContainer(
            container_type=container_type.value,
            agent_session_id=session.id,
            container_name=f"{container_type.value}-{session.id}",
            status=ContainerStatus.PENDING.value,
        )
        self.db.add(container)
        await self.db.flush()
        
        # Spawn actual Docker container
        try:
            await self._spawn_container(container)
        except Exception as e:
            logger.exception(f"Failed to spawn container: {e}")
            container.status = ContainerStatus.ERROR.value
            container.status_message = str(e)
        
        return container
    
    async def _spawn_container(self, container: AgentWorkerContainer):
        """Spawn a Docker container for the worker."""
        if not self.docker_client:
            logger.warning("Docker not available, container will be simulated")
            container.status = ContainerStatus.READY.value
            container.status_message = "Simulated (Docker not available)"
            return
        
        container.status = ContainerStatus.STARTING.value
        
        try:
            # Select image based on type
            if container.container_type == ContainerType.BROWSER.value:
                image = BROWSER_IMAGE
                environment = {
                    "WORKER_TYPE": "browser",
                    "SESSION_ID": str(container.agent_session_id),
                }
            else:
                image = CODE_SANDBOX_IMAGE
                environment = {
                    "WORKER_TYPE": "code",
                    "SESSION_ID": str(container.agent_session_id),
                }
            
            # Spawn container
            docker_container = self.docker_client.containers.run(
                image,
                detach=True,
                environment=environment,
                network=DOCKER_NETWORK,
                name=container.container_name,
                labels={
                    "stimulir.session_id": str(container.agent_session_id),
                    "stimulir.container_type": container.container_type,
                },
                auto_remove=True,  # Clean up when stopped
            )
            
            container.docker_container_id = docker_container.id
            container.status = ContainerStatus.READY.value
            container.started_at = datetime.utcnow()
            
            logger.info(f"Spawned {container.container_type} container: {docker_container.id[:12]}")
            
        except docker.errors.ImageNotFound:
            logger.warning(f"Image not found: {image}, simulating container")
            container.status = ContainerStatus.READY.value
            container.status_message = f"Simulated (image not found: {image})"
            
        except Exception as e:
            logger.exception(f"Container spawn error: {e}")
            container.status = ContainerStatus.ERROR.value
            container.status_message = str(e)
            raise
    
    async def _stop_container(self, container: AgentWorkerContainer):
        """Stop a Docker container."""
        if not self.docker_client or not container.docker_container_id:
            container.status = ContainerStatus.STOPPED.value
            container.stopped_at = datetime.utcnow()
            return
        
        try:
            docker_container = self.docker_client.containers.get(container.docker_container_id)
            docker_container.stop(timeout=10)
            
            container.status = ContainerStatus.STOPPED.value
            container.stopped_at = datetime.utcnow()
            
            logger.info(f"Stopped container: {container.docker_container_id[:12]}")
            
        except docker.errors.NotFound:
            container.status = ContainerStatus.STOPPED.value
            container.stopped_at = datetime.utcnow()
            
        except Exception as e:
            logger.exception(f"Container stop error: {e}")
            container.status = ContainerStatus.ERROR.value
            container.status_message = str(e)
    
    # =========================================================================
    # ACTION LOGGING
    # =========================================================================
    
    async def log_action(
        self,
        session: AgentSession,
        classification: IntentClassification,
        user_message: str,
        attachments: Optional[List[Dict[str, Any]]] = None,
    ) -> AgentActionLog:
        """
        Log an action proposal.
        
        Args:
            session: The agent session
            classification: Intent classification result
            user_message: Original user message
            attachments: Attached entities
            
        Returns:
            AgentActionLog instance
        """
        action_log = AgentActionLog(
            agent_session_id=session.id,
            intent_type=classification.intent_type,
            intent_confidence=classification.confidence,
            intent_reasoning=classification.reasoning,
            user_message=user_message,
            attachments=[{
                "id": a.get("id"),
                "type": a.get("type"),
                "name": a.get("name"),
            } for a in (attachments or [])],
            action_type=classification.action_type,
            action_payload=classification.parameters,
            status=ActionLogStatus.PROPOSED.value,
        )
        
        # Extract target info from parameters
        params = classification.parameters
        if params.get("target_name"):
            action_log.target_name = params["target_name"]
        if params.get("target_id"):
            action_log.target_id = params["target_id"]
        if params.get("target_type"):
            action_log.target_type = params["target_type"]
        
        self.db.add(action_log)
        await self.db.flush()
        
        # Update session stats
        session.total_actions += 1
        
        logger.info(f"Logged action: {classification.action_type} ({classification.intent_type})")
        return action_log
    
    async def approve_action(
        self,
        action_log: AgentActionLog,
        auto_approved: bool = False,
    ) -> AgentActionLog:
        """Mark an action as approved."""
        action_log.status = ActionLogStatus.AUTO_APPROVED.value if auto_approved else ActionLogStatus.APPROVED.value
        action_log.auto_executed = auto_approved
        action_log.approved_at = datetime.utcnow()
        return action_log
    
    async def start_action_execution(
        self,
        action_log: AgentActionLog,
        container: Optional[AgentWorkerContainer] = None,
    ) -> AgentActionLog:
        """Mark an action as executing."""
        action_log.status = ActionLogStatus.EXECUTING.value
        action_log.started_at = datetime.utcnow()
        if container:
            action_log.container_id = container.id
        return action_log
    
    async def complete_action(
        self,
        action_log: AgentActionLog,
        result: Dict[str, Any],
        success: bool = True,
        error_message: Optional[str] = None,
    ) -> AgentActionLog:
        """Mark an action as completed."""
        action_log.status = ActionLogStatus.COMPLETED.value if success else ActionLogStatus.FAILED.value
        action_log.result = result
        action_log.result_summary = result.get("summary", "")
        action_log.completed_at = datetime.utcnow()
        
        if action_log.started_at:
            action_log.execution_time_ms = int(
                (action_log.completed_at - action_log.started_at).total_seconds() * 1000
            )
        
        if error_message:
            action_log.error_message = error_message
        
        # Update session stats
        session = await self.db.get(AgentSession, action_log.agent_session_id)
        if session:
            if success:
                session.successful_actions += 1
            else:
                session.failed_actions += 1
        
        return action_log
    
    async def cancel_action(self, action_log: AgentActionLog) -> AgentActionLog:
        """Cancel a proposed action."""
        action_log.status = ActionLogStatus.CANCELLED.value
        return action_log
    
    async def get_action_history(
        self,
        session: AgentSession,
        limit: int = 20,
    ) -> List[AgentActionLog]:
        """Get recent action history for a session."""
        result = await self.db.execute(
            select(AgentActionLog)
            .where(AgentActionLog.agent_session_id == session.id)
            .order_by(desc(AgentActionLog.proposed_at))
            .limit(limit)
        )
        return list(result.scalars().all())
    
    # =========================================================================
    # CODE SESSION AWARENESS
    # =========================================================================
    
    async def update_code_variables(
        self,
        session: AgentSession,
        variables: Dict[str, Any],
        action_log: Optional[AgentActionLog] = None,
    ):
        """Update code session variables after code execution."""
        context = session.context_snapshot or {}
        context.setdefault("code_variables", {}).update(variables)
        session.context_snapshot = context
        
        # Also log in action
        if action_log:
            action_log.code_variables = variables
    
    async def get_code_context(self, session: AgentSession) -> Dict[str, Any]:
        """Get code execution context for session awareness."""
        context = session.context_snapshot or {}
        return {
            "variables": context.get("code_variables", {}),
            "attached_data": {
                "leads": context.get("attached_leads", []),
                "signals": context.get("attached_signals", []),
            },
        }
    
    # =========================================================================
    # BROWSER STATE MANAGEMENT
    # =========================================================================
    
    async def update_browser_state(
        self,
        session: AgentSession,
        current_url: Optional[str] = None,
        page_title: Optional[str] = None,
        logged_in_sites: Optional[List[str]] = None,
        screenshot: Optional[str] = None,
        action_log: Optional[AgentActionLog] = None,
    ):
        """Update browser state after browser action."""
        context = session.context_snapshot or {}
        browser_state = context.setdefault("browser_state", {})
        
        if current_url:
            browser_state["current_url"] = current_url
        if page_title:
            browser_state["page_title"] = page_title
        if logged_in_sites:
            browser_state["logged_in_sites"] = logged_in_sites
        if screenshot:
            browser_state["last_screenshot"] = screenshot
        
        browser_state["updated_at"] = datetime.utcnow().isoformat()
        session.context_snapshot = context
        
        # Also log screenshot in action
        if action_log and screenshot:
            action_log.screenshots = action_log.screenshots or []
            action_log.screenshots.append({
                "timestamp": datetime.utcnow().isoformat(),
                "data": screenshot[:100] + "..." if len(screenshot) > 100 else screenshot,  # Truncate for DB
            })


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

async def get_session_manager(db: AsyncSession) -> AgentSessionManager:
    """Get an instance of AgentSessionManager."""
    return AgentSessionManager(db)
