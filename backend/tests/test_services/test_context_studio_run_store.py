from __future__ import annotations

from app.services.context_studio_run_store import (
    ContextStudioTranscriptAccumulator,
    build_internal_chat_session_key,
    derive_context_studio_context_type,
    externalize_chat_session_key,
)


def test_internal_chat_session_key_round_trip() -> None:
    internal = build_internal_chat_session_key(user_id="user-123", session_key="local-42")
    assert internal == "user-123:local-42"
    assert externalize_chat_session_key(user_id="user-123", internal_key=internal) == "local-42"


def test_transcript_accumulator_persists_ordered_parts_and_ext_app_tool_results() -> None:
    accumulator = ContextStudioTranscriptAccumulator()

    accumulator.apply_payload({"type": "runtime_selected", "runtime_lane": "code-runtime", "runtime_label": "code-runtime"})
    accumulator.apply_payload(
        {
            "type": "runtime_checkpoint",
            "checkpoint": {
                "status": "session_ready",
                "session_id": "finance:workspace",
                "chat_mode": "workspace",
                "ops_domain": "finance",
                "cwd": "/workspace/bp123",
            },
        }
    )
    accumulator.apply_payload({"type": "chunk_start", "chunk_id": "c-1", "chunk_type": "prose"})
    accumulator.apply_payload({"type": "content", "content": "Root cause by file.\n"})
    accumulator.apply_payload({"type": "chunk_end", "chunk_id": "c-1"})
    accumulator.apply_payload({"type": "reasoning_delta", "reasoning": "Inspecting transcript render path"})
    accumulator.apply_payload({"type": "reasoning_done"})
    accumulator.apply_payload({"type": "tool_call_start", "tool_call_id": "tc-1", "tool_name": "list_pull_requests", "arguments": {"status": "open"}})
    accumulator.apply_payload(
        {
            "type": "ext_app_cards",
            "capability": "list_pull_requests",
            "invocationId": "inv-123",
            "cards": [
                {
                    "id": "card-1",
                    "component": "integration_connect",
                    "status": "awaiting_external",
                }
            ],
        }
    )
    accumulator.apply_payload(
        {
            "type": "tool_call_result",
            "tool_call_id": "tc-1",
            "tool_name": "list_pull_requests",
            "result": {"success": False, "message": "GitHub not connected"},
            "success": False,
        }
    )
    accumulator.apply_payload({"type": "chunk_start", "chunk_id": "c-2", "chunk_type": "html_widget"})
    accumulator.apply_payload({"type": "content", "content": "<div style=\"padding:12px\">Widget</div>"})
    accumulator.apply_payload({"type": "chunk_end", "chunk_id": "c-2"})
    accumulator.apply_payload(
        {
            "type": "artifact_complete",
            "artifact": {
                "identifier": "analysis-note",
                "title": "Analysis note",
                "type": "text/markdown",
                "content": "Detailed analysis",
            },
        }
    )
    accumulator.apply_payload({"type": "done"})

    payload = accumulator.to_message_payload()
    parts = payload["contentParts"]
    checkpoint = payload["runtimeCheckpoint"]

    assert payload["runtimeLane"] == "code-runtime"
    assert payload["runtimeLabel"] == "code-runtime"
    assert checkpoint["runtimeSessionId"] == "finance:workspace"
    assert checkpoint["status"] == "completed"
    assert checkpoint["chat_mode"] == "workspace"
    assert checkpoint["ops_domain"] == "finance"
    assert checkpoint["cwd"] == "/workspace/bp123"
    assert checkpoint["failedToolCallCount"] == 1
    assert payload["skillName"] is None
    assert [part["type"] for part in parts] == ["text", "reasoning", "tool_call", "widget"]
    assert parts[0]["text"] == "Root cause by file.\n"
    assert parts[1]["text"] == "Inspecting transcript render path"
    assert parts[2]["toolCallId"] == "tc-1"
    assert parts[2]["status"] == "error"
    assert parts[2]["result"]["_invocationId"] == "inv-123"
    assert parts[2]["result"]["_extAppCards"][0]["component"] == "integration_connect"
    assert parts[3]["html"] == "<div style=\"padding:12px\">Widget</div>"

    visible_content = accumulator.build_visible_content()
    assert "Root cause by file." in visible_content
    assert "<antArtifact" in visible_content
    assert "Analysis note" in visible_content


def test_transcript_accumulator_does_not_leave_empty_reasoning_placeholders() -> None:
    accumulator = ContextStudioTranscriptAccumulator()

    accumulator.apply_payload({"type": "reasoning_start"})
    accumulator.apply_payload({"type": "reasoning_done"})
    accumulator.apply_payload({"type": "done"})

    payload = accumulator.to_message_payload()
    assert payload["contentParts"] == []
    assert payload["reasoning"] is None


def test_transcript_accumulator_persists_widget_block_artifacts() -> None:
    accumulator = ContextStudioTranscriptAccumulator()

    accumulator.apply_payload(
        {
            "type": "widget_block",
            "artifact": {
                "identifier": "finance-task-status-apr2026",
                "title": "April 2026 Finance Task Status",
                "type": "text/html",
                "content": "<section>Exportable finance dashboard</section>",
            },
        }
    )
    accumulator.apply_payload({"type": "done"})

    payload = accumulator.to_message_payload()
    assert payload["contentParts"] == [
        {
            "type": "widget",
            "html": "<section>Exportable finance dashboard</section>",
            "streaming": False,
            "widgetId": "finance-task-status-apr2026",
        }
    ]
    assert payload["artifacts"][0]["identifier"] == "finance-task-status-apr2026"

    visible_content = accumulator.build_visible_content()
    assert "<antArtifact" in visible_content
    assert "April 2026 Finance Task Status" in visible_content
    assert "Exportable finance dashboard" in visible_content


def test_transcript_accumulator_builds_pending_checkpoint_states() -> None:
    accumulator = ContextStudioTranscriptAccumulator()

    accumulator.apply_payload({"type": "runtime_selected", "runtime_lane": "code-runtime", "runtime_label": "code-runtime"})
    accumulator.apply_payload(
        {
            "type": "agent_input_request",
            "data": {
                "request_id": "req-123",
                "message": "Attach the CSV before I continue.",
            },
        }
    )

    checkpoint = accumulator.to_message_payload()["runtimeCheckpoint"]
    assert checkpoint["status"] == "awaiting_input"
    assert checkpoint["requestId"] == "req-123"
    assert checkpoint["requestMessage"] == "Attach the CSV before I continue."

    accumulator.apply_payload(
        {
            "type": "ext_app_cards",
            "capability": "approve_finance_report",
            "invocationId": "inv-123",
            "cards": [
                {
                    "type": "pending_confirmation",
                    "id": "card-1",
                    "title": "Approve close report",
                    "summary": "Confirm before publishing.",
                }
            ],
        }
    )
    checkpoint = accumulator.to_message_payload()["runtimeCheckpoint"]
    assert checkpoint["status"] == "awaiting_input"

    accumulator.apply_payload({"type": "agent_input_resolved", "data": {"request_id": "req-123"}})
    checkpoint = accumulator.to_message_payload()["runtimeCheckpoint"]
    assert checkpoint["status"] == "pending_confirmation"
    assert checkpoint["pendingConfirmation"]["invocationId"] == "inv-123"
    assert checkpoint["pendingConfirmation"]["capability"] == "approve_finance_report"


def test_derive_context_studio_context_type_is_domain_specific_for_workspace_chat() -> None:
    assert derive_context_studio_context_type(domain="finance", context={"chat_mode": "workspace"}) == "finance_workspace_chat"
    assert derive_context_studio_context_type(domain="growth", context={"chatMode": "workspace"}) == "growth_workspace_chat"
    assert derive_context_studio_context_type(domain="engineering", context={"chat_mode": "ops"}) == "engineering_chat_stream"
