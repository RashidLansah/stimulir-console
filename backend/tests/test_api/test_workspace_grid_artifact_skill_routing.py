from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.business_scope import BusinessScope
from app.api.v1 import engineering_chat, growth
from app.core.database import get_db
from app.models.task import BusinessProfile
from app.services.persona_router import PersonaSelection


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


async def _dummy_stream(**_kwargs):
    yield 'data: {"type":"done"}\n\n'


def test_growth_chat_stream_suppresses_inline_widget_skill_for_spreadsheet_requests(route_client_factory):
    client, _fake_db = route_client_factory(growth.router, "/api/v1/growth")
    business_profile_id = uuid4()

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
        patch.object(
            growth,
            "select_persona",
            return_value=PersonaSelection(
                mode="operator",
                focus="pipeline",
                goal="produce spreadsheet-ready output",
                selection_reason="grid skill suppression regression test",
            ),
        ),
        patch(
            "app.services.growth_llm.get_growth_llm",
            return_value=SimpleNamespace(is_configured=lambda: True, model="test-growth-model"),
        ),
        patch.object(growth, "get_context_studio_system_prompt", new=AsyncMock(return_value="BASE PROMPT")),
        patch.object(
            growth.workspace_tool_runtime_orchestrator,
            "resolve_lane",
            return_value=SimpleNamespace(use_sandbox=True),
        ),
        patch(
            "app.services.skill_loader.match_and_format_skill",
            new=AsyncMock(
                return_value=(
                    '<active_skill id="growth_widget" name="Growth Widget" format="inline_widget">skill</active_skill>',
                    {
                        "skill_id": "growth_widget",
                        "skill_name": "Growth Widget",
                        "output_format": "inline_widget",
                        "inline": True,
                        "widget_type": "application/vnd.stimulir.widget+html",
                    },
                )
            ),
        ),
        patch.object(
            growth.workspace_tool_runtime_orchestrator,
            "stream_chat_turn",
            side_effect=lambda **kwargs: _dummy_stream(**kwargs),
        ) as stream_turn_mock,
        patch.object(growth, "persist_context_studio_stream", new=lambda **kwargs: kwargs["source"]),
    ):
        response = client.post(
            "/api/v1/growth/chat/stream",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": "Put these leads in a spreadsheet",
                    }
                ],
                "mode": "chat",
                "context": {"business_profile_id": str(business_profile_id)},
            },
        )

    assert response.status_code == 200
    stream_kwargs = stream_turn_mock.call_args.kwargs
    assert "_active_skill" not in stream_kwargs["context"]
    assert "<active_skill id=\"growth_widget\"" not in stream_kwargs["system_prompt"]


def test_growth_chat_stream_preserves_explicit_workspace_mode(route_client_factory):
    client, _fake_db = route_client_factory(growth.router, "/api/v1/growth")
    business_profile_id = uuid4()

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
        patch.object(
            growth,
            "select_persona",
            return_value=PersonaSelection(
                mode="operator",
                focus="pipeline",
                goal="create a lead via runtime",
                selection_reason="workspace runtime regression test",
            ),
        ),
        patch(
            "app.services.growth_llm.get_growth_llm",
            return_value=SimpleNamespace(is_configured=lambda: True, model="test-growth-model"),
        ),
        patch.object(growth, "get_context_studio_system_prompt", new=AsyncMock(return_value="BASE PROMPT")),
        patch.object(growth, "_growth_requires_advanced_analysis_runtime", return_value=False),
        patch.object(
            growth.workspace_tool_runtime_orchestrator,
            "resolve_lane",
            return_value=SimpleNamespace(use_sandbox=False),
        ),
        patch.object(
            growth.workspace_tool_runtime_orchestrator,
            "stream_chat_turn",
            side_effect=lambda **kwargs: _dummy_stream(**kwargs),
        ) as stream_turn_mock,
        patch.object(growth, "persist_context_studio_stream", new=lambda **kwargs: kwargs["source"]),
    ):
        response = client.post(
            "/api/v1/growth/chat/stream",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": "Create a lead for Ilai Szpiezak at Pretty Prompt.",
                    }
                ],
                "mode": "chat",
                "context": {
                    "business_profile_id": str(business_profile_id),
                    "chat_mode": "workspace",
                    "sandbox_enabled": True,
                    "sandbox_mode": "auto",
                    "sandbox_permission_profile": "default",
                },
            },
        )

    assert response.status_code == 200
    stream_kwargs = stream_turn_mock.call_args.kwargs
    assert stream_kwargs["context"]["chat_mode"] == "workspace"
    assert stream_kwargs["context"]["sandbox_enabled"] is True
    assert stream_kwargs["context"]["sandbox_mode"] == "auto"
    assert stream_kwargs["context"]["sandbox_permission_profile"] == "default"


def test_engineering_chat_stream_suppresses_inline_widget_skill_for_spreadsheet_requests(route_client_factory):
    client, _fake_db = route_client_factory(engineering_chat.router, "/api/v1/engineering-chat")
    business_profile_id = uuid4()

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
        patch.object(
            engineering_chat,
            "select_persona",
            return_value=PersonaSelection(
                mode="operator",
                focus="delivery",
                goal="produce spreadsheet-ready output",
                selection_reason="grid skill suppression regression test",
            ),
        ),
        patch.object(
            engineering_chat,
            "_build_engineering_assembled_prompt",
            new=AsyncMock(return_value="BASE PROMPT"),
        ),
        patch(
            "app.services.skill_loader.match_and_format_skill",
            new=AsyncMock(
                return_value=(
                    '<active_skill id="engineering_widget" name="Engineering Widget" format="inline_widget">skill</active_skill>',
                    {
                        "skill_id": "engineering_widget",
                        "skill_name": "Engineering Widget",
                        "output_format": "inline_widget",
                        "inline": True,
                        "widget_type": "application/vnd.stimulir.widget+html",
                    },
                )
            ),
        ),
        patch.object(
            engineering_chat.workspace_tool_runtime_orchestrator,
            "resolve_lane",
            return_value=SimpleNamespace(use_sandbox=True),
        ),
        patch.object(
            engineering_chat.workspace_tool_runtime_orchestrator,
            "stream_chat_turn",
            side_effect=lambda **kwargs: _dummy_stream(**kwargs),
        ) as stream_turn_mock,
        patch.object(engineering_chat, "persist_context_studio_stream", new=lambda **kwargs: kwargs["source"]),
    ):
        response = client.post(
            "/api/v1/engineering-chat/chat/stream",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": "Put this backlog into a spreadsheet",
                    }
                ],
                "mode": "chat",
                "context": {"business_profile_id": str(business_profile_id)},
            },
        )

    assert response.status_code == 200
    stream_kwargs = stream_turn_mock.call_args.kwargs
    assert "_active_skill" not in stream_kwargs["context"]
    assert "<active_skill id=\"engineering_widget\"" not in stream_kwargs["system_prompt"]
