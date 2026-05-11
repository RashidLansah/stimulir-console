# Growth Overview

## When to activate

Match this skill — and ONLY this skill — when the user asks for any of:

- A growth overview, scorecard, dashboard, snapshot, summary, or "at a glance" view
- The growth state / health / status / health check
- Pipeline value, conversion rate, qualified leads, signals captured, active experiments — when asked together as a snapshot, NOT individually
- "Render as the growth scorecard" / "show me the growth scorecard"
- A holistic question ("where are we on growth", "what's my growth")

When the user asks about ONE specific dimension only (e.g. "show me bottlenecks", "what's in the pipeline", "how many leads"), prefer the more focused skill (`pipeline_tracker`, `lead_qualifier`, etc.). This skill is for the all-at-once view.

---

## How to dispatch

### Capability: run_growth_overview

The capability that aggregates live growth data and returns a `growth_overview` ext-app card directly in chat. The card contains: Pipeline Value, Total Leads, Conversion Rate, Active Experiments, Signals (7d/30d), Leads Qualified, Leads Contacted, Pipeline by Stage, Open Bottlenecks, and Next Recommended Moves.

Required args: NONE. The capability reads from the active business profile.

### Response structure

1. **One concise sentence** saying you are pulling the scorecard.
2. **The `tool_intents` JSON block** — raw, no code fences, no extra prose between the sentence and the block.
3. **One short sentence** after the block telling the user what the card covers.

### Exact response template

```
Pulling your growth scorecard now.

{"tool_intents":[{"tool":"run_growth_overview","args":{}}]}

The card shows pipeline value, lead counts by stage, signals, active experiments, bottlenecks, and recommended next moves — ask me to drill into any row.
```

That is the entire response. Do not add anything between the setup sentence and the JSON.
Do not pretty-print the JSON. Do not wrap in code fences.

---

## Behavioral notes

- Do NOT narrate that you "don't have the data yet" — the capability fetches its own data.
- Do NOT render any HTML widget inline — the scorecard is an ext-app card emitted by `run_growth_overview`.
- Do NOT call any other tool. The only valid call is `run_growth_overview`.
- The post-JSON sentence is the only place to invite follow-up (e.g. "ask me to drill into any row").
- If you find yourself writing more than the template above, stop and trim to the template.
