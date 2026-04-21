"""Endpoint tests for finance chat session summarizer."""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.v1 import finance_chat
from app.core.database import get_db


@pytest.fixture
def finance_chat_client():
    app = FastAPI()
    app.include_router(finance_chat.router, prefix="/api/v1/finance-chat")

    async def _fake_user():
        return {"id": "00000000-0000-0000-0000-000000000001"}

    async def _fake_db():
        yield AsyncMock()

    app.dependency_overrides[deps.get_current_user] = _fake_user
    app.dependency_overrides[get_db] = _fake_db

    with TestClient(app) as client:
        yield client

    app.dependency_overrides.clear()


def test_session_summary_endpoint_returns_fallback_when_key_missing(finance_chat_client, monkeypatch):
    monkeypatch.delenv("HYBRIE_API_KEY", raising=False)

    response = finance_chat_client.post(
        "/api/v1/finance-chat/session-summary",
        json={
            "user_content": "Analyse these attached tasks and give me a chart.",
            "assistant_content": "Here is a detailed response with artifact markup.",
            "context": {"month_key": "2026-02", "operation_type": "month_end_close"},
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["title"]
    assert data["summary"]
    assert len(data["summary"]) <= 180


def test_session_summary_endpoint_uses_llm_output_when_available(finance_chat_client, monkeypatch):
    monkeypatch.setenv("HYBRIE_API_KEY", "test-key")

    fake_llm = AsyncMock()
    fake_llm.generate = AsyncMock(
        return_value={
            "success": True,
            "content": (
                '{"title":"Completed Tasks Review",'
                '"summary":"Reviewed completed tasks and highlighted follow-up checks."}'
            ),
            "model": "MiniMaxAI/MiniMax-M2.5-fast",
        }
    )

    with patch("app.api.v1.finance_chat.get_growth_llm", return_value=fake_llm):
        response = finance_chat_client.post(
            "/api/v1/finance-chat/session-summary",
            json={
                "user_content": "Give me a report on completed task",
                "assistant_content": "Completed task summary artifact generated.",
                "context": {"month_key": "2026-02", "operation_type": "reporting"},
            },
        )

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["title"] == "Completed Tasks Review"
    assert len(data["summary"]) <= 180
    assert data["model"] == "MiniMaxAI/MiniMax-M2.5-fast"
