from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.services.adapter_control_plane import (
    LOCAL_RUNTIME_MODE,
    SCOPE_BUSINESS_PATTERN,
    SCOPE_SKILL_ADAPTATION,
)
from app.services.adapter_registry_service import SemanticRuntimePolicyCandidate, resolve_semantic_runtime_policy_candidate
from app.services.adaptive_execution_runtime import adaptive_execution_requested, default_skill_scope_key
from app.services.skill_loader import match_skill


@dataclass(frozen=True)
class AdaptiveEntrypointResolution:
    scope_type: str
    scope_key: str
    reason: str
    score: float | None = None
    skill_id: str | None = None
    skill_version: str | None = None


async def prepare_adaptive_entrypoint_context(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    ops_domain: str,
    context: dict[str, Any] | None,
    active_skill_meta: dict[str, Any] | None = None,
    selection_query: str | None = None,
) -> dict[str, Any]:
    ctx: dict[str, Any] = dict(context or {})
    query_text = _text(selection_query) or _text(ctx.get("selection_query")) or _text(ctx.get("adaptive_selection_query"))
    if query_text:
        ctx.setdefault("selection_query", query_text)
    if not adaptive_execution_requested(ctx, active_skill_meta=active_skill_meta):
        return ctx

    ctx["adaptive_execution"] = True
    ctx["adaptive_execution_required"] = True
    ctx.setdefault("adaptive_runtime_mode", LOCAL_RUNTIME_MODE)

    explicit_scope_type = _text(ctx.get("adaptive_scope_type") or ctx.get("internalization_scope_type"))
    explicit_scope_key = _text(ctx.get("adaptive_scope_key") or ctx.get("internalization_scope_key"))
    if explicit_scope_type or explicit_scope_key:
        resolution = _fallback_resolution(
            business_profile_id=business_profile_id,
            skill_id=_skill_id_from_sources(ctx, active_skill_meta),
            skill_version=_skill_version_from_sources(ctx, active_skill_meta),
            explicit_scope_type=explicit_scope_type,
            explicit_scope_key=explicit_scope_key,
        )
    else:
        resolution = await resolve_adaptive_entrypoint(
            db,
            business_profile_id=business_profile_id,
            ops_domain=ops_domain,
            context=ctx,
            active_skill_meta=active_skill_meta,
            selection_query=query_text,
        )

    ctx["adaptive_scope_type"] = resolution.scope_type
    ctx["adaptive_scope_key"] = resolution.scope_key
    ctx["adaptive_scope_resolution"] = resolution.reason
    if resolution.score is not None:
        ctx["adaptive_scope_score"] = resolution.score
    if resolution.skill_id:
        ctx["adaptive_skill_id"] = resolution.skill_id
    if resolution.skill_version:
        ctx["adaptive_skill_version"] = resolution.skill_version
    return ctx


async def resolve_adaptive_entrypoint(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    ops_domain: str,
    context: dict[str, Any] | None,
    active_skill_meta: dict[str, Any] | None = None,
    selection_query: str | None = None,
) -> AdaptiveEntrypointResolution:
    ctx = context or {}
    query_text = _text(selection_query) or _text(ctx.get("selection_query")) or _text(ctx.get("adaptive_selection_query"))
    base_model_id = (
        _text(ctx.get("adaptive_base_model_id"))
        or _text(ctx.get("base_model_id"))
        or _text(getattr(settings, "ADAPTIVE_EXECUTION_BASE_MODEL_ID", None))
    )

    skill_id = _skill_id_from_sources(ctx, active_skill_meta)
    skill_version = _skill_version_from_sources(ctx, active_skill_meta)
    if not skill_id and query_text:
        matched_skill = await match_skill(query_text, domain=ops_domain, use_semantic=True)
        if matched_skill is not None:
            skill_id = _text(getattr(matched_skill, "id", None))
            skill_version = _text(getattr(matched_skill, "version", None))

    business_candidate = await _resolve_candidate(
        db,
        business_profile_id=business_profile_id,
        scope_type=SCOPE_BUSINESS_PATTERN,
        scope_key=str(business_profile_id),
        base_model_id=base_model_id,
        base_skill_id=None,
        query_text=query_text,
    )

    skill_candidate = None
    if skill_id:
        skill_candidate = await _resolve_candidate(
            db,
            business_profile_id=business_profile_id,
            scope_type=SCOPE_SKILL_ADAPTATION,
            scope_key=default_skill_scope_key(skill_id, skill_version),
            base_model_id=base_model_id,
            base_skill_id=skill_id,
            query_text=query_text,
        )

    chosen = _choose_candidate(
        business_profile_id=business_profile_id,
        business_candidate=business_candidate,
        skill_candidate=skill_candidate,
        skill_id=skill_id,
        skill_version=skill_version,
    )
    if chosen is not None:
        return chosen

    return _fallback_resolution(
        business_profile_id=business_profile_id,
        skill_id=skill_id,
        skill_version=skill_version,
        explicit_scope_type=None,
        explicit_scope_key=None,
    )


async def _resolve_candidate(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    scope_type: str,
    scope_key: str,
    base_model_id: str,
    base_skill_id: str | None,
    query_text: str | None,
) -> SemanticRuntimePolicyCandidate | None:
    if not base_model_id:
        return None
    candidate, _, _ = await resolve_semantic_runtime_policy_candidate(
        db,
        business_profile_id=business_profile_id,
        scope_type=scope_type,
        scope_key=scope_key,
        base_model_id=base_model_id,
        base_skill_id=base_skill_id,
        query_text=query_text,
    )
    return candidate


def _choose_candidate(
    *,
    business_profile_id: UUID,
    business_candidate: SemanticRuntimePolicyCandidate | None,
    skill_candidate: SemanticRuntimePolicyCandidate | None,
    skill_id: str | None,
    skill_version: str | None,
) -> AdaptiveEntrypointResolution | None:
    if skill_candidate and business_candidate:
        if skill_candidate.score > business_candidate.score:
            return AdaptiveEntrypointResolution(
                scope_type=SCOPE_SKILL_ADAPTATION,
                scope_key=default_skill_scope_key(skill_id or "", skill_version),
                reason="semantic_skill_scope",
                score=skill_candidate.score,
                skill_id=skill_id,
                skill_version=skill_version,
            )
        return AdaptiveEntrypointResolution(
            scope_type=SCOPE_BUSINESS_PATTERN,
            scope_key=str(business_profile_id),
            reason="semantic_business_scope",
            score=business_candidate.score,
            skill_id=skill_id,
            skill_version=skill_version,
        )
    if skill_candidate:
        return AdaptiveEntrypointResolution(
            scope_type=SCOPE_SKILL_ADAPTATION,
            scope_key=default_skill_scope_key(skill_id or "", skill_version),
            reason="semantic_skill_scope",
            score=skill_candidate.score,
            skill_id=skill_id,
            skill_version=skill_version,
        )
    if business_candidate:
        return AdaptiveEntrypointResolution(
            scope_type=SCOPE_BUSINESS_PATTERN,
            scope_key=str(business_profile_id),
            reason="semantic_business_scope",
            score=business_candidate.score,
            skill_id=skill_id,
            skill_version=skill_version,
        )
    return None


def _fallback_resolution(
    *,
    business_profile_id: UUID,
    skill_id: str | None,
    skill_version: str | None,
    explicit_scope_type: str | None,
    explicit_scope_key: str | None,
) -> AdaptiveEntrypointResolution:
    scope_type = explicit_scope_type
    if not scope_type:
        scope_type = SCOPE_SKILL_ADAPTATION if skill_id else SCOPE_BUSINESS_PATTERN
    scope_key = explicit_scope_key
    if not scope_key:
        if scope_type == SCOPE_SKILL_ADAPTATION and skill_id:
            scope_key = default_skill_scope_key(skill_id, skill_version)
        else:
            scope_key = str(business_profile_id)
    return AdaptiveEntrypointResolution(
        scope_type=scope_type,
        scope_key=scope_key,
        reason="explicit" if explicit_scope_type or explicit_scope_key else "fallback",
        skill_id=skill_id,
        skill_version=skill_version,
    )


def _skill_id_from_sources(context: dict[str, Any], active_skill_meta: dict[str, Any] | None) -> str | None:
    return _text(
        (active_skill_meta or {}).get("skill_id")
        or context.get("adaptive_skill_id")
        or context.get("base_skill_id")
    )


def _skill_version_from_sources(context: dict[str, Any], active_skill_meta: dict[str, Any] | None) -> str | None:
    return _text(
        (active_skill_meta or {}).get("skill_version")
        or context.get("adaptive_skill_version")
        or context.get("base_skill_version")
    )


def _text(value: Any) -> str | None:
    text = str(value or "").strip()
    return text or None
