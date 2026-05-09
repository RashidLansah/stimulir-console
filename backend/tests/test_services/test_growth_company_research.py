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
async def test_company_research_drops_aggregator_results_from_pool(monkeypatch):
    """Aggregator / news / social results from Serper must be dropped from the
    candidate pool entirely — not just have browser enrichment skipped.

    Before this contract change, listicles like LinkedIn posts and TechCrunch
    articles ended up in the grid with high heuristic-only scores because
    `_score_company` happily keyword-matched their titles. The fix is the
    `_is_non_company_url` filter inside `_multi_query_serper_search` which
    drops them at discovery time."""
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
            "research_notes": "Enriched via /extract: TITLE='Scaling Through Chaos' BODY_CHARS=512",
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

    # Only scalingthroughchaos.example survives the aggregator filter.
    assert result["row_count"] == 1
    assert result["companies"][0]["website"] == "https://scalingthroughchaos.example"
    # That one candidate should have been browser-enriched.
    assert len(enrich_calls) == 1
    assert enrich_calls[0]["website"] == "https://scalingthroughchaos.example"
    assert result["browser_enriched_count"] == 1
    # Aggregator URLs (linkedin, techcrunch) should NOT be in the result rows.
    assert not any("linkedin" in row["website"] for row in result["companies"])
    assert not any("techcrunch" in row["website"] for row in result["companies"])


@pytest.mark.asyncio
async def test_phase4_llm_marks_non_company_and_drops_from_grid(monkeypatch):
    """Phase 4 — when /extract returns content but the LLM identifies the URL
    as a non-company source (article/listicle/job page) from the actual page
    content, the candidate must be dropped from the final grid rather than
    surfaced with a heuristic score.

    This closes the parity gap with the standalone research-company skill,
    where each per-company subagent reasons about whether the URL even
    represents a company before scoring."""
    async def fake_serper_search(_query, *, max_results):
        # Both URLs pass the discovery URL filter (no blog/post/jobs paths,
        # not on the aggregator domain list, titles don't trip the listicle
        # heuristic). But ONE of them is actually a content site — the LLM
        # will detect this from the rendered page content and drop it.
        return [
            {
                "title": "Acme Corp",
                "link": "https://acme.example/",
                "snippet": "AI-native finance ops platform",
            },
            {
                "title": "Tech Stack Wisdom",
                "link": "https://stackwisdom.example/",
                "snippet": "Reading material on engineering org choices",
            },
        ][:max_results]

    enrich_calls = []

    async def fake_enrich(candidate, **kwargs):
        enrich_calls.append(candidate)
        website = candidate.get("website", "")
        if "stackwisdom" in website:
            # LLM determines this is a non-company source from page content
            return {
                **candidate,
                "_drop_reason": "llm_marked_non_company",
                "icp_fit_score": 0,
                "icp_fit_reasoning": "LLM identified this URL as a non-company source.",
                "research_notes": "LLM marked as non-company; dropping from grid.",
            }
        # Real company → reasoned LLM score
        return {
            **candidate,
            "industry": "B2B SaaS",
            "icp_fit_score": 88,
            "icp_fit_reasoning": "Series A B2B SaaS with finance ops focus matching ICP.",
            "research_notes": "Enriched via /extract + LLM score: TITLE='Acme' BODY_CHARS=512 llm_score=88",
        }

    monkeypatch.setattr(research, "_serper_search", fake_serper_search)
    monkeypatch.setattr(research, "_enrich_candidate_with_browser", fake_enrich)

    result = await research.generate_company_research_artifact(
        query="AI finance operations companies",
        max_results=2,
        use_browser=True,
        browser_enrichment_limit=2,
        browser_timeout_seconds=30,
    )

    # Two candidates went through enrichment; one was dropped, one survived.
    assert len(enrich_calls) == 2
    assert result["browser_enriched_count"] == 2
    # Only the real company is in the grid — content site is dropped by LLM verdict.
    assert result["row_count"] == 1
    assert result["companies"][0]["website"] == "https://acme.example/"
    assert result["companies"][0]["icp_fit_score"] == 88
    # The LLM-reasoned reasoning made it through (not the heuristic suffix).
    assert "Series A B2B SaaS" in result["companies"][0]["icp_fit_reasoning"]
    # The dropped candidate is NOT in the grid.
    assert not any("stackwisdom" in row["website"] for row in result["companies"])


@pytest.mark.asyncio
async def test_phase4_parallel_enrichment_uses_gather(monkeypatch):
    """Phase 4 — per-candidate enrichment must run in parallel (asyncio.gather
    with a Semaphore), not sequentially. The total time for N candidates must
    be much less than N * single-call time."""
    import time as _time

    async def fake_serper_search(_query, *, max_results):
        return [
            {
                "title": f"Real Company {i}",
                "link": f"https://realco-{i}.example",
                "snippet": f"Real B2B SaaS company {i}",
            }
            for i in range(1, 9)
        ][:max_results]

    async def fake_enrich(candidate, **kwargs):
        # Simulate ~200ms per call. Sequential would take >1.6s for 8.
        # Parallel via gather should land near 200-300ms.
        import asyncio as _a
        await _a.sleep(0.2)
        return {
            **candidate,
            "icp_fit_score": 75,
            "icp_fit_reasoning": "Plausible fit.",
            "research_notes": "Enriched via /extract + LLM score: TITLE='X' BODY_CHARS=500 llm_score=75",
        }

    monkeypatch.setattr(research, "_serper_search", fake_serper_search)
    monkeypatch.setattr(research, "_enrich_candidate_with_browser", fake_enrich)

    start = _time.monotonic()
    result = await research.generate_company_research_artifact(
        query="AI workflow automation",
        max_results=8,
        use_browser=True,
        browser_enrichment_limit=8,
        browser_timeout_seconds=30,
    )
    elapsed = _time.monotonic() - start

    assert result["row_count"] == 8
    assert result["browser_enriched_count"] == 8
    # 8 candidates × 0.2s sequential = 1.6s. Parallel (Semaphore=8) should land
    # comfortably under 1.0s — generous slack so the test isn't flaky on slow CI.
    assert elapsed < 1.0, f"Expected parallel execution; took {elapsed:.2f}s"
