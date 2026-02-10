"""Tests for configuration management."""
import pytest
import os
from unittest.mock import patch, MagicMock


class TestConfig:
    """Test configuration loading and validation."""

    def test_config_loads_from_env(self):
        """Test configuration loads environment variables."""
        from app.core.config import Settings
        
        with patch.dict(os.environ, {
            "DATABASE_URL": "postgresql+asyncpg://user:pass@localhost/testdb",
            "SUPABASE_URL": "https://test.supabase.co",
            "SUPABASE_ANON_KEY": "test-anon-key",
            "SECRET_KEY": "test-secret-key",
            "API_V1_STR": "/api/v1",
            "PROJECT_NAME": "Test Project"
        }):
            settings = Settings()
            assert settings.DATABASE_URL == "postgresql+asyncpg://user:pass@localhost/testdb"
            assert settings.SUPABASE_URL == "https://test.supabase.co"
            assert settings.PROJECT_NAME == "Test Project"

    def test_config_defaults(self):
        """Test configuration has correct defaults."""
        from app.core.config import Settings
        
        settings = Settings()
        assert settings.API_V1_STR == "/api/v1"
        assert settings.ENVIRONMENT == "development"

    def test_config_choreo_settings(self):
        """Test Choreo-related configuration."""
        from app.core.config import Settings
        
        settings = Settings()
        assert hasattr(settings, "CHOREO_ENABLED")
        assert hasattr(settings, "CHOREO_SERVER_URL")

    def test_config_growth_settings(self):
        """Test Growth engine configuration."""
        from app.core.config import Settings
        
        settings = Settings()
        assert hasattr(settings, "GROWTH_WORKER_ENABLED")
        assert hasattr(settings, "EXPERIMENT_SCHEDULER_ENABLED")

    def test_config_bookkeeper_settings(self):
        """Test Bookkeeper configuration."""
        from app.core.config import Settings
        
        settings = Settings()
        assert hasattr(settings, "BOOKKEEPER_ENABLED")
        assert hasattr(settings, "ALERT_CONSECUTIVE_FAILURES_THRESHOLD")

    def test_config_database_settings(self):
        """Test database configuration."""
        from app.core.config import Settings
        
        settings = Settings()
        assert hasattr(settings, "DATABASE_URL")
        assert hasattr(settings, "DB_POOL_SIZE")
        assert hasattr(settings, "DB_MAX_OVERFLOW")

    def test_config_validation(self):
        """Test configuration validation."""
        from app.core.config import Settings
        
        settings = Settings()
        assert settings.model_validate(settings.model_dump()) is not None

    def test_config_supabase_settings(self):
        """Test Supabase configuration."""
        from app.core.config import Settings
        
        settings = Settings()
        assert settings.SUPABASE_URL is not None
        assert settings.SUPABASE_ANON_KEY is not None
        assert hasattr(settings, "SUPABASE_SERVICE_ROLE_KEY")


class TestConfigEnvironment:
    """Test configuration with different environments."""

    def test_development_environment(self):
        """Test development environment settings."""
        from app.core.config import Settings
        
        with patch.dict(os.environ, {"ENVIRONMENT": "development"}):
            settings = Settings()
            assert settings.ENVIRONMENT == "development"

    def test_production_environment(self):
        """Test production environment settings."""
        from app.core.config import Settings
        
        with patch.dict(os.environ, {"ENVIRONMENT": "production"}):
            settings = Settings()
            assert settings.ENVIRONMENT == "production"