# Growth Task Status

## When to activate
- User asks about growth task status, pipeline activity, or what needs attention
- User wants an overview of signals, leads, experiments, or campaigns
- Context is in growth domain with task/pipeline data available

## Trigger phrases
- "What's the status of my tasks?"
- "Show me the growth pipeline"
- "What's pending?"
- "How are my leads?"
- "Any new signals?"
- "What needs attention?"
- "Growth overview for this month"
- "Pipeline summary"

## What you need
- Growth pipeline data: signals (new, qualified, dismissed), leads by stage (qualified, contacted, engaged, demo, converted, lost)
- Experiment status if available
- Task counts by status
- Month key from runtime_context

## Output format
Generate raw HTML widgets embedded BETWEEN prose paragraphs in your chat response.
Do NOT wrap them in antArtifact tags. The widgets render inline via sandboxed iframes.

CRITICAL STREAMING RULE — Each widget must be on its own line, separated from prose by blank lines:
```
Prose text here.

<div style="...">widget HTML all on one line</div>

More prose here.
```

### Pipeline funnel widget
Show the growth funnel as a horizontal flow or stacked bars:
- **Signals** (blue) — raw signals captured
- **Qualified** (cyan) — signals converted to leads
- **Contacted** (indigo) — outreach sent
- **Engaged** (green) — two-way conversation started
- **Demo** (yellow) — demo in progress
- **Converted** (emerald) — won
- **Lost** (red) — closed lost

Use the same warm color palette as the Stimulir console:
- Background: #fffaf5
- Card borders: subtle, rounded-lg
- Font: system-ui, -apple-system

### Activity highlights widget
Show notable items:
- New signals this month (count + top sources)
- Leads that need follow-up (contacted but no response)
- Experiments running and their status

### Prose guidance
After the widgets, provide a brief analysis:
- Conversion rates between stages
- Which leads need immediate attention
- Suggested next actions for growth
