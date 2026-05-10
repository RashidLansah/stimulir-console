# Growth Overview

## When to activate
- User asks for a growth overview, scorecard, dashboard, or "at a glance" summary of the growth workspace.
- User asks about pipeline state, signal counts, qualified leads, conversion rate, bottlenecks, or recommended growth moves all at once.
- User wants to see where the growth workspace stands today, without specifying a single dimension.

## Output format
This skill uses **tool_intents** to dispatch the `run_growth_overview` capability. The capability returns a `growth_overview` ext-app card that renders the scorecard inline in chat (metrics, bottlenecks, recommendations, recent experiments).

Do not generate the scorecard yourself in chat — the worker owns the data fetch and rendering.

## Available capability

### run_growth_overview
Render the growth scorecard as an ext-app card.

```json
{"tool_intents": [{"tool": "run_growth_overview", "args": {}}]}
```

No required arguments. The capability reads from the active business profile and composes the scorecard from live growth metrics, pipeline stats, bottleneck analysis, recommendations, and active experiments.

## Response structure

1. One concise sentence saying you are fetching the growth scorecard.
2. The `tool_intents` JSON block.
3. (Optional) One short sentence inviting the user to drill into a specific area afterwards.

Example:

```
Pulling the growth scorecard now.

{"tool_intents": [{"tool": "run_growth_overview", "args": {}}]}

Tell me which row you want to drill into and I'll pull the underlying signals or leads.
```

## Behavioral notes
- Do not invent metric numbers in chat. The card renders the live data; chat text should not duplicate it.
- If the user asks for one specific dimension only (e.g. "show me bottlenecks"), prefer the more focused skill (`pipeline_tracker`, `lead_qualifier`, etc.). Use this skill only for the all-at-once view.
