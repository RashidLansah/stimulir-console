from __future__ import annotations

import os
import socket
from functools import lru_cache
from urllib.parse import urlparse, urlunparse


@lru_cache(maxsize=None)
def _host_resolves(hostname: str) -> bool:
    """Check if a hostname resolves."""
    try:
        socket.getaddrinfo(hostname, None)
        return True
    except OSError:
        return False


def resolve_tool_base_url(raw_url: str | None) -> str:
    """
    Resolve tool service URL for mixed local/container environments.

    In docker-compose, backend can reach `http://execution-engine:8001`.
    In host-run backend (uvicorn on macOS/Linux), that hostname is not resolvable.
    We remap to localhost exposed ports when that specific hostname is unreachable.
    """
    base = str(raw_url or "").strip().rstrip("/")
    if not base:
        return ""

    parsed = urlparse(base)
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return base

    if host != "execution-engine":
        return base

    if _host_resolves(host):
        return base

    local_host = str(os.getenv("EXECUTION_ENGINE_LOCAL_HOST", "127.0.0.1")).strip() or "127.0.0.1"
    remote_port = parsed.port
    if remote_port == 8001:
        local_port = int(os.getenv("EXECUTION_ENGINE_MAILCLI_HOST_PORT", "8101"))
    elif remote_port == 8002:
        local_port = int(os.getenv("EXECUTION_ENGINE_ACCOUNTINGCLI_HOST_PORT", "8102"))
    elif remote_port == 8003:
        local_port = int(os.getenv("EXECUTION_ENGINE_DOCCLI_HOST_PORT", "8103"))
    else:
        return base

    remapped = parsed._replace(netloc=f"{local_host}:{local_port}")
    return urlunparse(remapped).rstrip("/")
