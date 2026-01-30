import asyncio
import logging
import sys
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.api.v1.api import api_router
from app.api import deps
from app.services import WorkerExecutor
from app.services.growth_worker_executor import GrowthWorkerExecutor

# Configure logging so app/choreo loggers output to stderr (visible in uvicorn)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    stream=sys.stderr,
)

logger = logging.getLogger(__name__)

# Background worker tasks
worker_task: asyncio.Task | None = None
choreo_worker_task: asyncio.Task | None = None
growth_worker_task: asyncio.Task | None = None
experiment_scheduler_task: asyncio.Task | None = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application lifespan - start/stop background worker and sync prompts."""
    global worker_task, choreo_worker_task, growth_worker_task, experiment_scheduler_task

    # Sync prompts from seed files to database
    logger.info("Syncing prompts from seed files...")
    try:
        from app.core.database import get_async_session
        from app.services.prompt_manager import PromptManager

        async with get_async_session() as db:
            manager = PromptManager(db)
            results = await manager.sync_all_prompts()
            logger.info(f"Prompts synced: {results['synced']} synced, {results['skipped']} skipped, {results['failed']} failed")
    except Exception as e:
        logger.error(f"Failed to sync prompts on startup: {e}")

    # Start the background worker (for research tasks)
    # Use Choreo if enabled, otherwise fall back to legacy WorkerExecutor
    if settings.CHOREO_ENABLED:
        logger.info(f"Starting Choreo-based research worker, server={settings.CHOREO_SERVER_URL}")
        from app.services.choreo_worker import start_choreo_worker

        async def _run_choreo_worker():
            try:
                await start_choreo_worker()
            except Exception as e:
                logger.error(f"Choreo worker crashed: {e}", exc_info=True)

        choreo_worker_task = asyncio.create_task(_run_choreo_worker())
        logger.info("Choreo worker task created")
    else:
        logger.info("Starting legacy research worker (WorkerExecutor)...")
        worker = WorkerExecutor()
        worker_task = asyncio.create_task(worker.run_loop())
        logger.info("Legacy research worker task created")

    # Start the growth worker (for growth engine tasks)
    logger.info("Starting growth worker...")
    growth_worker = GrowthWorkerExecutor()
    growth_worker_task = asyncio.create_task(growth_worker.run_loop())
    logger.info("Growth worker started")

    # Start experiment scheduler (for scheduled simulations)
    logger.info("Starting experiment scheduler...")
    from app.services.experiment_scheduler import ExperimentScheduler
    experiment_scheduler = ExperimentScheduler()
    experiment_scheduler_task = asyncio.create_task(experiment_scheduler.run_loop())
    logger.info("Experiment scheduler started")

    yield

    # Shutdown: stop the workers
    logger.info("Stopping workers...")
    if worker_task:
        worker_task.cancel()
        try:
            await worker_task
        except asyncio.CancelledError:
            pass

    if choreo_worker_task:
        choreo_worker_task.cancel()
        try:
            await choreo_worker_task
        except asyncio.CancelledError:
            pass

    if growth_worker_task:
        growth_worker_task.cancel()
        try:
            await growth_worker_task
        except asyncio.CancelledError:
            pass

    if experiment_scheduler_task:
        experiment_scheduler_task.cancel()
        try:
            await experiment_scheduler_task
        except asyncio.CancelledError:
            pass

    logger.info("Workers stopped")

app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    lifespan=lifespan
)

# Set up CORS - allow all localhost ports for development + Chrome extension
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:5174",
        "http://localhost:5175",
        "http://localhost:5176",
        "http://localhost:3000",
        "chrome-extension://*",  # Allow Chrome extension
    ],
    allow_origin_regex=r"(^https?://(localhost|127\.0\.0\.1)(:\d+)?$)|(^chrome-extension://.*$)",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.API_V1_STR)
# WebSocket deprecated - replaced by lease-based worker loop (polling)
# app.include_router(websocket.router)

@app.get("/health")
def health_check():
    return {"status": "ok", "version": "0.1.0"}

@app.get(f"{settings.API_V1_STR}/auth/me")
async def read_users_me(current_user: dict = Depends(deps.get_current_user)):
    return current_user

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
