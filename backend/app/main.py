import asyncio
import logging
import sys
import traceback
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from app.core.config import settings
from app.api.v1.api import api_router
from app.api import deps
from app.services import WorkerExecutor
from app.services.growth_worker_executor import GrowthWorkerExecutor
from asyncpg.exceptions import CannotConnectNowError
from sqlalchemy.exc import DisconnectionError, OperationalError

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
lease_cleanup_task: asyncio.Task | None = None
growth_worker_task: asyncio.Task | None = None
experiment_scheduler_task: asyncio.Task | None = None
bookkeeper_worker_task: asyncio.Task | None = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application lifespan - start/stop background worker and sync prompts."""
    global worker_task, choreo_worker_task, lease_cleanup_task, growth_worker_task, experiment_scheduler_task, bookkeeper_worker_task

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
        from app.services.choreo_worker import start_choreo_worker, start_lease_cleanup_worker

        # Start lease cleanup worker (runs independently to clean expired leases)
        lease_cleanup_task = asyncio.create_task(start_lease_cleanup_worker())
        logger.info("Lease cleanup worker started")

        # Simple startup like growth worker - let system handle restarts
        choreo_worker_task = asyncio.create_task(start_choreo_worker())
        logger.info("Choreo worker started")
    else:
        logger.info("Starting legacy research worker (WorkerExecutor)...")
        worker = WorkerExecutor()
        worker_task = asyncio.create_task(worker.run_loop())
        logger.info("Legacy research worker task created")

    # Outbox dispatcher removed - using direct Choreo event sending

    # Start the growth worker (for growth engine tasks)
    if getattr(settings, "GROWTH_WORKER_ENABLED", False):
        logger.info("Starting growth worker...")
        growth_worker = GrowthWorkerExecutor()
        growth_worker_task = asyncio.create_task(growth_worker.run_loop())
        logger.info("Growth worker started")
    else:
        logger.info("Growth worker disabled (set GROWTH_WORKER_ENABLED=true to enable)")

    # Start experiment scheduler (for scheduled simulations)
    if getattr(settings, "EXPERIMENT_SCHEDULER_ENABLED", False):
        logger.info("Starting experiment scheduler...")
        from app.services.experiment_scheduler import ExperimentScheduler
        experiment_scheduler = ExperimentScheduler()
        experiment_scheduler_task = asyncio.create_task(experiment_scheduler.run_loop())
        logger.info("Experiment scheduler started")
    else:
        logger.info("Experiment scheduler disabled (set EXPERIMENT_SCHEDULER_ENABLED=true to enable)")

    # Start bookkeeper worker (for Xero automation) if enabled
    if getattr(settings, "BOOKKEEPER_ENABLED", False):
        if settings.CHOREO_ENABLED:
            # Register bookkeeper functions on the shared choreo worker
            from app.services import bookkeeper_worker  # noqa: F401
            logger.info("Bookkeeper functions registered with shared Choreo worker")
        else:
            logger.info("Starting bookkeeper worker...")
            from app.services.bookkeeper_worker import start_bookkeeper_worker

            async def _run_bookkeeper():
                while True:
                    try:
                        await start_bookkeeper_worker()
                    except asyncio.CancelledError:
                        logger.info("Bookkeeper worker cancelled - shutdown")
                        raise
                    except Exception as e:
                        logger.error(f"Bookkeeper worker crashed: {e}", exc_info=True)
                        logger.info("Restarting bookkeeper worker in 5 seconds...")
                        await asyncio.sleep(5)

            bookkeeper_worker_task = asyncio.create_task(_run_bookkeeper())
            logger.info("Bookkeeper worker task created")
    else:
        logger.info("Bookkeeper worker disabled (set BOOKKEEPER_ENABLED=true to enable)")

    yield

    # Shutdown: stop the workers first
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

    if lease_cleanup_task:
        lease_cleanup_task.cancel()
        try:
            await lease_cleanup_task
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

    if bookkeeper_worker_task:
        bookkeeper_worker_task.cancel()
        try:
            await bookkeeper_worker_task
        except asyncio.CancelledError:
            pass

    logger.info("Workers stopped")

    # Shutdown: close database connections
    logger.info("Closing database connections...")
    from app.core.database import engine
    await engine.dispose()
    logger.info("Database connections closed")

app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    lifespan=lifespan
)

# In dev, return JSON + stack traces for unhandled 500s so the frontend can
# actually see the root cause. This also ensures CORS headers are present
# on 500s (CORS middleware wraps this middleware below).
class DevExceptionMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        try:
            return await call_next(request)
        except HTTPException:
            raise
        except (CannotConnectNowError, DisconnectionError, OperationalError) as e:
            logger.error(
                "Database connection error while handling %s %s: %s",
                request.method,
                request.url.path,
                str(e),
            )
            return JSONResponse(
                status_code=503,
                content={
                    "success": False,
                    "error": {
                        "code": "service_unavailable",
                        "message": "Database temporarily unavailable, please retry",
                    },
                },
            )
        except Exception as e:
            logger.error(
                "Unhandled error while handling %s %s",
                request.method,
                request.url.path,
                exc_info=True,
            )

            payload = {
                "success": False,
                "error": {
                    "code": "internal_server_error",
                    "message": str(e),
                },
            }
            if settings.ENVIRONMENT == "development":
                payload["error"]["trace"] = traceback.format_exc()

            return JSONResponse(status_code=500, content=payload)

app.add_middleware(DevExceptionMiddleware)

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
    """Health check endpoint with worker status and connection pool monitoring."""
    from app.services.choreo_worker import (
        CHOREO_WORKER_RUNNING,
        CHOREO_WORKER_HEARTBEAT,
        CHOREO_WORKER_LAST_ERROR,
        CHOREO_WORKER_POLL_COUNT,
        CHOREO_WORKER_LAST_POLL,
    )
    from app.core.database import get_pool_status, engine

    pool_status = None
    db_healthy = False
    try:
        pool_status = get_pool_status()
        db_healthy = True
    except Exception as e:
        logger.warning(f"Database health check failed: {e}")

    worker_status = "disabled"
    if settings.CHOREO_ENABLED:
        if CHOREO_WORKER_RUNNING:
            if CHOREO_WORKER_POLL_COUNT > 0:
                worker_status = "running"
            else:
                worker_status = "starting"
        else:
            worker_status = "stopped"

    return {
        "status": "ok",
        "version": "0.1.0",
        "database": {
            "healthy": db_healthy,
            "pool": pool_status,
        },
        "choreo_worker": {
            "enabled": settings.CHOREO_ENABLED,
            "status": worker_status,
            "heartbeat": CHOREO_WORKER_HEARTBEAT.isoformat() if CHOREO_WORKER_HEARTBEAT else None,
            "last_error": CHOREO_WORKER_LAST_ERROR,
            "poll_count": CHOREO_WORKER_POLL_COUNT,
            "last_poll": CHOREO_WORKER_LAST_POLL.isoformat() if CHOREO_WORKER_LAST_POLL else None,
        },
    }


@app.get(f"{settings.API_V1_STR}/auth/me")
async def read_users_me(current_user: dict = Depends(deps.get_current_user)):
    return current_user

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
