from __future__ import annotations

import pytest

from app.services import autumn_customer_provisioning as provisioning
from app.services.autumn import AutumnError


@pytest.mark.asyncio
async def test_ensure_customer_default_plan_attaches_free_when_core_plan_missing(monkeypatch) -> None:
    customers = [
        {
            "id": "bp_123",
            "name": "Acme",
            "email": "owner@example.com",
            "products": [],
        },
        {
            "id": "bp_123",
            "name": "Acme",
            "email": "owner@example.com",
            "products": [{"id": "free", "status": "active"}],
        },
    ]
    attached: list[dict[str, str]] = []

    async def fake_get_customer(*, customer_id: str) -> dict[str, object]:
        assert customer_id == "bp_123"
        return customers.pop(0)

    async def fake_attach(payload: dict[str, str]) -> dict[str, object]:
        attached.append(payload)
        return {"ok": True}

    monkeypatch.setattr(provisioning.autumn_service, "get_customer", fake_get_customer)
    monkeypatch.setattr(provisioning.autumn_service, "attach", fake_attach)

    result = await provisioning.ensure_customer_default_plan(
        customer_id="bp_123",
        customer_name="Acme",
        customer_email="owner@example.com",
    )

    assert attached == [{"customer_id": "bp_123", "product_id": "free"}]
    assert provisioning.customer_has_active_core_plan(result) is True


@pytest.mark.asyncio
async def test_ensure_customer_default_plan_creates_customer_before_attaching(monkeypatch) -> None:
    created: list[dict[str, str]] = []
    attached: list[dict[str, str]] = []
    call_count = 0

    async def fake_get_customer(*, customer_id: str) -> dict[str, object]:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise AutumnError("missing", status_code=404)
        return {
            "id": "bp_456",
            "name": "Builder Co",
            "email": "builder@example.com",
            "products": [{"id": "free", "status": "active"}],
        }

    async def fake_create_customer(**kwargs) -> dict[str, object]:
        created.append(kwargs)
        return {
            "id": kwargs["customer_id"],
            "name": kwargs.get("name"),
            "email": kwargs.get("email"),
            "products": [],
        }

    async def fake_attach(payload: dict[str, str]) -> dict[str, object]:
        attached.append(payload)
        return {"ok": True}

    monkeypatch.setattr(provisioning.autumn_service, "get_customer", fake_get_customer)
    monkeypatch.setattr(provisioning.autumn_service, "create_customer", fake_create_customer)
    monkeypatch.setattr(provisioning.autumn_service, "attach", fake_attach)

    result = await provisioning.ensure_customer_default_plan(
        customer_id="bp_456",
        customer_name="Builder Co",
        customer_email="builder@example.com",
    )

    assert created == [
        {
            "customer_id": "bp_456",
            "name": "Builder Co",
            "email": "builder@example.com",
        }
    ]
    assert attached == [{"customer_id": "bp_456", "product_id": "free"}]
    assert provisioning.customer_has_active_core_plan(result) is True


@pytest.mark.asyncio
async def test_ensure_customer_default_plan_skips_attach_when_paid_plan_active(monkeypatch) -> None:
    attached = False

    async def fake_get_customer(*, customer_id: str) -> dict[str, object]:
        assert customer_id == "bp_789"
        return {
            "id": "bp_789",
            "name": "Scaled Co",
            "email": "owner@example.com",
            "products": [{"id": "pro", "status": "active"}],
        }

    async def fake_attach(payload: dict[str, str]) -> dict[str, object]:
        nonlocal attached
        attached = True
        return {"ok": True}

    monkeypatch.setattr(provisioning.autumn_service, "get_customer", fake_get_customer)
    monkeypatch.setattr(provisioning.autumn_service, "attach", fake_attach)

    result = await provisioning.ensure_customer_default_plan(
        customer_id="bp_789",
        customer_name="Scaled Co",
        customer_email="owner@example.com",
    )

    assert attached is False
    assert provisioning.customer_has_active_core_plan(result) is True
