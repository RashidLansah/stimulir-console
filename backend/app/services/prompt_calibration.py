"""Helpers for persona/user calibration variables in prompt assembly."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional


_UNSPECIFIED = "unspecified"


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    return text


def _iter_metadata_maps(ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    maps: List[Dict[str, Any]] = []
    for key in (
        "business_metadata",
        "businessMetadata",
        "profile_metadata",
        "profileMetadata",
        "business_profile",
        "businessProfile",
        "profile",
    ):
        raw = ctx.get(key)
        if isinstance(raw, dict):
            maps.append(raw)
            nested = raw.get("metadata")
            if isinstance(nested, dict):
                maps.append(nested)
    return maps


def _pick_first(mapping: Dict[str, Any], keys: Iterable[str]) -> str:
    for key in keys:
        value = _clean_text(mapping.get(key))
        if value:
            return value
    return ""


def _pick_from_any(ctx: Dict[str, Any], meta_maps: List[Dict[str, Any]], keys: Iterable[str]) -> str:
    value = _pick_first(ctx, keys)
    if value:
        return value
    for meta in meta_maps:
        value = _pick_first(meta, keys)
        if value:
            return value
    return ""


def _canonical_domain(domain: str) -> str:
    value = (domain or "").strip().lower()
    if value in {"finance", "finance_accounting", "finance_ops"}:
        return "finance_ops"
    if value in {"engineering", "engineering_ops"}:
        return "engineering_ops"
    if value in {"growth", "growth_ops"}:
        return "growth"
    if value in {"legal", "legal_ops"}:
        return "legal_ops"
    return "finance_ops"


def _default_primary_objective(domain: str, operation_type: str) -> str:
    operation = (operation_type or "").strip().lower()
    mapping = {
        "finance_ops": {
            "month_end_close": "Close books accurately and on schedule.",
            "reporting": "Deliver decision-ready reporting with clear confidence signals.",
            "forecasting": "Improve forecast reliability and cash visibility.",
            "board_updates": "Prepare board updates with clear risk and action priorities.",
        },
        "engineering_ops": {
            "engineering_delivery": "Ship planned work with predictable quality and velocity.",
            "project_tracking": "Surface blockers early and keep delivery commitments on track.",
            "incident_review": "Stabilize operations and prevent recurrence on critical paths.",
        },
        "growth": {
            "growth_ops": "Prioritize highest-leverage signals and move pipeline forward.",
            "pipeline_review": "Rank pipeline opportunities by upside and execution confidence.",
            "experiment_review": "Convert experiment learnings into immediate growth actions.",
        },
        "legal_ops": {
            "corpsec": "Keep statutory records and filings accurate, timely, and confirmation-gated.",
            "companies_house": "Prepare Companies House filing work with evidence and user confirmation before submit.",
            "contract_review": "Route contract work with clear facts, deadlines, and review boundaries.",
        },
    }
    defaults = mapping.get(domain, {})
    return defaults.get(operation) or {
        "finance_ops": "Protect close quality while maintaining execution speed.",
        "engineering_ops": "Drive reliable execution with clear ownership and sequencing.",
        "growth": "Increase qualified pipeline through focused, data-backed actions.",
        "legal_ops": "Keep legal operations in good standing with clear confirmation gates.",
    }.get(domain, "Drive clear operator decisions from current context.")


def _default_urgency_window(domain: str, operation_type: str) -> str:
    operation = (operation_type or "").strip().lower()
    mapping = {
        "finance_ops": {
            "month_end_close": "This close cycle.",
            "reporting": "Before the next reporting deadline.",
            "forecasting": "Before the next forecast checkpoint.",
            "board_updates": "Before the upcoming board review.",
        },
        "engineering_ops": {
            "engineering_delivery": "This sprint window.",
            "project_tracking": "Current delivery cycle.",
            "incident_review": "Immediate stabilization window.",
        },
        "growth": {
            "growth_ops": "This pipeline cycle.",
            "pipeline_review": "Next outreach and qualification window.",
            "experiment_review": "Current experiment cycle.",
        },
        "legal_ops": {
            "corpsec": "Before the relevant statutory deadline.",
            "companies_house": "Before the Companies House filing deadline.",
            "contract_review": "Before the next legal decision checkpoint.",
        },
    }
    defaults = mapping.get(domain, {})
    return defaults.get(operation) or {
        "finance_ops": "Current operating cycle.",
        "engineering_ops": "Current delivery cycle.",
        "growth": "Current demand cycle.",
        "legal_ops": "Current governance cycle.",
    }.get(domain, "Current operating cycle.")


def _domain_defaults(domain: str) -> Dict[str, str]:
    return {
        "finance_ops": {
            "operator_role": "Finance operator",
            "risk_tolerance": "Low tolerance for unreconciled financial risk.",
            "decision_style": "Evidence-led and risk-aware.",
            "response_rhythm": "Business stake -> evidence -> recommendation.",
        },
        "engineering_ops": {
            "operator_role": "Engineering operator",
            "risk_tolerance": "Balanced risk with bias toward reliability.",
            "decision_style": "Tradeoff-driven and execution-focused.",
            "response_rhythm": "Decision -> evidence -> next execution move.",
        },
        "growth": {
            "operator_role": "Growth operator",
            "risk_tolerance": "Moderate risk with fast learning loops.",
            "decision_style": "Experiment-led and outcome-focused.",
            "response_rhythm": "Opportunity -> signal -> action.",
        },
        "legal_ops": {
            "operator_role": "Legal operations coordinator",
            "risk_tolerance": "Low tolerance for inaccurate filings or missing authority.",
            "decision_style": "Evidence-led with explicit confirmation gates.",
            "response_rhythm": "Filing posture -> required facts -> confirmation-gated next step.",
        },
    }.get(domain, {})


def _value_or_unspecified(value: str) -> str:
    cleaned = _clean_text(value)
    return cleaned or _UNSPECIFIED


def build_prompt_calibration_variables(
    domain: str,
    context: Optional[Dict[str, Any]] = None,
    *,
    profile_name: Optional[str] = None,
    profile_industry: Optional[str] = None,
) -> Dict[str, str]:
    """Build optional calibration variables for the `stimulir_user_calibration` block."""
    ctx = context or {}
    canonical_domain = _canonical_domain(domain)
    meta_maps = _iter_metadata_maps(ctx)
    op_type = _pick_from_any(ctx, meta_maps, ("operation_type", "operationType"))
    defaults = _domain_defaults(canonical_domain)

    company_name = _clean_text(profile_name) or _pick_from_any(
        ctx,
        meta_maps,
        ("business_profile_name", "businessProfileName", "company_name", "companyName", "company"),
    )
    industry = _clean_text(profile_industry) or _pick_from_any(
        ctx,
        meta_maps,
        ("business_industry", "businessIndustry", "industry"),
    )

    primary_objective = _pick_from_any(
        ctx,
        meta_maps,
        ("primary_objective", "primaryObjective", "objective", "goal", "top_priority", "topPriority"),
    )
    if not primary_objective:
        primary_objective = _default_primary_objective(canonical_domain, op_type)

    urgency_window = _pick_from_any(
        ctx,
        meta_maps,
        ("urgency_window", "urgencyWindow", "timeline", "time_horizon", "timeHorizon"),
    )
    if not urgency_window:
        urgency_window = _default_urgency_window(canonical_domain, op_type)

    operator_role = _pick_from_any(
        ctx,
        meta_maps,
        ("operator_role", "operatorRole", "user_role", "userRole", "audience", "persona"),
    ) or defaults.get("operator_role", "")

    risk_tolerance = _pick_from_any(
        ctx,
        meta_maps,
        ("risk_tolerance", "riskTolerance", "risk_appetite", "riskAppetite"),
    ) or defaults.get("risk_tolerance", "")

    decision_style = _pick_from_any(
        ctx,
        meta_maps,
        ("decision_style", "decisionStyle"),
    ) or defaults.get("decision_style", "")

    response_rhythm = _pick_from_any(
        ctx,
        meta_maps,
        ("response_rhythm", "responseRhythm"),
    ) or defaults.get("response_rhythm", "")

    operating_stage = _pick_from_any(
        ctx,
        meta_maps,
        ("operating_stage", "operatingStage", "business_stage", "businessStage", "stage", "lifecycle_stage"),
    )

    return {
        "workspace_domain": canonical_domain,
        "company_name": _value_or_unspecified(company_name),
        "industry": _value_or_unspecified(industry),
        "operating_stage": _value_or_unspecified(operating_stage),
        "operator_role": _value_or_unspecified(operator_role),
        "primary_objective": _value_or_unspecified(primary_objective),
        "risk_tolerance": _value_or_unspecified(risk_tolerance),
        "decision_style": _value_or_unspecified(decision_style),
        "urgency_window": _value_or_unspecified(urgency_window),
        "response_rhythm": _value_or_unspecified(response_rhythm),
    }


def build_behavioral_prompt_variables(
    context: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    ctx = context or {}

    def _pick(*keys: str) -> str:
        for key in keys:
            value = _clean_text(ctx.get(key))
            if value:
                return value
        return ""

    surface_mode = (_pick("surface_mode", "surfaceMode", "mode_context", "modeContext") or "chat").lower()
    if surface_mode not in {"chat", "govern", "ext_app", "setup"}:
        if "govern" in surface_mode:
            surface_mode = "govern"
        elif "setup" in surface_mode:
            surface_mode = "setup"
        elif "ext" in surface_mode:
            surface_mode = "ext_app"
        else:
            surface_mode = "chat"

    pending_workflow_count_raw = _pick("pending_workflow_count", "pendingWorkflowCount", "active_workflow_count", "activeWorkflowCount")
    try:
        pending_workflow_count = max(0, int(pending_workflow_count_raw or "0"))
    except Exception:
        pending_workflow_count = 0

    workflow_state = _pick("workflow_state", "workflowState")
    if not workflow_state:
        operation_type = _pick("operation_type", "operationType").lower()
        if pending_workflow_count > 0:
            workflow_state = "workflow_active"
        elif any(token in operation_type for token in ("incident", "outage", "close", "month_end")):
            workflow_state = "urgent"
        else:
            workflow_state = "steady"

    operator_sophistication = _pick("operator_sophistication", "operatorSophistication") or "experienced operator"
    previous_persona_mode = _pick("previous_persona_mode", "previousPersonaMode", "last_persona_mode", "lastPersonaMode") or "none"
    active_workflow_summary = _pick("active_workflow_summary", "activeWorkflowSummary") or "none"
    pending_ext_app_types = _pick("pending_ext_app_types", "pendingExtAppTypes") or "none"

    return {
        "surface_mode": surface_mode,
        "workflow_state": workflow_state,
        "operator_sophistication": operator_sophistication,
        "previous_persona_mode": previous_persona_mode,
        "active_workflow_summary": active_workflow_summary,
        "pending_workflow_count": str(pending_workflow_count),
        "pending_ext_app_types": pending_ext_app_types,
    }
