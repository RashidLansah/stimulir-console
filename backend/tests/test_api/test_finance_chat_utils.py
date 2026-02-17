"""Unit tests for finance chat helpers."""

import app.services.context_studio_artifacts as csa

from app.api.v1.finance_chat import (
    _artifact_is_valid,
    _artifact_required,
    _build_artifact_only_chat_summary,
    _build_fallback_session_summary,
    _build_trace_kwargs,
    _clean_artifact_body,
    _fallback_artifact,
    _parse_artifacts_from_text,
    _preferred_artifact_type,
    _strip_artifact_markup_for_stream,
)
from app.services.context_studio_artifacts import (
    looks_like_html_style_fragment,
    strip_meta_lines,
    truncate_visible_at_first_angle_bracket,
    wrap_bare_html_as_artifact,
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


def test_parse_artifacts_from_text_extracts_unclosed_artifact_payload():
    content = (
        'Intro text\n'
        '<antArtifact identifier="m-close" title="Month Close" type="text/html">'
        "<section><h1>Hello</h1></section>"
    )
    artifacts = _parse_artifacts_from_text(content)
    assert len(artifacts) == 1
    artifact = artifacts[0]
    assert artifact["identifier"] == "m-close"
    assert artifact["title"] == "Month Close"
    assert artifact["type"] == "text/html"
    assert "<section" in artifact["content"]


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


def test_artifact_not_required_for_quick_answer_even_in_reporting_context():
    required = _artifact_required({"operation_type": "reporting"}, "quick answer")
    assert required is False


def test_artifact_not_required_for_trivial_chat_in_reporting_context():
    required = _artifact_required({"operation_type": "reporting"}, "Hi there")
    assert required is False


def test_artifact_required_when_multiple_tasks_attached():
    required = _artifact_required({"task_ids": ["a", "b", "c"]}, "quick answer")
    assert required is True


def test_artifact_not_required_for_trivial_chat_even_with_tasks_attached():
    required = _artifact_required({"task_ids": ["a", "b", "c"]}, "Hi there")
    assert required is False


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


def test_stream_visible_text_never_leaks_angle_bracket_when_artifact_required():
    accumulated = "Summary line\\n<div style='color:red'>Oops</div>"
    visible = _strip_artifact_markup_for_stream(accumulated)
    safe = truncate_visible_at_first_angle_bracket(visible)
    assert "<" not in safe
    assert "Summary line" in safe


def test_strip_meta_lines_removes_contract_regurgitation():
    text = "The user wants me to do X\nI need to:\n1. First provide\n2. Then provide\n\nAll good."
    stripped = strip_meta_lines(text)
    assert "The user wants me" not in stripped
    assert "I need to" not in stripped
    assert "First provide" not in stripped
    assert "All good." in stripped


def test_strip_meta_lines_does_not_strip_normal_line():
    assert csa._META_LINE_PREFIX_RE.search("All good.") is None
    assert csa._META_LINE_CONTAINS_RE.search("All good.") is None
    assert strip_meta_lines("All good.") == "All good."


def test_looks_like_html_style_fragment_catches_css_but_not_finance_margin():
    assert looks_like_html_style_fragment('0 10px;font-size:22px">Finance Ops') is True
    assert looks_like_html_style_fragment("Margin: 10%") is False


def test_strip_artifact_markup_redacts_uuid_to_short_ref():
    raw = "Task 45a71d6d-54cc-4fca-a3c6-44df4de95eb6 is blocked"
    cleaned = _strip_artifact_markup_for_stream(raw)
    assert "45a71d6d-54cc-4fca-a3c6-44df4de95eb6" not in cleaned
    assert "45a71d6d" in cleaned


def test_deterministic_fallback_artifact_never_includes_full_uuid():
    artifact = csa.build_deterministic_task_fallback_artifact(
        context={"month_key": "2026-02", "operation_type": "reporting"},
        tasks=[
            {
                "id": "45a71d6d-54cc-4fca-a3c6-44df4de95eb6",
                "ref": "45a71d6d",
                "summary": "Anthropic reconciliation",
                "status": "failed",
                "type": "reconciliation",
            }
        ],
        preferred_type="text/html",
        source_text="note mentions 45a71d6d-54cc-4fca-a3c6-44df4de95eb6",
    )
    assert csa._UUID_RE.search(artifact.get("content") or "") is None


def test_bare_html_is_salvaged_into_artifact_without_wrapper():
    content = "Summary first\\n<section><h1>Hello</h1></section>"
    chat_part, artifact = wrap_bare_html_as_artifact(content, title="Test Artifact", preferred_type="text/html")
    assert "Summary first" in chat_part
    assert artifact["type"] == "text/html"
    assert "<section" in artifact["content"]


def test_deterministic_fallback_artifact_avoids_meta_notes():
    artifact = _fallback_artifact(
        {"month_key": "2026-02", "operation_type": "reporting"},
        "The user wants me to do things. Looking at the data:",
        preferred_type="text/html",
        pinned_tasks=[
            {"id": "1", "summary": "Task A", "status": "failed", "type": "reconciliation", "amount": 100.0, "currency": "GBP", "confidence": 0.8},
            {"id": "2", "summary": "Task B", "status": "needs_context", "type": "bookkeeping", "amount": 10.0, "currency": "GBP", "confidence": 0.2},
        ],
    )
    assert artifact["type"] == "text/html"
    assert "Priority stack" in artifact["content"]
    assert "The user wants me" not in artifact["content"]


def test_strip_artifact_markup_for_stream_removes_artifact_blocks():
    content = "Intro\n<antArtifact identifier=\"a\" type=\"text/markdown\"># report</antArtifact>\nTail"
    visible = _strip_artifact_markup_for_stream(content)
    assert "antArtifact" not in visible
    assert "Intro" in visible
    assert "Tail" in visible


def test_strip_artifact_markup_for_stream_removes_partial_prefixes():
    prefixes = ["<", "<a", "<an", "<ant", "<antA", "</", "</a", "</an", "</ant", "</antA"]
    for prefix in prefixes:
        content = f"Working...\n{prefix}"
        visible = _strip_artifact_markup_for_stream(content)
        assert visible.strip() == "Working..."


def test_clean_artifact_body_strips_code_fences_and_cdata():
    raw = "```html\n<![CDATA[<section><h1>Hi</h1></section>]]>\n```"
    cleaned = _clean_artifact_body(raw)
    assert cleaned == "<section><h1>Hi</h1></section>"


def test_artifact_is_valid_detects_markdown_in_html_and_html_in_markdown():
    ok, _reason = _artifact_is_valid("text/html", "<section><h1>Ok</h1></section>")
    assert ok is True

    ok, _reason = _artifact_is_valid("text/html", "## Not HTML")
    assert ok is False

    ok, _reason = _artifact_is_valid("text/markdown", "Plain markdown text")
    assert ok is True

    ok, _reason = _artifact_is_valid("text/markdown", "<div>oops</div>")
    assert ok is False


def test_build_fallback_session_summary_enforces_constraints():
    summary = _build_fallback_session_summary(
        "Analyze these attached tasks and give me a month end close summary with key risks and actions",
        "<antArtifact identifier=\"x\" type=\"text/html\" title=\"T\"><section>Body</section></antArtifact>",
        {"month_key": "2026-02", "operation_type": "month_end_close"},
    )
    assert summary["title"]
    assert len(summary["title"]) <= 50
    assert summary["summary"]
    assert len(summary["summary"]) <= 180
    assert "\n" not in summary["summary"]


def test_build_artifact_only_chat_summary_is_meaningful_and_non_generic():
    text = _build_artifact_only_chat_summary(
        "Give me a report on completed tasks",
        {"title": "Completed Tasks Report", "type": "text/markdown"},
        {"month_key": "2026-02", "task_ids": ["a", "b", "c"]},
    )
    assert "Generated an artifact" not in text
    assert "Completed Tasks Report" in text
    assert "attached tasks" in text
