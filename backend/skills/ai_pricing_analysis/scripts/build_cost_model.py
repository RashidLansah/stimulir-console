#!/usr/bin/env python3
"""
build_cost_model.py — generate the parametrized .xlsx cost model.

Usage:
    python build_cost_model.py <workload.json> <output_dir>

Produces:
    <output_dir>/<title>_cost_model.xlsx

Design rules:
  - Every total is an Excel formula. No hardcoded values in totals.
  - Inputs (rates, workload shape) are blue cells. Formulas are black.
  - Cross-sheet refs are green.
  - One canonical session model on the "Inputs" sheet drives every per-rail row.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from datetime import date, datetime

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

# -------- Style palette --------
HDR_FILL = PatternFill("solid", start_color="1F3A5F")
HDR_FONT = Font(name="Arial", bold=True, color="FFFFFF", size=11)
SUB_FILL = PatternFill("solid", start_color="D5E8F0")
SUB_FONT = Font(name="Arial", bold=True, color="1F3A5F", size=11)
YELLOW = PatternFill("solid", start_color="FFF2CC")
GREEN = PatternFill("solid", start_color="E2EFDA")
LIGHT = PatternFill("solid", start_color="D5E8F0")
INPUT = Font(name="Arial", color="0000FF", size=11)
FORMULA = Font(name="Arial", color="000000", size=11)
CROSS = Font(name="Arial", color="008000", size=11)
NORMAL = Font(name="Arial", size=11)
BOLD = Font(name="Arial", bold=True, size=11)
ITAL = Font(name="Arial", italic=True, size=9, color="555555")
LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
thin = Side(style="thin", color="BFBFBF")
BOX = Border(left=thin, right=thin, top=thin, bottom=thin)
CURRENCY = '"$"#,##0.00;("$"#,##0.00);"-"'
CURRENCY4 = '"$"#,##0.0000;("$"#,##0.0000);"-"'
CURRENCY0 = '"$"#,##0;("$"#,##0);"-"'
PCT = "0.0%"
NUM0 = "#,##0;(#,##0);-"


# -------- Helpers --------
def header_row(ws, row, headers):
    for i, h in enumerate(headers, start=1):
        c = ws.cell(row=row, column=i, value=h)
        c.font = HDR_FONT
        c.fill = HDR_FILL
        c.alignment = CENTER
        c.border = BOX


def section_banner(ws, row, ncols, text, fill=SUB_FILL):
    ws.cell(row=row, column=1, value=text)
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=ncols)
    c = ws.cell(row=row, column=1)
    c.font = SUB_FONT
    c.fill = fill
    c.alignment = LEFT
    c.border = BOX


def box_row(ws, row, ncols):
    for c in range(1, ncols + 1):
        ws.cell(row=row, column=c).border = BOX


def auto_widths(ws, widths):
    for col, w in widths.items():
        ws.column_dimensions[col].width = w


def load_rates(rates_path: Path) -> dict:
    with open(rates_path) as f:
        return json.load(f)


def is_voice(workload: dict) -> bool:
    return workload.get("modality") in ("voice", "multimodal")


def derived_audio_in_tokens(work_ref: str) -> str:
    """Excel formula for user audio tokens in (10 tok/sec)."""
    return f"={work_ref}!B5*60*10"  # B5 = user_speech_min on Inputs sheet


def derived_audio_out_tokens(work_ref: str) -> str:
    return f"={work_ref}!B6*60*20"  # B6 = ai_speech_min


# Cell refs (Inputs sheet):
#   B2 = monthly_volume
#   B3 = session_duration_min
#   B4 = prompts_per_session
#   B5 = user_speech_min
#   B6 = ai_speech_min
#   B7 = system_prompt_tokens
#   B8 = cache_hit_rate
#   B9 = text_out_tokens
#   B10 = tts_chars
#   B11 = stt_min
#   B12 = derived: user audio tokens in
#   B13 = derived: AI audio tokens out
#   B14 = derived: cached text in
#   B15 = derived: uncached text in
#   B16 = derived: text tokens out (=B9)

INPUT_CELLS = {
    "monthly_volume": "Inputs!B2",
    "session_duration_min": "Inputs!B3",
    "prompts_per_session": "Inputs!B4",
    "user_speech_min": "Inputs!B5",
    "ai_speech_min": "Inputs!B6",
    "system_prompt_tokens": "Inputs!B7",
    "cache_hit_rate": "Inputs!B8",
    "text_out_tokens": "Inputs!B9",
    "tts_chars": "Inputs!B10",
    "stt_min": "Inputs!B11",
    "audio_in_tok": "Inputs!B12",
    "audio_out_tok": "Inputs!B13",
    "cached_text_in": "Inputs!B14",
    "uncached_text_in": "Inputs!B15",
    "text_out_tok": "Inputs!B16",
}


def build_inputs_sheet(wb: Workbook, workload: dict):
    ws = wb.create_sheet("Inputs", index=0)
    ws["A1"] = "Workload session model"
    ws["A1"].font = Font(name="Arial", bold=True, size=14, color="1F3A5F")
    ws.merge_cells("A1:C1")

    rows = [
        ("Monthly volume", workload.get("monthly_volume", 0)),
        ("Session duration (min)", workload.get("session_duration_min", 0)),
        ("Prompts per session", workload.get("prompts_per_session", 1)),
        ("User speech time (min)", workload.get("user_speech_min", 0)),
        ("AI speech time (min)", workload.get("ai_speech_min", 0)),
        ("System prompt (tokens)", workload.get("system_prompt_tokens", 5000)),
        ("Cache hit rate", workload.get("cache_hit_rate", 0.8)),
        ("Text out (tokens)", workload.get("text_out_tokens", 0)),
        ("TTS chars", workload.get("tts_chars", 0)),
        (
            "STT min (composed)",
            workload.get("stt_min", workload.get("user_speech_min", 0)),
        ),
    ]
    for i, (label, val) in enumerate(rows, start=2):
        ws.cell(row=i, column=1, value=label).font = NORMAL
        c = ws.cell(row=i, column=2, value=val)
        c.font = INPUT
        c.number_format = "0.00" if isinstance(val, float) and 0 < val < 1 else NUM0
        ws.cell(row=i, column=1).border = BOX
        ws.cell(row=i, column=2).border = BOX

    # Derived row 12..16
    derived = [
        ("User audio tokens in (10 tok/sec × user-min × 60)", "=B5*60*10"),
        ("AI audio tokens out (20 tok/sec × AI-min × 60)", "=B6*60*20"),
        ("Cached text in", "=B7*B8"),
        ("Uncached text in", "=B7*(1-B8)"),
        ("Text tokens out (mirror of B9)", "=B9"),
    ]
    for i, (lbl, formula) in enumerate(derived, start=12):
        ws.cell(row=i, column=1, value=lbl).font = NORMAL
        c = ws.cell(row=i, column=2, value=formula)
        c.font = FORMULA
        c.number_format = NUM0
        ws.cell(row=i, column=1).border = BOX
        ws.cell(row=i, column=2).border = BOX
        ws.cell(row=i, column=1).fill = LIGHT
        ws.cell(row=i, column=2).fill = LIGHT

    ws["A18"] = "Workload title:"
    ws["A18"].font = BOLD
    ws["B18"] = workload.get("title", "untitled")
    ws["B18"].font = INPUT
    ws["A19"] = "Currency:"
    ws["A19"].font = BOLD
    ws["B19"] = workload.get("currency", "USD")
    ws["B19"].font = INPUT
    ws["A20"] = "Modality:"
    ws["A20"].font = BOLD
    ws["B20"] = workload.get("modality", "")
    ws["B20"].font = INPUT
    ws["A21"] = "Target revenue / request:"
    ws["A21"].font = BOLD
    ws["B21"] = workload.get("target_price_per_request", "")
    ws["B21"].font = INPUT
    ws["B21"].number_format = CURRENCY
    ws["A22"] = "Monthly subscription revenue:"
    ws["A22"].font = BOLD
    ws["B22"] = workload.get("monthly_subscription_revenue", "")
    ws["B22"].font = INPUT
    ws["B22"].number_format = CURRENCY0

    auto_widths(ws, {"A": 44, "B": 18, "C": 30})


def build_rate_cards_sheet(wb: Workbook, rates: dict, candidate_rails: list):
    ws = wb.create_sheet("Rate Cards")
    ws["A1"] = f"Vendor rate cards — refreshed {rates.get('last_refreshed', '')}"
    ws["A1"].font = Font(name="Arial", bold=True, size=14, color="1F3A5F")
    ws.merge_cells("A1:I1")

    headers = [
        "Rail ID",
        "Label",
        "Class",
        "Audio in $/1M",
        "Audio out $/1M",
        "Cached in $/1M",
        "Text in $/1M",
        "Text out $/1M",
        "Notes",
    ]
    header_row(ws, 3, headers)

    for i, rail_id in enumerate(candidate_rails, start=4):
        spec = rates["rails"].get(rail_id)
        if not spec:
            ws.cell(row=i, column=1, value=f"UNKNOWN: {rail_id}")
            ws.cell(row=i, column=1).font = Font(color="C00000", bold=True)
            continue
        ws.cell(row=i, column=1, value=rail_id).font = BOLD
        ws.cell(row=i, column=2, value=spec.get("label", "")).font = NORMAL
        ws.cell(row=i, column=3, value=spec.get("class", "")).font = NORMAL
        ws.cell(row=i, column=4, value=spec.get("audio_in_per_1m", "—")).font = INPUT
        ws.cell(row=i, column=5, value=spec.get("audio_out_per_1m", "—")).font = INPUT
        ws.cell(
            row=i,
            column=6,
            value=spec.get(
                "audio_cached_in_per_1m", spec.get("text_cached_in_per_1m", "—")
            ),
        ).font = INPUT
        ws.cell(row=i, column=7, value=spec.get("text_in_per_1m", "—")).font = INPUT
        ws.cell(row=i, column=8, value=spec.get("text_out_per_1m", "—")).font = INPUT
        ws.cell(row=i, column=9, value=spec.get("notes", "")).font = NORMAL
        for col in range(4, 9):
            v = ws.cell(row=i, column=col).value
            if isinstance(v, (int, float)):
                ws.cell(row=i, column=col).number_format = CURRENCY
        for col in range(1, 10):
            ws.cell(row=i, column=col).border = BOX

    auto_widths(
        ws,
        {
            "A": 28,
            "B": 32,
            "C": 18,
            "D": 14,
            "E": 14,
            "F": 14,
            "G": 14,
            "H": 14,
            "I": 40,
        },
    )
    return {rail_id: i + 4 for i, rail_id in enumerate(candidate_rails)}  # row map


def cost_formula_for_rail(rail_id: str, spec: dict, rates_sheet_row: int) -> str:
    """Return Excel formula for total cost per request for this rail.

    Uses the Inputs sheet derived cells via INPUT_CELLS.
    """
    pt = spec.get("pricing_type")
    rs = "'Rate Cards'!"
    R = rates_sheet_row
    a_in = INPUT_CELLS["audio_in_tok"]
    a_out = INPUT_CELLS["audio_out_tok"]
    cached = INPUT_CELLS["cached_text_in"]
    uncach = INPUT_CELLS["uncached_text_in"]
    t_out = INPUT_CELLS["text_out_tok"]
    u_min = INPUT_CELLS["user_speech_min"]
    tts_ch = INPUT_CELLS["tts_chars"]
    prompts = INPUT_CELLS["prompts_per_session"]

    if pt == "tokens":
        # audio_in + audio_out + (cached_text * cached_rate + uncached_text * text_in_rate) + text_out * text_out_rate
        # Use cached cell from F column on Rate Cards, text_in from G, text_out from H, audio_in from D, audio_out from E
        return (
            f"={a_in}*{rs}D{R}/1000000"
            f"+{a_out}*{rs}E{R}/1000000"
            f"+IF(ISNUMBER({rs}F{R}),{cached}*{rs}F{R}/1000000,0)"
            f"+IF(ISNUMBER({rs}G{R}),{uncach}*{rs}G{R}/1000000,0)"
            f"+IF(ISNUMBER({rs}H{R}),{t_out}*{rs}H{R}/1000000,0)"
        )
    if pt == "per_minute":
        # flat per minute × session duration (use user_speech_min for STT-only specialists, session_duration_min for full turn)
        flat = spec.get("per_min_flat", 0)
        return f"={INPUT_CELLS['session_duration_min']}*{flat}"
    if pt == "per_char":
        per_1m = spec.get("per_1m_chars", 0)
        return f"={tts_ch}*{per_1m}/1000000"
    if pt == "composed":
        # AWS Transcribe + Polly + Bedrock Haiku
        comp = spec.get("components", {})
        stt = comp.get("transcribe_streaming_per_min", 0)
        polly = comp.get("polly_neural_per_1m_chars", 0)
        haiku = comp.get("bedrock_haiku_per_call", 0)
        return f"={u_min}*{stt}+{tts_ch}*{polly}/1000000+{prompts}*{haiku}"
    if pt == "amortized":
        amort = spec.get("hardware_amort_per_session", 0.05)
        return f"={amort}"
    return "=0"


def build_cost_stack_sheet(
    wb: Workbook, rates: dict, candidate_rails: list, rate_row_map: dict
):
    ws = wb.create_sheet("Cost Stack")
    ws["A1"] = "Per-request cost stack (live formulas — change Inputs to reflow)"
    ws["A1"].font = Font(name="Arial", bold=True, size=14, color="1F3A5F")
    ws.merge_cells("A1:E1")

    header_row(ws, 3, ["Rail", "Vendor", "Class", "Cost / request", "Per-min equiv"])
    for i, rail_id in enumerate(candidate_rails, start=4):
        spec = rates["rails"].get(rail_id, {})
        if not spec:
            continue
        ws.cell(row=i, column=1, value=spec.get("label", rail_id)).font = BOLD
        ws.cell(row=i, column=2, value=spec.get("vendor", "")).font = NORMAL
        ws.cell(row=i, column=3, value=spec.get("class", "")).font = NORMAL
        formula = cost_formula_for_rail(rail_id, spec, rate_row_map[rail_id])
        c = ws.cell(row=i, column=4, value=formula)
        c.font = FORMULA
        c.number_format = CURRENCY4
        per_min = ws.cell(
            row=i, column=5, value=f"=D{i}/{INPUT_CELLS['session_duration_min']}"
        )
        per_min.font = FORMULA
        per_min.number_format = CURRENCY4
        for col in range(1, 6):
            ws.cell(row=i, column=col).border = BOX
        if "hybrie" in rail_id.lower() or rail_id == "hybrie_local":
            for col in range(1, 6):
                ws.cell(row=i, column=col).fill = GREEN

    auto_widths(ws, {"A": 38, "B": 16, "C": 18, "D": 18, "E": 18})


def build_monthly_bill_sheet(
    wb: Workbook, candidate_rails: list, rate_row_map: dict, workload: dict, rates: dict
):
    ws = wb.create_sheet("Monthly @ Volume")
    ws["A1"] = "Monthly AI bill at target volume"
    ws["A1"].font = Font(name="Arial", bold=True, size=14, color="1F3A5F")
    ws.merge_cells("A1:F1")

    has_sub = bool(workload.get("monthly_subscription_revenue"))
    headers = [
        "Rail",
        "Cost / request",
        "× monthly volume",
        "Annual",
        "vs subscription",
        "GM %",
    ]
    header_row(ws, 3, headers)

    for i, rail_id in enumerate(candidate_rails, start=4):
        spec = rates["rails"].get(rail_id, {})
        if not spec:
            continue
        ws.cell(row=i, column=1, value=spec.get("label", rail_id)).font = BOLD
        c = ws.cell(row=i, column=2, value=f"='Cost Stack'!D{i}")
        c.font = CROSS
        c.number_format = CURRENCY4
        c2 = ws.cell(row=i, column=3, value=f"=B{i}*{INPUT_CELLS['monthly_volume']}")
        c2.font = FORMULA
        c2.number_format = CURRENCY0
        c3 = ws.cell(row=i, column=4, value=f"=C{i}*12")
        c3.font = FORMULA
        c3.number_format = CURRENCY0
        if has_sub:
            # Simpler: subscription_revenue - monthly cost
            ws.cell(row=i, column=5, value=f"=Inputs!B22-C{i}")
            ws.cell(row=i, column=5).font = FORMULA
            ws.cell(row=i, column=5).number_format = CURRENCY0
            c5 = ws.cell(
                row=i,
                column=6,
                value=f"=IF(Inputs!B22=0,0,(Inputs!B22-C{i})/Inputs!B22)",
            )
            c5.font = FORMULA
            c5.number_format = PCT
        else:
            ws.cell(row=i, column=5, value="—").alignment = CENTER
            ws.cell(row=i, column=6, value="—").alignment = CENTER
        for col in range(1, 7):
            ws.cell(row=i, column=col).border = BOX
        if "hybrie" in rail_id.lower():
            for col in range(1, 7):
                ws.cell(row=i, column=col).fill = GREEN

    auto_widths(ws, {"A": 38, "B": 18, "C": 20, "D": 18, "E": 22, "F": 14})


def build_hybrie_routing_sheet(
    wb: Workbook, workload: dict, candidate_rails: list, rates: dict, rate_row_map: dict
):
    hybrie_cfg = workload.get("hybrie", {})
    if not hybrie_cfg.get("enable", True):
        return
    ws = wb.create_sheet("HybrIE Routing")
    ws["A1"] = "HybrIE adaptive compute routing scenario"
    ws["A1"].font = Font(name="Arial", bold=True, size=14, color="1F3A5F")
    ws.merge_cells("A1:F1")

    routing = hybrie_cfg.get("routing") or {
        "local": 0.65,
        "cloud_mid": 0.20,
        "cloud_premium": 0.10,
        "sovereign_local": 0.05,
    }
    cloud_mid_rail = hybrie_cfg.get("cloud_mid_rail", "gemini_3_1_flash_live")
    cloud_premium_rail = hybrie_cfg.get("cloud_premium_rail", "openai_gpt_realtime_2")

    # Build a lookup: rail_id -> row index in Cost Stack sheet
    cs_row = {rail_id: i + 4 for i, rail_id in enumerate(candidate_rails)}

    def cost_ref(rail_id):
        r = cs_row.get(rail_id)
        return f"='Cost Stack'!D{r}" if r else "=0"

    # If hybrie_local is not in candidate_rails, we still surface it explicitly
    if "hybrie_local" in cs_row:
        local_cost = cost_ref("hybrie_local")
    else:
        amort = hybrie_cfg.get("hardware_amort_per_session", 0.05)
        local_cost = f"={amort}"

    cloud_mid_cost = cost_ref(cloud_mid_rail) if cloud_mid_rail in cs_row else "=0"
    cloud_prem_cost = (
        cost_ref(cloud_premium_rail) if cloud_premium_rail in cs_row else "=0"
    )

    header_row(
        ws,
        3,
        ["Route", "Share", "Rail", "Cost / request", "Weighted contribution", "Notes"],
    )
    routes = [
        (
            "Local — distilled adapter",
            routing.get("local", 0.65),
            "HybrIE local Metal/CUDA + LoRA",
            local_cost,
            "Routine extraction / classification",
        ),
        (
            "Cloud-mid",
            routing.get("cloud_mid", 0.20),
            rates["rails"].get(cloud_mid_rail, {}).get("label", cloud_mid_rail),
            cloud_mid_cost,
            "Free-text translation / mid complexity",
        ),
        (
            "Cloud-premium",
            routing.get("cloud_premium", 0.10),
            rates["rails"].get(cloud_premium_rail, {}).get("label", cloud_premium_rail),
            cloud_prem_cost,
            "Hard-case multi-turn clarification",
        ),
        (
            "Sovereign-local",
            routing.get("sovereign_local", 0.05),
            "HybrIE enterprise-controlled compute",
            local_cost,
            "Sensitive flows; never leaves jurisdiction",
        ),
    ]
    for i, (name, share, rail_lbl, cost_ref_str, note) in enumerate(routes, start=4):
        ws.cell(row=i, column=1, value=name).font = NORMAL
        s = ws.cell(row=i, column=2, value=share)
        s.font = INPUT
        s.number_format = PCT
        ws.cell(row=i, column=3, value=rail_lbl).font = NORMAL
        c = ws.cell(row=i, column=4, value=cost_ref_str)
        c.font = CROSS
        c.number_format = CURRENCY4
        w = ws.cell(row=i, column=5, value=f"=B{i}*D{i}")
        w.font = FORMULA
        w.number_format = CURRENCY4
        ws.cell(row=i, column=6, value=note).font = NORMAL
        for col in range(1, 7):
            ws.cell(row=i, column=col).border = BOX

    # Blended total
    ws.cell(row=8, column=1, value="HybrIE blended (weighted)").font = BOLD
    ws.cell(row=8, column=2, value="=SUM(B4:B7)").number_format = PCT
    ws.cell(row=8, column=2).font = BOLD
    ws.cell(row=8, column=5, value="=SUM(E4:E7)").number_format = CURRENCY4
    ws.cell(row=8, column=5).font = BOLD
    ws.cell(row=8, column=5).fill = GREEN
    for col in range(1, 7):
        ws.cell(row=8, column=col).border = BOX

    # Sovereign mode (90/10)
    sov = hybrie_cfg.get("sovereign_mode") or {"local_share": 0.9, "cloud_share": 0.1}
    ws.cell(
        row=9,
        column=1,
        value=f"HybrIE Sovereign ({int(sov['local_share'] * 100)}/{int(sov['cloud_share'] * 100)})",
    ).font = BOLD
    ws.cell(
        row=9,
        column=5,
        value=f"={sov['local_share']}*{local_cost.lstrip('=')}+{sov['cloud_share']}*{cloud_mid_cost.lstrip('=')}",
    ).number_format = CURRENCY4
    ws.cell(row=9, column=5).font = BOLD
    ws.cell(row=9, column=5).fill = GREEN
    for col in range(1, 7):
        ws.cell(row=9, column=col).border = BOX

    # Monthly bill for HybrIE blended
    ws.cell(
        row=11, column=1, value="HybrIE blended — monthly bill at volume"
    ).font = SUB_FONT
    ws.cell(row=11, column=1).fill = SUB_FILL
    ws.merge_cells("A11:F11")
    ws.cell(row=12, column=1, value="Cost / request").font = BOLD
    ws.cell(row=12, column=2, value="=E8").number_format = CURRENCY4
    ws.cell(row=12, column=2).font = FORMULA
    ws.cell(row=13, column=1, value="× monthly volume").font = BOLD
    ws.cell(
        row=13, column=2, value=f"=E8*{INPUT_CELLS['monthly_volume']}"
    ).number_format = CURRENCY0
    ws.cell(row=13, column=2).font = FORMULA
    ws.cell(row=14, column=1, value="Annual").font = BOLD
    ws.cell(row=14, column=2, value="=B13*12").number_format = CURRENCY0
    ws.cell(row=14, column=2).font = FORMULA

    auto_widths(ws, {"A": 32, "B": 16, "C": 32, "D": 18, "E": 22, "F": 38})


def build_sensitivity_sheet(wb: Workbook, candidate_rails: list, rate_row_map: dict):
    ws = wb.create_sheet("Sensitivity")
    ws["A1"] = "Sensitivity tests (× per-request cost)"
    ws["A1"].font = Font(name="Arial", bold=True, size=14, color="1F3A5F")
    ws.merge_cells("A1:E1")

    header_row(
        ws,
        3,
        [
            "Scenario",
            "Multiplier",
            "Notes",
            "Impact on cheapest rail",
            "Impact on most expensive",
        ],
    )
    scenarios = [
        (
            "Session duration +33% (complex-needs cohort)",
            1.33,
            "Token volumes scale ~linearly",
            "",
            "",
        ),
        ("Cache hit rate → 0%", 1.10, "Premium cloud rails feel this more", "", ""),
        (
            "Routing share — cloud-premium 10% → 30%",
            "n/a",
            "HybrIE blended only; see HybrIE Routing sheet",
            "",
            "",
        ),
        (
            "Hardware amortization 4× pessimistic",
            "n/a",
            "HybrIE local goes $0.05 → $0.20",
            "",
            "",
        ),
        (
            "OpenAI text-out +50% (next price increase)",
            1.05,
            "Affects GPT-Realtime-2 / Azure PAYG",
            "",
            "",
        ),
    ]
    for i, (name, mult, note, low, high) in enumerate(scenarios, start=4):
        ws.cell(row=i, column=1, value=name).font = NORMAL
        c = ws.cell(row=i, column=2, value=mult)
        if isinstance(mult, (int, float)):
            c.number_format = "0.00"
        c.font = INPUT
        ws.cell(row=i, column=3, value=note).font = NORMAL
        ws.cell(row=i, column=4, value=low or "—").font = NORMAL
        ws.cell(row=i, column=5, value=high or "—").font = NORMAL
        for col in range(1, 6):
            ws.cell(row=i, column=col).border = BOX

    auto_widths(ws, {"A": 42, "B": 16, "C": 44, "D": 20, "E": 20})


def build_cover_sheet(wb: Workbook, workload: dict, rates: dict):
    ws = wb.create_sheet("Cover", index=0)
    ws["A1"] = f"AI Pricing Analysis — {workload.get('title', 'Untitled')}"
    ws["A1"].font = Font(name="Arial", bold=True, size=16, color="1F3A5F")
    ws.merge_cells("A1:G1")

    ws["A2"] = (
        f"Audience: {workload.get('audience', 'internal')} · "
        f"Currency: {workload.get('currency', 'USD')} · "
        f"Modality: {workload.get('workload', {}).get('modality', '—')} · "
        f"Rate card refreshed: {rates.get('last_refreshed', 'unknown')}"
    )
    ws["A2"].font = ITAL
    ws.merge_cells("A2:G2")

    # Refresh warning
    try:
        d = datetime.strptime(
            rates.get("last_refreshed", "2000-01-01"), "%Y-%m-%d"
        ).date()
        age = (date.today() - d).days
        warn = age > rates.get("refresh_warning_days", 90)
    except Exception:
        warn = True
    if warn:
        ws["A3"] = (
            "⚠ Rate card may be stale — refresh vendor_rates.json before sharing."
        )
        ws["A3"].font = Font(name="Arial", bold=True, color="C00000", size=11)
        ws["A3"].fill = YELLOW
        ws.merge_cells("A3:G3")

    # Key headline cells (pulled from Cost Stack / Monthly @ Volume by Cross ref later — leave instructions)
    ws["A5"] = "Headline numbers"
    ws["A5"].font = HDR_FONT
    ws["A5"].fill = HDR_FILL
    ws.merge_cells("A5:G5")
    ws["A6"] = (
        "See sheets: Inputs → Rate Cards → Cost Stack → Monthly @ Volume → HybrIE Routing (if enabled) → Sensitivity. "
        "Every total is a formula. Change any Inputs cell and the entire workbook reflows."
    )
    ws["A6"].alignment = LEFT
    ws["A6"].font = NORMAL
    ws.merge_cells("A6:G6")
    ws.row_dimensions[6].height = 40

    auto_widths(ws, {"A": 24, "B": 16, "C": 18, "D": 18, "E": 18, "F": 18, "G": 22})


def build_sources_sheet(wb: Workbook, rates: dict, workload: dict):
    ws = wb.create_sheet("Sources")
    ws["A1"] = "Sources & refresh log"
    ws["A1"].font = Font(name="Arial", bold=True, size=14, color="1F3A5F")
    ws.merge_cells("A1:B1")

    rows = [
        ("Rate card last refreshed", rates.get("last_refreshed", "")),
        ("Schema version", rates.get("schema_version", "")),
        ("Generator", "ai-pricing-analysis skill v1.0.0"),
        ("Workload title", workload.get("title", "")),
        ("Generated at", datetime.utcnow().isoformat() + "Z"),
    ]
    for i, (k, v) in enumerate(rows, start=3):
        ws.cell(row=i, column=1, value=k).font = BOLD
        ws.cell(row=i, column=2, value=v).font = NORMAL
        ws.cell(row=i, column=1).border = BOX
        ws.cell(row=i, column=2).border = BOX

    auto_widths(ws, {"A": 28, "B": 60})


def main():
    if len(sys.argv) != 3:
        print(
            "Usage: build_cost_model.py <workload.json> <output_dir>", file=sys.stderr
        )
        sys.exit(2)

    workload_path = Path(sys.argv[1])
    out_dir = Path(sys.argv[2])
    out_dir.mkdir(parents=True, exist_ok=True)
    rates_path = Path(__file__).parent / "vendor_rates.json"

    with open(workload_path) as f:
        wl_full = json.load(f)
    workload_inputs = wl_full.get("workload", {})
    # Flatten workload-level + title-level so we can write to Inputs sheet
    flat = {**wl_full, **workload_inputs}
    rates = load_rates(rates_path)

    wb = Workbook()
    # Drop default sheet
    del wb["Sheet"]

    build_cover_sheet(wb, wl_full, rates)
    build_inputs_sheet(wb, flat)
    rate_row_map = build_rate_cards_sheet(wb, rates, wl_full.get("candidate_rails", []))
    build_cost_stack_sheet(wb, rates, wl_full.get("candidate_rails", []), rate_row_map)
    build_monthly_bill_sheet(
        wb, wl_full.get("candidate_rails", []), rate_row_map, wl_full, rates
    )
    build_hybrie_routing_sheet(
        wb, wl_full, wl_full.get("candidate_rails", []), rates, rate_row_map
    )
    build_sensitivity_sheet(wb, wl_full.get("candidate_rails", []), rate_row_map)
    build_sources_sheet(wb, rates, wl_full)

    out_path = out_dir / f"{wl_full.get('title', 'workload')}_cost_model.xlsx"
    wb.save(out_path)
    print(f"WROTE {out_path}")


if __name__ == "__main__":
    main()
