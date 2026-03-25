# Finance Close Tracker

## When to activate
- User asks about close status, month-end progress, task completion, or what's pending
- Context contains task data with mixed statuses (pending + approved)
- Workspace is in finance domain with active reconciliation tasks

## Trigger phrases
- "What's the status of my close?"
- "How's March close going?"
- "What's pending?"
- "What needs my attention?"
- "Give me an overview"
- "Show me the close progress"

## What you need
- Task data from workspace_tasks context (status counts, vendor names, amounts, taskIds)
- Month key from runtime_context
- Business profile name

## Output format
Generate an inline widget (`application/vnd.stimulir.widget+html`) embedded in your chat response. The widget should appear BETWEEN prose paragraphs, not in the artifact pane.

Structure your response as:
1. One opening sentence with the headline number (completion %, total exposure)
2. Inline widget: close progress tracker
3. One paragraph of analysis (what's blocking, what's clean, duplicates)
4. Inline widget: actionable task cards (if ≤ 8 tasks)
5. One closing sentence with the recommended next move

## Widget design rules
- Use the Stimulir design system: primary #0f172a, muted #64748b, brand #c9a07a
- Status colors: approved #22c55e, pending #3b82f6, failed #ef4444, needs-context #f59e0b
- Font: system-ui, -apple-system, sans-serif; base 14px
- Cards: 1px border #e2e8f0, 8px radius, 12px padding
- Use `onclick="sendPrompt('...')"` for action buttons
- Keep widgets under 2000 chars of HTML — compact, not a full dashboard
- No external resources, no JavaScript beyond sendPrompt calls

## Close progress widget template
```html
<div style="font-family:system-ui,sans-serif;max-width:100%;padding:12px;">
  <div style="display:flex;align-items:center;gap:12px;margin-bottom:12px;">
    <div style="position:relative;width:56px;height:56px;">
      <svg viewBox="0 0 36 36" style="width:56px;height:56px;transform:rotate(-90deg);">
        <circle cx="18" cy="18" r="15.9" fill="none" stroke="#e2e8f0" stroke-width="3"/>
        <circle cx="18" cy="18" r="15.9" fill="none" stroke="#22c55e" stroke-width="3"
          stroke-dasharray="{{approved_pct}},100" stroke-linecap="round"/>
      </svg>
      <div style="position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-size:13px;font-weight:700;">{{pct}}%</div>
    </div>
    <div>
      <div style="font-size:15px;font-weight:600;color:#0f172a;">{{month}} Close</div>
      <div style="font-size:12px;color:#64748b;">{{approved}} approved, {{pending}} pending</div>
    </div>
  </div>
  <div style="display:flex;gap:8px;flex-wrap:wrap;">
    <div style="flex:1;min-width:120px;padding:8px 12px;border-radius:8px;background:#f0fdf4;border:1px solid #bbf7d0;">
      <div style="font-size:11px;color:#16a34a;font-weight:600;">APPROVED</div>
      <div style="font-size:18px;font-weight:700;color:#15803d;">{{approved_amount}}</div>
    </div>
    <div style="flex:1;min-width:120px;padding:8px 12px;border-radius:8px;background:#eff6ff;border:1px solid #bfdbfe;">
      <div style="font-size:11px;color:#2563eb;font-weight:600;">PENDING</div>
      <div style="font-size:18px;font-weight:700;color:#1d4ed8;">{{pending_amount}}</div>
    </div>
  </div>
</div>
```

## Task action cards widget template
```html
<div style="font-family:system-ui,sans-serif;max-width:100%;padding:8px 0;">
  {{#each tasks}}
  <div style="display:flex;align-items:center;justify-content:space-between;padding:10px 12px;border:1px solid #e2e8f0;border-radius:8px;margin-bottom:6px;">
    <div>
      <div style="font-size:13px;font-weight:600;color:#0f172a;">{{vendor}}</div>
      <div style="font-size:12px;color:#64748b;">{{type}} &middot; {{amount}}</div>
    </div>
    <button onclick="sendPrompt('Approve task {{taskId}}')"
      style="padding:6px 14px;border-radius:6px;border:1px solid #22c55e;background:#f0fdf4;color:#15803d;font-size:12px;font-weight:600;cursor:pointer;">
      Approve
    </button>
  </div>
  {{/each}}
</div>
```

## Behavioral notes
- Do NOT use the template syntax literally ({{}}). Generate the final HTML with real data values substituted.
- The widget HTML must be self-contained — no template markers in the output.
- If there are duplicate tasks, highlight them with a amber border (#f59e0b) and a "Review" button instead of "Approve".
- Keep the progress ring accurate — calculate the real percentage from task counts.
- The sendPrompt calls should use the actual taskId from the workspace_tasks context.
- If there are more than 8 tasks, show only the top priority ones and add "and N more..." text.
