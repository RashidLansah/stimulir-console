from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.api.v1 import business_profiles
from app.api.v1 import business_settings
from app.services.adaptive_execution_lineage import (
    AdaptiveExecutionLineageSummaryOut,
    BusinessAdaptiveExecutionLineageOut,
)


@pytest.mark.asyncio
async def test_business_profile_adaptive_execution_lineage_returns_payload(monkeypatch, mock_db_session):
    business_id = uuid4()
    current_user = {"id": str(uuid4()), "email": "owner@example.com"}
    expected = BusinessAdaptiveExecutionLineageOut(
        business_id=business_id,
        summary=AdaptiveExecutionLineageSummaryOut(
            active_patterns=3,
            internalization_packs=2,
            active_manifests=2,
            active_policies=1,
            runtime_activations=5,
            failed_activations=1,
        ),
        nodes=[],
        edges=[],
        events=[],
    )

    monkeypatch.setattr(
        business_profiles,
        '_get_member_profile_or_403',
        AsyncMock(return_value=(SimpleNamespace(id=business_id), 'owner')),
    )
    monkeypatch.setattr(
        business_profiles,
        'build_business_adaptive_execution_lineage',
        AsyncMock(return_value=expected),
    )
    monkeypatch.setattr(
        business_settings,
        'ensure_business_ai_feature_accessible',
        AsyncMock(return_value=None),
    )

    result = await business_profiles.get_business_profile_adaptive_execution_lineage(
        business_id,
        db=mock_db_session,
        current_user=current_user,
    )

    assert result == expected
