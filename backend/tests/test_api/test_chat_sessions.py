from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import chat_sessions
from app.api.v1.chat_sessions import _frontend_session_belongs_to_user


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
