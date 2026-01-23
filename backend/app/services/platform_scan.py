import logging
from datetime import datetime, timedelta
from typing import Dict, Any, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.growth import DemandSignal

logger = logging.getLogger(__name__)


async def update_experiment_platform_scan(
    db: AsyncSession,
    experiment,
    lookback_days: int = 30,
) -> Dict[str, Any]:
    config = experiment.config or {}
    platforms = config.get("platforms", [])
    if not platforms:
        return config

    cutoff = datetime.utcnow() - timedelta(days=lookback_days)

    result = await db.execute(
        select(DemandSignal.source, func.count(DemandSignal.id))
        .where(DemandSignal.created_at >= cutoff)
        .where(DemandSignal.source.in_(platforms))
        .group_by(DemandSignal.source)
    )
    counts = {row[0]: row[1] for row in result.fetchall()}
    total = sum(counts.values())
    weights = {platform: (counts.get(platform, 0) / total if total else 0.0) for platform in platforms}

    config["platform_weights"] = weights
    config["platform_scan_snapshot"] = {
        "lookback_days": lookback_days,
        "counts": counts,
        "weights": weights,
        "sampled_at": datetime.utcnow().isoformat(),
        "source": "signals_db",
    }
    experiment.config = config
    await db.commit()
    logger.info("Platform scan snapshot updated", extra={"experiment_id": str(experiment.id)})
    return config
