from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import uuid
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, or_, select, update

from app.core.config import settings
from app.core.database import get_async_session
from app.models.adaptive_execution import AdapterGenerationJob, InternalizationPack
from app.services.adapter_control_plane import (
    JOB_STATUS_CANCELLED,
    JOB_STATUS_FAILED,
    JOB_STATUS_QUEUED,
    JOB_STATUS_RUNNING,
    PACK_STATUS_APPROVED,
    PACK_STATUS_COMPILED,
    PACK_STATUS_COMPILING,
)
from app.services.adapter_promotion_service import (
    mark_generation_job_cancelled,
    mark_generation_job_failed,
    mark_generation_job_running,
    mark_generation_job_succeeded,
    promote_manifest,
    register_adapter_manifest,
)
from app.services.adapter_validation_service import mark_manifest_validated
from app.services.choreo_runtime import choreo
from app.services.hybrie_d2l_client import (
    HybrieD2LClient,
    HybrieD2LError,
    HybrieD2LInternalizeResult,
    resolve_peer_hybrie_base_url,
)
from app.services.workspace_peer_scheduler import (
    PLATFORM_MODEL_MODE_D2L_ONLY,
    select_workspace_peer_execution_plan,
)

logger = logging.getLogger(__name__)
_HYBRIE_EXISTING_ADAPTER_RE = re.compile(r"adapter '([^']+)' already exists")
# Errors that indicate retrying is pointless until HybrIE itself is reconfigured.
# These are surfaced as 503 by the HybrIE service and there is no per-job remedy.
_HYBRIE_UNRECOVERABLE_CONFIG_PATTERNS: tuple[str, ...] = (
    "native adapter checkpoint is not configured",
)


def _is_hybrie_unrecoverable_config_error(exc: HybrieD2LError) -> bool:
    text = str(exc).lower()
    return any(pat in text for pat in _HYBRIE_UNRECOVERABLE_CONFIG_PATTERNS)


def _serialize_internalization_document(pack: InternalizationPack) -> str:
    compiled_input = dict(pack.compiled_input or {})
    source_refs = list(pack.source_refs or [])
    payload = {
        "pack": {
            "id": str(pack.id),
            "title": pack.title,
            "summary": pack.summary,
            "scope_type": pack.scope_type,
            "scope_key": pack.scope_key,
            "base_skill_id": pack.base_skill_id,
            "base_skill_version": pack.base_skill_version,
            "base_model_id": pack.base_model_id,
            "pack_version": pack.pack_version,
            "promotion_reason": pack.promotion_reason,
            "quality_score": pack.quality_score,
            "source_kind": pack.source_kind,
        },
        "compiled_input": compiled_input,
        "source_refs": source_refs,
    }
    return json.dumps(payload, indent=2, sort_keys=True, default=str)


def _parse_iso_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    normalized = value.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        return None


def _selection_mode_from_scope(scope_type: str) -> str:
    if scope_type == "business_pattern_pack":
        return "semantic_business_scope"
    return "semantic_skill"


def _existing_adapter_id_from_error(message: str) -> str | None:
    match = _HYBRIE_EXISTING_ADAPTER_RE.search(str(message or ""))
    if not match:
        return None
    adapter_id = str(match.group(1) or "").strip()
    return adapter_id or None


def _document_sha256(document_text: str) -> str:
    return hashlib.sha256(document_text.encode("utf-8")).hexdigest()


async def process_adapter_generation_job(
    job_id: UUID,
    *,
    client: HybrieD2LClient | None = None,
) -> dict[str, Any]:
    timeout_seconds = float(getattr(settings, "ADAPTIVE_EXECUTION_GENERATION_TIMEOUT_SECONDS", 1200) or 1200)
    client = client or HybrieD2LClient(timeout_seconds=timeout_seconds)

    serialized_document: str | None = None

    async with get_async_session() as db:
        result = await db.execute(
            select(AdapterGenerationJob, InternalizationPack)
            .join(InternalizationPack, AdapterGenerationJob.internalization_pack_id == InternalizationPack.id)
            .where(AdapterGenerationJob.id == job_id)
        )
        row = result.first()
        if row is None:
            return {"processed": False, "reason": "job_not_found", "job_id": str(job_id)}
        job, pack = row
        if job.status not in {JOB_STATUS_QUEUED, JOB_STATUS_FAILED}:
            return {
                "processed": False,
                "reason": f"job_status={job.status}",
                "job_id": str(job_id),
            }
        peer_execution_plan = await select_workspace_peer_execution_plan(
            db,
            business_profile_id=pack.business_profile_id,
            platform_model_mode=PLATFORM_MODEL_MODE_D2L_ONLY,
        )
        runtime_policy = dict(job.runtime_policy or {})
        direct_peer_base_url = None
        if peer_execution_plan is not None:
            direct_peer_base_url = await resolve_peer_hybrie_base_url(
                peer_id=peer_execution_plan.peer_id,
                timeout_seconds=min(timeout_seconds, 5.0),
                transport=client.transport,
            )
            runtime_policy["execution_mode"] = "direct" if direct_peer_base_url else "dispatch"
            runtime_policy["runtime_mode"] = peer_execution_plan.runtime_mode
            runtime_policy["peer_execution"] = {
                **peer_execution_plan.as_metadata(),
                "hybrie_base_url": direct_peer_base_url,
            }
        else:
            runtime_policy["execution_mode"] = str(runtime_policy.get("execution_mode") or "local")
            runtime_policy.pop("peer_execution", None)
        job.runtime_policy = runtime_policy
        serialized_document = _serialize_internalization_document(pack)
        await mark_generation_job_running(db, job_id=job.id)
        pack.status = PACK_STATUS_COMPILING
        await db.commit()
        # D2L internalization is a local-only HybrIE route. Peer routing is
        # determined by the resolved base URL and/or preferred peer header.
        execution_mode = "local"
        preferred_peer_id = (
            peer_execution_plan.peer_id if peer_execution_plan is not None and not direct_peer_base_url else None
        )
        effective_client = (
            HybrieD2LClient(
                base_url=direct_peer_base_url,
                api_key=client.api_key,
                timeout_seconds=client.timeout_seconds,
                transport=client.transport,
            )
            if direct_peer_base_url
            else client
        )

    try:
        internalize_result = await effective_client.internalize_document(
            document_text=serialized_document or _serialize_internalization_document(pack),
            name=pack.title,
            session_key=f"pack:{pack.id}:job:{job.id}",
            ttl_seconds=int(getattr(settings, "ADAPTIVE_EXECUTION_INTERNALIZATION_TTL_SECONDS", 21600) or 21600),
            pin=False,
            execution_mode=execution_mode,
            preferred_peer_id=preferred_peer_id,
        )
        adapter_record = await effective_client.get_adapter(internalize_result.adapter_id)
        await client.push_conditioning(
            adapter_id=adapter_record.adapter_id,
            source_document=serialized_document or _serialize_internalization_document(pack),
            scope_type=pack.scope_type,
            scope_key=pack.scope_key,
            ttl_seconds=int(getattr(settings, "ADAPTIVE_EXECUTION_INTERNALIZATION_TTL_SECONDS", 21600) or 21600),
        )
    except HybrieD2LError as exc:
        existing_adapter_id = _existing_adapter_id_from_error(str(exc))
        if existing_adapter_id:
            adapter_record = await effective_client.get_adapter(existing_adapter_id)
            await client.push_conditioning(
                adapter_id=adapter_record.adapter_id,
                source_document=serialized_document or _serialize_internalization_document(pack),
                scope_type=pack.scope_type,
                scope_key=pack.scope_key,
                ttl_seconds=int(getattr(settings, "ADAPTIVE_EXECUTION_INTERNALIZATION_TTL_SECONDS", 21600) or 21600),
            )
            internalize_result = HybrieD2LInternalizeResult(
                adapter_id=adapter_record.adapter_id,
                adapter_version=adapter_record.adapter_version,
                model=adapter_record.base_model,
                doc_sha256=_document_sha256(serialized_document or _serialize_internalization_document(pack)),
                target_modules=adapter_record.target_modules,
                expires_at=None,
                backends=[{"backend": "local-d2l", "state": "reused", "error": "adapter already existed"}],
                chat_hints={
                    "model": adapter_record.base_model,
                    "x-hybrie-adapter-id": adapter_record.adapter_id,
                },
            )
        else:
            unrecoverable = _is_hybrie_unrecoverable_config_error(exc)
            async with get_async_session() as db:
                result = await db.execute(
                    select(AdapterGenerationJob, InternalizationPack)
                    .join(InternalizationPack, AdapterGenerationJob.internalization_pack_id == InternalizationPack.id)
                    .where(AdapterGenerationJob.id == job_id)
                )
                row = result.first()
                if row is not None:
                    job, pack = row
                    pack.status = PACK_STATUS_APPROVED
                    if unrecoverable:
                        # Stop the per-minute retry loop — the dispatcher only re-leases
                        # 'queued' and 'failed' jobs, so cancelling parks the job until
                        # someone explicitly resets it once HybrIE is fixed.
                        await mark_generation_job_cancelled(
                            db,
                            job_id=job.id,
                            error_message=str(exc),
                            error_payload={
                                "error_class": exc.__class__.__name__,
                                "reason": "hybrie_unrecoverable_config",
                            },
                        )
                    else:
                        await mark_generation_job_failed(
                            db,
                            job_id=job.id,
                            error_message=str(exc),
                            error_payload={"error_class": exc.__class__.__name__},
                        )
                    await db.commit()
            log_level = logger.error if unrecoverable else logger.warning
            log_level(
                "adaptive_execution_generation: job %s %s: %s",
                job_id,
                "cancelled (hybrie unrecoverable config)" if unrecoverable else "failed",
                exc,
            )
            return {"processed": False, "job_id": str(job_id), "error": str(exc)}

    artifact_hash = adapter_record.checksum or ""
    if not adapter_record.artifact_ref or not artifact_hash:
        error_message = "HybrIE adapter registry returned incomplete artifact metadata"
        async with get_async_session() as db:
            result = await db.execute(
                select(AdapterGenerationJob, InternalizationPack)
                .join(InternalizationPack, AdapterGenerationJob.internalization_pack_id == InternalizationPack.id)
                .where(AdapterGenerationJob.id == job_id)
            )
            row = result.first()
            if row is not None:
                job, pack = row
                pack.status = PACK_STATUS_APPROVED
                await mark_generation_job_failed(
                    db,
                    job_id=job.id,
                    error_message=error_message,
                    error_payload={"adapter_id": adapter_record.adapter_id},
                )
                await db.commit()
        return {"processed": False, "job_id": str(job_id), "error": error_message}

    async with get_async_session() as db:
        result = await db.execute(
            select(AdapterGenerationJob, InternalizationPack)
            .join(InternalizationPack, AdapterGenerationJob.internalization_pack_id == InternalizationPack.id)
            .where(AdapterGenerationJob.id == job_id)
        )
        row = result.first()
        if row is None:
            return {"processed": False, "reason": "job_disappeared", "job_id": str(job_id)}
        job, pack = row

        try:
            manifest = await register_adapter_manifest(
                db,
                pack=pack,
                artifact_uri=adapter_record.artifact_ref,
                artifact_hash=artifact_hash,
                adapter_id=adapter_record.adapter_id,
                adapter_version=int(adapter_record.adapter_version or 0) if adapter_record.adapter_version else None,
                quality_score=pack.quality_score,
                validation_summary={
                    "hybrie_internalize": {
                        "adapter_version": internalize_result.adapter_version,
                        "register_spec": {
                            "base_model": adapter_record.base_model,
                            "rank": adapter_record.rank,
                            "alpha": adapter_record.alpha,
                            "target_modules": adapter_record.target_modules,
                            "artifact_ref": adapter_record.artifact_ref,
                            "checksum": artifact_hash,
                        },
                        "doc_sha256": internalize_result.doc_sha256,
                        "target_modules": internalize_result.target_modules,
                        "backends": internalize_result.backends,
                    }
                },
                promotion_reason=pack.promotion_reason,
                expires_at=_parse_iso_timestamp(internalize_result.expires_at),
            )
            await mark_manifest_validated(
                db,
                adapter_manifest_id=manifest.id,
                score=pack.quality_score,
                report={
                    "validator": "hybrie_internalize",
                    "adapter_id": adapter_record.adapter_id,
                    "register_spec": {
                        "base_model": adapter_record.base_model,
                        "rank": adapter_record.rank,
                        "alpha": adapter_record.alpha,
                        "target_modules": adapter_record.target_modules,
                        "artifact_ref": adapter_record.artifact_ref,
                        "checksum": artifact_hash,
                    },
                    "artifact_uri": adapter_record.artifact_ref,
                    "artifact_hash": artifact_hash,
                    "target_modules": adapter_record.target_modules,
                    "backends": adapter_record.backend_states,
                },
                validator_kind="smoke_runtime_load",
            )
            policy = await promote_manifest(
                db,
                manifest_id=manifest.id,
                selection_mode=str((job.runtime_policy or {}).get("selection_mode") or _selection_mode_from_scope(pack.scope_type)),
                priority=int((job.runtime_policy or {}).get("priority") or 100),
                requires_adapter=bool((job.runtime_policy or {}).get("requires_adapter", True)),
                deactivate_previous=True,
            )
            await mark_generation_job_succeeded(db, job_id=job.id, manifest_id=manifest.id)
            pack.status = PACK_STATUS_COMPILED
            await db.commit()
        except Exception as exc:  # noqa: BLE001
            await db.rollback()
            async with get_async_session() as failure_db:
                result = await failure_db.execute(
                    select(AdapterGenerationJob, InternalizationPack)
                    .join(InternalizationPack, AdapterGenerationJob.internalization_pack_id == InternalizationPack.id)
                    .where(AdapterGenerationJob.id == job_id)
                )
                row = result.first()
                if row is not None:
                    failed_job, failed_pack = row
                    failed_pack.status = PACK_STATUS_APPROVED
                    await mark_generation_job_failed(
                        failure_db,
                        job_id=failed_job.id,
                        error_message=str(exc),
                        error_payload={"error_class": exc.__class__.__name__},
                    )
                    await failure_db.commit()
            logger.exception("adaptive_execution_generation: failed to persist manifest for job %s", job_id)
            return {"processed": False, "job_id": str(job_id), "error": str(exc)}

    return {
        "processed": True,
        "job_id": str(job_id),
        "manifest_id": str(manifest.id),
        "policy_id": str(policy.id),
        "adapter_id": adapter_record.adapter_id,
    }


async def dispatch_pending_adapter_generation_jobs(batch_size: int | None = None) -> int:
    limit = int(batch_size or getattr(settings, "ADAPTIVE_EXECUTION_GENERATION_BATCH_SIZE", 5) or 5)
    await expire_stale_running_adapter_generation_jobs()
    await expire_stale_failed_adapter_generation_jobs()
    async with get_async_session() as db:
        result = await db.execute(
            select(AdapterGenerationJob.id)
            .where(
                AdapterGenerationJob.status.in_([JOB_STATUS_QUEUED, JOB_STATUS_FAILED]),
                or_(AdapterGenerationJob.completed_at.is_(None), AdapterGenerationJob.status == JOB_STATUS_FAILED),
            )
            .order_by(AdapterGenerationJob.created_at.asc())
            .limit(limit)
        )
        job_ids = list(result.scalars().all())

    processed = 0
    for job_id in job_ids:
        result = await process_adapter_generation_job(job_id)
        if result.get("processed"):
            processed += 1
    return processed


async def expire_stale_running_adapter_generation_jobs() -> int:
    timeout_seconds = max(
        60,
        int(getattr(settings, "ADAPTIVE_EXECUTION_GENERATION_TIMEOUT_SECONDS", 1200) or 1200),
    )
    cutoff = datetime.utcnow() - timedelta(seconds=timeout_seconds)
    async with get_async_session() as db:
        result = await db.execute(
            update(AdapterGenerationJob)
            .where(
                AdapterGenerationJob.status == JOB_STATUS_RUNNING,
                or_(
                    AdapterGenerationJob.started_at <= cutoff,
                    and_(AdapterGenerationJob.started_at.is_(None), AdapterGenerationJob.created_at <= cutoff),
                ),
            )
            .values(
                status=JOB_STATUS_CANCELLED,
                completed_at=datetime.utcnow(),
            )
        )
        await db.commit()
        expired = int(getattr(result, "rowcount", 0) or 0)
    if expired:
        logger.info("Adaptive execution generation dispatcher cancelled %s stale running job(s)", expired)
    return expired


async def expire_stale_failed_adapter_generation_jobs() -> int:
    ttl_hours = int(getattr(settings, "ADAPTIVE_EXECUTION_FAILED_RETRY_TTL_HOURS", 24) or 24)
    cutoff = datetime.utcnow() - timedelta(hours=max(1, ttl_hours))
    async with get_async_session() as db:
        result = await db.execute(
            update(AdapterGenerationJob)
            .where(
                AdapterGenerationJob.status == JOB_STATUS_FAILED,
                AdapterGenerationJob.created_at <= cutoff,
            )
            .values(
                status=JOB_STATUS_CANCELLED,
                completed_at=datetime.utcnow(),
            )
        )
        await db.commit()
        expired = int(getattr(result, "rowcount", 0) or 0)
    if expired:
        logger.info("Adaptive execution generation dispatcher cancelled %s stale failed job(s)", expired)
    return expired


@choreo.function(
    "process-adapter-generation-jobs",
    trigger="adaptive_execution.adapter_generation_due",
    retries=0,
    timeout=1800,
    concurrency=1,
)
async def process_adapter_generation_jobs(ctx, step):
    job_id_raw = (ctx.data or {}).get("job_id")
    if job_id_raw:
        job_result = await step.run(
            f"process-adapter-generation-job-{job_id_raw}",
            lambda: process_adapter_generation_job(UUID(str(job_id_raw))),
        )
        return job_result

    batch_size = int((ctx.data or {}).get("batch_size") or getattr(settings, "ADAPTIVE_EXECUTION_GENERATION_BATCH_SIZE", 5) or 5)
    processed = await step.run(
        "process-adapter-generation-jobs",
        lambda: dispatch_pending_adapter_generation_jobs(batch_size),
    )
    return {"processed": int(processed or 0)}


async def emit_adapter_generation_due(*, job_id: UUID | None = None, batch_size: int | None = None) -> None:
    payload: dict[str, Any] = {
        "triggered_at": datetime.utcnow().isoformat(),
        "batch_size": int(batch_size or getattr(settings, "ADAPTIVE_EXECUTION_GENERATION_BATCH_SIZE", 5) or 5),
    }
    if job_id is not None:
        payload["job_id"] = str(job_id)
    await choreo.send(
        "adaptive_execution.adapter_generation_due",
        payload,
        idempotency_key=f"adaptive-execution-generation:{job_id or uuid.uuid4()}",
    )


async def start_adapter_generation_dispatcher() -> None:
    poll_interval = max(10, int(getattr(settings, "ADAPTIVE_EXECUTION_GENERATION_POLL_INTERVAL_SECONDS", 60) or 60))
    logger.info("Adaptive execution generation dispatcher starting (poll=%ss)", poll_interval)
    while True:
        try:
            processed = await dispatch_pending_adapter_generation_jobs()
            if processed:
                logger.info("Adaptive execution generation dispatcher processed %s job(s)", processed)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.error("Adaptive execution generation dispatcher failed: %s", exc, exc_info=True)
        await asyncio.sleep(poll_interval)
