from contextlib import asynccontextmanager
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker, declarative_base
from sqlalchemy.pool import AsyncAdaptedQueuePool, NullPool
from app.core.config import settings
import logging

logger = logging.getLogger(__name__)


def _is_closed_connection_cleanup_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return (
        "underlying connection is closed" in text
        or "connection is closed" in text
        or "cannot call transaction.rollback" in text
    )

database_url = (settings.DATABASE_URL or "").strip()
if (
    (database_url.startswith('"') and database_url.endswith('"'))
    or (database_url.startswith("'") and database_url.endswith("'"))
):
    database_url = database_url[1:-1]
if database_url.startswith("postgres://"):
    database_url = database_url.replace("postgres://", "postgresql+asyncpg://", 1)
elif database_url.startswith("postgresql://"):
    database_url = database_url.replace("postgresql://", "postgresql+asyncpg://", 1)

pool_size = settings.DB_POOL_SIZE
max_overflow = settings.DB_MAX_OVERFLOW
is_sqlite = database_url.startswith("sqlite")
database_ssl_mode = None

if not is_sqlite:
    parsed_url = urlsplit(database_url)
    query_params = parse_qsl(parsed_url.query, keep_blank_values=True)
    filtered_query_params = []
    for key, value in query_params:
        if key == "sslmode" and value:
            database_ssl_mode = value
            continue
        filtered_query_params.append((key, value))

    database_url = urlunsplit(
        (
            parsed_url.scheme,
            parsed_url.netloc,
            parsed_url.path,
            urlencode(filtered_query_params),
            parsed_url.fragment,
        )
    )

    # Enforce SSL for production/staging database connections (Plaid Q8 compliance)
    # via asyncpg's supported `ssl` connect arg instead of URL query params.
    if settings.ENVIRONMENT in ("production", "prod", "staging") and not database_ssl_mode:
        database_ssl_mode = "require"

engine_kwargs = {
    "echo": settings.DB_ECHO_SQL,
    "future": True,
    "max_identifier_length": 63 if not is_sqlite else 255,
}

if is_sqlite:
    from sqlalchemy.pool import StaticPool
    engine_kwargs["poolclass"] = StaticPool
else:
    # Connection pooling for Postgres / Supabase.
    #
    # We talk to the Supabase **direct** host (`db.<ref>.supabase.co:5432`)
    # via the IPv4 add-on, not through the shared PgBouncer pooler. So the
    # normal AsyncAdaptedQueuePool is the right default — each pooled
    # connection is a real PG backend that stays warm across queries,
    # collapsing TCP+TLS+asyncpg handshake overhead to (near) zero on the
    # hot path.
    #
    # statement_cache_size=0 and idle_in_transaction_session_timeout (below)
    # are kept for belt-and-braces safety if someone points DATABASE_URL
    # back at the transaction-mode pooler for a specific env.
    #
    # Escape hatch: DB_USE_NULL_POOL=true forces NullPool (opens a fresh
    # connection per query). Use this only for one-off migrations or when
    # debugging connection-state leaks.
    use_null_pool = bool(getattr(settings, "DB_USE_NULL_POOL", False))
    if use_null_pool:
        engine_kwargs["poolclass"] = NullPool
    else:
        engine_kwargs["poolclass"] = AsyncAdaptedQueuePool
        engine_kwargs["pool_size"] = pool_size
        engine_kwargs["max_overflow"] = max_overflow
        engine_kwargs["pool_timeout"] = settings.DB_POOL_TIMEOUT
        # pool_pre_ping issues a SELECT 1 on every acquire — a full RTT of
        # pure overhead per query. Disabled by default; pool_recycle and
        # asyncpg's own dead-connection detection handle stale conns. Flip
        # DB_POOL_PRE_PING=true only if you hit mid-tx "connection closed".
        engine_kwargs["pool_pre_ping"] = settings.DB_POOL_PRE_PING
        engine_kwargs["pool_recycle"] = settings.DB_POOL_RECYCLE_SECONDS
        engine_kwargs["pool_use_lifo"] = True
    engine_kwargs["connect_args"] = {
        "timeout": settings.DB_POOL_TIMEOUT,
        "command_timeout": 30,
        "statement_cache_size": 0,
        "server_settings": {
            "idle_in_transaction_session_timeout": str(settings.DB_IDLE_IN_TRANSACTION_TIMEOUT_MS),
        },
    }
    if database_ssl_mode:
        engine_kwargs["connect_args"]["ssl"] = database_ssl_mode

engine = create_async_engine(database_url, **engine_kwargs)


def _read_pool_stat(pool: object, *names: str) -> int:
    """Return a normalized pool stat from either a public method or raw attr."""
    for name in names:
        value = getattr(pool, name, None)
        if value is None:
            continue
        try:
            resolved = value() if callable(value) else value
        except Exception as exc:  # noqa: BLE001
            logger.warning("failed to read DB pool stat %s: %s", name, exc)
            return 0
        try:
            return int(resolved or 0)
        except (TypeError, ValueError):
            logger.warning("unexpected DB pool stat %s value: %r", name, resolved)
            return 0
    return 0


def get_pool_status() -> dict:
    """Get current connection pool status for monitoring."""
    pool = engine.pool
    return {
        "pool_size": _read_pool_stat(pool, "size"),
        "pool_checked_out": _read_pool_stat(pool, "checkedout", "_checked_out"),
        "pool_checked_in": _read_pool_stat(pool, "checkedin", "_checked_in"),
        "pool_overflow": _read_pool_stat(pool, "overflow"),
        "max_overflow": max_overflow,
    }


def pool_saturation_ratio() -> float:
    """Return a 0..1 saturation ratio for the connection pool.

    Pool capacity is ``pool_size + max_overflow``. In-use connections are
    ``_checked_out``. Used as a saturation signal so we can log a warning
    + emit a metric before requests start timing out waiting for a slot.
    """
    status = get_pool_status()
    checked_out = float(status["pool_checked_out"])
    capacity = float(status["pool_size"] + (status["max_overflow"] or 0))
    if capacity <= 0:
        return 0.0
    return min(1.0, checked_out / capacity)


async def db_ping(*, timeout_seconds: float = 2.0) -> tuple[bool, str | None]:
    """Exercise the asyncpg connect path with a real ``SELECT 1``.

    Used by the ``/ready`` readiness probe and the startup gate so a pod
    that can't actually reach the database fails out of rotation instead
    of black-holing user traffic. Bounded by ``timeout_seconds`` because
    a hung asyncpg connect can otherwise stall the probe indefinitely.

    Returns ``(True, None)`` on success or ``(False, "<error message>")``
    so the caller can log/log+exit/log+503 as it sees fit.
    """
    import asyncio

    from sqlalchemy import text as _sa_text

    try:
        async with asyncio.timeout(timeout_seconds):
            async with AsyncSessionLocal() as session:
                result = await session.execute(_sa_text("SELECT 1"))
                row = result.scalar_one_or_none()
                if int(row or 0) != 1:
                    return (False, f"unexpected SELECT 1 result: {row!r}")
                return (True, None)
    except asyncio.TimeoutError:
        return (False, f"timed out after {timeout_seconds:.1f}s")
    except Exception as exc:  # noqa: BLE001
        return (False, f"{type(exc).__name__}: {exc}")


async def wait_for_database_ready(
    *,
    max_attempts: int = 10,
    initial_backoff_seconds: float = 0.5,
    max_backoff_seconds: float = 5.0,
    probe_timeout_seconds: float = 2.0,
) -> bool:
    """Block until ``db_ping`` succeeds or all retries are exhausted.

    Called from the FastAPI lifespan on startup so a pod that can't open
    a connection (wrong env, VPC route flake, Postgres `max_connections`
    saturated mid-rollout) exits and lets the orchestrator restart it
    instead of joining the load balancer half-broken. Returns ``True``
    if the database became reachable, ``False`` after all retries fail.
    """
    import asyncio

    backoff = initial_backoff_seconds
    last_error: str | None = None
    for attempt in range(1, max_attempts + 1):
        ok, err = await db_ping(timeout_seconds=probe_timeout_seconds)
        if ok:
            if attempt > 1:
                logger.info(
                    "database became reachable on attempt %d/%d",
                    attempt,
                    max_attempts,
                )
            return True
        last_error = err
        logger.warning(
            "database ping failed (attempt %d/%d): %s",
            attempt,
            max_attempts,
            err,
        )
        if attempt < max_attempts:
            await asyncio.sleep(backoff)
            backoff = min(max_backoff_seconds, backoff * 2)
    logger.error(
        "database not reachable after %d attempts; last error: %s",
        max_attempts,
        last_error,
    )
    return False

# Create async session factory
AsyncSessionLocal = sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False
)

Base = declarative_base()

async def get_db():
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            try:
                await session.close()
            except Exception as exc:
                if not _is_closed_connection_cleanup_error(exc):
                    raise
                logger.warning("Suppressed closed database connection during request session cleanup: %s", exc)


@asynccontextmanager
async def get_async_session():
    """
    Async context manager for getting a database session.
    Use this for background workers and scripts that need their own session.

    Usage:
        async with get_async_session() as session:
            # use session
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            try:
                await session.rollback()
            except Exception as rollback_exc:
                if not _is_closed_connection_cleanup_error(rollback_exc):
                    raise
                logger.warning("Suppressed closed database connection during rollback cleanup: %s", rollback_exc)
            raise
        finally:
            try:
                await session.close()
            except Exception as close_exc:
                if not _is_closed_connection_cleanup_error(close_exc):
                    raise
                logger.warning("Suppressed closed database connection during session cleanup: %s", close_exc)
