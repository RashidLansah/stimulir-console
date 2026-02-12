"""Pytest configuration and shared fixtures."""
import os
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4
from datetime import datetime
from typing import Generator

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["SUPABASE_URL"] = "https://test.supabase.co"
os.environ["SUPABASE_ANON_KEY"] = "test-key"
os.environ["SUPABASE_SERVICE_ROLE_KEY"] = "test-service-key"
os.environ["SECRET_KEY"] = "test-secret-key-for-testing"
os.environ["CONTEXT_ENCRYPTION_KEY"] = "dGVzdC1lbmNyeXB0aW9uLWtleS0zMi1ieXRlcw=="
os.environ["INTEGRATION_ENCRYPTION_KEY"] = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="

# Some tests import Settings before conftest runs, leaving `app.core.config.settings`
# with empty strings from `.env`. Force-sync critical fields from env so auth tests
# have a configured default unless they explicitly override settings.
try:
    import app.core.config as _config_module  # type: ignore

    _config_module.settings.SUPABASE_URL = os.environ["SUPABASE_URL"]
    _config_module.settings.SUPABASE_SERVICE_ROLE_KEY = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
except Exception:
    pass


@pytest.fixture(scope="session")
def event_loop():
    """Create event loop for async tests."""
    import asyncio
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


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


@pytest.fixture
def sample_business_profile_id():
    """Sample business profile ID for testing."""
    return uuid4()


@pytest.fixture
def sample_task_id():
    """Sample task ID for testing."""
    return uuid4()


@pytest.fixture
def sample_user_id():
    """Sample user ID for testing."""
    return uuid4()


@pytest.fixture
def mock_nango_response():
    """Mock Nango API response."""
    return {
        "success": True,
        "BankTransactions": [
            {
                "BankTransactionID": "txn-123",
                "Type": "SPEND",
                "Contact": {"Name": "Test Vendor", "ContactID": "contact-123"},
                "LineAmount": 100.50,
                "CurrencyCode": "GBP",
                "Date": "2024-01-15",
                "Reference": "INV-001",
                "BankAccount": {"Name": "Business Account"}
            }
        ]
    }


@pytest.fixture
def mock_supabase_storage_response():
    """Mock Supabase storage response."""
    return {
        "success": True,
        "public_url": "https://example.supabase.co/storage/v1/object/public/recordings/test.mp4"
    }
