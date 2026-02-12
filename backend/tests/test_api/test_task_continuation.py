from datetime import datetime
import sys
import types
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

if "supabase" not in sys.modules:
    supabase_stub = types.ModuleType("supabase")
    supabase_stub.create_client = lambda *args, **kwargs: None
    supabase_stub.Client = object
    sys.modules["supabase"] = supabase_stub

from app.api import deps
from app.api.v1 import tasks
from app.core.database import get_db
from app.models.task import Task


class _Scalars:
    def __init__(self, items):
        self._items = items

    def first(self):
        return self._items[0] if self._items else None


class _Result:
    def __init__(self, items):
        self._items = items

    def scalars(self):
        return _Scalars(self._items)


def _build_app(fake_db: AsyncMock, user_id: UUID) -> FastAPI:
    app = FastAPI()
    app.include_router(tasks.router, prefix="/api/v1/tasks")

    async def _fake_db():
        yield fake_db

    async def _fake_user():
        return {"id": str(user_id), "email": "user@example.com", "is_superadmin": True}

    app.dependency_overrides[get_db] = _fake_db
    app.dependency_overrides[deps.get_current_user] = _fake_user
    return app


def test_get_task_continuation_enforces_membership_and_returns_context():
    user_id = uuid4()
    task_id = uuid4()
    profile_id = uuid4()
    task = Task(
        id=task_id,
        task_type="growth_research",
        summary="Test",
        status="pending",
        business_profile_id=profile_id,
        confidence_score=50.0,
        extracted_data={},
    )
    task.created_at = datetime.utcnow()

    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(side_effect=[_Result([task])])

    app = _build_app(fake_db, user_id)
    with patch("app.api.v1.tasks.rbac.get_user_role_in_profile", new=AsyncMock(return_value="member")):
        with TestClient(app) as client:
            resp = client.get(f"/api/v1/tasks/{task_id}/continuation")

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["task_id"] == str(task_id)
    assert payload["ops_domain"] == "growth"
    assert payload["deep_link_path"] == f"/ops/growth/context/{task_id}"

