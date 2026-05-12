#!/usr/bin/env python3
"""
run_analysis.py — orchestrator for the ai-pricing-analysis skill.

Validates input, calls HybrIE for narrative drafting, then invokes
build_cost_model.py and build_analysis_md.py to produce the artifact pair.

Usage:
    python run_analysis.py <workload.json> <output_dir> [--no-hybrie]

Exit codes:
    0 success
    2 invalid input
    3 build error
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
sys.path.insert(0, str(SCRIPT_DIR))

import hybrie_client  # noqa: E402
from build_analysis_md import derived, cost_per_request  # noqa: E402


def validate_workload(path: Path) -> dict:
    with open(path) as f:
        wl = json.load(f)
    required = ["title", "audience", "currency", "workload", "candidate_rails"]
    for k in required:
        if k not in wl:
            sys.stderr.write(f"ERROR: workload.json missing required field '{k}'\n")
            sys.exit(2)
    if "monthly_volume" not in wl["workload"]:
        sys.stderr.write("ERROR: workload.workload.monthly_volume is required\n")
        sys.exit(2)
    if not wl.get("candidate_rails"):
        sys.stderr.write("ERROR: candidate_rails must contain at least one rail ID\n")
        sys.exit(2)
    return wl


def load_rates(*, skip_live: bool = False) -> dict:
    rates_path = SCRIPT_DIR / "vendor_rates.json"
    # Prefer live rates if HybrIE endpoint exposes them; fall back to baked
    if not skip_live:
        live = hybrie_client.fetch_live_rates()
        if live is not None:
            sys.stderr.write("[run_analysis] using live rates from HybrIE\n")
            return live
    with open(rates_path) as f:
        rates = json.load(f)
    sys.stderr.write(f"[run_analysis] using baked rates from {rates_path.name}\n")
    return rates


def compute_rows(workload: dict, rates: dict) -> list[dict]:
    wl = workload.get("workload", {})
    d = derived(wl)
    vol = wl.get("monthly_volume", 0)
    sub_rev = workload.get("monthly_subscription_revenue")
    rows = []
    for rid in workload.get("candidate_rails", []):
        spec = rates["rails"].get(rid)
        if not spec:
            continue
        cpr = cost_per_request(rid, spec, d)
        monthly = cpr * vol
        rows.append(
            {
                "label": spec.get("label", rid),
                "rail_id": rid,
                "cpr": cpr,
                "monthly": monthly,
                "annual": monthly * 12,
                "gm": ((sub_rev - monthly) / sub_rev * 100) if sub_rev else None,
            }
        )
    return rows


def main():
    parser = argparse.ArgumentParser(description="ai-pricing-analysis orchestrator")
    parser.add_argument("workload", type=Path, help="Path to workload.json")
    parser.add_argument("output_dir", type=Path, help="Where to write outputs")
    parser.add_argument(
        "--no-hybrie",
        action="store_true",
        help="Skip HybrIE narrative drafting (use deterministic skeleton)",
    )
    args = parser.parse_args()

    if not args.workload.exists():
        sys.stderr.write(f"ERROR: workload not found: {args.workload}\n")
        sys.exit(2)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    sys.stderr.write(
        f"[run_analysis] workload={args.workload}  output={args.output_dir}\n"
    )

    workload = validate_workload(args.workload)
    rates = load_rates(skip_live=args.no_hybrie)
    rows = compute_rows(workload, rates)
    if not rows:
        sys.stderr.write("ERROR: no candidate rails resolved against rate card\n")
        sys.exit(3)

    # Step 1: draft narrative via HybrIE (or fallback)
    narrative_path = None
    if not args.no_hybrie:
        sys.stderr.write("[run_analysis] drafting narrative via HybrIE...\n")
        narrative_md = hybrie_client.draft_narrative_sections(workload, rates, rows)
        narrative_path = args.output_dir / f".{workload['title']}_narrative.tmp.md"
        narrative_path.write_text(narrative_md)
        sys.stderr.write(
            f"[run_analysis] narrative drafted ({len(narrative_md)} chars)\n"
        )
    else:
        sys.stderr.write("[run_analysis] --no-hybrie: skipping narrative drafting\n")

    # Step 2: build .xlsx cost model
    sys.stderr.write("[run_analysis] building cost model .xlsx...\n")
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT_DIR / "build_cost_model.py"),
            str(args.workload),
            str(args.output_dir),
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        sys.stderr.write(f"ERROR: build_cost_model failed:\n{proc.stderr}\n")
        sys.exit(3)
    sys.stderr.write(proc.stdout + proc.stderr)

    # Step 3: build .md analysis
    sys.stderr.write("[run_analysis] building analysis .md...\n")
    md_cmd = [
        sys.executable,
        str(SCRIPT_DIR / "build_analysis_md.py"),
        str(args.workload),
        str(args.output_dir),
    ]
    if narrative_path:
        md_cmd += ["--narrative", str(narrative_path)]
    proc2 = subprocess.run(md_cmd, capture_output=True, text=True)
    if proc2.returncode != 0:
        sys.stderr.write(f"ERROR: build_analysis_md failed:\n{proc2.stderr}\n")
        sys.exit(3)
    sys.stderr.write(proc2.stdout + proc2.stderr)

    # Clean up narrative tmp
    if narrative_path and narrative_path.exists():
        narrative_path.unlink()

    sys.stderr.write(f"[run_analysis] done. Artifacts in {args.output_dir}\n")
    title = workload.get("title", "workload")
    print(
        json.dumps(
            {
                "status": "ok",
                "outputs": [
                    str(args.output_dir / f"{title}_cost_model.xlsx"),
                    str(args.output_dir / f"{title}_analysis.md"),
                ],
                "rows": [
                    {"label": r["label"], "cpr": r["cpr"], "monthly": r["monthly"]}
                    for r in rows
                ],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
