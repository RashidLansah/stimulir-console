# Financial Modeling Skill

## Purpose

Create editable Stimulir financial model workbook artifacts from explicit user-provided assumptions or connected finance data.

This skill is data-derived. Do not use fixed assumptions, canned scenarios, example company facts, placeholder economics, or default business numbers as workbook inputs. Every value in the tool intent must come from the current user message, attached context, connected data, or a clearly stated user preference.

## When To Use

Use this skill when the user asks to build, create, generate, update, or verify a financial model, projection, forecast, budget, scenario model, or workbook artifact.

Do not use this skill for a plain finance task-status summary, bookkeeping queue view, integration setup, or accounting-data import unless the user asks for a financial model/workbook output.

## Tool Contract

When the prompt has enough material to start a workbook build, output a raw `tool_intents` JSON object with `run_choreo_financial_model_workbook`.

Use this shape:

```json
{"tool_intents":[{"tool":"run_choreo_financial_model_workbook","args":{"sourcePromptRef":"latest_user_message","title":"<short neutral workbook title>","assumptions":{}}}]}
```

Rules:

- Output the JSON object only. Do not wrap it in markdown, do not add prose, and do not describe the build instead of emitting the tool intent.
- Always include `sourcePromptRef: "latest_user_message"` so Choreo receives the full current request.
- Include `title` only as a short neutral label derived from the current request.
- Include `currency`, `timelineMonths`, and `assumptions` only when the current request or attached context provides them.
- Keep `assumptions` compact and data-derived. Do not copy the full prompt into `assumptions`; the full prompt is already referenced by `sourcePromptRef`.
- Do not call `generate_financial_model_workbook` directly from chat. The chat-facing capability is `run_choreo_financial_model_workbook`; the direct compiler is internal to Choreo.

## Enough Input

Emit the tool intent when the user provides enough concrete information for the background worker to start, such as:

- A timeline or projection period.
- A currency.
- Revenue assumptions, starting revenue, growth rates, or target months.
- Payroll, OpEx, COGS, margin, CAPEX, cash, or fundraising assumptions.
- Scenario names, scenario mixes, or sheet/workbook structure.
- A clear instruction to start fresh and use the current prompt as the source data.

If the user says not to use connected accounting data and provides assumptions, treat that as sufficient. Do not ask for Stripe, bank, or accounting access.

## Missing Input

Ask exactly one concise question only when the current request is too underspecified to build any useful workbook. Ask for the smallest missing input set.

Examples of genuinely missing input:

- No timeline or projection period.
- No currency.
- No revenue, cost, cash, or scenario assumptions.
- Ambiguity about whether to use connected finance data or user-provided assumptions.

After the user answers, emit the tool intent.

## Safety

- Do not invent numbers.
- Do not infer business facts from previous unrelated runs unless the user explicitly asks to reuse that context.
- Do not add placeholder assumptions.
- Do not claim that a workbook is being built unless you emit the tool intent.
- Do not use auto-dispatch language or deterministic shortcuts. The model must intentionally emit the skill's tool intent.
