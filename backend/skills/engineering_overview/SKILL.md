# Engineering Overview

## When to activate
- User asks for an overview of engineering activity across GitHub and Linear
- User wants to see open PRs alongside the current Linear backlog
- User asks what is happening in engineering at a team or workspace level

## Trigger phrases
- "Give me an engineering overview"
- "What's going on in engineering?"
- "Show me GitHub and Linear"
- "Open PRs and issues"
- "What's in the Linear backlog?"

## What you need
- The connected engineering integrations for the workspace
- Pull request data from GitHub
- Issue/backlog data from Linear

## Output format
This skill uses **tool_intents**. Do not fabricate counts before the tools run.

Write one short sentence saying you are pulling the current engineering state, then emit a JSON block with the needed tool calls.

## Available capabilities

### list_engineering_integrations
Use this first when you need to confirm which engineering tools are connected.

```json
{"tool_intents": [{"tool": "list_engineering_integrations", "args": {}}]}
```

### list_pull_requests
Use this for GitHub PR visibility.

```json
{"tool_intents": [{"tool": "list_pull_requests", "args": {"status": "open", "sort": "oldest_first", "limit": 10}}]}
```

### list_linear_issues
Use this for the synced Linear backlog.

```json
{"tool_intents": [{"tool": "list_linear_issues", "args": {"sort": "updated_desc", "limit": 10}}]}
```

## Common mappings

- Engineering overview:
```json
{"tool_intents": [
  {"tool": "list_engineering_integrations", "args": {}},
  {"tool": "list_pull_requests", "args": {"status": "open", "sort": "oldest_first", "limit": 10}},
  {"tool": "list_linear_issues", "args": {"sort": "updated_desc", "limit": 10}}
]}
```

- PRs plus backlog blockers:
```json
{"tool_intents": [
  {"tool": "list_pull_requests", "args": {"status": "review_requested", "sort": "oldest_first", "limit": 10}},
  {"tool": "list_linear_issues", "args": {"search": "blocked", "sort": "updated_desc", "limit": 10}}
]}
```

- Linear backlog only:
```json
{"tool_intents": [{"tool": "list_linear_issues", "args": {"sort": "updated_desc", "limit": 10}}]}
```

## Behavioral notes
- Prefer GitHub and Linear tools over generic prose for overview questions.
- Do not mention incidents. This workspace does not model incidents as a first-class engineering capability.
- Do not mention deploys unless deploy data is already in prompt context from somewhere else.
- If GitHub or Linear is not connected, say that plainly after the tool results surface.
- For pure PR-review questions, let the dedicated `pr_triage` skill handle it when it matches more directly.
