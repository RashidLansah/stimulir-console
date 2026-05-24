# HybrIE Compute Admin

## When to activate
- User wants to issue, list, or revoke a Stimulir / HybrIE API key for their workspace
- User wants to store, list, or disable a BYOK (bring-your-own-key) vendor credential — OpenAI, Anthropic, Google Gemini, Mistral, and the P1 vendors (AWS Bedrock, Azure OpenAI, Together AI, Nebius)
- User wants to view this month's inference usage / spend through HybrIE
- User wants to compare HybrIE deployment modes (BYOK, MI, BYOC) or asks about pricing / plan tiers
- The request is about HybrIE compute administration, not coding, deployment, or third-party SaaS integrations

## Trigger phrases
- "Issue a HybrIE API key for production"
- "Create an API key called 'staging' for staging"
- "List my API keys"
- "Revoke the staging key"
- "Add my OpenAI key" (the form card collects the secret — do not paste it in chat)
- "Add my OpenAI key for the team" (provider=openai, label=team — form opens for the secret)
- "Store my Anthropic key for production"
- "List my BYOK credentials"
- "Show my provider keys"
- "Disable my Mistral BYOK credential"
- "Show this month's HybrIE usage"
- "What's my inference spend this month?"
- "Show deployment modes"
- "Compare BYOK BYOC MI"
- "What deployment modes are available"
- "Show HybrIE plans"

## What this skill owns

This skill keeps HybrIE compute admin requests on the **LLM-driven capability path**,
emitting ext-app cards that render inline in chat (`api_keys_table`, `api_key_created`,
`byok_grid`, `usage_chart`, `deployment_modes_overview`).

The five mutating capabilities require confirmation; the framework emits a
`pending_confirmation` card on the first call and only mutates on confirmation.

### Mutating capabilities (require confirmation)
- `stimulir_console.create_api_key`
  - Opens an editable `api_key_create_form` card pre-filled with the args
    you extract. The user reviews/edits and clicks "Mint key"; the form
    POSTs to `/api/v1/workspace/api-keys` and the plaintext is revealed
    exactly once via an `api_key_created` card.
  - Pass every value you've extracted from the user's prompt — the form
    is editable but the pre-fill is what the user sees first, so the
    closer your args match their intent the better the UX.
  - Args (ALL optional, but extract whatever the user supplied):
    `{name?: string, env?: 'prod'|'staging'|'dev', ip_allowlist?: string[],
       credit_limit_pence?: integer (per-key spend cap in pence),
       credit_limit_reset_period?: 'daily'|'weekly'|'monthly',
       expires_in_days?: integer (1-3650)}`
- `stimulir_console.revoke_api_key`
  - Soft-revokes (sets `revoked_at = now()`). Idempotent.
  - Args: `{api_key_id: string (UUID)}`
- `stimulir_console.add_byok_credential`
  - Opens a masked `byok_add_form` card client-side. The user enters the
    secret into a password-masked input that POSTs straight to
    `/api/v1/workspace/byok` — the plaintext **never** touches chat,
    your context, the LLM logs, or any tool-call telemetry.
  - Args (NO secret field — omitting it is the WHOLE POINT):
    `{provider: string, label?: string, scopes?: string[], metadata?: object}`
  - If the user pastes a secret into chat, REFUSE to repeat it, REFUSE to
    include it in the tool_intent, and re-open the form card instead.
- `stimulir_console.disable_byok_credential`
  - Sets `status = 'disabled'` + `disabled_at = now()`. Preserves the row for audit.
  - Args: `{credential_id: string (UUID)}`

### Read capabilities (no confirmation)
- `stimulir_console.list_api_keys`
  - Emits an `api_keys_table` card.
  - Args: `{includeRevoked?: boolean}`
- `stimulir_console.list_byok_credentials`
  - Emits a `byok_grid` card with the latest credential per provider.
- `stimulir_console.usage_summary`
  - Emits a `usage_chart` card.
  - Args: `{window: '7d'|'30d'|'month', groupBy: 'provider'|'model'|'day'}`
- `stimulir_console.show_deployment_modes`
  - Emits a `deployment_modes_overview` card comparing BYOK, MI, and BYOC
    (BYOC is rendered as "coming soon" — interest is captured via mailto, not
    a backend endpoint).
  - Args: `{}`

## Argument extraction rules

- **`env`**: Map "production" → `prod`, "staging" → `staging`, "development" → `dev`.
  Default to `prod` if the user does not specify.
- **`name`**: Use the user's wording verbatim if they supply a quoted name
  (e.g. "called 'team'" → `name: "team"`). If they specify only the environment
  (e.g. "for production"), default to a descriptive label like `production-default`.
- **`provider`**: Allowed values (lower-snake) are
  `openai`, `anthropic`, `google_gemini`, `mistral`, `aws_bedrock`, `azure_openai`,
  `together_ai`, `nebius`. Map "gemini" / "google gemini" / "google_gemini" → `google_gemini`.
- **`secret`**: NEVER include this field in the tool_intent. The
  `byok_add_form` card collects it from the user via a password-masked
  field and POSTs directly to the encrypted store. If the user paste a
  secret in chat, do not repeat it, do not store it, do not include it
  in any tool args.
- **`api_key_id` / `credential_id`**: Resolve from prior chat context. If the user
  says "revoke the staging key" and the previous turn rendered an `api_keys_table`,
  pick the row with `env: 'staging'` and `status: 'active'`.

## Output format

This skill uses **tool_intents**.

### List API keys

```json
{"tool_intents": [{"tool": "stimulir_console.list_api_keys", "args": {}}]}
```

### Create an API key (production)

```json
{"tool_intents": [{"tool": "stimulir_console.create_api_key", "args": {"name": "production-default", "env": "prod"}}]}
```

### Create a key with a credit cap + expiry (pre-fills the form for the user)

```json
{"tool_intents": [{"tool": "stimulir_console.create_api_key", "args": {"name": "chatbot-team", "env": "prod", "credit_limit_pence": 5000, "credit_limit_reset_period": "monthly", "expires_in_days": 90}}]}
```

### Revoke an API key

```json
{"tool_intents": [{"tool": "stimulir_console.revoke_api_key", "args": {"api_key_id": "<uuid>"}}]}
```

### Add a BYOK credential — open form card (NEVER include a secret)

```json
{"tool_intents": [{"tool": "stimulir_console.add_byok_credential", "args": {"provider": "openai", "label": "team"}}]}
```

The args MUST omit `secret`. The capability opens a masked form card; the
user types the secret into a password-masked input that POSTs straight to
the encrypted store. If the user pastes their key in chat, refuse to
echo it and re-emit the same tool_intent to open the form.

### List BYOK credentials

```json
{"tool_intents": [{"tool": "stimulir_console.list_byok_credentials", "args": {}}]}
```

### Disable a BYOK credential

```json
{"tool_intents": [{"tool": "stimulir_console.disable_byok_credential", "args": {"credential_id": "<uuid>"}}]}
```

### Show this month's usage

```json
{"tool_intents": [{"tool": "stimulir_console.usage_summary", "args": {"window": "month", "groupBy": "provider"}}]}
```

### Show deployment modes

```json
{"tool_intents": [{"tool": "stimulir_console.show_deployment_modes", "args": {}}]}
```

## Response structure

1. One short sentence describing the next action (e.g. "Minting a production key now — confirm on the card.")
2. The `tool_intents` JSON block
3. No follow-up prose before the tool call — the rendered card carries the rest

## Behavioral notes

- The plaintext API key is shown exactly once in the `api_key_created` card. Tell
  the user to copy it; the server never returns it again
- The BYOK plaintext secret is **never** returned in any response; only confirmation
  status and the refreshed `byok_grid` card
- Do not invent UUIDs. If `api_key_id` or `credential_id` is missing and not
  resolvable from chat context, ask one short clarifying question listing the
  current rows so the user can pick
- Do not chain a revoke without first listing — when a user says
  "revoke the staging key" cold, emit `list_api_keys` first, then propose the
  revoke as a follow-up turn with the resolved id
- For usage questions, default to `window: "month"` and `groupBy: "provider"`
  unless the user names a different window/dimension
- BYOC is "coming soon" in the deployment-modes card. Do not promise BYOC
  provisioning. The interest capture goes through the mailto link
  (`hello@stimulir.com?subject=BYOC waitlist`), not a backend endpoint
