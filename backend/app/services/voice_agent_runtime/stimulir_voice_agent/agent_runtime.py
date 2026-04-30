from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any, Literal

from app.services.ops_domains import resolve_ops_workspace_payload

from .artifact_builder import ArtifactBuildRequest, build_domain_artifact
from .llm_client import VoiceRuntimeLlmClient
from .models import (
    ActivityItem,
    ConfirmationRequest,
    TranscriptTurn,
    TutorState,
    VoiceSession,
    new_id,
    utc_now_iso,
)
from .session_registry import SessionRegistry


ResponseKind = Literal["answer", "artifact", "confirmation", "artifact_after_confirmation"]
TutorAction = Literal["idle", "point", "click", "type", "scroll"]


@dataclass
class RuntimePlan:
    activity_label: str
    activity_detail: str
    response_kind: ResponseKind
    artifact_request: dict[str, Any] | None
    confirmation_request: dict[str, Any] | None


@dataclass
class TutorDirective:
    step_key: str
    target_id: str | None
    instruction: str
    spoken_hint: str
    action: TutorAction = "point"
    offset_x: int = 0
    offset_y: int = 0
    spotlight_padding: int = 14


class AgentRuntime:
    def __init__(self, registry: SessionRegistry, llm_client: VoiceRuntimeLlmClient) -> None:
        self.registry = registry
        self.llm_client = llm_client

    def _system_prompt(self, session: VoiceSession) -> str:
        package = session.context.get("stimulir_prompt") or {}
        prompt = str(package.get("system_prompt") or "").strip()
        if prompt:
            return prompt
        return (
            "You are Stimulir running as a live desktop voice operator. "
            "Keep responses direct, grounded in the current business context, and explicit about next actions."
        )

    def _business_name(self, session: VoiceSession) -> str:
        business = session.context.get("business_profile") or {}
        return str(business.get("name") or "this business").strip() or "this business"

    def _task_summary(self, session: VoiceSession) -> str:
        task = session.context.get("task") or {}
        summary = str(task.get("summary") or "").strip()
        if summary:
            return summary
        task_type = str(task.get("task_type") or "").strip()
        status = str(task.get("status") or "").strip()
        return " ".join(part for part in [task_type, status] if part).strip()

    def _tool_list(self, session: VoiceSession) -> list[str]:
        value = session.context.get("tools") or []
        if not isinstance(value, list):
            return []
        return [str(item).strip() for item in value if str(item).strip()]

    def _setup_flow(self, session: VoiceSession) -> dict[str, Any]:
        value = session.context.get("setup_flow") or {}
        return value if isinstance(value, dict) else {}

    def _setup_checklist(self, session: VoiceSession) -> list[dict[str, Any]]:
        checklist = self._setup_flow(session).get("checklist") or []
        return [item for item in checklist if isinstance(item, dict)]

    def _setup_step_map(self, session: VoiceSession) -> dict[str, dict[str, Any]]:
        items: dict[str, dict[str, Any]] = {}
        for entry in self._setup_checklist(session):
            step_type = str(entry.get("type") or "").strip()
            if step_type:
                items[step_type] = entry
        return items

    def _tutor_mode(self, session: VoiceSession) -> dict[str, Any]:
        value = session.context.get("tutor_mode") or {}
        return value if isinstance(value, dict) else {}

    def _tutor_targets(self, session: VoiceSession) -> list[dict[str, Any]]:
        targets = self._tutor_mode(session).get("targets") or []
        return [item for item in targets if isinstance(item, dict)]

    def _tutor_thread_type(self, session: VoiceSession) -> str:
        tutor_mode = self._tutor_mode(session)
        return str(tutor_mode.get("thread_type") or "").strip().lower()

    def _is_tutor_enabled(self, session: VoiceSession) -> bool:
        tutor_mode = self._tutor_mode(session)
        return bool(tutor_mode.get("enabled"))

    def _has_active_integrations(self, session: VoiceSession) -> bool:
        integrations = session.context.get("integrations") or {}
        if isinstance(integrations, dict):
            for value in integrations.values():
                if not isinstance(value, dict):
                    continue
                if bool(value.get("connected")) and bool(value.get("enabled", True)):
                    return True
        return False

    def _profile_is_setup_draft(self, session: VoiceSession) -> bool:
        business_profile = session.context.get("business_profile") or {}
        metadata = business_profile.get("metadata") if isinstance(business_profile, dict) else {}
        if not isinstance(metadata, dict):
            return False
        return metadata.get("setup_draft") is True or metadata.get("onboarding_status") == "draft"

    def _find_tutor_target(
        self,
        session: VoiceSession,
        *,
        step: str,
        kind: str | None = None,
        keywords: tuple[str, ...] = (),
    ) -> str | None:
        normalized_kind = str(kind or "").strip().lower() or None
        lowered_keywords = tuple(keyword.strip().lower() for keyword in keywords if keyword.strip())
        fallback_id: str | None = None
        for target in self._tutor_targets(session):
            target_step = str(target.get("step") or "").strip()
            if target_step != step:
                continue
            target_id = str(target.get("id") or "").strip()
            if not target_id:
                continue
            target_kind = str(target.get("kind") or "").strip().lower() or None
            if normalized_kind and target_kind == normalized_kind and fallback_id is None:
                fallback_id = target_id
            haystack = " ".join(
                [
                    target_id.lower(),
                    str(target.get("label") or "").strip().lower(),
                    str(target.get("action_hint") or "").strip().lower(),
                ]
            )
            if normalized_kind and target_kind != normalized_kind:
                continue
            if lowered_keywords and not all(keyword in haystack for keyword in lowered_keywords):
                continue
            return target_id
        return fallback_id

    def _build_tutor_state(self, directive: TutorDirective | None) -> TutorState | None:
        if directive is None:
            return None
        return TutorState(
            visible=bool(directive.target_id),
            target_id=directive.target_id,
            instruction=directive.instruction,
            action=directive.action,
            offset_x=directive.offset_x,
            offset_y=directive.offset_y,
            spotlight_padding=directive.spotlight_padding,
            step_key=directive.step_key,
        )

    def _resolve_setup_tutor(self, session: VoiceSession) -> TutorDirective | None:
        if not self._is_tutor_enabled(session) or self._tutor_thread_type(session) != "setup_thread":
            return None

        steps = self._setup_step_map(session)
        business_profile = session.context.get("business_profile") or {}

        business_step = steps.get("business_profile_confirm") or {}
        business_status = str(business_step.get("status") or "pending").strip().lower()
        business_payload = business_step.get("payload") if isinstance(business_step.get("payload"), dict) else {}
        business_name = str(
            business_payload.get("name") or business_profile.get("name") or ""
        ).strip()
        business_industry = str(
            business_payload.get("industry") or business_profile.get("industry") or ""
        ).strip()
        if business_status != "complete":
            if not business_name:
                return TutorDirective(
                    step_key="business_profile_confirm",
                    target_id=self._find_tutor_target(
                        session, step="business_profile_confirm", kind="control", keywords=("name",)
                    ),
                    instruction="Type the business name first.",
                    spoken_hint="Let's finish setup together. Start by typing the business name.",
                    action="type",
                )
            if not business_industry:
                return TutorDirective(
                    step_key="business_profile_confirm",
                    target_id=self._find_tutor_target(
                        session, step="business_profile_confirm", kind="control", keywords=("industry",)
                    ),
                    instruction="Add the industry next.",
                    spoken_hint="Good. Add the industry next so the profile is complete.",
                    action="type",
                )
            return TutorDirective(
                step_key="business_profile_confirm",
                target_id=self._find_tutor_target(
                    session, step="business_profile_confirm", kind="control", keywords=("confirm",)
                )
                or self._find_tutor_target(session, step="business_profile_confirm", kind="section"),
                instruction="Confirm the profile to continue.",
                spoken_hint="The profile looks good. Confirm it and we'll move to the next step.",
                action="click",
                offset_x=6,
                offset_y=4,
            )

        goal_step = steps.get("onboarding_goal_select") or {}
        goal_status = str(goal_step.get("status") or "pending").strip().lower()
        goal_payload = goal_step.get("payload") if isinstance(goal_step.get("payload"), dict) else {}
        onboarding_goal = str(goal_payload.get("onboardingGoal") or "").strip().lower()
        if goal_status != "complete":
            goal_target = {
                "chase_invoices": self._find_tutor_target(
                    session, step="onboarding_goal_select", kind="control", keywords=("chase",)
                ),
                "reconcile_books": self._find_tutor_target(
                    session, step="onboarding_goal_select", kind="control", keywords=("reconcile",)
                ),
                "reporting_insights": self._find_tutor_target(
                    session, step="onboarding_goal_select", kind="control", keywords=("reporting",)
                ),
            }.get(onboarding_goal) or self._find_tutor_target(
                session, step="onboarding_goal_select", kind="control"
            )
            return TutorDirective(
                step_key="onboarding_goal_select",
                target_id=goal_target or self._find_tutor_target(
                    session, step="onboarding_goal_select", kind="section"
                ),
                instruction="Pick the main goal for this workspace.",
                spoken_hint="Next, choose the main goal for this workspace so I can route the first result properly.",
                action="click",
            )

        domain_step = steps.get("domain_preferences") or {}
        domain_status = str(domain_step.get("status") or "pending").strip().lower()
        domain_payload = domain_step.get("payload") if isinstance(domain_step.get("payload"), dict) else {}
        default_ops_domain, _ = resolve_ops_workspace_payload(
            domain_payload.get("defaultOpsWorkspace"),
            domain_payload.get("defaultOpsDomain"),
            session.ops_domain,
            default="finance",
        )
        if domain_status != "complete":
            domain_target = self._find_tutor_target(
                session,
                step="domain_preferences",
                kind="control",
                keywords=(default_ops_domain,),
            )
            if domain_target:
                return TutorDirective(
                    step_key="domain_preferences",
                    target_id=domain_target,
                    instruction="Choose the default workspace.",
                    spoken_hint="Now choose the default workspace you want this chat to open into.",
                    action="click",
                )
            return TutorDirective(
                step_key="domain_preferences",
                target_id=self._find_tutor_target(
                    session, step="domain_preferences", kind="control", keywords=("save",)
                )
                or self._find_tutor_target(session, step="domain_preferences", kind="section"),
                instruction="Save the default workspace.",
                spoken_hint="Good. Save the default workspace and we can enter the app.",
                action="click",
                offset_x=6,
                offset_y=4,
            )

        enter_step = steps.get("enter_workspace") or {}
        enter_status = str(enter_step.get("status") or "pending").strip().lower()
        if enter_status != "complete":
            return TutorDirective(
                step_key="enter_workspace",
                target_id=self._find_tutor_target(
                    session, step="enter_workspace", kind="control", keywords=("enter",)
                )
                or self._find_tutor_target(session, step="enter_workspace", kind="section"),
                instruction="Enter the workspace when you're ready.",
                spoken_hint="Setup is ready. Enter the workspace and I'll keep guiding you there.",
                action="click",
                offset_x=8,
                offset_y=6,
            )

        return None

    def _resolve_workspace_tutor(self, session: VoiceSession) -> TutorDirective | None:
        if not self._is_tutor_enabled(session):
            return None

        thread_type = self._tutor_thread_type(session)
        if thread_type not in {"month_workspace", "task_thread", "task_list_thread"}:
            return None

        composer_target = self._find_tutor_target(session, step="composer", kind="control")
        if self._profile_is_setup_draft(session):
            business_profile_target = self._find_tutor_target(
                session,
                step="business_profile_confirm",
                kind="control",
                keywords=("confirm-business-profile",),
            )
            return TutorDirective(
                step_key="business_profile_confirm",
                target_id=business_profile_target or composer_target,
                instruction="Start with the business profile prompt.",
                spoken_hint="Let's get you oriented quickly. Start with Confirm business profile and I'll guide the next step from there.",
                action="click" if business_profile_target else "type",
            )

        if not self._has_active_integrations(session):
            integration_target = self._find_tutor_target(
                session,
                step="integration_connect",
                kind="control",
                keywords=("connect-first-integration",),
            )
            return TutorDirective(
                step_key="integration_connect",
                target_id=integration_target or composer_target,
                instruction="Use the integration prompt to connect your first source.",
                spoken_hint="Next, connect your first integration so this workspace has live data to work with.",
                action="click" if integration_target else "type",
            )

        first_task_target = self._find_tutor_target(
            session,
            step="first_task",
            kind="control",
            keywords=("run-first-task",),
        )
        if first_task_target:
            return TutorDirective(
                step_key="first_task",
                target_id=first_task_target,
                instruction="Use the first-task prompt to run something quickly.",
                spoken_hint="You're ready to run your first task. Use Choose first task and I'll keep guiding you in this workspace.",
                action="click",
            )

        prompt_target = self._find_tutor_target(session, step="prompt_example", kind="control")
        if prompt_target:
            domain_prompts = {
                "finance": "Pick one of these finance prompts and I'll walk you through the result.",
                "growth": "Pick one of these growth prompts and I'll show you how to work the pipeline from here.",
                "engineering": "Pick one of these engineering prompts and I'll guide you through the workflow.",
            }
            return TutorDirective(
                step_key=f"{session.ops_domain}_prompt_example",
                target_id=prompt_target,
                instruction="Start with one of the example prompts.",
                spoken_hint=domain_prompts.get(
                    session.ops_domain,
                    "Start with one of these example prompts and I'll teach you the flow in context.",
                ),
                action="click",
            )

        if composer_target:
            return TutorDirective(
                step_key="composer",
                target_id=composer_target,
                instruction="Ask directly in chat.",
                spoken_hint="You can ask directly in chat and I'll guide the next step from the live workspace context.",
                action="type",
            )

        return None

    def _resolve_tutor_directive(self, session: VoiceSession) -> TutorDirective | None:
        return self._resolve_setup_tutor(session) or self._resolve_workspace_tutor(session)

    def _public_context(self, session: VoiceSession) -> dict[str, Any]:
        return {
            "session_id": session.session_id,
            "thread_id": session.thread_id,
            "ops_domain": session.ops_domain,
            "business_profile": session.context.get("business_profile") or {},
            "task": session.context.get("task") or {},
            "integrations": session.context.get("integrations") or {},
            "setup_flow": self._setup_flow(session),
            "tutor_mode": self._tutor_mode(session),
            "tutor": session.tutor.to_dict() if session.tutor else None,
            "tools": self._tool_list(session),
            "pending_confirmation": (
                session.pending_confirmation.to_dict() if session.pending_confirmation else None
            ),
        }

    def _conversation_blob(self, session: VoiceSession) -> str:
        lines: list[str] = []
        for turn in session.transcript[-8:]:
            text = str(turn.content or "").strip()
            if not text:
                continue
            lines.append(f"{turn.role}: {text}")
        return "\n".join(lines) if lines else "(no transcript yet)"

    def _fallback_greeting(self, session: VoiceSession) -> str:
        tutor_directive = self._resolve_tutor_directive(session)
        if tutor_directive is not None:
            return tutor_directive.spoken_hint
        task_summary = self._task_summary(session)
        tools = self._tool_list(session)
        tool_text = f" I can work with {', '.join(tools[:4])}." if tools else ""
        if task_summary:
            return (
                f"Hi, I'm Stimulir for {self._business_name(session)}. "
                f"I'm live in {session.ops_domain} and already focused on {task_summary}.{tool_text} "
                "Tell me what you want to review next."
            )
        return (
            f"Hi, I'm Stimulir for {self._business_name(session)}. "
            f"Voice mode is live in {session.ops_domain}.{tool_text} "
            "Tell me what you want to move next."
        )

    def _fallback_plan(self, text: str) -> RuntimePlan:
        lowered = text.lower()
        if any(token in lowered for token in ("chart", "dashboard", "artifact", "visual", "summary")):
            return RuntimePlan(
                activity_label="Generating artifact",
                activity_detail="Prepared structured output from the current voice context.",
                response_kind="artifact",
                artifact_request={
                    "title": "Voice artifact",
                    "goal": text,
                    "kind": "summary",
                },
                confirmation_request=None,
            )
        if any(token in lowered for token in ("approve", "send", "publish", "apply", "commit")):
            return RuntimePlan(
                activity_label="Waiting for confirmation",
                activity_detail="Captured a confirmation gate from the voice request.",
                response_kind="confirmation",
                artifact_request=None,
                confirmation_request={
                    "title": "Confirm voice action",
                    "body": text,
                    "approve_label": "Approve",
                    "reject_label": "Reject",
                },
            )
        return RuntimePlan(
            activity_label="Responding",
            activity_detail="Answered directly from the assembled session prompt.",
            response_kind="answer",
            artifact_request=None,
            confirmation_request=None,
        )

    async def refresh_tutor_state(self, session: VoiceSession) -> TutorDirective | None:
        next_directive = self._resolve_tutor_directive(session)
        next_state = self._build_tutor_state(next_directive)
        current_state = session.tutor.to_dict() if session.tutor else None
        if current_state == (next_state.to_dict() if next_state else None):
            return next_directive
        session.tutor = next_state
        await self.publish_snapshot(session)
        return next_directive

    async def _generate_initial_greeting(self, session: VoiceSession) -> str:
        if not self.llm_client.is_configured():
            return self._fallback_greeting(session)
        try:
            return await self.llm_client.complete_text(
                system_prompt=self._system_prompt(session),
                user_prompt="\n".join(
                    [
                        "Produce the first assistant greeting for a live desktop voice session.",
                        "Keep it under 70 words and grounded in the current context.",
                        "Mention the active task if one exists. Do not mention JSON or hidden reasoning.",
                        "<session_context>",
                        json.dumps(self._public_context(session), indent=2, default=str),
                        "</session_context>",
                    ]
                ),
                temperature=0.2,
                max_tokens=220,
            )
        except Exception:
            return self._fallback_greeting(session)

    async def _plan_response(self, session: VoiceSession, text: str) -> RuntimePlan:
        if not self.llm_client.is_configured():
            return self._fallback_plan(text)
        try:
            payload = await self.llm_client.complete_json(
                system_prompt=(
                    "You are the planner for a live desktop voice runtime. "
                    "Choose the next runtime action and return strict JSON only."
                ),
                user_prompt="\n".join(
                    [
                        "Use the assembled Stimulir prompt below as the canonical behavior contract.",
                        "Return JSON with keys:",
                        '{ "activity_label": string, "activity_detail": string, "response_kind": "answer|artifact|confirmation|artifact_after_confirmation", "artifact_request": object|null, "confirmation_request": object|null }',
                        "Use response_kind=artifact when the user asked for a structured output, dashboard, chart, or artifact.",
                        "Use response_kind=confirmation for high-stakes or mutating actions that require user approval.",
                        "Use response_kind=artifact_after_confirmation when you should only generate the artifact after approval.",
                        "<assembled_prompt>",
                        self._system_prompt(session),
                        "</assembled_prompt>",
                        "<session_context>",
                        json.dumps(self._public_context(session), indent=2, default=str),
                        "</session_context>",
                        "<conversation>",
                        self._conversation_blob(session),
                        "</conversation>",
                        f"<latest_user_message>{text}</latest_user_message>",
                    ]
                ),
                temperature=0.1,
                max_tokens=700,
            )
            response_kind = str(payload.get("response_kind") or "answer").strip().lower()
            if response_kind not in {"answer", "artifact", "confirmation", "artifact_after_confirmation"}:
                response_kind = "answer"
            artifact_request = payload.get("artifact_request")
            confirmation_request = payload.get("confirmation_request")
            return RuntimePlan(
                activity_label=str(payload.get("activity_label") or "Responding").strip() or "Responding",
                activity_detail=str(payload.get("activity_detail") or "").strip(),
                response_kind=response_kind,  # type: ignore[arg-type]
                artifact_request=artifact_request if isinstance(artifact_request, dict) else None,
                confirmation_request=confirmation_request if isinstance(confirmation_request, dict) else None,
            )
        except Exception:
            return self._fallback_plan(text)

    async def _compose_response(
        self,
        session: VoiceSession,
        *,
        user_text: str,
        plan: RuntimePlan,
        tool_result: dict[str, Any] | None = None,
        decision: str | None = None,
    ) -> str:
        if not self.llm_client.is_configured():
            if plan.response_kind == "artifact" and tool_result:
                title = str(tool_result.get("title") or "artifact").strip()
                return f"I created {title}. It's attached in this thread and I'm ready for the next step."
            if decision == "approve":
                return "Approved. I've continued the action in this same thread."
            if decision == "reject":
                return "Understood. I've left the action uncommitted and kept the thread intact."
            return "I've updated this live thread with the next step from your request."
        try:
            return await self.llm_client.complete_text(
                system_prompt=self._system_prompt(session),
                user_prompt="\n".join(
                    [
                        "Write the next spoken assistant turn for this live desktop voice session.",
                        "Be concise, direct, and grounded in the current session context.",
                        "If an artifact was generated, mention it once and tell the user it is in this thread.",
                        "If a confirmation is pending, explain what is waiting for approval.",
                        "Do not mention JSON, tools, or hidden reasoning.",
                        f"<decision>{decision or 'none'}</decision>",
                        "<plan>",
                        json.dumps(
                            {
                                "activity_label": plan.activity_label,
                                "activity_detail": plan.activity_detail,
                                "response_kind": plan.response_kind,
                                "artifact_request": plan.artifact_request,
                                "confirmation_request": plan.confirmation_request,
                            },
                            indent=2,
                        ),
                        "</plan>",
                        "<tool_result>",
                        json.dumps(tool_result or {}, indent=2, default=str),
                        "</tool_result>",
                        f"<latest_user_message>{user_text}</latest_user_message>",
                    ]
                ),
                temperature=0.25,
                max_tokens=260,
            )
        except Exception:
            if plan.response_kind == "artifact" and tool_result:
                title = str(tool_result.get("title") or "artifact").strip()
                return f"I created {title}. It's attached in this thread."
            if decision == "approve":
                return "Approved. I've continued the request in this same thread."
            if decision == "reject":
                return "Understood. I've cancelled the pending action and kept the session open."
            return "I've updated this live thread with the next step."

    async def publish_run_started(self, session: VoiceSession) -> None:
        await self.registry.publish(
            session.session_id,
            {
                "type": "RUN_STARTED",
                "data": {
                    "sessionId": session.session_id,
                    "threadId": session.thread_id,
                },
            },
        )

    async def publish_snapshot(self, session: VoiceSession) -> None:
        await self.registry.publish(
            session.session_id,
            {
                "type": "STATE_SNAPSHOT",
                "data": session.to_state_snapshot(),
            },
        )

    async def publish_error(self, session: VoiceSession, message: str) -> None:
        session.phase = "error"
        session.last_error = message
        await self.registry.publish(
            session.session_id,
            {
                "type": "RUN_ERROR",
                "data": {"message": message, "sessionId": session.session_id},
            },
        )
        await self.publish_snapshot(session)

    async def set_phase(self, session: VoiceSession, phase: str) -> None:
        session.phase = phase
        await self.publish_snapshot(session)

    async def _append_activity(self, session: VoiceSession, *, label: str, state: str, detail: str | None) -> None:
        session.activity = [
            *session.activity[-5:],
            ActivityItem(
                id=new_id("activity"),
                label=label,
                state=state,
                detail=detail,
            ),
        ]
        await self.publish_snapshot(session)

    async def add_user_turn(self, session: VoiceSession, text: str, transport: str) -> TranscriptTurn:
        turn = TranscriptTurn(
            id=new_id("turn"),
            role="user",
            transport=transport,
            content=text,
            final=True,
            started_at=utc_now_iso(),
            completed_at=utc_now_iso(),
        )
        session.transcript.append(turn)
        await self.publish_snapshot(session)
        return turn

    async def stream_assistant_turn(
        self,
        session: VoiceSession,
        text: str,
        *,
        artifact_ids: list[str] | None = None,
        confirmation_id: str | None = None,
    ) -> TranscriptTurn:
        artifact_ids = artifact_ids or []
        turn = TranscriptTurn(
            id=new_id("turn"),
            role="assistant",
            transport="voice",
            content="",
            final=False,
            started_at=utc_now_iso(),
            artifact_ids=artifact_ids,
            confirmation_id=confirmation_id,
        )
        session.transcript.append(turn)
        await self.registry.publish(
            session.session_id,
            {
                "type": "TEXT_MESSAGE_START",
                "data": {
                    "id": turn.id,
                    "role": turn.role,
                    "transport": turn.transport,
                    "startedAt": turn.started_at,
                },
            },
        )
        await asyncio.sleep(0)
        turn.content = text
        await self.registry.publish(
            session.session_id,
            {
                "type": "TEXT_MESSAGE_CONTENT",
                "data": {
                    "id": turn.id,
                    "content": text,
                    "transport": turn.transport,
                },
            },
        )
        turn.final = True
        turn.completed_at = utc_now_iso()
        await self.registry.publish(
            session.session_id,
            {
                "type": "TEXT_MESSAGE_END",
                "data": {
                    "id": turn.id,
                    "role": turn.role,
                    "content": turn.content,
                    "completedAt": turn.completed_at,
                    "artifactIds": artifact_ids,
                    "confirmationId": confirmation_id,
                },
            },
        )
        await self.publish_snapshot(session)
        return turn

    async def add_artifact(self, session: VoiceSession, artifact) -> None:
        session.artifacts = [*session.artifacts, artifact]
        await self.publish_snapshot(session)

    async def set_confirmation(
        self,
        session: VoiceSession,
        *,
        title: str,
        body: str,
        approve_label: str = "Approve",
        reject_label: str = "Reject",
        metadata: dict[str, Any] | None = None,
    ) -> ConfirmationRequest:
        confirmation = ConfirmationRequest(
            id=new_id("confirmation"),
            title=title,
            body=body,
            approve_label=approve_label,
            reject_label=reject_label,
            metadata=metadata or {},
        )
        session.pending_confirmation = confirmation
        session.phase = "awaiting_confirmation"
        await self.publish_snapshot(session)
        return confirmation

    async def _execute_artifact_request(
        self,
        session: VoiceSession,
        artifact_request: dict[str, Any] | None,
        fallback_goal: str,
    ) -> dict[str, Any]:
        request = ArtifactBuildRequest(
            title=str((artifact_request or {}).get("title") or "Voice artifact").strip() or "Voice artifact",
            goal=str((artifact_request or {}).get("goal") or fallback_goal).strip() or fallback_goal,
            kind=str((artifact_request or {}).get("kind") or "summary").strip() or "summary",
        )
        artifact = await build_domain_artifact(session, self.llm_client, request)
        await self.add_artifact(session, artifact)
        return {
            "title": artifact.title,
            "artifact_id": artifact.id,
            "mime_type": artifact.mime_type,
        }

    async def run_initial_greeting(self, session: VoiceSession) -> None:
        await self.publish_run_started(session)
        await self._append_activity(
            session,
            label="Voice session boot",
            state="completed",
            detail="Session booted with assembled prompt context and live transcript state.",
        )
        initial_directive = await self.refresh_tutor_state(session)
        await self.set_phase(session, "speaking")
        greeting = initial_directive.spoken_hint if initial_directive is not None else await self._generate_initial_greeting(session)
        await self.stream_assistant_turn(session, greeting)
        if initial_directive is not None:
            session.last_announced_tutor_step = initial_directive.step_key
        await self.set_phase(session, "listening")

    async def update_context(self, session: VoiceSession, context: dict[str, Any]) -> None:
        previous_step = session.tutor.step_key if session.tutor else None
        session.context = context if isinstance(context, dict) else session.context
        next_directive = await self.refresh_tutor_state(session)
        next_step = next_directive.step_key if next_directive else None
        should_announce = (
            next_directive is not None
            and bool(next_step)
            and next_step != previous_step
            and next_step != session.last_announced_tutor_step
            and session.phase == "listening"
            and session.pending_confirmation is None
        )
        if not should_announce:
            return
        await self.set_phase(session, "speaking")
        await self.stream_assistant_turn(session, next_directive.spoken_hint)
        session.last_announced_tutor_step = next_step
        await self.set_phase(session, "listening")

    async def respond_to_message(self, session: VoiceSession, text: str, transport: str = "text") -> None:
        await self.add_user_turn(session, text, transport)
        await self.set_phase(session, "thinking")

        plan = await self._plan_response(session, text)
        await self._append_activity(
            session,
            label=plan.activity_label,
            state="running",
            detail=plan.activity_detail or None,
        )

        artifact_ids: list[str] = []
        confirmation_id: str | None = None
        tool_result: dict[str, Any] | None = None

        if plan.response_kind == "artifact":
            tool_result = await self._execute_artifact_request(session, plan.artifact_request, text)
            artifact_ids = [str(tool_result.get("artifact_id") or "").strip()]
        elif plan.response_kind in {"confirmation", "artifact_after_confirmation"}:
            metadata = dict(plan.confirmation_request or {})
            if plan.response_kind == "artifact_after_confirmation" and plan.artifact_request:
                metadata["deferred_action"] = {
                    "kind": "render_artifact",
                    "artifact_request": plan.artifact_request,
                    "user_text": text,
                }
            confirmation = await self.set_confirmation(
                session,
                title=str((plan.confirmation_request or {}).get("title") or "Confirm action").strip() or "Confirm action",
                body=str((plan.confirmation_request or {}).get("body") or text).strip() or text,
                approve_label=str((plan.confirmation_request or {}).get("approve_label") or "Approve").strip() or "Approve",
                reject_label=str((plan.confirmation_request or {}).get("reject_label") or "Reject").strip() or "Reject",
                metadata=metadata,
            )
            confirmation_id = confirmation.id
            tool_result = {
                "pending_confirmation": confirmation.to_dict(),
            }

        await self.set_phase(session, "speaking")
        response_text = await self._compose_response(
            session,
            user_text=text,
            plan=plan,
            tool_result=tool_result,
        )
        await self.stream_assistant_turn(
            session,
            response_text,
            artifact_ids=[artifact_id for artifact_id in artifact_ids if artifact_id],
            confirmation_id=confirmation_id,
        )

        if session.pending_confirmation:
            await self.set_phase(session, "awaiting_confirmation")
        else:
            await self._append_activity(
                session,
                label=plan.activity_label,
                state="completed",
                detail=plan.activity_detail or None,
            )
            await self.refresh_tutor_state(session)
            await self.set_phase(session, "listening")

    async def apply_confirmation(self, session: VoiceSession, confirmation_id: str, decision: str) -> None:
        pending = session.pending_confirmation
        if pending is None or pending.id != confirmation_id:
            await self.publish_error(session, "Unknown pending confirmation.")
            return

        normalized_decision = str(decision or "").strip().lower()
        if normalized_decision not in {"approve", "reject"}:
            await self.publish_error(session, "Confirmation decision must be approve or reject.")
            return

        await self.add_user_turn(
            session,
            "Approved pending voice action." if normalized_decision == "approve" else "Rejected pending voice action.",
            "text",
        )
        session.pending_confirmation = None
        await self.publish_snapshot(session)
        await self.set_phase(session, "thinking")

        tool_result: dict[str, Any] | None = None
        if normalized_decision == "approve":
            deferred = pending.metadata.get("deferred_action") if isinstance(pending.metadata, dict) else None
            if isinstance(deferred, dict) and deferred.get("kind") == "render_artifact":
                artifact_request = deferred.get("artifact_request")
                user_text = str(deferred.get("user_text") or pending.body).strip() or pending.body
                tool_result = await self._execute_artifact_request(session, artifact_request, user_text)
            else:
                tool_result = {"status": "approved"}
        else:
            tool_result = {"status": "rejected"}

        plan = RuntimePlan(
            activity_label="Confirmation resolved",
            activity_detail=(
                "Approved and continued the deferred action."
                if normalized_decision == "approve"
                else "Cancelled the deferred action."
            ),
            response_kind="answer",
            artifact_request=None,
            confirmation_request=None,
        )
        await self.set_phase(session, "speaking")
        response_text = await self._compose_response(
            session,
            user_text=pending.body,
            plan=plan,
            tool_result=tool_result,
            decision=normalized_decision,
        )
        artifact_ids = []
        if tool_result and isinstance(tool_result.get("artifact_id"), str):
            artifact_ids.append(tool_result["artifact_id"])
        await self.stream_assistant_turn(
            session,
            response_text,
            artifact_ids=artifact_ids,
            confirmation_id=None,
        )
        await self._append_activity(
            session,
            label=plan.activity_label,
            state="completed",
            detail=plan.activity_detail,
        )
        await self.refresh_tutor_state(session)
        await self.set_phase(session, "listening")
