from __future__ import annotations

import sys
import types
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

if "supabase" not in sys.modules:
    supabase_stub = types.ModuleType("supabase")
    supabase_stub.create_client = lambda *args, **kwargs: None
    supabase_stub.Client = object
    sys.modules["supabase"] = supabase_stub

from app.api import deps
from app.api.v1 import billing


def _build_app(fake_db, current_user):
    app = FastAPI()
    app.include_router(billing.router, prefix="/api/v1/billing")

    async def _fake_db():
        yield fake_db

    async def _fake_current_user():
        return current_user

    app.dependency_overrides[billing.get_db] = _fake_db
    app.dependency_overrides[deps.get_current_user] = _fake_current_user
    return app


def test_get_billing_customer_bootstraps_default_plan(monkeypatch) -> None:
    fake_db = SimpleNamespace()
    current_user = {"id": "user-1", "email": "owner@example.com"}
    app = _build_app(fake_db, current_user)

    ensure_mock = AsyncMock(
        return_value={
            "id": "bp_123",
            "name": "Acme",
            "products": [{"id": "free", "status": "active"}],
        }
    )
    resolve_mock = AsyncMock(return_value=("bp_123", {"name": "Acme", "email": "owner@example.com"}))

    monkeypatch.setattr(billing, "_resolve_customer_context", resolve_mock)
    monkeypatch.setattr(billing, "ensure_customer_default_plan", ensure_mock)

    with TestClient(app) as client:
        response = client.get("/api/v1/billing/customer", params={"business_profile_id": "bp_123"})

    assert response.status_code == 200
    assert response.json()["customer"]["products"] == [{"id": "free", "status": "active"}]
    ensure_mock.assert_awaited_once_with(
        customer_id="bp_123",
        customer_name="Acme",
        customer_email="owner@example.com",
    )


def test_billing_cancel_rehydrates_default_free_plan_after_paid_cancel(monkeypatch) -> None:
    fake_db = SimpleNamespace()
    current_user = {"id": "user-1", "email": "owner@example.com"}
    app = _build_app(fake_db, current_user)

    resolve_mock = AsyncMock(return_value=("bp_123", {"name": "Acme", "email": "owner@example.com"}))
    cancel_mock = AsyncMock(return_value={"ok": True})
    ensure_mock = AsyncMock(return_value={"id": "bp_123"})

    monkeypatch.setattr(billing, "_resolve_customer_context", resolve_mock)
    monkeypatch.setattr(billing.autumn_service, "cancel", cancel_mock)
    monkeypatch.setattr(billing, "ensure_customer_default_plan", ensure_mock)

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/billing/cancel",
            json={
                "product_id": "pro",
                "cancel_immediately": True,
                "business_profile_id": "bp_123",
            },
        )

    assert response.status_code == 200
    ensure_mock.assert_awaited_once_with(
        customer_id="bp_123",
        customer_name="Acme",
        customer_email="owner@example.com",
    )
