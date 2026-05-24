import asyncio
import os
from logging.config import fileConfig
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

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

# asyncpg does not accept a `sslmode=` query parameter; it must be passed via
# `connect_args={"ssl": ...}`. The runtime app handles this in
# app/core/database.py; mirror the same translation here so `alembic upgrade`
# works against Supabase pooler URLs that ship with `?sslmode=require`.
_alembic_database_ssl_mode: str | None = None
if database_url and not database_url.startswith("sqlite"):
    _parsed = urlsplit(database_url)
    _kept = []
    for _k, _v in parse_qsl(_parsed.query, keep_blank_values=True):
        if _k == "sslmode" and _v:
            _alembic_database_ssl_mode = _v
            continue
        _kept.append((_k, _v))
    database_url = urlunsplit(
        (_parsed.scheme, _parsed.netloc, _parsed.path, urlencode(_kept), _parsed.fragment)
    )

if database_url:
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
    _connect_args: dict[str, object] = {"statement_cache_size": 0}
    if _alembic_database_ssl_mode in {"require", "verify-ca", "verify-full"}:
        _connect_args["ssl"] = "require"
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=_connect_args,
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
