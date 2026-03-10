from datetime import datetime, UTC
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api import deps
from app.api.v1 import ops
from app.core.database import get_db


class _CountResult:
    def __init__(self, value: int):
        self._value = value

    def scalar_one(self):
        return self._value


class _Scalars:
    def __init__(self, items):
        self._items = items

    def all(self):
        return list(self._items)


class _PageResult:
    def __init__(self, items):
        self._items = items

    def scalars(self):
        return _Scalars(self._items)


def _build_app(fake_db: AsyncMock) -> FastAPI:
    app = FastAPI()
    app.include_router(ops.router, prefix="/api/v1/ops")

    async def _fake_db():
        yield fake_db

    async def _fake_user():
        return {
            "id": str(uuid4()),
            "email": "user@example.com",
            "is_superadmin": False,
        }

    app.dependency_overrides[get_db] = _fake_db
    app.dependency_overrides[deps.get_current_user] = _fake_user
    return app


def test_ops_bootstrap_falls_back_when_cached_profile_scope_is_stale():
    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(side_effect=[_CountResult(0), _PageResult([])])
    profile_id = str(uuid4())
    stale_profile_id = str(uuid4())
    profile = {
        "id": profile_id,
        "name": "Acme Corporation",
        "industry": "Software",
        "metadata": {},
        "vendor_patterns": {},
        "approval_workflows": {},
        "entity_mappings": {},
        "context_patterns": {},
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
        "version": 1.0,
        "task_count": 0,
        "approved_count": 0,
        "rejected_count": 0,
        "integration": None,
    }

    app = _build_app(fake_db)

    with (
        patch.object(
            ops,
            "resolve_authorized_business_scope",
            new=AsyncMock(side_effect=HTTPException(status_code=403, detail="Not a member of this business profile")),
        ),
        patch.object(ops, "list_business_profiles", new=AsyncMock(return_value=[profile])),
        patch.object(ops, "get_business_ai_access", new=AsyncMock(return_value=None)),
        TestClient(app) as client,
    ):
        response = client.get(f"/api/v1/ops/bootstrap?ops_domain=finance&business_profile_id={stale_profile_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["active_profile_id"] == profile_id
    assert len(body["profiles"]) == 1
    assert body["profiles"][0]["id"] == profile_id
    assert body["task_page"]["total"] == 0
    assert body["task_page"]["items"] == []
