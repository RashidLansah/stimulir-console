from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.business_settings import BusinessSettings
from app.models.finance_oauth import FinanceOAuthConnection
from app.models.task import BusinessProfile, Task


def normalize_voice_ops_domain(value: str | None) -> str:
    raw = str(value or "").strip().lower()
    if raw in {"growth", "growth_ops"}:
        return "growth"
    if raw in {"engineering", "engineering_ops"}:
        return "engineering"
    return "finance"


def coerce_uuid(value: UUID | str | None) -> UUID | None:
    if isinstance(value, UUID):
        return value
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return UUID(raw)
    except ValueError:
        return None


async def build_voice_session_context(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    current_user: dict[str, Any],
    ops_domain: str | None,
    task_id: UUID | str | None,
    context_id: UUID | str | None,
    thread_id: str | None,
) -> dict[str, Any]:
    normalized_ops_domain = normalize_voice_ops_domain(ops_domain)
    normalized_task_id = coerce_uuid(task_id)
    normalized_context_id = str(context_id or "").strip() or None
    normalized_thread_id = str(thread_id or "").strip() or None

    profile = await db.scalar(
        select(BusinessProfile).where(BusinessProfile.id == business_profile_id)
    )
    settings_row = await db.scalar(
        select(BusinessSettings).where(BusinessSettings.business_profile_id == business_profile_id)
    )
    connections_result = await db.execute(
        select(FinanceOAuthConnection)
        .where(FinanceOAuthConnection.business_profile_id == business_profile_id)
        .where(FinanceOAuthConnection.status != "disconnected")
        .order_by(FinanceOAuthConnection.updated_at.desc())
    )
    connections = list(connections_result.scalars().all())

    task_row: Task | None = None
    if normalized_task_id is not None:
        task_row = await db.scalar(
            select(Task)
            .where(Task.id == normalized_task_id)
            .where(Task.business_profile_id == business_profile_id)
        )

    return {
        "business_profile_id": str(business_profile_id),
        "thread_id": normalized_thread_id,
        "ops_domain": normalized_ops_domain,
        "user": {
            "id": str(current_user.get("sub") or current_user.get("id") or "").strip() or None,
            "email": current_user.get("email"),
            "role": current_user.get("role"),
        },
        "business_profile": (
            {
                "id": str(profile.id),
                "name": profile.name,
                "industry": profile.industry,
                "metadata": profile.metadata_ or {},
                "approval_workflows": profile.approval_workflows or {},
            }
            if profile is not None
            else None
        ),
        "business_settings": {
            "integrations_enabled": settings_row.integrations_enabled if settings_row else True,
            "integration_provider_overrides": settings_row.integration_provider_overrides if settings_row else {},
            "ai_workspace_overrides": settings_row.ai_workspace_overrides if settings_row else {},
            "ai_worker_overrides": settings_row.ai_worker_overrides if settings_row else {},
            "ai_feature_overrides": settings_row.ai_feature_overrides if settings_row else {},
            "audit_mode_finance": settings_row.audit_mode_finance if settings_row else "timeline",
            "audit_mode_growth": settings_row.audit_mode_growth if settings_row else "timeline",
        },
        "integrations": [
            {
                "provider": connection.provider,
                "status": connection.status,
                "enabled": connection.enabled,
                "scopes": connection.scopes or [],
                "external_account_name": connection.external_account_name,
                "external_workspace_name": connection.external_workspace_name,
                "is_livemode": connection.is_livemode,
                "metadata": connection.metadata_json or {},
            }
            for connection in connections
        ],
        "task": (
            {
                "id": str(task_row.id),
                "task_type": task_row.task_type,
                "summary": task_row.summary,
                "status": task_row.status,
                "confidence_score": task_row.confidence_score,
                "extracted_data": task_row.extracted_data or {},
                "tags": task_row.tags or [],
            }
            if task_row is not None
            else None
        ),
        "context": {
            "id": normalized_context_id,
            "thread_id": normalized_thread_id,
        },
        "artifact_capabilities": {
            "mime_types": [
                "application/vnd.stimulir.finance+json;v=1",
                "application/vnd.stimulir.growth+json;v=1",
                "application/vnd.stimulir.engineering+json;v=1",
            ]
        },
    }
