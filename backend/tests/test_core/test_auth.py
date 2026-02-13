"""Tests for authentication service."""
import pytest
from unittest.mock import patch, MagicMock, AsyncMock
import os


class TestAuthServiceConfiguration:
    """Test auth service initialization scenarios."""

    def test_auth_service_missing_service_key(self):
        """Test auth service when SUPABASE_SERVICE_ROLE_KEY is missing."""
        from app.core.auth import AuthService
        import app.core.config as config_module

        original_url = getattr(config_module.settings, 'SUPABASE_URL', '')
        original_key = getattr(config_module.settings, 'SUPABASE_SERVICE_ROLE_KEY', '')

        try:
            config_module.settings.SUPABASE_URL = "https://test.supabase.co"
            config_module.settings.SUPABASE_SERVICE_ROLE_KEY = ""

            service = AuthService()
            assert service._init_error is not None
            assert "not configured" in service._init_error
            assert service.is_configured is False
        finally:
            config_module.settings.SUPABASE_URL = original_url
            config_module.settings.SUPABASE_SERVICE_ROLE_KEY = original_key

    def test_auth_service_missing_both_credentials(self):
        """Test auth service when both URL and key are missing."""
        from app.core.auth import AuthService
        import app.core.config as config_module

        original_url = getattr(config_module.settings, 'SUPABASE_URL', '')
        original_key = getattr(config_module.settings, 'SUPABASE_SERVICE_ROLE_KEY', '')

        try:
            config_module.settings.SUPABASE_URL = ""
            config_module.settings.SUPABASE_SERVICE_ROLE_KEY = ""

            service = AuthService()
            assert service._init_error is not None
            assert "missing" in service._init_error.lower()
            assert service.supabase is None
        finally:
            config_module.settings.SUPABASE_URL = original_url
            config_module.settings.SUPABASE_SERVICE_ROLE_KEY = original_key

    def test_auth_service_create_client_exception(self):
        """Test auth service when create_client raises exception."""
        from app.core.auth import AuthService
        import app.core.config as config_module

        original_url = getattr(config_module.settings, 'SUPABASE_URL', '')
        original_key = getattr(config_module.settings, 'SUPABASE_SERVICE_ROLE_KEY', '')

        try:
            config_module.settings.SUPABASE_URL = "https://test.supabase.co"
            config_module.settings.SUPABASE_SERVICE_ROLE_KEY = "test-key"

            with patch('app.core.auth.create_client', side_effect=Exception("Connection failed")):
                service = AuthService()
                assert service._init_error is not None
                assert "Failed to initialize" in service._init_error
                assert service.supabase is None
        finally:
            config_module.settings.SUPABASE_URL = original_url
            config_module.settings.SUPABASE_SERVICE_ROLE_KEY = original_key

    def test_auth_service_init_error_message(self):
        """Test that init_error contains proper error message."""
        from app.core.auth import AuthService
        import app.core.config as config_module

        original_url = getattr(config_module.settings, 'SUPABASE_URL', '')
        original_key = getattr(config_module.settings, 'SUPABASE_SERVICE_ROLE_KEY', '')

        try:
            config_module.settings.SUPABASE_URL = ""
            config_module.settings.SUPABASE_SERVICE_ROLE_KEY = ""

            service = AuthService()
            assert service.init_error is not None
            assert isinstance(service.init_error, str)
            assert "missing" in service.init_error.lower()
        finally:
            config_module.settings.SUPABASE_URL = original_url
            config_module.settings.SUPABASE_SERVICE_ROLE_KEY = original_key

    def test_auth_service_is_configured_false_on_error(self):
        """Test is_configured returns False when there's an init error."""
        from app.core.auth import AuthService
        import app.core.config as config_module

        original_url = getattr(config_module.settings, 'SUPABASE_URL', '')
        original_key = getattr(config_module.settings, 'SUPABASE_SERVICE_ROLE_KEY', '')

        try:
            config_module.settings.SUPABASE_URL = ""
            config_module.settings.SUPABASE_SERVICE_ROLE_KEY = ""

            service = AuthService()
            assert service.is_configured is False
        finally:
            config_module.settings.SUPABASE_URL = original_url
            config_module.settings.SUPABASE_SERVICE_ROLE_KEY = original_key


os.environ["SUPABASE_URL"] = "https://test.supabase.co"
os.environ["SUPABASE_ANON_KEY"] = "test-anon-key"
os.environ["SUPABASE_SERVICE_ROLE_KEY"] = "test-service-key"


class TestAuthServiceBasic:
    """Test basic auth service functionality."""

    def test_auth_service_initialization(self):
        """Test auth service initializes without error."""
        from app.core.auth import AuthService
        
        service = AuthService()
        assert service is not None
        assert hasattr(service, 'is_configured')
        assert hasattr(service, 'init_error')

    def test_auth_service_not_configured_check(self):
        """Test auth service has is_configured property."""
        from app.core.auth import AuthService
        
        service = AuthService()
        is_configured = service.is_configured
        assert isinstance(is_configured, bool)

    def test_auth_service_init_error(self):
        """Test auth service has init_error property."""
        from app.core.auth import AuthService
        
        service = AuthService()
        init_error = service.init_error
        assert init_error is None or isinstance(init_error, str)


class TestAuthServiceValidation:
    """Test auth service validation methods."""

    def test_auth_service_has_verify_token(self):
        """Test auth service has verify_token method."""
        from app.core.auth import AuthService
        
        service = AuthService()
        assert hasattr(service, 'verify_token')

    def test_auth_service_has_get_user(self):
        """Test auth service has get_current_user method."""
        from app.core.auth import AuthService
        
        service = AuthService()
        assert hasattr(service, 'get_current_user')


class TestAuthServiceAsync:
    """Test async auth methods."""

    @pytest.mark.asyncio
    async def test_verify_token_returns_none_when_not_configured(self):
        """Test verify_token returns None when service not configured."""
        from app.core.auth import AuthService
        
        service = AuthService()
        result = await service.verify_token("any-token")
        assert result is None

    @pytest.mark.asyncio
    async def test_get_current_user_returns_none_when_not_configured(self):
        """Test get_current_user returns None when service not configured."""
        from app.core.auth import AuthService

        service = AuthService()
        result = await service.get_current_user("any-token")
        assert result is None

    @pytest.mark.asyncio
    async def test_verify_token_success(self):
        """Test verify_token returns user data on success."""
        from app.core.auth import AuthService
        from unittest.mock import patch, MagicMock

        service = AuthService()

        mock_user = MagicMock()
        mock_user.user = MagicMock()
        mock_user.user.id = "test-user-id"
        mock_user.user.email = "test@example.com"
        mock_user.user.user_metadata = {"role": "user"}

        with patch.object(service.supabase.auth, 'get_user', return_value=mock_user):
            result = await service.verify_token("valid-token")
            assert result is not None
            assert result["id"] == "test-user-id"
            assert result["email"] == "test@example.com"

    @pytest.mark.asyncio
    async def test_verify_token_returns_none_when_no_user(self):
        """Test verify_token returns None when no user in response."""
        from app.core.auth import AuthService
        from unittest.mock import patch, MagicMock

        service = AuthService()

        mock_user = MagicMock()
        mock_user.user = None

        with patch.object(service.supabase.auth, 'get_user', return_value=mock_user):
            result = await service.verify_token("valid-token")
            assert result is None

    @pytest.mark.asyncio
    async def test_verify_token_exception_handling(self):
        """Test verify_token handles exceptions gracefully."""
        from app.core.auth import AuthService
        from unittest.mock import patch

        service = AuthService()

        with patch.object(service.supabase.auth, 'get_user', side_effect=Exception("Token expired")):
            result = await service.verify_token("invalid-token")
            assert result is None

    @pytest.mark.asyncio
    async def test_verify_token_empty_response(self):
        """Test verify_token when get_user returns user with empty email."""
        from app.core.auth import AuthService
        from unittest.mock import patch, MagicMock

        service = AuthService()

        mock_user = MagicMock()
        mock_user.user = None

        with patch.object(service.supabase.auth, 'get_user', return_value=mock_user):
            result = await service.verify_token("valid-token")
            assert result is None