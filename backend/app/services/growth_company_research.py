from __future__ import annotations

import html
import logging
import re
import urllib.parse
from datetime import datetime
from typing import Any, Awaitable, Callable

import httpx

from app.core.config import settings
from app.services.growth_grid_artifacts import build_growth_company_research_grid_artifact

logger = logging.getLogger(__name__)

COMPANY_RESEARCH_SKILL_ID = "company_research"
COMPANY_RESEARCH_ARTIFACT_TYPE = "company_research"
HTML_ARTIFACT_TYPE = "text/html"

ProgressCallback = Callable[[dict[str, Any]], Awaitable[None]]
_UNCONFIGURED_SECRET_MARKERS = {"", "changeme", "replace_me", "todo", "placeholder"}
_NON_COMPANY_BROWSER_DOMAINS = {
    "angel.co",
    "crunchbase.com",
    "facebook.com",
    "g2.com",
    "github.com",
    "instagram.com",
    "linkedin.com",
    "medium.com",
    "news.ycombinator.com",
    "producthunt.com",
    "reddit.com",
    "substack.com",
    "techcrunch.com",
    "threads.net",
    "tiktok.com",
    "twitter.com",
    "x.com",
    "youtube.com",
    "youtu.be",
}
_GENERIC_RESULT_TITLE_PATTERNS = (
    "companies adapt",
    "company list",
    "best ",
    "top ",
    "report",
    "market map",
    "saas companies",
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


def _candidate_allows_browser_enrichment(candidate: dict[str, Any]) -> bool:
    website = _text(candidate.get("website"))
    if not website:
        return False
    domain = _domain(website)
    if not domain or _is_non_company_browser_domain(domain):
        return False
    name = _text(candidate.get("company_name")).lower()
    if any(pattern in name for pattern in _GENERIC_RESULT_TITLE_PATTERNS):
        return False
    if _has_deep_non_homepage_path(website):
        return False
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
        "icp_fit_reasoning": _text(candidate.get("icp_fit_reasoning")) or reasoning,
        "research_notes": _text(candidate.get("research_notes")),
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


async def _enrich_candidate_with_browser(
    candidate: dict[str, Any],
    *,
    query: str,
    icp_context: str,
    business_profile_id: Any | None,
    browser_timeout_seconds: float,
) -> dict[str, Any]:
    website = _text(candidate.get("website"))
    if not website:
        return candidate
    try:
        from app.services.growth_worker import execute_growth_browser_task, parse_browser_result

        prompt = f"""
Research this company for Growth ICP qualification.

Company: {_text(candidate.get("company_name"))}
Website: {website}
Research brief: {query}
ICP context: {icp_context or "Not provided"}

Open the website and any public pages needed. Return only JSON with:
company_name, website, product_description, industry, target_audience,
key_features (array), employee_estimate, funding_info, headquarters,
icp_fit_score (0-100), icp_fit_reasoning, research_notes.
Do not invent facts. Use Unknown when public evidence is not available.
""".strip()
        result = await execute_growth_browser_task(
            prompt=prompt,
            task_name=f"growth_research_{_slug(candidate.get('company_name'))}",
            platform="web_search",
            use_auth=False,
            business_profile_id=business_profile_id,
            record_session=False,
            timeout_seconds=browser_timeout_seconds,
        )
        parsed = parse_browser_result(result)
        if isinstance(parsed, dict) and "error" not in parsed:
            merged = {**candidate, **{k: v for k, v in parsed.items() if v not in (None, "", [])}}
            merged["research_notes"] = _text(merged.get("research_notes")) or "Enriched through browser-use."
            return merged
        if isinstance(parsed, dict):
            logger.info("Growth Research browser enrichment skipped: %s", parsed.get("error"))
    except Exception as exc:
        logger.info("Growth Research browser enrichment failed for %s: %s", website, exc)
    return candidate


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
    browser_enrichment_limit: int = 5,
    browser_timeout_seconds: float = 90.0,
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
        discovery_query = safe_query
        if safe_icp:
            discovery_query = f"{safe_query} {safe_icp}"
        results = await _serper_search(discovery_query, max_results=safe_max_results - len(candidates))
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

    rows: list[dict[str, Any]] = []
    enriched_count = 0
    browser_attempts = 0
    for index, candidate in enumerate(deduped, start=1):
        await _emit(
            progress_callback,
            phase="researching",
            status_text=f"Researching {candidate.get('company_name') or 'company'}",
            result_count=len(rows),
            total_count=len(deduped),
            current_company=_text(candidate.get("company_name")),
        )
        enriched = candidate
        if use_browser and browser_attempts < safe_browser_limit and _candidate_allows_browser_enrichment(candidate):
            browser_attempts += 1
            enriched = await _enrich_candidate_with_browser(
                candidate,
                query=safe_query,
                icp_context=safe_icp,
                business_profile_id=business_profile_id,
                browser_timeout_seconds=safe_browser_timeout,
            )
            if enriched is not candidate:
                enriched_count += 1
        rows.append(_row_from_candidate(enriched, icp_context=safe_icp, index=index))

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
