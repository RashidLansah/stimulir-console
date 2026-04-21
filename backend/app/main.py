import logging
import sys
import traceback
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
import httpx
from app.core.config import settings
from app.core import tenant_scope  # noqa: F401 - registers tenant scope SQLAlchemy hooks
import app.models  # noqa: F401 - register SQLAlchemy models before ORM use
from app.api.v1.api import api_router
from app.api import deps
from app.services.runtime_launcher import (
    RuntimeTasks,
    includes_role,
    normalize_role,
    start_runtime_tasks,
    stop_runtime_tasks,
    sync_prompts,
)
from app.services.adapter_runtime_sync import sync_active_adapter_manifests_to_hybrie
from asyncpg.exceptions import CannotConnectNowError
from sqlalchemy.exc import DisconnectionError, OperationalError, TimeoutError as SQLAlchemyTimeoutError

# Configure logging so app/choreo loggers output to stderr (visible in uvicorn)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    stream=sys.stderr,
)

logger = logging.getLogger(__name__)
APP_ROLE = normalize_role(settings.APP_ROLE)
runtime_tasks = RuntimeTasks()

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application lifespan for API and role-driven background workers."""
    global runtime_tasks
    logger.info("Application startup with APP_ROLE=%s", APP_ROLE)

    if includes_role(APP_ROLE, "api") or includes_role(APP_ROLE, "scheduler"):
        await sync_prompts()

    runtime_tasks = await start_runtime_tasks(APP_ROLE)

    # Register SQLAlchemy cache invalidation hooks (auto-invalidate on flush)
    from app.core.cache_hooks import register_cache_hooks
    register_cache_hooks()

    # Warm the Redis connection (non-blocking -- falls back to local if unavailable)
    from app.core.cache import get_redis
    await get_redis()

    if includes_role(APP_ROLE, "api"):
        try:
            from app.core.database import get_async_session

            async with get_async_session() as db:
                sync_result = await sync_active_adapter_manifests_to_hybrie(db)
                await db.commit()
            logger.info(
                "Adaptive adapter runtime sync finished: manifests=%s targets=%s synced=%s errors=%s",
                sync_result.get("manifests", 0),
                sync_result.get("targets", 0),
                len(sync_result.get("synced") or []),
                len(sync_result.get("errors") or []),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Adaptive adapter runtime sync on startup failed: %s", exc)

    # Initialize PostHog client on startup (warms the LRU cache)
    try:
        from app.services.posthog_client import get_posthog_client
        get_posthog_client()
    except Exception as _ph_err:
        logger.warning("PostHog client init failed: %s", _ph_err)

    yield

    logger.info("Stopping runtime tasks for APP_ROLE=%s", APP_ROLE)
    await stop_runtime_tasks(runtime_tasks)

    # Flush PostHog events before shutdown
    try:
        from app.services.posthog_client import get_posthog_client
        get_posthog_client().flush()
    except Exception as _ph_err:
        logger.warning("PostHog flush failed: %s", _ph_err)

    # Shutdown: close Redis cache connection
    logger.info("Closing Redis cache connection...")
    from app.core.cache import close_redis
    await close_redis()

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
        except (CannotConnectNowError, DisconnectionError, OperationalError, SQLAlchemyTimeoutError) as e:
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
            message = str(e)
            if (
                "MaxClientsInSessionMode" in message
                or "Max client connections reached" in message
                or "max clients reached" in message
            ):
                logger.error(
                    "Database max-clients error while handling %s %s: %s",
                    request.method,
                    request.url.path,
                    message,
                )
                return JSONResponse(
                    status_code=503,
                    content={
                        "success": False,
                        "error": {
                            "code": "service_unavailable",
                            "message": "Database connection capacity reached, please retry",
                        },
                    },
                )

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
        "https://console.stimulir.com",
        "https://api.stimulir.com",
        "https://downloads.stimulir.com",
        "chrome-extension://*",  # Allow Chrome extension
    ],
    allow_origin_regex=r"(^https?://(localhost|127\.0\.0\.1)(:\d+)?$)|(^chrome-extension://.*$)|(^https://([a-z0-9-]+\.)?stimulir\.com$)",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Security headers middleware — enforce HSTS, X-Content-Type-Options, etc.
# Only active in non-development environments to avoid interfering with local dev.
class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

if settings.ENVIRONMENT != "development":
    app.add_middleware(SecurityHeadersMiddleware)

app.include_router(api_router, prefix=settings.API_V1_STR)
# WebSocket deprecated - replaced by lease-based worker loop (polling)
# app.include_router(websocket.router)


@app.get("/health")
async def health_check():
    """Health check endpoint with worker status and connection pool monitoring."""
    from app.services.choreo_worker import (
        CHOREO_WORKER_RUNNING,
        CHOREO_WORKER_HEARTBEAT,
        CHOREO_WORKER_LAST_ERROR,
        CHOREO_WORKER_POLL_COUNT,
        CHOREO_WORKER_LAST_POLL,
    )
    from app.core.database import get_pool_status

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

        # In split-role deployments APP_ROLE=api does not host the worker loop.
        # Probe Choreo service health before declaring worker as stopped.
        role = APP_ROLE.strip().lower()
        hosts_research_worker = role in {"all", "worker-research"}
        if not hosts_research_worker:
            choreo_url = (settings.CHOREO_SERVER_URL or "").strip().rstrip("/")
            if choreo_url:
                try:
                    async with httpx.AsyncClient(timeout=2.0) as client:
                        response = await client.get(f"{choreo_url}/health")
                    if response.status_code < 400:
                        worker_status = "running"
                    elif worker_status == "stopped":
                        worker_status = "degraded"
                except httpx.HTTPError:
                    if worker_status == "stopped":
                        worker_status = "degraded"

    return {
        "status": "ok",
        "version": settings.APP_VERSION or "dev",
        "commit": settings.APP_COMMIT or None,
        "app_role": APP_ROLE,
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


@app.get("/livez")
async def liveness_check():
    """Lightweight liveness probe for container healthchecks and local startup."""
    return {
        "status": "ok",
        "version": settings.APP_VERSION or "dev",
        "app_role": APP_ROLE,
    }


@app.get(f"{settings.API_V1_STR}/auth/me")
async def read_users_me(current_user: dict = Depends(deps.get_current_user)):
    return current_user

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)  # nosec B104 - intentional local/dev bind
