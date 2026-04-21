import sys
import types
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

if "supabase" not in sys.modules:
    supabase_stub = types.ModuleType("supabase")
    supabase_stub.create_client = lambda *args, **kwargs: None
    supabase_stub.Client = object
    sys.modules["supabase"] = supabase_stub

from app.api import deps
from app.api.v1 import business_profiles
from app.api.v1 import business_settings
from app.models.task import BusinessProfile


def _build_app(fake_db, current_user):
    app = FastAPI()
    app.include_router(business_profiles.router, prefix="/api/v1/business-profiles")

    async def _fake_db():
        yield fake_db

    async def _fake_current_user():
        return current_user

    app.dependency_overrides[business_profiles.get_db] = _fake_db
    app.dependency_overrides[deps.get_current_user] = _fake_current_user
    return app


def test_adaptive_execution_lineage_requires_billing_access(monkeypatch):
    profile_id = uuid4()
    profile = BusinessProfile(
        id=profile_id,
        name="Acme",
        industry="SaaS",
        metadata_={},
        version=1.0,
    )
    fake_db = SimpleNamespace()
    current_user = {"id": str(uuid4()), "email": "owner@example.com"}

    app = _build_app(fake_db, current_user)

    monkeypatch.setattr(
        business_profiles,
        "_get_member_profile_or_403",
        AsyncMock(return_value=(profile, "owner")),
    )
    monkeypatch.setattr(
        business_settings,
        "ensure_business_ai_feature_accessible",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr(
        business_profiles,
        "check_credits_access",
        AsyncMock(return_value=(False, "Credit limit reached for this billing plan")),
    )
    build_mock = AsyncMock(return_value={"business_profile_id": str(profile_id), "summaries": []})
    monkeypatch.setattr(business_profiles, "build_business_adaptive_execution_lineage", build_mock)

    with TestClient(app) as client:
        response = client.get(f"/api/v1/business-profiles/{profile_id}/adaptive-execution/lineage")

    assert response.status_code == 403
    assert response.json()["detail"] == "Credit limit reached for this billing plan"
    build_mock.assert_not_awaited()
