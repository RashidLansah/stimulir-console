#!/usr/bin/env python3
"""
hybrie_client.py — thin client for the HybrIE inference endpoint.

THIS IS A SKILL-LEVEL ADAPTER, not the canonical HybrIE SDK. It exists so the
ai-pricing-analysis skill can route its own LLM calls (narrative drafting,
section authoring) through HybrIE's adaptive compute layer — "dogfooding" the
routing decisions the skill is analysing.

Replace the request signatures and endpoint URLs once we read the actual
HybrIE source at /Users/tosi-n/Documents/Dev/ai-engineer/workspace/hybrie.
See docs/INTEGRATION.md for the wire contract assumed here.

Wire-protocol assumptions (TO VERIFY against repo):
  POST {HYBRIE_BASE}/v1/infer
    Body: {
      "task": "narrative_drafting" | "extract" | "classify" | "translate",
      "prompt": "...",
      "context": [...],
      "routing_hint": "auto" | "local" | "cloud_mid" | "cloud_premium",
      "adapter": "pricing-narrative-drafter" | null
    }
    Returns: { "text": "...", "rail_used": "local|cloud_mid|cloud_premium",
               "tokens_in": int, "tokens_out": int, "latency_ms": int }

  GET {HYBRIE_BASE}/v1/rates    (optional)
    Returns the live rate card in the same shape as vendor_rates.json so the
    skill can prefer live rates over baked. Falls back gracefully.

Env vars used:
  HYBRIE_BASE_URL      Base URL of the HybrIE engine. Default http://localhost:8011
  HYBRIE_API_URL       Stimulir's standard HybrIE base URL env var fallback.
  HYBRIE_API_KEY       Bearer token. Optional in local development.
  HYBRIE_DEFAULT_ROUTE Default routing hint. Default "auto".
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
import urllib.error
from typing import Optional


def _resolve_hybrie_base() -> str:
    raw = (
        os.environ.get("HYBRIE_BASE_URL")
        or os.environ.get("HYBRIE_API_URL")
        or "http://localhost:8011"
    )
    return raw.rstrip("/").removesuffix("/v1")


HYBRIE_BASE = _resolve_hybrie_base()
HYBRIE_KEY = os.environ.get("HYBRIE_API_KEY")
HYBRIE_ROUTE = os.environ.get("HYBRIE_DEFAULT_ROUTE", "auto")
HYBRIE_ADAPTER = (
    "pricing-narrative-drafter"  # distilled adapter ID expected on the local rail
)


def _post(path: str, payload: dict, timeout: int = 60) -> dict:
    url = f"{HYBRIE_BASE.rstrip('/')}{path}"
    data = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if HYBRIE_KEY:
        headers["Authorization"] = f"Bearer {HYBRIE_KEY}"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.URLError as e:
        raise HybrIEError(f"POST {url} failed: {e}") from e


def _get(path: str, timeout: int = 30) -> dict:
    url = f"{HYBRIE_BASE.rstrip('/')}{path}"
    headers = {"Accept": "application/json"}
    if HYBRIE_KEY:
        headers["Authorization"] = f"Bearer {HYBRIE_KEY}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.URLError as e:
        raise HybrIEError(f"GET {url} failed: {e}") from e


class HybrIEError(RuntimeError):
    pass


def infer(
    prompt: str,
    task: str = "narrative_drafting",
    context: Optional[list[dict]] = None,
    routing_hint: Optional[str] = None,
    adapter: Optional[str] = HYBRIE_ADAPTER,
) -> dict:
    """Call HybrIE's inference endpoint.

    Returns a dict with text, rail_used, tokens_in, tokens_out, latency_ms.
    Raises HybrIEError if the endpoint is unreachable or returns non-2xx.
    """
    return _post(
        "/v1/infer",
        {
            "task": task,
            "prompt": prompt,
            "context": context or [],
            "routing_hint": routing_hint or HYBRIE_ROUTE,
            "adapter": adapter,
        },
    )


def fetch_live_rates() -> Optional[dict]:
    """Try to fetch live rates from HybrIE's /v1/rates endpoint.

    Returns None on any failure — caller should fall back to baked vendor_rates.json.
    """
    try:
        return _get("/v1/rates", timeout=10)
    except HybrIEError:
        return None


def draft_narrative_sections(workload: dict, rates: dict, computed_rows: list) -> str:
    """High-level convenience: have HybrIE draft the narrative sections.

    Returns a markdown blob containing § Executive Summary, § Recommendations, and a
    sensitivity discussion. Falls back to a deterministic skeleton on HybrIE error.
    """
    prompt = _build_narrative_prompt(workload, rates, computed_rows)
    try:
        resp = infer(prompt, task="narrative_drafting", adapter=HYBRIE_ADAPTER)
        return resp.get("text", "")
    except HybrIEError as e:
        sys.stderr.write(f"[hybrie_client] WARN: narrative drafting failed: {e}\n")
        return _deterministic_skeleton(workload, computed_rows)


def _build_narrative_prompt(workload: dict, rates: dict, rows: list) -> str:
    """Construct the prompt sent to HybrIE for narrative drafting."""
    title = workload.get("title", "")
    audience = workload.get("audience", "internal")
    brief = workload.get("free_text_brief", "")
    rows_str = "\n".join(
        f"- {r['label']}: ${r['cpr']:.4f}/request, ${r['monthly']:,.0f}/mo"
        for r in rows
    )
    return (
        f"You are drafting the executive summary and recommendations sections of an "
        f"AI cost analysis. Audience: {audience}. Workload title: {title}.\n\n"
        f"Computed cost stack:\n{rows_str}\n\n"
        f"Free-text brief from user:\n{brief}\n\n"
        f"Produce markdown with two H2 sections: '## Executive summary' and '## Recommendations'. "
        f"Keep it tight (under 400 words total). Cite specific dollar figures. "
        f"Be explicit about which rail is the recommended default and why. "
        f"If HybrIE is enabled in the workload, position adaptive routing as the steady-state recommendation. "
        f"Do not invent vendor prices — only use the figures provided."
    )


def _deterministic_skeleton(workload: dict, rows: list) -> str:
    rows_sorted = sorted(rows, key=lambda r: r["cpr"])
    cheapest = rows_sorted[0] if rows_sorted else None
    if not cheapest:
        return "## Executive summary\n_HybrIE narrative drafting unavailable; no cost rows computed._\n"
    return (
        "## Executive summary\n"
        f"At expected volume, the cheapest competent rail is **{cheapest['label']}** at "
        f"${cheapest['cpr']:.4f}/request (${cheapest['monthly']:,.0f}/mo). "
        f"HybrIE narrative drafting was unavailable — this skeleton is a fallback.\n\n"
        "## Recommendations\n"
        f"- Default rail: **{cheapest['label']}**.\n"
        "- Reserve premium rails for the hardest 10% of requests.\n"
        "- Re-run with HybrIE drafting available to enrich this section.\n"
    )


if __name__ == "__main__":
    # Smoke test
    print(f"HYBRIE_BASE_URL = {HYBRIE_BASE}")
    try:
        rates = fetch_live_rates()
        if rates is None:
            print("  [no live rates endpoint — will use baked vendor_rates.json]")
        else:
            print(f"  [live rates fetched: {len(rates.get('rails', {}))} rails]")
    except Exception as e:
        print(f"  [error: {e}]")
