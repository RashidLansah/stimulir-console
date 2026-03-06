"""
Analysis Queue Worker

DB-polling based worker for processing analysis tasks.
Much more reliable than FastAPI background tasks.

Usage:
    # Run as standalone worker
    python -m app.services.analysis_queue_worker
    
    # Or import and run in code
    from app.services.analysis_queue_worker import run_worker
    await run_worker()

Architecture:
    1. API inserts task with status='pending' into growth_analysis_tasks
    2. Worker polls for pending tasks every POLL_INTERVAL seconds
    3. Worker claims task by setting status='processing' and worker_id
    4. Worker processes task and updates to 'completed' or 'failed'
    5. Failed tasks are retried up to max_retries times
"""
import asyncio
import logging
import os
import signal
import socket
from datetime import datetime, timedelta
from typing import Optional
from uuid import UUID

from sqlalchemy import select, update, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_async_session
from app.models.growth import (
    GrowthAnalysisTask,
    DemandSignal,
    GrowthInsight,
    QueueStatus,
    AnalysisStep,
)
from app.services.growth_analysis_worker import (
    analyze_signal,
    get_or_create_analysis_config,
    should_analyze_signal,
)

logger = logging.getLogger(__name__)

# Worker configuration
POLL_INTERVAL = 2.0  # seconds between polls
CLAIM_TIMEOUT = 300  # seconds before a claimed task is considered stuck (5 min)
PROCESSING_TIMEOUT = 600  # seconds before a PROCESSING task is considered stuck (10 min)
MAX_CONCURRENT_TASKS = 1  # max tasks to process concurrently
WORKER_ID = f"{socket.gethostname()}-{os.getpid()}"

# Shutdown flag
_shutdown = False


def handle_shutdown(signum, frame):
    """Handle shutdown signals gracefully."""
    global _shutdown
    logger.info(f"Received shutdown signal {signum}, finishing current tasks...")
    _shutdown = True


async def claim_task(session: AsyncSession) -> Optional[GrowthAnalysisTask]:
    """
    Claim a pending task for processing.
    
    Uses UPDATE ... WHERE to atomically claim the task.
    Returns None if no tasks available.
    """
    # Find oldest pending task (or stuck processing task)
    stuck_threshold = datetime.utcnow() - timedelta(seconds=CLAIM_TIMEOUT)
    
    result = await session.execute(
        select(GrowthAnalysisTask)
        .where(
            and_(
                GrowthAnalysisTask.status.in_([
                    QueueStatus.PENDING.value,
                ]),
            )
            | and_(
                GrowthAnalysisTask.status == QueueStatus.PROCESSING.value,
                GrowthAnalysisTask.claimed_at < stuck_threshold,
            )
        )
        .order_by(
            GrowthAnalysisTask.priority.desc(),
            GrowthAnalysisTask.created_at.asc(),
        )
        .limit(1)
        .with_for_update(skip_locked=True)  # Skip locked rows for concurrency
    )
    task = result.scalar_one_or_none()
    
    if not task:
        return None
    
    # Claim the task
    task.status = QueueStatus.PROCESSING.value
    task.worker_id = WORKER_ID
    task.claimed_at = datetime.utcnow()
    task.started_at = datetime.utcnow()
    task.current_step = AnalysisStep.LOADING_CONTEXT.value
    
    await session.commit()
    
    logger.info(f"Claimed task {task.id} for signal {task.signal_id}")
    return task


async def process_task(session: AsyncSession, task: GrowthAnalysisTask) -> bool:
    """
    Process a single analysis task.
    
    Returns True if successful, False otherwise.
    """
    try:
        # Load the signal
        result = await session.execute(
            select(DemandSignal).where(DemandSignal.id == task.signal_id)
        )
        signal = result.scalar_one_or_none()
        
        if not signal:
            task.status = QueueStatus.FAILED.value
            task.current_step = AnalysisStep.FAILED.value
            task.error_message = f"Signal {task.signal_id} not found"
            task.completed_at = datetime.utcnow()
            await session.commit()
            return False
        
        # Check if already analyzed
        result = await session.execute(
            select(GrowthInsight).where(GrowthInsight.signal_id == signal.id)
        )
        existing_insight = result.scalar_one_or_none()
        
        if existing_insight:
            task.status = QueueStatus.COMPLETED.value
            task.current_step = AnalysisStep.COMPLETED.value
            task.insight_id = existing_insight.id
            task.step_message = "Signal already analyzed"
            task.completed_at = datetime.utcnow()
            await session.commit()
            logger.info(f"Task {task.id}: Signal already has insight {existing_insight.id}")
            return True
        
        # Get analysis config
        config = await get_or_create_analysis_config(session, signal.project_id)
        
        # Check if should analyze
        if not await should_analyze_signal(config, signal):
            task.status = QueueStatus.COMPLETED.value
            task.current_step = AnalysisStep.COMPLETED.value
            task.step_message = "Signal filtered by config rules"
            task.completed_at = datetime.utcnow()
            await session.commit()
            logger.info(f"Task {task.id}: Signal filtered by config")
            return True
        
        # Run analysis
        insight = await analyze_signal(session, signal, config, task)
        
        if insight:
            task.status = QueueStatus.COMPLETED.value
            task.current_step = AnalysisStep.COMPLETED.value
            task.insight_id = insight.id
            task.completed_at = datetime.utcnow()
            await session.commit()
            logger.info(f"Task {task.id}: Created insight {insight.id}")
            return True
        else:
            # Analysis returned None but didn't raise exception
            task.status = QueueStatus.FAILED.value
            task.current_step = AnalysisStep.FAILED.value
            task.error_message = "Analysis returned no insight"
            task.retry_count += 1
            
            # Check if should retry
            if task.retry_count < task.max_retries:
                task.status = QueueStatus.PENDING.value
                task.current_step = AnalysisStep.QUEUED.value
                logger.info(f"Task {task.id}: Retrying ({task.retry_count}/{task.max_retries})")
            else:
                task.completed_at = datetime.utcnow()
                logger.warning(f"Task {task.id}: Max retries exceeded")
            
            await session.commit()
            return False
            
    except Exception as e:
        logger.exception(f"Task {task.id} failed: {e}")
        
        task.error_message = str(e)[:500]  # Truncate long errors
        task.retry_count += 1
        
        # Check if should retry
        if task.retry_count < task.max_retries:
            task.status = QueueStatus.PENDING.value
            task.current_step = AnalysisStep.QUEUED.value
            logger.info(f"Task {task.id}: Retrying after error ({task.retry_count}/{task.max_retries})")
        else:
            task.status = QueueStatus.FAILED.value
            task.current_step = AnalysisStep.FAILED.value
            task.completed_at = datetime.utcnow()
            logger.warning(f"Task {task.id}: Max retries exceeded after error")
        
        await session.commit()
        return False


async def cleanup_stuck_tasks(session: AsyncSession) -> int:
    """
    Mark stuck PROCESSING tasks as FAILED.
    
    Tasks that have been PROCESSING for longer than PROCESSING_TIMEOUT
    are considered stuck (worker crashed) and marked as FAILED.
    
    Returns number of tasks cleaned up.
    """
    from sqlalchemy import update
    
    timeout_threshold = datetime.utcnow() - timedelta(seconds=PROCESSING_TIMEOUT)
    
    result = await session.execute(
        update(GrowthAnalysisTask)
        .where(
            and_(
                GrowthAnalysisTask.status == QueueStatus.PROCESSING.value,
                GrowthAnalysisTask.started_at < timeout_threshold,
            )
        )
        .values(
            status=QueueStatus.FAILED.value,
            current_step=AnalysisStep.FAILED.value,
            error_message=f"Task timed out after {PROCESSING_TIMEOUT}s",
            completed_at=datetime.utcnow(),
        )
    )
    
    if result.rowcount > 0:
        await session.commit()
        logger.warning(f"Cleaned up {result.rowcount} stuck PROCESSING tasks (timeout)")
    
    return result.rowcount


async def worker_loop():
    """Main worker loop that polls for tasks."""
    logger.info(f"Analysis queue worker started (id={WORKER_ID})")
    
    # Cleanup counter - run cleanup every N iterations
    cleanup_counter = 0
    CLEANUP_INTERVAL = 30  # Run cleanup every 30 poll cycles (~1 minute)
    
    while not _shutdown:
        try:
            async with get_async_session() as session:
                # Periodically cleanup stuck tasks
                cleanup_counter += 1
                if cleanup_counter >= CLEANUP_INTERVAL:
                    await cleanup_stuck_tasks(session)
                    cleanup_counter = 0
                
                # Try to claim a task
                task = await claim_task(session)
                
                if task:
                    # Process the task
                    await process_task(session, task)
                else:
                    # No tasks available, wait before polling again
                    await asyncio.sleep(POLL_INTERVAL)
                    
        except Exception as e:
            logger.exception(f"Worker loop error: {e}")
            await asyncio.sleep(POLL_INTERVAL * 2)  # Back off on error
    
    logger.info("Analysis queue worker shutting down")


async def run_worker():
    """Run the worker with signal handling."""
    # Set up signal handlers
    signal.signal(signal.SIGINT, handle_shutdown)
    signal.signal(signal.SIGTERM, handle_shutdown)
    
    await worker_loop()


def enqueue_analysis(
    session: AsyncSession,
    signal_id: UUID,
    project_id: Optional[UUID] = None,
    priority: int = 0,
    business_profile_id: Optional[UUID] = None,
) -> GrowthAnalysisTask:
    """
    Enqueue a signal for analysis.
    
    This is a synchronous helper to be used within an existing session.
    For API usage, use the async version.
    """
    task = GrowthAnalysisTask(
        business_profile_id=business_profile_id,
        signal_id=signal_id,
        project_id=project_id,
        status=QueueStatus.PENDING.value,
        priority=priority,
        current_step=AnalysisStep.QUEUED.value,
    )
    session.add(task)
    return task


async def enqueue_analysis_async(
    signal_id: UUID,
    project_id: Optional[UUID] = None,
    priority: int = 0,
    business_profile_id: Optional[UUID] = None,
) -> GrowthAnalysisTask:
    """
    Enqueue a signal for analysis (async version).
    
    Creates a new session and commits the task.
    """
    async with get_async_session() as session:
        task = enqueue_analysis(
            session,
            signal_id,
            project_id,
            priority,
            business_profile_id=business_profile_id,
        )
        await session.commit()
        await session.refresh(task)
        return task


async def get_queue_stats() -> dict:
    """Get current queue statistics."""
    async with get_async_session() as session:
        # Count by status
        from sqlalchemy import func
        
        result = await session.execute(
            select(
                GrowthAnalysisTask.status,
                func.count(GrowthAnalysisTask.id)
            )
            .group_by(GrowthAnalysisTask.status)
        )
        status_counts = {row[0]: row[1] for row in result}
        
        return {
            "pending": status_counts.get(QueueStatus.PENDING.value, 0),
            "processing": status_counts.get(QueueStatus.PROCESSING.value, 0),
            "completed": status_counts.get(QueueStatus.COMPLETED.value, 0),
            "failed": status_counts.get(QueueStatus.FAILED.value, 0),
            "worker_id": WORKER_ID,
        }


# Entry point for running as standalone script
if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    
    asyncio.run(run_worker())
