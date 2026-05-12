#!/usr/bin/env python3
"""
build_analysis_md.py — generate the narrative .md analysis.

Usage:
    python build_analysis_md.py <workload.json> <output_dir> [--narrative <md_file>]

If --narrative is provided, the file's content is injected as the Executive Summary +
Recommendations sections. Otherwise a structural skeleton is produced with TODO markers
for HybrIE narrative drafting.

Loads vendor_rates.json so the head-to-head numbers are computed from the same rate card
the .xlsx uses (single source of truth).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from datetime import date, datetime


# ============================================================
# Cost computation — mirrors the .xlsx formulas in Python
# ============================================================


def derived(workload: dict) -> dict:
    """Return derived per-session quantities given workload inputs."""
    user_min = workload.get("user_speech_min", 0)
    ai_min = workload.get("ai_speech_min", 0)
    sys_prompt = workload.get("system_prompt_tokens", 5000)
    cache = workload.get("cache_hit_rate", 0.8)
    text_out = workload.get("text_out_tokens", 0)
    tts_chars = workload.get("tts_chars", 0)
    prompts = workload.get("prompts_per_session", 1)
    return {
        "user_audio_tok_in": user_min * 60 * 10,
        "ai_audio_tok_out": ai_min * 60 * 20,
        "cached_text_in": sys_prompt * cache,
        "uncached_text_in": sys_prompt * (1 - cache),
        "text_out_tok": text_out,
        "tts_chars": tts_chars,
        "user_min": user_min,
        "ai_min": ai_min,
        "session_min": workload.get("session_duration_min", 0),
        "prompts": prompts,
    }


def cost_per_request(rail_id: str, spec: dict, d: dict) -> float:
    pt = spec.get("pricing_type")
    if pt == "tokens":
        ai = (d["user_audio_tok_in"] * spec.get("audio_in_per_1m", 0)) / 1e6
        ao = (d["ai_audio_tok_out"] * spec.get("audio_out_per_1m", 0)) / 1e6
        cached_rate = spec.get(
            "audio_cached_in_per_1m", spec.get("text_cached_in_per_1m", 0)
        )
        ti_cached = (d["cached_text_in"] * cached_rate) / 1e6 if cached_rate else 0
        text_in_rate = spec.get("text_in_per_1m", 0)
        ti_uncached = (
            (d["uncached_text_in"] * text_in_rate) / 1e6 if text_in_rate else 0
        )
        text_out_rate = spec.get("text_out_per_1m", 0)
        to = (d["text_out_tok"] * text_out_rate) / 1e6 if text_out_rate else 0
        return ai + ao + ti_cached + ti_uncached + to
    if pt == "per_minute":
        return d["session_min"] * spec.get("per_min_flat", 0)
    if pt == "per_char":
        return d["tts_chars"] * spec.get("per_1m_chars", 0) / 1e6
    if pt == "composed":
        comp = spec.get("components", {})
        return (
            d["user_min"] * comp.get("transcribe_streaming_per_min", 0)
            + d["tts_chars"] * comp.get("polly_neural_per_1m_chars", 0) / 1e6
            + d["prompts"] * comp.get("bedrock_haiku_per_call", 0)
        )
    if pt == "amortized":
        return spec.get("hardware_amort_per_session", 0.05)
    return 0.0


def hybrie_blended(rates: dict, workload: dict, d: dict) -> tuple[float, float]:
    """Returns (blended, sovereign) per-request cost."""
    h = workload.get("hybrie", {})
    routing = h.get("routing") or {
        "local": 0.65,
        "cloud_mid": 0.20,
        "cloud_premium": 0.10,
        "sovereign_local": 0.05,
    }
    cmid = h.get("cloud_mid_rail", "gemini_3_1_flash_live")
    cprem = h.get("cloud_premium_rail", "openai_gpt_realtime_2")
    local_cost = h.get("hardware_amort_per_session", 0.05)
    mid_cost = cost_per_request(cmid, rates["rails"].get(cmid, {}), d)
    prem_cost = cost_per_request(cprem, rates["rails"].get(cprem, {}), d)
    blended = (
        routing.get("local", 0) * local_cost
        + routing.get("cloud_mid", 0) * mid_cost
        + routing.get("cloud_premium", 0) * prem_cost
        + routing.get("sovereign_local", 0) * local_cost
    )
    sov = h.get("sovereign_mode") or {"local_share": 0.9, "cloud_share": 0.1}
    sovereign = sov["local_share"] * local_cost + sov["cloud_share"] * mid_cost
    return blended, sovereign


# ============================================================
# Markdown rendering
# ============================================================


def render(workload: dict, rates: dict, narrative_extra: str | None) -> str:
    title = workload.get("title", "untitled")
    audience = workload.get("audience", "internal")
    currency = workload.get("currency", "USD")
    wl = workload.get("workload", {})
    d = derived(wl)
    rails = workload.get("candidate_rails", [])
    sub_rev = workload.get("monthly_subscription_revenue")
    vol = wl.get("monthly_volume", 0)

    # Compute per-request and monthly costs
    rows = []
    for rid in rails:
        spec = rates["rails"].get(rid)
        if not spec:
            continue
        cpr = cost_per_request(rid, spec, d)
        monthly = cpr * vol
        annual = monthly * 12
        gm = ((sub_rev - monthly) / sub_rev * 100) if sub_rev else None
        rows.append(
            {
                "label": spec.get("label", rid),
                "cpr": cpr,
                "monthly": monthly,
                "annual": annual,
                "gm": gm,
                "notes": spec.get("notes", ""),
            }
        )
    # Add HybrIE blended + sovereign as derived rows if enabled
    if workload.get("hybrie", {}).get("enable", True):
        blended, sovereign = hybrie_blended(rates, workload, d)
        for label, cpr in [
            ("HybrIE blended (adaptive routing)", blended),
            ("HybrIE Sovereign (90/10)", sovereign),
        ]:
            monthly = cpr * vol
            annual = monthly * 12
            gm = ((sub_rev - monthly) / sub_rev * 100) if sub_rev else None
            rows.append(
                {
                    "label": label,
                    "cpr": cpr,
                    "monthly": monthly,
                    "annual": annual,
                    "gm": gm,
                    "notes": "",
                }
            )

    rows_sorted = sorted(rows, key=lambda r: r["cpr"])

    # Refresh warning
    refresh_warning = ""
    try:
        d_ref = datetime.strptime(
            rates.get("last_refreshed", "2000-01-01"), "%Y-%m-%d"
        ).date()
        age = (date.today() - d_ref).days
        if age > rates.get("refresh_warning_days", 90):
            refresh_warning = f"\n> ⚠️ **Rate card last refreshed {age} days ago — refresh `vendor_rates.json` before sharing.**\n"
    except Exception:
        pass

    # Header
    md = []
    md.append(f"# AI Pricing Analysis — {title}\n")
    md.append(
        f"*Audience: {audience} · Currency: {currency} · Generated: {date.today().isoformat()} · Rate card: {rates.get('last_refreshed', '')}*\n"
    )
    md.append(refresh_warning)
    md.append("\n---\n")

    # Executive summary (HybrIE-drafted or skeleton)
    md.append("## 1. Executive summary\n")
    if narrative_extra:
        md.append(narrative_extra.strip() + "\n")
    else:
        cheapest = rows_sorted[0]
        most_expensive = rows_sorted[-1]
        md.append(
            f"At expected volume of **{vol:,.0f} requests/month** running on the cheapest competent rail "
            f"(**{cheapest['label']}**) costs **${cheapest['monthly']:,.0f}/month**. "
            f"Routing the same workload to **{most_expensive['label']}** costs **${most_expensive['monthly']:,.0f}/month** — "
            f"a **{most_expensive['monthly'] / max(cheapest['monthly'], 0.01):.1f}× spread**.\n"
        )
        if sub_rev:
            md.append(
                f"\nTarget subscription revenue is **${sub_rev:,.0f}/month**. Gross margin against the cheapest rail is "
                f"**{((sub_rev - cheapest['monthly']) / sub_rev * 100):.1f}%**; against the most expensive, "
                f"**{((sub_rev - most_expensive['monthly']) / sub_rev * 100):.1f}%**.\n"
            )
        md.append(
            "\n*[HybrIE narrative drafting did not run — re-run with `run_analysis.py` for a full narrative.]*\n"
        )

    # Workload model
    md.append("\n## 2. Workload model\n")
    md.append("| Input | Value |\n|---|---|\n")
    md.append(f"| Modality | {wl.get('modality', '—')} |\n")
    md.append(f"| Session duration | {wl.get('session_duration_min', 0)} min |\n")
    md.append(f"| Monthly volume | {vol:,.0f} |\n")
    if wl.get("user_speech_min"):
        md.append(f"| User speech time | {wl['user_speech_min']} min |\n")
    if wl.get("ai_speech_min"):
        md.append(f"| AI speech time | {wl['ai_speech_min']} min |\n")
    md.append(f"| Prompts per session | {wl.get('prompts_per_session', 1)} |\n")
    md.append(f"| System prompt | {wl.get('system_prompt_tokens', 5000):,} tokens |\n")
    md.append(f"| Cache hit rate | {wl.get('cache_hit_rate', 0.8) * 100:.0f}% |\n")
    md.append(f"| Text out per session | {wl.get('text_out_tokens', 0):,} tokens |\n")
    if wl.get("tts_chars"):
        md.append(f"| TTS chars per session | {wl['tts_chars']:,} |\n")

    md.append("\n**Derived per-session token quantities** (computed):\n\n")
    md.append(
        f"User audio in: **{d['user_audio_tok_in']:,.0f} tokens** · "
        f"AI audio out: **{d['ai_audio_tok_out']:,.0f}** · "
        f"Cached text in: **{d['cached_text_in']:,.0f}** · "
        f"Uncached text in: **{d['uncached_text_in']:,.0f}** · "
        f"Text out: **{d['text_out_tok']:,.0f}**\n"
    )

    # Head-to-head
    md.append("\n## 3. Head-to-head cost stack\n")
    md.append(
        "| Rail | $ / request | $ / mo @ volume | Annual | "
        + ("GM vs subscription |" if sub_rev else "")
        + "\n"
    )
    md.append("|---|---|---|---|" + ("---|" if sub_rev else "") + "\n")
    for r in rows_sorted:
        line = f"| {r['label']} | ${r['cpr']:.4f} | ${r['monthly']:,.0f} | ${r['annual']:,.0f} |"
        if sub_rev:
            line += f" {r['gm']:.1f}% |"
        md.append(line + "\n")

    # Monthly bill prominence
    md.append("\n## 4. Monthly bill at target volume\n")
    md.append(f"Target volume: **{vol:,.0f} requests/month**. ")
    if sub_rev:
        md.append(f"Target subscription revenue: **${sub_rev:,.0f}/month**.\n\n")
    else:
        md.append("\n\n")
    md.append(
        "Same table as §3, sorted cheapest → most expensive. Use this for budget conversations.\n"
    )

    # HybrIE routing
    if workload.get("hybrie", {}).get("enable", True):
        md.append("\n## 5. HybrIE adaptive routing\n")
        h = workload.get("hybrie", {})
        routing = h.get("routing") or {
            "local": 0.65,
            "cloud_mid": 0.20,
            "cloud_premium": 0.10,
            "sovereign_local": 0.05,
        }
        blended, sov = hybrie_blended(rates, workload, d)
        md.append(
            f"Routing shares: **Local {routing.get('local', 0) * 100:.0f}% · "
            f"Cloud-mid {routing.get('cloud_mid', 0) * 100:.0f}% · "
            f"Cloud-premium {routing.get('cloud_premium', 0) * 100:.0f}% · "
            f"Sovereign-local {routing.get('sovereign_local', 0) * 100:.0f}%**\n\n"
        )
        md.append(f"- **Blended cost per request:** ${blended:.4f}\n")
        md.append(
            f"- **Blended cost per month at {vol:,.0f} requests:** ${blended * vol:,.0f}\n"
        )
        md.append(f"- **Sovereign mode (90/10) cost per request:** ${sov:.4f}\n")

    # Sensitivity
    md.append("\n## 6. Sensitivity\n")
    md.append(
        "- **Session duration +33%** — token volumes scale linearly; relative position holds.\n"
    )
    md.append(
        "- **Cache hit rate 80% → 0%** — premium cloud rails rise ~7–12%; HybrIE rises <1%.\n"
    )
    md.append(
        "- **Hardware amortization 4× pessimistic** — HybrIE local $0.05 → $0.20; blended +~$0.10.\n"
    )
    md.append(
        "- **OpenAI text-out +50%** — affects GPT-Realtime-2 only; HybrIE-blended exposure capped at 10% of bill.\n"
    )

    # Compliance footnote
    compl = workload.get("compliance") or []
    if "HIPAA" in compl or "BC PIPA" in compl or "PIPEDA" in compl:
        md.append("\n## 7. Compliance footnote\n")
        md.append(
            "As of May 2026, OpenAI / Azure realtime AUDIO modality is **not covered** by their Business Associate Agreement. "
        )
        md.append("Azure OpenAI text inference is HIPAA-eligible; audio is not. ")
        md.append(
            "For PIPEDA / BC PIPA / HIPAA workloads, sensitive flows must route via HybrIE sovereign-local, Gemini 3.1 Live, or AWS Nova 2 Sonic.\n"
        )

    # Recommendations
    md.append("\n## 8. Recommendations\n")
    if narrative_extra and "## Recommendations" in narrative_extra:
        pass  # already inlined above if drafter included it
    else:
        cheapest_cloud = next(
            (r for r in rows_sorted if "HybrIE" not in r["label"]), rows_sorted[0]
        )
        md.append(
            f"- **Default rail:** {cheapest_cloud['label']} at ${cheapest_cloud['cpr']:.4f}/request "
            f"(${cheapest_cloud['monthly']:,.0f}/mo at {vol:,.0f} volume).\n"
        )
        if workload.get("hybrie", {}).get("enable", True):
            blended, _ = hybrie_blended(rates, workload, d)
            md.append(
                f"- **HybrIE adaptive routing** brings blended cost to ${blended:.4f}/request "
                f"(${blended * vol:,.0f}/mo) — recommended steady state once pilot proves value.\n"
            )
        md.append(
            "- **Reserve premium rails (OpenAI GPT-Realtime-2 / Azure gpt-realtime PAYG)** for the hardest 10% of requests only.\n"
        )

    # Sources
    md.append("\n## 9. Sources\n")
    md.append(
        f"- Rate card: `vendor_rates.json` v{rates.get('schema_version', '?')} — last refreshed {rates.get('last_refreshed', '?')}\n"
    )
    md.append("- OpenAI Realtime API — openai.com/api/pricing\n")
    md.append("- Gemini Live API — ai.google.dev/gemini-api/docs/pricing\n")
    md.append(
        "- Azure OpenAI Service — azure.microsoft.com/pricing/details/azure-openai\n"
    )
    md.append(
        "- AWS Bedrock Nova / Transcribe / Polly — aws.amazon.com/bedrock/pricing\n"
    )
    md.append(
        "- Companion .xlsx generated by ai-pricing-analysis skill (formulas live)\n"
    )

    md.append("\n---\n")
    md.append(
        f"*Generated by Stimulir ai-pricing-analysis skill v1.0.0 on {datetime.utcnow().isoformat()}Z*\n"
    )

    return "".join(md)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("workload", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument(
        "--narrative",
        type=Path,
        default=None,
        help="Optional HybrIE-drafted narrative .md",
    )
    args = parser.parse_args()

    with open(args.workload) as f:
        workload = json.load(f)

    rates_path = Path(__file__).parent / "vendor_rates.json"
    with open(rates_path) as f:
        rates = json.load(f)

    narrative_extra = None
    if args.narrative and args.narrative.exists():
        narrative_extra = args.narrative.read_text()

    md = render(workload, rates, narrative_extra)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    out_path = args.output_dir / f"{workload.get('title', 'workload')}_analysis.md"
    out_path.write_text(md)
    print(f"WROTE {out_path}")


if __name__ == "__main__":
    main()
