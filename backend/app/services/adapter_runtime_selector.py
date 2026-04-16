"""Strict adaptive execution runtime selector.

The selector is fail-closed by design. It only returns a selected adapter when
there is an exact, active policy and an active, non-expired manifest for the
requested business scope. Any ambiguity or missing registry state is surfaced
as an explicit failure code.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.adaptive_execution import RuntimeActivation
from app.services.adapter_control_plane import (
    ACTIVATION_STATUS_EXECUTED,
    ACTIVATION_STATUS_FAILED,
    ACTIVATION_STATUS_LOADED,
    ACTIVATION_STATUS_SELECTED,
    LOCAL_RUNTIME_MODE,
    PEER_RUNTIME_MODE,
    NO_FALLBACK_FAILURE_CODES,
    AdapterSelectionRequest,
    AdapterSelectionResult,
)
from app.services.adapter_registry_service import (
    get_manifest_by_id,
    list_runtime_activation_policies,
    record_manifest_usage,
    resolve_semantic_runtime_policy_candidate,
)

logger = logging.getLogger(__name__)


async def select_adapter(
    db: AsyncSession,
    request: AdapterSelectionRequest,
    *,
    record_activation: bool = True,
    skill_execution_id: UUID | None = None,
) -> AdapterSelectionResult:
    """Resolve a single adapter selection result or return a no-fallback failure."""

    if request.runtime_mode not in {LOCAL_RUNTIME_MODE, PEER_RUNTIME_MODE}:
        return _failure(
            request,
            "runtime_unavailable",
            f"runtime_mode={request.runtime_mode!r} is not supported for adaptive execution",
        )
    if not request.business_profile_id:
        return _failure(request, "missing_business_profile", "business_profile_id is required")
    if not request.scope_type:
        return _failure(request, "missing_scope", "scope_type is required")
    if not request.scope_key:
        return _failure(request, "missing_scope", "scope_key is required")
    if not request.base_model_id:
        return _failure(request, "missing_base_model", "base_model_id is required")

    policies = await list_runtime_activation_policies(
        db,
        business_profile_id=request.business_profile_id,
        scope_type=request.scope_type,
        scope_key=request.scope_key,
        base_model_id=request.base_model_id,
        base_skill_id=request.skill_id,
        status="active",
        limit=2,
    )
    if len(policies) > 1:
        return _failure(
            request,
            "ambiguous_policy",
            "multiple active runtime activation policies matched this request",
        )
    policy = policies[0] if policies else None
    manifest = None
    selection_strategy = "exact"
    semantic_match: dict[str, Any] | None = None

    if not policy:
        semantic_candidate, failure_code, failure_detail = await resolve_semantic_runtime_policy_candidate(
            db,
            business_profile_id=request.business_profile_id,
            scope_type=request.scope_type,
            scope_key=request.scope_key,
            base_model_id=request.base_model_id,
            base_skill_id=request.skill_id,
            query_text=_selection_query(request),
            status="active",
        )
        if not semantic_candidate:
            return _failure(
                request,
                failure_code or "missing_active_policy",
                failure_detail or "no active runtime activation policy matched this request",
            )
        policy = semantic_candidate.policy
        manifest = semantic_candidate.manifest
        selection_strategy = "semantic"
        semantic_match = {
            "score": semantic_candidate.score,
            "score_detail": semantic_candidate.score_detail,
        }
    else:
        manifest = await get_manifest_by_id(
            db,
            manifest_id=policy.manifest_id,
            business_profile_id=request.business_profile_id,
        )
    if not manifest:
        return _failure(
            request,
            "missing_active_manifest",
            f"policy {policy.id} points to a manifest that does not exist",
            policy_id=policy.id,
        )

    if manifest.status != "active":
        return _failure(
            request,
            "invalid_manifest",
            f"manifest {manifest.id} is not active (status={manifest.status})",
            policy_id=policy.id,
            manifest_id=manifest.id,
            manifest=manifest,
            policy=policy,
        )
    if manifest.expires_at and manifest.expires_at <= datetime.utcnow():
        return _failure(
            request,
            "expired_manifest",
            f"manifest {manifest.id} expired at {manifest.expires_at.isoformat()}",
            policy_id=policy.id,
            manifest_id=manifest.id,
            manifest=manifest,
            policy=policy,
        )
    if not manifest.artifact_uri or not manifest.artifact_hash:
        return _failure(
            request,
            "artifact_unavailable",
            f"manifest {manifest.id} is missing artifact location or hash",
            policy_id=policy.id,
            manifest_id=manifest.id,
            manifest=manifest,
            policy=policy,
        )

    result = AdapterSelectionResult(
        selected=True,
        failure_code=None,
        failure_detail=None,
        business_profile_id=request.business_profile_id,
        scope_type=request.scope_type,
        scope_key=request.scope_key,
        skill_id=request.skill_id,
        skill_version=request.skill_version,
        base_model_id=request.base_model_id,
        policy_id=policy.id,
        manifest_id=manifest.id,
        adapter_id=manifest.adapter_id,
        artifact_uri=manifest.artifact_uri,
        artifact_hash=manifest.artifact_hash,
        runtime_mode=request.runtime_mode,
        runtime_context=_runtime_context(
            request,
            policy,
            manifest,
            skill_execution_id,
            selection_strategy=selection_strategy,
            semantic_match=semantic_match,
        ),
        policy=_policy_payload(policy),
        manifest=_manifest_payload(manifest),
    )

    if record_activation:
        await record_runtime_activation(
            db,
            selection=result,
            skill_execution_id=skill_execution_id,
            status=ACTIVATION_STATUS_SELECTED,
        )
        await record_manifest_usage(db, manifest_id=manifest.id)

    return result


async def record_runtime_activation(
    db: AsyncSession,
    *,
    selection: AdapterSelectionResult,
    skill_execution_id: UUID | None = None,
    status: str = ACTIVATION_STATUS_SELECTED,
    failure_code: str | None = None,
    failure_detail: str | None = None,
) -> RuntimeActivation:
    """Persist a runtime activation event for auditability."""

    if not selection.business_profile_id or not selection.manifest_id or not selection.policy_id:
        raise ValueError("selection must include business_profile_id, policy_id, and manifest_id")

    record = RuntimeActivation(
        business_profile_id=selection.business_profile_id,
        skill_execution_id=skill_execution_id,
        adapter_manifest_id=selection.manifest_id,
        activation_policy_id=selection.policy_id,
        request_scope=selection.runtime_context or {},
        runtime_mode=selection.runtime_mode,
        status=status if selection.is_selected else ACTIVATION_STATUS_FAILED,
        failure_code=failure_code or selection.failure_code,
        failure_detail=failure_detail or selection.failure_detail,
        created_at=datetime.utcnow(),
        completed_at=datetime.utcnow()
        if status in {ACTIVATION_STATUS_LOADED, ACTIVATION_STATUS_EXECUTED, ACTIVATION_STATUS_FAILED}
        else None,
    )
    db.add(record)
    await db.flush()
    return record


def _failure(
    request: AdapterSelectionRequest,
    failure_code: str,
    failure_detail: str,
    *,
    policy_id: UUID | None = None,
    manifest_id: UUID | None = None,
    manifest: Any | None = None,
    policy: Any | None = None,
) -> AdapterSelectionResult:
    if failure_code not in NO_FALLBACK_FAILURE_CODES:
        logger.debug("Non-standard failure code encountered: %s", failure_code)
    return AdapterSelectionResult(
        selected=False,
        failure_code=failure_code,
        failure_detail=failure_detail,
        business_profile_id=request.business_profile_id,
        scope_type=request.scope_type,
        scope_key=request.scope_key,
        skill_id=request.skill_id,
        skill_version=request.skill_version,
        base_model_id=request.base_model_id,
        policy_id=policy_id,
        manifest_id=manifest_id,
        runtime_mode=request.runtime_mode,
        runtime_context=_runtime_context(request, policy, manifest, None),
        policy=_policy_payload(policy),
        manifest=_manifest_payload(manifest),
    )


def _runtime_context(
    request: AdapterSelectionRequest,
    policy: Any | None,
    manifest: Any | None,
    skill_execution_id: UUID | None,
    *,
    selection_strategy: str = "exact",
    semantic_match: dict[str, Any] | None = None,
) -> dict[str, Any]:
    context = dict(request.request_scope or {})
    context.update(
        {
            "business_profile_id": str(request.business_profile_id),
            "scope_type": request.scope_type,
            "scope_key": request.scope_key,
            "skill_id": request.skill_id,
            "skill_version": request.skill_version,
            "ops_domain": request.ops_domain,
            "base_model_id": request.base_model_id,
            "runtime_mode": LOCAL_RUNTIME_MODE,
            "no_fallback": True,
            "skill_execution_id": str(skill_execution_id) if skill_execution_id else None,
            "policy_id": str(policy.id) if policy else None,
            "manifest_id": str(manifest.id) if manifest else None,
            "adapter_id": getattr(manifest, "adapter_id", None),
            "selection_strategy": selection_strategy,
            "semantic_match": semantic_match,
        }
    )
    return context


def _policy_payload(policy: Any | None) -> dict[str, Any] | None:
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


def _manifest_payload(manifest: Any | None) -> dict[str, Any] | None:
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


def _selection_query(request: AdapterSelectionRequest) -> str | None:
    scope = request.request_scope or {}
    for key in (
        "selection_query",
        "adaptive_selection_query",
        "user_prompt",
        "last_user_message",
        "prompt",
    ):
        value = str(scope.get(key) or "").strip()
        if value:
            return value
    return None
