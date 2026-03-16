import sys
import types
from unittest.mock import AsyncMock
from uuid import uuid4
from datetime import datetime, timedelta, timezone

import pytest

if "supabase" not in sys.modules:
    supabase_stub = types.ModuleType("supabase")
    supabase_stub.create_client = lambda *args, **kwargs: None
    supabase_stub.Client = object
    sys.modules["supabase"] = supabase_stub

from app.models.task import TaskType
from app.services.choreo_worker import (
    _ensure_shared_choreo_functions_loaded,
    _classify_research_probe_result,
    _classify_auth_failure_reason,
    _extract_ingestion_auth_handoff_signal,
    _extract_research_auth_handoff_signal,
    _is_ingestion_retryable_infra_error,
    _queued_ingestion_task_needs_local_rescue,
    _should_retry_ingestion_before_research,
    _infer_managed_auth_provider,
    _queued_task_queue_kind,
    _queued_task_needs_reenqueue,
    emit_ingestion_event,
    emit_research_event,
    choreo,
)


def test_classify_auth_failure_reason_detects_known_auth_walls():
    assert _classify_auth_failure_reason("Authentication required - sign in to continue") == "login_wall"
    assert _classify_auth_failure_reason("Access denied by Akamai challenge page") == "waf_block"
    assert _classify_auth_failure_reason("MFA required before continuing") == "mfa_required"


def test_infer_managed_auth_provider_prefers_google_for_bank_transaction():
    provider = _infer_managed_auth_provider(
        task_type=TaskType.BANK_TRANSACTION.value,
        existing_data={"provider": "xero"},
        blocked_reason="login_wall",
        reason="Session expired while loading login.xero.com",
        probe_final_url="https://login.xero.com/identity/user/login",
    )
    assert provider == "google"


def test_infer_managed_auth_provider_prefers_google_from_gmail_context():
    provider = _infer_managed_auth_provider(
        task_type=TaskType.BANK_TRANSACTION.value,
        existing_data={
            "ingestion_result_meta": {
                "mail": {
                    "providers": {
                        "gmail": {"status": "needs_reauth"},
                    }
                }
            }
        },
        blocked_reason=None,
        reason="gmail authorization expired",
        probe_final_url=None,
    )
    assert provider == "google"


def test_extract_ingestion_auth_handoff_signal_detects_gmail_auth_failure():
    ingestion_result = {
        "result_meta": {
            "mail": {
                "providers": {
                    "gmail": {
                        "status": "error",
                        "query_attempts": [
                            {
                                "status": "needs_reauth",
                                "error": "401 Unauthorized: invalid_grant",
                                "blocked_reason": "login_wall",
                            }
                        ],
                    }
                }
            }
        }
    }
    needs_handoff, blocked_reason, reason = _extract_ingestion_auth_handoff_signal(ingestion_result)
    assert needs_handoff is True
    assert blocked_reason == "login_wall"
    assert "401" in (reason or "")


def test_shared_choreo_loader_registers_accounting_publish_function(monkeypatch):
    monkeypatch.setattr("app.services.choreo_worker.settings.BOOKKEEPER_ENABLED", True)
    _ensure_shared_choreo_functions_loaded()
    function_ids = {definition.id for definition in choreo.registry.all_definitions()}
    assert "publish-reconciliation-to-accounting" in function_ids


def test_queued_ingestion_task_needs_local_rescue_for_repeated_enqueue_without_run():
    now = datetime(2026, 3, 16, 15, 31, 0)
    extracted = {
        "ingestion_enqueue_seq": 3,
        "ingestion_last_enqueued_at": "2026-03-16T15:29:30",
    }
    assert _queued_ingestion_task_needs_local_rescue(extracted, now) is True


def test_queued_ingestion_task_needs_local_rescue_ignores_research_lane_and_fresh_enqueues():
    now = datetime(2026, 3, 16, 15, 31, 0)
    research_extracted = {
        "research_results": {"foo": "bar"},
        "ingestion_enqueue_seq": 5,
        "ingestion_last_enqueued_at": "2026-03-16T15:20:00",
    }
    fresh_extracted = {
        "ingestion_enqueue_seq": 2,
        "ingestion_last_enqueued_at": "2026-03-16T15:30:40",
    }
    assert _queued_ingestion_task_needs_local_rescue(research_extracted, now) is False
    assert _queued_ingestion_task_needs_local_rescue(fresh_extracted, now) is False


def test_is_ingestion_retryable_infra_error_detects_top_level_status():
    ingestion_result = {"status": "infra_error"}
    assert _is_ingestion_retryable_infra_error(ingestion_result) is True


def test_is_ingestion_retryable_infra_error_detects_query_attempt_502():
    ingestion_result = {
        "result_meta": {
            "mail": {
                "providers": {
                    "gmail": {
                        "status": "ok",
                        "query_attempts": [
                            {"status": "error", "error": "Server error 502 Bad Gateway"},
                        ],
                    }
                }
            }
        }
    }
    assert _is_ingestion_retryable_infra_error(ingestion_result) is True


def test_is_ingestion_retryable_infra_error_ignores_clean_no_match():
    ingestion_result = {
        "status": "no_match",
        "result_meta": {
            "mail": {
                "providers": {
                    "gmail": {
                        "status": "ok",
                        "query_attempts": [
                            {"status": "ok", "error": None},
                        ],
                    }
                }
            }
        },
    }
    assert _is_ingestion_retryable_infra_error(ingestion_result) is False


def test_is_ingestion_retryable_infra_error_uses_hard_flag_false_from_decision():
    ingestion_result = {
        "status": "no_match",
        "result_meta": {
            "decision": {"mail_infra_hard_error": False},
            "mail": {
                "providers": {
                    "gmail": {
                        "status": "infra_error",
                        "query_attempts": [
                            {"status": "infra_error", "error": "Server error 502 Bad Gateway"},
                        ],
                    }
                }
            },
        },
    }
    assert _is_ingestion_retryable_infra_error(ingestion_result) is False


def test_is_ingestion_retryable_infra_error_uses_hard_flag_true_from_decision():
    ingestion_result = {
        "status": "no_match",
        "result_meta": {
            "decision": {"mail_infra_hard_error": True},
            "mail": {
                "providers": {
                    "gmail": {
                        "status": "ok",
                        "query_attempts": [{"status": "ok", "error": None}],
                    }
                }
            },
        },
    }
    assert _is_ingestion_retryable_infra_error(ingestion_result) is True


def test_should_retry_ingestion_before_research_for_no_match_before_retry_budget():
    assert (
        _should_retry_ingestion_before_research(
            ingestion_status="no_match",
            ingestion_attempt=1,
            required_ingestion_attempts=3,
            skip_research=False,
            invoice_found=False,
            retryable_infra_error=False,
        )
        is True
    )


def test_should_not_retry_ingestion_before_research_after_retry_budget_exhausted():
    assert (
        _should_retry_ingestion_before_research(
            ingestion_status="no_match",
            ingestion_attempt=3,
            required_ingestion_attempts=3,
            skip_research=False,
            invoice_found=False,
            retryable_infra_error=False,
        )
        is False
    )


def test_should_not_retry_ingestion_before_research_when_skip_research_true():
    assert (
        _should_retry_ingestion_before_research(
            ingestion_status="completed",
            ingestion_attempt=1,
            required_ingestion_attempts=3,
            skip_research=True,
            invoice_found=True,
            retryable_infra_error=False,
        )
        is False
    )


def test_extract_research_auth_handoff_signal_detects_auth_wall_from_success_output():
    research_result = {
        "success": True,
        "output": (
            "Gmail invoice search FAILED - Authentication blocked by Google security challenge. "
            "This browser or app may not be secure."
        ),
    }
    needs_handoff, blocked_reason, reason = _extract_research_auth_handoff_signal(research_result)
    assert needs_handoff is True
    assert blocked_reason in {"waf_block", "login_wall"}
    assert "authentication" in (reason or "").lower()


def test_extract_research_auth_handoff_signal_ignores_benign_signin_text():
    research_result = {
        "success": True,
        "output": (
            '{"gmail_invoice_search":{"found_invoice":true,'
            '"invoice_details":{"email_subject":"Your sign in alert"}}}'
        ),
    }
    needs_handoff, blocked_reason, reason = _extract_research_auth_handoff_signal(research_result)
    assert needs_handoff is False
    assert blocked_reason is None
    assert reason is None


def test_classify_research_probe_result_fails_closed_for_google_session_only():
    auth_state, needs_handoff, blocked_reason = _classify_research_probe_result(
        probe_authenticated=False,
        probe_blocked_reason=None,
        probe_final_url=None,
        probe_message=None,
        auth_mode="session_only",
        managed_auth_provider="google",
    )
    assert auth_state == "unauthenticated"
    assert needs_handoff is True
    assert blocked_reason == "login_wall"


def test_queued_task_needs_reenqueue_when_timestamp_missing():
    now = datetime(2026, 3, 5, 12, 0, 0)
    assert _queued_task_needs_reenqueue({}, now, cooldown_seconds=120) is True


def test_queued_task_queue_kind_defaults_to_ingestion_for_plain_source_task():
    extracted = {
        "provider": "xero",
        "source": "admin_test_injection",
        "contact_name": "Anthropic, PBC",
    }
    assert _queued_task_queue_kind(extracted) == "ingestion"


def test_queued_task_queue_kind_preserves_research_for_reauth_resume_task():
    extracted = {
        "provider": "xero",
        "reauth_handoff_required": True,
        "needs_context_reason": "Xero login required to continue browser research",
    }
    assert _queued_task_queue_kind(extracted) == "research"


def test_queued_task_needs_reenqueue_false_when_recently_enqueued():
    now = datetime(2026, 3, 5, 12, 0, 0)
    extracted = {
        "research_last_enqueued_at": (now - timedelta(seconds=30)).isoformat(),
    }
    assert _queued_task_needs_reenqueue(extracted, now, queue_kind="research", cooldown_seconds=120) is False


def test_queued_task_needs_reenqueue_self_heals_plain_task_back_to_ingestion():
    now = datetime(2026, 3, 5, 12, 0, 0)
    extracted = {
        "research_last_enqueued_at": (now - timedelta(seconds=30)).isoformat(),
    }
    assert _queued_task_needs_reenqueue(extracted, now, queue_kind="ingestion", cooldown_seconds=120) is True


def test_queued_task_needs_reenqueue_true_when_stale_zulu_timestamp():
    now = datetime(2026, 3, 5, 12, 0, 0)
    stale = (now - timedelta(minutes=10)).replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
    extracted = {"research_last_enqueued_at": stale}
    assert _queued_task_needs_reenqueue(extracted, now, queue_kind="research", cooldown_seconds=120) is True


@pytest.mark.asyncio
async def test_emit_research_event_skips_when_ingestion_still_running(monkeypatch):
    task_id = str(uuid4())
    business_profile_id = str(uuid4())
    mock_send = AsyncMock()

    monkeypatch.setattr(choreo, "send", mock_send)
    monkeypatch.setattr(
        "app.services.choreo_worker._task_marked_skip_research",
        AsyncMock(return_value=False),
    )
    monkeypatch.setattr(
        "app.services.choreo_worker._task_has_active_ingestion_run",
        AsyncMock(return_value=True),
    )

    await emit_research_event(task_id, business_profile_id, db=object())

    mock_send.assert_not_called()


@pytest.mark.asyncio
async def test_emit_research_event_enqueues_when_ingestion_not_running(monkeypatch):
    task_id = str(uuid4())
    business_profile_id = str(uuid4())
    mock_send = AsyncMock()

    monkeypatch.setattr(choreo, "send", mock_send)
    monkeypatch.setattr(
        "app.services.choreo_worker._task_marked_skip_research",
        AsyncMock(return_value=False),
    )
    monkeypatch.setattr(
        "app.services.choreo_worker._task_has_active_ingestion_run",
        AsyncMock(return_value=False),
    )

    await emit_research_event(task_id, business_profile_id, db=object())

    mock_send.assert_awaited_once()


@pytest.mark.asyncio
async def test_emit_research_event_skips_when_task_marked_skip_research(monkeypatch):
    task_id = str(uuid4())
    business_profile_id = str(uuid4())
    mock_send = AsyncMock()

    monkeypatch.setattr(choreo, "send", mock_send)
    monkeypatch.setattr(
        "app.services.choreo_worker._task_marked_skip_research",
        AsyncMock(return_value=True),
    )
    monkeypatch.setattr(
        "app.services.choreo_worker._task_has_active_ingestion_run",
        AsyncMock(return_value=False),
    )

    await emit_research_event(task_id, business_profile_id, db=object())

    mock_send.assert_not_called()


@pytest.mark.asyncio
async def test_emit_ingestion_event_skips_when_ingestion_still_running(monkeypatch):
    task_id = str(uuid4())
    business_profile_id = str(uuid4())
    mock_send = AsyncMock()

    monkeypatch.setattr(choreo, "send", mock_send)
    monkeypatch.setattr(
        "app.services.choreo_worker._task_has_active_ingestion_run",
        AsyncMock(return_value=True),
    )

    await emit_ingestion_event(task_id, business_profile_id, db=object())

    mock_send.assert_not_called()


@pytest.mark.asyncio
async def test_emit_ingestion_event_enqueues_when_idle(monkeypatch):
    task_id = str(uuid4())
    business_profile_id = str(uuid4())
    mock_send = AsyncMock()

    monkeypatch.setattr(choreo, "send", mock_send)
    monkeypatch.setattr(
        "app.services.choreo_worker._task_has_active_ingestion_run",
        AsyncMock(return_value=False),
    )

    await emit_ingestion_event(task_id, business_profile_id, db=object())

    mock_send.assert_awaited_once()
    args = mock_send.await_args.args
    assert args[0] == "bank_transaction.ingestion_needed"
