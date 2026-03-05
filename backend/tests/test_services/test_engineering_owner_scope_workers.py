from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from uuid import UUID

import pytest
from unittest.mock import AsyncMock

from app.services import engineering_ops_sync, linear_ingestion_worker, ops_outbox_dispatcher


@pytest.mark.asyncio
async def test_engineering_ops_sync_enqueues_owner_user_id(monkeypatch: pytest.MonkeyPatch):
    captured: dict[str, object] = {}
    enqueue_mock = AsyncMock()
    monkeypatch.setattr(engineering_ops_sync, "enqueue_ops_outbox_event", enqueue_mock)

    link = SimpleNamespace(
        external_id="linear-issue-1",
        link_metadata={"owner_user_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"},
    )

    class _Result:
        def scalar_one_or_none(self):
            return link

    class _Db:
        async def execute(self, _stmt):  # type: ignore[no-untyped-def]
            return _Result()

    task = SimpleNamespace(
        id=UUID("11111111-1111-1111-1111-111111111111"),
        task_type="engineering_linear_issue",
        tags=["engineering_ops"],
        business_profile_id=UUID("22222222-2222-2222-2222-222222222222"),
        status="approved",
        extracted_data={"ops_sync_seq": 5},
    )

    await engineering_ops_sync.enqueue_linear_sync_for_task_status_change(
        _Db(),  # type: ignore[arg-type]
        task=task,  # type: ignore[arg-type]
        previous_status="needs_context",
    )

    assert enqueue_mock.await_count == 1
    payload = enqueue_mock.await_args.kwargs["payload"]
    captured.update(payload)
    assert captured["owner_user_id"] == "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"


@pytest.mark.asyncio
async def test_ops_outbox_dispatcher_rejects_ambiguous_owner_configs(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(ops_outbox_dispatcher, "has_configured_key", lambda: True)

    cfg1 = SimpleNamespace()
    cfg2 = SimpleNamespace()

    class _Result:
        def scalars(self):  # type: ignore[no-untyped-def]
            return self

        def all(self):  # type: ignore[no-untyped-def]
            return [cfg1, cfg2]

    class _Db:
        async def execute(self, _stmt):  # type: ignore[no-untyped-def]
            return _Result()

    outbox = SimpleNamespace(
        payload={
            "business_profile_id": "33333333-3333-3333-3333-333333333333",
            "linear_issue_id": "LIN-123",
            "new_status": "approved",
        }
    )

    with pytest.raises(ValueError, match="Ambiguous linear integration owner"):
        await ops_outbox_dispatcher._process_linear_event(
            _Db(),  # type: ignore[arg-type]
            outbox,  # type: ignore[arg-type]
        )


@pytest.mark.asyncio
async def test_ops_outbox_dispatcher_filters_owner_when_present(monkeypatch: pytest.MonkeyPatch):
    seen: dict[str, object] = {}
    monkeypatch.setattr(ops_outbox_dispatcher, "has_configured_key", lambda: True)
    monkeypatch.setattr(ops_outbox_dispatcher, "decrypt_secret", lambda _encrypted: "token-1")
    update_mock = AsyncMock()
    comment_mock = AsyncMock()
    monkeypatch.setattr(ops_outbox_dispatcher, "update_issue_state_and_labels", update_mock)
    monkeypatch.setattr(ops_outbox_dispatcher, "add_issue_comment", comment_mock)
    monkeypatch.setattr(ops_outbox_dispatcher, "get_issue_label_ids", AsyncMock(return_value=[]))

    cfg = SimpleNamespace(
        token_encrypted="enc",
        config={"state_ids": {"done": "state-done"}},
    )

    class _Result:
        def scalars(self):  # type: ignore[no-untyped-def]
            return self

        def all(self):  # type: ignore[no-untyped-def]
            return [cfg]

    class _Db:
        async def execute(self, stmt):  # type: ignore[no-untyped-def]
            seen["stmt"] = stmt
            return _Result()

    outbox = SimpleNamespace(
        payload={
            "business_profile_id": "44444444-4444-4444-4444-444444444444",
            "owner_user_id": "55555555-5555-5555-5555-555555555555",
            "linear_issue_id": "LIN-321",
            "new_status": "approved",
            "comment": "done",
        }
    )

    await ops_outbox_dispatcher._process_linear_event(
        _Db(),  # type: ignore[arg-type]
        outbox,  # type: ignore[arg-type]
    )

    stmt = seen["stmt"]
    where_keys = [getattr(getattr(expr, "left", None), "key", None) for expr in getattr(stmt, "_where_criteria", ())]
    assert "owner_user_id" in where_keys
    assert update_mock.await_count == 1
    assert comment_mock.await_count == 1


@pytest.mark.asyncio
async def test_linear_ingestion_run_once_uses_latest_owner_per_business(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(linear_ingestion_worker.settings, "LINEAR_INGESTION_ENABLED", True, raising=False)
    monkeypatch.setattr(linear_ingestion_worker, "has_configured_key", lambda: True)
    monkeypatch.setattr(linear_ingestion_worker, "decrypt_secret", lambda _enc: "token")
    sync_mock = AsyncMock(return_value=0)
    monkeypatch.setattr(linear_ingestion_worker, "sync_linear_for_business", sync_mock)

    business_id = UUID("66666666-6666-6666-6666-666666666666")
    newer_owner = UUID("77777777-7777-7777-7777-777777777777")
    older_owner = UUID("88888888-8888-8888-8888-888888888888")

    newer_cfg = SimpleNamespace(
        provider="linear_mcp",
        enabled=True,
        token_encrypted="enc-new",
        config={},
        business_profile_id=business_id,
        owner_user_id=newer_owner,
        updated_at=datetime(2026, 3, 5, 10, 0, 0),
    )
    older_cfg = SimpleNamespace(
        provider="linear_mcp",
        enabled=True,
        token_encrypted="enc-old",
        config={},
        business_profile_id=business_id,
        owner_user_id=older_owner,
        updated_at=datetime(2026, 3, 5, 9, 0, 0),
    )

    class _Result:
        def scalars(self):  # type: ignore[no-untyped-def]
            return self

        def all(self):  # type: ignore[no-untyped-def]
            return [newer_cfg, older_cfg]

    class _Db:
        async def execute(self, _stmt):  # type: ignore[no-untyped-def]
            return _Result()

    class _SessionCtx:
        async def __aenter__(self):
            return _Db()

        async def __aexit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(linear_ingestion_worker, "get_async_session", lambda: _SessionCtx())

    await linear_ingestion_worker.run_once()

    assert sync_mock.await_count == 1
    kwargs = sync_mock.await_args.kwargs
    assert kwargs["business_profile_id"] == business_id
    assert kwargs["owner_user_id"] == newer_owner
