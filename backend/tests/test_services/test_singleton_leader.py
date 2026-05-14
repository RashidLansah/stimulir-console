from __future__ import annotations

import asyncio

import pytest

from app.services import singleton_leader


class _FakeResult:
    def __init__(self, acquired: bool):
        self._acquired = acquired

    def scalar(self):
        return self._acquired


class _FakeSession:
    def __init__(self, acquired: bool):
        self.acquired = acquired
        self.closed = False
        self.commits = 0

    async def execute(self, _stmt):
        return _FakeResult(self.acquired)

    async def commit(self):
        self.commits += 1

    async def close(self):
        self.closed = True


@pytest.mark.asyncio
async def test_run_with_pg_advisory_lock_retries_until_leader_acquired(monkeypatch):
    first_session = _FakeSession(False)
    second_session = _FakeSession(True)
    sessions = [first_session, second_session]
    sleep_calls: list[float] = []
    runner_started = asyncio.Event()
    original_sleep = asyncio.sleep

    def _fake_sessionmaker(*_args, **_kwargs):
        def _factory():
            return sessions.pop(0)

        return _factory

    async def _fake_sleep(delay: float):
        sleep_calls.append(delay)
        await original_sleep(0)

    async def _runner():
        runner_started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(singleton_leader, "sessionmaker", _fake_sessionmaker)
    monkeypatch.setattr(singleton_leader.asyncio, "sleep", _fake_sleep)

    task = asyncio.create_task(
        singleton_leader.run_with_pg_advisory_lock(
            name="test-runner",
            lock_id=123,
            runner=_runner,
            retry_interval_seconds=3,
        )
    )
    await asyncio.wait_for(runner_started.wait(), timeout=1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert first_session.closed is True
    assert first_session.commits == 1
    assert second_session.closed is True
    assert second_session.commits == 1
    assert sleep_calls == [3]


@pytest.mark.asyncio
async def test_run_with_pg_advisory_lock_retries_after_runner_failure(monkeypatch):
    first_session = _FakeSession(True)
    second_session = _FakeSession(True)
    sessions = [first_session, second_session]
    sleep_calls: list[float] = []
    second_attempt_started = asyncio.Event()
    original_sleep = asyncio.sleep
    attempts = {"count": 0}

    def _fake_sessionmaker(*_args, **_kwargs):
        def _factory():
            return sessions.pop(0)

        return _factory

    async def _fake_sleep(delay: float):
        sleep_calls.append(delay)
        await original_sleep(0)

    async def _runner():
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise RuntimeError("boom")
        second_attempt_started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(singleton_leader, "sessionmaker", _fake_sessionmaker)
    monkeypatch.setattr(singleton_leader.asyncio, "sleep", _fake_sleep)

    task = asyncio.create_task(
        singleton_leader.run_with_pg_advisory_lock(
            name="test-runner",
            lock_id=123,
            runner=_runner,
            retry_interval_seconds=2,
        )
    )
    await asyncio.wait_for(second_attempt_started.wait(), timeout=1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert attempts["count"] == 2
    assert first_session.closed is True
    assert first_session.commits == 1
    assert second_session.closed is True
    assert second_session.commits == 1
    assert sleep_calls == [2]
