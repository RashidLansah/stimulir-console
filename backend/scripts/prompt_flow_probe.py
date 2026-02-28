import asyncio
from app.core.database import AsyncSessionLocal
from app.api.v1.finance_chat import _build_finance_assembled_prompt, _artifact_required, _preferred_artifact_type
from app.services.growth_llm import get_growth_llm

USER1 = "Tell me about all these tasks, don't make up numbers"
USER2 = "visualise it"

# Simulate many pinned tasks like your screenshot
TASK_IDS = [f"t{i:02d}" for i in range(1, 47)]

CONTEXT_BASE = {
    "domain": "finance_ops",
    "operation_type": "month_end_close",
    "thread_type": "task_thread",
    "month_key": "2026-02",
    "tools_intended": ["notion", "developer_worker"],
    "business_profile_name": "Acme Corporation",
    "business_industry": "SaaS",
    "task_ids": TASK_IDS,
}

SAMPLE_CONTEXT_PAYLOAD = """System:
Pinned context: attachments
- 18 bank transaction review tasks
- vendors: Supabase, Anthropic PBC, Apple/LinkedIn
- confidence band: 75%-90%

User:
{user}
"""


async def run_case(user_text: str):
    ctx = dict(CONTEXT_BASE)
    require = _artifact_required(ctx, user_text)
    preferred = _preferred_artifact_type(ctx, user_text)
    vis = preferred == "text/html"

    async with AsyncSessionLocal() as db:
        system_prompt = await _build_finance_assembled_prompt(
            db,
            context=ctx,
            require_artifact=require,
            preferred_artifact_type=preferred,
            visualization_required=vis,
        )

        llm = get_growth_llm()
        if not llm.is_configured():
            return {
                "require": require,
                "preferred": preferred,
                "output": "LLM not configured",
            }

        res = await llm.generate(
            prompt=SAMPLE_CONTEXT_PAYLOAD.format(user=user_text),
            system_prompt=system_prompt,
            temperature=0.2,
            max_tokens=280,
        )
        return {
            "require": require,
            "preferred": preferred,
            "output": (res.get("content") or "").strip(),
            "success": res.get("success"),
            "model": res.get("model"),
        }


async def main():
    r1 = await run_case(USER1)
    r2 = await run_case(USER2)

    print("CASE 1:", USER1)
    print("artifact_required:", r1["require"], "preferred:", r1["preferred"])
    print("model:", r1.get("model"), "success:", r1.get("success"))
    print("output:\n", r1["output"])

    print("\nCASE 2:", USER2)
    print("artifact_required:", r2["require"], "preferred:", r2["preferred"])
    print("model:", r2.get("model"), "success:", r2.get("success"))
    print("output:\n", r2["output"])

asyncio.run(main())
