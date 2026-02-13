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
from app.api.v1 import notifications
from app.core.database import get_db
from app.models.notification import Notification


class _ScalarResult:
    def __init__(self, one=None):
        self._one = one

    def scalar_one_or_none(self):
        return self._one


def _build_app(fake_db: AsyncMock, user_id: UUID) -> FastAPI:
    app = FastAPI()
    app.include_router(notifications.router, prefix="/api/v1/notifications")

    async def _fake_db():
        yield fake_db

    async def _fake_user():
        return {"id": str(user_id), "email": "user@example.com"}

    app.dependency_overrides[get_db] = _fake_db
    app.dependency_overrides[deps.get_current_user] = _fake_user
    return app


def test_open_notification_marks_read_and_returns_deep_link():
    user_id = uuid4()
    notif_id = uuid4()
    task_id = uuid4()
    business_profile_id = uuid4()

    notification = Notification(
        id=notif_id,
        user_id=user_id,
        business_profile_id=business_profile_id,
        type="task_needs_review",
        title="Needs review",
        message="Please review",
        priority="normal",
        task_id=task_id,
        context_request_id=None,
        data={
            "deep_link_path": f"/ops/growth/context/{task_id}",
            "continuation_context": {"task_id": str(task_id), "deep_link_path": f"/ops/growth/context/{task_id}"},
        },
        is_read=False,
        read_at=None,
        created_at=datetime.utcnow(),
    )

    fake_db = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.execute = AsyncMock(side_effect=[_ScalarResult(one=notification)])

    app = _build_app(fake_db, user_id)
    with TestClient(app) as client:
        resp = client.post(f"/api/v1/notifications/{notif_id}/open")

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["status"] == "opened"
    assert payload["notification_id"] == str(notif_id)
    assert payload["deep_link_path"] == f"/ops/growth/context/{task_id}"
    assert notification.is_read is True
    assert fake_db.commit.await_count == 1

