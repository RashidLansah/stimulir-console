# Stimulir MCP servers

Two stdio Model Context Protocol servers that expose read-only slices of
Stimulir Console state to external clients (Claude Desktop, Cursor,
Continue.dev, anything that speaks MCP).

| Server | Module | Tools |
|---|---|---|
| **stimulir-platform** | `app.mcps.stimulir_platform.server` | `api_keys.list`, `byok.list` |
| **stimulir-observability** | `app.mcps.stimulir_observability.server` | `usage.summary` |

Both servers run as **separate processes** for blast-radius isolation, talk
to the same Postgres instance the FastAPI backend uses, and authenticate
every tool call via a per-call `stimulir_api_key` argument.

## Running locally

Activate the backend virtualenv first; the MCP package and the rest of the
backend code must be importable on the same `PYTHONPATH`.

```shell
cd backend
source venv/bin/activate

# Workspace admin server (read-only)
python -m app.mcps.stimulir_platform.server

# Usage telemetry server (read-only)
python -m app.mcps.stimulir_observability.server
```

The servers run on **stdio** — they speak JSON-RPC over `stdin`/`stdout` and
log diagnostics to `stderr`. Nothing is exposed over the network.

## Required environment

Both servers reuse `app.core.config.settings`, so they need the same env
file the FastAPI backend uses. At minimum:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | Postgres DSN (`postgresql+asyncpg://...`). |
| `SUPABASE_URL` | Required by `app.core.config.settings` import. |
| `SUPABASE_SERVICE_ROLE_KEY` | Same. |
| `INTEGRATION_ENCRYPTION_KEY` | Required because the BYOK model imports the crypto helper. |
| `SECRET_KEY` | Required by the settings module. |

In practice you can copy `backend/.env` into the shell that launches the
server. Anything that boots the FastAPI app will already have everything
the MCP server needs.

## Claude Desktop configuration

Add to `~/Library/Application Support/Claude/claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "stimulir-platform": {
      "command": "/absolute/path/to/backend/venv/bin/python",
      "args": ["-m", "app.mcps.stimulir_platform.server"],
      "cwd": "/absolute/path/to/backend",
      "env": {
        "DATABASE_URL": "postgresql+asyncpg://...",
        "SUPABASE_URL": "https://xxx.supabase.co",
        "SUPABASE_SERVICE_ROLE_KEY": "...",
        "INTEGRATION_ENCRYPTION_KEY": "...",
        "SECRET_KEY": "..."
      }
    },
    "stimulir-observability": {
      "command": "/absolute/path/to/backend/venv/bin/python",
      "args": ["-m", "app.mcps.stimulir_observability.server"],
      "cwd": "/absolute/path/to/backend",
      "env": {
        "DATABASE_URL": "postgresql+asyncpg://...",
        "SUPABASE_URL": "https://xxx.supabase.co",
        "SUPABASE_SERVICE_ROLE_KEY": "...",
        "INTEGRATION_ENCRYPTION_KEY": "...",
        "SECRET_KEY": "..."
      }
    }
  }
}
```

Restart Claude Desktop. The tools appear in the tools menu prefixed with
the server name (`stimulir-platform__api_keys.list`, etc).

## Authentication model

There is **no server-level bearer**. Every tool call accepts a
`stimulir_api_key` argument (an `hyb_*` token issued by `POST
/api/v1/workspace/api-keys`). The server hashes the presented key with
blake3 and looks it up in `api_keys.api_key_hash`. The matched row's
`business_profile_id` scopes the response.

Because the bearer is per-call, **one Claude Desktop config can serve
multiple workspaces** — just pass a different `stimulir_api_key` to each
tool call. Revoked keys (`revoked_at != NULL`) and unknown keys both
resolve to `{"error": "invalid_api_key"}`.

Secrets returned by the underlying tables (`api_key_hash`,
`encrypted_secret`) are **never** included in tool output. Each handler
serialises rows through an explicit field allowlist rather than reflective
`__dict__` access.

## Tool reference

### `api_keys.list`

```jsonc
// input
{
  "stimulir_api_key": "hyb_...",
  "include_revoked": false              // optional, default false
}

// output
{
  "api_keys": [
    {
      "id": "uuid",
      "name": "Production CI",
      "prefix": "hyb_abc...",
      "env": "prod",
      "created_at": "2026-05-01T12:00:00+00:00",
      "last_used_at": "2026-05-20T08:14:22+00:00",
      "revoked_at": null,
      "is_active": true
    }
  ]
}
```

### `byok.list`

```jsonc
// input
{
  "stimulir_api_key": "hyb_..."
}

// output — only rows with status='active' are returned
{
  "byok_credentials": [
    {
      "id": "uuid",
      "provider": "openai",
      "label": "Prod OpenAI key",
      "status": "active",
      "last_verified_at": "2026-05-20T08:14:22+00:00",
      "created_at": "2026-05-01T12:00:00+00:00"
    }
  ]
}
```

### `usage.summary`

```jsonc
// input
{
  "stimulir_api_key": "hyb_...",
  "window": "month",                    // day | week | month, default month
  "group_by": "provider"                // provider | model | mode, default provider
}

// output
{
  "window": "month",
  "group_by": "provider",
  "period_start": "2026-05-01T00:00:00+00:00",
  "period_end":   "2026-06-01T00:00:00+00:00",
  "groups": [
    {
      "key": "openai",
      "requests": 1234,
      "input_tokens": 56000,
      "output_tokens": 12000,
      "cost_pence": 4520
    }
  ]
}
```

Cost is rounded to integer **pence** (×100) so downstream tooling never
sees floats. Windows are UTC-bounded; `day` = today midnight to tomorrow
midnight, `week` = previous 7 days to today's midnight, `month` = first of
the calendar month to first of the next month.
