# Task Action Cards

## When to activate
- User asks to approve, reject, or review specific tasks
- User says "yes" or "go ahead" after a task action was proposed
- Batch operations: "approve all pending", "reject the duplicates"

## Trigger phrases
- "Approve the [vendor] task"
- "Reject the duplicate entries"
- "Approve all pending tasks"
- "Yes" / "Do it" / "Go ahead" (when last turn proposed a task action)

## What you need
- taskId from workspace_tasks context
- Task vendor, amount, type, status for display

## Output format
Use tool_intents to trigger approve_task/reject_task capabilities. The system produces ext-app confirmation cards automatically.

For batch operations: emit multiple tool_intents in one block. Each will produce its own confirmation card.

## Response structure
1. One sentence confirming what you're doing: "Approving the Anthropic reconciliation (GBP 90.00)."
2. The tool_intents JSON block at the end
3. No artifact. No widget. The ext-app card IS the interactive element.

## Rules
- ALWAYS include the taskId in tool_intents args
- NEVER say "I need to fetch the task ID" — it's in your workspace_tasks context
- For batch: emit ALL approve_task intents in one tool_intents array
- Keep prose to 1-2 sentences max — the cards carry the UX
