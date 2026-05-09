"""
Growth Engine Worker Service

Handles background tasks for the Growth Engine:
- Demand radar batch processing (daily)
- Lead enrichment via browser agent
- Artifact generation via LLM (HybrIE AI Studio)

All operations are traced via context types:
- growth_radar: Demand radar signal capture
- growth_lead: Lead enrichment operations
- growth_llm: LLM artifact generation
"""
import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Any, Optional
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.config import settings
from app.core.database import get_async_session
from app.models.growth import (
    GrowthTopic,
    DemandSignal,
    GrowthLead,
    GrowthPlaybook,
    ArtifactType,
)
from app.services.growth_prompt_loader import generate_research_prompts_for_topic
from app.services.growth_enrichment_prompts import generate_enrichment_prompts_for_lead
from app.services.growth_llm import generate_artifact_with_llm, get_growth_llm
from app.services.trace_logger import ChatTraceLogger

logger = logging.getLogger(__name__)

# Trace context types
GROWTH_RADAR_CONTEXT = "growth_radar"
GROWTH_LEAD_CONTEXT = "growth_lead"
GROWTH_LLM_CONTEXT = "growth_llm"


# =============================================================================
# BROWSER SERVICE INTEGRATION
# =============================================================================

async def get_stored_browser_context(
    platform: str,
    business_profile_id: Optional[UUID] = None,
) -> Dict[str, Any]:
    """
    Retrieve stored browser context (cookies) for a platform.

    Uses cookies pushed by the stimulir-browser extension to enable
    authenticated browsing on LinkedIn, Twitter, etc.

    Args:
        platform: Target platform ('linkedin', 'twitter', 'reddit')
        business_profile_id: Optional business profile to get context for

    Returns:
        Playwright-compatible storage_state dict, or empty dict if not available
    """
    from app.services.storage_state import convert_to_storage_state, filter_cookies_for_domains

    # Map platforms to domains
    PLATFORM_DOMAINS = {
        'linkedin': ['.linkedin.com'],
        'twitter': ['.twitter.com', '.x.com'],
        'reddit': ['.reddit.com'],
        'hackernews': ['.ycombinator.com', '.news.ycombinator.com'],
        'instagram': ['.instagram.com'],
        'producthunt': ['.producthunt.com'],
        'gmail': ['.google.com', '.gmail.com', 'mail.google.com', 'accounts.google.com'],
        'google': ['.google.com', 'accounts.google.com'],
        'calendar': ['.google.com', 'calendar.google.com', 'accounts.google.com'],
    }

    domains = PLATFORM_DOMAINS.get(platform, [])
    if not domains:
        logger.warning(f"No domain mapping for platform: {platform}")
        return {}

    try:
        async with get_async_session() as session:
            from app.models.browser_context import StoredBrowserContext

            # Get stored context - for now use any available context
            # In production, filter by business_profile_id
            query = select(StoredBrowserContext)
            if business_profile_id:
                query = query.where(StoredBrowserContext.business_profile_id == business_profile_id)
            query = query.order_by(StoredBrowserContext.updated_at.desc()).limit(1)

            result = await session.execute(query)
            stored_ctx = result.scalar_one_or_none()

            if not stored_ctx or not stored_ctx.cookies:
                logger.info(f"No stored browser context found for {platform}")
                return {}

            # Filter cookies for the target platform domains
            filtered_cookies = filter_cookies_for_domains(stored_ctx.cookies, domains)

            if not filtered_cookies:
                logger.info(f"No cookies found for {platform} domains: {domains}")
                return {}

            # For LinkedIn, only keep essential auth cookies to avoid redirect loops
            # Many tracking/analytics cookies can cause ERR_TOO_MANY_REDIRECTS
            if platform == 'linkedin':
                ESSENTIAL_COOKIES = {'li_at', 'JSESSIONID', 'liap', 'li_mc', 'li_rm', 'li_gc'}
                original_count = len(filtered_cookies)
                filtered_cookies = [c for c in filtered_cookies if c.get('name') in ESSENTIAL_COOKIES]
                logger.info(f"LinkedIn: kept {len(filtered_cookies)} essential cookies from {original_count}")
            elif platform in ('gmail', 'google', 'calendar'):
                # Google auth cookies - keep essential ones for session maintenance
                GOOGLE_ESSENTIAL = {
                    'SID', 'HSID', 'SSID', 'APISID', 'SAPISID', 'LSID',  # Core Google auth
                    '__Secure-1PSID', '__Secure-3PSID', '__Secure-1PAPISID', '__Secure-3PAPISID',  # Secure auth
                    'NID', 'SIDCC', '__Secure-1PSIDCC', '__Secure-3PSIDCC',  # Session/security
                    'GMAIL_AT', 'COMPASS',  # Gmail-specific
                }
                original_count = len(filtered_cookies)
                # Keep essential cookies, but also keep any cookies we haven't explicitly excluded
                GOOGLE_EXCLUDE = {'CONSENT', 'SOCS', '1P_JAR', 'AEC', 'OTZ', 'SEARCH_SAMESITE'}
                filtered_cookies = [
                    c for c in filtered_cookies
                    if c.get('name') in GOOGLE_ESSENTIAL or c.get('name') not in GOOGLE_EXCLUDE
                ]
                logger.info(f"Google: kept {len(filtered_cookies)} cookies from {original_count}")
            else:
                # For other platforms, just exclude known problematic cookies
                EXCLUDE_COOKIES = {'lang', 'bcookie', 'bscookie', 'lidc', 'UserMatchHistory', 'AnalyticsSyncHistory'}
                original_count = len(filtered_cookies)
                filtered_cookies = [c for c in filtered_cookies if c.get('name') not in EXCLUDE_COOKIES]
                logger.info(f"Found {len(filtered_cookies)} cookies for {platform} (filtered {original_count - len(filtered_cookies)} redirect-prone cookies)")

            # Convert to Playwright storage_state format
            storage_state = convert_to_storage_state(filtered_cookies, [])
            return storage_state

    except Exception as e:
        logger.error(f"Failed to get stored browser context: {e}")
        return {}


async def execute_growth_browser_task(
    prompt: str,
    task_name: str,
    platform: Optional[str] = None,
    use_auth: bool = False,
    business_profile_id: Optional[UUID] = None,
    record_session: bool = False,  # Disabled for headless growth workers
    service_url: Optional[str] = None,
    model: Optional[str] = None,  # Model selection key or provider model id
    timeout_seconds: float = 600.0,
) -> Dict[str, Any]:
    """
    Execute a browser task using the growth-browser-service container.

    Uses the dedicated growth browser service to avoid conflicts with
    verification tasks. Supports parallel headless workers.

    Args:
        prompt: The browser-use prompt/instructions
        task_name: Identifier for the task (for logging/recordings)
        platform: Target platform for auth context ('linkedin', 'twitter', 'reddit')
        use_auth: Whether to use stored browser context for authentication
        business_profile_id: Business profile to get auth context for
        record_session: Whether to record the session (default False for headless)
        service_url: Override for browser service URL
        model: Model selection key or provider model id for the LLM
        timeout_seconds: Request timeout for this browser task

    The browser-service API expects:
    - task_description: The prompt/instructions
    - storage_state: Playwright storage_state dict (cookies + localStorage)
    - task_id: Optional identifier
    - record_session: Whether to record (default False)
    - include_branding: Whether to show browser-use branding
    - platform: Platform hint for worker routing
    - model: Model key for multi-model support

    Returns:
        Dict with keys:
        - success: bool
        - output: task output
        - history: execution history
        - worker_id: which worker executed the task (multi-worker mode)
    """

    browser_service_url = service_url or settings.GROWTH_BROWSER_SERVICE_URL

    if not browser_service_url:
        logger.warning("No browser service URL configured for growth tasks")
        return {
            "error": "browser_service_not_configured",
            "message": "Set GROWTH_BROWSER_SERVICE_URL in .env",
        }

    execute_url = f"{browser_service_url.rstrip('/')}/execute"

    # Get storage state for authenticated browsing
    storage_state = {}
    if use_auth and platform:
        storage_state = await get_stored_browser_context(platform, business_profile_id)
        if storage_state:
            logger.info(f"Using authenticated context for {platform}")
        else:
            logger.info(f"No auth context available for {platform}, proceeding without auth")

    try:
        logger.info(f"Sending task to browser service: {execute_url}, model={model}")
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            response = await client.post(
                execute_url,
                json={
                    "task_description": prompt,
                    "task_id": task_name,
                    "storage_state": storage_state,  # Playwright-compatible storage state
                    "extension_context": {},
                    "record_session": record_session,  # Enable recording for all growth tasks
                    "include_branding": False,  # No branding overlays
                    "platform": platform,  # Platform hint for worker
                    "model": model,  # Model key for multi-model support
                }
            )

            if response.status_code == 200:
                result = response.json()
                logger.info(f"Browser task completed: success={result.get('success')}, worker={result.get('worker_id')}")
                return result
            else:
                logger.error(f"Browser service error: {response.status_code} - {response.text}")
                return {"error": "browser_service_error", "status": response.status_code, "detail": response.text}

    except httpx.ConnectError as e:
        logger.error(f"Cannot connect to growth browser service at {browser_service_url}: {e}")
        return {
            "error": "browser_service_unreachable",
            "message": f"Cannot connect to {browser_service_url}. Is the growth-browser-service container running?",
            "hint": "Run: docker-compose up growth-browser-service"
        }
    except httpx.RequestError as e:
        logger.error(f"Failed to connect to growth browser service: {e}")
        return {"error": "browser_service_request_error", "message": str(e)}


async def _upload_growth_recordings(
    task_id: str,
    browser_service_url: str,
) -> Dict[str, Optional[str]]:
    """
    Download recordings from browser-service and upload to Supabase Storage.

    Args:
        task_id: Task ID for the recording
        browser_service_url: Base URL of browser-service

    Returns:
        {"video_url": str | None, "trace_url": str | None}
    """
    from app.services.supabase_storage import supabase_storage_service

    try:
        # Download video and trace from browser-service
        recordings = await supabase_storage_service.download_growth_recording(
            task_id=task_id,
            browser_service_url=browser_service_url,
        )

        video_data = recordings.get("video")
        trace_data = recordings.get("trace")

        if not video_data and not trace_data:
            logger.warning(f"No recordings to upload for task {task_id}")
            return {"video_url": None, "trace_url": None}

        # Upload to Supabase
        urls = await supabase_storage_service.upload_growth_recording(
            task_id=task_id,
            video_data=video_data,
            trace_data=trace_data,
        )

        # Cleanup from browser-service container
        await supabase_storage_service.delete_growth_recording_from_browser_service(
            task_id=task_id,
            browser_service_url=browser_service_url,
        )

        return urls

    except Exception as e:
        logger.error(f"Failed to upload growth recordings for task {task_id}: {e}")
        return {"video_url": None, "trace_url": None}


async def growth_browser_extract(
    url: str,
    *,
    max_chars: int = 3000,
    timeout_seconds: float = 30.0,
    service_url: Optional[str] = None,
) -> Dict[str, Any]:
    """Deterministic page extraction via the docker browser-service /extract
    endpoint. NO LLM call, NO Agent loop — one Chromium render → DOM extract.

    Use this for cheap, reliable homepage scraping (multi-candidate research,
    Step 1 self-research sitemap walks, etc.). Use `execute_growth_browser_task`
    when you actually need autonomous navigation through auth-walls or
    multi-page flows.

    Returns the same shape as the upstream `extract_page_browser_use.py` script
    so callers can swap freely between standalone CLI and this in-cluster
    endpoint:
        {url, fetch_ok, title, meta_description, og_title, og_description,
         headings: [...], body_chars, body}

    On any failure (service unreachable, timeout, 5xx) returns FETCH_OK false
    + empty fields rather than raising — matching the standalone adapter.
    """
    base_url = (service_url or settings.GROWTH_BROWSER_SERVICE_URL or "").rstrip("/")
    if not base_url:
        logger.warning("growth_browser_extract: GROWTH_BROWSER_SERVICE_URL not configured")
        return _empty_extract_result(url)

    endpoint = f"{base_url}/extract"
    payload = {
        "url": url,
        "max_chars": max_chars,
        "timeout_seconds": timeout_seconds,
    }

    try:
        # httpx timeout is independent of the in-browser navigation timeout.
        # Pad it so the server has a chance to respond cleanly.
        async with httpx.AsyncClient(timeout=timeout_seconds + 15.0) as client:
            response = await client.post(endpoint, json=payload)
            response.raise_for_status()
            data = response.json()
    except httpx.HTTPStatusError as exc:
        logger.warning(
            "growth_browser_extract HTTP %s for %s: %s",
            exc.response.status_code,
            url,
            (exc.response.text or "")[:200],
        )
        return _empty_extract_result(url)
    except Exception as exc:
        logger.warning("growth_browser_extract failed for %s: %s", url, exc)
        return _empty_extract_result(url)

    # Defensive: ensure all fields present even if server returned partial data.
    return {
        "url": data.get("url") or url,
        "fetch_ok": bool(data.get("fetch_ok", False)),
        "title": data.get("title") or "",
        "meta_description": data.get("meta_description") or "",
        "og_title": data.get("og_title") or "",
        "og_description": data.get("og_description") or "",
        "headings": data.get("headings") or [],
        "body_chars": int(data.get("body_chars", 0) or 0),
        "body": data.get("body") or "",
    }


def _empty_extract_result(url: str) -> Dict[str, Any]:
    return {
        "url": url,
        "fetch_ok": False,
        "title": "",
        "meta_description": "",
        "og_title": "",
        "og_description": "",
        "headings": [],
        "body_chars": 0,
        "body": "",
    }


def parse_browser_result(result: Dict[str, Any]) -> Dict[str, Any]:
    """Parse the browser task result and extract JSON data."""
    if "error" in result:
        return result

    output = result.get("output", "")

    if isinstance(output, (dict, list)):
        return output

    if not isinstance(output, str):
        return {"raw_output": str(output)}

    text = output.strip()
    if not text:
        return {"raw_output": ""}

    # 1) Whole output is JSON
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    import re

    # 2) done(<json>) wrapper used in browser prompts
    done_match = re.search(r'done\(\s*([\[{][\s\S]*[\]}])\s*\)', text)
    if done_match:
        try:
            return json.loads(done_match.group(1))
        except json.JSONDecodeError:
            pass

    # 3) fenced code block ```json ... ```
    fenced_matches = re.findall(r'```(?:json)?\s*([\s\S]*?)\s*```', text, flags=re.IGNORECASE)
    for candidate in fenced_matches:
        candidate = candidate.strip()
        if not candidate:
            continue
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue

    # 4) Last resort: try balanced JSON slices and return first parseable candidate.
    opens = {'{': '}', '[': ']'}
    for i, ch in enumerate(text):
        if ch not in opens:
            continue
        close = opens[ch]
        depth = 0
        for j in range(i, len(text)):
            cj = text[j]
            if cj == ch:
                depth += 1
            elif cj == close:
                depth -= 1
                if depth == 0:
                    candidate = text[i:j + 1]
                    try:
                        return json.loads(candidate)
                    except json.JSONDecodeError:
                        break

    return {"raw_output": output}


# =============================================================================
# DEMAND RADAR BATCH PROCESSING
# =============================================================================

async def trigger_demand_radar_batch(topic_ids: Optional[List[UUID]] = None):
    """
    Run demand radar batch for all active topics (or specified topics).
    Called by the API endpoint or scheduled cron job.
    """
    logger.info("Starting demand radar batch run")

    async with get_async_session() as session:
        # Create trace for the entire batch run
        trace = ChatTraceLogger(
            session,
            context_type=GROWTH_RADAR_CONTEXT,
            prompt_key="demand_radar_batch",
        )

        try:
            await trace.start()
            trace.set_title("Demand Radar Batch Run")

            # Get topics to process
            query = select(GrowthTopic).where(GrowthTopic.is_active)
            if topic_ids:
                query = query.where(GrowthTopic.id.in_(topic_ids))

            result = await session.execute(query)
            topics = result.scalars().all()

            await trace.log_info(f"Starting batch with {len(topics)} topics", {
                "topic_count": len(topics),
                "topic_ids": [str(t.id) for t in topics],
                "specified_ids": [str(tid) for tid in topic_ids] if topic_ids else None,
            })

            total_signals = 0
            topic_results = []

            for topic in topics:
                try:
                    signals = await process_topic(session, topic, trace)
                    signal_count = len(signals)
                    total_signals += signal_count
                    topic_results.append({
                        "topic_id": str(topic.id),
                        "topic_name": topic.name,
                        "signals_captured": signal_count,
                        "status": "success",
                    })
                    logger.info(f"Topic '{topic.name}': captured {signal_count} signals")

                    # Update topic last_run_at
                    topic.last_run_at = datetime.utcnow()
                    await session.commit()

                except Exception as e:
                    logger.error(f"Error processing topic '{topic.name}': {e}")
                    topic_results.append({
                        "topic_id": str(topic.id),
                        "topic_name": topic.name,
                        "signals_captured": 0,
                        "status": "failed",
                        "error": str(e),
                    })
                    await trace.log_error(f"Topic '{topic.name}' failed: {e}")
                    continue

            await trace.log_info(f"Batch completed: {total_signals} signals from {len(topics)} topics", {
                "total_signals": total_signals,
                "topic_results": topic_results,
            })
            await trace.complete(success=True)
            logger.info("Demand radar batch completed")

        except Exception as e:
            logger.error(f"Demand radar batch failed: {e}")
            await trace.log_error(f"Batch failed: {e}")
            await trace.complete(success=False, error=str(e))
            raise


async def process_topic(
    session: AsyncSession,
    topic: GrowthTopic,
    parent_trace: Optional[ChatTraceLogger] = None,
) -> List[DemandSignal]:
    """Process a single topic and capture signals."""
    signals = []

    # Generate prompts for this topic
    topic_data = {
        "keywords": topic.keywords or [],
        "subreddits": topic.subreddits or [],
        "hn_tags": topic.hn_tags or [],
        "twitter_hashtags": topic.twitter_hashtags or [],
        "linkedin_keywords": topic.linkedin_keywords or [],
    }

    prompts = generate_research_prompts_for_topic(topic_data)
    logger.info(f"Generated {len(prompts)} research prompts for topic '{topic.name}'")

    if parent_trace:
        await parent_trace.log_info(f"Processing topic: {topic.name}", {
            "topic_id": str(topic.id),
            "topic_name": topic.name,
            "prompt_count": len(prompts),
            "platforms": list(set(p.target_platform for p in prompts)),
        })

    # Platforms that require authentication for best results
    # Reddit added to bypass Cloudflare detection
    AUTH_PLATFORMS = {'linkedin', 'twitter', 'instagram', 'reddit'}

    # Execute each prompt
    for prompt in prompts:
        try:
            logger.info(f"Executing: {prompt.name} (platform: {prompt.target_platform})")

            # Determine if this platform benefits from authentication
            use_auth = prompt.target_platform in AUTH_PLATFORMS or prompt.requires_auth

            result = await execute_growth_browser_task(
                prompt=prompt.prompt,
                task_name=prompt.name,
                platform=prompt.target_platform,
                use_auth=use_auth,
            )
            parsed = parse_browser_result(result)

            # Treat unstructured output as an explicit prompt failure instead of
            # silently accepting a 0-signal parse.
            if isinstance(parsed, dict) and "raw_output" in parsed and len(parsed.keys()) == 1:
                parsed = {
                    "error": "unstructured_browser_output",
                    "raw_output_preview": str(parsed.get("raw_output", ""))[:300],
                }

            # Check for errors
            if "error" in parsed:
                logger.warning(f"Prompt {prompt.name} failed: {parsed.get('error')}")
                if parent_trace:
                    await parent_trace.log_warning(f"Prompt {prompt.name} failed", {
                        "prompt_name": prompt.name,
                        "platform": prompt.target_platform,
                        "error": parsed.get('error'),
                    })
                continue

            # Parse signals from result
            new_signals = await parse_and_store_signals(
                session,
                topic,
                prompt.target_platform,
                parsed,
                lookback_window=getattr(topic, "lookback_window", None),
            )
            signals.extend(new_signals)

            if parent_trace and new_signals:
                await parent_trace.log_info(f"Captured {len(new_signals)} signals from {prompt.target_platform}", {
                    "prompt_name": prompt.name,
                    "platform": prompt.target_platform,
                    "signal_count": len(new_signals),
                })

            # Rate limiting - don't hammer the browser service
            await asyncio.sleep(2)

        except Exception as e:
            logger.error(f"Error executing prompt {prompt.name}: {e}")
            if parent_trace:
                await parent_trace.log_error(f"Prompt execution error: {e}")
            continue

    return signals


def _build_source_url(source: str, source_id: str) -> Optional[str]:
    """Build the source URL from platform and post ID."""
    if not source_id:
        return None

    # Clean source_id (remove prefixes like t3_)
    clean_id = source_id.replace("t3_", "").strip()

    if source == "reddit":
        return f"https://www.reddit.com/comments/{clean_id}"
    elif source == "hackernews":
        return f"https://news.ycombinator.com/item?id={clean_id}"
    elif source == "twitter":
        return f"https://twitter.com/i/status/{clean_id}"
    elif source == "linkedin":
        # LinkedIn activity URLs need the urn:li:activity: format
        # Example: https://www.linkedin.com/feed/update/urn:li:activity:7418998298314776577
        if clean_id.startswith("urn:"):
            return f"https://www.linkedin.com/feed/update/{clean_id}"
        else:
            return f"https://www.linkedin.com/feed/update/urn:li:activity:{clean_id}"

    return None


def _parse_posted_ago(posted_ago: Optional[str]) -> Optional[datetime]:
    """Parse relative time string like '2 days ago' to datetime."""
    if not posted_ago:
        return None

    try:
        posted_ago = posted_ago.lower().strip()
        now = datetime.utcnow()

        # Parse patterns like "2 days ago", "1 hour ago", "3 weeks ago"
        import re
        match = re.match(r"(\d+)\s*(second|minute|hour|day|week|month|year)s?\s*ago", posted_ago)
        if match:
            amount = int(match.group(1))
            unit = match.group(2)

            if unit == "second":
                return now - timedelta(seconds=amount)
            elif unit == "minute":
                return now - timedelta(minutes=amount)
            elif unit == "hour":
                return now - timedelta(hours=amount)
            elif unit == "day":
                return now - timedelta(days=amount)
            elif unit == "week":
                return now - timedelta(weeks=amount)
            elif unit == "month":
                return now - timedelta(days=amount * 30)
            elif unit == "year":
                return now - timedelta(days=amount * 365)

        # Parse short forms often used by social feeds: 3h, 2d, 1w, 5m, 9mo, 2y
        short_match = re.match(r"^(\d+)\s*(s|m|h|d|w|mo|y)$", posted_ago)
        if short_match:
            amount = int(short_match.group(1))
            unit = short_match.group(2)
            if unit == "s":
                return now - timedelta(seconds=amount)
            if unit == "m":
                return now - timedelta(minutes=amount)
            if unit == "h":
                return now - timedelta(hours=amount)
            if unit == "d":
                return now - timedelta(days=amount)
            if unit == "w":
                return now - timedelta(weeks=amount)
            if unit == "mo":
                return now - timedelta(days=amount * 30)
            if unit == "y":
                return now - timedelta(days=amount * 365)

        # Handle "just now", "now"
        if "just now" in posted_ago or posted_ago == "now":
            return now

    except Exception as e:
        logger.warning(f"Failed to parse posted_ago '{posted_ago}': {e}")

    return None


def _normalize_lookback_window(value: Optional[str]) -> str:
    raw = str(value or "").strip().lower()
    if raw in {"24h", "3d", "7d", "30d"}:
        return raw
    return "30d"


def _lookback_cutoff(lookback_window: str) -> datetime:
    now = datetime.utcnow()
    if lookback_window == "24h":
        return now - timedelta(hours=24)
    if lookback_window == "3d":
        return now - timedelta(days=3)
    if lookback_window == "7d":
        return now - timedelta(days=7)
    return now - timedelta(days=30)


async def parse_and_store_signals(
    session: AsyncSession,
    topic: GrowthTopic,
    source: str,
    data: Dict[str, Any],
    lookback_window: Optional[str] = None,
) -> List[DemandSignal]:
    """Parse browser result and store as DemandSignal records."""
    signals = []
    normalized_lookback = _normalize_lookback_window(
        lookback_window or getattr(topic, "lookback_window", None)
    )
    cutoff = _lookback_cutoff(normalized_lookback)

    # Handle different result formats
    signal_list = []

    if isinstance(data, list):
        signal_list = data
    elif isinstance(data, dict):
        # Check for common keys that might contain signal arrays
        for key in ["signals", "results", "posts", "items"]:
            if key in data and isinstance(data[key], list):
                signal_list = data[key]
                break

        # If it's a single signal dict
        if not signal_list and ("source_url" in data or "source_id" in data or "title" in data):
            signal_list = [data]

    for signal_data in signal_list:
        try:
            # Check if signal already exists (dedup by source_id)
            source_id = signal_data.get("source_id")
            if source_id:
                existing = await session.execute(
                    select(DemandSignal).where(
                        DemandSignal.business_profile_id == topic.business_profile_id,
                        DemandSignal.source_id == source_id,
                        DemandSignal.source == source,
                    )
                )
                if existing.scalar_one_or_none():
                    continue  # Skip duplicate

            # Store post content (just the body, not comments)
            post_content = signal_data.get("content", "")

            # Extract and normalize comments - store all captured comments
            raw_comments = signal_data.get("comments", [])
            structured_comments = []
            if raw_comments and isinstance(raw_comments, list):
                for comment in raw_comments:
                    if isinstance(comment, dict):
                        comment_text = comment.get("text", "")
                        if comment_text:
                            structured_comments.append({
                                "author": comment.get("author", "anonymous"),
                                "text": comment_text,
                                "score": comment.get("score"),
                                "posted_ago": comment.get("posted_ago"),
                            })

            # Build source URL if not provided
            source_url = signal_data.get("source_url") or _build_source_url(source, source_id)

            # Parse timestamps. Prefer an explicit captured_at ISO timestamp if provided.
            captured_at: Optional[datetime] = None
            captured_at_raw = signal_data.get("captured_at")
            if isinstance(captured_at_raw, str) and captured_at_raw.strip():
                try:
                    captured_at = datetime.fromisoformat(captured_at_raw.replace("Z", "+00:00"))
                    if captured_at.tzinfo is not None:
                        # DB column stores naive UTC timestamps.
                        captured_at = captured_at.astimezone(timezone.utc).replace(tzinfo=None)
                except Exception:
                    captured_at = None

            if not captured_at:
                captured_at = _parse_posted_ago(signal_data.get("posted_ago"))
            if not captured_at:
                captured_at = datetime.utcnow()  # Fallback to now

            # Enforce topic lookback window (e.g. 24h, 3d, 7d, 30d).
            if captured_at < cutoff:
                continue

            # Extract engagement metrics
            score = signal_data.get("score")
            if isinstance(score, str):
                try:
                    score = int(score.replace(",", "").replace("k", "000"))
                except Exception:
                    score = None

            num_comments = signal_data.get("num_comments")
            if isinstance(num_comments, str):
                try:
                    num_comments = int(num_comments.replace(",", ""))
                except Exception:
                    num_comments = None

            # Generate title from content if not provided (LinkedIn posts don't have titles)
            title = signal_data.get("title")
            if not title and post_content:
                # Use first 80 chars of content as title, truncate at word boundary
                title = post_content[:80].rsplit(' ', 1)[0] + ('...' if len(post_content) > 80 else '')

            # Build author_data with extra metadata
            author_data = {}
            if signal_data.get("author_followers"):
                author_data["followers"] = signal_data.get("author_followers")
            if signal_data.get("author_connections"):
                author_data["connections"] = signal_data.get("author_connections")
            if signal_data.get("author_location"):
                author_data["location"] = signal_data.get("author_location")

            # Create signal with structured data
            signal = DemandSignal(
                business_profile_id=topic.business_profile_id,
                project_id=topic.project_id,  # Inherit project from topic
                topic_id=topic.id,
                source=source,
                source_url=source_url,
                source_id=source_id,
                title=title,
                content=post_content,
                author=signal_data.get("author"),
                author_profile_url=signal_data.get("author_profile_url"),
                author_title=signal_data.get("author_title"),
                author_company=signal_data.get("author_company"),
                author_bio=signal_data.get("author_bio"),
                author_data=author_data if author_data else None,
                comments=structured_comments,
                score=score,
                num_comments=num_comments,
                posted_ago=signal_data.get("posted_ago"),  # Store original relative time
                pain_points=signal_data.get("pain_points", []),
                buying_triggers=signal_data.get("buying_triggers", []),
                sentiment=signal_data.get("sentiment"),
                urgency_score=signal_data.get("urgency_score"),
                captured_at=captured_at,
            )

            session.add(signal)
            signals.append(signal)

        except Exception as e:
            logger.error(f"Error parsing signal: {e}")
            continue

    await session.commit()

    # Trigger real-time analysis for new signals
    if signals:
        await _trigger_analysis_for_signals(session, signals)

    return signals


async def _trigger_analysis_for_signals(
    session: AsyncSession,
    signals: List[DemandSignal],
) -> None:
    """
    Trigger analysis worker for newly captured signals.

    Runs analysis in background for each signal that passes config rules.
    """
    from app.services.growth_analysis_worker import trigger_realtime_analysis

    logger.info(f"Triggering analysis for {len(signals)} new signals")

    analyzed_count = 0
    for signal in signals:
        try:
            insight = await trigger_realtime_analysis(signal, session)
            if insight:
                analyzed_count += 1
                logger.info(f"Created insight {insight.id} for signal {signal.id} (intent: {insight.intent_score})")
        except Exception as e:
            logger.error(f"Failed to analyze signal {signal.id}: {e}")
            continue

    logger.info(f"Analysis complete: {analyzed_count}/{len(signals)} signals analyzed")


# =============================================================================
# LEAD ENRICHMENT
# =============================================================================

async def trigger_lead_enrichment(lead_id: UUID):
    """
    Enrich a lead using browser-based research.
    Called as a background task.
    """
    logger.info(f"Starting enrichment for lead {lead_id}")

    async with get_async_session() as session:
        # Create trace for lead enrichment
        trace = ChatTraceLogger(
            session,
            context_type=GROWTH_LEAD_CONTEXT,
            prompt_key="lead_enrichment",
        )

        try:
            await trace.start()

            # Get lead
            result = await session.execute(
                select(GrowthLead).where(GrowthLead.id == lead_id)
            )
            lead = result.scalar_one_or_none()

            if not lead:
                logger.error(f"Lead {lead_id} not found")
                await trace.log_error(f"Lead {lead_id} not found")
                await trace.complete(success=False, error="Lead not found")
                return

            trace.set_title(f"Enrich Lead: {lead.name or lead.email or str(lead_id)[:8]}")
            await trace.log_info("Starting enrichment for lead", {
                "lead_id": str(lead_id),
                "name": lead.name,
                "email": lead.email,
                "company_name": lead.company_name,
            })

            # Generate enrichment prompts
            lead_data = {
                "name": lead.name,
                "email": lead.email,
                "company_name": lead.company_name,
                "company_domain": lead.company_domain,
                "linkedin_url": lead.linkedin_url,
                "twitter_handle": lead.twitter_handle,
            }

            prompts = generate_enrichment_prompts_for_lead(lead_data)
            logger.info(f"Generated {len(prompts)} enrichment prompts for lead")

            await trace.log_info(f"Generated {len(prompts)} enrichment prompts", {
                "prompt_count": len(prompts),
                "sources": [p.source for p in prompts],
            })

            enrichment_data = lead.enrichment_data or {}
            sources_enriched = []
            sources_failed = []

            # Execute each prompt
            for prompt in prompts:
                try:
                    logger.info(f"Executing: {prompt.name}")
                    result = await execute_growth_browser_task(prompt.prompt, prompt.name)
                    parsed = parse_browser_result(result)

                    if "error" not in parsed:
                        enrichment_data[prompt.source] = parsed
                        sources_enriched.append(prompt.source)
                        logger.info(f"Enriched from {prompt.source}")
                        await trace.log_info(f"Enriched from {prompt.source}", {
                            "source": prompt.source,
                            "data_keys": list(parsed.keys()) if isinstance(parsed, dict) else None,
                        })
                    else:
                        sources_failed.append(prompt.source)
                        logger.warning(f"Enrichment from {prompt.source} failed: {parsed.get('error')}")
                        await trace.log_warning(f"Enrichment from {prompt.source} failed", {
                            "source": prompt.source,
                            "error": parsed.get('error'),
                        })

                    # Rate limiting
                    await asyncio.sleep(2)

                except Exception as e:
                    logger.error(f"Error in enrichment {prompt.name}: {e}")
                    sources_failed.append(prompt.source)
                    await trace.log_error(f"Enrichment error for {prompt.source}: {e}")
                    continue

            # Update lead
            lead.enrichment_data = enrichment_data
            lead.enrichment_status = "completed"
            lead.enriched_at = datetime.utcnow()

            # Try to extract additional fields from enrichment
            await _update_lead_from_enrichment(lead, enrichment_data)

            await session.commit()

            await trace.log_info("Lead enrichment completed", {
                "lead_id": str(lead_id),
                "sources_enriched": sources_enriched,
                "sources_failed": sources_failed,
            })
            await trace.complete(success=True)
            logger.info(f"Enrichment completed for lead {lead_id}")

        except Exception as e:
            logger.error(f"Lead enrichment failed: {e}")
            await trace.log_error(f"Lead enrichment failed: {e}")
            await trace.complete(success=False, error=str(e))
            # Update status to failed
            try:
                lead.enrichment_status = "failed"
                await session.commit()
            except Exception:
                pass


async def _update_lead_from_enrichment(lead: GrowthLead, enrichment_data: Dict[str, Any]):
    """Extract and update lead fields from enrichment data."""

    # From LinkedIn
    linkedin = enrichment_data.get("linkedin", {})
    if linkedin:
        person = linkedin.get("person", {})
        if person:
            if not lead.name and person.get("name"):
                lead.name = person["name"]
            if not lead.job_title and person.get("title"):
                lead.job_title = person["title"]
            if not lead.linkedin_url and linkedin.get("linkedin_url"):
                lead.linkedin_url = linkedin["linkedin_url"]

        company = linkedin.get("company", {})
        if company:
            if not lead.company_name and company.get("name"):
                lead.company_name = company["name"]
            if not lead.company_linkedin_url and company.get("linkedin_url"):
                lead.company_linkedin_url = company["linkedin_url"]

    # From Twitter
    twitter = enrichment_data.get("twitter", {})
    if twitter:
        profile = twitter.get("profile", {})
        if profile and not lead.twitter_handle:
            lead.twitter_handle = profile.get("handle")

    # From Website
    website = enrichment_data.get("website", {})
    if website and not lead.company_domain:
        lead.company_domain = website.get("domain")


# =============================================================================
# ARTIFACT GENERATION (LLM-POWERED)
# =============================================================================

async def generate_artifact_content(
    playbook: Optional[GrowthPlaybook],
    artifact_type: str,
    context: Optional[str] = None,
    lead_context: Optional[Dict[str, Any]] = None,
    session: Optional[AsyncSession] = None,
) -> Dict[str, Any]:
    """
    Generate artifact content using LLM based on playbook and/or lead context.

    Uses HybrIE AI Studio for content generation.
    Strict mode: no template fallback when LLM/config is unavailable.

    Args:
        playbook: Optional GrowthPlaybook for messaging context
        artifact_type: Type of artifact to generate
        context: Additional text context for generation
        lead_context: Dict with lead personalization data (name, company, title, etc.)
        session: Optional DB session for tracing
    """
    # Normalize frontend artifact types to backend enum values
    frontend_to_backend = {
        "cold_email": ArtifactType.EMAIL_SEQUENCE.value,
        "linkedin_message": ArtifactType.LINKEDIN_SEQUENCE.value,
        "linkedin_outreach": ArtifactType.LINKEDIN_SEQUENCE.value,
        "discovery_call": ArtifactType.DEMO_SCRIPT.value,
        "battlecard": ArtifactType.OBJECTION_HANDLER.value,
        "case_study": ArtifactType.CASE_STUDY.value,
        "one_pager": ArtifactType.ONE_PAGER.value,
    }
    if artifact_type in frontend_to_backend:
        artifact_type = frontend_to_backend[artifact_type]

    # Build playbook context for LLM
    playbook_context = {}
    if playbook:
        playbook_context = {
            "name": playbook.name,
            "positioning_statement": playbook.positioning_statement,
            "tagline": playbook.tagline,
            "value_props": playbook.value_props or [],
            "proof_points": playbook.proof_points or [],
            "pain_points": [],  # Extract from ICP if available
            "objection_handlers": playbook.objection_handlers or {},
            "discovery_questions": playbook.discovery_questions or [],
        }
    else:
        # Minimal context if no playbook
        playbook_context = {
            "name": "Generic",
            "positioning_statement": "",
            "tagline": "",
            "value_props": [],
            "proof_points": [],
            "pain_points": [],
            "objection_handlers": {},
            "discovery_questions": [],
        }

    # Create trace for LLM generation if session provided
    trace = None
    trace_title = f"Generate {artifact_type}"
    if playbook:
        trace_title += f": {playbook.name}"
    if lead_context:
        trace_title += f" for {lead_context.get('name', 'Lead')}"

    if session:
        trace = ChatTraceLogger(
            session,
            context_type=GROWTH_LLM_CONTEXT,
            prompt_key=f"generate_{artifact_type}",
        )
        await trace.start()
        trace.set_title(trace_title)
        await trace.log_info("Starting artifact generation", {
            "playbook_id": str(playbook.id) if playbook else None,
            "playbook_name": playbook.name if playbook else None,
            "artifact_type": artifact_type,
            "lead_name": lead_context.get("name") if lead_context else None,
        })

    # Check if LLM is available
    llm_client = get_growth_llm()
    if not llm_client.is_configured():
        logger.error("LLM not configured for growth artifact generation")
        if trace:
            await trace.log_error("LLM not configured")
            await trace.complete(success=False, error="llm_unavailable")
        return {
            "error": "LLM unavailable for growth artifact generation.",
            "error_code": "llm_unavailable",
            "artifact_type": artifact_type,
        }

    # Map artifact types to LLM-supported types
    llm_artifact_type = artifact_type
    type_mapping = {
        ArtifactType.EMAIL_SEQUENCE.value: "cold_email",
        ArtifactType.LINKEDIN_SEQUENCE.value: "linkedin_message",
        ArtifactType.DEMO_SCRIPT.value: "demo_script",
        ArtifactType.OBJECTION_HANDLER.value: "battlecard",  # Includes objection handling
    }

    if artifact_type in type_mapping:
        llm_artifact_type = type_mapping[artifact_type]

    try:
        # Generate using LLM
        logger.info(f"Generating {artifact_type} artifact using LLM")
        if trace:
            await trace.log_info(f"Calling LLM for {llm_artifact_type}", {
                "llm_artifact_type": llm_artifact_type,
                "model": "MiniMaxAI/MiniMax-M2.5",
                "has_lead_context": lead_context is not None,
            })

        result = await generate_artifact_with_llm(
            artifact_type=llm_artifact_type,
            playbook_context=playbook_context,
            user_context=context,
            lead_context=lead_context,
            llm_client=llm_client,
        )

        if result.get("success"):
            logger.info(f"LLM generation successful for {artifact_type}")
            if trace:
                await trace.log_info("LLM generation successful", {
                    "model": result.get("model"),
                    "content_length": len(str(result.get("content", ""))),
                })
                await trace.complete(success=True)
            return {
                "content": result["content"],
                "generated_by": "llm",
                "model": result.get("model"),
                "artifact_type": artifact_type,
            }
        else:
            logger.warning(f"LLM generation failed: {result.get('error')}")
            if trace:
                await trace.log_error("LLM generation failed", {"error": result.get("error")})
                await trace.complete(success=False, error=str(result.get("error") or "llm_generation_failed"))
            return {
                "error": str(result.get("error") or "LLM generation failed"),
                "error_code": "llm_generation_failed",
                "artifact_type": artifact_type,
            }

    except Exception as e:
        logger.error(f"LLM generation error: {e}")
        if trace:
            await trace.log_error(f"LLM generation error: {e}")
            await trace.complete(success=False, error=str(e))
        return {
            "error": str(e),
            "error_code": "llm_generation_failed",
            "artifact_type": artifact_type,
        }


async def _generate_email_sequence(playbook: GrowthPlaybook, context: Optional[str]) -> Dict:
    """Generate an email sequence based on playbook."""
    # In a real implementation, this would call an LLM
    # For now, return a structured template
    return {
        "steps": [
            {
                "day": 0,
                "type": "email",
                "subject": f"Quick question about {playbook.tagline or 'your finance workflow'}",
                "body": f"""Hi {{{{first_name}}}},

I noticed {{{{company}}}} is growing quickly - congrats!

{playbook.positioning_statement or 'We help finance teams automate their month-end close.'}

{playbook.value_props[0].get('headline', 'Would love to show you how we can help.') if playbook.value_props else ''}

Worth a quick chat?

Best,
{{{{sender_name}}}}""",
                "cta": "Book a 15-min call",
            },
            {
                "day": 3,
                "type": "email",
                "subject": "Re: Quick question",
                "body": """{{{{first_name}}}},

Just following up on my previous note.

I know you're busy, so I'll keep this short: we've helped companies like {{{{similar_company}}}} reduce their close time by 70%.

Happy to share how in a quick call.

Best,
{{{{sender_name}}}}""",
                "cta": "Schedule call",
            },
            {
                "day": 7,
                "type": "email",
                "subject": "One last thing",
                "body": """{{{{first_name}}}},

I'll stop reaching out after this, but wanted to share a quick case study that might be relevant.

[Link to case study]

If timing isn't right now, no worries - feel free to reach out when it makes sense.

Best,
{{{{sender_name}}}}""",
                "cta": "View case study",
            },
        ],
        "metadata": {
            "target_icp": playbook.name,
            "generated_from_playbook": str(playbook.id),
            "personalization_fields": ["first_name", "company", "similar_company", "sender_name"],
        },
    }


async def _generate_landing_page(playbook: GrowthPlaybook, context: Optional[str]) -> Dict:
    """Generate landing page content based on playbook."""
    return {
        "hero": {
            "headline": playbook.tagline or "Automate Your Finance Workflow",
            "subheadline": playbook.positioning_statement,
            "cta_text": "Start Free Trial",
            "cta_url": "/signup",
        },
        "features": [
            {"title": vp.get("headline", ""), "description": vp.get("description", ""), "icon": "check"}
            for vp in (playbook.value_props or [])[:3]
        ],
        "proof_points": playbook.proof_points or [],
        "testimonials": [],
        "faq": [
            {"question": obj, "answer": ans}
            for obj, ans in (playbook.objection_handlers or {}).items()
        ][:5],
        "final_cta": {
            "headline": "Ready to get started?",
            "cta_text": "Book a Demo",
            "cta_url": "/demo",
        },
    }


async def _generate_demo_script(playbook: GrowthPlaybook, context: Optional[str]) -> Dict:
    """Generate demo script based on playbook."""
    return {
        "intro": {
            "duration_minutes": 2,
            "talking_points": [
                "Thank them for their time",
                "Quick intro to who we are",
                "Today's agenda: understand your needs, show how we can help",
            ],
        },
        "discovery": {
            "duration_minutes": 5,
            "questions": playbook.discovery_questions or [
                "Tell me about your current month-end close process",
                "What's the biggest pain point?",
                "What tools are you using today?",
                "What would success look like for you?",
            ],
        },
        "demo_flow": {
            "duration_minutes": 15,
            "sections": [
                {
                    "name": "Overview",
                    "talking_points": [playbook.positioning_statement],
                    "features_to_show": [],
                },
                {
                    "name": "Key Value Props",
                    "talking_points": [vp.get("headline", "") for vp in (playbook.value_props or [])],
                    "features_to_show": [],
                },
            ],
        },
        "objection_handling": playbook.objection_handlers or {},
        "close": {
            "duration_minutes": 3,
            "talking_points": [
                "Summarize key points",
                "Address any remaining questions",
                "Propose next steps",
                "Discuss timeline and pricing",
            ],
        },
    }


async def _generate_linkedin_sequence(playbook: GrowthPlaybook, context: Optional[str]) -> Dict:
    """Generate LinkedIn outreach sequence based on playbook."""
    return {
        "connection_request": {
            "message": "Hi {{first_name}}, I came across your profile and was impressed by your work at {{company}}. Would love to connect!",
            "note": "Keep under 300 characters",
        },
        "followups": [
            {
                "day": 1,
                "type": "message",
                "content": f"""Thanks for connecting, {{{{first_name}}}}!

I work with finance leaders to {playbook.tagline or 'streamline their operations'}.

Would you be open to a quick chat about how we might help {{{{company}}}}?""",
            },
            {
                "day": 4,
                "type": "message",
                "content": """Just following up - I know you're busy!

Happy to share a quick case study instead if a call doesn't work right now.""",
            },
        ],
    }


async def _generate_objection_handlers(playbook: GrowthPlaybook, context: Optional[str]) -> Dict:
    """Generate expanded objection handlers based on playbook."""
    base_handlers = playbook.objection_handlers or {}

    # Expand with additional context
    expanded = {}
    for objection, response in base_handlers.items():
        expanded[objection] = {
            "quick_response": response,
            "detailed_response": f"{response}\n\nWould you like me to share some specific examples?",
            "follow_up_questions": [
                "What specifically concerns you about that?",
                "Have you had a bad experience with something similar?",
            ],
            "proof_points": [pp for pp in (playbook.proof_points or []) if objection.lower() in str(pp).lower()][:2],
        }

    return {
        "handlers": expanded,
        "general_tips": [
            "Always acknowledge the objection first",
            "Ask clarifying questions before responding",
            "Use proof points when available",
            "Don't be defensive",
        ],
    }
