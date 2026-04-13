import pytest

from app.services.voice_agent_runtime.stimulir_voice_agent.agent_runtime import AgentRuntime
from app.services.voice_agent_runtime.stimulir_voice_agent.context_builder import build_session_context
from app.services.voice_agent_runtime.stimulir_voice_agent.models import VoiceSession
from app.services.voice_agent_runtime.stimulir_voice_agent.session_registry import SessionRegistry


class DummyLlmClient:
    def is_configured(self) -> bool:
        return False


def _tutor_targets() -> list[dict[str, object]]:
    return [
        {
            "id": "setup.business_profile.name_input",
            "label": "Business name field",
            "step": "business_profile_confirm",
            "kind": "control",
            "action_hint": "type the business name here",
        },
        {
            "id": "setup.business_profile.industry_input",
            "label": "Industry field",
            "step": "business_profile_confirm",
            "kind": "control",
            "action_hint": "type the industry here",
        },
        {
            "id": "setup.business_profile.confirm_button",
            "label": "Confirm profile button",
            "step": "business_profile_confirm",
            "kind": "control",
            "action_hint": "click to save the profile",
        },
        {
            "id": "setup.goal.chase_invoices",
            "label": "Chase invoices goal",
            "step": "onboarding_goal_select",
            "kind": "control",
        },
        {
            "id": "setup.default_workspace.finance",
            "label": "Finance workspace option",
            "step": "domain_preferences",
            "kind": "control",
        },
        {
            "id": "setup.default_workspace.save_button",
            "label": "Save default workspace button",
            "step": "domain_preferences",
            "kind": "control",
        },
        {
            "id": "setup.enter_workspace.button",
            "label": "Enter workspace button",
            "step": "enter_workspace",
            "kind": "control",
        },
    ]


def _workspace_tutor_targets() -> list[dict[str, object]]:
    return [
        {
            "id": "workspace.chat.composer",
            "label": "Workspace chat composer",
            "step": "composer",
            "kind": "control",
            "action_hint": "type directly in the workspace chat composer",
        },
        {
            "id": "workspace.prompt.confirm-business-profile",
            "label": "Confirm business profile prompt",
            "step": "business_profile_confirm",
            "kind": "control",
            "action_hint": "confirm-business-profile",
        },
        {
            "id": "workspace.prompt.connect-first-integration",
            "label": "Connect first integration prompt",
            "step": "integration_connect",
            "kind": "control",
            "action_hint": "connect-first-integration",
        },
        {
            "id": "workspace.prompt.run-first-task",
            "label": "Choose first task prompt",
            "step": "first_task",
            "kind": "control",
            "action_hint": "run-first-task",
        },
        {
            "id": "workspace.prompt.review-task-status",
            "label": "Review task status prompt",
            "step": "prompt_example",
            "kind": "control",
            "action_hint": "review-task-status",
        },
    ]


def _session_context(checklist: list[dict[str, object]]) -> dict[str, object]:
    return build_session_context(
        {
            "business_profile_id": "biz-1",
            "thread_id": "thread-1",
            "ops_domain": "finance",
            "context_id": None,
            "task_id": None,
            "context": {
                "business_profile": {"id": "biz-1", "name": "", "industry": None},
                "setup_flow": {
                    "status": "draft",
                    "default_ops_domain": "finance",
                    "goal": None,
                    "checklist": checklist,
                },
                "tutor_mode": {
                    "enabled": True,
                    "thread_type": "setup_thread",
                    "targets": _tutor_targets(),
                },
            },
        }
    )


def _workspace_session_context(*, metadata: dict[str, object] | None = None, integrations: dict[str, object] | None = None) -> dict[str, object]:
    return build_session_context(
        {
            "business_profile_id": "biz-1",
            "thread_id": "thread-1",
            "ops_domain": "finance",
            "context_id": None,
            "task_id": None,
            "context": {
                "business_profile": {
                    "id": "biz-1",
                    "name": "Acme",
                    "industry": "SaaS",
                    "metadata": metadata or {},
                },
                "integrations_by_provider": integrations or {},
                "session_metadata": {
                    "threadType": "month_workspace",
                    "tutorModeEnabled": True,
                },
                "tutor_mode": {
                    "enabled": True,
                    "thread_type": "month_workspace",
                    "targets": _workspace_tutor_targets(),
                },
            },
        }
    )


def test_build_session_context_preserves_setup_flow_and_tutor_mode():
    checklist = [
        {
            "type": "business_profile_confirm",
            "status": "pending",
            "payload": {"name": "", "industry": ""},
        }
    ]
    context = _session_context(checklist)

    assert context["setup_flow"]["checklist"][0]["type"] == "business_profile_confirm"
    assert context["tutor_mode"]["enabled"] is True
    assert context["tutor_mode"]["targets"][0]["id"] == "setup.business_profile.name_input"


def test_build_session_context_honors_explicit_tutor_disable():
    context = build_session_context(
        {
            "business_profile_id": "biz-1",
            "thread_id": "thread-1",
            "ops_domain": "finance",
            "context": {
                "setup_flow": {
                    "status": "draft",
                    "default_ops_domain": "finance",
                    "goal": None,
                    "checklist": [
                        {
                            "type": "business_profile_confirm",
                            "status": "pending",
                            "payload": {"name": "", "industry": ""},
                        }
                    ],
                },
                "tutor_mode": {
                    "enabled": False,
                    "thread_type": "setup_thread",
                    "targets": _tutor_targets(),
                },
            },
        }
    )

    assert context["tutor_mode"]["enabled"] is False


@pytest.mark.asyncio
async def test_run_initial_greeting_sets_tutor_target_for_missing_business_name():
    checklist = [
        {
            "type": "business_profile_confirm",
            "status": "pending",
            "payload": {"name": "", "industry": ""},
        },
        {
            "type": "onboarding_goal_select",
            "status": "pending",
            "payload": {"onboardingGoal": ""},
        },
        {
            "type": "domain_preferences",
            "status": "pending",
            "payload": {"defaultOpsDomain": "finance"},
        },
        {
            "type": "enter_workspace",
            "status": "pending",
            "payload": {"defaultOpsDomain": "finance"},
        },
    ]
    registry = SessionRegistry()
    runtime = AgentRuntime(registry, DummyLlmClient())
    session = VoiceSession(
        session_id="session-1",
        thread_id="thread-1",
        room_name="room-1",
        business_profile_id="biz-1",
        ops_domain="finance",
        task_id=None,
        context_id=None,
        context=_session_context(checklist),
    )
    registry.add(session)

    await runtime.run_initial_greeting(session)

    assert session.tutor is not None
    assert session.tutor.step_key == "business_profile_confirm"
    assert session.tutor.target_id == "setup.business_profile.name_input"
    assert session.last_announced_tutor_step == "business_profile_confirm"
    assert session.transcript[-1].content == "Let's finish setup together. Start by typing the business name."


@pytest.mark.asyncio
async def test_update_context_advances_tutor_step_and_announces_next_step():
    initial_checklist = [
        {
            "type": "business_profile_confirm",
            "status": "pending",
            "payload": {"name": "", "industry": ""},
        },
        {
            "type": "onboarding_goal_select",
            "status": "pending",
            "payload": {"onboardingGoal": ""},
        },
        {
            "type": "domain_preferences",
            "status": "pending",
            "payload": {"defaultOpsDomain": "finance"},
        },
        {
            "type": "enter_workspace",
            "status": "pending",
            "payload": {"defaultOpsDomain": "finance"},
        },
    ]
    updated_checklist = [
        {
            "type": "business_profile_confirm",
            "status": "complete",
            "payload": {"name": "Acme", "industry": "SaaS"},
        },
        {
            "type": "onboarding_goal_select",
            "status": "pending",
            "payload": {"onboardingGoal": ""},
        },
        {
            "type": "domain_preferences",
            "status": "pending",
            "payload": {"defaultOpsDomain": "finance"},
        },
        {
            "type": "enter_workspace",
            "status": "pending",
            "payload": {"defaultOpsDomain": "finance"},
        },
    ]

    registry = SessionRegistry()
    runtime = AgentRuntime(registry, DummyLlmClient())
    session = VoiceSession(
        session_id="session-2",
        thread_id="thread-2",
        room_name="room-2",
        business_profile_id="biz-1",
        ops_domain="finance",
        task_id=None,
        context_id=None,
        context=_session_context(initial_checklist),
    )
    registry.add(session)
    await runtime.run_initial_greeting(session)

    await runtime.update_context(session, _session_context(updated_checklist))

    assert session.tutor is not None
    assert session.tutor.step_key == "onboarding_goal_select"
    assert session.tutor.target_id == "setup.goal.chase_invoices"
    assert session.last_announced_tutor_step == "onboarding_goal_select"
    assert session.phase == "listening"
    assert session.transcript[-1].content == (
        "Next, choose the main goal for this workspace so I can route the first result properly."
    )


@pytest.mark.asyncio
async def test_run_initial_greeting_points_workspace_tutor_to_business_profile_prompt():
    registry = SessionRegistry()
    runtime = AgentRuntime(registry, DummyLlmClient())
    session = VoiceSession(
        session_id="session-3",
        thread_id="thread-3",
        room_name="room-3",
        business_profile_id="biz-1",
        ops_domain="finance",
        task_id=None,
        context_id=None,
        context=_workspace_session_context(metadata={"setup_draft": True}),
    )
    registry.add(session)

    await runtime.run_initial_greeting(session)

    assert session.tutor is not None
    assert session.tutor.step_key == "business_profile_confirm"
    assert session.tutor.target_id == "workspace.prompt.confirm-business-profile"
    assert session.transcript[-1].content == (
        "Let's get you oriented quickly. Start with Confirm business profile and I'll guide the next step from there."
    )


@pytest.mark.asyncio
async def test_run_initial_greeting_points_workspace_tutor_to_integration_prompt_when_no_sources_are_connected():
    registry = SessionRegistry()
    runtime = AgentRuntime(registry, DummyLlmClient())
    session = VoiceSession(
        session_id="session-4",
        thread_id="thread-4",
        room_name="room-4",
        business_profile_id="biz-1",
        ops_domain="finance",
        task_id=None,
        context_id=None,
        context=_workspace_session_context(),
    )
    registry.add(session)

    await runtime.run_initial_greeting(session)

    assert session.tutor is not None
    assert session.tutor.step_key == "integration_connect"
    assert session.tutor.target_id == "workspace.prompt.connect-first-integration"
    assert session.transcript[-1].content == (
        "Next, connect your first integration so this workspace has live data to work with."
    )
