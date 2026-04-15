from contextlib import asynccontextmanager
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker, declarative_base
from sqlalchemy.pool import AsyncAdaptedQueuePool, NullPool
from app.core.config import settings
import logging

logger = logging.getLogger(__name__)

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
    "echo": settings.ENVIRONMENT == "development",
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
            "idle_in_transaction_session_timeout": "30000",
        },
    }
    if database_ssl_mode:
        engine_kwargs["connect_args"]["ssl"] = database_ssl_mode

engine = create_async_engine(database_url, **engine_kwargs)

def get_pool_status() -> dict:
    """Get current connection pool status for monitoring."""
    pool = engine.pool
    return {
        "pool_size": getattr(pool, 'size', 0),
        "pool_checked_out": getattr(pool, '_checked_out', 0),
        "pool_checked_in": getattr(pool, '_checked_in', 0),
        "pool_overflow": getattr(pool, 'overflow', 0),
        "max_overflow": max_overflow,
    }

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
            await session.close()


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
            await session.rollback()
            raise
        finally:
            await session.close()
