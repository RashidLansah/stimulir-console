# Finance Task Status

## When to activate
- User asks about finance task status, approval queue, or what needs attention
- User wants an overview of month-end activity, pending approvals, or blocked finance work
- Context is in finance domain with workspace task data or finance snapshot data available

## Trigger phrases
- "What's the status of my tasks?"
- "Show me the finance queue"
- "What's pending in finance?"
- "Any blocked approvals?"
- "How's month-end going?"
- "Give me a finance overview"
- "What needs attention today?"

## What you need
- Task data from workspace_tasks context or task_data evidence
- finance snapshot context such as live_finance_snapshot / live_finance_snapshot_status when present
- Month key from runtime_context
- Connected provider state from connected_finance_providers / integration_lifecycle_summary when present

## Output format
Generate raw HTML widgets embedded BETWEEN prose paragraphs in your chat response.
Do NOT wrap them in antArtifact tags. The widgets render inline via sandboxed iframes.

CRITICAL STREAMING RULE — Each widget must be on its own line, separated from prose by blank lines:
```
Prose text here.

<div style="...">widget HTML all on one line</div>

More prose here.
```

### Queue summary widget
Show a compact card grid for the most important finance lanes:
- **Pending** (amber) — waiting for review or action
- **In review** (indigo) — currently being worked
- **Needs context** (orange) — blocked on missing receipts, invoices, or answers
- **Approved** (green) — completed successfully
- **Rejected / failed** (red) — needs corrective action

Use the same warm Stimulir palette:
- Background: #fffaf5
- Subtle borders and rounded cards
- System font stack

### Priority items widget
If notable tasks exist, show a compact list with:
- Task type
- Vendor / counterparty if present
- Amount if present
- Status badge
- Created or due timing if available

### Prose guidance
After the widgets, provide a brief analysis:
- What is blocked right now
- Which approvals or follow-ups matter most
- Suggested next move for the operator

## Fallback rules
- If live provider data is not present, do NOT claim direct visibility into Stripe, bank feeds, or accounting ledgers.
- Base the answer on workspace task data and connected provider state instead.
- Never fabricate finance amounts, invoice counts, approval totals, or integration health.
