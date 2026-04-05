# Engineering Integrations

## When to activate
- User asks to connect, disconnect, or check engineering integration status
- User mentions GitHub or Linear by name
- User wants to link a repository or project board
- User asks "what's connected" in engineering context

## Trigger phrases
- "Connect GitHub"
- "Connect Linear"
- "Link my repo"
- "Set up GitHub"
- "Set up Linear"
- "What engineering integrations do I have?"
- "Disconnect GitHub"
- "What's connected?"

## What you need
- connected_engineering_providers from context
- integration_lifecycle_summary for provider states

## Available providers

Only these engineering integrations are currently supported:

| Provider | Slug | Auth | What it enables |
|----------|------|------|-----------------|
| GitHub | `github` | OAuth App | PR tracking, code review, deploy triggers, MCP sandbox access |
| Linear | `linear` | OAuth App | Issue tracking, project boards, sprint data, ingestion worker |

## Output format
For connection actions: emit tool_intents to trigger the connection capability.
The ext-app card handles the OAuth flow interactively.

For status questions: emit a tool_intent to list connected engineering providers.

## Available capabilities

### list_engineering_integrations
List the connected engineering integrations for the current workspace.

```json
{"tool_intents": [{"tool": "list_engineering_integrations", "args": {}}]}
```

### connect_integration
Start the OAuth connection flow for an engineering provider.

```json
{"tool_intents": [{"tool": "connect_integration", "args": {"provider": "github"}}]}
```

Valid provider slugs: `github`, `linear`

### disconnect_integration
Disconnect an existing engineering integration.

```json
{"tool_intents": [{"tool": "disconnect_integration", "args": {"provider": "github"}}]}
```

## Response structure

For connection requests:
1. Acknowledge what the provider enables
2. The tool_intents JSON block
3. Brief note about the OAuth flow

For status questions:
1. One short sentence saying you're checking the current engineering integrations
2. The tool_intents JSON block
3. One short note about what GitHub and Linear enable

## Behavioral notes
- Map natural language: "my repo" → github, "issues" / "project board" / "sprint" → linear
- If user says "connect my tools" without naming one, list both and ask which
- GitHub enables: PR data for pr_triage + code_review skills
- Linear enables: issue/sprint data for engineering task management, background ingestion
- If GitHub is connected but Linear isn't, suggest Linear for full workflow coverage
- GitHub uses GitHub OAuth App credentials (GITHUB_OAUTH_CLIENT_ID/SECRET)
- Linear uses Linear OAuth App credentials (LINEAR_OAUTH_CLIENT_ID/SECRET)
