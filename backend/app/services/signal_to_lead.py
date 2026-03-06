"""
Signal-to-Lead Auto-Conversion Service

Automatically converts high-intent demand signals to enriched leads by:
1. Detecting author information in signals (username, profile URL)
2. Using browser agent to search for LinkedIn profile
3. Enriching with LinkedIn data (title, company, etc.)
4. Creating a qualified lead with ICP scoring

All operations are traced via context type: growth_signal
"""
import asyncio
import json
import logging
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_

from app.core.config import settings
from app.core.database import get_async_session
from app.models.growth import (
    DemandSignal,
    GrowthLead,
    GrowthICP,
    PipelineStage,
    SignalSource,
)
from app.services.trace_logger import ChatTraceLogger

logger = logging.getLogger(__name__)

# Trace context type
GROWTH_SIGNAL_CONTEXT = "growth_signal"


# =============================================================================
# AUTHOR DETECTION PATTERNS
# =============================================================================

# Platform-specific username patterns
PLATFORM_PATTERNS = {
    SignalSource.REDDIT.value: {
        "username_prefix": "u/",
        "profile_url_template": "https://www.reddit.com/user/{username}",
        "extract_pattern": r"(?:^|[^\w])u/(\w+)",
    },
    SignalSource.TWITTER_X.value: {
        "username_prefix": "@",
        "profile_url_template": "https://twitter.com/{username}",
        "extract_pattern": r"(?:^|[^\w])@(\w+)",
    },
    SignalSource.HACKERNEWS.value: {
        "username_prefix": "",
        "profile_url_template": "https://news.ycombinator.com/user?id={username}",
        "extract_pattern": None,  # HN usernames come from API directly
    },
    SignalSource.LINKEDIN.value: {
        "username_prefix": "",
        "profile_url_template": "https://www.linkedin.com/in/{username}",
        "extract_pattern": r"linkedin\.com/in/([^/\s]+)",
    },
    SignalSource.INSTAGRAM.value: {
        "username_prefix": "@",
        "profile_url_template": "https://www.instagram.com/{username}",
        "extract_pattern": r"(?:^|[^\w])@(\w+)",
    },
    SignalSource.PRODUCTHUNT.value: {
        "username_prefix": "@",
        "profile_url_template": "https://www.producthunt.com/@{username}",
        "extract_pattern": r"producthunt\.com/@(\w+)",
    },
}

# LinkedIn search strategies based on source platform
LINKEDIN_SEARCH_STRATEGIES = {
    SignalSource.REDDIT.value: [
        "search_by_username",  # Reddit username might be real name
        "search_by_content_context",  # Extract company/title from post
    ],
    SignalSource.TWITTER_X.value: [
        "search_by_username",  # Twitter handle
        "search_by_display_name",  # Twitter display name
    ],
    SignalSource.HACKERNEWS.value: [
        "search_by_username",  # HN username
        "search_by_about_section",  # HN profiles have "about" section
    ],
    SignalSource.LINKEDIN.value: [
        "direct_profile",  # Already have LinkedIn URL
    ],
    SignalSource.INSTAGRAM.value: [
        "search_by_display_name",
        "search_by_bio",
    ],
    SignalSource.PRODUCTHUNT.value: [
        "search_by_username",
        "search_by_maker_profile",
    ],
}


# =============================================================================
# AUTHOR INFO EXTRACTION
# =============================================================================

def extract_author_info(signal: DemandSignal) -> Dict[str, Any]:
    """
    Extract author information from a signal.
    
    Returns dict with:
    - has_author: bool
    - username: str or None
    - profile_url: str or None
    - display_name: str or None
    - platform: str
    - search_hints: list of strings for LinkedIn search
    """
    source = signal.source or SignalSource.MANUAL.value
    result = {
        "has_author": False,
        "username": None,
        "profile_url": None,
        "display_name": None,
        "platform": source,
        "search_hints": [],
    }
    
    # Get author directly from signal
    if signal.author:
        result["has_author"] = True
        result["username"] = signal.author
        
        # Clean up username (remove prefixes)
        pattern_config = PLATFORM_PATTERNS.get(source, {})
        prefix = pattern_config.get("username_prefix", "")
        if prefix and result["username"].startswith(prefix):
            result["username"] = result["username"][len(prefix):]
        
        # Generate profile URL
        url_template = pattern_config.get("profile_url_template")
        if url_template and result["username"]:
            result["profile_url"] = url_template.format(username=result["username"])
    
    # Use existing profile URL if available
    if signal.author_profile_url:
        result["has_author"] = True
        result["profile_url"] = signal.author_profile_url
        
        # Extract username from URL if not already set
        if not result["username"]:
            pattern_config = PLATFORM_PATTERNS.get(source, {})
            extract_pattern = pattern_config.get("extract_pattern")
            if extract_pattern:
                match = re.search(extract_pattern, signal.author_profile_url)
                if match:
                    result["username"] = match.group(1)
    
    # Extract search hints from signal content
    if signal.content:
        hints = _extract_search_hints(signal.content, source)
        result["search_hints"].extend(hints)
    
    if signal.title:
        hints = _extract_search_hints(signal.title, source)
        result["search_hints"].extend(hints)
    
    # Deduplicate hints
    result["search_hints"] = list(set(result["search_hints"]))
    
    return result


def _extract_search_hints(text: str, source: str) -> List[str]:
    """Extract potential search hints from text content."""
    hints = []
    
    # Common patterns for company mentions
    company_patterns = [
        r"(?:I work at|working at|I'm at|at)\s+([A-Z][A-Za-z0-9]+(?:\s+[A-Z][A-Za-z0-9]+)?)",
        r"(?:our company|my company)\s+([A-Z][A-Za-z0-9]+)",
        r"(?:CEO|CTO|CFO|VP|Director|Manager)\s+(?:at|of)\s+([A-Z][A-Za-z0-9]+)",
    ]
    
    for pattern in company_patterns:
        matches = re.findall(pattern, text)
        hints.extend(matches)
    
    # Title patterns
    title_patterns = [
        r"(?:I'm a|I am a|I'm the|I am the)\s+([\w\s]+?)(?:\s+at|\.|,|$)",
        r"(?:as a|as the)\s+([\w\s]+?)(?:\s+at|\.|,|$)",
    ]
    
    for pattern in title_patterns:
        matches = re.findall(pattern, text, re.IGNORECASE)
        hints.extend(matches)
    
    return hints


# =============================================================================
# LINKEDIN PROFILE SEARCH
# =============================================================================

async def search_linkedin_profile(
    author_info: Dict[str, Any],
    use_browser: bool = True,
) -> Optional[Dict[str, Any]]:
    """
    Search for a LinkedIn profile based on author information.
    
    Uses browser agent to:
    1. Search LinkedIn for the username/name
    2. Extract profile data (title, company, etc.)
    
    Returns enrichment data dict or None if not found.
    """
    if not author_info.get("has_author"):
        return None
    
    # If already LinkedIn, just fetch the profile
    if author_info["platform"] == SignalSource.LINKEDIN.value and author_info["profile_url"]:
        return await _fetch_linkedin_profile(author_info["profile_url"], use_browser)
    
    # Search strategies for this platform
    strategies = LINKEDIN_SEARCH_STRATEGIES.get(
        author_info["platform"],
        ["search_by_username"]
    )
    
    for strategy in strategies:
        result = await _execute_search_strategy(strategy, author_info, use_browser)
        if result:
            return result
    
    return None


async def _fetch_linkedin_profile(profile_url: str, use_browser: bool) -> Optional[Dict[str, Any]]:
    """Fetch LinkedIn profile data directly."""
    if not use_browser:
        return {"linkedin_url": profile_url, "source": "direct"}
    
    from app.services.growth_worker import execute_growth_browser_task, parse_browser_result
    
    prompt = f"""You are extracting profile information from a LinkedIn page.

<task>
Go to {profile_url} and extract the following information:
</task>

<instructions>
1. Navigate to the LinkedIn profile URL
2. Extract:
   - Full name
   - Current job title
   - Current company name
   - Location
   - About/summary section (first 500 chars)
   - Number of connections (if visible)
   - Recent activity topics
3. Return structured JSON
</instructions>

<output_format>
Return JSON:
{{
  "name": "John Smith",
  "title": "CFO",
  "company": "Acme Corp",
  "location": "San Francisco, CA",
  "about": "Finance leader with 15 years...",
  "connections": "500+",
  "linkedin_url": "{profile_url}",
  "recent_topics": ["finance automation", "month-end close"]
}}
</output_format>
"""
    
    try:
        result = await execute_growth_browser_task(
            prompt=prompt,
            task_name="fetch_linkedin_profile",
            platform="linkedin",
            use_auth=True,
        )
        parsed = parse_browser_result(result)
        if isinstance(parsed, dict) and "name" in parsed:
            parsed["source"] = "browser_fetch"
            return parsed
    except Exception as e:
        logger.error(f"Failed to fetch LinkedIn profile: {e}")
    
    return None


async def _execute_search_strategy(
    strategy: str,
    author_info: Dict[str, Any],
    use_browser: bool,
) -> Optional[Dict[str, Any]]:
    """Execute a specific LinkedIn search strategy."""
    if not use_browser:
        return None
    
    from app.services.growth_worker import execute_growth_browser_task, parse_browser_result
    
    username = author_info.get("username", "")
    hints = author_info.get("search_hints", [])
    platform = author_info.get("platform", "")
    
    # Build search query based on strategy
    if strategy == "search_by_username":
        search_query = username
    elif strategy == "search_by_display_name":
        search_query = author_info.get("display_name", username)
    elif strategy == "search_by_content_context" and hints:
        search_query = f"{username} {' '.join(hints[:2])}"
    else:
        search_query = username
    
    if not search_query:
        return None
    
    prompt = f"""You are searching LinkedIn for a person's profile.

<task>
Find the LinkedIn profile for someone with username "{username}" from {platform}.
Search query: "{search_query}"
</task>

<context>
Additional hints that might help identify them:
{json.dumps(hints[:5]) if hints else "None available"}
</context>

<instructions>
1. Go to https://www.linkedin.com/search/results/people/?keywords={search_query.replace(' ', '%20')}
2. Look at the search results
3. Find the most likely match based on:
   - Username similarity
   - Context hints (company, title)
   - Profile activity alignment
4. If a good match is found, click to view their profile
5. Extract their profile information
6. If no good match, return empty result
</instructions>

<output_format>
If found, return JSON:
{{
  "found": true,
  "confidence": 0.85,
  "name": "John Smith",
  "title": "CFO",
  "company": "Acme Corp",
  "location": "San Francisco, CA",
  "linkedin_url": "https://www.linkedin.com/in/johnsmith",
  "match_reason": "Username matches and works in finance"
}}

If not found:
{{
  "found": false,
  "reason": "No matching profiles found"
}}
</output_format>
"""
    
    try:
        result = await execute_growth_browser_task(
            prompt=prompt,
            task_name="search_linkedin_profile",
            platform="linkedin",
            use_auth=True,
        )
        parsed = parse_browser_result(result)
        
        if isinstance(parsed, dict) and parsed.get("found"):
            parsed["source"] = f"search_{strategy}"
            parsed["original_platform"] = platform
            parsed["original_username"] = username
            return parsed
            
    except Exception as e:
        logger.error(f"LinkedIn search strategy {strategy} failed: {e}")
    
    return None


# =============================================================================
# LEAD CREATION & ICP SCORING
# =============================================================================

async def create_lead_from_signal(
    session: AsyncSession,
    signal: DemandSignal,
    enrichment_data: Dict[str, Any],
) -> GrowthLead:
    """
    Create a new lead from a signal with enrichment data.
    Also performs ICP scoring.
    """
    # Extract fields from enrichment
    lead = GrowthLead(
        business_profile_id=signal.business_profile_id,
        name=enrichment_data.get("name"),
        linkedin_url=enrichment_data.get("linkedin_url"),
        company_name=enrichment_data.get("company"),
        job_title=enrichment_data.get("title"),
        enrichment_data={
            "linkedin": enrichment_data,
            "source_signal": {
                "id": str(signal.id),
                "source": signal.source,
                "author": signal.author,
                "pain_points": signal.pain_points,
                "buying_triggers": signal.buying_triggers,
            },
        },
        enrichment_status="completed",
        enriched_at=datetime.utcnow(),
        stage=PipelineStage.QUALIFIED.value,
        tags=["auto-converted", f"from-{signal.source}"],
        notes=f"Auto-converted from {signal.source} signal. Original post: {signal.title or 'Untitled'}",
    )
    
    # Score against ICPs
    icp_score, icp_id, match_reasons = await score_lead_against_icps(session, lead, signal)
    lead.icp_id = icp_id
    lead.icp_score = icp_score
    lead.icp_match_reasons = match_reasons
    
    # Add activity log entry
    lead.activity_log = [{
        "action": "auto_created",
        "timestamp": datetime.utcnow().isoformat(),
        "by": "system",
        "notes": f"Auto-converted from signal {signal.id}",
    }]
    
    session.add(lead)
    await session.flush()
    
    # Link signal to lead
    signal.lead_id = lead.id
    signal.stage = PipelineStage.QUALIFIED.value
    
    return lead


async def score_lead_against_icps(
    session: AsyncSession,
    lead: GrowthLead,
    signal: DemandSignal,
) -> Tuple[float, Optional[UUID], List[str]]:
    """
    Score a lead against all active ICPs.
    
    Returns: (best_score, best_icp_id, match_reasons)
    """
    # Get active ICPs
    result = await session.execute(
        select(GrowthICP).where(GrowthICP.is_active == True)
    )
    icps = result.scalars().all()
    
    if not icps:
        return 0.0, None, []
    
    best_score = 0.0
    best_icp_id = None
    best_reasons = []
    
    for icp in icps:
        score, reasons = _calculate_icp_score(lead, signal, icp)
        if score > best_score:
            best_score = score
            best_icp_id = icp.id
            best_reasons = reasons
    
    return best_score, best_icp_id, best_reasons


def _calculate_icp_score(
    lead: GrowthLead,
    signal: DemandSignal,
    icp: GrowthICP,
) -> Tuple[float, List[str]]:
    """Calculate how well a lead matches an ICP."""
    score = 0.0
    reasons = []
    max_score = 100.0
    
    weights = icp.scoring_weights or {
        "title": 25,
        "industry": 20,
        "company_size": 15,
        "tech_stack": 15,
        "trigger_signals": 15,
        "region": 10,
    }
    
    # Title match
    if lead.job_title and icp.titles:
        title_lower = lead.job_title.lower()
        for icp_title in icp.titles:
            if icp_title.lower() in title_lower or title_lower in icp_title.lower():
                score += weights.get("title", 25)
                reasons.append(f"Title matches: {lead.job_title}")
                break
    
    # Industry match (from enrichment or signal context)
    enrichment = lead.enrichment_data or {}
    linkedin_data = enrichment.get("linkedin", {})
    
    if icp.industries:
        # Check company name against industries
        company = lead.company_name or ""
        for industry in icp.industries:
            if industry.lower() in company.lower():
                score += weights.get("industry", 20)
                reasons.append(f"Industry match: {industry}")
                break
    
    # Trigger signals match
    if signal.pain_points and icp.trigger_signals:
        pain_points_text = " ".join(signal.pain_points).lower()
        for trigger in icp.trigger_signals:
            if trigger.lower() in pain_points_text:
                score += weights.get("trigger_signals", 15) / len(icp.trigger_signals)
                reasons.append(f"Trigger signal: {trigger}")
    
    if signal.buying_triggers and icp.trigger_signals:
        buying_text = " ".join(signal.buying_triggers).lower()
        for trigger in icp.trigger_signals:
            if trigger.lower() in buying_text:
                score += weights.get("trigger_signals", 15) / len(icp.trigger_signals)
                reasons.append(f"Buying trigger: {trigger}")
    
    # Ensure score doesn't exceed max
    score = min(score, max_score)
    
    return score, reasons


# =============================================================================
# MAIN CONVERSION FLOW
# =============================================================================

async def auto_convert_signal_to_lead(
    signal_id: UUID,
    use_browser: bool = True,
) -> Dict[str, Any]:
    """
    Main entry point for auto-converting a signal to a lead.
    
    Steps:
    1. Extract author info from signal
    2. Search for LinkedIn profile
    3. Create enriched lead
    4. Score against ICPs
    5. Return result
    """
    async with get_async_session() as session:
        # Create trace for signal conversion
        trace = ChatTraceLogger(
            session,
            context_type=GROWTH_SIGNAL_CONTEXT,
            prompt_key="signal_to_lead",
        )
        
        try:
            await trace.start()
            
            # Get signal
            result = await session.execute(
                select(DemandSignal).where(DemandSignal.id == signal_id)
            )
            signal = result.scalar_one_or_none()
            
            if not signal:
                await trace.log_error("Signal not found", {"signal_id": str(signal_id)})
                await trace.complete(success=False, error="Signal not found")
                return {"success": False, "error": "Signal not found"}
            
            trace.set_title(f"Convert Signal: {signal.title[:30] if signal.title else str(signal_id)[:8]}...")
            await trace.log_info("Starting signal-to-lead conversion", {
                "signal_id": str(signal_id),
                "source": signal.source,
                "author": signal.author,
                "title": signal.title[:100] if signal.title else None,
            })
            
            # Check if already converted
            if signal.lead_id:
                await trace.log_warning("Signal already converted", {"lead_id": str(signal.lead_id)})
                await trace.complete(success=True)
                return {
                    "success": False,
                    "error": "Signal already converted to lead",
                    "lead_id": str(signal.lead_id),
                }
            
            # Extract author info
            author_info = extract_author_info(signal)
            
            if not author_info["has_author"]:
                await trace.log_warning("No author information found", {"signal_id": str(signal.id)})
                await trace.complete(success=False, error="No author info")
                return {
                    "success": False,
                    "error": "No author information found in signal",
                    "signal_id": str(signal.id),
                }
            
            logger.info(f"Extracted author info: {author_info}")
            await trace.log_info("Extracted author info", {
                "username": author_info.get("username"),
                "platform": author_info.get("platform"),
                "has_profile_url": bool(author_info.get("profile_url")),
                "search_hints": author_info.get("search_hints", [])[:3],
            })
            
            # Search LinkedIn
            await trace.log_info("Searching LinkedIn for profile", {"use_browser": use_browser})
            enrichment_data = await search_linkedin_profile(author_info, use_browser)
            
            if not enrichment_data or not enrichment_data.get("found", True):
                # Create lead with partial info
                await trace.log_warning("LinkedIn profile not found, using partial info")
                enrichment_data = {
                    "name": author_info.get("username"),
                    "source": "partial",
                    "original_platform": author_info["platform"],
                    "original_username": author_info["username"],
                    "profile_url": author_info.get("profile_url"),
                }
            else:
                await trace.log_info("LinkedIn profile found", {
                    "name": enrichment_data.get("name"),
                    "company": enrichment_data.get("company"),
                    "title": enrichment_data.get("title"),
                    "confidence": enrichment_data.get("confidence"),
                })
            
            # Create lead
            lead = await create_lead_from_signal(session, signal, enrichment_data)
            await session.commit()
            
            logger.info(f"Created lead {lead.id} from signal {signal.id}")
            await trace.log_info("Lead created successfully", {
                "lead_id": str(lead.id),
                "signal_id": str(signal.id),
                "icp_score": lead.icp_score,
                "icp_id": str(lead.icp_id) if lead.icp_id else None,
                "stage": lead.stage,
            })
            await trace.complete(success=True)
            
            return {
                "success": True,
                "lead_id": str(lead.id),
                "signal_id": str(signal.id),
                "enrichment_source": enrichment_data.get("source", "unknown"),
                "icp_score": lead.icp_score,
                "icp_id": str(lead.icp_id) if lead.icp_id else None,
            }
            
        except Exception as e:
            logger.error(f"Auto-convert failed: {e}")
            await trace.log_error(f"Auto-convert failed: {e}")
            await trace.complete(success=False, error=str(e))
            await session.rollback()
            return {"success": False, "error": str(e)}


async def batch_convert_signals(
    min_urgency_score: float = 0.7,
    limit: int = 10,
) -> Dict[str, Any]:
    """
    Batch convert high-intent signals to leads.
    
    Finds signals with:
    - High urgency score
    - Author information
    - Not yet converted
    """
    async with get_async_session() as session:
        # Create trace for batch conversion
        trace = ChatTraceLogger(
            session,
            context_type=GROWTH_SIGNAL_CONTEXT,
            prompt_key="batch_signal_convert",
        )
        
        try:
            await trace.start()
            trace.set_title(f"Batch Convert Signals (min_urgency: {min_urgency_score})")
            
            # Find eligible signals
            result = await session.execute(
                select(DemandSignal)
                .where(
                    and_(
                        DemandSignal.lead_id == None,
                        DemandSignal.dismissed == False,
                        DemandSignal.urgency_score >= min_urgency_score,
                        DemandSignal.author != None,
                    )
                )
                .order_by(DemandSignal.urgency_score.desc())
                .limit(limit)
            )
            signals = result.scalars().all()
            
            await trace.log_info(f"Found {len(signals)} eligible signals", {
                "min_urgency_score": min_urgency_score,
                "limit": limit,
                "signal_count": len(signals),
            })
            
            if not signals:
                await trace.log_info("No eligible signals found")
                await trace.complete(success=True)
                return {
                    "success": True,
                    "message": "No eligible signals found",
                    "converted": 0,
                }
            
            converted = []
            failed = []
            
            for signal in signals:
                result = await auto_convert_signal_to_lead(signal.id)
                if result["success"]:
                    converted.append(result)
                else:
                    failed.append(result)
            
            await trace.log_info(f"Batch conversion completed", {
                "converted_count": len(converted),
                "failed_count": len(failed),
                "converted_lead_ids": [r.get("lead_id") for r in converted],
            })
            await trace.complete(success=True)
            
            return {
                "success": True,
                "converted": len(converted),
                "failed": len(failed),
                "results": converted,
                "errors": failed,
            }
            
        except Exception as e:
            logger.error(f"Batch conversion failed: {e}")
            await trace.log_error(f"Batch conversion failed: {e}")
            await trace.complete(success=False, error=str(e))
            return {"success": False, "error": str(e)}
