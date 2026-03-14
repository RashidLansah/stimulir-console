import sys
import types
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

class _DummyContext:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


sys.modules.setdefault(
    "posthog",
    types.SimpleNamespace(
        Posthog=object,
        new_context=lambda: _DummyContext(),
        identify_context=lambda *args, **kwargs: None,
    ),
)

from app.api.v1 import integrations
from app.models.integration import ConnectionSource, ConnectionStatus, IntegrationConnection


class _ScalarSequence:
    def __init__(self, items):
        self._items = list(items)

    def all(self):
        return list(self._items)


class _ExecuteResult:
    def __init__(self, items):
        self._items = list(items)

    def scalars(self):
        return _ScalarSequence(self._items)


def _make_connection(
    *,
    provider: str,
    connection_id: str,
    source: str | None,
):
    return IntegrationConnection(
        business_profile_id=uuid4(),
        provider=provider,
        connection_id=connection_id,
        source=source,
        status=ConnectionStatus.ACTIVE.value,
        enabled=True,
        connected_by=uuid4(),
    )


def test_filter_connections_hides_legacy_xero_rows(monkeypatch):
    monkeypatch.setattr(integrations.settings, "ACCOUNTING_XERO_SOURCE", "accountingcli")

    legacy = _make_connection(
        provider="xero",
        connection_id="legacy-xero-legacy",
        source=ConnectionSource.LEGACY.value,
    )
    tool = _make_connection(
        provider="xero",
        connection_id=f"accountingcli:xero:bp:{uuid4()}:u:{uuid4()}",
        source=None,
    )

    rows = integrations._filter_connections_to_selected_provider_source([legacy, tool])

    assert [row.connection_id for row in rows] == [tool.connection_id]


@pytest.mark.asyncio
async def test_resolve_default_accounting_connection_ignores_legacy_source_rows(monkeypatch):
    monkeypatch.setattr(integrations.settings, "ACCOUNTING_XERO_SOURCE", "accountingcli")

    legacy = _make_connection(
        provider="xero",
        connection_id="legacy-xero-legacy",
        source=ConnectionSource.LEGACY.value,
    )
    tool = _make_connection(
        provider="xero",
        connection_id=f"accountingcli:xero:bp:{uuid4()}:u:{uuid4()}",
        source=None,
    )

    db = AsyncMock()
    db.execute = AsyncMock(return_value=_ExecuteResult([legacy, tool]))

    resolved = await integrations._resolve_default_accounting_connection(db, uuid4())

    assert resolved is not None
    assert resolved.connection_id == tool.connection_id
