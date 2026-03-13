from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any, Literal

from .artifact_builder import ArtifactBuildRequest, build_domain_artifact
from .llm_client import VoiceRuntimeLlmClient
from .models import (
    ActivityItem,
    ConfirmationRequest,
    TranscriptTurn,
    VoiceSession,
    new_id,
    utc_now_iso,
)
from .session_registry import SessionRegistry


ResponseKind = Literal["answer", "artifact", "confirmation", "artifact_after_confirmation"]


@dataclass
class RuntimePlan:
    activity_label: str
    activity_detail: str
    response_kind: ResponseKind
    artifact_request: dict[str, Any] | None
    confirmation_request: dict[str, Any] | None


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

    def _public_context(self, session: VoiceSession) -> dict[str, Any]:
        return {
            "session_id": session.session_id,
            "thread_id": session.thread_id,
            "ops_domain": session.ops_domain,
            "business_profile": session.context.get("business_profile") or {},
            "task": session.context.get("task") or {},
            "integrations": session.context.get("integrations") or {},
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
        task_summary = self._task_summary(session)
        tools = self._tool_list(session)
        tool_text = f" I can work with {', '.join(tools[:4])}." if tools else ""
        if task_summary:
            return (
                f"Hi, I’m Stimulir for {self._business_name(session)}. "
                f"I’m live in {session.ops_domain} and already focused on {task_summary}.{tool_text} "
                "Tell me what you want to review next."
            )
        return (
            f"Hi, I’m Stimulir for {self._business_name(session)}. "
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
                return f"I created {title}. It’s attached in this thread and I’m ready for the next step."
            if decision == "approve":
                return "Approved. I’ve continued the action in this same thread."
            if decision == "reject":
                return "Understood. I’ve left the action uncommitted and kept the thread intact."
            return "I’ve updated this live thread with the next step from your request."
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
                return f"I created {title}. It’s attached in this thread."
            if decision == "approve":
                return "Approved. I’ve continued the request in this same thread."
            if decision == "reject":
                return "Understood. I’ve cancelled the pending action and kept the session open."
            return "I’ve updated this live thread with the next step."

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
        await self.set_phase(session, "speaking")
        greeting = await self._generate_initial_greeting(session)
        await self.stream_assistant_turn(session, greeting)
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
        await self.set_phase(session, "listening")
