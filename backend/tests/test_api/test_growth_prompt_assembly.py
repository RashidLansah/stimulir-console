"""Unit tests for growth chat prompt assembly behavior."""
from unittest.mock import AsyncMock

import pytest

from app.api.v1 import growth
from app.services.persona_router import PersonaSelection


@pytest.mark.asyncio
async def test_growth_context_prompt_uses_modular_assembly_for_chat(monkeypatch):
    assemble_mock = AsyncMock(return_value="<stimulir_prompt>\n...</stimulir_prompt>")
    monkeypatch.setattr("app.api.v1.growth.assemble_prompt", assemble_mock)

    prompt = await growth.get_context_studio_system_prompt(
        db=AsyncMock(),
        mode="chat",
        persona_selection=PersonaSelection(
            mode="pipeline_strategist",
            focus="focus",
            goal="goal",
            selection_reason="reason",
        ),
        context={
            "tools_intended": ["growth_radar", "growth_experiment"],
            "operation_type": "growth_ops",
            "month_key": "2026-02",
            "thread_type": "task_thread",
        },
    )

    assert prompt.startswith("<stimulir_prompt>\n...</stimulir_prompt>")
    assert "<engagement_contract>" in prompt
    assert "<artifact_contract>" in prompt
    assemble_mock.assert_awaited_once()
    kwargs = assemble_mock.await_args.kwargs
    assert kwargs["domain"] == "growth"
    assert kwargs["variables"]["tool_tags"] == "growth_radar, growth_experiment"
    assert kwargs["variables"]["workspace_domain"] == "growth"
    assert kwargs["runtime_context"]["domain"] == "growth"


@pytest.mark.asyncio
async def test_growth_context_prompt_includes_connected_provider_snapshot(monkeypatch):
    assemble_mock = AsyncMock(return_value="<assembled_growth_prompt>")
    monkeypatch.setattr("app.api.v1.growth.assemble_prompt", assemble_mock)

    prompt = await growth.get_context_studio_system_prompt(
        db=AsyncMock(),
        mode="chat",
        persona_selection=PersonaSelection(
            mode="pipeline_strategist",
            focus="focus",
            goal="goal",
            selection_reason="reason",
        ),
        context={
            "connected_business_providers": (
                "- provider=attio; slot=crm; status=connected; label=Acme CRM; mode=test; capabilities=crm,companies,accounts,tasks\n"
                "- provider=stripe; slot=revenue; status=connected; label=Acme Stripe; mode=test; capabilities=revenue,billing,invoices,balance"
            ),
            "live_business_provider_snapshot": '{"providers":[{"provider":"stripe","month_key":"2026-03"}]}',
        },
    )

    assert "<connected_business_providers>" in prompt
    assert "<live_business_provider_snapshot>" in prompt
    assert "Do not tell the operator to reconnect Stripe or Attio" in prompt
    kwargs = assemble_mock.await_args.kwargs
    assert "connected_business_providers" in kwargs["runtime_context"]


@pytest.mark.asyncio
async def test_growth_context_prompt_uses_govern_surface_mode_and_lifecycle_xml(monkeypatch):
    assemble_mock = AsyncMock(return_value="<assembled_growth_prompt>")
    monkeypatch.setattr("app.api.v1.growth.assemble_prompt", assemble_mock)

    prompt = await growth.get_context_studio_system_prompt(
        db=AsyncMock(),
        mode="govern",
        persona_selection=PersonaSelection(
            mode="pipeline_strategist",
            focus="focus",
            goal="goal",
            selection_reason="reason",
        ),
        context={
            "surface_mode": "govern",
            "integration_lifecycle_summary": "attio=connected | stripe=not_connected",
        },
    )

    kwargs = assemble_mock.await_args.kwargs
    assert kwargs["runtime_context"]["surface_mode"] == "govern"
    assert "<integration_lifecycle_summary>" in prompt


@pytest.mark.asyncio
async def test_growth_context_prompt_switches_contract_for_workspace_mode(monkeypatch):
    assemble_mock = AsyncMock(return_value="<assembled_growth_prompt>")
    monkeypatch.setattr("app.api.v1.growth.assemble_prompt", assemble_mock)

    prompt = await growth.get_context_studio_system_prompt(
        db=AsyncMock(),
        mode="chat",
        persona_selection=PersonaSelection(
            mode="pipeline_strategist",
            focus="focus",
            goal="goal",
            selection_reason="reason",
        ),
        user_prompt="Use the runtime to analyze the attached growth data and finish the shortlist.",
        context={
            "chat_mode": "workspace",
            "tools_intended": ["developer_worker", "google_workspace"],
        },
    )

    assert "<growth_workspace_runtime_contract>" in prompt
    assert "Developer Worker or workspace runtime lane is active" in prompt
    assert "Prefer programmatic tool execution" in prompt
    kwargs = assemble_mock.await_args.kwargs
    assert kwargs["variables"]["quality_requirements"].startswith("Answer as a runtime-backed growth analyst")
    assert kwargs["variables"]["workspace_domain"] == "growth_workspace"
    assert kwargs["runtime_context"]["chat_mode"] == "workspace"


@pytest.mark.asyncio
async def test_growth_context_prompt_appends_mode_addendum_for_browser(monkeypatch):
    assemble_mock = AsyncMock(return_value="<assembled_growth_prompt>")
    monkeypatch.setattr("app.api.v1.growth.assemble_prompt", assemble_mock)

    prompt = await growth.get_context_studio_system_prompt(
        db=AsyncMock(),
        mode="browser",
        persona_selection=PersonaSelection(
            mode="pipeline_strategist",
            focus="focus",
            goal="goal",
            selection_reason="reason",
        ),
        context={},
    )

    assert prompt.startswith("<assembled_growth_prompt>")
    assert "Stimulir Growth Browser agent" in prompt


@pytest.mark.asyncio
async def test_growth_context_prompt_fails_fast_when_assembly_fails(monkeypatch):
    assemble_mock = AsyncMock(side_effect=RuntimeError("assembly failed"))
    monkeypatch.setattr("app.api.v1.growth.assemble_prompt", assemble_mock)
    with pytest.raises(RuntimeError, match="assembly failed"):
        await growth.get_context_studio_system_prompt(
            db=AsyncMock(),
            mode="chat",
            persona_selection=PersonaSelection(
                mode="pipeline_strategist",
                focus="focus",
                goal="goal",
                selection_reason="reason",
            ),
            context={},
        )


@pytest.mark.asyncio
async def test_growth_context_prompt_fails_fast_when_assembly_is_empty(monkeypatch):
    assemble_mock = AsyncMock(return_value="   ")
    monkeypatch.setattr("app.api.v1.growth.assemble_prompt", assemble_mock)
    with pytest.raises(RuntimeError, match="empty growth base prompt"):
        await growth.get_context_studio_system_prompt(
            db=AsyncMock(),
            mode="chat",
            persona_selection=PersonaSelection(
                mode="pipeline_strategist",
                focus="focus",
                goal="goal",
                selection_reason="reason",
            ),
            context={},
        )


def test_growth_preferred_artifact_type_uses_html_for_presentations():
    preferred = growth._growth_preferred_artifact_type(
        context={},
        user_prompt="Create a board readout presentation from these signals",
    )
    assert preferred == "text/html"


def test_growth_preferred_artifact_type_uses_html_for_visualise_requests():
    preferred = growth._growth_preferred_artifact_type(
        context={},
        user_prompt="visualise it",
    )
    assert preferred == "text/html"


def test_growth_preferred_artifact_type_uses_grid_for_spreadsheet_requests():
    preferred = growth._growth_preferred_artifact_type(
        context={},
        user_prompt="put this in a spreadsheet",
    )
    assert preferred == growth.GRID_ARTIFACT_TYPE


def test_growth_artifact_required_for_visualise_requests():
    required = growth._growth_artifact_required(
        context={},
        user_prompt="visualise it",
    )
    assert required is True


def test_growth_artifact_required_for_spreadsheet_requests():
    required = growth._growth_artifact_required(
        context={},
        user_prompt="put this in a spreadsheet",
    )
    assert required is True


def test_growth_artifact_required_ignores_model_output_markers_in_strict_mode():
    required = growth._growth_artifact_required(
        context={},
        user_prompt="quick answer",
        model_content='<antArtifact identifier="x" type="text/html">...</antArtifact>',
    )
    assert required is False


def test_growth_preferred_artifact_type_ignores_model_html_in_strict_mode():
    preferred = growth._growth_preferred_artifact_type(
        context={},
        user_prompt="quick answer",
        model_content="<div>html from model output</div>",
    )
    assert preferred == "text/markdown"
