from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.adaptive_execution import AdapterManifest, AdapterManifestStatus
from app.services.adapter_registry_service import get_manifest_by_id
from app.services.hybrie_d2l_client import (
    HybrieAdapterRecord,
    HybrieD2LClient,
    HybrieD2LError,
    resolve_peer_hybrie_base_url,
)
from app.services.hybrie_endpoints import resolve_hybrie_base_urls

logger = logging.getLogger(__name__)


class AdapterRuntimeSyncError(RuntimeError):
    """Raised when Stimulir cannot rehydrate an adapter into a live HybrIE runtime."""


@dataclass(frozen=True)
class AdapterRuntimeRegistrationSpec:
    adapter_id: str
    version: str | None
    base_model: str
    rank: int
    alpha: float
    target_modules: list[str]
    artifact_ref: str
    checksum: str | None
    pinned: bool = False

    def as_payload(self) -> dict[str, Any]:
        return {
            "adapter_id": self.adapter_id,
            "version": self.version,
            "base_model": self.base_model,
            "rank": self.rank,
            "alpha": self.alpha,
            "target_modules": list(self.target_modules),
            "artifact_ref": self.artifact_ref,
            "checksum": self.checksum,
            "pinned": self.pinned,
        }


async def ensure_selection_adapter_registered(
    db: AsyncSession,
    *,
    selection: Any,
    client: HybrieD2LClient | None = None,
) -> HybrieAdapterRecord:
    manifest_id = getattr(selection, "manifest_id", None)
    business_profile_id = getattr(selection, "business_profile_id", None)
    if manifest_id is None:
        raise AdapterRuntimeSyncError("adaptive selection is missing manifest_id")

    manifest = await get_manifest_by_id(
        db,
        manifest_id=manifest_id,
        business_profile_id=business_profile_id,
    )
    if manifest is None:
        raise AdapterRuntimeSyncError(f"adapter manifest {manifest_id} no longer exists")

    base_client = client or HybrieD2LClient()
    target_base_url = await _selection_target_base_url(selection=selection, client=base_client)
    return await ensure_manifest_registered(
        db,
        manifest=manifest,
        base_url=target_base_url,
        client=base_client,
    )


async def ensure_manifest_registered(
    db: AsyncSession,
    *,
    manifest: AdapterManifest,
    base_url: str | None = None,
    client: HybrieD2LClient | None = None,
) -> HybrieAdapterRecord:
    effective_client = _client_for_base_url(base_url=base_url, client=client)

    try:
        adapter = await effective_client.get_adapter(manifest.adapter_id)
    except HybrieD2LError as exc:
        if exc.status_code != 404:
            raise AdapterRuntimeSyncError(
                f"failed to inspect adapter '{manifest.adapter_id}' on {effective_client.base_url}: {exc}"
            ) from exc
        spec = await _resolve_registration_spec(db, manifest)
        try:
            adapter = await effective_client.register_adapter(
                adapter_id=spec.adapter_id,
                version=spec.version,
                base_model=spec.base_model,
                rank=spec.rank,
                alpha=spec.alpha,
                target_modules=spec.target_modules,
                artifact_ref=spec.artifact_ref,
                checksum=spec.checksum,
                pinned=spec.pinned,
            )
        except HybrieD2LError as register_exc:
            raise AdapterRuntimeSyncError(
                f"failed to register adapter '{manifest.adapter_id}' on {effective_client.base_url}: {register_exc}"
            ) from register_exc
    await _persist_registration_spec_from_adapter(db, manifest, adapter)
    return adapter


async def sync_active_adapter_manifests_to_hybrie(
    db: AsyncSession,
    *,
    client: HybrieD2LClient | None = None,
) -> dict[str, Any]:
    result = await db.execute(
        select(AdapterManifest).where(
            AdapterManifest.status == AdapterManifestStatus.ACTIVE.value,
            or_(AdapterManifest.expires_at.is_(None), AdapterManifest.expires_at > datetime.utcnow()),
        )
    )
    manifests = list(result.scalars().all())
    candidate_base_urls = resolve_hybrie_base_urls((client.base_url if client else None))
    sync_timeout_seconds = min(float(client.timeout_seconds) if client else 5.0, 5.0)
    sync_transport = client.transport if client else None
    sync_api_key = client.api_key if client else None

    synced: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []
    for base_url in candidate_base_urls:
        effective_client = HybrieD2LClient(
            base_url=base_url,
            api_key=sync_api_key,
            timeout_seconds=sync_timeout_seconds,
            transport=sync_transport,
        )
        try:
            # Startup sync should not block API liveness on dead fallback targets.
            await effective_client.adapter_status()
        except HybrieD2LError as exc:
            logger.warning(
                "adaptive adapter runtime sync skipping unreachable base_url=%s: %s",
                base_url,
                exc,
            )
            errors.append(
                {
                    "base_url": base_url,
                    "manifest_id": "*",
                    "error": f"unreachable runtime: {exc}",
                }
            )
            continue
        for manifest in manifests:
            try:
                adapter = await ensure_manifest_registered(
                    db,
                    manifest=manifest,
                    base_url=base_url,
                    client=effective_client,
                )
                synced.append(
                    {
                        "base_url": base_url,
                        "manifest_id": str(manifest.id),
                        "adapter_id": adapter.adapter_id,
                    }
                )
            except AdapterRuntimeSyncError as exc:
                logger.warning(
                    "adaptive adapter runtime sync failed for manifest=%s base_url=%s: %s",
                    manifest.id,
                    base_url,
                    exc,
                )
                errors.append(
                    {
                        "base_url": base_url,
                        "manifest_id": str(manifest.id),
                        "error": str(exc),
                    }
                )
    return {
        "manifests": len(manifests),
        "targets": len(candidate_base_urls),
        "synced": synced,
        "errors": errors,
    }


async def _selection_target_base_url(
    *,
    selection: Any,
    client: HybrieD2LClient,
) -> str:
    runtime_context = getattr(selection, "runtime_context", None) or {}
    peer_execution = runtime_context.get("peer_execution")
    if not isinstance(peer_execution, dict):
        return client.base_url

    peer_id = str(peer_execution.get("peer_id") or "").strip()
    if not peer_id:
        return client.base_url

    direct_peer_base_url = await resolve_peer_hybrie_base_url(
        peer_id=peer_id,
        candidates=resolve_hybrie_base_urls(client.base_url),
        timeout_seconds=min(float(client.timeout_seconds), 5.0),
        transport=client.transport,
    )
    if not direct_peer_base_url:
        raise AdapterRuntimeSyncError(
            f"no reachable HybrIE runtime matched peer '{peer_id}' for adapter rehydration"
        )
    return direct_peer_base_url


def _client_for_base_url(*, base_url: str | None, client: HybrieD2LClient | None) -> HybrieD2LClient:
    if client is None:
        return HybrieD2LClient(base_url=base_url)
    normalized = str(base_url or client.base_url).strip()
    if normalized.rstrip("/") == client.base_url.rstrip("/"):
        return client
    return HybrieD2LClient(
        base_url=normalized,
        api_key=client.api_key,
        timeout_seconds=client.timeout_seconds,
        transport=client.transport,
    )


async def _resolve_registration_spec(
    db: AsyncSession,
    manifest: AdapterManifest,
) -> AdapterRuntimeRegistrationSpec:
    spec = _spec_from_validation_summary(manifest)
    if spec is None:
        spec = _spec_from_artifact_config(manifest)
    await _persist_registration_spec(db, manifest, spec)
    return spec


def _spec_from_validation_summary(manifest: AdapterManifest) -> AdapterRuntimeRegistrationSpec | None:
    summary = dict(manifest.validation_summary or {})
    candidate_blocks: list[dict[str, Any]] = []

    hybrie_internalize = summary.get("hybrie_internalize")
    if isinstance(hybrie_internalize, dict):
        candidate_blocks.append(dict(hybrie_internalize.get("register_spec") or {}))

    smoke_runtime_load = summary.get("smoke_runtime_load")
    if isinstance(smoke_runtime_load, dict):
        report = smoke_runtime_load.get("report")
        if isinstance(report, dict):
            candidate_blocks.append(dict(report.get("register_spec") or {}))
            candidate_blocks.append(dict(report))

    for candidate in candidate_blocks:
        spec = _spec_from_mapping(manifest, candidate)
        if spec is not None:
            return spec
    return None


def _spec_from_artifact_config(manifest: AdapterManifest) -> AdapterRuntimeRegistrationSpec:
    artifact_path = Path(str(manifest.artifact_uri or "").strip())
    if not artifact_path.exists():
        raise AdapterRuntimeSyncError(
            f"adapter artifact path is not readable from backend: {artifact_path}"
        )

    config_path = artifact_path.parent / "adapter_config.json"
    if not config_path.exists():
        raise AdapterRuntimeSyncError(
            f"adapter config is missing for manifest {manifest.id}: {config_path}"
        )

    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AdapterRuntimeSyncError(
            f"failed to read adapter config for manifest {manifest.id}: {exc}"
        ) from exc

    spec = _spec_from_mapping(manifest, config)
    if spec is None:
        raise AdapterRuntimeSyncError(
            f"adapter config for manifest {manifest.id} is missing registration fields"
        )
    return spec


def _spec_from_mapping(
    manifest: AdapterManifest,
    payload: dict[str, Any] | None,
) -> AdapterRuntimeRegistrationSpec | None:
    mapping = dict(payload or {})
    if not mapping:
        return None

    base_model = str(
        mapping.get("base_model")
        or mapping.get("base_model_id")
        or mapping.get("base_model_name_or_path")
        or manifest.base_model_id
        or ""
    ).strip()
    target_modules = mapping.get("target_modules") or []
    rank = mapping.get("rank", mapping.get("r"))
    alpha = mapping.get("alpha", mapping.get("lora_alpha"))

    try:
        normalized_rank = int(rank)
        normalized_alpha = float(alpha)
    except (TypeError, ValueError):
        return None

    normalized_target_modules = [str(item).strip() for item in target_modules if str(item).strip()]
    if not base_model or not normalized_target_modules:
        return None

    return AdapterRuntimeRegistrationSpec(
        adapter_id=manifest.adapter_id,
        version=str(manifest.adapter_version) if manifest.adapter_version is not None else None,
        base_model=base_model,
        rank=normalized_rank,
        alpha=normalized_alpha,
        target_modules=normalized_target_modules,
        artifact_ref=manifest.artifact_uri,
        checksum=manifest.artifact_hash or None,
        pinned=bool(mapping.get("pinned", False)),
    )


async def _persist_registration_spec_from_adapter(
    db: AsyncSession,
    manifest: AdapterManifest,
    adapter: HybrieAdapterRecord,
) -> None:
    spec = AdapterRuntimeRegistrationSpec(
        adapter_id=adapter.adapter_id,
        version=adapter.adapter_version or (str(manifest.adapter_version) if manifest.adapter_version is not None else None),
        base_model=adapter.base_model or manifest.base_model_id,
        rank=adapter.rank,
        alpha=adapter.alpha,
        target_modules=list(adapter.target_modules),
        artifact_ref=adapter.artifact_ref or manifest.artifact_uri,
        checksum=adapter.checksum or manifest.artifact_hash or None,
    )
    await _persist_registration_spec(db, manifest, spec)


async def _persist_registration_spec(
    db: AsyncSession,
    manifest: AdapterManifest,
    spec: AdapterRuntimeRegistrationSpec,
) -> None:
    summary = dict(manifest.validation_summary or {})
    internalize = dict(summary.get("hybrie_internalize") or {})
    if internalize.get("register_spec") == spec.as_payload():
        return
    internalize["register_spec"] = spec.as_payload()
    summary["hybrie_internalize"] = internalize
    manifest.validation_summary = summary
    await db.flush()
