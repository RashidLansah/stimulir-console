from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List
import uuid

from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.models.adaptive_execution import (
    AdapterGenerationJob,
    AdapterManifest,
    AdapterValidation,
    InternalizationPack,
    RuntimeActivation,
    RuntimeActivationPolicy,
)
from app.models.daily_memory import BusinessPattern, PatternObservation
from app.models.skill_execution import SkillExecution


class AdaptiveExecutionLineageSummaryOut(BaseModel):
    active_patterns: int
    internalization_packs: int
    active_manifests: int
    active_policies: int
    runtime_activations: int
    failed_activations: int


class AdaptiveExecutionLineageNodeOut(BaseModel):
    id: str
    column: str
    kind: str
    label: str
    status: str | None = None
    health: str | None = None
    timestamp: datetime | None = None
    meta: Dict[str, Any] = Field(default_factory=dict)


class AdaptiveExecutionLineageEdgeOut(BaseModel):
    source: str
    target: str
    label: str | None = None


class AdaptiveExecutionLineageEventOut(BaseModel):
    id: str
    kind: str
    title: str
    status: str | None = None
    severity: str | None = None
    timestamp: datetime | None = None
    related_node_id: str | None = None
    duration_ms: int | None = None
    detail: str | None = None


class BusinessAdaptiveExecutionLineageOut(BaseModel):
    business_id: uuid.UUID
    summary: AdaptiveExecutionLineageSummaryOut
    nodes: List[AdaptiveExecutionLineageNodeOut]
    edges: List[AdaptiveExecutionLineageEdgeOut]
    events: List[AdaptiveExecutionLineageEventOut]


def _uuid_or_none(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except Exception:
        return None


def _stable_lineage_node_id(kind: str, value: Any) -> str:
    return f"{kind}:{value}"


def _coerce_source_refs(value: Any) -> List[Dict[str, Any]]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    return []


def _display_adapter_label(
    adapter_id: str | None,
    *,
    scope_type: str | None = None,
    scope_key: str | None = None,
) -> str:
    normalized_scope_key = str(scope_key or "").strip()
    if normalized_scope_key and _uuid_or_none(normalized_scope_key) is None:
        return f"{normalized_scope_key} adapter"

    normalized_scope_type = str(scope_type or "").strip()
    if normalized_scope_type == "business_pattern_pack":
        return "Business pattern adapter"

    normalized_adapter_id = str(adapter_id or "").strip()
    if normalized_adapter_id.startswith("d2l-pack-"):
        return f"adapter-{normalized_adapter_id[len('d2l-pack-'):]}"
    if normalized_adapter_id.startswith("d2l-"):
        return f"adapter-{normalized_adapter_id[len('d2l-'):]}"
    return normalized_adapter_id or "adapter"


def _status_health(status: Any) -> str:
    normalized = str(status or "").strip().lower()
    if normalized in {
        "active",
        "validated",
        "passed",
        "executed",
        "loaded",
        "selected",
        "succeeded",
        "approved",
        "completed",
    }:
        return "ok"
    if normalized in {"failed", "revoked", "rejected", "cancelled", "dismissed"}:
        return "fail"
    if normalized in {"queued", "running", "draft", "compiling", "pending", "paused", "deprecated", "superseded"}:
        return "warn"
    return "neutral"


def _duration_ms(started_at: datetime | None, completed_at: datetime | None) -> int | None:
    if started_at is None or completed_at is None:
        return None
    delta_ms = int((completed_at - started_at).total_seconds() * 1000)
    return max(delta_ms, 0)


async def _count_model_rows(db: AsyncSession, model: Any, *conditions: Any) -> int:
    result = await db.execute(select(func.count()).select_from(model).where(*conditions))
    return int(result.scalar() or 0)


async def build_business_adaptive_execution_lineage(
    db: AsyncSession,
    business_id: uuid.UUID,
) -> BusinessAdaptiveExecutionLineageOut:
    packs = (
        await db.execute(
            select(InternalizationPack)
            .where(InternalizationPack.business_profile_id == business_id)
            .order_by(InternalizationPack.created_at.desc())
            .limit(6)
        )
    ).scalars().all()

    manifests = (
        await db.execute(
            select(AdapterManifest)
            .where(AdapterManifest.business_profile_id == business_id)
            .order_by(AdapterManifest.created_at.desc())
            .limit(6)
        )
    ).scalars().all()

    jobs = (
        await db.execute(
            select(AdapterGenerationJob)
            .where(AdapterGenerationJob.business_profile_id == business_id)
            .order_by(AdapterGenerationJob.created_at.desc())
            .limit(6)
        )
    ).scalars().all()

    policies = (
        await db.execute(
            select(RuntimeActivationPolicy)
            .where(RuntimeActivationPolicy.business_profile_id == business_id)
            .order_by(RuntimeActivationPolicy.updated_at.desc(), RuntimeActivationPolicy.created_at.desc())
            .limit(6)
        )
    ).scalars().all()

    activations = (
        await db.execute(
            select(RuntimeActivation)
            .where(RuntimeActivation.business_profile_id == business_id)
            .order_by(RuntimeActivation.created_at.desc())
            .limit(8)
        )
    ).scalars().all()

    pack_source_refs = [ref for pack in packs for ref in _coerce_source_refs(pack.source_refs)]
    referenced_pattern_ids = {
        pattern_id
        for ref in pack_source_refs
        if ref.get("source_type") == "business_pattern"
        for pattern_id in [_uuid_or_none(ref.get("source_id"))]
        if pattern_id
    }
    referenced_execution_ids = {
        execution_id
        for ref in pack_source_refs
        if ref.get("source_type") == "skill_execution"
        for execution_id in [_uuid_or_none(ref.get("source_id"))]
        if execution_id
    }
    activation_execution_ids = {
        activation.skill_execution_id for activation in activations if activation.skill_execution_id is not None
    }
    execution_ids = referenced_execution_ids | activation_execution_ids

    patterns: List[BusinessPattern] = []
    if referenced_pattern_ids:
        patterns = list(
            (
                await db.execute(
                    select(BusinessPattern)
                    .where(BusinessPattern.business_profile_id == business_id, BusinessPattern.id.in_(referenced_pattern_ids))
                    .order_by(BusinessPattern.confidence.desc(), BusinessPattern.updated_at.desc())
                )
            ).scalars().all()
        )
    if len(patterns) < 6:
        recent_patterns = list(
            (
                await db.execute(
                    select(BusinessPattern)
                    .where(BusinessPattern.business_profile_id == business_id, BusinessPattern.active.is_(True))
                    .order_by(BusinessPattern.confidence.desc(), BusinessPattern.last_observed_at.desc().nullslast())
                    .limit(6)
                )
            ).scalars().all()
        )
        known_pattern_ids = {pattern.id for pattern in patterns}
        patterns.extend([pattern for pattern in recent_patterns if pattern.id not in known_pattern_ids])
        patterns = patterns[:6]

    pattern_ids = [pattern.id for pattern in patterns]
    observations: List[PatternObservation] = []
    if pattern_ids:
        observations = list(
            (
                await db.execute(
                    select(PatternObservation)
                    .where(PatternObservation.pattern_id.in_(pattern_ids))
                    .order_by(PatternObservation.observed_at.desc())
                    .limit(8)
                )
            ).scalars().all()
        )

    executions: List[SkillExecution] = []
    if execution_ids:
        executions = list(
            (
                await db.execute(
                    select(SkillExecution)
                    .where(
                        SkillExecution.business_profile_id == business_id,
                        SkillExecution.id.in_(execution_ids),
                    )
                    .order_by(SkillExecution.created_at.desc())
                )
            ).scalars().all()
        )

    manifest_ids = [manifest.id for manifest in manifests]
    validations: List[AdapterValidation] = []
    if manifest_ids:
        validations = list(
            (
                await db.execute(
                    select(AdapterValidation)
                    .where(AdapterValidation.adapter_manifest_id.in_(manifest_ids))
                    .order_by(AdapterValidation.created_at.desc())
                    .limit(8)
                )
            ).scalars().all()
        )

    nodes: List[AdaptiveExecutionLineageNodeOut] = []
    edges: List[AdaptiveExecutionLineageEdgeOut] = []
    events: List[AdaptiveExecutionLineageEventOut] = []

    pattern_by_id = {pattern.id: pattern for pattern in patterns}
    execution_by_id = {execution.id: execution for execution in executions}
    pack_by_id = {pack.id: pack for pack in packs}
    manifest_by_id = {manifest.id: manifest for manifest in manifests}
    policy_by_id = {policy.id: policy for policy in policies}

    for pattern in patterns:
        nodes.append(
            AdaptiveExecutionLineageNodeOut(
                id=_stable_lineage_node_id("pattern", pattern.id),
                column="sources",
                kind="business_pattern",
                label=pattern.pattern_key,
                status="active" if pattern.active else "inactive",
                health=_status_health("active" if pattern.active else "inactive"),
                timestamp=pattern.last_observed_at or pattern.updated_at,
                meta={
                    "pattern_type": pattern.pattern_type,
                    "confidence": float(pattern.confidence or 0.0),
                    "evidence_count": int(pattern.evidence_count or 0),
                    "summary": pattern.summary,
                },
            )
        )

    for execution in executions[:6]:
        nodes.append(
            AdaptiveExecutionLineageNodeOut(
                id=_stable_lineage_node_id("execution", execution.id),
                column="sources",
                kind="skill_execution",
                label=execution.skill_id,
                status=execution.outcome,
                health=_status_health(execution.outcome),
                timestamp=execution.created_at,
                meta={
                    "skill_version": execution.skill_version,
                    "match_tier": execution.match_tier,
                    "match_score": execution.match_score,
                    "outcome": execution.outcome,
                    "ops_domain": execution.ops_domain,
                    "execution_time_ms": execution.execution_time_ms,
                    "capability_keys": execution.capability_keys,
                },
            )
        )

    for pack in packs:
        nodes.append(
            AdaptiveExecutionLineageNodeOut(
                id=_stable_lineage_node_id("pack", pack.id),
                column="packs",
                kind="internalization_pack",
                label=pack.title,
                status=pack.status,
                health=_status_health(pack.status),
                timestamp=pack.created_at,
                meta={
                    "scope_type": pack.scope_type,
                    "scope_key": pack.scope_key,
                    "base_model_id": pack.base_model_id,
                    "source_kind": pack.source_kind,
                    "quality_score": pack.quality_score,
                    "promotion_reason": pack.promotion_reason,
                },
            )
        )
        if pack.supersedes_pack_id and pack.supersedes_pack_id in pack_by_id:
            edges.append(
                AdaptiveExecutionLineageEdgeOut(
                    source=_stable_lineage_node_id("pack", pack.supersedes_pack_id),
                    target=_stable_lineage_node_id("pack", pack.id),
                    label="supersedes",
                )
            )

        for ref in _coerce_source_refs(pack.source_refs):
            source_type = ref.get("source_type")
            source_id = _uuid_or_none(ref.get("source_id"))
            if source_type == "business_pattern" and source_id in pattern_by_id:
                edges.append(
                    AdaptiveExecutionLineageEdgeOut(
                        source=_stable_lineage_node_id("pattern", source_id),
                        target=_stable_lineage_node_id("pack", pack.id),
                        label="compiled",
                    )
                )
            if source_type == "skill_execution" and source_id in execution_by_id:
                edges.append(
                    AdaptiveExecutionLineageEdgeOut(
                        source=_stable_lineage_node_id("execution", source_id),
                        target=_stable_lineage_node_id("pack", pack.id),
                        label="compiled",
                    )
                )

    for job in jobs:
        nodes.append(
            AdaptiveExecutionLineageNodeOut(
                id=_stable_lineage_node_id("job", job.id),
                column="packs",
                kind="generation_job",
                label=job.scope_key or job.scope_type,
                status=job.status,
                health=_status_health(job.status),
                timestamp=job.created_at,
                meta={
                    "trigger_kind": job.trigger_kind,
                    "scope_type": job.scope_type,
                    "scope_key": job.scope_key,
                    "base_model_id": job.base_model_id,
                    "selection_mode": (job.runtime_policy or {}).get("selection_mode"),
                    "runtime_mode": (job.runtime_policy or {}).get("runtime_mode"),
                    "result_manifest_id": str(job.result_manifest_id) if job.result_manifest_id else None,
                    "error_message": job.error_message,
                },
            )
        )
        if job.internalization_pack_id in pack_by_id:
            edges.append(
                AdaptiveExecutionLineageEdgeOut(
                    source=_stable_lineage_node_id("pack", job.internalization_pack_id),
                    target=_stable_lineage_node_id("job", job.id),
                    label="queued",
                )
            )
        if job.result_manifest_id and job.result_manifest_id in manifest_by_id:
            edges.append(
                AdaptiveExecutionLineageEdgeOut(
                    source=_stable_lineage_node_id("job", job.id),
                    target=_stable_lineage_node_id("manifest", job.result_manifest_id),
                    label="produced",
                )
            )

    for manifest in manifests:
        nodes.append(
            AdaptiveExecutionLineageNodeOut(
                id=_stable_lineage_node_id("manifest", manifest.id),
                column="manifests",
                kind="adapter_manifest",
                label=_display_adapter_label(
                    manifest.adapter_id,
                    scope_type=manifest.scope_type,
                    scope_key=manifest.scope_key,
                ),
                status=manifest.status,
                health=_status_health(manifest.status),
                timestamp=manifest.activated_at or manifest.validated_at or manifest.created_at,
                meta={
                    "scope_type": manifest.scope_type,
                    "scope_key": manifest.scope_key,
                    "base_model_id": manifest.base_model_id,
                    "artifact_uri": manifest.artifact_uri,
                    "adapter_version": manifest.adapter_version,
                    "promotion_reason": manifest.promotion_reason,
                },
            )
        )
        if manifest.internalization_pack_id in pack_by_id:
            edges.append(
                AdaptiveExecutionLineageEdgeOut(
                    source=_stable_lineage_node_id("pack", manifest.internalization_pack_id),
                    target=_stable_lineage_node_id("manifest", manifest.id),
                    label="registered",
                )
            )
        if manifest.supersedes_manifest_id and manifest.supersedes_manifest_id in manifest_by_id:
            edges.append(
                AdaptiveExecutionLineageEdgeOut(
                    source=_stable_lineage_node_id("manifest", manifest.supersedes_manifest_id),
                    target=_stable_lineage_node_id("manifest", manifest.id),
                    label="supersedes",
                )
            )

    for policy in policies:
        nodes.append(
            AdaptiveExecutionLineageNodeOut(
                id=_stable_lineage_node_id("policy", policy.id),
                column="policies",
                kind="activation_policy",
                label=policy.scope_key or policy.scope_type,
                status=policy.status,
                health=_status_health(policy.status),
                timestamp=policy.updated_at or policy.created_at,
                meta={
                    "scope_type": policy.scope_type,
                    "scope_key": policy.scope_key,
                    "base_model_id": policy.base_model_id,
                    "base_skill_id": policy.base_skill_id,
                    "selection_mode": policy.selection_mode,
                    "requires_adapter": policy.requires_adapter,
                    "priority": policy.priority,
                    "manifest_id": str(policy.manifest_id),
                },
            )
        )
        if policy.manifest_id in manifest_by_id:
            edges.append(
                AdaptiveExecutionLineageEdgeOut(
                    source=_stable_lineage_node_id("manifest", policy.manifest_id),
                    target=_stable_lineage_node_id("policy", policy.id),
                    label="activates",
                )
            )

    for activation in activations:
        nodes.append(
            AdaptiveExecutionLineageNodeOut(
                id=_stable_lineage_node_id("activation", activation.id),
                column="activations",
                kind="runtime_activation",
                label=activation.runtime_mode,
                status=activation.status,
                health=_status_health(activation.status),
                timestamp=activation.created_at,
                meta={
                    "failure_code": activation.failure_code,
                    "skill_execution_id": str(activation.skill_execution_id) if activation.skill_execution_id else None,
                    "adapter_manifest_id": str(activation.adapter_manifest_id),
                    "activation_policy_id": str(activation.activation_policy_id),
                    "request_scope": activation.request_scope,
                    "failure_detail": activation.failure_detail,
                },
            )
        )
        if activation.activation_policy_id in policy_by_id:
            edges.append(
                AdaptiveExecutionLineageEdgeOut(
                    source=_stable_lineage_node_id("policy", activation.activation_policy_id),
                    target=_stable_lineage_node_id("activation", activation.id),
                    label="selected",
                )
            )

    for observation in observations:
        pattern = pattern_by_id.get(observation.pattern_id)
        title = pattern.pattern_key if pattern else str(observation.pattern_id)
        events.append(
            AdaptiveExecutionLineageEventOut(
                id=_stable_lineage_node_id("observation", observation.id),
                kind="pattern_observation",
                title=title,
                status="observed",
                severity=_status_health("observed"),
                timestamp=observation.observed_at,
                related_node_id=_stable_lineage_node_id("pattern", observation.pattern_id),
                detail=observation.source_kind,
            )
        )

    for job in jobs:
        events.append(
            AdaptiveExecutionLineageEventOut(
                id=_stable_lineage_node_id("job", job.id),
                kind="generation_job",
                title=job.scope_key or job.scope_type,
                status=job.status,
                severity=_status_health(job.status),
                timestamp=job.completed_at or job.started_at or job.created_at,
                related_node_id=_stable_lineage_node_id("job", job.id),
                duration_ms=_duration_ms(job.started_at, job.completed_at),
                detail=job.error_message or job.trigger_kind,
            )
        )

    for validation in validations:
        events.append(
            AdaptiveExecutionLineageEventOut(
                id=_stable_lineage_node_id("validation", validation.id),
                kind="adapter_validation",
                title=validation.validator_kind,
                status=validation.status,
                severity=_status_health(validation.status),
                timestamp=validation.completed_at or validation.created_at,
                related_node_id=_stable_lineage_node_id("manifest", validation.adapter_manifest_id),
                duration_ms=_duration_ms(validation.created_at, validation.completed_at),
                detail=f"score={validation.score}" if validation.score is not None else None,
            )
        )

    for activation in activations:
        events.append(
            AdaptiveExecutionLineageEventOut(
                id=_stable_lineage_node_id("activation", activation.id),
                kind="runtime_activation",
                title=activation.runtime_mode,
                status=activation.status,
                severity=_status_health(activation.status),
                timestamp=activation.completed_at or activation.created_at,
                related_node_id=_stable_lineage_node_id("activation", activation.id),
                duration_ms=_duration_ms(activation.created_at, activation.completed_at),
                detail=activation.failure_detail or activation.failure_code,
            )
        )

    events.sort(key=lambda item: item.timestamp or datetime.min, reverse=True)

    summary = AdaptiveExecutionLineageSummaryOut(
        active_patterns=await _count_model_rows(
            db,
            BusinessPattern,
            BusinessPattern.business_profile_id == business_id,
            BusinessPattern.active.is_(True),
        ),
        internalization_packs=await _count_model_rows(
            db,
            InternalizationPack,
            InternalizationPack.business_profile_id == business_id,
        ),
        active_manifests=await _count_model_rows(
            db,
            AdapterManifest,
            AdapterManifest.business_profile_id == business_id,
            AdapterManifest.status == "active",
        ),
        active_policies=await _count_model_rows(
            db,
            RuntimeActivationPolicy,
            RuntimeActivationPolicy.business_profile_id == business_id,
            RuntimeActivationPolicy.status == "active",
        ),
        runtime_activations=await _count_model_rows(
            db,
            RuntimeActivation,
            RuntimeActivation.business_profile_id == business_id,
        ),
        failed_activations=await _count_model_rows(
            db,
            AdapterGenerationJob,
            AdapterGenerationJob.business_profile_id == business_id,
            AdapterGenerationJob.status == "failed",
        )
        + await _count_model_rows(
            db,
            RuntimeActivation,
            RuntimeActivation.business_profile_id == business_id,
            RuntimeActivation.status == "failed",
        ),
    )

    return BusinessAdaptiveExecutionLineageOut(
        business_id=business_id,
        summary=summary,
        nodes=nodes,
        edges=edges,
        events=events[:12],
    )
