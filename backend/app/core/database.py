from contextlib import asynccontextmanager
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker, declarative_base
from app.core.config import settings

# Ensure async driver is used
database_url = settings.DATABASE_URL
if database_url.startswith("postgresql://"):
    database_url = database_url.replace("postgresql://", "postgresql+asyncpg://", 1)

# Create async engine with connection pool settings
# Supabase/cloud databases need these for stability
# Note: If using Supabase pooler (pgbouncer), use port 6543 for transaction mode
# Port 5432 is session mode which holds connections longer
engine = create_async_engine(
    database_url,
    echo=settings.ENVIRONMENT == "development",
    future=True,
    # Connection pool settings - increased for worker concurrency
    pool_size=10,               # Max connections in pool (was 5)
    max_overflow=5,             # Extra connections allowed (reduced from 10)
    pool_timeout=30,            # Wait time for connection
    pool_recycle=180,           # Recycle connections every 3 min (was 5)
    pool_pre_ping=True,         # Check connection before use
    connect_args={
        "timeout": 60,          # Connection timeout
        "command_timeout": 60,  # Query timeout
        # CRITICAL: Disable prepared statement caching for Supabase pooler compatibility
        # Supabase uses PgBouncer/Supavisor which doesn't support prepared statements
        # in transaction mode. This prevents "column does not exist" errors after migrations.
        "prepared_statement_cache_size": 0,
        "statement_cache_size": 0,
    }
)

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
