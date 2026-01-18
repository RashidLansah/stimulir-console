"""
Growth Worker Executor Service

Modeled after the research worker (worker_executor.py), this implements
a reliable task queue pattern for Growth Engine operations:

- Lease-based task acquisition (SELECT FOR UPDATE SKIP LOCKED)
- Automatic retry on failure
- Lease expiry for crash recovery
- Heartbeat monitoring
- Multiple worker support for horizontal scaling
- Full trace logging integration (ChatTraceLogger)
- Durable session support for resumable operations

Task Types:
- RADAR_SCAN: Search a platform for demand signals
- LEAD_ENRICHMENT: Enrich a lead with browser research
- SIGNAL_ANALYSIS: Analyze a signal with LLM
- ARTIFACT_GENERATION: Generate GTM artifacts
- EXPERIMENT_RUN: Run OASIS simulation
"""
import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List
from uuid import UUID
import uuid
import httpx

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_, or_, update

from app.core.database import get_async_session
from app.core.config import settings
from app.models.growth import (
    GrowthWorkerTask, 
    GrowthTaskType, 
    GrowthTaskStatus,
    GrowthTopic,
    DemandSignal,
    GrowthLead,
)
from app.services.trace_logger import ChatTraceLogger
from app.services import durable_sessions as ds

logger = logging.getLogger(__name__)

# =============================================================================
# GLOBAL STATE (for worker status endpoint)
# =============================================================================

GROWTH_WORKER_RUNNING = False
GROWTH_WORKER_HEARTBEAT: Optional[datetime] = None
GROWTH_WORKER_LAST_ERROR: Optional[str] = None
GROWTH_WORKER_TASKS_PROCESSED = 0
GROWTH_WORKER_TASKS_FAILED = 0

# Track which browser worker is executing which task (for multi-worker mode)
# Maps task_id -> {"worker_id": str, "started_at": datetime}
GROWTH_ACTIVE_TASK_WORKERS: Dict[str, Dict[str, Any]] = {}

# =============================================================================
# CONFIGURATION
# =============================================================================

POLL_INTERVAL_SECONDS = 10  # How often to check for new tasks
LEASE_DURATION_SECONDS = 300  # 5 minutes - browser tasks can be slow
MAX_CONSECUTIVE_ERRORS = 5  # Stop worker after this many consecutive errors

# Context types for trace logging
GROWTH_RADAR_CONTEXT = "growth_radar"
GROWTH_LEAD_CONTEXT = "growth_lead"
GROWTH_SIGNAL_CONTEXT = "growth_signal"
GROWTH_ARTIFACT_CONTEXT = "growth_artifact"
GROWTH_EXPERIMENT_CONTEXT = "growth_experiment"


# =============================================================================
# GROWTH WORKER EXECUTOR CLASS
# =============================================================================

class GrowthWorkerExecutor:
    """
    Backend worker that processes growth engine tasks.
    
    This worker polls the growth_worker_tasks table for pending tasks,
    acquires a lease, executes the task, and updates the result.
    
    Uses the same patterns as WorkerExecutor for reliability:
    - SELECT FOR UPDATE SKIP LOCKED for safe concurrent access
    - Lease-based execution with automatic expiry
    - Retry logic with exponential backoff potential
    - Heartbeat tracking for monitoring
    """
    
    def __init__(
        self, 
        worker_id: Optional[str] = None,
    ):
        self.worker_id = worker_id or f"growth-worker-{uuid.uuid4().hex[:8]}"
        self.running = False
        self._current_task: Optional[GrowthWorkerTask] = None
        self._consecutive_errors = 0
    
    async def run_loop(self):
        """Main worker loop that continuously processes tasks."""
        global GROWTH_WORKER_RUNNING, GROWTH_WORKER_HEARTBEAT
        
        self.running = True
        GROWTH_WORKER_RUNNING = True
        GROWTH_WORKER_HEARTBEAT = datetime.utcnow()
        
        logger.info(f"Growth Worker {self.worker_id} starting")
        
        # Check browser service availability at startup
        browser_ok = await self._check_browser_service()
        if not browser_ok:
            logger.warning(
                "Growth browser service not available! "
                "Set GROWTH_BROWSER_SERVICE_URL or start the growth-browser-service container."
            )
        
        while self.running:
            try:
                await self._process_next_task()
                self._consecutive_errors = 0  # Reset on success
                
            except Exception as e:
                global GROWTH_WORKER_LAST_ERROR
                GROWTH_WORKER_LAST_ERROR = str(e)
                self._consecutive_errors += 1
                logger.exception(f"Error in growth worker loop: {e}")
                
                if self._consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                    logger.error(f"Too many consecutive errors ({self._consecutive_errors}), stopping worker")
                    break
            
            GROWTH_WORKER_HEARTBEAT = datetime.utcnow()
            await asyncio.sleep(POLL_INTERVAL_SECONDS)
        
        GROWTH_WORKER_RUNNING = False
        logger.info(f"Growth Worker {self.worker_id} stopped")
    
    async def stop(self):
        """Stop the worker loop gracefully."""
        logger.info(f"Stopping Growth Worker {self.worker_id}")
        self.running = False
        
        if self._current_task:
            # Release the current lease
            async with get_async_session() as db:
                await self._release_task(
                    db, 
                    self._current_task, 
                    error="worker_shutdown",
                    recoverable=True
                )
    
    async def _check_browser_service(self) -> bool:
        """Check if the growth browser service is available."""
        browser_url = settings.GROWTH_BROWSER_SERVICE_URL or settings.BROWSER_SERVICE_URL
        if not browser_url:
            return False
        
        health_url = f"{browser_url.rstrip('/')}/health"
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(health_url)
                if response.status_code == 200:
                    logger.info(f"Growth browser service healthy at {browser_url}")
                    return True
        except httpx.RequestError as e:
            logger.warning(f"Cannot connect to growth browser service: {e}")
        
        return False
    
    async def _process_next_task(self):
        """Attempt to lease and process the next available task."""
        async with get_async_session() as db:
            # Try to lease a task
            task = await self._lease_task(db)
            if not task:
                logger.debug("No growth tasks available")
                return
            
            self._current_task = task
            logger.info(f"Leased growth task {task.id} (type: {task.task_type}, attempt: {task.attempt_count})")
            
            # Note: Durable sessions have a FK constraint to 'tasks' table,
            # which doesn't apply to growth_worker_tasks. We skip durable sessions
            # for growth tasks and rely solely on ChatTraceLogger for tracing.
            # This keeps the growth engine decoupled from the research worker's task system.
            fork = None  # Durable sessions not used for growth tasks
            
            # Create trace logger for this task
            # Note: We don't pass task_id because agent_chats.task_id has a FK to 'tasks' table
            # which doesn't include growth_worker_tasks. Instead, we use context_type and
            # prompt_key to identify growth-related traces.
            context_type = self._get_context_type(task.task_type)
            trace = ChatTraceLogger(
                db,
                task_id=None,  # Can't use growth task ID due to FK constraint
                context_type=context_type,
                prompt_key=f"{task.prompt_name or task.task_type}:{task.id}",  # Include task ID in key
            )
            
            try:
                await trace.start()
                trace.set_title(f"Growth: {task.task_type} - {task.platform or 'general'}")
                
                # Log initial state
                await trace.log_info(
                    f"Starting {task.task_type} task",
                    {
                        "task_id": str(task.id),
                        "platform": task.platform,
                        "attempt": task.attempt_count,
                        "topic_id": str(task.topic_id) if task.topic_id else None,
                    }
                )
                
                # Execute based on task type
                result = await self._execute_task(db, task, trace, fork)
                
                if result.get("success"):
                    await self._complete_task(db, task, result)
                    await trace.log_info("Task completed successfully", result)
                    await trace.complete(success=True)
                    
                    # Log completion event to durable session
                    if fork:
                        await ds.append_event(
                            db,
                            session_id=task.id,
                            fork_id=fork.id,
                            event_type=ds.DurableSessionEventTypes.STEP_COMPLETED,
                            actor_type="worker",
                            actor_id=self.worker_id,
                            idempotency_key=f"complete:{task.id}:{task.attempt_count}",
                            payload={"result": result},
                        )
                        await db.commit()
                    
                    global GROWTH_WORKER_TASKS_PROCESSED
                    GROWTH_WORKER_TASKS_PROCESSED += 1
                    logger.info(f"Growth task {task.id} completed successfully")
                else:
                    error = result.get("error", "Unknown error")
                    recoverable = result.get("recoverable", True)
                    await self._release_task(db, task, error=error, recoverable=recoverable)
                    await trace.log_error(f"Task failed: {error}", result)
                    await trace.complete(success=False, error=error)
                    
                    # Log failure event to durable session
                    if fork:
                        await ds.append_event(
                            db,
                            session_id=task.id,
                            fork_id=fork.id,
                            event_type=ds.DurableSessionEventTypes.STEP_FAILED,
                            actor_type="worker",
                            actor_id=self.worker_id,
                            idempotency_key=f"fail:{task.id}:{task.attempt_count}",
                            payload={"error": error, "recoverable": recoverable},
                        )
                        await db.commit()
                    
                    logger.warning(f"Growth task {task.id} failed: {error}")
                    
            except Exception as e:
                logger.exception(f"Error executing growth task {task.id}: {e}")
                await self._release_task(db, task, error=str(e), recoverable=True)
                await trace.log_error(f"Task exception: {e}")
                await trace.complete(success=False, error=str(e))
                
                # Log exception to durable session
                if fork:
                    try:
                        await ds.append_event(
                            db,
                            session_id=task.id,
                            fork_id=fork.id,
                            event_type=ds.DurableSessionEventTypes.STEP_FAILED,
                            actor_type="worker",
                            actor_id=self.worker_id,
                            idempotency_key=f"exception:{task.id}:{task.attempt_count}",
                            payload={"error": str(e), "recoverable": True},
                        )
                        await db.commit()
                    except Exception:
                        pass
                
                global GROWTH_WORKER_TASKS_FAILED
                GROWTH_WORKER_TASKS_FAILED += 1
            
            finally:
                self._current_task = None
    
    def _get_context_type(self, task_type: str) -> str:
        """Map task type to trace context type."""
        mapping = {
            GrowthTaskType.RADAR_SCAN.value: GROWTH_RADAR_CONTEXT,
            GrowthTaskType.LEAD_ENRICHMENT.value: GROWTH_LEAD_CONTEXT,
            GrowthTaskType.SIGNAL_ANALYSIS.value: GROWTH_SIGNAL_CONTEXT,
            GrowthTaskType.ARTIFACT_GENERATION.value: GROWTH_ARTIFACT_CONTEXT,
            GrowthTaskType.EXPERIMENT_RUN.value: GROWTH_EXPERIMENT_CONTEXT,
        }
        return mapping.get(task_type, GROWTH_RADAR_CONTEXT)
    
    async def _lease_task(self, db: AsyncSession) -> Optional[GrowthWorkerTask]:
        """
        Acquire a lease on the next runnable task.
        
        Uses SELECT FOR UPDATE with SKIP LOCKED to prevent race conditions
        when multiple workers are running.
        """
        now = datetime.utcnow()
        
        # First, reset any expired leases back to pending
        await db.execute(
            update(GrowthWorkerTask)
            .where(
                and_(
                    GrowthWorkerTask.status == GrowthTaskStatus.LEASED.value,
                    GrowthWorkerTask.lease_expires_at < now
                )
            )
            .values(
                status=GrowthTaskStatus.PENDING.value,
                lease_id=None,
                leased_by=None,
                leased_at=None,
                lease_expires_at=None
            )
        )
        await db.commit()
        
        # Find the next runnable task (ordered by priority desc, then created_at asc)
        query = (
            select(GrowthWorkerTask)
            .where(
                and_(
                    GrowthWorkerTask.status == GrowthTaskStatus.PENDING.value,
                    GrowthWorkerTask.attempt_count < GrowthWorkerTask.max_attempts,
                )
            )
            .order_by(
                GrowthWorkerTask.priority.desc(),
                GrowthWorkerTask.created_at.asc()
            )
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        
        result = await db.execute(query)
        task = result.scalar_one_or_none()
        
        if not task:
            return None
        
        # Acquire lease
        new_lease_id = uuid.uuid4()
        lease_expires = now + timedelta(seconds=LEASE_DURATION_SECONDS)
        
        task.status = GrowthTaskStatus.LEASED.value
        task.lease_id = new_lease_id
        task.leased_by = self.worker_id
        task.leased_at = now
        task.lease_expires_at = lease_expires
        task.attempt_count += 1
        task.last_attempt_at = now
        
        if task.attempt_count == 1:
            task.started_at = now
        
        await db.commit()
        await db.refresh(task)
        
        return task
    
    async def _execute_task(
        self, 
        db: AsyncSession, 
        task: GrowthWorkerTask,
        trace: ChatTraceLogger,
        fork: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Execute a task based on its type."""
        
        # Update status to RUNNING
        task.status = GrowthTaskStatus.RUNNING.value
        await db.commit()
        
        # Log mode selection to durable session
        if fork:
            await ds.append_event(
                db,
                session_id=task.id,
                fork_id=fork.id,
                event_type=ds.DurableSessionEventTypes.MODE_SELECTED,
                actor_type="worker",
                actor_id=self.worker_id,
                idempotency_key=f"mode:{task.id}:{task.attempt_count}",
                payload={
                    "task_type": task.task_type,
                    "platform": task.platform,
                    "execution_mode": "browser",
                },
            )
            await db.commit()
        
        if task.task_type == GrowthTaskType.RADAR_SCAN.value:
            return await self._execute_radar_scan(db, task, trace, fork)
        
        elif task.task_type == GrowthTaskType.LEAD_ENRICHMENT.value:
            return await self._execute_lead_enrichment(db, task, trace, fork)
        
        elif task.task_type == GrowthTaskType.SIGNAL_ANALYSIS.value:
            return await self._execute_signal_analysis(db, task, trace, fork)
        
        elif task.task_type == GrowthTaskType.ARTIFACT_GENERATION.value:
            return await self._execute_artifact_generation(db, task, trace, fork)
        
        elif task.task_type == GrowthTaskType.EXPERIMENT_RUN.value:
            return await self._execute_experiment(db, task, trace, fork)
        
        else:
            return {"success": False, "error": f"Unknown task type: {task.task_type}"}
    
    async def _execute_radar_scan(
        self, 
        db: AsyncSession, 
        task: GrowthWorkerTask,
        trace: ChatTraceLogger,
        fork: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Execute a radar scan task - search a platform for signals."""
        from app.services.growth_worker import (
            execute_growth_browser_task,
            parse_browser_result,
            parse_and_store_signals,
        )
        from app.services.growth_prompt_loader import get_prompt_loader
        
        # Get the topic
        if not task.topic_id:
            return {"success": False, "error": "No topic_id specified"}
        
        result = await db.execute(
            select(GrowthTopic).where(GrowthTopic.id == task.topic_id)
        )
        topic = result.scalar_one_or_none()
        
        if not topic:
            return {"success": False, "error": f"Topic {task.topic_id} not found"}
        
        await trace.log_info(f"Found topic: {topic.name}", {
            "topic_id": str(topic.id),
            "keywords": topic.keywords,
            "subreddits": topic.subreddits,
        })
        
        # Get the prompt from config or generate one
        platform = task.platform or task.config.get("platform", "reddit")
        prompt_text = task.config.get("prompt")
        
        if not prompt_text:
            # Generate prompt using the prompt loader
            loader = get_prompt_loader()
            # Get prompt based on platform
            if platform == "reddit":
                subreddit = task.config.get("subreddit", topic.subreddits[0] if topic.subreddits else "all")
                keyword = task.config.get("keyword", topic.keywords[0] if topic.keywords else "")
                prompt_obj = loader.get_prompt('reddit', 'signal_search', subreddit=subreddit, keyword=keyword)
                prompt_text = prompt_obj.prompt if prompt_obj else None
            elif platform == "hackernews":
                keyword = task.config.get("keyword", topic.keywords[0] if topic.keywords else "")
                prompt_obj = loader.get_prompt('hackernews', 'signal_search', keyword=keyword)
                prompt_text = prompt_obj.prompt if prompt_obj else None
            else:
                return {"success": False, "error": f"Unsupported platform: {platform}"}
        
        if not prompt_text:
            return {"success": False, "error": "Failed to generate prompt"}
        
        await trace.log_info(f"Generated prompt for {platform}", {
            "platform": platform,
            "prompt_preview": prompt_text[:200] + "..." if len(prompt_text) > 200 else prompt_text,
        })
        
        # Log browser execution start to durable session
        if fork:
            await ds.append_event(
                db,
                session_id=task.id,
                fork_id=fork.id,
                event_type=ds.DurableSessionEventTypes.BROWSER_EXECUTION_STARTED,
                actor_type="worker",
                actor_id=self.worker_id,
                idempotency_key=f"browser_start:{task.id}:{task.attempt_count}",
                payload={
                    "platform": platform,
                    "topic_name": topic.name,
                    "prompt_preview": prompt_text[:200],
                },
            )
            await db.commit()
        
        # Execute browser task
        logger.info(f"Executing radar scan for topic '{topic.name}' on {platform}")
        await trace.log_browser_started(prompt_text[:500])
        
        # Use task.id as the task_name for unique recording IDs
        task_name = str(task.id)
        
        # Track active task
        GROWTH_ACTIVE_TASK_WORKERS[task_name] = {
            "task_id": str(task.id),
            "started_at": datetime.utcnow(),
            "platform": platform,
            "topic_name": topic.name,
        }
        
        try:
            browser_result = await execute_growth_browser_task(
                prompt=prompt_text,
                task_name=task_name,
                platform=platform,
                use_auth=task.config.get("use_auth", False),
                record_session=True,  # Always record
            )
            
            # Track which worker executed the task
            worker_id = browser_result.get("worker_id")
            if worker_id:
                GROWTH_ACTIVE_TASK_WORKERS[task_name]["worker_id"] = worker_id
                await trace.log_info(f"Task executed by worker {worker_id}", {"worker_id": worker_id})
            
            # Store recording URLs if available
            recording_urls = browser_result.get("recording_urls")
            if recording_urls:
                task.result = {
                    **(task.result or {}),
                    "recording_urls": recording_urls,
                    "worker_id": worker_id,
                }
                await db.commit()
        finally:
            # Clean up active task tracking
            GROWTH_ACTIVE_TASK_WORKERS.pop(task_name, None)
        
        parsed = parse_browser_result(browser_result)
        
        # Log browser execution completion
        if fork:
            await ds.append_event(
                db,
                session_id=task.id,
                fork_id=fork.id,
                event_type=ds.DurableSessionEventTypes.BROWSER_EXECUTION_COMPLETED,
                actor_type="worker",
                actor_id=self.worker_id,
                idempotency_key=f"browser_complete:{task.id}:{task.attempt_count}",
                payload={
                    "success": "error" not in parsed,
                    "error": parsed.get("error") if "error" in parsed else None,
                },
            )
            await db.commit()
        
        if "error" in parsed:
            await trace.log_error(f"Browser execution failed: {parsed.get('error')}")
            await trace.log_browser_completed(success=False, history_count=0)
            return {
                "success": False, 
                "error": parsed.get("error"),
                "recoverable": True,
            }
        
        await trace.log_browser_completed(success=True, history_count=len(parsed) if isinstance(parsed, list) else 1)
        
        # Store signals
        signals = await parse_and_store_signals(db, topic, platform, parsed)
        
        await trace.log_info(f"Stored {len(signals)} signals", {
            "signal_count": len(signals),
            "platform": platform,
        })
        
        # Log extraction event to durable session
        if fork:
            await ds.append_event(
                db,
                session_id=task.id,
                fork_id=fork.id,
                event_type=ds.DurableSessionEventTypes.EXTRACTION_COMPUTED,
                actor_type="worker",
                actor_id=self.worker_id,
                idempotency_key=f"extraction:{task.id}:{task.attempt_count}",
                payload={
                    "signal_count": len(signals),
                    "platform": platform,
                    "topic_name": topic.name,
                },
            )
            await db.commit()
        
        # Update topic last_run_at
        topic.last_run_at = datetime.utcnow()
        await db.commit()
        
        return {
            "success": True,
            "signals_captured": len(signals),
            "platform": platform,
            "topic_name": topic.name,
        }
    
    async def _execute_lead_enrichment(
        self, 
        db: AsyncSession, 
        task: GrowthWorkerTask,
        trace: ChatTraceLogger,
        fork: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Execute lead enrichment task."""
        from app.services.growth_worker import (
            execute_growth_browser_task,
            parse_browser_result,
        )
        from app.services.enrichment_prompts import generate_enrichment_prompts_for_lead
        
        if not task.lead_id:
            return {"success": False, "error": "No lead_id specified"}
        
        result = await db.execute(
            select(GrowthLead).where(GrowthLead.id == task.lead_id)
        )
        lead = result.scalar_one_or_none()
        
        if not lead:
            return {"success": False, "error": f"Lead {task.lead_id} not found"}
        
        await trace.log_info(f"Enriching lead: {lead.name or lead.email}", {
            "lead_id": str(lead.id),
            "company": lead.company_name,
        })
        
        # Generate enrichment prompts
        lead_data = {
            "name": lead.name,
            "email": lead.email,
            "company_name": lead.company_name,
            "company_domain": lead.company_domain,
            "linkedin_url": lead.linkedin_url,
            "twitter_handle": lead.twitter_handle,
        }
        
        prompts = generate_enrichment_prompts_for_lead(lead_data)
        
        await trace.log_info(f"Generated {len(prompts)} enrichment prompts", {
            "sources": [p.source for p in prompts],
        })
        
        enrichment_data = lead.enrichment_data or {}
        sources_enriched = []
        
        for i, prompt in enumerate(prompts):
            try:
                await trace.log_info(f"Enriching from {prompt.source} ({i+1}/{len(prompts)})")
                
                # Log to durable session
                if fork:
                    await ds.append_event(
                        db,
                        session_id=task.id,
                        fork_id=fork.id,
                        event_type=ds.DurableSessionEventTypes.SUBSTEP_STARTED,
                        actor_type="worker",
                        actor_id=self.worker_id,
                        idempotency_key=f"enrich_start:{task.id}:{prompt.source}",
                        payload={"source": prompt.source, "step": i+1, "total": len(prompts)},
                    )
                    await db.commit()
                
                browser_result = await execute_growth_browser_task(
                    prompt=prompt.prompt,
                    task_name=prompt.name,
                    platform=prompt.source,
                    use_auth=prompt.requires_auth,
                )
                parsed = parse_browser_result(browser_result)
                
                if "error" not in parsed:
                    enrichment_data[prompt.source] = parsed
                    sources_enriched.append(prompt.source)
                    await trace.log_info(f"Enrichment from {prompt.source} successful")
                else:
                    await trace.log_warning(f"Enrichment from {prompt.source} failed: {parsed.get('error')}")
                
                # Log to durable session
                if fork:
                    await ds.append_event(
                        db,
                        session_id=task.id,
                        fork_id=fork.id,
                        event_type=ds.DurableSessionEventTypes.SUBSTEP_COMPLETED if "error" not in parsed else ds.DurableSessionEventTypes.SUBSTEP_FAILED,
                        actor_type="worker",
                        actor_id=self.worker_id,
                        idempotency_key=f"enrich_done:{task.id}:{prompt.source}",
                        payload={"source": prompt.source, "success": "error" not in parsed},
                    )
                    await db.commit()
                
                # Rate limiting
                await asyncio.sleep(2)
                
            except Exception as e:
                logger.warning(f"Enrichment from {prompt.source} failed: {e}")
                await trace.log_error(f"Enrichment from {prompt.source} exception: {e}")
                continue
        
        # Update lead
        lead.enrichment_data = enrichment_data
        lead.enrichment_status = "completed" if sources_enriched else "failed"
        lead.enriched_at = datetime.utcnow()
        await db.commit()
        
        await trace.log_info(f"Lead enrichment complete", {
            "sources_enriched": sources_enriched,
            "total_sources": len(prompts),
        })
        
        return {
            "success": len(sources_enriched) > 0,
            "sources_enriched": sources_enriched,
            "lead_id": str(lead.id),
        }
    
    async def _execute_signal_analysis(
        self, 
        db: AsyncSession, 
        task: GrowthWorkerTask,
        trace: ChatTraceLogger,
        fork: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Execute signal analysis with LLM."""
        await trace.log_info("Signal analysis task started (not yet implemented)")
        # TODO: Implement LLM-based signal analysis
        return {"success": True, "message": "Signal analysis not yet implemented"}
    
    async def _execute_artifact_generation(
        self, 
        db: AsyncSession, 
        task: GrowthWorkerTask,
        trace: ChatTraceLogger,
        fork: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Execute artifact generation."""
        await trace.log_info("Artifact generation task started (not yet implemented)")
        # TODO: Implement artifact generation
        return {"success": True, "message": "Artifact generation not yet implemented"}
    
    async def _execute_experiment(
        self, 
        db: AsyncSession, 
        task: GrowthWorkerTask,
        trace: ChatTraceLogger,
        fork: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Execute OASIS experiment."""
        from app.services.oasis_integration import run_oasis_experiment
        
        if not task.experiment_id:
            return {"success": False, "error": "No experiment_id specified"}
        
        await trace.log_info(f"Starting OASIS experiment", {
            "experiment_id": str(task.experiment_id),
        })
        
        # Log to durable session
        if fork:
            await ds.append_event(
                db,
                session_id=task.id,
                fork_id=fork.id,
                event_type=ds.DurableSessionEventTypes.STEP_STARTED,
                actor_type="worker",
                actor_id=self.worker_id,
                idempotency_key=f"experiment_start:{task.id}",
                payload={"experiment_id": str(task.experiment_id)},
            )
            await db.commit()
        
        # Run experiment (this is already async)
        result = await run_oasis_experiment(task.experiment_id)
        
        await trace.log_info(f"Experiment completed", {
            "success": "error" not in result,
        })
        
        return {
            "success": "error" not in result,
            "result": result,
        }
    
    async def _complete_task(self, db: AsyncSession, task: GrowthWorkerTask, result: Dict[str, Any]):
        """Mark a task as completed."""
        task.status = GrowthTaskStatus.COMPLETED.value
        task.completed_at = datetime.utcnow()
        task.result = result
        task.signals_captured = result.get("signals_captured", 0)
        task.lease_id = None
        task.leased_by = None
        task.lease_expires_at = None
        
        await db.commit()
    
    async def _release_task(
        self, 
        db: AsyncSession, 
        task: GrowthWorkerTask, 
        error: str,
        recoverable: bool = True
    ):
        """Release a task back to pending or mark as failed."""
        task.last_error = error
        task.lease_id = None
        task.leased_by = None
        task.lease_expires_at = None
        
        if not recoverable or task.attempt_count >= task.max_attempts:
            task.status = GrowthTaskStatus.FAILED.value
            task.completed_at = datetime.utcnow()
            logger.warning(f"Task {task.id} permanently failed after {task.attempt_count} attempts: {error}")
        else:
            task.status = GrowthTaskStatus.PENDING.value
            logger.info(f"Task {task.id} released for retry (attempt {task.attempt_count}/{task.max_attempts})")
        
        await db.commit()


# =============================================================================
# TASK CREATION HELPERS
# =============================================================================

async def create_radar_scan_tasks(
    topic_ids: Optional[List[UUID]] = None,
    platforms: Optional[List[str]] = None,
) -> List[UUID]:
    """
    Create radar scan tasks for topics.
    
    This replaces direct execution with task queue creation.
    Returns list of created task IDs.
    """
    from app.services.growth_prompt_loader import get_prompt_loader
    
    async with get_async_session() as db:
        # Get topics
        query = select(GrowthTopic).where(GrowthTopic.is_active == True)
        if topic_ids:
            query = query.where(GrowthTopic.id.in_(topic_ids))
        
        result = await db.execute(query)
        topics = result.scalars().all()
        
        if not topics:
            logger.warning("No active topics found for radar scan")
            return []
        
        # Default platforms if not specified
        if not platforms:
            platforms = ["reddit", "hackernews"]
        
        created_task_ids = []
        loader = get_prompt_loader()
        
        for topic in topics:
            keywords = topic.keywords or []
            subreddits = topic.subreddits or []
            
            for platform in platforms:
                # Check if platform has relevant config
                if platform == "reddit" and not subreddits and not keywords:
                    continue
                if platform == "hackernews" and not keywords:
                    continue
                
                # Generate prompts for this platform
                # For Reddit: create one task per subreddit+keyword combination
                # For HN: create one task per keyword
                if platform == "reddit":
                    for subreddit in subreddits:
                        for keyword in keywords[:3]:  # Limit to 3 keywords per subreddit
                            prompt_obj = loader.get_prompt('reddit', 'signal_search', 
                                                          subreddit=subreddit, keyword=keyword)
                            if not prompt_obj:
                                continue
                            
                            task = GrowthWorkerTask(
                                task_type=GrowthTaskType.RADAR_SCAN.value,
                                topic_id=topic.id,
                                platform=platform,
                                prompt_name=f"radar_reddit_{subreddit}_{keyword[:15]}",
                                config={
                                    "prompt": prompt_obj.prompt,
                                    "use_auth": prompt_obj.requires_auth,
                                    "subreddit": subreddit,
                                    "keyword": keyword,
                                },
                                priority=1,
                                max_attempts=3,
                            )
                            db.add(task)
                            created_task_ids.append(task.id)
                            
                elif platform == "hackernews":
                    for keyword in keywords[:3]:  # Limit to 3 keywords
                        prompt_obj = loader.get_prompt('hackernews', 'signal_search', keyword=keyword)
                        if not prompt_obj:
                            continue
                        
                        task = GrowthWorkerTask(
                            task_type=GrowthTaskType.RADAR_SCAN.value,
                            topic_id=topic.id,
                            platform=platform,
                            prompt_name=f"radar_hn_{keyword[:20]}",
                            config={
                                "prompt": prompt_obj.prompt,
                                "use_auth": prompt_obj.requires_auth,
                                "keyword": keyword,
                            },
                            priority=1,
                            max_attempts=3,
                        )
                        db.add(task)
                        created_task_ids.append(task.id)
        
        await db.commit()
        logger.info(f"Created {len(created_task_ids)} radar scan tasks for {len(topics)} topics")
        
        return created_task_ids


async def create_lead_enrichment_task(lead_id: UUID, priority: int = 0) -> UUID:
    """Create a lead enrichment task."""
    async with get_async_session() as db:
        task = GrowthWorkerTask(
            task_type=GrowthTaskType.LEAD_ENRICHMENT.value,
            lead_id=lead_id,
            priority=priority,
            max_attempts=3,
        )
        db.add(task)
        await db.commit()
        
        logger.info(f"Created lead enrichment task {task.id} for lead {lead_id}")
        return task.id


async def create_experiment_task(experiment_id: UUID, priority: int = 0) -> UUID:
    """Create an experiment run task."""
    async with get_async_session() as db:
        task = GrowthWorkerTask(
            task_type=GrowthTaskType.EXPERIMENT_RUN.value,
            experiment_id=experiment_id,
            priority=priority,
            max_attempts=2,  # Experiments are expensive, fewer retries
        )
        db.add(task)
        await db.commit()
        
        logger.info(f"Created experiment task {task.id} for experiment {experiment_id}")
        return task.id


# =============================================================================
# WORKER STATUS HELPERS
# =============================================================================

def get_worker_status() -> Dict[str, Any]:
    """Get current growth worker status."""
    return {
        "running": GROWTH_WORKER_RUNNING,
        "heartbeat": GROWTH_WORKER_HEARTBEAT.isoformat() if GROWTH_WORKER_HEARTBEAT else None,
        "last_error": GROWTH_WORKER_LAST_ERROR,
        "tasks_processed": GROWTH_WORKER_TASKS_PROCESSED,
        "tasks_failed": GROWTH_WORKER_TASKS_FAILED,
    }


async def get_task_queue_stats() -> Dict[str, Any]:
    """Get growth task queue statistics."""
    async with get_async_session() as db:
        # Count by status
        from sqlalchemy import func
        
        result = await db.execute(
            select(
                GrowthWorkerTask.status,
                func.count(GrowthWorkerTask.id)
            )
            .group_by(GrowthWorkerTask.status)
        )
        status_counts = dict(result.fetchall())
        
        # Count by type
        result = await db.execute(
            select(
                GrowthWorkerTask.task_type,
                func.count(GrowthWorkerTask.id)
            )
            .where(GrowthWorkerTask.status == GrowthTaskStatus.PENDING.value)
            .group_by(GrowthWorkerTask.task_type)
        )
        pending_by_type = dict(result.fetchall())
        
        return {
            "by_status": status_counts,
            "pending_by_type": pending_by_type,
            "total_pending": status_counts.get(GrowthTaskStatus.PENDING.value, 0),
            "total_running": status_counts.get(GrowthTaskStatus.LEASED.value, 0) + 
                           status_counts.get(GrowthTaskStatus.RUNNING.value, 0),
        }


# =============================================================================
# SINGLETON WORKER INSTANCE
# =============================================================================

_growth_worker_instance: Optional[GrowthWorkerExecutor] = None
_growth_worker_task: Optional[asyncio.Task] = None


async def start_growth_worker() -> GrowthWorkerExecutor:
    """Start the growth worker if not already running."""
    global _growth_worker_instance, _growth_worker_task
    
    if _growth_worker_instance and _growth_worker_instance.running:
        logger.info("Growth worker already running")
        return _growth_worker_instance
    
    _growth_worker_instance = GrowthWorkerExecutor()
    _growth_worker_task = asyncio.create_task(_growth_worker_instance.run_loop())
    
    logger.info("Growth worker started")
    return _growth_worker_instance


async def stop_growth_worker():
    """Stop the growth worker."""
    global _growth_worker_instance, _growth_worker_task
    
    if _growth_worker_instance:
        await _growth_worker_instance.stop()
        
    if _growth_worker_task:
        _growth_worker_task.cancel()
        try:
            await _growth_worker_task
        except asyncio.CancelledError:
            pass
    
    _growth_worker_instance = None
    _growth_worker_task = None
    
    logger.info("Growth worker stopped")
