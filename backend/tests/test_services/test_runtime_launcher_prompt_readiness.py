from __future__ import annotations

import pytest

from app.services.runtime_launcher import sync_prompts


class _DummyPrompt:
    def __init__(self, content: str = "ok"):
        self.content = content


class _DummySessionCtx:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, exc_type, exc, tb):
        return False


@pytest.mark.asyncio
async def test_sync_prompts_raises_when_seed_sync_reports_failures(monkeypatch):
    monkeypatch.setattr("app.core.database.get_async_session", lambda: _DummySessionCtx())

    class _Manager:
        def __init__(self, db):
            self.db = db

        async def sync_all_prompts(self):
            return {"synced": 1, "skipped": 0, "failed": 1}

        async def pull_prompt(self, key, label):
            return _DummyPrompt()

    monkeypatch.setattr("app.services.prompt_manager.PromptManager", _Manager)

    with pytest.raises(RuntimeError, match="Prompt sync failed"):
        await sync_prompts()


@pytest.mark.asyncio
async def test_sync_prompts_raises_when_required_prompt_missing(monkeypatch):
    monkeypatch.setattr("app.core.database.get_async_session", lambda: _DummySessionCtx())

    class _Manager:
        def __init__(self, db):
            self.db = db

        async def sync_all_prompts(self):
            return {"synced": 10, "skipped": 0, "failed": 0}

        async def pull_prompt(self, key, label):
            if key == "stimulir_quality_gate_v1":
                return None
            return _DummyPrompt()

    monkeypatch.setattr("app.services.prompt_manager.PromptManager", _Manager)

    with pytest.raises(RuntimeError, match="missing production-labeled prompts"):
        await sync_prompts()


@pytest.mark.asyncio
async def test_sync_prompts_passes_when_required_prompts_exist(monkeypatch):
    monkeypatch.setattr("app.core.database.get_async_session", lambda: _DummySessionCtx())

    class _Manager:
        def __init__(self, db):
            self.db = db

        async def sync_all_prompts(self):
            return {"synced": 10, "skipped": 0, "failed": 0}

        async def pull_prompt(self, key, label):
            return _DummyPrompt(content=f"content-{key}")

    monkeypatch.setattr("app.services.prompt_manager.PromptManager", _Manager)

    await sync_prompts()
