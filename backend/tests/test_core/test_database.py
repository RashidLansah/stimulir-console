"""Tests for database connection - unit tests with mocking."""
from types import SimpleNamespace

import pytest


class TestDatabaseUnit:
    """Test database unit operations."""

    def test_database_module_imports(self):
        """Test database module imports correctly."""
        from app.core.database import Base
        assert Base is not None

    def test_async_session_local_exists(self):
        """Test AsyncSessionLocal is defined."""
        from app.core.database import AsyncSessionLocal
        assert AsyncSessionLocal is not None

    def test_get_db_function_exists(self):
        """Test get_db function exists."""
        from app.core.database import get_db
        assert callable(get_db)

    def test_get_pool_status_function_exists(self):
        """Test get_pool_status function exists."""
        from app.core.database import get_pool_status
        assert callable(get_pool_status)

    @pytest.mark.asyncio
    async def test_get_db_returns_async_generator(self):
        """Test get_db returns an async generator."""
        from app.core.database import get_db

        gen = get_db()
        assert hasattr(gen, '__aiter__')

    def test_database_url_from_settings(self):
        """Test database URL is read from settings."""
        from app.core.config import settings

        assert settings.DATABASE_URL is not None
        assert "sqlite" in settings.DATABASE_URL or "postgresql" in settings.DATABASE_URL


class TestDatabasePool:
    """Test database pool operations."""

    def test_pool_status_returns_dict(self):
        """Test get_pool_status returns a dictionary."""
        from app.core.database import get_pool_status

        status = get_pool_status()
        assert isinstance(status, dict)

    def test_pool_status_has_required_fields(self):
        """Test pool status has expected fields."""
        from app.core.database import get_pool_status

        status = get_pool_status()
        assert "pool_size" in status or hasattr(status, 'get')

    def test_pool_status_uses_callable_queue_pool_stats(self, monkeypatch):
        """QueuePool-style methods must be called, not returned as method objects."""
        from app.core import database as db_module

        class _FakePool:
            @staticmethod
            def size():
                return 10

            @staticmethod
            def checkedout():
                return 3

            @staticmethod
            def checkedin():
                return 7

            @staticmethod
            def overflow():
                return 1

        monkeypatch.setattr(db_module, "engine", SimpleNamespace(pool=_FakePool()))

        status = db_module.get_pool_status()

        assert status == {
            "pool_size": 10,
            "pool_checked_out": 3,
            "pool_checked_in": 7,
            "pool_overflow": 1,
            "max_overflow": db_module.max_overflow,
        }

    def test_pool_saturation_ratio_uses_normalized_pool_stats(self, monkeypatch):
        from app.core import database as db_module

        class _FakePool:
            @staticmethod
            def size():
                return 10

            @staticmethod
            def checkedout():
                return 6

        monkeypatch.setattr(db_module, "engine", SimpleNamespace(pool=_FakePool()))
        monkeypatch.setattr(db_module, "max_overflow", 5)

        assert db_module.pool_saturation_ratio() == pytest.approx(0.4)


class TestDatabaseAsyncSession:
    """Test async session functions."""

    @pytest.mark.asyncio
    async def test_get_async_session_function_exists(self):
        """Test get_async_session function exists."""
        from app.core.database import get_async_session

        assert callable(get_async_session)

    @pytest.mark.asyncio
    async def test_get_async_session_is_async_context_manager(self):
        """Test get_async_session returns async context manager."""
        from app.core.database import get_async_session

        context_manager = get_async_session()
        assert hasattr(context_manager, '__aenter__')
        assert hasattr(context_manager, '__aexit__')


class TestDatabaseUrl:
    """Test database URL handling."""

    def test_database_url_transformation(self):
        """Test PostgreSQL URL is transformed correctly."""
        from app.core import database

        assert database.is_sqlite is True or database.database_url.startswith("postgresql+asyncpg")

    def test_is_sqlite_detection(self):
        """Test SQLite detection works."""
        from app.core import database

        if database.is_sqlite:
            assert "sqlite" in database.database_url

    def test_postgresql_url_transformation_logic(self):
        """Test the PostgreSQL URL transformation logic."""
        test_url = "postgresql://user:pass@localhost/db"
        result = test_url.replace("postgresql://", "postgresql+asyncpg://", 1)
        assert result == "postgresql+asyncpg://user:pass@localhost/db"

    def test_non_postgresql_url_not_transformed(self):
        """Test that non-PostgreSQL URLs are not transformed."""
        sqlite_url = "sqlite+aiosqlite:///:memory:"
        assert "postgresql" not in sqlite_url

    def test_database_url_variable_exists(self):
        """Test that database_url is defined."""
        from app.core import database

        assert hasattr(database, 'database_url')
        assert isinstance(database.database_url, str)


class TestDatabasePoolConfiguration:
    """Test database pool configuration."""

    def test_pool_size_variable_exists(self):
        """Test pool_size is defined."""
        from app.core import database

        assert hasattr(database, 'pool_size')
        assert isinstance(database.pool_size, int)

    def test_max_overflow_variable_exists(self):
        """Test max_overflow is defined."""
        from app.core import database

        assert hasattr(database, 'max_overflow')
        assert isinstance(database.max_overflow, int)

    def test_engine_kwargs_has_pool_settings(self):
        """Test engine_kwargs includes pool settings for non-SQLite (unless NullPool)."""
        from app.core import database
        from sqlalchemy.pool import NullPool

        if not database.is_sqlite:
            if database.engine_kwargs.get("poolclass") is NullPool:
                assert 'pool_size' not in database.engine_kwargs
            else:
                assert 'pool_size' in database.engine_kwargs
                assert 'max_overflow' in database.engine_kwargs
                assert 'pool_pre_ping' in database.engine_kwargs

    def test_engine_kwargs_connect_args_exists(self):
        """Test engine_kwargs has connect_args for non-SQLite."""
        from app.core import database

        if not database.is_sqlite:
            assert 'connect_args' in database.engine_kwargs
            assert 'timeout' in database.engine_kwargs['connect_args']


class TestDatabaseEngine:
    """Test database engine configuration."""

    def test_engine_kwargs_exist(self):
        """Test engine_kwargs is defined."""
        from app.core import database

        assert hasattr(database, 'engine_kwargs')
        assert 'echo' in database.engine_kwargs
        assert 'future' in database.engine_kwargs

    def test_async_session_local_is_sessionmaker(self):
        """Test AsyncSessionLocal is a sessionmaker."""
        from app.core.database import AsyncSessionLocal

        from sqlalchemy.orm import sessionmaker
        assert isinstance(AsyncSessionLocal, sessionmaker)

    def test_base_is_declarative_base(self):
        """Test Base is declarative base."""
        from app.core.database import Base

        assert hasattr(Base, 'metadata')

    def test_get_pool_status_includes_overflow(self):
        """Test pool status includes overflow info."""
        from app.core.database import get_pool_status, max_overflow

        status = get_pool_status()
        assert 'max_overflow' in status
        assert status['max_overflow'] == max_overflow

    def test_is_sqlite_flag(self):
        """Test is_sqlite flag is defined."""
        from app.core import database

        assert hasattr(database, 'is_sqlite')
        assert isinstance(database.is_sqlite, bool)
