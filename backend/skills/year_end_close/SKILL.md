# Year-End Close

## When to activate
- User asks about year-end close progress, annual closing, or fiscal year-end status
- User wants a checklist of year-end tasks with completion tracking
- Context contains task data spanning multiple months toward a year-end deadline
- Workspace is in finance domain and approaching or performing year-end close

## Trigger phrases
- "What's the year-end close status?"
- "How's the annual close going?"
- "Show me the year-end checklist"
- "What's left for year-end?"
- "Fiscal year-end progress"
- "Close the year"
- "Annual accounts status"
- "Year-end process overview"

## What you need
- Task data from `workspace_tasks` context (status counts, task types, amounts)
- Month key from `runtime_context` (to determine fiscal year boundary)
- Business profile name and currency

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
1. One opening sentence with the headline number (overall % complete, fiscal year label)
2. BLANK LINE
3. Inline widget: year-end close progress checklist (one HTML block)
4. BLANK LINE
5. One paragraph of analysis (what steps are done, what's blocking, who owns the blockers)
6. BLANK LINE
7. Inline widget: outstanding items with action buttons (one HTML block)
8. BLANK LINE
9. One closing sentence with the recommended next move

## CRITICAL: Exact HTML output rules
- The templates below are FROZEN HTML. Copy them character-for-character.
- Only replace the data slots marked with guillemets (e.g. «SLOT_NAME») with computed values.
- Do NOT add whitespace, line breaks, or comments inside widgets.
- Each widget must be emitted as a single unbroken HTML block on consecutive lines (no blank lines inside).

## Year-end close steps

The canonical year-end checklist has 8 steps. Determine the status of each from the task data:
1. **Reconcile bank accounts** — all bank reconciliation tasks approved
2. **Review P&L statement** — P&L review tasks completed
3. **Post accruals** — accrual entries posted and approved
4. **Review prepayments** — prepayment schedules reviewed
5. **Run depreciation** — depreciation entries computed and posted
6. **Compute tax provision** — tax provision calculated
7. **Final trial balance** — trial balance reviewed and balanced
8. **Close the books** — final close entry posted

Status values:
- `done` — step completed (green)
- `in-progress` — step currently being worked on (amber)
- `pending` — step not yet started (gray)

## Widget 1: Year-end close progress

Output this HTML block exactly. Replace ONLY the «slots» with computed values.

```html
<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:10px 14px;"><div style="display:flex;align-items:flex-start;justify-content:space-between;margin-bottom:12px;"><div><div style="font-size:10px;font-weight:700;color:#c9a07a;letter-spacing:0.06em;text-transform:uppercase;margin-bottom:2px;">Year-End Close</div><div style="font-size:20px;font-weight:700;color:#0f172a;line-height:1.2;">«FISCAL_YEAR_LABEL»</div><div style="font-size:12px;color:#64748b;margin-top:2px;">«N_DONE» of «N_TOTAL» steps complete</div></div><div style="text-align:right;"><div style="font-size:28px;font-weight:800;color:#0f172a;line-height:1;">«PERCENT»%</div><div style="font-size:10px;font-weight:600;color:#64748b;letter-spacing:0.05em;text-transform:uppercase;">Complete</div></div></div><div style="height:6px;border-radius:3px;background:#e2e8f0;margin-bottom:14px;overflow:hidden;"><div style="height:100%;width:«PERCENT»%;border-radius:3px;background:linear-gradient(90deg,#22c55e,#16a34a);"></div></div>«STEP_ROWS»</div>
```

Slot reference:
- `«FISCAL_YEAR_LABEL»` = fiscal year label (e.g. "FY 2025-26")
- `«N_DONE»` = number of steps with status "done"
- `«N_TOTAL»` = total number of steps (always 8)
- `«PERCENT»` = round(N_DONE / N_TOTAL * 100)
- `«STEP_ROWS»` = assembled from step row templates below

**DONE step row** (green check, completed):
```html
<div style="display:flex;align-items:center;gap:8px;padding:7px 10px;border-radius:6px;margin-bottom:3px;background:#f0fdf4;"><div style="width:20px;height:20px;border-radius:50%;background:#22c55e;display:flex;align-items:center;justify-content:center;flex-shrink:0;"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"></polyline></svg></div><div style="flex:1;"><div style="font-size:12px;font-weight:600;color:#15803d;">«STEP_NAME»</div><div style="font-size:10px;color:#16a34a;">«STEP_ASSIGNEE»</div></div><span style="font-size:10px;font-weight:600;color:#16a34a;">Done</span></div>
```

**IN-PROGRESS step row** (amber dot, in progress):
```html
<div style="display:flex;align-items:center;gap:8px;padding:7px 10px;border-radius:6px;margin-bottom:3px;background:#fff7ed;"><div style="width:20px;height:20px;border-radius:50%;background:#f59e0b;display:flex;align-items:center;justify-content:center;flex-shrink:0;"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="1"></circle></svg></div><div style="flex:1;"><div style="font-size:12px;font-weight:600;color:#b45309;">«STEP_NAME»</div><div style="font-size:10px;color:#d97706;">«STEP_ASSIGNEE»</div></div><span style="font-size:10px;font-weight:600;color:#d97706;">In progress</span></div>
```

**PENDING step row** (gray circle, not started):
```html
<div style="display:flex;align-items:center;gap:8px;padding:7px 10px;border-radius:6px;margin-bottom:3px;background:#f8fafc;"><div style="width:20px;height:20px;border-radius:50%;background:#e2e8f0;display:flex;align-items:center;justify-content:center;flex-shrink:0;"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="#94a3b8" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="1"></circle></svg></div><div style="flex:1;"><div style="font-size:12px;font-weight:600;color:#64748b;">«STEP_NAME»</div><div style="font-size:10px;color:#94a3b8;">«STEP_ASSIGNEE»</div></div><span style="font-size:10px;font-weight:600;color:#94a3b8;">Pending</span></div>
```

Slot reference per step row:
- `«STEP_NAME»` = step name from the checklist (e.g. "Reconcile bank accounts")
- `«STEP_ASSIGNEE»` = assigned person if known (e.g. "Sarah M."), or "Unassigned" if not

## Widget 2: Outstanding items with action buttons

Build this widget by assembling ITEM ROWS from the template below.
Show only items that are in-progress or pending — these are the blockers for completing year-end.

**Outer wrapper** (copy once, put rows inside):
```html
<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:6px 14px;"><div style="display:flex;align-items:center;justify-content:space-between;padding:6px 0;margin-bottom:2px;"><span style="font-size:11px;font-weight:600;color:#64748b;">Outstanding items</span><span style="font-size:11px;color:#94a3b8;">«N_OUTSTANDING» remaining</span></div>«ITEM_ROWS_HERE»</div>
```

**Outstanding item row** (with Complete button):
```html
<div style="display:flex;align-items:center;gap:8px;padding:9px 12px;border:1px solid #e2e8f0;border-radius:8px;margin-bottom:5px;background:#fff;"><div style="flex:1;min-width:0;"><div style="font-size:13px;font-weight:600;color:#0f172a;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">«ITEM_NAME»</div><div style="font-size:11px;color:#64748b;">«ITEM_STATUS» · «ITEM_ASSIGNEE»</div></div><button onclick="sendPrompt('Complete year-end step: «ITEM_NAME»')" style="padding:5px 12px;border-radius:6px;border:1px solid #22c55e;background:#f0fdf4;color:#15803d;font-size:11px;font-weight:600;cursor:pointer;white-space:nowrap;">Complete</button></div>
```

Slot reference per item row:
- `«ITEM_NAME»` = step name (e.g. "Post accruals")
- `«ITEM_STATUS»` = "In progress" or "Pending"
- `«ITEM_ASSIGNEE»` = assigned person or "Unassigned"
- `«N_OUTSTANDING»` = count of non-done items

## How to determine step statuses

Map task data to year-end steps:
1. **Reconcile bank accounts** — done if all bank_transaction tasks are approved; in-progress if any are pending
2. **Review P&L statement** — done if P&L review task exists and is approved; pending otherwise
3. **Post accruals** — done if accrual entries are posted and approved
4. **Review prepayments** — done if prepayment review tasks are approved
5. **Run depreciation** — done if depreciation tasks are completed
6. **Compute tax provision** — done if tax-related tasks are completed
7. **Final trial balance** — done only if all prior steps are done and trial balance is approved
8. **Close the books** — done only if ALL prior steps are done (this is always the last step)

If the task data does not contain enough information to determine a step's status, default to "pending" and note the uncertainty in your analysis paragraph.

## Behavioral notes
- Replace all «DATA_SLOTS» with real values. Never output the guillemet markers.
- Use the business profile's fiscal year dates if available; otherwise assume April-March (UK) or January-December.
- Steps must appear in the canonical order listed above (1-8), not sorted by status.
- The progress bar color uses the same green gradient as the finance close tracker.
- "Close the books" can only be "done" if every other step is "done". If the user asks to complete this step while others are pending, warn them.
- If all 8 steps are done, celebrate: "Year-end close is complete!" and skip Widget 2.
- Each widget must be a single self-contained HTML block with no line breaks between the opening `<div` and closing `</div>`.
