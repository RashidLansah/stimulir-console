from __future__ import annotations

from typing import Any


def derive_tools(context: dict[str, Any]) -> list[str]:
    domain = str(context.get("ops_domain") or "finance")
    integrations = context.get("integrations") or {}
    available: list[str] = ["voice.reply", "voice.artifact.render", "voice.confirmation.request"]

    if domain == "finance":
        available.extend(["finance.tasks.read", "finance.artifacts.render"])
    elif domain == "growth":
        available.extend(["growth.pipeline.read", "growth.signals.read"])
    elif domain == "engineering":
        available.extend(["engineering.context.read", "engineering.workflows.read"])

    attio = integrations.get("attio") or {}
    if attio.get("connected"):
        available.extend(["attio.read", "attio.write"])

    stripe = integrations.get("stripe") or {}
    if stripe.get("connected"):
        available.append("stripe.read")

    return available
