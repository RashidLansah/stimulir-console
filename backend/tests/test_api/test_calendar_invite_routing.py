import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.business_scope import BusinessScope
from app.api.v1 import engineering_chat, finance_chat, growth
from app.core.database import get_db
from app.models.task import BusinessProfile
from app.services.persona_router import PersonaSelection


async def _sentinel_stream(label: str):
    yield f"data: {json.dumps({'type': 'message_delta', 'delta': label})}\n\n"
    yield f"data: {json.dumps({'type': 'done'})}\n\n"
    yield "data: [DONE]\n\n"


def test_finance_prompt_state_connected_google_workspace_clears_stale_pending_oauth():
    active, pending, attempted, lifecycle = finance_chat._apply_google_workspace_prompt_state(
        active_integration_providers=set(),
        pending_oauth_providers=["google_workspace", "xero"],
        attempted_integration_providers=["google_workspace", "attio"],
        google_workspace_status={
            "connected": True,
            "ready": True,
            "status": "ready",
        },
    )

    assert "google_workspace" in active
    assert pending == ["xero"]
    assert attempted == ["attio"]
    assert lifecycle == "connected"


def test_finance_prompt_state_merges_google_workspace_lifecycle_over_stale_summary():
    summary = finance_chat._merge_integration_lifecycle_state(
        "stripe=connected | google_workspace=pending_oauth",
        provider="google_workspace",
        state="connected",
    )

    assert "google_workspace=connected" in summary
    assert "google_workspace=pending_oauth" not in summary


@pytest.fixture
def route_client_factory():
    created: list[FastAPI] = []

    def _make(router, prefix: str):
        app = FastAPI()
        app.include_router(router, prefix=prefix)

        fake_db = AsyncMock()
        fake_db.add = MagicMock()
        fake_db.flush = AsyncMock()
        fake_db.commit = AsyncMock()
        fake_db.rollback = AsyncMock()

        async def _fake_user():
            return {"id": str(uuid4()), "email": "owner@example.com"}

        async def _fake_db():
            yield fake_db

        app.dependency_overrides[deps.get_current_user] = _fake_user
        app.dependency_overrides[get_db] = _fake_db
        created.append(app)

        return TestClient(app), fake_db

    yield _make

    for app in created:
        app.dependency_overrides.clear()


def test_finance_chat_stream_calendar_invites_do_not_short_circuit_before_llm(route_client_factory):
    client, _fake_db = route_client_factory(finance_chat.router, "/api/v1/finance-chat")
    business_profile_id = uuid4()
    persona_spy = MagicMock(
        return_value=PersonaSelection(
            mode="controller",
            focus="execution",
            goal="book meeting",
            selection_reason="test",
        )
    )

    with (
        patch.object(
            finance_chat,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(
            finance_chat,
            "_augment_finance_prompt_context",
            new=AsyncMock(return_value={"business_profile_id": str(business_profile_id)}),
        ),
        patch.object(finance_chat, "select_persona", new=persona_spy),
        patch.object(
            finance_chat.workspace_tool_runtime_orchestrator,
            "resolve_lane",
            return_value=SimpleNamespace(use_sandbox=True),
        ),
        patch.object(finance_chat, "_is_llm_ready", return_value=False),
    ):
        response = client.post(
            "/api/v1/finance-chat/chat/stream",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": "Can you add a meeting invite for lansah@stimulir.com at 5pm",
                    }
                ],
                "mode": "chat",
                "context": {"business_profile_id": str(business_profile_id)},
            },
        )

    assert response.status_code == 200
    assert "llm_unavailable" in response.text
    persona_spy.assert_called_once()


def test_growth_chat_stream_calendar_invites_do_not_short_circuit_before_llm(route_client_factory):
    client, _fake_db = route_client_factory(growth.router, "/api/v1/growth")
    business_profile_id = uuid4()
    persona_spy = MagicMock(
        return_value=PersonaSelection(
            mode="operator",
            focus="follow_up",
            goal="book meeting",
            selection_reason="test",
        )
    )

    with (
        patch.object(
            growth,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(
            growth,
            "augment_business_provider_prompt_context",
            new=AsyncMock(side_effect=lambda **kwargs: kwargs["context"]),
        ),
        patch.object(
            growth,
            "_augment_growth_prompt_context",
            new=AsyncMock(side_effect=lambda **kwargs: kwargs["context"]),
        ),
        patch.object(growth, "select_persona", new=persona_spy),
        patch(
            "app.services.growth_llm.get_growth_llm",
            return_value=SimpleNamespace(is_configured=lambda: False),
        ),
    ):
        response = client.post(
            "/api/v1/growth/chat/stream",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": "Can you add a meeting invite for lansah@stimulir.com at 5pm",
                    }
                ],
                "mode": "chat",
                "context": {"business_profile_id": str(business_profile_id)},
            },
        )

    assert response.status_code == 200
    assert "llm_unavailable" in response.text
    persona_spy.assert_called_once()


def test_engineering_chat_stream_calendar_invites_do_not_short_circuit_before_llm(route_client_factory):
    client, _fake_db = route_client_factory(engineering_chat.router, "/api/v1/engineering-chat")
    business_profile_id = uuid4()
    persona_spy = MagicMock(
        return_value=PersonaSelection(
            mode="operator",
            focus="coordination",
            goal="book meeting",
            selection_reason="test",
        )
    )

    with (
        patch.object(
            engineering_chat,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(
            engineering_chat,
            "augment_business_provider_prompt_context",
            new=AsyncMock(side_effect=lambda **kwargs: kwargs["context"]),
        ),
        patch.object(
            engineering_chat,
            "_augment_engineering_prompt_context",
            new=AsyncMock(side_effect=lambda **kwargs: kwargs["context"]),
        ),
        patch.object(engineering_chat, "select_persona", new=persona_spy),
        patch.object(
            engineering_chat,
            "_build_engineering_assembled_prompt",
            new=AsyncMock(return_value="prompt"),
        ),
        patch.object(
            engineering_chat,
            "maybe_select_adaptive_execution",
            new=AsyncMock(return_value=None),
        ),
        patch.object(
            engineering_chat.workspace_tool_runtime_orchestrator,
            "stream_chat_turn",
            return_value=_sentinel_stream("engineering-normal-chat"),
        ),
        patch.object(engineering_chat, "persist_context_studio_stream", new=lambda **kwargs: kwargs["source"]),
    ):
        response = client.post(
            "/api/v1/engineering-chat/chat/stream",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": "Can you add a meeting invite for lansah@stimulir.com at 5pm",
                    }
                ],
                "mode": "chat",
                "context": {"business_profile_id": str(business_profile_id)},
            },
        )

    assert response.status_code == 200
    assert "engineering-normal-chat" in response.text
    persona_spy.assert_called_once()
