"""Unit tests for finance/engineering prompt assembly behavior."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.api.v1.finance_chat import _build_finance_assembled_prompt
from app.api.v1.engineering_chat import (
    _build_engineering_assembled_prompt,
    _build_forced_engineering_tool_intent_instruction,
    _build_workspace_forced_tool_intent_bridge_instruction,
    _build_workspace_tool_intent_bridge_instruction,
    _resolve_engineering_chat_mode_for_request,
    _workspace_mode_allows_skill,
    _workspace_mode_allows_tool_intent_skill,
)
from app.services.persona_router import PersonaSelection


@pytest.mark.asyncio
async def test_finance_prompt_assembly_includes_engagement_contract_and_context(monkeypatch):
    assemble_mock = AsyncMock(return_value="<stimulir_prompt>\n...</stimulir_prompt>")
    monkeypatch.setattr("app.api.v1.finance_chat.assemble_prompt", assemble_mock)

    prompt = await _build_finance_assembled_prompt(
        db=AsyncMock(),
        context={
            "domain": "finance_ops",
            "operation_type": "month_end_close",
            "month_key": "2026-02",
            "thread_type": "task_thread",
            "tools_intended": ["ledger", "reconciliation"],
        },
        require_artifact=True,
        preferred_artifact_type="text/html",
        visualization_required=True,
        persona_selection=PersonaSelection(
            mode="close_controller",
            focus="focus",
            goal="goal",
            selection_reason="reason",
        ),
    )

    assert prompt.startswith("<stimulir_prompt>")
    assert "<engagement_contract>" in prompt
    assert "stance line in natural operator language" in prompt
    kwargs = assemble_mock.await_args.kwargs
    assert kwargs["domain"] == "finance_ops"
    assert kwargs["variables"]["tool_tags"] == "ledger, reconciliation"
    assert kwargs["variables"]["workspace_domain"] == "finance_ops"
    assert kwargs["runtime_context"]["tool_tags"] == "ledger, reconciliation"


@pytest.mark.asyncio
async def test_finance_prompt_assembly_fails_fast_when_assembly_errors(monkeypatch):
    assemble_mock = AsyncMock(side_effect=RuntimeError("boom"))
    monkeypatch.setattr("app.api.v1.finance_chat.assemble_prompt", assemble_mock)
    with pytest.raises(RuntimeError, match="boom"):
        await _build_finance_assembled_prompt(
            db=AsyncMock(),
            context={},
            require_artifact=False,
            preferred_artifact_type="text/markdown",
            visualization_required=False,
            persona_selection=PersonaSelection(
                mode="close_controller",
                focus="focus",
                goal="goal",
                selection_reason="reason",
            ),
        )


@pytest.mark.asyncio
async def test_finance_prompt_assembly_fails_fast_when_assembly_is_empty(monkeypatch):
    assemble_mock = AsyncMock(return_value="   ")
    monkeypatch.setattr("app.api.v1.finance_chat.assemble_prompt", assemble_mock)
    with pytest.raises(RuntimeError, match="empty finance base prompt"):
        await _build_finance_assembled_prompt(
            db=AsyncMock(),
            context={},
            require_artifact=False,
            preferred_artifact_type="text/markdown",
            visualization_required=False,
            persona_selection=PersonaSelection(
                mode="close_controller",
                focus="focus",
                goal="goal",
                selection_reason="reason",
            ),
        )


@pytest.mark.asyncio
async def test_finance_prompt_assembly_includes_connected_provider_snapshot(monkeypatch):
    assemble_mock = AsyncMock(return_value="<stimulir_prompt>\nfinance\n</stimulir_prompt>")
    monkeypatch.setattr("app.api.v1.finance_chat.assemble_prompt", assemble_mock)

    prompt = await _build_finance_assembled_prompt(
        db=AsyncMock(),
        context={
            "domain": "finance_ops",
            "connected_finance_providers": "- provider=stripe; slot=revenue; status=connected; label=Acme Stripe; mode=test",
            "live_finance_snapshot_intent": "revenue_summary",
            "live_finance_snapshot": '{"intent":"revenue_summary","artifacts":[{"kind":"chart","title":"Billed vs collected"}]}',
        },
        require_artifact=True,
        preferred_artifact_type="application/vnd.stimulir.finance+json",
        visualization_required=True,
        persona_selection=PersonaSelection(
            mode="close_controller",
            focus="focus",
            goal="goal",
            selection_reason="reason",
        ),
    )

    assert "<connected_finance_providers>" in prompt
    assert "<live_finance_snapshot intent=\"revenue_summary\">" in prompt
    assert "Finance UI artifact contract" in prompt
    assert "Do not claim Stripe or Attio are unavailable" in prompt
    kwargs = assemble_mock.await_args.kwargs
    assert "connected_finance_providers" in kwargs["runtime_context"]


@pytest.mark.asyncio
async def test_finance_prompt_assembly_includes_orchestrator_contract(monkeypatch):
    assemble_mock = AsyncMock(return_value="<stimulir_prompt>\nfinance\n</stimulir_prompt>")
    monkeypatch.setattr("app.api.v1.finance_chat.assemble_prompt", assemble_mock)

    prompt = await _build_finance_assembled_prompt(
        db=AsyncMock(),
        context={"operation_type": "collections", "tools_intended": ["invoices", "collections"]},
        require_artifact=False,
        preferred_artifact_type="text/markdown",
        visualization_required=False,
        persona_selection=PersonaSelection(
            mode="close_controller",
            focus="focus",
            goal="goal",
            selection_reason="reason",
        ),
        user_prompt="Who owes us money right now and which invoices should I chase first?",
    )

    assert "<finance_orchestrator_contract>" in prompt
    assert "unpaid or overdue customer invoices are accounts-receivable chase work" in prompt
    assert "emit tool_intents before the final answer" in prompt


@pytest.mark.asyncio
async def test_finance_prompt_assembly_switches_contract_for_workspace_mode(monkeypatch):
    assemble_mock = AsyncMock(return_value="<stimulir_prompt>\nfinance\n</stimulir_prompt>")
    monkeypatch.setattr("app.api.v1.finance_chat.assemble_prompt", assemble_mock)

    prompt = await _build_finance_assembled_prompt(
        db=AsyncMock(),
        context={
            "chat_mode": "workspace",
            "tools_intended": ["developer_worker", "google_workspace"],
        },
        require_artifact=False,
        preferred_artifact_type="text/markdown",
        visualization_required=False,
        persona_selection=PersonaSelection(
            mode="close_controller",
            focus="focus",
            goal="goal",
            selection_reason="reason",
        ),
        user_prompt="Analyze the attached close data in the runtime and finish the report.",
    )

    assert "<finance_workspace_runtime_contract>" in prompt
    assert "Developer Worker or workspace runtime lane is active" in prompt
    assert "Prefer programmatic tool execution" in prompt
    kwargs = assemble_mock.await_args.kwargs
    assert kwargs["variables"]["quality_requirements"].startswith("Answer as a runtime-backed finance analyst")
    assert kwargs["variables"]["workspace_domain"] == "finance_workspace"
    assert kwargs["runtime_context"]["chat_mode"] == "workspace"


@pytest.mark.asyncio
async def test_finance_prompt_assembly_uses_govern_surface_mode_for_capability_scope(monkeypatch):
    assemble_mock = AsyncMock(return_value="<stimulir_prompt>\nfinance\n</stimulir_prompt>")
    monkeypatch.setattr("app.api.v1.finance_chat.assemble_prompt", assemble_mock)
    monkeypatch.setattr(
        "app.services.chat_capability_manifest.render_capability_manifest",
        lambda scope, current_user: "<available_capabilities />",
    )

    await _build_finance_assembled_prompt(
        db=AsyncMock(),
        context={
            "domain": "finance_ops",
            "surface_mode": "govern",
            "mode_context": "govern",
        },
        require_artifact=False,
        preferred_artifact_type="text/markdown",
        visualization_required=False,
        persona_selection=PersonaSelection(
            mode="close_controller",
            focus="focus",
            goal="goal",
            selection_reason="reason",
        ),
        current_user={"id": "user-1"},
    )

    kwargs = assemble_mock.await_args.kwargs
    assert kwargs["runtime_context"]["surface_mode"] == "govern"


@pytest.mark.asyncio
async def test_engineering_prompt_assembly_uses_tool_tags(monkeypatch):
    assemble_mock = AsyncMock(return_value="<stimulir_prompt>\neng\n</stimulir_prompt>")
    monkeypatch.setattr("app.api.v1.engineering_chat.assemble_prompt", assemble_mock)

    prompt = await _build_engineering_assembled_prompt(
        db=AsyncMock(),
        business_profile_id="bp-123",
        context={
            "operation_type": "project_tracking",
            "month_key": "2026-02",
            "thread_type": "task_thread",
            "tools_intended": ["github", "linear"],
        },
        persona_selection=PersonaSelection(
            mode="delivery_architect",
            focus="focus",
            goal="goal",
            selection_reason="reason",
        ),
    )

    assert prompt.startswith("<stimulir_prompt>")
    kwargs = assemble_mock.await_args.kwargs
    assert kwargs["domain"] == "engineering_ops"
    assert kwargs["variables"]["tool_tags"] == "github, linear"
    assert kwargs["variables"]["workspace_domain"] == "engineering_ops"
    assert kwargs["runtime_context"]["tool_tags"] == "github, linear"


@pytest.mark.asyncio
async def test_engineering_prompt_assembly_switches_contract_for_workspace_mode(monkeypatch):
    assemble_mock = AsyncMock(return_value="<stimulir_prompt>\neng\n</stimulir_prompt>")
    monkeypatch.setattr("app.api.v1.engineering_chat.assemble_prompt", assemble_mock)

    prompt = await _build_engineering_assembled_prompt(
        db=AsyncMock(),
        business_profile_id="bp-123",
        context={"tools_intended": ["repo", "tests"]},
        persona_selection=PersonaSelection(
            mode="delivery_architect",
            focus="focus",
            goal="goal",
            selection_reason="reason",
        ),
        chat_mode="workspace",
        coding_intent="root_cause_analysis",
    )

    assert "repo-analysis or coding assistant" in prompt
    assert "The business consequence with concrete numbers" not in prompt
    assert "Current coding intent: root_cause_analysis" in prompt
    kwargs = assemble_mock.await_args.kwargs
    assert kwargs["variables"]["workspace_domain"] == "engineering_workspace"
    assert kwargs["runtime_context"]["chat_mode"] == "workspace"
    assert kwargs["runtime_context"]["coding_intent"] == "root_cause_analysis"


@pytest.mark.asyncio
async def test_engineering_workspace_prompt_includes_prefetched_task_context(monkeypatch):
    assemble_mock = AsyncMock(return_value="<stimulir_prompt>\neng\n</stimulir_prompt>")
    monkeypatch.setattr("app.api.v1.engineering_chat.assemble_prompt", assemble_mock)

    prompt = await _build_engineering_assembled_prompt(
        db=AsyncMock(),
        business_profile_id="bp-123",
        user_prompt="open the Code Runtime health indicator task and explain what files need to change",
        context={
            "workspace_task_reference_context": (
                "Matched synced Linear issue:\n"
                "- identifier: ENG-123\n"
                "- title: Code Runtime health indicator\n"
                "- url: https://linear.app/acme/issue/ENG-123\n"
            )
        },
        persona_selection=PersonaSelection(
            mode="delivery_architect",
            focus="focus",
            goal="goal",
            selection_reason="reason",
        ),
        chat_mode="workspace",
        coding_intent="connector_use",
    )

    assert "<workspace_task_reference" in prompt
    assert "ENG-123" in prompt
    assert "Code Runtime health indicator" in prompt


@pytest.mark.asyncio
async def test_engineering_prompt_assembly_includes_connected_provider_snapshot(monkeypatch):
    assemble_mock = AsyncMock(return_value="<stimulir_prompt>\neng\n</stimulir_prompt>")
    monkeypatch.setattr("app.api.v1.engineering_chat.assemble_prompt", assemble_mock)

    prompt = await _build_engineering_assembled_prompt(
        db=AsyncMock(),
        business_profile_id="bp-123",
        context={
            "connected_business_providers": (
                "- provider=attio; slot=crm; status=connected; label=Acme CRM; mode=test; capabilities=crm,companies,accounts,tasks\n"
                "- provider=stripe; slot=revenue; status=connected; label=Acme Stripe; mode=test; capabilities=revenue,billing,invoices,balance"
            ),
            "live_business_provider_snapshot": '{"providers":[{"provider":"stripe","month_key":"2026-03"}]}',
        },
        persona_selection=PersonaSelection(
            mode="delivery_architect",
            focus="focus",
            goal="goal",
            selection_reason="reason",
        ),
    )

    assert "<connected_business_providers>" in prompt
    assert "<live_business_provider_snapshot>" in prompt
    assert "Do not tell the operator to reconnect Stripe or Attio" in prompt
    kwargs = assemble_mock.await_args.kwargs
    assert "connected_business_providers" in kwargs["runtime_context"]


@pytest.mark.asyncio
async def test_engineering_prompt_assembly_includes_lifecycle_summary_xml(monkeypatch):
    assemble_mock = AsyncMock(return_value="<stimulir_prompt>\neng\n</stimulir_prompt>")
    monkeypatch.setattr("app.api.v1.engineering_chat.assemble_prompt", assemble_mock)

    prompt = await _build_engineering_assembled_prompt(
        db=AsyncMock(),
        business_profile_id="bp-123",
        context={
            "connected_business_providers": "- provider=attio; status=connected",
            "integration_lifecycle_summary": "attio=connected | stripe=not_connected",
        },
        persona_selection=PersonaSelection(
            mode="delivery_architect",
            focus="focus",
            goal="goal",
            selection_reason="reason",
        ),
    )

    assert "<integration_lifecycle_summary>" in prompt


@pytest.mark.asyncio
async def test_engineering_prompt_assembly_includes_orchestrator_contract(monkeypatch):
    assemble_mock = AsyncMock(return_value="<stimulir_prompt>\neng\n</stimulir_prompt>")
    monkeypatch.setattr("app.api.v1.engineering_chat.assemble_prompt", assemble_mock)

    prompt = await _build_engineering_assembled_prompt(
        db=AsyncMock(),
        business_profile_id="bp-123",
        user_prompt="Is Linear connected and what deploys are pending review?",
        context={"operation_type": "integration_status", "tools_intended": ["linear", "deploys"]},
        persona_selection=PersonaSelection(
            mode="delivery_architect",
            focus="focus",
            goal="goal",
            selection_reason="reason",
        ),
        chat_mode="ops",
    )

    assert "<engineering_orchestrator_contract>" in prompt
    assert "Use the direct capability lane for current status, integration state, backlog, PR/review, deploy, and workflow questions." in prompt
    assert "If the answer depends on current engineering state, emit tool_intents before giving a final answer." in prompt


@pytest.mark.asyncio
async def test_engineering_workspace_prompt_assembly_keeps_code_runtime_for_gateway_tools(monkeypatch):
    assemble_mock = AsyncMock(return_value="<stimulir_prompt>\neng\n</stimulir_prompt>")
    monkeypatch.setattr("app.api.v1.engineering_chat.assemble_prompt", assemble_mock)

    prompt = await _build_engineering_assembled_prompt(
        db=AsyncMock(),
        business_profile_id="bp-123",
        user_prompt="List the engineering integrations connected for this workspace",
        context={"operation_type": "integration_status", "tools_intended": ["github", "linear"]},
        persona_selection=PersonaSelection(
            mode="delivery_architect",
            focus="focus",
            goal="goal",
            selection_reason="reason",
        ),
        chat_mode="workspace",
    )

    assert "In Engineering workspace, the code-runtime lane is mandatory for every prompt" in prompt
    assert "emit Stimulir capability gateway tool_intents from inside code-runtime" in prompt
    assert "Use the direct capability lane" not in prompt


def test_engineering_chat_mode_uses_workspace_thread_metadata_for_status_prompts():
    mode = _resolve_engineering_chat_mode_for_request(
        "List the engineering integrations connected for this workspace",
        context={"thread_type": "month_workspace"},
    )

    assert mode == "workspace"


def test_engineering_chat_mode_uses_workspace_query_param_for_status_prompts():
    request = SimpleNamespace(query_params={"thread": "workspace"})
    mode = _resolve_engineering_chat_mode_for_request(
        "Check Google Workspace status for this workspace",
        context={"thread_type": "task_thread"},
        request=request,
    )

    assert mode == "workspace"


@pytest.mark.asyncio
async def test_engineering_prompt_assembly_fails_fast_when_assembly_errors(monkeypatch):
    assemble_mock = AsyncMock(side_effect=RuntimeError("assembly failed"))
    monkeypatch.setattr("app.api.v1.engineering_chat.assemble_prompt", assemble_mock)
    with pytest.raises(RuntimeError, match="assembly failed"):
        await _build_engineering_assembled_prompt(
            db=AsyncMock(),
            business_profile_id="bp-123",
            context={},
            persona_selection=PersonaSelection(
                mode="delivery_architect",
                focus="focus",
                goal="goal",
                selection_reason="reason",
            ),
        )


@pytest.mark.asyncio
async def test_engineering_prompt_assembly_fails_fast_when_assembly_is_empty(monkeypatch):
    assemble_mock = AsyncMock(return_value="")
    monkeypatch.setattr("app.api.v1.engineering_chat.assemble_prompt", assemble_mock)
    with pytest.raises(RuntimeError, match="empty engineering base prompt"):
        await _build_engineering_assembled_prompt(
            db=AsyncMock(),
            business_profile_id="bp-123",
            context={},
            persona_selection=PersonaSelection(
                mode="delivery_architect",
                focus="focus",
                goal="goal",
                selection_reason="reason",
            ),
        )


def test_engineering_forced_tool_intent_instruction_targets_linear_integration_queries():
    instruction = _build_forced_engineering_tool_intent_instruction("what of linear integration")

    assert instruction is not None
    assert "list_engineering_integrations" in instruction
    assert '"provider": "linear_mcp"' in instruction


def test_engineering_forced_tool_intent_instruction_targets_generic_integration_queries():
    instruction = _build_forced_engineering_tool_intent_instruction(
        "List the engineering integrations connected for this workspace"
    )

    assert instruction is not None
    assert "list_engineering_integrations" in instruction
    assert '"args": {}' in instruction


def test_engineering_forced_tool_intent_instruction_targets_google_workspace_status():
    instruction = _build_forced_engineering_tool_intent_instruction(
        "Check Google Workspace status for this workspace and show any reconnect/permission card if needed."
    )

    assert instruction is not None
    assert "get_google_workspace_status" in instruction
    assert '"args": {}' in instruction
    assert "list_engineering_integrations" not in instruction


def test_engineering_forced_tool_intent_instruction_targets_linear_issue_queries():
    instruction = _build_forced_engineering_tool_intent_instruction("show me the linear backlog")

    assert instruction is not None
    assert "list_linear_issues" in instruction


def test_engineering_forced_tool_intent_instruction_targets_github_pr_queries():
    instruction = _build_forced_engineering_tool_intent_instruction("what github prs need review")

    assert instruction is not None
    assert "list_pull_requests" in instruction


def test_engineering_workspace_forced_tool_intent_bridge_blocks_shell_for_live_provider_state():
    bridge = _build_workspace_forced_tool_intent_bridge_instruction()

    assert "capability gateway" in bridge
    assert "Do NOT call bash" in bridge
    assert "Emit the forced JSON tool_intents block" in bridge


def test_engineering_workspace_allows_capability_gateway_tool_intent_skills():
    meta = {
        "skill_id": "engineering_integrations",
        "skill_name": "Engineering Integrations",
        "output_format": "tool_intents",
    }

    assert _workspace_mode_allows_tool_intent_skill(
        meta,
        "List the engineering integrations connected for this workspace",
    )
    bridge = _build_workspace_tool_intent_bridge_instruction(meta)
    assert "Stimulir capability gateway tools still own live" in bridge
    assert "emit the required JSON tool_intents block" in bridge


def test_engineering_workspace_allows_advisory_skills_inside_code_runtime():
    assert _workspace_mode_allows_skill(
        {
            "skill_id": "hybrie_usage_economics_calculator",
            "skill_name": "HybrIE Usage Economics Calculator",
            "output_format": "prose",
        },
        "Use the Hybrie usage economics calculator skill.",
    )
    assert _workspace_mode_allows_skill(
        {
            "skill_id": "ai_pricing_analysis",
            "skill_name": "AI Pricing Analysis",
            "output_format": "prose",
        },
        "Use the AI pricing analysis skill to build a cost model.",
    )


def test_engineering_workspace_does_not_enable_non_tool_intent_skill_bridge():
    assert not _workspace_mode_allows_tool_intent_skill(
        {"skill_id": "some_inline_skill", "output_format": "inline_widget"},
        "show me a widget",
    )
    assert _build_workspace_tool_intent_bridge_instruction(
        {"skill_id": "some_inline_skill", "output_format": "inline_widget"}
    ) == ""
