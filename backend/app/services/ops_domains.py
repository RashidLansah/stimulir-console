from __future__ import annotations

from typing import Dict, Optional


DOMAIN_ALIASES: Dict[str, str] = {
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

DOMAIN_LABELS: Dict[str, str] = {
    "finance_ops": "Finance",
    "engineering_ops": "Engineering",
    "growth_ops": "Growth",
    "legal_ops": "Legal",
}

DOMAIN_SYSTEM_PROMPTS: Dict[str, str] = {
    "finance_ops": "You are Stimulir's finance assistant. Focus on accounting, invoices, expenses, reconciliation, and financial reporting.",
    "engineering_ops": "You are Stimulir's engineering assistant. Focus on code reviews, sprint planning, deployments, and technical tasks.",
    "growth_ops": "You are Stimulir's growth assistant. Focus on leads, signals, pipeline, outreach, and market intelligence.",
    "legal_ops": "You are Stimulir's legal assistant. Focus on legal requests, contracts, policies, and compliance tasks.",
}


def normalize_ops_domain(value: Optional[str]) -> Optional[str]:
    raw = str(value or "").strip().lower()
    return DOMAIN_ALIASES.get(raw)
