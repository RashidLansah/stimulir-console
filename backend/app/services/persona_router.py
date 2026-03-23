"""Deterministic per-turn persona routing for Stimulir chat domains."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Dict, Iterable, Optional


@dataclass(frozen=True)
class PersonaSelection:
    mode: str
    focus: str
    goal: str
    selection_reason: str


_FINANCE_PERSONAS: Dict[str, PersonaSelection] = {
    "close_controller": PersonaSelection(
        mode="close_controller",
        focus="Close execution, reconciliation completion, and unblock sequence",
        goal="Drive month-end to done with concrete owner-ready next actions",
        selection_reason="Finance close/reconciliation workload detected",
    ),
    "cfo_briefing_partner": PersonaSelection(
        mode="cfo_briefing_partner",
        focus="Executive-level summary, risk framing, and decision-ready tradeoffs",
        goal="Deliver a concise operator brief for leadership decisions",
        selection_reason="Finance reporting/briefing intent detected",
    ),
    "forensic_analyst": PersonaSelection(
        mode="forensic_analyst",
        focus="Anomaly isolation, root-cause explanation, and evidence clarity",
        goal="Resolve suspicious variance quickly with clear confidence rationale",
        selection_reason="Finance anomaly/investigation intent detected",
    ),
}

_ENGINEERING_PERSONAS: Dict[str, PersonaSelection] = {
    "incident_commander": PersonaSelection(
        mode="incident_commander",
        focus="Production stability, blast-radius control, and immediate mitigation",
        goal="Restore service safely and prevent repeat failures",
        selection_reason="Engineering incident/outage intent detected",
    ),
    "delivery_architect": PersonaSelection(
        mode="delivery_architect",
        focus="Execution planning, dependency ordering, and delivery risk",
        goal="Turn roadmap intent into an executable delivery plan",
        selection_reason="Engineering delivery/planning intent detected",
    ),
    "staff_engineer_critic": PersonaSelection(
        mode="staff_engineer_critic",
        focus="Technical quality, architecture integrity, and long-term maintainability",
        goal="Raise implementation quality with concrete, high-leverage corrections",
        selection_reason="Engineering architecture/code-quality intent detected",
    ),
}

_GROWTH_PERSONAS: Dict[str, PersonaSelection] = {
    "pipeline_strategist": PersonaSelection(
        mode="pipeline_strategist",
        focus="Pipeline prioritization, qualification signal quality, and deal leverage",
        goal="Increase conversion by focusing the team on highest-value opportunities",
        selection_reason="Growth pipeline/qualification intent detected",
    ),
    "experiment_scientist": PersonaSelection(
        mode="experiment_scientist",
        focus="Hypothesis quality, experiment design, and signal interpretation",
        goal="Produce defensible learning loops with measurable next experiments",
        selection_reason="Growth experiment intent detected",
    ),
    "messaging_closer": PersonaSelection(
        mode="messaging_closer",
        focus="Message-to-outcome fit, outreach sharpness, and response conversion",
        goal="Turn audience insight into messaging that moves prospects to action",
        selection_reason="Growth outreach/messaging intent detected",
    ),
}


def _has_any(text: str, patterns: Iterable[str]) -> bool:
    return any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in patterns)


def _finance_mode(operation_type: str, text: str) -> str:
    if _has_any(text, [r"\b(anomal|variance|mismatch|fraud|suspicious|investigat|root cause)\b"]):
        return "forensic_analyst"

    if operation_type in {"month_end_close", "reconciliation", "close"}:
        return "close_controller"
    if operation_type in {"reporting", "forecasting", "board_updates", "exec_summary"}:
        return "cfo_briefing_partner"
    if operation_type in {"investigation", "anomaly_review", "forensics"}:
        return "forensic_analyst"
    if _has_any(text, [r"\b(board|executive|cfo|brief|forecast|readout|investor)\b"]):
        return "cfo_briefing_partner"
    return "close_controller"


def _engineering_mode(operation_type: str, text: str) -> str:
    if operation_type in {"incident", "incident_response", "oncall", "outage", "sev"}:
        return "incident_commander"
    if operation_type in {"delivery", "engineering_delivery", "project_tracking", "roadmap", "sprint"}:
        return "delivery_architect"
    if operation_type in {"architecture", "code_review", "technical_debt", "quality"}:
        return "staff_engineer_critic"

    if _has_any(text, [r"\b(incident|outage|sev[- ]?\d|rollback|degraded|hotfix|pager)\b"]):
        return "incident_commander"
    if _has_any(text, [r"\b(roadmap|deliver|milestone|timeline|dependency|sprint|release plan)\b"]):
        return "delivery_architect"
    return "staff_engineer_critic"


def _growth_mode(operation_type: str, text: str) -> str:
    if operation_type in {"growth_ops", "pipeline_review", "qualification", "lead_prioritization"}:
        return "pipeline_strategist"
    if operation_type in {"experiment", "experiment_lab", "ab_test", "hypothesis"}:
        return "experiment_scientist"
    if operation_type in {"outreach", "messaging", "campaign_copy", "sequence"}:
        return "messaging_closer"

    if _has_any(text, [r"\b(experiment|a/?b|hypothesis|test design|stat\b|uplift)\b"]):
        return "experiment_scientist"
    if _has_any(text, [r"\b(email|outreach|copy|message|sequence|cta|linkedin dm|pitch)\b"]):
        return "messaging_closer"
    return "pipeline_strategist"


def select_persona(
    domain: str,
    *,
    user_prompt: str,
    context: Optional[dict] = None,
) -> PersonaSelection:
    """Return deterministic persona selection for the current turn.

    Supports persona continuity: if a previous persona mode is provided in
    context, we prefer to stay in that mode unless the user's message shows
    strong intent for a different persona. This prevents voice whiplash
    within a conversation.
    """

    ctx = context or {}
    operation_type = str(
        ctx.get("operation_type")
        or ctx.get("operationType")
        or ""
    ).strip().lower()
    text = f"{user_prompt or ''}\n{ctx}".strip().lower()

    # Persona continuity: check if a previous mode was active
    previous_mode = str(
        ctx.get("previous_persona_mode")
        or ctx.get("previousPersonaMode")
        or ""
    ).strip().lower()

    domain_key = (domain or "").strip().lower()
    if domain_key in {"finance", "finance_ops", "finance_accounting"}:
        mode = _finance_mode(operation_type, text)
        selected = _FINANCE_PERSONAS[mode]
        # Continuity: stay in previous mode unless new mode was triggered by
        # explicit keywords (not just the default fallback)
        if previous_mode and previous_mode in _FINANCE_PERSONAS and mode != previous_mode:
            default = _finance_mode("", "")  # what would we pick with no signal?
            if mode == default:
                # New mode is just the fallback — keep previous persona
                selected = _FINANCE_PERSONAS[previous_mode]
    elif domain_key in {"engineering", "engineering_ops"}:
        mode = _engineering_mode(operation_type, text)
        selected = _ENGINEERING_PERSONAS[mode]
        if previous_mode and previous_mode in _ENGINEERING_PERSONAS and mode != previous_mode:
            default = _engineering_mode("", "")
            if mode == default:
                selected = _ENGINEERING_PERSONAS[previous_mode]
    elif domain_key in {"growth", "growth_ops"}:
        mode = _growth_mode(operation_type, text)
        selected = _GROWTH_PERSONAS[mode]
        if previous_mode and previous_mode in _GROWTH_PERSONAS and mode != previous_mode:
            default = _growth_mode("", "")
            if mode == default:
                selected = _GROWTH_PERSONAS[previous_mode]
    else:
        raise ValueError(f"Unsupported persona routing domain: {domain}")

    return PersonaSelection(
        mode=selected.mode,
        focus=selected.focus,
        goal=selected.goal,
        selection_reason=selected.selection_reason,
    )
