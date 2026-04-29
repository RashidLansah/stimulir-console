"""Adaptive execution pack builder.

This service compiles tenant-scoped telemetry into deterministic
internalization drafts that can later be promoted into adapter jobs.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Iterable
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.daily_memory import BusinessPattern, PatternObservation
from app.models.skill_execution import SkillExecution
from app.models.task import BusinessProfile
from app.services.adapter_control_plane import (
    InternalizationPackDraft,
    SCOPE_BUSINESS_PATTERN,
    SCOPE_SKILL_ADAPTATION,
)
from app.services.skill_feedback import compute_skill_metrics

logger = logging.getLogger(__name__)


async def build_internalization_pack_draft(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    scope_type: str,
    base_model_id: str,
    scope_key: str | None = None,
    base_skill_id: str | None = None,
    base_skill_version: str | None = None,
    created_by: UUID | None = None,
    limit: int = 25,
) -> InternalizationPackDraft:
    """Dispatch to the relevant pack builder.

    The caller chooses the scope type explicitly. There is no implicit fallback
    to a different scope or a different source family.
    """

    if scope_type == SCOPE_BUSINESS_PATTERN:
        return await build_business_pattern_pack_draft(
            db,
            business_profile_id=business_profile_id,
            base_model_id=base_model_id,
            scope_key=scope_key,
            base_skill_id=base_skill_id,
            base_skill_version=base_skill_version,
            created_by=created_by,
            limit=limit,
        )
    if scope_type == SCOPE_SKILL_ADAPTATION:
        if not base_skill_id:
            raise ValueError("skill adaptation packs require base_skill_id")
        return await build_skill_adaptation_pack_draft(
            db,
            business_profile_id=business_profile_id,
            skill_id=base_skill_id,
            base_model_id=base_model_id,
            scope_key=scope_key,
            skill_version=base_skill_version,
            created_by=created_by,
            limit=limit,
        )
    raise ValueError(f"unsupported internalization scope_type: {scope_type}")


async def build_business_pattern_pack_draft(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    base_model_id: str,
    scope_key: str | None = None,
    base_skill_id: str | None = None,
    base_skill_version: str | None = None,
    created_by: UUID | None = None,
    limit: int = 25,
) -> InternalizationPackDraft:
    profile = await _load_business_profile(db, business_profile_id=business_profile_id)
    patterns = await _load_business_patterns(db, business_profile_id=business_profile_id, limit=limit)
    observations = await _load_pattern_observations(
        db,
        business_profile_id=business_profile_id,
        pattern_ids=[pattern.id for pattern in patterns],
        limit=max(limit * 2, 25),
    )

    if not patterns and not observations:
        raise ValueError("no business patterns available for internalization")

    scope_key = _normalize_scope_key(scope_key, fallback=str(business_profile_id))
    source_refs = _build_business_pattern_source_refs(patterns, observations)
    compiled_input = {
        "business_profile": _business_profile_payload(profile),
        "scope": {
            "scope_type": SCOPE_BUSINESS_PATTERN,
            "scope_key": scope_key,
            "base_model_id": base_model_id,
            "base_skill_id": base_skill_id,
            "base_skill_version": base_skill_version,
        },
        "patterns": [_business_pattern_payload(pattern) for pattern in patterns],
        "observations": [_pattern_observation_payload(observation) for observation in observations],
        "summary": _summarize_business_patterns(profile, patterns, observations),
    }

    return InternalizationPackDraft(
        business_profile_id=business_profile_id,
        scope_type=SCOPE_BUSINESS_PATTERN,
        scope_key=scope_key,
        base_model_id=base_model_id,
        title=f"{profile.name} business pattern pack",
        summary=_summarize_business_patterns(profile, patterns, observations),
        source_kind="business_pattern_aggregate",
        source_refs=source_refs,
        compiled_input=compiled_input,
        base_skill_id=base_skill_id,
        base_skill_version=base_skill_version,
        quality_score=_average_pattern_confidence(patterns),
        created_by=created_by,
        status="draft",
        promotion_reason="compiled from active business patterns and observations",
        pack_version=await _next_pack_version(
            db,
            business_profile_id=business_profile_id,
            scope_type=SCOPE_BUSINESS_PATTERN,
            scope_key=scope_key,
        ),
    )


async def build_skill_adaptation_pack_draft(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    skill_id: str,
    base_model_id: str,
    scope_key: str | None = None,
    skill_version: str | None = None,
    created_by: UUID | None = None,
    since_days: int = 30,
    limit: int = 50,
) -> InternalizationPackDraft:
    profile = await _load_business_profile(db, business_profile_id=business_profile_id)
    metrics = await compute_skill_metrics(
        db,
        skill_id=skill_id,
        business_profile_id=business_profile_id,
        since_days=since_days,
    )
    executions = await _load_skill_executions(
        db,
        business_profile_id=business_profile_id,
        skill_id=skill_id,
        skill_version=skill_version,
        limit=limit,
        since_days=since_days,
    )
    if not executions:
        raise ValueError("no skill executions available for internalization")

    scope_key = _normalize_scope_key(scope_key, fallback=_default_skill_scope_key(skill_id, skill_version))
    source_refs = _build_skill_execution_source_refs(executions)
    metric_row = metrics.get(skill_id, {})
    compiled_input = {
        "business_profile": _business_profile_payload(profile),
        "scope": {
            "scope_type": SCOPE_SKILL_ADAPTATION,
            "scope_key": scope_key,
            "base_model_id": base_model_id,
            "skill_id": skill_id,
            "skill_version": skill_version,
            "since_days": since_days,
        },
        "metrics": metric_row,
        "skill_executions": [_skill_execution_payload(execution) for execution in executions],
        "summary": _summarize_skill_executions(skill_id, metric_row, executions),
    }

    return InternalizationPackDraft(
        business_profile_id=business_profile_id,
        scope_type=SCOPE_SKILL_ADAPTATION,
        scope_key=scope_key,
        base_model_id=base_model_id,
        title=f"{skill_id} skill adaptation pack",
        summary=_summarize_skill_executions(skill_id, metric_row, executions),
        source_kind="skill_reflection_aggregate",
        source_refs=source_refs,
        compiled_input=compiled_input,
        base_skill_id=skill_id,
        base_skill_version=skill_version,
        quality_score=_skill_quality_score(metric_row),
        created_by=created_by,
        status="draft",
        promotion_reason="compiled from recent skill executions and reflection metrics",
        pack_version=await _next_pack_version(
            db,
            business_profile_id=business_profile_id,
            scope_type=SCOPE_SKILL_ADAPTATION,
            scope_key=scope_key,
        ),
    )


async def _load_business_profile(db: AsyncSession, *, business_profile_id: UUID) -> BusinessProfile:
    result = await db.execute(
        select(BusinessProfile).where(BusinessProfile.id == business_profile_id)
    )
    profile = result.scalar_one_or_none()
    if not profile:
        raise ValueError(f"unknown business_profile_id: {business_profile_id}")
    return profile


async def _load_business_patterns(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    limit: int,
) -> list[BusinessPattern]:
    result = await db.execute(
        select(BusinessPattern)
        .where(
            BusinessPattern.business_profile_id == business_profile_id,
            BusinessPattern.active.is_(True),
        )
        .order_by(
            BusinessPattern.confidence.desc(),
            BusinessPattern.last_observed_at.desc().nullslast(),
            BusinessPattern.updated_at.desc(),
        )
        .limit(limit)
    )
    return list(result.scalars().all())


async def _load_pattern_observations(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    pattern_ids: list[UUID],
    limit: int,
) -> list[PatternObservation]:
    if not pattern_ids:
        return []
    result = await db.execute(
        select(PatternObservation)
        .join(BusinessPattern, PatternObservation.pattern_id == BusinessPattern.id)
        .where(
            BusinessPattern.business_profile_id == business_profile_id,
            PatternObservation.pattern_id.in_(pattern_ids),
        )
        .order_by(PatternObservation.observed_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def _load_skill_executions(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    skill_id: str,
    skill_version: str | None,
    limit: int,
    since_days: int,
) -> list[SkillExecution]:
    cutoff = datetime.utcnow() - timedelta(days=max(since_days, 1))
    query = select(SkillExecution).where(
        SkillExecution.business_profile_id == business_profile_id,
        SkillExecution.skill_id == skill_id,
        SkillExecution.created_at >= cutoff,
        SkillExecution.outcome != "pending",
    )
    if skill_version:
        query = query.where(SkillExecution.skill_version == skill_version)
    result = await db.execute(
        query.order_by(
            SkillExecution.created_at.desc(),
            SkillExecution.updated_at.desc(),
        ).limit(limit)
    )
    return list(result.scalars().all())


async def _next_pack_version(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    scope_type: str,
    scope_key: str,
) -> int:
    from app.models.adaptive_execution import InternalizationPack

    result = await db.execute(
        select(func.coalesce(func.max(InternalizationPack.pack_version), 0)).where(
            InternalizationPack.business_profile_id == business_profile_id,
            InternalizationPack.scope_type == scope_type,
            InternalizationPack.scope_key == scope_key,
        )
    )
    return int(result.scalar_one() or 0) + 1


def _normalize_scope_key(scope_key: str | None, *, fallback: str) -> str:
    value = (scope_key or fallback).strip()
    if not value:
        raise ValueError("scope_key may not be empty")
    return value


def _default_skill_scope_key(skill_id: str, skill_version: str | None) -> str:
    skill = str(skill_id or "").strip()
    version = str(skill_version or "").strip()
    if not skill:
        raise ValueError("skill_id may not be empty")
    return f"{skill}@{version}" if version else skill


def _business_profile_payload(profile: BusinessProfile) -> dict[str, Any]:
    return {
        "id": str(profile.id),
        "name": profile.name,
        "industry": profile.industry,
        "metadata": profile.metadata_ or {},
        "vendor_patterns": profile.vendor_patterns or {},
        "approval_workflows": profile.approval_workflows or {},
        "entity_mappings": profile.entity_mappings or {},
        "context_patterns": profile.context_patterns or {},
        "version": profile.version,
    }


def _business_pattern_payload(pattern: BusinessPattern) -> dict[str, Any]:
    return {
        "id": str(pattern.id),
        "business_profile_id": str(pattern.business_profile_id),
        "pattern_type": pattern.pattern_type,
        "pattern_key": pattern.pattern_key,
        "confidence": float(pattern.confidence or 0.0),
        "summary": pattern.summary,
        "active": bool(pattern.active),
        "evidence_count": int(pattern.evidence_count or 0),
        "last_observed_at": pattern.last_observed_at.isoformat() if pattern.last_observed_at else None,
        "payload": pattern.payload or {},
    }


def _pattern_observation_payload(observation: PatternObservation) -> dict[str, Any]:
    return {
        "id": str(observation.id),
        "pattern_id": str(observation.pattern_id),
        "source_kind": observation.source_kind,
        "source_id": observation.source_id,
        "weight": float(observation.weight) if observation.weight is not None else None,
        "observed_at": observation.observed_at.isoformat() if observation.observed_at else None,
        "payload": observation.payload or {},
    }


def _skill_execution_payload(execution: SkillExecution) -> dict[str, Any]:
    return {
        "id": str(execution.id),
        "business_profile_id": str(execution.business_profile_id),
        "skill_id": execution.skill_id,
        "skill_version": execution.skill_version,
        "match_tier": execution.match_tier,
        "match_score": execution.match_score,
        "ops_domain": execution.ops_domain,
        "outcome": execution.outcome,
        "reflection_status": execution.reflection_status,
        "user_corrected": bool(execution.user_corrected),
        "correction_diff": execution.correction_diff or {},
        "execution_time_ms": execution.execution_time_ms,
        "reflection_result": execution.reflection_result or {},
        "created_at": execution.created_at.isoformat() if execution.created_at else None,
    }


def _build_business_pattern_source_refs(
    patterns: Iterable[BusinessPattern],
    observations: Iterable[PatternObservation],
) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    for pattern in patterns:
        refs.append(
            {
                "source_type": "business_pattern",
                "source_id": str(pattern.id),
                "role": "pattern",
                "weight": float(pattern.confidence or 0.0),
                "metadata": _business_pattern_payload(pattern),
            }
        )
    for observation in observations:
        refs.append(
            {
                "source_type": "pattern_observation",
                "source_id": str(observation.id),
                "role": "observation",
                "weight": float(observation.weight) if observation.weight is not None else None,
                "metadata": _pattern_observation_payload(observation),
            }
        )
    return refs


def _build_skill_execution_source_refs(
    executions: Iterable[SkillExecution],
) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    for execution in executions:
        refs.append(
            {
                "source_type": "skill_execution",
                "source_id": str(execution.id),
                "role": "execution",
                "weight": _execution_weight(execution),
                "metadata": _skill_execution_payload(execution),
            }
        )
    return refs


def _execution_weight(execution: SkillExecution) -> float:
    outcome_weight = {
        "completed": 1.0,
        "corrected": 0.8,
        "failed": 0.6,
        "superseded": 0.5,
        "abandoned": 0.3,
        "no_tool_intent": 0.4,
        "dismissed": 0.2,
    }.get(execution.outcome, 0.5)
    if execution.user_corrected:
        outcome_weight = min(outcome_weight + 0.1, 1.0)
    return outcome_weight


def _average_pattern_confidence(patterns: Iterable[BusinessPattern]) -> float | None:
    values = [float(pattern.confidence or 0.0) for pattern in patterns]
    if not values:
        return None
    return sum(values) / len(values)


def _skill_quality_score(metric_row: dict[str, Any]) -> float | None:
    if not metric_row:
        return None
    success_rate = float(metric_row.get("success_rate") or 0.0)
    correction_rate = float(metric_row.get("correction_rate") or 0.0)
    failure_rate = float(metric_row.get("failure_rate") or 0.0)
    return max(0.0, min(1.0, success_rate + (0.5 * correction_rate) - failure_rate))


def _summarize_business_patterns(
    profile: BusinessProfile,
    patterns: list[BusinessPattern],
    observations: list[PatternObservation],
) -> str:
    top_patterns = ", ".join(
        f"{pattern.pattern_type}:{pattern.pattern_key}"
        for pattern in patterns[:5]
    )
    return (
        f"Internalize {len(patterns)} active business patterns and {len(observations)} observations "
        f"for {profile.name or str(profile.id)}"
        + (f" ({top_patterns})" if top_patterns else "")
    )


def _summarize_skill_executions(
    skill_id: str,
    metric_row: dict[str, Any],
    executions: list[SkillExecution],
) -> str:
    total = int(metric_row.get("total") or len(executions))
    success_rate = float(metric_row.get("success_rate") or 0.0)
    correction_rate = float(metric_row.get("correction_rate") or 0.0)
    failure_rate = float(metric_row.get("failure_rate") or 0.0)
    return (
        f"Internalize {total} recent executions for skill {skill_id} "
        f"(success={success_rate:.0%}, correction={correction_rate:.0%}, failure={failure_rate:.0%})"
    )
