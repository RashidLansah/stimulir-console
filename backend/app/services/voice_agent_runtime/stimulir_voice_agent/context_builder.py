from __future__ import annotations

from typing import Any

from .tool_registry import derive_tools


def _normalize_integrations(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    normalized: dict[str, Any] = {}
    if not isinstance(value, list):
        return normalized
    for item in value:
        if not isinstance(item, dict):
            continue
        provider = str(item.get("provider") or "").strip().lower()
        if not provider:
            continue
        normalized[provider] = {
            "connected": item.get("status") != "disconnected" and bool(item.get("enabled", True)),
            "status": item.get("status"),
            "enabled": item.get("enabled"),
            "scopes": item.get("scopes") or [],
            "external_account_name": item.get("external_account_name"),
            "external_workspace_name": item.get("external_workspace_name"),
            "is_livemode": item.get("is_livemode"),
            "metadata": item.get("metadata") or {},
        }
    return normalized


def build_session_context(payload: dict[str, Any]) -> dict[str, Any]:
    context = dict(payload.get("context") or {})
    integrations = _normalize_integrations(
        context.get("integrations_by_provider") or context.get("integrations") or {}
    )
    domain = str(payload.get("ops_domain") or context.get("ops_domain") or "finance")

    normalized = {
        "business_profile_id": payload.get("business_profile_id"),
        "thread_id": payload.get("thread_id"),
        "ops_domain": domain,
        "task_id": payload.get("task_id"),
        "context_id": payload.get("context_id"),
        "user": context.get("user") or {},
        "business_profile": context.get("business_profile") or {},
        "business_settings": context.get("business_settings") or {},
        "integrations": integrations,
        "integrations_list": context.get("integrations") or [],
        "task": context.get("task"),
        "context": context.get("context"),
        "session_metadata": context.get("session_metadata") or {},
        "setup_flow": context.get("setup_flow") or {},
        "tutor_mode": context.get("tutor_mode") or {},
        "stimulir_prompt": context.get("stimulir_prompt") or {},
        "artifact_capabilities": context.get("artifact_capabilities")
        or {
            "mime_types": [
                "application/vnd.stimulir.finance+json;v=1",
                "application/vnd.stimulir.growth+json;v=1",
                "application/vnd.stimulir.engineering+json;v=1",
            ]
        },
    }
    normalized["tools"] = derive_tools(normalized)
    return normalized
