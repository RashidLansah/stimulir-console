from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api.v1 import admin


class _ScalarOneOrNoneResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


@pytest.mark.asyncio
async def test_admin_business_adaptive_execution_lineage_returns_payload(monkeypatch, mock_db_session):
    business_id = uuid4()
    mock_db_session.execute.return_value = _ScalarOneOrNoneResult(SimpleNamespace(id=business_id))

    expected = admin.BusinessAdaptiveExecutionLineageOut(
        business_id=business_id,
        summary=admin.AdaptiveExecutionLineageSummaryOut(
            active_patterns=2,
            internalization_packs=1,
            active_manifests=1,
            active_policies=1,
            runtime_activations=3,
            failed_activations=0,
        ),
        nodes=[],
        edges=[],
        events=[],
    )

    monkeypatch.setattr(
        admin,
        '_build_business_adaptive_execution_lineage',
        AsyncMock(return_value=expected),
    )

    result = await admin.admin_business_adaptive_execution_lineage(
        business_id,
        db=mock_db_session,
        admin=SimpleNamespace(id=uuid4()),
    )

    assert result == expected


@pytest.mark.asyncio
async def test_admin_business_adaptive_execution_lineage_404s_for_unknown_business(mock_db_session):
    business_id = uuid4()
    mock_db_session.execute.return_value = _ScalarOneOrNoneResult(None)

    with pytest.raises(HTTPException) as exc_info:
        await admin.admin_business_adaptive_execution_lineage(
            business_id,
            db=mock_db_session,
            admin=SimpleNamespace(id=uuid4()),
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == 'Business profile not found'
