"""Adaptive execution registry service.

Read-side helpers for adapter manifests, runtime policies, and overlays.
All queries are anchored on business_profile_id and do not invent fallback
selection paths.
"""

from __future__ import annotations

import dataclasses
import logging
import re
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.adaptive_execution import (
    AdapterManifest,
    AdapterManifestStatus,
    InternalizationPack,
    RuntimeActivationPolicy,
    RuntimeActivationPolicyStatus,
    RuntimeActivationSelectionMode,
    SkillOverlay,
    SkillOverlayStatus,
)

logger = logging.getLogger(__name__)
_SEMANTIC_TOKEN_RE = re.compile(r"[a-z0-9]{3,}")


@dataclasses.dataclass(frozen=True)
class SemanticRuntimePolicyCandidate:
    policy: RuntimeActivationPolicy
    manifest: AdapterManifest
    pack: InternalizationPack | None
    score: float
    score_detail: dict[str, Any]


async def list_adapter_manifests(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    scope_type: str | None = None,
    scope_key: str | None = None,
    base_skill_id: str | None = None,
    base_model_id: str | None = None,
    status: str | None = None,
    limit: int = 50,
) -> list[AdapterManifest]:
    query = select(AdapterManifest).where(AdapterManifest.business_profile_id == business_profile_id)
    if scope_type:
        query = query.where(AdapterManifest.scope_type == scope_type)
    if scope_key:
        query = query.where(AdapterManifest.scope_key == scope_key)
    if base_skill_id:
        query = query.where(AdapterManifest.base_skill_id == base_skill_id)
    if base_model_id:
        query = query.where(AdapterManifest.base_model_id == base_model_id)
    if status:
        query = query.where(AdapterManifest.status == status)
    result = await db.execute(
        query.order_by(
            desc(AdapterManifest.activated_at).nullslast(),
            desc(AdapterManifest.created_at),
        ).limit(limit)
    )
    return list(result.scalars().all())


async def list_runtime_activation_policies(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    scope_type: str | None = None,
    scope_key: str | None = None,
    base_skill_id: str | None = None,
    base_model_id: str | None = None,
    status: str | None = RuntimeActivationPolicyStatus.ACTIVE.value,
    limit: int = 50,
) -> list[RuntimeActivationPolicy]:
    query = select(RuntimeActivationPolicy).where(
        RuntimeActivationPolicy.business_profile_id == business_profile_id
    )
    if scope_type:
        query = query.where(RuntimeActivationPolicy.scope_type == scope_type)
    if scope_key:
        query = query.where(RuntimeActivationPolicy.scope_key == scope_key)
    if base_skill_id is not None:
        query = query.where(RuntimeActivationPolicy.base_skill_id == base_skill_id)
    if base_model_id:
        query = query.where(RuntimeActivationPolicy.base_model_id == base_model_id)
    if status:
        query = query.where(RuntimeActivationPolicy.status == status)
    result = await db.execute(
        query.order_by(
            RuntimeActivationPolicy.priority.asc(),
            RuntimeActivationPolicy.updated_at.desc(),
            RuntimeActivationPolicy.created_at.desc(),
        ).limit(limit)
    )
    return list(result.scalars().all())


async def resolve_semantic_runtime_policy_candidate(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    scope_type: str,
    scope_key: str,
    base_model_id: str,
    base_skill_id: str | None = None,
    query_text: str | None = None,
    status: str | None = RuntimeActivationPolicyStatus.ACTIVE.value,
    limit: int = 12,
) -> tuple[SemanticRuntimePolicyCandidate | None, str | None, str | None]:
    query = (
        select(RuntimeActivationPolicy, AdapterManifest, InternalizationPack)
        .join(AdapterManifest, RuntimeActivationPolicy.manifest_id == AdapterManifest.id)
        .outerjoin(InternalizationPack, AdapterManifest.internalization_pack_id == InternalizationPack.id)
        .where(
            RuntimeActivationPolicy.business_profile_id == business_profile_id,
            RuntimeActivationPolicy.scope_type == scope_type,
            RuntimeActivationPolicy.base_model_id == base_model_id,
            AdapterManifest.business_profile_id == business_profile_id,
            AdapterManifest.scope_type == scope_type,
            AdapterManifest.base_model_id == base_model_id,
            AdapterManifest.status == AdapterManifestStatus.ACTIVE.value,
            or_(AdapterManifest.expires_at.is_(None), AdapterManifest.expires_at > datetime.utcnow()),
        )
    )
    if base_skill_id is not None:
        query = query.where(
            or_(
                RuntimeActivationPolicy.base_skill_id == base_skill_id,
                AdapterManifest.base_skill_id == base_skill_id,
            )
        )
    if status:
        query = query.where(RuntimeActivationPolicy.status == status)

    result = await db.execute(
        query.order_by(
            RuntimeActivationPolicy.priority.asc(),
            desc(AdapterManifest.quality_score).nullslast(),
            desc(AdapterManifest.validated_at).nullslast(),
            desc(AdapterManifest.activated_at).nullslast(),
            desc(RuntimeActivationPolicy.updated_at),
            desc(RuntimeActivationPolicy.created_at),
        ).limit(limit)
    )
    rows = result.all()
    if not rows:
        return None, "missing_active_policy", "no active semantic runtime activation policy matched this request"

    normalized_query = _selection_query_text(
        scope_key=scope_key,
        skill_id=base_skill_id,
        query_text=query_text,
    )
    if not normalized_query:
        return None, "missing_active_policy", "no semantic selection query could be derived for this request"

    candidates = [
        _rank_semantic_candidate(
            policy=policy,
            manifest=manifest,
            pack=pack,
            requested_scope_key=scope_key,
            requested_skill_id=base_skill_id,
            normalized_query=normalized_query,
        )
        for policy, manifest, pack in rows
    ]
    candidates = [candidate for candidate in candidates if candidate.score > 0]
    if not candidates:
        return None, "missing_active_policy", "no active semantic runtime activation policy matched this request"

    candidates.sort(
        key=lambda candidate: (
            -candidate.score,
            candidate.policy.priority,
            -(candidate.manifest.quality_score or 0.0),
            -(candidate.manifest.activated_at.timestamp() if candidate.manifest.activated_at else 0.0),
            -(candidate.manifest.created_at.timestamp() if candidate.manifest.created_at else 0.0),
        )
    )
    top = candidates[0]
    second = candidates[1] if len(candidates) > 1 else None
    if top.score < 20:
        return None, "missing_active_policy", "semantic selection did not produce a confident adapter match"
    if second and abs(top.score - second.score) < 8:
        return None, "ambiguous_policy", "semantic selection matched multiple active runtime activation policies"
    return top, None, None


async def get_active_runtime_policy(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    scope_type: str,
    scope_key: str,
    base_model_id: str,
    base_skill_id: str | None = None,
) -> RuntimeActivationPolicy | None:
    policies = await list_runtime_activation_policies(
        db,
        business_profile_id=business_profile_id,
        scope_type=scope_type,
        scope_key=scope_key,
        base_skill_id=base_skill_id,
        base_model_id=base_model_id,
        status=RuntimeActivationPolicyStatus.ACTIVE.value,
        limit=2,
    )
    if len(policies) > 1:
        logger.warning(
            "Ambiguous active policies for business_profile_id=%s scope=%s/%s base_model=%s base_skill_id=%s",
            business_profile_id,
            scope_type,
            scope_key,
            base_model_id,
            base_skill_id,
        )
        return None
    return policies[0] if policies else None


async def get_manifest_by_id(
    db: AsyncSession,
    *,
    manifest_id: UUID,
    business_profile_id: UUID | None = None,
) -> AdapterManifest | None:
    query = select(AdapterManifest).where(AdapterManifest.id == manifest_id)
    if business_profile_id:
        query = query.where(AdapterManifest.business_profile_id == business_profile_id)
    result = await db.execute(query)
    return result.scalar_one_or_none()


async def get_manifest_for_policy(
    db: AsyncSession,
    *,
    policy: RuntimeActivationPolicy,
) -> AdapterManifest | None:
    return await get_manifest_by_id(
        db,
        manifest_id=policy.manifest_id,
        business_profile_id=policy.business_profile_id,
    )


async def record_manifest_usage(
    db: AsyncSession,
    *,
    manifest_id: UUID,
    used_at: datetime | None = None,
) -> None:
    manifest = await get_manifest_by_id(db, manifest_id=manifest_id)
    if not manifest:
        return
    manifest.last_used_at = used_at or datetime.utcnow()
    await db.flush()


async def get_skill_overlay(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    base_skill_id: str,
    base_skill_version: str | None = None,
    status: str | None = SkillOverlayStatus.ACTIVE.value,
) -> SkillOverlay | None:
    query = select(SkillOverlay).where(
        SkillOverlay.business_profile_id == business_profile_id,
        SkillOverlay.base_skill_id == base_skill_id,
    )
    if base_skill_version:
        query = query.where(SkillOverlay.base_skill_version == base_skill_version)
    if status:
        query = query.where(SkillOverlay.status == status)
    result = await db.execute(
        query.order_by(
            SkillOverlay.overlay_version.desc(),
            SkillOverlay.created_at.desc(),
        )
    )
    return result.scalars().first()


async def get_registry_snapshot(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    scope_type: str,
    scope_key: str,
    base_model_id: str,
    base_skill_id: str | None = None,
) -> dict[str, Any]:
    policy = await get_active_runtime_policy(
        db,
        business_profile_id=business_profile_id,
        scope_type=scope_type,
        scope_key=scope_key,
        base_model_id=base_model_id,
        base_skill_id=base_skill_id,
    )
    manifest = await get_manifest_for_policy(db, policy=policy) if policy else None
    overlay = None
    if base_skill_id:
        overlay = await get_skill_overlay(
            db,
            business_profile_id=business_profile_id,
            base_skill_id=base_skill_id,
            base_skill_version=manifest.base_skill_version if manifest else None,
        )
    return {
        "business_profile_id": str(business_profile_id),
        "scope_type": scope_type,
        "scope_key": scope_key,
        "base_model_id": base_model_id,
        "base_skill_id": base_skill_id,
        "policy": _policy_payload(policy),
        "manifest": _manifest_payload(manifest),
        "overlay": _overlay_payload(overlay),
        "resolved": bool(policy and manifest),
    }


def _policy_payload(policy: RuntimeActivationPolicy | None) -> dict[str, Any] | None:
    if not policy:
        return None
    return {
        "id": str(policy.id),
        "business_profile_id": str(policy.business_profile_id),
        "scope_type": policy.scope_type,
        "scope_key": policy.scope_key,
        "base_skill_id": policy.base_skill_id,
        "base_model_id": policy.base_model_id,
        "manifest_id": str(policy.manifest_id),
        "status": policy.status,
        "requires_adapter": bool(policy.requires_adapter),
        "selection_mode": policy.selection_mode,
        "priority": policy.priority,
        "created_at": policy.created_at.isoformat() if policy.created_at else None,
        "updated_at": policy.updated_at.isoformat() if policy.updated_at else None,
    }


def _manifest_payload(manifest: AdapterManifest | None) -> dict[str, Any] | None:
    if not manifest:
        return None
    return {
        "id": str(manifest.id),
        "internalization_pack_id": str(manifest.internalization_pack_id),
        "business_profile_id": str(manifest.business_profile_id),
        "scope_type": manifest.scope_type,
        "scope_key": manifest.scope_key,
        "base_skill_id": manifest.base_skill_id,
        "base_skill_version": manifest.base_skill_version,
        "base_model_id": manifest.base_model_id,
        "adapter_version": manifest.adapter_version,
        "artifact_uri": manifest.artifact_uri,
        "artifact_hash": manifest.artifact_hash,
        "adapter_id": manifest.adapter_id,
        "status": manifest.status,
        "quality_score": manifest.quality_score,
        "validation_summary": manifest.validation_summary or {},
        "promotion_reason": manifest.promotion_reason,
        "created_at": manifest.created_at.isoformat() if manifest.created_at else None,
        "validated_at": manifest.validated_at.isoformat() if manifest.validated_at else None,
        "activated_at": manifest.activated_at.isoformat() if manifest.activated_at else None,
        "last_used_at": manifest.last_used_at.isoformat() if manifest.last_used_at else None,
        "expires_at": manifest.expires_at.isoformat() if manifest.expires_at else None,
    }


def _overlay_payload(overlay: SkillOverlay | None) -> dict[str, Any] | None:
    if not overlay:
        return None
    return {
        "id": str(overlay.id),
        "business_profile_id": str(overlay.business_profile_id),
        "base_skill_id": overlay.base_skill_id,
        "base_skill_version": overlay.base_skill_version,
        "overlay_version": overlay.overlay_version,
        "status": overlay.status,
        "overlay_json": overlay.overlay_json or {},
        "source_pack_id": str(overlay.source_pack_id) if overlay.source_pack_id else None,
        "linked_manifest_id": str(overlay.linked_manifest_id) if overlay.linked_manifest_id else None,
        "created_at": overlay.created_at.isoformat() if overlay.created_at else None,
    }


def _normalize_semantic_text(value: str | None) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _semantic_tokens(value: str | None) -> set[str]:
    return set(_SEMANTIC_TOKEN_RE.findall(_normalize_semantic_text(value)))


def _selection_query_text(*, scope_key: str, skill_id: str | None, query_text: str | None) -> str:
    parts = [query_text, skill_id, scope_key]
    return " ".join(part for part in (_normalize_semantic_text(item) for item in parts) if part)


def _candidate_text(policy: RuntimeActivationPolicy, manifest: AdapterManifest, pack: InternalizationPack | None) -> str:
    parts = [
        policy.scope_key,
        manifest.scope_key,
        policy.base_skill_id,
        manifest.base_skill_id,
        manifest.promotion_reason,
    ]
    if pack is not None:
        parts.extend(
            [
                pack.title,
                pack.summary,
                pack.promotion_reason,
                str((pack.compiled_input or {}).get("summary") or ""),
            ]
        )
    return " ".join(part for part in (_normalize_semantic_text(item) for item in parts) if part)


def _rank_semantic_candidate(
    *,
    policy: RuntimeActivationPolicy,
    manifest: AdapterManifest,
    pack: InternalizationPack | None,
    requested_scope_key: str,
    requested_skill_id: str | None,
    normalized_query: str,
) -> SemanticRuntimePolicyCandidate:
    score = 0.0
    detail: dict[str, Any] = {}

    requested_scope = _normalize_semantic_text(requested_scope_key)
    candidate_scope_values = {
        value
        for value in (
            _normalize_semantic_text(policy.scope_key),
            _normalize_semantic_text(manifest.scope_key),
        )
        if value
    }
    if requested_scope and requested_scope in candidate_scope_values:
        score += 100.0
        detail["scope_exact"] = True

    requested_skill = _normalize_semantic_text(requested_skill_id)
    candidate_skill_values = {
        value
        for value in (
            _normalize_semantic_text(policy.base_skill_id),
            _normalize_semantic_text(manifest.base_skill_id),
        )
        if value
    }
    if requested_skill and requested_skill in candidate_skill_values:
        score += 80.0
        detail["skill_exact"] = True

    candidate_text = _candidate_text(policy, manifest, pack)
    query_tokens = _semantic_tokens(normalized_query)
    candidate_tokens = _semantic_tokens(candidate_text)
    overlap = query_tokens & candidate_tokens
    if overlap:
        score += min(36.0, float(len(overlap) * 6))
        detail["token_overlap"] = sorted(overlap)

    if normalized_query:
        for scope_value in candidate_scope_values:
            if scope_value and scope_value not in {requested_scope, requested_skill}:
                if scope_value in normalized_query or normalized_query in scope_value:
                    score += 45.0
                    detail["scope_contains"] = scope_value
                    break

    selection_mode = str(policy.selection_mode or "").strip()
    if selection_mode in {
        RuntimeActivationSelectionMode.SEMANTIC_BUSINESS_SCOPE.value,
        RuntimeActivationSelectionMode.SEMANTIC_SKILL.value,
    }:
        score += 5.0
        detail["semantic_policy"] = True

    if manifest.quality_score is not None:
        score += max(0.0, float(manifest.quality_score) * 10.0)
        detail["quality_score"] = float(manifest.quality_score)

    return SemanticRuntimePolicyCandidate(
        policy=policy,
        manifest=manifest,
        pack=pack,
        score=score,
        score_detail=detail,
    )
