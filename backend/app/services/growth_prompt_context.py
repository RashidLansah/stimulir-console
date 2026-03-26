"""
Growth domain runtime context augmentation.

Enriches the prompt context dict with live pipeline data (signal/lead counts
by stage, top signal sources) so the LLM can reference real numbers when
responding to growth operators.

Usage:
    from app.services.growth_prompt_context import augment_growth_prompt_context

    ctx = await augment_growth_prompt_context(
        db=db,
        business_profile_id=scope.business_profile_id,
        context=billing_context,
    )
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.models.growth import DemandSignal, GrowthLead, PipelineStage

logger = logging.getLogger(__name__)


async def augment_growth_prompt_context(
    *,
    db: AsyncSession,
    business_profile_id: UUID,
    context: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Enrich the prompt context with live growth pipeline data.

    Queries DemandSignal and GrowthLead tables to produce pipeline-stage
    counts and a concise summary that gets injected into the system prompt
    so the LLM can reference real pipeline numbers.
    """
    ctx: Dict[str, Any] = dict(context or {})

    # -- Signal counts by stage --------------------------------------------------
    try:
        signal_stage_result = await db.execute(
            select(DemandSignal.stage, func.count(DemandSignal.id))
            .where(
                DemandSignal.business_profile_id == business_profile_id,
                DemandSignal.dismissed.is_(False),
            )
            .group_by(DemandSignal.stage)
        )
        signal_stage_counts: Dict[str, int] = {}
        total_signals = 0
        for stage_val, cnt in signal_stage_result.all():
            stage_key = str(stage_val or PipelineStage.SIGNAL.value)
            signal_stage_counts[stage_key] = cnt
            total_signals += cnt

        ctx["growth_signal_counts"] = signal_stage_counts
        ctx["growth_total_signals"] = total_signals
    except Exception as _sig_exc:
        logger.debug("augment_growth_prompt_context: signal counts failed: %s", _sig_exc)

    # -- Lead counts by stage ----------------------------------------------------
    try:
        lead_stage_result = await db.execute(
            select(GrowthLead.stage, func.count(GrowthLead.id))
            .where(GrowthLead.business_profile_id == business_profile_id)
            .group_by(GrowthLead.stage)
        )
        lead_stage_counts: Dict[str, int] = {}
        total_leads = 0
        for stage_val, cnt in lead_stage_result.all():
            stage_key = str(stage_val or PipelineStage.QUALIFIED.value)
            lead_stage_counts[stage_key] = cnt
            total_leads += cnt

        ctx["growth_lead_counts"] = lead_stage_counts
        ctx["growth_total_leads"] = total_leads
    except Exception as _lead_exc:
        logger.debug("augment_growth_prompt_context: lead counts failed: %s", _lead_exc)

    # -- Recent signal sources ---------------------------------------------------
    try:
        source_result = await db.execute(
            select(DemandSignal.source, func.count(DemandSignal.id))
            .where(
                DemandSignal.business_profile_id == business_profile_id,
                DemandSignal.dismissed.is_(False),
            )
            .group_by(DemandSignal.source)
            .order_by(func.count(DemandSignal.id).desc())
            .limit(10)
        )
        source_counts: Dict[str, int] = {
            str(src or "unknown"): cnt for src, cnt in source_result.all()
        }
        ctx["growth_signal_sources"] = source_counts
    except Exception as _src_exc:
        logger.debug("augment_growth_prompt_context: signal sources failed: %s", _src_exc)

    # -- Build a human-readable pipeline summary --------------------------------
    signal_counts = ctx.get("growth_signal_counts") or {}
    lead_counts = ctx.get("growth_lead_counts") or {}
    source_counts_map = ctx.get("growth_signal_sources") or {}

    summary_parts: List[str] = []
    total_sig = ctx.get("growth_total_signals", 0)
    total_ld = ctx.get("growth_total_leads", 0)
    summary_parts.append(f"Signals: {total_sig} total")
    if signal_counts:
        stage_line = ", ".join(f"{k}: {v}" for k, v in sorted(signal_counts.items()))
        summary_parts.append(f"  by stage: {stage_line}")
    summary_parts.append(f"Leads: {total_ld} total")
    if lead_counts:
        stage_line = ", ".join(f"{k}: {v}" for k, v in sorted(lead_counts.items()))
        summary_parts.append(f"  by stage: {stage_line}")
    if source_counts_map:
        top_sources = ", ".join(f"{k} ({v})" for k, v in list(source_counts_map.items())[:5])
        summary_parts.append(f"Top signal sources: {top_sources}")

    ctx["growth_pipeline_summary"] = "\n".join(summary_parts)
    return ctx
