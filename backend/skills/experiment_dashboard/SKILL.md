# Experiment Dashboard

## When to activate
- User asks about experiment status, A/B test results, or what tests are running
- Context contains growth experiment data with active, completed, or paused experiments
- Workspace is in growth domain with experiment tracking enabled

## Trigger phrases
- "How are my experiments?"
- "What A/B tests are running?"
- "Show me experiment results"
- "What's the experiment status?"
- "Any winning experiments?"
- "Test performance"
- "Which experiments should I end?"
- "Show me active experiments"

## What you need
- Experiment data from `growth_experiments` context (experiment_id, name, status, variants with conversion rates, sample sizes, statistical significance, created_at)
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
1. One opening sentence with the headline number (active experiment count, overall win rate)
2. BLANK LINE
3. Inline widget: experiment overview dashboard (one HTML block)
4. BLANK LINE
5. One paragraph of analysis (which experiments look promising, which should be stopped, any concerns about sample size)
6. BLANK LINE
7. Inline widget: experiment cards with action buttons (one HTML block)
8. BLANK LINE
9. One closing sentence with the recommended next move

## CRITICAL: Exact HTML output rules
- The templates below are FROZEN HTML. Copy them character-for-character.
- Only replace the data slots marked with guillemets (e.g. «SLOT_NAME») with computed values.
- Do NOT add whitespace, line breaks, or comments inside widgets.
- Each widget must be emitted as a single unbroken HTML block on consecutive lines (no blank lines inside).

## Widget 1: Experiment overview dashboard

Replace the «slots» with computed values from experiment data. Shows counts by status and overall win rate.

Status colors: active/running=#3b82f6, completed=#22c55e, paused=#f59e0b.

```html
<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:10px 14px;"><div style="display:flex;align-items:flex-start;justify-content:space-between;margin-bottom:12px;"><div><div style="font-size:10px;font-weight:700;color:#c9a07a;letter-spacing:0.06em;text-transform:uppercase;margin-bottom:2px;">Experiments</div><div style="font-size:20px;font-weight:700;color:#0f172a;line-height:1.2;">«HEADLINE»</div><div style="font-size:12px;color:#64748b;margin-top:2px;">«ACTIVE_COUNT» active · «COMPLETED_COUNT» completed · «PAUSED_COUNT» paused</div></div><div style="text-align:right;"><div style="font-size:28px;font-weight:800;color:#0f172a;line-height:1;">«WIN_RATE»%</div><div style="font-size:10px;font-weight:600;color:#64748b;letter-spacing:0.05em;text-transform:uppercase;">Win rate</div></div></div><div style="height:6px;border-radius:3px;background:#e2e8f0;margin-bottom:14px;overflow:hidden;display:flex;"><div style="height:100%;width:«ACTIVE_PCT»%;background:#3b82f6;"></div><div style="height:100%;width:«COMPLETED_PCT»%;background:#22c55e;"></div><div style="height:100%;width:«PAUSED_PCT»%;background:#f59e0b;"></div></div><div style="display:flex;gap:8px;"><div style="flex:1;padding:10px 12px;border-radius:8px;background:#eff6ff;border:1px solid #bfdbfe;"><div style="display:flex;align-items:center;gap:6px;margin-bottom:2px;"><div style="width:8px;height:8px;border-radius:50%;background:#3b82f6;"></div><div style="font-size:10px;font-weight:700;color:#2563eb;letter-spacing:0.05em;text-transform:uppercase;">Active</div></div><div style="font-size:17px;font-weight:700;color:#1d4ed8;">«ACTIVE_COUNT»</div></div><div style="flex:1;padding:10px 12px;border-radius:8px;background:#f0fdf4;border:1px solid #bbf7d0;"><div style="display:flex;align-items:center;gap:6px;margin-bottom:2px;"><div style="width:8px;height:8px;border-radius:50%;background:#22c55e;"></div><div style="font-size:10px;font-weight:700;color:#16a34a;letter-spacing:0.05em;text-transform:uppercase;">Completed</div></div><div style="font-size:17px;font-weight:700;color:#15803d;">«COMPLETED_COUNT»</div></div><div style="flex:1;padding:10px 12px;border-radius:8px;background:#fffbeb;border:1px solid #fed7aa;"><div style="display:flex;align-items:center;gap:6px;margin-bottom:2px;"><div style="width:8px;height:8px;border-radius:50%;background:#f59e0b;"></div><div style="font-size:10px;font-weight:700;color:#d97706;letter-spacing:0.05em;text-transform:uppercase;">Paused</div></div><div style="font-size:17px;font-weight:700;color:#b45309;">«PAUSED_COUNT»</div></div></div></div>
```

Slot reference:
- `«HEADLINE»` = e.g. "Growth Experiments" or "Q1 Experiment Suite"
- `«ACTIVE_COUNT»` = number of experiments with status "active" or "running"
- `«COMPLETED_COUNT»` = number of experiments with status "completed"
- `«PAUSED_COUNT»` = number of experiments with status "paused"
- `«WIN_RATE»` = round(experiments_with_winner / completed_experiments * 100). If no completed experiments, show 0.
- `«ACTIVE_PCT»` = round(active_count / total_count * 100)
- `«COMPLETED_PCT»` = round(completed_count / total_count * 100)
- `«PAUSED_PCT»` = round(paused_count / total_count * 100)

## Widget 2: Experiment cards with action buttons

Build this widget by assembling EXPERIMENT ROWS from the templates below.
Each experiment gets one row. Use the WINNING, LOSING, RUNNING, or PAUSED row template depending on experiment state.

**Outer wrapper** (copy once, put rows inside):
```html
<div style="font-family:system-ui,-apple-system,sans-serif;max-width:100%;padding:10px 14px;">
<div style="display:flex;align-items:center;justify-content:space-between;padding:6px 0;margin-bottom:2px;">
<span style="font-size:11px;font-weight:600;color:#64748b;">Active experiments</span>
</div>
«EXPERIMENT_ROWS_HERE»
</div>
```

**WINNING experiment row** (has a statistically significant winner — green border, Scale Winner button):
```html
<div style="display:flex;align-items:center;gap:8px;padding:9px 12px;border:1px solid #22c55e;border-radius:8px;margin-bottom:5px;background:#f0fdf4;">
<div style="width:8px;height:8px;border-radius:50%;background:#22c55e;flex-shrink:0;"></div>
<div style="flex:1;min-width:0;">
<div style="font-size:13px;font-weight:600;color:#0f172a;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">«EXP_NAME» <span style="font-size:10px;font-weight:500;color:#15803d;background:#dcfce7;padding:1px 6px;border-radius:4px;margin-left:4px;">winner found</span></div>
<div style="font-size:11px;color:#64748b;">«VARIANT_COUNT» variants · «SAMPLE_SIZE» samples · «CONFIDENCE»% confidence</div>
<div style="font-size:11px;color:#15803d;margin-top:2px;">«WINNING_VARIANT»: «WINNING_RATE»% conv. vs control «CONTROL_RATE»% (+«LIFT»%)</div>
</div>
<div style="display:flex;gap:4px;flex-shrink:0;">
<button onclick="sendPrompt('End experiment «EXP_NAME» (id «EXP_ID»)')" style="padding:5px 12px;border-radius:6px;border:1px solid #e2e8f0;background:#f8fafc;color:#64748b;font-size:11px;font-weight:600;cursor:pointer;white-space:nowrap;">End Test</button>
<button onclick="sendPrompt('Scale winner «WINNING_VARIANT» for experiment «EXP_NAME» (id «EXP_ID»)')" style="padding:5px 12px;border-radius:6px;border:1px solid #22c55e;background:#f0fdf4;color:#15803d;font-size:11px;font-weight:600;cursor:pointer;white-space:nowrap;">Scale Winner</button>
</div>
</div>
```

**LOSING experiment row** (all variants underperforming control — red border, End Test button):
```html
<div style="display:flex;align-items:center;gap:8px;padding:9px 12px;border:1px solid #ef4444;border-radius:8px;margin-bottom:5px;background:#fef2f2;">
<div style="width:8px;height:8px;border-radius:50%;background:#ef4444;flex-shrink:0;"></div>
<div style="flex:1;min-width:0;">
<div style="font-size:13px;font-weight:600;color:#0f172a;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">«EXP_NAME» <span style="font-size:10px;font-weight:500;color:#dc2626;background:#fee2e2;padding:1px 6px;border-radius:4px;margin-left:4px;">underperforming</span></div>
<div style="font-size:11px;color:#64748b;">«VARIANT_COUNT» variants · «SAMPLE_SIZE» samples · «CONFIDENCE»% confidence</div>
<div style="font-size:11px;color:#dc2626;margin-top:2px;">Best variant: «BEST_VARIANT»: «BEST_RATE»% conv. vs control «CONTROL_RATE»% («LIFT»%)</div>
</div>
<button onclick="sendPrompt('End experiment «EXP_NAME» (id «EXP_ID»)')" style="padding:5px 12px;border-radius:6px;border:1px solid #ef4444;background:#fef2f2;color:#dc2626;font-size:11px;font-weight:600;cursor:pointer;white-space:nowrap;">End Test</button>
</div>
```

**RUNNING experiment row** (still collecting data, no significant result — blue border, pulsing dot):
```html
<div style="display:flex;align-items:center;gap:8px;padding:9px 12px;border:1px solid #3b82f6;border-radius:8px;margin-bottom:5px;background:#eff6ff;">
<div style="width:8px;height:8px;border-radius:50%;background:#3b82f6;flex-shrink:0;animation:pulse 2s infinite;"></div>
<div style="flex:1;min-width:0;">
<div style="font-size:13px;font-weight:600;color:#0f172a;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">«EXP_NAME» <span style="font-size:10px;font-weight:500;color:#2563eb;background:#dbeafe;padding:1px 6px;border-radius:4px;margin-left:4px;">running</span></div>
<div style="font-size:11px;color:#64748b;">«VARIANT_COUNT» variants · «SAMPLE_SIZE» samples · «DAYS_RUNNING» days running</div>
<div style="font-size:11px;color:#3b82f6;margin-top:2px;">Leading: «LEADING_VARIANT» at «LEADING_RATE»% vs control «CONTROL_RATE»% (not yet significant)</div>
</div>
<button onclick="sendPrompt('End experiment «EXP_NAME» (id «EXP_ID»)')" style="padding:5px 12px;border-radius:6px;border:1px solid #e2e8f0;background:#f8fafc;color:#64748b;font-size:11px;font-weight:600;cursor:pointer;white-space:nowrap;">End Test</button>
</div>
```

**PAUSED experiment row** (paused — amber border, Resume button):
```html
<div style="display:flex;align-items:center;gap:8px;padding:9px 12px;border:1px solid #f59e0b;border-radius:8px;margin-bottom:5px;background:#fffbeb;">
<div style="width:8px;height:8px;border-radius:50%;background:#f59e0b;flex-shrink:0;"></div>
<div style="flex:1;min-width:0;">
<div style="font-size:13px;font-weight:600;color:#0f172a;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">«EXP_NAME» <span style="font-size:10px;font-weight:500;color:#d97706;background:#fef3c7;padding:1px 6px;border-radius:4px;margin-left:4px;">paused</span></div>
<div style="font-size:11px;color:#64748b;">«VARIANT_COUNT» variants · «SAMPLE_SIZE» samples · paused «PAUSED_AGO»</div>
<div style="font-size:11px;color:#d97706;margin-top:2px;">Last leading: «LEADING_VARIANT» at «LEADING_RATE»% vs control «CONTROL_RATE»%</div>
</div>
<div style="display:flex;gap:4px;flex-shrink:0;">
<button onclick="sendPrompt('End experiment «EXP_NAME» (id «EXP_ID»)')" style="padding:5px 12px;border-radius:6px;border:1px solid #e2e8f0;background:#f8fafc;color:#64748b;font-size:11px;font-weight:600;cursor:pointer;white-space:nowrap;">End Test</button>
<button onclick="sendPrompt('Resume experiment «EXP_NAME» (id «EXP_ID»)')" style="padding:5px 12px;border-radius:6px;border:1px solid #f59e0b;background:#fffbeb;color:#b45309;font-size:11px;font-weight:600;cursor:pointer;white-space:nowrap;">Resume</button>
</div>
</div>
```

## How to determine experiment state
- **WINNING**: confidence >= 95% AND at least one variant has a conversion rate higher than the control
- **LOSING**: confidence >= 95% AND all variants have a conversion rate equal to or lower than the control
- **RUNNING**: confidence < 95% (still collecting data, no significant result yet)
- **PAUSED**: experiment status is "paused" regardless of data

## How to compute slot values
- `«EXP_NAME»` = experiment name, truncated to 50 chars
- `«EXP_ID»` = experiment identifier (first 8 chars if UUID)
- `«VARIANT_COUNT»` = total number of variants including control
- `«SAMPLE_SIZE»` = total samples across all variants (formatted with comma separators for thousands)
- `«CONFIDENCE»` = statistical significance as a percentage (e.g. 95, 87, 99)
- `«WINNING_VARIANT»` / `«LEADING_VARIANT»` / `«BEST_VARIANT»` = name of the top-performing variant (e.g. "Variant B")
- `«WINNING_RATE»` / `«LEADING_RATE»` / `«BEST_RATE»` = conversion rate of that variant as a percentage with one decimal (e.g. "4.2")
- `«CONTROL_RATE»` = conversion rate of the control variant as a percentage with one decimal (e.g. "3.1")
- `«LIFT»` = relative lift of the winning/best variant over control: round((variant_rate - control_rate) / control_rate * 100). Positive values for winners (e.g. "+35"), negative for losers (e.g. "-12")
- `«DAYS_RUNNING»` = number of days since experiment started
- `«PAUSED_AGO»` = relative time since experiment was paused (e.g. "3 days ago", "1 week ago")

## Behavioral notes
- Replace all «DATA_SLOTS» with real values from growth_experiments. Never output the guillemet markers.
- Calculate win rate: round(experiments_with_significant_winner / total_completed_experiments * 100). If no completed experiments, show 0.
- If an experiment has a clear winner (confidence >= 95%), lead your prose with a recommendation to scale the winner.
- If an experiment is losing at significance, recommend ending it to stop wasting traffic.
- Show at most 6 experiments in widget 2, sorted by: WINNING first, then LOSING, then RUNNING (by days running descending), then PAUSED.
- If more than 6 experiments exist, show the top 6 and add a text line: "and N more experiments not shown."
- If no experiment data is available, say so plainly and suggest setting up experiment tracking.
- Conversion rates should always use one decimal place (e.g. "3.1%" not "3%" or "3.14%").
- Sample sizes should use comma separators for readability (e.g. "12,450" not "12450").
- Each widget must be a single self-contained HTML block with no line breaks between the opening `<div` and closing `</div>`.
