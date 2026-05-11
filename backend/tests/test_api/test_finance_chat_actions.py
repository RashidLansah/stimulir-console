"""Endpoint tests for finance action proposals and execution."""

import json
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.business_scope import BusinessScope
from app.api.v1 import finance_chat
from app.core.database import get_db
from app.models.task import BusinessProfile
from app.services.finance_integrations.attio_client import AttioCompanyResult
from app.services.finance_integrations.stripe_client import (
    StripeBalanceSnapshot,
    StripeChargeSummary,
    StripeDataClientError,
    StripeInvoiceSummary,
)
from app.services.persona_router import PersonaSelection


@pytest.fixture
def finance_action_client():
    app = FastAPI()
    app.include_router(finance_chat.router, prefix="/api/v1/finance-chat")

    fake_db = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.flush = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.rollback = AsyncMock()

    async def _fake_user():
        return {"id": str(uuid4()), "email": "owner@example.com"}

    async def _fake_db():
        yield fake_db

    app.dependency_overrides[deps.get_current_user] = _fake_user
    app.dependency_overrides[get_db] = _fake_db

    with TestClient(app) as client:
        yield client, fake_db

    app.dependency_overrides.clear()


class _FakeTrace:
    def __init__(self) -> None:
        self.chat = type("TraceChat", (), {"id": uuid4()})()

    async def start(self):
        return None

    async def log_user_message(self, _message):
        return None

    async def log_prompt_loaded(self, *_args, **_kwargs):
        return None

    async def log_assistant_message(self, _message):
        return None

    async def complete(self, **_kwargs):
        return None

    async def log_validation(self, *_args, **_kwargs):
        return None

    async def log_warning(self, *_args, **_kwargs):
        return None

    def set_model(self, *_args, **_kwargs):
        return None


def test_finance_action_chat_proposes_attio_followup(finance_action_client):
    client, _fake_db = finance_action_client
    business_profile_id = uuid4()
    fake_attio = AsyncMock()
    fake_attio.lookup_company = AsyncMock(
        return_value=AttioCompanyResult(
            record_id=str(uuid4()),
            name="Supabase",
            domain="supabase.com",
            url="https://app.attio.com/companies/supabase",
        )
    )

    with (
        patch.object(
            finance_chat,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(finance_chat, "get_business_attio_client", new=AsyncMock(return_value=fake_attio)),
    ):
        response = client.post(
            "/api/v1/finance-chat/chat/action",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": "Create an Attio follow-up task for this supplier about the invoice drift next week",
                    }
                ],
                "mode": "chat",
                "attachments": [
                    {
                        "id": "task-1",
                        "type": "task",
                        "name": "Review Supabase invoice",
                        "content": json.dumps(
                            {
                                "id": "task-1",
                                "summary": "Review Supabase invoice mismatch",
                                "vendor": "Supabase",
                                "company_domain": "supabase.com",
                                "description": "Currency-adjusted variance on recurring invoice",
                            }
                        ),
                    }
                ],
                "context": {
                    "business_profile_id": str(business_profile_id),
                    "chat_session_id": "local-123",
                },
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert "prepared a follow-up task" in body["content"].lower()
    assert len(body["proposed_actions"]) == 1
    proposal = body["proposed_actions"][0]
    assert proposal["action_type"] == "attio_create_task"
    assert proposal["payload"]["business_profile_id"] == str(business_profile_id)
    assert proposal["payload"]["company_name"] == "Supabase"
    assert proposal["payload"]["company_domain"] == "supabase.com"
    assert proposal["payload"]["due_in_days"] == 7


def test_finance_action_execute_runs_attio_task_creation(finance_action_client):
    client, fake_db = finance_action_client
    business_profile_id = uuid4()

    with (
        patch.object(
            finance_chat,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(
            finance_chat,
            "execute_action",
            new=AsyncMock(
                return_value={
                    "provider": "attio",
                    "task_id": "task_123",
                    "url": "https://app.attio.com/tasks/task_123",
                }
            ),
        ),
    ):
        response = client.post(
            "/api/v1/finance-chat/chat/action/execute",
            json={
                "confirmed": True,
                "action": {
                    "action_type": "attio_create_task",
                    "title": "Create Attio follow-up task for Supabase",
                    "description": "Create a follow-up task in Attio",
                    "target_type": "crm_company",
                    "target_id": str(uuid4()),
                    "payload": {
                        "business_profile_id": str(business_profile_id),
                        "record_id": str(uuid4()),
                        "company_name": "Supabase",
                        "title": "Follow up with Supabase on invoice drift",
                        "due_in_days": 3,
                    },
                    "confidence": 0.91,
                    "reasoning": "Pinned finance task requires follow-up in CRM.",
                },
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["result"]["task_id"] == "task_123"
    added_action = None
    for call in fake_db.add.call_args_list:
        candidate = call.args[0] if call.args else None
        if getattr(candidate, "action_type", None) == "attio_create_task":
            added_action = candidate
            break
    assert added_action is not None
    assert added_action.action_type == "attio_create_task"
    assert added_action.payload["business_profile_id"] == str(business_profile_id)
    fake_db.commit.assert_awaited()


def test_finance_action_chat_embeds_pending_confirmation_artifact(finance_action_client):
    client, _fake_db = finance_action_client
    business_profile_id = uuid4()
    fake_attio = AsyncMock()
    fake_attio.lookup_company = AsyncMock(
        return_value=AttioCompanyResult(
            record_id=str(uuid4()),
            name="Supabase",
            domain="supabase.com",
            url="https://app.attio.com/companies/supabase",
        )
    )

    with (
        patch.object(
            finance_chat,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(finance_chat, "get_business_attio_client", new=AsyncMock(return_value=fake_attio)),
    ):
        response = client.post(
            "/api/v1/finance-chat/chat/action",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": "Create an Attio follow-up task for Supabase about invoice drift",
                    }
                ],
                "mode": "chat",
                "context": {"business_profile_id": str(business_profile_id)},
            },
        )

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert "application/vnd.stimulir.finance+json" in data["content"]
    assert '"kind": "pending_confirmation"' in data["content"]


def test_finance_chat_prefers_live_revenue_snapshot_when_connected(finance_action_client):
    client, _fake_db = finance_action_client
    business_profile_id = uuid4()
    fake_stripe = AsyncMock()
    fake_stripe.list_recent_charges = AsyncMock(
        return_value=[
            StripeChargeSummary(
                charge_id="ch_1",
                amount=4_800_00,
                amount_captured=4_800_00,
                currency="GBP",
                created_at=datetime(2026, 1, 18, 12, 0, 0),
                status="succeeded",
                paid=True,
                customer_name="Acme Europe",
                description="January collections",
            ),
            StripeChargeSummary(
                charge_id="ch_2",
                amount=5_100_00,
                amount_captured=5_100_00,
                currency="GBP",
                created_at=datetime(2026, 2, 18, 12, 0, 0),
                status="succeeded",
                paid=True,
                customer_name="Acme Europe",
                description="February collections",
            ),
            StripeChargeSummary(
                charge_id="ch_3",
                amount=5_450_00,
                amount_captured=5_450_00,
                currency="GBP",
                created_at=datetime(2026, 3, 18, 12, 0, 0),
                status="succeeded",
                paid=True,
                customer_name="Acme Europe",
                description="March collections",
            ),
        ]
    )
    fake_stripe.list_recent_invoices = AsyncMock(
        return_value=[
            StripeInvoiceSummary(
                invoice_id="in_1",
                total=5_000_00,
                amount_paid=5_000_00,
                amount_remaining=0,
                currency="GBP",
                status="paid",
                billing_reason="subscription_cycle",
                created_at=datetime(2026, 1, 15, 9, 0, 0),
                due_at=datetime(2026, 1, 31, 9, 0, 0),
                customer_name="Acme Europe",
                hosted_invoice_url="https://stripe.test/in_1",
            ),
            StripeInvoiceSummary(
                invoice_id="in_2",
                total=5_250_00,
                amount_paid=5_000_00,
                amount_remaining=250_00,
                currency="GBP",
                status="open",
                billing_reason="subscription_cycle",
                created_at=datetime(2026, 2, 15, 9, 0, 0),
                due_at=datetime(2026, 2, 28, 9, 0, 0),
                customer_name="Acme Europe",
                hosted_invoice_url="https://stripe.test/in_2",
            ),
            StripeInvoiceSummary(
                invoice_id="in_3",
                total=5_600_00,
                amount_paid=5_450_00,
                amount_remaining=150_00,
                currency="GBP",
                status="open",
                billing_reason="subscription_cycle",
                created_at=datetime(2026, 3, 15, 9, 0, 0),
                due_at=datetime(2026, 3, 31, 9, 0, 0),
                customer_name="Acme Europe",
                hosted_invoice_url="https://stripe.test/in_3",
            ),
        ]
    )
    fake_stripe.retrieve_balance = AsyncMock(
        return_value=StripeBalanceSnapshot(
            available={"GBP": 7_250_00},
            pending={"GBP": 1_100_00},
            livemode=False,
        )
    )

    with (
        patch.object(
            finance_chat,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(finance_chat, "prepare_cloud_query_charge", return_value={"business_profile_id": str(business_profile_id)}),
        patch.object(finance_chat, "guard_cloud_query_credits", new=AsyncMock(return_value=None)),
        patch.object(finance_chat, "track_cloud_query_credits", new=AsyncMock()),
        patch.object(
            finance_chat,
            "select_persona",
            return_value=PersonaSelection(
                mode="finance_operator",
                focus="cash and close discipline",
                goal="Summarize financial status with operator-level clarity",
                selection_reason="fixture test",
            ),
        ),
        patch.object(finance_chat, "ChatTraceLogger", return_value=_FakeTrace()),
        patch.object(finance_chat, "get_business_stripe_client", new=AsyncMock(return_value=fake_stripe)),
    ):
        response = client.post(
            "/api/v1/finance-chat/chat",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": "Show me a revenue trend chart and dashboard",
                    }
                ],
                "mode": "chat",
                "context": {
                    "business_profile_id": str(business_profile_id),
                    "artifact_type": "application/vnd.stimulir.finance+json",
                    "visualization_required": True,
                    "output_style": "dashboard",
                    "month_key": "2026-03",
                },
            },
        )

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["model"] == "live-finance-snapshot"
    assert "application/vnd.stimulir.finance+json" in data["content"]
    assert '"kind": "chart"' in data["content"]
    assert "Billed vs collected" in data["content"]
    assert "Monthly billed" in data["content"]


def test_finance_chat_stream_requires_artifact_prompt_and_provider_context(finance_action_client):
    client, _fake_db = finance_action_client
    business_profile_id = uuid4()
    assemble_prompt_mock = AsyncMock(return_value="BASE PROMPT")

    async def _dummy_stream(**_kwargs):
        yield 'data: {"type":"done"}\n\n'

    with (
        patch.object(
            finance_chat,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(
            finance_chat,
            "_augment_finance_prompt_context",
            new=AsyncMock(
                return_value={
                    "business_profile_id": str(business_profile_id),
                    "month_key": "2026-03",
                    "connected_finance_providers": "- provider=stripe; slot=revenue; status=connected; label=Acme Stripe; mode=test",
                    "live_finance_snapshot_intent": "revenue_summary",
                    "live_finance_snapshot": '{"intent":"revenue_summary","artifacts":[{"kind":"chart","title":"Billed vs collected"}]}',
                }
            ),
        ),
        patch.object(finance_chat, "_build_finance_assembled_prompt", new=assemble_prompt_mock),
        patch("app.services.chat_capability_manifest.render_slack_team_members_context", new=AsyncMock(return_value=None)),
        patch("app.services.skill_loader.match_and_format_skill", new=AsyncMock(return_value=(None, None))),
        patch.object(
            finance_chat,
            "select_persona",
            return_value=PersonaSelection(
                mode="finance_operator",
                focus="cash and close discipline",
                goal="Summarize financial status with operator-level clarity",
                selection_reason="stream regression test",
            ),
        ),
        patch.object(finance_chat, "_is_llm_ready", return_value=True),
        patch.object(
            finance_chat.workspace_tool_runtime_orchestrator,
            "resolve_lane",
            return_value=SimpleNamespace(use_sandbox=True, mode="force", sandbox_enabled=True),
        ),
        patch.object(
            finance_chat.workspace_tool_runtime_orchestrator,
            "stream_chat_turn",
            side_effect=lambda **kwargs: _dummy_stream(**kwargs),
        ) as stream_turn_mock,
    ):
        response = client.post(
            "/api/v1/finance-chat/chat/stream",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": "Show me a revenue trend chart and dashboard",
                    }
                ],
                "mode": "chat",
                "context": {
                    "business_profile_id": str(business_profile_id),
                    "month_key": "2026-03",
                },
            },
        )

    assert response.status_code == 200
    kwargs = assemble_prompt_mock.await_args.kwargs
    assert kwargs["require_artifact"] is True
    stream_kwargs = stream_turn_mock.call_args.kwargs
    assert "artifact output required" in stream_kwargs["system_prompt"]
    assert "connected_finance_providers" in stream_kwargs["system_prompt"]
    assert "live_finance_snapshot" in stream_kwargs["system_prompt"]


def test_finance_chat_stream_injects_matched_skill_into_stream_context(finance_action_client):
    client, _fake_db = finance_action_client
    business_profile_id = uuid4()
    assemble_prompt_mock = AsyncMock(return_value="BASE PROMPT")

    async def _dummy_stream(**_kwargs):
        yield 'data: {"type":"done"}\n\n'

    with (
        patch.object(
            finance_chat,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(
            finance_chat,
            "_augment_finance_prompt_context",
            new=AsyncMock(
                return_value={
                    "business_profile_id": str(business_profile_id),
                    "month_key": "2026-03",
                    "task_data": '[{"taskId":"task-1","status":"pending","vendor":"Apple","amount":"49.99"}]',
                }
            ),
        ),
        patch.object(finance_chat, "_build_finance_assembled_prompt", new=assemble_prompt_mock),
        patch("app.services.chat_capability_manifest.render_slack_team_members_context", new=AsyncMock(return_value=None)),
        patch.object(
            finance_chat,
            "select_persona",
            return_value=PersonaSelection(
                mode="finance_operator",
                focus="cash and close discipline",
                goal="Summarize financial status with operator-level clarity",
                selection_reason="skill regression test",
            ),
        ),
        patch.object(finance_chat, "_is_llm_ready", return_value=True),
        patch.object(
            finance_chat.workspace_tool_runtime_orchestrator,
            "resolve_lane",
            return_value=SimpleNamespace(use_sandbox=True, mode="force", sandbox_enabled=True),
        ),
        patch("app.services.skill_loader.match_and_format_skill", new=AsyncMock(return_value=(
            '<active_skill id="finance_close_tracker" name="Finance Close Tracker" format="inline_widget">skill</active_skill>',
            {
                "skill_id": "finance_close_tracker",
                "skill_name": "Finance Close Tracker",
                "output_format": "inline_widget",
                "inline": True,
                "widget_type": "application/vnd.stimulir.widget+html",
            },
        ))),
        patch.object(
            finance_chat.workspace_tool_runtime_orchestrator,
            "stream_chat_turn",
            side_effect=lambda **kwargs: _dummy_stream(**kwargs),
        ) as stream_turn_mock,
    ):
        response = client.post(
            "/api/v1/finance-chat/chat/stream",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": "What's the status of my tasks this month?",
                    }
                ],
                "mode": "chat",
                "context": {
                    "business_profile_id": str(business_profile_id),
                    "month_key": "2026-03",
                },
            },
        )

    assert response.status_code == 200
    stream_kwargs = stream_turn_mock.call_args.kwargs
    assert stream_kwargs["context"]["_active_skill"]["skill_id"] == "finance_close_tracker"
    assert stream_kwargs["context"]["_active_skill"]["skill_name"] == "Finance Close Tracker"
    assert "<active_skill id=\"finance_close_tracker\"" in stream_kwargs["system_prompt"]


def test_finance_chat_stream_suppresses_inline_widget_skill_for_spreadsheet_requests(
    finance_action_client,
):
    client, _fake_db = finance_action_client
    business_profile_id = uuid4()
    assemble_prompt_mock = AsyncMock(return_value="BASE PROMPT")

    async def _dummy_stream(**_kwargs):
        yield 'data: {"type":"done"}\n\n'

    with (
        patch.object(
            finance_chat,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(
            finance_chat,
            "_augment_finance_prompt_context",
            new=AsyncMock(
                return_value={
                    "business_profile_id": str(business_profile_id),
                    "month_key": "2026-03",
                    "task_data": '[{"taskId":"task-1","status":"pending","vendor":"Apple","amount":"49.99"}]',
                }
            ),
        ),
        patch.object(finance_chat, "_build_finance_assembled_prompt", new=assemble_prompt_mock),
        patch("app.services.chat_capability_manifest.render_slack_team_members_context", new=AsyncMock(return_value=None)),
        patch.object(
            finance_chat,
            "select_persona",
            return_value=PersonaSelection(
                mode="finance_operator",
                focus="cash and close discipline",
                goal="Summarize financial status with operator-level clarity",
                selection_reason="grid skill suppression regression test",
            ),
        ),
        patch.object(finance_chat, "_is_llm_ready", return_value=True),
        patch.object(
            finance_chat.workspace_tool_runtime_orchestrator,
            "resolve_lane",
            return_value=SimpleNamespace(use_sandbox=True, mode="force", sandbox_enabled=True),
        ),
        patch(
            "app.services.skill_loader.match_and_format_skill",
            new=AsyncMock(
                return_value=(
                    '<active_skill id="finance_close_tracker" name="Finance Close Tracker" format="inline_widget">skill</active_skill>',
                    {
                        "skill_id": "finance_close_tracker",
                        "skill_name": "Finance Close Tracker",
                        "output_format": "inline_widget",
                        "inline": True,
                        "widget_type": "application/vnd.stimulir.widget+html",
                    },
                )
            ),
        ),
        patch.object(
            finance_chat.workspace_tool_runtime_orchestrator,
            "stream_chat_turn",
            side_effect=lambda **kwargs: _dummy_stream(**kwargs),
        ) as stream_turn_mock,
    ):
        response = client.post(
            "/api/v1/finance-chat/chat/stream",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": "Analyse the april close data and put it in a spreadsheet",
                    }
                ],
                "mode": "chat",
                "context": {
                    "business_profile_id": str(business_profile_id),
                    "month_key": "2026-03",
                },
            },
        )

    assert response.status_code == 200
    assert (
        assemble_prompt_mock.await_args.kwargs["preferred_artifact_type"]
        == finance_chat.GRID_ARTIFACT_TYPE
    )
    stream_kwargs = stream_turn_mock.call_args.kwargs
    assert "_active_skill" not in stream_kwargs["context"]
    assert "<active_skill id=\"finance_close_tracker\"" not in stream_kwargs["system_prompt"]
    assert "artifact output required" in stream_kwargs["system_prompt"]


def test_finance_chat_stream_keeps_onboarding_prompt_on_normal_stream_path(finance_action_client):
    client, fake_db = finance_action_client
    business_profile_id = uuid4()
    assemble_prompt_mock = AsyncMock(return_value="BASE PROMPT")

    async def _dummy_stream(**_kwargs):
        yield 'data: {"type":"done"}\n\n'

    with (
        patch.object(
            finance_chat,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(
            finance_chat,
            "_augment_finance_prompt_context",
            new=AsyncMock(
                return_value={
                    "business_profile_id": str(business_profile_id),
                    "month_key": "2026-03",
                }
            ),
        ),
        patch.object(finance_chat, "_build_finance_assembled_prompt", new=assemble_prompt_mock),
        patch("app.services.chat_capability_manifest.render_slack_team_members_context", new=AsyncMock(return_value=None)),
        patch.object(
            finance_chat,
            "select_persona",
            return_value=PersonaSelection(
                mode="finance_operator",
                focus="operator setup context",
                goal="Answer onboarding-style finance questions in the normal chat lane",
                selection_reason="onboarding should stay on the normal stream path",
            ),
        ),
        patch.object(finance_chat, "_is_llm_ready", return_value=True),
        patch.object(
            finance_chat.workspace_tool_runtime_orchestrator,
            "resolve_lane",
            return_value=SimpleNamespace(use_sandbox=True, mode="force", sandbox_enabled=True),
        ),
        patch("app.services.skill_loader.match_and_format_skill", new=AsyncMock(return_value=(None, None))),
        patch("app.services.skill_loader.restore_skill_from_context", return_value=(None, None)),
        patch(
            "app.services.capabilities_gateway.execute_capability",
            new=AsyncMock(),
        ) as execute_capability_mock,
        patch.object(
            finance_chat.workspace_tool_runtime_orchestrator,
            "stream_chat_turn",
            side_effect=lambda **kwargs: _dummy_stream(**kwargs),
        ) as stream_turn_mock,
    ):
        response = client.post(
            "/api/v1/finance-chat/chat/stream",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": "Help me complete onboarding by confirming my business profile and choosing what I want to do first.",
                    }
                ],
                "mode": "chat",
                "context": {
                    "business_profile_id": str(business_profile_id),
                },
            },
        )

    assert response.status_code == 200
    stream_turn_mock.assert_called_once()
    execute_capability_mock.assert_not_awaited()
    fake_db.commit.assert_not_awaited()
    stream_kwargs = stream_turn_mock.call_args.kwargs
    assert "get_business_profile_confirmation_card" not in stream_kwargs["system_prompt"]


def test_finance_chat_routes_financial_model_setup_through_llm(finance_action_client):
    client, _fake_db = finance_action_client
    business_profile_id = uuid4()
    fake_llm = MagicMock()
    fake_llm.generate = AsyncMock(
        return_value={
            "success": True,
            "content": "I need to decide whether to use connected revenue data or start fresh.",
            "model": "test-finance-model",
            "provider": "test",
        }
    )
    assemble_prompt_mock = AsyncMock(return_value="BASE PROMPT")

    with (
        patch.object(
            finance_chat,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(finance_chat, "prepare_cloud_query_charge", return_value={"business_profile_id": str(business_profile_id)}),
        patch.object(finance_chat, "guard_cloud_query_credits", new=AsyncMock(return_value=None)),
        patch.object(finance_chat, "track_cloud_query_credits", new=AsyncMock()),
        patch.object(finance_chat, "ChatTraceLogger", return_value=_FakeTrace()),
        patch.object(finance_chat, "_build_finance_assembled_prompt", new=assemble_prompt_mock),
        patch.object(finance_chat, "maybe_select_adaptive_execution", new=AsyncMock(return_value=None)),
        patch.object(finance_chat, "get_growth_llm", return_value=fake_llm),
        patch.object(finance_chat, "_is_llm_ready", return_value=True),
    ):
        response = client.post(
            "/api/v1/finance-chat/chat",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": "Can we work on a financial model for Stimulir?",
                    }
                ],
                "mode": "chat",
                "context": {
                    "business_profile_id": str(business_profile_id),
                    "month_key": "2026-04",
                },
            },
        )

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["model"] == "test-finance-model"
    assert "connected revenue data" in data["content"]
    assert "deterministic-finance-widget" not in json.dumps(data)
    system_prompt = fake_llm.generate.await_args.kwargs["system_prompt"]
    assert "<financial_modeling_setup_contract>" in system_prompt
    assert "do not generate a workbook artifact in this turn" in system_prompt


def test_finance_chat_stream_routes_financial_model_setup_through_skill(finance_action_client):
    client, _fake_db = finance_action_client
    business_profile_id = uuid4()
    assemble_prompt_mock = AsyncMock(return_value="BASE PROMPT")

    async def _dummy_stream(**_kwargs):
        yield 'data: {"type":"done"}\n\n'

    with (
        patch.object(
            finance_chat,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(
            finance_chat,
            "_augment_finance_prompt_context",
            new=AsyncMock(
                return_value={
                    "business_profile_id": str(business_profile_id),
                    "month_key": "2026-04",
                }
            ),
        ),
        patch.object(finance_chat, "_build_finance_assembled_prompt", new=assemble_prompt_mock),
        patch("app.services.chat_capability_manifest.render_slack_team_members_context", new=AsyncMock(return_value=None)),
        patch(
            "app.services.skill_loader.match_and_format_skill",
            new=AsyncMock(
                return_value=(
                    '<active_skill id="financial_modeling" name="Financial Modeling" format="artifact">skill</active_skill>',
                    {
                        "skill_id": "financial_modeling",
                        "skill_name": "Financial Modeling",
                        "skill_version": "1.0.0",
                        "output_format": "artifact",
                        "inline": False,
                        "widget_type": None,
                    },
                )
            ),
        ),
        patch("app.services.skill_loader.restore_skill_from_context", return_value=(None, None)),
        patch.object(finance_chat, "_is_llm_ready", return_value=True),
        patch.object(
            finance_chat.workspace_tool_runtime_orchestrator,
            "resolve_lane",
            return_value=SimpleNamespace(use_sandbox=True, mode="force", sandbox_enabled=True),
        ),
        patch.object(
            finance_chat.workspace_tool_runtime_orchestrator,
            "stream_chat_turn",
            side_effect=lambda **kwargs: _dummy_stream(**kwargs),
        ) as stream_turn_mock,
    ):
        response = client.post(
            "/api/v1/finance-chat/chat/stream",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": "Build a financial model for the next 12 months",
                    }
                ],
                "mode": "chat",
                "context": {
                    "business_profile_id": str(business_profile_id),
                    "month_key": "2026-04",
                },
            },
        )

    assert response.status_code == 200
    assert response.text.strip()
    stream_turn_mock.assert_called_once()
    stream_kwargs = stream_turn_mock.call_args.kwargs
    assert stream_kwargs["context"]["_active_skill"]["skill_id"] == "financial_modeling"
    assert '<active_skill id="financial_modeling"' in stream_kwargs["system_prompt"]
    assert "<financial_modeling_setup_contract>" in stream_kwargs["system_prompt"]
    assert "do not generate a workbook artifact in this turn" in stream_kwargs["system_prompt"]
    assert "Emit that choice as a compact inline HTML choice widget" in stream_kwargs["system_prompt"]


def test_finance_chat_stream_uses_tool_intent_contract_for_financial_model_generation(finance_action_client):
    client, _fake_db = finance_action_client
    business_profile_id = uuid4()
    assemble_prompt_mock = AsyncMock(return_value="BASE PROMPT")

    async def _dummy_stream(**_kwargs):
        yield 'data: {"type":"done"}\n\n'

    with (
        patch.object(
            finance_chat,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(
            finance_chat,
            "_augment_finance_prompt_context",
            new=AsyncMock(
                return_value={
                    "business_profile_id": str(business_profile_id),
                    "month_key": "2026-04",
                }
            ),
        ),
        patch.object(finance_chat, "_build_finance_assembled_prompt", new=assemble_prompt_mock),
        patch("app.services.chat_capability_manifest.render_slack_team_members_context", new=AsyncMock(return_value=None)),
        patch(
            "app.services.skill_loader.match_and_format_skill",
            new=AsyncMock(
                return_value=(
                    '<active_skill id="financial_modeling" name="Financial Modeling" format="tool_intents">skill</active_skill>',
                    {
                        "skill_id": "financial_modeling",
                        "skill_name": "Financial Modeling",
                        "skill_version": "1.0.0",
                        "output_format": "tool_intents",
                        "inline": False,
                        "widget_type": None,
                    },
                )
            ),
        ),
        patch("app.services.skill_loader.restore_skill_from_context", return_value=(None, None)),
        patch.object(finance_chat, "_is_llm_ready", return_value=True),
        patch.object(
            finance_chat.workspace_tool_runtime_orchestrator,
            "resolve_lane",
            return_value=SimpleNamespace(use_sandbox=True, mode="force", sandbox_enabled=True),
        ),
        patch.object(
            finance_chat.workspace_tool_runtime_orchestrator,
            "stream_chat_turn",
            side_effect=lambda **kwargs: _dummy_stream(**kwargs),
        ) as stream_turn_mock,
    ):
        response = client.post(
            "/api/v1/finance-chat/chat/stream",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": (
                            "Start fresh. Do not use Stripe, bank, or connected accounting data. "
                            "Build an editable Stimulir financial model workbook artifact for a 24-month projection in GBP. "
                            "M12 revenue target £31,000/month, M18 revenue target £47,000/month, "
                            "M24 revenue target £63,000/month. Recommended raise £3.5M. "
                            "Starting consulting revenue £14,400/month and SaaS revenue £0. Current cash £36,000. "
                            "Fundraise month 6. Gross margin 75%. Pre-raise OpEx £6,600/month "
                            "with founder 1 £3,000, founder 2 £0, Ghana FTE £1,600, and other OpEx £2,000. "
                            "Post-raise payroll: founder 1 £3,000, founder 2 £1,500, Ghana FTE £2,500, "
                            "additional hires M7-M12 £5,000, M13-M18 £8,000, M19-M24 £12,000. "
                            "Post-raise non-payroll OpEx: marketing £1,000, software £500, legal £500, office £500. "
                            "No CAPEX planned. Use bull 10% upside and bear 10% downside scenarios."
                        ),
                    }
                ],
                "mode": "chat",
                "context": {
                    "business_profile_id": str(business_profile_id),
                    "month_key": "2026-04",
                },
            },
        )

    assert response.status_code == 200
    stream_turn_mock.assert_called_once()
    system_prompt = stream_turn_mock.call_args.kwargs["system_prompt"]
    assert "run_choreo_financial_model_workbook" in system_prompt
    assert 'sourcePromptRef: "latest_user_message"' in system_prompt
    assert "<stream_delivery_contract>" not in system_prompt
    assert "emit a valid JSON tool_intents block" in system_prompt
    assert "<financial_modeling_strict_tool_contract>" not in system_prompt
    assert "Your entire assistant response for this turn MUST be exactly one fenced JSON block" not in system_prompt
    assert "baseline-only args are invalid" in system_prompt


def test_financial_model_baseline_choice_does_not_repeat_after_selection():
    assert finance_chat._should_offer_financial_model_baseline_choice(
        "Build a financial model for the next 12 months"
    )
    assert not finance_chat._artifact_required({}, "Build a financial model for the next 12 months")
    assert not finance_chat._should_offer_financial_model_baseline_choice(
        "Use existing baseline for the financial model with actual Stripe revenue and accounting transactions"
    )
    assert not finance_chat._should_offer_financial_model_baseline_choice(
        "Start fresh financial model from scratch"
    )
    assert not finance_chat._artifact_required(
        {},
        "Use existing baseline for the financial model. Retrieve available Stripe revenue first using tool_intents and ask me for missing assumptions before generating.",
    )
    assert not finance_chat._artifact_required(
        {},
        "Generate the financial model now using the existing baseline",
    )
    assert (
        finance_chat._preferred_artifact_type(
            {},
            "Generate the financial model now using the existing baseline",
        )
        == "text/markdown"
    )


def test_finance_chat_infers_typed_revenue_artifact_from_prompt(finance_action_client):
    client, _fake_db = finance_action_client
    business_profile_id = uuid4()
    fake_stripe = AsyncMock()
    fake_stripe.list_recent_charges = AsyncMock(
        return_value=[
            StripeChargeSummary(
                charge_id="ch_1",
                amount=4_800_00,
                amount_captured=4_800_00,
                currency="GBP",
                created_at=datetime(2026, 1, 18, 12, 0, 0),
                status="succeeded",
                paid=True,
                customer_name="Acme Europe",
                description="January collections",
            ),
            StripeChargeSummary(
                charge_id="ch_2",
                amount=5_100_00,
                amount_captured=5_100_00,
                currency="GBP",
                created_at=datetime(2026, 2, 18, 12, 0, 0),
                status="succeeded",
                paid=True,
                customer_name="Acme Europe",
                description="February collections",
            ),
            StripeChargeSummary(
                charge_id="ch_3",
                amount=5_450_00,
                amount_captured=5_450_00,
                currency="GBP",
                created_at=datetime(2026, 3, 18, 12, 0, 0),
                status="succeeded",
                paid=True,
                customer_name="Acme Europe",
                description="March collections",
            ),
        ]
    )
    fake_stripe.list_recent_invoices = AsyncMock(
        return_value=[
            StripeInvoiceSummary(
                invoice_id="in_1",
                total=5_000_00,
                amount_paid=5_000_00,
                amount_remaining=0,
                currency="GBP",
                status="paid",
                billing_reason="subscription_cycle",
                created_at=datetime(2026, 1, 15, 9, 0, 0),
                due_at=datetime(2026, 1, 31, 9, 0, 0),
                customer_name="Acme Europe",
                hosted_invoice_url="https://stripe.test/in_1",
            ),
            StripeInvoiceSummary(
                invoice_id="in_2",
                total=5_250_00,
                amount_paid=5_000_00,
                amount_remaining=250_00,
                currency="GBP",
                status="open",
                billing_reason="subscription_cycle",
                created_at=datetime(2026, 2, 15, 9, 0, 0),
                due_at=datetime(2026, 2, 28, 9, 0, 0),
                customer_name="Acme Europe",
                hosted_invoice_url="https://stripe.test/in_2",
            ),
            StripeInvoiceSummary(
                invoice_id="in_3",
                total=5_600_00,
                amount_paid=5_450_00,
                amount_remaining=150_00,
                currency="GBP",
                status="open",
                billing_reason="subscription_cycle",
                created_at=datetime(2026, 3, 15, 9, 0, 0),
                due_at=datetime(2026, 3, 31, 9, 0, 0),
                customer_name="Acme Europe",
                hosted_invoice_url="https://stripe.test/in_3",
            ),
        ]
    )
    fake_stripe.retrieve_balance = AsyncMock(
        return_value=StripeBalanceSnapshot(
            available={"GBP": 7_250_00},
            pending={"GBP": 1_100_00},
            livemode=False,
        )
    )

    with (
        patch.object(
            finance_chat,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(finance_chat, "prepare_cloud_query_charge", return_value={"business_profile_id": str(business_profile_id)}),
        patch.object(finance_chat, "guard_cloud_query_credits", new=AsyncMock(return_value=None)),
        patch.object(finance_chat, "track_cloud_query_credits", new=AsyncMock()),
        patch.object(
            finance_chat,
            "select_persona",
            return_value=PersonaSelection(
                mode="finance_operator",
                focus="cash and close discipline",
                goal="Summarize financial status with operator-level clarity",
                selection_reason="prompt inference regression test",
            ),
        ),
        patch.object(finance_chat, "ChatTraceLogger", return_value=_FakeTrace()),
        patch.object(finance_chat, "get_business_stripe_client", new=AsyncMock(return_value=fake_stripe)),
    ):
        response = client.post(
            "/api/v1/finance-chat/chat",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": "Show me a revenue trend chart and dashboard",
                    }
                ],
                "mode": "chat",
                "context": {
                    "business_profile_id": str(business_profile_id),
                    "month_key": "2026-03",
                },
            },
        )

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["model"] == "live-finance-snapshot"
    assert "application/vnd.stimulir.finance+json" in data["content"]
    assert '"kind": "chart"' in data["content"]


def test_finance_chat_falls_back_to_fixture_when_live_stripe_unavailable(finance_action_client):
    client, _fake_db = finance_action_client
    business_profile_id = uuid4()

    with (
        patch.object(
            finance_chat,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(finance_chat, "prepare_cloud_query_charge", return_value={"business_profile_id": str(business_profile_id)}),
        patch.object(finance_chat, "guard_cloud_query_credits", new=AsyncMock(return_value=None)),
        patch.object(finance_chat, "track_cloud_query_credits", new=AsyncMock()),
        patch.object(
            finance_chat,
            "select_persona",
            return_value=PersonaSelection(
                mode="finance_operator",
                focus="cash and close discipline",
                goal="Summarize financial status with operator-level clarity",
                selection_reason="fixture fallback test",
            ),
        ),
        patch.object(finance_chat, "ChatTraceLogger", return_value=_FakeTrace()),
        patch.object(
            finance_chat,
            "get_business_stripe_client",
            new=AsyncMock(side_effect=StripeDataClientError("Stripe is not connected for this business")),
        ),
    ):
        response = client.post(
            "/api/v1/finance-chat/chat",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": "Show me a revenue trend chart and dashboard",
                    }
                ],
                "mode": "chat",
                "context": {
                    "business_profile_id": str(business_profile_id),
                    "artifact_type": "application/vnd.stimulir.finance+json",
                    "visualization_required": True,
                    "output_style": "dashboard",
                },
            },
        )

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["model"] == "deterministic-finance-fixture"
    assert "Revenue trend" in data["content"]


def test_build_live_approval_state_turn_uses_task_data():
    pending_task = finance_chat.Task(
        id=uuid4(),
        business_profile_id=uuid4(),
        task_type="reconciliation",
        summary="Review Supabase invoice drift",
        status="pending",
        created_at=datetime(2026, 3, 12, 9, 0, 0),
        extracted_data={"vendor": "Supabase", "amount": "18.56", "currency": "GBP"},
        confidence_score=0.73,
    )
    pending_task_two = finance_chat.Task(
        id=uuid4(),
        business_profile_id=uuid4(),
        task_type="reconciliation",
        summary="Check Stripe payout variance",
        status="pending",
        created_at=datetime(2026, 3, 11, 9, 0, 0),
        extracted_data={"vendor": "Stripe", "amount": "42.00", "currency": "GBP"},
        confidence_score=0.81,
    )
    completed_task = finance_chat.Task(
        id=uuid4(),
        business_profile_id=uuid4(),
        task_type="reconciliation",
        summary="Approved fee adjustment",
        status="completed",
        created_at=datetime(2026, 3, 10, 9, 0, 0),
        extracted_data={"vendor": "Xero", "amount": "12.50", "currency": "GBP"},
        confidence_score=0.92,
    )

    chat, artifacts = finance_chat._build_live_approval_state_turn(
        tasks=[pending_task, pending_task_two, completed_task],
        month_key="2026-03",
    )

    assert "2 finance actions still waiting for sign-off" in chat
    chart_artifact = next(item for item in artifacts if item["payload"]["kind"] == "chart")
    assert chart_artifact["payload"]["title"] == "Approval queue status"
    pending_artifact = next(item for item in artifacts if item["payload"]["kind"] == "pending_confirmation")
    assert pending_artifact["payload"]["actionLabel"] == "2 finance actions awaiting approval"
