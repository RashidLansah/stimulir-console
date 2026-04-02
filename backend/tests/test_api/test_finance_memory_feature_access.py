from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api.v1 import finance_memory


class _FakeRequest:
    def __init__(self, payload):
        self._payload = payload

    async def json(self):
        return self._payload


@pytest.mark.asyncio
async def test_query_profile_patterns_requires_memory_feature(monkeypatch):
    business_profile_id = uuid4()
    current_user = {"id": "user-1"}

    authorize_mock = AsyncMock()
    ensure_mock = AsyncMock(side_effect=HTTPException(status_code=403, detail="Memory is disabled for this business"))
    prompt_context_mock = AsyncMock()

    monkeypatch.setattr(finance_memory, "authorize_business_profile_access_or_superadmin", authorize_mock)
    monkeypatch.setattr(finance_memory, "ensure_business_ai_feature_accessible", ensure_mock)
    monkeypatch.setattr(
        finance_memory,
        "MemoryQueryService",
        lambda: SimpleNamespace(get_finance_prompt_context=prompt_context_mock),
    )

    with pytest.raises(HTTPException) as exc:
        await finance_memory.query_profile_patterns(
            business_profile_id=business_profile_id,
            request=_FakeRequest({"limit": 5}),
            db=object(),
            current_user=current_user,
        )

    assert exc.value.status_code == 403
    authorize_mock.assert_awaited_once()
    ensure_mock.assert_awaited_once()
    prompt_context_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_query_knowledge_summary_requires_memory_feature(monkeypatch):
    business_profile_id = uuid4()
    current_user = {"id": "user-1"}

    authorize_mock = AsyncMock()
    ensure_mock = AsyncMock(side_effect=HTTPException(status_code=403, detail="Memory is disabled for this business"))
    knowledge_summary_mock = AsyncMock()

    monkeypatch.setattr(finance_memory, "authorize_business_profile_access_or_superadmin", authorize_mock)
    monkeypatch.setattr(finance_memory, "ensure_business_ai_feature_accessible", ensure_mock)
    monkeypatch.setattr(
        finance_memory,
        "MemoryQueryService",
        lambda: SimpleNamespace(get_knowledge_summary=knowledge_summary_mock),
    )

    with pytest.raises(HTTPException) as exc:
        await finance_memory.query_knowledge_summary(
            business_profile_id=business_profile_id,
            db=object(),
            current_user=current_user,
        )

    assert exc.value.status_code == 403
    authorize_mock.assert_awaited_once()
    ensure_mock.assert_awaited_once()
    knowledge_summary_mock.assert_not_awaited()
