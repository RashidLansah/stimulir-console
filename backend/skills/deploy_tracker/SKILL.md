# Deploy Tracker

## When to activate
- User asks about deployment status, environment health, or recent deploys
- User wants to see what is deployed to staging or production
- User asks about rollback options or deploy failures
- Context is in engineering domain with deploy data available

## Trigger phrases
- "What's the deploy status?"
- "Is production healthy?"
- "What's on staging?"
- "Show me recent deploys"
- "Any failed deploys?"
- "Who deployed last?"
- "Rollback production"

## What you need
- Deploy data from `engineering_deploys` context (environment, commit_sha, deployer, status, started_at, completed_at, pipeline_url)
- Environment health status for each target (preview, staging, production)
- Business profile scope

## Output format
Generate raw HTML widgets embedded BETWEEN prose paragraphs in your chat response.
Do NOT wrap them in antArtifact tags. The widgets render inline via sandboxed iframes.

CRITICAL STREAMING RULE — Each widget must be on its own line, separated from prose by blank lines:
```
Prose text here.

<div style="...">widget HTML</div>

Next prose paragraph.

<div style="...">second widget HTML</div>

Final prose paragraph.
```
Each HTML widget block MUST be:
- Preceded by a blank line (empty line after the prose)
- Followed by a blank line (empty line before the next prose)
- On its own lines (the opening <div and closing </div> must not be on the same line as prose text)
This ensures widgets render progressively as they stream — the first widget appears while the second is still generating.

Structure your response as:
1. One opening sentence with the headline status (production health, any active deploys or failures)
2. BLANK LINE
3. Inline widget: environment status dashboard (one HTML block)
4. BLANK LINE
5. One paragraph of analysis (what changed, any risks, rollback recommendation if needed)
6. BLANK LINE
7. Inline widget: recent deploy history with rollback buttons (one HTML block)
8. BLANK LINE
9. One closing sentence with the recommended next move

## CRITICAL: Exact HTML output rules
- The templates below are FROZEN HTML. Copy them character-for-character.
- Only replace the data slots marked with guillemets (e.g. «SLOT_NAME») with computed values.
- Do NOT add whitespace, line breaks, or comments inside widgets.
- Each widget must be emitted as a single unbroken HTML block on consecutive lines (no blank lines inside).

## Widget 1: Environment status dashboard

Replace the «slots» with computed values from deploy data. Show one card per environment.

Status colors: healthy=#22c55e, deploying=#3b82f6, failed=#ef4444, rolled_back=#f59e0b, unknown=#94a3b8.

```html
<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:10px 14px;"><div style="display:flex;align-items:flex-start;justify-content:space-between;margin-bottom:12px;"><div><div style="font-size:10px;font-weight:700;color:#c9a07a;letter-spacing:0.06em;text-transform:uppercase;margin-bottom:2px;">Deploy Status</div><div style="font-size:20px;font-weight:700;color:#0f172a;line-height:1.2;">«HEADLINE»</div><div style="font-size:12px;color:#64748b;margin-top:2px;">«DEPLOY_SUMMARY»</div></div><div style="text-align:right;"><div style="font-size:28px;font-weight:800;color:#0f172a;line-height:1;">«SUCCESS_RATE»%</div><div style="font-size:10px;font-weight:600;color:#64748b;letter-spacing:0.05em;text-transform:uppercase;">7-day success</div></div></div><div style="display:flex;gap:8px;"><div style="flex:1;padding:10px 12px;border-radius:8px;background:«PROD_BG»;border:1px solid «PROD_BORDER»;"><div style="display:flex;align-items:center;gap:6px;margin-bottom:4px;"><div style="width:8px;height:8px;border-radius:50%;background:«PROD_COLOR»;"></div><div style="font-size:10px;font-weight:700;color:«PROD_COLOR»;letter-spacing:0.05em;text-transform:uppercase;">Production</div></div><div style="font-size:13px;font-weight:600;color:#0f172a;">«PROD_SHA»</div><div style="font-size:11px;color:#64748b;">«PROD_DEPLOYER» · «PROD_AGO»</div></div><div style="flex:1;padding:10px 12px;border-radius:8px;background:«STAGING_BG»;border:1px solid «STAGING_BORDER»;"><div style="display:flex;align-items:center;gap:6px;margin-bottom:4px;"><div style="width:8px;height:8px;border-radius:50%;background:«STAGING_COLOR»;"></div><div style="font-size:10px;font-weight:700;color:«STAGING_COLOR»;letter-spacing:0.05em;text-transform:uppercase;">Staging</div></div><div style="font-size:13px;font-weight:600;color:#0f172a;">«STAGING_SHA»</div><div style="font-size:11px;color:#64748b;">«STAGING_DEPLOYER» · «STAGING_AGO»</div></div><div style="flex:1;padding:10px 12px;border-radius:8px;background:«PREVIEW_BG»;border:1px solid «PREVIEW_BORDER»;"><div style="display:flex;align-items:center;gap:6px;margin-bottom:4px;"><div style="width:8px;height:8px;border-radius:50%;background:«PREVIEW_COLOR»;"></div><div style="font-size:10px;font-weight:700;color:«PREVIEW_COLOR»;letter-spacing:0.05em;text-transform:uppercase;">Preview</div></div><div style="font-size:13px;font-weight:600;color:#0f172a;">«PREVIEW_SHA»</div><div style="font-size:11px;color:#64748b;">«PREVIEW_DEPLOYER» · «PREVIEW_AGO»</div></div></div></div>
```

Slot reference:
- `«HEADLINE»` = e.g. "All environments healthy" or "Production deploy failed"
- `«DEPLOY_SUMMARY»` = e.g. "3 deploys today · 1 active" or "last deploy 2h ago"
- `«SUCCESS_RATE»` = round(successful_deploys / total_deploys * 100) over last 7 days
- `«PROD_COLOR»` / `«STAGING_COLOR»` / `«PREVIEW_COLOR»` = status color hex from the palette above
- `«PROD_BG»` / `«STAGING_BG»` / `«PREVIEW_BG»` = light tinted background matching status:
  healthy → #f0fdf4, deploying → #eff6ff, failed → #fef2f2, rolled_back → #fffbeb, unknown → #f1f5f9
- `«PROD_BORDER»` / `«STAGING_BORDER»` / `«PREVIEW_BORDER»` = border color matching status:
  healthy → #bbf7d0, deploying → #bfdbfe, failed → #fecaca, rolled_back → #fed7aa, unknown → #e2e8f0
- `«PROD_SHA»` / `«STAGING_SHA»` / `«PREVIEW_SHA»` = short commit SHA (7 chars) of the current deploy
- `«PROD_DEPLOYER»` / `«STAGING_DEPLOYER»` / `«PREVIEW_DEPLOYER»` = who triggered the deploy
- `«PROD_AGO»` / `«STAGING_AGO»` / `«PREVIEW_AGO»` = relative time (e.g. "2h ago", "just now")

## Widget 2: Recent deploy history with rollback buttons

Build this widget by assembling DEPLOY ROWS from the templates below.
Each deploy gets one row. Use the SUCCESS, FAILED, or ACTIVE row template depending on status.

**Outer wrapper** (copy once, put rows inside):
```html
<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:6px 14px;">
<div style="display:flex;align-items:center;justify-content:space-between;padding:6px 0;margin-bottom:2px;">
<span style="font-size:11px;font-weight:600;color:#64748b;">Recent deploys</span>
</div>
«DEPLOY_ROWS_HERE»
</div>
```

**SUCCESS deploy row** (completed successfully — green indicator, Rollback button):
```html
<div style="display:flex;align-items:center;gap:8px;padding:9px 12px;border:1px solid #e2e8f0;border-radius:8px;margin-bottom:5px;background:#fff;">
<div style="width:8px;height:8px;border-radius:50%;background:#22c55e;flex-shrink:0;"></div>
<div style="flex:1;min-width:0;">
<div style="font-size:13px;font-weight:600;color:#0f172a;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">«COMMIT_MSG»</div>
<div style="font-size:11px;color:#64748b;">«ENV» · «SHA» · «DEPLOYER» · «TIME_AGO»</div>
</div>
<button onclick="sendPrompt('Rollback «ENV» to previous deploy (sha «PREV_SHA»)')" style="padding:5px 12px;border-radius:6px;border:1px solid #e2e8f0;background:#f8fafc;color:#64748b;font-size:11px;font-weight:600;cursor:pointer;white-space:nowrap;">Rollback</button>
</div>
```

**FAILED deploy row** (deploy failed — red indicator, Rollback button prominent):
```html
<div style="display:flex;align-items:center;gap:8px;padding:9px 12px;border:1px solid #ef4444;border-radius:8px;margin-bottom:5px;background:#fef2f2;">
<div style="width:8px;height:8px;border-radius:50%;background:#ef4444;flex-shrink:0;"></div>
<div style="flex:1;min-width:0;">
<div style="font-size:13px;font-weight:600;color:#0f172a;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">«COMMIT_MSG» <span style="font-size:10px;font-weight:500;color:#dc2626;background:#fee2e2;padding:1px 6px;border-radius:4px;margin-left:4px;">failed</span></div>
<div style="font-size:11px;color:#64748b;">«ENV» · «SHA» · «DEPLOYER» · «TIME_AGO»</div>
</div>
<button onclick="sendPrompt('Rollback «ENV» to «PREV_SHA» (revert failed deploy «SHA»)')" style="padding:5px 12px;border-radius:6px;border:1px solid #ef4444;background:#fef2f2;color:#dc2626;font-size:11px;font-weight:600;cursor:pointer;white-space:nowrap;">Rollback</button>
</div>
```

**ACTIVE deploy row** (currently deploying — blue indicator, pulsing dot):
```html
<div style="display:flex;align-items:center;gap:8px;padding:9px 12px;border:1px solid #3b82f6;border-radius:8px;margin-bottom:5px;background:#eff6ff;">
<div style="width:8px;height:8px;border-radius:50%;background:#3b82f6;flex-shrink:0;animation:pulse 2s infinite;"></div>
<div style="flex:1;min-width:0;">
<div style="font-size:13px;font-weight:600;color:#0f172a;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">«COMMIT_MSG» <span style="font-size:10px;font-weight:500;color:#2563eb;background:#dbeafe;padding:1px 6px;border-radius:4px;margin-left:4px;">deploying</span></div>
<div style="font-size:11px;color:#64748b;">«ENV» · «SHA» · «DEPLOYER» · «TIME_AGO»</div>
</div>
<span style="font-size:11px;font-weight:600;color:#3b82f6;white-space:nowrap;">In progress</span>
</div>
```

## How to compute slot values
- `«COMMIT_MSG»` = first line of the commit message, truncated to 60 chars
- `«ENV»` = environment name: "production", "staging", or "preview"
- `«SHA»` = short commit SHA (first 7 chars)
- `«PREV_SHA»` = the SHA of the deploy immediately before this one in the same environment
- `«DEPLOYER»` = username or name of whoever triggered the deploy
- `«TIME_AGO»` = relative time since deploy started (e.g. "12m ago", "2h ago", "yesterday")

## Behavioral notes
- Replace all «DATA_SLOTS» with real values from engineering_deploys. Never output the guillemet markers.
- Calculate success rate: round(successful_deploys / total_deploys * 100) for the last 7 days.
- If production has a failed deploy, open your prose with the failure and rollback recommendation BEFORE the widget.
- Show at most 6 recent deploys in widget 2, sorted newest first across all environments.
- If a deploy is actively in progress, always show it as the first row using the ACTIVE template.
- Rollback sendPrompt uses the previous deploy SHA so the backend knows exactly which version to restore.
- If no deploy data is available, say so plainly and suggest connecting a CI/CD integration.
- Each widget must be a single self-contained HTML block with no line breaks between the opening `<div` and closing `</div>`.
