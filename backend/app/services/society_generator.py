import json
import logging
from typing import Dict, Any, List

from app.core.config import settings
from app.models.growth import GrowthArtifact, GrowthPersona, DemandSignal, GrowthLead
from app.services.playbook_generator import call_primary_llm

logger = logging.getLogger(__name__)


def _extract_json(text: str) -> Dict[str, Any]:
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1:
        return {}
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return {}


async def generate_society_profile(
    *,
    name: str,
    description: str,
    hypothesis: str,
    platforms: List[str],
    regions: List[str],
    personas: List[GrowthPersona],
    artifacts: List[GrowthArtifact],
    signals: List[DemandSignal],
    leads: List[GrowthLead],
) -> Dict[str, Any]:
    if not settings.HYBRIE_API_KEY:
        return _fallback_profile(platforms, personas)

    persona_summary = [
        {
            "id": str(p.id),
            "name": p.name,
            "type": p.persona_type,
            "title": p.title,
            "pain_points": p.pain_points,
        }
        for p in personas
    ]
    artifact_summary = [
        {
            "id": str(a.id),
            "name": a.name,
            "type": a.artifact_type,
            "description": a.description,
        }
        for a in artifacts
    ]
    signal_summary = [
        {
            "id": str(s.id),
            "source": s.source,
            "title": s.title,
            "pain_points": s.pain_points,
            "sentiment": s.sentiment,
            "urgency": s.urgency_score,
        }
        for s in signals
    ]
    lead_summary = [
        {
            "id": str(lead.id),
            "name": lead.name,
            "company": lead.company_name or lead.company_domain,
            "title": lead.job_title,
            "icp_score": lead.icp_score,
        }
        for lead in leads
    ]

    system_prompt = (
        "You are an AI market simulator. Produce a society configuration for an experiment. "
        "Return JSON only with keys: persona_distribution, platform_weights, society_node_count. "
        "persona_distribution values must sum to 1.0. platform_weights must sum to 1.0. "
        "Use only persona types and platforms provided."
    )

    user_prompt = json.dumps({
        "experiment": {
            "name": name,
            "description": description,
            "hypothesis": hypothesis,
            "platforms": platforms,
            "regions": regions,
        },
        "personas": persona_summary,
        "artifacts": artifact_summary,
        "signals": signal_summary,
        "leads": lead_summary,
    })

    try:
        response = await call_primary_llm(system_prompt, user_prompt, temperature=0.4)
    except Exception as exc:
        logger.warning("Society profile generation failed", extra={"error": str(exc)})
        return _fallback_profile(platforms, personas)

    payload = response if "raw_content" not in response else _extract_json(response.get("raw_content", ""))
    if not payload:
        return _fallback_profile(platforms, personas)

    return {
        "persona_distribution": payload.get("persona_distribution", {}),
        "platform_weights": payload.get("platform_weights", {}),
        "society_node_count": payload.get("society_node_count", 120),
    }


def _fallback_profile(platforms: List[str], personas: List[GrowthPersona]) -> Dict[str, Any]:
    platform_count = max(len(platforms), 1)
    platform_weights = {platform: round(1 / platform_count, 4) for platform in platforms}

    persona_types = [p.persona_type for p in personas] or ["general"]
    per_type = 1 / max(len(persona_types), 1)
    persona_distribution = {ptype: round(per_type, 4) for ptype in persona_types}

    return {
        "persona_distribution": persona_distribution,
        "platform_weights": platform_weights,
        "society_node_count": 120,
    }
