from unittest.mock import AsyncMock

import pytest

from app.services.memory_query_service import MemoryQueryService
from app.services.prompt_assembly import PromptAssembly


@pytest.mark.asyncio
async def test_memory_query_service_formats_finance_context(monkeypatch):
    service = MemoryQueryService()

    async def fake_gather(client, base_url, business_profile_id):
        return (
            {
                "daily_brief": {"summary": "3 approvals pending."},
                "blockers": [{"detail": "Month-end close blocked by stale approval."}],
            },
            {
                "next_actions": [{"summary": "Review the approval queue today."}],
            },
            {
                "patterns": [{"summary": "AWS usually maps to cloud infrastructure.", "confidence": 0.91}],
            },
        )

    monkeypatch.setattr("app.services.memory_query_service._gather_finance_context", fake_gather)
    context = await service.get_finance_prompt_context(business_profile_id="bp_123")

    assert context["finance_daily_brief"] == "3 approvals pending."
    assert "Month-end close blocked" in context["finance_memory_blockers"]
    assert "Review the approval queue" in context["finance_memory_next_actions"]
    assert "AWS usually maps to cloud infrastructure" in context["finance_memory_patterns"]


@pytest.mark.asyncio
async def test_prompt_assembly_augments_finance_runtime_context(monkeypatch):
    assembly = PromptAssembly(db=AsyncMock())

    async def fake_load(key: str, variables, *, required: bool):
        return f"content-for-{key}"

    monkeypatch.setattr(assembly, "_load_block", fake_load)
    monkeypatch.setattr(
        "app.services.prompt_assembly.MemoryQueryService.get_finance_prompt_context",
        AsyncMock(return_value={
            "finance_daily_brief": "Daily brief summary",
            "finance_memory_next_actions": "- Follow up",
        }),
    )

    prompt = await assembly.assemble(
        domain="finance_ops",
        variables={},
        runtime_context={"business_profile_id": "bp_123", "operation_type": "month_end_close"},
    )

    assert "finance_daily_brief" in prompt
    assert "Daily brief summary" in prompt
    assert "finance_memory_next_actions" in prompt
