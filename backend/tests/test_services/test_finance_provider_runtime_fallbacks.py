from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import AsyncMock

import pytest

from app.services.finance_integrations import attio_client, stripe_client


class _FakeScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


@pytest.mark.asyncio
async def test_get_business_attio_client_falls_back_to_shared_finance_secret(monkeypatch):
    connection = SimpleNamespace(
        token_data_encrypted=None,
        secret_name="stimulir-prod/business-integrations/attio/demo",
    )
    db = AsyncMock()
    db.execute.return_value = _FakeScalarResult(connection)

    monkeypatch.setattr(attio_client, "get_connection_token_payload", lambda connection: {})
    monkeypatch.setattr(attio_client.settings, "ATTIO_API_KEY", "attio_shared_key")

    client = await attio_client.get_business_attio_client(db, business_profile_id=uuid4())

    assert client._access_token == "attio_shared_key"


@pytest.mark.asyncio
async def test_get_business_stripe_client_falls_back_to_shared_finance_secret(monkeypatch):
    connection = SimpleNamespace(
        token_data_encrypted=None,
        secret_name="stimulir-prod/business-integrations/stripe/demo",
        external_account_id="acct_123",
    )
    db = AsyncMock()
    db.execute.return_value = _FakeScalarResult(connection)

    monkeypatch.setattr(stripe_client, "get_connection_token_payload", lambda connection: {})
    monkeypatch.setattr(stripe_client.settings, "STRIPE_API_KEY", "sk_shared")
    monkeypatch.setattr(stripe_client.settings, "STRIPE_CONNECT_SECRET_API_KEY", "")

    client = await stripe_client.get_business_stripe_client(db, business_profile_id=uuid4())

    assert client._access_token == "sk_shared"
    assert client._headers["Stripe-Account"] == "acct_123"


@pytest.mark.asyncio
async def test_get_business_stripe_client_prefers_connection_access_token(monkeypatch):
    connection = SimpleNamespace(
        token_data_encrypted="ignored",
        secret_name=None,
        external_account_id="acct_123",
    )
    db = AsyncMock()
    db.execute.return_value = _FakeScalarResult(connection)

    monkeypatch.setattr(
        stripe_client,
        "get_connection_token_payload",
        lambda connection: {"access_token": "acct_access", "stripe_user_id": "acct_123"},
    )
    monkeypatch.setattr(stripe_client.settings, "STRIPE_API_KEY", "sk_shared")

    client = await stripe_client.get_business_stripe_client(db, business_profile_id=uuid4())

    assert client._access_token == "acct_access"
    assert "Stripe-Account" not in client._headers
