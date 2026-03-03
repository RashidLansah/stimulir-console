from __future__ import annotations

from app.services import tool_endpoint_resolver as resolver


def test_resolve_tool_base_url_keeps_non_execution_engine_url(monkeypatch):
    resolver._host_resolves.cache_clear()
    assert resolver.resolve_tool_base_url("http://mailcli:8000") == "http://mailcli:8000"


def test_resolve_tool_base_url_keeps_execution_engine_when_resolvable(monkeypatch):
    resolver._host_resolves.cache_clear()
    monkeypatch.setattr(resolver, "_host_resolves", lambda host: True)
    assert resolver.resolve_tool_base_url("http://execution-engine:8001") == "http://execution-engine:8001"


def test_resolve_tool_base_url_falls_back_to_local_ports(monkeypatch):
    resolver._host_resolves.cache_clear()
    monkeypatch.setattr(resolver, "_host_resolves", lambda host: False)

    assert resolver.resolve_tool_base_url("http://execution-engine:8001") == "http://127.0.0.1:8101"
    assert resolver.resolve_tool_base_url("http://execution-engine:8002") == "http://127.0.0.1:8102"
    assert resolver.resolve_tool_base_url("http://execution-engine:8003") == "http://127.0.0.1:8103"


def test_resolve_tool_base_url_uses_env_overrides(monkeypatch):
    resolver._host_resolves.cache_clear()
    monkeypatch.setattr(resolver, "_host_resolves", lambda host: False)
    monkeypatch.setenv("EXECUTION_ENGINE_LOCAL_HOST", "localhost")
    monkeypatch.setenv("EXECUTION_ENGINE_MAILCLI_HOST_PORT", "9101")

    assert resolver.resolve_tool_base_url("http://execution-engine:8001") == "http://localhost:9101"
