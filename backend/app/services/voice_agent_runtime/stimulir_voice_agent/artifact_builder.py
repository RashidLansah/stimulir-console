from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from .llm_client import VoiceRuntimeLlmClient
from .models import ArtifactEnvelope, VoiceSession, new_id, utc_now_iso


@dataclass(frozen=True)
class ArtifactBuildRequest:
    title: str
    goal: str
    kind: str = "summary"


def mime_type_for_domain(domain: str) -> str:
    if domain == "growth":
        return "application/vnd.stimulir.growth+json;v=1"
    if domain == "engineering":
        return "application/vnd.stimulir.engineering+json;v=1"
    return "application/vnd.stimulir.finance+json;v=1"


def _business_name(session: VoiceSession) -> str:
    business = session.context.get("business_profile") or {}
    value = str(business.get("name") or "").strip()
    return value or "this business"


def _task_summary(session: VoiceSession) -> str:
    task = session.context.get("task") or {}
    value = str(task.get("summary") or "").strip()
    if value:
        return value
    task_type = str(task.get("task_type") or "").strip()
    status = str(task.get("status") or "").strip()
    return " ".join(part for part in [task_type, status] if part).strip()


def _connected_integrations(session: VoiceSession) -> list[str]:
    integrations = session.context.get("integrations") or {}
    if not isinstance(integrations, dict):
        return []
    return [
        str(name).strip()
        for name, details in integrations.items()
        if isinstance(details, dict) and details.get("connected")
    ]


def _finance_fallback_payload(session: VoiceSession, request: ArtifactBuildRequest) -> dict[str, Any]:
    task_summary = _task_summary(session)
    integrations = _connected_integrations(session)
    timeline_items = [
        {
            "label": "Voice request",
            "detail": request.goal,
            "timestamp": "now",
        },
        {
            "label": "Business in scope",
            "detail": _business_name(session),
            "timestamp": "session",
        },
    ]
    if task_summary:
        timeline_items.append(
            {
                "label": "Active task",
                "detail": task_summary,
                "timestamp": "context",
            }
        )
    if integrations:
        timeline_items.append(
            {
                "label": "Connected systems",
                "detail": ", ".join(sorted(integrations)),
                "timestamp": "context",
            }
        )

    return {
        "intent": request.goal,
        "artifacts": [
            {
                "kind": "action_result",
                "id": "voice-runtime-context",
                "status": "completed",
                "label": request.title,
                "target": _business_name(session),
                "detail": request.goal,
            },
            {
                "kind": "timeline",
                "id": "voice-runtime-timeline",
                "title": f"{request.title} context",
                "items": timeline_items,
            },
        ],
        "generatedAt": utc_now_iso(),
    }


def _generic_fallback_payload(session: VoiceSession, request: ArtifactBuildRequest) -> dict[str, Any]:
    return {
        "title": request.title,
        "goal": request.goal,
        "domain": session.ops_domain,
        "business": _business_name(session),
        "task": _task_summary(session) or None,
        "integrations": sorted(_connected_integrations(session)),
        "generatedAt": utc_now_iso(),
        "kind": request.kind,
    }


def _artifact_generation_prompt(session: VoiceSession, request: ArtifactBuildRequest) -> str:
    task_summary = _task_summary(session)
    system_prompt = str((session.context.get("stimulir_prompt") or {}).get("system_prompt") or "").strip()
    context_blob = json.dumps(
        {
            "ops_domain": session.ops_domain,
            "business_profile": session.context.get("business_profile") or {},
            "task": session.context.get("task") or {},
            "integrations": session.context.get("integrations") or {},
        },
        indent=2,
        default=str,
    )

    if session.ops_domain == "finance":
        return "\n".join(
            [
                "Generate a finance artifact payload the Stimulir desktop app can render.",
                "Return JSON only.",
                "Supported schema:",
                '{ "intent": string, "artifacts": [',
                '  { "kind": "kpi", "id": string, "label": string, "value": string, "trend": "up|down|flat", "delta": string, "footnote": string },',
                '  { "kind": "chart", "id": string, "title": string, "subtitle": string, "chartType": "line|bar", "xKey": string, "series": [{ "key": string, "label": string, "color": string }], "data": [object] },',
                '  { "kind": "timeline", "id": string, "title": string, "items": [{ "label": string, "detail": string, "timestamp": string }] },',
                '  { "kind": "action_result", "id": string, "status": "completed", "label": string, "target": string, "detail": string }',
                "] }",
                "Use 1 to 3 artifact entries only.",
                "Do not invent live revenue figures unless they are present in context.",
                "When hard numbers are unavailable, prefer progress, counts, sequencing, or readiness indicators.",
                f"Requested artifact title: {request.title}",
                f"Requested goal: {request.goal}",
                f"Artifact kind hint: {request.kind}",
                f"Active task summary: {task_summary or 'none'}",
                "<assembled_prompt>",
                system_prompt or "(missing)",
                "</assembled_prompt>",
                "<session_context>",
                context_blob,
                "</session_context>",
            ]
        )

    return "\n".join(
        [
            "Generate a JSON payload for a Stimulir desktop artifact.",
            "Return JSON only.",
            "Schema:",
            '{ "title": string, "summary": string, "sections": [{ "label": string, "value": string }], "next_steps": [string] }',
            "Keep the payload concise and grounded in the supplied session context.",
            f"Requested artifact title: {request.title}",
            f"Requested goal: {request.goal}",
            f"Artifact kind hint: {request.kind}",
            f"Active task summary: {task_summary or 'none'}",
            "<assembled_prompt>",
            system_prompt or "(missing)",
            "</assembled_prompt>",
            "<session_context>",
            context_blob,
            "</session_context>",
        ]
    )


def _normalize_payload(session: VoiceSession, payload: Any, request: ArtifactBuildRequest) -> dict[str, Any]:
    if isinstance(payload, dict) and payload:
        return payload
    if session.ops_domain == "finance":
        return _finance_fallback_payload(session, request)
    return _generic_fallback_payload(session, request)


async def build_domain_artifact(
    session: VoiceSession,
    llm_client: VoiceRuntimeLlmClient,
    request: ArtifactBuildRequest,
) -> ArtifactEnvelope:
    payload: dict[str, Any]
    if llm_client.is_configured():
        try:
            payload = _normalize_payload(
                session,
                await llm_client.complete_json(
                    system_prompt="You generate compact, schema-valid JSON artifacts for a live desktop voice session.",
                    user_prompt=_artifact_generation_prompt(session, request),
                    temperature=0.15,
                    max_tokens=2200,
                ),
                request,
            )
        except Exception:
            payload = (
                _finance_fallback_payload(session, request)
                if session.ops_domain == "finance"
                else _generic_fallback_payload(session, request)
            )
    else:
        payload = (
            _finance_fallback_payload(session, request)
            if session.ops_domain == "finance"
            else _generic_fallback_payload(session, request)
        )

    return ArtifactEnvelope(
        id=new_id("artifact"),
        mime_type=mime_type_for_domain(session.ops_domain),
        title=request.title.strip() or "Generated artifact",
        version=1,
        payload=payload,
    )
