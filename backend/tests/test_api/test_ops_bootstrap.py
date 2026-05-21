from datetime import datetime, UTC
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api import deps
from app.api.v1 import ops
from app.core.database import get_db


class _CountResult:
    def __init__(self, value: int):
        self._value = value

    def scalar_one(self):
        return self._value


class _Scalars:
    def __init__(self, items):
        self._items = items

    def all(self):
        return list(self._items)


class _PageResult:
    def __init__(self, items):
        self._items = items

    def scalars(self):
        return _Scalars(self._items)


def _build_app(fake_db: AsyncMock) -> FastAPI:
    app = FastAPI()
    app.include_router(ops.router, prefix="/api/v1/ops")

    async def _fake_db():
        yield fake_db

    async def _fake_user():
        return {
            "id": str(uuid4()),
            "email": "user@example.com",
            "is_superadmin": False,
        }

    app.dependency_overrides[get_db] = _fake_db
    app.dependency_overrides[deps.get_current_user] = _fake_user
    return app


def test_ops_bootstrap_falls_back_when_cached_profile_scope_is_stale():
    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(side_effect=[_CountResult(0), _PageResult([])])
    profile_id = str(uuid4())
    stale_profile_id = str(uuid4())
    profile = {
        "id": profile_id,
        "name": "Acme Corporation",
        "industry": "Software",
        "metadata": {},
        "vendor_patterns": {},
        "approval_workflows": {},
        "entity_mappings": {},
        "context_patterns": {},
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
        "version": 1.0,
        "task_count": 0,
        "approved_count": 0,
        "rejected_count": 0,
        "integration": None,
    }

    app = _build_app(fake_db)

    with (
        patch.object(
            ops,
            "resolve_authorized_business_scope",
            new=AsyncMock(side_effect=HTTPException(status_code=403, detail="Not a member of this business profile")),
        ),
        patch.object(ops, "list_business_profiles", new=AsyncMock(return_value=[profile])),
        patch.object(ops, "get_business_ai_access", new=AsyncMock(return_value=None)),
        TestClient(app) as client,
    ):
        response = client.get(f"/api/v1/ops/bootstrap?ops_workspace=finance&business_profile_id={stale_profile_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["active_profile_id"] == profile_id
    assert body["ops_workspace"] == "finance"
    assert body["ops_domain"] == "finance"
    assert len(body["profiles"]) == 1
    assert body["profiles"][0]["id"] == profile_id
    assert body["task_page"]["total"] == 0
    assert body["task_page"]["items"] == []


def test_build_empty_state_prompts_returns_up_to_nine_domain_examples_for_active_profiles():
    prompts = ops._build_empty_state_prompts(
        ops_domain="engineering",
        profiles=[
            {
                "id": "11111111-1111-1111-1111-111111111111",
                "metadata": {"onboarding_status": "ready"},
                "integrations": [{"status": "active"}],
            }
        ],
        active_profile_id=uuid4(),
    )

    labels = [prompt.label for prompt in prompts]

    assert len(prompts) <= 9
    # P0.8 engineering chips: "Compare deployment modes" prepended for the
    # BYOC coming-soon surface, followed by the P0.7 HybrIE compute admin
    # starters (5), then the most-relevant original engineering chips.
    # "PR review queue" and "Deploy status" were removed (they pointed at
    # placeholder behaviour with no real backing); the next chips in the
    # ordering — Engineering overview, Integration status, Task status —
    # now fill the slots up to the defaults[:9] cap.
    assert len(prompts) == 9
    assert labels == [
        "Compare deployment modes",
        "Issue HybrIE API key",
        "Add OpenAI key",
        "List API keys",
        "HybrIE usage this month",
        "List BYOK credentials",
        "Engineering overview",
        "Integration status",
        "Task status",
    ]


def test_build_empty_state_prompts_disambiguates_finance_chase_examples():
    prompts = ops._build_empty_state_prompts(
        ops_domain="finance",
        profiles=[
            {
                "id": "11111111-1111-1111-1111-111111111111",
                "metadata": {"onboarding_status": "ready"},
                "integrations": [{"status": "active"}],
            }
        ],
        active_profile_id=uuid4(),
    )

    labels = [prompt.label for prompt in prompts]
    prompts_by_label = {prompt.label: prompt.prompt for prompt in prompts}

    assert len(prompts) == 7
    assert labels[0] == "Import bank statement"
    assert labels[1] == "Task status"
    assert "Unpaid invoices" not in labels
    assert "Outstanding items" not in labels
    assert "Financial model" in labels
    assert "Missing receipts" in labels
    assert "Cash position" in labels
    assert "Bank reconciliation" in labels
    assert prompts_by_label["Import bank statement"] == "Create new bank transaction tasks from this attached bank statement for reconciliation."
    assert prompts_by_label["Task status"] == "Show me the current finance task status and call out anything blocked, overdue, or waiting on review."
    financial_model_prompt = prompts_by_label["Financial model"]
    assert "editable Stimulir financial model workbook" in financial_model_prompt
    assert "Ask how to seed the model" in financial_model_prompt
    assert "Start fresh" not in financial_model_prompt
    assert "artifact" not in financial_model_prompt
    assert prompts_by_label["Missing receipts"] == "Which business expenses are still missing receipts or invoices, and who do I need to chase?"


def test_build_empty_state_prompts_for_draft_profile_keeps_onboarding_prompts_as_prefill_examples():
    profile_id = uuid4()

    prompts = ops._build_empty_state_prompts(
        ops_domain="finance",
        profiles=[
            {
                "id": str(profile_id),
                "metadata": {"setup_draft": True, "onboarding_status": "draft"},
                "integrations": [],
            }
        ],
        active_profile_id=profile_id,
    )

    assert [prompt.label for prompt in prompts] == [
        "Confirm business profile",
        "Connect first integration",
        "Choose first task",
    ]
    assert [prompt.action_type for prompt in prompts] == [
        "prefill_prompt",
        "prefill_prompt",
        "prefill_prompt",
    ]
