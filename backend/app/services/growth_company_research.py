from __future__ import annotations

import asyncio
import html
import json
import logging
import re
import urllib.parse
from datetime import datetime
from typing import Any, Awaitable, Callable

import httpx

from app.core.config import settings
from app.services.growth_grid_artifacts import build_growth_company_research_grid_artifact

logger = logging.getLogger(__name__)

COMPANY_RESEARCH_SKILL_ID = "research_company"
COMPANY_RESEARCH_ARTIFACT_TYPE = "research_company"
HTML_ARTIFACT_TYPE = "text/html"

ProgressCallback = Callable[[dict[str, Any]], Awaitable[None]]
_UNCONFIGURED_SECRET_MARKERS = {"", "changeme", "replace_me", "todo", "placeholder"}
_NON_COMPANY_BROWSER_DOMAINS = {
    # Social / community / personal-content
    "angel.co", "facebook.com", "instagram.com", "linkedin.com", "medium.com",
    "news.ycombinator.com", "producthunt.com", "reddit.com", "substack.com",
    "threads.net", "tiktok.com", "twitter.com", "x.com", "youtube.com",
    "youtu.be", "g2.com", "github.com", "stackoverflow.com",
    # News / press / coverage
    "techcrunch.com", "venturebeat.com", "fortune.com", "forbes.com",
    "businessinsider.com", "bloomberg.com", "wsj.com", "nytimes.com",
    "newsbreak.com", "local.newsbreak.com", "pymnts.com", "fintech.global",
    "thesaasnews.com", "thevccorner.com", "tldl.io", "vestbee.com",
    "m.economictimes.com", "enterpriseai.economictimes.indiatimes.com",
    "techfundingnews.com",
    # Press release wires
    "prnewswire.com", "businesswire.com", "globenewswire.com",
    "newswire.com", "einpresswire.com", "pressrelease.com",
    # Aggregator / directory / "research" listicle factories
    "crunchbase.com", "pitchbook.com", "tracxn.com", "cbinsights.com",
    "topstartups.io", "f6s.com", "growthlist.co", "seedtable.com",
    "startus-insights.com", "ventureradar.com", "peterson.ventureradar.com",
    "wellows.com", "fundraiseinsider.com", "openvc.app", "vcbacked.co",
    "extruct.ai", "projectstartups.com", "softwaresuggest.com",
    "capwave.ai", "betaboom.com", "headline.com", "m12.vc",
    "forumvc.com",
    # Job boards
    "remoteok.com", "remocate.app", "remote.co", "indeed.com", "monster.com",
    "ziprecruiter.com", "glassdoor.com", "weworkremotely.com",
    "jobs.ashbyhq.com", "boards.greenhouse.io", "jobs.lever.co",
    "jobs.workable.com", "wellfound.com", "upwork.com",
    # Podcast hosting / RSS
    "revops.fm", "feeds.megaphone.fm", "megaphone.fm", "buzzsprout.com",
    "transistor.fm", "podtrac.com", "anchor.fm", "spreaker.com",
    "libsyn.com", "soundcloud.com", "podchaser.com",
    # Academic / law-firm research / fileadmin uploads
    "nishithdesai.com", "ssrn.com", "papers.ssrn.com", "arxiv.org",
    # SEO/marketing/agency blogs that game these queries
    "wearepresta.com", "tripledart.com", "outdoo.ai", "forecastio.ai",
    "equanax.com", "miracalize.com", "candyboxcrm.com", "leadlehq.com",
    "qobra.co", "directiveconsulting.com", "younium.com", "truerev.com",
    "bigmoves.marketing", "inventive.ai", "usefini.com", "saastr.com",
    "apollo.io", "pipedrive.com", "kruzeconsulting.com", "subscript.com",
    "aircfo.com", "cfoadvisors.com", "getexact.com", "exzev.com",
    "icebergops.com", "harmonicfinance.com", "nektar.ai", "revops.tools",
    "revopson-demand.com", "getmonetizely.com", "rightleftagency.com",
    "landbase.com", "web-strategist.com", "skyagency-group.com",
    "intelegain.com", "datasciencesociety.net", "vanguard-x.com",
    "courses.cfte.education", "scribd.com", "insights.tryspecter.com",
    "superscout.co", "salestools.io", "startups.gallery", "sanalabs.com",
    "tropicapp.io", "develocity.io", "revli.com",
    # More aggregators / listicle factories surfaced in real runs
    "trackboxx.com", "hnhiring.com", "toppodcast.com", "trueup.io",
    "topai.tools", "futuretools.io", "theresanaiforthat.com",
    "saaslist.io", "saashub.com", "betalist.com",
}

# YC company directory pages (industry/category listings) are NOT companies.
# Individual company pages live under /companies/{slug}/ — which we keep.
# Block /companies/industry/* and similar list paths.
_NON_COMPANY_PATH_PATTERNS = (
    r"^/companies/industry/",   # YC industry listings
    r"^/companies/?$",          # YC root listing
    r"^/blog/",                 # any /blog/...
    r"^/blogs?/",
    r"^/news/",
    r"^/article/",
    r"^/articles?/",
    r"^/articleshow/",          # economictimes
    r"^/posts?/",
    r"^/p/",                    # substack/newsletter posts
    r"^/r/",                    # reddit-style threads
    r"^/dossier/",              # research dossiers
    r"^/profiles?/",            # pitchbook profiles
    r"^/help/",
    r"^/insights/",
    r"^/guides?/",
    r"^/2\d\d\d/",              # /2024/, /2025/, /2026/ — date-prefixed articles
    # Job listings
    r"^/jobs?/",
    r"^/job/",
    r"^/careers/",
    r"^/remote-jobs?/",
    r"^/job-board/",
    r"^/openings?/",
    # Podcast / episode pages
    r"^/podcasts?/",
    r"^/episodes?/",
    r"^/episode/",
    r"^/listen/",
    # Press releases (domain-level filter catches most, this catches press paths)
    r"^/press-release/",
    r"^/press/",
    r"^/news-release/",
    # Academic / research / file uploads
    r"^/fileadmin/",
    r"^/research_papers?/",
    r"^/research-papers?/",
    r"^/whitepapers?/",
    r"^/white-papers?/",
    r"^/thought-pieces/",       # forumvc-style "thought leadership"
    r"^/thought-leadership/",
    r"^/blog-posts?/",          # pulley.com style /blog-posts/
)

# Title heuristics for listicle/article titles posing as company names.
_LISTICLE_TITLE_HEURISTIC_RX = re.compile(
    r"^\s*(?:\d{1,4}[\s,]+(?:top|best|leading|hottest|highest|fastest|"
    r"saas|startups?|companies|ai|b2b|b\d|series\s|funded|growing|emerging)|"
    r"top\s+\d{1,3}|best\s+\d{1,3}|"
    r"list of |directory of |guide to |intro to |"
    r"the \d+\b)",
    re.IGNORECASE,
)
_LISTICLE_TITLE_KEYWORDS = (
    "[2024]", "[2025]", "[2026]", " — recent funding rounds", "raises ",
    " complete list", " complete database", " complete batch",
    " companies & startups", "ranked", " market map",
    "companies adapt", " company list", "report", " saas companies",
    "buyer's guide", "trends ", "earned billions", "interviews with ceos",
    "podcast", "newsletter", "thought leadership",
)


def _text(value: Any) -> str:
    return str(value or "").strip()


def _is_configured_secret_value(value: Any) -> bool:
    normalized = _text(value).lower()
    if normalized in _UNCONFIGURED_SECRET_MARKERS:
        return False
    if normalized.startswith("replace_me_"):
        return False
    return True


def is_serper_api_key_configured() -> bool:
    return _is_configured_secret_value(getattr(settings, "SERPER_API_KEY", ""))


def _list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [_text(item) for item in value if _text(item)]
    if isinstance(value, tuple):
        return [_text(item) for item in value if _text(item)]
    if isinstance(value, str) and value.strip():
        return [item.strip() for item in re.split(r"[,;\n]+", value) if item.strip()]
    return []


def _slug(value: Any, fallback: str = "company-research") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", _text(value).lower()).strip("-")
    return slug or fallback


def _domain(url: str) -> str:
    try:
        parsed = urllib.parse.urlparse(url if "://" in url else f"https://{url}")
    except Exception:
        return ""
    host = parsed.netloc.lower().removeprefix("www.")
    return host


def _is_non_company_browser_domain(domain: str) -> bool:
    host = _text(domain).lower().removeprefix("www.")
    return any(host == blocked or host.endswith(f".{blocked}") for blocked in _NON_COMPANY_BROWSER_DOMAINS)


def _has_deep_non_homepage_path(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(url if "://" in url else f"https://{url}")
    except Exception:
        return False
    path = (parsed.path or "/").strip("/")
    if not path:
        return False
    return len([part for part in path.split("/") if part]) > 1


def _matches_non_company_path(url: str) -> bool:
    """Path-based filter: blog/news/article paths, YC industry listings, etc."""
    try:
        parsed = urllib.parse.urlparse(url if "://" in url else f"https://{url}")
    except Exception:
        return False
    path = parsed.path or "/"
    return any(re.match(pattern, path) for pattern in _NON_COMPANY_PATH_PATTERNS)


def _looks_like_listicle_title(title: str) -> bool:
    """Title heuristic: starts with a number/'top'/'best' or contains [year]."""
    if not title:
        return False
    if _LISTICLE_TITLE_HEURISTIC_RX.search(title):
        return True
    lowered = title.lower()
    return any(keyword in lowered for keyword in _LISTICLE_TITLE_KEYWORDS)


def _is_non_company_url(url: str, title: str = "") -> bool:
    """Unified detector: drop aggregators, listicles, news, blogs.

    Catches the failure mode from the user's UI test where Serper returned
    aggregator pages like `f6s.com/companies/saas-ai/mo`, listicle articles
    like `99 top SaaS AI companies and startups in April 2026`, Reddit posts,
    and VC newsletter posts — which were being scored as "companies" with
    inflated heuristic scores like 95 just because their titles contained
    "investor" or "research"."""
    if not url:
        return True
    domain = _domain(url)
    if not domain:
        return True
    if _is_non_company_browser_domain(domain):
        return True
    if _matches_non_company_path(url):
        return True
    if _looks_like_listicle_title(title):
        return True
    return False


def _candidate_allows_browser_enrichment(candidate: dict[str, Any]) -> bool:
    website = _text(candidate.get("website"))
    if not website:
        return False
    domain = _domain(website)
    if not domain or _is_non_company_browser_domain(domain):
        return False
    name = _text(candidate.get("company_name"))
    if _looks_like_listicle_title(name):
        return False
    if _matches_non_company_path(website):
        return False
    # NOTE: We deliberately do NOT block `_has_deep_non_homepage_path` here.
    # Many real company URLs land on a sub-page (`/about`, `/customers`,
    # `/products/foo`) and `/extract` can render those just fine. The
    # path-pattern + domain checks above are precise enough to exclude
    # listicles/jobs/podcasts; depth alone is not a useful signal.
    return True


def _company_name_from_result(title: str, link: str) -> str:
    title_text = re.sub(r"\s+", " ", _text(title))
    for separator in (" | ", " - ", ":", " -"):
        if separator in title_text:
            title_text = title_text.split(separator, 1)[0].strip()
            break
    if title_text and len(title_text) <= 80:
        return title_text
    host = _domain(link)
    if not host:
        return "Unknown company"
    return host.split(".")[0].replace("-", " ").title()


def _score_company(candidate: dict[str, Any], icp_context: str) -> tuple[int, str]:
    haystack = " ".join(
        _text(candidate.get(key))
        for key in ("company_name", "product_description", "industry", "target_audience", "key_features")
    ).lower()
    terms = [term.lower() for term in re.findall(r"[a-zA-Z][a-zA-Z0-9+\-]{2,}", icp_context or "")][:30]
    matches = [term for term in terms if term in haystack]
    base = 55
    if matches:
        base += min(35, len(set(matches)) * 7)
    if any(term in haystack for term in ("finance", "accounting", "operations", "workflow", "automation", "ai")):
        base += 8
    score = max(10, min(95, base))
    if matches:
        return score, f"Matches ICP terms: {', '.join(sorted(set(matches))[:6])}."
    if icp_context:
        return score, "Partial fit based on discovered product positioning; verify against the ICP brief."
    return score, "Initial fit based on discovered company positioning; add an ICP brief for sharper scoring."


def _row_from_candidate(candidate: dict[str, Any], *, icp_context: str, index: int) -> dict[str, Any]:
    score, reasoning = _score_company(candidate, icp_context)
    raw_score = candidate.get("icp_fit_score")
    try:
        candidate_score = int(float(raw_score))
    except (TypeError, ValueError):
        candidate_score = score
    features = candidate.get("key_features")
    if isinstance(features, str):
        features = [part.strip() for part in re.split(r"[,;\n]+", features) if part.strip()]
    elif not isinstance(features, list):
        features = []

    # Heuristic-only score cap. If the candidate never went through real
    # browser extraction (no /extract enrichment), we don't have evidence
    # beyond the search-result snippet — cap the score at 50 so listicles
    # can't outrank a Series A SaaS that DID get fetched and read.
    research_notes = _text(candidate.get("research_notes"))
    enriched = "Enriched via /extract" in research_notes
    final_reasoning = _text(candidate.get("icp_fit_reasoning")) or reasoning
    if not enriched:
        candidate_score = min(candidate_score, 50)
        if final_reasoning and not final_reasoning.lower().startswith("insufficient"):
            final_reasoning = f"{final_reasoning} (heuristic-only — no homepage extract)"

    return {
        "row_id": _text(candidate.get("row_id")) or f"company-{index}",
        "company_name": _text(candidate.get("company_name")) or "Unknown company",
        "website": _text(candidate.get("website")),
        "product_description": _text(candidate.get("product_description")),
        "industry": _text(candidate.get("industry")) or "Unknown",
        "target_audience": _text(candidate.get("target_audience")) or "Unknown",
        "key_features": [_text(item) for item in features if _text(item)][:8],
        "employee_estimate": _text(candidate.get("employee_estimate")) or "Unknown",
        "funding_info": _text(candidate.get("funding_info")) or "Unknown",
        "headquarters": _text(candidate.get("headquarters")) or "Unknown",
        "icp_fit_score": max(0, min(100, candidate_score)),
        "icp_fit_reasoning": final_reasoning,
        "research_notes": research_notes,
    }


async def _emit(progress_callback: ProgressCallback | None, **payload: Any) -> None:
    if progress_callback is None:
        return
    await progress_callback(payload)


async def _serper_search(query: str, *, max_results: int) -> list[dict[str, Any]]:
    api_key = _text(getattr(settings, "SERPER_API_KEY", ""))
    if not _is_configured_secret_value(api_key):
        raise ValueError("SERPER_API_KEY is not configured for Growth Research discovery")
    async with httpx.AsyncClient(timeout=45.0) as client:
        response = await client.post(
            "https://google.serper.dev/search",
            headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
            json={"q": query, "num": max(1, min(max_results, 20))},
        )
        response.raise_for_status()
        payload = response.json()
    organic = payload.get("organic") if isinstance(payload, dict) else []
    if not isinstance(organic, list):
        return []
    return [item for item in organic if isinstance(item, dict)]


def _generate_discovery_queries(brief: str, icp_context: str) -> list[str]:
    """Generate 4-6 diverse Serper query variations from a brief + ICP context.

    Mirrors the discovery wave pattern from the `research-company` skill:
    rather than a single concatenated query (which surfaces aggregator pages
    and listicles), fan out across funding-news, hiring-signal, vertical, and
    pain-point angles. Each query returns ~10 results from Serper; the parallel
    fan-out hits ~50-60 unique candidates after dedup.
    """
    safe_brief = _text(brief)
    safe_icp = _text(icp_context)

    if not safe_brief and not safe_icp:
        return []

    seed = (safe_brief or safe_icp).strip()
    icp_hint = safe_icp.strip()

    queries: list[str] = []

    # Always include the raw brief — it's the user's literal intent.
    if safe_brief:
        queries.append(safe_brief)

    # Funding/stage angle — over-discovers Series A/B + lean teams.
    if safe_brief:
        queries.append(f"{seed} Series A Series B startup funded 2024 2025")

    # Hiring/operations signal angle.
    if icp_hint:
        queries.append(f"{seed} {icp_hint}")
    else:
        queries.append(f"{seed} hiring CFO finance lead operations")

    # Pain-point angle (Stimulir-flavored but generic enough to retarget).
    queries.append(f"{seed} workflow automation finance operations B2B SaaS")

    # Vertical / specific stack angle.
    queries.append(f"{seed} startup uses Stripe Notion Slack QuickBooks")

    # Y Combinator angle — high-quality lean-team source.
    queries.append(f"{seed} Y Combinator W2025 S2025 W2026 batch")

    # Dedupe while preserving order.
    seen: set[str] = set()
    unique: list[str] = []
    for q in queries:
        normalised = " ".join(q.split()).lower()
        if normalised and normalised not in seen:
            seen.add(normalised)
            unique.append(q)
    return unique[:6]


async def _multi_query_serper_search(
    brief: str,
    *,
    icp_context: str,
    max_results_total: int,
    per_query_results: int = 10,
) -> list[dict[str, Any]]:
    """Run multiple diverse Serper queries in parallel and dedupe by domain.

    Replaces the old single-query approach. Mirrors the discovery wave from the
    upstream research-company skill (Step 3) which over-discovers ~2-3x to
    survive aggregator/blog filtering downstream.

    Returns the deduplicated `organic` results (already shaped like Serper's
    response), capped at `max_results_total` rows.
    """
    queries = _generate_discovery_queries(brief, icp_context)
    if not queries:
        return []

    # Run all queries in parallel; tolerate per-query failures.
    results_per_query = await asyncio.gather(
        *[_serper_search(q, max_results=per_query_results) for q in queries],
        return_exceptions=True,
    )

    seen_domains: set[str] = set()
    consolidated: list[dict[str, Any]] = []
    aggregator_skip_count = 0
    for query_index, batch in enumerate(results_per_query):
        if isinstance(batch, Exception):
            logger.info("Growth Research Serper query %s failed: %s", query_index, batch)
            continue
        for result in batch:
            link = _text(result.get("link"))
            if not link:
                continue
            domain = _domain(link)
            if not domain or domain in seen_domains:
                continue
            # Drop aggregator/listicle/news/blog pages BEFORE they enter the
            # candidate pool. Without this, listicles like
            # "99 top SaaS AI companies and startups in April 2026" scored 95
            # via the heuristic just because their titles match "saas",
            # "companies", "ai" etc.
            title = _text(result.get("title"))
            if _is_non_company_url(link, title):
                aggregator_skip_count += 1
                continue
            seen_domains.add(domain)
            consolidated.append(result)
            if len(consolidated) >= max_results_total:
                logger.info(
                    "Growth Research discovery: %d candidates after filter (skipped %d aggregator/listicle results)",
                    len(consolidated), aggregator_skip_count,
                )
                return consolidated
    logger.info(
        "Growth Research discovery: %d candidates after filter (skipped %d aggregator/listicle results)",
        len(consolidated), aggregator_skip_count,
    )
    return consolidated


def _candidate_from_search_result(result: dict[str, Any], index: int) -> dict[str, Any]:
    link = _text(result.get("link"))
    domain = _domain(link)
    return {
        "row_id": f"serper-{index}",
        "company_name": _company_name_from_result(_text(result.get("title")), link),
        "website": link,
        "product_description": _text(result.get("snippet")),
        "industry": "",
        "target_audience": "",
        "key_features": [],
        "employee_estimate": "",
        "funding_info": "",
        "headquarters": "",
        "research_notes": (
            "Seeded from Serper search result; browser enrichment skipped for non-company source."
            if _is_non_company_browser_domain(domain)
            else "Seeded from Serper search result."
        ),
    }


async def _score_candidate_with_llm(
    *,
    extracted: dict[str, Any],
    icp_context: str,
    brief: str,
    website: str,
    timeout_seconds: float = 25.0,
) -> dict[str, Any] | None:
    """Phase 4 — LLM-per-candidate scoring.

    Sends the deterministic /extract output (TITLE/META/OG/HEADINGS/BODY) to
    the growth LLM along with the ICP context. The LLM returns a structured
    JSON with `is_company`, `icp_fit_score` (reasoned), and inferred
    industry/audience/funding/etc. — all grounded in the extracted text.

    This closes the parity gap with the standalone `research-company` Claude
    Code skill, where the per-company subagent reasons about whether a URL
    represents a real company and scores it with cited evidence.

    Returns None on any failure so callers can fall back to heuristic scoring.
    """
    try:
        from app.services.growth_llm import get_growth_llm
    except Exception as exc:
        logger.info("Growth Research LLM scoring unavailable (import): %s", exc)
        return None

    client = get_growth_llm()
    if not client.is_configured():
        # No HybrIE creds → fall back to heuristic.
        return None

    headings = extracted.get("headings") or []
    headings_text = " | ".join(str(h).strip() for h in headings if str(h).strip())[:600]

    system_prompt = (
        "You are a senior B2B sales analyst grading a prospect URL against an "
        "Ideal Customer Profile. Use ONLY the extracted page content provided. "
        "Do NOT invent facts. If the page is a blog post, listicle, news "
        "article, job listing, podcast page, press release, or directory page "
        "rather than a real company homepage, set is_company to false."
    )

    user_prompt = f"""ICP CONTEXT (verbatim from the user):
{icp_context.strip() or 'Not provided.'}

DISCOVERY BRIEF:
{brief.strip() or 'Not provided.'}

CANDIDATE PAGE — extracted from {website}:
TITLE: {_text(extracted.get('title'))[:200]}
META: {_text(extracted.get('meta_description'))[:300]}
OG_TITLE: {_text(extracted.get('og_title'))[:200]}
OG_DESC: {_text(extracted.get('og_description'))[:300]}
HEADINGS: {headings_text}
BODY (truncated):
{_text(extracted.get('body'))[:2000]}

Return ONLY a JSON object with these keys (no prose, no markdown):
- is_company: boolean — true if this page represents a real company; false for
  articles, listicles, jobs, podcasts, press releases, directories.
- company_name: string — actual company name (NOT the article title). Empty if is_company false.
- product_description: string — ONE sentence quoting or paraphrasing real text from the page. "Unknown" if unclear.
- industry: string — short label, or "Unknown".
- target_audience: string — who the product is for, or "Unknown".
- key_features: array of up to 5 short strings drawn from the page.
- employee_estimate: string like "10-50" only if the page mentions team size; otherwise "Unknown".
- funding_info: string like "Series A, $X (year)" only if mentioned; otherwise "Unknown".
- headquarters: string "City, Country" only if explicit; otherwise "Unknown".
- icp_fit_score: integer 1-100 grounded in ICP signals.
  - 80-100: clear multi-signal fit
  - 50-79: partial fit
  - 20-49: weak fit
  - 1-19: clear non-match
  If is_company is false, set icp_fit_score to 0.
- icp_fit_reasoning: 1-2 sentences citing SPECIFIC phrases from the extracted content."""

    try:
        result = await asyncio.wait_for(
            client.generate(
                prompt=user_prompt,
                system_prompt=system_prompt,
                temperature=0.2,
                response_format="json",
                max_tokens=800,
            ),
            timeout=timeout_seconds,
        )
    except asyncio.TimeoutError:
        logger.info("Growth Research LLM scoring timed out for %s", website)
        return None
    except Exception as exc:
        logger.info("Growth Research LLM scoring failed for %s: %s", website, exc)
        return None

    if not isinstance(result, dict) or not result.get("success"):
        logger.info(
            "Growth Research LLM scoring returned unsuccessful result for %s: %s",
            website,
            (result or {}).get("error") if isinstance(result, dict) else "non-dict",
        )
        return None

    parsed = result.get("content")
    # `generate()` may already have parsed JSON via _try_parse_json
    if isinstance(parsed, str):
        try:
            parsed = json.loads(parsed)
        except json.JSONDecodeError:
            return None
    if not isinstance(parsed, dict):
        return None

    return parsed


async def _enrich_candidate_with_browser(
    candidate: dict[str, Any],
    *,
    query: str,
    icp_context: str,
    business_profile_id: Any | None,
    browser_timeout_seconds: float,
) -> dict[str, Any]:
    """Enrich a candidate via the deterministic /extract endpoint, then score
    via LLM (Phase 4) for reasoned ICP fit.

    Pipeline:
      1. /extract — deterministic DOM extraction (browser-service Chromium).
      2. LLM score — `_score_candidate_with_llm` reasons about the extracted
         content vs the ICP and returns structured fields with citations.
      3. Fallback: if LLM is unavailable / fails, use the extract output as
         heuristic-only enrichment (current Phase 2 behavior).

    Anti-hallucination:
      - FETCH_OK false / thin BODY → Unknown + score capped (no LLM call).
      - LLM marks `is_company: false` → candidate flagged for drop in caller.
    """
    website = _text(candidate.get("website"))
    if not website:
        return candidate

    try:
        from app.services.growth_worker import growth_browser_extract

        extracted = await growth_browser_extract(
            website,
            max_chars=3000,
            timeout_seconds=min(browser_timeout_seconds, 60.0),
        )
    except Exception as exc:
        logger.info("Growth Research /extract call failed for %s: %s", website, exc)
        return candidate

    fetch_ok = bool(extracted.get("fetch_ok"))
    body = _text(extracted.get("body"))
    title = _text(extracted.get("title"))
    meta_desc = _text(extracted.get("meta_description"))
    og_desc = _text(extracted.get("og_description"))
    headings = extracted.get("headings") or []

    # Anti-hallucination: thin or missing content → cap score, mark Unknown.
    if not fetch_ok or len(body) < 50:
        merged = dict(candidate)
        if not _text(merged.get("product_description")):
            merged["product_description"] = "Unknown — homepage content not accessible"
        merged.setdefault("icp_fit_score", 25)
        merged.setdefault(
            "icp_fit_reasoning",
            "Insufficient evidence — homepage returned no readable content.",
        )
        merged["research_notes"] = (
            _text(merged.get("research_notes"))
            or "Browser /extract returned no readable content; downstream score capped."
        )
        return merged

    # Phase 4 — LLM-per-candidate scoring with the extracted content.
    llm_result = await _score_candidate_with_llm(
        extracted=extracted,
        icp_context=icp_context,
        brief=query,
        website=website,
    )

    merged = dict(candidate)

    if llm_result is not None:
        # LLM-reasoned scoring path (closes parity with research-company subagent).
        is_company = bool(llm_result.get("is_company"))
        if not is_company:
            # Caller will drop these; mark explicitly so the row builder does
            # not silently keep them with a heuristic score.
            merged["_drop_reason"] = "llm_marked_non_company"
            merged["icp_fit_score"] = 0
            merged["icp_fit_reasoning"] = (
                _text(llm_result.get("icp_fit_reasoning"))
                or "LLM identified this URL as a non-company source (article/listicle/job/podcast/etc.)."
            )
            merged["research_notes"] = "LLM marked as non-company; dropping from grid."
            return merged

        # Real company → merge LLM-reasoned fields.
        for field in (
            "company_name", "product_description", "industry",
            "target_audience", "employee_estimate", "funding_info",
            "headquarters", "icp_fit_reasoning",
        ):
            value = _text(llm_result.get(field))
            if value:
                merged[field] = value

        features = llm_result.get("key_features")
        if isinstance(features, list) and features:
            merged["key_features"] = [str(f).strip() for f in features if str(f).strip()][:5]

        try:
            score = int(float(llm_result.get("icp_fit_score") or 0))
            merged["icp_fit_score"] = max(1, min(100, score))
        except (TypeError, ValueError):
            pass  # leave heuristic scoring to take over downstream

        merged["research_notes"] = (
            f"Enriched via /extract + LLM score: TITLE='{title[:60]}' "
            f"BODY_CHARS={len(body)} llm_score={merged.get('icp_fit_score', '?')}"
        )
        return merged

    # Fallback path — LLM unavailable. Use the deterministic extract output
    # as best-effort enrichment (Phase 2 behavior).
    extracted_description = meta_desc or og_desc or _first_sentence(body) or _text(candidate.get("product_description"))
    if extracted_description:
        merged["product_description"] = extracted_description
    if title and not _text(merged.get("company_name")):
        merged["company_name"] = title
    if headings:
        feature_pool = [str(h).strip() for h in headings if str(h).strip()]
        merged.setdefault("key_features", feature_pool[:6])
    merged["research_notes"] = (
        _text(merged.get("research_notes"))
        or f"Enriched via /extract (LLM unavailable): TITLE='{title[:60]}' BODY_CHARS={len(body)}"
    )
    return merged


def _first_sentence(text: str, max_chars: int = 240) -> str:
    """Return the first sentence-ish chunk from a body of text. Used as a
    fallback product description when META/OG are missing but BODY is real."""
    if not text:
        return ""
    snippet = text.strip()[:max_chars]
    for sep in (". ", "! ", "? "):
        if sep in snippet:
            return snippet.split(sep, 1)[0].strip() + sep.strip()
    return snippet


def _html_report(*, title: str, query: str, icp_context: str, rows: list[dict[str, Any]]) -> str:
    generated_at = datetime.utcnow().isoformat()
    strong = sum(1 for row in rows if int(row.get("icp_fit_score") or 0) >= 75)
    partial = sum(1 for row in rows if 50 <= int(row.get("icp_fit_score") or 0) < 75)
    weak = max(0, len(rows) - strong - partial)
    cards = []
    for row in rows:
        features = row.get("key_features") if isinstance(row.get("key_features"), list) else []
        feature_html = "".join(f"<li>{html.escape(_text(item))}</li>" for item in features[:5])
        website = html.escape(_text(row.get("website")))
        cards.append(
            f"""
<article class="company-card">
  <div class="card-topline">
    <h2>{html.escape(_text(row.get("company_name")))}</h2>
    <span class="score">{int(row.get("icp_fit_score") or 0)}</span>
  </div>
  <a href="{website}" target="_blank" rel="noreferrer">{website}</a>
  <p>{html.escape(_text(row.get("product_description")))}</p>
  <dl>
    <div><dt>Industry</dt><dd>{html.escape(_text(row.get("industry")))}</dd></div>
    <div><dt>Audience</dt><dd>{html.escape(_text(row.get("target_audience")))}</dd></div>
    <div><dt>HQ</dt><dd>{html.escape(_text(row.get("headquarters")))}</dd></div>
    <div><dt>Funding</dt><dd>{html.escape(_text(row.get("funding_info")))}</dd></div>
  </dl>
  <ul>{feature_html or "<li>Unknown</li>"}</ul>
  <strong>Fit reasoning</strong>
  <p>{html.escape(_text(row.get("icp_fit_reasoning")))}</p>
</article>
""".strip()
        )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{html.escape(title)}</title>
  <style>
    :root {{ color-scheme: light; font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }}
    body {{ margin: 0; background: #f8f5f1; color: #1f1b18; }}
    main {{ max-width: 1120px; margin: 0 auto; padding: 40px 24px 56px; }}
    header {{ border-bottom: 1px solid #dfd7cf; padding-bottom: 24px; }}
    h1 {{ margin: 0 0 12px; font-size: 34px; letter-spacing: 0; }}
    .meta, .summary {{ color: #655d56; line-height: 1.5; }}
    .stats {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin: 24px 0; }}
    .stat {{ background: #fff; border: 1px solid #e3dbd3; border-radius: 8px; padding: 14px; }}
    .stat b {{ display: block; font-size: 24px; color: #1f1b18; }}
    .grid {{ display: grid; gap: 16px; }}
    .company-card {{ background: #fff; border: 1px solid #e3dbd3; border-radius: 8px; padding: 18px; box-shadow: 0 1px 2px rgba(31,27,24,0.04); }}
    .card-topline {{ display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }}
    h2 {{ margin: 0 0 8px; font-size: 20px; }}
    a {{ color: #7a4e2f; overflow-wrap: anywhere; }}
    p {{ line-height: 1.55; }}
    dl {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin: 16px 0; }}
    dt {{ color: #81786f; font-size: 11px; text-transform: uppercase; }}
    dd {{ margin: 2px 0 0; }}
    .score {{ min-width: 44px; height: 32px; border-radius: 999px; background: #f2dfca; color: #3f2a1b; display: inline-flex; align-items: center; justify-content: center; font-weight: 700; }}
    @media (max-width: 760px) {{ .stats, dl {{ grid-template-columns: 1fr; }} main {{ padding: 24px 16px 40px; }} }}
  </style>
</head>
<body>
  <main>
    <header>
      <h1>{html.escape(title)}</h1>
      <p class="summary">{html.escape(query)}</p>
      <p class="meta">Generated {html.escape(generated_at)} by Growth Research. ICP context: {html.escape(icp_context or "Not provided")}.</p>
    </header>
    <section class="stats">
      <div class="stat"><b>{len(rows)}</b>Total companies</div>
      <div class="stat"><b>{strong}</b>Strong fit</div>
      <div class="stat"><b>{partial}</b>Partial fit</div>
      <div class="stat"><b>{weak}</b>Weak fit</div>
    </section>
    <section class="grid">
      {''.join(cards)}
    </section>
  </main>
</body>
</html>"""


def build_company_research_html_artifact(
    content: dict[str, Any],
    *,
    title: str,
    identifier: str | None = None,
) -> dict[str, str]:
    artifact_title = _text(title) or "Company Research"
    artifact_id = _text(identifier) or f"growth-company-research-{_slug(artifact_title)}"
    html_content = _html_report(
        title=artifact_title,
        query=_text(content.get("query")),
        icp_context=_text(content.get("icp_context")),
        rows=[row for row in (content.get("companies") or []) if isinstance(row, dict)],
    )
    return {
        "id": artifact_id,
        "identifier": artifact_id,
        "title": artifact_title,
        "type": HTML_ARTIFACT_TYPE,
        "content": html_content,
    }


async def generate_company_research_artifact(
    *,
    query: str,
    companies: Any = None,
    target_urls: Any = None,
    icp_context: str | None = None,
    max_results: int = 50,
    artifact_name: str | None = None,
    business_profile_id: Any | None = None,
    use_browser: bool = True,
    browser_enrichment_limit: int = 25,
    browser_timeout_seconds: float = 60.0,
    progress_callback: ProgressCallback | None = None,
) -> dict[str, Any]:
    safe_query = _text(query)
    company_names = _list(companies)
    urls = _list(target_urls)
    safe_icp = _text(icp_context)
    safe_max_results = max(1, min(int(max_results or 50), 50))
    safe_browser_limit = max(0, min(int(browser_enrichment_limit or 0), safe_max_results))
    safe_browser_timeout = max(15.0, min(float(browser_timeout_seconds or 90.0), 300.0))
    if not safe_query and not company_names and not urls:
        raise ValueError("Research query, companies, or target URLs are required")

    await _emit(progress_callback, phase="discovering", status_text="Discovering target companies")

    candidates: list[dict[str, Any]] = []
    if urls:
        for index, url in enumerate(urls[:safe_max_results], start=1):
            candidates.append(
                {
                    "row_id": f"url-{index}",
                    "company_name": _company_name_from_result("", url),
                    "website": url,
                    "product_description": "",
                    "research_notes": "Provided by user.",
                }
            )
    if company_names and len(candidates) < safe_max_results:
        for name in company_names[: safe_max_results - len(candidates)]:
            search_query = f"{name} company product website"
            try:
                results = await _serper_search(search_query, max_results=1)
            except Exception:
                results = []
            if results:
                candidates.append(_candidate_from_search_result(results[0], len(candidates) + 1))
            else:
                candidates.append(
                    {
                        "row_id": f"company-{len(candidates) + 1}",
                        "company_name": name,
                        "website": "",
                        "product_description": "",
                        "research_notes": "Provided by user; Serper result unavailable.",
                    }
                )
    if safe_query and len(candidates) < safe_max_results:
        # Multi-query Serper fan-out (parallel via asyncio.gather) — diverse
        # angles surface real company homepages instead of aggregator listicles.
        # Mirrors the Step 3 discovery pattern from research-company.
        results = await _multi_query_serper_search(
            safe_query,
            icp_context=safe_icp,
            max_results_total=safe_max_results - len(candidates),
            per_query_results=10,
        )
        for result in results:
            candidates.append(_candidate_from_search_result(result, len(candidates) + 1))

    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for candidate in candidates:
        key = _domain(_text(candidate.get("website"))) or _text(candidate.get("company_name")).lower()
        if not key or key in seen:
            continue
        seen.add(key)
        deduped.append(candidate)
        if len(deduped) >= safe_max_results:
            break

    # Phase 4 — parallel per-candidate enrichment with bounded concurrency.
    # Up to `safe_browser_limit` candidates fan out via asyncio.gather; each
    # one calls /extract → growth_llm.score → merged dict. The semaphore caps
    # in-flight LLM/browser calls so we don't overwhelm HybrIE or Chromium.
    to_enrich: list[tuple[int, dict[str, Any]]] = []
    skip_enrichment: list[tuple[int, dict[str, Any]]] = []
    for index, candidate in enumerate(deduped, start=1):
        if (
            use_browser
            and len(to_enrich) < safe_browser_limit
            and _candidate_allows_browser_enrichment(candidate)
        ):
            to_enrich.append((index, candidate))
        else:
            skip_enrichment.append((index, candidate))

    await _emit(
        progress_callback,
        phase="researching",
        status_text=(
            f"Researching {len(to_enrich)} candidates in parallel"
            if to_enrich else f"Scoring {len(skip_enrichment)} candidates"
        ),
        result_count=0,
        total_count=len(deduped),
    )

    sema = asyncio.Semaphore(8)
    completed_counter = {"n": 0}

    async def _process(idx: int, candidate: dict[str, Any]) -> dict[str, Any]:
        async with sema:
            try:
                result = await _enrich_candidate_with_browser(
                    candidate,
                    query=safe_query,
                    icp_context=safe_icp,
                    business_profile_id=business_profile_id,
                    browser_timeout_seconds=safe_browser_timeout,
                )
            except Exception as exc:
                logger.info(
                    "Growth Research enrichment task %s failed: %s", idx, exc
                )
                return candidate
            completed_counter["n"] += 1
            await _emit(
                progress_callback,
                phase="researching",
                status_text=f"Researched {result.get('company_name') or 'company'}",
                result_count=completed_counter["n"],
                total_count=len(to_enrich),
                current_company=_text(result.get("company_name")),
            )
            return result

    enriched_results: list[dict[str, Any]] = []
    if to_enrich:
        gathered = await asyncio.gather(
            *(_process(idx, c) for idx, c in to_enrich),
            return_exceptions=True,
        )
        for original, result in zip(to_enrich, gathered):
            if isinstance(result, Exception):
                enriched_results.append(original[1])
            else:
                enriched_results.append(result)

    # Recombine in original order: enriched results substitute for their slots,
    # skip_enrichment candidates stay in their slots.
    by_index: dict[int, dict[str, Any]] = {}
    for (idx, _orig), result in zip(to_enrich, enriched_results):
        by_index[idx] = result
    for idx, candidate in skip_enrichment:
        by_index[idx] = candidate

    # Phase 4 — drop LLM-flagged non-companies (blog posts / listicles / jobs
    # that the URL filter let through but the LLM identified from page content).
    # `enriched_count` reflects how many enrichment tasks ran (includes drops),
    # so observability of LLM-driven filtering is preserved.
    rows: list[dict[str, Any]] = []
    enriched_count = len(to_enrich)
    dropped_non_company = 0
    for idx in sorted(by_index.keys()):
        candidate = by_index[idx]
        if candidate.get("_drop_reason") == "llm_marked_non_company":
            dropped_non_company += 1
            continue
        rows.append(_row_from_candidate(candidate, icp_context=safe_icp, index=idx))

    if dropped_non_company:
        logger.info(
            "Growth Research dropped %d candidates flagged by LLM as non-companies",
            dropped_non_company,
        )

    rows.sort(key=lambda row: int(row.get("icp_fit_score") or 0), reverse=True)
    title = _text(artifact_name) or f"{safe_query or 'Company Research'} - Research"
    grid_artifact = build_growth_company_research_grid_artifact(
        rows,
        title=f"{title} - Grid",
        identifier=f"growth-company-research-grid-{_slug(title)}",
    )
    payload = {
        "skill_id": COMPANY_RESEARCH_SKILL_ID,
        "artifact_type": COMPANY_RESEARCH_ARTIFACT_TYPE,
        "query": safe_query,
        "icp_context": safe_icp,
        "companies": rows,
        "row_count": len(rows),
        "summary": f"Researched {len(rows)} companies with {enriched_count} browser-enriched profile(s).",
        "generated_at": datetime.utcnow().isoformat(),
        "browser_enriched_count": enriched_count,
        "source": {
            "search_provider": "serper",
            "browser_provider": "browser-use" if use_browser else "disabled",
            "browser_enrichment_limit": safe_browser_limit if use_browser else 0,
        },
    }
    html_artifact = build_company_research_html_artifact(
        payload,
        title=title,
        identifier=f"growth-company-research-html-{_slug(title)}",
    )
    return {
        **payload,
        "grid_artifact": grid_artifact,
        "artifact_payload": html_artifact,
        "html": html_artifact["content"],
    }
