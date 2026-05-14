from __future__ import annotations

import json
from types import SimpleNamespace
from typing import AsyncGenerator
from unittest.mock import ANY, AsyncMock
from uuid import uuid4

import pytest

from app.services import adaptive_execution_runtime as runtime
from app.services import skill_feedback
from app.services import workspace_tool_runtime_orchestrator as orchestrator_module
from app.services.adaptive_execution_runtime import PLATFORM_MODEL_MODE_D2L_ONLY
from app.services.adapter_control_plane import PEER_RUNTIME_MODE
from app.services.coding_runtime_client import CodingRuntimeClientError
from app.services.autumn import AutumnError
from app.services.workspace_tool_runtime_orchestrator import StreamChunker, WorkspaceToolRuntimeOrchestrator
from app.services.context_studio_artifacts import WORKBOOK_ARTIFACT_TYPE, artifact_is_valid


def _parse_sse_line(line: str) -> dict:
    prefix = "data: "
    assert line.startswith(prefix)
    return json.loads(line[len(prefix) :].strip())


def _collect_final_text(payloads: list[dict]) -> str:
    streamed = "".join(str(p.get("content") or "") for p in payloads if p.get("type") == "content")
    final_items = [
        p for p in payloads
        if p.get("type") == "item.completed"
        and isinstance(((p.get("data") or {}).get("item")), dict)
    ]
    completed = ""
    if final_items:
        item = ((final_items[-1].get("data") or {}).get("item")) or {}
        content = item.get("content") if isinstance(item.get("content"), list) else []
        completed = "".join(
            str(part.get("text") or "")
            for part in content
            if isinstance(part, dict) and str(part.get("type") or "") == "text"
        )
    return streamed + completed


def _checkpoint_payload(payload: dict) -> dict:
    direct = payload.get("checkpoint")
    if isinstance(direct, dict):
        return direct
    nested = (payload.get("data") or {}).get("checkpoint")
    return nested if isinstance(nested, dict) else {}


def _runtime_not_found() -> CodingRuntimeClientError:
    return CodingRuntimeClientError("session not found", status_code=404)


def test_latest_material_financial_model_user_message_skips_follow_through():
    material_prompt = (
        "Start fresh. Build a 24-month GBP financial model. "
        "M12 revenue target £31,000/month, M18 revenue target £47,000/month, "
        "M24 revenue target £63,000/month. Starting consulting revenue £14,400/month. "
        "Current cash £36,000. Gross margin 75%. Pre-raise OpEx £6,600/month. "
        "Post-raise payroll includes Founder 1 £3,000/month and hires at M7-M12 £5,000/month. "
        "Fundraise Month 6, recommended raise £3.5M. No CAPEX planned."
    )

    assert WorkspaceToolRuntimeOrchestrator._latest_material_financial_model_user_message(
        [
            {"role": "user", "content": material_prompt},
            {"role": "assistant", "content": "I can build that workbook."},
            {"role": "user", "content": "carry on"},
        ]
    ) == material_prompt


class _AsyncSessionContext:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, exc_type, exc, tb):
        return False


@pytest.mark.asyncio
async def test_skill_outcome_update_falls_back_after_streaming_session_closes(monkeypatch):
    execution_id = uuid4()
    request_db = SimpleNamespace(rollback=AsyncMock())
    fallback_db = SimpleNamespace(name="fallback")
    seen_sessions = []

    async def fake_update(db, **kwargs):
        seen_sessions.append(db)
        assert kwargs["execution_id"] == execution_id
        assert kwargs["outcome"] == "no_tool_intent"
        assert kwargs["commit"] is True
        if db is request_db:
            raise RuntimeError("request session closed")

    monkeypatch.setattr(skill_feedback, "update_skill_execution_outcome", fake_update)
    monkeypatch.setattr(
        orchestrator_module,
        "get_async_session",
        lambda: _AsyncSessionContext(fallback_db),
    )

    await orchestrator_module._update_skill_execution_outcome_durable(
        request_db,
        execution_id=execution_id,
        outcome="no_tool_intent",
        execution_time_ms=123,
    )

    assert seen_sessions == [request_db, fallback_db]
    request_db.rollback.assert_awaited_once()


def test_extract_github_repo_from_markdown_link_text():
    parsed = WorkspaceToolRuntimeOrchestrator._extract_github_repo_from_text(
        "Repo: [https://github.com/tosi-n/smart-form](<https://github.com/tosi-n/smart-form>)"
    )

    assert parsed == ("tosi-n", "smart-form")


def test_emit_artifact_events_keeps_real_artifact_lifecycle():
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    payloads = [
        _parse_sse_line(line)
        for line in orchestrator._emit_artifact_events(
            {
                "id": "artifact-1",
                "title": "Summary",
                "type": "text/markdown",
                "content": "Body",
            }
        )
    ]

    # Artifact emissions are now prefixed with a product-narrative `phase: creating_artifact`
    # event so the chat reflects what's happening at the moment artifact data starts.
    assert [payload.get("type") for payload in payloads] == [
        "phase",
        "artifact_start",
        "artifact_complete",
    ]
    assert payloads[0] == {"type": "phase", "phase": "creating_artifact"}
    assert payloads[1]["artifact"] == {"id": "artifact-1", "title": "Summary", "type": "text/markdown"}
    assert payloads[2]["artifact"]["content"] == "Body"


def test_emit_artifact_events_avoids_false_artifact_start_for_widgets():
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    payloads = [
        _parse_sse_line(line)
        for line in orchestrator._emit_artifact_events(
            {
                "id": "widget-1",
                "title": "Send email",
                "type": "application/vnd.stimulir.widget+html",
                "content": "<div>widget</div>",
            }
        )
    ]

    # Widget artifacts also get the `creating_artifact` phase prefix.
    assert [payload.get("type") for payload in payloads] == ["phase", "widget_block"]
    assert payloads[0] == {"type": "phase", "phase": "creating_artifact"}
    assert payloads[1]["artifact"]["content"] == "<div>widget</div>"


def test_emit_capability_artifact_events_surfaces_tool_generated_workbook():
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    content = json.dumps(
        {
            "type": WORKBOOK_ARTIFACT_TYPE,
            "schema_version": "1.0",
            "workbook_id": "finance-model",
            "capabilities": {"editable": True, "formulas": True},
            "model": {
                "kind": "sheet",
                "sheets": [
                    {
                        "id": "intro",
                        "name": "Intro",
                        "columns": [{"key": "metric", "header": "Metric"}],
                        "rows": [{"metric": "Revenue"}],
                    }
                ],
            },
        }
    )

    payloads = [
        _parse_sse_line(line)
        for line in orchestrator._emit_capability_artifact_events(
            {
                "success": True,
                "artifactPayload": {
                    "id": "finance-model",
                    "title": "Finance Model",
                    "type": WORKBOOK_ARTIFACT_TYPE,
                    "content": content,
                },
            }
        )
    ]

    # Capability-emitted artifacts route through `_emit_artifact_events`, which
    # now prefixes a `phase: creating_artifact` narrative event.
    assert [payload.get("type") for payload in payloads] == [
        "phase",
        "artifact_start",
        "artifact_complete",
    ]
    assert payloads[0] == {"type": "phase", "phase": "creating_artifact"}
    assert payloads[1]["artifact"]["type"] == WORKBOOK_ARTIFACT_TYPE
    assert payloads[2]["artifact"]["content"] == content


def test_stream_chunker_suppresses_fenced_tool_intents_from_visible_content():
    chunker = StreamChunker(lambda payload: "data: " + json.dumps(payload) + "\n\n")

    lines: list[str] = []
    for part in (
        "Building the model now.\n",
        "```json\n",
        '{"tool_intents":[{"tool":"run_choreo_financial_model_workbook","args":{"sourcePromptRef":"latest_user_message"}}]}',
        "\n```\n",
        "Done.",
    ):
        lines.extend(chunker.feed(part))
    lines.extend(chunker.flush())

    payloads = [_parse_sse_line(line) for line in lines if line.startswith("data: ")]
    visible = "".join(str(payload.get("content") or "") for payload in payloads if payload.get("type") == "content")
    assert "Building the model now." in visible
    assert "Done." in visible
    assert "tool_intents" not in visible
    assert "run_choreo_financial_model_workbook" not in visible


def test_stream_chunker_suppresses_raw_tool_intents_from_visible_content():
    chunker = StreamChunker(lambda payload: "data: " + json.dumps(payload) + "\n\n")

    lines: list[str] = []
    for part in (
        "Ready.\n",
        '{"tool_intents":[{"tool":"list_tasks","args":{}}]}',
        "\nFinished.",
    ):
        lines.extend(chunker.feed(part))
    lines.extend(chunker.flush())

    payloads = [_parse_sse_line(line) for line in lines if line.startswith("data: ")]
    visible = "".join(str(payload.get("content") or "") for payload in payloads if payload.get("type") == "content")
    assert "Ready." in visible
    assert "Finished." in visible
    assert "tool_intents" not in visible


def test_stream_chunker_suppresses_json_prefixed_tool_intents_from_visible_content():
    chunker = StreamChunker(lambda payload: "data: " + json.dumps(payload) + "\n\n")

    lines: list[str] = []
    for part in (
        "Building the model.\n",
        'json{"tool_intents":[{"tool":"run_choreo_financial_model_workbook","args":{"sourcePromptRef":"latest_user_message"}}]}',
        "\nReady.",
    ):
        lines.extend(chunker.feed(part))
    lines.extend(chunker.flush())

    payloads = [_parse_sse_line(line) for line in lines if line.startswith("data: ")]
    visible = "".join(str(payload.get("content") or "") for payload in payloads if payload.get("type") == "content")
    assert "Building the model." in visible
    assert "Ready." in visible
    assert "json" not in visible
    assert "tool_intents" not in visible


def test_finalize_stream_content_keeps_send_via_email_html_as_preview_not_artifact():
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    final_content, artifacts = orchestrator._finalize_stream_content(
        "<p>Hi Alina,</p><p>Following up on our walkthrough.</p><p>Best,<br>Tosin</p>",
        active_skill_id="send_via_email",
    )

    assert artifacts == []
    assert "Hi Alina," in final_content
    assert "Following up on our walkthrough." in final_content
    assert "Generated artifact" not in final_content


def test_finalize_stream_content_recovers_malformed_financial_workbook_without_replacement():
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    malformed_workbook = """
<antArtifact id="broken-model" title="Stimulir Financial Model" type="application/vnd.stimulir.workbook+json">
{"type":"application/vnd.stimulir.workbook+json","schema_version":"1.0.0","workbook_id":"broken-model","model":{"kind":"workbook","sheets":[{"id":"intro","name":"Intro","columns":[{"key":"A","header":"Metric"}],"rows":[{"cells":{"A":{"value":"Revenue"}}}]}]

User Question: repair the financial model workbook
</antArtifact>
"""

    final_content, artifacts = orchestrator._finalize_stream_content(
        f"Here is the workbook.\n{malformed_workbook}",
        prompt_context=(
            "Start fresh financial model workbook for a 24-month projection with revenue, "
            "COGS, payroll, OpEx, CAPEX, FS-Month, FS-Annual, and runway."
        ),
    )

    assert len(artifacts) == 1
    artifact = artifacts[0]
    assert artifact["type"] == WORKBOOK_ARTIFACT_TYPE
    ok, reason = artifact_is_valid(WORKBOOK_ARTIFACT_TYPE, artifact["content"])
    assert ok is True, reason
    payload = json.loads(artifact["content"])
    assert len(payload["model"]["sheets"]) == 1
    assert payload["model"]["sheets"][0]["id"] == "intro"
    assert payload["capabilities"]["formulas"] is True
    assert "application/vnd.stimulir.workbook+json" in final_content


def test_finalize_stream_content_suppresses_financial_modeling_raw_workbook_artifact():
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    raw_workbook = {
        "type": WORKBOOK_ARTIFACT_TYPE,
        "schema_version": "1.0",
        "workbook_id": "finance-model",
        "capabilities": {"editable": True, "formulas": True},
        "model": {
            "kind": "sheet",
            "sheets": [
                {
                    "id": "intro",
                    "name": "Intro",
                    "columns": [{"key": "metric", "header": "Metric"}],
                    "rows": [{"metric": "Revenue"}],
                }
            ],
        },
    }
    content = (
        "Building your 24-month financial model now.\n"
        '<antArtifact identifier="finance-model" '
        'type="application/vnd.stimulir.workbook+json" '
        'title="Stimulir 24-Month Financial Model (GBP)">\n'
        f"{json.dumps(raw_workbook)}\n"
        "</antArtifact>"
    )
    assert artifact_is_valid(WORKBOOK_ARTIFACT_TYPE, json.dumps(raw_workbook))[0] is True

    final_content, artifacts = orchestrator._finalize_stream_content(
        content,
        active_skill_id="financial_modeling",
    )

    assert artifacts == []
    assert "Building your 24-month financial model now." in final_content
    assert WORKBOOK_ARTIFACT_TYPE not in final_content


def test_coding_runtime_loaded_status_names_growth_runtime_without_developer_skill():
    label, detail = WorkspaceToolRuntimeOrchestrator._coding_runtime_loaded_status(
        domain="growth",
        coding_intent="growth_analysis",
    )

    assert label == "Runtime Loaded"
    assert detail == "Growth Analysis Runtime"


def test_coding_runtime_loaded_status_keeps_engineering_developer_worker_label():
    label, detail = WorkspaceToolRuntimeOrchestrator._coding_runtime_loaded_status(
        domain="engineering",
        coding_intent="implementation",
    )

    assert label == "Skill Loaded"
    assert detail == "Developer Worker Runtime + implementation"


def test_repair_growth_content_chain_args_preserves_exact_prompt_url():
    exact_url = "https://papers.ssrn.com/sol3/papers.cfm?abstract_id=5877662"
    repaired = WorkspaceToolRuntimeOrchestrator._repair_growth_content_chain_args(
        tool_key="generate_growth_content_chain",
        args={
            "topic": "Adaptive intelligence",
            "source_url": "https://papers.srn.com/sol3/papers.cfm?abstract_id=587662",
        },
        messages=[
            {
                "role": "user",
                "content": f"Use the Sara Hooker paper as source context: {exact_url} Generate a content chain.",
            }
        ],
    )

    assert repaired["source_url"] == exact_url


def test_recover_skill_tool_intents_uses_prior_email_headers_for_send_via_email():
    intents = WorkspaceToolRuntimeOrchestrator._recover_skill_tool_intents(
        active_skill_id="send_via_email",
        content=(
            "Hi Alina, Hi Angie,\n\n"
            "Great meeting you both last week.\n\n"
            "Best,\nTosin"
        ),
        messages=[
            {
                "role": "assistant",
                "content": (
                    "To: alina.tabacariu@runware.ai\n"
                    "CC: angie.lawuyi@runware.ai\n"
                    "Subject: Follow up from our discovery call — automating invoice chasing & matching\n\n"
                    "Hi Alina, Hi Angie,\n\n"
                    "Great meeting you both last week.\n\n"
                    "Best,\nTosin"
                ),
            }
        ],
    )

    assert intents == [
        {
            "tool": "send_via_email",
            "args": {
                "to_email": "alina.tabacariu@runware.ai",
                "cc": "angie.lawuyi@runware.ai",
                "subject": "Follow up from our discovery call — automating invoice chasing & matching",
                "body": "Hi Alina, Hi Angie,\n\nGreat meeting you both last week.\n\nBest,\nTosin",
            },
        }
    ]


def test_recover_skill_tool_intents_opens_fresh_compose_for_new_recipient_request():
    intents = WorkspaceToolRuntimeOrchestrator._recover_skill_tool_intents(
        active_skill_id="send_via_email",
        content="Got it — sending tosi-n@stimulir.com.",
        messages=[
            {"role": "user", "content": "I wanna send email to Tosin at tosi-n@stimulir.com"},
            {
                "role": "assistant",
                "content": (
                    "To: alina.tabacariu@runware.ai\n"
                    "CC: angie.lawuyi@runware.ai\n"
                    "Subject: Runware Outreach — First Email\n\n"
                    "Hi Alina, Hi Angie,\n\n"
                    "Great meeting you both last week.\n\n"
                    "Best,\nTosin"
                ),
            },
        ],
    )

    assert intents == [
        {
            "tool": "send_via_email",
            "args": {
                "to_email": "tosi-n@stimulir.com",
            },
        }
    ]


def test_recover_skill_tool_intents_reuses_prior_draft_for_follow_through_send():
    intents = WorkspaceToolRuntimeOrchestrator._recover_skill_tool_intents(
        active_skill_id="send_via_email",
        content="Sending now.",
        messages=[
            {"role": "user", "content": "let us send it"},
            {
                "role": "assistant",
                "content": (
                    "To: alina.tabacariu@runware.ai\n"
                    "CC: angie.lawuyi@runware.ai\n"
                    "Subject: Runware Outreach — First Email\n\n"
                    "Hi Alina, Hi Angie,\n\n"
                    "Great meeting you both last week.\n\n"
                    "Best,\nTosin"
                ),
            },
        ],
    )

    assert intents == [
        {
            "tool": "send_via_email",
            "args": {
                "to_email": "alina.tabacariu@runware.ai",
                "cc": "angie.lawuyi@runware.ai",
                "subject": "Runware Outreach — First Email",
                "body": "Hi Alina, Hi Angie,\n\nGreat meeting you both last week.\n\nBest,\nTosin",
            },
        }
    ]


def test_recover_skill_tool_intents_does_not_synthesize_financial_model_workbook_tool():
    user_prompt = (
        "Start fresh. Do not use Stripe, bank, or connected accounting data. "
        "Build an editable Stimulir financial model workbook artifact for a 24-month projection in GBP. "
        "Use these assumptions and reconcile conflicts by prioritising investor-facing targets: "
        "M12 revenue target £31,000/month, M18 revenue target £47,000/month, "
        "M24 revenue target £63,000/month. Gross margin 75%, fundraise Month 6, CAPEX included."
    )

    intents = WorkspaceToolRuntimeOrchestrator._recover_skill_tool_intents(
        active_skill_id="financial_modeling",
        content=(
            "I should emit the run_choreo_financial_model_workbook tool_intents block. "
            "Building your 24-month GBP model with the investor-facing targets as the anchor.\n"
            '<antArtifact identifier="finance-model" type="application/vnd.stimulir.workbook+json" '
            'title="Stimulir 24-Month Financial Model (GBP)">\n'
            '{"title":"Stimulir 24-Month Financial Model (GBP)","currency":"GBP"}\n'
            "</antArtifact>"
        ),
        messages=[{"role": "user", "content": user_prompt}],
    )

    assert intents == []


def test_recover_empty_tool_intent_skill_requires_schema_capability_and_artifact_gate():
    user_prompt = (
        "Start fresh. Build an editable Stimulir financial model workbook artifact for a 24-month projection in GBP. "
        "M12 revenue target £31,000/month, M18 revenue target £47,000/month, M24 revenue target £63,000/month. "
        "Starting consulting revenue £14,400/month, current cash £36,000, fundraise month 6, gross margin 75%. "
        "Pre-raise OpEx £6,600/month. No CAPEX planned."
    )

    base_skill = {
        "skill_id": "financial_modeling",
        "skill_name": "Financial Modeling",
        "output_format": "tool_intents",
    }

    assert (
        WorkspaceToolRuntimeOrchestrator._recover_empty_tool_intent_skill(
            active_skill={**base_skill, "primary_capability": "run_choreo_financial_model_workbook"},
            latest_user_message=user_prompt,
            artifact_required=False,
        )
        == []
    )
    assert (
        WorkspaceToolRuntimeOrchestrator._recover_empty_tool_intent_skill(
            active_skill=base_skill,
            latest_user_message=user_prompt,
            artifact_required=True,
        )
        == []
    )

    assert WorkspaceToolRuntimeOrchestrator._recover_empty_tool_intent_skill(
        active_skill={
            **base_skill,
            "primary_capability": "run_choreo_financial_model_workbook",
            "primary_capability_args": {"sourcePromptRef": "latest_user_message"},
        },
        latest_user_message=user_prompt,
        artifact_required=True,
    ) == [
        {
            "tool": "run_choreo_financial_model_workbook",
            "args": {"sourcePromptRef": "latest_user_message"},
        }
    ]


def test_strip_send_email_preview_noise_removes_malformed_send_via_email_json():
    cleaned = WorkspaceToolRuntimeOrchestrator._strip_send_email_preview_noise(
        'json{"tol_intents":[{"tol":"send_via_email","args":{"to_email":"tosi-n@stimulir.com","subject":"Re: Stimulir Onboarding","body":"<p>Hi Tosin,</p>","template_id":"brief_summary","sender_identity":"gmail"}}]}'
    )

    assert cleaned == ""


def test_build_adaptive_runtime_metadata_ignores_cloud_context_for_peer_execution():
    selection = SimpleNamespace(
        runtime_mode=PEER_RUNTIME_MODE,
        runtime_context={"peer_execution": {"peer_id": "peer-remote-1", "execution_mode": "local"}},
        policy_id=uuid4(),
        manifest_id=uuid4(),
        manifest={},
        policy={},
        as_metadata=lambda: {
            "selected": True,
            "runtime_context": {"peer_execution": {"peer_id": "peer-remote-1", "execution_mode": "local"}},
        },
    )

    metadata = WorkspaceToolRuntimeOrchestrator._build_adaptive_runtime_metadata(
        selection,
        context={
            "execution_mode": "cloud",
            "platform_model_mode": PLATFORM_MODEL_MODE_D2L_ONLY,
        },
        active_skill_id="finance_task_status",
        active_skill_version="1.0.0",
    )

    assert metadata["execution_mode"] == "local"
    assert metadata["runtime_mode"] == PEER_RUNTIME_MODE


@pytest.mark.asyncio
async def test_stream_chat_turn_passes_local_adaptive_metadata_for_d2l_chain(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    business_profile_id = uuid4()
    selection = runtime.AdapterSelectionResult(
        selected=True,
        failure_code=None,
        failure_detail=None,
        business_profile_id=business_profile_id,
        scope_type=runtime.SCOPE_BUSINESS_PATTERN,
        scope_key=str(business_profile_id),
        base_model_id="Qwen/Qwen3-4B-Instruct-2507",
        policy_id=uuid4(),
        manifest_id=uuid4(),
        adapter_id="adapter-test-chain",
        artifact_uri="hf://mount/adapters/test/chain/adapter_model.safetensors",
        artifact_hash="sha256:deadbeef",
        runtime_mode=PEER_RUNTIME_MODE,
        runtime_context={"peer_execution": {"peer_id": "peer-remote-1", "execution_mode": "local"}},
    )
    adaptive_context = runtime.merge_adaptive_execution_context(
        {"platform_model_mode": runtime.PLATFORM_MODEL_MODE_D2L_CHAIN},
        selection,
    )
    adaptive_context["business_profile_id"] = str(business_profile_id)

    captured: dict[str, object] = {}

    async def fake_iter_direct_llm_events(**kwargs):
        captured.update(kwargs)
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.record_runtime_activation",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.generate_adaptive_context_block",
        AsyncMock(return_value="<adaptive_context>ctx</adaptive_context>"),
    )

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=adaptive_context,
        messages=[{"role": "user", "content": "Show finance task status"}],
        system_prompt="finance prompt",
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
    ):
        payloads.append(_parse_sse_line(line))

    assert captured["metadata"]["execution_mode"] == "local"
    assert captured["metadata"]["preferred_peer_id"] == "peer-remote-1"
    assert "model" not in captured
    assert any(payload.get("type") == "runtime_selected" for payload in payloads)


@pytest.mark.asyncio
async def test_stream_chat_turn_recovers_send_via_email_ext_app_from_preview(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    bind_invocation_mock = AsyncMock()

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        yield {
            "type": "item.delta",
            "data": {
                "delta": (
                    "Hi Alina, Hi Angie,\n\n"
                    "Great meeting you both last week.\n\n"
                    "Best,\nTosin"
                ),
            },
        }
        yield {"type": "turn.ended", "data": {}}

    async def fake_execute_capability(**kwargs):
        return (
            SimpleNamespace(id=uuid4()),
            {
                "success": False,
                "cards": [
                    {
                        "cardId": "email-compose",
                        "type": "pending_confirmation",
                        "title": "Review email",
                        "payload": {"message": "Compose email"},
                    }
                ],
            },
        )

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(
        orchestrator_module,
        "_bind_skill_execution_invocation_durable",
        bind_invocation_mock,
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.execute_capability",
        fake_execute_capability,
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.get_capability_definition",
        lambda key: SimpleNamespace(key=key),
    )
    monkeypatch.setattr(
        "app.services.chat_capability_manifest.build_capability_scope",
        lambda **kwargs: {},
    )
    monkeypatch.setattr(
        "app.api.business_scope.authorize_business_profile_access_or_superadmin",
        AsyncMock(return_value=SimpleNamespace(id=uuid4())),
    )

    db = AsyncMock()
    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="growth",
        context={
            "business_profile_id": str(uuid4()),
            "_active_skill": {
                "skill_id": "send_via_email",
                "skill_name": "Send via Email",
                "output_format": "tool_intents",
            },
            "_skill_execution_id": str(uuid4()),
        },
        messages=[
            {
                "role": "assistant",
                "content": (
                    "To: alina.tabacariu@runware.ai\n"
                    "CC: angie.lawuyi@runware.ai\n"
                    "Subject: Runware Outreach — First Email\n\n"
                    "Hi Alina, Hi Angie,\n\n"
                    "Great meeting you both last week.\n\n"
                    "Best,\nTosin"
                ),
            },
            {"role": "user", "content": "send the email"},
        ],
        system_prompt="growth prompt",
        db=db,
        current_user={"id": str(uuid4())},
    ):
        payloads.append(_parse_sse_line(line))

    assert any(
        payload.get("type") == "tool_call_result"
        and payload.get("tool_name") == "send_via_email"
        for payload in payloads
    )
    assert any(
        payload.get("type") == "ext_app_cards"
        and payload.get("capability") == "send_via_email"
        for payload in payloads
    )
    bind_invocation_mock.assert_awaited_once()
    assert bind_invocation_mock.await_args.kwargs["capability_keys"] == ["send_via_email"]
    final_text = _collect_final_text(payloads)
    assert "Hi Alina, Hi Angie," in final_text
    assert "Generated artifact" not in final_text


class _ScalarOneResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _ScalarsResult:
    def __init__(self, values):
        self._values = values

    def scalars(self):
        return self

    def all(self):
        return list(self._values)


@pytest.mark.asyncio
async def test_stream_chat_turn_falls_back_to_direct_llm_on_sandbox_error_in_auto_mode(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_prompt_events(**kwargs) -> AsyncGenerator[dict, None]:
        yield {
            "type": "error",
            "data": {"message": "No model output received (usage.totalTokens=0)."},
        }

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        yield {"type": "item.delta", "data": {"delta": "Fallback answer"}}
        yield {"type": "turn.ended", "data": {}}

    async def fake_iter_events_with_idle_timeout(*, source, idle_timeout_seconds):
        async for event in source:
            yield event

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.iter_prompt_events",
        fake_iter_prompt_events,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_events_with_idle_timeout",
        fake_iter_events_with_idle_timeout,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        AsyncMock(return_value=("sandbox-session-1", False)),
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_direct_llm_events",
        fake_iter_direct_llm_events,
    )

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "auto",
        "sandbox_execution_intent": True,
    }
    messages = [{"role": "user", "content": "summarize pending tasks"}]

    lines: list[str] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        lines.append(line)

    payloads = [_parse_sse_line(line) for line in lines]

    assert any(p.get("type") == "content" and p.get("content") == "Fallback answer" for p in payloads)
    assert any(p.get("type") == "phase" and p.get("phase") == "finalizing" for p in payloads)
    assert not any(p.get("type") == "error" and p.get("error_code") == "sandbox_prompt_failed" for p in payloads)
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
async def test_stream_chat_turn_uses_direct_llm_first_in_auto_without_execution_intent(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        yield {"type": "item.delta", "data": {"delta": "Direct auto answer"}}
        yield {"type": "turn.ended", "data": {}}

    async def unexpected_sandbox_source(**kwargs):
        raise AssertionError("sandbox stream should not be used when auto has no execution intent")
        yield  # pragma: no cover

    ensure_session_mock = AsyncMock(side_effect=AssertionError("sandbox session should not be created"))

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.iter_prompt_events",
        unexpected_sandbox_source,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        ensure_session_mock,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_direct_llm_events",
        fake_iter_direct_llm_events,
    )

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "auto",
    }
    messages = [{"role": "user", "content": "summarize pending tasks"}]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        payloads.append(_parse_sse_line(line))

    assert any(p.get("type") == "phase" and p.get("phase") == "analyzing" for p in payloads)
    assert any(p.get("type") == "content" and p.get("content") == "Direct auto answer" for p in payloads)
    assert not any(p.get("type") == "error" and p.get("error_code") == "sandbox_session_error" for p in payloads)
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
async def test_stream_chat_turn_streams_engineering_workspace_with_choreo_supervisor(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    business_profile_id = uuid4()
    user_id = uuid4()
    get_session_calls = 0
    create_foreground_plan = AsyncMock(
        return_value={
            "planId": "11111111-1111-1111-1111-111111111111",
            "summary": "Engineering Choreo supervisor",
            "sessionId": "chat-engineering-1",
        }
    )
    persist_handoff = AsyncMock(return_value=None)

    async def fake_get_session(_session_id: str):
        nonlocal get_session_calls
        get_session_calls += 1
        if get_session_calls == 1:
            raise _runtime_not_found()
        return {"eventCount": 2}

    async def fake_stream_events(_session_id: str, *, offset: int = 0):
        yield {"type": "tool_call_start", "data": {"tool_call_id": "write:1", "tool_name": "write", "arguments": {"path": "agent-os-ui-smoke.md"}}}
        yield {"type": "tool_call_result", "data": {"tool_call_id": "write:1", "tool_name": "write", "result": {"ok": True}}}
        yield {"type": "item.delta", "data": {"delta": "Agent OS Pi UI smoke test"}}
        yield {"type": "turn.ended", "data": {"stopReason": "end_turn"}}

    monkeypatch.setattr(orchestrator, "_create_engineering_foreground_choreo_plan", create_foreground_plan)
    monkeypatch.setattr(orchestrator, "_persist_engineering_foreground_handoff", persist_handoff)
    monkeypatch.setattr(orchestrator.coding_runtime, "is_configured", lambda: True)
    monkeypatch.setattr(orchestrator.coding_runtime, "create_session", AsyncMock(return_value={"sessionId": "engineering:workspace"}))
    monkeypatch.setattr(orchestrator.coding_runtime, "get_session", fake_get_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "send_message", AsyncMock(return_value={"accepted": True}))
    monkeypatch.setattr(orchestrator.coding_runtime, "stream_events", fake_stream_events)
    monkeypatch.setattr(orchestrator, "_resolve_workspace_repo_context", AsyncMock(return_value=None))
    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.ensure_workspace_exists",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr("app.services.mcp_bootstrap.bootstrap_engineering_ops_mcp_files", AsyncMock(return_value=None))

    payloads: list[dict] = []
    db = AsyncMock()
    async for line in orchestrator.stream_chat_turn(
        domain="engineering",
        context={
            "business_profile_id": str(business_profile_id),
            "chat_mode": "workspace",
            "coding_intent": "repo_orientation",
            "sandbox_workspace_path": "/workspace/bp123",
            "chat_session_id": "chat-engineering-1",
        },
        messages=[{"role": "user", "content": "Inspect the repo root and tell me the first directories you can see."}],
        system_prompt="workspace prompt",
        db=db,
        current_user={"id": str(user_id)},
    ):
        payloads.append(_parse_sse_line(line))

    assert any(
        p.get("type") == "runtime_selected"
        and p.get("runtime_lane") == "code-runtime"
        and p.get("runtime_label") == "code-runtime"
        for p in payloads
    )
    assert any(
        p.get("type") == "tool_call_start"
        and p.get("tool_name") == "choreo_supervisor"
        for p in payloads
    )
    assert any(
        p.get("type") == "ext_app_cards"
        and p.get("capability") == "choreo_supervisor"
        for p in payloads
    )
    assert any(
        p.get("type") == "tool_call_result"
        and p.get("tool_name") == "choreo_supervisor"
        and p.get("success") is True
        for p in payloads
    )
    assert any(
        p.get("type") == "tool_call_start"
        and p.get("tool_name") == "write"
        for p in payloads
    )
    assert "Agent OS Pi UI smoke test" in _collect_final_text(payloads)
    create_foreground_plan.assert_awaited_once()
    assert create_foreground_plan.await_args.kwargs["prompt"] == "Inspect the repo root and tell me the first directories you can see."
    assert persist_handoff.await_count >= 5
    assert any(
        call.kwargs.get("target") == "prepare-runtime"
        and call.kwargs.get("status") == "success"
        for call in persist_handoff.await_args_list
    )
    assert any(
        call.kwargs.get("target") == "implement-with-pi"
        and call.kwargs.get("status") == "success"
        for call in persist_handoff.await_args_list
    )
    assert any(
        call.kwargs.get("target") == "verify-work"
        and call.kwargs.get("verdict") == "live-ui-verified"
        for call in persist_handoff.await_args_list
    )
    assert not any(
        p.get("type") == "tool_call_start"
        and p.get("tool_name") == "run_choreo_engineering_task"
        for p in payloads
    )
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
async def test_engineering_workspace_active_skill_ignores_adaptive_direct_lane(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    business_profile_id = uuid4()
    user_id = uuid4()
    create_foreground_plan = AsyncMock(
        return_value={
            "planId": "11111111-1111-1111-1111-111111111112",
            "summary": "Engineering Choreo supervisor",
            "sessionId": "chat-engineering-skill",
        }
    )
    persist_handoff = AsyncMock(return_value=None)
    select_adapter = AsyncMock(side_effect=AssertionError("workspace mode must not select adaptive adapters"))

    async def fake_stream_events(_session_id: str, *, offset: int = 0):
        yield {"type": "item.delta", "data": {"delta": "HybrIE usage economics projection"}}
        yield {"type": "turn.ended", "data": {"stopReason": "end_turn"}}

    monkeypatch.setattr(orchestrator, "_create_engineering_foreground_choreo_plan", create_foreground_plan)
    monkeypatch.setattr(orchestrator, "_persist_engineering_foreground_handoff", persist_handoff)
    monkeypatch.setattr(orchestrator_module, "select_adapter", select_adapter)
    monkeypatch.setattr(orchestrator.coding_runtime, "is_configured", lambda: True)
    monkeypatch.setattr(orchestrator.coding_runtime, "create_session", AsyncMock(return_value={"sessionId": "engineering:workspace"}))
    monkeypatch.setattr(orchestrator.coding_runtime, "get_session", AsyncMock(return_value={"eventCount": 2}))
    monkeypatch.setattr(orchestrator.coding_runtime, "send_message", AsyncMock(return_value={"accepted": True}))
    monkeypatch.setattr(orchestrator.coding_runtime, "stream_events", fake_stream_events)
    monkeypatch.setattr(orchestrator, "_resolve_workspace_repo_context", AsyncMock(return_value=None))
    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.ensure_workspace_exists",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr("app.services.mcp_bootstrap.bootstrap_engineering_ops_mcp_files", AsyncMock(return_value=None))

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="engineering",
        context={
            "business_profile_id": str(business_profile_id),
            "chat_mode": "workspace",
            "sandbox_workspace_path": "/workspace/bp123",
            "chat_session_id": "chat-engineering-skill",
            "adaptive_execution": True,
            "_adaptive_execution": {"scope_type": "skill", "scope_key": "hybrie_usage_economics_calculator"},
            "platform_model_mode": PLATFORM_MODEL_MODE_D2L_ONLY,
            "_active_skill": {
                "skill_id": "hybrie_usage_economics_calculator",
                "skill_name": "HybrIE Usage Economics Calculator",
                "output_format": "prose",
            },
        },
        messages=[
            {
                "role": "user",
                "content": "Use the Hybrie usage economics calculator skill. Build a monthly pricing projection.",
            }
        ],
        system_prompt="workspace skill prompt",
        db=AsyncMock(),
        current_user={"id": str(user_id)},
    ):
        payloads.append(_parse_sse_line(line))

    select_adapter.assert_not_awaited()
    assert any(
        p.get("type") == "runtime_selected"
        and p.get("runtime_lane") == "code-runtime"
        and p.get("runtime_label") == "code-runtime"
        for p in payloads
    )
    assert not any(
        p.get("type") == "runtime_selected"
        and p.get("runtime_lane") == "skill"
        for p in payloads
    )
    assert any(
        p.get("type") == "skill_matched"
        and p.get("skill_id") == "hybrie_usage_economics_calculator"
        for p in payloads
    )
    assert "HybrIE usage economics projection" in _collect_final_text(payloads)
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
async def test_engineering_workspace_finalizes_exact_readback_from_write_tool_and_stops_after_turn_end(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    business_profile_id = uuid4()
    user_id = uuid4()
    get_session_calls = 0
    create_foreground_plan = AsyncMock(
        return_value={
            "planId": "22222222-2222-2222-2222-222222222222",
            "summary": "Engineering code-runtime task for exact readback",
            "sessionId": "chat-engineering-readback",
        }
    )
    persist_handoff = AsyncMock(return_value=None)

    async def fake_get_session(_session_id: str):
        nonlocal get_session_calls
        get_session_calls += 1
        if get_session_calls == 1:
            raise _runtime_not_found()
        return {"eventCount": 4}

    async def fake_stream_events(_session_id: str, *, offset: int = 0):
        yield {
            "type": "item.delta",
            "data": {
                "delta": "The user wants me to create the file, then read it back.",
                "content_type": "reasoning",
            },
        }
        yield {
            "type": "tool_call_start",
            "data": {
                "tool_call_id": "write:1",
                "tool_name": "write",
                "arguments": {
                    "path": "/workspace/smart-form/agent-os-ui-smoke.md",
                    "content": "Agent OS Pi UI smoke test",
                },
            },
        }
        yield {
            "type": "tool_call_result",
            "data": {
                "tool_call_id": "write:1",
                "tool_name": "write",
                "output": {
                    "content": [
                        {
                            "type": "text",
                            "text": "Successfully wrote 25 bytes to /workspace/smart-form/agent-os-ui-smoke.md",
                        }
                    ]
                },
            },
        }
        yield {"type": "turn.ended", "data": {"stopReason": "end_turn"}}
        raise AssertionError("code-runtime event stream should stop after the current turn ends")

    monkeypatch.setattr(orchestrator, "_create_engineering_foreground_choreo_plan", create_foreground_plan)
    monkeypatch.setattr(orchestrator, "_persist_engineering_foreground_handoff", persist_handoff)
    monkeypatch.setattr(orchestrator.coding_runtime, "is_configured", lambda: True)
    monkeypatch.setattr(orchestrator.coding_runtime, "create_session", AsyncMock(return_value={"sessionId": "engineering:workspace"}))
    monkeypatch.setattr(orchestrator.coding_runtime, "get_session", fake_get_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "send_message", AsyncMock(return_value={"accepted": True}))
    monkeypatch.setattr(orchestrator.coding_runtime, "stream_events", fake_stream_events)
    monkeypatch.setattr(orchestrator, "_resolve_workspace_repo_context", AsyncMock(return_value=None))
    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.ensure_workspace_exists",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr("app.services.mcp_bootstrap.bootstrap_engineering_ops_mcp_files", AsyncMock(return_value=None))

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="engineering",
        context={
            "business_profile_id": str(business_profile_id),
            "chat_mode": "workspace",
            "sandbox_workspace_path": "/workspace/bp123",
            "chat_session_id": "chat-engineering-readback",
        },
        messages=[
            {
                "role": "user",
                "content": (
                    "Use the coding agent. Create a file called agent-os-ui-smoke.md in the workspace "
                    'with the text "Agent OS Pi UI smoke test"; then read it back and report the exact contents.'
                ),
            }
        ],
        system_prompt="workspace prompt",
        db=AsyncMock(),
        current_user={"id": str(user_id)},
    ):
        payloads.append(_parse_sse_line(line))

    assert not any(p.get("type") == "error" for p in payloads)
    assert any(
        p.get("type") == "reasoning_delta"
        and "The user wants me" in str(p.get("reasoning") or "")
        for p in payloads
    )
    assert not any(
        p.get("type") == "content"
        and "The user wants me" in str(p.get("content") or "")
        for p in payloads
    )
    assert _collect_final_text(payloads).endswith("Agent OS Pi UI smoke test")
    assert any(
        call.kwargs.get("target") == "implement-with-pi"
        and call.kwargs.get("status") == "success"
        for call in persist_handoff.await_args_list
    )
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
async def test_engineering_workspace_completes_from_bash_output_when_pi_ends_without_text(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    business_profile_id = uuid4()
    user_id = uuid4()
    get_session_calls = 0
    create_foreground_plan = AsyncMock(
        return_value={
            "planId": "33333333-3333-3333-3333-333333333333",
            "summary": "Engineering code-runtime task for math smoke",
            "sessionId": "chat-engineering-math",
        }
    )
    persist_handoff = AsyncMock(return_value=None)

    async def fake_get_session(_session_id: str):
        nonlocal get_session_calls
        get_session_calls += 1
        if get_session_calls == 1:
            raise _runtime_not_found()
        return {"eventCount": 2}

    async def fake_stream_events(_session_id: str, *, offset: int = 0):
        yield {
            "type": "tool_call_start",
            "data": {
                "tool_call_id": "bash:1",
                "tool_name": "bash",
                "arguments": {"command": "python agent_os_math_smoke.py"},
            },
        }
        yield {
            "type": "tool_call_result",
            "data": {
                "tool_call_id": "bash:1",
                "tool_name": "bash",
                "output": {"stdout": "Sum of 1 through 100: 5050\n", "stderr": "", "exitCode": 0},
            },
        }
        yield {
            "type": "error",
            "data": {
                "message": "Pi completed the Agent OS turn without visible output. Direct HybrIE fallback is disabled.",
                "code": "agent_os_pi_no_visible_output",
            },
        }
        yield {"type": "turn.ended", "data": {"stopReason": "error"}}

    monkeypatch.setattr(orchestrator, "_create_engineering_foreground_choreo_plan", create_foreground_plan)
    monkeypatch.setattr(orchestrator, "_persist_engineering_foreground_handoff", persist_handoff)
    monkeypatch.setattr(orchestrator.coding_runtime, "is_configured", lambda: True)
    monkeypatch.setattr(orchestrator.coding_runtime, "create_session", AsyncMock(return_value={"sessionId": "engineering:workspace"}))
    monkeypatch.setattr(orchestrator.coding_runtime, "get_session", fake_get_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "send_message", AsyncMock(return_value={"accepted": True}))
    monkeypatch.setattr(orchestrator.coding_runtime, "stream_events", fake_stream_events)
    monkeypatch.setattr(orchestrator, "_resolve_workspace_repo_context", AsyncMock(return_value=None))
    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.ensure_workspace_exists",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr("app.services.mcp_bootstrap.bootstrap_engineering_ops_mcp_files", AsyncMock(return_value=None))

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="engineering",
        context={
            "business_profile_id": str(business_profile_id),
            "chat_mode": "workspace",
            "sandbox_workspace_path": "/workspace/bp123",
            "chat_session_id": "chat-engineering-math",
        },
        messages=[
            {
                "role": "user",
                "content": (
                    "Use the coding agent. Create a Python file agent_os_math_smoke.py that computes the sum "
                    "of numbers 1 through 100, run it, and report the command plus exact output."
                ),
            }
        ],
        system_prompt="workspace prompt",
        db=AsyncMock(),
        current_user={"id": str(user_id)},
    ):
        payloads.append(_parse_sse_line(line))

    final_text = _collect_final_text(payloads)
    assert not any(p.get("type") == "error" for p in payloads)
    assert "Command: `python agent_os_math_smoke.py`" in final_text
    assert "Sum of 1 through 100: 5050" in final_text
    assert any(
        call.kwargs.get("target") == "implement-with-pi"
        and call.kwargs.get("status") == "success"
        for call in persist_handoff.await_args_list
    )
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
async def test_engineering_workspace_choreo_recovers_markdown_artifact_from_write_tool(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    business_profile_id = uuid4()
    user_id = uuid4()
    get_session_calls = 0
    markdown_body = "# Hybrie Integration Plan\n\n- Text, tools, vision, audio, embeddings, files, and video."
    create_foreground_plan = AsyncMock(
        return_value={
            "planId": "66666666-6666-6666-6666-666666666666",
            "summary": "Engineering code-runtime task for markdown artifact",
            "sessionId": "chat-engineering-markdown-artifact",
        }
    )
    persist_handoff = AsyncMock(return_value=None)

    async def fake_get_session(_session_id: str):
        nonlocal get_session_calls
        get_session_calls += 1
        if get_session_calls == 1:
            raise _runtime_not_found()
        return {"eventCount": 3}

    async def fake_stream_events(_session_id: str, *, offset: int = 0):
        yield {
            "type": "tool_call_start",
            "data": {
                "tool_call_id": "write:artifact",
                "tool_name": "write",
                "arguments": {
                    "path": "/workspace/bp123/hybrie-integration-plan.md",
                    "content": markdown_body,
                },
            },
        }
        yield {
            "type": "tool_call_result",
            "data": {
                "tool_call_id": "write:artifact",
                "tool_name": "write",
                "output": {
                    "content": [
                        {
                            "type": "text",
                            "text": "Successfully wrote markdown to /workspace/bp123/hybrie-integration-plan.md",
                        }
                    ]
                },
            },
        }
        yield {
            "type": "error",
            "data": {
                "message": "Pi completed the Agent OS turn without visible output. Direct HybrIE fallback is disabled.",
                "code": "agent_os_pi_no_visible_output",
            },
        }
        yield {"type": "turn.ended", "data": {"stopReason": "error"}}

    monkeypatch.setattr(orchestrator, "_create_engineering_foreground_choreo_plan", create_foreground_plan)
    monkeypatch.setattr(orchestrator, "_persist_engineering_foreground_handoff", persist_handoff)
    monkeypatch.setattr(orchestrator.coding_runtime, "is_configured", lambda: True)
    monkeypatch.setattr(orchestrator.coding_runtime, "create_session", AsyncMock(return_value={"sessionId": "engineering:workspace"}))
    monkeypatch.setattr(orchestrator.coding_runtime, "get_session", fake_get_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "send_message", AsyncMock(return_value={"accepted": True}))
    monkeypatch.setattr(orchestrator.coding_runtime, "stream_events", fake_stream_events)
    monkeypatch.setattr(orchestrator, "_resolve_workspace_repo_context", AsyncMock(return_value=None))
    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.ensure_workspace_exists",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr("app.services.mcp_bootstrap.bootstrap_engineering_ops_mcp_files", AsyncMock(return_value=None))

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="engineering",
        context={
            "business_profile_id": str(business_profile_id),
            "chat_mode": "workspace",
            "sandbox_workspace_path": "/workspace/bp123",
            "chat_session_id": "chat-engineering-markdown-artifact",
        },
        messages=[
            {
                "role": "user",
                "content": "can we create an artifact too so I can export that, make it a markdown",
            }
        ],
        system_prompt="workspace prompt",
        db=AsyncMock(),
        current_user={"id": str(user_id)},
    ):
        payloads.append(_parse_sse_line(line))

    artifact_completes = [p for p in payloads if p.get("type") == "artifact_complete"]
    final_text = _collect_final_text(payloads)
    assert not any(p.get("type") == "error" for p in payloads)
    assert artifact_completes
    assert artifact_completes[-1]["artifact"]["type"] == "text/markdown"
    assert artifact_completes[-1]["artifact"]["content"] == markdown_body
    assert "Created a Markdown artifact for export" in final_text
    assert "hybrie-integration-plan" in final_text
    assert any(
        call.kwargs.get("target") == "implement-with-pi"
        and call.kwargs.get("status") == "success"
        for call in persist_handoff.await_args_list
    )
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
async def test_engineering_workspace_choreo_recovers_provider_status_when_pi_has_no_visible_output(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    business_profile_id = uuid4()
    user_id = uuid4()
    get_session_calls = 0
    create_foreground_plan = AsyncMock(
        return_value={
            "planId": "55555555-5555-5555-5555-555555555555",
            "summary": "Engineering code-runtime task for Google Workspace status",
            "sessionId": "chat-engineering-google-status",
        }
    )
    persist_handoff = AsyncMock(return_value=None)
    execute_capability_mock = AsyncMock(
        return_value=(
            SimpleNamespace(id=str(uuid4())),
            {
                "success": True,
                "message": "Google Workspace is connected and ready.",
                "data": {"status": {"status": "ready", "ready": True, "connected": True}},
            },
        )
    )

    async def fake_get_session(_session_id: str):
        nonlocal get_session_calls
        get_session_calls += 1
        if get_session_calls == 1:
            raise _runtime_not_found()
        return {"eventCount": 1}

    async def fake_stream_events(_session_id: str, *, offset: int = 0):
        yield {
            "type": "error",
            "data": {
                "message": "Pi completed the Agent OS turn without visible output. Direct HybrIE fallback is disabled.",
                "code": "agent_os_pi_no_visible_output",
            },
        }
        yield {"type": "turn.ended", "data": {"stopReason": "error"}}

    monkeypatch.setattr(orchestrator, "_create_engineering_foreground_choreo_plan", create_foreground_plan)
    monkeypatch.setattr(orchestrator, "_persist_engineering_foreground_handoff", persist_handoff)
    monkeypatch.setattr(orchestrator.coding_runtime, "is_configured", lambda: True)
    monkeypatch.setattr(orchestrator.coding_runtime, "create_session", AsyncMock(return_value={"sessionId": "engineering:workspace"}))
    monkeypatch.setattr(orchestrator.coding_runtime, "get_session", fake_get_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "send_message", AsyncMock(return_value={"accepted": True}))
    monkeypatch.setattr(orchestrator.coding_runtime, "stream_events", fake_stream_events)
    monkeypatch.setattr(orchestrator, "_resolve_workspace_repo_context", AsyncMock(return_value=None))
    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.ensure_workspace_exists",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr("app.services.mcp_bootstrap.bootstrap_engineering_ops_mcp_files", AsyncMock(return_value=None))
    monkeypatch.setattr(
        "app.api.business_scope.authorize_business_profile_access_or_superadmin",
        AsyncMock(return_value=SimpleNamespace(id=business_profile_id)),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.execute_capability",
        execute_capability_mock,
    )

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="engineering",
        context={
            "business_profile_id": str(business_profile_id),
            "chat_mode": "workspace",
            "sandbox_workspace_path": "/workspace/bp123",
            "chat_session_id": "chat-engineering-google-status",
        },
        messages=[
            {
                "role": "user",
                "content": "Check Google Workspace status for this workspace and show any reconnect/permission card if needed.",
            }
        ],
        system_prompt="workspace prompt",
        db=AsyncMock(),
        current_user={"id": str(user_id)},
        http_request=SimpleNamespace(),
    ):
        payloads.append(_parse_sse_line(line))

    execute_kwargs = execute_capability_mock.await_args.kwargs
    assert execute_kwargs["key"] == "get_google_workspace_status"
    assert not any(p.get("type") == "error" for p in payloads)
    assert any(
        p.get("type") == "status_update"
        and "Retrying live provider status" in str(p.get("detail") or "")
        for p in payloads
    )
    assert any(
        p.get("type") == "tool_call_start"
        and p.get("tool_name") == "get_google_workspace_status"
        for p in payloads
    )
    assert any(
        p.get("type") == "item.completed"
        and p.get("content") == "Google Workspace is connected and ready."
        for p in payloads
    )
    assert any(
        call.kwargs.get("target") == "implement-with-pi"
        and call.kwargs.get("status") == "success"
        for call in persist_handoff.await_args_list
    )
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
@pytest.mark.parametrize("domain", ["finance", "growth", "legal"])
async def test_stream_chat_turn_uses_coding_runtime_for_non_engineering_workspace_mode(monkeypatch, domain: str):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    call_order: list[tuple] = []
    get_session_calls = 0

    async def fake_get_session(_session_id: str):
        nonlocal get_session_calls
        get_session_calls += 1
        call_order.append(("get_session", _session_id))
        if get_session_calls == 1:
            raise _runtime_not_found()
        return {"eventCount": 3}

    async def fake_send_message(_session_id: str, _request):
        call_order.append(("send_message", _session_id, _request))
        return {"accepted": True}

    async def fake_stream_events(_session_id: str, *, offset: int = 0):
        call_order.append(("stream_events", _session_id, offset))
        yield {"type": "status_update", "data": {"label": "Using Tool", "detail": "Running notebook analysis"}}
        yield {"type": "item.delta", "data": {"delta": "Runtime completed the analysis."}}
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(orchestrator.coding_runtime, "is_configured", lambda: True)
    monkeypatch.setattr(orchestrator.coding_runtime, "create_session", AsyncMock(return_value={"sessionId": f"{domain}:workspace"}))
    monkeypatch.setattr(orchestrator.coding_runtime, "get_session", fake_get_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "send_message", fake_send_message)
    monkeypatch.setattr(orchestrator.coding_runtime, "stream_events", fake_stream_events)

    # Finance now rides the same Choreo foreground supervisor as engineering;
    # stub the plan creator + handoff persistence so the test can focus on the
    # runtime tag + Pi dispatch behavior. Growth never opens the supervisor
    # branch, so the stubs are harmless for that parametrize.
    async def create_foreground_plan(*args, **kwargs):
        return {"planId": str(uuid4()), "summary": "Finance foreground supervisor", "sessionId": kwargs.get("session_id", "session")}

    async def persist_handoff(*args, **kwargs):
        return None

    monkeypatch.setattr(orchestrator, "_create_engineering_foreground_choreo_plan", create_foreground_plan)
    monkeypatch.setattr(orchestrator, "_persist_engineering_foreground_handoff", persist_handoff)

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain=domain,
        context={
            "business_profile_id": str(uuid4()),
            "chat_mode": "workspace",
            "sandbox_workspace_path": "/workspace/bp123",
            "sandbox_permission_profile": "default",
        },
        messages=[{"role": "user", "content": "Use the runtime to finish the attached analysis."}],
        system_prompt="workspace prompt",
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
    ):
        payloads.append(_parse_sse_line(line))

    # Finance, growth, and legal share the engineering Pi/coding-runtime
    # dispatch but flip the runtime chip to the active skill name (or
    # "Skill" when no skill is active). Engineering keeps the green
    # code-runtime tag.
    assert any(
        p.get("type") == "runtime_selected"
        and p.get("runtime_lane") == "skill"
        and p.get("runtime_label") == "Skill"
        for p in payloads
    )
    create_session_mock = orchestrator.coding_runtime.create_session
    request = create_session_mock.await_args.args[0]
    assert any(
        p.get("type") == "runtime_checkpoint"
        and _checkpoint_payload(p).get("status") == "session_ready"
        and _checkpoint_payload(p).get("session_id") == request.session_id
        for p in payloads
    )
    assert request.cwd == "/workspace/bp123"
    assert request.ops_domain == domain
    assert request.permission_mode == "default"
    send_message_call = next(call for call in call_order if call[0] == "send_message")
    assert call_order.index(("get_session", request.session_id)) < call_order.index(send_message_call)
    assert ("stream_events", request.session_id, 3) in call_order
    assert "Runtime completed the analysis." in _collect_final_text(payloads)
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
@pytest.mark.parametrize("domain", ["finance", "growth", "legal"])
async def test_stream_chat_turn_falls_back_to_direct_llm_when_pi_emits_no_visible_output(monkeypatch, domain: str):
    """When Pi completes the Agent OS turn without visible output for a
    non-engineering workspace, the Choreo supervisor should recover via direct
    HybrIE instead of surfacing the raw 'Workspace coding runtime unavailable'
    error. Engineering stays strict (covered by other tests)."""
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_get_session(_session_id: str):
        return {"eventCount": 0}

    async def fake_stream_events(_session_id: str, *, offset: int = 0):
        # Pi runs, emits its bookkeeping status, then surfaces the no-visible-output error.
        yield {"type": "status_update", "data": {"label": "code-runtime", "detail": "Running Pi"}}
        yield {
            "type": "error",
            "data": {
                "code": "agent_os_pi_no_visible_output",
                "message": "Pi completed the Agent OS turn without visible output. Direct HybrIE fallback is disabled.",
            },
        }
        yield {"type": "turn.ended", "data": {"stopReason": "error"}}

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        yield {"type": "item.delta", "data": {"delta": "Falling-back direct LLM response."}}
        yield {"type": "turn.ended", "data": {}}

    async def create_foreground_plan(*args, **kwargs):
        return {"planId": str(uuid4()), "summary": "Supervisor", "sessionId": kwargs.get("session_id", "session")}

    async def persist_handoff(*args, **kwargs):
        return None

    monkeypatch.setattr(orchestrator.coding_runtime, "is_configured", lambda: True)
    monkeypatch.setattr(orchestrator.coding_runtime, "create_session", AsyncMock(return_value={"sessionId": f"{domain}:workspace"}))
    monkeypatch.setattr(orchestrator.coding_runtime, "get_session", fake_get_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "send_message", AsyncMock(return_value={"accepted": True}))
    monkeypatch.setattr(orchestrator.coding_runtime, "stream_events", fake_stream_events)
    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(orchestrator, "_create_engineering_foreground_choreo_plan", create_foreground_plan)
    monkeypatch.setattr(orchestrator, "_persist_engineering_foreground_handoff", persist_handoff)

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain=domain,
        context={
            "business_profile_id": str(uuid4()),
            "chat_mode": "workspace",
            "sandbox_workspace_path": "/workspace/bp123",
        },
        messages=[{"role": "user", "content": "Add a meeting invite."}],
        system_prompt="workspace prompt",
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
    ):
        payloads.append(_parse_sse_line(line))

    # The supervisor announced the fallback.
    assert any(
        p.get("type") == "status_update"
        and p.get("label") == "Choreo Supervisor"
        and "Falling back to direct LLM" in str(p.get("detail") or "")
        for p in payloads
    )
    # The user got the direct-LLM answer instead of a raw runtime error.
    final_text = _collect_final_text(payloads)
    assert "Falling-back direct LLM response." in final_text
    assert not any(
        p.get("type") == "error" and p.get("error_code") == "coding_runtime_unavailable"
        for p in payloads
    )
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
@pytest.mark.parametrize("domain", ["finance", "growth", "legal"])
async def test_stream_chat_turn_retries_pi_with_choreo_retry_hint_on_missing_artifact(monkeypatch, domain: str):
    """Verifier→worker feedback loop running inline through code-runtime:
    Pi's first turn emits prose but no <antartifact>; the orchestrator
    diagnoses 'missing_artifact', emits a supervisor retry status row,
    sends a follow-up message to the same Pi session wrapping the hint
    in a <choreo_retry_hint> block, and resumes streaming. The second
    Pi turn emits the artifact and the chat completes cleanly."""
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    sent_messages: list = []
    stream_call_count = {"n": 0}

    async def fake_get_session(_session_id: str):
        # Bump event count so the second stream_events offset advances.
        return {"eventCount": stream_call_count["n"] * 10}

    async def fake_send_message(_session_id: str, request):
        sent_messages.append(request)
        return {"accepted": True}

    async def fake_stream_events(_session_id: str, *, offset: int = 0):
        stream_call_count["n"] += 1
        if stream_call_count["n"] == 1:
            # First Pi turn: prose only, no <antartifact>.
            yield {"type": "item.delta", "data": {"delta": "Here's the rough plan for the workbook."}}
            yield {"type": "turn.ended", "data": {"stopReason": "end_turn"}}
        else:
            # Retry turn: emit a proper artifact.
            yield {
                "type": "item.delta",
                "data": {
                    "delta": (
                        "<antartifact identifier='wb-1' type='application/json' title='Workbook'>"
                        "{\"rows\": [], \"capabilities\": {\"editable\": true}}"
                        "</antartifact>\n\n"
                        "Built the workbook with the corrected schema."
                    )
                },
            }
            yield {"type": "turn.ended", "data": {"stopReason": "end_turn"}}

    async def create_foreground_plan(*args, **kwargs):
        return {"planId": str(uuid4()), "summary": "Supervisor", "sessionId": kwargs.get("session_id", "session")}

    persisted_handoffs: list[dict] = []

    async def persist_handoff(*args, **kwargs):
        persisted_handoffs.append(kwargs)
        return None

    monkeypatch.setattr(orchestrator.coding_runtime, "is_configured", lambda: True)
    monkeypatch.setattr(orchestrator.coding_runtime, "create_session", AsyncMock(return_value={"sessionId": f"{domain}:workspace"}))
    monkeypatch.setattr(orchestrator.coding_runtime, "get_session", fake_get_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "send_message", fake_send_message)
    monkeypatch.setattr(orchestrator.coding_runtime, "stream_events", fake_stream_events)
    monkeypatch.setattr(orchestrator, "_create_engineering_foreground_choreo_plan", create_foreground_plan)
    monkeypatch.setattr(orchestrator, "_persist_engineering_foreground_handoff", persist_handoff)

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain=domain,
        context={
            "business_profile_id": str(uuid4()),
            "chat_mode": "workspace",
            "sandbox_workspace_path": "/workspace/bp123",
            "_active_skill": {
                # Generic artifact skill — avoid the financial_modeling
                # raw-artifact-blocked path that routes to a Choreo
                # dispatch instead of inline <antartifact> emission.
                # This test exercises the retry-hint loop, not the
                # workbook dispatch.
                "skill_id": f"{domain}_artifact_skill",
                "skill_name": "Workbook",
                "output_format": "artifact",
            },
        },
        messages=[{"role": "user", "content": "Build the workbook."}],
        system_prompt="workspace prompt",
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
    ):
        payloads.append(_parse_sse_line(line))

    # Pi was prompted twice (first + retry).
    assert stream_call_count["n"] == 2
    assert len(sent_messages) == 2

    # Retry message carries the Choreo retry hint envelope.
    retry_message = sent_messages[1]
    retry_message_text = getattr(retry_message, "message", "") or ""
    assert "<choreo_retry_hint>" in retry_message_text
    assert "missing_artifact" in retry_message_text
    assert "Authoritative feedback" in retry_message_text

    # Supervisor announced the self-correction with the diagnosis label.
    assert any(
        p.get("type") == "status_update"
        and p.get("label") == "Choreo Supervisor"
        and "verifier diagnosis" in str(p.get("detail") or "").lower()
        and "missing_artifact" in str(p.get("detail") or "")
        for p in payloads
    )

    # Verifier handoff persisted against verify-work with the diagnosis.
    verifier_failure_handoffs = [
        h for h in persisted_handoffs
        if h.get("target") == "verify-work" and h.get("status") == "error"
    ]
    assert verifier_failure_handoffs, "expected a FAILURE handoff for verify-work after diagnosis"
    failure_h = verifier_failure_handoffs[0]
    assert failure_h.get("verdict") == "verifier-failed"
    assert isinstance(failure_h.get("evidence"), dict)
    assert failure_h["evidence"].get("choreo_retry", {}).get("failure_mode") == "missing_artifact"

    # Durable runtime_checkpoint emitted at the retry boundary so a
    # mid-retry refresh can resume the loop. Structured payload, not
    # just prose.
    retry_checkpoints = [
        p for p in payloads
        if p.get("type") == "runtime_checkpoint"
        and isinstance(p.get("checkpoint"), dict)
        and p["checkpoint"].get("status") == "verifier_retry"
    ]
    assert retry_checkpoints, "expected a runtime_checkpoint(status=verifier_retry) at retry boundary"
    rc = retry_checkpoints[0]["checkpoint"]
    assert rc.get("failure_mode") == "missing_artifact"
    assert rc.get("attempt") == 2
    assert rc.get("plan_id")  # plan id surfaced from engineering_foreground_choreo

    # Paired visible "Checkpointing retry attempt N" supervisor row,
    # mirroring the supervisor-armed row from turn start.
    assert any(
        p.get("type") == "status_update"
        and p.get("label") == "Choreo Supervisor"
        and "Checkpointing retry attempt" in str(p.get("detail") or "")
        and "missing_artifact" in str(p.get("detail") or "")
        for p in payloads
    )

    # Final assistant content contains the retry's artifact.
    final_text = _collect_final_text(payloads)
    assert "<antartifact" in final_text or "Built the workbook" in final_text
    assert not any(
        p.get("type") == "error" and p.get("error_code") == "coding_runtime_unavailable"
        for p in payloads
    )
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
@pytest.mark.parametrize("domain", ["finance", "growth", "legal"])
async def test_stream_chat_turn_does_not_retry_widget_skill_without_antartifact(monkeypatch, domain: str):
    """Widget-based skills (Finance Task Status, Growth Overview, etc.)
    finish through tool call results and ext-app cards rather than
    <antartifact> markup. The verifier diagnosis MUST NOT flag those
    turns as missing_artifact — otherwise we get a spurious Pi retry
    that concatenates onto the (valid) first response and corrupts the
    chat surface."""
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    sent_messages: list = []
    stream_call_count = {"n": 0}

    async def fake_get_session(_session_id: str):
        return {"eventCount": 0}

    async def fake_send_message(_session_id: str, request):
        sent_messages.append(request)
        return {"accepted": True}

    async def fake_stream_events(_session_id: str, *, offset: int = 0):
        stream_call_count["n"] += 1
        # Widget skill turn: tool call result with a card, then prose
        # summary, no <antartifact>.
        yield {
            "type": "tool_call_result",
            "data": {
                "tool_name": "run_finance_task_status",
                "tool_call_id": "tc-1",
                "result": {"success": True, "_extAppCards": [{"cardId": "card-1"}]},
            },
        }
        yield {"type": "item.delta", "data": {"delta": "Your April close is at 2% complete. Want me to pull more detail?"}}
        yield {"type": "turn.ended", "data": {"stopReason": "end_turn"}}

    async def create_foreground_plan(*args, **kwargs):
        return {"planId": str(uuid4()), "summary": "Supervisor", "sessionId": kwargs.get("session_id", "session")}

    async def persist_handoff(*args, **kwargs):
        return None

    monkeypatch.setattr(orchestrator.coding_runtime, "is_configured", lambda: True)
    monkeypatch.setattr(orchestrator.coding_runtime, "create_session", AsyncMock(return_value={"sessionId": f"{domain}:workspace"}))
    monkeypatch.setattr(orchestrator.coding_runtime, "get_session", fake_get_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "send_message", fake_send_message)
    monkeypatch.setattr(orchestrator.coding_runtime, "stream_events", fake_stream_events)
    monkeypatch.setattr(orchestrator, "_create_engineering_foreground_choreo_plan", create_foreground_plan)
    monkeypatch.setattr(orchestrator, "_persist_engineering_foreground_handoff", persist_handoff)

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain=domain,
        context={
            "business_profile_id": str(uuid4()),
            "chat_mode": "workspace",
            "sandbox_workspace_path": "/workspace/bp123",
            "_active_skill": {
                "skill_id": "finance_task_status" if domain == "finance" else f"{domain}_overview",
                "skill_name": "Status",
                "output_format": "widget",
            },
        },
        messages=[{"role": "user", "content": "Show me the current status."}],
        system_prompt="workspace prompt",
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
    ):
        payloads.append(_parse_sse_line(line))

    # Pi was prompted exactly once — no retry triggered.
    assert stream_call_count["n"] == 1
    assert len(sent_messages) == 1

    # No "Retrying with verifier diagnosis" status row.
    assert not any(
        p.get("type") == "status_update"
        and p.get("label") == "Choreo Supervisor"
        and "verifier diagnosis" in str(p.get("detail") or "").lower()
        for p in payloads
    )
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
async def test_stream_chat_turn_reuses_existing_runtime_session_without_recreating(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    runtime_session_id = "engineering:workspace:repo:tosi-n--smart-form:schema:wsrepo-v4"

    async def fake_stream_events(_session_id: str, *, offset: int = 0):
        assert _session_id == runtime_session_id
        assert offset == 9
        yield {"type": "item.delta", "data": {"delta": "Continuing the existing runtime session."}}
        yield {"type": "turn.ended", "data": {}}

    create_session = AsyncMock(return_value={"sessionId": runtime_session_id})
    get_session = AsyncMock(return_value={"eventCount": 9})
    send_message = AsyncMock(return_value={"accepted": True})
    resolve_repo_context = AsyncMock(side_effect=AssertionError("repo resolution should not run on resumed session"))

    monkeypatch.setattr(orchestrator.coding_runtime, "is_configured", lambda: True)
    monkeypatch.setattr(orchestrator.coding_runtime, "create_session", create_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "get_session", get_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "send_message", send_message)
    monkeypatch.setattr(orchestrator.coding_runtime, "stream_events", fake_stream_events)
    monkeypatch.setattr(orchestrator, "_resolve_workspace_repo_context", resolve_repo_context)

    events: list[dict] = []
    async for event in orchestrator._iter_coding_runtime_events(
        domain="engineering",
        context={
            "business_profile_id": str(uuid4()),
            "chat_mode": "workspace",
            "chat_session_id": "engineering:workspace",
            "sandbox_workspace_path": "/workspace/bp123",
            "resume_runtime_session_id": runtime_session_id,
            "resume_runtime_checkpoint": {
                "runtimeSessionId": runtime_session_id,
                "repo_root": "/workspace/bp123/smart-form",
                "runtimeLane": "code-runtime",
                "status": "awaiting_input",
            },
        },
        prompt="continue",
        system_prompt="workspace prompt",
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
    ):
        events.append(event)

    create_session.assert_not_called()
    resolve_repo_context.assert_not_called()
    get_session.assert_awaited_once_with(runtime_session_id)
    send_message.assert_awaited_once()
    checkpoint = next(
        (event.get("data") or {}).get("checkpoint")
        for event in events
        if event.get("type") == "runtime_checkpoint"
    )
    assert checkpoint["session_id"] == runtime_session_id
    assert checkpoint["repo_root"] == "/workspace/bp123/smart-form"
    assert checkpoint["session_reused"] is True
    assert any(
        event.get("type") == "item.delta"
        and (event.get("data") or {}).get("delta") == "Continuing the existing runtime session."
        for event in events
    )


@pytest.mark.asyncio
async def test_stream_chat_turn_reports_code_runtime_for_engineering_remote_session_lane(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_prompt_events(**kwargs) -> AsyncGenerator[dict, None]:
        yield {"type": "item.delta", "data": {"delta": "Inspecting the task now."}}
        yield {"type": "turn.ended", "data": {}}

    async def fake_iter_events_with_idle_timeout(*, source, idle_timeout_seconds):
        async for event in source:
            yield event

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.iter_prompt_events",
        fake_iter_prompt_events,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_events_with_idle_timeout",
        fake_iter_events_with_idle_timeout,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        AsyncMock(return_value=("sandbox-session-eng-1", False)),
    )

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="engineering",
        context={
            "business_profile_id": str(uuid4()),
            "sandbox_enabled": True,
            "sandbox_mode": "force",
        },
        messages=[{"role": "user", "content": "investigate this task"}],
        system_prompt="engineering prompt",
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
    ):
        payloads.append(_parse_sse_line(line))

    assert any(
        p.get("type") == "runtime_selected"
        and p.get("runtime_lane") == "code-runtime"
        and p.get("runtime_label") == "code-runtime"
        for p in payloads
    )
    assert "Inspecting the task now." in _collect_final_text(payloads)


@pytest.mark.asyncio
async def test_resolve_workspace_repo_context_uses_task_ticket_repo_url(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    business_profile_id = uuid4()
    owner_user_id = uuid4()
    acting_user_id = uuid4()
    task_id = uuid4()
    task = SimpleNamespace(
        id=task_id,
        business_profile_id=business_profile_id,
        deleted_at=None,
        summary="[LINEAR] FE-1 Frontend Setup",
        extracted_data={
            "linear": {
                "description": "Repo: https://github.com/tosi-n/smart-form\nBuild the React frontend.",
                "identifier": "FE-1",
            }
        },
    )
    db = AsyncMock()
    db.execute.side_effect = [
        _ScalarsResult([task]),  # Task lookup by context.task_id
        _ScalarsResult([]),      # No fuzzy Linear issue match needed
        _ScalarsResult([]),      # No GitHub links attached to the task yet
    ]
    get_config = AsyncMock(return_value=SimpleNamespace(owner_user_id=owner_user_id))
    monkeypatch.setattr(
        "app.services.capabilities_gateway._get_engineering_integration_config",
        get_config,
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway._resolve_github_access_token",
        AsyncMock(return_value="ghs_test_token"),
    )

    repo_context = await orchestrator._resolve_workspace_repo_context(
        db=db,
        business_profile_id=business_profile_id,
        current_user={"id": str(acting_user_id)},
        context={"task_id": str(task_id)},
        prompt="Work on the frontend setup ticket.",
        workspace_path="/workspace/tenant123",
    )

    assert repo_context is not None
    assert repo_context.full_name == "tosi-n/smart-form"
    assert repo_context.clone_path == "/workspace/tenant123/smart-form"
    assert repo_context.access_token == "ghs_test_token"
    assert repo_context.integration_owner_user_id == owner_user_id
    get_config.assert_awaited_once_with(
        db=db,
        business_profile_id=business_profile_id,
        provider="github_mcp",
        current_user={"id": str(acting_user_id)},
        repo_full_name="tosi-n/smart-form",
    )


@pytest.mark.asyncio
async def test_resolve_workspace_repo_context_uses_pinned_task_ids_for_workspace_threads(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    business_profile_id = uuid4()
    owner_user_id = uuid4()
    task_id = uuid4()
    task = SimpleNamespace(
        id=task_id,
        business_profile_id=business_profile_id,
        deleted_at=None,
        summary="[LINEAR] FE-1 Frontend Setup",
        extracted_data={
            "linear": {
                "description": "Repo: https://github.com/tosi-n/smart-form\nBuild the React frontend.",
                "identifier": "FE-1",
            }
        },
    )
    db = AsyncMock()
    db.execute.side_effect = [
        _ScalarsResult([task]),  # Task lookup by context.task_ids
        _ScalarsResult([]),      # No fuzzy Linear issue match needed
        _ScalarsResult([]),      # No GitHub links attached to the task yet
    ]
    monkeypatch.setattr(
        "app.services.capabilities_gateway._get_engineering_integration_config",
        AsyncMock(return_value=SimpleNamespace(owner_user_id=owner_user_id)),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway._resolve_github_access_token",
        AsyncMock(return_value="ghs_test_token"),
    )

    repo_context = await orchestrator._resolve_workspace_repo_context(
        db=db,
        business_profile_id=business_profile_id,
        current_user={"id": str(uuid4())},
        context={
            "task_id": f"workspace:engineering:{business_profile_id}:2026-04",
            "task_ids": [str(task_id)],
        },
        prompt="Work on the frontend setup ticket.",
        workspace_path="/workspace/tenant123",
    )

    assert repo_context is not None
    assert repo_context.full_name == "tosi-n/smart-form"
    assert repo_context.clone_path == "/workspace/tenant123/smart-form"
    assert repo_context.access_token == "ghs_test_token"
    assert repo_context.integration_owner_user_id == owner_user_id


@pytest.mark.asyncio
async def test_resolve_workspace_repo_context_uses_pinned_task_payload_when_task_ids_missing(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    business_profile_id = uuid4()
    owner_user_id = uuid4()
    task_id = uuid4()
    task = SimpleNamespace(
        id=task_id,
        business_profile_id=business_profile_id,
        deleted_at=None,
        summary="[LINEAR] FE-1 Frontend Setup",
        extracted_data={
            "linear": {
                "description": "Repo: https://github.com/tosi-n/smart-form\nBuild the React frontend.",
                "identifier": "FE-1",
            }
        },
    )
    db = AsyncMock()
    db.execute.side_effect = [
        _ScalarsResult([task]),  # Task lookup by pinned task ids
        _ScalarsResult([]),      # No fuzzy Linear issue match needed
        _ScalarsResult([]),      # No GitHub links attached to the task yet
    ]
    monkeypatch.setattr(
        "app.services.capabilities_gateway._get_engineering_integration_config",
        AsyncMock(return_value=SimpleNamespace(owner_user_id=owner_user_id)),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway._resolve_github_access_token",
        AsyncMock(return_value="ghs_test_token"),
    )

    repo_context = await orchestrator._resolve_workspace_repo_context(
        db=db,
        business_profile_id=business_profile_id,
        current_user={"id": str(uuid4())},
        context={
            "task_id": f"workspace:engineering:{business_profile_id}:2026-04",
            "pinned_tasks": [{"id": str(task_id), "summary": task.summary}],
        },
        prompt="Work on the frontend setup ticket.",
        workspace_path="/workspace/tenant123",
    )

    assert repo_context is not None
    assert repo_context.full_name == "tosi-n/smart-form"
    assert repo_context.clone_path == "/workspace/tenant123/smart-form"
    assert repo_context.access_token == "ghs_test_token"
    assert repo_context.integration_owner_user_id == owner_user_id


@pytest.mark.asyncio
async def test_resolve_workspace_repo_context_fuzzy_matches_workspace_ticket_prompt(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    business_profile_id = uuid4()
    owner_user_id = uuid4()
    task_id = uuid4()
    issue = SimpleNamespace(
        business_profile_id=business_profile_id,
        identifier="STM-13",
        title="[SBCCI] FE-1: Frontend Setup",
        description="Repo: https://github.com/tosi-n/smart-form\nLinear issue for frontend setup.",
        url="https://linear.app/stimulir/issue/STM-13/sbcci-fe-1-frontend-setup",
        team_name="Stimulir",
        project_name="SBCCI",
        assignee_name="Tosin",
    )
    task = SimpleNamespace(
        id=task_id,
        business_profile_id=business_profile_id,
        deleted_at=None,
        task_type="research",
        status="pending",
        summary="[LINEAR] STM-13 [SBCCI] FE-1: Frontend Setup",
        extracted_data={
            "description": "Repo: https://github.com/tosi-n/smart-form\nBuild the React frontend.",
            "linear": {
                "identifier": "STM-13",
                "description": "Repo: https://github.com/tosi-n/smart-form\nBuild the React frontend.",
                "url": "https://linear.app/stimulir/issue/STM-13/sbcci-fe-1-frontend-setup",
            },
            "external_url": "https://linear.app/stimulir/issue/STM-13/sbcci-fe-1-frontend-setup",
        },
    )
    db = AsyncMock()
    db.execute.side_effect = [
        _ScalarOneResult(None),   # Exact issue lookup by FE-1 misses
        _ScalarsResult([issue]),  # Fuzzy issue search by prompt/title
        _ScalarsResult([task]),   # Fuzzy engineering task search
        _ScalarsResult([]),       # No GitHub links attached to the task yet
    ]
    monkeypatch.setattr(
        "app.services.capabilities_gateway._get_engineering_integration_config",
        AsyncMock(return_value=SimpleNamespace(owner_user_id=owner_user_id)),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway._resolve_github_access_token",
        AsyncMock(return_value="ghs_test_token"),
    )

    repo_context = await orchestrator._resolve_workspace_repo_context(
        db=db,
        business_profile_id=business_profile_id,
        current_user={"id": str(uuid4())},
        context={"task_id": "workspace:engineering:test"},
        prompt="Can you work on ticket [SBCCI] FE-1: Frontend Setup, let start coding and commit to the branch as required, then create a draft PR",
        workspace_path="/workspace/tenant123",
    )

    assert repo_context is not None
    assert repo_context.full_name == "tosi-n/smart-form"
    assert repo_context.clone_path == "/workspace/tenant123/smart-form"
    assert repo_context.access_token == "ghs_test_token"
    assert repo_context.integration_owner_user_id == owner_user_id


@pytest.mark.asyncio
async def test_workspace_coding_runtime_bootstraps_repo_before_first_message(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    business_profile_id = uuid4()
    user_id = uuid4()
    stream_event_calls: list[tuple[str, int]] = []
    repo_context = SimpleNamespace(
        owner="tosi-n",
        name="smart-form",
        full_name="tosi-n/smart-form",
        clone_path="/workspace/bp123/smart-form",
        access_token="ghs_test_token",
        integration_owner_user_id=user_id,
    )

    async def fake_stream_events(_session_id: str, *, offset: int = 0):
        stream_event_calls.append((_session_id, offset))
        yield {"type": "item.delta", "data": {"delta": "Repo ready"}}
        yield {"type": "turn.ended", "data": {}}

    create_session = AsyncMock(return_value={"sessionId": "engineering:workspace"})
    get_session = AsyncMock(side_effect=[_runtime_not_found(), {"eventCount": 4}])
    send_message = AsyncMock(return_value={"accepted": True})
    ensure_workspace_exists = AsyncMock(return_value=None)
    clone_repo_for_session = AsyncMock(return_value={"importedToWorkspaceFs": True, "importedFileCount": 42})
    mcp_bootstrap = AsyncMock(return_value=None)
    resolve_repo_context = AsyncMock(return_value=repo_context)

    monkeypatch.setattr(orchestrator.coding_runtime, "is_configured", lambda: True)
    monkeypatch.setattr(orchestrator.coding_runtime, "create_session", create_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "get_session", get_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "send_message", send_message)
    monkeypatch.setattr(orchestrator.coding_runtime, "stream_events", fake_stream_events)
    monkeypatch.setattr(orchestrator, "_resolve_workspace_repo_context", resolve_repo_context)
    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.ensure_workspace_exists",
        ensure_workspace_exists,
    )
    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.clone_repo_for_session",
        clone_repo_for_session,
    )
    monkeypatch.setattr("app.services.mcp_bootstrap.bootstrap_engineering_ops_mcp_files", mcp_bootstrap)

    events: list[dict] = []
    async for event in orchestrator._iter_coding_runtime_events(
        domain="engineering",
        context={
            "business_profile_id": str(business_profile_id),
            "chat_mode": "workspace",
            "chat_session_id": "engineering:workspace",
            "sandbox_workspace_path": "/workspace/bp123",
        },
        prompt="Work on FE-1.",
        system_prompt="workspace prompt",
        db=AsyncMock(),
        current_user={"id": str(user_id)},
    ):
        events.append(event)

    request = create_session.await_args.args[0]
    assert request.cwd == "/workspace/bp123/smart-form"
    assert request.session_id == "engineering:workspace:repo:tosi-n--smart-form:schema:wsrepo-v4"
    assert any(
        event.get("type") == "runtime_checkpoint"
        and ((event.get("data") or {}).get("checkpoint") or {}).get("session_id") == request.session_id
        and ((event.get("data") or {}).get("checkpoint") or {}).get("repo_root") == "/workspace/bp123/smart-form"
        for event in events
    )
    ensure_workspace_exists.assert_awaited_once_with(
        "engineering:workspace:repo:tosi-n--smart-form:schema:wsrepo-v4",
        workspace_path="/workspace/bp123",
    )
    mcp_bootstrap.assert_awaited_once()
    clone_repo_for_session.assert_awaited_once_with(
        "engineering:workspace:repo:tosi-n--smart-form:schema:wsrepo-v4",
        owner="tosi-n",
        name="smart-form",
        clone_path="/workspace/bp123/smart-form",
        access_token="ghs_test_token",
    )
    assert get_session.await_args_list[0].args == ("engineering:workspace:repo:tosi-n--smart-form:schema:wsrepo-v4",)
    assert get_session.await_args_list[1].args == ("engineering:workspace:repo:tosi-n--smart-form:schema:wsrepo-v4",)
    send_message.assert_awaited_once()
    assert stream_event_calls == [("engineering:workspace:repo:tosi-n--smart-form:schema:wsrepo-v4", 4)]
    assert any(
        event.get("type") == "item.delta"
        and (event.get("data") or {}).get("delta") == "Repo ready"
        for event in events
    )


@pytest.mark.asyncio
async def test_workspace_coding_runtime_normalizes_bare_workspace_to_tenant_root(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    business_profile_id = uuid4()
    user_id = uuid4()
    tenant_root = f"/workspace/{str(business_profile_id).replace('-', '')[:12]}"
    repo_root = f"{tenant_root}/smart-form"

    async def fake_resolve_repo_context(**kwargs):
        assert kwargs["workspace_path"] == tenant_root
        return SimpleNamespace(
            owner="tosi-n",
            name="smart-form",
            full_name="tosi-n/smart-form",
            clone_path=f"{kwargs['workspace_path']}/smart-form",
            access_token="ghs_test_token",
            integration_owner_user_id=user_id,
        )

    async def fake_stream_events(_session_id: str, *, offset: int = 0):
        yield {"type": "item.delta", "data": {"delta": "Repo ready"}}
        yield {"type": "turn.ended", "data": {}}

    create_session = AsyncMock(return_value={"sessionId": "engineering:workspace"})
    get_session = AsyncMock(side_effect=[_runtime_not_found(), {"eventCount": 0, "metadata": {"cwd": repo_root}}])
    send_message = AsyncMock(return_value={"accepted": True})
    ensure_workspace_exists = AsyncMock(return_value=None)
    clone_repo_for_session = AsyncMock(return_value={"importedToWorkspaceFs": True})
    mcp_bootstrap = AsyncMock(return_value=None)

    monkeypatch.setattr(orchestrator.coding_runtime, "is_configured", lambda: True)
    monkeypatch.setattr(orchestrator.coding_runtime, "create_session", create_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "get_session", get_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "send_message", send_message)
    monkeypatch.setattr(orchestrator.coding_runtime, "stream_events", fake_stream_events)
    monkeypatch.setattr(orchestrator, "_resolve_workspace_repo_context", fake_resolve_repo_context)
    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.ensure_workspace_exists",
        ensure_workspace_exists,
    )
    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.clone_repo_for_session",
        clone_repo_for_session,
    )
    monkeypatch.setattr("app.services.mcp_bootstrap.bootstrap_engineering_ops_mcp_files", mcp_bootstrap)

    events: list[dict] = []
    async for event in orchestrator._iter_coding_runtime_events(
        domain="engineering",
        context={
            "business_profile_id": str(business_profile_id),
            "chat_mode": "workspace",
            "chat_session_id": "engineering:workspace",
            "sandbox_workspace_path": "/workspace",
        },
        prompt="Work on FE-1.",
        system_prompt="workspace prompt",
        db=AsyncMock(),
        current_user={"id": str(user_id)},
    ):
        events.append(event)

    request = create_session.await_args.args[0]
    assert request.cwd == repo_root
    assert request.metadata["tenantWorkspaceRoot"] == tenant_root
    ensure_workspace_exists.assert_awaited_once_with(
        "engineering:workspace:repo:tosi-n--smart-form:schema:wsrepo-v4",
        workspace_path=tenant_root,
    )
    clone_repo_for_session.assert_awaited_once_with(
        "engineering:workspace:repo:tosi-n--smart-form:schema:wsrepo-v4",
        owner="tosi-n",
        name="smart-form",
        clone_path=repo_root,
        access_token="ghs_test_token",
    )
    assert any(
        event.get("type") == "runtime_checkpoint"
        and ((event.get("data") or {}).get("checkpoint") or {}).get("repo_root") == repo_root
        for event in events
    )


@pytest.mark.asyncio
async def test_workspace_coding_runtime_recreates_session_when_cwd_drifts(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    business_profile_id = uuid4()
    user_id = uuid4()
    tenant_root = f"/workspace/{str(business_profile_id).replace('-', '')[:12]}"
    repo_root = f"{tenant_root}/smart-form"
    session_id = "engineering:workspace:repo:tosi-n--smart-form:schema:wsrepo-v4"
    repo_context = SimpleNamespace(
        owner="tosi-n",
        name="smart-form",
        full_name="tosi-n/smart-form",
        clone_path=repo_root,
        access_token="ghs_test_token",
        integration_owner_user_id=user_id,
    )

    async def fake_stream_events(_session_id: str, *, offset: int = 0):
        yield {"type": "item.delta", "data": {"delta": "Repaired and ready"}}
        yield {"type": "turn.ended", "data": {}}

    create_session = AsyncMock(return_value={"sessionId": session_id})
    get_session = AsyncMock(
        side_effect=[
            {"eventCount": 8, "metadata": {"cwd": "/workspace/smart-form"}},
            {"eventCount": 0, "metadata": {"cwd": repo_root}},
        ]
    )
    delete_session = AsyncMock(return_value=None)
    send_message = AsyncMock(return_value={"accepted": True})
    ensure_workspace_exists = AsyncMock(return_value=None)
    clone_repo_for_session = AsyncMock(return_value={"importedToWorkspaceFs": True})
    mcp_bootstrap = AsyncMock(return_value=None)
    resolve_repo_context = AsyncMock(return_value=repo_context)

    monkeypatch.setattr(orchestrator.coding_runtime, "is_configured", lambda: True)
    monkeypatch.setattr(orchestrator.coding_runtime, "create_session", create_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "get_session", get_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "delete_session", delete_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "send_message", send_message)
    monkeypatch.setattr(orchestrator.coding_runtime, "stream_events", fake_stream_events)
    monkeypatch.setattr(orchestrator, "_resolve_workspace_repo_context", resolve_repo_context)
    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.ensure_workspace_exists",
        ensure_workspace_exists,
    )
    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.clone_repo_for_session",
        clone_repo_for_session,
    )
    monkeypatch.setattr("app.services.mcp_bootstrap.bootstrap_engineering_ops_mcp_files", mcp_bootstrap)

    events: list[dict] = []
    async for event in orchestrator._iter_coding_runtime_events(
        domain="engineering",
        context={
            "business_profile_id": str(business_profile_id),
            "chat_mode": "workspace",
            "chat_session_id": "engineering:workspace",
            "sandbox_workspace_path": "/workspace",
        },
        prompt="Work on FE-1.",
        system_prompt="workspace prompt",
        db=AsyncMock(),
        current_user={"id": str(user_id)},
    ):
        events.append(event)

    delete_session.assert_awaited_once_with(session_id)
    create_session.assert_awaited_once()
    assert create_session.await_args.args[0].cwd == repo_root
    assert any(
        event.get("type") == "status_update"
        and (event.get("data") or {}).get("label") == "Workspace FS Repaired"
        for event in events
    )
    assert ensure_workspace_exists.await_args.kwargs["workspace_path"] == tenant_root
    assert clone_repo_for_session.await_args.kwargs["clone_path"] == repo_root


@pytest.mark.asyncio
async def test_workspace_coding_runtime_uses_scratch_when_no_repo_is_resolved(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    create_session = AsyncMock(return_value={"sessionId": "engineering:workspace"})
    get_session = AsyncMock(side_effect=[_runtime_not_found(), {"eventCount": 0}])
    send_message = AsyncMock(return_value={"accepted": True})
    ensure_workspace_exists = AsyncMock(return_value=None)
    clone_repo_for_session = AsyncMock(return_value={"importedToWorkspaceFs": True})
    mcp_bootstrap = AsyncMock(return_value=None)

    async def fake_stream_events(_session_id: str, *, offset: int = 0):
        yield {"type": "item.delta", "data": {"delta": "Scratch ready"}}
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(orchestrator.coding_runtime, "is_configured", lambda: True)
    monkeypatch.setattr(orchestrator.coding_runtime, "create_session", create_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "get_session", get_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "send_message", send_message)
    monkeypatch.setattr(orchestrator.coding_runtime, "stream_events", fake_stream_events)
    monkeypatch.setattr(orchestrator, "_resolve_workspace_repo_context", AsyncMock(return_value=None))
    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.ensure_workspace_exists",
        ensure_workspace_exists,
    )
    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.clone_repo_for_session",
        clone_repo_for_session,
    )
    monkeypatch.setattr("app.services.mcp_bootstrap.bootstrap_engineering_ops_mcp_files", mcp_bootstrap)

    events: list[dict] = []
    async for event in orchestrator._iter_coding_runtime_events(
        domain="engineering",
        context={
            "business_profile_id": str(uuid4()),
            "chat_mode": "workspace",
            "chat_session_id": "engineering:workspace",
            "sandbox_workspace_path": "/workspace/bp123",
        },
        prompt="Work on FE-1.",
        system_prompt="workspace prompt",
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
    ):
        events.append(event)

    request = create_session.await_args.args[0]
    assert request.session_id == "engineering:workspace:scratch:schema:wsscratch-v1"
    assert request.cwd == "/workspace/bp123"
    assert request.metadata["workspaceMode"] == "scratch"
    ensure_workspace_exists.assert_awaited_once_with(
        "engineering:workspace:scratch:schema:wsscratch-v1",
        workspace_path="/workspace/bp123",
    )
    clone_repo_for_session.assert_not_called()
    send_message.assert_awaited_once()
    assert any(
        event.get("type") == "status_update"
        and (event.get("data") or {}).get("label") == "Scratch Agent OS Workspace"
        for event in events
    )
    assert any(
        event.get("type") == "item.delta"
        and (event.get("data") or {}).get("delta") == "Scratch ready"
        for event in events
    )


@pytest.mark.asyncio
async def test_workspace_coding_runtime_injects_advisory_skill_contract(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    create_session = AsyncMock(return_value={"sessionId": "engineering:workspace"})
    get_session = AsyncMock(side_effect=[_runtime_not_found(), {"eventCount": 0}])
    send_message = AsyncMock(return_value={"accepted": True})
    ensure_workspace_exists = AsyncMock(return_value=None)
    mcp_bootstrap = AsyncMock(return_value=None)

    async def fake_stream_events(_session_id: str, *, offset: int = 0):
        yield {"type": "item.delta", "data": {"delta": "HybrIE usage plan ready."}}
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(orchestrator.coding_runtime, "is_configured", lambda: True)
    monkeypatch.setattr(orchestrator.coding_runtime, "create_session", create_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "get_session", get_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "send_message", send_message)
    monkeypatch.setattr(orchestrator.coding_runtime, "stream_events", fake_stream_events)
    monkeypatch.setattr(orchestrator, "_resolve_workspace_repo_context", AsyncMock(return_value=None))
    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.ensure_workspace_exists",
        ensure_workspace_exists,
    )
    monkeypatch.setattr("app.services.mcp_bootstrap.bootstrap_engineering_ops_mcp_files", mcp_bootstrap)

    events: list[dict] = []
    async for event in orchestrator._iter_coding_runtime_events(
        domain="engineering",
        context={
            "business_profile_id": str(uuid4()),
            "chat_mode": "workspace",
            "chat_session_id": "engineering:workspace",
            "sandbox_workspace_path": "/workspace/bp123",
            "coding_intent": "implementation",
            "_active_skill": {
                "skill_id": "hybrie_usage_economics_calculator",
                "skill_name": "Hybrie Usage Economics Calculator",
                "output_format": "prose",
            },
        },
        prompt=(
            "Use the Hybrie usage economics calculator skill. Build a monthly pricing projection "
            "for 50 users."
        ),
        system_prompt="workspace prompt",
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
    ):
        events.append(event)

    session_request = create_session.await_args.args[0]
    message_request = send_message.await_args.args[1]
    assert session_request.metadata["activeSkill"]["id"] == "hybrie_usage_economics_calculator"
    assert session_request.metadata["activeSkill"]["runtimeMode"] == "advisory_skill_response"
    assert message_request.metadata["activeSkill"]["id"] == "hybrie_usage_economics_calculator"
    assert "workspace_advisory_skill_contract" in str(message_request.system_prompt)
    assert "not a repository implementation task" in str(message_request.system_prompt)
    assert "Do NOT run bash/shell commands" in str(message_request.system_prompt)
    assert any(
        event.get("type") == "item.delta"
        and (event.get("data") or {}).get("delta") == "HybrIE usage plan ready."
        for event in events
    )


@pytest.mark.asyncio
async def test_workspace_coding_runtime_retries_advisory_skill_no_visible_output(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    create_session = AsyncMock(return_value={"sessionId": "engineering:workspace"})
    get_session = AsyncMock(side_effect=[_runtime_not_found(), {"eventCount": 0}, {"eventCount": 3}])
    send_message = AsyncMock(return_value={"accepted": True})
    ensure_workspace_exists = AsyncMock(return_value=None)
    mcp_bootstrap = AsyncMock(return_value=None)
    stream_attempt = 0

    async def fake_stream_events(_session_id: str, *, offset: int = 0):
        nonlocal stream_attempt
        stream_attempt += 1
        if stream_attempt == 1:
            yield {
                "type": "error",
                "data": {
                    "message": "Pi completed the Agent OS turn without visible output. Direct HybrIE fallback is disabled.",
                    "code": "agent_os_pi_no_visible_output",
                },
            }
            return
        yield {"type": "item.delta", "data": {"delta": "HybrIE integration plan delivered."}}
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(orchestrator.coding_runtime, "is_configured", lambda: True)
    monkeypatch.setattr(orchestrator.coding_runtime, "create_session", create_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "get_session", get_session)
    monkeypatch.setattr(orchestrator.coding_runtime, "send_message", send_message)
    monkeypatch.setattr(orchestrator.coding_runtime, "stream_events", fake_stream_events)
    monkeypatch.setattr(orchestrator, "_resolve_workspace_repo_context", AsyncMock(return_value=None))
    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.ensure_workspace_exists",
        ensure_workspace_exists,
    )
    monkeypatch.setattr("app.services.mcp_bootstrap.bootstrap_engineering_ops_mcp_files", mcp_bootstrap)

    events: list[dict] = []
    async for event in orchestrator._iter_coding_runtime_events(
        domain="engineering",
        context={
            "business_profile_id": str(uuid4()),
            "chat_mode": "workspace",
            "chat_session_id": "engineering:workspace",
            "sandbox_workspace_path": "/workspace/bp123",
            "_active_skill": {
                "skill_id": "hybrie_multimodal_integration",
                "skill_name": "Hybrie Multimodal Integration",
                "output_format": "prose",
            },
        },
        prompt="Use the Hybrie multimodal integration skill. Plan a Hybrie integration for Acme.",
        system_prompt="workspace prompt",
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
    ):
        events.append(event)

    assert send_message.await_count == 2
    retry_request = send_message.await_args_list[1].args[1]
    assert "advisory_skill_retry_instruction" in retry_request.message
    assert retry_request.metadata["retryReason"] == "advisory_skill_no_visible_output"
    assert any(
        event.get("type") == "status_update"
        and (event.get("data") or {}).get("detail") == "Retrying active skill response through code-runtime"
        for event in events
    )
    assert not any(event.get("type") == "error" for event in events)
    assert any(
        event.get("type") == "item.delta"
        and (event.get("data") or {}).get("delta") == "HybrIE integration plan delivered."
        for event in events
    )


@pytest.mark.asyncio
async def test_engineering_workspace_choreo_supervisor_reports_unconfigured_runtime(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    business_profile_id = uuid4()
    create_foreground_plan = AsyncMock(
        return_value={
            "planId": "11111111-1111-1111-1111-111111111111",
            "summary": "Engineering Choreo supervisor",
            "sessionId": "chat-engineering-unconfigured",
        }
    )
    persist_handoff = AsyncMock(return_value=None)
    monkeypatch.setattr(orchestrator.coding_runtime, "is_configured", lambda: False)
    monkeypatch.setattr(orchestrator, "_create_engineering_foreground_choreo_plan", create_foreground_plan)
    monkeypatch.setattr(orchestrator, "_persist_engineering_foreground_handoff", persist_handoff)

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="engineering",
        context={
            "business_profile_id": str(business_profile_id),
            "chat_mode": "workspace",
        },
        messages=[{"role": "user", "content": "Read the repo and explain the root cause by file."}],
        system_prompt="workspace prompt",
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
    ):
        payloads.append(_parse_sse_line(line))

    assert any(
        p.get("type") == "tool_call_start"
        and p.get("tool_name") == "choreo_supervisor"
        for p in payloads
    )
    assert any(
        p.get("type") == "error"
        and p.get("error_code") == "coding_runtime_unavailable"
        for p in payloads
    )
    assert any(
        call.kwargs.get("target") == "implement-with-pi"
        and call.kwargs.get("status") == "error"
        for call in persist_handoff.await_args_list
    )
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
async def test_stream_chat_turn_emits_skill_matched_without_skill_activated_when_no_tool_intent(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    update_outcome_mock = AsyncMock()

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        yield {"type": "item.delta", "data": {"delta": "I can help with that."}}
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(
        orchestrator,
        "_iter_direct_llm_events",
        fake_iter_direct_llm_events,
    )
    monkeypatch.setattr(
        orchestrator_module,
        "_update_skill_execution_outcome_durable",
        update_outcome_mock,
    )

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context={
            "business_profile_id": str(uuid4()),
            "_active_skill": {"skill_id": "invoice_chase", "skill_name": "Invoice chase", "output_format": "tool_intents"},
            "_skill_execution_id": str(uuid4()),
        },
        messages=[{"role": "user", "content": "chase this invoice"}],
        system_prompt=None,
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
    ):
        payloads.append(_parse_sse_line(line))

    assert any(
        p.get("type") == "runtime_selected"
        and p.get("runtime_lane") == "skill"
        and p.get("runtime_label") == "Invoice chase"
        for p in payloads
    )
    assert any(p.get("type") == "skill_matched" and p.get("skill_id") == "invoice_chase" for p in payloads)
    assert not any(p.get("type") == "skill_activated" for p in payloads)
    update_outcome_mock.assert_awaited_once()
    assert update_outcome_mock.await_args.kwargs["outcome"] == "no_tool_intent"


@pytest.mark.asyncio
async def test_stream_chat_turn_marks_inline_widget_skill_completed_after_stream(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    update_outcome_mock = AsyncMock()

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        yield {"type": "item.delta", "data": {"delta": "<div style=\"padding:12px\">Widget</div>"}}
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(
        orchestrator_module,
        "_update_skill_execution_outcome_durable",
        update_outcome_mock,
    )

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context={
            "business_profile_id": str(uuid4()),
            "_active_skill": {
                "skill_id": "finance_dashboard_widget",
                "skill_name": "Finance dashboard widget",
                "output_format": "inline_widget",
            },
            "_skill_execution_id": str(uuid4()),
        },
        messages=[{"role": "user", "content": "show the dashboard widget"}],
        system_prompt=None,
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
    ):
        payloads.append(_parse_sse_line(line))

    assert any(p.get("type") == "skill_matched" and p.get("skill_id") == "finance_dashboard_widget" for p in payloads)
    update_outcome_mock.assert_awaited_once()
    assert update_outcome_mock.await_args.kwargs["outcome"] == "completed"


@pytest.mark.asyncio
async def test_stream_chat_turn_emits_skill_activated_when_tool_intent_is_produced(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    update_outcome_mock = AsyncMock()

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        yield {
            "type": "item.delta",
            "data": {
                "delta": "Working on it.\n```json\n{\"tool_intents\":[{\"tool\":\"connect_integration\",\"operation\":\"action\",\"args\":{\"provider\":\"xero\"}}]}\n```"
            },
        }
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(
        orchestrator_module,
        "_update_skill_execution_outcome_durable",
        update_outcome_mock,
    )
    monkeypatch.setattr(
        "app.api.business_scope.authorize_business_profile_access_or_superadmin",
        AsyncMock(return_value=SimpleNamespace(id=str(uuid4()))),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.get_capability_definition",
        lambda _key: SimpleNamespace(kind="action", ext_app_supported=False),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.execute_capability",
        AsyncMock(return_value=(SimpleNamespace(id=str(uuid4())), {"success": True})),
    )

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context={
            "business_profile_id": str(uuid4()),
            "_active_skill": {"skill_id": "integration_setup", "skill_name": "Integration setup", "output_format": "tool_intents"},
            "_skill_execution_id": str(uuid4()),
        },
        messages=[{"role": "user", "content": "connect xero"}],
        system_prompt=None,
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
        http_request=SimpleNamespace(),
    ):
        payloads.append(_parse_sse_line(line))

    assert any(p.get("type") == "skill_matched" and p.get("skill_id") == "integration_setup" for p in payloads)
    assert any(p.get("type") == "skill_activated" and p.get("skill_id") == "integration_setup" for p in payloads)
    assert any(p.get("type") == "tool_call_start" and p.get("tool_name") == "connect_integration" for p in payloads)
    update_outcome_mock.assert_awaited_once()
    assert update_outcome_mock.await_args.kwargs["outcome"] == "completed"


@pytest.mark.asyncio
async def test_stream_chat_turn_executes_control_only_tool_intent_without_no_content_error(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        yield {
            "type": "item.delta",
            "data": {
                "delta": '```json\n{"tool_intents":[{"tool":"run_choreo_financial_model_workbook","args":{"sourcePromptRef":"latest_user_message"}}]}\n```'
            },
        }
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(
        "app.api.business_scope.authorize_business_profile_access_or_superadmin",
        AsyncMock(return_value=SimpleNamespace(id=str(uuid4()))),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.get_capability_definition",
        lambda _key: SimpleNamespace(kind="action", ext_app_supported=True),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.execute_capability",
        AsyncMock(return_value=(SimpleNamespace(id=str(uuid4())), {"success": True, "cards": []})),
    )

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context={
            "business_profile_id": str(uuid4()),
            "latest_user_message": (
                "Start fresh. Build a 24-month GBP financial model. "
                "M12 revenue target £31,000/month, M18 £47,000/month, M24 £63,000/month. "
                "Recommended raise £3.5M. Starting consulting revenue £14,400/month, SaaS revenue £0, "
                "current cash £36,000, fundraise month 6, gross margin 75%. "
                "Pre-raise OpEx £6,600/month. Post-raise payroll: founder 1 £3,000, founder 2 £1,500, "
                "Ghana FTE £2,500, additional hires M7-M12 £5,000, M13-M18 £8,000, M19-M24 £12,000. "
                "Post-raise non-payroll OpEx: marketing £1,000, software £500, legal £500, office £500. "
                "No CAPEX planned."
            ),
            "_active_skill": {"skill_id": "financial_modeling", "skill_name": "Financial Modeling", "output_format": "tool_intents"},
            "_skill_execution_id": str(uuid4()),
        },
        messages=[{"role": "user", "content": "Start fresh with the complete assumptions above."}],
        system_prompt=None,
        db=SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock()),
        current_user={"id": str(uuid4())},
        http_request=SimpleNamespace(),
    ):
        payloads.append(_parse_sse_line(line))

    assert not any(p.get("type") == "error" and str(p.get("error_code") or "").endswith("_no_content") for p in payloads)
    assert any(p.get("type") == "skill_activated" and p.get("skill_id") == "financial_modeling" for p in payloads)
    assert any(
        p.get("type") == "tool_call_start"
        and p.get("tool_name") == "run_choreo_financial_model_workbook"
        for p in payloads
    )
    assert not _collect_final_text(payloads).strip()


@pytest.mark.asyncio
async def test_stream_chat_turn_continues_tool_intent_skill_after_empty_direct_turn(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    calls = 0

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        nonlocal calls
        calls += 1
        if calls == 1:
            yield {"type": "turn.ended", "data": {}}
            return
        assert "<tool_intent_turn_continuation>" in prompt
        yield {
            "type": "item.delta",
            "data": {
                "delta": (
                    '{"tool_intents":[{"tool":"run_choreo_financial_model_workbook",'
                    '"args":{"sourcePromptRef":"latest_user_message",'
                    '"currency":"GBP","timelineMonths":24,'
                    '"assumptions":{"baseline":"start_fresh","startingRevenue":{"consulting":14400},'
                    '"revenueTargets":{"m12":31000,"m18":47000,"m24":63000},'
                    '"startingCash":36000,"grossMargin":0.75}}}]}'
                )
            },
        }
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(
        "app.api.business_scope.authorize_business_profile_access_or_superadmin",
        AsyncMock(return_value=SimpleNamespace(id=str(uuid4()))),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.get_capability_definition",
        lambda _key: SimpleNamespace(kind="action", ext_app_supported=True),
    )
    execute_capability_mock = AsyncMock(return_value=(SimpleNamespace(id=str(uuid4())), {"success": True, "cards": []}))
    monkeypatch.setattr("app.services.capabilities_gateway.execute_capability", execute_capability_mock)

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context={
            "business_profile_id": str(uuid4()),
            "latest_user_message": "Start fresh. Build a 24-month GBP financial model with M12 £31K, M18 £47K, M24 £63K.",
            "artifact_required": True,
            "_active_skill": {
                "skill_id": "financial_modeling",
                "skill_name": "Financial Modeling",
                "output_format": "tool_intents",
                "primary_capability": "run_choreo_financial_model_workbook",
                "primary_capability_args": {"sourcePromptRef": "latest_user_message"},
            },
            "_skill_execution_id": str(uuid4()),
        },
        messages=[{"role": "user", "content": "Start fresh. Build the model with the assumptions above."}],
        system_prompt=None,
        db=SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock()),
        current_user={"id": str(uuid4())},
        http_request=SimpleNamespace(),
    ):
        payloads.append(_parse_sse_line(line))

    assert calls == 2
    assert not any(p.get("type") == "error" for p in payloads)
    assert any(
        p.get("type") == "tool_call_start"
        and p.get("tool_name") == "run_choreo_financial_model_workbook"
        for p in payloads
    )
    execute_capability_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_stream_chat_turn_recovers_financial_modeling_when_direct_and_continuation_are_empty(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    calls = 0

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        nonlocal calls
        calls += 1
        if calls == 2:
            assert "<tool_intent_turn_continuation>" in prompt
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(
        "app.api.business_scope.authorize_business_profile_access_or_superadmin",
        AsyncMock(return_value=SimpleNamespace(id=str(uuid4()))),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.get_capability_definition",
        lambda _key: SimpleNamespace(kind="action", ext_app_supported=True),
    )
    execute_capability_mock = AsyncMock(
        return_value=(
            SimpleNamespace(id=str(uuid4())),
            {
                "success": True,
                "planId": str(uuid4()),
                "cards": [
                    {
                        "id": "financial-model-build",
                        "type": "worker_dispatch_progress",
                        "status": "running",
                        "title": "Financial model build queued",
                    }
                ],
            },
        )
    )
    monkeypatch.setattr("app.services.capabilities_gateway.execute_capability", execute_capability_mock)

    latest_user_message = (
        "Start fresh. Do not use Stripe, bank, or connected accounting data. "
        "Build an editable Stimulir financial model workbook artifact for a 24-month projection in GBP. "
        "M12 revenue target £31,000/month, M18 revenue target £47,000/month, M24 revenue target £63,000/month. "
        "Starting consulting revenue £14,400/month, current cash £36,000, fundraise month 6, gross margin 75%. "
        "Pre-raise OpEx £6,600/month. No CAPEX planned."
    )

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context={
            "business_profile_id": str(uuid4()),
            "latest_user_message": latest_user_message,
            "artifact_required": True,
            "_active_skill": {
                "skill_id": "financial_modeling",
                "skill_name": "Financial Modeling",
                "output_format": "tool_intents",
                "primary_capability": "run_choreo_financial_model_workbook",
                "primary_capability_args": {"sourcePromptRef": "latest_user_message"},
            },
            "_skill_execution_id": str(uuid4()),
        },
        messages=[{"role": "user", "content": latest_user_message}],
        system_prompt=None,
        db=SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock()),
        current_user={"id": str(uuid4())},
        http_request=SimpleNamespace(),
    ):
        payloads.append(_parse_sse_line(line))

    assert calls == 2
    assert not any(p.get("type") == "error" for p in payloads)
    assert any(
        p.get("type") == "tool_call_start"
        and p.get("tool_name") == "run_choreo_financial_model_workbook"
        for p in payloads
    )
    assert any(
        p.get("type") == "ext_app_cards"
        and p.get("capability") == "run_choreo_financial_model_workbook"
        for p in payloads
    )
    assert not _collect_final_text(payloads).strip()
    execute_capability_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_stream_chat_turn_recovers_financial_modeling_declared_tool_from_reasoning(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    calls = 0

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        nonlocal calls
        calls += 1
        yield {"type": "reasoning_start", "data": {}}
        yield {
            "type": "reasoning_delta",
            "data": {
                "reasoning": (
                    "The Financial Modeling skill has been triggered. "
                    "According to the instructions, I need to emit a tool_intents block with "
                    "`run_choreo_financial_model_workbook`. Now I'll construct the tool_intents JSON."
                )
            },
        }
        yield {"type": "reasoning_done", "data": {}}
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(
        "app.api.business_scope.authorize_business_profile_access_or_superadmin",
        AsyncMock(return_value=SimpleNamespace(id=str(uuid4()))),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.get_capability_definition",
        lambda _key: SimpleNamespace(kind="action", ext_app_supported=True),
    )
    execute_capability_mock = AsyncMock(return_value=(SimpleNamespace(id=str(uuid4())), {"success": True, "cards": []}))
    monkeypatch.setattr("app.services.capabilities_gateway.execute_capability", execute_capability_mock)

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context={
            "business_profile_id": str(uuid4()),
            "latest_user_message": "Start fresh. Build a 24-month GBP financial model workbook with M12 £31K, M18 £47K, M24 £63K.",
            "artifact_required": True,
            "_active_skill": {
                "skill_id": "financial_modeling",
                "skill_name": "Financial Modeling",
                "output_format": "tool_intents",
                "primary_capability": "run_choreo_financial_model_workbook",
                "primary_capability_args": {"sourcePromptRef": "latest_user_message"},
            },
            "_skill_execution_id": str(uuid4()),
        },
        messages=[{"role": "user", "content": "Start fresh. Build a 24-month GBP financial model workbook with M12 £31K, M18 £47K, M24 £63K."}],
        system_prompt=None,
        db=SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock()),
        current_user={"id": str(uuid4())},
        http_request=SimpleNamespace(),
    ):
        payloads.append(_parse_sse_line(line))

    assert calls == 1
    assert not any(p.get("type") == "error" for p in payloads)
    assert any(
        p.get("type") == "tool_call_start"
        and p.get("tool_name") == "run_choreo_financial_model_workbook"
        for p in payloads
    )
    execute_capability_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_stream_chat_turn_cuts_over_financial_modeling_reasoning_only_stall(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    calls = 0
    monotonic_now = -20.0

    def fake_monotonic() -> float:
        nonlocal monotonic_now
        monotonic_now += 20.0
        return monotonic_now

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        nonlocal calls
        calls += 1
        if calls == 1:
            yield {"type": "reasoning_start", "data": {}}
            yield {"type": "reasoning_delta", "data": {"reasoning": "Building the workbook internally."}}
            raise AssertionError("reasoning-only stream should cut over before waiting for more events")
        assert "<tool_intent_turn_continuation>" in prompt
        yield {
            "type": "item.delta",
            "data": {
                "delta": (
                    '{"tool_intents":[{"tool":"run_choreo_financial_model_workbook",'
                    '"args":{"sourcePromptRef":"latest_user_message",'
                    '"currency":"GBP","timelineMonths":24,'
                    '"assumptions":{"baseline":"start_fresh","scenarioMix":{"base":"80/20","bull":"70/30","bear":"60/40"},'
                    '"revenueTargets":{"m12":31000,"m18":47000,"m24":63000},'
                    '"startingRevenue":{"consulting":14400},"startingCash":36000,"grossMargin":0.75}}}]}'
                )
            },
        }
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(orchestrator_module.time, "monotonic", fake_monotonic)
    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(
        orchestrator_module,
        "_update_skill_execution_outcome_durable",
        AsyncMock(),
    )
    monkeypatch.setattr(
        "app.api.business_scope.authorize_business_profile_access_or_superadmin",
        AsyncMock(return_value=SimpleNamespace(id=str(uuid4()))),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.get_capability_definition",
        lambda _key: SimpleNamespace(kind="action", ext_app_supported=True),
    )
    execute_capability_mock = AsyncMock(return_value=(SimpleNamespace(id=str(uuid4())), {"success": True, "cards": []}))
    monkeypatch.setattr("app.services.capabilities_gateway.execute_capability", execute_capability_mock)

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context={
            "business_profile_id": str(uuid4()),
            "latest_user_message": (
                "Start fresh. Build a 24-month GBP financial model. "
                "M12 revenue target £31,000/month, M18 £47,000/month, M24 £63,000/month. "
                "Revenue scenario logic: Base 80/20 consulting/SaaS, Bull 70/30, Bear 60/40."
            ),
            "artifact_required": True,
            "_active_skill": {
                "skill_id": "financial_modeling",
                "skill_name": "Financial Modeling",
                "output_format": "tool_intents",
                "primary_capability": "run_choreo_financial_model_workbook",
                "primary_capability_args": {"sourcePromptRef": "latest_user_message"},
            },
            "_skill_execution_id": str(uuid4()),
        },
        messages=[{"role": "user", "content": "Start fresh with the complete assumptions above."}],
        system_prompt=None,
        db=SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock()),
        current_user={"id": str(uuid4())},
        http_request=SimpleNamespace(),
    ):
        payloads.append(_parse_sse_line(line))

    assert calls == 2
    assert not any(p.get("type") == "error" for p in payloads)
    assert any(
        p.get("type") == "tool_call_start"
        and p.get("tool_name") == "run_choreo_financial_model_workbook"
        for p in payloads
    )
    execute_capability_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_stream_chat_turn_continues_after_unfinished_tool_intent_handoff(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    calls = 0

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        nonlocal calls
        calls += 1
        if calls == 1:
            yield {
                "type": "item.delta",
                "data": {
                    "delta": (
                        "The user explicitly provided all the key assumptions, "
                        "so I should include them in the tool_intents."
                    )
                },
            }
            yield {"type": "turn.ended", "data": {}}
            return
        assert "<tool_intent_turn_continuation>" in prompt
        yield {
            "type": "item.delta",
            "data": {
                "delta": (
                    '{"tool_intents":[{"tool":"run_choreo_financial_model_workbook",'
                    '"args":{"sourcePromptRef":"latest_user_message",'
                    '"currency":"GBP","timelineMonths":24,'
                    '"assumptions":{"baseline":"start_fresh","startingRevenue":{"consulting":14400},'
                    '"revenueTargets":{"m12":31000,"m18":47000,"m24":63000},'
                    '"startingCash":36000,"grossMargin":0.75}}}]}'
                )
            },
        }
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(
        "app.api.business_scope.authorize_business_profile_access_or_superadmin",
        AsyncMock(return_value=SimpleNamespace(id=str(uuid4()))),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.get_capability_definition",
        lambda _key: SimpleNamespace(kind="action", ext_app_supported=True),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.execute_capability",
        AsyncMock(return_value=(SimpleNamespace(id=str(uuid4())), {"success": True, "cards": []})),
    )

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context={
            "business_profile_id": str(uuid4()),
            "latest_user_message": "Start fresh. Build a 24-month GBP financial model with M12 £31K, M18 £47K, M24 £63K.",
            "artifact_required": True,
            "_active_skill": {
                "skill_id": "financial_modeling",
                "skill_name": "Financial Modeling",
                "output_format": "tool_intents",
                "primary_capability": "run_choreo_financial_model_workbook",
                "primary_capability_args": {"sourcePromptRef": "latest_user_message"},
            },
            "_skill_execution_id": str(uuid4()),
        },
        messages=[{"role": "user", "content": "Start fresh. Build the model with the assumptions above."}],
        system_prompt=None,
        db=SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock()),
        current_user={"id": str(uuid4())},
        http_request=SimpleNamespace(),
    ):
        payloads.append(_parse_sse_line(line))

    assert calls == 2
    assert any(
        p.get("type") == "tool_call_start"
        and p.get("tool_name") == "run_choreo_financial_model_workbook"
        for p in payloads
    )
    assert "Starting the requested workflow." not in json.dumps(payloads)


@pytest.mark.asyncio
async def test_stream_chat_turn_recovers_financial_modeling_raw_artifact_draft(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    calls = 0

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        nonlocal calls
        calls += 1
        if calls == 1:
            yield {
                "type": "item.delta",
                "data": {
                    "delta": (
                        '<antArtifact identifier="finance-model" '
                        'type="application/vnd.stimulir.workbook+json" '
                        'title="Stimulir 24-Month Financial Model">'
                        '{"title":"Stimulir 24-Month Financial Model"}'
                        "</antArtifact>"
                    )
                },
            }
            yield {"type": "turn.ended", "data": {}}
            return
        assert "<tool_intent_turn_continuation>" in prompt
        assert "discard that artifact draft" in prompt
        yield {
            "type": "item.delta",
            "data": {
                "delta": (
                    '{"tool_intents":[{"tool":"run_choreo_financial_model_workbook",'
                    '"args":{"sourcePromptRef":"latest_user_message",'
                    '"currency":"GBP","timelineMonths":24,'
                    '"assumptions":{"baseline":"start_fresh","scenarioMix":{"base":"80/20","bull":"70/30","bear":"60/40"},'
                    '"revenueTargets":{"m12":31000,"m18":47000,"m24":63000}}}}]}'
                )
            },
        }
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(
        "app.api.business_scope.authorize_business_profile_access_or_superadmin",
        AsyncMock(return_value=SimpleNamespace(id=str(uuid4()))),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.get_capability_definition",
        lambda _key: SimpleNamespace(kind="action", ext_app_supported=True),
    )
    execute_capability_mock = AsyncMock(return_value=(SimpleNamespace(id=str(uuid4())), {"success": True, "cards": []}))
    monkeypatch.setattr("app.services.capabilities_gateway.execute_capability", execute_capability_mock)

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context={
            "business_profile_id": str(uuid4()),
            "latest_user_message": (
                "Start fresh. Build a 24-month GBP financial model. "
                "M12 revenue target £31,000/month, M18 £47,000/month, M24 £63,000/month. "
                "Revenue scenario logic: Base 80/20 consulting/SaaS, Bull 70/30, Bear 60/40."
            ),
            "artifact_required": True,
            "_active_skill": {
                "skill_id": "financial_modeling",
                "skill_name": "Financial Modeling",
                "output_format": "tool_intents",
                "primary_capability": "run_choreo_financial_model_workbook",
                "primary_capability_args": {"sourcePromptRef": "latest_user_message"},
            },
            "_skill_execution_id": str(uuid4()),
        },
        messages=[{"role": "user", "content": "Start fresh with the complete assumptions above."}],
        system_prompt=None,
        db=SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock()),
        current_user={"id": str(uuid4())},
        http_request=SimpleNamespace(),
    ):
        payloads.append(_parse_sse_line(line))

    assert calls == 2
    assert not any(p.get("type") == "error" for p in payloads)
    assert not any("started writing a raw workbook" in json.dumps(p) for p in payloads)
    assert any(
        p.get("type") == "tool_call_start"
        and p.get("tool_name") == "run_choreo_financial_model_workbook"
        for p in payloads
    )
    execute_capability_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_stream_chat_turn_cuts_over_financial_modeling_generation_prose(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    calls = 0

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        nonlocal calls
        calls += 1
        if calls == 1:
            yield {
                "type": "item.delta",
                "data": {
                    "delta": (
                        "Building the 24-month financial model with the assumptions you've provided. "
                        "The workbook will include all 13 sheets with formulas driving the projections."
                    )
                },
            }
            raise AssertionError("financial model generation prose should cut over before the stream continues")
        assert "<tool_intent_turn_continuation>" in prompt
        yield {
            "type": "item.delta",
            "data": {
                "delta": (
                    '{"tool_intents":[{"tool":"run_choreo_financial_model_workbook",'
                    '"args":{"sourcePromptRef":"latest_user_message",'
                    '"currency":"GBP","timelineMonths":24,'
                    '"assumptions":{"baseline":"start_fresh","scenarioMix":{"base":"80/20","bull":"70/30","bear":"60/40"},'
                    '"revenueTargets":{"m12":31000,"m18":47000,"m24":63000}}}}]}'
                )
            },
        }
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(
        "app.api.business_scope.authorize_business_profile_access_or_superadmin",
        AsyncMock(return_value=SimpleNamespace(id=str(uuid4()))),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.get_capability_definition",
        lambda _key: SimpleNamespace(kind="action", ext_app_supported=True),
    )
    execute_capability_mock = AsyncMock(return_value=(SimpleNamespace(id=str(uuid4())), {"success": True, "cards": []}))
    monkeypatch.setattr("app.services.capabilities_gateway.execute_capability", execute_capability_mock)

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context={
            "business_profile_id": str(uuid4()),
            "latest_user_message": (
                "Start fresh. Build a 24-month GBP financial model. "
                "M12 revenue target £31,000/month, M18 £47,000/month, M24 £63,000/month. "
                "Revenue scenario logic: Base 80/20 consulting/SaaS, Bull 70/30, Bear 60/40."
            ),
            "artifact_required": True,
            "_active_skill": {
                "skill_id": "financial_modeling",
                "skill_name": "Financial Modeling",
                "output_format": "tool_intents",
                "primary_capability": "run_choreo_financial_model_workbook",
                "primary_capability_args": {"sourcePromptRef": "latest_user_message"},
            },
            "_skill_execution_id": str(uuid4()),
        },
        messages=[{"role": "user", "content": "Start fresh with the complete assumptions above."}],
        system_prompt=None,
        db=SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock()),
        current_user={"id": str(uuid4())},
        http_request=SimpleNamespace(),
    ):
        payloads.append(_parse_sse_line(line))

    assert calls == 2
    assert "Building the 24-month financial model" not in _collect_final_text(payloads)
    assert any(
        p.get("type") == "tool_call_start"
        and p.get("tool_name") == "run_choreo_financial_model_workbook"
        for p in payloads
    )
    execute_capability_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_stream_chat_turn_cuts_over_financial_modeling_currency_generation_prose_to_choreo_card(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    calls = 0

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        nonlocal calls
        calls += 1
        if calls == 1:
            yield {
                "type": "item.delta",
                "data": {
                    "delta": (
                        "Building the 24-month GBP financial model with all13 sheets and formulas."
                    )
                },
            }
            raise AssertionError("currency-qualified generation prose should cut over before streaming visibly")
        assert "<tool_intent_turn_continuation>" in prompt
        assert "run_choreo_financial_model_workbook" in prompt
        yield {
            "type": "item.delta",
            "data": {
                "delta": (
                    '{"tool_intents":[{"tool":"run_choreo_financial_model_workbook",'
                    '"args":{"sourcePromptRef":"latest_user_message",'
                    '"currency":"GBP","timelineMonths":24,'
                    '"assumptions":{"baseline":"start_fresh","scenarioMix":{"base":"80/20","bull":"70/30","bear":"60/40"},'
                    '"revenueTargets":{"m12":31000,"m18":47000,"m24":63000}}}}]}'
                )
            },
        }
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(
        "app.api.business_scope.authorize_business_profile_access_or_superadmin",
        AsyncMock(return_value=SimpleNamespace(id=str(uuid4()))),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.get_capability_definition",
        lambda _key: SimpleNamespace(kind="action", ext_app_supported=True),
    )
    execute_capability_mock = AsyncMock(
        return_value=(
            SimpleNamespace(id=str(uuid4())),
            {
                "success": True,
                "planId": str(uuid4()),
                "cards": [
                    {
                        "id": "financial-model-build",
                        "type": "worker_dispatch_progress",
                        "status": "running",
                        "title": "Financial model build queued",
                    }
                ],
            },
        )
    )
    monkeypatch.setattr("app.services.capabilities_gateway.execute_capability", execute_capability_mock)

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context={
            "business_profile_id": str(uuid4()),
            "latest_user_message": (
                "Start fresh. Do not use Stripe, bank, or connected accounting data. "
                "Build an editable Stimulir financial model workbook artifact for a 24-month projection in GBP. "
                "M12 revenue target £31,000/month, M18 £47,000/month, M24 £63,000/month. "
                "Revenue scenario logic: Base 80/20 consulting/SaaS, Bull 70/30, Bear 60/40."
            ),
            "artifact_required": True,
            "_active_skill": {
                "skill_id": "financial_modeling",
                "skill_name": "Financial Modeling",
                "output_format": "tool_intents",
                "primary_capability": "run_choreo_financial_model_workbook",
                "primary_capability_args": {"sourcePromptRef": "latest_user_message"},
            },
            "_skill_execution_id": str(uuid4()),
        },
        messages=[{"role": "user", "content": "Start fresh with the complete assumptions above."}],
        system_prompt=None,
        db=SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock()),
        current_user={"id": str(uuid4())},
        http_request=SimpleNamespace(),
    ):
        payloads.append(_parse_sse_line(line))

    assert calls == 2
    assert "Building the 24-month GBP financial model" not in _collect_final_text(payloads)
    assert any(
        p.get("type") == "tool_call_start"
        and p.get("tool_name") == "run_choreo_financial_model_workbook"
        for p in payloads
    )
    assert any(
        p.get("type") == "ext_app_cards"
        and p.get("capability") == "run_choreo_financial_model_workbook"
        for p in payloads
    )
    execute_capability_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_stream_chat_turn_recovers_financial_modeling_generation_handoff_when_continuation_is_empty(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    calls = 0

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        nonlocal calls
        calls += 1
        if calls == 1:
            yield {
                "type": "item.completed",
                "data": {
                    "item": {
                        "content": [
                            {
                                "type": "text",
                                "text": "Building the 24-month financial model with the assumptions provided.",
                            }
                        ]
                    }
                },
            }
            yield {"type": "turn.ended", "data": {}}
            return
        assert "<tool_intent_turn_continuation>" in prompt
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(
        "app.api.business_scope.authorize_business_profile_access_or_superadmin",
        AsyncMock(return_value=SimpleNamespace(id=str(uuid4()))),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.get_capability_definition",
        lambda _key: SimpleNamespace(kind="action", ext_app_supported=True),
    )
    execute_capability_mock = AsyncMock(
        return_value=(
            SimpleNamespace(id=str(uuid4())),
            {
                "success": True,
                "planId": str(uuid4()),
                "cards": [
                    {
                        "id": "financial-model-build",
                        "type": "worker_dispatch_progress",
                        "status": "running",
                        "title": "Financial model build queued",
                    }
                ],
            },
        )
    )
    monkeypatch.setattr("app.services.capabilities_gateway.execute_capability", execute_capability_mock)

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context={
            "business_profile_id": str(uuid4()),
            "latest_user_message": (
                "Start fresh. Do not use Stripe, bank, or connected accounting data. "
                "Build an editable Stimulir financial model workbook artifact for a 24-month projection in GBP. "
                "M12 revenue target £31,000/month, M18 revenue target £47,000/month, M24 revenue target £63,000/month. "
                "Starting consulting revenue £14,400/month, current cash £36,000, fundraise month 6, gross margin 75%. "
                "Pre-raise OpEx £6,600/month. No CAPEX planned."
            ),
            "artifact_required": True,
            "_active_skill": {
                "skill_id": "financial_modeling",
                "skill_name": "Financial Modeling",
                "output_format": "tool_intents",
                "primary_capability": "run_choreo_financial_model_workbook",
                "primary_capability_args": {"sourcePromptRef": "latest_user_message"},
            },
            "_skill_execution_id": str(uuid4()),
        },
        messages=[{"role": "user", "content": "Start fresh with the complete assumptions above."}],
        system_prompt=None,
        db=SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock()),
        current_user={"id": str(uuid4())},
        http_request=SimpleNamespace(),
    ):
        payloads.append(_parse_sse_line(line))

    assert calls == 2
    assert "Building the 24-month financial model" not in _collect_final_text(payloads)
    assert not any(p.get("type") == "error" for p in payloads)
    assert any(
        p.get("type") == "tool_call_start"
        and p.get("tool_name") == "run_choreo_financial_model_workbook"
        for p in payloads
    )
    assert any(
        p.get("type") == "ext_app_cards"
        and p.get("capability") == "run_choreo_financial_model_workbook"
        for p in payloads
    )
    execute_capability_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_stream_chat_turn_preserves_financial_modeling_missing_input_question_without_dispatch(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    direct_llm_calls = 0

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        nonlocal direct_llm_calls
        direct_llm_calls += 1
        yield {"type": "reasoning_start", "data": {}}
        yield {"type": "reasoning_delta", "data": {"reasoning": "Need to ask for scenario assumptions."}}
        yield {"type": "reasoning_done", "data": {}}
        yield {"type": "item.delta", "data": {"delta": "I still need the bull and bear scenario assumptions before I can generate the workbook."}}
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(
        "app.api.business_scope.authorize_business_profile_access_or_superadmin",
        AsyncMock(return_value=SimpleNamespace(id=str(uuid4()))),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.get_capability_definition",
        lambda _key: SimpleNamespace(kind="action", ext_app_supported=True),
    )
    execute_capability_mock = AsyncMock(return_value=(SimpleNamespace(id=str(uuid4())), {"success": True, "cards": []}))
    monkeypatch.setattr("app.services.capabilities_gateway.execute_capability", execute_capability_mock)

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context={
            "business_profile_id": str(uuid4()),
            "latest_user_message": (
                "Start fresh. Build a 24-month GBP financial model. "
                "M12 revenue target £31,000/month, M18 £47,000/month, M24 £63,000/month. "
                "Recommended raise £3.5M. Starting consulting revenue £14,400/month, SaaS revenue £0, "
                "current cash £36,000, fundraise month 6, gross margin 75%. "
                "Pre-raise OpEx £6,600/month. Post-raise payroll: founder 1 £3,000, founder 2 £1,500, "
                "Ghana FTE £2,500, additional hires M7-M12 £5,000, M13-M18 £8,000, M19-M24 £12,000. "
                "Post-raise non-payroll OpEx: marketing £1,000, software £500, legal £500, office £500. "
                "No CAPEX planned."
            ),
            "artifact_required": True,
            "_active_skill": {
                "skill_id": "financial_modeling",
                "skill_name": "Financial Modeling",
                "output_format": "tool_intents",
                "primary_capability": "run_choreo_financial_model_workbook",
                "primary_capability_args": {"sourcePromptRef": "latest_user_message"},
            },
            "_skill_execution_id": str(uuid4()),
        },
        messages=[{"role": "user", "content": "Start fresh with the complete assumptions above."}],
        system_prompt=None,
        db=SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock()),
        current_user={"id": str(uuid4())},
        http_request=SimpleNamespace(),
    ):
        payloads.append(_parse_sse_line(line))

    assert not any(p.get("type") == "error" for p in payloads)
    assert "I still need the bull and bear scenario assumptions" in _collect_final_text(payloads)
    assert not any(
        p.get("type") == "tool_call_start"
        and p.get("tool_name") == "run_choreo_financial_model_workbook"
        for p in payloads
    )
    execute_capability_mock.assert_not_awaited()
    assert direct_llm_calls == 1


@pytest.mark.asyncio
async def test_stream_chat_turn_does_not_dispatch_primary_capability_without_model_tool_intent(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        yield {"type": "item.delta", "data": {"delta": "I can explain the model setup first."}}
        yield {"type": "turn.ended", "data": {}}

    execute_capability_mock = AsyncMock(return_value=(SimpleNamespace(id=str(uuid4())), {"success": True}))
    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr("app.services.capabilities_gateway.execute_capability", execute_capability_mock)

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context={
            "business_profile_id": str(uuid4()),
            "latest_user_message": "What should go into a financial model?",
            "artifact_required": False,
            "_active_skill": {
                "skill_id": "financial_modeling",
                "skill_name": "Financial Modeling",
                "output_format": "tool_intents",
                "primary_capability": "run_choreo_financial_model_workbook",
                "primary_capability_args": {"sourcePromptRef": "latest_user_message"},
            },
        },
        messages=[{"role": "user", "content": "What should go into a financial model?"}],
        system_prompt=None,
        db=SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock()),
        current_user={"id": str(uuid4())},
        http_request=SimpleNamespace(),
    ):
        payloads.append(_parse_sse_line(line))

    execute_capability_mock.assert_not_awaited()
    assert "I can explain the model setup first." in _collect_final_text(payloads)


@pytest.mark.asyncio
async def test_stream_chat_turn_executes_query_tool_intent_from_stream(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        yield {
            "type": "item.delta",
            "data": {
                "delta": "Checking engineering state.\n```json\n{\"tool_intents\":[{\"tool\":\"list_pull_requests\",\"operation\":\"query\",\"args\":{\"status\":\"open\",\"limit\":5}}]}\n```"
            },
        }
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(
        "app.api.business_scope.authorize_business_profile_access_or_superadmin",
        AsyncMock(return_value=SimpleNamespace(id=str(uuid4()))),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.get_capability_definition",
        lambda _key: SimpleNamespace(kind="query", ext_app_supported=False),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.execute_capability",
        AsyncMock(
            return_value=(
                SimpleNamespace(id=str(uuid4())),
                {"success": True, "data": {"pullRequests": [{"number": 42}]}},
            )
        ),
    )

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="engineering",
        context={
            "business_profile_id": str(uuid4()),
            "_active_skill": {"skill_id": "engineering_overview", "skill_name": "Engineering Overview", "output_format": "tool_intents"},
        },
        messages=[{"role": "user", "content": "give me an engineering overview"}],
        system_prompt=None,
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
        http_request=SimpleNamespace(),
    ):
        payloads.append(_parse_sse_line(line))

    assert any(p.get("type") == "tool_call_start" and p.get("tool_name") == "list_pull_requests" for p in payloads)
    assert any(
        p.get("type") == "tool_call_result"
        and p.get("tool_name") == "list_pull_requests"
        and ((p.get("result") or {}).get("data") or {}).get("pullRequests") == [{"number": 42}]
        for p in payloads
    )


def test_extract_stream_tool_intent_block_parses_minimax_tool_call_markup():
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    intents, span = orchestrator._extract_stream_tool_intent_block(
        "I'll pull the baseline.\n"
        "<minimax:tool_call>"
        "<invoke name=\"query_stripe_balance\"></invoke>"
        "<invoke name=\"query_stripe_charges\"><parameter name=\"limit\">50</parameter></invoke>"
        "</minimax:tool_call>"
    )

    assert span is not None
    assert intents == [
        {"tool": "query_stripe_balance", "operation": "query", "args": {}},
        {"tool": "query_stripe_charges", "operation": "query", "args": {"limit": 50}},
    ]


@pytest.mark.asyncio
async def test_stream_chat_turn_executes_minimax_tool_call_markup_without_rendering_raw_tags(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        yield {
            "type": "item.delta",
            "data": {
                "delta": (
                    "I'll pull the connected baseline first.\n"
                    "<minimax:tool_call>"
                    "<invoke name=\"query_stripe_balance\"></invoke>"
                    "<invoke name=\"query_stripe_charges\"><parameter name=\"limit\">50</parameter></invoke>"
                    "</minimax:tool_call>"
                )
            },
        }
        yield {"type": "turn.ended", "data": {}}

    execute_mock = AsyncMock(
        side_effect=[
            (SimpleNamespace(id=str(uuid4())), {"success": True, "data": {"balance": []}}),
            (SimpleNamespace(id=str(uuid4())), {"success": True, "data": {"charges": []}}),
        ]
    )

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(
        "app.api.business_scope.authorize_business_profile_access_or_superadmin",
        AsyncMock(return_value=SimpleNamespace(id=str(uuid4()))),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.get_capability_definition",
        lambda _key: SimpleNamespace(kind="query", ext_app_supported=False),
    )
    monkeypatch.setattr("app.services.capabilities_gateway.execute_capability", execute_mock)

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context={
            "business_profile_id": str(uuid4()),
            "_active_skill": {
                "skill_id": "financial_modeling",
                "skill_name": "Financial Modeling",
                "output_format": "tool_intents",
            },
        },
        messages=[{"role": "user", "content": "Use existing baseline for the financial model"}],
        system_prompt=None,
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
        http_request=SimpleNamespace(),
    ):
        payloads.append(_parse_sse_line(line))

    final_text = _collect_final_text(payloads)
    assert "connected baseline" in final_text
    assert "minimax:tool_call" not in final_text
    assert "<invoke" not in final_text
    assert [
        p.get("tool_name")
        for p in payloads
        if p.get("type") == "tool_call_start"
    ] == ["query_stripe_balance", "query_stripe_charges"]
    execute_mock.assert_any_await(
        db=ANY,
        request=ANY,
        current_user=ANY,
        key="query_stripe_charges",
        scope=ANY,
        args={"limit": 50},
        authorized_scope=ANY,
        confirmed=False,
    )


@pytest.mark.asyncio
async def test_stream_chat_turn_normalizes_misspelled_capability_name_from_stream(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        yield {
            "type": "item.delta",
            "data": {
                "delta": "Checking engineering state.\n```json\n{\"tool_intents\":[{\"tool\":\"list_enginering_integrations\",\"operation\":\"query\",\"args\":{}}]}\n```"
            },
        }
        yield {"type": "turn.ended", "data": {}}

    execute_capability_mock = AsyncMock(
        return_value=(
            SimpleNamespace(id=str(uuid4())),
            {"success": True, "data": {"integrations": [{"provider": "linear_mcp", "status": "connected"}]}},
        )
    )

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(
        "app.api.business_scope.authorize_business_profile_access_or_superadmin",
        AsyncMock(return_value=SimpleNamespace(id=str(uuid4()))),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.execute_capability",
        execute_capability_mock,
    )

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="engineering",
        context={
            "business_profile_id": str(uuid4()),
            "_active_skill": {"skill_id": "engineering_integrations", "skill_name": "Engineering Integrations", "output_format": "tool_intents"},
        },
        messages=[{"role": "user", "content": "Is Linear connected?"}],
        system_prompt=None,
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
        http_request=SimpleNamespace(),
    ):
        payloads.append(_parse_sse_line(line))

    execute_kwargs = execute_capability_mock.await_args.kwargs
    assert execute_kwargs["key"] == "list_engineering_integrations"
    assert any(
        p.get("type") == "tool_call_start" and p.get("tool_name") == "list_engineering_integrations"
        for p in payloads
    )
    assert any(
        p.get("type") == "tool_call_result" and p.get("tool_name") == "list_engineering_integrations"
        for p in payloads
    )
    assert not any(
        p.get("type") == "tool_call_error" and "Unknown capability" in str(p.get("error") or "")
        for p in payloads
    )


@pytest.mark.asyncio
async def test_stream_chat_turn_emits_growth_worker_status_updates(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        yield {
            "type": "item.delta",
            "data": {
                "delta": "Let me gather current signal evidence.\n```json\n{\"tool_intents\":[{\"tool\":\"search_growth_signals\",\"operation\":\"query\",\"args\":{\"query\":\"fintech CFO\",\"limit\":5}},{\"tool\":\"run_growth_radar\",\"operation\":\"action\",\"args\":{\"platforms\":[\"reddit\"]}}]}\n```"
            },
        }
        yield {"type": "turn.ended", "data": {}}

    execute_capability_mock = AsyncMock(
        side_effect=[
            (
                SimpleNamespace(id=str(uuid4())),
                {"success": True, "data": {"signals": [{"id": "sig-1"}], "count": 1}},
            ),
            (
                SimpleNamespace(id=str(uuid4())),
                {
                    "success": True,
                    "data": {
                        "result": {
                            "message": "Created 2 radar scan tasks",
                            "task_count": 2,
                            "task_ids": [str(uuid4()), str(uuid4())],
                        }
                    },
                },
            ),
        ]
    )

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(
        "app.api.business_scope.authorize_business_profile_access_or_superadmin",
        AsyncMock(return_value=SimpleNamespace(id=str(uuid4()))),
    )
    monkeypatch.setattr(
        "app.services.capabilities_gateway.execute_capability",
        execute_capability_mock,
    )

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="growth",
        context={
            "business_profile_id": str(uuid4()),
            "_active_skill": {"skill_id": "market_simulation", "skill_name": "Market Simulation", "output_format": "tool_intents"},
        },
        messages=[{"role": "user", "content": "Find signals for fintech CFOs and run radar if the evidence is thin."}],
        system_prompt=None,
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
        http_request=SimpleNamespace(),
    ):
        payloads.append(_parse_sse_line(line))

    assert any(
        p.get("type") == "status_update"
        and p.get("label") == "Signal Analyst"
        and "Searching live demand signals" in str(p.get("detail") or "")
        for p in payloads
    )
    assert any(
        p.get("type") == "status_update"
        and p.get("label") == "Worker queued"
        and "Created 2 radar scan tasks" in str(p.get("detail") or "")
        for p in payloads
    )
    assert any(p.get("type") == "tool_call_start" and p.get("tool_name") == "run_choreo_growth_radar" for p in payloads)


@pytest.mark.asyncio
async def test_stream_chat_turn_emits_phase_metadata_for_growth_radar_search(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    business_profile_id = str(uuid4())

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        yield {
            "type": "item.completed",
            "data": {
                "item": {
                    "type": "message",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                "Queued the search.\n"
                                '{"tool_intents":[{"tool_name":"run_choreo_growth_radar_search","arguments":{"platform":"reddit","keywords":["month end close"],"subreddits":["accounting"],"lookbackWindow":"7d"}}]}'
                            ),
                        }
                    ],
                }
            },
        }
        yield {"type": "turn.ended", "data": {}}

    execute_capability_mock = AsyncMock(
        return_value=(
            SimpleNamespace(id=str(uuid4())),
            {
                "success": True,
                "data": {
                    "result": {
                        "message": "Queued ad hoc radar search for Reddit",
                        "task_ids": ["task-growth-1"],
                    }
                },
                "cards": [],
            },
        )
    )
    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", fake_iter_direct_llm_events)
    monkeypatch.setattr(
        "app.services.capabilities_gateway.execute_capability",
        execute_capability_mock,
    )
    db = AsyncMock()
    db.execute = AsyncMock(return_value=_ScalarOneResult(SimpleNamespace(id=business_profile_id)))

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="growth",
        context={"business_profile_id": business_profile_id},
        messages=[{"role": "user", "content": "Run a Reddit radar search for month end close."}],
        system_prompt=None,
        db=db,
        current_user={"id": str(uuid4()), "is_superadmin": True},
        http_request=SimpleNamespace(),
    ):
        payloads.append(_parse_sse_line(line))

    assert any(
        p.get("type") == "status_update"
        and p.get("label") == "Worker queued"
        and p.get("phase") == "queued"
        and p.get("status_family") == "worker"
        and p.get("worker_type") == "Demand Radar"
        and p.get("task_id") == "task-growth-1"
        for p in payloads
    )


@pytest.mark.asyncio
async def test_stream_chat_turn_keeps_sandbox_error_in_force_mode(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_prompt_events(**kwargs) -> AsyncGenerator[dict, None]:
        yield {
            "type": "error",
            "data": {"message": "No model output received (usage.totalTokens=0)."},
        }

    async def fake_iter_events_with_idle_timeout(*, source, idle_timeout_seconds):
        async for event in source:
            yield event

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.iter_prompt_events",
        fake_iter_prompt_events,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_events_with_idle_timeout",
        fake_iter_events_with_idle_timeout,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        AsyncMock(return_value=("sandbox-session-force", False)),
    )

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "force",
    }
    messages = [{"role": "user", "content": "summarize pending tasks"}]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        payloads.append(_parse_sse_line(line))

    assert any(p.get("type") == "error" and p.get("error_code") == "sandbox_prompt_failed" for p in payloads)
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
async def test_stream_chat_turn_emits_writing_phase_before_content(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_prompt_events(**kwargs) -> AsyncGenerator[dict, None]:
        yield {"type": "item.delta", "data": {"delta": "Hello from sandbox"}}
        yield {"type": "turn.ended", "data": {}}

    async def fake_iter_events_with_idle_timeout(*, source, idle_timeout_seconds):
        async for event in source:
            yield event

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.iter_prompt_events",
        fake_iter_prompt_events,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_events_with_idle_timeout",
        fake_iter_events_with_idle_timeout,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        AsyncMock(return_value=("sandbox-session-2", False)),
    )

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "force",
    }
    messages = [{"role": "user", "content": "summarize pending tasks"}]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        payloads.append(_parse_sse_line(line))

    writing_idx = next((i for i, p in enumerate(payloads) if p.get("type") == "phase" and p.get("phase") == "writing"), -1)
    content_idx = next((i for i, p in enumerate(payloads) if p.get("type") == "content"), -1)
    analyzing_idx = next((i for i, p in enumerate(payloads) if p.get("type") == "phase" and p.get("phase") == "analyzing"), -1)
    assert analyzing_idx != -1
    assert writing_idx != -1
    assert content_idx != -1
    assert analyzing_idx < writing_idx
    assert writing_idx < content_idx
    assert not any(p.get("type") == "status" and p.get("status") == "starting" for p in payloads)


@pytest.mark.asyncio
async def test_stream_chat_turn_emits_reasoning_phase_before_writing(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_prompt_events(**kwargs) -> AsyncGenerator[dict, None]:
        yield {"type": "reasoning_start", "data": {}}
        yield {"type": "reasoning_delta", "data": {"reasoning": "planning"}}
        yield {"type": "item.delta", "data": {"delta": "final answer"}}
        yield {"type": "turn.ended", "data": {}}

    async def fake_iter_events_with_idle_timeout(*, source, idle_timeout_seconds):
        async for event in source:
            yield event

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.iter_prompt_events",
        fake_iter_prompt_events,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_events_with_idle_timeout",
        fake_iter_events_with_idle_timeout,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        AsyncMock(return_value=("sandbox-session-phase", False)),
    )

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "force",
    }
    messages = [{"role": "user", "content": "summarize pending tasks"}]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        payloads.append(_parse_sse_line(line))

    reasoning_phase_idx = next(
        (i for i, p in enumerate(payloads) if p.get("type") == "phase" and p.get("phase") == "reasoning"),
        -1,
    )
    writing_phase_idx = next(
        (i for i, p in enumerate(payloads) if p.get("type") == "phase" and p.get("phase") == "writing"),
        -1,
    )

    assert reasoning_phase_idx != -1
    assert writing_phase_idx != -1
    assert reasoning_phase_idx < writing_phase_idx


@pytest.mark.asyncio
async def test_stream_chat_turn_emits_validating_artifact_phase_on_artifact_markup(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_prompt_events(**kwargs) -> AsyncGenerator[dict, None]:
        yield {
            "type": "item.delta",
            "data": {"delta": '<antArtifact identifier="a1" type="text/markdown" title="T">'},
        }
        yield {"type": "item.delta", "data": {"delta": "artifact body"}}
        yield {"type": "item.delta", "data": {"delta": "</antArtifact>"}}
        yield {"type": "turn.ended", "data": {}}

    async def fake_iter_events_with_idle_timeout(*, source, idle_timeout_seconds):
        async for event in source:
            yield event

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.iter_prompt_events",
        fake_iter_prompt_events,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_events_with_idle_timeout",
        fake_iter_events_with_idle_timeout,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        AsyncMock(return_value=("sandbox-session-3", False)),
    )

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "force",
    }
    messages = [{"role": "user", "content": "create markdown artifact"}]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        payloads.append(_parse_sse_line(line))

    assert any(p.get("type") == "phase" and p.get("phase") == "validating_artifact" for p in payloads)


@pytest.mark.asyncio
async def test_stream_chat_turn_detects_split_artifact_marker_without_writing_phase(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_prompt_events(**kwargs) -> AsyncGenerator[dict, None]:
        yield {"type": "item.delta", "data": {"delta": "<ant"}}
        yield {"type": "item.delta", "data": {"delta": "Artifact identifier=\"a1\" type=\"text/markdown\" title=\"T\">"}}
        yield {"type": "item.delta", "data": {"delta": "artifact body"}}
        yield {"type": "item.delta", "data": {"delta": "</antArtifact>"}}
        yield {"type": "turn.ended", "data": {}}

    async def fake_iter_events_with_idle_timeout(*, source, idle_timeout_seconds):
        async for event in source:
            yield event

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.iter_prompt_events",
        fake_iter_prompt_events,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_events_with_idle_timeout",
        fake_iter_events_with_idle_timeout,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        AsyncMock(return_value=("sandbox-session-3b", False)),
    )

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "force",
    }
    messages = [{"role": "user", "content": "create markdown artifact"}]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        payloads.append(_parse_sse_line(line))

    assert any(p.get("type") == "phase" and p.get("phase") == "validating_artifact" for p in payloads)
    assert not any(p.get("type") == "phase" and p.get("phase") == "writing" for p in payloads)


@pytest.mark.asyncio
async def test_stream_chat_turn_does_not_duplicate_completed_text_after_deltas(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_prompt_events(**kwargs) -> AsyncGenerator[dict, None]:
        yield {"type": "item.delta", "data": {"delta": "hello"}}
        yield {
            "type": "item.completed",
            "data": {
                "item": {
                    "item_id": "item-1",
                    "content": [{"type": "text", "text": "hello"}],
                }
            },
        }
        yield {"type": "turn.ended", "data": {}}

    async def fake_iter_events_with_idle_timeout(*, source, idle_timeout_seconds):
        async for event in source:
            yield event

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.iter_prompt_events",
        fake_iter_prompt_events,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_events_with_idle_timeout",
        fake_iter_events_with_idle_timeout,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        AsyncMock(return_value=("sandbox-session-4", False)),
    )

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "force",
    }
    messages = [{"role": "user", "content": "hi"}]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        payloads.append(_parse_sse_line(line))

    content_payloads = [p for p in payloads if p.get("type") == "content"]
    assert len(content_payloads) == 1
    assert content_payloads[0].get("content") == "hello"


@pytest.mark.asyncio
async def test_stream_chat_turn_emits_richer_completed_snapshot_when_formatting_improves(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_prompt_events(**kwargs) -> AsyncGenerator[dict, None]:
        yield {"type": "item.delta", "data": {"delta": "| Task | Amount | | --- | --- | | Apple | £49.99 |"}}
        yield {
            "type": "item.completed",
            "data": {
                "item": {
                    "item_id": "item-1",
                    "content": [{"type": "text", "text": "| Task | Amount |\n| --- | --- |\n| Apple | £49.99 |"}],
                }
            },
        }
        yield {"type": "turn.ended", "data": {}}

    async def fake_iter_events_with_idle_timeout(*, source, idle_timeout_seconds):
        async for event in source:
            yield event

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.iter_prompt_events",
        fake_iter_prompt_events,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_events_with_idle_timeout",
        fake_iter_events_with_idle_timeout,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        AsyncMock(return_value=("sandbox-session-4b", False)),
    )

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "force",
    }
    messages = [{"role": "user", "content": "hi"}]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        payloads.append(_parse_sse_line(line))

    content_payloads = [p for p in payloads if p.get("type") == "content"]
    assert len(content_payloads) == 2
    assert content_payloads[-1].get("content") == "| Task | Amount |\n| --- | --- |\n| Apple | £49.99 |"


@pytest.mark.asyncio
async def test_stream_chat_turn_emits_error_when_turn_ends_without_content(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_prompt_events(**kwargs) -> AsyncGenerator[dict, None]:
        yield {"type": "reasoning_start", "data": {}}
        yield {"type": "reasoning_delta", "data": {"reasoning": "thinking..."}}
        yield {"type": "reasoning_done", "data": {}}
        yield {"type": "turn.ended", "data": {}}

    async def fake_iter_events_with_idle_timeout(*, source, idle_timeout_seconds):
        async for event in source:
            yield event

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.iter_prompt_events",
        fake_iter_prompt_events,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_events_with_idle_timeout",
        fake_iter_events_with_idle_timeout,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        AsyncMock(return_value=("sandbox-session-5", False)),
    )

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "force",
    }
    messages = [{"role": "user", "content": "hi"}]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        payloads.append(_parse_sse_line(line))

    assert any(p.get("type") == "error" and p.get("error_code") == "sandbox_no_content" for p in payloads)
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
async def test_stream_chat_turn_rejects_missing_membership_for_business_profile(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def should_not_be_called(*args, **kwargs):
        raise AssertionError("Direct LLM lane should not run when tenant access fails")

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", should_not_be_called)

    db = AsyncMock()
    db.execute.side_effect = [
        _ScalarOneResult(uuid4()),  # Business exists
        _ScalarOneResult(False),    # User not superadmin
        _ScalarOneResult(None),     # No membership row
    ]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context={"business_profile_id": str(uuid4()), "sandbox_enabled": True, "sandbox_mode": "auto"},
        messages=[{"role": "user", "content": "summarize"}],
        system_prompt=None,
        db=db,
        current_user={"id": str(uuid4())},
    ):
        payloads.append(_parse_sse_line(line))

    assert any(p.get("type") == "error" and p.get("error_code") == "forbidden" for p in payloads)
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
async def test_stream_chat_turn_fails_closed_when_billing_preflight_errors(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def should_not_run(*args, **kwargs):
        raise AssertionError("runtime should not start when billing preflight fails")
        yield  # pragma: no cover

    async def fail_check(**kwargs):  # noqa: ANN003
        raise AutumnError("Billing provider unavailable", status_code=502)

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.code_runtime_service.iter_prompt_events",
        should_not_run,
    )
    monkeypatch.setattr(orchestrator, "_check_credits_access", fail_check)

    db = AsyncMock()
    current_user = {"id": str(uuid4()), "email": "owner@example.com"}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "force",
    }
    messages = [{"role": "user", "content": "work on the repo"}]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="engineering",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        payloads.append(_parse_sse_line(line))

    assert any(
        p.get("type") == "error"
        and p.get("error_code") == "billing_unavailable"
        and "Billing provider unavailable" in str(p.get("error") or "")
        for p in payloads
    )
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
async def test_stream_chat_turn_rejects_unknown_business_profile(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def should_not_be_called(*args, **kwargs):
        raise AssertionError("Direct LLM lane should not run when profile is missing")

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", should_not_be_called)

    db = AsyncMock()
    db.execute.side_effect = [
        _ScalarOneResult(None),  # Business missing
    ]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="engineering",
        context={"business_profile_id": str(uuid4()), "sandbox_enabled": True, "sandbox_mode": "auto"},
        messages=[{"role": "user", "content": "status"}],
        system_prompt=None,
        db=db,
        current_user={"id": str(uuid4())},
    ):
        payloads.append(_parse_sse_line(line))

    assert any(
        p.get("type") == "error" and p.get("error_code") == "business_profile_not_found"
        for p in payloads
    )
    assert payloads[-1].get("type") == "done"
