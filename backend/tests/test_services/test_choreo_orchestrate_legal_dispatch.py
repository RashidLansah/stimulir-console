"""Tests for the legal_ops dispatch helpers.

Build helpers are pure-Pydantic so they round-trip cleanly without DB
access. Dispatch helpers are tested with a mocked publish_plan.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest

from app.services.choreo_orchestrate import (
    Plan,
    TaskType,
    build_compliance_check_plan,
    build_contract_review_plan,
    dispatch_compliance_check,
    dispatch_contract_review,
)


_BP_ID = UUID("11111111-1111-1111-1111-111111111111")


def test_build_contract_review_plan_emits_worker_and_verifier():
    plan = build_contract_review_plan(
        business_profile_id=_BP_ID,
        session_id="chat-7",
        args={
            "documentTitle": "Acme MSA v3",
            "documentRef": "art-42",
            "checklist": ["termination", "liability"],
        },
    )
    assert plan.session_id == "chat-7"
    assert plan.business_profile_id == str(_BP_ID)
    assert "Acme MSA v3" in plan.goal
    assert plan.root_slug.startswith("legal-review-")
    names = [t.name for t in plan.tasks]
    assert names == ["contract-review", "verify-contract-review"]

    worker = plan.task("contract-review")
    assert worker.type is TaskType.WORKER
    assert worker.capability == "contract_review"
    assert "Acme MSA v3" in worker.scoped_goal
    assert "art-42" in worker.scoped_goal
    assert "termination, liability" in worker.scoped_goal

    verifier = plan.task("verify-contract-review")
    assert verifier.type is TaskType.VERIFIER
    assert verifier.verifies == "contract-review"
    assert verifier.capability == "verify_contract_review"
    assert "contract-review" in verifier.depends_on  # auto-injected


def test_build_contract_review_plan_truncates_long_document_text():
    """Worker prompt should cap document text to keep token usage sane."""
    big_text = "A" * 12000
    plan = build_contract_review_plan(
        business_profile_id=_BP_ID,
        session_id="chat-7",
        args={"documentTitle": "Big", "documentText": big_text},
    )
    worker = plan.task("contract-review")
    # Exact cap is 8000; assert ~that order of magnitude.
    assert len(worker.scoped_goal) < 9500
    assert worker.scoped_goal.count("A") <= 8000


def test_build_contract_review_plan_strips_underscored_args():
    """Internal _choreo_* fields should not leak into worker.args."""
    plan = build_contract_review_plan(
        business_profile_id=_BP_ID,
        session_id="chat-7",
        args={
            "documentTitle": "X",
            "documentRef": "art-1",
            "_choreo_internal": "leak",
        },
    )
    worker = plan.task("contract-review")
    assert "_choreo_internal" not in worker.args
    assert worker.args.get("documentRef") == "art-1"


def test_build_compliance_check_plan_emits_single_worker():
    plan = build_compliance_check_plan(
        business_profile_id=_BP_ID,
        session_id="chat-7",
        args={
            "regulation": "GDPR",
            "documentTitle": "Data Retention Policy v2",
            "jurisdiction": "EU",
        },
    )
    names = [t.name for t in plan.tasks]
    assert names == ["compliance-check"]
    worker = plan.tasks[0]
    assert worker.capability == "compliance_check"
    assert "GDPR" in worker.scoped_goal
    assert "EU" in worker.scoped_goal


def test_build_contract_review_plan_falls_back_to_untitled_document():
    plan = build_contract_review_plan(
        business_profile_id=_BP_ID,
        session_id="chat-7",
        args={},
    )
    assert "untitled document" in plan.goal


@pytest.mark.asyncio
async def test_dispatch_contract_review_publishes_plan_and_returns_id():
    expected_plan_id = uuid4()

    async def fake_publish(plan, repository=None):
        # Confirm we got a real Plan object
        assert isinstance(plan, Plan)
        assert plan.business_profile_id == str(_BP_ID)
        return expected_plan_id

    with patch(
        "app.services.choreo_orchestrate.legal_dispatch.publish_plan",
        new=fake_publish,
    ):
        result = await dispatch_contract_review(
            business_profile_id=_BP_ID,
            session_id="chat-7",
            args={"documentTitle": "Acme MSA"},
        )

    assert result["plan_id"] == str(expected_plan_id)
    assert result["root_slug"].startswith("legal-review-acme-msa")
    assert "Acme MSA" in result["summary"]


@pytest.mark.asyncio
async def test_dispatch_compliance_check_publishes_plan_and_returns_id():
    expected_plan_id = uuid4()

    fake_publish = AsyncMock(return_value=expected_plan_id)

    with patch(
        "app.services.choreo_orchestrate.legal_dispatch.publish_plan",
        new=fake_publish,
    ):
        result = await dispatch_compliance_check(
            business_profile_id=_BP_ID,
            session_id="chat-7",
            args={"regulation": "SOC 2", "documentTitle": "Vendor Mgmt"},
        )

    assert result["plan_id"] == str(expected_plan_id)
    assert "SOC 2" in result["summary"]
    fake_publish.assert_awaited_once()


# --------------------------- gateway integration smoke tests ---------------------------


def test_legal_capabilities_are_registered_in_gateway():
    from app.services.capabilities_gateway import (
        CAPABILITY_HANDLERS,
        CAPABILITY_REGISTRY,
    )

    for key in ("run_legal_contract_review", "run_legal_compliance_check"):
        assert key in CAPABILITY_REGISTRY, f"{key} missing from CAPABILITY_REGISTRY"
        assert key in CAPABILITY_HANDLERS, f"{key} missing from CAPABILITY_HANDLERS"
        definition = CAPABILITY_REGISTRY[key]
        assert "legal_ops" in definition.domains
        assert definition.kind == "action"
        assert definition.mutates is False
        assert definition.requires_confirmation is False


def test_legal_skills_dispatch_via_tool_intents():
    """Closing the loop: legal SKILL files now drive choreo plans via
    tool_intents (not inline text), and reference the correct
    capability key."""
    from app.services.skill_loader import _load_all_skills

    skills = _load_all_skills()
    expected = {
        "contract_review": "run_legal_contract_review",
        "compliance_check": "run_legal_compliance_check",
    }
    for skill_id, capability_key in expected.items():
        skill = skills.get(skill_id)
        assert skill is not None, f"skill {skill_id} not loaded"
        assert skill.output_format == "tool_intents", (
            f"{skill_id} should dispatch via tool_intents, got {skill.output_format}"
        )
        assert skill.primary_capability == capability_key


@pytest.mark.asyncio
async def test_handle_run_legal_contract_review_publishes_plan_and_emits_event():
    """The gateway handler ties everything together: dispatch_contract_review
    produces a plan_id, _emit_choreo_orchestrate_event fires the Choreo
    trigger, and the response carries planId + a card for the chat UI."""
    from unittest.mock import MagicMock

    from app.services.capabilities_gateway import _handle_run_legal_contract_review

    expected_plan_id = uuid4()

    captured_event: dict = {}

    fake_choreo = MagicMock()

    async def fake_send_event(name, data, idempotency_key=None):
        captured_event["name"] = name
        captured_event["data"] = data
        captured_event["idempotency_key"] = idempotency_key

    fake_choreo.send = fake_send_event
    fake_choreo.send_event = fake_send_event

    fake_dispatch = AsyncMock(
        return_value={
            "plan_id": str(expected_plan_id),
            "root_slug": "legal-review-acme-msa",
            "summary": "Legal contract review for Acme MSA",
        }
    )

    fake_authorized_scope = MagicMock()
    fake_authorized_scope.business_profile_id = _BP_ID

    with patch(
        "app.services.choreo_orchestrate.dispatch_contract_review",
        new=fake_dispatch,
    ), patch(
        "app.services.choreo_runtime.choreo",
        fake_choreo,
        create=True,
    ):
        result = await _handle_run_legal_contract_review(
            args={"documentTitle": "Acme MSA"},
            scope={"chatSessionId": "chat-99"},
            authorized_scope=fake_authorized_scope,
            invocation=None,
        )

    assert result["success"] is True
    assert result["planId"] == str(expected_plan_id)
    assert result["rootSlug"] == "legal-review-acme-msa"
    assert any(c.get("type") == "choreo_orchestrate_plan" for c in result["cards"])
    # The card carries planId in payload; the frontend ChoreoOrchestratePlanBody
    # subscribes to the SSE stream itself, so no external action button is
    # needed. viewPath stays as a fallback for users who want a popup.
    review_card = next(c for c in result["cards"] if c.get("type") == "choreo_orchestrate_plan")
    assert review_card["payload"]["planId"] == str(expected_plan_id)
    assert review_card["payload"]["viewPath"].startswith("/choreo-orchestrate/plans/")
    fake_dispatch.assert_awaited_once()
    # Event emission fired with the published plan id
    assert captured_event["name"] == "choreo_orchestrate.plan_published"
    assert captured_event["data"] == {"plan_id": str(expected_plan_id)}
    assert captured_event["idempotency_key"] == f"choreo_orchestrate:{expected_plan_id}"


@pytest.mark.asyncio
async def test_handle_run_legal_compliance_check_requires_regulation():
    from app.services.capabilities_gateway import (
        CapabilityExecutionError,
        _handle_run_legal_compliance_check,
    )
    from unittest.mock import MagicMock

    fake_authorized_scope = MagicMock()
    fake_authorized_scope.business_profile_id = _BP_ID

    with pytest.raises(CapabilityExecutionError) as excinfo:
        await _handle_run_legal_compliance_check(
            args={"documentTitle": "X"},  # missing regulation
            scope={},
            authorized_scope=fake_authorized_scope,
            invocation=None,
        )
    assert "regulation is required" in str(excinfo.value)
