from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

import os
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from app.services import adaptive_execution_runtime as runtime
from app.services.adapter_control_plane import (
    AdapterSelectionResult,
    LOCAL_RUNTIME_MODE,
    SCOPE_BUSINESS_PATTERN,
)


@pytest.mark.asyncio
async def test_d2l_only_fails_closed_when_no_active_adapter_policy(monkeypatch):
    business_profile_id = uuid4()
    db = AsyncMock()

    monkeypatch.setattr(runtime.settings, "ADAPTIVE_EXECUTION_ENABLED", True, raising=False)
    monkeypatch.setattr(runtime.settings, "ADAPTIVE_EXECUTION_AUTO_SELECT_BUSINESS_PATTERNS", True, raising=False)
    monkeypatch.setattr(runtime.settings, "ADAPTIVE_EXECUTION_BASE_MODEL_ID", "Qwen/Qwen3-4B-Instruct-2507", raising=False)
    monkeypatch.setattr(runtime.settings, "ADAPTIVE_EXECUTION_RUNTIME_MODE", LOCAL_RUNTIME_MODE, raising=False)

    failed_selection = AdapterSelectionResult(
        selected=False,
        failure_code="missing_active_policy",
        failure_detail="No active adapter policy is configured for this business scope.",
        business_profile_id=business_profile_id,
        scope_type=SCOPE_BUSINESS_PATTERN,
        scope_key=str(business_profile_id),
        base_model_id="Qwen/Qwen3-4B-Instruct-2507",
        runtime_mode=LOCAL_RUNTIME_MODE,
    )
    select_adapter_mock = AsyncMock(return_value=failed_selection)
    monkeypatch.setattr(runtime, "select_adapter", select_adapter_mock)

    with pytest.raises(runtime.AdaptiveExecutionSelectionError) as exc_info:
        await runtime.maybe_select_adaptive_execution(
            db,
            business_profile_id=business_profile_id,
            ops_domain="finance_ops",
            context={
                "platform_model_mode": runtime.PLATFORM_MODEL_MODE_D2L_ONLY,
            },
        )

    assert exc_info.value.failure_code == "missing_active_policy"
    assert "No active adapter policy" in exc_info.value.failure_detail
    select_adapter_mock.assert_awaited_once()
    request = select_adapter_mock.await_args.args[1]
    assert request.business_profile_id == business_profile_id
    assert request.scope_type == SCOPE_BUSINESS_PATTERN
    assert request.scope_key == str(business_profile_id)
    assert request.runtime_mode == LOCAL_RUNTIME_MODE
