from app.services.llm_runtime.events import (
    CanonicalEventType,
    CanonicalStreamEvent,
    from_legacy_inference_chunk,
    redact_reasoning_text,
    to_legacy_stream_chunk,
)
from app.services.llm_runtime.vercel_bridge import VercelBridgeAdapter


def test_reasoning_redaction_masks_bearer_and_keys():
    text = "Authorization: Bearer secret-token api_key=abc123456789 token=abcdefgh"
    redacted = redact_reasoning_text(text)
    assert "secret-token" not in redacted
    assert "abc123456789" not in redacted
    assert "abcdefgh" not in redacted
    assert "[REDACTED]" in redacted


def test_from_legacy_reasoning_chunk_maps_to_canonical():
    event = from_legacy_inference_chunk(
        {
            "type": "content",
            "content_kind": "reasoning",
            "content": "step-by-step",
        }
    )
    assert event is not None
    assert event.type == CanonicalEventType.REASONING_DELTA
    assert event.reasoning == "step-by-step"


def test_to_legacy_stream_chunk_maps_phase_and_tool_events():
    phase_chunk = to_legacy_stream_chunk(
        CanonicalStreamEvent(type=CanonicalEventType.PHASE, phase="analyzing")
    )
    assert phase_chunk == {"type": "phase", "phase": "analyzing"}

    tool_chunk = to_legacy_stream_chunk(
        CanonicalStreamEvent(
            type=CanonicalEventType.TOOL_START,
            tool_name="notion.search",
            tool_call_id="tool-1",
            meta={"arguments": {"query": "close checklist"}},
        )
    )
    assert tool_chunk["type"] == "tool_call_start"
    assert tool_chunk["tool_name"] == "notion.search"
    assert tool_chunk["tool_call_id"] == "tool-1"
    assert tool_chunk["arguments"] == {"query": "close checklist"}


def test_vercel_bridge_maps_reasoning_and_artifact():
    reasoning_payload = VercelBridgeAdapter.to_vercel_chunk(
        CanonicalStreamEvent(type=CanonicalEventType.REASONING_DELTA, reasoning="checking totals")
    )
    assert reasoning_payload == {"type": "reasoning-delta", "delta": "checking totals"}

    artifact_payload = VercelBridgeAdapter.to_existing_sse(
        CanonicalStreamEvent(
            type=CanonicalEventType.ARTIFACT,
            artifact={"type": "text/markdown", "title": "Summary", "content": "Body"},
        )
    )
    assert artifact_payload["type"] == "artifact_complete"
    assert artifact_payload["artifact"]["title"] == "Summary"
