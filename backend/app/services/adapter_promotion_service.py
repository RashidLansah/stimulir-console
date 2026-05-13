"""Adaptive execution promotion service.

Promotes internalization packs into generation jobs, manifests, source links,
and runtime activation policies. This stays within the existing SQLAlchemy
control plane and never introduces a separate store.
"""

from __future__ import annotations

import logging
from datetime import datetime
from datetime import timezone
from typing import Any, Iterable
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.adaptive_execution import (
    AdapterGenerationJob,
    AdapterManifest,
    AdapterManifestStatus,
    AdapterSourceLink,
    InternalizationPack,
    RuntimeActivationPolicy,
    RuntimeActivationPolicyStatus,
    RuntimeActivationSelectionMode,
)
from app.services.adapter_control_plane import (
    PACK_STATUS_APPROVED,
    SELECTION_MODE_SEMANTIC_BUSINESS_SCOPE,
    SELECTION_MODE_SEMANTIC_SKILL,
    InternalizationPackDraft,
    JOB_STATUS_FAILED,
    JOB_STATUS_QUEUED,
    JOB_STATUS_RUNNING,
    JOB_STATUS_SUCCEEDED,
    MANIFEST_STATUS_ACTIVE,
    MANIFEST_STATUS_DRAFT,
    MANIFEST_STATUS_VALIDATED,
    POLICY_STATUS_ACTIVE,
    stable_hash,
)
from app.services.adapter_pack_service import (
    build_business_pattern_pack_draft,
    build_skill_adaptation_pack_draft,
)

logger = logging.getLogger(__name__)


async def queue_business_pattern_generation(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    base_model_id: str,
    scope_key: str | None = None,
    base_skill_id: str | None = None,
    base_skill_version: str | None = None,
    created_by: UUID | None = None,
    trigger_kind: str = "reflection",
    requested_by: UUID | None = None,
    limit: int = 25,
) -> tuple[InternalizationPack, AdapterGenerationJob]:
    """Build, persist, and queue a business-pattern internalization pack."""

    draft = await build_business_pattern_pack_draft(
        db,
        business_profile_id=business_profile_id,
        base_model_id=base_model_id,
        scope_key=scope_key,
        base_skill_id=base_skill_id,
        base_skill_version=base_skill_version,
        created_by=created_by,
        limit=limit,
    )
    pack = await create_internalization_pack(db, draft=draft)
    pack.status = PACK_STATUS_APPROVED
    job = await queue_adapter_generation_job(
        db,
        pack=pack,
        trigger_kind=trigger_kind,
        runtime_policy={
            "selection_mode": RuntimeActivationSelectionMode.SEMANTIC_BUSINESS_SCOPE.value,
            "requires_adapter": True,
            "runtime_mode": "local_gpu",
            "no_fallback": True,
        },
        requested_by=requested_by,
    )
    await db.flush()
    return pack, job


async def queue_skill_adaptation_generation(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    skill_id: str,
    base_model_id: str,
    scope_key: str | None = None,
    skill_version: str | None = None,
    created_by: UUID | None = None,
    trigger_kind: str = "reflection",
    requested_by: UUID | None = None,
    since_days: int = 30,
    limit: int = 50,
) -> tuple[InternalizationPack, AdapterGenerationJob]:
    """Build, persist, and queue a skill-adaptation internalization pack."""

    draft = await build_skill_adaptation_pack_draft(
        db,
        business_profile_id=business_profile_id,
        skill_id=skill_id,
        base_model_id=base_model_id,
        scope_key=scope_key,
        skill_version=skill_version,
        created_by=created_by,
        since_days=since_days,
        limit=limit,
    )
    pack = await create_internalization_pack(db, draft=draft)
    pack.status = PACK_STATUS_APPROVED
    job = await queue_adapter_generation_job(
        db,
        pack=pack,
        trigger_kind=trigger_kind,
        runtime_policy={
            "selection_mode": RuntimeActivationSelectionMode.SEMANTIC_SKILL.value,
            "requires_adapter": True,
            "runtime_mode": "local_gpu",
            "no_fallback": True,
        },
        requested_by=requested_by,
    )
    await db.flush()
    return pack, job


async def create_internalization_pack(
    db: AsyncSession,
    *,
    draft: InternalizationPackDraft,
) -> InternalizationPack:
    """Persist an internalization pack draft."""

    pack = InternalizationPack(
        business_profile_id=draft.business_profile_id,
        scope_type=draft.scope_type,
        scope_key=draft.scope_key,
        base_skill_id=draft.base_skill_id,
        base_skill_version=draft.base_skill_version,
        base_model_id=draft.base_model_id,
        pack_version=draft.pack_version,
        title=draft.title,
        summary=draft.summary,
        source_kind=draft.source_kind,
        source_refs=draft.source_refs,
        compiled_input=draft.compiled_input,
        status=draft.status,
        promotion_reason=draft.promotion_reason,
        quality_score=draft.quality_score,
        created_by=draft.created_by,
        approved_by=draft.approved_by,
        created_at=draft.created_at,
        approved_at=draft.approved_at,
        supersedes_pack_id=draft.supersedes_pack_id,
    )
    db.add(pack)
    await db.flush()
    return pack


async def queue_adapter_generation_job(
    db: AsyncSession,
    *,
    pack: InternalizationPack | UUID,
    trigger_kind: str = "manual",
    runtime_policy: dict[str, Any] | None = None,
    requested_by: UUID | None = None,
) -> AdapterGenerationJob:
    """Queue a generation job for a pack."""

    pack_row = await _resolve_pack(db, pack)
    payload = _pack_payload(pack_row)
    job = AdapterGenerationJob(
        internalization_pack_id=pack_row.id,
        business_profile_id=pack_row.business_profile_id,
        scope_type=pack_row.scope_type,
        scope_key=pack_row.scope_key,
        base_skill_id=pack_row.base_skill_id,
        base_skill_version=pack_row.base_skill_version,
        base_model_id=pack_row.base_model_id,
        status=JOB_STATUS_QUEUED,
        trigger_kind=trigger_kind,
        input_pack_hash=stable_hash(payload),
        input_payload=payload,
        runtime_policy=_runtime_policy_payload(runtime_policy, pack_row),
        requested_by=requested_by,
    )
    db.add(job)
    await db.flush()
    return job


async def register_adapter_manifest(
    db: AsyncSession,
    *,
    pack: InternalizationPack | UUID,
    artifact_uri: str,
    artifact_hash: str,
    adapter_id: str | None = None,
    adapter_version: int | None = None,
    status: str = MANIFEST_STATUS_DRAFT,
    quality_score: float | None = None,
    validation_summary: dict[str, Any] | None = None,
    promotion_reason: str | None = None,
    supersedes_manifest_id: UUID | None = None,
    expires_at: datetime | None = None,
    source_refs: Iterable[dict[str, Any]] | None = None,
) -> AdapterManifest:
    """Persist a manifest and its source links."""

    pack_row = await _resolve_pack(db, pack)
    normalized_expires_at = expires_at
    if normalized_expires_at is not None and normalized_expires_at.tzinfo is not None:
        normalized_expires_at = normalized_expires_at.astimezone(timezone.utc).replace(tzinfo=None)
    version = adapter_version or await _next_adapter_version(
        db,
        business_profile_id=pack_row.business_profile_id,
        scope_type=pack_row.scope_type,
        scope_key=pack_row.scope_key,
    )
    manifest = AdapterManifest(
        internalization_pack_id=pack_row.id,
        business_profile_id=pack_row.business_profile_id,
        scope_type=pack_row.scope_type,
        scope_key=pack_row.scope_key,
        base_skill_id=pack_row.base_skill_id,
        base_skill_version=pack_row.base_skill_version,
        base_model_id=pack_row.base_model_id,
        adapter_version=version,
        artifact_uri=artifact_uri,
        artifact_hash=artifact_hash,
        adapter_id=adapter_id or _default_adapter_id(pack_row.scope_type, pack_row.scope_key, version),
        status=status,
        quality_score=quality_score,
        validation_summary=validation_summary or {},
        promotion_reason=promotion_reason,
        supersedes_manifest_id=supersedes_manifest_id,
        expires_at=normalized_expires_at,
    )
    db.add(manifest)
    await db.flush()

    await _write_source_links(db, manifest.id, source_refs or pack_row.source_refs)
    return manifest


async def promote_manifest(
    db: AsyncSession,
    *,
    manifest_id: UUID,
    selection_mode: str = SELECTION_MODE_SEMANTIC_SKILL,
    priority: int = 100,
    requires_adapter: bool = True,
    deactivate_previous: bool = True,
) -> RuntimeActivationPolicy:
    """Mark a manifest active and attach the runtime policy for selection."""

    manifest = await _resolve_manifest(db, manifest_id)
    if manifest.status not in {MANIFEST_STATUS_VALIDATED, MANIFEST_STATUS_ACTIVE}:
        raise ValueError(f"manifest {manifest.id} must be validated before promotion")

    if deactivate_previous:
        await _retire_prior_active_manifests(
            db,
            business_profile_id=manifest.business_profile_id,
            scope_type=manifest.scope_type,
            scope_key=manifest.scope_key,
            base_model_id=manifest.base_model_id,
            keep_manifest_id=manifest.id,
        )
        await _pause_prior_active_policies(
            db,
            business_profile_id=manifest.business_profile_id,
            scope_type=manifest.scope_type,
            scope_key=manifest.scope_key,
            base_model_id=manifest.base_model_id,
            keep_manifest_id=manifest.id,
        )

    manifest.status = MANIFEST_STATUS_ACTIVE
    manifest.activated_at = datetime.utcnow()

    policy = await _upsert_runtime_activation_policy(
        db,
        manifest=manifest,
        selection_mode=selection_mode,
        priority=priority,
        requires_adapter=requires_adapter,
    )
    await db.flush()
    return policy


async def create_runtime_activation_policy(
    db: AsyncSession,
    *,
    manifest: AdapterManifest | UUID,
    selection_mode: str = SELECTION_MODE_SEMANTIC_SKILL,
    priority: int = 100,
    requires_adapter: bool = True,
) -> RuntimeActivationPolicy:
    """Explicit policy creation without promotion side effects."""

    manifest_row = await _resolve_manifest(db, manifest)
    if manifest_row.status not in {MANIFEST_STATUS_VALIDATED, MANIFEST_STATUS_ACTIVE}:
        raise ValueError(f"manifest {manifest_row.id} must be validated before policy creation")
    if manifest_row.expires_at and manifest_row.expires_at <= datetime.utcnow():
        raise ValueError(f"manifest {manifest_row.id} is expired and cannot be activated")
    return await _upsert_runtime_activation_policy(
        db,
        manifest=manifest_row,
        selection_mode=selection_mode,
        priority=priority,
        requires_adapter=requires_adapter,
    )


async def mark_generation_job_running(
    db: AsyncSession,
    *,
    job_id: UUID,
) -> None:
    await db.execute(
        update(AdapterGenerationJob)
        .where(AdapterGenerationJob.id == job_id)
        .values(
            status=JOB_STATUS_RUNNING,
            started_at=datetime.utcnow(),
            completed_at=None,
            error_message=None,
            error_payload={},
        )
    )
    await db.flush()


async def mark_generation_job_succeeded(
    db: AsyncSession,
    *,
    job_id: UUID,
    manifest_id: UUID | None = None,
) -> None:
    values: dict[str, Any] = {
        "status": JOB_STATUS_SUCCEEDED,
        "completed_at": datetime.utcnow(),
    }
    if manifest_id:
        values["result_manifest_id"] = manifest_id
    await db.execute(
        update(AdapterGenerationJob)
        .where(AdapterGenerationJob.id == job_id)
        .values(**values)
    )
    await db.flush()


async def mark_generation_job_failed(
    db: AsyncSession,
    *,
    job_id: UUID,
    error_message: str,
    error_payload: dict[str, Any] | None = None,
) -> None:
    await db.execute(
        update(AdapterGenerationJob)
        .where(AdapterGenerationJob.id == job_id)
        .values(
            status=JOB_STATUS_FAILED,
            error_message=error_message,
            error_payload=error_payload or {},
            completed_at=datetime.utcnow(),
        )
    )
    await db.flush()


async def mark_generation_job_cancelled(
    db: AsyncSession,
    *,
    job_id: UUID,
    error_message: str,
    error_payload: dict[str, Any] | None = None,
) -> None:
    """Mark a job cancelled so it stops being re-leased by the dispatcher.

    Use this when retrying is pointless — e.g. HybrIE has surfaced a
    configuration error that won't resolve by retrying the same payload.
    """
    from app.services.adapter_control_plane import JOB_STATUS_CANCELLED

    await db.execute(
        update(AdapterGenerationJob)
        .where(AdapterGenerationJob.id == job_id)
        .values(
            status=JOB_STATUS_CANCELLED,
            error_message=error_message,
            error_payload=error_payload or {},
            completed_at=datetime.utcnow(),
        )
    )
    await db.flush()


async def _resolve_pack(db: AsyncSession, pack: InternalizationPack | UUID) -> InternalizationPack:
    if isinstance(pack, InternalizationPack):
        return pack
    result = await db.execute(
        select(InternalizationPack).where(InternalizationPack.id == pack)
    )
    row = result.scalar_one_or_none()
    if not row:
        raise ValueError(f"unknown internalization_pack_id: {pack}")
    return row


async def _resolve_manifest(db: AsyncSession, manifest: AdapterManifest | UUID) -> AdapterManifest:
    if isinstance(manifest, AdapterManifest):
        return manifest
    result = await db.execute(
        select(AdapterManifest).where(AdapterManifest.id == manifest)
    )
    row = result.scalar_one_or_none()
    if not row:
        raise ValueError(f"unknown adapter_manifest_id: {manifest}")
    return row


async def _next_adapter_version(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    scope_type: str,
    scope_key: str,
) -> int:
    result = await db.execute(
        select(func.coalesce(func.max(AdapterManifest.adapter_version), 0)).where(
            AdapterManifest.business_profile_id == business_profile_id,
            AdapterManifest.scope_type == scope_type,
            AdapterManifest.scope_key == scope_key,
        )
    )
    return int(result.scalar_one() or 0) + 1


async def _write_source_links(
    db: AsyncSession,
    manifest_id: UUID,
    source_refs: Iterable[dict[str, Any]] | None,
) -> None:
    if not source_refs:
        return
    for ref in source_refs:
        source_type = str(ref.get("source_type") or "")
        source_id = str(ref.get("source_id") or "")
        role = str(ref.get("role") or "source")
        if not source_type or not source_id:
            continue
        link = AdapterSourceLink(
            adapter_manifest_id=manifest_id,
            source_type=source_type,
            source_id=source_id,
            role=role,
            weight=ref.get("weight"),
            metadata_=ref.get("metadata") or {},
        )
        db.add(link)
    await db.flush()


async def _upsert_runtime_activation_policy(
    db: AsyncSession,
    *,
    manifest: AdapterManifest,
    selection_mode: str,
    priority: int,
    requires_adapter: bool,
) -> RuntimeActivationPolicy:
    existing = await db.execute(
        select(RuntimeActivationPolicy).where(
            RuntimeActivationPolicy.business_profile_id == manifest.business_profile_id,
            RuntimeActivationPolicy.scope_type == manifest.scope_type,
            RuntimeActivationPolicy.scope_key == manifest.scope_key,
            RuntimeActivationPolicy.base_model_id == manifest.base_model_id,
            RuntimeActivationPolicy.manifest_id == manifest.id,
        )
    )
    policy = existing.scalar_one_or_none()
    if policy:
        policy.base_skill_id = manifest.base_skill_id
        policy.status = POLICY_STATUS_ACTIVE
        policy.requires_adapter = requires_adapter
        policy.selection_mode = selection_mode
        policy.priority = priority
        policy.updated_at = datetime.utcnow()
        await db.flush()
        return policy

    policy = RuntimeActivationPolicy(
        business_profile_id=manifest.business_profile_id,
        scope_type=manifest.scope_type,
        scope_key=manifest.scope_key,
        base_skill_id=manifest.base_skill_id,
        base_model_id=manifest.base_model_id,
        manifest_id=manifest.id,
        status=POLICY_STATUS_ACTIVE,
        requires_adapter=requires_adapter,
        selection_mode=selection_mode,
        priority=priority,
    )
    db.add(policy)
    await db.flush()
    return policy


async def _retire_prior_active_manifests(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    scope_type: str,
    scope_key: str,
    base_model_id: str,
    keep_manifest_id: UUID,
) -> None:
    await db.execute(
        update(AdapterManifest)
        .where(
            AdapterManifest.business_profile_id == business_profile_id,
            AdapterManifest.scope_type == scope_type,
            AdapterManifest.scope_key == scope_key,
            AdapterManifest.base_model_id == base_model_id,
            AdapterManifest.id != keep_manifest_id,
            AdapterManifest.status == MANIFEST_STATUS_ACTIVE,
        )
        .values(status=AdapterManifestStatus.DEPRECATED.value)
    )
    await db.flush()


async def _pause_prior_active_policies(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    scope_type: str,
    scope_key: str,
    base_model_id: str,
    keep_manifest_id: UUID,
) -> None:
    await db.execute(
        update(RuntimeActivationPolicy)
        .where(
            RuntimeActivationPolicy.business_profile_id == business_profile_id,
            RuntimeActivationPolicy.scope_type == scope_type,
            RuntimeActivationPolicy.scope_key == scope_key,
            RuntimeActivationPolicy.base_model_id == base_model_id,
            RuntimeActivationPolicy.manifest_id != keep_manifest_id,
            RuntimeActivationPolicy.status == POLICY_STATUS_ACTIVE,
        )
        .values(status=RuntimeActivationPolicyStatus.PAUSED.value)
    )
    await db.flush()


def _pack_payload(pack: InternalizationPack) -> dict[str, Any]:
    return {
        "id": str(pack.id),
        "business_profile_id": str(pack.business_profile_id),
        "scope_type": pack.scope_type,
        "scope_key": pack.scope_key,
        "base_skill_id": pack.base_skill_id,
        "base_skill_version": pack.base_skill_version,
        "base_model_id": pack.base_model_id,
        "pack_version": pack.pack_version,
        "title": pack.title,
        "summary": pack.summary,
        "source_kind": pack.source_kind,
        "source_refs": pack.source_refs or [],
        "compiled_input": pack.compiled_input or {},
        "status": pack.status,
        "promotion_reason": pack.promotion_reason,
        "quality_score": pack.quality_score,
        "created_by": str(pack.created_by) if pack.created_by else None,
        "approved_by": str(pack.approved_by) if pack.approved_by else None,
        "supersedes_pack_id": str(pack.supersedes_pack_id) if pack.supersedes_pack_id else None,
        "created_at": pack.created_at.isoformat() if pack.created_at else None,
        "approved_at": pack.approved_at.isoformat() if pack.approved_at else None,
    }


def _runtime_policy_payload(runtime_policy: dict[str, Any] | None, pack: InternalizationPack) -> dict[str, Any]:
    policy = dict(runtime_policy or {})
    policy.setdefault("business_profile_id", str(pack.business_profile_id))
    policy.setdefault("scope_type", pack.scope_type)
    policy.setdefault("scope_key", pack.scope_key)
    policy.setdefault("base_skill_id", pack.base_skill_id)
    policy.setdefault("base_skill_version", pack.base_skill_version)
    policy.setdefault("base_model_id", pack.base_model_id)
    policy.setdefault("requires_adapter", True)
    policy.setdefault(
        "selection_mode",
        SELECTION_MODE_SEMANTIC_BUSINESS_SCOPE
        if pack.scope_type == "business_pattern_pack"
        else SELECTION_MODE_SEMANTIC_SKILL,
    )
    policy.setdefault("runtime_mode", "local_gpu")
    policy.setdefault("no_fallback", True)
    return policy


def _default_adapter_id(scope_type: str, scope_key: str, adapter_version: int) -> str:
    digest = stable_hash({"scope_type": scope_type, "scope_key": scope_key, "adapter_version": adapter_version})
    return f"adapter-{digest[:16]}"
