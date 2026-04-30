from __future__ import annotations

from typing import Dict, Optional


OPS_WORKSPACE_ALIASES: Dict[str, str] = {
    "finance": "finance_ops",
    "finance_ops": "finance_ops",
    "finance_accounting": "finance_ops",
    "accounting": "finance_ops",
    "engineering": "engineering_ops",
    "engineering_ops": "engineering_ops",
    "dev": "engineering_ops",
    "growth": "growth_ops",
    "growth_ops": "growth_ops",
    "sales": "growth_ops",
    "legal": "legal_ops",
    "legal_ops": "legal_ops",
}

OPS_WORKSPACE_LABELS: Dict[str, str] = {
    "finance_ops": "Finance",
    "engineering_ops": "Engineering",
    "growth_ops": "Growth",
    "legal_ops": "Legal",
}

OPS_WORKSPACE_SYSTEM_PROMPTS: Dict[str, str] = {
    "finance_ops": "You are Stimulir's finance assistant. Focus on accounting, invoices, expenses, reconciliation, and financial reporting.",
    "engineering_ops": "You are Stimulir's engineering assistant. Focus on code reviews, sprint planning, deployments, and technical tasks.",
    "growth_ops": "You are Stimulir's growth assistant. Focus on leads, signals, pipeline, outreach, and market intelligence.",
    "legal_ops": "You are Stimulir's legal assistant. Focus on legal requests, contracts, policies, and compliance tasks.",
}

DOMAIN_ALIASES = OPS_WORKSPACE_ALIASES
DOMAIN_LABELS = OPS_WORKSPACE_LABELS
DOMAIN_SYSTEM_PROMPTS = OPS_WORKSPACE_SYSTEM_PROMPTS

_OPS_TAG_TO_WORKSPACE: Dict[str, str] = {
    "finance_ops": "finance",
    "engineering_ops": "engineering",
    "growth_ops": "growth",
    "legal_ops": "legal",
}


def normalize_ops_domain(value: Optional[str]) -> Optional[str]:
    raw = str(value or "").strip().lower()
    return OPS_WORKSPACE_ALIASES.get(raw)


def normalize_ops_workspace(value: Optional[str]) -> Optional[str]:
    tag = normalize_ops_domain(value)
    if not tag:
        return None
    return _OPS_TAG_TO_WORKSPACE.get(tag)


def workspace_to_ops_tag(value: Optional[str], *, default: str | None = None) -> Optional[str]:
    return normalize_ops_domain(value) or default


def ops_tag_to_workspace(value: Optional[str], *, default: str | None = None) -> Optional[str]:
    return normalize_ops_workspace(value) or default


def resolve_ops_workspace_payload(*values: Optional[str], default: str | None = "finance") -> tuple[str, str]:
    """Resolve mixed old/new workspace inputs into short workspace and ops tag."""
    for value in values:
        workspace = ops_tag_to_workspace(value)
        if workspace:
            return workspace, workspace_to_ops_tag(workspace, default="finance_ops") or "finance_ops"
    if default is None:
        return "", ""
    workspace = ops_tag_to_workspace(default, default="finance") or "finance"
    return workspace, workspace_to_ops_tag(workspace, default="finance_ops") or "finance_ops"
