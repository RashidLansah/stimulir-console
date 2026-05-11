from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4
import importlib
import sys
import types

import pytest

from app.models.engineering_ops import LinearIssue
from app.models.growth import DemandSignal, GrowthLead
from app.models.task import Task, TaskStatus


class _FakePosthogClient:
    def __init__(self, *args, **kwargs):
        pass

    def shutdown(self):
        return None


class _FakePosthogContext:
    def __enter__(self):
        return None

    def __exit__(self, exc_type, exc, tb):
        return False


sys.modules.setdefault(
    "posthog",
    types.SimpleNamespace(
        Posthog=_FakePosthogClient,
        new_context=lambda: _FakePosthogContext(),
        identify_context=lambda *args, **kwargs: None,
    ),
)
sys.modules.setdefault(
    "supabase",
    types.SimpleNamespace(
        create_client=lambda *args, **kwargs: None,
        Client=object,
    ),
)
sys.modules.setdefault(
    "openpyxl",
    types.SimpleNamespace(
        Workbook=object,
        styles=types.SimpleNamespace(Alignment=object, Font=object),
    ),
)
sys.modules.setdefault(
    "openpyxl.styles",
    types.SimpleNamespace(Alignment=object, Font=object),
)
cg = importlib.import_module("app.services.capabilities_gateway")


def test_capability_scope_mirrors_legacy_ops_domain_into_ops_workspace():
    from app.api.v1.capabilities import CapabilityScope

    scope = CapabilityScope(opsDomain="growth_ops", mode="chat")

    assert scope.opsWorkspace == "growth_ops"
    assert scope.opsDomain == "growth_ops"


class _ModelDumpResponse:
    def __init__(self, payload):
        self._payload = payload

    def model_dump(self):
        return self._payload


class _ScalarOneResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _ScalarsResult:
    def __init__(self, values):
        self._values = values

    def scalars(self):
        return self

    def all(self):
        return list(self._values)


def _make_task() -> Task:
    task = Task(
        id=uuid4(),
        task_type="reconciliation",
        summary="Review: Anthropic, PBC - GBP 90.0",
        status=TaskStatus.PENDING.value,
        confidence_score=75.0,
        extracted_data={},
        business_profile_id=uuid4(),
    )
    task.created_at = datetime.utcnow()
    return task


def _make_growth_lead() -> GrowthLead:
    lead = GrowthLead(
        id=uuid4(),
        business_profile_id=uuid4(),
        name="Taylor CFO",
        company_name="Acme Corp",
        job_title="CFO",
        email="taylor@acme.test",
        stage="qualified",
        enrichment_status="pending",
        next_action="Send intro",
    )
    lead.created_at = datetime.utcnow()
    lead.updated_at = datetime.utcnow()
    return lead


def _make_growth_signal() -> DemandSignal:
    signal = DemandSignal(
        id=uuid4(),
        business_profile_id=uuid4(),
        title="Fintech CFOs complain about broken close tooling",
        content="Multiple operators are asking for better month-end close workflows.",
        source="reddit",
        author="Taylor",
        author_company="Acme Corp",
        author_title="Finance Lead",
        pain_points=["manual close", "reporting lag"],
        sentiment="negative",
        urgency_score=0.81,
        posted_ago="2d ago",
        stage="new",
        dismissed=False,
    )
    signal.created_at = datetime.utcnow()
    signal.updated_at = datetime.utcnow()
    return signal


@pytest.mark.asyncio
async def test_get_engineering_integration_config_falls_back_to_repo_mapped_tenant_github_row():
    business_profile_id = uuid4()
    acting_user_id = uuid4()
    target_row = SimpleNamespace(
        owner_user_id=uuid4(),
        config={"repos": [{"owner": "tosi-n", "name": "smart-form"}]},
    )
    unrelated_row = SimpleNamespace(
        owner_user_id=uuid4(),
        config={"repos": [{"owner": "other", "name": "repo"}]},
    )
    db = AsyncMock()
    db.execute.side_effect = [
        _ScalarOneResult(None),
        _ScalarsResult([unrelated_row, target_row]),
    ]

    row = await cg._get_engineering_integration_config(
        db=db,
        business_profile_id=business_profile_id,
        provider="github_mcp",
        current_user={"id": str(acting_user_id)},
        repo_full_name="tosi-n/smart-form",
    )

    assert row is target_row


@pytest.mark.asyncio
async def test_get_engineering_integration_config_prefers_current_user_repo_capable_github_row():
    business_profile_id = uuid4()
    acting_user_id = uuid4()
    owner_row = SimpleNamespace(
        owner_user_id=acting_user_id,
        config={"repos": [{"owner": "tosi-n", "name": "smart-form"}]},
    )
    db = AsyncMock()
    db.execute.side_effect = [
        _ScalarOneResult(owner_row),
    ]

    row = await cg._get_engineering_integration_config(
        db=db,
        business_profile_id=business_profile_id,
        provider="github_mcp",
        current_user={"id": str(acting_user_id)},
        repo_full_name="tosi-n/smart-form",
    )

    assert row is owner_row


@pytest.mark.asyncio
async def test_get_engineering_integration_config_skips_current_user_github_row_when_repo_mapping_differs():
    business_profile_id = uuid4()
    acting_user_id = uuid4()
    owner_row = SimpleNamespace(
        owner_user_id=acting_user_id,
        config={"repos": [{"owner": "other", "name": "repo"}]},
    )
    target_row = SimpleNamespace(
        owner_user_id=uuid4(),
        config={"repos": [{"owner": "tosi-n", "name": "smart-form"}]},
    )
    db = AsyncMock()
    db.execute.side_effect = [
        _ScalarOneResult(owner_row),
        _ScalarsResult([target_row, owner_row]),
    ]

    row = await cg._get_engineering_integration_config(
        db=db,
        business_profile_id=business_profile_id,
        provider="github_mcp",
        current_user={"id": str(acting_user_id)},
        repo_full_name="tosi-n/smart-form",
    )

    assert row is target_row


@pytest.mark.asyncio
async def test_github_api_request_enables_follow_redirects(monkeypatch):
    captured: dict[str, object] = {}

    class _FakeResponse:
        status_code = 200

        def json(self):
            return {"number": 42, "html_url": "https://github.com/acme/backend/pull/42"}

    class _FakeAsyncClient:
        def __init__(self, *, timeout, follow_redirects):
            captured["timeout"] = timeout
            captured["follow_redirects"] = follow_redirects

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def request(self, *, method, url, headers, params=None, json=None):
            captured["method"] = method
            captured["url"] = url
            captured["headers"] = headers
            captured["params"] = params
            captured["json"] = json
            return _FakeResponse()

    monkeypatch.setattr(cg.httpx, "AsyncClient", _FakeAsyncClient)

    payload = await cg._github_api_request(
        token="gh-token",
        method="POST",
        path="/repos/acme/backend/pulls",
        json_body={"title": "Test PR"},
    )

    assert captured["follow_redirects"] is True
    assert captured["method"] == "POST"
    assert captured["url"] == "https://api.github.com/repos/acme/backend/pulls"
    assert payload["number"] == 42


@pytest.mark.asyncio
async def test_handle_approve_task_delegates_to_tasks_api(monkeypatch):
    task = _make_task()
    db = AsyncMock()
    current_user = {"id": str(uuid4()), "email": "user@example.com"}

    monkeypatch.setattr(cg, "_get_task_in_scope", AsyncMock(return_value=task))

    updated_task = _make_task()
    updated_task.id = task.id
    updated_task.summary = task.summary
    updated_task.business_profile_id = task.business_profile_id
    updated_task.status = TaskStatus.BOOKKEEPING.value
    update_mock = AsyncMock(return_value=updated_task)
    monkeypatch.setattr(cg.tasks_api, "update_task", update_mock)

    result = await cg._handle_approve_task(
        db=db,
        args={"taskId": str(task.id)},
        current_user=current_user,
        authorized_scope=SimpleNamespace(business_profile_id=task.business_profile_id),
    )

    assert result["success"] is True
    assert result["data"]["task"]["status"] == TaskStatus.BOOKKEEPING.value
    update_mock.assert_awaited_once()
    kwargs = update_mock.await_args.kwargs
    assert kwargs["task_id"] == task.id
    assert kwargs["db"] is db
    assert kwargs["current_user"] == current_user
    assert kwargs["task_update"].status == TaskStatus.APPROVED.value
    assert kwargs["task_update"].verified_at is not None


@pytest.mark.asyncio
async def test_handle_reject_task_delegates_to_tasks_api(monkeypatch):
    task = _make_task()
    db = AsyncMock()
    current_user = {"id": str(uuid4()), "email": "user@example.com"}

    monkeypatch.setattr(cg, "_get_task_in_scope", AsyncMock(return_value=task))

    updated_task = _make_task()
    updated_task.id = task.id
    updated_task.summary = task.summary
    updated_task.business_profile_id = task.business_profile_id
    updated_task.status = TaskStatus.REJECTED.value
    update_mock = AsyncMock(return_value=updated_task)
    monkeypatch.setattr(cg.tasks_api, "update_task", update_mock)

    result = await cg._handle_reject_task(
        db=db,
        args={"taskId": str(task.id)},
        current_user=current_user,
        authorized_scope=SimpleNamespace(business_profile_id=task.business_profile_id),
    )

    assert result["success"] is True
    assert result["data"]["task"]["status"] == TaskStatus.REJECTED.value
    update_mock.assert_awaited_once()
    kwargs = update_mock.await_args.kwargs
    assert kwargs["task_id"] == task.id
    assert kwargs["db"] is db
    assert kwargs["current_user"] == current_user
    assert kwargs["task_update"].status == TaskStatus.REJECTED.value
    assert kwargs["task_update"].verified_at is not None


@pytest.mark.asyncio
async def test_get_task_in_scope_accepts_short_id_prefix():
    task = _make_task()

    class _Result:
        def scalars(self):
            return self

        def all(self):
            return [task]

    db = AsyncMock()
    db.execute.return_value = _Result()

    resolved = await cg._get_task_in_scope(
        db=db,
        task_id=str(task.id)[:8],
        authorized_scope=SimpleNamespace(business_profile_id=task.business_profile_id),
    )

    assert resolved.id == task.id


@pytest.mark.asyncio
async def test_handle_get_task_returns_detail_card(monkeypatch):
    task = _make_task()
    task.extracted_data = {
        "vendor_name": "Anthropic, PBC",
        "amount": "90.00",
        "currency": "GBP",
    }
    monkeypatch.setattr(cg, "_get_task_in_scope", AsyncMock(return_value=task))

    result = await cg._handle_get_task(
        db=AsyncMock(),
        args={"taskId": str(task.id)},
        authorized_scope=SimpleNamespace(business_profile_id=task.business_profile_id),
    )

    assert result["success"] is True
    assert result["cards"][0]["type"] == "task_detail_edit"
    assert result["cards"][0]["payload"]["taskId"] == str(task.id)
    assert any(field["label"] == "Vendor" for field in result["cards"][0]["payload"]["fields"])


@pytest.mark.asyncio
async def test_handle_sync_linear_issues_returns_sync_card(monkeypatch):
    business_profile_id = uuid4()
    current_user = {"id": str(uuid4()), "email": "eng@example.com"}
    config_row = SimpleNamespace(provider="linear_mcp")

    monkeypatch.setattr(cg, "_get_engineering_integration_config", AsyncMock(return_value=config_row))
    sync_mock = AsyncMock(return_value=SimpleNamespace(synced=7, business_profile_id=str(business_profile_id)))
    monkeypatch.setattr(cg.engineering_integrations_api, "sync_linear_issues", sync_mock)

    result = await cg._handle_sync_linear_issues(
        db=AsyncMock(),
        current_user=current_user,
        request=SimpleNamespace(),
        authorized_scope=SimpleNamespace(business_profile_id=business_profile_id),
        invocation=SimpleNamespace(id=uuid4()),
    )

    assert result["success"] is True
    assert result["data"]["synced"] == 7
    assert result["cards"][0]["type"] == "sync_status"
    assert result["cards"][0]["payload"]["provider"] == "linear_mcp"
    assert result["cards"][0]["payload"]["progress"] == 100
    sync_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_handle_generate_financial_model_workbook_sets_complete_worker_progress(monkeypatch):
    business_profile_id = uuid4()
    invocation = SimpleNamespace(id=uuid4())
    artifact = {
        "identifier": "finance-model-1",
        "title": "Stimulir Financial Model - 24-Month Projection (GBP)",
        "type": "application/vnd.stimulir.workbook+json",
        "content": '{"title":"Financial Model"}',
    }

    workbook_module = importlib.import_module("app.services.financial_model_workbook")
    monkeypatch.setattr(
        workbook_module,
        "build_financial_model_workbook_artifact",
        lambda args, business_name, month_key: artifact,
    )

    result = await cg._handle_generate_financial_model_workbook(
        scope={"monthKey": "2026-04"},
        args={
            "title": artifact["title"],
            "currency": "GBP",
            "sourcePrompt": "User supplied complete financial model assumptions.",
            "assumptions": {
                "baseline": "start_fresh",
                "revenueTargets": {"m12": 1, "m18": 1},
                "startingCash": 1,
                "grossMargin": 1,
            },
        },
        authorized_scope=SimpleNamespace(
            business_profile_id=business_profile_id,
            profile=SimpleNamespace(business_name="Acme Corporation"),
        ),
        invocation=invocation,
    )

    assert result["success"] is True
    assert result["cards"][0]["type"] == "worker_dispatch_progress"
    assert result["cards"][0]["status"] == "complete"
    assert result["cards"][0]["payload"]["progress"] == 100
    assert result["cards"][0]["payload"]["statusText"] == "Complete"
    assert result["cards"][0]["payload"]["workerType"] == "Financial Model Workbook"


@pytest.mark.asyncio
async def test_handle_generate_financial_model_workbook_queues_real_invocation(monkeypatch):
    business_profile_id = uuid4()
    invocation = cg.CapabilityInvocation(
        id=uuid4(),
        capability_key="generate_financial_model_workbook",
        scope={},
        args={},
        status="running",
        result={},
        ui_state={},
    )
    scheduled: dict[str, object] = {}

    def fake_schedule(**kwargs):
        scheduled.update(kwargs)
        return True

    monkeypatch.setattr(cg, "_schedule_financial_model_workbook_generation", fake_schedule)

    result = await cg._handle_generate_financial_model_workbook(
        scope={"monthKey": "2026-04", "latestUserMessage": "User supplied complete financial model assumptions."},
        args={
            "title": "Queued model",
            "currency": "GBP",
            "sourcePromptRef": "latest_user_message",
            "assumptions": {"baseline": "start_fresh", "revenueTargets": {"m12": 1}, "startingCash": 1, "grossMargin": 1},
        },
        authorized_scope=SimpleNamespace(
            business_profile_id=business_profile_id,
            profile=SimpleNamespace(business_name="Acme Corporation"),
        ),
        invocation=invocation,
    )

    assert scheduled["invocation"] is invocation
    assert scheduled["resolved_args"]["sourcePrompt"] == "User supplied complete financial model assumptions."
    assert result["success"] is True
    assert result["cards"][0]["type"] == "worker_dispatch_progress"
    assert result["cards"][0]["status"] == "in_progress"
    assert result["cards"][0]["payload"]["phase"] == "queued"
    assert result["cards"][0]["payload"]["taskId"] == str(invocation.id)


def test_enrich_result_cards_adds_embedded_runtime_metadata():
    invocation_id = uuid4()
    invocation = SimpleNamespace(id=invocation_id, ui_state={})

    result = cg._enrich_result_cards(
        {
            "success": True,
            "cards": [
                {
                    "cardId": f"integration:xero:{invocation_id}",
                    "type": "integration_connect",
                    "status": "in_progress",
                    "title": "Connect Xero",
                    "payload": {
                        "provider": "xero",
                        "authUrl": "https://example.test/oauth",
                        "businessProfileId": "bp-123",
                    },
                }
            ],
        },
        invocation=invocation,
        ui_state={},
    )

    card = result["cards"][0]
    assert card["version"] == 2
    assert card["status"] == "awaiting_external"
    assert card["instanceId"] == f"{invocation_id}:{card['cardId']}"
    assert card["actions"][0]["eventType"] == "resume"
    assert any(section["id"] == "connection-form" for section in card["sections"])


def test_result_has_pending_cards_treats_awaiting_external_as_pending():
    assert cg._result_has_pending_cards(
        {
            "cards": [
                {
                    "cardId": "integration:1",
                    "type": "integration_connect",
                    "status": "awaiting_external",
                    "title": "Connect",
                    "payload": {},
                }
            ]
        }
    ) is True


def test_normalize_capability_key_handles_growth_aliases():
    assert cg.normalize_capability_key("list signals") == "list_growth_signals"
    assert cg.normalize_capability_key("search-signals") == "search_growth_signals"
    assert cg.normalize_capability_key("create lead") == "create_growth_lead"
    assert cg.normalize_capability_key("qualify_signal") == "qualify_growth_signal"
    assert cg.normalize_capability_key("dispatch growth radar") == "run_choreo_growth_radar"
    assert cg.normalize_capability_key("search growth radar") == "run_choreo_growth_radar_search"


def test_normalize_capability_key_routes_financial_model_aliases_to_choreo():
    assert (
        cg.normalize_capability_key("build_financial_model")
        == "run_choreo_financial_model_workbook"
    )
    assert (
        cg.normalize_capability_key("financial model workbook")
        == "run_choreo_financial_model_workbook"
    )
    assert (
        cg.normalize_capability_key("generate_financial_model_workbook")
        == "generate_financial_model_workbook"
    )


@pytest.mark.asyncio
async def test_handle_list_growth_signals_returns_cards():
    signal = _make_growth_signal()

    class _Result:
        def scalars(self):
            return self

        def all(self):
            return [signal]

    db = AsyncMock()
    db.execute.return_value = _Result()

    result = await cg._handle_list_growth_signals(
        db=db,
        scope={"businessProfileId": str(signal.business_profile_id)},
        args={"query": "fintech CFO", "limit": 5},
        authorized_scope=SimpleNamespace(business_profile_id=signal.business_profile_id),
        invocation=SimpleNamespace(id=uuid4()),
    )

    assert result["success"] is True
    assert result["data"]["count"] == 1
    assert result["cards"][0]["type"] == "growth_signal_result"
    assert result["cards"][0]["payload"]["signalId"] == str(signal.id)
    assert result["cards"][0]["actions"][0]["payload"]["capabilityKey"] == "qualify_growth_signal"
    assert result["cards"][0]["actions"][1]["payload"]["capabilityKey"] == "dismiss_growth_signal"
    assert result["cards"][-1]["type"] == "growth_signal_grid"
    assert result["cards"][-1]["payload"]["gridArtifact"]["type"] == "application/vnd.stimulir.grid+json"
    assert "Fintech CFOs complain" in result["cards"][-1]["payload"]["gridArtifact"]["content"]


@pytest.mark.asyncio
async def test_handle_search_growth_signals_empty_search_returns_capability_backed_actions():
    class _Result:
        def scalars(self):
            return self

        def all(self):
            return []

    business_profile_id = uuid4()
    db = AsyncMock()
    db.execute.return_value = _Result()

    result = await cg._handle_search_growth_signals(
        db=db,
        scope={"businessProfileId": str(business_profile_id)},
        args={"query": "R-Consulting", "limit": 5},
        authorized_scope=SimpleNamespace(business_profile_id=business_profile_id),
        invocation=SimpleNamespace(id=uuid4()),
    )

    assert result["success"] is True
    assert result["data"]["count"] == 0
    assert result["cards"][0]["type"] == "growth_empty_search"
    assert result["cards"][0]["actions"][0]["payload"]["capabilityKey"] == "run_choreo_growth_radar_search"
    assert result["cards"][0]["actions"][0]["payload"]["keywords"] == ["R-Consulting"]
    assert result["cards"][0]["actions"][1]["payload"]["capabilityKey"] == "search_growth_signals"
    assert result["cards"][0]["actions"][1]["payload"]["query"] == "R Consulting"


@pytest.mark.asyncio
async def test_handle_list_growth_leads_returns_cards():
    lead = _make_growth_lead()

    class _Result:
        def scalars(self):
            return self

        def all(self):
            return [lead]

    db = AsyncMock()
    db.execute.return_value = _Result()

    result = await cg._handle_list_growth_leads(
        db=db,
        scope={"businessProfileId": str(lead.business_profile_id)},
        args={"search": "Taylor", "limit": 5},
        authorized_scope=SimpleNamespace(business_profile_id=lead.business_profile_id),
        invocation=SimpleNamespace(id=uuid4()),
    )

    assert result["success"] is True
    assert result["data"]["count"] == 1
    assert result["cards"][0]["type"] == "growth_lead_summary"
    assert result["cards"][0]["payload"]["leadId"] == str(lead.id)


@pytest.mark.asyncio
async def test_handle_update_growth_lead_scopes_current_user(monkeypatch):
    lead = _make_growth_lead()
    db = AsyncMock()
    current_user = {"id": str(uuid4()), "email": "ops@example.com"}
    authorized_scope = SimpleNamespace(business_profile_id=lead.business_profile_id)

    monkeypatch.setattr(cg, "_get_growth_lead_in_scope", AsyncMock(side_effect=[lead, lead]))
    update_mock = AsyncMock(
        return_value=_ModelDumpResponse(
            {
                "id": str(lead.id),
                "name": lead.name,
                "company_name": lead.company_name,
                "stage": lead.stage,
            }
        )
    )
    monkeypatch.setattr(cg.growth_api, "update_lead", update_mock)

    result = await cg._handle_update_growth_lead(
        db=db,
        args={"leadId": str(lead.id), "lead": {"notes": "Call scheduled"}},
        current_user=current_user,
        authorized_scope=authorized_scope,
    )

    assert result["success"] is True
    update_mock.assert_awaited_once()
    kwargs = update_mock.await_args.kwargs
    assert kwargs["lead_id"] == lead.id
    assert kwargs["db"] is db
    assert kwargs["current_user"]["business_profile_id"] == str(lead.business_profile_id)
    assert kwargs["current_user"]["email"] == current_user["email"]


@pytest.mark.asyncio
async def test_handle_create_growth_lead_scopes_current_user(monkeypatch):
    lead = _make_growth_lead()
    db = AsyncMock()
    current_user = {"id": str(uuid4()), "email": "ops@example.com"}
    authorized_scope = SimpleNamespace(business_profile_id=lead.business_profile_id)

    create_mock = AsyncMock(
        return_value=_ModelDumpResponse(
            {
                "id": str(lead.id),
                "name": lead.name,
                "company_name": lead.company_name,
                "stage": lead.stage,
            }
        )
    )
    monkeypatch.setattr(cg.growth_api, "create_lead", create_mock)
    monkeypatch.setattr(cg, "_get_growth_lead_in_scope", AsyncMock(return_value=lead))

    result = await cg._handle_create_growth_lead(
        db=db,
        args={
            "lead": {
                "name": lead.name,
                "company_name": lead.company_name,
                "title": lead.job_title,
            }
        },
        current_user=current_user,
        authorized_scope=authorized_scope,
    )

    assert result["success"] is True
    assert result["cards"][0]["type"] == "growth_lead_summary"
    create_mock.assert_awaited_once()
    kwargs = create_mock.await_args.kwargs
    assert kwargs["db"] is db
    assert kwargs["current_user"]["business_profile_id"] == str(lead.business_profile_id)
    assert kwargs["current_user"]["email"] == current_user["email"]


@pytest.mark.asyncio
async def test_handle_create_growth_lead_accepts_flat_args(monkeypatch):
    lead = _make_growth_lead()
    db = AsyncMock()
    current_user = {"id": str(uuid4()), "email": "ops@example.com"}
    authorized_scope = SimpleNamespace(business_profile_id=lead.business_profile_id)

    create_mock = AsyncMock(
        return_value=_ModelDumpResponse(
            {
                "id": str(lead.id),
                "name": lead.name,
                "company_name": lead.company_name,
                "stage": lead.stage,
            }
        )
    )
    monkeypatch.setattr(cg.growth_api, "create_lead", create_mock)
    monkeypatch.setattr(cg, "_get_growth_lead_in_scope", AsyncMock(return_value=lead))

    result = await cg._handle_create_growth_lead(
        db=db,
        args={
            "name": lead.name,
            "company_name": lead.company_name,
            "title": lead.job_title,
        },
        current_user=current_user,
        authorized_scope=authorized_scope,
    )

    assert result["success"] is True
    create_mock.assert_awaited_once()
    kwargs = create_mock.await_args.kwargs
    assert kwargs["lead"].name == lead.name
    assert kwargs["lead"].company_name == lead.company_name
    assert kwargs["lead"].title == lead.job_title
    assert kwargs["current_user"]["business_profile_id"] == str(lead.business_profile_id)


@pytest.mark.asyncio
async def test_handle_unqualify_growth_lead_scopes_current_user(monkeypatch):
    lead = _make_growth_lead()
    db = AsyncMock()
    current_user = {"id": str(uuid4()), "email": "ops@example.com"}
    authorized_scope = SimpleNamespace(business_profile_id=lead.business_profile_id)

    monkeypatch.setattr(cg, "_get_growth_lead_in_scope", AsyncMock(return_value=lead))
    unqualify_mock = AsyncMock(return_value={"success": True})
    monkeypatch.setattr(cg.growth_api, "unqualify_lead", unqualify_mock)

    result = await cg._handle_unqualify_growth_lead(
        db=db,
        args={"leadId": str(lead.id)},
        current_user=current_user,
        authorized_scope=authorized_scope,
    )

    assert result["success"] is True
    unqualify_mock.assert_awaited_once()
    kwargs = unqualify_mock.await_args.kwargs
    assert kwargs["lead_id"] == lead.id
    assert kwargs["db"] is db
    assert kwargs["current_user"]["business_profile_id"] == str(lead.business_profile_id)
    assert kwargs["current_user"]["email"] == current_user["email"]


@pytest.mark.asyncio
async def test_handle_update_growth_lead_stage_scopes_current_user(monkeypatch):
    lead = _make_growth_lead()
    db = AsyncMock()
    current_user = {"id": str(uuid4()), "email": "ops@example.com"}
    authorized_scope = SimpleNamespace(business_profile_id=lead.business_profile_id)

    monkeypatch.setattr(cg, "_get_growth_lead_in_scope", AsyncMock(side_effect=[lead, lead]))
    stage_mock = AsyncMock(
        return_value=_ModelDumpResponse(
            {
                "id": str(lead.id),
                "stage": "contacted",
                "name": lead.name,
            }
        )
    )
    monkeypatch.setattr(cg.growth_api, "update_lead_stage", stage_mock)

    result = await cg._handle_update_growth_lead_stage(
        db=db,
        args={"leadId": str(lead.id), "stage": "contacted", "notes": "Intro sent"},
        current_user=current_user,
        authorized_scope=authorized_scope,
    )

    assert result["success"] is True
    stage_mock.assert_awaited_once()
    kwargs = stage_mock.await_args.kwargs
    assert kwargs["lead_id"] == lead.id
    assert kwargs["db"] is db
    assert kwargs["current_user"]["business_profile_id"] == str(lead.business_profile_id)
    assert kwargs["current_user"]["email"] == current_user["email"]


@pytest.mark.asyncio
async def test_handle_update_growth_signal_scopes_current_user(monkeypatch):
    signal = _make_growth_signal()
    db = AsyncMock()
    current_user = {"id": str(uuid4()), "email": "ops@example.com"}
    authorized_scope = SimpleNamespace(business_profile_id=signal.business_profile_id)

    monkeypatch.setattr(cg, "_get_growth_signal_in_scope", AsyncMock(return_value=signal))
    update_mock = AsyncMock(
        return_value=_ModelDumpResponse(
            {
                "id": str(signal.id),
                "title": signal.title,
                "stage": signal.stage,
            }
        )
    )
    monkeypatch.setattr(cg.growth_api, "update_signal", update_mock)

    result = await cg._handle_update_growth_signal(
        db=db,
        args={"signalId": str(signal.id), "signal": {"notes": "Strong ICP fit"}},
        current_user=current_user,
        authorized_scope=authorized_scope,
    )

    assert result["success"] is True
    update_mock.assert_awaited_once()
    kwargs = update_mock.await_args.kwargs
    assert kwargs["signal_id"] == signal.id
    assert kwargs["db"] is db
    assert kwargs["current_user"]["business_profile_id"] == str(signal.business_profile_id)
    assert kwargs["current_user"]["email"] == current_user["email"]


@pytest.mark.asyncio
async def test_handle_run_growth_radar_returns_worker_dispatch_card(monkeypatch):
    business_profile_id = uuid4()
    run_mock = AsyncMock(
        return_value={
            "success": True,
            "message": "Created 2 radar scan tasks",
            "task_count": 2,
            "task_ids": [str(uuid4()), str(uuid4())],
            "worker_started": True,
        }
    )
    monkeypatch.setattr(cg.growth_api, "run_demand_radar", run_mock)

    result = await cg._handle_run_growth_radar(
        db=AsyncMock(),
        args={"platforms": ["reddit"]},
        current_user={"id": str(uuid4()), "is_superadmin": True},
        scope={"businessProfileId": str(business_profile_id)},
        invocation=SimpleNamespace(id=uuid4()),
    )

    assert result["success"] is True
    assert result["cards"][0]["type"] == "worker_dispatch_progress"
    assert result["cards"][0]["payload"]["workerType"] == "Demand Radar"
    run_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_handle_run_growth_radar_search_returns_worker_dispatch_card(monkeypatch):
    business_profile_id = uuid4()
    run_mock = AsyncMock(
        return_value={
            "success": True,
            "platform": "reddit",
            "keywords": ["close process"],
            "task_count": 1,
            "task_ids": [str(uuid4())],
            "worker_started": True,
            "message": "Queued ad hoc reddit radar search for close process.",
        }
    )
    monkeypatch.setattr(cg.growth_api, "queue_platform_search_request", run_mock)

    result = await cg._handle_run_growth_radar_search(
        db=AsyncMock(),
        args={"platform": "reddit", "keywords": ["close process"], "subreddits": ["accounting"]},
        current_user={"id": str(uuid4()), "is_superadmin": True},
        scope={"businessProfileId": str(business_profile_id)},
        authorized_scope=SimpleNamespace(business_profile_id=business_profile_id),
        invocation=SimpleNamespace(id=uuid4()),
    )

    assert result["success"] is True
    assert result["data"]["result"]["task_count"] == 1
    assert result["cards"][0]["type"] == "worker_dispatch_progress"
    assert result["cards"][0]["payload"]["workerType"] == "Demand Radar"
    run_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_handle_run_growth_research_returns_worker_dispatch_card(monkeypatch):
    business_profile_id = uuid4()
    task_id = uuid4()
    run_mock = AsyncMock(
        return_value={
            "success": True,
            "message": "Queued Research for up to 10 companie(s)",
            "task_id": str(task_id),
            "task_ids": [str(task_id)],
            "query": "AI finance operations companies",
            "max_results": 10,
            "skill_id": "research_company",
        }
    )
    monkeypatch.setattr(cg.growth_api, "queue_company_research_request", run_mock)

    result = await cg._handle_run_growth_research(
        db=AsyncMock(),
        args={"query": "AI finance operations companies", "icpContext": "Finance ops", "maxResults": 10},
        current_user={"id": str(uuid4()), "is_superadmin": True},
        scope={"businessProfileId": str(business_profile_id)},
        authorized_scope=SimpleNamespace(business_profile_id=business_profile_id),
        invocation=SimpleNamespace(id=uuid4()),
    )

    assert result["success"] is True
    assert result["data"]["result"]["task_id"] == str(task_id)
    assert result["cards"][0]["type"] == "worker_dispatch_progress"
    assert result["cards"][0]["payload"]["workerType"] == "Research"
    run_mock.assert_awaited_once()


def test_get_capability_definition_normalizes_common_engineering_integration_typo():
    definition = cg.get_capability_definition("list_enginering_integrations")

    assert definition.key == "list_engineering_integrations"


def test_get_capability_definition_normalizes_capability_separators():
    definition = cg.get_capability_definition(" list-engineering-integrations ")

    assert definition.key == "list_engineering_integrations"


@pytest.mark.asyncio
async def test_handle_set_onboarding_goal_returns_ext_app_card(monkeypatch):
    invocation_id = uuid4()

    update_mock = AsyncMock(return_value=None)
    monkeypatch.setattr(cg, "_persist_user_metadata", update_mock)

    result = await cg._handle_set_onboarding_goal(
        args={"goal": "chase_invoices"},
        current_user={"id": str(uuid4())},
        invocation=SimpleNamespace(id=invocation_id),
    )

    assert result["success"] is True
    assert result["data"]["goal"] == "chase_invoices"
    assert result["cards"][0]["type"] == "onboarding_goal_select"
    update_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_handle_get_business_profile_confirmation_card_returns_editable_card(monkeypatch):
    invocation_id = uuid4()
    profile_id = str(uuid4())
    get_profile_mock = AsyncMock(
        return_value=_ModelDumpResponse(
            {
                "id": profile_id,
                "name": "Pribodunke Hair",
                "industry": None,
                "metadata": {"setup_draft": True, "onboarding_status": "draft"},
            }
        )
    )
    monkeypatch.setattr(cg.business_profiles_api, "get_business_profile", get_profile_mock)

    result = await cg._handle_get_business_profile_confirmation_card(
        db=AsyncMock(),
        args={"profileId": profile_id},
        current_user={"id": str(uuid4())},
        scope={"businessProfileId": profile_id},
        invocation=SimpleNamespace(id=invocation_id),
    )

    assert result["success"] is True
    assert result["cards"][0]["type"] == "business_profile_confirm"
    assert result["cards"][0]["status"] == "active"
    assert result["cards"][0]["actions"][0]["id"] == "save_profile"
    assert result["cards"][0]["sections"][0]["kind"] == "form"
    assert result["cards"][0]["sections"][0]["fields"][0]["value"] == "Pribodunke Hair"
    assert result["cards"][0]["sections"][0]["fields"][1]["type"] == "select"
    assert any(
        option["value"] == "Technology"
        for option in result["cards"][0]["sections"][0]["fields"][1]["options"]
    )
    assert not any(
        option["value"] == "SaaS"
        for option in result["cards"][0]["sections"][0]["fields"][1]["options"]
    )
    get_profile_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_handle_get_business_profile_confirmation_card_keeps_confirmed_profile_editable(monkeypatch):
    invocation_id = uuid4()
    profile_id = str(uuid4())
    get_profile_mock = AsyncMock(
        return_value=_ModelDumpResponse(
            {
                "id": profile_id,
                "name": "Acme Corporation",
                "industry": "Technology",
                "metadata": {"setup_draft": False, "onboarding_status": "confirmed"},
            }
        )
    )
    monkeypatch.setattr(cg.business_profiles_api, "get_business_profile", get_profile_mock)

    result = await cg._handle_get_business_profile_confirmation_card(
        db=AsyncMock(),
        args={"profileId": profile_id},
        current_user={"id": str(uuid4())},
        scope={"businessProfileId": profile_id},
        invocation=SimpleNamespace(id=invocation_id),
    )

    assert result["success"] is True
    assert result["cards"][0]["type"] == "business_profile_confirm"
    assert result["cards"][0]["status"] == "active"
    assert result["cards"][0]["title"] == "Edit business profile"
    assert result["cards"][0]["actions"][0]["id"] == "save_profile"
    assert result["cards"][0]["sections"][0]["kind"] == "form"
    assert result["cards"][0]["sections"][0]["fields"][0]["value"] == "Acme Corporation"
    assert result["cards"][0]["sections"][0]["fields"][1]["type"] == "select"
    assert any(
        option["value"] == "Technology"
        for option in result["cards"][0]["sections"][0]["fields"][1]["options"]
    )
    assert not any(
        option["value"] == "SaaS"
        for option in result["cards"][0]["sections"][0]["fields"][1]["options"]
    )
    assert result["cards"][0]["payload"]["confirmed"] is True
    get_profile_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_handle_get_first_task_launcher_returns_suggestions():
    invocation_id = uuid4()

    result = await cg._handle_get_first_task_launcher(
        args={"goal": "reporting_insights"},
        invocation=SimpleNamespace(id=invocation_id),
    )

    assert result["success"] is True
    assert result["cards"][0]["type"] == "first_task_launcher"
    suggestions = result["data"]["suggestions"]
    assert len(suggestions) == 3
    assert any(item["label"] == "Build a reporting summary" for item in suggestions)


@pytest.mark.asyncio
async def test_handle_get_subscription_nudge_returns_limit_notice_when_limit_reached():
    invocation_id = uuid4()

    result = await cg._handle_get_subscription_nudge(
        args={"tier": "free", "usageRemaining": 0, "limitReached": True},
        invocation=SimpleNamespace(id=invocation_id),
    )

    assert result["success"] is True
    assert result["cards"][0]["type"] == "usage_limit_notice"
    assert result["data"]["limitReached"] is True


@pytest.mark.asyncio
async def test_handle_ui_event_persists_ext_app_draft_state():
    invocation_id = uuid4()
    invocation = SimpleNamespace(
        id=invocation_id,
        status="running",
        completed_at=None,
        error=None,
        result={
            "success": True,
            "cards": [
                {
                    "cardId": "integration:xero",
                    "type": "integration_connect",
                    "status": "in_progress",
                    "title": "Connect Xero",
                    "payload": {
                        "provider": "xero",
                        "authUrl": "https://example.test/oauth",
                    },
                }
            ],
        },
        ui_state={},
        step_number=0,
    )
    db = AsyncMock()
    db.execute.return_value = SimpleNamespace(scalar_one_or_none=lambda: invocation)

    _, result = await cg.handle_ui_event(
        db=db,
        current_user={"id": str(uuid4())},
        invocation_id=invocation_id,
        event_type="change",
        card_id="integration:xero",
        action_id="field:provider",
        instance_id=f"{invocation_id}:integration:xero",
        payload={"fieldId": "provider", "value": "xero"},
    )

    draft_state = invocation.ui_state["ext_apps"]["integration:xero"]
    assert draft_state["values"]["provider"] == "xero"
    card = result["cards"][0]
    assert card["payload"]["draftValues"]["provider"] == "xero"
    assert card["serverState"]["lastActionId"] == "field:provider"


def test_confirmation_copy_uses_compose_email_when_subject_is_missing():
    definition = cg.CAPABILITY_REGISTRY["send_via_email"]

    title, subtitle = cg._confirmation_copy(
        definition,
        {
            "to_email": "tosi-n@stimulir.com",
            "subject": "",
        },
    )

    assert title == "Compose email"
    assert subtitle == "Review the email details below before sending to tosi-n@stimulir.com."


@pytest.mark.asyncio
async def test_set_default_ops_workspace_dispatch_persists_new_and_legacy_metadata(monkeypatch):
    captured: dict[str, object] = {}

    def fake_update_user_by_id(user_id, payload):
        captured["user_id"] = user_id
        captured["payload"] = payload

    fake_service = SimpleNamespace(
        supabase=SimpleNamespace(
            auth=SimpleNamespace(
                admin=SimpleNamespace(update_user_by_id=fake_update_user_by_id)
            )
        )
    )
    monkeypatch.setattr(cg, "AuthService", lambda: fake_service)

    handler = cg.CAPABILITY_HANDLERS["set_default_ops_workspace"]
    result = await handler(
        args={"defaultOpsWorkspace": "growth_ops"},
        current_user={"id": "user-1"},
    )

    assert result["success"] is True
    assert result["data"] == {"defaultOpsWorkspace": "growth", "defaultOpsDomain": "growth"}
    assert result["cards"][0]["payload"] == {"defaultOpsWorkspace": "growth", "defaultOpsDomain": "growth"}
    assert captured["user_id"] == "user-1"
    assert captured["payload"] == {
        "user_metadata": {
            "default_ops_workspace": "growth",
            "stimulir_default_ops_workspace": "growth",
            "default_ops_domain": "growth",
            "stimulir_default_ops_domain": "growth",
        }
    }


@pytest.mark.asyncio
async def test_confirm_capability_merges_confirmation_card_draft_values(monkeypatch):
    invocation_id = uuid4()
    captured: dict[str, object] = {}
    invocation = SimpleNamespace(
        id=invocation_id,
        capability_key="send_via_email",
        status="pending_confirmation",
        scope={"businessProfileId": str(uuid4()), "opsDomain": "growth_ops", "mode": "chat"},
        args={
            "to_email": "arthur@sortedtech.io",
            "subject": "Original subject",
            "body": "Original body",
        },
        ui_state={
            "ext_apps": {
                f"confirm:{invocation_id}": {
                    "values": {
                        "to_email": "edited@example.com",
                        "bcc": "audit@example.com",
                        "subject": "Edited subject",
                    }
                }
            }
        },
        result={
            "success": False,
            "cards": [
                {
                    "cardId": f"confirm:{invocation_id}",
                    "type": "pending_confirmation",
                    "status": "pending",
                    "title": "Confirm send",
                    "payload": {"invocationId": str(invocation_id)},
                }
            ],
        },
        step_number=0,
        confirmed_at=None,
        completed_at=None,
        error=None,
    )
    db = AsyncMock()
    db.execute.return_value = _ScalarOneResult(invocation)

    async def _fake_send_handler(**kwargs):
        captured["args"] = kwargs["args"]
        return {"success": True, "data": {"to": kwargs["args"].get("to_email")}}

    monkeypatch.setitem(cg.CAPABILITY_HANDLERS, "send_via_email", _fake_send_handler)

    _, result = await cg.confirm_capability(
        db=db,
        request=SimpleNamespace(headers={}),
        current_user={"id": str(uuid4()), "email": "tester@example.com"},
        invocation_id=invocation_id,
        authorized_scope=SimpleNamespace(business_profile_id=uuid4()),
    )

    assert captured["args"]["to_email"] == "edited@example.com"
    assert captured["args"]["bcc"] == "audit@example.com"
    assert captured["args"]["subject"] == "Edited subject"
    assert captured["args"]["draftValues"]["to_email"] == "edited@example.com"
    assert result["data"]["to"] == "edited@example.com"


def test_pending_confirmation_card_for_calendar_event_has_editable_fields():
    invocation_id = uuid4()

    card = cg._pending_confirmation_card(
        invocation_id=invocation_id,
        title="Create event: Weekly sync",
        message="Review this event before it is added to the calendar.",
        capability_key="create_google_calendar_event",
        args={
            "title": "Weekly sync",
            "start": "2026-04-14T09:00:00+01:00",
            "end": "2026-04-14T09:30:00+01:00",
            "timezone": "Europe/London",
            "location": "Meet",
            "description": "Agenda here",
            "attendees": ["alex@example.com", "sam@example.com"],
        },
    )

    assert card["type"] == "pending_confirmation"
    assert card["subtitle"] == "Weekly sync"
    sections = card["sections"]
    assert sections[0]["id"] == "calendar-event-main"
    assert sections[0]["kind"] == "form"
    main_fields = {field["id"]: field for field in sections[0]["fields"]}
    assert main_fields["title"]["value"] == "Weekly sync"
    assert main_fields["start"]["required"] is True
    assert main_fields["end"]["required"] is True
    assert main_fields["timezone"]["value"] == "Europe/London"
    notes_fields = {field["id"]: field for field in sections[1]["fields"]}
    assert notes_fields["attendees"]["value"] == "alex@example.com\nsam@example.com"
    assert notes_fields["description"]["value"] == "Agenda here"


def test_pending_confirmation_card_for_send_via_email_expands_body_editor():
    invocation_id = uuid4()

    card = cg._pending_confirmation_card(
        invocation_id=invocation_id,
        title="Send email",
        message="Review this email before it is sent.",
        capability_key="send_via_email",
        args={
            "to_email": "arthur@sortedtech.io",
            "subject": "Stimulir onboarding follow-up",
            "body": "Hi Arthur,\n\nJust following up.\n\nKind regards,\nTosin",
            "sender_identity": "gmail",
            "artifact_title": "Onboarding note",
            "artifact_type": "text/markdown",
        },
    )

    compose_section = next(section for section in card["sections"] if section["id"] == "email-compose")
    compose_fields = {field["id"]: field for field in compose_section["fields"]}
    assert compose_fields["body"]["rows"] == 12
    assert compose_fields["body"]["resize"] == "vertical"


@pytest.mark.asyncio
async def test_handle_get_google_workspace_status_attaches_connect_card_when_not_connected(monkeypatch):
    business_profile_id = uuid4()
    owner_user_id = uuid4()
    invocation = SimpleNamespace(id=uuid4(), ui_state={}, resume_token=None)
    captured: dict[str, object] = {}

    async def _fake_get_google_workspace_config(*args, **kwargs):
        return None

    async def _fake_connect(**kwargs):
        captured["args"] = kwargs["args"]
        captured["request"] = kwargs["request"]
        captured["invocation"] = kwargs["invocation"]
        return {
            "success": True,
            "cards": [{"type": "integration_connect", "payload": {"provider": "google_workspace"}}],
            "uiActions": [{"type": "toast"}],
            "data": {"provider": "google_workspace", "authUrl": "https://accounts.google.com/o/oauth2/v2/auth"},
        }

    monkeypatch.setattr(cg, "get_google_workspace_config", _fake_get_google_workspace_config)
    monkeypatch.setattr(cg, "_handle_connect_integration", _fake_connect)

    result = await cg._handle_get_google_workspace_status(
        db=AsyncMock(),
        current_user={"id": str(owner_user_id)},
        authorized_scope=SimpleNamespace(business_profile_id=business_profile_id),
        request=SimpleNamespace(headers={}),
        invocation=invocation,
    )

    assert result["success"] is True
    assert result["message"] == "Google Workspace is not connected for this workspace."
    assert result["data"]["status"]["status"] == "not_connected"
    assert result["cards"][0]["type"] == "integration_connect"
    assert captured["args"] == {"provider": "google_workspace"}
    assert captured["invocation"] is invocation


@pytest.mark.asyncio
async def test_handle_create_google_calendar_event_normalizes_attendee_draft_values(monkeypatch):
    captured: dict[str, object] = {}

    async def _fake_get_google_workspace_config(*args, **kwargs):
        return SimpleNamespace(
            enabled=True,
            token_encrypted="token",
            config={"oauth": {"scope": "https://www.googleapis.com/auth/calendar.events"}},
        )

    async def _fake_create_google_calendar_event(*args, **kwargs):
        captured.update(kwargs)
        return {"id": "evt_123", "htmlLink": "https://calendar.google.com/event?eid=evt_123"}

    monkeypatch.setattr(cg, "get_google_workspace_config", _fake_get_google_workspace_config)
    monkeypatch.setattr(cg, "create_google_calendar_event", _fake_create_google_calendar_event)

    result = await cg._handle_create_google_calendar_event(
        db=AsyncMock(),
        request=SimpleNamespace(headers={}),
        args={
            "title": "Weekly sync",
            "start": "2026-04-14T09:00+01:00",
            "end": "2026-04-14 09:30+01:00",
            "timezone": "europe/london",
            "description": "Agenda here",
            "location": "Meet",
            "attendees": "alex@example.com, sam@example.com\nalex@example.com",
        },
        current_user={"id": str(uuid4())},
        authorized_scope=SimpleNamespace(business_profile_id=uuid4()),
    )

    assert captured["title"] == "Weekly sync"
    assert captured["start"] == "2026-04-14T09:00:00+01:00"
    assert captured["end"] == "2026-04-14T09:30:00+01:00"
    assert captured["timezone_name"] == "Europe/London"
    assert captured["attendees"] == ["alex@example.com", "sam@example.com"]
    assert result["success"] is True
    assert result["data"]["event"]["id"] == "evt_123"


@pytest.mark.asyncio
async def test_handle_create_google_calendar_event_routes_to_google_connect_when_not_ready(monkeypatch):
    business_profile_id = uuid4()
    owner_user_id = uuid4()
    invocation = SimpleNamespace(id=uuid4())
    captured: dict[str, object] = {}

    async def _fake_get_google_workspace_config(*args, **kwargs):
        return SimpleNamespace(enabled=False, token_encrypted=None, config={})

    async def _fake_connect(**kwargs):
        captured["args"] = kwargs["args"]
        captured["request"] = kwargs["request"]
        captured["invocation"] = kwargs["invocation"]
        return {"success": True, "cards": [{"type": "integration_connect"}], "data": {"provider": "google_workspace"}}

    monkeypatch.setattr(cg, "get_google_workspace_config", _fake_get_google_workspace_config)
    monkeypatch.setattr(cg, "_handle_connect_integration", _fake_connect)

    result = await cg._handle_create_google_calendar_event(
        db=AsyncMock(),
        request=SimpleNamespace(headers={}),
        args={
            "title": "Weekly sync",
            "start": "2026-04-14T09:00:00+01:00",
            "end": "2026-04-14T09:30:00+01:00",
        },
        current_user={"id": str(owner_user_id)},
        authorized_scope=SimpleNamespace(business_profile_id=business_profile_id),
        invocation=invocation,
    )

    assert result["success"] is True
    assert result["cards"][0]["type"] == "integration_connect"
    assert captured["args"] == {"provider": "google_workspace"}
    assert captured["invocation"] is invocation


@pytest.mark.asyncio
async def test_handle_create_google_calendar_event_routes_to_google_connect_on_reauth_error(monkeypatch):
    business_profile_id = uuid4()
    owner_user_id = uuid4()
    invocation = SimpleNamespace(id=uuid4())
    captured: dict[str, object] = {}

    async def _fake_get_google_workspace_config(*args, **kwargs):
        return SimpleNamespace(
            enabled=True,
            token_encrypted="token",
            config={"oauth": {"scope": "https://www.googleapis.com/auth/calendar.events"}},
        )

    async def _fake_create_google_calendar_event(*args, **kwargs):
        raise cg.GoogleWorkspaceError(
            "Google Workspace authorization is invalid. Reconnect the integration and try again.",
            status_code=409,
        )

    async def _fake_connect(**kwargs):
        captured["args"] = kwargs["args"]
        return {"success": True, "cards": [{"type": "integration_connect"}], "data": {"provider": "google_workspace"}}

    monkeypatch.setattr(cg, "get_google_workspace_config", _fake_get_google_workspace_config)
    monkeypatch.setattr(cg, "create_google_calendar_event", _fake_create_google_calendar_event)
    monkeypatch.setattr(cg, "_handle_connect_integration", _fake_connect)

    result = await cg._handle_create_google_calendar_event(
        db=AsyncMock(),
        request=SimpleNamespace(headers={}),
        args={
            "title": "Weekly sync",
            "start": "2026-04-14T09:00:00+01:00",
            "end": "2026-04-14T09:30:00+01:00",
        },
        current_user={"id": str(owner_user_id)},
        authorized_scope=SimpleNamespace(business_profile_id=business_profile_id),
        invocation=invocation,
    )

    assert result["success"] is True
    assert result["cards"][0]["type"] == "integration_connect"
    assert captured["args"] == {"provider": "google_workspace"}


@pytest.mark.asyncio
async def test_handle_ui_event_retry_reconciles_engineering_connect_card(monkeypatch):
    invocation_id = uuid4()
    business_profile_id = uuid4()
    config_id = uuid4()
    invocation = SimpleNamespace(
        id=invocation_id,
        status="running",
        completed_at=None,
        error=None,
        scope={"businessProfileId": str(business_profile_id)},
        args={},
        result={
            "success": True,
            "cards": [
                {
                    "cardId": "integration:linear_mcp",
                    "type": "integration_connect",
                    "status": "awaiting_external",
                    "title": "Connect Linear",
                    "payload": {
                        "provider": "linear_mcp",
                        "businessProfileId": str(business_profile_id),
                        "authUrl": "https://linear.test/oauth",
                    },
                }
            ],
        },
        ui_state={},
        step_number=0,
    )
    db = AsyncMock()
    db.execute.return_value = SimpleNamespace(scalar_one_or_none=lambda: invocation)
    monkeypatch.setattr(
        cg,
        "_get_engineering_integration_config",
        AsyncMock(
            return_value=SimpleNamespace(
                id=config_id,
                token_encrypted="encrypted",
                config={"oauth": {"connected_at": "2026-04-02T19:20:00Z"}},
            )
        ),
    )

    _, result = await cg.handle_ui_event(
        db=db,
        current_user={"id": str(uuid4())},
        invocation_id=invocation_id,
        event_type="retry",
        card_id="integration:linear_mcp",
        action_id="refresh_status",
        instance_id=f"{invocation_id}:integration:linear_mcp",
        payload={},
    )

    card = result["cards"][0]
    assert invocation.status == "completed"
    assert card["status"] == "complete"
    assert card["payload"]["connectionId"] == str(config_id)
    assert result["data"]["oauth"]["provider"] == "linear_mcp"


@pytest.mark.asyncio
async def test_handle_list_engineering_integrations_returns_connected_providers():
    business_profile_id = uuid4()
    github_row = SimpleNamespace(
        provider="github_mcp",
        enabled=True,
        token_encrypted="encrypted",
        auth_type="oauth",
        config={"repos": [{"owner": "acme", "name": "backend"}]},
        updated_at=datetime.utcnow(),
        last_validated_at=None,
        last_error=None,
    )
    linear_row = SimpleNamespace(
        provider="linear_mcp",
        enabled=True,
        token_encrypted="encrypted",
        auth_type="oauth",
        config={},
        updated_at=datetime.utcnow(),
        last_validated_at=None,
        last_error=None,
    )

    class _Result:
        def scalars(self):
            return self

        def all(self):
            return [github_row, linear_row]

    db = AsyncMock()
    db.execute.return_value = _Result()

    result = await cg._handle_list_engineering_integrations(
        db=db,
        current_user={"id": str(uuid4())},
        authorized_scope=SimpleNamespace(business_profile_id=business_profile_id),
        args={},
    )

    integrations = result["data"]["integrations"]
    github = next(item for item in integrations if item["provider"] == "github_mcp")
    linear = next(item for item in integrations if item["provider"] == "linear_mcp")
    assert github["status"] == "connected"
    assert github["repos"] == ["acme/backend"]
    assert linear["status"] == "connected"
    assert result["cards"][0]["type"] == "engineering_integration_summary"


@pytest.mark.asyncio
async def test_handle_list_pull_requests_filters_review_requested(monkeypatch):
    config_row = SimpleNamespace(
        config={"repos": [{"owner": "acme", "name": "backend"}]},
        token_encrypted="encrypted",
    )
    monkeypatch.setattr(cg, "_get_engineering_integration_config", AsyncMock(return_value=config_row))
    monkeypatch.setattr(cg, "_resolve_github_access_token", AsyncMock(return_value="gh-token"))

    async def _fake_github_api_request(*, token, method, path, params=None, json_body=None):
        assert token == "gh-token"
        assert method == "GET"
        assert path == "/repos/acme/backend/pulls"
        return [
            {
                "id": 1,
                "number": 101,
                "title": "Payments retry fix",
                "html_url": "https://github.test/acme/backend/pull/101",
                "state": "open",
                "draft": False,
                "requested_reviewers": [{"login": "tosi"}],
                "requested_teams": [],
                "labels": [{"name": "backend"}],
                "user": {"login": "maria"},
                "base": {"ref": "main", "repo": {"full_name": "acme/backend"}},
                "head": {"ref": "feature/retries"},
                "created_at": "2026-04-02T10:00:00Z",
                "updated_at": "2026-04-02T11:00:00Z",
                "additions": 20,
                "deletions": 4,
                "changed_files": 2,
            },
            {
                "id": 2,
                "number": 102,
                "title": "Draft change",
                "html_url": "https://github.test/acme/backend/pull/102",
                "state": "open",
                "draft": True,
                "requested_reviewers": [],
                "requested_teams": [],
                "labels": [{"name": "backend"}],
                "user": {"login": "alex"},
                "base": {"ref": "main", "repo": {"full_name": "acme/backend"}},
                "head": {"ref": "feature/draft"},
                "created_at": "2026-04-02T09:00:00Z",
                "updated_at": "2026-04-02T09:10:00Z",
                "additions": 10,
                "deletions": 1,
                "changed_files": 1,
            },
        ]

    monkeypatch.setattr(cg, "_github_api_request", _fake_github_api_request)

    result = await cg._handle_list_pull_requests(
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
        authorized_scope=SimpleNamespace(business_profile_id=uuid4()),
        args={"status": "review_requested", "limit": 10},
    )

    pull_requests = result["data"]["pullRequests"]
    assert result["data"]["count"] == 1
    assert pull_requests[0]["number"] == 101
    assert pull_requests[0]["status"] == "review_requested"
    assert result["cards"][0]["type"] == "engineering_pull_request_summary"


@pytest.mark.asyncio
async def test_handle_list_pull_requests_returns_connect_card_when_github_missing(monkeypatch):
    invocation = SimpleNamespace(id=uuid4(), resume_token=None)
    oauth_start = AsyncMock(return_value=SimpleNamespace(auth_url="https://github.test/oauth", state="oauth-state"))
    monkeypatch.setattr(cg, "_get_engineering_integration_config", AsyncMock(return_value=None))
    monkeypatch.setattr(cg.engineering_oauth_api, "start_oauth", oauth_start)

    business_profile_id = uuid4()
    result = await cg._handle_list_pull_requests(
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
        request=SimpleNamespace(headers={}),
        authorized_scope=SimpleNamespace(business_profile_id=business_profile_id),
        args={"status": "open", "limit": 5},
        invocation=invocation,
    )

    assert result["success"] is True
    assert result["data"]["provider"] == "github_mcp"
    assert result["cards"][0]["type"] == "integration_connect"
    assert result["cards"][0]["payload"]["provider"] == "github_mcp"
    assert invocation.resume_token
    oauth_start.assert_awaited_once()


@pytest.mark.asyncio
async def test_handle_review_pull_request_submits_github_review(monkeypatch):
    config_row = SimpleNamespace(
        config={"repos": [{"owner": "acme", "name": "backend"}]},
        token_encrypted="encrypted",
    )
    monkeypatch.setattr(cg, "_get_engineering_integration_config", AsyncMock(return_value=config_row))
    monkeypatch.setattr(cg, "_resolve_github_access_token", AsyncMock(return_value="gh-token"))

    captured: dict[str, object] = {}

    async def _fake_github_api_request(*, token, method, path, params=None, json_body=None):
        captured["method"] = method
        captured["path"] = path
        captured["json_body"] = json_body
        return {"id": 555, "state": "APPROVED", "submitted_at": "2026-04-02T12:00:00Z"}

    monkeypatch.setattr(cg, "_github_api_request", _fake_github_api_request)

    result = await cg._handle_review_pull_request(
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
        authorized_scope=SimpleNamespace(business_profile_id=uuid4()),
        args={"repo": "backend", "pr_id": "42", "verdict": "approved"},
    )

    assert captured["method"] == "POST"
    assert captured["path"] == "/repos/acme/backend/pulls/42/reviews"
    assert captured["json_body"] == {"event": "APPROVE", "body": None}
    assert result["data"]["review"]["verdict"] == "approved"
    assert result["cards"][0]["type"] == "engineering_pull_request_summary"


@pytest.mark.asyncio
async def test_handle_list_linear_issues_returns_connect_card_when_linear_missing(monkeypatch):
    invocation = SimpleNamespace(id=uuid4(), resume_token=None)
    oauth_start = AsyncMock(return_value=SimpleNamespace(auth_url="https://linear.test/oauth", state="oauth-state"))
    monkeypatch.setattr(cg, "_get_engineering_integration_config", AsyncMock(return_value=None))
    monkeypatch.setattr(cg.engineering_oauth_api, "start_oauth", oauth_start)

    business_profile_id = uuid4()
    result = await cg._handle_list_linear_issues(
        db=AsyncMock(),
        current_user={"id": str(uuid4())},
        request=SimpleNamespace(headers={}),
        authorized_scope=SimpleNamespace(business_profile_id=business_profile_id),
        args={"limit": 10},
        invocation=invocation,
    )

    assert result["success"] is True
    assert result["data"]["provider"] == "linear_mcp"
    assert result["cards"][0]["type"] == "integration_connect"
    assert result["cards"][0]["payload"]["provider"] == "linear_mcp"
    assert invocation.resume_token
    oauth_start.assert_awaited_once()


@pytest.mark.asyncio
async def test_handle_list_linear_issues_filters_and_sorts(monkeypatch):
    business_profile_id = uuid4()
    old_issue = LinearIssue(
        business_profile_id=business_profile_id,
        linear_issue_id="lin-1",
        identifier="ENG-1",
        title="Triage auth failures",
        description="Customer reports blocked login",
        url="https://linear.test/ENG-1",
        state="Backlog",
        state_type="unstarted",
        priority=2,
        team_name="Platform",
        project_name="Auth",
        assignee_name="Sam",
        labels=["blocked"],
    )
    old_issue.updated_at_remote = datetime(2026, 4, 1, 10, 0, 0)

    new_issue = LinearIssue(
        business_profile_id=business_profile_id,
        linear_issue_id="lin-2",
        identifier="ENG-2",
        title="Improve billing retries",
        description="Retry job tuning",
        url="https://linear.test/ENG-2",
        state="In Progress",
        state_type="started",
        priority=1,
        team_name="Platform",
        project_name="Billing",
        assignee_name="Rina",
        labels=["payments"],
    )
    new_issue.updated_at_remote = datetime(2026, 4, 2, 9, 0, 0)

    class _Result:
        def scalars(self):
            return self

        def all(self):
            return [old_issue, new_issue]

    db = AsyncMock()
    db.execute.return_value = _Result()
    monkeypatch.setattr(cg, "_get_engineering_integration_config", AsyncMock(return_value=SimpleNamespace(enabled=True)))

    result = await cg._handle_list_linear_issues(
        db=db,
        current_user={"id": str(uuid4())},
        authorized_scope=SimpleNamespace(business_profile_id=business_profile_id),
        args={"team": "platform", "sort": "updated_desc", "limit": 10},
    )

    issues = result["data"]["issues"]
    assert result["data"]["count"] == 2
    assert issues[0]["identifier"] == "ENG-2"
    assert issues[1]["identifier"] == "ENG-1"
    assert result["cards"][0]["type"] == "engineering_linear_issue_summary"


@pytest.mark.asyncio
async def test_handle_get_growth_lead_returns_summary_card(monkeypatch):
    lead = _make_growth_lead()
    monkeypatch.setattr(cg, "_get_growth_lead_in_scope", AsyncMock(return_value=lead))

    result = await cg._handle_get_growth_lead(
        db=AsyncMock(),
        args={"leadId": str(lead.id)},
        authorized_scope=SimpleNamespace(business_profile_id=lead.business_profile_id),
    )

    assert result["success"] is True
    assert result["data"]["lead"]["id"] == str(lead.id)
    assert result["cards"][0]["type"] == "growth_lead_summary"


@pytest.mark.asyncio
async def test_handle_connect_integration_supports_engineering_provider(monkeypatch):
    invocation = SimpleNamespace(id=uuid4(), ui_state={}, resume_token=None)
    oauth_start = AsyncMock(return_value=SimpleNamespace(auth_url="https://github.test/oauth", state="oauth-state"))
    monkeypatch.setattr(cg.engineering_oauth_api, "start_oauth", oauth_start)

    business_profile_id = uuid4()
    result = await cg._handle_connect_integration(
        db=AsyncMock(),
        args={"provider": "github"},
        current_user={"id": str(uuid4())},
        request=SimpleNamespace(headers={}),
        authorized_scope=SimpleNamespace(business_profile_id=business_profile_id),
        invocation=invocation,
    )

    assert result["success"] is True
    assert result["data"]["provider"] == "github_mcp"
    assert result["cards"][0]["type"] == "integration_connect"
    assert result["cards"][0]["title"] == "Connect GitHub"
    oauth_start.assert_awaited_once()


@pytest.mark.asyncio
async def test_handle_send_via_email_requests_reconnect_for_insufficient_gmail_scope(monkeypatch):
    invocation = SimpleNamespace(id=uuid4())

    monkeypatch.setattr(
        "app.api.v1.tool_mail._mailcli_get",
        AsyncMock(return_value={"status": "connected"}),
    )
    monkeypatch.setattr(
        "app.api.v1.tool_mail._normalize_mail_status",
        lambda raw: str(raw or "").strip().lower(),
    )

    async def _raise_scope_error(*args, **kwargs):
        raise Exception("502: gmail send failed: {'code': 403, 'message': 'Request had insufficient authentication scopes.'}")

    monkeypatch.setattr(
        "app.api.v1.tool_mail._mailcli_post",
        _raise_scope_error,
    )

    result = await cg._handle_send_via_email(
        db=AsyncMock(),
        request=SimpleNamespace(headers={}),
        current_user={"id": str(uuid4())},
        scope={},
        args={
            "to_email": "recipient@example.com",
            "subject": "Intro",
            "body": "Hello there",
            "sender_identity": "gmail",
        },
        authorized_scope=SimpleNamespace(business_profile_id=uuid4()),
        invocation=invocation,
    )

    assert result["success"] is False
    assert "Reconnect Gmail" in result["error"]
    assert result["cards"][0]["title"] == "Email not sent — reconnect Gmail"
    assert result["cards"][0]["payload"]["needsMailReconnect"] is True


@pytest.mark.asyncio
async def test_handle_send_via_email_falls_back_to_google_workspace_when_legacy_gmail_is_missing(monkeypatch):
    invocation = SimpleNamespace(id=uuid4())
    business_profile_id = uuid4()
    user_id = uuid4()

    monkeypatch.setattr(
        "app.api.v1.tool_mail._mailcli_get",
        AsyncMock(return_value={"status": "not_connected"}),
    )
    monkeypatch.setattr(
        "app.api.v1.tool_mail._normalize_mail_status",
        lambda raw: str(raw or "").strip().lower(),
    )

    fake_google_row = SimpleNamespace(
        enabled=True,
        token_encrypted="encrypted-token",
        config={
            "oauth": {
                "scope": "https://www.googleapis.com/auth/gmail.send",
                "connected_email": "tosin@example.com",
                "connected_at": "2026-04-14T00:00:00+00:00",
            }
        },
    )
    monkeypatch.setattr(cg, "get_google_workspace_config", AsyncMock(return_value=fake_google_row))
    send_google_email = AsyncMock(return_value={"id": "gmail-message-1", "threadId": "thread-1"})
    monkeypatch.setattr(cg, "send_google_email", send_google_email)

    result = await cg._handle_send_via_email(
        db=AsyncMock(),
        request=SimpleNamespace(headers={}),
        current_user={"id": str(user_id)},
        scope={},
        args={
            "to_email": "recipient@example.com",
            "subject": "Follow up",
            "body": "Quick nudge",
            "sender_identity": "gmail",
        },
        authorized_scope=SimpleNamespace(business_profile_id=business_profile_id),
        invocation=invocation,
    )

    assert result["success"] is True
    assert result["data"]["provider"] == "google_workspace"
    assert result["cards"][0]["subtitle"] == "Sent to recipient@example.com via Google Workspace"
    send_google_email.assert_awaited_once()


@pytest.mark.asyncio
async def test_handle_send_via_email_passes_all_to_recipients_to_mail_transport(monkeypatch):
    invocation = SimpleNamespace(id=uuid4())
    business_profile_id = uuid4()
    user_id = uuid4()
    mail_post = AsyncMock(return_value={"status": "sent", "provider": "gmail"})

    monkeypatch.setattr(
        "app.api.v1.tool_mail._mailcli_get",
        AsyncMock(return_value={"status": "connected"}),
    )
    monkeypatch.setattr(
        "app.api.v1.tool_mail._normalize_mail_status",
        lambda raw: str(raw or "").strip().lower(),
    )
    monkeypatch.setattr("app.api.v1.tool_mail._mailcli_post", mail_post)
    monkeypatch.setattr(cg, "get_google_workspace_config", AsyncMock(return_value=None))

    result = await cg._handle_send_via_email(
        db=AsyncMock(),
        request=SimpleNamespace(headers={}),
        current_user={"id": str(user_id)},
        scope={},
        args={
            "to_email": "first@example.com, second@example.com;third@example.com",
            "subject": "Intro",
            "body": "Hello there",
            "sender_identity": "gmail",
        },
        authorized_scope=SimpleNamespace(business_profile_id=business_profile_id),
        invocation=invocation,
    )

    assert result["success"] is True
    assert result["data"]["to_recipients"] == [
        "first@example.com",
        "second@example.com",
        "third@example.com",
    ]
    assert result["cards"][0]["title"] == "Email sent to first@example.com and 2 others"
    mail_post.assert_awaited_once()
    assert mail_post.await_args.kwargs["json_body"]["to_email"] == (
        "first@example.com, second@example.com, third@example.com"
    )


@pytest.mark.asyncio
async def test_handle_send_via_email_passes_all_to_recipients_to_google_workspace(monkeypatch):
    invocation = SimpleNamespace(id=uuid4())
    business_profile_id = uuid4()
    user_id = uuid4()

    monkeypatch.setattr(
        "app.api.v1.tool_mail._mailcli_get",
        AsyncMock(return_value={"status": "not_connected"}),
    )
    monkeypatch.setattr(
        "app.api.v1.tool_mail._normalize_mail_status",
        lambda raw: str(raw or "").strip().lower(),
    )

    fake_google_row = SimpleNamespace(
        enabled=True,
        token_encrypted="encrypted-token",
        config={
            "oauth": {
                "scope": "https://www.googleapis.com/auth/gmail.send",
                "connected_email": "tosin@example.com",
                "connected_at": "2026-04-14T00:00:00+00:00",
            }
        },
    )
    monkeypatch.setattr(cg, "get_google_workspace_config", AsyncMock(return_value=fake_google_row))
    send_google_email = AsyncMock(return_value={"id": "gmail-message-1", "threadId": "thread-1"})
    monkeypatch.setattr(cg, "send_google_email", send_google_email)

    result = await cg._handle_send_via_email(
        db=AsyncMock(),
        request=SimpleNamespace(headers={}),
        current_user={"id": str(user_id)},
        scope={},
        args={
            "to_email": "first@example.com, second@example.com",
            "subject": "Follow up",
            "body": "Quick nudge",
            "sender_identity": "gmail",
        },
        authorized_scope=SimpleNamespace(business_profile_id=business_profile_id),
        invocation=invocation,
    )

    assert result["success"] is True
    assert result["data"]["provider"] == "google_workspace"
    assert result["data"]["to_recipients"] == ["first@example.com", "second@example.com"]
    assert result["cards"][0]["subtitle"] == "Sent to first@example.com and second@example.com via Google Workspace"
    send_google_email.assert_awaited_once()
    assert send_google_email.await_args.kwargs["to_emails"] == [
        "first@example.com",
        "second@example.com",
    ]


@pytest.mark.asyncio
async def test_handle_ingest_bank_statement_reuses_existing_statement_ingest_flow(monkeypatch):
    invocation = SimpleNamespace(id=uuid4())
    business_profile_id = uuid4()
    user_id = uuid4()
    events: list[str] = []
    db = AsyncMock()
    db.rollback = AsyncMock(side_effect=lambda: events.append("rollback"))

    async def create_job(**kwargs):
        events.append("create")
        return {"job_id": "job-1"}

    async def get_job(**kwargs):
        events.append("get")
        return {"job_id": "job-1", "status": "completed"}

    async def ingest_job(**kwargs):
        events.append("ingest")
        return {
            "job_id": "job-1",
            "business_profile_id": str(business_profile_id),
            "tasks_created": 2,
            "tasks_deduped": 1,
            "task_ids": ["task-1", "task-2"],
        }

    create_job_mock = AsyncMock(side_effect=create_job)
    get_job_mock = AsyncMock(side_effect=get_job)
    ingest_job_mock = AsyncMock(side_effect=ingest_job)

    monkeypatch.setattr(cg.bank_statements_api, "create_job", create_job_mock)
    monkeypatch.setattr(cg.bank_statements_api, "get_job", get_job_mock)
    monkeypatch.setattr(cg.bank_statements_api, "ingest_job", ingest_job_mock)

    result = await cg._handle_ingest_bank_statement(
        db=db,
        scope={"monthKey": "2026-02"},
        args={
            "fileUrl": "https://example.com/account-statement.pdf",
            "fileName": "account-statement.pdf",
        },
        current_user={"id": str(user_id)},
        authorized_scope=SimpleNamespace(business_profile_id=business_profile_id),
        invocation=invocation,
    )

    assert result["success"] is True
    assert result["data"]["jobId"] == "job-1"
    assert result["data"]["tasksCreated"] == 2
    assert result["data"]["tasksDeduped"] == 1
    assert result["cards"][0]["type"] == "worker_dispatch_progress"
    assert result["cards"][0]["status"] == "complete"
    assert result["cards"][0]["title"] == "Bank statement ingested"
    assert result["cards"][0]["payload"]["workerType"] == "Bank Statement Intake"
    assert result["cards"][0]["payload"]["progress"] == 100
    create_job_mock.assert_awaited_once()
    assert create_job_mock.await_args.kwargs["payload"]["business_profile_id"] == str(business_profile_id)
    assert create_job_mock.await_args.kwargs["payload"]["input_file_url"] == "https://example.com/account-statement.pdf"
    assert create_job_mock.await_args.kwargs["payload"]["month_key"] == "2026-02"
    get_job_mock.assert_awaited_once()
    ingest_job_mock.assert_awaited_once()
    db.rollback.assert_awaited_once()
    assert events == ["create", "rollback", "get", "ingest"]


@pytest.mark.asyncio
async def test_handle_ingest_bank_statement_queues_real_invocation(monkeypatch):
    business_profile_id = uuid4()
    invocation = cg.CapabilityInvocation(
        id=uuid4(),
        capability_key="ingest_bank_statement",
        scope={},
        args={},
        status="running",
        result={},
        ui_state={},
    )
    scheduled: dict[str, object] = {}

    def fake_schedule(**kwargs):
        scheduled.update(kwargs)
        return True

    monkeypatch.setattr(cg, "_schedule_bank_statement_ingestion", fake_schedule)

    result = await cg._handle_ingest_bank_statement(
        db=AsyncMock(),
        scope={"monthKey": "2026-02"},
        args={
            "fileUrl": "https://example.com/account-statement.pdf",
            "fileName": "account-statement.pdf",
        },
        current_user={"id": str(uuid4())},
        authorized_scope=SimpleNamespace(business_profile_id=business_profile_id),
        invocation=invocation,
    )

    assert scheduled["invocation"] is invocation
    assert result["success"] is True
    assert result["cards"][0]["type"] == "worker_dispatch_progress"
    assert result["cards"][0]["status"] == "in_progress"
    assert result["cards"][0]["payload"]["capability"] == "ingest_bank_statement"
    assert result["cards"][0]["payload"]["taskId"] == str(invocation.id)


@pytest.mark.asyncio
async def test_handle_scan_inbox_for_invoices_queues_real_invocation(monkeypatch):
    business_profile_id = uuid4()
    invocation = cg.CapabilityInvocation(
        id=uuid4(),
        capability_key="scan_inbox_for_invoices",
        scope={},
        args={},
        status="running",
        result={},
        ui_state={},
    )
    scheduled: dict[str, object] = {}

    def fake_schedule(**kwargs):
        scheduled.update(kwargs)
        return True

    monkeypatch.setattr(cg, "_schedule_scan_inbox_for_invoices", fake_schedule)

    result = await cg._handle_scan_inbox_for_invoices(
        db=AsyncMock(),
        scope={"monthKey": "2026-02"},
        args={},
        current_user={"id": str(uuid4())},
        authorized_scope=SimpleNamespace(business_profile_id=business_profile_id),
        invocation=invocation,
    )

    assert scheduled["invocation"] is invocation
    assert result["success"] is True
    assert result["cards"][0]["type"] == "worker_dispatch_progress"
    assert result["cards"][0]["status"] == "in_progress"
    assert result["cards"][0]["payload"]["capability"] == "scan_inbox_for_invoices"


@pytest.mark.asyncio
async def test_handle_generate_companies_house_filing_packet_queues_real_invocation(monkeypatch):
    business_profile_id = uuid4()
    invocation = cg.CapabilityInvocation(
        id=uuid4(),
        capability_key="generate_companies_house_filing_packet",
        scope={},
        args={},
        status="running",
        result={},
        ui_state={},
    )
    scheduled: dict[str, object] = {}

    def fake_schedule(**kwargs):
        scheduled.update(kwargs)
        return True

    monkeypatch.setattr(cg, "_schedule_companies_house_packet_generation", fake_schedule)

    result = await cg._handle_generate_companies_house_filing_packet(
        scope={"latestUserMessage": "Change the registered office for Example Ltd to 66 Paul Street."},
        args={"filingIntent": "change registered office address", "formCode": "AD01", "sourcePromptRef": "latest_user_message"},
        authorized_scope=SimpleNamespace(
            business_profile_id=business_profile_id,
            profile=SimpleNamespace(business_name="Example Ltd"),
        ),
        invocation=invocation,
    )

    assert scheduled["invocation"] is invocation
    assert result["success"] is True
    assert result["cards"][0]["type"] == "worker_dispatch_progress"
    assert result["cards"][0]["status"] == "in_progress"
    assert result["cards"][0]["payload"]["capability"] == "generate_companies_house_filing_packet"
    assert result["cards"][0]["payload"]["artifactType"] == "text/markdown"
