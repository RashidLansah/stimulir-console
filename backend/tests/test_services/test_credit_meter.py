from __future__ import annotations

import pytest

from app.services import credit_meter
from app.services.autumn import AutumnError


def test_prepare_cloud_query_charge_uses_business_profile_and_tier() -> None:
    charge = credit_meter.prepare_cloud_query_charge(
        context={"business_profile_id": "bp_123", "billing_query_tier": "basic"},
        current_user={
            "id": "user_123",
            "email": "owner@example.com",
            "metadata": {"full_name": "Acme Owner"},
        },
        model=None,
    )

    assert charge.customer_id == "bp_123"
    assert charge.query_tier == credit_meter.QUERY_TIER_BASIC
    assert charge.credits == credit_meter.CLOUD_BASIC_QUERY_CREDITS
    assert charge.customer_data["name"] == "Acme Owner"
    assert charge.customer_data["email"] == "owner@example.com"


@pytest.mark.asyncio
async def test_guard_cloud_query_credits_skips_when_customer_missing(monkeypatch) -> None:
    called = False

    async def fake_check(**kwargs):  # noqa: ANN003
        nonlocal called
        called = True
        return True, None

    monkeypatch.setattr(credit_meter, "check_credits_access", fake_check)

    result = await credit_meter.guard_cloud_query_credits(
        charge=credit_meter.CloudQueryCharge(
            customer_id=None,
            customer_data={},
            query_tier=credit_meter.QUERY_TIER_ADVANCED,
            credits=credit_meter.CLOUD_ADVANCED_QUERY_CREDITS,
        ),
        on_check_error=lambda exc: f"check:{exc.message}",
        on_limit_reached=lambda reason: f"limit:{reason}",
    )

    assert result is None
    assert called is False


@pytest.mark.asyncio
async def test_guard_cloud_query_credits_maps_provider_error(monkeypatch) -> None:
    async def fake_check(**kwargs):  # noqa: ANN003
        raise AutumnError("Billing is down", status_code=503)

    monkeypatch.setattr(credit_meter, "check_credits_access", fake_check)

    result = await credit_meter.guard_cloud_query_credits(
        charge=credit_meter.CloudQueryCharge(
            customer_id="bp_123",
            customer_data={"name": "Acme"},
            query_tier=credit_meter.QUERY_TIER_ADVANCED,
            credits=credit_meter.CLOUD_ADVANCED_QUERY_CREDITS,
        ),
        on_check_error=lambda exc: f"check:{exc.message}",
        on_limit_reached=lambda reason: f"limit:{reason}",
    )

    assert result == "check:Billing is down"


@pytest.mark.asyncio
async def test_guard_cloud_query_credits_maps_limit_reached(monkeypatch) -> None:
    async def fake_check(**kwargs):  # noqa: ANN003
        return False, "Not enough credits"

    monkeypatch.setattr(credit_meter, "check_credits_access", fake_check)

    result = await credit_meter.guard_cloud_query_credits(
        charge=credit_meter.CloudQueryCharge(
            customer_id="bp_123",
            customer_data={"name": "Acme"},
            query_tier=credit_meter.QUERY_TIER_ADVANCED,
            credits=credit_meter.CLOUD_ADVANCED_QUERY_CREDITS,
        ),
        on_check_error=lambda exc: f"check:{exc.message}",
        on_limit_reached=lambda reason: f"limit:{reason}",
    )

    assert result == "limit:Not enough credits"


@pytest.mark.asyncio
async def test_track_cloud_query_credits_tracks_when_customer_present(monkeypatch) -> None:
    captured: dict[str, object] = {}

    async def fake_track(**kwargs):  # noqa: ANN003
        captured.update(kwargs)

    monkeypatch.setattr(credit_meter, "track_credits_usage", fake_track)

    charge = credit_meter.CloudQueryCharge(
        customer_id="bp_123",
        customer_data={"name": "Acme"},
        query_tier=credit_meter.QUERY_TIER_ADVANCED,
        credits=credit_meter.CLOUD_ADVANCED_QUERY_CREDITS,
    )
    await credit_meter.track_cloud_query_credits(charge=charge, route_label="growth_chat")

    assert captured["customer_id"] == "bp_123"
    assert captured["value"] == credit_meter.CLOUD_ADVANCED_QUERY_CREDITS
    assert captured["customer_data"] == {"name": "Acme"}


@pytest.mark.asyncio
async def test_track_cloud_query_credits_swallows_provider_errors(monkeypatch) -> None:
    async def fake_track(**kwargs):  # noqa: ANN003
        raise AutumnError("upstream failed", status_code=502)

    monkeypatch.setattr(credit_meter, "track_credits_usage", fake_track)

    charge = credit_meter.CloudQueryCharge(
        customer_id="bp_123",
        customer_data={},
        query_tier=credit_meter.QUERY_TIER_ADVANCED,
        credits=credit_meter.CLOUD_ADVANCED_QUERY_CREDITS,
    )

    await credit_meter.track_cloud_query_credits(charge=charge, route_label="engineering_chat")
