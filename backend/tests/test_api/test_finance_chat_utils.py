"""Unit tests for finance chat helpers."""

import app.services.context_studio_artifacts as csa

from app.api.v1.finance_chat import (
    ChatMessage,
    _artifact_is_valid,
    _artifact_generation_validity,
    _artifact_required,
    _build_artifact_only_chat_summary,
    _build_grid_artifact_retry_suffix,
    _build_user_prompt_context_from_messages,
    _financial_modeling_setup_contract,
    _build_structured_finance_chat_commentary,
    _build_trace_kwargs,
    _clean_artifact_body,
    _normalize_finance_required_signals,
    _parse_artifacts_from_text,
    _preferred_artifact_type,
    _should_retry_grid_artifact_generation,
    _strip_artifact_markup_for_stream,
)
from app.services.context_studio_artifacts import (
    looks_like_html_style_fragment,
    strip_meta_lines,
    truncate_visible_at_first_angle_bracket,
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


def test_financial_model_followup_assumptions_require_workbook_after_start_fresh_selection():
    policy_context = _build_user_prompt_context_from_messages(
        [
            ChatMessage(role="user", content="can we work on financial model for Stimulir"),
            ChatMessage(role="assistant", content="Use existing baseline or Start fresh"),
            ChatMessage(
                role="user",
                content=(
                    "Start fresh financial model. Do not use existing revenue or accounting "
                    "transactions as the baseline."
                ),
            ),
        ]
    )
    assumptions = (
        "Stimulir 24-month projection assumptions:\n"
        "Revenue grows 8% per month from GBP 50k MRR, gross margin is 72%, "
        "headcount grows from 5 to 10, average salary is GBP 80k, marketing is "
        "10% of revenue, fixed costs are GBP 8k, starting cash is GBP 150k, "
        "with bull 12% upside and bear 10% downside scenarios."
    )

    assert _artifact_required({}, assumptions, policy_context) is True
    assert _preferred_artifact_type({}, assumptions, policy_context) == csa.WORKBOOK_ARTIFACT_TYPE

    contract = _financial_modeling_setup_contract(assumptions, policy_context)
    assert "do not generate a workbook artifact in this turn" not in contract
    assert "run_choreo_financial_model_workbook" in contract


def test_financial_model_start_fresh_selection_alone_does_not_require_workbook():
    policy_context = _build_user_prompt_context_from_messages(
        [
            ChatMessage(role="user", content="can we work on financial model for Stimulir"),
            ChatMessage(role="assistant", content="Use existing baseline or Start fresh"),
        ]
    )
    prompt = "Start fresh - build without using connected finance data"

    assert _artifact_required({}, prompt, policy_context) is False
    assert _preferred_artifact_type({}, prompt, policy_context) == "text/markdown"
    contract = _financial_modeling_setup_contract(prompt, policy_context)
    assert "Baseline selection alone is not enough" in contract
    assert "If any material assumption is missing" in contract


def test_financial_model_bull_bear_names_without_values_do_not_require_workbook():
    policy_context = _build_user_prompt_context_from_messages(
        [
            ChatMessage(role="user", content="can we work on financial model for Stimulir"),
            ChatMessage(role="assistant", content="Use existing baseline or Start fresh"),
            ChatMessage(role="user", content="Start fresh financial model."),
        ]
    )
    prompt = (
        "Build a 24-month GBP workbook. M12 revenue target £31k, M18 £47k, M24 £63k, "
        "cash £36k, gross margin 75%, raise £3.5m in month 6, OpEx £6.6k, "
        "and include Base, Bull, Bear scenarios."
    )

    assert _artifact_required({}, prompt, policy_context) is False
    assert _preferred_artifact_type({}, prompt, policy_context) == "text/markdown"


def test_financial_model_policy_context_ignores_assistant_widget_options():
    full_prompt_context = _build_user_prompt_context_from_messages(
        [
            ChatMessage(role="user", content="can we work on financial model for Stimulir"),
            ChatMessage(
                role="assistant",
                content="<button>Use existing baseline</button><button>Start fresh</button>",
            ),
        ]
    )

    assert "Start fresh" not in full_prompt_context
    assert _artifact_required({}, "What should I pick?", full_prompt_context) is False
    assert _preferred_artifact_type({}, "What should I pick?", full_prompt_context) == "text/markdown"


def test_artifact_not_required_for_trivial_chat_in_reporting_context():
    required = _artifact_required({"operation_type": "reporting"}, "Hi there")
    assert required is False


def test_artifact_not_required_by_task_count_only():
    required = _artifact_required({"task_ids": ["a", "b", "c"]}, "quick answer")
    assert required is False


def test_artifact_not_required_for_trivial_chat_even_with_tasks_attached():
    required = _artifact_required({"task_ids": ["a", "b", "c"]}, "Hi there")
    assert required is False


def test_artifact_required_for_structured_summary_when_tasks_attached():
    required = _artifact_required({"task_ids": ["a", "b", "c"]}, "Summarize and rank these tasks")
    assert required is True


def test_artifact_required_general_heuristic_for_substantial_prompt():
    required = _artifact_required({}, "Generate a board update summary and plan")
    assert required is True


def test_artifact_not_required_for_exploratory_visual_report_question():
    required = _artifact_required(
        {"task_ids": ["a", "b", "c"]},
        "What about visualising and generating a report on the above?",
    )
    assert required is False


def test_parse_artifacts_handles_ant_artifact_content_wrapper():
    content = "<antArtifactContent>## Revenue\nAll good</antArtifactContent>"
    artifacts = _parse_artifacts_from_text(content)
    assert len(artifacts) == 1
    assert artifacts[0]["type"] == "text/markdown"
    assert "antArtifactContent" not in artifacts[0]["content"]


def test_parse_artifacts_repairs_collapsed_markdown_table_rows():
    content = (
        '<antArtifact identifier="m-close" title="Month Close" type="text/markdown">'
        '| Priority | Task | Status | Amount |- ----- | ---- | ------ | ------ |'
        '| P1 | Anthropic duplicate #1 | pending | £90.00 |'
        '| P2 | Supabase | needs_context | £18.56 |'
        "</antArtifact>"
    )
    artifacts = _parse_artifacts_from_text(content)
    assert len(artifacts) == 1
    body = artifacts[0]["content"]
    assert "| Priority | Task | Status | Amount |" in body
    assert "| --- | --- | --- | --- |" in body
    assert "| P1 | Anthropic duplicate #1 | pending | £90.00 |" in body
    assert "| P2 | Supabase | needs_context | £18.56 |" in body


def test_parse_artifacts_repairs_short_separator_rows():
    content = (
        '<antArtifact identifier="m-close" title="Month Close" type="text/markdown">'
        "Task Stack\n"
        "| Priority | Task | Status | Type | Amount | -----------|-----|------|-----|"
        "| P2 | Supabase - GBP 18.56 | needs_context | bookkeeping | GBP 18.56 |"
        "| P3 | Apple (LinkedIn Premium) - GBP 49.99 | pending | reconciliation | GBP 49.99 |"
        "</antArtifact>"
    )
    artifacts = _parse_artifacts_from_text(content)
    assert len(artifacts) == 1
    body = artifacts[0]["content"]
    assert "| Priority | Task | Status | Type | Amount |" in body
    assert "| --- | --- | --- | --- | --- |" in body
    assert "| P2 | Supabase - GBP 18.56 | needs_context | bookkeeping | GBP 18.56 |" in body
    assert "| P3 | Apple (LinkedIn Premium) - GBP 49.99 | pending | reconciliation | GBP 49.99 |" in body


def test_parse_artifacts_repairs_multiline_rows_missing_leading_pipe():
    content = (
        '<antArtifact identifier="m-close" title="Month Close" type="text/markdown">'
        "| Metric | Value |\n"
        "|--------|-------|\n"
        " Total transactions | 5 |\n"
        " Gross exposure | £267.11 |\n"
        "| Approved | 1 (£18.56) |\n"
        "</antArtifact>"
    )
    artifacts = _parse_artifacts_from_text(content)
    assert len(artifacts) == 1
    body = artifacts[0]["content"]
    assert "| Metric | Value |" in body
    assert "| --- | --- |" in body
    assert "| Total transactions | 5 |" in body
    assert "| Gross exposure | £267.11 |" in body
    assert "| Approved | 1 (£18.56) |" in body


def test_normalize_artifact_preserves_generated_grid_capabilities():
    artifact = csa.normalize_artifact(
        {
            "title": "Revenue Dashboard",
            "type": "application/vnd.stimulir.grid+json",
            "content": '{"type":"application/vnd.stimulir.grid+json","schema_version":"1.0.0","grid_id":"revenue-grid","capabilities":{"editable":false},"model":{"kind":"record","columns":[{"id":"metric","label":"Metric"}],"rows":[{"row_id":"row-1","metric":"MRR"}]}}',
        }
    )

    payload = csa.json.loads(artifact["content"])
    assert payload["capabilities"]["editable"] is False


def test_normalize_artifact_preserves_explicit_read_only_grid_request():
    artifact = csa.normalize_artifact(
        {
            "title": "Locked Revenue Dashboard",
            "type": "application/vnd.stimulir.grid+json",
            "content": '{"type":"application/vnd.stimulir.grid+json","schema_version":"1.0.0","grid_id":"revenue-grid","read_only":true,"capabilities":{"editable":false},"model":{"kind":"record","columns":[{"id":"metric","label":"Metric"}],"rows":[{"row_id":"row-1","metric":"MRR"}]}}',
        }
    )

    payload = csa.json.loads(artifact["content"])
    assert payload["capabilities"]["editable"] is False


def test_grid_artifact_contract_calls_for_object_columns_and_editable_grid():
    contract = csa.build_grid_artifact_authoring_contract("finance operational")

    assert 'columns` MUST be an array of objects' in contract
    assert 'Never use a string array like `["Metric", "Value"]`' in contract
    assert '`capabilities.editable = true`' in contract


def test_artifact_is_valid_rejects_record_grid_with_string_columns():
    ok, reason = csa.artifact_is_valid(
        "application/vnd.stimulir.grid+json",
        '{"type":"application/vnd.stimulir.grid+json","schema_version":"1.0","grid_id":"revenue","model":{"kind":"record","columns":["Metric","Value"],"rows":[{"metric":"MRR","value":42}]}}',
    )

    assert ok is False
    assert reason == "invalid_columns_shape"


def test_artifact_is_valid_rejects_sheet_grid_without_explicit_columns():
    ok, reason = csa.artifact_is_valid(
        "application/vnd.stimulir.grid+json",
        '{"type":"application/vnd.stimulir.grid+json","schema_version":"1.0","grid_id":"sheet","model":{"kind":"sheet","rows":[{"metric":"MRR"}]}}',
    )

    assert ok is False
    assert reason == "missing_fields:columns"


def test_artifact_is_valid_rejects_placeholder_separator_rows():
    ok, reason = csa.artifact_is_valid(
        "application/vnd.stimulir.grid+json",
        '{"type":"application/vnd.stimulir.grid+json","schema_version":"1.0","grid_id":"revenue","model":{"kind":"record","columns":[{"id":"metric","label":"Metric","type":"string"},{"id":"value","label":"Value","type":"string"},{"id":"trend","label":"Trend","type":"string"},{"id":"notes","label":"Notes","type":"string"}],"rows":[{"metric":"Monthly Billed","value":"GBP 29,542.21","trend":"up","notes":"Mar billed revenue"},{"metric":",","value":",","trend":",","notes":""}]}}',
    )

    assert ok is False
    assert reason == "placeholder_rows"


def test_artifact_is_valid_rejects_mixed_summary_and_detail_rows_without_section_column():
    ok, reason = csa.artifact_is_valid(
        "application/vnd.stimulir.grid+json",
        '{"type":"application/vnd.stimulir.grid+json","schema_version":"1.0","grid_id":"revenue","model":{"kind":"record","columns":[{"id":"metric","label":"Metric","type":"string"},{"id":"value","label":"Value","type":"string"},{"id":"trend","label":"Trend","type":"string"},{"id":"notes","label":"Notes","type":"string"}],"rows":[{"metric":"Monthly Billed","value":"GBP 29,542.21","trend":"up","notes":"Mar billed revenue"},{"metric":"Prosperia Ltd","value":"GBP 1,364.40","trend":"open","notes":"Due 15 Mar"}]}}',
    )

    assert ok is False
    assert reason == "missing_fields:section_column"


def test_grid_retry_helpers_target_truncation_and_schema_failures():
    assert _should_retry_grid_artifact_generation("invalid_json", csa.GRID_ARTIFACT_TYPE) is True
    assert _should_retry_grid_artifact_generation("placeholder_rows", csa.GRID_ARTIFACT_TYPE) is True
    assert _should_retry_grid_artifact_generation("missing_fields:workbook_id", csa.WORKBOOK_ARTIFACT_TYPE) is True
    assert _should_retry_grid_artifact_generation("missing_fields:capabilities", csa.WORKBOOK_ARTIFACT_TYPE) is True
    assert _should_retry_grid_artifact_generation("invalid_sheets_shape", csa.WORKBOOK_ARTIFACT_TYPE) is True
    assert _should_retry_grid_artifact_generation("invalid_json", "text/markdown") is False

    suffix = _build_grid_artifact_retry_suffix("invalid_json")
    assert "Validation failure: invalid_json." in suffix
    assert "Close the root JSON object completely" in suffix
    workbook_suffix = _build_grid_artifact_retry_suffix("missing_fields:workbook_id", csa.WORKBOOK_ARTIFACT_TYPE)
    assert "spreadsheet workbook artifact" in workbook_suffix
    assert "application/vnd.stimulir.workbook+json" in workbook_suffix


def test_artifact_generation_validity_rejects_read_only_grid_for_interactive_flow():
    ok, reason = _artifact_generation_validity(
        csa.GRID_ARTIFACT_TYPE,
        '{"type":"application/vnd.stimulir.grid+json","schema_version":"1.0","grid_id":"revenue-dashboard","model":{"kind":"record","columns":[{"id":"section","label":"Section","type":"string"},{"id":"metric","label":"Metric","type":"string"}],"rows":[{"section":"Summary","metric":"Monthly Billed"}]},"capabilities":{"editable":false,"sortable":true,"filterable":true}}',
        preferred_artifact_type=csa.GRID_ARTIFACT_TYPE,
    )

    assert ok is False
    assert reason == "editable_false"


def test_artifact_generation_validity_requires_financial_model_workbook_sheets():
    ok, reason = _artifact_generation_validity(
        csa.WORKBOOK_ARTIFACT_TYPE,
        '{"type":"application/vnd.stimulir.workbook+json","schema_version":"1.0","workbook_id":"financial-model","model":{"kind":"record","columns":[{"id":"metric","label":"Metric","type":"string"},{"id":"value","label":"Value","type":"number"}],"rows":[{"metric":"Revenue","value":1000}]},"capabilities":{"editable":true,"formulas":true}}',
        preferred_artifact_type=csa.WORKBOOK_ARTIFACT_TYPE,
        require_financial_workbook=True,
    )

    assert ok is False
    assert reason == "invalid_kind:workbook"


def test_artifact_generation_validity_requires_workbook_capabilities_and_sheet_rows():
    ok, reason = _artifact_generation_validity(
        csa.WORKBOOK_ARTIFACT_TYPE,
        '{"type":"application/vnd.stimulir.workbook+json","schema_version":"1.0","workbook_id":"financial-model","model":{"kind":"sheet","sheets":[{"id":"assumptions","name":"Assumptions","columns":[{"key":"A","header":"Driver"}]}]}}',
        preferred_artifact_type=csa.WORKBOOK_ARTIFACT_TYPE,
        require_financial_workbook=True,
    )

    assert ok is False
    assert reason == "missing_fields:capabilities"

    ok, reason = _artifact_generation_validity(
        csa.WORKBOOK_ARTIFACT_TYPE,
        '{"type":"application/vnd.stimulir.workbook+json","schema_version":"1.0","workbook_id":"financial-model","model":{"kind":"sheet","sheets":[{"id":"assumptions","name":"Assumptions","columns":[{"key":"A","header":"Driver"}]}]},"capabilities":{"editable":true,"formulas":true}}',
        preferred_artifact_type=csa.WORKBOOK_ARTIFACT_TYPE,
        require_financial_workbook=True,
    )

    assert ok is False
    assert reason == "missing_fields:rows"


def test_artifact_generation_validity_requires_financial_model_cross_sheet_formulas():
    ok, reason = _artifact_generation_validity(
        csa.WORKBOOK_ARTIFACT_TYPE,
        '{"type":"application/vnd.stimulir.workbook+json","schema_version":"1.0","workbook_id":"financial-model","model":{"kind":"sheet","sheets":[{"id":"assumptions","name":"Assumptions","columns":[{"key":"A","header":"Driver"}],"rows":[{"cells":{"A":{"value":"Growth"}}}]},{"id":"fs_month","name":"FS-Month","columns":[{"key":"A","header":"Metric"}],"rows":[{"cells":{"A":{"value":"Revenue"}}}]}]},"capabilities":{"editable":true,"formulas":true}}',
        preferred_artifact_type=csa.WORKBOOK_ARTIFACT_TYPE,
        require_financial_workbook=True,
    )

    assert ok is False
    assert reason == "missing_fields:cross_sheet_formulas"


def test_artifact_generation_validity_accepts_financial_model_workbook_sheets():
    ok, reason = _artifact_generation_validity(
        csa.WORKBOOK_ARTIFACT_TYPE,
        '{"type":"application/vnd.stimulir.workbook+json","schema_version":"1.0","workbook_id":"financial-model","model":{"kind":"sheet","sheets":[{"id":"assumptions","name":"Assumptions","columns":[{"key":"A","header":"Driver"},{"key":"B","header":"Value","type":"number"}],"rows":[{"cells":{"A":{"value":"Growth"},"B":{"value":0.08}}}]},{"id":"fs_month","name":"FS-Month","columns":[{"key":"A","header":"Metric"},{"key":"B","header":"Apr 2026","type":"currency"}],"rows":[{"cells":{"A":{"value":"Revenue"},"B":{"value":10800,"formula":"=Revenue!B12*(1+Assumptions!B2)","format":"currency"}}}]}]},"capabilities":{"editable":true,"formulas":true}}',
        preferred_artifact_type=csa.WORKBOOK_ARTIFACT_TYPE,
        require_financial_workbook=True,
    )

    assert ok is True
    assert reason == "ok"


def test_preferred_artifact_type_uses_html_for_chart_requests():
    preferred = _preferred_artifact_type({}, "Analyze all attached tasks and provide a stacked priority chart dashboard")
    assert preferred == "text/html"


def test_preferred_artifact_type_uses_html_for_visualise_requests():
    preferred = _preferred_artifact_type({}, "visualise it")
    assert preferred == "text/html"


def test_preferred_artifact_type_uses_context_visualization_flag():
    preferred = _preferred_artifact_type({"visualization_required": True}, "Quick recap only")
    assert preferred == "text/html"


def test_artifact_required_for_visualise_requests():
    required = _artifact_required({}, "visualise it")
    assert required is True


def test_artifact_required_ignores_model_output_markers_in_strict_mode():
    required = _artifact_required(
        {},
        "quick answer",
        model_content='<antArtifact identifier="x" type="text/html">...</antArtifact>',
    )
    assert required is False


def test_preferred_artifact_type_ignores_model_html_in_strict_mode():
    preferred = _preferred_artifact_type(
        {},
        "quick answer",
        model_content="<div>html from model output</div>",
    )
    assert preferred == "text/markdown"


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


def test_deterministic_summary_uses_finance_risk_language():
    summary = csa.build_deterministic_task_summary(
        context={"domain": "finance_ops", "month_key": "2026-02"},
        tasks=[{"status": "pending"}],
    )
    assert "Financial risk" in summary
    assert "financial exposure" in summary.lower()


def test_deterministic_summary_uses_growth_risk_language():
    summary = csa.build_deterministic_task_summary(
        context={"domain": "growth", "month_key": "2026-02"},
        tasks=[{"status": "pending"}],
    )
    assert "Pipeline risk" in summary
    assert "signal" in summary.lower() or "pipeline" in summary.lower()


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


def test_build_artifact_only_chat_summary_is_meaningful_and_non_generic():
    text = _build_artifact_only_chat_summary(
        "Give me a report on completed tasks",
        {"title": "Completed Tasks Report", "type": "text/markdown"},
        {"month_key": "2026-02", "task_ids": ["a", "b", "c"]},
    )
    assert "Generated an artifact" not in text
    assert "Completed Tasks Report" in text
    assert "attached tasks" in text


def test_normalize_finance_required_signals_appends_missing_confidence_reason_line():
    chat_text = (
        "Stance: Close is clear with a manageable pending queue.\n"
        "Business stake: GBP 248.55 pending across four reconciliations.\n"
        "Next action: Approve pending reconciliations before close."
    )
    normalized, signals = _normalize_finance_required_signals(
        chat_text=chat_text,
        pinned_tasks=[
            {"status": "pending", "amount": 90, "currency": "GBP", "confidence": 0.9, "id": "a1"},
            {"status": "completed", "amount": 18.56, "currency": "GBP", "confidence": 0.75, "id": "a2"},
        ],
        enforce_required_signals=True,
    )
    assert "Confidence reason:" in normalized
    assert signals.get("confidence_reason")


def test_build_structured_finance_chat_commentary_is_detailed_and_sectioned():
    text = _build_structured_finance_chat_commentary(
        chat_text="I'll generate a visual report for close review.",
        pinned_tasks=[
            {"status": "pending", "amount": 90, "currency": "GBP", "confidence": 0.9, "ref": "abc12345", "vendor": "Anthropic"},
            {"status": "pending", "amount": 49.99, "currency": "GBP", "confidence": 0.9, "ref": "def67890", "vendor": "Apple"},
            {"status": "completed", "amount": 18.56, "currency": "GBP", "confidence": 0.78, "ref": "ghi11111", "vendor": "Supabase"},
        ],
        signals={
            "stance": "Close is clear with manageable pending work.",
            "business_stake": "GBP 139.99 pending across two reconciliations.",
            "confidence_reason": "The attached tasks include explicit status and amount values.",
            "next_action": "Review and approve pending reconciliations before close.",
        },
    )

    assert "### Situation" in text
    assert "### Business Stake" in text
    assert "### Confidence" in text
    assert "### Next Move" in text
    assert "Stance:" in text
    assert "Business stake:" in text
    assert "Confidence reason:" in text
    assert "Next action:" in text
    assert "Pending queue details" in text
    assert "ref abc12345" in text
    assert len(text.split()) >= 120
