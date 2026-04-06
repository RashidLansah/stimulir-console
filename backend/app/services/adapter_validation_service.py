"""Adaptive execution validation service.

Records validation outcomes for adapter manifests and, when appropriate,
promotes the manifest into the validated state.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.adaptive_execution import (
    AdapterManifest,
    AdapterManifestStatus,
    AdapterValidation,
    AdapterValidationStatus,
)
from app.services.adapter_registry_service import get_manifest_by_id

logger = logging.getLogger(__name__)


async def record_adapter_validation(
    db: AsyncSession,
    *,
    adapter_manifest_id: UUID,
    validator_kind: str,
    status: str = AdapterValidationStatus.PENDING.value,
    score: float | None = None,
    report: dict[str, Any] | None = None,
    completed_at: datetime | None = None,
    update_manifest: bool = False,
) -> AdapterValidation:
    """Insert a validation record and optionally stamp the manifest."""

    if update_manifest:
        return await apply_validation_outcome(
            db,
            adapter_manifest_id=adapter_manifest_id,
            validator_kind=validator_kind,
            passed=status == AdapterValidationStatus.PASSED.value,
            score=score,
            report=report or {},
        )

    validation = AdapterValidation(
        adapter_manifest_id=adapter_manifest_id,
        validator_kind=validator_kind,
        status=status,
        score=score,
        report=report or {},
        completed_at=completed_at,
    )
    db.add(validation)
    await db.flush()

    return validation


async def apply_validation_outcome(
    db: AsyncSession,
    *,
    adapter_manifest_id: UUID,
    validator_kind: str,
    passed: bool,
    score: float | None = None,
    report: dict[str, Any] | None = None,
) -> AdapterManifest:
    """Create a validation entry and update the manifest status."""

    validation = AdapterValidation(
        adapter_manifest_id=adapter_manifest_id,
        validator_kind=validator_kind,
        status=AdapterValidationStatus.PASSED.value if passed else AdapterValidationStatus.FAILED.value,
        score=score,
        report=report or {},
        completed_at=datetime.utcnow(),
    )
    db.add(validation)

    manifest = await get_manifest_by_id(db, manifest_id=adapter_manifest_id)
    if not manifest:
        raise ValueError(f"unknown adapter_manifest_id: {adapter_manifest_id}")

    summary = dict(manifest.validation_summary or {})
    summary[validator_kind] = {
        "passed": bool(passed),
        "score": score,
        "report": report or {},
        "completed_at": datetime.utcnow().isoformat(),
    }
    manifest.validation_summary = summary
    manifest.quality_score = score if score is not None else manifest.quality_score
    manifest.validated_at = datetime.utcnow()
    manifest.status = (
        AdapterManifestStatus.VALIDATED.value
        if passed
        else AdapterManifestStatus.FAILED.value
    )
    await db.flush()
    return manifest


async def mark_manifest_validated(
    db: AsyncSession,
    *,
    adapter_manifest_id: UUID,
    score: float | None = None,
    report: dict[str, Any] | None = None,
    validator_kind: str = "manual",
) -> AdapterManifest:
    return await apply_validation_outcome(
        db,
        adapter_manifest_id=adapter_manifest_id,
        validator_kind=validator_kind,
        passed=True,
        score=score,
        report=report or {},
    )


async def mark_manifest_failed(
    db: AsyncSession,
    *,
    adapter_manifest_id: UUID,
    score: float | None = None,
    report: dict[str, Any] | None = None,
    validator_kind: str = "manual",
) -> AdapterManifest:
    return await apply_validation_outcome(
        db,
        adapter_manifest_id=adapter_manifest_id,
        validator_kind=validator_kind,
        passed=False,
        score=score,
        report=report or {},
    )
