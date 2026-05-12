# AI Pricing Analysis

## When to activate
- User asks to price, cost, or model unit economics for an AI agent, product feature, inference workload, voice/chat/extraction agent, or multimodal workflow.
- User asks to compare inference rails such as OpenAI, Azure OpenAI, Google Gemini, AWS Bedrock, local open-weight inference, or HybrIE adaptive compute.
- User asks for COGS, gross margin, monthly bill, vendor comparison, local-vs-cloud routing, BYOK/BYOC/native-cloud pricing, or HybrIE savings.
- User asks to build an AI pricing pack, spreadsheet cost model, or pricing analysis artifact for any AI workload.

Do not use this skill for general model-quality evaluation, code review of inference code, or non-AI cost analysis.

## Required output
Produce an audit-ready paired deliverable whenever the user asks for an artifact or pricing pack:

- `<title>_cost_model.xlsx`: formula-driven workbook with rate cards, per-request cost, monthly cost, HybrIE routing, sensitivity, margin, and sources.
- `<title>_analysis.md`: narrative analysis with assumptions, derived workload quantities, vendor comparison, HybrIE adaptive routing, sensitivity, recommendations, and sources.

For lightweight chat-only estimates, return the same calculations in prose/tables and state which fields are assumptions.

## Input contract
Use `templates/workload_shape.schema.json` as the structured input shape. If fields are missing, ask concise follow-up questions before running the harness unless the user explicitly asks for a rough estimate.

Minimum useful fields:

- `title`, `audience`, `currency`
- `workload.monthly_volume`
- workload modality and duration or token/media quantities
- candidate rails to compare
- optional revenue or target price for gross margin
- optional HybrIE routing split

Primary worked example: `examples/generic_workload.json`.
Regression smoke fixture: `examples/naars_workload.json`.

## Script-backed workflow
This is a script-backed Engineering skill. In code-runtime, prefer the deterministic harness over manually rebuilding spreadsheets.

Primary command:

```bash
python3 backend/skills/ai_pricing_analysis/scripts/run_analysis.py <workload.json> <output_dir>
```

Use `--no-hybrie` when the user wants deterministic/offline generation or when HybrIE narrative drafting is unavailable:

```bash
python3 backend/skills/ai_pricing_analysis/scripts/run_analysis.py backend/skills/ai_pricing_analysis/examples/generic_workload.json /tmp/ai-pricing-out --no-hybrie
```

The harness writes a JSON manifest to stdout with generated artifact paths.

## Bundled resources
- `scripts/run_analysis.py`: validates workload input and builds both artifacts.
- `scripts/build_cost_model.py`: builds the `.xlsx` workbook with formulas.
- `scripts/build_analysis_md.py`: builds the `.md` narrative.
- `scripts/hybrie_client.py`: optional HybrIE narrative/rate-card client.
- `scripts/vendor_rates.json`: baked rate card fallback.
- `templates/workload_shape.schema.json`: input shape.
- `examples/generic_workload.json`: generic known-good example for chat/support/extraction/multimodal pricing.
- `examples/naars_workload.json`: NAARS-specific regression smoke fixture only; do not use as the default framing unless the user asks about NAARS.
- `references/integration.md`: deeper integration notes; read only when changing runtime wiring.

## Pricing discipline
- Do not invent live provider prices. Use `scripts/vendor_rates.json`, a user-supplied catalog, or live HybrIE/provider rates if available.
- Mark all missing values as assumptions.
- Keep formulas and units visible.
- If revenue is missing, omit gross margin or label it not available.
- If the rate card is stale, warn that pricing should be refreshed before commercial use.

## HybrIE discipline
- Dogfood HybrIE for optional narrative drafting when available.
- Do not call OpenAI, Gemini, Azure, or Bedrock directly for the skill's own narrative drafting.
- If HybrIE is unavailable, use the deterministic markdown skeleton rather than failing the whole analysis.

## Final response
Summarize:

- artifacts written
- headline cheapest rail and recommended route
- monthly cost range
- gross margin if revenue was provided
- assumptions that most affect the result
