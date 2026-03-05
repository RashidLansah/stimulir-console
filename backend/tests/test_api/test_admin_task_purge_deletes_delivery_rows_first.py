import sys
import types
from uuid import uuid4

import pytest
from sqlalchemy.sql.dml import Delete


@pytest.mark.asyncio
async def test_hard_delete_tasks_deletes_notification_delivery_rows_before_notifications(mock_db_session):
    """
    Regression test: hard-delete cleanup must delete notification delivery pipeline rows
    (notification_delivery_attempts + notification_outbox) before deleting notifications.

    Without this ordering, Postgres FK constraints prevent purging tasks and the admin UI
    gets "stuck" when attempting a permanent delete/purge.
    """
    # Test environment doesn't always have supabase installed; stub it before importing app modules.
    if "supabase" not in sys.modules:
        supabase_stub = types.ModuleType("supabase")
        supabase_stub.create_client = lambda *args, **kwargs: None

        class _Client:  # pragma: no cover
            pass

        supabase_stub.Client = _Client
        sys.modules["supabase"] = supabase_stub

    from app.api.v1.admin import _hard_delete_tasks_with_cleanup

    task_id = uuid4()
    notif_id = uuid4()

    class _Result:
        def __init__(self, rows=None, rowcount: int | None = None):
            self._rows = rows or []
            self.rowcount = rowcount

        def all(self):
            return self._rows

    def _execute_side_effect(stmt, *args, **kwargs):
        table_name = getattr(getattr(stmt, "table", None), "name", None)
        sql_text = str(stmt)

        if table_name == "agent_chats":
            return _Result(rowcount=0)

        if "FROM context_requests" in sql_text and "SELECT context_requests.id" in sql_text:
            return _Result(rows=[])

        if "SELECT notifications.id" in sql_text:
            return _Result(rows=[(notif_id,)])

        if "session_recording_url" in sql_text:
            return _Result(rows=[])

        if table_name in {"notification_delivery_attempts", "notification_outbox", "notifications"}:
            return _Result(rowcount=1)

        # Default for remaining update/delete/select statements in this flow.
        return _Result(rowcount=0, rows=[])

    mock_db_session.execute.side_effect = _execute_side_effect

    await _hard_delete_tasks_with_cleanup(mock_db_session, [task_id])

    delete_tables: list[str] = []
    for call in mock_db_session.execute.call_args_list:
        stmt = call.args[0]
        if isinstance(stmt, Delete):
            delete_tables.append(stmt.table.name)

    assert "notification_delivery_attempts" in delete_tables
    assert "notification_outbox" in delete_tables
    assert "notifications" in delete_tables

    # Enforce ordering: attempts -> outbox -> notifications
    assert delete_tables.index("notification_delivery_attempts") < delete_tables.index("notification_outbox")
    assert delete_tables.index("notification_outbox") < delete_tables.index("notifications")
