"""Pytest configuration and shared fixtures."""
import faulthandler
import os
import signal
import pytest
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

# Enable faulthandler so any test that hangs past pytest-timeout's threshold
# (or any signal-driven kill from the GitHub Actions step timeout) emits a
# Python stack trace for every running thread to stderr. Without this we
# only see "test was killed" with no clue where it was stuck.
faulthandler.enable()
if hasattr(signal, "SIGUSR1"):  # POSIX only; harmless on Windows
    faulthandler.register(signal.SIGUSR1, all_threads=True)

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["SUPABASE_URL"] = "https://test.supabase.co"
os.environ["SUPABASE_ANON_KEY"] = "test-key"
os.environ["SUPABASE_SERVICE_ROLE_KEY"] = "test-service-key"
os.environ["SECRET_KEY"] = "test-secret-key-for-testing"
os.environ["CONTEXT_ENCRYPTION_KEY"] = "YWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWE="


@pytest.fixture(scope="session")
def event_loop():
    """Create event loop for async tests."""
    import asyncio
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(autouse=True)
def _reset_cache_between_tests():
    """Clear the in-process cache fallback between tests.

    The status endpoints (worker/status, growth/worker/activity) cache their
    responses for 10s. Without this fixture, a value cached by one test would
    leak into the next and assertions on freshly mocked queue stats would
    return stale data.
    """
    try:
        from app.core.cache import _LOCAL_CACHE  # noqa: PLC2701
        _LOCAL_CACHE.clear()
    except Exception:
        pass
    yield
    try:
        from app.core.cache import _LOCAL_CACHE  # noqa: PLC2701
        _LOCAL_CACHE.clear()
    except Exception:
        pass


@pytest.fixture
def mock_db_session():
    """Create a mock database session."""
    session = AsyncMock()
    session.add = MagicMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.refresh = AsyncMock()
    session.execute = AsyncMock()
    session.flush = AsyncMock()
    return session


@pytest.fixture
def mock_db_engine():
    """Mock database engine."""
    engine = MagicMock()
    engine.pool = MagicMock()
    engine.pool.size = 5
    engine.pool._checked_out = 2
    engine.pool._checked_in = 3
    engine.pool.overflow = 0
    return engine


@pytest.fixture
def mock_current_user():
    """Mock authenticated regular user."""
    return {
        "id": str(uuid4()),
        "email": "test@example.com",
        "is_superadmin": False
    }


@pytest.fixture
def mock_superadmin_user():
    """Mock authenticated superadmin user."""
    return {
        "id": str(uuid4()),
        "email": "admin@example.com",
        "is_superadmin": True
    }


@pytest.fixture
def auth_headers(mock_current_user):
    """Generate auth headers for API tests."""
    return {"Authorization": "Bearer test-jwt-token"}


@pytest.fixture
def admin_auth_headers(mock_superadmin_user):
    """Generate admin auth headers for API tests."""
    return {"Authorization": "Bearer admin-jwt-token"}


@pytest.fixture(autouse=True)
def reset_crypto_cache():
    """Reset crypto module cache between tests."""
    import sys
    if "app.services.crypto" in sys.modules:
        crypto_module = sys.modules["app.services.crypto"]
        crypto_module._SERVER_KEY = None
    # Also clear the module-level verified-token cache so one test's
    # mocked auth result can't leak into the next test's assertions.
    if "app.core.auth" in sys.modules:
        try:
            sys.modules["app.core.auth"]._TOKEN_CACHE.clear()
        except Exception:
            pass
    yield


@pytest.fixture
def sample_task_data():
    """Sample task data for testing."""
    return {
        "task_type": "invoice",
        "summary": "Test Invoice",
        "status": "pending",
        "confidence_score": 75.0,
        "extracted_data": {"amount": 100.0, "vendor": "Test Vendor"}
    }


@pytest.fixture
def sample_bank_transaction_data():
    """Sample bank transaction data for testing."""
    return {
        "task_type": "bank_transaction",
        "summary": "Categorize payment of £500.00 to Acme Corp",
        "status": "leased",
        "confidence_score": 10.0,
        "extracted_data": {
            "xero_transaction_id": "txn-123",
            "transaction_type": "SPEND",
            "contact_name": "Acme Corp",
            "amount": 500.0,
            "currency": "GBP",
            "needs_context": True
        }
    }


@pytest.fixture
def sample_integration_data():
    """Sample integration data for testing."""
    return {
        "connection_id": "integration-connection-123",
        "provider": "xero",
        "business_profile_id": str(uuid4()),
        "status": "active",
        "metadata": {"tenant_id": "tenant-123"}
    }


@pytest.fixture
def sample_prompt_data():
    """Sample prompt data for testing."""
    return {
        "name": "test_prompt",
        "type": "research",
        "content": "You are a research assistant. {{task_description}}",
        "version": 1
    }


@pytest.fixture
def sample_durable_session_data():
    """Sample durable session data for testing."""
    session_id = uuid4()
    return {
        "session_id": session_id,
        "created_by": "test-user",
        "reason": "Test session"
    }


@pytest.fixture
def mock_auth_service():
    """Mock auth service."""
    auth_service = MagicMock()
    auth_service.is_configured = True
    auth_service.init_error = None
    auth_service.get_current_user = AsyncMock(return_value={
        "id": str(uuid4()),
        "email": "test@example.com",
        "is_superadmin": False
    })
    return auth_service


@pytest.fixture
def mock_choreo_worker():
    """Mock choreo worker functions."""
    return {
        "emit_research_event": AsyncMock(),
        "emit_bookkeeping_event": AsyncMock()
    }


@pytest.fixture
def mock_settings():
    """Mock settings."""
    settings = MagicMock()
    settings.DATABASE_URL = "sqlite+aiosqlite:///:memory:"
    settings.SUPABASE_URL = "https://test.supabase.co"
    settings.SUPABASE_ANON_KEY = "test-anon-key"
    settings.SUPABASE_SERVICE_ROLE_KEY = "test-service-key"
    settings.SECRET_KEY = "test-secret"
    settings.PROJECT_NAME = "Test Project"
    settings.API_V1_STR = "/api/v1"
    settings.ENVIRONMENT = "development"
    settings.DEBUG = False
    settings.CHOREO_ENABLED = False
    settings.CHOREO_SERVER_URL = "http://localhost:8080"
    settings.GROWTH_WORKER_ENABLED = False
    settings.EXPERIMENT_SCHEDULER_ENABLED = False
    settings.BOOKKEEPER_ENABLED = False
    settings.ALERT_CONSECUTIVE_FAILURES_THRESHOLD = 3
    settings.DB_POOL_SIZE = 1
    settings.DB_MAX_OVERFLOW = 2
    settings.DB_POOL_PRE_PING = True
    settings.DB_POOL_RECYCLE_SECONDS = 300
    settings.DB_POOL_TIMEOUT = 3
    return settings
