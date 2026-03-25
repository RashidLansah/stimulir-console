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
Generate raw HTML widgets embedded BETWEEN prose paragraphs in your chat response.
Do NOT wrap them in antArtifact tags. The widgets render inline via sandboxed iframes.

CRITICAL STREAMING RULE — Each widget must be on its own line, separated from prose by blank lines:
```
Prose text here.

<div style="...">widget HTML all on one line</div>

Next prose paragraph here.

<div style="...">second widget HTML all on one line</div>

Final prose paragraph.
```
Each HTML widget block MUST be:
- Preceded by a blank line (empty line after the prose)
- Followed by a blank line (empty line before the next prose)
- On its own lines (the opening <div and closing </div> must not be on the same line as prose text)
This ensures widgets render progressively as they stream — the first widget appears while the second is still generating.

Structure your response as:
1. One opening sentence with the headline number (completion %, total exposure)
2. BLANK LINE
3. Inline widget: close progress dashboard (one HTML block)
4. BLANK LINE
5. One paragraph of analysis (what's blocking, what's clean, duplicates flagged)
6. BLANK LINE
7. Inline widget: actionable task cards with batch controls (one HTML block)
8. BLANK LINE
9. One closing sentence with the recommended next move

## CRITICAL: Exact HTML output rules
- The templates below are FROZEN HTML. Copy them character-for-character.
- Only replace the 6 data slots: «PERCENT», «MONTH_YEAR», «N_APPROVED», «N_PENDING», «APPROVED_AMOUNT», «PENDING_AMOUNT»
- The strings "APPROVED" and "PENDING" are label constants baked into the template. Do NOT type these words yourself — they are already there.
- Do NOT add whitespace, line breaks, or comments. Do NOT change colors, fonts, or sizes.
- Each widget must be emitted as a single unbroken HTML block on consecutive lines (no blank lines inside).

## Widget 1: Close progress dashboard

Output this HTML block exactly. Replace ONLY the 6 «slots» with computed values.

```html
<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:8px 0;"><div style="display:flex;align-items:center;gap:14px;margin-bottom:14px;"><div style="position:relative;width:52px;height:52px;flex-shrink:0;"><svg viewBox="0 0 36 36" width="52" height="52" style="transform:rotate(-90deg)"><circle cx="18" cy="18" r="15.9" fill="none" stroke="#e2e8f0" stroke-width="2.5"/><circle cx="18" cy="18" r="15.9" fill="none" stroke="#22c55e" stroke-width="2.5" stroke-dasharray="«PERCENT»,100" stroke-linecap="round"/></svg><div style="position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-size:12px;font-weight:700;color:#0f172a;">«PERCENT»%</div></div><div><div style="font-size:14px;font-weight:600;color:#0f172a;line-height:1.3;">«MONTH_YEAR» Close</div><div style="font-size:12px;color:#64748b;line-height:1.3;">«N_APPROVED» approved · «N_PENDING» pending</div></div></div><div style="display:flex;gap:8px;"><div style="flex:1;padding:10px 12px;border-radius:8px;background:#f0fdf4;border:1px solid #bbf7d0;"><div style="font-size:10px;font-weight:700;color:#16a34a;letter-spacing:0.05em;margin-bottom:2px;">APPROVED</div><div style="font-size:17px;font-weight:700;color:#15803d;">«APPROVED_AMOUNT»</div></div><div style="flex:1;padding:10px 12px;border-radius:8px;background:#eff6ff;border:1px solid #bfdbfe;"><div style="font-size:10px;font-weight:700;color:#2563eb;letter-spacing:0.05em;margin-bottom:2px;">PENDING</div><div style="font-size:17px;font-weight:700;color:#1d4ed8;">«PENDING_AMOUNT»</div></div></div></div>
```

Example with real data (for reference only — do not include this in output):
`«PERCENT»`→`29` `«MONTH_YEAR»`→`March 2026` `«N_APPROVED»`→`2` `«N_PENDING»`→`5` `«APPROVED_AMOUNT»`→`GBP 108.56` `«PENDING_AMOUNT»`→`GBP 257.10`

## Widget 2: Task action cards with batch controls

Build this widget by assembling TASK ROWS from the row templates below.
Each task gets one row. Use the CLEAN row or FLAGGED row template depending on whether
the task is a suspected duplicate.

**Outer wrapper** (copy once, put rows inside):
```html
<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:4px 0;">
<div style="display:flex;align-items:center;justify-content:space-between;padding:6px 0;margin-bottom:2px;">
<label style="display:flex;align-items:center;gap:6px;font-size:11px;font-weight:600;color:#64748b;cursor:pointer;">
<input type="checkbox" id="sa" onchange="document.querySelectorAll('.tc').forEach(c=>{c.checked=this.checked});ub()" style="width:15px;height:15px;accent-color:#c9a07a;cursor:pointer;"/>Select all
</label>
<div id="ab" style="display:none;gap:6px;align-items:center;">
<span id="sc" style="font-size:11px;color:#64748b;"></span>
<button onclick="ba('approve')" style="padding:5px 12px;border-radius:6px;border:1px solid #22c55e;background:#f0fdf4;color:#15803d;font-size:11px;font-weight:600;cursor:pointer;">Approve</button>
<button onclick="ba('reject')" style="padding:5px 12px;border-radius:6px;border:1px solid #ef4444;background:#fef2f2;color:#dc2626;font-size:11px;font-weight:600;cursor:pointer;">Reject</button>
</div>
</div>
«TASK_ROWS_HERE»
<script>
function gs(){return[...document.querySelectorAll('.tc:checked')].map(c=>c.value)}
function ub(){var n=gs().length;var b=document.getElementById('ab');b.style.display=n>0?'flex':'none';document.getElementById('sc').textContent=n+' selected';}
function ba(a){var ids=gs();if(!ids.length)return;sendPrompt((a==='approve'?'Approve':'Reject')+' tasks '+ids.join(', '));}
</script>
</div>
```

**CLEAN task row** (no issues — green Approve button):
```html
<div style="display:flex;align-items:center;gap:8px;padding:9px 12px;border:1px solid #e2e8f0;border-radius:8px;margin-bottom:5px;background:#fff;">
<input type="checkbox" class="tc" value="«TASK_ID»" onchange="ub()" style="width:15px;height:15px;accent-color:#c9a07a;cursor:pointer;flex-shrink:0;"/>
<div style="flex:1;min-width:0;">
<div style="font-size:13px;font-weight:600;color:#0f172a;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">«VENDOR_NAME»</div>
<div style="font-size:11px;color:#64748b;">«TASK_TYPE» · «AMOUNT»</div>
</div>
<button onclick="sendPrompt('Approve «VENDOR_NAME» — «AMOUNT» (task «TASK_ID»)')" style="padding:5px 12px;border-radius:6px;border:1px solid #22c55e;background:#f0fdf4;color:#15803d;font-size:11px;font-weight:600;cursor:pointer;white-space:nowrap;">Approve</button>
</div>
```

**FLAGGED task row** (duplicate/anomaly — amber Review button, highlighted background):
```html
<div style="display:flex;align-items:center;gap:8px;padding:9px 12px;border:1px solid #f59e0b;border-radius:8px;margin-bottom:5px;background:#fefce8;">
<input type="checkbox" class="tc" value="«TASK_ID»" onchange="ub()" style="width:15px;height:15px;accent-color:#c9a07a;cursor:pointer;flex-shrink:0;"/>
<div style="flex:1;min-width:0;">
<div style="font-size:13px;font-weight:600;color:#0f172a;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">«VENDOR_NAME» <span style="font-size:10px;font-weight:500;color:#d97706;background:#fef3c7;padding:1px 6px;border-radius:4px;margin-left:4px;">duplicate</span></div>
<div style="font-size:11px;color:#64748b;">«TASK_TYPE» · «AMOUNT»</div>
</div>
<button onclick="sendPrompt('Review «VENDOR_NAME» — «AMOUNT» (task «TASK_ID»)')" style="padding:5px 12px;border-radius:6px;border:1px solid #f59e0b;background:#fef3c7;color:#b45309;font-size:11px;font-weight:600;cursor:pointer;white-space:nowrap;">Review</button>
</div>
```

## How to detect duplicates
A task is a suspected duplicate when:
- Same vendor name appears 2+ times in the pending queue
- Same amount for the same vendor
Mark ALL instances of a duplicate pair as FLAGGED (both rows get the amber template).

## Behavioral notes
- Replace «DATA_SLOTS» with real values from workspace_tasks. Never output the « » markers.
- APPROVED and PENDING labels are hardcoded in the template — do not retype them.
- Calculate percentage: round(approved_count / total_count * 100)
- Use short task ID (first 8 chars) in sendPrompt calls, but include the vendor name and amount for readability:
  `sendPrompt('Approve Anthropic, PBC — GBP 90.00 (task 5a2c3728)')` — the user sees a human-readable message, the backend parses the task ID from the parenthetical.
- If more than 8 pending tasks, show the top 8 and add a text line: "and N more tasks not shown."
- The batch action bar appears automatically via JavaScript when checkboxes are ticked — do not modify the script.
- Each widget must be a single self-contained HTML block with no line breaks between the opening `<div` and closing `</div>`.
