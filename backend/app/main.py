import logging
import sys
import traceback
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException, Response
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
from sqlalchemy.exc import DisconnectionError, OperationalError, TimeoutError as SQLAlchemyTimeoutError

try:
    from asyncpg.exceptions import CannotConnectNowError
except Exception:  # pragma: no cover - defensive fallback for partial test stubs
    class CannotConnectNowError(Exception):
        pass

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
    from app.services import autumn_webhook_verifier

    try:
        autumn_webhook_verifier.assert_secure_webhook_configuration()
    except RuntimeError as exc:
        logger.critical("Refusing startup: %s", exc)
        raise

    # Startup gate: probe the database before accepting traffic. A pod
    # that can't reach Postgres (bad env, VPC routing flake, pooler at
    # ``max_connections`` mid-rollout) exits and lets the orchestrator
    # restart it instead of joining the load balancer half-broken and
    # 403-ing every authenticated request.
    if includes_role(APP_ROLE, "api"):
        from app.core.database import wait_for_database_ready

        startup_db_ok = await wait_for_database_ready(
            max_attempts=int(getattr(settings, "STARTUP_DB_PROBE_MAX_ATTEMPTS", 10)),
            initial_backoff_seconds=float(getattr(settings, "STARTUP_DB_PROBE_INITIAL_BACKOFF", 0.5)),
            max_backoff_seconds=float(getattr(settings, "STARTUP_DB_PROBE_MAX_BACKOFF", 5.0)),
            probe_timeout_seconds=float(getattr(settings, "STARTUP_DB_PROBE_TIMEOUT", 2.0)),
        )
        if not startup_db_ok:
            logger.critical(
                "Database not reachable at startup. Refusing to accept traffic. "
                "Process will exit so the orchestrator can reschedule this pod."
            )
            # Non-zero exit: k8s/ECS will mark the pod as failed and
            # schedule a replacement. Better than a half-up pod that
            # passes ``/livez`` but 403s every real request.
            import os
            os._exit(1)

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


@app.get("/ready")
async def readiness_check(response: Response):
    """Strict readiness probe.

    Unlike ``/livez`` (process-alive) and ``/health`` (rich diagnostic
    payload that always returns 200), this endpoint:

      * Actually issues a ``SELECT 1`` through the asyncpg connect path,
        bounded by a short timeout. A pod that can't open a database
        connection — which is the real failure mode that caused our
        production 403s — gets a 503 here so the load balancer evicts
        it from rotation instead of black-holing user traffic.
      * Reports pool saturation so an at-capacity pod can be observed
        even when individual requests are still completing.
      * Optionally probes Redis when the cache layer is configured.

    Returns 200 with ``{"status": "ready", ...}`` when all checks pass,
    or 503 with ``{"status": "degraded", "reasons": [...]}`` otherwise.
    Wire this as the k8s readinessProbe (or the equivalent on ECS / Cloud
    Run) so degraded pods stop receiving traffic without staff action.
    """
    from app.core.database import db_ping, get_pool_status, pool_saturation_ratio

    reasons: list[str] = []

    # 1. Real DB connect probe — the failure mode the existing /health
    #    misses because it only reads pool metadata.
    db_ok, db_err = await db_ping(
        timeout_seconds=float(getattr(settings, "READY_DB_PROBE_TIMEOUT", 2.0)),
    )
    if not db_ok:
        reasons.append(f"database: {db_err}")

    # 2. Pool saturation — surface as a degraded signal so a saturated
    #    pod sheds traffic before queries start timing out waiting for a
    #    slot. Configurable so the threshold can be tuned per cluster.
    saturation = pool_saturation_ratio()
    saturation_warn_at = float(
        getattr(settings, "READY_POOL_SATURATION_WARN", 0.90)
    )
    saturation_fail_at = float(
        getattr(settings, "READY_POOL_SATURATION_FAIL", 0.98)
    )
    if saturation >= saturation_fail_at:
        reasons.append(
            f"db_pool_saturation={saturation:.2f} >= "
            f"fail_threshold={saturation_fail_at:.2f}"
        )
    elif saturation >= saturation_warn_at:
        logger.warning(
            "DB pool saturation high: %.2f (warn>=%.2f, fail>=%.2f) — "
            "consider scaling replicas or trimming DB_POOL_SIZE",
            saturation,
            saturation_warn_at,
            saturation_fail_at,
        )

    # 3. Redis probe (best-effort). Cache is not strictly required for
    #    auth, but a failing Redis often correlates with broader infra
    #    issues — log it but don't fail readiness on Redis alone unless
    #    the explicit knob is set.
    redis_ok = True
    redis_err: str | None = None
    if getattr(settings, "READY_REQUIRE_REDIS", False):
        try:
            from app.core.cache import get_redis
            redis = await get_redis()
            ping = getattr(redis, "ping", None)
            if ping is not None:
                pong = await ping()
                if not pong:
                    redis_ok = False
                    redis_err = "redis ping returned falsy"
        except Exception as exc:  # noqa: BLE001
            redis_ok = False
            redis_err = f"{type(exc).__name__}: {exc}"
        if not redis_ok:
            reasons.append(f"redis: {redis_err}")

    if reasons:
        response.status_code = 503
        return {
            "status": "degraded",
            "reasons": reasons,
            "db_pool_saturation": round(saturation, 3),
            "pool": get_pool_status(),
            "version": settings.APP_VERSION or "dev",
            "app_role": APP_ROLE,
        }
    return {
        "status": "ready",
        "db_pool_saturation": round(saturation, 3),
        "pool": get_pool_status(),
        "version": settings.APP_VERSION or "dev",
        "app_role": APP_ROLE,
    }


@app.get(f"{settings.API_V1_STR}/auth/me")
async def read_users_me(current_user: dict = Depends(deps.get_current_user)):
    return current_user

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)  # nosec B104 - intentional local/dev bind
