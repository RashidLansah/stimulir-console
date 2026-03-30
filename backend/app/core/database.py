from contextlib import asynccontextmanager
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

# Enforce SSL for production/staging database connections (Plaid Q8 compliance).
if settings.ENVIRONMENT in ("production", "prod", "staging") and "sslmode" not in database_url:
    separator = "&" if "?" in database_url else "?"
    database_url = f"{database_url}{separator}sslmode=require"

pool_size = settings.DB_POOL_SIZE
max_overflow = settings.DB_MAX_OVERFLOW
is_sqlite = database_url.startswith("sqlite")

engine_kwargs = {
    "echo": settings.ENVIRONMENT == "development",
    "future": True,
    "max_identifier_length": 63 if not is_sqlite else 255,
}

if is_sqlite:
    from sqlalchemy.pool import StaticPool
    engine_kwargs["poolclass"] = StaticPool
else:
    # Supabase uses PgBouncer in transaction mode — use NullPool to avoid
    # connection-state conflicts. AsyncAdaptedQueuePool can trigger
    # "QueuePool cannot be used with asyncio engine" on some SQLAlchemy versions.
    use_null_pool = bool(getattr(settings, "DB_USE_NULL_POOL", False))
    if use_null_pool or "pooler.supabase" in database_url:
        engine_kwargs["poolclass"] = NullPool
    else:
        engine_kwargs["poolclass"] = AsyncAdaptedQueuePool if settings.ENVIRONMENT != "development" else None
        engine_kwargs["pool_size"] = pool_size
        engine_kwargs["max_overflow"] = max_overflow
        engine_kwargs["pool_timeout"] = settings.DB_POOL_TIMEOUT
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
