"""Unit tests for finance chat helpers."""

from app.api.v1.finance_chat import (
    _artifact_required,
    _build_trace_kwargs,
    _fallback_artifact,
    _parse_artifacts_from_text,
    _preferred_artifact_type,
    _strip_artifact_markup_for_stream,
)


def test_parse_artifacts_from_text_extracts_artifact_payload():
    content = (
        'Intro text\n'
        '<antArtifact identifier="m-close" title="Month Close" type="text/markdown"># Close\nSummary</antArtifact>'
    )
    artifacts = _parse_artifacts_from_text(content)
    assert len(artifacts) == 1
    artifact = artifacts[0]
    assert artifact["identifier"] == "m-close"
    assert artifact["title"] == "Month Close"
    assert artifact["type"] == "text/markdown"
    assert "# Close" in artifact["content"]


def test_build_trace_kwargs_maps_finance_ops_domain_and_defaults():
    kwargs = _build_trace_kwargs(
        {
            "domain": "finance_ops",
            "operation_type": "reporting",
            "thread_type": "month_workspace",
            "month_key": "2026-02",
            "mode_context": "list",
            "task_id": "not-a-uuid",
        },
        {"id": "not-a-uuid"},
    )

    assert kwargs["business_operation_domain"] == "finance_accounting"
    assert kwargs["business_operation_type"] == "reporting"
    assert kwargs["business_operation_thread_type"] == "month_workspace"
    assert kwargs["business_operation_month_key"] == "2026-02"
    assert kwargs["business_operation_mode_context"] == "list"
    assert kwargs["task_id"] is None
    assert kwargs["created_by"] is None


def test_artifact_required_for_mandatory_operations():
    required = _artifact_required({"operation_type": "reporting"}, "quick answer")
    assert required is True


def test_artifact_required_general_heuristic_for_substantial_prompt():
    required = _artifact_required({}, "Generate a board update summary and plan")
    assert required is True


def test_parse_artifacts_handles_ant_artifact_content_wrapper():
    content = "<antArtifactContent>## Revenue\nAll good</antArtifactContent>"
    artifacts = _parse_artifacts_from_text(content)
    assert len(artifacts) == 1
    assert artifacts[0]["type"] == "text/markdown"
    assert "antArtifactContent" not in artifacts[0]["content"]


def test_fallback_artifact_is_canonical_markdown():
    artifact = _fallback_artifact({"month_key": "2025-12", "operation_type": "month_end_close"}, "Plain response")
    assert artifact["identifier"]
    assert artifact["type"] == "text/markdown"
    assert "2025-12" in artifact["title"]
    assert "Plain response" in artifact["content"]


def test_preferred_artifact_type_uses_html_for_chart_requests():
    preferred = _preferred_artifact_type({}, "Analyze all attached tasks and provide a stacked priority chart dashboard")
    assert preferred == "text/html"


def test_preferred_artifact_type_uses_context_visualization_flag():
    preferred = _preferred_artifact_type({"visualization_required": True}, "Quick recap only")
    assert preferred == "text/html"


def test_fallback_artifact_can_render_html_when_preferred():
    artifact = _fallback_artifact(
        {"month_key": "2025-12", "operation_type": "reporting"},
        "Plain response",
        preferred_type="text/html",
    )
    assert artifact["type"] == "text/html"
    assert "<section" in artifact["content"]


def test_strip_artifact_markup_for_stream_removes_artifact_blocks():
    content = "Intro\n<antArtifact identifier=\"a\" type=\"text/markdown\"># report</antArtifact>\nTail"
    visible = _strip_artifact_markup_for_stream(content)
    assert "antArtifact" not in visible
    assert "Intro" in visible
    assert "Tail" in visible
