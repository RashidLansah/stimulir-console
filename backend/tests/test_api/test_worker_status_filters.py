import re
from types import SimpleNamespace
from uuid import uuid4

import pytest


@pytest.mark.asyncio
async def test_get_status_data_filters_executing_failed_and_current_to_bank_transaction(mock_db_session):
    """
    Regression test: /api/v1/worker/status (and its SSE helper get_status_data)
    should only reflect the Research Worker domain (bank_transaction tasks).

    Previously, leased/failed reconciliation tasks were counted here, which made
    the Research Worker popover show Bookkeeper activity.
    """
    # Test environment doesn't always have supabase installed; stub it before importing app modules.
    import sys
    import types

    if "supabase" not in sys.modules:
        supabase_stub = types.ModuleType("supabase")
        supabase_stub.create_client = lambda *args, **kwargs: None

        class _Client:  # pragma: no cover
            pass

        supabase_stub.Client = _Client
        sys.modules["supabase"] = supabase_stub

    from app.api.v1.worker import get_status_data

    # Make db.execute return objects compatible with .scalar() / .scalar_one_or_none()
    mock_db_session.execute.side_effect = [
        SimpleNamespace(scalar=lambda: 0),  # queued
        SimpleNamespace(scalar=lambda: 0),  # executing
        SimpleNamespace(scalar=lambda: 0),  # researched
        SimpleNamespace(scalar=lambda: 0),  # failed
        SimpleNamespace(scalar_one_or_none=lambda: None),  # currently executing task
    ]

    business_profile_id = uuid4()
    await get_status_data(mock_db_session, business_profile_id)

    # Statements are passed directly to session.execute(...)
    calls = mock_db_session.execute.call_args_list
    assert len(calls) == 5

    # executing (2nd call), failed (4th call), leased/current (5th call)
    stmt_executing = calls[1].args[0]
    stmt_failed = calls[3].args[0]
    stmt_current = calls[4].args[0]

    def compiled_sql(stmt) -> str:
        return str(stmt.compile(compile_kwargs={"literal_binds": True}))

    def has_bank_transaction_filter(sql: str) -> bool:
        # Be tolerant of dialect/table alias differences; just require the literal.
        return re.search(r"task_type\s*=\s*'bank_transaction'", sql) is not None

    assert has_bank_transaction_filter(compiled_sql(stmt_executing))
    assert has_bank_transaction_filter(compiled_sql(stmt_failed))
    assert has_bank_transaction_filter(compiled_sql(stmt_current))
