"""Shared HybrIE endpoint resolution for local and containerized dev stacks."""

from __future__ import annotations

import os
from typing import Iterable

from app.core.config import settings

_DEFAULT_LOCAL_ENDPOINTS = (
    "http://hybrie:8080",
    "http://host.docker.internal:8001",
    "http://localhost:8001",
    "http://127.0.0.1:8001",
)


def _normalize_base_url(value: str | None) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    return text.rstrip("/")


def resolve_hybrie_base_urls(preferred: str | None = None) -> list[str]:
    """Return candidate HybrIE base URLs in the order they should be tried."""

    candidates: Iterable[str | None] = (
        preferred,
        getattr(settings, "HYBRIE_API_URL", None),
        getattr(settings, "HYBRIE_ENDPOINT", None),
        os.getenv("HYBRIE_INTERNAL_URL"),
        os.getenv("HYBRIE_API_URL"),
        os.getenv("HYBRIE_ENDPOINT"),
        *_DEFAULT_LOCAL_ENDPOINTS,
    )

    resolved: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        normalized = _normalize_base_url(candidate)
        if normalized is None or normalized in seen:
            continue
        seen.add(normalized)
        resolved.append(normalized)
    return resolved
