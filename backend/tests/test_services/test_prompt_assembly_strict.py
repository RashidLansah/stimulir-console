from unittest.mock import AsyncMock

import pytest

from app.services.prompt_assembly import (
    DOMAIN_OVERLAY_KEYS,
    PROMPT_BLOCK_KEYS,
    PromptAssembly,
)


@pytest.mark.asyncio
async def test_prompt_assembly_raises_when_required_block_missing(monkeypatch):
    assembly = PromptAssembly(db=AsyncMock())

    async def fake_load(key: str, variables, *, required: bool):
        if key == PROMPT_BLOCK_KEYS["persona_router"]:
            raise RuntimeError(f"missing_prompt:{key}")
        return f"content-for-{key}"

    monkeypatch.setattr(assembly, "_load_block", fake_load)

    with pytest.raises(RuntimeError, match="persona_router:stimulir_persona_router_v1"):
        await assembly.assemble(domain="finance_ops", variables={})


@pytest.mark.asyncio
async def test_prompt_assembly_includes_all_blocks_and_overlay(monkeypatch):
    assembly = PromptAssembly(db=AsyncMock())

    async def fake_load(key: str, variables, *, required: bool):
        return f"content-for-{key}"

    monkeypatch.setattr(assembly, "_load_block", fake_load)

    prompt = await assembly.assemble(
        domain="growth",
        variables={"persona_mode": "pipeline_strategist"},
        runtime_context={"domain": "growth", "operation_type": "growth_ops"},
    )

    assert "<stimulir_prompt>" in prompt
    assert f"content-for-{PROMPT_BLOCK_KEYS['persona_router']}" in prompt
    assert f"content-for-{PROMPT_BLOCK_KEYS['quality_gate']}" in prompt
    assert f"content-for-{DOMAIN_OVERLAY_KEYS['growth']}" in prompt
    assert f"content-for-{PROMPT_BLOCK_KEYS['stream_formatting_contract']}" in prompt
    assert "<runtime_context>" in prompt


@pytest.mark.asyncio
async def test_prompt_assembly_raises_when_stream_formatting_contract_missing(monkeypatch):
    assembly = PromptAssembly(db=AsyncMock())

    async def fake_load(key: str, variables, *, required: bool):
        if key == PROMPT_BLOCK_KEYS["stream_formatting_contract"]:
            raise RuntimeError(f"missing_prompt:{key}")
        return f"content-for-{key}"

    monkeypatch.setattr(assembly, "_load_block", fake_load)

    with pytest.raises(RuntimeError, match="stream_formatting_contract:stimulir_stream_formatting_contract_v1"):
        await assembly.assemble(domain="finance_ops", variables={})
