"""Shared HybrIE endpoint resolution for local and containerized dev stacks."""

from __future__ import annotations

import os
from urllib.parse import urlsplit, urlunsplit
from typing import Iterable

from app.core.config import settings

_LOCAL_LOOPBACK_ALIAS = (
    str(os.getenv("HYBRIE_LOCAL_HOST_ALIAS") or os.getenv("HYBRIE_LOCAL_MOUNT_ALIAS") or "hybrie")
    .strip()
    or "hybrie"
)

_DEFAULT_LOCAL_ENDPOINTS = (
    "http://hybrie:8080",
    "http://host.docker.internal:8019",
    f"http://{_LOCAL_LOOPBACK_ALIAS}:8019",
    "http://localhost:8019",
    "http://127.0.0.1:8019",
    "http://host.docker.internal:8011",
    f"http://{_LOCAL_LOOPBACK_ALIAS}:8011",
    "http://localhost:8011",
    "http://127.0.0.1:8011",
    "http://host.docker.internal:8001",
    f"http://{_LOCAL_LOOPBACK_ALIAS}:8001",
    "http://localhost:8001",
    "http://127.0.0.1:8001",
)


def _normalize_base_url(value: str | None) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    normalized = text.rstrip("/")
    try:
        parts = urlsplit(normalized)
    except ValueError:
        return normalized
    if parts.scheme and parts.hostname == "localhost":
        port = f":{parts.port}" if parts.port is not None else ""
        netloc = f"127.0.0.1{port}"
        if parts.username:
            auth = parts.username
            if parts.password:
                auth = f"{auth}:{parts.password}"
            netloc = f"{auth}@{netloc}"
        return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
    return normalized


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
