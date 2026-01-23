import logging
import httpx
from typing import Dict, Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.growth import GrowthExperiment
from app.services.growth_worker import execute_growth_browser_task, parse_browser_result

logger = logging.getLogger(__name__)


async def run_platform_scan(
    db: AsyncSession,
    experiment: GrowthExperiment,
) -> Dict[str, Any]:
    config = experiment.config or {}
    platforms = config.get("platforms", [])
    if not platforms:
        return config

    service_url = settings.AGENT_BROWSER_SERVICE_URL or settings.GROWTH_BROWSER_SERVICE_URL
    if not service_url:
        logger.warning("Platform scan skipped: no browser service URL")
        return config

    health_url = f"{service_url.rstrip('/')}/health"
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(health_url)
            if response.status_code != 200:
                logger.warning("Platform scan skipped: browser service unhealthy")
                return config
    except httpx.RequestError as exc:
        logger.warning("Platform scan skipped: browser service unreachable", extra={"error": str(exc)})
        return config

    prompt_lines = [
        "You are a market research agent.",
        "Scan each platform and summarize audience roles and themes.",
        "Return JSON with keys: platforms (object), summary.",
        "Each platform: {roles: [..], themes: [..], sample_size: number}.",
        f"Platforms: {', '.join(platforms)}",
    ]
    prompt = "\n".join(prompt_lines)

    result = await execute_growth_browser_task(
        prompt=prompt,
        task_name=f"platform-scan-{experiment.id}",
        platform=None,
        use_auth=False,
        record_session=False,
        service_url=settings.AGENT_BROWSER_SERVICE_URL or settings.GROWTH_BROWSER_SERVICE_URL,
    )
    parsed = parse_browser_result(result)
    if "error" in parsed:
        logger.warning("Platform scan failed", extra={"error": parsed.get("message")})
        return config

    summary = parsed.get("output") if isinstance(parsed, dict) else parsed
    config["platform_scan_snapshot"] = {
        "source": "browser",
        "summary": summary,
    }
    experiment.config = config
    await db.commit()
    return config
