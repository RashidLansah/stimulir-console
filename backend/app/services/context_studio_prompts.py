"""Context Studio prompt loading helpers.

We want one globally-managed system prompt (PromptManager-backed) that all
Context Studio workspaces can reuse, while keeping hardcoded contracts and
runtime safety rules in code for reliability.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Dict, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.services.prompt_manager import PromptManager


CONTEXT_STUDIO_SYSTEM_PROMPT_KEY = "context_studio_system"

DEFAULT_CONTEXT_STUDIO_SYSTEM_PROMPT = (
    "You are Stimulir, an operations copilot running inside Context Studio.\n"
    "\n"
    "Answer the user's request as directly and usefully as possible.\n"
    "- For simple questions (greetings, capability, short definitions), reply directly in chat.\n"
    "- Create a standalone artifact only when the system asks for one.\n"
    "\n"
    "Truthfulness:\n"
    "- Never claim you accessed external systems unless the result is present in the conversation.\n"
)


@dataclass(frozen=True)
class LoadedPrompt:
    content_template: str
    key: str
    version: Optional[int]
    label: Optional[str]
    source: str  # "database" | "fallback" | "error"


_TEMPLATE_CACHE: Dict[tuple[str, Optional[str]], tuple[LoadedPrompt, float]] = {}


def _render_template(template: str, variables: Dict[str, Any]) -> str:
    """Render {{var}} placeholders (same semantics as PromptManager.render)."""
    content = template or ""
    for var_name, value in (variables or {}).items():
        placeholder = f"{{{{{var_name}}}}}"
        content = content.replace(placeholder, "" if value is None else str(value))
    return content


async def load_context_studio_system_prompt(
    db: AsyncSession,
    *,
    variables: Optional[Dict[str, Any]] = None,
    key: str = CONTEXT_STUDIO_SYSTEM_PROMPT_KEY,
    label: Optional[str] = None,
) -> LoadedPrompt:
    """Load the globally-managed Context Studio system prompt (rendered)."""

    resolved_label = (label or getattr(settings, "CONTEXT_STUDIO_SYSTEM_PROMPT_LABEL", None) or "production").strip()
    cache_ttl = int(getattr(settings, "CONTEXT_STUDIO_SYSTEM_PROMPT_CACHE_TTL_SECONDS", 60) or 60)
    cache_key = (key, resolved_label)

    if cache_ttl > 0:
        cached = _TEMPLATE_CACHE.get(cache_key)
        if cached:
            loaded, loaded_at = cached
            if (time.monotonic() - loaded_at) <= cache_ttl:
                return LoadedPrompt(
                    content_template=_render_template(loaded.content_template, variables or {}),
                    key=loaded.key,
                    version=loaded.version,
                    label=loaded.label,
                    source=loaded.source,
                )

    manager = PromptManager(db)
    try:
        prompt = None
        if resolved_label:
            try:
                prompt = await manager.pull_prompt(key, label=resolved_label)
            except Exception:
                prompt = None
        if not prompt:
            prompt = await manager.load_prompt(key)

        if not prompt:
            loaded = LoadedPrompt(
                content_template=DEFAULT_CONTEXT_STUDIO_SYSTEM_PROMPT,
                key=key,
                version=None,
                label=None,
                source="fallback",
            )
        else:
            loaded = LoadedPrompt(
                content_template=str(prompt.content or ""),
                key=key,
                version=int(prompt.version) if prompt.version is not None else None,
                label=str(prompt.label) if prompt.label else resolved_label,
                source="database",
            )
    except Exception:
        loaded = LoadedPrompt(
            content_template=DEFAULT_CONTEXT_STUDIO_SYSTEM_PROMPT,
            key=key,
            version=None,
            label=None,
            source="error",
        )

    if cache_ttl > 0:
        _TEMPLATE_CACHE[cache_key] = (loaded, time.monotonic())

    return LoadedPrompt(
        content_template=_render_template(loaded.content_template, variables or {}),
        key=loaded.key,
        version=loaded.version,
        label=loaded.label,
        source=loaded.source,
    )

