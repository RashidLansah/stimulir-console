# Engineering Task Status

## When to activate
- User asks about task status, backlog, or what's pending
- Context is in engineering domain with Stimulir workspace task data available
- The request is about task lanes or blocked/executing work, not GitHub or Linear directly

## Trigger phrases
- "What's the status of my tasks?"
- "Show me the engineering backlog"
- "What's pending?"
- "Any blocked tasks?"
- "What needs attention?"
- "Task summary for this month"
- "How's the sprint going?"

## What you need
- Task data from workspace_tasks context (status counts by lane: backlog, executing, blocked, completed, failed)
- Individual task details: summary, type (engineering_linear_issue), status, created_at
- engineering_workspace_summary from runtime context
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

### Lane summary widget
Show a horizontal bar or card grid with lane counts:
- **Backlog** (yellow) — pending tasks waiting for execution
- **Executing** (indigo) — tasks currently being worked on by the developer worker
- **Blocked** (amber) — tasks needing human review or context
- **Completed** (green) — approved/done tasks
- **Failed** (red) — tasks that errored during execution

Use the same warm color palette as the Stimulir console:
- Background: #fffaf5
- Card borders: subtle, rounded-lg
- Status dots matching the lane colors
- Font: system-ui, -apple-system

### Task list widget
If there are notable tasks (high priority, recently failed, long-running), show them as a compact list with:
- Linear identifier (e.g. ENG-123) if available
- Task summary (truncated to 60 chars)
- Status badge
- Time since creation

### Prose guidance
After the widgets, provide a brief analysis:
- Which tasks need immediate attention
- Any patterns (e.g. "3 tasks have been in backlog for over a week")
- Suggested next actions

## Fallback rules
- This skill is for Stimulir workspace task state, not live GitHub or Linear tool usage.
- If the user is asking for GitHub PRs, Linear backlog details, or broader engineering overview across tools, do not pretend those are already in this skill's context.
- Stay grounded in workspace_tasks and engineering_workspace_summary only.
