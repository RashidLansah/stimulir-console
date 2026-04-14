import json
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from app.api import deps
from app.api.business_scope import BusinessScope
from app.api.v1 import engineering_chat, growth
from app.core.database import get_db
from app.models.task import BusinessProfile


def _sentinel_stream(label: str) -> StreamingResponse:
    async def _events():
        yield f"data: {json.dumps({'type': 'message_delta', 'delta': label})}\n\n"
        yield f"data: {json.dumps({'type': 'done'})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(_events(), media_type="text/event-stream")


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


def test_engineering_chat_stream_short_circuits_direct_calendar_invites(route_client_factory):
    client, _fake_db = route_client_factory(engineering_chat.router, "/api/v1/engineering-chat")
    business_profile_id = uuid4()
    helper_mock = AsyncMock(return_value=_sentinel_stream("engineering-direct-calendar"))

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
        patch.object(engineering_chat, "maybe_handle_direct_google_calendar_invite", new=helper_mock),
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
                "context": {
                    "business_profile_id": str(business_profile_id),
                },
            },
        )

    assert response.status_code == 200
    assert "engineering-direct-calendar" in response.text
    kwargs = helper_mock.await_args.kwargs
    assert kwargs["ops_domain"] == "engineering_ops"
    assert kwargs["user_prompt"] == "Can you add a meeting invite for lansah@stimulir.com at 5pm"


def test_growth_chat_stream_short_circuits_direct_calendar_invites(route_client_factory):
    client, _fake_db = route_client_factory(growth.router, "/api/v1/growth")
    business_profile_id = uuid4()
    helper_mock = AsyncMock(return_value=_sentinel_stream("growth-direct-calendar"))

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
        patch.object(growth, "maybe_handle_direct_google_calendar_invite", new=helper_mock),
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
                "context": {
                    "business_profile_id": str(business_profile_id),
                },
            },
        )

    assert response.status_code == 200
    assert "growth-direct-calendar" in response.text
    kwargs = helper_mock.await_args.kwargs
    assert kwargs["ops_domain"] == "growth_ops"
    assert kwargs["user_prompt"] == "Can you add a meeting invite for lansah@stimulir.com at 5pm"
