from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.api import deps
from app.core.database import get_db
from app.api.v1 import ledger as ledger_api


def _build_app(fake_db: AsyncMock) -> FastAPI:
    app = FastAPI()
    app.include_router(ledger_api.router, prefix="/api/v1")

    async def _fake_db():
        yield fake_db

    async def _fake_user():
        return {"id": str(uuid4()), "email": "ledger@example.com", "is_superadmin": True}

    app.dependency_overrides[get_db] = _fake_db
    app.dependency_overrides[deps.get_current_user] = _fake_user
    return app


def _provider_event_payload() -> dict[str, object]:
    return {
        "business_profile_id": str(uuid4()),
        "provider": "xero",
        "provider_account_id": "tenant-123",
        "idempotency_key": "xero:tenant-123:invoice:abc:create:2026-03-12T10:00:00Z",
        "source": "connector.xero.tenant/tenant-123",
        "type": "xero.invoice.create.v1",
        "subject": "invoice/abc",
        "time": "2026-03-12T10:00:00Z",
        "headers": {"x-xero-signature": "sig"},
        "data": {"amount": 120.0, "tax_amount": 20.0},
        "signature_verified": True,
        "object_type": "invoice",
        "external_id": "abc",
        "provider_updated_at": "2026-03-12T10:00:00Z",
        "auto_create_proposal": True,
        "stream_kind": "provider_events",
    }


def test_internal_provider_event_requires_internal_api_key() -> None:
    fake_db = AsyncMock()
    app = _build_app(fake_db)

    with TestClient(app) as client:
        response = client.post("/api/v1/internal/ledger/provider-events", json=_provider_event_payload())

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid internal API key"


def test_internal_provider_event_persists_result_shape() -> None:
    fake_db = AsyncMock()
    fake_db.commit = AsyncMock()
    app = _build_app(fake_db)
    event_id = uuid4()
    source_object_id = uuid4()
    proposal_id = uuid4()

    with patch.object(ledger_api.settings, "ACCOUNTINGCLI_INTERNAL_API_KEY", "ledger-test-key"):
        with patch(
            "app.api.v1.ledger.append_provider_event",
            new=AsyncMock(
                return_value={
                    "event": SimpleNamespace(id=event_id),
                    "source_object": SimpleNamespace(id=source_object_id),
                    "journal_proposal": SimpleNamespace(id=proposal_id),
                    "deduplicated": False,
                }
            ),
        ) as mocked_append:
            with TestClient(app) as client:
                response = client.post(
                    "/api/v1/internal/ledger/provider-events",
                    headers={"X-Internal-API-Key": "ledger-test-key"},
                    json=_provider_event_payload(),
                )

    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "event_id": str(event_id),
        "source_object_id": str(source_object_id),
        "journal_proposal_id": str(proposal_id),
        "deduplicated": False,
    }
    fake_db.commit.assert_awaited_once()
    mocked_append.assert_awaited_once()


def test_connect_ledger_endpoint_returns_connection_payload() -> None:
    fake_db = AsyncMock()
    fake_db.commit = AsyncMock()
    app = _build_app(fake_db)
    business_profile_id = uuid4()
    connection_payload = {
        "business_profile_id": str(business_profile_id),
        "enabled": True,
        "status": "connected",
        "connected_at": "2026-03-12T10:00:00",
        "disconnected_at": None,
    }

    with patch(
        "app.api.v1.ledger._resolve_business_profile_id",
        new=AsyncMock(return_value=business_profile_id),
    ), patch(
        "app.api.v1.ledger.connect_ledger",
        new=AsyncMock(return_value=connection_payload),
    ) as mocked_connect:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/ledger/connect",
                json={"business_profile_id": str(business_profile_id)},
            )

    assert response.status_code == 200
    assert response.json() == connection_payload
    fake_db.commit.assert_awaited_once()
    mocked_connect.assert_awaited_once()


def test_ledger_overview_endpoint_returns_summary() -> None:
    fake_db = AsyncMock()
    app = _build_app(fake_db)
    business_profile_id = uuid4()
    overview_payload = {
        "connection": {
            "business_profile_id": str(business_profile_id),
            "enabled": False,
            "status": "disconnected",
            "connected_at": None,
            "disconnected_at": None,
        },
        "summary": {
            "accounts_count": 0,
            "tax_codes_count": 0,
            "source_objects_count": 0,
            "liquidity_sources_count": 0,
            "journal_proposals_count": 0,
            "pending_journal_proposals_count": 0,
            "journal_entries_count": 0,
            "vat_periods_count": 0,
            "draft_vat_returns_count": 0,
            "last_posted_at": None,
        },
    }

    with patch(
        "app.api.v1.ledger._resolve_business_profile_id",
        new=AsyncMock(return_value=business_profile_id),
    ), patch(
        "app.api.v1.ledger.build_ledger_overview",
        new=AsyncMock(return_value=overview_payload),
    ) as mocked_overview:
        with TestClient(app) as client:
            response = client.get(
                "/api/v1/ledger/overview",
                params={"business_profile_id": str(business_profile_id)},
            )

    assert response.status_code == 200
    assert response.json() == overview_payload
    mocked_overview.assert_awaited_once()


def test_list_liquidity_sources_endpoint_returns_serialized_rows() -> None:
    fake_db = AsyncMock()
    app = _build_app(fake_db)
    business_profile_id = uuid4()
    liquidity_rows = [
        {
            "id": "truelayer:acct-1",
            "provider": "truelayer",
            "source_kind": "bank_account",
            "external_account_id": "acct-1",
            "external_code": None,
            "display_name": "Operating Account",
            "provider_label": "TrueLayer",
            "currency": "GBP",
            "connection_status": "active",
            "mapped_account_id": str(uuid4()),
            "mapped_account_code": "1050",
            "mapped_account_name": "Cash at Bank - Operating Account",
            "suggested_account_id": None,
            "suggested_account_code": None,
            "suggested_account_name": None,
            "metadata": {"connection_id": str(uuid4())},
        }
    ]

    with patch(
        "app.api.v1.ledger._resolve_business_profile_id",
        new=AsyncMock(return_value=business_profile_id),
    ), patch(
        "app.api.v1.ledger.list_liquidity_sources",
        new=AsyncMock(return_value=liquidity_rows),
    ) as mocked_list:
        with TestClient(app) as client:
            response = client.get(
                "/api/v1/ledger/liquidity-sources",
                params={"business_profile_id": str(business_profile_id)},
            )

    assert response.status_code == 200
    assert response.json() == liquidity_rows
    mocked_list.assert_awaited_once()


def test_import_liquidity_sources_endpoint_returns_import_summary() -> None:
    fake_db = AsyncMock()
    fake_db.commit = AsyncMock()
    app = _build_app(fake_db)
    business_profile_id = uuid4()
    source_id = "stripe:acct_123"
    import_payload = {
        "imported_accounts": 1,
        "mapped_sources": 2,
        "sources": [
            {
                "id": source_id,
                "provider": "stripe",
                "source_kind": "clearing_account",
                "external_account_id": "acct_123",
                "external_code": None,
                "display_name": "Stripe",
                "provider_label": "Stripe",
                "currency": "GBP",
                "connection_status": "active",
                "mapped_account_id": str(uuid4()),
                "mapped_account_code": "1020",
                "mapped_account_name": "Stripe Clearing",
                "suggested_account_id": str(uuid4()),
                "suggested_account_code": "1020",
                "suggested_account_name": "Stripe Clearing",
                "metadata": {},
            }
        ],
    }

    with patch(
        "app.api.v1.ledger._resolve_business_profile_id",
        new=AsyncMock(return_value=business_profile_id),
    ), patch(
        "app.api.v1.ledger.import_liquidity_sources",
        new=AsyncMock(return_value=import_payload),
    ) as mocked_import:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/ledger/liquidity-sources/import",
                json={"business_profile_id": str(business_profile_id), "providers": ["truelayer", "stripe"]},
            )

    assert response.status_code == 200
    assert response.json() == import_payload
    fake_db.commit.assert_awaited_once()
    mocked_import.assert_awaited_once()
