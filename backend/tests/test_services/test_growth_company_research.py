import pytest

from app.services import growth_company_research as research


@pytest.mark.asyncio
async def test_company_research_caps_browser_enrichment(monkeypatch):
    async def fake_serper_search(_query, *, max_results):
        return [
            {
                "title": f"Company {index}",
                "link": f"https://company-{index}.example",
                "snippet": "AI finance workflow software",
            }
            for index in range(1, max_results + 1)
        ]

    enrich_calls = []

    async def fake_enrich(candidate, **kwargs):
        enrich_calls.append((candidate, kwargs))
        return {
            **candidate,
            "industry": "B2B SaaS",
            "icp_fit_score": 90,
            "icp_fit_reasoning": "Strong finance workflow fit.",
        }

    monkeypatch.setattr(research, "_serper_search", fake_serper_search)
    monkeypatch.setattr(research, "_enrich_candidate_with_browser", fake_enrich)

    result = await research.generate_company_research_artifact(
        query="AI finance operations companies",
        max_results=3,
        use_browser=True,
        browser_enrichment_limit=1,
        browser_timeout_seconds=30,
    )

    assert result["row_count"] == 3
    assert len(enrich_calls) == 1
    assert enrich_calls[0][1]["browser_timeout_seconds"] == 30
    assert result["browser_enriched_count"] == 1
    assert result["source"]["browser_enrichment_limit"] == 1
    assert result["grid_artifact"]["type"] == "application/vnd.stimulir.grid+json"
    assert result["artifact_payload"]["type"] == "text/html"


@pytest.mark.asyncio
async def test_company_research_skips_browser_for_non_company_sources(monkeypatch):
    async def fake_serper_search(_query, *, max_results):
        return [
            {
                "title": "SaaS companies adapt to AI-driven value shift",
                "link": "https://www.linkedin.com/posts/example",
                "snippet": "A social post about SaaS companies.",
            },
            {
                "title": "Scaling Through Chaos",
                "link": "https://scalingthroughchaos.example",
                "snippet": "AI finance workflow software for operators.",
            },
            {
                "title": "Top B2B SaaS companies report",
                "link": "https://techcrunch.com/2026/04/ai-saas-report",
                "snippet": "News article.",
            },
        ][:max_results]

    enrich_calls = []

    async def fake_enrich(candidate, **kwargs):
        enrich_calls.append(candidate)
        return {
            **candidate,
            "industry": "B2B SaaS",
            "icp_fit_score": 88,
            "icp_fit_reasoning": "Plausible company homepage fit.",
        }

    monkeypatch.setattr(research, "_serper_search", fake_serper_search)
    monkeypatch.setattr(research, "_enrich_candidate_with_browser", fake_enrich)

    result = await research.generate_company_research_artifact(
        query="AI finance operations companies",
        max_results=3,
        use_browser=True,
        browser_enrichment_limit=2,
        browser_timeout_seconds=30,
    )

    assert result["row_count"] == 3
    assert len(enrich_calls) == 1
    assert enrich_calls[0]["website"] == "https://scalingthroughchaos.example"
    assert result["browser_enriched_count"] == 1
    assert any("browser enrichment skipped" in row["research_notes"] for row in result["companies"])
