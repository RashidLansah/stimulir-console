import pytest

from app.services.growth_content_skill_graph import (
    CONTENT_CHAIN_SKILL_ID,
    CONTENT_CHAIN_MARKDOWN_MIME,
    build_content_chain_markdown_artifact,
    build_content_skill_context,
    generate_content_chain_artifact,
    normalize_content_chain_payload,
    normalize_content_platforms,
    render_content_chain_markdown,
)


def test_normalize_content_platforms_maps_substack_to_newsletter():
    assert normalize_content_platforms(["Twitter", "Substack", "LinkedIn", "twitter"]) == [
        "x",
        "newsletter",
        "linkedin",
    ]


def test_build_content_skill_context_loads_selected_platform_nodes():
    context = build_content_skill_context(["x", "newsletter"])

    assert "<skill_node path=\"index.md\">" in context
    assert "<skill_node path=\"platforms/x.md\">" in context
    assert "<skill_node path=\"platforms/newsletter.md\">" in context
    assert "Content Skill Graph" in context


def test_normalize_content_chain_payload_preserves_order_and_artifact_shape():
    payload = normalize_content_chain_payload(
        {
            "topic": "Adaptive intelligence",
            "summary": "Adaptive systems beat brute-force scale.",
            "platform_outputs": {
                "newsletter": {
                    "title": "The slow death of scaling",
                    "format": "newsletter",
                    "body": "Long form",
                    "expected_response": "Builder replies",
                    "risks": ["Overclaims"],
                    "reuse_notes": ["Turn into a founder note"],
                },
                "x": {"title": "Scale is not enough", "format": "thread", "body": "Short form"},
            },
            "guardrails": ["Do not leak private implementation names"],
        },
        topic="Adaptive intelligence",
        platforms=["x", "newsletter"],
        request_metadata={"source_title": "On the Slow Death of Scaling", "source_url": "https://ssrn.com/abstract=5877662"},
    )

    assert payload["skill_id"] == CONTENT_CHAIN_SKILL_ID
    assert payload["artifact_type"] == "content_chain"
    assert payload["platforms"] == ["x", "newsletter"]
    assert [item["platform"] for item in payload["platform_outputs"]] == ["x", "newsletter"]
    assert payload["source"]["title"] == "On the Slow Death of Scaling"
    assert payload["platform_outputs"][1]["expected_response"] == "Builder replies"
    assert payload["platform_outputs"][1]["risks"] == ["Overclaims"]
    assert payload["platform_outputs"][1]["reuse_notes"] == ["Turn into a founder note"]


def test_render_content_chain_markdown_uses_skill_template_and_structured_payload():
    payload = normalize_content_chain_payload(
        {
            "topic": "Adaptive intelligence",
            "summary": "Adaptive systems beat brute-force scale.",
            "platform_outputs": {
                "x": {
                    "title": "Scale is not enough",
                    "format": "thread",
                    "hook": "Bigger is not always better.",
                    "body": "Adaptive intelligence compounds through feedback.",
                    "cta": "Follow the build.",
                    "expected_response": "Strong operator resonance.",
                    "risks": ["Could be read as anti-model progress"],
                    "reuse_notes": ["Expand into the LinkedIn post"],
                }
            },
            "simulation": {
                "primary_audience": "AI-native operators",
                "expected_response": "Operators will engage with the anti-scaling-law frame.",
                "risks": ["Avoid claiming scaling is dead."],
                "reuse_plan": ["Use the X hook as the newsletter opener."],
            },
            "guardrails": ["Do not fabricate Sara Hooker quotes."],
        },
        topic="Adaptive intelligence",
        platforms=["x"],
        request_metadata={
            "source_title": "On the Slow Death of Scaling",
            "source_url": "https://papers.ssrn.com/sol3/papers.cfm?abstract_id=5877662",
        },
    )

    markdown = render_content_chain_markdown(payload, title="Adaptive Intelligence Content Chain")
    artifact = build_content_chain_markdown_artifact(
        payload,
        title="Adaptive Intelligence Content Chain",
        identifier="growth-content-chain-test",
    )

    assert "# Adaptive Intelligence Content Chain" in markdown
    assert "> Topic: **Adaptive intelligence**" in markdown
    assert "## 1. X — Scale is not enough" in markdown
    assert "Adaptive intelligence compounds through feedback." in markdown
    assert "## Ship Sequence" in markdown
    assert "| 1 | X |" in markdown
    assert "https://papers.ssrn.com/sol3/papers.cfm?abstract_id=5877662" in markdown
    assert "Do not fabricate Sara Hooker quotes." in markdown
    assert artifact["identifier"] == "growth-content-chain-test"
    assert artifact["type"] == CONTENT_CHAIN_MARKDOWN_MIME
    assert artifact["content"] == markdown


def test_render_content_chain_markdown_uses_collision_safe_fences():
    payload = normalize_content_chain_payload(
        {
            "topic": "Adaptive intelligence",
            "platform_outputs": {
                "youtube": {
                    "title": "Adaptive Intelligence Framework",
                    "format": "video outline",
                    "body": "\n".join(
                        [
                            "# VIDEO OUTLINE",
                            "",
                            "**[ON-SCREEN DIAGRAM]**",
                            "```",
                            "input -> context -> adapter -> output",
                            "```",
                            "",
                            "| Metric | Result |",
                            "|---|---|",
                            "| Cost | Lower |",
                        ]
                    ),
                }
            },
        },
        topic="Adaptive intelligence",
        platforms=["youtube"],
        request_metadata={},
    )

    markdown = render_content_chain_markdown(payload, title="Adaptive Intelligence Content Chain")

    assert "````\n# VIDEO OUTLINE" in markdown
    assert "\n```\ninput -> context -> adapter -> output\n```\n" in markdown
    assert "\n````\n\n---\n\n## Response Simulation" in markdown
    assert "## Ship Sequence" in markdown


class _FakeGrowthLLMClient:
    def __init__(self):
        self.calls = []

    async def generate(self, **kwargs):
        self.calls.append(kwargs)
        platform = kwargs["metadata"]["platform"]
        return {
            "success": True,
            "content": {
                "platform": platform,
                "title": f"{platform} title",
                "format": "post",
                "hook": f"{platform} hook",
                "body": f"{platform} body",
                "expected_response": f"{platform} response",
                "risks": [f"{platform} risk"],
                "reuse_notes": [f"{platform} reuse"],
            },
            "provider": "test",
            "model": "test-model",
            "usage": {"total_tokens": 10},
            "latency_ms": 5,
        }


@pytest.mark.asyncio
async def test_generate_content_chain_artifact_generates_platform_outputs_individually():
    client = _FakeGrowthLLMClient()

    payload = await generate_content_chain_artifact(
        topic="Adaptive intelligence",
        platforms=["x", "linkedin", "newsletter"],
        llm_client=client,
    )

    assert [call["metadata"]["platform"] for call in client.calls] == ["x", "linkedin", "newsletter"]
    assert all(call["max_tokens"] < 6000 for call in client.calls)
    assert payload["platforms"] == ["x", "linkedin", "newsletter"]
    assert [item["platform"] for item in payload["platform_outputs"]] == ["x", "linkedin", "newsletter"]
    assert payload["simulation"]["expected_response"]


@pytest.mark.asyncio
async def test_generate_content_chain_artifact_emits_platform_progress():
    client = _FakeGrowthLLMClient()
    events = []

    async def _record_progress(payload):
        events.append(dict(payload))

    await generate_content_chain_artifact(
        topic="Adaptive intelligence",
        platforms=["x", "linkedin", "newsletter"],
        llm_client=client,
        progress_callback=_record_progress,
    )

    assert events
    assert any(event["status_text"] == "Generating x draft" for event in events)
    assert set(events[-1]["completed_platforms"]) == {"x", "linkedin", "newsletter"}
    assert events[-1]["platform_count"] == 3
