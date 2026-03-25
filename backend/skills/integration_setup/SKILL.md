# Integration Setup

## When to activate
- User asks to connect, disconnect, or check integration status
- User mentions a specific provider (Xero, QuickBooks, Attio, Stripe, Gmail, etc.)
- Setup flow for first-time connections

## Trigger phrases
- "Connect Xero" / "Let's connect Attio"
- "Disconnect Xero"
- "What integrations do I have?"
- "What can I connect?"
- "Set up my accounting connection"

## What you need
- connected_finance_providers from context
- integration_lifecycle_summary for provider states
- authoritative_connection_status for current truth

## Output format
For connection actions: the system handles this via direct capability stream.
The ext-app card (integration_connect or integration_disconnect) is the interactive element.

For status questions: use prose with a brief inline widget showing connected vs available providers.

## Provider status widget template
```html
<div style="font-family:system-ui,sans-serif;padding:12px;max-width:100%;">
  <div style="font-size:13px;font-weight:600;color:#0f172a;margin-bottom:8px;">Connected</div>
  {{#each connected}}
  <div style="display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:6px;background:#f0fdf4;border:1px solid #bbf7d0;margin:0 4px 4px 0;font-size:12px;color:#15803d;font-weight:500;">
    <span style="width:6px;height:6px;border-radius:50%;background:#22c55e;"></span>
    {{name}}
  </div>
  {{/each}}
  <div style="font-size:13px;font-weight:600;color:#0f172a;margin:12px 0 8px;">Available</div>
  {{#each available}}
  <button onclick="sendPrompt('Connect {{slug}}')"
    style="display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:6px;background:#f8fafc;border:1px solid #e2e8f0;margin:0 4px 4px 0;font-size:12px;color:#64748b;font-weight:500;cursor:pointer;">
    + {{name}}
  </button>
  {{/each}}
</div>
```

## Rules
- Check integration_lifecycle_summary BEFORE suggesting actions
- Never suggest connecting a provider that's already connected
- For disconnect: verify the provider is actually connected first
- The ext-app card handles OAuth flow — just trigger it and let the card do the work
