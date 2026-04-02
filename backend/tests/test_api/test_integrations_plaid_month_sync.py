from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api.v1 import integrations
from app.models.integration import ConnectionSource, ConnectionStatus, SyncTrigger
from app.models.open_banking import OpenBankingConnection


def _current_user() -> dict:
    return {
        "id": str(uuid4()),
        "email": "owner@example.com",
        "is_superadmin": False,
    }


def _connection():
    return SimpleNamespace(
        id=uuid4(),
        provider=ConnectionSource.PLAID.value,
        source=ConnectionSource.PLAID.value,
        status=ConnectionStatus.ACTIVE.value,
        business_profile_id=uuid4(),
        enabled=True,
    )


@pytest.mark.asyncio
async def test_trigger_resync_passes_month_window_for_plaid(monkeypatch, mock_db_session):
    connection = _connection()
    open_banking = OpenBankingConnection()

    async def _fake_get_connection_for_user(db, user_id, connection_id):
        return connection

    async def _fake_assert_integration_enabled(db, connection_value, current_user):
        return None

    async def _fake_get_open_banking_connection(db, connection_id):
        return open_banking

    async def _fake_sync_plaid_connection_now(db, connection_value, **kwargs):
        assert kwargs["trigger"] == SyncTrigger.MANUAL
        assert kwargs["month_window"] == (
            integrations.date(2026, 4, 1),
            integrations.date(2026, 4, 30),
        )
        return {"tasks_created": 7}

    monkeypatch.setattr(integrations, "get_connection_for_user", _fake_get_connection_for_user)
    monkeypatch.setattr(integrations, "_assert_integration_enabled", _fake_assert_integration_enabled)
    monkeypatch.setattr(integrations, "_get_open_banking_connection", _fake_get_open_banking_connection)
    monkeypatch.setattr(integrations, "sync_plaid_connection_now", _fake_sync_plaid_connection_now)

    result = await integrations.trigger_resync(
        connection.id,
        req=SimpleNamespace(client=None),
        db=mock_db_session,
        current_user=_current_user(),
        request=integrations.ResyncRequest(month="2026-04"),
    )

    assert result == {
        "message": "Sync triggered successfully",
        "sync_id": None,
        "tasks_created": 7,
    }


@pytest.mark.asyncio
async def test_trigger_resync_rejects_invalid_plaid_month(monkeypatch, mock_db_session):
    connection = _connection()
    open_banking = OpenBankingConnection()

    async def _fake_get_connection_for_user(db, user_id, connection_id):
        return connection

    async def _fake_assert_integration_enabled(db, connection_value, current_user):
        return None

    async def _fake_get_open_banking_connection(db, connection_id):
        return open_banking

    async def _fake_sync_plaid_connection_now(*args, **kwargs):
        raise AssertionError("sync_plaid_connection_now should not be called for invalid month")

    monkeypatch.setattr(integrations, "get_connection_for_user", _fake_get_connection_for_user)
    monkeypatch.setattr(integrations, "_assert_integration_enabled", _fake_assert_integration_enabled)
    monkeypatch.setattr(integrations, "_get_open_banking_connection", _fake_get_open_banking_connection)
    monkeypatch.setattr(integrations, "sync_plaid_connection_now", _fake_sync_plaid_connection_now)

    with pytest.raises(HTTPException) as exc_info:
        await integrations.trigger_resync(
            connection.id,
            req=SimpleNamespace(client=None),
            db=mock_db_session,
            current_user=_current_user(),
            request=integrations.ResyncRequest(month="2026-13"),
        )

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "Invalid month. Use YYYY-MM."
