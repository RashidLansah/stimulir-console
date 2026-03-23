from __future__ import annotations

from typing import Any

from app.services.prompt_assembly import render_xml_evidence_sections


def build_provider_evidence_bundle(
    *,
    connected_tag: str,
    connected_value: str | None = None,
    lifecycle_summary: str | None = None,
    authoritative_connection_status: str | None = None,
    snapshot_tag: str | None = None,
    snapshot_value: str | None = None,
    snapshot_attrs: dict[str, Any] | None = None,
    snapshot_status_tag: str | None = None,
    snapshot_status_value: str | None = None,
) -> dict[str, Any]:
    sections: dict[str, Any] = {}
    if connected_value:
      sections[connected_tag] = connected_value
    if lifecycle_summary:
      sections["integration_lifecycle_summary"] = lifecycle_summary
    if authoritative_connection_status:
      sections["authoritative_connection_status"] = authoritative_connection_status
    if snapshot_value and snapshot_tag:
      sections[snapshot_tag] = (snapshot_value, snapshot_attrs or {})
    elif snapshot_status_value and snapshot_status_tag:
      sections[snapshot_status_tag] = snapshot_status_value
    return sections


def append_evidence_to_prompt(base_prompt: str, *sections: dict[str, Any], augmentation: str | None = None, trailing: str | None = None) -> str:
    merged: dict[str, Any] = {}
    for section in sections:
        merged.update({k: v for k, v in section.items() if v is not None})
    parts = [base_prompt]
    evidence_xml = render_xml_evidence_sections(merged)
    if evidence_xml:
        parts.append(evidence_xml)
    if augmentation and augmentation.strip():
        parts.append(augmentation)
    if trailing and trailing.strip():
        parts.append(trailing)
    return "\n\n".join(part for part in parts if part and part.strip())
