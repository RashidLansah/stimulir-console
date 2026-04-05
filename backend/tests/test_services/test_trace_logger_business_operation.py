"""Tests for finance business operation binding in trace logger."""

from uuid import uuid4
from unittest.mock import MagicMock

import pytest

from app.models.agent_trace import AgentChat, AgentMessage
from app.models.business_operation import BusinessOperation
from app.services.trace_logger import ChatTraceLogger


class _ScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _MaxScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


@pytest.mark.asyncio
async def test_resolve_business_operation_returns_none_without_scope(mock_db_session):
    logger = ChatTraceLogger(mock_db_session)
    op = await logger._resolve_or_create_business_operation()
    assert op is None


@pytest.mark.asyncio
async def test_resolve_business_operation_creates_new_when_missing(mock_db_session):
    profile_id = uuid4()
    task_id = uuid4()
    mock_db_session.execute.return_value = _ScalarResult(None)

    logger = ChatTraceLogger(
        mock_db_session,
        task_id=task_id,
        business_profile_id=profile_id,
        business_operation_domain="finance_accounting",
        business_operation_type="month_end_close",
        business_operation_thread_type="task_thread",
        business_operation_month_key="2026-02",
        business_operation_mode_context="swipe",
    )

    op = await logger._resolve_or_create_business_operation()

    assert isinstance(op, BusinessOperation)
    assert op.business_profile_id == profile_id
    assert op.task_id == task_id
    assert op.operation_type == "month_end_close"
    assert op.month_key == "2026-02"
    assert mock_db_session.add.called
    assert mock_db_session.flush.called


@pytest.mark.asyncio
async def test_resolve_business_operation_reuses_existing(mock_db_session):
    existing = BusinessOperation(
        id=uuid4(),
        business_profile_id=uuid4(),
        domain="finance_accounting",
        operation_type="reporting",
        thread_type="month_workspace",
        month_key="2026-02",
        mode_context="list",
    )
    mock_db_session.execute.return_value = _ScalarResult(existing)

    logger = ChatTraceLogger(
        mock_db_session,
        business_profile_id=existing.business_profile_id,
        business_operation_type="reporting",
        business_operation_thread_type="month_workspace",
        business_operation_month_key="2026-02",
    )

    op = await logger._resolve_or_create_business_operation()
    assert op is existing


@pytest.mark.asyncio
async def test_resolve_business_operation_uses_context_defaults(mock_db_session):
    profile_id = uuid4()
    mock_db_session.execute.return_value = _ScalarResult(None)

    logger = ChatTraceLogger(
        mock_db_session,
        business_profile_id=profile_id,
        context_type="agent_chat_browser",
    )

    op = await logger._resolve_or_create_business_operation()

    assert isinstance(op, BusinessOperation)
    assert op.domain == "finance_accounting"
    assert op.operation_type == "month_end_close"
    assert op.thread_type == "task_thread"
    assert op.mode_context == "swipe"


@pytest.mark.asyncio
async def test_trace_logger_reuses_existing_chat_and_keeps_it_running(mock_db_session):
    existing = AgentChat(id=uuid4(), status="running", title="Slack Chat")
    mock_db_session.execute.return_value = _MaxScalarResult(3)

    logger = ChatTraceLogger(
        mock_db_session,
        existing_chat=existing,
        close_chat_on_complete=False,
    )

    await logger.start()
    assert logger.chat is existing
    assert logger._sequence_number == 3
    assert not mock_db_session.add.called

    await logger.log_user_message("hello")
    added_message = mock_db_session.add.call_args.args[0]
    assert isinstance(added_message, AgentMessage)
    assert added_message.chat_id == existing.id
    assert added_message.sequence_number == 4

    existing.complete = MagicMock()
    await logger.complete(success=True)
    existing.complete.assert_not_called()
    assert mock_db_session.commit.await_count == 1
