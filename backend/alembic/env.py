import asyncio
import os
from logging.config import fileConfig
from urllib.parse import urlsplit, parse_qsl, urlencode, urlunsplit

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context as alembic_context

# Load runtime settings early so Secrets Manager preload can populate DATABASE_URL
# before Alembic constructs its engine.
from app.core.config import settings

# Import your models here
from app.core.database import Base
import app.models  # noqa: F401

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = alembic_context.config

# Prefer runtime DATABASE_URL (env or Secrets Manager preload) over the placeholder
# value in alembic.ini. This fixes migrations in ECS where secrets are injected at
# runtime instead of being hardcoded in the config file.
database_url = (getattr(settings, "DATABASE_URL", "") or "").strip() or (os.getenv("DATABASE_URL", "") or "").strip()
if (
    (database_url.startswith('"') and database_url.endswith('"'))
    or (database_url.startswith("'") and database_url.endswith("'"))
):
    database_url = database_url[1:-1]

if database_url.startswith("postgres://"):
    database_url = database_url.replace("postgres://", "postgresql+asyncpg://", 1)
elif database_url.startswith("postgresql://"):
    database_url = database_url.replace("postgresql://", "postgresql+asyncpg://", 1)

if database_url:
    parsed_url = urlsplit(database_url)
    query_params = parse_qsl(parsed_url.query, keep_blank_values=True)
    filtered_query_params = [(k, v) for k, v in query_params if k != "sslmode"]
    database_url = urlunsplit((
        parsed_url.scheme,
        parsed_url.netloc,
        parsed_url.path,
        urlencode(filtered_query_params),
        parsed_url.fragment,
    ))

    # Alembic uses ConfigParser interpolation, so `%` must be escaped as `%%`.
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# add your model's MetaData object here
# for 'autogenerate' support
target_metadata = Base.metadata

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    alembic_context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with alembic_context.begin_transaction():
        alembic_context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    alembic_context.configure(connection=connection, target_metadata=target_metadata)

    with alembic_context.begin_transaction():
        alembic_context.run_migrations()


async def run_async_migrations() -> None:
    """In this scenario we need to create an Engine
    and associate a connection with the context.

    """

    # Supabase pooler uses pgbouncer; prepared statements can break in transaction pooling mode.
    # Disable statement cache for Alembic connections to avoid DuplicatePreparedStatementError.
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args={"statement_cache_size": 0},
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""

    asyncio.run(run_async_migrations())


if alembic_context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
