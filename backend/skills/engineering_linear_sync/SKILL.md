# Engineering Linear Sync

## When to activate
- User asks to manually sync or refresh Linear issues for the current engineering workspace
- User wants to pull the latest Linear backlog into Stimulir before reviewing engineering tasks

## Trigger phrases
- "sync linear"
- "refresh linear"
- "sync linear issues"
- "refresh the linear backlog"
- "pull the latest issues from linear"

## Output format
This skill uses **tool_intents**.

Write one short sentence saying you are syncing the latest Linear issues, then emit a JSON block with the manual sync tool call.

## Available capability

### sync_linear_issues
Use this to manually sync the current workspace's Linear issues.

```json
{"tool_intents": [{"tool": "sync_linear_issues", "args": {}}]}
```

## Behavioral notes
- Prefer the explicit sync tool over generic prose.
- If Linear is not connected, let the tool surface the connect flow.
- After sync completes, the operator can ask for an updated engineering overview or backlog summary.
