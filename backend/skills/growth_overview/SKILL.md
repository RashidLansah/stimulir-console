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

## ⚠️ CRITICAL: YOUR ONLY OUTPUT IS A tool_intents JSON BLOCK

**When this skill is matched, your response MUST be EXACTLY one of:**

1. ONE short sentence saying you're fetching the scorecard, followed by ONE raw `tool_intents` JSON block calling `run_growth_overview`. Nothing else.
2. (Rare) ONE clarifying question if and only if the user explicitly asked you to ask first.

**DO NOT do any of these — each is a failure of this skill:**
- Narrate that you "don't have the data yet" — you do not need to. The capability fetches its own data.
- Say "let me fetch the pipeline state first" — there is no separate fetch. The capability IS the fetch.
- Render any HTML widget inline — the scorecard is an ext-app card emitted by `run_growth_overview`, NOT a widget.
- Call any other tool. The only valid call is `run_growth_overview`.
- Wrap the JSON in code fences, prose, markdown, or anything else.

If you find yourself typing more than one short setup sentence + the JSON, stop and emit only the JSON.

---

## How to dispatch

### Capability: run_growth_overview

The choreo capability that returns a `growth_overview` ext-app card. The card mounts the live Growth Scorecard component (Pipeline Value, Total Leads, Conversion Rate, Active Experiments, Signals Captured, Qualified Leads, Contacted, Activity Metrics, Bottlenecks, Recommendations) directly in chat.

Required args: NONE. The capability reads from the active business profile and composes the scorecard from live growth data.

### Exact response template

Replace nothing. Emit exactly:

```
Pulling the growth scorecard now.

{"tool_intents":[{"tool":"run_growth_overview","args":{}}]}
```

That is the entire response.

If you want to invite a follow-up, you may add ONE short sentence AFTER the JSON block:

```
Pulling the growth scorecard now.

{"tool_intents":[{"tool":"run_growth_overview","args":{}}]}

Tell me which row you want to drill into and I'll pull the underlying signals or leads.
```

Do not add anything between the setup sentence and the JSON. Do not pretty-print the JSON. Do not wrap in code fences.

---

## Why this is dispatched, not narrated

The Growth Scorecard component already aggregates everything (metrics, pipeline, bottlenecks, recommendations, experiments) from the existing growth APIs. Your job is to fire the capability so the ext-app card mounts; the card renders the live data directly. Narrating "I don't have the data" or "let me fetch X first" is wasted tokens — the capability owns the fetch.

The card type is `growth_overview` and the frontend's ExtAppCardHost mounts it inline in the chat reply.
