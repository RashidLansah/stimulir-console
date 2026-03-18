import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import AsyncMock

import pytest

from app.models.task import TaskStatus, TaskType
from app.services import bookkeeper_worker as bw


class _SessionCtx:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _ScalarResult:
    def __init__(self, items):
        self._items = items

    def scalars(self):
        return self

    def all(self):
        return list(self._items)


def _make_bookkeeping_task(
    *,
    status: str,
    attempt_count: int = 1,
    max_attempts: int = 3,
    expired: bool = False,
    leased_seconds_ago: int = 600,
    extracted_data: dict | None = None,
):
    now = datetime.utcnow()
    leased_at = now - timedelta(seconds=leased_seconds_ago)
    lease_expires_at = now - timedelta(seconds=10) if expired else now + timedelta(seconds=600)
    return SimpleNamespace(
        id=uuid4(),
        business_profile_id=uuid4(),
        task_type=TaskType.BOOKKEEPING.value,
        status=status,
        lease_id=uuid4(),
        leased_by="bookkeeper-worker",
        leased_at=leased_at,
        lease_expires_at=lease_expires_at,
        attempt_count=attempt_count,
        max_attempts=max_attempts,
        deleted_at=None,
        extracted_data=extracted_data or {},
    )


@pytest.mark.asyncio
async def test_execute_browser_step_probe_timeout_returns_infra_unavailable(monkeypatch):
    # Make probe_auth hang and keep the timeout tiny.
    monkeypatch.setattr(bw, "AUTH_PROBE_TIMEOUT_S", 0.01)
    monkeypatch.setattr(bw, "AUTH_PROBE_RETRIES", 0)

    async def _hang(*args, **kwargs):
        await asyncio.sleep(5)
        return {"authenticated": False, "final_url": "https://login.xero.com/"}

    from app.services import bookkeeper_browser_agent as bba
    monkeypatch.setattr(bba.bookkeeper_browser_agent, "probe_auth", _hang)

    async def _fake_load_storage_state(task_data):
        return {
            "storage_state": {"cookies": [{"domain": ".xero.com", "name": "a", "value": "b"}], "origins": []},
            "age": 1.0,
            "source": "cookies",
        }

    monkeypatch.setattr(bw, "_load_storage_state", _fake_load_storage_state)

    out = await bw._execute_browser_step(
        {"id": "task-1", "extracted_data": {}, "business_profile_id": str(uuid4())},
    )
    assert out.get("blocked_reason") == "infra_unavailable"
    assert "auth probe timeout" in (out.get("error") or "")


@pytest.mark.asyncio
async def test_watchdog_reclaims_expired_lease_and_reenqueues(monkeypatch):
    task = _make_bookkeeping_task(status=TaskStatus.LEASED.value, expired=True, extracted_data={})

    session = SimpleNamespace(
        execute=AsyncMock(return_value=_ScalarResult([task])),
        commit=AsyncMock(),
    )
    monkeypatch.setattr(bw, "get_async_session", lambda: _SessionCtx(session))
    monkeypatch.setattr(bw, "_watchdog_promote_pending_bookkeeping", AsyncMock(return_value=0))
    monkeypatch.setattr(bw, "_get_last_durable_event_at", AsyncMock(return_value=None))

    emitted = []
    reenqueued = []

    async def _emit(task_id, event_type, payload=None):
        emitted.append((task_id, event_type, payload or {}))

    async def _requeue(*, task_id, business_profile_id, enqueue_seq, **kwargs):
        reenqueued.append((task_id, business_profile_id, enqueue_seq))

    monkeypatch.setattr(bw, "_emit_trace", _emit)
    monkeypatch.setattr(bw, "emit_bookkeeping_event", _requeue)

    await bw._bookkeeper_watchdog_tick_once()

    assert task.status == TaskStatus.BOOKKEEPING.value
    assert task.lease_id is None
    assert task.leased_by is None
    assert task.leased_at is None
    assert task.lease_expires_at is None
    assert int(task.extracted_data.get("bookkeeping_enqueue_seq") or 0) == 1
    assert task.extracted_data.get("bookkeeper_last_enqueued_at")

    assert len(reenqueued) == 1
    assert reenqueued[0][2] == 1
    assert any(e[1] == "LEASE_EXPIRED_RESET" for e in emitted)


@pytest.mark.asyncio
async def test_watchdog_marks_failed_when_attempts_exhausted(monkeypatch):
    task = _make_bookkeeping_task(
        status=TaskStatus.LEASED.value,
        expired=True,
        attempt_count=3,
        max_attempts=3,
        extracted_data={},
    )

    session = SimpleNamespace(
        execute=AsyncMock(return_value=_ScalarResult([task])),
        commit=AsyncMock(),
    )
    monkeypatch.setattr(bw, "get_async_session", lambda: _SessionCtx(session))
    monkeypatch.setattr(bw, "_watchdog_promote_pending_bookkeeping", AsyncMock(return_value=0))
    monkeypatch.setattr(bw, "_get_last_durable_event_at", AsyncMock(return_value=None))

    emitted = []

    async def _emit(task_id, event_type, payload=None):
        emitted.append((task_id, event_type, payload or {}))

    monkeypatch.setattr(bw, "_emit_trace", _emit)
    monkeypatch.setattr(bw, "emit_bookkeeping_event", AsyncMock())

    await bw._bookkeeper_watchdog_tick_once()

    assert task.status == TaskStatus.FAILED.value
    assert task.lease_id is None
    assert any(e[1] == "STEP_FAILED" for e in emitted)


@pytest.mark.asyncio
async def test_watchdog_marks_failed_when_attempts_exhausted_even_if_not_expired(monkeypatch):
    task = _make_bookkeeping_task(
        status=TaskStatus.LEASED.value,
        expired=False,
        attempt_count=3,
        max_attempts=3,
        extracted_data={},
    )

    session = SimpleNamespace(
        execute=AsyncMock(return_value=_ScalarResult([task])),
        commit=AsyncMock(),
    )
    monkeypatch.setattr(bw, "get_async_session", lambda: _SessionCtx(session))
    monkeypatch.setattr(bw, "_watchdog_promote_pending_bookkeeping", AsyncMock(return_value=0))
    monkeypatch.setattr(bw, "_get_last_durable_event_at", AsyncMock(return_value=datetime.utcnow()))

    emitted = []

    async def _emit(task_id, event_type, payload=None):
        emitted.append((task_id, event_type, payload or {}))

    monkeypatch.setattr(bw, "_emit_trace", _emit)
    monkeypatch.setattr(bw, "emit_bookkeeping_event", AsyncMock())

    await bw._bookkeeper_watchdog_tick_once()

    assert task.status == TaskStatus.FAILED.value
    assert task.lease_id is None
    assert any(e[1] == "STEP_FAILED" for e in emitted)


@pytest.mark.asyncio
async def test_watchdog_reclaims_stalled_lease_without_expiry(monkeypatch):
    # Lease not expired, but no durable progress for longer than stall threshold.
    task = _make_bookkeeping_task(
        status=TaskStatus.LEASED.value,
        expired=False,
        leased_seconds_ago=999,
        extracted_data={},
    )

    session = SimpleNamespace(
        execute=AsyncMock(return_value=_ScalarResult([task])),
        commit=AsyncMock(),
    )
    monkeypatch.setattr(bw, "get_async_session", lambda: _SessionCtx(session))
    monkeypatch.setattr(bw, "_watchdog_promote_pending_bookkeeping", AsyncMock(return_value=0))
    monkeypatch.setattr(bw.settings, "BOOKKEEPER_STALL_SECONDS", 1)

    last_event = datetime.utcnow() - timedelta(seconds=5)
    monkeypatch.setattr(bw, "_get_last_durable_event_at", AsyncMock(return_value=last_event))

    emitted = []
    reenqueued = []

    async def _emit(task_id, event_type, payload=None):
        emitted.append((task_id, event_type, payload or {}))

    async def _requeue(*, task_id, business_profile_id, enqueue_seq, **kwargs):
        reenqueued.append((task_id, business_profile_id, enqueue_seq))

    monkeypatch.setattr(bw, "_emit_trace", _emit)
    monkeypatch.setattr(bw, "emit_bookkeeping_event", _requeue)

    await bw._bookkeeper_watchdog_tick_once()

    assert task.status == TaskStatus.BOOKKEEPING.value
    assert int(task.extracted_data.get("bookkeeper_stall_count") or 0) == 1
    assert int(task.extracted_data.get("bookkeeping_enqueue_seq") or 0) == 1
    assert task.extracted_data.get("bookkeeper_last_enqueued_at")
    assert len(reenqueued) == 1
    assert reenqueued[0][2] == 1
    assert any(e[1] == "LEASE_STALLED_RESET" for e in emitted)


@pytest.mark.asyncio
async def test_watchdog_promotes_bookkeeping_task_with_fresh_enqueue_seq(monkeypatch):
    task = _make_bookkeeping_task(
        status=TaskStatus.BOOKKEEPING.value,
        expired=False,
        attempt_count=1,
        max_attempts=6,
        extracted_data={},
    )
    task.lease_id = None
    task.leased_by = None
    task.leased_at = None
    task.lease_expires_at = None

    session = SimpleNamespace(
        execute=AsyncMock(return_value=_ScalarResult([task])),
        commit=AsyncMock(),
    )
    monkeypatch.setattr(bw, "get_async_session", lambda: _SessionCtx(session))
    reenqueued = []

    async def _requeue(*, task_id, business_profile_id, enqueue_seq, **kwargs):
        reenqueued.append((task_id, business_profile_id, enqueue_seq))

    monkeypatch.setattr(bw, "emit_bookkeeping_event", _requeue)

    promoted = await bw._watchdog_promote_pending_bookkeeping()

    assert promoted == 1
    assert int(task.extracted_data.get("bookkeeping_enqueue_seq") or 0) == 1
    assert task.extracted_data.get("bookkeeper_last_enqueued_at")
    assert len(reenqueued) == 1
    assert reenqueued[0][2] == 1


@pytest.mark.asyncio
async def test_watchdog_prefers_local_rescue_for_stranded_api_publish_task(monkeypatch):
    old = (datetime.utcnow() - timedelta(seconds=120)).isoformat()
    task = _make_bookkeeping_task(
        status=TaskStatus.BOOKKEEPING.value,
        expired=False,
        attempt_count=0,
        max_attempts=6,
        extracted_data={
            "bookkeeping_mode": "api_publish",
            "bookkeeping_enqueue_seq": 3,
            "bookkeeper_last_enqueued_at": old,
            "accounting_publish": {"status": "queued"},
        },
    )
    task.lease_id = None
    task.leased_by = None
    task.leased_at = None
    task.lease_expires_at = None

    session = SimpleNamespace(
        execute=AsyncMock(return_value=_ScalarResult([task])),
        commit=AsyncMock(),
    )
    monkeypatch.setattr(bw, "get_async_session", lambda: _SessionCtx(session))
    monkeypatch.setattr(bw, "emit_bookkeeping_event", AsyncMock())

    scheduled = []

    def _schedule(task_id: str, business_profile_id: str | None, rescue_kind: str) -> bool:
        scheduled.append((task_id, business_profile_id, rescue_kind))
        return True

    monkeypatch.setattr(bw, "_schedule_local_bookkeeping_rescue", _schedule)

    promoted = await bw._watchdog_promote_pending_bookkeeping()

    assert promoted == 1
    assert scheduled == [(str(task.id), str(task.business_profile_id), "api_publish")]
    bw.emit_bookkeeping_event.assert_not_called()


@pytest.mark.asyncio
async def test_watchdog_prefers_local_rescue_for_stranded_browser_paid_match_task(monkeypatch):
    old = (datetime.utcnow() - timedelta(seconds=120)).isoformat()
    task = _make_bookkeeping_task(
        status=TaskStatus.BOOKKEEPING.value,
        expired=False,
        attempt_count=0,
        max_attempts=6,
        extracted_data={
            "bookkeeping_mode": "browser",
            "bookkeeping_enqueue_seq": 5,
            "bookkeeper_last_enqueued_at": old,
            "bookkeeper_terminal_state": "published_api_pending_browser_reconciliation",
            "auth_state": "authenticated",
            "accounting_publish": {
                "status": "published",
                "payment": {"status": "paid"},
            },
        },
    )
    task.lease_id = None
    task.leased_by = None
    task.leased_at = None
    task.lease_expires_at = None

    session = SimpleNamespace(
        execute=AsyncMock(return_value=_ScalarResult([task])),
        commit=AsyncMock(),
    )
    monkeypatch.setattr(bw, "get_async_session", lambda: _SessionCtx(session))
    monkeypatch.setattr(bw, "emit_bookkeeping_event", AsyncMock())

    scheduled = []

    def _schedule(task_id: str, business_profile_id: str | None, rescue_kind: str) -> bool:
        scheduled.append((task_id, business_profile_id, rescue_kind))
        return True

    monkeypatch.setattr(bw, "_schedule_local_bookkeeping_rescue", _schedule)

    promoted = await bw._watchdog_promote_pending_bookkeeping()

    assert promoted == 1
    assert scheduled == [(str(task.id), str(task.business_profile_id), "browser_paid_match")]
    bw.emit_bookkeeping_event.assert_not_called()


@pytest.mark.asyncio
async def test_backfill_increments_enqueue_seq_before_emit(monkeypatch):
    task = _make_bookkeeping_task(
        status=TaskStatus.BOOKKEEPING.value,
        expired=False,
        attempt_count=1,
        max_attempts=6,
        extracted_data={"bookkeeping_enqueue_seq": 2},
    )
    task.lease_id = None
    task.leased_by = None
    task.leased_at = None
    task.lease_expires_at = None

    session = SimpleNamespace(
        execute=AsyncMock(return_value=_ScalarResult([task])),
        commit=AsyncMock(),
    )
    monkeypatch.setattr(bw, "get_async_session", lambda: _SessionCtx(session))

    reenqueued = []

    async def _requeue(*, task_id, business_profile_id, enqueue_seq, **kwargs):
        reenqueued.append((task_id, business_profile_id, enqueue_seq))

    monkeypatch.setattr(bw, "emit_bookkeeping_event", _requeue)

    await bw._backfill_pending_tasks()

    assert int(task.extracted_data.get("bookkeeping_enqueue_seq") or 0) == 3
    assert task.extracted_data.get("bookkeeper_last_enqueued_at")
    assert len(reenqueued) == 1
    assert reenqueued[0][2] == 3


@pytest.mark.asyncio
async def test_backfill_prefers_local_rescue_for_stranded_api_publish_task(monkeypatch):
    old = (datetime.utcnow() - timedelta(seconds=120)).isoformat()
    task = _make_bookkeeping_task(
        status=TaskStatus.BOOKKEEPING.value,
        expired=False,
        attempt_count=0,
        max_attempts=6,
        extracted_data={
            "bookkeeping_mode": "api_publish",
            "bookkeeping_enqueue_seq": 4,
            "bookkeeper_last_enqueued_at": old,
            "accounting_publish": {"status": "queued"},
        },
    )
    task.lease_id = None
    task.leased_by = None
    task.leased_at = None
    task.lease_expires_at = None

    session = SimpleNamespace(
        execute=AsyncMock(return_value=_ScalarResult([task])),
        commit=AsyncMock(),
    )
    monkeypatch.setattr(bw, "get_async_session", lambda: _SessionCtx(session))
    monkeypatch.setattr(bw, "emit_bookkeeping_event", AsyncMock())

    scheduled = []

    def _schedule(task_id: str, business_profile_id: str | None, rescue_kind: str) -> bool:
        scheduled.append((task_id, business_profile_id, rescue_kind))
        return True

    monkeypatch.setattr(bw, "_schedule_local_bookkeeping_rescue", _schedule)

    await bw._backfill_pending_tasks()

    assert scheduled == [(str(task.id), str(task.business_profile_id), "api_publish")]
    assert int(task.extracted_data.get("bookkeeping_enqueue_seq") or 0) == 4
    bw.emit_bookkeeping_event.assert_not_called()


@pytest.mark.asyncio
async def test_backfill_prefers_local_rescue_for_stranded_browser_paid_match_task(monkeypatch):
    old = (datetime.utcnow() - timedelta(seconds=120)).isoformat()
    task = _make_bookkeeping_task(
        status=TaskStatus.BOOKKEEPING.value,
        expired=False,
        attempt_count=0,
        max_attempts=6,
        extracted_data={
            "bookkeeping_mode": "browser",
            "bookkeeping_enqueue_seq": 6,
            "bookkeeper_last_enqueued_at": old,
            "bookkeeper_terminal_state": "published_api_pending_browser_reconciliation",
            "auth_state": "authenticated",
            "accounting_publish": {
                "status": "published",
                "payment": {"status": "paid"},
            },
        },
    )
    task.lease_id = None
    task.leased_by = None
    task.leased_at = None
    task.lease_expires_at = None

    session = SimpleNamespace(
        execute=AsyncMock(return_value=_ScalarResult([task])),
        commit=AsyncMock(),
    )
    monkeypatch.setattr(bw, "get_async_session", lambda: _SessionCtx(session))
    monkeypatch.setattr(bw, "emit_bookkeeping_event", AsyncMock())

    scheduled = []

    def _schedule(task_id: str, business_profile_id: str | None, rescue_kind: str) -> bool:
        scheduled.append((task_id, business_profile_id, rescue_kind))
        return True

    monkeypatch.setattr(bw, "_schedule_local_bookkeeping_rescue", _schedule)

    await bw._backfill_pending_tasks()

    assert scheduled == [(str(task.id), str(task.business_profile_id), "browser_paid_match")]
    assert int(task.extracted_data.get("bookkeeping_enqueue_seq") or 0) == 6
    bw.emit_bookkeeping_event.assert_not_called()
