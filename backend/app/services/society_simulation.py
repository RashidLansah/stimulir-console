import logging
import math
import random
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.growth import GrowthLead, GrowthPersona

logger = logging.getLogger(__name__)


def build_society_snapshot(
    *,
    experiment,
    personas: List[GrowthPersona],
    aggregate: Dict[str, Any],
) -> Dict[str, Any]:
    config = experiment.config or {}
    platform_weights = config.get("platform_weights") or {}
    platforms = config.get("platforms") or []

    if not platform_weights and platforms:
        equal_weight = 1 / max(len(platforms), 1)
        platform_weights = {platform: equal_weight for platform in platforms}

    persona_distribution = config.get("persona_distribution")
    if not persona_distribution:
        persona_distribution = _compute_persona_distribution(personas, platform_weights)
        config["persona_distribution"] = persona_distribution
        config["persona_distribution_snapshot"] = {
            "generated_at": datetime.utcnow().isoformat(),
            "source": "signals_and_platform_weights",
        }

    engagement = aggregate.get("engagement_rate", 0.2)
    ignore_rate = aggregate.get("ignore_rate", 0.4)
    partial_rate = max(0.05, 1 - engagement - ignore_rate)
    attention = _normalize_attention({
        "full": engagement,
        "partial": partial_rate,
        "ignore": ignore_rate,
    })

    impact_score = round(
        100 * (
            0.5 * aggregate.get("engagement_rate", 0.2)
            + 0.3 * aggregate.get("click_rate", 0.1)
            + 0.2 * (1 - aggregate.get("ignore_rate", 0.4))
        ),
        1,
    )

    nodes, edges = _build_society_graph(
        persona_distribution=persona_distribution,
        attention=attention,
        seed=str(experiment.id),
        node_count=config.get("society_node_count", 120),
    )

    experiment.config = config

    return {
        "generated_at": datetime.utcnow().isoformat(),
        "platform_weights": platform_weights,
        "platform_scan_snapshot": config.get("platform_scan_snapshot"),
        "persona_distribution": persona_distribution,
        "attention": attention,
        "impact_score": impact_score,
        "nodes": nodes,
        "edges": edges,
    }


async def predict_lead_outcomes(
    db: AsyncSession,
    *,
    aggregate: Dict[str, Any],
    limit: int = 20,
    lookback_days: int = 60,
) -> List[Dict[str, Any]]:
    cutoff = datetime.utcnow() - timedelta(days=lookback_days)
    result = await db.execute(
        select(GrowthLead)
        .where(GrowthLead.created_at >= cutoff)
        .order_by(GrowthLead.created_at.desc())
        .limit(limit)
    )
    leads = result.scalars().all()

    engagement = aggregate.get("engagement_rate", 0.2)
    click_rate = aggregate.get("click_rate", 0.1)

    outcomes = []
    for lead in leads:
        icp_score = (lead.icp_score or 0) / 100
        base = 0.15 + (0.6 * icp_score) + (0.25 * engagement)
        reply = min(0.9, base + (0.15 * click_rate))
        conversion = min(0.85, base + (0.05 * engagement))
        outcomes.append({
            "lead_id": str(lead.id),
            "lead_name": lead.name or lead.email or "Unknown",
            "company": lead.company_name or lead.company_domain or "Unknown",
            "reply_probability": round(reply, 3),
            "conversion_probability": round(conversion, 3),
            "confidence": round(min(0.95, 0.4 + icp_score), 3),
        })

    return outcomes


def _compute_persona_distribution(
    personas: List[GrowthPersona],
    platform_weights: Dict[str, float],
) -> Dict[str, float]:
    if not personas:
        return {}

    if not platform_weights:
        return _normalize_distribution({persona.persona_type: 1 for persona in personas})

    scores: Dict[str, float] = {}
    for persona in personas:
        activity = persona.platform_activity_levels or {}
        score = 0.0
        for platform, weight in platform_weights.items():
            score += weight * activity.get(platform, 0.5)
        if score <= 0:
            score = 0.1
        scores[persona.persona_type] = scores.get(persona.persona_type, 0.0) + score

    return _normalize_distribution(scores)


def _normalize_distribution(scores: Dict[str, float]) -> Dict[str, float]:
    total = sum(scores.values())
    if total <= 0:
        return {key: 0 for key in scores}
    return {key: round(value / total, 4) for key, value in scores.items()}


def _normalize_attention(values: Dict[str, float]) -> Dict[str, float]:
    total = sum(values.values())
    if total <= 0:
        return {key: 0 for key in values}
    return {key: round(value / total, 3) for key, value in values.items()}


def _build_society_graph(
    *,
    persona_distribution: Dict[str, float],
    attention: Dict[str, float],
    seed: str,
    node_count: int,
) -> tuple[list[Dict[str, Any]], list[Dict[str, Any]]]:
    rng = random.Random(seed)

    persona_types = list(persona_distribution.keys()) or ["general"]
    persona_weights = list(persona_distribution.values()) or [1.0]

    attention_states = list(attention.keys())
    attention_weights = list(attention.values())

    nodes = []
    for idx in range(node_count):
        angle = (2 * math.pi * idx) / max(node_count, 1)
        radius = 35 + rng.uniform(-10, 12)
        x = 50 + (radius * math.cos(angle)) + rng.uniform(-6, 6)
        y = 50 + (radius * math.sin(angle)) + rng.uniform(-6, 6)
        persona_type = rng.choices(persona_types, weights=persona_weights, k=1)[0]
        attention_state = rng.choices(attention_states, weights=attention_weights, k=1)[0]
        nodes.append({
            "id": idx,
            "x": round(x, 2),
            "y": round(y, 2),
            "size": round(rng.uniform(1.8, 3.8), 2),
            "persona_type": persona_type,
            "attention_state": attention_state,
        })

    edge_count = max(120, node_count * 2)
    edges = []
    for _ in range(edge_count):
        source = rng.randrange(0, node_count)
        target = rng.randrange(0, node_count)
        if source == target:
            continue
        edges.append({
            "source": source,
            "target": target,
            "weight": round(rng.uniform(0.2, 0.8), 2),
        })

    return nodes, edges
