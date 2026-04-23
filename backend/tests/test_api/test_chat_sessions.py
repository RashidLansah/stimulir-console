from types import SimpleNamespace
from uuid import UUID

from app.api.v1.chat_sessions import _frontend_session_belongs_to_user


OWNER_ID = UUID("11111111-1111-1111-1111-111111111111")
OTHER_ID = UUID("22222222-2222-2222-2222-222222222222")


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
