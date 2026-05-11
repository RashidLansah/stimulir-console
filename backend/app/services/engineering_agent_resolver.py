"""
Engineering Agent Resolver

Resolves which coding agent to use for an engineering task.

Priority cascade:
1. Task-level override  (task.extracted_data.agent_preference)
2. Business-level override  (business_settings.ai_workspace_overrides.engineering_agent)
3. Platform default  (settings.CODE_RUNTIME_DEFAULT_AGENT)

The current runtime is the in-repo Agent OS TypeScript runtime, and Pi is the
only supported execution agent. Older OpenCode/Claude/Codex preferences are
accepted as aliases so stale business/task settings do not route around Agent OS.
"""
from __future__ import annotations

import logging
from typing import Any, Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.business_settings import BusinessSettings
from app.models.task import Task

logger = logging.getLogger(__name__)

SUPPORTED_AGENTS = {"pi"}
DEFAULT_AGENT = "pi"

AGENT_DISPLAY_NAMES = {
    "pi": "Pi",
}


def _normalize_agent(value: Any) -> Optional[str]:
    raw = str(value or "").strip().lower()
    # Normalize legacy agent preferences to the Agent OS Pi runtime.
    if raw in {"opencode", "open-code", "claude", "claude-code", "codex"}:
        raw = "pi"
    if raw in SUPPORTED_AGENTS:
        return raw
    return None


def resolve_agent_from_task(task: Task) -> Optional[str]:
    """Extract agent preference from task extracted_data."""
    extracted = task.extracted_data if isinstance(task.extracted_data, dict) else {}
    # Direct field
    agent = _normalize_agent(extracted.get("agent_preference"))
    if agent:
        return agent
    # Linear label convention: label named "agent:claude-code" etc.
    linear = extracted.get("linear") or {}
    labels = linear.get("labels") if isinstance(linear, dict) else []
    if isinstance(labels, list):
        for label in labels:
            name = str(label.get("name") if isinstance(label, dict) else label or "").strip().lower()
            if name.startswith("agent:"):
                agent = _normalize_agent(name.removeprefix("agent:"))
                if agent:
                    return agent
    return None


def resolve_agent_from_settings(business_settings: Optional[BusinessSettings]) -> Optional[str]:
    """Extract engineering agent preference from business settings."""
    if not business_settings:
        return None
    overrides = business_settings.ai_workspace_overrides
    if not isinstance(overrides, dict):
        return None
    return _normalize_agent(overrides.get("engineering_agent"))


def resolve_platform_default() -> str:
    return _normalize_agent(getattr(settings, "CODE_RUNTIME_DEFAULT_AGENT", None)) or DEFAULT_AGENT


async def resolve_agent_for_task(
    db: AsyncSession,
    task: Task,
    business_profile_id: Optional[UUID] = None,
) -> str:
    """Full cascade resolution: task > business > platform."""
    # 1. Task-level
    agent = resolve_agent_from_task(task)
    if agent:
        logger.info("engineering_agent_resolve task=%s agent=%s source=task", task.id, agent)
        return agent

    # 2. Business-level
    bp_id = business_profile_id or task.business_profile_id
    if bp_id:
        result = await db.execute(
            select(BusinessSettings).where(BusinessSettings.business_profile_id == bp_id)
        )
        biz_settings = result.scalar_one_or_none()
        agent = resolve_agent_from_settings(biz_settings)
        if agent:
            logger.info("engineering_agent_resolve task=%s agent=%s source=business", task.id, agent)
            return agent

    # 3. Platform default
    agent = resolve_platform_default()
    logger.info("engineering_agent_resolve task=%s agent=%s source=platform", task.id, agent)
    return agent
