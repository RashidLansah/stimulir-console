from datetime import datetime
import sys
import types
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4
from fastapi import FastAPI
from fastapi.testclient import TestClient

if "supabase" not in sys.modules:
    supabase_stub = types.ModuleType("supabase")
    supabase_stub.create_client = lambda *args, **kwargs: None
    supabase_stub.Client = object
    sys.modules["supabase"] = supabase_stub

from app.api import deps
from app.api.v1 import notification_endpoints
from app.core.database import get_db
from app.models.notification_delivery import NotificationEndpoint


class _ScalarResult:
    def __init__(self, one=None):
        self._one = one

    def scalar_one_or_none(self):
        return self._one


def _build_app(fake_db: AsyncMock, user_id: UUID) -> FastAPI:
    app = FastAPI()
    app.include_router(notification_endpoints.router, prefix="/api/v1/notification-endpoints")

    async def _fake_db():
        yield fake_db

    async def _fake_user():
        return {"id": str(user_id), "email": "user@example.com"}

    app.dependency_overrides[get_db] = _fake_db
    app.dependency_overrides[deps.get_current_user] = _fake_user
    return app


def test_register_notification_endpoint_creates_new_endpoint():
    user_id = uuid4()
    fake_db = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.commit = AsyncMock()
    fake_db.execute = AsyncMock(side_effect=[_ScalarResult(one=None)])

    async def _refresh(endpoint):
        endpoint.id = uuid4()
        endpoint.created_at = datetime.utcnow()
        endpoint.updated_at = datetime.utcnow()

    fake_db.refresh = AsyncMock(side_effect=_refresh)

    app = _build_app(fake_db, user_id)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/notification-endpoints/",
            json={
                "platform": "ios",
                "channel": "apns",
                "token": "device-token-1",
                "environment": "production",
                "metadata": {"app": "mobile"},
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["platform"] == "ios"
    assert payload["channel"] == "apns"
    assert payload["token"] == "device-token-1"
    fake_db.add.assert_called_once()
    assert fake_db.commit.await_count == 1


def test_revoke_notification_endpoint_marks_endpoint_inactive():
    user_id = uuid4()
    endpoint_id = uuid4()
    endpoint = NotificationEndpoint(
        id=endpoint_id,
        user_id=user_id,
        platform="ios",
        channel="apns",
        token="device-token-2",
        environment="production",
        is_active=True,
    )
    endpoint.created_at = datetime.utcnow()
    endpoint.updated_at = datetime.utcnow()

    fake_db = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.execute = AsyncMock(side_effect=[_ScalarResult(one=endpoint)])

    app = _build_app(fake_db, user_id)
    with TestClient(app) as client:
        response = client.delete(f"/api/v1/notification-endpoints/{endpoint_id}")

    assert response.status_code == 200
    assert response.json()["status"] == "revoked"
    assert endpoint.is_active is False
    assert fake_db.commit.await_count == 1
