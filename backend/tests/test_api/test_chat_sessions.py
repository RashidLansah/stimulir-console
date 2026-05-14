from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import chat_sessions
from app.api.v1.chat_sessions import _frontend_session_belongs_to_user, _to_frontend_session
from app.models.agent_trace import MessageRole


OWNER_ID = UUID("11111111-1111-1111-1111-111111111111")
OTHER_ID = UUID("22222222-2222-2222-2222-222222222222")


class _Scalars:
    def __init__(self, items):
        self._items = list(items)

    def all(self):
        return list(self._items)


class _Result:
    def __init__(self, *, scalar=None, scalars=None):
        self._scalar = scalar
        self._scalars = [] if scalars is None else list(scalars)

    def scalar_one_or_none(self):
        return self._scalar

    def scalars(self):
        return _Scalars(self._scalars)


def _build_app(fake_db, user_id: UUID, *, is_superadmin: bool = False) -> FastAPI:
    app = FastAPI()
    app.include_router(chat_sessions.router, prefix="/api/v1/chat-sessions")

    async def _fake_db():
        yield fake_db

    async def _fake_user():
        return {"id": str(user_id), "email": "user@example.com"}

    def _fake_db_user():
        return SimpleNamespace(is_superadmin=is_superadmin)

    app.dependency_overrides[chat_sessions.get_db] = _fake_db
    app.dependency_overrides[chat_sessions.deps.get_current_user] = _fake_user
    app.dependency_overrides[chat_sessions.rbac.get_db_user] = _fake_db_user
    return app


def _message(owner_id: UUID | None = None):
    payload = {"route_owner_user_id": str(owner_id)} if owner_id else {}
    now = datetime.utcnow()
    return SimpleNamespace(
        id=uuid4(),
        role="assistant",
        content="Done",
        sequence_number=0,
        created_at=now,
        json_response=payload,
        tool_calls=[],
    )


def _chat(
    *,
    profile_id: UUID | None = None,
    operation_owner_id: UUID | None = None,
    session_key: str | None = None,
    message_owner_id: UUID | None = None,
):
    now = datetime.utcnow()
    operation = (
        SimpleNamespace(created_by=operation_owner_id, domain="engineering_ops", month_key="2026-04")
        if operation_owner_id
        else None
    )
    return SimpleNamespace(
        id=uuid4(),
        title="Workspace session",
        status="completed",
        context_type="engineering_ops_chat",
        business_profile_id=profile_id,
        business_operation_id=None,
        business_operation=operation,
        communication_session_key=session_key,
        model_name=None,
        created_at=now,
        completed_at=now,
        messages=[_message(message_owner_id)],
    )


def test_frontend_session_owner_accepts_business_operation_creator():
    chat = SimpleNamespace(
        business_operation=SimpleNamespace(created_by=OWNER_ID),
        communication_session_key=None,
        messages=[],
    )

    assert _frontend_session_belongs_to_user(chat, OWNER_ID) is True
    assert _frontend_session_belongs_to_user(chat, OTHER_ID) is False


def test_frontend_session_owner_accepts_internal_user_session_prefix():
    chat = SimpleNamespace(
        business_operation=None,
        communication_session_key=f"{OWNER_ID}:local-chat-session",
        messages=[],
    )

    assert _frontend_session_belongs_to_user(chat, OWNER_ID) is True
    assert _frontend_session_belongs_to_user(chat, OTHER_ID) is False


def test_frontend_session_owner_accepts_slack_route_owner_metadata():
    chat = SimpleNamespace(
        business_operation=None,
        communication_session_key="agent:main:slack:channel:C123",
        messages=[
            SimpleNamespace(
                json_response={
                    "route_owner_user_id": str(OWNER_ID),
                    "provider": "slack",
                }
            )
        ],
    )

    assert _frontend_session_belongs_to_user(chat, OWNER_ID) is True
    assert _frontend_session_belongs_to_user(chat, OTHER_ID) is False


def test_frontend_session_owner_rejects_malformed_owner_values():
    chat = SimpleNamespace(
        business_operation=SimpleNamespace(created_by=f"{OWNER_ID}x"),
        communication_session_key=f"{OWNER_ID}x:local-chat-session",
        messages=[
            SimpleNamespace(
                json_response={
                    "route_owner_user_id": f"{OWNER_ID}x",
                    "owner_user_id": "not-a-uuid",
                }
            )
        ],
    )

    assert _frontend_session_belongs_to_user(chat, OWNER_ID) is False


def test_get_frontend_chat_session_by_id_allows_member_owner():
    user_id = uuid4()
    profile_id = uuid4()
    chat = _chat(profile_id=profile_id, operation_owner_id=user_id)
    fake_db = SimpleNamespace(
        execute=AsyncMock(side_effect=[_Result(scalar=chat), _Result(scalars=[profile_id])])
    )

    app = _build_app(fake_db, user_id)
    with TestClient(app) as client:
        response = client.get(f"/api/v1/chat-sessions/frontend/{chat.id}")

    assert response.status_code == 200
    assert response.json()["id"] == str(chat.id)


def test_get_frontend_chat_session_by_id_uses_branch_aware_loader(monkeypatch):
    user_id = uuid4()
    chat = _chat(operation_owner_id=user_id)
    chat.branches = []
    fake_db = SimpleNamespace(execute=AsyncMock())
    called = False

    async def _fake_loader(*, session_id, db, current_user, db_user):
        nonlocal called
        called = True
        assert session_id == chat.id
        assert db is fake_db
        assert current_user["id"] == str(user_id)
        return chat, user_id, str(chat.id)

    monkeypatch.setattr(chat_sessions, "_load_owned_frontend_chat_by_id", _fake_loader)

    app = _build_app(fake_db, user_id)
    with TestClient(app) as client:
        response = client.get(f"/api/v1/chat-sessions/frontend/{chat.id}")

    assert response.status_code == 200
    assert called is True
    fake_db.execute.assert_not_awaited()


def test_get_frontend_chat_session_by_id_rejects_profile_member_without_owner_match():
    user_id = uuid4()
    profile_id = uuid4()
    chat = _chat(profile_id=profile_id, operation_owner_id=OTHER_ID)
    fake_db = SimpleNamespace(
        execute=AsyncMock(side_effect=[_Result(scalar=chat), _Result(scalars=[profile_id])])
    )

    app = _build_app(fake_db, user_id)
    with TestClient(app) as client:
        response = client.get(f"/api/v1/chat-sessions/frontend/{chat.id}")

    assert response.status_code == 403
    assert response.json()["detail"] == "Not allowed to restore this chat session"


def test_get_frontend_chat_session_by_id_rejects_profileless_chat_without_owner():
    user_id = uuid4()
    chat = _chat(profile_id=None, session_key="agent:main:slack:channel:C123")
    fake_db = SimpleNamespace(execute=AsyncMock(side_effect=[_Result(scalar=chat)]))

    app = _build_app(fake_db, user_id)
    with TestClient(app) as client:
        response = client.get(f"/api/v1/chat-sessions/frontend/{chat.id}")

    assert response.status_code == 403
    assert response.json()["detail"] == "Not allowed to restore this chat session"


def test_get_frontend_chat_session_by_id_returns_404_for_missing_chat():
    user_id = uuid4()
    missing_chat_id = uuid4()
    fake_db = SimpleNamespace(execute=AsyncMock(side_effect=[_Result(scalar=None)]))

    app = _build_app(fake_db, user_id)
    with TestClient(app) as client:
        response = client.get(f"/api/v1/chat-sessions/frontend/{missing_chat_id}")

    assert response.status_code == 404


def test_frontend_session_closes_stale_running_chat_restore():
    stale = datetime.utcnow() - timedelta(minutes=10)
    assistant_message = SimpleNamespace(
        id=uuid4(),
        role=MessageRole.ASSISTANT,
        content="",
        sequence_number=1,
        created_at=stale,
        json_response={
            "contentParts": [
                {
                    "type": "reasoning",
                    "text": '<minimax:tool_call><invoke name="query_stripe_balance"></invoke></minimax:tool_call>',
                    "streaming": True,
                }
            ]
        },
        tool_calls=[],
    )
    chat = SimpleNamespace(
        id=uuid4(),
        title="Financial model",
        status="running",
        error_message=None,
        context_type="finance_chat_stream",
        business_profile_id=None,
        business_operation_id=None,
        business_operation=None,
        communication_session_key="chat-stale",
        model_name=None,
        started_at=stale,
        created_at=stale,
        completed_at=None,
        messages=[assistant_message],
    )

    restored = _to_frontend_session(chat, session_key="chat-stale")

    assert restored.status == "closed"
    assert restored.messages[0].role == "assistant"
    assert restored.messages[0].status == "error"
    assert restored.messages[0].content == "Previous response was interrupted. Please retry."
    assert "minimax:tool_call" not in str(restored.messages[0].metadata)
    assert "query_stripe_balance" not in str(restored.messages[0].contentParts)


def test_frontend_session_sanitizes_provider_tool_call_markup_on_restore():
    now = datetime.utcnow()
    assistant_message = SimpleNamespace(
        id=uuid4(),
        role="assistant",
        content=(
            'Baseline ready.\nminimax:tool_call<invoke name="query_stripe_balance"></invoke> '
            '<invoke name="query_stripe_charges"><parameter name="limit">50</parameter></invoke> </minimax:tool_call>'
        ),
        sequence_number=1,
        created_at=now,
        json_response={
            "contentParts": [
                {
                    "type": "reasoning",
                    "text": 'minimax:tool_call<invoke name="query_stripe_balance"></invoke>',
                    "streaming": True,
                },
                {
                    "type": "text",
                    "text": (
                        'Baseline ready.\n<minimax:tool_call><invoke name="query_stripe_invoices">'
                        '<parameter name="limit">25</parameter></invoke></minimax:tool_call>'
                    ),
                    "streaming": False,
                },
            ],
            "reasoning": '<minimax:tool_call><invoke name="query_stripe_balance"></invoke></minimax:tool_call>',
        },
        tool_calls=[],
    )
    chat = SimpleNamespace(
        id=uuid4(),
        title="Financial model",
        status="completed",
        error_message=None,
        context_type="finance_chat_stream",
        business_profile_id=None,
        business_operation_id=None,
        business_operation=None,
        communication_session_key="chat-clean",
        model_name=None,
        started_at=now,
        created_at=now,
        completed_at=now,
        messages=[assistant_message],
    )

    restored = _to_frontend_session(chat, session_key="chat-clean")
    message = restored.messages[0]

    assert message.content.strip() == "Baseline ready."
    assert message.reasoning is None
    assert message.contentParts is not None
    assert len(message.contentParts) == 1
    assert message.contentParts[0]["type"] == "text"
    assert message.contentParts[0]["text"].strip() == "Baseline ready."
    assert "minimax:tool_call" not in str(message.metadata)
    assert "query_stripe" not in str(message.metadata)


def test_persist_chat_artifact_by_key_updates_persisted_message():
    user_id = uuid4()
    message_id = uuid4()
    now = datetime.utcnow()
    assistant_message = SimpleNamespace(
        id=message_id,
        role="assistant",
        content=(
            "Main drivers are concentrated in open invoices.\n\n"
            '<antArtifact identifier="generated-artifact" type="application/vnd.stimulir.finance+json" '
            'title="Revenue Dashboard - April 2026">\n{"old":true}\n</antArtifact>'
        ),
        sequence_number=1,
        created_at=now,
        json_response={
            "artifacts": [
                {
                    "identifier": "generated-artifact",
                    "title": "Revenue Dashboard - April 2026",
                    "type": "application/vnd.stimulir.finance+json",
                    "content": '{"old":true}',
                }
            ],
            "contentParts": [
                {
                    "type": "text",
                    "text": (
                        "Main drivers are concentrated in open invoices.\n\n"
                        '<antArtifact identifier="generated-artifact" type="application/vnd.stimulir.finance+json" '
                        'title="Revenue Dashboard - April 2026">\n{"old":true}\n</antArtifact>'
                    ),
                }
            ],
        },
        tool_calls=[],
    )
    chat = SimpleNamespace(
        id=uuid4(),
        title="Revenue session",
        status="completed",
        context_type="finance_chat_stream",
        business_profile_id=None,
        business_operation_id=None,
        business_operation=None,
        communication_session_key=f"{user_id}:chat-artifact-1",
        model_name=None,
        created_at=now,
        completed_at=now,
        messages=[assistant_message],
    )
    fake_db = SimpleNamespace(
        execute=AsyncMock(side_effect=[_Result(scalar=chat)]),
        commit=AsyncMock(),
    )

    app = _build_app(fake_db, user_id)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/chat-sessions/by-key/chat-artifact-1/artifacts",
            json={
                "messageId": str(message_id),
                "artifactId": "finance:revenue-dashboard-april-2026",
                "title": "Revenue Dashboard - April 2026",
                "type": "application/vnd.stimulir.finance+json",
                "content": '{"monthlyBilled":0,"cashCollected":0}',
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["message"]["id"] == str(message_id)
    assert payload["message"]["metadata"]["artifacts"][0]["content"] == '{"monthlyBilled":0,"cashCollected":0}'
    assert '{"monthlyBilled":0,"cashCollected":0}' in payload["message"]["content"]
    fake_db.commit.assert_awaited_once()
