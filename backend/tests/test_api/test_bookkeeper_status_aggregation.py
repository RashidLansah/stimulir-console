import re
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import AsyncMock

import pytest
from starlette.requests import Request


@pytest.mark.asyncio
async def test_get_bookkeeper_status_counts_new_approved_terminal_shape(monkeypatch, mock_db_session):
    # Keep orchestration branch stable for this unit test.
    import sys
    import types

    if "supabase" not in sys.modules:
        supabase_stub = types.ModuleType("supabase")
        supabase_stub.create_client = lambda *args, **kwargs: None
        supabase_stub.Client = object
        sys.modules["supabase"] = supabase_stub

    from app.api.v1 import worker as worker_api

    monkeypatch.setattr(worker_api.settings, "CHOREO_ENABLED", False, raising=False)
    monkeypatch.setattr(
        worker_api.rbac,
        "get_user_role_in_profile",
        AsyncMock(return_value="owner"),
    )
    monkeypatch.setattr(
        worker_api,
        "resolve_authorized_business_scope",
        AsyncMock(return_value=SimpleNamespace(business_profile_id=uuid4())),
    )

    mock_db_session.execute.side_effect = [
        SimpleNamespace(scalar=lambda: 0),  # pending
        SimpleNamespace(scalar=lambda: 0),  # executing
        SimpleNamespace(scalar=lambda: 2),  # booked/success
        SimpleNamespace(scalar=lambda: 0),  # failed
        SimpleNamespace(scalar_one_or_none=lambda: None),  # currently executing
        SimpleNamespace(scalars=lambda: []),  # queued
        SimpleNamespace(scalars=lambda: []),  # recent
    ]

    await worker_api.get_bookkeeper_status(
        request=Request({"type": "http", "headers": [], "query_string": b""}),
        business_profile_id=uuid4(),
        db=mock_db_session,
        current_user={"id": str(uuid4())},
    )

    calls = mock_db_session.execute.call_args_list
    assert len(calls) == 7

    booked_stmt = calls[2].args[0]
    recent_stmt = calls[6].args[0]
    booked_sql = str(booked_stmt.compile(compile_kwargs={"literal_binds": True}))
    recent_sql = str(recent_stmt.compile(compile_kwargs={"literal_binds": True}))

    assert re.search(r"task_type\s*=\s*'bookkeeping'.*status\s*=\s*'booked'", booked_sql, re.DOTALL)
    assert "status = 'approved'" in booked_sql
    assert "task_type = 'reconciliation'" in booked_sql
    assert "bookkeeper_success" in booked_sql

    assert "status = 'approved'" in recent_sql
    assert "task_type = 'reconciliation'" in recent_sql
    assert "bookkeeper_success" in recent_sql
