from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.business_settings import BusinessSettings
from app.models.finance_oauth import FinanceOAuthConnection
from app.models.task import BusinessProfile, Task
from app.services.prompt_assembly import assemble_prompt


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


def _voice_prompt_domain(ops_domain: str) -> str:
    if ops_domain == "growth":
        return "growth"
    if ops_domain == "engineering":
        return "engineering_ops"
    return "finance_ops"


def _preferred_voice_artifact_type(ops_domain: str) -> str:
    if ops_domain == "growth":
        return "application/vnd.stimulir.growth+json;v=1"
    if ops_domain == "engineering":
        return "application/vnd.stimulir.engineering+json;v=1"
    return "application/vnd.stimulir.finance+json;v=1"


def _normalize_integrations(connections: list[FinanceOAuthConnection]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    items: list[dict[str, Any]] = []
    by_provider: dict[str, Any] = {}
    for connection in connections:
        provider = str(connection.provider or "").strip().lower()
        entry = {
            "provider": connection.provider,
            "status": connection.status,
            "enabled": connection.enabled,
            "scopes": connection.scopes or [],
            "external_account_name": connection.external_account_name,
            "external_workspace_name": connection.external_workspace_name,
            "is_livemode": connection.is_livemode,
            "metadata": connection.metadata_json or {},
        }
        items.append(entry)
        if provider:
            by_provider[provider] = {
                "connected": connection.status != "disconnected" and bool(connection.enabled),
                "status": connection.status,
                "enabled": connection.enabled,
                "scopes": connection.scopes or [],
                "external_account_name": connection.external_account_name,
                "external_workspace_name": connection.external_workspace_name,
                "is_livemode": connection.is_livemode,
                "metadata": connection.metadata_json or {},
            }
    return items, by_provider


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
    integration_items, integration_map = _normalize_integrations(connections)

    task_row: Task | None = None
    if normalized_task_id is not None:
        task_row = await db.scalar(
            select(Task)
            .where(Task.id == normalized_task_id)
            .where(Task.business_profile_id == business_profile_id)
        )

    business_profile = (
        {
            "id": str(profile.id),
            "name": profile.name,
            "industry": profile.industry,
            "metadata": profile.metadata_ or {},
            "approval_workflows": profile.approval_workflows or {},
        }
        if profile is not None
        else None
    )
    business_settings = {
        "integrations_enabled": settings_row.integrations_enabled if settings_row else True,
        "integration_provider_overrides": settings_row.integration_provider_overrides if settings_row else {},
        "ai_workspace_overrides": settings_row.ai_workspace_overrides if settings_row else {},
        "ai_worker_overrides": settings_row.ai_worker_overrides if settings_row else {},
        "ai_feature_overrides": settings_row.ai_feature_overrides if settings_row else {},
        "audit_mode_finance": settings_row.audit_mode_finance if settings_row else "timeline",
        "audit_mode_growth": settings_row.audit_mode_growth if settings_row else "timeline",
    }
    task_payload = (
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
    )
    runtime_context = {
        "business_profile_id": str(business_profile_id),
        "business_name": (business_profile or {}).get("name"),
        "ops_domain": normalized_ops_domain,
        "thread_id": normalized_thread_id,
        "task_id": str(normalized_task_id) if normalized_task_id else None,
        "context_id": normalized_context_id,
        "user_email": current_user.get("email"),
        "active_integrations": ", ".join(sorted(integration_map.keys())) if integration_map else None,
    }
    tool_tag_values = {
        normalized_ops_domain,
        *(provider for provider in integration_map.keys() if provider),
    }
    if task_row is not None:
        tool_tag_values.add("task_context")
    tool_tags = sorted(tool_tag_values)
    artifact_policy = (
        "Artifacts are optional. Emit one only when the turn produces durable structured output "
        "such as a finance summary, growth brief, engineering plan, or approval package."
    )
    quality_requirements = (
        "Be concise for spoken delivery, preserve business context, request confirmation before external side effects, "
        "and keep transcript, confirmations, and artifacts state-consistent."
    )
    prompt_variables = {
        "business_name": (business_profile or {}).get("name") or "this business",
        "ops_domain": normalized_ops_domain,
        "task_summary": (task_payload or {}).get("summary") or "",
        "task_status": (task_payload or {}).get("status") or "",
        "user_email": current_user.get("email") or "",
        "persona_focus": f"{normalized_ops_domain} voice copilot execution",
        "persona_goal": "Help the operator complete work through voice with clear guidance, confirmations, and structured outputs when useful.",
        "persona_mode": "voice_runtime",
        "persona_selection_reason": "This prompt is being assembled for a realtime voice session bootstrap in the desktop runtime.",
        "preferred_artifact_type": _preferred_voice_artifact_type(normalized_ops_domain),
        "require_artifact": "false",
        "artifact_policy": artifact_policy,
        "tool_tags": ", ".join(tool_tags),
        "quality_requirements": quality_requirements,
    }
    system_prompt = await assemble_prompt(
        db,
        _voice_prompt_domain(normalized_ops_domain),
        prompt_variables,
        runtime_context=runtime_context,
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
        "business_profile": business_profile,
        "business_settings": business_settings,
        "integrations": integration_items,
        "integrations_by_provider": integration_map,
        "task": task_payload,
        "context": {
            "id": normalized_context_id,
            "thread_id": normalized_thread_id,
        },
        "stimulir_prompt": {
            "assembly_domain": _voice_prompt_domain(normalized_ops_domain),
            "system_prompt": system_prompt,
            "runtime_context": runtime_context,
        },
        "artifact_capabilities": {
            "mime_types": [
                "application/vnd.stimulir.finance+json;v=1",
                "application/vnd.stimulir.growth+json;v=1",
                "application/vnd.stimulir.engineering+json;v=1",
            ]
        },
    }
