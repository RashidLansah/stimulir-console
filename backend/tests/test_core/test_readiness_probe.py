"""Readiness probe tests.

Covers the scalable-deployment fix:

  * ``db_ping`` returns ``(True, None)`` on a working DB and
    ``(False, "<error>")`` on a failure / timeout — used by both the
    ``/ready`` endpoint and the startup gate.
  * ``wait_for_database_ready`` returns ``False`` after retries when the
    DB never becomes reachable, ``True`` once it succeeds.
  * ``/ready`` returns 200 with ``status: ready`` when DB ping succeeds.
  * ``/ready`` returns 503 with ``status: degraded`` when DB ping fails
    so the load balancer evicts the pod from rotation.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import pytest


@pytest.mark.asyncio
async def test_db_ping_returns_success_when_select_one_succeeds():
    from app.core import database as db_module

    class _FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def execute(self, _stmt):
            class _R:
                @staticmethod
                def scalar_one_or_none():
                    return 1

            return _R()

    with patch.object(db_module, "AsyncSessionLocal", lambda: _FakeSession()):
        ok, err = await db_module.db_ping(timeout_seconds=1.0)
    assert ok is True
    assert err is None


@pytest.mark.asyncio
async def test_db_ping_reports_unexpected_result():
    from app.core import database as db_module

    class _FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def execute(self, _stmt):
            class _R:
                @staticmethod
                def scalar_one_or_none():
                    return 0

            return _R()

    with patch.object(db_module, "AsyncSessionLocal", lambda: _FakeSession()):
        ok, err = await db_module.db_ping(timeout_seconds=1.0)
    assert ok is False
    assert "unexpected" in (err or "")


@pytest.mark.asyncio
async def test_db_ping_returns_failure_with_timeout_message_on_hang():
    """asyncpg connect that never resolves must surface as a timeout
    instead of hanging the probe indefinitely. This is the production
    failure mode that caused the 403 storm."""
    from app.core import database as db_module

    class _HangingSession:
        async def __aenter__(self):
            await asyncio.sleep(10)
            return self

        async def __aexit__(self, *_args):
            return False

        async def execute(self, _stmt):  # pragma: no cover — never reached
            return None

    with patch.object(db_module, "AsyncSessionLocal", lambda: _HangingSession()):
        ok, err = await db_module.db_ping(timeout_seconds=0.05)
    assert ok is False
    assert "timed out" in (err or "")


@pytest.mark.asyncio
async def test_db_ping_returns_failure_on_exception():
    from app.core import database as db_module

    class _ExplodingSession:
        async def __aenter__(self):
            raise ConnectionRefusedError("connection refused")

        async def __aexit__(self, *_args):  # pragma: no cover — never reached
            return False

    with patch.object(db_module, "AsyncSessionLocal", lambda: _ExplodingSession()):
        ok, err = await db_module.db_ping(timeout_seconds=1.0)
    assert ok is False
    assert "ConnectionRefusedError" in (err or "")
    assert "connection refused" in (err or "")


@pytest.mark.asyncio
async def test_wait_for_database_ready_succeeds_after_retries():
    """wait_for_database_ready retries until db_ping succeeds. Simulates
    Postgres becoming reachable after a transient VPC blip."""
    from app.core import database as db_module

    call_count = {"n": 0}

    async def fake_db_ping(*, timeout_seconds: float = 2.0):
        call_count["n"] += 1
        if call_count["n"] < 3:
            return (False, "transient")
        return (True, None)

    with patch.object(db_module, "db_ping", fake_db_ping):
        ok = await db_module.wait_for_database_ready(
            max_attempts=5,
            initial_backoff_seconds=0.01,
            max_backoff_seconds=0.02,
            probe_timeout_seconds=0.05,
        )
    assert ok is True
    assert call_count["n"] == 3


@pytest.mark.asyncio
async def test_wait_for_database_ready_returns_false_when_all_attempts_fail():
    """Exhausting retries returns False so the startup gate can exit
    the process and let the orchestrator reschedule."""
    from app.core import database as db_module

    async def fake_db_ping(*, timeout_seconds: float = 2.0):
        return (False, "still bad")

    with patch.object(db_module, "db_ping", fake_db_ping):
        ok = await db_module.wait_for_database_ready(
            max_attempts=3,
            initial_backoff_seconds=0.01,
            max_backoff_seconds=0.01,
            probe_timeout_seconds=0.05,
        )
    assert ok is False


@pytest.mark.asyncio
async def test_ready_endpoint_returns_200_when_db_ok(monkeypatch):
    """/ready returns ``status: ready`` and 200 when DB ping passes."""
    from httpx import ASGITransport, AsyncClient

    from app.core import database as db_module

    async def fake_db_ping(*, timeout_seconds: float = 2.0):
        return (True, None)

    monkeypatch.setattr(db_module, "db_ping", fake_db_ping)
    monkeypatch.setattr(db_module, "pool_saturation_ratio", lambda: 0.2)
    monkeypatch.setattr(
        db_module,
        "get_pool_status",
        lambda: {"pool_size": 10, "pool_checked_out": 2, "pool_checked_in": 8, "pool_overflow": 0, "max_overflow": 10},
    )

    from app.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/ready")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert body["db_pool_saturation"] == 0.2


@pytest.mark.asyncio
async def test_ready_endpoint_returns_503_when_db_fails(monkeypatch):
    """/ready returns 503 with ``status: degraded`` so the load balancer
    evicts the pod from rotation. This is the production failure mode
    the existing /health misses because /health only reads pool metadata
    and never actually calls connect()."""
    from httpx import ASGITransport, AsyncClient

    from app.core import database as db_module

    async def fake_db_ping(*, timeout_seconds: float = 2.0):
        return (False, "timed out after 2.0s")

    monkeypatch.setattr(db_module, "db_ping", fake_db_ping)
    monkeypatch.setattr(db_module, "pool_saturation_ratio", lambda: 0.0)
    monkeypatch.setattr(
        db_module,
        "get_pool_status",
        lambda: {"pool_size": 10, "pool_checked_out": 0, "pool_checked_in": 10, "pool_overflow": 0, "max_overflow": 10},
    )

    from app.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/ready")

    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "degraded"
    assert any("database" in r and "timed out" in r for r in body["reasons"])


@pytest.mark.asyncio
async def test_ready_endpoint_503_on_pool_saturation_fail(monkeypatch):
    """Saturation at/above the fail threshold returns 503 so the LB
    evicts the pod before requests start timing out waiting for a slot."""
    from httpx import ASGITransport, AsyncClient

    from app.core import database as db_module

    async def fake_db_ping(*, timeout_seconds: float = 2.0):
        return (True, None)

    monkeypatch.setattr(db_module, "db_ping", fake_db_ping)
    # 0.99 ratio crosses the default 0.98 fail threshold.
    monkeypatch.setattr(db_module, "pool_saturation_ratio", lambda: 0.99)
    monkeypatch.setattr(
        db_module,
        "get_pool_status",
        lambda: {"pool_size": 10, "pool_checked_out": 20, "pool_checked_in": 0, "pool_overflow": 10, "max_overflow": 10},
    )

    from app.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/ready")

    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "degraded"
    assert any("db_pool_saturation" in r for r in body["reasons"])


@pytest.mark.asyncio
async def test_ready_endpoint_handles_callable_pool_stats(monkeypatch):
    """The real pool helper path must work with QueuePool-style stat methods."""
    from httpx import ASGITransport, AsyncClient

    from app.core import database as db_module

    class _FakePool:
        @staticmethod
        def size():
            return 10

        @staticmethod
        def checkedout():
            return 6

        @staticmethod
        def checkedin():
            return 4

        @staticmethod
        def overflow():
            return 1

    async def fake_db_ping(*, timeout_seconds: float = 2.0):
        return (True, None)

    monkeypatch.setattr(db_module, "db_ping", fake_db_ping)
    monkeypatch.setattr(db_module, "engine", SimpleNamespace(pool=_FakePool()))
    monkeypatch.setattr(db_module, "max_overflow", 5)

    from app.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/ready")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert body["db_pool_saturation"] == 0.4
    assert body["pool"]["pool_size"] == 10
    assert body["pool"]["pool_checked_out"] == 6
