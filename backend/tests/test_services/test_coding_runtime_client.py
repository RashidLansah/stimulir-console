import pytest

from app.services.coding_runtime_client import CodingRuntimeClient, CodingRuntimeClientError
from app.services.coding_runtime_contract import (
    CodingRuntimeMessageRequest,
    CodingRuntimePermissionReply,
    CodingRuntimeSessionRequest,
)


def test_parse_sse_payload_ignores_done_and_blank_lines():
    assert CodingRuntimeClient._parse_sse_payload("") is None
    assert CodingRuntimeClient._parse_sse_payload("data: [DONE]") is None
    assert CodingRuntimeClient._parse_sse_payload("event: ping") is None


def test_parse_sse_payload_decodes_json_object():
    payload = CodingRuntimeClient._parse_sse_payload('data: {"type":"item.delta","data":{"delta":"OK"}}')

    assert payload == {"type": "item.delta", "data": {"delta": "OK"}}


def test_parse_sse_payload_rejects_non_object_json():
    with pytest.raises(CodingRuntimeClientError):
        CodingRuntimeClient._parse_sse_payload("data: []")


def test_session_request_serializes_coding_intent_into_metadata():
    request = CodingRuntimeSessionRequest(
        session_id="chat-1",
        chat_mode="workspace",
        ops_domain="engineering",
        cwd="/workspace",
        user_id="user-1",
        business_profile_id="bp-1",
        coding_intent="root_cause_analysis",
        metadata={"profileName": "Acme"},
    )

    payload = request.to_payload()

    assert payload["sessionId"] == "chat-1"
    assert payload["chatMode"] == "workspace"
    assert payload["metadata"]["profileName"] == "Acme"
    assert payload["metadata"]["codingIntent"] == "root_cause_analysis"


def test_message_and_permission_payloads_match_contract():
    message = CodingRuntimeMessageRequest(
        message="Inspect the repo root",
        system_prompt="assembled system",
        metadata={"chatMode": "workspace"},
    )
    reply = CodingRuntimePermissionReply(
        decision="allow",
        updated_input={"cmd": "npm test"},
    )

    assert message.to_payload() == {
        "message": "Inspect the repo root",
        "systemPrompt": "assembled system",
        "metadata": {"chatMode": "workspace"},
    }
    assert reply.to_payload() == {
        "decision": "allow",
        "updatedInput": {"cmd": "npm test"},
    }


@pytest.mark.asyncio
async def test_stream_events_passes_offset_query(monkeypatch):
    captured: dict[str, object] = {}

    class _FakeResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def aiter_lines(self):
            yield 'data: {"type":"turn.started","data":{}}'

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            return None

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, method, url, *, headers=None, params=None):
            captured["method"] = method
            captured["url"] = url
            captured["params"] = params
            return _FakeResponse()

    monkeypatch.setattr(
        "app.services.coding_runtime_client.httpx.AsyncClient",
        _FakeAsyncClient,
    )

    client = CodingRuntimeClient(base_url="http://runtime.test")
    events = []
    async for event in client.stream_events("session-1", offset=7):
        events.append(event)

    assert captured["method"] == "GET"
    assert captured["url"] == "http://runtime.test/v1/sessions/session-1/events/sse"
    assert captured["params"] == {"offset": 7}
    assert events == [{"type": "turn.started", "data": {}}]
